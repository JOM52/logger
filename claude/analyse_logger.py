#!/usr/bin/env python3
"""Analyse les dumps SQL (mysqldump) de la base `logger` SANS les importer.

Pour chaque fichier : nombre de lignes de `tlog`, id min/max, dates min/max,
et trous de plus de N heures. Puis compare tous les fichiers à une référence
pour trouver les enregistrements (par time_stamp) absents de la référence.

Usage :
  python3 analyse_logger.py REFERENCE.sql AUTRE1.sql AUTRE2.sql ... [--trou 6] [--extraire manquants.sql]

REFERENCE = le dump qui correspond à ta base actuelle (ex. le plus récent).
--extraire : écrit un fichier SQL avec les lignes manquantes (INSERT sans la
colonne id, pour ne pas entrer en conflit avec les id existants).
"""
import argparse, re, sys
from datetime import datetime, timedelta

RE_DB = re.compile(r"^(?:-- Current Database: |USE )`([^`]+)`")
RE_ROW = re.compile(r"\((-?[^()]*?),(\d+),'(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)'\)")

def lire(path, garder_lignes=False):
    db, dans_tlog = None, False
    lignes = {}  # time_stamp -> valeurs (sans id)
    ids, n = [], 0
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for ligne in f:
            m = RE_DB.match(ligne)
            if m:
                db = m.group(1)
                continue
            if ligne.startswith("INSERT INTO `tlog`"):
                dans_tlog = db in (None, "logger")
            elif ligne.startswith(("INSERT INTO", "CREATE", "/*!", "--", "UNLOCK", "LOCK", "DROP")):
                dans_tlog = False if not ligne.startswith("INSERT INTO `tlog`") else dans_tlog
            if not dans_tlog:
                continue
            for valeurs, id_, ts in RE_ROW.findall(ligne):
                n += 1
                ids.append(int(id_))
                lignes[ts] = valeurs if garder_lignes else None
    return n, ids, lignes

def resume(path, n, ids, lignes, trou_h):
    print(f"\n=== {path}")
    if not n:
        print("  aucune ligne tlog (base logger) trouvée")
        return
    dates = sorted(datetime.strptime(t, "%Y-%m-%d %H:%M:%S") for t in lignes)
    print(f"  lignes : {n}   id : {min(ids)} → {max(ids)}")
    print(f"  dates  : {dates[0]} → {dates[-1]}")
    seuil = timedelta(hours=trou_h)
    trous = [(a, b) for a, b in zip(dates, dates[1:]) if b - a > seuil]
    print(f"  trous > {trou_h} h : {len(trous)}")
    for a, b in trous[:30]:
        print(f"    {a} → {b}  ({b - a})")
    if len(trous) > 30:
        print(f"    … et {len(trous) - 30} autres")

def main():
    p = argparse.ArgumentParser()
    p.add_argument("reference")
    p.add_argument("autres", nargs="*")
    p.add_argument("--trou", type=float, default=6, help="seuil de trou en heures (défaut 6)")
    p.add_argument("--extraire", help="fichier SQL de sortie pour les lignes manquantes")
    a = p.parse_args()

    n, ids, ref = lire(a.reference)
    resume(a.reference, n, ids, ref, a.trou)

    manquants = {}
    for path in a.autres:
        n, ids, lignes = lire(path, garder_lignes=bool(a.extraire))
        resume(path, n, ids, lignes, a.trou)
        nouv = {t: v for t, v in lignes.items() if t not in ref and t not in manquants}
        print(f"  → lignes absentes de la référence : {len(nouv)}")
        if nouv:
            ks = sorted(nouv)
            print(f"     de {ks[0]} à {ks[-1]}")
        manquants.update(nouv)

    print(f"\nTOTAL lignes récupérables (absentes de la référence) : {len(manquants)}")
    if a.extraire and manquants:
        cols = ",".join([f"t{i}" for i in range(21)] + ["s10", "s11", "s20", "s21", "s30", "s31"])
        with open(a.extraire, "w", encoding="utf-8") as out:
            out.write("USE `logger`;\n")
            ks = sorted(manquants)
            for i in range(0, len(ks), 1000):
                bloc = ",\n".join(f"({manquants[t]},'{t}')" for t in ks[i:i + 1000])
                out.write(f"INSERT INTO `tlog` ({cols},time_stamp) VALUES\n{bloc};\n")
        print(f"Écrit : {a.extraire}")

if __name__ == "__main__":
    main()
