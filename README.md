# logger

Acquisition et affichage des températures du chauffage, de la pompe à chaleur et de l'eau chaude,
ainsi que des états électriques (pompes de circulation, PAC, boiler), pour surveiller l'installation.

- La mesure des températures utilise des sondes **DS18B20**.
- La mesure des états utilise des capteurs **DS2413** avec une électronique dédiée.
- Les mesures sont enregistrées dans une base **MariaDB** (`logger`) sur un Raspberry Pi.
- L'historique va de novembre 2016 à aujourd'hui, avec un trou de janvier 2025 à juin 2026.

Version stable : **1.0** (06.12.2026), avec `logger.py` 1.0 et `monitor.py` 1.7.

## Applications

| Programme | Où | Rôle |
|---|---|---|
| **logger.py** | Raspberry Pi, service systemd `logger.service` (environ toutes les 2 min 15 s) | Lit les capteurs et enregistre une ligne dans la table `tlog`. Si la base est inaccessible, les mesures sont gardées et enregistrées au retour de la base. |
| **monitor.py** | Pi ou PC (Windows) | Fenêtre graphique : valeurs actuelles, courbes, zooms, curseurs, affichage de toute la période. |

## Démarrage rapide

1. Copier `logger_config.example.ini` en `logger_config.ini` et y mettre le mot de passe de la
   base. Ce fichier n'est pas versionné et doit exister sur le Pi comme sur le PC.
2. Installer Python 3 avec `pymysql` (et `tkinter` pour monitor).
3. Lancer selon le cas :
   - Sur le Pi : le service `logger.service` lance `logger.py` en continu, et `./monitor.sh` affiche les mesures.
   - Sur le PC, à la maison : `python monitor.py`.
   - Sur le PC, sans accès au Pi : `.\dump_pi_db.bat` (à la maison), puis
     `.\copie_locale_db.bat`, puis `.\monitor_local.bat`.

## Documentation

- [doc/travail_en_local.md](doc/travail_en_local.md) : travailler sur le PC sans le Pi, et rôle de
  chaque fichier et dossier du projet.
- [doc/monitor.md](doc/monitor.md) : utilisation et fonctionnement de `monitor.py`.
- [doc/logger.md](doc/logger.md) : fonctionnement de `logger.py` sur le Pi.

## Licence

GPL v3, voir [LICENSE](LICENSE).
