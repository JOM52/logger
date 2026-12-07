# logger.py : acquisition des mesures

*Version documentée : logger 1.0 (= 2.2.0, 06.12.2026). Voir aussi
[travail_en_local.md](travail_en_local.md).*

## 1. Rôle

`logger.py` tourne **sur le Raspberry Pi** (`192.168.1.165`), lancé par le service **systemd `logger.service`**.
Chaque lancement fait une seule mesure puis s'arrête, et systemd le relance 120 s plus tard.
Cela donne **environ une ligne toutes les 2 min 15 s** (120 s d'attente et environ 13 s de lecture
des 15 sondes).
À chaque passage, il :

1. lit les sondes de température **DS18B20** câblées sur le bus 1-wire ;
2. lit les capteurs d'état **DS2413** (pompes, PAC, boiler) ;
3. enregistre une ligne dans la table `tlog` de la base `logger` (MariaDB sur le Pi).

Il ne peut **pas** tourner sur le PC : il a besoin des capteurs dans `/sys/bus/w1/devices`. En
local, on ne travaille donc qu'avec `monitor.py` et les données déjà enregistrées.

## 2. Installation sur le Pi

- Bus 1-wire : `dtoverlay=w1-gpio` dans `/boot/config.txt` (ou `/boot/firmware/config.txt`).
- Dossier : `~/projets_jo/logger`.
- Python 3 et `pymysql`. Il n'y a ni numpy ni tkinter, ce qui lui permet de tourner en service, sans
  écran.
- `logger_config.ini` à côté de `logger.py`, avec la section `[database]`. Sans ce fichier, le
  logger s'arrête.
- Service systemd `/etc/systemd/system/logger.service` :
  ```ini
  [Unit]
  Description=Logger Jo - toutes les 5 secondes
  After=network.target

  [Service]
  Type=simple
  User=pi
  ExecStart=/usr/bin/python3 /home/pi/projets_jo/logger/logger.py
  Restart=always
  RestartSec=120

  [Install]
  WantedBy=multi-user.target
  ```
  La description « toutes les 5 secondes » est ancienne : c'est `RestartSec=120` qui fixe
  l'intervalle.
- Commandes utiles sur le Pi :
  - `systemctl status logger` : état du service ;
  - `sudo journalctl -u logger -n 40 --no-pager` : 40 dernières lignes du journal (les messages
    de logger.py y arrivent, il n'y a pas de fichier de log) ;
  - `sudo systemctl restart logger` : relancer après une modification de `logger.py` ;
  - `sudo systemctl stop logger` et `sudo systemctl start logger` : arrêter et redémarrer
    l'acquisition.

## 3. Utilisation

| Commande | Rôle |
|---|---|
| `python3 logger.py` | Une acquisition (c'est ce que fait le service à chaque lancement). |
| `python3 logger.py --nouveaux` | Mode interactif, à lancer à la main. Ajoute les DS18B20 inconnus dans une place libre de `tsensor` en demandant leur nom. Le service ne le lance jamais dans ce mode. |

## 4. Déroulement d'un passage

1. **Lecture de la configuration :** `logger_config.ini`.
2. **Connexion à la base :** 2 essais espacés de 5 s. Si le serveur est le Pi lui-même, il
   utilise `localhost`.
3. **Correspondance capteurs vers colonnes :**
   - lue dans `tsensor`, puis sauvegardée dans `tsensor_cache.json` ;
   - si la base est inaccessible, lue dans `tsensor_cache.json`.
4. **Lecture des DS18B20 :**
   - chaque sonde va dans la colonne `t<sensor_no>` ;
   - CRC faux : jusqu'à 3 essais ;
   - 85 °C (valeur parasite) : nouvel essai, puis rejet si la valeur revient ;
   - une sonde illisible donne -333 sans faire perdre les autres.
5. **Lecture des DS2413 :** 2 canaux par capteur, qui vont dans `s10`/`s11`, `s20`/`s21` et
   `s30`/`s31` (-1 si illisible).
   Actuellement 2 DS2413 sont branchés, donc `s30` et `s31` restent à -1.
6. **Enregistrement :** `INSERT INTO tlog` (le `time_stamp` est mis par le serveur).
7. **Si la base est inaccessible :** la mesure est ajoutée à `tlog_tampon.jsonl` avec son heure.
   Au prochain passage réussi, le tampon est enregistré, puis effacé. Le tampon garde au plus
   30 jours de mesures.

## 5. Fichiers utilisés

| Fichier | Rôle |
|---|---|
| `logger_config.ini` | Connexion à la base (non versionné). |
| `tsensor_cache.json` | Copie de `tsensor` (non versionnée). |
| `tlog_tampon.jsonl` | Mesures en attente (non versionné, absent si tout va bien). |
| `/sys/bus/w1/devices/28-*` | Sondes DS18B20. |
| `/sys/bus/w1/devices/3a-*` | Capteurs DS2413. |

## 6. Tables

| Table | Utilisation par logger |
|---|---|
| `tlog` | Écriture d'une ligne par passage (environ toutes les 2 min 15 s) : `t0`…`t20`, `s10`…`s31`. |
| `tsensor` | Lecture (`sensor_id`, `sensor_no`, `sensor_txt`, `sensor_type`, `sensor_chanel`). Écriture seulement avec `--nouveaux`. |

### Colonne `time_stamp` de `tlog`

Définition : `timestamp NOT NULL DEFAULT current_timestamp() ON UPDATE current_timestamp()`.

- Pour une mesure normale, `logger.py` ne donne pas l'heure : c'est le serveur qui la met.
- Pour les mesures du tampon, le script donne l'heure d'acquisition explicitement.
- **Attention :** à cause de `ON UPDATE`, tout `UPDATE` sur une ligne de `tlog` remplace son
  `time_stamp` par l'heure actuelle. Il faut toujours ajouter `time_stamp = time_stamp` :
  ```sql
  UPDATE tlog SET t5 = -333, time_stamp = time_stamp WHERE id = 123;
  ```
- **Les programmes du projet ne sont pas concernés** (vérifié le 07.12.2026) :
  - `logger.py` ne fait que des `INSERT` dans `tlog` ;
  - son seul `UPDATE` porte sur `tsensor`, en mode `--nouveaux` ;
  - `monitor.py` n'écrit que dans `tmonitor_curves` (*Save as startup*).

  Le piège ne concerne donc que les corrections faites à la main ou par un script
  (par exemple un import ou un nettoyage de mesures). L'en-tête de `logger.py` le rappelle aussi.
- Les autres colonnes : `t0`…`t20` en `double NOT NULL`, `s10`…`s31` en `tinyint` (NULL
  possible), `id` en auto-incrément.

`t15` et `t16` restent à -333, sauf si un DS18B20 câblé leur est attribué dans `tsensor`. Les
capteurs sans fil (base `mqtt`) ne sont plus utilisés depuis la version 2.1.0.

## 7. Structure du code

| Fonction | Rôle |
|---|---|
| `load_config()` | Lit `logger_config.ini`. |
| `db_host()`, `connect()` | Choix de `localhost` ou de l'IP, connexion avec essais. |
| `ds18b20_devices()`, `ds2413_devices()` | Liste des capteurs présents. |
| `read_ds18b20()`, `read_ds2413()` | Lecture d'un capteur avec gestion des erreurs. |
| `load_sensor_map()`, `load_sensor_cache()` | Correspondance capteurs vers colonnes, depuis `tsensor` ou sa copie. |
| `buffer_append()`, `buffer_read()` | Tampon local quand la base est absente. |
| `acquire()` | Lit tous les capteurs, renvoie les listes de températures et d'états. |
| `save()`, `save_buffered()` | `INSERT` dans `tlog`. |
| `register_new_sensors()` | Mode `--nouveaux`. |
| `main()` | Enchaînement d'un passage. |

Dépendances : bibliothèque standard et `pymysql`. Les modules de `lib\` ne sont plus utilisés
depuis la version 2.0.0.

## 8. Points incertains

Aucun au 07.12.2026.
