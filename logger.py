#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
logger.py
Acquisition des températures (DS18B20 câblés) et des états (DS2413),
puis enregistrement dans la table tlog. Une mesure par exécution.
Lancé par le service systemd logger.service (Restart=always, RestartSec=120) :
environ une mesure toutes les 2 min 15 s. Journal : journalctl -u logger.
Attention : tlog.time_stamp est ON UPDATE current_timestamp() -> tout UPDATE sur tlog
doit contenir time_stamp = time_stamp (logger.py ne fait que des INSERT dans tlog).

Bus 1-wire sur GPIO : dtoverlay=w1-gpio dans /boot/config.txt (ou /boot/firmware/config.txt).

Version 1.0 — 06.12.2026 : version stable du projet logger (contenu = 2.2.0 ci-dessous)

Version 2.2.0 — 06.12.2026
  - identifiants de la base lus dans logger_config.ini (non versionné), plus de mot de passe dans le code
  - base inaccessible : la mesure est gardée dans tlog_tampon.jsonl et enregistrée au prochain passage
    (la correspondance capteurs -> colonnes vient alors de tsensor_cache.json, copie de tsensor)
  - une valeur illisible d'un DS18B20 ne fait plus perdre toute la minute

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
import configparser
import json
import logging
import socket
import sys
import time
from datetime import datetime
from pathlib import Path

import pymysql

VERSION = "1.0"

# --- configuration -----------------------------------------------------------
W1_DIR = Path("/sys/bus/w1/devices")
HERE = Path(__file__).resolve().parent
CONFIG_FILES = [HERE / "logger_config.ini", Path.home() / ".config" / "logger" / "logger_config.ini"]
BUFFER_FILE = HERE / "tlog_tampon.jsonl"       # mesures pas encore enregistrées (base inaccessible)
SENSOR_CACHE = HERE / "tsensor_cache.json"     # copie de tsensor pour travailler sans la base
BUFFER_MAX = 60 * 24 * 30                      # au plus 30 jours de mesures en attente

NB_TEMP = 21               # colonnes t0 .. t20 de tlog
NB_STATE_SENSORS = 3       # DS2413 -> colonnes s10, s11, s20, s21, s30, s31
ERR = -333                 # valeur enregistrée quand une mesure manque

log = logging.getLogger("logger")


def load_config():
    """Lit [database] host, user, password, name dans logger_config.ini (voir logger_config.example.ini)."""
    cfg = configparser.ConfigParser()
    found = cfg.read(CONFIG_FILES, encoding="utf-8")
    if not found or not cfg.has_section("database"):
        sys.exit("Fichier de configuration introuvable ou incomplet : " + " ou ".join(map(str, CONFIG_FILES))
                 + "\n(copier logger_config.example.ini en logger_config.ini et y mettre le mot de passe)")
    db = cfg["database"]
    return {"host": db.get("host", "192.168.1.165"), "user": db.get("user", "pi"),
            "password": db.get("password", ""), "name": db.get("name", "logger")}


CFG = None      # rempli par main()


# --- base de données ---------------------------------------------------------
def db_host():
    """'localhost' si le script tourne sur le Pi qui héberge MySQL, sinon son IP."""
    server = CFG["host"]
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((server, 80))        # UDP : aucun paquet n'est envoyé
            local_ip = s.getsockname()[0]
    except OSError:
        return server
    return "localhost" if local_ip == server else server


def connect(db, retries=2, delay=5):
    for attempt in range(1, retries + 1):
        try:
            return pymysql.connect(host=db_host(), user=CFG["user"], password=CFG["password"],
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
        except (OSError, ValueError) as e:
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


# --- correspondance capteurs -> colonnes (table tsensor, ou sa copie locale) -----
def load_sensor_map(cur):
    """Lit tsensor et en garde une copie locale (utilisée quand la base est inaccessible)."""
    cur.execute("SELECT sensor_id, sensor_no, sensor_txt, sensor_type, sensor_chanel FROM tsensor "
                "WHERE sensor_id IS NOT NULL AND sensor_id <> ''")
    smap = {"ds18b20": {}, "ds2413": {}}
    for sensor_id, no, txt, stype, chanel in cur.fetchall():
        if stype == "ds2413":
            smap["ds2413"][f"{sensor_id}/{chanel}"] = txt
        else:
            smap["ds18b20"][sensor_id] = [int(no), txt]
    try:
        tmp = SENSOR_CACHE.with_suffix(".tmp")
        tmp.write_text(json.dumps(smap, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(SENSOR_CACHE)
    except OSError as e:
        log.warning("Copie locale de tsensor impossible : %s", e)
    return smap


def load_sensor_cache():
    try:
        return json.loads(SENSOR_CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        log.error("Pas de copie locale de tsensor (%s) : mesures impossibles sans la base", e)
        return None


# --- tampon local (base inaccessible) ----------------------------------------
def buffer_append(time_stamp, values):
    try:
        with BUFFER_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"time_stamp": time_stamp, "values": values}) + "\n")
        log.warning("Mesure gardée dans %s, elle sera enregistrée au retour de la base", BUFFER_FILE.name)
    except OSError as e:
        log.error("Impossible d'écrire le tampon %s : %s -> mesure perdue", BUFFER_FILE, e)


def buffer_read():
    if not BUFFER_FILE.exists():
        return []
    rows = []
    for line in BUFFER_FILE.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
            rows.append((r["time_stamp"], r["values"]))
        except (ValueError, KeyError, TypeError):
            log.warning("Ligne illisible ignorée dans %s", BUFFER_FILE.name)
    if len(rows) > BUFFER_MAX:
        log.warning("Tampon trop grand : %d mesures les plus anciennes abandonnées", len(rows) - BUFFER_MAX)
        rows = rows[-BUFFER_MAX:]
    return rows


# --- acquisition -------------------------------------------------------------
def acquire(smap):
    temps = [ERR] * NB_TEMP
    states = [-1] * (NB_STATE_SENSORS * 2)

    # DS18B20 câblés
    for dev in ds18b20_devices():
        entry = smap["ds18b20"].get(dev.name)
        if entry is None:
            log.warning("Capteur DS18B20 %s inconnu dans tsensor (lancer : logger.py --nouveaux)", dev.name)
            continue
        no, txt = int(entry[0]), entry[1]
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
            txt = smap["ds2413"].get(f"{dev.name}/{chanel}")
            if txt is not None:
                states[i * 2 + chanel] = value
                log.info("%s canal %d -> %s = %d", dev.name, chanel, txt, value)

    return temps, states


COLS = [f"t{i}" for i in range(NB_TEMP)] + ["s10", "s11", "s20", "s21", "s30", "s31"]


def save(cur, temps, states):
    sql = f"INSERT INTO tlog ({', '.join(COLS)}) VALUES ({', '.join(['%s'] * len(COLS))})"
    cur.execute(sql, temps + states)


def save_buffered(cur, rows):
    """Enregistre les mesures du tampon avec leur heure d'acquisition."""
    cols = COLS + ["time_stamp"]
    sql = f"INSERT INTO tlog ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})"
    cur.executemany(sql, [values + [ts] for ts, values in rows if len(values) == len(COLS)])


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

    global CFG
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        datefmt="%Y.%m.%d %H:%M:%S")

    CFG = load_config()

    n18, n13 = len(ds18b20_devices()), len(ds2413_devices())
    log.info("logger v%s : %d DS18B20 câblé(s), %d DS2413", VERSION, n18, n13)

    con = connect(CFG["name"])
    if args.nouveaux:
        if con is None:
            log.error("Base %s inaccessible", CFG["name"])
            return 1
        try:
            register_new_sensors(con)
        finally:
            con.close()
        return 0

    # heure de la mesure (heure locale du Pi, comme NOW() du serveur MariaDB qui tourne sur ce Pi)
    time_stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # correspondance capteurs -> colonnes : tsensor si possible, sinon sa copie locale
    smap = None
    if con is not None:
        try:
            with con.cursor() as cur:
                smap = load_sensor_map(cur)
        except pymysql.MySQLError as e:
            log.error("Lecture de tsensor impossible : %s", e)
            con.close()
            con = None
    if smap is None:
        smap = load_sensor_cache()
        if smap is None:
            return 1

    temps, states = acquire(smap)

    if con is None:
        log.error("Base %s inaccessible", CFG["name"])
        buffer_append(time_stamp, temps + states)
        return 1
    try:
        buffered = buffer_read()
        with con.cursor() as cur:
            if buffered:
                save_buffered(cur, buffered)
            save(cur, temps, states)
        con.commit()
        if buffered:
            BUFFER_FILE.unlink(missing_ok=True)
            log.info("%d mesure(s) du tampon enregistrée(s)", len(buffered))
        log.info("Mesures enregistrées dans tlog")
        return 0
    except pymysql.MySQLError as e:
        log.error("Erreur base de données : %s", e)
        try:
            con.rollback()
        except pymysql.MySQLError:
            pass
        buffer_append(time_stamp, temps + states)
        return 1
    finally:
        con.close()


if __name__ == "__main__":
    sys.exit(main())
