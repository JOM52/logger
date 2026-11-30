#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
logger.py
Acquisition des températures (DS18B20 câblés) et des états (DS2413),
puis enregistrement dans la table tlog. Exécuté chaque minute par cron.

Bus 1-wire sur GPIO : dtoverlay=w1-gpio dans /boot/config.txt (ou /boot/firmware/config.txt).

Version 2.1.0 — 30.11.2026
  - suppression des capteurs sans fil (base mqtt plus utilisée) ; t15 et t16 restent à -333
    sauf si un DS18B20 câblé leur est attribué dans tsensor (sensor_no 15 ou 16)

Version 2.0.0 — 29.11.2026
  - fichier unique, ne dépend plus de lib/ds18b20_lib_logger, lib/ds2413_lib_logger, lib/mysql_lib_logger
  - bibliothèque standard uniquement (+ pymysql, il n'existe pas de client MySQL dans la stdlib)
  - plus de numpy ni de tkinter (compatible cron, sans écran)
  - requêtes SQL paramétrées
  - nouveaux capteurs : enregistrés via « python3 logger.py --nouveaux » (interactif),
    jamais pendant l'exécution par cron
Auteur : josmet (v1.0.0 2016-2020)
"""

import argparse
import logging
import socket
import sys
import time
from pathlib import Path

import pymysql

VERSION = "2.1.0"

# --- configuration -----------------------------------------------------------
W1_DIR = Path("/sys/bus/w1/devices")
DB_SERVER_IP = "192.168.1.165"
DB_USER = "pi"
DB_PASSWORD = "mablonde"   # idéalement à sortir dans un fichier de config non versionné
DB_LOGGER = "logger"

NB_TEMP = 21               # colonnes t0 .. t20 de tlog
NB_STATE_SENSORS = 3       # DS2413 -> colonnes s10, s11, s20, s21, s30, s31
ERR = -333                 # valeur enregistrée quand une mesure manque

log = logging.getLogger("logger")


# --- base de données ---------------------------------------------------------
def db_host():
    """'localhost' si le script tourne sur le Pi qui héberge MySQL, sinon son IP."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((DB_SERVER_IP, 80))        # UDP : aucun paquet n'est envoyé
            local_ip = s.getsockname()[0]
    except OSError:
        return DB_SERVER_IP
    return "localhost" if local_ip == DB_SERVER_IP else DB_SERVER_IP


def connect(db, retries=2, delay=5):
    for attempt in range(1, retries + 1):
        try:
            return pymysql.connect(host=db_host(), user=DB_USER, password=DB_PASSWORD,
                                   database=db, connect_timeout=10)
        except pymysql.MySQLError as e:
            log.warning("Connexion à la base %s impossible (essai %d/%d) : %s", db, attempt, retries, e)
            if attempt < retries:
                time.sleep(delay)
    return None


# --- capteurs 1-wire ---------------------------------------------------------
def ds18b20_devices():
    return sorted(W1_DIR.glob("28-*"))


def ds2413_devices():
    return list(W1_DIR.glob("3a-*"))     # même ordre que glob.glob() en v1.0.0


def _read_ds18b20_once(dev):
    lines = (dev / "w1_slave").read_text().splitlines()
    if len(lines) < 2 or not lines[0].strip().endswith("YES"):
        return None                                   # CRC faux
    pos = lines[1].find("t=")
    if pos == -1:
        return None
    return int(lines[1][pos + 2:]) // 10 / 100        # m°C -> °C tronqué à 0.01 (comme v1.0.0)


def read_ds18b20(dev, retries=3):
    """Retourne (température, statut). Gère CRC faux et la valeur parasite de 85 °C."""
    seen_85 = False
    for _ in range(retries):
        try:
            t = _read_ds18b20_once(dev)
        except OSError as e:
            return ERR, f"erreur de lecture ({e})"
        if t is not None:
            if t < 85:
                return t, "ok"
            if seen_85:
                return ERR, "85 °C répété -> mesure rejetée"
            seen_85 = True
            log.warning("%s : 85 °C lu, nouvel essai", dev.name)
        time.sleep(0.1)
    return ERR, "CRC faux"


def read_ds2413(dev, retries=2):
    """Retourne (PIOA, PIOB, statut) avec les mêmes bits que la v1.0.0
    (numpy.unpackbits()[3] et [1] = bits 4 et 6 de l'octet state)."""
    for _ in range(retries):
        try:
            data = (dev / "state").read_bytes()
            if data:
                b = data[0]
                return (b >> 4) & 1, (b >> 6) & 1, "ok"
        except OSError:
            pass
        time.sleep(0.1)
    return -1, -1, "erreur de lecture"


# --- acquisition -------------------------------------------------------------
def acquire(cur):
    temps = [ERR] * NB_TEMP
    states = [-1] * (NB_STATE_SENSORS * 2)

    # DS18B20 câblés
    for dev in ds18b20_devices():
        cur.execute("SELECT sensor_no, sensor_txt FROM tsensor WHERE sensor_id=%s", (dev.name,))
        row = cur.fetchone()
        if row is None:
            log.warning("Capteur DS18B20 %s inconnu dans tsensor (lancer : logger.py --nouveaux)", dev.name)
            continue
        no, txt = int(row[0]), row[1]
        t, status = read_ds18b20(dev)
        if not 0 <= no < NB_TEMP:
            log.warning("%s : sensor_no %d hors de t0..t%d, non enregistré", dev.name, no, NB_TEMP - 1)
            continue
        temps[no] = t
        (log.info if status == "ok" else log.error)("t%d - %s -> %s = %s (%s)", no, dev.name, txt, t, status)

    # DS2413
    for i, dev in enumerate(ds2413_devices()[:NB_STATE_SENSORS]):
        pio_a, pio_b, status = read_ds2413(dev)
        if status != "ok":
            log.error("%s -> %s", dev.name, status)
            continue
        for chanel, value in enumerate((pio_a, pio_b)):
            cur.execute("SELECT sensor_txt FROM tsensor WHERE sensor_type='ds2413' "
                        "AND sensor_id=%s AND sensor_chanel=%s", (dev.name, str(chanel)))
            row = cur.fetchone()
            if row:
                states[i * 2 + chanel] = value
                log.info("%s canal %d -> %s = %d", dev.name, chanel, row[0], value)

    return temps, states


def save(cur, temps, states):
    cols = [f"t{i}" for i in range(NB_TEMP)] + ["s10", "s11", "s20", "s21", "s30", "s31"]
    sql = f"INSERT INTO tlog ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})"
    cur.execute(sql, temps + states)


def register_new_sensors(con):
    """Mode interactif (à lancer à la main) : ajoute les DS18B20 inconnus dans une place libre de tsensor."""
    with con.cursor() as cur:
        for dev in ds18b20_devices():
            cur.execute("SELECT 1 FROM tsensor WHERE sensor_id=%s", (dev.name,))
            if cur.fetchone():
                continue
            cur.execute("SELECT sensor_no, sensor_field FROM tsensor WHERE sensor_type='ds18b20' "
                        "AND sensor_id='' ORDER BY sensor_field LIMIT 1")
            free = cur.fetchone()
            if free is None:
                print("Plus de place libre pour des capteurs de température.")
                return
            no, field = free
            if input(f"Nouveau capteur {dev.name}. L'ajouter (place {field}) ? O/N ").strip().lower() not in ("o", "y"):
                continue
            name = input(f"Nom du capteur (défaut : New sensor {field}) ? ").strip() or f"New sensor {field}"
            cur.execute("UPDATE tsensor SET sensor_id=%s, sensor_txt=%s WHERE sensor_no=%s", (dev.name, name, no))
            con.commit()
            print(f"{dev.name} enregistré comme « {name} ».")


def main():
    parser = argparse.ArgumentParser(description=f"logger v{VERSION}")
    parser.add_argument("--nouveaux", action="store_true", help="enregistrer les nouveaux DS18B20 (interactif)")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        datefmt="%Y.%m.%d %H:%M:%S")

    n18, n13 = len(ds18b20_devices()), len(ds2413_devices())
    log.info("logger v%s : %d DS18B20 câblé(s), %d DS2413", VERSION, n18, n13)

    con = connect(DB_LOGGER)
    if con is None:
        log.error("Base %s inaccessible, aucune mesure enregistrée", DB_LOGGER)
        return 1
    try:
        if args.nouveaux:
            register_new_sensors(con)
            return 0
        with con.cursor() as cur:
            temps, states = acquire(cur)
            save(cur, temps, states)
        con.commit()
        log.info("Mesures enregistrées dans tlog")
        return 0
    except pymysql.MySQLError as e:
        log.error("Erreur base de données : %s", e)
        return 1
    finally:
        con.close()


if __name__ == "__main__":
    sys.exit(main())
