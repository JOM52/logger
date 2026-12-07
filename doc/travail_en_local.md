# Travailler sur logger en local (PC Windows)

*Version du 07.12.2026 (mise à jour le soir), pour logger 1.0 et monitor 1.7.*

Ce document explique comment analyser les données de logger sur le PC, même sans accès au
Raspberry Pi. Il décrit aussi le rôle de chaque fichier et de chaque dossier du projet.

Voir aussi : [monitor.md](monitor.md) et [logger.md](logger.md).

---

## 1. Principe

| | À la maison (Pi joignable) | En déplacement (sans Pi) |
|---|---|---|
| Base lue par monitor | MariaDB du Pi `192.168.1.165`, base `logger` | Copie locale de la base `logger` sur le PC (MariaDB 11) |
| Fichier de configuration | `logger_config.ini` | `logger_config_local.ini` |
| Lancement | `python monitor.py` | `monitor_local.bat` (ou `monitor.py --local`) |
| Nouvelles mesures | oui, mises à jour toutes les 60 s | non, les données s'arrêtent à la date du dump |

La copie locale sert **uniquement à l'analyse**. Rien n'est renvoyé vers le Pi. Si tu modifies
quelque chose dans la copie locale (par exemple avec *Curves > Save as startup*), le changement
reste sur le PC.

---

## 2. Préparer la copie locale (à la maison, avant de partir)

### 2.1 Faire un dump récent de la base du Pi

```
cd C:\Users\jmetr\kDrive_jo\technique\_projets\logger
.\dump_pi_db.bat
```

- Le script se connecte au Pi en ssh, lance `mariadb-dump`, compresse le résultat et le copie
  dans `sql\AAAAMMJJ_logger_dump.sql.gz` sur le PC.
- Une copie reste aussi sur le Pi dans `~/projets_jo/logger/sql/`.
- Il demande les mots de passe dans cet ordre : ssh, root de MariaDB, puis ssh une deuxième fois
  pour la copie.

### 2.2 Charger le dump dans la base locale

```
.\copie_locale_db.bat
```

Le script :

1. trouve le client `mysql.exe` ou `mariadb.exe` ;
2. prend le dump le plus récent de `sql\` (nom `AAAAMMJJ_logger_dump.sql` ou `.sql.gz`) ;
3. vérifie la place libre sur le disque (environ 1 Go nécessaire) ;
4. supprime la base `logger` **du PC seulement**, puis la recrée depuis le dump, sans journal
   binaire (environ 1 min 30) ;
5. crée la table `tmonitor_curves` si le fichier `utils\mysql\create_tmonitor_curves.sql` existe ;
6. crée l'utilisateur local `monitor_local` et écrit `logger_config_local.ini`.

Il ne demande que le mot de passe root de MariaDB sur le PC.

Option : `.\copie_locale_db.bat -Dump sql\20250224_logger_dump.sql` charge un dump précis.

### 2.3 Lancer monitor sur la copie locale

```
.\monitor_local.bat
```

Ce fichier utilise le Python de l'environnement virtuel `C:\venvs\logger\Scripts\python.exe`.
Le `python` par défaut du PC est celui de PlatformIO, qui n'a pas `tkinter`.

---

## 3. Arborescence du projet et rôle des fichiers

Dossier sur le PC : `C:\Users\jmetr\kDrive_jo\technique\_projets\logger`
Dossier sur le Pi : `~/projets_jo/logger`, partagé sur le PC comme `Y:\logger`.
Dépôt GitHub : `JOM52/logger`.

Attention : `Y:\logger` est **le dossier du Pi** et pas celui du PC. Il est inaccessible en
déplacement, et les scripts du PC (`copie_locale_db.bat`, `monitor_local.bat`…) doivent être
lancés depuis le dossier kDrive.

### 3.1 Programmes

| Fichier | Où il tourne | Rôle |
|---|---|---|
| `logger.py` | Pi, service systemd `logger.service` (environ toutes les 2 min 15 s) | Lit les capteurs DS18B20 et DS2413 et enregistre une ligne dans `tlog`. Voir [logger.md](logger.md). |
| `monitor.py` | Pi ou PC | Fenêtre graphique : valeurs actuelles et courbes des mesures. Voir [monitor.md](monitor.md). |

### 3.2 Configuration

| Fichier | Versionné (git) | Rôle |
|---|---|---|
| `logger_config.example.ini` | oui | Modèle sans mot de passe. Le copier en `logger_config.ini`. |
| `logger_config.ini` | **non** | Connexion à la base du Pi (`[database]` host, user, password, name). Lu par `logger.py` et `monitor.py`. Doit aussi exister sur le Pi. |
| `logger_config_local.ini` | **non** | Connexion à la copie locale (`host = localhost`, user `monitor_local`). Créé par `copie_locale_db.bat`, lu seulement par `monitor.py --local`. |

### 3.3 Scripts de lancement et d'outillage

| Fichier | Où | Rôle |
|---|---|---|
| `monitor.sh` | Pi | Lance `monitor.py` depuis `/home/pi/projets_jo/logger`. |
| `monitor_local.bat` | PC | Lance `monitor.py --local` avec le Python de `C:\venvs\logger`. |
| `dump_pi_db.bat` | PC | Fait le dump de la base du Pi et le copie dans `sql\` (testé le 07.12.2026). |
| `copie_locale_db.bat` | PC | Lance `utils\windows\copie_locale_db.ps1`, qui recrée la base locale depuis le dernier dump. |
| `maj_github.bat` | PC | Synchronise avec GitHub : `git add`, commit (message demandé), `pull`, `push`. |
| `maj_github.sh` | Pi | Même chose sur le Pi. |

### 3.4 Données et fichiers de travail

| Fichier ou dossier | Versionné | Rôle |
|---|---|---|
| `sql\` | non | Dumps et scripts SQL ponctuels (voir 3.5). |
| `tsensor_cache.json` | non | Copie de la table `tsensor`, écrite par `logger.py`. Elle sert quand la base est inaccessible. Sur le PC, c'est seulement une copie sans usage. |
| `tlog_tampon.jsonl` | non | Sur le Pi : mesures en attente quand la base est inaccessible (absent si tout va bien). |
| `log\`, `logs\` | non | Journaux, s'il y en a. |

### 3.5 Contenu de `sql\` (non versionné)

| Fichier | Rôle |
|---|---|
| `AAAAMMJJ_logger_dump.sql.gz` | Dumps complets de la base `logger` (par exemple `20261206_…`). Le plus récent est utilisé par `copie_locale_db.bat`. |
| `20250224_logger_dump.sql` | Ancien dump qui contient les mesures de janvier à février 2025 absentes de la base actuelle. |
| `logger_dump.sql.gz` | Dump sans date dans le nom (23.11.2026). `copie_locale_db.bat` ne le prend pas. |
| `logger_avant_import_hist.sql.gz`, `logger_apres_import_hist.sql.gz` | Sauvegardes faites avant et après l'import de l'historique 2016-2017. |
| `tlog_historique_2016_2017.sql` | Mesures 2016-2017 converties au format actuel (déjà importées sur le Pi). |
| `conversion_historique.py`, `import_historique_2016_2017.sh` | Scripts qui ont servi à cet import. |
| `import_logger_manquants.sh` | Script proposé pour réimporter les mesures manquantes de 2025 (pas lancé). |
| `analyse_logger.py` | Analyse des dumps sans les importer : nombre de lignes, dates, trous, lignes manquantes. |

### 3.6 Analyse et documentation

| Fichier ou dossier | Rôle |
|---|---|
| `analyse.ipynb`, `graphiques.ipynb` | Carnets Jupyter d'analyse et de graphiques des mesures. |
| `doc\` | Documentation : ce fichier, `monitor.md` et `logger.md`. |
| `README.md` | Présentation courte du projet. |
| `LICENSE` | Licence GPL v3. |
| `requirements.txt` | Liste des paquets Python de l'environnement, surtout Jupyter. Pour `logger.py` et `monitor.py`, seul `pymysql` est nécessaire (`tkinter` en plus pour monitor). |

### 3.7 Dossier `utils\`

| Fichier | Rôle |
|---|---|
| `utils\windows\copie_locale_db.ps1` | Script appelé par `copie_locale_db.bat` : recrée la base locale depuis le dernier dump. Il fonctionne avec MariaDB (utilisé sur le PC) et avec MySQL 8. Sous MySQL, il adapte les collations propres à MariaDB 11. |
| `utils\mysql\create_tmonitor_curves.sql` | Crée la table `tmonitor_curves` (courbes affichées au lancement de monitor). Le script peut être relancé sans risque. |

Les anciens dossiers `lib\` (bibliothèques remplacées depuis logger 2.0 et monitor 0.15),
`claude\`, `utils\tests\`, `utils\bash\` et les anciens fichiers de `doc\` ont été supprimés
volontairement le 07.12.2026, car ils ne sont plus utiles. Ils restent dans l'historique git.

### 3.8 Fichiers techniques

| Fichier ou dossier | Rôle |
|---|---|
| `.git\` | Dépôt git local. |
| `.gitignore` | Fichiers à ne pas versionner : configuration avec mots de passe, dumps, `sql\`, journaux, fichiers de travail du logger. |
| `.idea\` | Réglages PyCharm. |

---

## 4. Base de données

| Table | Contenu |
|---|---|
| `tlog` | Une ligne par mesure (actuellement environ toutes les 2 min 15 s) : `t0`…`t20` (températures, -333 = pas de mesure), `s10`, `s11`, `s20`, `s21`, `s30`, `s31` (états, -1 = pas de valeur), `time_stamp`, `id`. Données depuis le 18.11.2016, avec un trou de janvier 2025 à juin 2026. |
| `tsensor` | Capteurs : `sensor_id` (adresse 1-wire), `sensor_no` (numéro de colonne), `sensor_txt` (nom), `sensor_type` (`ds18b20` ou `ds2413`), `sensor_chanel`. |
| `tmonitor_curves` | Courbes affichées au lancement de monitor (`curve_key`, `shown` 0 ou 1). Facultative. |

---

## 5. Points incertains

Aucun au 07.12.2026 : tout a été testé sur le PC avec MariaDB 11.
