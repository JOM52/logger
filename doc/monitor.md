# monitor.py : affichage des mesures

*Version documentée : monitor 1.7 (06.12.2026). Voir aussi [travail_en_local.md](travail_en_local.md).*

## 1. Rôle

`monitor.py` ouvre une fenêtre graphique (tkinter) qui montre :

- en haut, les dernières valeurs mesurées (salon, bureau, extérieur…) ;
- en dessous, le graphique des températures et des états (pompes, PAC, boiler) lus dans la
  table `tlog` de la base `logger`.

Il ne fait que **lire** la base. La seule exception est le menu *Curves > Save as startup*, qui
écrit dans `tmonitor_curves`.

## 2. Lancement

| Situation | Commande | Base lue |
|---|---|---|
| Sur le Pi | `./monitor.sh` ou `python3 monitor.py` | base du Pi (`localhost`, détecté automatiquement) |
| Sur le PC, à la maison | `C:\venvs\logger\Scripts\python.exe monitor.py` | base du Pi `192.168.1.165` |
| Sur le PC, sans Pi | `monitor_local.bat` (= `monitor.py --local`) | copie locale sur le PC |

### Configuration

- **Sans option :** lit `logger_config.ini` à côté de `monitor.py`, sinon
  `~/.config/logger/logger_config.ini`.
- **Avec `--local` :** lit **seulement** `logger_config_local.ini` (créé par
  `copie_locale_db.bat`).

Section utilisée :

```ini
[database]
host = 192.168.1.165
user = pi
password = ...
name = logger
```

S'il manque le fichier, un message indique quoi faire et le programme s'arrête. Il s'arrête aussi
si la base est inaccessible au démarrage.

### Python nécessaire

Python 3 avec `tkinter` et `pymysql`. Sur le PC : `C:\venvs\logger`.

## 3. Fonctionnement

- **Au démarrage :** lit les mesures de la période choisie (par défaut 2 jours), **en partant de
  la dernière mesure de la base** et pas de l'heure actuelle. Avec une copie locale, on voit donc
  toujours les derniers jours du dump.
- **Toutes les 60 s :** lit les nouvelles mesures (`id` plus grand que le dernier lu) et
  redessine. Avec la copie locale, il n'y a jamais de nouvelles mesures.
- **Si la base devient inaccessible pendant le suivi :** la fenêtre ne se fige pas, et un
  nouvel essai a lieu à la passe suivante.
- **Courbes au démarrage :** lues dans la table `tmonitor_curves` (colonne `shown`). Si la table
  n'existe pas, les valeurs par défaut du programme sont utilisées.

## 4. Menus

| Menu | Rôle |
|---|---|
| **File > Exit** | Quitter. |
| **X-axis** | Période affichée : 6 h, 12 h, 1 jour … 1 an. **All data** affiche toute la base, depuis 2016, en moyennes d'environ 1 point par pixel. Dans ce mode, il n'y a pas de rafraîchissement, et un zoom à la souris recharge la période depuis la base : toutes les mesures si elle fait au plus 3 mois, sinon des moyennes plus fines. |
| **Curves** | Afficher ou masquer chaque courbe. *Toggle* agit sur un groupe (températures, PAC, home, boiler, états). *All* et *Zero* affichent ou masquent tout. **Save as startup** enregistre les courbes affichées dans `tmonitor_curves` (il faut les droits INSERT et UPDATE). |
| **Mesures** | Ce qu'affiche le curseur (temps, température, étiquette). *Zoom x* et *Zoom y* fixent l'échelle à la main. *No Zoom* et *No cursors* les annulent. |
| **Sensors > DS18B20…** | Liste des capteurs de `tsensor` avec leur désignation. |
| **Help** | Aide sur la souris et version. |

## 5. Souris sur le graphique

| Action | Effet |
|---|---|
| Glisser avec le bouton gauche | Zoom sur la zone. Un rectangle plat zoome seulement en temps, un rectangle haut zoome aussi en température. |
| Clic gauche à gauche ou à droite du graphique | Défile d'une mesure. |
| Clic droit (et glisser) | Place un curseur vertical sur la mesure la plus proche. L'écart de temps entre curseurs voisins est affiché. |
| Clic droit sur un curseur | Supprime ce curseur. |
| Clic du milieu | Supprime les zooms et les curseurs. |
| Survol | Valeur et nom de la courbe sous la souris. |

## 6. Colonnes de `tlog` affichées

| Colonne | Désignation | Colonne | Désignation |
|---|---|---|---|
| t0 | from PAC | t10 | in boiler |
| t1 | to PAC | t11 | from boiler |
| t2 | from accu | t12 | salon |
| t3 | on bypass | t13 | bureau |
| t4 | to home | t14 | extérieur |
| t5 | from home rez | s10 | pompe boiler |
| t6 | from home 1er | s11 | pompe home |
| t7 | from home | s20 | PAC on/off |
| t8 | from bypass | s21 | boiler on/off |
| t9 | to boiler | | |

Courbes calculées : *PAC from-to* (t0 - t1), *Home from-to* (t4 - t7), *Boiler from-to*
(t11 - t9).

Valeurs spéciales : -333 = pas de mesure de température, -1 = pas de valeur d'état.

## 7. Structure du code

| Élément | Rôle |
|---|---|
| `class Mysql` | Accès à la base. Lecture de la configuration (`config()`), connexion persistante en autocommit, requêtes paramétrées (`get_temp_for_graph`, `get_temp_to_complete_graph`, `get_all_temp_for_graph`, `get_temp_between`, `get_time_range`, `get_curves_at_start`, `save_curves_at_start`, `get_ds18b20_sensors`, `get_last_values`). |
| `class Main` | Fenêtre : menus (`__init__`), lecture et dessin (`refresh_data_and_display`, `refresh_display`), zooms, curseurs, gestion de la souris (`on_left_*`, `on_right_*`, `on_middle_press`), redimensionnement, fenêtres Sensors, Help et About. |
| `if __name__ == '__main__'` | Crée la fenêtre et lance la boucle tkinter. |

Dépendances : bibliothèque standard et `pymysql` seulement. `lib\mysql_lib_logger.py` n'est plus
utilisé depuis la version 0.15.

## 8. Points incertains

Aucun au 07.12.2026. La période par défaut (2 jours) et le fonctionnement sur le PC avec la copie
locale (MariaDB 11) ont été vérifiés à l'écran.
