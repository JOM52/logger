#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
monitor.py
Joseph Metrailler, 2019-2026

Affiche en temps réel et en graphique les températures de la maison enregistrées
par logger.py dans la table tlog de la base MariaDB « logger » (sur le Raspberry Pi).

Configuration : logger_config.ini, section [database] (host, user, password, name),
                voir logger_config.example.ini.
Tables lues   : tlog (mesures), tsensor (capteurs DS18B20),
                tmonitor_curves (courbes affichées au lancement, facultative).
Lancement     : python monitor.py
                python monitor.py --local  -> copie locale de la base sur le PC (logger_config_local.ini,
                créé par copie_locale_db.bat à partir du dernier dump du dossier sql)

Historique :
06.12.2026 version 1.7  : option --local : lit logger_config_local.ini (copie locale de la base sur le PC)
06.12.2026 version 1.6  : commentaires mis à jour, docstrings pour toutes les classes et fonctions
06.12.2026 version 1.5  : menu Data sce supprimé, le serveur de la base est celui de logger_config.ini ([database] host)
06.12.2026 version 1.4  : menu Data sce -> seulement 192.168.1.165 (109, 110 et 143 supprimés)
06.12.2026 version 1.3  : menu Curves -> "Save as startup" enregistre les courbes affichées dans tmonitor_curves
06.12.2026 version 1.2  : courbes affichées au lancement lues dans la table tmonitor_curves (si elle existe)
06.12.2026 version 1.1  : fenêtre adaptée à l'écran : ouverte en plein écran (maximisée), plus de limite à 1920x1080,
                          textes et graphique proportionnels à la taille de la fenêtre aussi sur les grands écrans
06.12.2026 version 1.0  : version stable (contenu = 0.26 ci-dessous)
06.12.2026 version 0.26 : identifiants de la base lus dans logger_config.ini (non versionné) ;
                          un seul rafraîchissement programmé à la fois (plus de boucles en double) ;
                          base inaccessible pendant le suivi -> la fenêtre ne se fige plus, nouvel essai à la passe suivante ;
                          une erreur pendant un rafraîchissement n'arrête plus le suivi
06.12.2026 version 0.25 : en mode All data, le zoom souris recharge les mesures de la période (détail complet jusqu'à 3 mois)
06.12.2026 version 0.24 : menu X-axis -> "All data" affiche toute la période de la db (moyennes par intervalle)
02.12.2026 version 0.23 : menu Sensors -> liste des DS18B20 détectés avec leur désignation (table tsensor)
30.11.2026 version 0.22 : courbe sous la souris reconnue aussi en zoom (interpolation)
30.11.2026 version 0.21 : plus de ping(reconnect=True) (obsolète dans PyMySQL)
30.11.2026 version 0.20 : graphique et textes adaptés dynamiquement à la taille de la fenêtre
29.11.2026 version 0.19 : zoom souris (rectangle) et curseurs verticaux revus, aide
29.11.2026 version 0.18 : menu Mesures -> Étiquette active/désactive le nom de la courbe
29.11.2026 version 0.17 : nom de la courbe affiché sous le curseur de la souris
29.11.2026 version 0.16 : courbes placées selon l'heure des mesures -> dates justes même avec des trous
29.11.2026 version 0.15 : ne dépend plus de lib/mysql_lib_logger (classe Mysql intégrée ci-dessous),
                          bibliothèque standard + pymysql, requêtes paramétrées, connexion persistante
"""
import configparser
import socket
import traceback
from bisect import bisect_left, bisect_right
import sys
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import *
from tkinter import messagebox
from tkinter import ttk
import re
from pathlib import Path

from datetime import datetime, timedelta
from math import *

import pymysql


class Mysql:
    """Accès à la base « logger » : tables tlog, tsensor et tmonitor_curves.

    Une connexion persistante (autocommit), requêtes paramétrées. Remplace lib/mysql_lib_logger.py.
    Les lignes de mesures ont l'ordre de colonnes COLS (voir la docstring de Main).
    """

    LOCAL = "--local" in sys.argv[1:]   # python monitor.py --local : copie locale de la base (PC)
    CONFIG_FILES = ([Path(__file__).resolve().parent / "logger_config_local.ini"] if LOCAL else
                    [Path(__file__).resolve().parent / "logger_config.ini",
                     Path.home() / ".config" / "logger" / "logger_config.ini"])
    _cfg = None

    @classmethod
    def config(cls):
        """[database] host, user, password, name de logger_config.ini (voir logger_config.example.ini)."""
        if cls._cfg is None:
            cp = configparser.ConfigParser()
            if not cp.read(cls.CONFIG_FILES, encoding="utf-8") or not cp.has_section("database"):
                msg = ("Fichier de configuration introuvable ou incomplet :\n"
                       + "\n".join(map(str, cls.CONFIG_FILES))
                       + ("\n\nLancer d'abord copie_locale_db.bat pour créer la copie locale de la base."
                          if cls.LOCAL else
                          "\n\nCopier logger_config.example.ini en logger_config.ini et y mettre le mot de passe."))
                print(msg)
                messagebox.showerror("Configuration", msg)
                sys.exit(1)
            db = cp["database"]
            cls._cfg = {"host": db.get("host", "192.168.1.165"), "user": db.get("user", "pi"),
                        "password": db.get("password", ""), "name": db.get("name", "logger")}
        return cls._cfg

    COLS = ("t0, t1, t2, t3, t4, t5, t6, t7, t8, t9, t10, t11, t12, t13, t14, "
            "s10, s11, s20, s21, time_stamp, id")

    def __init__(self, ip_db_server):
        """Ouvre la connexion à la base (paramètres de logger_config.ini). Arrête le programme si la base est inaccessible."""
        cfg = self.config()
        self.DB_USER, self.DB_PASSWORD, self.DB_NAME = cfg["user"], cfg["password"], cfg["name"]
        self.server_ip = ip_db_server
        self.con = None
        try:
            self._connect()
        except pymysql.MySQLError as e:
            msg = f"Base de données {self.DB_NAME} sur {self.server_ip} inaccessible :\n{e}\n\nLe programme va s'arrêter"
            print(msg)
            messagebox.showerror("Mysql ERROR", msg)
            sys.exit(1)

    def _host(self):
        """'localhost' si le moniteur tourne sur le Pi qui héberge MySQL."""
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((self.server_ip, 80))      # UDP : aucun paquet envoyé
                local_ip = s.getsockname()[0]
        except OSError:
            return self.server_ip
        return "localhost" if local_ip == self.server_ip else self.server_ip

    def _connect(self):
        # autocommit=True : sinon une connexion persistante ne voit pas les nouvelles mesures
        """Ouvre une nouvelle connexion PyMySQL (autocommit, délai de connexion 10 s)."""
        self.con = pymysql.connect(host=self._host(), user=self.DB_USER, password=self.DB_PASSWORD,
                                   database=self.DB_NAME, connect_timeout=10, autocommit=True)

    def _query(self, sql, params=(), retries=3, delay=5, fatal=True):
        """Exécute un SELECT. Après retries échecs : arrêt du programme si fatal, sinon renvoie None."""
        attempt = 0
        while True:
            attempt += 1
            try:
                if self.con is None:
                    self._connect()
                with self.con.cursor() as cur:
                    cur.execute(sql, params)
                    return cur.fetchall()
            except pymysql.MySQLError as e:
                self.con = None
                print(f"{datetime.now():%d-%m-%Y %H:%M:%S} -> problème de connexion à la db (essai {attempt}) : {e}")
                if retries is not None and attempt >= retries:
                    if not fatal:
                        return None
                    messagebox.showerror("DB ERROR", f"{e}\n\nLe programme va s'arrêter")
                    sys.exit(1)
                if attempt > 1:          # 1er échec (connexion coupée) : reconnexion immédiate
                    time.sleep(delay)

    def get_first_mesured_temperature(self):
        """Premier enregistrement de tlog selon l'id : (time_stamp, t12, t13, t14).

        Attention : l'historique 2016-2017 importé après coup a des id plus grands ;
        la vraie première date est donnée par get_time_range().
        """
        return self._query("SELECT time_stamp, t12, t13, t14 FROM tlog ORDER BY id ASC LIMIT 1")[0]

    def get_last_mesured_temperature(self):
        """Dernier enregistrement de tlog selon l'id : (time_stamp, t12, t13, t14)."""
        return self._query("SELECT time_stamp, t12, t13, t14 FROM tlog ORDER BY id DESC LIMIT 1")[0]

    def get_temp_for_graph(self, nbre_hours_on_graph):
        """Mesures des nbre_hours_on_graph dernières heures (colonnes COLS), triées par id."""
        time_end = self.get_last_mesured_temperature()[0]
        time_begin = time_end - timedelta(hours=nbre_hours_on_graph)
        return self._query(f"SELECT {self.COLS} FROM tlog WHERE time_stamp BETWEEN %s AND %s ORDER BY id",
                           (time_begin, time_end))

    def get_temp_to_complete_graph(self, last_id):
        """Nouvelles mesures ; None si la base est inaccessible (sans bloquer la fenêtre : nouvel essai
        à la passe suivante)."""
        return self._query(f"SELECT {self.COLS} FROM tlog WHERE id > %s ORDER BY id", (last_id,),
                           retries=2, fatal=False)

    def get_time_range(self):
        """Première et dernière date de mesure de tlog (selon time_stamp, pas selon l'id :
        l'historique 2016-2017 importé après coup a des id plus grands que les mesures récentes)."""
        return self._query("SELECT MIN(time_stamp), MAX(time_stamp) FROM tlog")[0]

    def get_temp_between(self, time_begin, time_end):
        """Toutes les mesures entre deux dates, triées par date (même format que get_all_temp_for_graph :
        listes, -1 pour les états absents (NULL), id remplacé par le numéro de ligne)."""
        rows = []
        for i, r in enumerate(self._query(f"SELECT {self.COLS} FROM tlog WHERE time_stamp BETWEEN %s AND %s "
                                          "ORDER BY time_stamp", (time_begin, time_end))):
            t = [-333 if v is None else v for v in r[0:15]]
            st = [-1 if v is None else v for v in r[15:19]]
            rows.append(t + st + [r[19], i])
        return rows

    def get_all_temp_for_graph(self, nbre_points, time_begin=None, time_end=None):
        """Toute la table tlog réduite à environ nbre_points lignes (une par intervalle de temps).
        Températures = moyenne de l'intervalle (sans les -333), pompes = part du temps en marche (0..1),
        PAC et chaudière on/off = arrondi de la moyenne (0 ou 1). Même ordre de colonnes que COLS ;
        l'id renvoyé est remplacé par le numéro de ligne (les lignes sont triées par date).
        Sans dates : toute la table. Renvoie (lignes, première date, dernière date)."""
        if time_begin is None:
            t_first, t_last = self.get_time_range()
        else:
            t_first, t_last = time_begin, time_end
        if t_first is None:
            return [], None, None
        span = max((t_last - t_first).total_seconds(), 1)
        bucket = max(60, int(span / max(nbre_points, 1)))   # secondes par point
        temps = ", ".join(f"AVG(NULLIF(t{i}, -333)) + 0E0" for i in range(15))
        sql = (f"SELECT {temps}, "
               "AVG(NULLIF(s10, -1)) + 0E0, AVG(NULLIF(s11, -1)) + 0E0, "
               "ROUND(AVG(NULLIF(s20, -1)) + 0E0), ROUND(AVG(NULLIF(s21, -1)) + 0E0), "
               "MIN(time_stamp) AS ts "
               "FROM tlog WHERE time_stamp BETWEEN %s AND %s "
               "GROUP BY FLOOR(TIMESTAMPDIFF(SECOND, %s, time_stamp) / %s) ORDER BY ts")
        rows = []
        for i, r in enumerate(self._query(sql, (t_first, t_last, t_first, bucket))):
            t = [-333 if v is None else float(v) for v in r[0:15]]
            st = [-1 if v is None else float(v) for v in r[15:19]]
            rows.append(t + st + [r[19], i])
        return rows, t_first, t_last

    def get_curves_at_start(self):
        """v1.2 : {curve_key: shown} de la table tmonitor_curves ; {} si la table n'existe pas ou est illisible."""
        rows = self._query("SELECT curve_key, shown FROM tmonitor_curves", retries=1, fatal=False)
        return {k: bool(v) for k, v in rows} if rows else {}

    def save_curves_at_start(self, curves):
        """v1.3 : curves = [(curve_key, curve_txt, sort_no, shown), ...] -> tmonitor_curves.
        Crée les lignes manquantes. Renvoie None si OK, sinon le message d'erreur (pas d'arrêt du programme)."""
        sql = ("INSERT INTO tmonitor_curves (curve_key, curve_txt, sort_no, shown) VALUES (%s, %s, %s, %s) "
               "ON DUPLICATE KEY UPDATE shown = VALUES(shown)")
        try:
            if self.con is None:
                self._connect()
            with self.con.cursor() as cur:
                cur.executemany(sql, curves)
            return None
        except pymysql.MySQLError as e:
            self.con = None
            return str(e)

    def get_ds18b20_sensors(self):
        """Capteurs DS18B20 de tsensor : [(sensor_id, sensor_field, sensor_txt), ...]."""
        return self._query("SELECT sensor_id, sensor_field, sensor_txt FROM tsensor "
                           "WHERE sensor_type='ds18b20' ORDER BY sensor_no")

    def get_last_values(self, fields):
        """Dernière mesure de tlog pour les champs donnés -> (time_stamp, {champ: valeur})."""
        fields = [f for f in fields if re.fullmatch(r"t\d{1,2}", f)]   # noms de colonnes sûrs
        if not fields:
            return None, {}
        try:
            row = self._query(f"SELECT time_stamp, {', '.join(fields)} FROM tlog ORDER BY id DESC LIMIT 1")
        except Exception:
            return None, {}
        if not row:
            return None, {}
        return row[0][0], dict(zip(fields, row[0][1:]))


class Main:
    
    """ Fenêtre principale : afficheurs des températures actuelles, menus et graphique des
        températures enregistrées dans la base « logger » (serveur indiqué dans logger_config.ini).
        Rafraîchie toutes les 60 s avec les nouvelles mesures.
        ------------------------------------------------------------
        index : dans data_from_db et data_for_graph
        field name : nom du champ dans la base de donnée
        ------------------------------------------------------------
        index   field name  designation
        0       t0          from pac
        1       t1          to pac
        2       t2          from accu
        3       t3          on bypass
        4       t4          to home
        5       t5          from home rez
        6       t6          from home 1er
        7       t7          from home
        8       t8          from bypass
        9       t9          to boiler
        10      t10         in boiler
        11      t11         from boiler
        12      t12         salon
        13      t13         bureau
        14      t14         exterieur
        15      s10         pump boiler
        16      s11         pump home
        17      s20         pac on-off
        18      s21         boiler on-off
        19      time_stamp  date et heure acquisition
        20      id          id du record (en mode All data : numéro de ligne)
        ------------------------------------------------------------
        -333 = pas de mesure pour une température, -1 = pas de valeur pour un état
        
    10.08.2020 version 0.13 : refresh_data_and_display() -> corrigé date de début si date de début désirée plus petite que date 1er enregistrement db
    13.08.2020 version 0.14 : monitor.py et mysql_lib_logger.py -> supprimé les prints inutiles
                                
    """
    
    def __init__(self, tk_root):

        # informations de version (menu Help > About)
        """Crée la fenêtre, les afficheurs, les menus et le canvas, puis lit les données et dessine le graphique."""
        self.VERSION_NAME = "Monitor" 
        self.VERSION_NO = "1.7" 
        self.VERSION_DATE = "06.12.2026"
        self.VERSION_DESCRIPTION = "Toutes les fonctionnalités sont implémentées"
        self.VERSION_STATUS = "stable"
        self.VERSION_AUTEUR = "Joseph metrailler"
        
        self.debug = False
        
        # variables de controle
        self._job = None
        self.t_pause = 60000 # 60 secondes 
        self.n_passe = 0
        # durée de la dernière passe (initialisée à 0 s)
        self.t_elapsed = datetime.now() - datetime.now() 

        # variables de dimensions ecran
        # v1.1 : 1920x1080 n'est plus une limite, seulement la taille de référence pour l'échelle des textes
        self.max_width = 1920
        self.max_height = 1080
        screen_width = tk_root.winfo_screenwidth()  
        screen_height = tk_root.winfo_screenheight()  
        self.win_width_th = screen_width
        self.win_height_th = screen_height


        # taille de la fenêtre « restaurée » : 90 % de l'écran
        win_reduction_factor = 0.9
        self.win_width =  int(self.win_width_th * win_reduction_factor)
        self.win_height = int(self.win_height_th * win_reduction_factor)

        self.win_pos_x = (self.win_width_th - self.win_width) / 2
        self.win_pos_y = (self.win_height_th - self.win_height) / 20
        print("win size :" , self.win_width, "x", self.win_height)
        
        # fenêtre principale
        self.tk_root = tk_root
        self.tk_root.geometry("%dx%d+%d+%d" % (self.win_width, self.win_height, self.win_pos_x, self.win_pos_y))
        # v1.1 : ouvrir la fenêtre maximisée (taille de l'écran moins la barre des tâches) ;
        #        la taille ci-dessus (90 % de l'écran) sert quand on la « restaure »
        self.maximize_window()
        self.tk_root.configure(background='grey95')
        
        
        self.ip_db_server = Mysql.config()["host"]   # serveur de la base : logger_config.ini
        self.mysql_logger = Mysql(self.ip_db_server)

        # période affichée au lancement : 2 jours
        self.NBRE_DAYS_ON_GRAPH = 48/24
        self.nbre_hours_on_graph = self.NBRE_DAYS_ON_GRAPH * 24
        
        # entrée cochée dans le menu X-axis (valeur du radiobutton)
        self.nbre_days_on_display = IntVar(self.tk_root)
        if self.NBRE_DAYS_ON_GRAPH == 0.25: self.nbre_days_on_display.set(0)
        elif self.NBRE_DAYS_ON_GRAPH == 0.5: self.nbre_days_on_display.set(1)
        elif self.NBRE_DAYS_ON_GRAPH == 1: self.nbre_days_on_display.set(2)
        elif self.NBRE_DAYS_ON_GRAPH == 2: self.nbre_days_on_display.set(3)
        elif self.NBRE_DAYS_ON_GRAPH == 4: self.nbre_days_on_display.set(4)
        elif self.NBRE_DAYS_ON_GRAPH == 7: self.nbre_days_on_display.set(5)
        elif self.NBRE_DAYS_ON_GRAPH == 14: self.nbre_days_on_display.set(6)
        elif self.NBRE_DAYS_ON_GRAPH == 30: self.nbre_days_on_display.set(7)
        elif self.NBRE_DAYS_ON_GRAPH == 90: self.nbre_days_on_display.set(8)
        elif self.NBRE_DAYS_ON_GRAPH == 365: self.nbre_days_on_display.set(9)
        else: self.nbre_days_on_display.set(2)

        self.TRACE_WIDTH = 2

        # variables des cases à cocher du menu Curves (1 = courbe affichée)
        # afficheurs
        self.display_trace_salon = IntVar(self.tk_root)
        self.display_trace_bureau = IntVar(self.tk_root)
        self.display_trace_ext = IntVar(self.tk_root)
        
        # PAC
        self.display_trace_from_pac = IntVar(self.tk_root)
        self.display_trace_from_accu = IntVar(self.tk_root)
        self.display_trace_to_pac = IntVar(self.tk_root)
        self.display_trace_pac_ft = IntVar(self.tk_root)
        
        # Home
        self.display_trace_on_bypass = IntVar(self.tk_root)
        self.display_trace_from_home = IntVar(self.tk_root)
        self.display_trace_from_home_rez = IntVar(self.tk_root)
        self.display_trace_from_home_1er = IntVar(self.tk_root)
        self.display_trace_to_home = IntVar(self.tk_root)
        self.display_trace_from_bypass = IntVar(self.tk_root)
        self.display_trace_home_ft = IntVar(self.tk_root)
        
        # Boiler
        self.display_trace_from_boiler = IntVar(self.tk_root)
        self.display_trace_to_boiler = IntVar(self.tk_root)
        self.display_trace_in_boiler = IntVar(self.tk_root)
        self.display_trace_boiler_ft = IntVar(self.tk_root)
        
        # states pac et boiler
        self.display_trace_pump_boiler = IntVar(self.tk_root)
        self.display_trace_pump_home = IntVar(self.tk_root)
        self.display_trace_boiler_on = IntVar(self.tk_root)
        self.display_trace_pac_on = IntVar(self.tk_root)
        self.pixels_heigt_for_states = 25

        # affichages des valeurs sur le curseur de la souris
        self.display_valeur_x = IntVar(self.tk_root)
        self.display_valeur_y = IntVar(self.tk_root)
        self.display_valeur_nom = IntVar(self.tk_root)   # étiquette : nom de la courbe sous le curseur
        

        # valeurs par défaut des courbes affichées au lancement
        # afficheurs
        self.display_trace_salon.set(True)
        self.display_trace_bureau.set(True)
        self.display_trace_ext.set(True)
        
        # PAC
        self.display_trace_from_pac.set(False)
        self.display_trace_from_accu.set(False)
        self.display_trace_to_pac.set(False)
        self.display_trace_pac_ft.set(False)
        
        # Home
        self.display_trace_on_bypass.set(False)
        self.display_trace_from_home.set(False)
        self.display_trace_from_home_rez.set(False)
        self.display_trace_from_home_1er.set(False)
        self.display_trace_to_home.set(False)
        self.display_trace_from_bypass.set(False)
        self.display_trace_home_ft.set(False)
        
        # Boiler
        self.display_trace_from_boiler.set(False)
        self.display_trace_to_boiler.set(False)
        self.display_trace_in_boiler.set(False)
        self.display_trace_boiler_ft.set(False)
        
        # states PAC et boiler
        self.display_trace_pump_boiler.set(True)
        self.display_trace_pump_home.set(True)
        self.display_trace_boiler_on.set(True)
        self.display_trace_pac_on.set(True)
        
        # v1.2 : les valeurs ci-dessus sont remplacées par celles de la table tmonitor_curves (si elle existe)
        for key, shown in self.mysql_logger.get_curves_at_start().items():
            var = getattr(self, "display_trace_" + str(key), None)
            if isinstance(var, IntVar):
                var.set(shown)
            else:
                print("tmonitor_curves : courbe inconnue", key)

        # valeurs sur curseur souris
        self.display_valeur_x.set(False)
        self.display_valeur_y.set(True)
        self.display_valeur_nom.set(True)
        self.mouse_info = None # pour placer le texte sur le curseur de la sourtis
        
        # dernière position de la souris
        self.mouse_x = 0
        self.mouse_y = 0
        
        # défilement avec la souris (clic à gauche / à droite du graphique)
        self.mouse_events_x = [] # liste des dot lines utiles pendant la création
        self.mouse_cursors_x = [] # liste des dot lines verticales placées
        self.mouse_pos_cursors_x = [] # liste de la position des dot lines verticales
        self.old_date_start = datetime.now() # utiliser pour vérifier que la souris a bougé
        self.mouse_scroll_left = False
        self.mouse_scroll_right = False
        
        # variables pour les zooms et les curseurs
        self.zoom_active = False # zoom en temps actif (le suivi des nouvelles mesures est suspendu)
        self.zoom_y_active = False   # échelle y fixée par un zoom (sinon automatique)
        self.zoom_t_end = None       # fin de l'axe des temps pendant un zoom x
        self.cursor_times = []       # curseurs verticaux (timestamps), v0.19
        self.drag_start = None       # début du rectangle de zoom (bouton gauche)
        self.right_mode = None       # 'new' pendant le placement d'un curseur (bouton droit)
        
        # anciennes variables de sélection de zone (avant v0.19)
        self.select_area_x1 = 0
        self.select_area_x2 = 0
        self.select_area_y1 = 0
        self.select_area_y2 = 0
        # utilisé pendant la sélection de la zone
        self.added_rectangle = []
        # données affichées : mesures dont l'id est entre id_first_displayed_record et id_last_displayed_record
        self.data_for_graph = []
        self.id_first_displayed_record = 0
        self.id_last_displayed_record = 0
        self.nbre_records_in_data_from_db = 0
        # v0.24 : menu X-axis -> All data (toute la db, données moyennées, pas de mise à jour continue)
        self.all_data_mode = False
        # axe des y curseurs
        self.mouse_events_y = [] # liste des dot lines utiles pendant la création
        self.mouse_cursors_y = [] # liste des dot lines horizontales placées
        self.mouse_pos_cursors_y = [] # liste de la position des dot lines horizontales

        # variables de dimensions
        self.graduation_step = 2
        # v0.20 : facteur d'échelle et dimensions du graphique recalculés quand la fenêtre change de taille
        self.scale = min(self.win_width / self.max_width, self.win_height / self.max_height)
        self.cnv_w, self.cnv_h = self.win_width, int(self.win_height * 0.8)
        self._resize_job = None
        self.update_plot_geometry()
        
        # variables pour les échelles x et y
        self.echelle_x_min = 0
        self.echelle_x_max = 0
        self.echelle_y_min = 0
        self.echelle_y_max = 0

        # pad x et y pour les afficheurs
        self.padx = 20
        self.pady = 0

        # Polices 
        # polices "vivantes" : changer leur taille met à jour tous les textes qui les utilisent
        self.font_bases = []
        def scaled_font(base_size):
            """Police Helvetica dont la taille suit l'échelle de la fenêtre."""
            f = tkfont.Font(self.tk_root, family="Helvetica", size=max(8, int(base_size * self.scale)))
            self.font_bases.append((f, base_size))
            return f
        self.FONT_LABEL = scaled_font(13)
        self.FONT_TEXT = scaled_font(26)
        self.FONT_TEXT_MEDIUM = scaled_font(12)
        self.FONT_TEXT_SMALL = scaled_font(10)
        self.FONT_TEMP = scaled_font(70)
        self.FONT_MENU = tkfont.Font(self.tk_root, family="Helvetica", size=max(8, int(13 * self.scale)))  # menus : taille fixe

        # afficheurs
        self.COLOR_SALON = self.color_from_rgb((199, 77, 127))
        self.COLOR_BUREAU = self.color_from_rgb((106, 150, 193))
        self.COLOR_EXT = self.color_from_rgb((32, 110, 224))
        self.COLOR_PAC_VAL = self.color_from_rgb((199, 84, 29))
        # pac
        self.COLOR_FROM_PAC = self.color_from_rgb((190, 118, 112))
        self.COLOR_TO_PAC = self.color_from_rgb((207, 15, 110))
        self.COLOR_FROM_ACCU = self.color_from_rgb((19, 36, 161))
        self.COLOR_ON_BYPASS = self.color_from_rgb((199, 155, 117))
        self.COLOR_FT_PAC = self.color_from_rgb((210, 165, 0))
        # home
        self.COLOR_TO_HOME = self.color_from_rgb((38, 103, 191))
        self.COLOR_FROM_REZ = self.color_from_rgb((162, 41, 10))
        self.COLOR_FROM_1ER = self.color_from_rgb((124, 165, 155))
        self.COLOR_FROM_HOME = self.color_from_rgb((0, 136, 124))
        self.COLOR_FROM_BYPASS = self.color_from_rgb((242, 18, 44))
        self.COLOR_FT_HOME = self.color_from_rgb((239, 2, 193))
        # boiler
        self.COLOR_TO_BOILER = self.color_from_rgb((251, 143, 136))
        self.COLOR_IN_BOILER = self.color_from_rgb((196, 42, 237))
        self.COLOR_FROM_BOILER = self.color_from_rgb((174, 175, 150))
        self.COLOR_FT_BOILER = self.color_from_rgb((63, 54, 80))
        # états PAC et chaudière on/off
        self.COLOR_PUMP_BOILER = self.color_from_rgb((35, 221, 253))#191, 170, 138))
        self.COLOR_PUMP_HOME = self.color_from_rgb((158, 153, 182))#168, 186, 213))
        self.COLOR_PAC_ON_OFF = self.color_from_rgb((255, 0, 0))
        self.COLOR_BOILER_ON_OFF = self.color_from_rgb((3, 55, 246))
        
        self.GRID_COLOR = "silver"
        self.RECTANGLE_COLOR = "purple"
        
        self.FG_COLOR_TEXT = "black"
        self.FG_COLOR_WAIT = "gray10"
        
        self.BG_COLOR = "grey90"#"gray80"
        self.BG_COLOR_DAYS = "grey95"
        self.BG_COLOR_PAC = "lavender"
        self.BG_COLOR_SELECTED = "red"
        self.BG_COLOR_UNUSED = "gray75"
        self.BG_COLOR_LABEL = "grey95"
        self.COLOR_BG_CANVAS = "gray90" # "azure"       
        self.CURSOR_X_COLOR = "red" # "gray25"
        self.CURSOR_Y_COLOR = "blue" # "gray50"

        # variables pour le grid de tkinter
        self.n_col = 64
        self.col_width = int(self.win_width / self.n_col)

        # 1ere ligne de la GRID : les etiquettes des afficheurs de température 
        # salon
        v_column_span = 16
        v_row = 0
        v_column = 0
        tk.Label(self.tk_root,
                 text="Salon",
                 fg = self.FG_COLOR_TEXT,
                 bg = self.BG_COLOR_LABEL,
                 font = self.FONT_TEXT,
                 padx = self.padx,
                 pady = self.pady).grid(row=v_row, column=v_column, columnspan=v_column_span)
        v_column += v_column_span
        # bureau
        tk.Label(self.tk_root,
                 text="Bureau",
                 fg = self.FG_COLOR_TEXT,
                 bg = self.BG_COLOR_LABEL,
                 font = self.FONT_TEXT,
                 padx = self.padx,
                 pady = self.pady).grid(row=v_row, column=v_column, columnspan=v_column_span)
        v_column += v_column_span
        # extérieur
        tk.Label(self.tk_root,
                 text="Extérieur",
                 fg = self.FG_COLOR_TEXT,
                 bg = self.BG_COLOR_LABEL,
                 font = self.FONT_TEXT,
                 padx = self.padx,
                 pady = self.pady).grid(row=v_row, column=v_column, columnspan=v_column_span)
        v_column += v_column_span
        # pac on-off
        tk.Label(self.tk_root,
                 text="PAC on-off",
                 fg = self.FG_COLOR_TEXT,
                 bg = self.BG_COLOR_LABEL,
                 font = self.FONT_TEXT,
                 padx = self.padx,
                 pady = self.pady).grid(row=v_row, column=v_column, columnspan=v_column_span)
        
        # 2eme ligne de la GRID : les afficheurs de température
        v_row = 1
        v_column = 0
        # Paramétrer les afficheurs de température en temps réel
        # Salon
        self.val_temp_salon = StringVar()
        tk.Label(self.tk_root,
                 textvariable=self.val_temp_salon,
                 fg = self.COLOR_SALON,
                 bg = self.BG_COLOR,
                 font = self.FONT_TEMP,
                 padx = self.padx,
                 pady = self.pady).grid(row=v_row, column=v_column, columnspan=v_column_span)
        # Bureau
        v_column += v_column_span
        self.val_temp_bureau = StringVar()
        tk.Label(self.tk_root,
                 textvariable=self.val_temp_bureau,
                 fg = self.COLOR_BUREAU,
                 bg = self.BG_COLOR,
                 font = self.FONT_TEMP,
                 padx = self.padx,
                 pady = self.pady).grid(row=v_row, column=v_column, columnspan=v_column_span)
        # Extérieur
        v_column += v_column_span
        self.val_temp_ext = StringVar()
        tk.Label(self.tk_root,
                 textvariable=self.val_temp_ext,
                 fg = self.COLOR_EXT,
                 bg = self.BG_COLOR,
                 font = self.FONT_TEMP,
                 padx = self.padx,
                 pady = self.pady).grid(row=v_row, column=v_column, columnspan=v_column_span)
        # PAC
        v_column += v_column_span
        self.val_pac = StringVar()
        tk.Label(self.tk_root,
                 textvariable=self.val_pac,
                 fg = self.COLOR_PAC_VAL,
                 bg = self.BG_COLOR,
                 font = self.FONT_TEMP,
                 padx = self.padx,
                 pady = self.pady).grid(row=v_row, column=v_column, columnspan=v_column_span)
        
        # initialisations pour la 3ème ligne de la GRID : les étiquettes des courbes
        v_row = 2
        v_column_span = 3
        v_column = 3
        v_pady = 20
        
        # Afficheurs
        tk.Label(self.tk_root, text = "   --- Salon", pady = v_pady, fg = self.COLOR_SALON, bg = self.BG_COLOR_LABEL, font = self.FONT_LABEL).grid(row=v_row, column=v_column, columnspan=v_column_span)
        v_column += v_column_span
        tk.Label(self.tk_root, text = "--- Bureau", pady = v_pady, fg = self.COLOR_BUREAU, bg = self.BG_COLOR_LABEL, font = self.FONT_LABEL).grid(row=v_row, column=v_column, columnspan=v_column_span)
        v_column += v_column_span
        tk.Label(self.tk_root, text = "--- Extérieur", pady = v_pady, fg = self.COLOR_EXT, bg = self.BG_COLOR_LABEL, font = self.FONT_LABEL).grid(row=v_row, column=v_column, columnspan=v_column_span)
        v_column += v_column_span
        
        tk.Label(self.tk_root, text = " || ", pady = v_pady, fg = 'black', bg = self.BG_COLOR_LABEL, font = self.FONT_LABEL).grid(row=v_row, column=v_column)
        v_column += 1
        
        # PAC
        tk.Label(self.tk_root, text = "--- Fr. PAC", pady = v_pady, fg = self.COLOR_FROM_PAC, bg = self.BG_COLOR_LABEL, font = self.FONT_LABEL).grid(row=v_row, column=v_column, columnspan=v_column_span)
        v_column += v_column_span
        tk.Label(self.tk_root, text = "--- To PAC", pady = v_pady, fg = self.COLOR_TO_PAC, bg = self.BG_COLOR_LABEL, font = self.FONT_LABEL).grid(row=v_row, column=v_column, columnspan=v_column_span)
        v_column += v_column_span
        tk.Label(self.tk_root, text = "--- Fr. accu", pady = v_pady, fg = self.COLOR_FROM_ACCU, bg = self.BG_COLOR_LABEL, font = self.FONT_LABEL).grid(row=v_row, column=v_column, columnspan=v_column_span)
        v_column += v_column_span
        tk.Label(self.tk_root, text = "--- On bypass", pady = v_pady, fg = self.COLOR_ON_BYPASS, bg = self.BG_COLOR_LABEL, font = self.FONT_LABEL).grid(row=v_row, column=v_column, columnspan=v_column_span)
        v_column += v_column_span
        tk.Label(self.tk_root, text = "--- PAC f-t", pady = v_pady, fg = self.COLOR_FT_PAC, bg = self.BG_COLOR_LABEL, font = self.FONT_LABEL).grid(row=v_row, column=v_column, columnspan=v_column_span)
        v_column += v_column_span
        
        tk.Label(self.tk_root, text = " || ", pady = v_pady, fg = 'black', bg = self.BG_COLOR_LABEL, font = self.FONT_LABEL).grid(row=v_row, column=v_column)
        v_column += 1
        
        # Home
        tk.Label(self.tk_root, text = "--- To home", pady = v_pady, fg = self.COLOR_TO_HOME, bg = self.BG_COLOR_LABEL, font = self.FONT_LABEL).grid(row=v_row, column=v_column, columnspan=v_column_span)
        v_column += v_column_span
        tk.Label(self.tk_root, text = "--- Fr. rez", pady = v_pady, fg = self.COLOR_FROM_REZ, bg = self.BG_COLOR_LABEL, font = self.FONT_LABEL).grid(row=v_row, column=v_column, columnspan=v_column_span)
        v_column += v_column_span
        tk.Label(self.tk_root, text = "--- Fr. 1er", pady = v_pady, fg = self.COLOR_FROM_1ER, bg = self.BG_COLOR_LABEL, font = self.FONT_LABEL).grid(row=v_row, column=v_column, columnspan=v_column_span)
        v_column += v_column_span
        tk.Label(self.tk_root, text = "--- Fr. home", pady = v_pady, fg = self.COLOR_FROM_HOME, bg = self.BG_COLOR_LABEL, font = self.FONT_LABEL).grid(row=v_row, column=v_column, columnspan=v_column_span)
        v_column += v_column_span
        tk.Label(self.tk_root, text = "--- Fr. bypass", pady = v_pady, fg = self.COLOR_FROM_BYPASS, bg = self.BG_COLOR_LABEL, font = self.FONT_LABEL).grid(row=v_row, column=v_column, columnspan=v_column_span)
        v_column += v_column_span
        tk.Label(self.tk_root, text = "--- Home f-t", pady = v_pady, fg = self.COLOR_FT_HOME, bg = self.BG_COLOR_LABEL, font = self.FONT_LABEL).grid(row=v_row, column=v_column, columnspan=v_column_span)
        v_column += v_column_span
        
        tk.Label(self.tk_root, text = " || ", pady = v_pady, fg = 'black', bg = self.BG_COLOR_LABEL, font = self.FONT_LABEL).grid(row=v_row, column=v_column)
        v_column += 1
        
        # Boiler
        tk.Label(self.tk_root, text = "--- To boiler", pady = v_pady, fg = self.COLOR_TO_BOILER, bg = self.BG_COLOR_LABEL, font = self.FONT_LABEL).grid(row=v_row, column=v_column, columnspan=v_column_span)
        v_column += v_column_span
        tk.Label(self.tk_root, text = "--- In. boiler", pady = v_pady, fg = self.COLOR_IN_BOILER, bg = self.BG_COLOR_LABEL, font = self.FONT_LABEL).grid(row=v_row, column=v_column, columnspan=v_column_span)
        v_column += v_column_span
        tk.Label(self.tk_root, text = "--- Fr. boiler", pady = v_pady, fg = self.COLOR_FROM_BOILER, bg = self.BG_COLOR_LABEL, font = self.FONT_LABEL).grid(row=v_row, column=v_column, columnspan=v_column_span)
        v_column += v_column_span
        tk.Label(self.tk_root, text = "--- Boiler f-t", pady = v_pady, fg = self.COLOR_FT_BOILER, bg = self.BG_COLOR_LABEL, font = self.FONT_LABEL).grid(row=v_row, column=v_column, columnspan=v_column_span)
        v_column += v_column_span
 
        # initialize le canvas pour le graphique des températures
        self.cnv = tk.Canvas(bg = self.COLOR_BG_CANVAS, height = 0.8 * self.win_height, width = self.win_width,
                             highlightthickness = 0)
        # le graphique (ligne 3) prend toute la place disponible, les colonnes se répartissent la largeur
        self.tk_root.grid_rowconfigure(3, weight = 1)
        for c in range(self.n_col):
            self.tk_root.grid_columnconfigure(c, weight = 1)
        self.cnv.grid(row = 3, column = 0, columnspan = 64, sticky = "nsew")
        self.cnv.bind("<Configure>", self.on_canvas_resize)
        self.tk_root.bind("<Configure>", self.on_root_resize)

        # création des menus
        menubar = Menu(self.tk_root)
        filemenu = Menu(menubar, font = self.FONT_MENU, tearoff=0)
        filemenu.add_command(label="Exit", font = self.FONT_MENU, command=self.on_exit)
        menubar.add_cascade(label="File", font = self.FONT_MENU, menu=filemenu)
        
        # menu X-axis : durée affichée
        timemenu = Menu(menubar, tearoff=0)
        timemenu.add_radiobutton(label="6 hours", font = self.FONT_MENU, variable = self.nbre_days_on_display, value = 0, command = lambda: self.change_days_on_display(0.25))
        timemenu.add_radiobutton(label="12 hours", font = self.FONT_MENU, variable = self.nbre_days_on_display, value = 1, command = lambda: self.change_days_on_display(0.5))
        timemenu.add_separator()
        timemenu.add_radiobutton(label="1 day", font = self.FONT_MENU, variable = self.nbre_days_on_display, value = 2, command = lambda: self.change_days_on_display(1))
        timemenu.add_radiobutton(label="2 days", font = self.FONT_MENU, variable = self.nbre_days_on_display, value = 3, command = lambda: self.change_days_on_display(2))
        timemenu.add_radiobutton(label="4 days", font = self.FONT_MENU, variable = self.nbre_days_on_display, value = 4, command = lambda: self.change_days_on_display(4))
        timemenu.add_radiobutton(label="1 week", font = self.FONT_MENU, variable = self.nbre_days_on_display, value = 5, command = lambda: self.change_days_on_display(7))
        timemenu.add_radiobutton(label="2 weeks", font = self.FONT_MENU, variable = self.nbre_days_on_display, value = 6, command = lambda: self.change_days_on_display(14))
        timemenu.add_radiobutton(label="1 month", font = self.FONT_MENU, variable = self.nbre_days_on_display, value = 7, command = lambda: self.change_days_on_display(30))
        timemenu.add_radiobutton(label="3 months", font = self.FONT_MENU, variable = self.nbre_days_on_display, value = 8, command = lambda: self.change_days_on_display(90))
        timemenu.add_radiobutton(label="1 year", font = self.FONT_MENU, variable = self.nbre_days_on_display, value = 9, command = lambda: self.change_days_on_display(365))
        timemenu.add_separator()
        timemenu.add_radiobutton(label="All data", font = self.FONT_MENU, variable = self.nbre_days_on_display, value = 10, command = self.show_all_data)
        menubar.add_cascade(label="X-axis", font = self.FONT_MENU, menu=timemenu)
        
        # menu courbes de température
        curvesmenu = Menu(menubar, tearoff=0)
        # afficheurs
        curvesmenu.add_checkbutton(label="Salon", font = self.FONT_MENU, variable = self.display_trace_salon, command = self.change_curves_on_display)
        curvesmenu.add_checkbutton(label="Bureau", font = self.FONT_MENU, variable = self.display_trace_bureau, command = self.change_curves_on_display)
        curvesmenu.add_checkbutton(label="Extérieur", font = self.FONT_MENU, variable = self.display_trace_ext, command = self.change_curves_on_display)
        curvesmenu.add_command(label="Toggle", font = self.FONT_MENU, command = lambda: self.select_trace_on_display("temp"))
        curvesmenu.add_separator()
        # PAC
        curvesmenu.add_checkbutton(label="From PAC", font = self.FONT_MENU, variable = self.display_trace_from_pac, command = self.change_curves_on_display)
        curvesmenu.add_checkbutton(label="To PAC", font = self.FONT_MENU, variable = self.display_trace_to_pac, command = self.change_curves_on_display)
        curvesmenu.add_checkbutton(label="From accu", font = self.FONT_MENU, variable = self.display_trace_from_accu, command = self.change_curves_on_display)
        curvesmenu.add_checkbutton(label="PAC from-to", font = self.FONT_MENU, variable = self.display_trace_pac_ft, command = self.change_curves_on_display)
        curvesmenu.add_command(label="PAC toggle", font = self.FONT_MENU, command = lambda: self.select_trace_on_display("pac"))
        curvesmenu.add_separator()
        # home
        curvesmenu.add_checkbutton(label="On bypass", font = self.FONT_MENU, variable = self.display_trace_on_bypass, command = self.change_curves_on_display)
        curvesmenu.add_checkbutton(label="To home", font = self.FONT_MENU, variable = self.display_trace_to_home, command = self.change_curves_on_display)
        curvesmenu.add_checkbutton(label="From home rez", font = self.FONT_MENU, variable = self.display_trace_from_home_rez, command = self.change_curves_on_display)
        curvesmenu.add_checkbutton(label="From home 1er", font = self.FONT_MENU, variable = self.display_trace_from_home_1er, command = self.change_curves_on_display)
        curvesmenu.add_checkbutton(label="From home", font = self.FONT_MENU, variable = self.display_trace_from_home, command = self.change_curves_on_display)
        curvesmenu.add_checkbutton(label="From bypass", font = self.FONT_MENU, variable = self.display_trace_from_bypass, command = self.change_curves_on_display)
        curvesmenu.add_checkbutton(label="Home from-to", font = self.FONT_MENU, variable = self.display_trace_home_ft, command = self.change_curves_on_display)
        curvesmenu.add_command(label="Home toggle", font = self.FONT_MENU, command = lambda: self.select_trace_on_display("home"))
        curvesmenu.add_separator()
        # boiler
        curvesmenu.add_checkbutton(label="To boiler", font = self.FONT_MENU, variable = self.display_trace_to_boiler, command = self.change_curves_on_display)
        curvesmenu.add_checkbutton(label="In boiler", font = self.FONT_MENU, variable = self.display_trace_in_boiler, command = self.change_curves_on_display)
        curvesmenu.add_checkbutton(label="From boiler", font = self.FONT_MENU, variable = self.display_trace_from_boiler, command = self.change_curves_on_display)
        curvesmenu.add_checkbutton(label="Boiler from-to", font = self.FONT_MENU, variable = self.display_trace_boiler_ft, command = self.change_curves_on_display)
        curvesmenu.add_command(label="Boiler toggle", font = self.FONT_MENU, command = lambda: self.select_trace_on_display("boiler"))
        curvesmenu.add_separator()
        # états PAC et chaudière on/off
        curvesmenu.add_checkbutton(label="Pump boiler", font = self.FONT_MENU, variable = self.display_trace_pump_boiler, command = self.change_curves_on_display)
        curvesmenu.add_checkbutton(label="Pump home", font = self.FONT_MENU, variable = self.display_trace_pump_home, command = self.change_curves_on_display)
        curvesmenu.add_checkbutton(label="Boiler on-off", font = self.FONT_MENU, variable = self.display_trace_boiler_on, command = self.change_curves_on_display)
        curvesmenu.add_checkbutton(label="PAC on-off", font = self.FONT_MENU, variable = self.display_trace_pac_on, command = self.change_curves_on_display)
        curvesmenu.add_command(label="States toggle", font = self.FONT_MENU, command = lambda: self.select_trace_on_display("states"))
        curvesmenu.add_separator()
        curvesmenu.add_command(label="All", font = self.FONT_MENU, command = lambda: self.select_trace_on_display("all"))
        curvesmenu.add_command(label="Zero", font = self.FONT_MENU, command = lambda: self.select_trace_on_display("zero"))
        curvesmenu.add_separator()
        curvesmenu.add_command(label="Save as startup", font = self.FONT_MENU, command = self.save_curves_at_start)
        menubar.add_cascade(label="Curves", font = self.FONT_MENU, menu=curvesmenu)
        
        # menu mesures 
        self.mesuremenu = Menu(menubar, tearoff=0)
        self.mesuremenu.add_checkbutton(label="Temps", font = self.FONT_MENU, variable = self.display_valeur_x)
        self.mesuremenu.add_checkbutton(label="Température", font = self.FONT_MENU, variable = self.display_valeur_y)
        self.mesuremenu.add_checkbutton(label="Étiquette", font = self.FONT_MENU, variable = self.display_valeur_nom)
        self.mesuremenu.add_separator()
        self.mesuremenu.add_command(label="Zoom x", font = self.FONT_MENU, command=self.set_x_scale_change)
        self.mesuremenu.add_command(label="Zoom y", font = self.FONT_MENU, command=self.set_y_scale_change)
        self.mesuremenu.add_separator()
        self.mesuremenu.add_command(label="No Zoom", font = self.FONT_MENU, command=self.supress_all_zooms)
        self.mesuremenu.add_command(label="No cursors", font = self.FONT_MENU, command=self.remove_cursors)
        menubar.add_cascade(label="Mesures", font = self.FONT_MENU, menu=self.mesuremenu)
        
        # menu capteurs
        sensormenu = Menu(menubar, tearoff=0)
        sensormenu.add_command(label="DS18B20...", font = self.FONT_MENU, command=self.show_sensors)
        menubar.add_cascade(label="Sensors", font = self.FONT_MENU, menu=sensormenu)

        # menu aide
        helpmenu = Menu(menubar, tearoff=0)
        helpmenu.add_command(label="Help", font = self.FONT_MENU, command=self.aide)
        helpmenu.add_command(label="About...", font = self.FONT_MENU, command=self.about)
        menubar.add_cascade(label="Help", font = self.FONT_MENU, menu=helpmenu)

        # installer la barre de menus
        self.tk_root.config(menu=menubar)
        print("Initializations completed")

        # initialisation des afficheurs de températures
        t = self.mysql_logger.get_last_mesured_temperature()
        self.time_acquis = t[0]
        self.t_salon = t[1]
        self.t_bureau = t[2]
        self.t_ext = t[3]
        self.pac_on_off = 0 # any value before the first calculus
            
        # Affichage des températures actuelles
        # Salon
        self.val_temp_salon.set("".join([str(round(self.t_salon, 1)), "°C"]))
        # Bureau
        self.val_temp_bureau.set("".join([str(round(self.t_bureau, 1)), "°C"]))
        # Extérieur
        self.val_temp_ext.set("".join([str(round(self.t_ext, 1)), "°C"]))
        # PAC
        self.val_pac.set("".join([str(int(self.pac_on_off)), " %"]))

        # laisser Tk placer les widgets pour connaître la vraie taille du graphique
        self.tk_root.update_idletasks()
        self.cnv_w, self.cnv_h = max(self.cnv.winfo_width(), 200), max(self.cnv.winfo_height(), 150)
        self.update_plot_geometry()

        # lire les mesures dans la base et dessiner le graphique
        self.refresh_data_and_display(self.NBRE_DAYS_ON_GRAPH)

    def refresh_data_and_display(self, nbre_days):

        # interrompre le rafraîchissement programmé
        """Relit les mesures dans la base pour nbre_days jours (ou toute la base en mode All data)
        et redessine le graphique. Annule les zooms ; les curseurs sont gardés.
        """
        self.kill_repetition_job()
        # recharger toute la période annule les zooms
        self.zoom_active = False
        self.zoom_y_active = False
        self.zoom_t_end = None
        
        # effacer le graphique et afficher « loading data » pendant la lecture
        self.cnv.delete("all")
        self.cnv.grid(row = 3, column = 0, columnspan = 64, sticky = "nsew")
        self.cnv.create_text(int(self.cnv_w/2), int(self.cnv_h/2), font = self.FONT_TEXT, fill = self.FG_COLOR_WAIT, text = "... loading data ...")
        self.cnv.update_idletasks()
        
        # v0.24 : toute la période de la db, réduite à environ 1 point par pixel
        if self.all_data_mode:
            t_mes_start = datetime.now()
            rows, t_first, t_last = self.mysql_logger.get_all_temp_for_graph(max(500, int(self.X_MAX - self.X_MIN)))
            if len(rows) < 2:
                messagebox.showinfo("All data", "Pas assez de données dans la base.")
                self.all_data_mode = False
                self.nbre_days_on_display.set(2)
                self.refresh_data_and_display(1)
                return
            self.nbre_hours_on_graph = max((rows[-1][19] - t_first).total_seconds() / 3600, 1)
            self.NBRE_DAYS_ON_GRAPH = self.nbre_hours_on_graph / 24
            self.data_from_db = rows
            self.id_first_displayed_record = self.id_first_fromdb_record = rows[0][20]
            self.id_last_displayed_record = self.id_last_fromdb_record = rows[-1][20]
            self.nbre_records_in_data_from_db = len(rows)
            if self.debug:
                print("Loaded all data", len(rows), "points", "{0:.3f}".format((datetime.now() - t_mes_start).total_seconds()), "s\n")
            self.refresh_display()
            return

        self.NBRE_DAYS_ON_GRAPH = nbre_days
        self.nbre_hours_on_graph = self.NBRE_DAYS_ON_GRAPH * 24
        
        # v0.13 (10.08.2020) : si la base commence après la date de début voulue, on part du 1er enregistrement
        # (remarque : le 1er enregistrement est cherché par id, voir get_first_mesured_temperature)

        time_last_mesure = self.mysql_logger.get_last_mesured_temperature()[0]  # date de la dernière mesure de la base
        time_last_mesure_str = "".join([str(time_last_mesure.year),"-",str(time_last_mesure.month),"-", str(time_last_mesure.day)," ",
                             str(time_last_mesure.hour),":",str(time_last_mesure.minute),":",str(time_last_mesure.second)]) 
        time_end_mesure = datetime.strptime(time_last_mesure_str, '%Y-%m-%d %H:%M:%S')
        time_begin_mesure = time_end_mesure - timedelta(hours = self.nbre_hours_on_graph)
        
        first_record_in_db = self.mysql_logger.get_first_mesured_temperature()[0]
        last_record_in_db = self.mysql_logger.get_last_mesured_temperature()[0]
        delta_days = (last_record_in_db - first_record_in_db).days
        if delta_days == 0:
            print(first_record_in_db, last_record_in_db, delta_days)
            msg = "La base de données doit contenir 1 jour d'enregistrements avant de pouvoir afficher des courbes."
            msg += "\n\nRelancer le moniteur après 24 heures d'acquisitions."
            messagebox.showinfo("Nombre d'enregistrements insuffisant, le moniteur s'arrête", msg)
            exit()
        
        if first_record_in_db > time_begin_mesure:
            msg = "Le premier enregistrement de la base de donnée est plus récent que la date de début désirée.\n\n"
            msg += "La date de début est donc fixée à la date du premier enregistrement."
            messagebox.showinfo("Modification de la plage de données", msg)
            
            time_begin_mesure = time_end_mesure - timedelta(days = delta_days)
            
            self.NBRE_DAYS_ON_GRAPH = delta_days
            self.nbre_hours_on_graph = self.NBRE_DAYS_ON_GRAPH * 24
            
            
        # lire les mesures dans la base et dessiner le graphique
        t_start = datetime.now()
        t_mes_start = datetime.now()
        self.data_from_db = self.mysql_logger.get_temp_for_graph(self.nbre_hours_on_graph)
        self.data_from_db = list(self.data_from_db)
        
        # premier et dernier id chargés et affichés
        self.id_first_displayed_record = self.data_from_db[0][20]
        self.id_last_displayed_record = self.data_from_db[-1][20]
        
        self.id_first_fromdb_record = self.data_from_db[0][20]
        self.id_last_fromdb_record = self.data_from_db[-1][20]
        
        self.nbre_records_in_data_from_db = len(self.data_from_db)

        if self.debug:
            print("Loaded data", "{0:.3f}".format((datetime.now() - t_mes_start).total_seconds()),"s\n")
            t_start = datetime.now()
        
        self.refresh_display()
        

    def refresh_display(self):
        """Rafraîchit l'affichage puis se reprogramme toutes les t_pause ms (60 s).

        v0.26 : annule d'abord le rafraîchissement déjà programmé (un seul à la fois), et reprogramme
        le suivant même si une erreur survient pendant la passe."""
        self.kill_repetition_job()
        t_pause = self.t_pause
        try:
            t_pause = self._refresh_display_pass()
        except Exception:
            print(f"{datetime.now():%d-%m-%Y %H:%M:%S} -> erreur pendant le rafraîchissement :")
            traceback.print_exc()
        self._job = self.tk_root.after(t_pause, self.refresh_display)

    def _refresh_display_pass(self):
        """Une passe de rafraîchissement : prépare data_for_graph, met à jour les afficheurs,
        dessine axes, courbes et curseurs, puis ajoute les nouvelles mesures de la base
        (sauf pendant un zoom et en mode All data). Renvoie la pause (ms) avant la passe suivante.
        """
        n_row = 0
        t_start = datetime.now() # par défault le graphique se termine à l'instant présent
        t_mes_start = datetime.now()
        
        # affichage des passes
        self.n_passe += 1
        self.tk_root.title("".join(["Monitor passe ", str(self.n_passe)]))
        
        # données à afficher (filtrées par id)
        self.data_for_graph = []
        # créer la list data_for_graph -> parcourir tous les data's de data_from_db
        for row in self.data_from_db:
            # ajouter à data_for_graph
            if row[20] >= self.id_first_displayed_record and row[20] <= self.id_last_displayed_record:
                self.data_for_graph.append([row[0], row[1], row[2], row[3], row[4], row[5], row[6], row[7], row[8], row[9], row[10],
                                       row[11], row[12], row[13], row[14], row[15], row[16], row[17], row[18], row[19], row[20]])
        i_last = len(self.data_for_graph) - 1
        # dates des mesures (secondes), pour retrouver vite la courbe sous la souris
        self.graph_times = [row[19].timestamp() for row in self.data_for_graph]
        
        # % du temps où la PAC est en marche sur la période affichée
        count_on = 0
        count_tot = 0
        for p in self.data_for_graph:
            count_tot += 1
            if p[17] > 0:
                count_on += 1
        if count_tot > 0:
            self.pac_on_off = count_on / count_tot * 100
        else:
            self.pac_on_off = 0
            
        if self.debug:
            print("data prepared", "{0:.3f}".format((datetime.now() - t_mes_start).total_seconds()),"s")
            t_mes_start = datetime.now()
            
        # Affichage des températures actuelles
        # prendre les valeurs du dernier record
        self.t_salon = float(self.data_for_graph[i_last][12])
        self.t_bureau = float(self.data_for_graph[i_last][13])
        self.t_ext = float(self.data_for_graph[i_last][14])
        # Afficher les valeurs
        # Salon
        self.val_temp_salon.set("".join([str(round(self.t_salon, 1)), "°C"]))
        # Bureau
        self.val_temp_bureau.set("".join([str(round(self.t_bureau, 1)), "°C"]))
        # Extérieur
        self.val_temp_ext.set("".join([str(round(self.t_ext, 1)), "°C"]))
        # PAC
        self.val_pac.set("".join([str(int(self.pac_on_off)), " %"]))

        # echelles min et max pour les ordonnées
        t_scale_start = datetime.now()
        if not self.zoom_y_active:
            self.echelle_y_min , self.echelle_y_max, self.graduation_step = self.get_minmax_echelle_y(self.data_for_graph)
            
        if self.debug:
            print("Calculated scales", "{0:.3f}".format((datetime.now() - t_scale_start).total_seconds()),"s")
            t_mes_start = datetime.now()

        # axe des temps : se termine sur la dernière mesure affichée et couvre nbre_hours_on_graph
        # v0.16 : les courbes sont placées selon l'heure de chaque mesure (et plus selon leur rang),
        #         les dates de l'axe restent donc justes même s'il manque des mesures (trou dans tlog)
        if self.zoom_active and self.zoom_t_end is not None:
            datetime_end_plot = self.zoom_t_end
        else:
            datetime_end_plot = self.data_for_graph[-1][19].replace(microsecond=0)
        datetime_obj_start_plot = datetime_end_plot - timedelta(hours=self.nbre_hours_on_graph)

        # effacer le canvas
        self.cnv.delete("all")
        self.cnv.grid(row = 3, column = 0, columnspan = 64, sticky = "nsew")
        self.cnv.configure(cursor = "tcross black")
        # prendre en compte les events de la souris pour les zooms et les curseur de mesure
        # bouton gauche : rectangle de zoom (ou défilement hors du graphique)
        self.cnv.bind("<ButtonPress-1>", self.on_left_press)
        self.cnv.bind("<B1-Motion>", self.on_left_drag)
        self.cnv.bind("<ButtonRelease-1>", self.on_left_release)
        self.cnv.bind("<ButtonPress-3>", self.on_right_press)
        self.cnv.bind("<B3-Motion>", self.on_right_drag)
        self.cnv.bind("<ButtonRelease-3>", self.on_right_release)
        # bouton du centre : tout réinitialiser
        self.cnv.bind("<ButtonPress-2>", self.on_middle_press)
        # mouvement de la souris pour afficher les valeurs sur le curseur de la souris
        self.cnv.bind("<Motion>", self.on_mouse_move)
        
        # axe des y
        self.cnv.create_line(self.X_MIN, self.Y_MIN, self.X_MIN, self.Y_MAX - self.V_PADX / 2, arrow = tk.LAST) 
        self.cnv.create_text(self.X_MIN / 2, self.Y_MAX / 3, font = self.FONT_LABEL, text = "°C")

        # pixels par °C
        y_val_to_pix = (self.Y_MAX - self.Y_MIN) / (self.echelle_y_max - self.echelle_y_min)

        # étiquettes PAC / Boiler / Home seulement si un état ou une pompe est affiché
        if self.display_trace_pump_boiler.get() or self.display_trace_pump_home.get() or self.display_trace_boiler_on.get() or self.display_trace_pac_on.get():
            
            y_sur_axe =  y_val_to_pix * self.graduation_step / 3 * 0.25  + self.Y_MIN 
            self.cnv.create_text(self.X_MIN - self.X_MIN * 0.25, y_sur_axe, font = self.FONT_LABEL, fill=self.COLOR_PAC_ON_OFF, text = "PAC")
            self.cnv.create_text(self.X_MIN - self.X_MIN * 0.75, y_sur_axe, font = self.FONT_LABEL, fill=self.COLOR_BOILER_ON_OFF, text = "Boiler")
            
            y_sur_axe =  y_val_to_pix * self.graduation_step / 3 * 1.75  + self.Y_MIN 
            self.cnv.create_text(self.X_MIN - self.X_MIN * 0.75, y_sur_axe, font = self.FONT_LABEL, fill=self.COLOR_PUMP_BOILER, text = "Boiler")
            self.cnv.create_text(self.X_MIN - self.X_MIN * 0.25, y_sur_axe, font = self.FONT_LABEL, fill=self.COLOR_PUMP_HOME, text = "Home")
            
            min_y_label = self.graduation_step
        else:
            min_y_label = 0
        
        # graduations et grille de l'axe des températures
        y_pos = self.echelle_y_min + min_y_label
        while y_pos <= self.echelle_y_max:
            y_sur_axe =  y_val_to_pix * (y_pos - self.echelle_y_min) + self.Y_MIN
            self.cnv.create_text(self.X_MIN / 2, y_sur_axe, font = self.FONT_LABEL, text = '{0:.2f}'.format(y_pos))
            self.cnv.create_line(self.X_MIN, y_sur_axe, self.X_MAX, y_sur_axe, dash = (2,2), fill = self.GRID_COLOR)
            y_pos += self.graduation_step

        # axe des x, grille et étiquettes
        self.cnv.create_line(self.X_MIN, self.Y_MIN, self.X_MAX + self.V_PADX / 2, self.Y_MIN, arrow = tk.LAST) # axe des abcisses
        
        # toujours 12 graduations sur l'axe des temps
        tic_space = self.nbre_hours_on_graph / 12
        # pixels par heure
        x_val_to_pix = (self.X_MAX - self.X_MIN) / self.nbre_hours_on_graph
        
        # graduations de l'axe des temps
        h_count = 0 
        while h_count <= self.nbre_hours_on_graph:
            # ligne de grille
            x_pos = h_count * x_val_to_pix + self.X_MIN
            if h_count > 0:
                self.cnv.create_line(x_pos, self.Y_MIN, x_pos, self.Y_MAX, dash = (2,2), fill = self.GRID_COLOR)
            # étiquettes : heure et date
            tic_date = datetime_obj_start_plot + timedelta(hours = h_count)
            # heure
            hm_graph_txt = ":".join([str(tic_date.hour).zfill(2), str(tic_date.minute).zfill(2)])
            self.cnv.create_text(x_pos, self.Y_MIN + 0.66 * self.V_PADY, font = self.FONT_LABEL, text = str(hm_graph_txt))
            # date
            dm_graph_txt = ".".join([str(tic_date.day).zfill(2), str(tic_date.month).zfill(2), str(tic_date.year)[2:]])
            self.cnv.create_text(x_pos, self.Y_MIN + 0.33 * self.V_PADY, font = self.FONT_LABEL, text = str(dm_graph_txt))
            # graduation suivante
            h_count += tic_space

        # courbes : correspondance temps -> pixels
        t_axis_start = datetime_obj_start_plot.timestamp()
        t_axis_span = self.nbre_hours_on_graph * 3600
        x_time_to_pix = (self.X_MAX - self.X_MIN) / t_axis_span
        def x_of(ts):
            """Date (datetime) -> position x (pixels)."""
            return self.X_MIN + (ts.timestamp() - t_axis_start) * x_time_to_pix
        # au-delà de cet écart entre deux points (secondes), on ne relie pas les courbes (trou dans les données)
        gap_max = max(15 * 60, 3 / x_time_to_pix)
        self.gap_max = gap_max   # aussi utilisé pour reconnaître la courbe sous la souris
        old_t = 0

        # limites de l'axe des temps en secondes (utilisées par les curseurs et le zoom souris)
        self.echelle_x_min = t_axis_start
        self.echelle_x_max = t_axis_start + t_axis_span
        
        # coordonnées du point précédent de chaque courbe
        old_y_salon, old_y_bureau, old_y_ext, old_y_from_pac, old_y_to_pac, old_y_from_accu, old_y_to_home, old_y_to_boiler, old_y_home_ft, \
                 old_y_from_bypass, old_y_boiler_ft, old_y_pac_ft, old_y_from_home, old_y_from_boiler = [0.0 for _ in range(14)]
        old_x, old_x,  old_y_onoff = [0.0 for _ in range(3)]
        
        y = 0
        # dessiner les courbes segment par segment
        for i, mes in enumerate(self.data_for_graph):
            # pas de segment pour le 1er point : il n'y a pas encore de point précédent
            if i > 0: 
                x = x_of(mes[19])
                if (x - old_x) > 1:
                    if mes[19].timestamp() - old_t > gap_max:
                        old_x = x   # trou dans les données : on ne trace pas de segment par-dessus
                   
                    # afficheurs
                    if self.display_trace_salon.get() and mes[12] != -333:
                        t_salon = mes[12]
                        y = y_val_to_pix * (t_salon - self.echelle_y_min) + self.Y_MIN
                        self.cnv.create_line(old_x, old_y_salon, x, y + self.TRACE_WIDTH, width = self.TRACE_WIDTH, fill = self.COLOR_SALON)
                        old_y_salon = y
                    if self.display_trace_bureau.get() and mes[13] != -333:
                        t_bureau = mes[13]
                        y = y_val_to_pix * (t_bureau - self.echelle_y_min) + self.Y_MIN
                        self.cnv.create_line(old_x, old_y_bureau, x, y + self.TRACE_WIDTH, width = self.TRACE_WIDTH, fill = self.COLOR_BUREAU)
                        old_y_bureau = y
                    if self.display_trace_ext.get() and mes[14] != -333:
                        t_ext = mes[14]
                        y = y_val_to_pix * (t_ext - self.echelle_y_min) + self.Y_MIN
                        self.cnv.create_line(old_x, old_y_ext, x, y + self.TRACE_WIDTH, width=self.TRACE_WIDTH, fill=self.COLOR_EXT)
                        old_y_ext = y

                    # PAC
                    if self.display_trace_from_pac.get() and mes[0] != -333:
                        t_from_pac = mes[0]
                        y = y_val_to_pix * (t_from_pac - self.echelle_y_min) + self.Y_MIN
                        self.cnv.create_line(old_x, old_y_from_pac, x, y + self.TRACE_WIDTH, width=self.TRACE_WIDTH, fill=self.COLOR_FROM_PAC)
                        old_y_from_pac = y
                        
                    if self.display_trace_to_pac.get() and mes[1] != -333:
                        t_to_pac = mes[1]
                        y = y_val_to_pix * (t_to_pac - self.echelle_y_min) + self.Y_MIN
                        self.cnv.create_line(old_x, old_y_to_pac, x, y + self.TRACE_WIDTH, width=self.TRACE_WIDTH, fill=self.COLOR_TO_PAC)
                        old_y_to_pac = y
             
                    if self.display_trace_from_accu.get() and mes[2] != -333:
                        t_from_accu = mes[2]
                        y = y_val_to_pix * (t_from_accu - self.echelle_y_min) + self.Y_MIN
                        self.cnv.create_line(old_x, old_y_from_accu, x, y + self.TRACE_WIDTH, width=self.TRACE_WIDTH, fill=self.COLOR_FROM_ACCU)
                        old_y_from_accu = y
                        
                    if self.display_trace_pac_ft.get() and mes[0] != -333 and mes[1] != -333:
                        t_pac_ft = mes[0] - mes[1]
                        y = y_val_to_pix * (t_pac_ft - self.echelle_y_min) + self.Y_MIN
                        self.cnv.create_line(old_x, old_y_pac_ft, x, y + self.TRACE_WIDTH, width=self.TRACE_WIDTH, fill=self.COLOR_FT_PAC)
                        old_y_pac_ft = y
                        
                    # Home
                    if self.display_trace_on_bypass.get() and mes[3] != -333:
                        t_on_bypass = mes[3]
                        y = y_val_to_pix * (t_on_bypass - self.echelle_y_min) + self.Y_MIN
                        self.cnv.create_line(old_x, old_y_on_bypass, x, y + self.TRACE_WIDTH, width=self.TRACE_WIDTH, fill=self.COLOR_ON_BYPASS)
                        old_y_on_bypass = y
                        
                    if self.display_trace_to_home.get() and mes[4] != -333:
                        t_to_home = mes[4]
                        y = y_val_to_pix * (t_to_home - self.echelle_y_min) + self.Y_MIN
                        self.cnv.create_line(old_x, old_y_to_home, x, y + self.TRACE_WIDTH, width=self.TRACE_WIDTH, fill=self.COLOR_TO_HOME)
                        old_y_to_home = y
                        
                    if self.display_trace_from_home_rez.get() and mes[5] != -333:
                        t_from_home_rez = mes[5]
                        y = y_val_to_pix * (t_from_home_rez - self.echelle_y_min) + self.Y_MIN
                        self.cnv.create_line(old_x, old_y_from_home_rez, x, y + self.TRACE_WIDTH, width=self.TRACE_WIDTH, fill=self.COLOR_FROM_REZ)
                        old_y_from_home_rez = y
                        
                    if self.display_trace_from_home_1er.get() and mes[6] != -333:
                        t_from_home_1er = mes[6]
                        y = y_val_to_pix * (t_from_home_1er - self.echelle_y_min) + self.Y_MIN
                        self.cnv.create_line(old_x, old_y_from_home_1er, x, y + self.TRACE_WIDTH, width=self.TRACE_WIDTH, fill=self.COLOR_FROM_1ER)
                        old_y_from_home_1er = y
                        
                    if self.display_trace_from_home.get() and mes[7] != -333:
                        t_from_home = mes[7]
                        y = y_val_to_pix * (t_from_home - self.echelle_y_min) + self.Y_MIN
                        self.cnv.create_line(old_x, old_y_from_home, x, y + self.TRACE_WIDTH, width=self.TRACE_WIDTH, fill=self.COLOR_FROM_HOME)
                        old_y_from_home = y
                        
                    if self.display_trace_from_bypass.get() and mes[8] != -333:
                        t_from_bypass = mes[8]
                        y = y_val_to_pix * (t_from_bypass - self.echelle_y_min) + self.Y_MIN
                        self.cnv.create_line(old_x, old_y_from_bypass, x, y + self.TRACE_WIDTH, width=self.TRACE_WIDTH, fill=self.COLOR_FROM_BYPASS)
                        old_y_from_bypass = y
                        
                    if self.display_trace_home_ft.get() and mes[4] != -333 and mes[7] != -333:
                        t_to_home = mes[4] - mes[7]
                        y = y_val_to_pix * (t_to_home - self.echelle_y_min) + self.Y_MIN
                        self.cnv.create_line(old_x, old_y_home_ft, x, y + self.TRACE_WIDTH, width=self.TRACE_WIDTH, fill=self.COLOR_FT_HOME)
                        old_y_home_ft = y

                    # Boiler
                    if self.display_trace_to_boiler.get() and mes[9] != -333:
                        t_to_boiler = mes[9]
                        y = y_val_to_pix * (t_to_boiler - self.echelle_y_min) + self.Y_MIN
                        self.cnv.create_line(old_x, old_y_to_boiler, x, y + self.TRACE_WIDTH, width=self.TRACE_WIDTH, fill=self.COLOR_TO_BOILER)
                        old_y_to_boiler = y
                        
                    if self.display_trace_in_boiler.get() and mes[10] != -333:
                        t_in_boiler = mes[10]
                        y = y_val_to_pix * (t_in_boiler - self.echelle_y_min) + self.Y_MIN
                        self.cnv.create_line(old_x, old_y_in_boiler, x, y + self.TRACE_WIDTH, width=self.TRACE_WIDTH, fill=self.COLOR_IN_BOILER)
                        old_y_in_boiler = y
                        
                    if self.display_trace_from_boiler.get() and mes[11] != -333:
                        t_from_boiler = mes[11]
                        y = y_val_to_pix * (t_from_boiler - self.echelle_y_min) + self.Y_MIN
                        self.cnv.create_line(old_x, old_y_from_boiler, x, y + self.TRACE_WIDTH, width=self.TRACE_WIDTH, fill=self.COLOR_FROM_BOILER)
                        old_y_from_boiler = y
                        
                    if self.display_trace_boiler_ft.get() and mes[9] != -333 and mes[11] != -333:
                        t_to_boiler = mes[11] - mes[9]
                        y = y_val_to_pix * (t_to_boiler - self.echelle_y_min) + self.Y_MIN
                        self.cnv.create_line(old_x, old_y_boiler_ft, x, y + self.TRACE_WIDTH, width=self.TRACE_WIDTH, fill=self.COLOR_FT_BOILER)
                        old_y_boiler_ft = y
                        
                    # pompes
                    # épaisseur du trait = pixels / minutes et un peu plus
                    pump_line_width = (self.X_MAX - self.X_MIN) / self.nbre_hours_on_graph / 60 * 1.2
                    if self.display_trace_pump_boiler.get() and mes[15] != -1:
                        s_pump_boiler = mes[15]
                        y = self.Y_MIN - self.pixels_heigt_for_states * s_pump_boiler #self.graduation_step * y_val_to_pix * s_pump_boiler * 0.5
                        self.cnv.create_line(x, self.Y_MIN, x, y, width=pump_line_width, fill=self.COLOR_PUMP_BOILER)
                         
                    if self.display_trace_pump_home.get() and mes[16] != -1:
                        s_pump_home = mes[16]
                        y = self.Y_MIN + - self.pixels_heigt_for_states * s_pump_home #self.graduation_step * y_val_to_pix * s_pump_home * 0.5
                        self.cnv.create_line(x, self.Y_MIN, x, y, width=pump_line_width, fill=self.COLOR_PUMP_HOME)
                    
                    # redessiner l'axe des x par-dessus les pompes
                    self.cnv.create_line(self.X_MIN, self.Y_MIN, self.X_MAX + self.V_PADX / 2, self.Y_MIN, arrow = tk.LAST) # axe des abcisses
                    # états PAC et chaudière on/off
                    if self.display_trace_pac_on.get() and mes[17] != -1:
                        s_pac_onoff = mes[17]
                        if s_pac_onoff == 1:
                            self.cnv.create_line(old_x, self.Y_MIN + 2.5, x, self.Y_MIN + 2.5 , width=5, fill=self.COLOR_PAC_ON_OFF)
                         
                    if self.display_trace_boiler_on.get() and mes[18] != -1:
                        s_boiler_onoff = mes[18]
                        if s_boiler_onoff == 1:
                            self.cnv.create_line(old_x, self.Y_MIN + 8, x, self.Y_MIN + 8 , width=5, fill=self.COLOR_BOILER_ON_OFF)
                    
                    old_x = x
                    old_t = mes[19].timestamp()

            else: # this is the first pass also initialize the old values
                
                old_x = x_of(mes[19])
                old_t = mes[19].timestamp()
                
                # afficheurs
                if self.display_trace_salon.get():
                    t_salon = mes[12]
                    old_y_salon = y_val_to_pix * (t_salon - self.echelle_y_min) + self.Y_MIN
                
                if self.display_trace_bureau.get():
                    t_bureau = mes[13]
                    old_y_bureau = y_val_to_pix * (t_bureau - self.echelle_y_min) + self.Y_MIN

                if self.display_trace_ext.get():
                    t_ext = mes[14]
                    old_y_ext = y_val_to_pix * (t_ext - self.echelle_y_min) + self.Y_MIN

                # PAC
                if self.display_trace_from_pac.get():
                    t_from_pac = mes[0]
                    old_y_from_pac = y_val_to_pix * (t_from_pac - self.echelle_y_min) + self.Y_MIN

                if self.display_trace_to_pac.get():
                    t_to_pac = mes[1]
                    old_y_to_pac = y_val_to_pix * (t_to_pac - self.echelle_y_min) + self.Y_MIN
 
                if self.display_trace_from_accu.get():
                    t_from_accu = mes[2]
                    old_y_from_accu = y_val_to_pix * (t_from_accu - self.echelle_y_min) + self.Y_MIN

                if self.display_trace_pac_ft.get():
                    t_pac_ft = mes[0] - mes[1]
                    old_y_pac_ft = y_val_to_pix * (t_pac_ft - self.echelle_y_min) + self.Y_MIN
         
                # home
                if self.display_trace_on_bypass.get():
                    t_on_bypass = mes[3]
                    old_y_on_bypass = y_val_to_pix * (t_on_bypass - self.echelle_y_min) + self.Y_MIN
                    
                if self.display_trace_to_home.get():
                    t_to_home = mes[4]
                    old_y_to_home = y_val_to_pix * (t_to_home - self.echelle_y_min) + self.Y_MIN
                    
                if self.display_trace_from_home_rez.get():
                    t_from_home_rez = mes[5]
                    old_y_from_home_rez = y_val_to_pix * (t_from_home_rez - self.echelle_y_min) + self.Y_MIN
                    
                if self.display_trace_from_home_1er.get():
                    t_from_home_1er = mes[6]
                    old_y_from_home_1er = y_val_to_pix * (t_from_home_1er - self.echelle_y_min) + self.Y_MIN
                    
                if self.display_trace_from_home.get():
                    t_from_home = mes[7]
                    old_y_from_home = y_val_to_pix * (t_from_home - self.echelle_y_min) + self.Y_MIN
                    
                if self.display_trace_from_bypass.get():
                    t_from_bypass = mes[8]
                    old_y_from_bypass = y_val_to_pix * (t_from_bypass - self.echelle_y_min) + self.Y_MIN

                if self.display_trace_home_ft.get():
                    t_to_home = mes[4] - mes[7]
                    old_y_home_ft = y_val_to_pix * (t_to_home - self.echelle_y_min) + self.Y_MIN

                # boiler
                if self.display_trace_to_boiler.get():
                    t_to_boiler = mes[9]
                    old_y_to_boiler = y_val_to_pix * (t_to_boiler - self.echelle_y_min) + self.Y_MIN

                if self.display_trace_in_boiler.get():
                    t_in_boiler = mes[10]
                    old_y_in_boiler = y_val_to_pix * (t_in_boiler - self.echelle_y_min) + self.Y_MIN

                if self.display_trace_from_boiler.get():
                    t_from_boiler = mes[11]
                    old_y_from_boiler = y_val_to_pix * (t_from_boiler - self.echelle_y_min) + self.Y_MIN

                if self.display_trace_boiler_ft.get():
                    t_boiler_ft = mes[11] - mes[9]
                    old_y_boiler_ft = y_val_to_pix * (t_boiler_ft - self.echelle_y_min) + self.Y_MIN
                
                # états PAC et chaudière on/off
                if self.display_trace_pump_boiler.get() and mes[15] != -1:
                    s_pump_boiler = mes[15]
                    old_y_pump_boiler = self.Y_MIN - self.pixels_heigt_for_states * s_pump_boiler #self.graduation_step * y_val_to_pix * s_pump_boiler * 0.5
                     
                if self.display_trace_pump_home.get() and mes[16] != -1:
                    s_pump_home = mes[16]
                    old_y_pump_home = self.Y_MIN + - self.pixels_heigt_for_states * s_pump_home #self.graduation_step * y_val_to_pix * s_pump_home * 0.5
                    
                old_x = old_x
            
        # curseurs verticaux par-dessus les courbes
        self.draw_cursors()

        self.t_elapsed = datetime.now() - t_start
        t_elapsed = int(self.t_elapsed.total_seconds() * 1000)
        t_pause = max(1000, self.t_pause - t_elapsed)
        
        if self.debug:
            print("Drawn graphics", "{0:.3f}".format((datetime.now() - t_mes_start).total_seconds()),"s")
            t_mes_start = datetime.now()
        
        # lire les nouvelles mesures dans la base et les ajouter au graphique,
        # mais pas pendant un zoom
        # (pas en mode All data : les points sont des moyennes, leurs id ne sont pas ceux de tlog)
        if not self.zoom_active and not self.all_data_mode:
            
            # nouvelles mesures (id > dernier id chargé)
            self.read_data = self.mysql_logger.get_temp_to_complete_graph(self.id_last_fromdb_record) # id's bigger than self.id_last_fromdb_record
            if self.read_data is None:
                # v0.26 : base inaccessible -> on garde l'affichage, nouvel essai à la passe suivante
                self.tk_root.title("".join(["Monitor passe ", str(self.n_passe), " - base de données inaccessible"]))
                self.read_data = []
            n_row = len(self.read_data)

            if n_row:
                # retirer autant d'anciennes mesures que de nouvelles, puis ajouter les nouvelles
                del self.data_from_db[:n_row]
                self.data_from_db.extend(self.read_data)

                # mettre à jour le dernier id chargé et affiché
                self.id_last_fromdb_record = self.data_from_db[-1][20]
                self.id_last_displayed_record = self.id_last_fromdb_record
            
            # les curseurs sont mémorisés par leur date : ils suivent seuls le défilement

        if self.debug:
            print("Pass", str(self.n_passe), "total time for this pass", "{0:.3f}".format((datetime.now() - t_start).total_seconds()),
                  "sec", "nouveaux enregistrements", str(n_row), "\n")
        return t_pause

    def set_x_scale_change(self):
        
        # fenêtre de saisie
        """Menu Mesures > Zoom x : fenêtre de saisie des dates de début et de fin de l'axe des temps."""
        ask_window = tk.Toplevel(self.tk_root)
        ask_window.geometry("+%d+%d" % (self.win_width/2, self.win_height/2))
        ask_window.title("x_axis")
        
        # valeurs proposées : limites actuelles de l'axe
        x_min_date = datetime.fromtimestamp(self.echelle_x_min).strftime('%Y-%m-%d %H:%M:%S')
        x_max_date = datetime.fromtimestamp(self.echelle_x_max).strftime('%Y-%m-%d %H:%M:%S')
        get_x_min = StringVar(ask_window, value = x_min_date)
        get_x_max = StringVar(ask_window, value = x_max_date)
        
        # champs de saisie
        tk.Label(ask_window, text="x min").grid(row = 0, column = 0)
        tk.Entry(ask_window, textvariable = get_x_min).grid(row = 0, column = 1)
        tk.Label(ask_window, text="x max").grid(row = 1, column = 0)
        tk.Entry(ask_window, textvariable = get_x_max).grid(row = 1, column = 1)
        # boutons
        tk.Button(ask_window, text='cancel', command = lambda: self.apply_x_scale_change(" cancel ", ask_window, \
                                             get_x_min.get(), get_x_max.get())).grid(row = 3, sticky = tk.W)
        tk.Button(ask_window, text='Default', command = lambda: self.apply_x_scale_change("default", ask_window, \
                                             get_x_min.get(), get_x_max.get())).grid(row = 3, column = 1)
        tk.Button(ask_window, text='OK', default = "active",  command = lambda: self.apply_x_scale_change("ok", ask_window, \
                                             get_x_min.get(), get_x_max.get())).grid(row = 3, column = 0, columnspan = 2, sticky = tk.E)

        # afficher la fenêtre
        ask_window.focus_set()
        ask_window.mainloop()

    def apply_x_scale_change(self, v_choice, ask_window, get_x_min, get_x_max):
        """Applique le choix de la fenêtre Zoom x : « ok » = zoom sur la période saisie,
        « default » = retour à la période du menu X-axis, autre = annuler.
        """
        ask_window.destroy()
        # convertir les dates saisies
        time_begin_mesure = datetime.strptime(get_x_min, '%Y-%m-%d %H:%M:%S')
        time_end_mesure = datetime.strptime(get_x_max, '%Y-%m-%d %H:%M:%S')
        self.nbre_hours_on_graph = abs(time_end_mesure - time_begin_mesure).total_seconds() / 3600
        

        # pas de zoom tant que la saisie n'est pas validée
        self.zoom_active = False
        
        # bouton OK
        if v_choice == "ok":
            # refuser x min > x max
            if get_x_min > get_x_max:
                msg = "la valeur de x min doit être plus petite que x max"
                messagebox.showwarning("Erreur", msg)
            elif not self.zoom_on_time(time_begin_mesure, time_end_mesure):
                messagebox.showwarning("Erreur", "Aucune mesure dans cette plage de temps")
            else:
                # zoom actif
                self.zoom_active = True
                self.n_passe -= 1
                # redessiner
                self.refresh_display()
                
        elif v_choice == "default":
            self.refresh_data_and_display(self.NBRE_DAYS_ON_GRAPH)
            self.remove_cursors()

    def set_y_scale_change(self):
        
        # fenêtre de saisie
        """Menu Mesures > Zoom y : fenêtre de saisie de y min, y max et de la graduation."""
        ask_window = tk.Toplevel(self.tk_root)
        ask_window.geometry("+%d+%d" % (self.win_width/2, self.win_height/2))
        ask_window.title("y_axis")
        # valeurs proposées : échelle actuelle
        get_y_min = DoubleVar(ask_window, value = "{0:.2f}".format(self.echelle_y_min))
        get_y_max = DoubleVar(ask_window, value = "{0:.2f}".format(self.echelle_y_max))
        get_graduation_step = DoubleVar(ask_window, value = self.graduation_step)
        # champs de saisie
        # y_min
        tk.Label(ask_window, text="y min").grid(row = 0, column = 0)
        tk.Entry(ask_window, textvariable = get_y_min).grid(row = 0, column = 1)
        # y_max
        tk.Label(ask_window, text="y max").grid(row = 1, column = 0)
        tk.Entry(ask_window, textvariable = get_y_max).grid(row = 1, column = 1)
        # y_unit
        tk.Label(ask_window, text="y unite").grid(row = 2, column = 0)
        tk.Entry(ask_window, textvariable = get_graduation_step).grid(row = 2, column = 1)#.selection_range(0, END)
        
        # boutons
        tk.Button(ask_window, text='cancel', command = lambda: self.apply_y_scale_change("cancel", ask_window, \
                                             get_y_min.get(), get_y_max.get(), get_graduation_step.get())) \
                                            .grid(row = 3)
        tk.Button(ask_window, text='Default', command = lambda: self.apply_y_scale_change("default", ask_window, \
                                             get_y_min.get(), get_y_max.get(), get_graduation_step.get())) \
                                            .grid(row = 3, column = 1)
        tk.Button(ask_window, text='OK', default = "active",  command = lambda: self.apply_y_scale_change("ok", ask_window, \
                                             get_y_min.get(), get_y_max.get(), get_graduation_step.get())) \
                                             .grid(row = 3, column = 0, columnspan = 2, sticky = tk.E)
        ask_window.bind('<Return>', lambda x: self.apply_y_scale_change("ok", ask_window, \
                                             get_y_min.get(), get_y_max.get(), get_graduation_step.get()))
        # afficher la fenêtre
        ask_window.focus_set()
        ask_window.mainloop()

    def change_curves_on_display(self):

        # tuer la tache en cours
        """Menu Curves (cases à cocher) : redessine le graphique avec les courbes choisies."""
        self.kill_repetition_job()
        
        # effacer le graphique et afficher « loading data » pendant la lecture
        self.cnv.delete("all")
        self.cnv.create_text(int(self.cnv_w/2), int(self.cnv_h/2), font = self.FONT_TEXT, fill = self.FG_COLOR_WAIT, text = "... loading data ...")
        self.cnv.update()
        self.n_passe -= 1
        
        # mettre à jour l'affichage
        self.refresh_display()

    def change_days_on_display(self, nbre_days):
        
        # tuer la tache en cours
        """Menu X-axis : affiche les nbre_days derniers jours (quitte le mode All data)."""
        self.kill_repetition_job()
        self.all_data_mode = False
        
        # les curseurs verticaux sont gardés (mémorisés par leur date)
        self.n_passe -= 1

        # mettre à jour l'affichage
        self.refresh_data_and_display(nbre_days)

    def show_all_data(self):
        """Menu X-axis > All data : toute la période de la base, moyennée à environ 1 point par pixel."""
        self.kill_repetition_job()
        self.all_data_mode = True
        self.n_passe -= 1
        self.refresh_data_and_display(self.NBRE_DAYS_ON_GRAPH)


    def select_trace_on_display(self, who):
        """Menu Curves, commandes de groupe : who = 'temp', 'pac', 'home', 'boiler', 'states'
        (inverse l'affichage du groupe), 'all' (tout afficher) ou 'zero' (tout masquer).
        """
        if who == "temp": 
            self.display_trace_salon.set(not self.display_trace_salon.get())
            self.display_trace_bureau.set(not self.display_trace_bureau.get())
            self.display_trace_ext.set(not self.display_trace_ext.get())
        
        if who == "pac": 
            self.display_trace_from_pac.set(not self.display_trace_from_pac.get())
            self.display_trace_to_pac.set(not self.display_trace_to_pac.get())
            self.display_trace_from_accu.set(not self.display_trace_from_accu.get())
            self.display_trace_pac_ft.set(not self.display_trace_pac_ft.get())
            
        if who == "home": 
            self.display_trace_on_bypass.set(not self.display_trace_on_bypass.get())
            self.display_trace_to_home.set(not self.display_trace_to_home.get())
            self.display_trace_from_home_rez.set(not self.display_trace_from_home_rez.get())
            self.display_trace_from_home_1er.set(not self.display_trace_from_home_1er.get())
            self.display_trace_from_home.set(not self.display_trace_from_home.get())
            self.display_trace_from_bypass.set(not self.display_trace_from_bypass.get())
            self.display_trace_home_ft.set(not self.display_trace_home_ft.get())
            
        if who == "boiler": 
            self.display_trace_to_boiler.set(not self.display_trace_to_boiler.get())
            self.display_trace_in_boiler.set(not self.display_trace_in_boiler.get())
            self.display_trace_from_boiler.set(not self.display_trace_from_boiler.get())
            self.display_trace_boiler_ft.set(not self.display_trace_boiler_ft.get())

        if who == "states":
            self.display_trace_pump_boiler.set(not self.display_trace_pump_boiler.get())
            self.display_trace_pump_home.set(not self.display_trace_pump_home.get()) 
            self.display_trace_boiler_on.set(not self.display_trace_boiler_on.get()) 
            self.display_trace_pac_on.set(not self.display_trace_pac_on.get()) 
            
        if who == "zero": 
            self.display_trace_salon.set(False)
            self.display_trace_bureau.set(False)
            self.display_trace_ext.set(False)
        
            self.display_trace_from_pac.set(False)
            self.display_trace_to_pac.set(False)
            self.display_trace_from_accu.set(False)
            self.display_trace_pac_ft.set(False)
            
            self.display_trace_on_bypass.set(False)
            self.display_trace_to_home.set(False)
            self.display_trace_from_home_rez.set(False)
            self.display_trace_from_home_1er.set(False)
            self.display_trace_from_home.set(False)
            self.display_trace_from_bypass.set(False)
            self.display_trace_home_ft.set(False)
            
            self.display_trace_to_boiler.set(False)
            self.display_trace_in_boiler.set(False)
            self.display_trace_from_boiler.set(False)
            self.display_trace_boiler_ft.set(False)
            
        if who == "all": 
            self.display_trace_salon.set(True)
            self.display_trace_bureau.set(True)
            self.display_trace_ext.set(True)
        
            self.display_trace_from_pac.set(True)
            self.display_trace_to_pac.set(True)
            self.display_trace_from_accu.set(True)
            self.display_trace_pac_ft.set(True)
            
            self.display_trace_on_bypass.set(True)
            self.display_trace_to_home.set(True)
            self.display_trace_from_home_rez.set(True)
            self.display_trace_from_home_1er.set(True)
            self.display_trace_from_home.set(True)
            self.display_trace_from_bypass.set(True)
            self.display_trace_home_ft.set(True)
            
            self.display_trace_to_boiler.set(True)
            self.display_trace_in_boiler.set(True)
            self.display_trace_from_boiler.set(True)
            self.display_trace_boiler_ft.set(True)
        
        self.change_curves_on_display()


    def apply_y_scale_change(self, v_choice, ask_window, get_y_min, get_y_max, get_graduation_step):
        
        # fermer la fenêtre
        """Applique le choix de la fenêtre Zoom y : « ok » = échelle saisie, « default » = échelle automatique."""
        ask_window.destroy()
        self.zoom_active = False
        self.zoom_y_active = False
        
        # bouton OK
        if v_choice == "ok":
            # vérifier les limites
            if get_y_min > get_y_max:
                # limites incorrectes : rien n'est changé
                msg = "la valeur de y min doit être plus petite que y max"
                messagebox.showwarning("Erreur", msg)
            else:
                # limites correctes : appliquer le zoom en température
                self.echelle_y_min = get_y_min
                self.echelle_y_max = get_y_max
                self.graduation_step = get_graduation_step
                self.zoom_active = True
                self.zoom_y_active = True
                self.n_passe -= 1
                self.refresh_display()
            
        elif v_choice == "default":
            # graduation recalculée automatiquement
            self.graduation_step = self.get_y_graduation_step(self.echelle_y_min, self.echelle_y_max)

    def supress_all_zooms(self):

        # relire les données et redessiner (les curseurs sont gardés)
        """Supprime les zooms en temps et en température et relit les données (les curseurs sont gardés)."""
        self.zoom_active = False
        self.zoom_y_active = False
        self.zoom_t_end = None
        self.n_passe -= 1
        self.graduation_step = self.get_y_graduation_step(self.echelle_y_min, self.echelle_y_max)
        self.refresh_data_and_display(self.NBRE_DAYS_ON_GRAPH)


    # ---------- souris : zoom (bouton gauche) et curseurs verticaux (bouton droit) — v0.19 ----------
    def in_plot(self, event):
        """True si l'événement souris est dans la zone du graphique."""
        return self.X_MIN <= event.x <= self.X_MAX and self.Y_MAX <= event.y <= self.Y_MIN

    def clamp_xy(self, x, y):
        """Ramène (x, y) dans la zone du graphique."""
        return min(max(x, self.X_MIN), self.X_MAX), min(max(y, self.Y_MAX), self.Y_MIN)

    def x_to_time(self, x):
        """Position x (pixels) -> date en secondes (timestamp)."""
        return (x - self.X_MIN) * (self.echelle_x_max - self.echelle_x_min) / (self.X_MAX - self.X_MIN) + self.echelle_x_min

    def time_to_x(self, t):
        """Date en secondes (timestamp) -> position x (pixels)."""
        return (t - self.echelle_x_min) * (self.X_MAX - self.X_MIN) / (self.echelle_x_max - self.echelle_x_min) + self.X_MIN

    def y_to_celsius(self, y):
        """Position y (pixels) -> température en °C."""
        return (y - self.Y_MIN) * (self.echelle_y_max - self.echelle_y_min) / (self.Y_MAX - self.Y_MIN) + self.echelle_y_min

    def celsius_to_y(self, c):
        """Température en °C -> position y (pixels)."""
        return (c - self.echelle_y_min) * (self.Y_MAX - self.Y_MIN) / (self.echelle_y_max - self.echelle_y_min) + self.Y_MIN

    def nearest_record(self, t):
        """Mesure affichée la plus proche du temps t (timestamp), ou None."""
        times = getattr(self, "graph_times", None)
        if not times:
            return None
        i = bisect_left(times, t)
        candidates = [j for j in (i - 1, i) if 0 <= j < len(times)]
        j = min(candidates, key=lambda k: abs(times[k] - t))
        return self.data_for_graph[j]

    @staticmethod
    def format_duration(seconds):
        """Durée en secondes -> texte court : « 2 j 5 h », « 3 h 05 » ou « 12 min »."""
        seconds = int(round(abs(seconds)))
        d, r = divmod(seconds, 86400)
        h, r = divmod(r, 3600)
        m = r // 60
        if d:
            return f"{d} j {h} h"
        if h:
            return f"{h} h {m:02d}"
        return f"{m} min"

    # v0.25 : mode All data -> mesures de la période zoomée lues dans la db
    MAX_DAYS_FULL_DETAIL = 92   # au-delà : moyennes (~1 point par pixel) pour rester rapide

    def load_detail(self, time_begin, time_end):
        """Remplace data_from_db par les mesures entre time_begin et time_end : toutes les mesures
        si la période fait au plus MAX_DAYS_FULL_DETAIL jours, sinon des moyennes plus fines qu'avant."""
        self.cnv.create_text(int(self.cnv_w/2), int(self.cnv_h/2), font = self.FONT_TEXT, fill = self.FG_COLOR_WAIT,
                             text = "... loading data ...", tags = "loading")
        self.cnv.update_idletasks()
        if (time_end - time_begin) <= timedelta(days=self.MAX_DAYS_FULL_DETAIL):
            rows = self.mysql_logger.get_temp_between(time_begin, time_end)
        else:
            rows = self.mysql_logger.get_all_temp_for_graph(max(500, int(self.X_MAX - self.X_MIN)), time_begin, time_end)[0]
        self.cnv.delete("loading")
        if len(rows) < 2:
            return False
        self.data_from_db = rows
        self.id_first_fromdb_record = rows[0][20]
        self.id_last_fromdb_record = rows[-1][20]
        self.nbre_records_in_data_from_db = len(rows)
        return True

    def zoom_on_time(self, time_begin, time_end):
        """Affiche seulement les mesures entre time_begin et time_end (datetime). False si aucune mesure."""
        rows = [row for row in self.data_from_db if time_begin <= row[19] <= time_end]
        if len(rows) < 2:
            return False
        self.id_first_displayed_record = rows[0][20]
        self.id_last_displayed_record = rows[-1][20]
        self.nbre_hours_on_graph = (time_end - time_begin).total_seconds() / 3600
        self.zoom_t_end = time_end
        return True

    def on_left_press(self, event):
        """Bouton gauche enfoncé : début du rectangle de zoom dans le graphique ;
        à gauche ou à droite du graphique : défilement d'une mesure.
        """
        self.mouse_x, self.mouse_y = event.x, event.y
        if self.in_plot(event):
            self.drag_start = (event.x, event.y)
            self.cnv.delete("zoom_rect")
            self.cnv.create_rectangle(event.x, event.y, event.x, event.y, dash=(2, 4),
                                      outline=self.RECTANGLE_COLOR, width=2, tags="zoom_rect")
            return
        self.drag_start = None
        # clic à gauche ou à droite du graphique : défilement d'une mesure
        if event.x < self.X_MIN and self.mouse_scroll_left and (self.id_first_displayed_record > self.id_first_fromdb_record):
            self.id_first_displayed_record -= 1
            self.id_last_displayed_record -= 1
            self.zoom_t_end = None
            self.refresh_display()
            self.cnv.configure(cursor = "sb_left_arrow")
        if event.x > self.X_MAX and self.mouse_scroll_right and (self.id_last_displayed_record < self.id_last_fromdb_record):
            self.id_first_displayed_record += 1
            self.id_last_displayed_record += 1
            self.zoom_t_end = None
            self.refresh_display()
            self.cnv.configure(cursor = "sb_right_arrow")

    def on_left_drag(self, event):
        """Bouton gauche glissé : agrandit le rectangle de zoom et affiche la période sélectionnée."""
        if self.drag_start is None:
            return
        x0, y0 = self.drag_start
        x, y = self.clamp_xy(event.x, event.y)
        self.cnv.coords("zoom_rect", x0, y0, x, y)
        # indiquer la plage de temps sélectionnée
        self.cnv.delete("zoom_info")
        if abs(x - x0) >= 10:
            t0, t1 = sorted((self.x_to_time(x0), self.x_to_time(x)))
            txt = "".join([datetime.fromtimestamp(t0).strftime("%d.%m %H:%M"), " → ",
                           datetime.fromtimestamp(t1).strftime("%d.%m %H:%M"),
                           "  (", self.format_duration(t1 - t0), ")"])
            self.cnv.create_text((x0 + x) / 2, min(y0, y) - 10, text=txt, fill=self.RECTANGLE_COLOR, tags="zoom_info")

    def on_left_release(self, event):
        """Bouton gauche relâché : zoom sur la période du rectangle (et en température si le rectangle
        est assez haut). En mode All data, les mesures de la période sont relues dans la base.
        """
        if self.drag_start is None:
            return
        x0, y0 = self.drag_start
        self.drag_start = None
        self.cnv.delete("zoom_rect")
        self.cnv.delete("zoom_info")
        x1, y1 = self.clamp_xy(event.x, event.y)
        if abs(x1 - x0) < 10:
            return   # simple clic : pas de zoom
        t_begin = datetime.fromtimestamp(self.x_to_time(min(x0, x1))).replace(microsecond=0)
        t_end = datetime.fromtimestamp(self.x_to_time(max(x0, x1))).replace(microsecond=0)
        self.kill_repetition_job()
        # v0.25 : en mode All data, recharger les mesures de la période depuis la db
        if self.all_data_mode:
            self.load_detail(t_begin, t_end)
        if not self.zoom_on_time(t_begin, t_end):
            self._job = self.tk_root.after(self.t_pause, self.refresh_display)
            return
        if abs(y1 - y0) >= 10:
            # rectangle haut aussi : zoom en température, arrondi à la graduation
            c_low, c_high = self.y_to_celsius(max(y0, y1)), self.y_to_celsius(min(y0, y1))
            step = self.get_y_graduation_step(c_low, c_high)
            self.echelle_y_min = floor(c_low / step) * step
            self.echelle_y_max = ceil(c_high / step) * step
            self.graduation_step = step
            self.zoom_y_active = True
        else:
            # rectangle plat : zoom en temps seulement, échelle y recalculée
            self.zoom_y_active = False
        self.zoom_active = True
        self.n_passe -= 1
        self.refresh_display()

    def on_right_press(self, event):
        """Bouton droit enfoncé : supprime le curseur vertical cliqué, sinon commence à en placer un."""
        self.right_mode = None
        if not self.in_plot(event):
            return
        # clic droit sur un curseur existant -> le supprimer
        for t in self.cursor_times:
            if abs(self.time_to_x(t) - event.x) <= 5:
                self.cursor_times.remove(t)
                self.draw_cursors()
                return
        self.right_mode = "new"
        self.cnv.delete("cursor_tmp")
        self.cnv.create_line(event.x, self.Y_MIN, event.x, self.Y_MAX, fill=self.CURSOR_X_COLOR,
                             dash=(2, 4), width=2, tags="cursor_tmp")

    def on_right_drag(self, event):
        """Bouton droit glissé : déplace le curseur vertical en cours de placement."""
        if self.right_mode != "new":
            return
        x, _ = self.clamp_xy(event.x, event.y)
        self.cnv.coords("cursor_tmp", x, self.Y_MIN, x, self.Y_MAX)
        self.get_mouse_cursor_label(event)

    def on_right_release(self, event):
        """Bouton droit relâché : place le curseur vertical sur la mesure la plus proche."""
        if self.right_mode != "new":
            return
        self.right_mode = None
        self.cnv.delete("cursor_tmp")
        x, _ = self.clamp_xy(event.x, event.y)
        rec = self.nearest_record(self.x_to_time(x))     # le curseur s'accroche sur une mesure
        if rec is None:
            return
        self.cursor_times.append(rec[19].timestamp())
        self.cursor_times.sort()
        self.draw_cursors()

    def on_middle_press(self, event):
        """Bouton du milieu : supprime les curseurs et les zooms."""
        self.remove_cursors()
        self.supress_all_zooms()

    def draw_cursors(self):
        """Dessine les curseurs verticaux : date/heure en haut, écart entre curseurs voisins,
        et un point sur chaque courbe affichée à l'endroit où le curseur la coupe."""
        self.cnv.delete("cursor")
        prev_x, prev_t = None, None
        for t in self.cursor_times:
            if not (self.echelle_x_min <= t <= self.echelle_x_max):
                prev_x, prev_t = None, None
                continue
            x = self.time_to_x(t)
            self.cnv.create_line(x, self.Y_MIN, x, self.Y_MAX, fill=self.CURSOR_X_COLOR,
                                 dash=(2, 4), width=2, tags="cursor")
            self.cnv.create_text(x, self.Y_MAX - 10, text=datetime.fromtimestamp(t).strftime("%d.%m.%y %H:%M"),
                                 fill=self.CURSOR_X_COLOR, font=self.FONT_LABEL, tags="cursor")
            if prev_x is not None:
                self.cnv.create_line(prev_x, self.Y_MAX + 8, x, self.Y_MAX + 8, arrow=tk.BOTH,
                                     fill=self.CURSOR_X_COLOR, tags="cursor")
                self.cnv.create_text((prev_x + x) / 2, self.Y_MAX + 18, text="Δ " + self.format_duration(t - prev_t),
                                     fill=self.CURSOR_X_COLOR, font=self.FONT_LABEL, tags="cursor")
            prev_x, prev_t = x, t
            rec = self.nearest_record(t)
            if rec is None:
                continue
            for name, shown, value, color in self.get_curves():
                v = value(rec) if shown.get() else None
                if v is not None and self.echelle_y_min <= v <= self.echelle_y_max:
                    y = self.celsius_to_y(v)
                    self.cnv.create_oval(x - 4, y - 4, x + 4, y + 4, fill=color, outline="black", tags="cursor")

    def on_mouse_move(self, event):
        """Souris déplacée : met à jour l'étiquette sous la souris et la forme du pointeur
        (flèche de défilement hors du graphique).
        """
        if abs(event.x - self.mouse_x) > 2:
            self.get_mouse_cursor_label(event)
        if event.x < self.X_MIN and (self.id_first_displayed_record > self.id_first_fromdb_record):
            self.cnv.configure(cursor = "sb_left_arrow")
            self.mouse_scroll_left = True
        elif event.x > self.X_MAX and (self.id_last_displayed_record < self.id_last_fromdb_record):
            self.cnv.configure(cursor = "sb_right_arrow")
            self.mouse_scroll_right = True
        else:
            self.cnv.configure(cursor = "tcross black")
            self.mouse_scroll_left = False
            self.mouse_scroll_right = False


    # ---------- adaptation à la taille de la fenêtre — v0.20 ----------
    def maximize_window(self):
        """v1.1 : fenêtre maximisée. Windows : state('zoomed') ; Linux / Raspberry Pi : attribut -zoomed."""
        try:
            self.tk_root.state("zoomed")
            return
        except tk.TclError:
            pass
        try:
            self.tk_root.attributes("-zoomed", True)
        except tk.TclError:
            pass   # gestionnaire de fenêtres qui ne le permet pas : on garde 90 % de l'écran

    def update_plot_geometry(self):
        """Marges et limites du graphique d'après la taille actuelle du canvas."""
        self.V_PADX = max(70, 100 * self.scale)
        self.V_PADY = max(50, 75 * self.scale)
        self.X_MIN = self.V_PADX
        self.X_MAX = max(self.X_MIN + 50, self.cnv_w - self.V_PADX)
        self.Y_MAX = self.V_PADY
        self.Y_MIN = max(self.Y_MAX + 50, self.cnv_h - self.V_PADY)

    def on_root_resize(self, event):
        # Tk envoie aussi les <Configure> de tous les widgets enfants : ne garder que la fenêtre
        """Fenêtre redimensionnée : ajuste la taille des polices et la géométrie du graphique."""
        if event.widget is not self.tk_root:
            return
        scale = min(event.width / self.max_width, event.height / self.max_height)
        if abs(scale - self.scale) > 0.01:
            self.scale = scale
            for f, base_size in self.font_bases:
                f.configure(size = max(8, int(base_size * scale)))
            self.update_plot_geometry()
            self.schedule_redraw()

    def on_canvas_resize(self, event):
        """Canvas redimensionné : recalcule la géométrie du graphique et programme un nouveau dessin."""
        if (event.width, event.height) == (self.cnv_w, self.cnv_h):
            return
        self.cnv_w, self.cnv_h = event.width, event.height
        self.update_plot_geometry()
        self.schedule_redraw()

    def schedule_redraw(self):
        # attendre que l'utilisateur ait fini de redimensionner avant de redessiner
        """Programme un nouveau dessin 250 ms après le dernier redimensionnement."""
        if self._resize_job is not None:
            self.tk_root.after_cancel(self._resize_job)
        self._resize_job = self.tk_root.after(250, self.redraw_after_resize)

    def redraw_after_resize(self):
        """Redessine le graphique après un redimensionnement (pas pendant un zoom ou un placement de curseur)."""
        self._resize_job = None
        if not getattr(self, "data_from_db", None):
            return            # données pas encore chargées
        if self.drag_start is not None or self.right_mode is not None:
            self.schedule_redraw()   # zoom ou curseur en cours : réessayer plus tard
            return
        self.kill_repetition_job()
        self.n_passe -= 1
        self.refresh_display()

    # v1.3 : courbes de la table tmonitor_curves (clé = suffixe de display_trace_..., libellé)
    START_CURVES = [
        ("salon", "Salon (t12)"), ("bureau", "Bureau (t13)"), ("ext", "Extérieur (t14)"),
        ("from_pac", "From PAC (t0)"), ("to_pac", "To PAC (t1)"), ("from_accu", "From accu (t2)"),
        ("pac_ft", "PAC from-to (t0 - t1)"), ("on_bypass", "On bypass (t3)"), ("to_home", "To home (t4)"),
        ("from_home_rez", "From home rez (t5)"), ("from_home_1er", "From home 1er (t6)"),
        ("from_home", "From home (t7)"), ("from_bypass", "From bypass (t8)"), ("home_ft", "Home from-to (t4 - t7)"),
        ("to_boiler", "To boiler (t9)"), ("in_boiler", "In boiler (t10)"), ("from_boiler", "From boiler (t11)"),
        ("boiler_ft", "Boiler from-to (t11 - t9)"), ("pump_boiler", "Pompe boiler (s10)"),
        ("pump_home", "Pompe home (s11)"), ("pac_on", "PAC on-off (s20)"), ("boiler_on", "Boiler on-off (s21)"),
    ]

    def save_curves_at_start(self):
        """Menu Curves -> Save as startup : les courbes affichées maintenant seront affichées au prochain lancement."""
        curves = [(key, txt, no, int(bool(getattr(self, "display_trace_" + key).get())))
                  for no, (key, txt) in enumerate(self.START_CURVES, start=1)]
        err = self.mysql_logger.save_curves_at_start(curves)
        if err:
            messagebox.showerror("Save as startup",
                                 "Impossible d'enregistrer dans la table tmonitor_curves :\n" + err +
                                 "\n\nLa table existe-t-elle (create_tmonitor_curves.sql) et l'utilisateur "
                                 "a-t-il le droit INSERT / UPDATE ?")
        else:
            shown = [txt for key, txt, no, v in curves if v]
            messagebox.showinfo("Save as startup", "Courbes affichées au prochain lancement :\n\n" +
                                ("\n".join(shown) if shown else "(aucune)"))

    def get_curves(self):
        """Courbes de température : (nom, affichée ?, fonction valeur(mes) ou None, couleur)."""
        def col(i):
            """Valeur de la colonne i (None si -333 = pas de mesure)."""
            return lambda m: m[i] if m[i] != -333 else None
        def diff(a, b):
            """Différence colonne a - colonne b (None si une des deux manque)."""
            return lambda m: m[a] - m[b] if m[a] != -333 and m[b] != -333 else None
        return [
            ("Salon", self.display_trace_salon, col(12), self.COLOR_SALON),
            ("Bureau", self.display_trace_bureau, col(13), self.COLOR_BUREAU),
            ("Extérieur", self.display_trace_ext, col(14), self.COLOR_EXT),
            ("From PAC", self.display_trace_from_pac, col(0), self.COLOR_FROM_PAC),
            ("To PAC", self.display_trace_to_pac, col(1), self.COLOR_TO_PAC),
            ("From accu", self.display_trace_from_accu, col(2), self.COLOR_FROM_ACCU),
            ("PAC from-to", self.display_trace_pac_ft, diff(0, 1), self.COLOR_FT_PAC),
            ("On bypass", self.display_trace_on_bypass, col(3), self.COLOR_ON_BYPASS),
            ("To home", self.display_trace_to_home, col(4), self.COLOR_TO_HOME),
            ("From home rez", self.display_trace_from_home_rez, col(5), self.COLOR_FROM_REZ),
            ("From home 1er", self.display_trace_from_home_1er, col(6), self.COLOR_FROM_1ER),
            ("From home", self.display_trace_from_home, col(7), self.COLOR_FROM_HOME),
            ("From bypass", self.display_trace_from_bypass, col(8), self.COLOR_FROM_BYPASS),
            ("Home from-to", self.display_trace_home_ft, diff(4, 7), self.COLOR_FT_HOME),
            ("To boiler", self.display_trace_to_boiler, col(9), self.COLOR_TO_BOILER),
            ("In boiler", self.display_trace_in_boiler, col(10), self.COLOR_IN_BOILER),
            ("From boiler", self.display_trace_from_boiler, col(11), self.COLOR_FROM_BOILER),
            ("Boiler from-to", self.display_trace_boiler_ft, diff(11, 9), self.COLOR_FT_BOILER),
        ]

    def find_curve_under_mouse(self, event, tolerance_px=6):
        """Retourne (nom, valeur, date, couleur) de la courbe affichée la plus proche du curseur, ou None."""
        if not getattr(self, "graph_times", None) or self.echelle_x_max <= self.echelle_x_min:
            return None
        sec_per_px = (self.echelle_x_max - self.echelle_x_min) / (self.X_MAX - self.X_MIN)
        t_mouse = (event.x - self.X_MIN) * sec_per_px + self.echelle_x_min
        # mesures situées à +/- 3 pixels du curseur (les données sont triées par date)
        times = self.graph_times
        i0 = bisect_left(times, t_mouse - 3 * sec_per_px)
        i1 = bisect_right(times, t_mouse + 3 * sec_per_px)
        window = self.data_for_graph[i0:i1]
        # v0.22 : en zoom, les mesures sont espacées de plusieurs pixels et il n'y en a souvent aucune
        # sous le curseur -> on prend aussi les 2 mesures qui encadrent la souris et on interpole
        # la courbe entre elles, exactement comme le segment dessiné
        j = bisect_right(times, t_mouse)
        before = self.data_for_graph[j - 1] if j > 0 else None
        after = self.data_for_graph[j] if j < len(times) else None
        if before is not None and after is not None and times[j] - times[j - 1] > getattr(self, "gap_max", 900):
            before = after = None          # trou dans les données : aucun segment dessiné ici
        candidates = window + [m for m in (before, after) if m is not None]
        if not candidates:
            return None
        nearest = min(candidates, key=lambda m: abs(m[19].timestamp() - t_mouse))
        y_val_to_pix = (self.Y_MAX - self.Y_MIN) / (self.echelle_y_max - self.echelle_y_min)
        def to_y(v):
            """Température en °C -> position y (pixels)."""
            return y_val_to_pix * (v - self.echelle_y_min) + self.Y_MIN
        best = None
        for name, shown, value, color in self.get_curves():
            if not shown.get():
                continue
            ys = [to_y(v) for v in (value(m) for m in window) if v is not None]
            if before is not None and after is not None:
                vb, va = value(before), value(after)
                if vb is not None and va is not None:
                    tb, ta = times[j - 1], times[j]
                    v_interp = vb + (va - vb) * (t_mouse - tb) / (ta - tb) if ta > tb else vb
                    ys.append(to_y(v_interp))
            if not ys:
                continue
            # distance à la bande verticale couverte par la courbe à cet endroit (gère les pics)
            dist = max(0, min(ys) - event.y, event.y - max(ys))
            if dist <= tolerance_px and (best is None or dist < best[0]):
                v = value(nearest)
                if v is None:      # mesure la plus proche invalide (-333) : prendre la voisine valide
                    v = next((value(m) for m in sorted(candidates, key=lambda m: abs(m[19].timestamp() - t_mouse))
                              if value(m) is not None), None)
                best = (dist, name, v, nearest[19], color)
        if best is None or best[2] is None:
            return None
        return best[1:]

    def get_mouse_cursor_label(self, event):
        """Affiche près de la souris la date, la température et, si la souris est sur une courbe,
        le nom de la courbe et la valeur de la mesure.
        """
        shift = 0
        color = "black"
        degres_celsius = (event.y - self.Y_MIN) * (self.echelle_y_max - self.echelle_y_min) / (self.Y_MAX - self.Y_MIN) + self.echelle_y_min
        date_heure_seconds = (event.x - self.X_MIN) * (self.echelle_x_max - self.echelle_x_min) / (self.X_MAX - self.X_MIN) + self.echelle_x_min
        date_heure = datetime.fromtimestamp(date_heure_seconds).strftime('%Y-%m-%d \n%H:%M:%S')
        lines = []
        if event.x >= self.X_MIN - 3 and event.x <= self.X_MAX + 3 and event.y >= self.Y_MAX - 3 and event.y <= self.Y_MIN + 3:
            # v0.17 : si le curseur est sur une courbe -> nom de la courbe, date et valeur de la mesure
            curve = self.find_curve_under_mouse(event) if self.display_valeur_nom.get() else None
            if curve is not None:
                name, value, date_mes, color = curve
                lines.append(name)
                date_heure = date_mes.strftime('%Y-%m-%d \n%H:%M:%S')
                degres_celsius = value
            if self.display_valeur_x.get():
                lines.append(date_heure)
            if self.display_valeur_y.get():
                lines.append("".join([str("{0:.1f}".format(degres_celsius)), " °C"]))
        lbl_text = "\n".join(lines)
        shift = 10 * lbl_text.count("\n") + (10 if lbl_text else 0)
        self.cnv.delete(self.mouse_info)
        self.mouse_info = self.cnv.create_text(event.x + 8, event.y - shift, text = lbl_text, anchor='w', fill = color)
    
    def remove_cursors(self):
        """Supprime tous les curseurs verticaux."""
        self.cursor_times.clear()
        self.cnv.delete("cursor")
        
    def get_y_graduation_step(self, sc_y_min, sc_y_max):
        """Pas de graduation de l'axe des températures pour environ 9 divisions
        (entier si possible, sinon 0.5 ou 0.25).
        """
        nbre_div = 9
        etendue_echelle = abs(sc_y_max - sc_y_min)
        division = etendue_echelle / nbre_div
        if division >= 1:
            n = floor(division)
        else:
            if division > 0.25 :
                n = 0.5
            else:
                n = 0.25
        return n
        

    def get_minmax_echelle_y(self, graph_data):

        # min et max des courbes affichées
        """Échelle des températures arrondie à la graduation, d'après les courbes affichées.
        Renvoie (y_min, y_max, graduation_step).
        """
        y_max = -99999
        y_min = 99999
        
        for t in graph_data:

            # afficheurs
            if self.display_trace_salon.get() and t[12] != -333:
                y_min = min(y_min, t[12])
                y_max = max(y_max, t[12])
                
            if self.display_trace_bureau.get() and t[13] != -333:
                y_min = min(y_min, t[13])
                y_max = max(y_max, t[13])
                
            if self.display_trace_ext.get() and t[14] != -333:
                y_min = min(y_min, t[14])
                y_max = max(y_max, t[14])
            
            # PAC
            if self.display_trace_from_pac.get() and t[0] != -333:
                y_min = min(y_min, t[0])
                y_max = max(y_max, t[0])
                
            if self.display_trace_to_pac.get() and t[1] != -333:
                y_min = min(y_min, t[1])
                y_max = max(y_max, t[1])
                
            if self.display_trace_from_accu.get() and t[2] != -333:
                y_min = min(y_min, t[2])
                y_max = max(y_max, t[2])
                
            if self.display_trace_pac_ft.get() and t[0] != -333 and t[1] != -333:
                t_delta_pas = t[0] - t[1]
                y_min = min(y_min, t_delta_pas)
                y_max = max(y_max, t_delta_pas)
                
            # home
            if self.display_trace_on_bypass.get() and t[3] != -333:
                y_min = min(y_min, t[3])
                y_max = max(y_max, t[3])
                
            if self.display_trace_to_home.get() and t[4] != -333:
                y_min = min(y_min, t[4])
                y_max = max(y_max, t[4])
                
            if self.display_trace_from_home_rez.get() and t[5] != -333:
                y_min = min(y_min, t[5])
                y_max = max(y_max, t[5])
                
            if self.display_trace_from_home_1er.get() and t[6] != -333:
                y_min = min(y_min, t[6])
                y_max = max(y_max, t[6])
                
            if self.display_trace_from_home.get() and t[7] != -333:
                y_min = min(y_min, t[7])
                y_max = max(y_max, t[7])
                
            if self.display_trace_from_bypass.get() and t[8] != -333:
                y_min = min(y_min, t[8])
                y_max = max(y_max, t[8])
                
            if self.display_trace_home_ft.get() and t[4] != -333 and t[7] != -333:
                t_delta_home = t[4] - t[7]
                y_min = min(y_min, t_delta_home)
                y_max = max(y_max, t_delta_home)
                
            # boiler
            if self.display_trace_to_boiler.get() and t[9] != -333:
                y_min = min(y_min, t[9])
                y_max = max(y_max, t[9])
                 
            if self.display_trace_in_boiler.get() and t[10] != -333:
                y_min = min(y_min, t[10])
                y_max = max(y_max, t[10])
                
            if self.display_trace_from_boiler.get() and t[11] != -333:
                y_min = min(y_min, t[11])
                y_max = max(y_max, t[11])
                
            if self.display_trace_boiler_ft.get() and t[9] != -333 and t[11] != -333:
                t_delta_boiler = t[11] - t[9]
                y_min = min(y_min, t_delta_boiler)
                y_max = max(y_max, t_delta_boiler)
        
        if y_max < y_min:
            y_max = 20
            y_min = 0
                
        graduation_step = self.get_y_graduation_step(y_min , y_max)        
            
                
        if self.display_trace_pump_boiler.get() or self.display_trace_pump_home.get() or self.display_trace_boiler_on.get() or self.display_trace_pac_on.get():
            y_min_ret = (y_min // graduation_step) * graduation_step  - 1 * graduation_step
            y_max_ret = (y_max // graduation_step) * graduation_step
        else:
            y_min_ret = (y_min // graduation_step) * graduation_step  
            y_max_ret = (y_max // graduation_step) * graduation_step
            
        if y_max > 0:
            y_max_ret += graduation_step
        
        return y_min_ret, y_max_ret, graduation_step


    def color_from_rgb(self, rgb):
        """translates an rgb tuple of int to a tkinter friendly color code
        """
        return "#%02x%02x%02x" % rgb   


    def about(self):
        """Menu Help > About : version, statut et auteur."""
        messagebox.showinfo \
            ("Monitor", "".join([ \
            "Version: ", self.VERSION_NO, " du ", self.VERSION_DATE, "\n", \
            "Status: ", self.VERSION_STATUS, "\n", \
            "Author: ", self.VERSION_AUTEUR, "\n\n", \
            "Note: \n", self.VERSION_DESCRIPTION, "\n"])
            )

    def aide(self):
        """Menu Help > Help : utilisation de la souris sur le graphique."""
        messagebox.showinfo("Monitor - aide", "\n".join([
            "Souris sur le graphique :",
            "",
            "• Bouton gauche, glisser : zoom sur la zone sélectionnée",
            "    – rectangle plat : zoom en temps seulement",
            "    – rectangle haut : zoom en temps et en température",
            "• Bouton droit : placer un curseur vertical (on peut glisser avant de relâcher)",
            "• Bouton droit sur un curseur : le supprimer",
            "• Bouton du milieu : supprimer les zooms et les curseurs",
            "• Clic à gauche / à droite du graphique : défiler d'une mesure",
            "",
            "Menu Mesures : No Zoom, No cursors, Étiquette (nom de la courbe sous la souris).",
            "Menu Sensors : liste des capteurs DS18B20 détectés et leur désignation."]))
        
    def versions(self):
        """Non utilisée (réservée)."""
        pass

    W1_DIR = Path("/sys/bus/w1/devices")
    ERR = -333    # valeur enregistrée par le logger quand une mesure manque

    def get_sensor_list(self):
        """Construit la liste des capteurs DS18B20 à afficher.

        - Moniteur sur le Pi (bus 1-wire local) : capteurs réellement présents sur le bus,
          y compris ceux inconnus de tsensor.
        - Moniteur sur le PC : pas d'accès au bus -> un capteur connu est considéré comme
          détecté si sa dernière mesure dans tlog est valide (≠ -333).
        Retourne (lignes, texte_source), lignes = [(id, champ, désignation, valeur, état), ...]
        """
        known = {sid: (field, txt) for sid, field, txt in self.mysql_logger.get_ds18b20_sensors() if sid}
        ts, last = self.mysql_logger.get_last_values([f for f, _ in known.values()])

        def val_txt(field):
            """Dernière valeur du champ, en texte (« — » si absente ou en erreur)."""
            v = last.get(field)
            return "—" if v is None or v <= self.ERR else f"{v:.1f} °C"

        rows = []
        if self.W1_DIR.is_dir():
            on_bus = sorted(d.name for d in self.W1_DIR.glob("28-*"))
            for sid in on_bus:
                if sid in known:
                    field, txt = known[sid]
                    rows.append((sid, field, txt, val_txt(field), "détecté"))
                else:
                    rows.append((sid, "", "(inconnu)", "—", "détecté, inconnu"))
            for sid, (field, txt) in known.items():
                if sid not in on_bus:
                    rows.append((sid, field, txt, val_txt(field), "absent du bus"))
            source = f"Bus 1-wire local ({len(on_bus)} capteurs détectés)"
        else:
            for sid, (field, txt) in known.items():
                v = last.get(field)
                ok = v is not None and v > self.ERR
                rows.append((sid, field, txt, val_txt(field), "détecté" if ok else "pas de mesure"))
            n_ok = sum(1 for r in rows if r[4] == "détecté")
            source = (f"D'après la dernière mesure de tlog ({n_ok} capteurs détectés)\n"
                      "Les capteurs inconnus de tsensor ne sont visibles que depuis le Pi.")
        if ts is not None:
            source += f"\nDernière mesure : {ts:%d.%m.%Y %H:%M:%S}"
        return rows, source

    def show_sensors(self):
        """Menu Sensors > DS18B20... : fenêtre avec la liste des capteurs (bouton pour l'actualiser)."""
        win = tk.Toplevel(self.tk_root)
        win.title("Capteurs DS18B20")
        win.transient(self.tk_root)

        lbl = tk.Label(win, justify="left", anchor="w", font=self.FONT_MENU)
        lbl.pack(fill="x", padx=10, pady=(10, 5))

        cols = ("id", "champ", "designation", "valeur", "etat")
        heads = ("ID 1-wire", "Champ", "Désignation", "Dernière valeur", "État")
        widths = (170, 60, 200, 120, 140)
        style = ttk.Style(win)
        style.configure("Sensors.Treeview", font=self.FONT_MENU, rowheight=self.FONT_MENU.metrics("linespace") + 6)
        tree = ttk.Treeview(win, columns=cols, show="headings", style="Sensors.Treeview")
        for c, h, w in zip(cols, heads, widths):
            tree.heading(c, text=h)
            tree.column(c, width=w, anchor="w")
        tree.tag_configure("inconnu", foreground="dark orange")
        tree.tag_configure("absent", foreground="red")
        tree.pack(fill="both", expand=True, padx=10)

        def fill():
            """Remplit le tableau des capteurs."""
            tree.delete(*tree.get_children())
            rows, source = self.get_sensor_list()
            for r in rows:
                tag = "inconnu" if "inconnu" in r[4] else ("absent" if r[4] != "détecté" else "")
                tree.insert("", "end", values=r, tags=(tag,))
            tree.configure(height=max(5, min(len(rows), 25)))
            lbl.configure(text=source)

        btns = tk.Frame(win)
        btns.pack(pady=10)
        tk.Button(btns, text="Rafraîchir", command=fill).pack(side="left", padx=5)
        tk.Button(btns, text="Fermer", command=win.destroy).pack(side="left", padx=5)
        fill()

    def kill_repetition_job(self):
        """Annule le rafraîchissement programmé (tk.after), s'il y en a un."""
        if self._job is not None:
            self.tk_root.after_cancel(self._job)
            self._job = None
    
    def on_exit(self):
        """Menu File > Exit : arrête le rafraîchissement et ferme la fenêtre."""
        self.kill_repetition_job()
        self.tk_root.destroy()

################################################################################################################################################################################

if __name__ == '__main__':

    tk_root = tk.Tk()
    main = Main(tk_root)
        
    tk_root.mainloop()
    
    if main._job is not None:
        main.tk_root.after_cancel(main._job)
        main._job = None


