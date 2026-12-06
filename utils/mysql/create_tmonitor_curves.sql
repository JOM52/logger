-- =============================================================================
-- Table tmonitor_curves : courbes affichées au lancement de monitor.py (v1.2)
--   shown = 1 -> courbe affichée au démarrage, 0 -> masquée (le menu Curves permet
--   toujours de les afficher / masquer ensuite).
-- Relançable sans risque : la table n'est créée que si elle n'existe pas et
-- INSERT IGNORE ne remplace pas une ligne déjà présente.
-- Valeurs initiales = celles qui étaient écrites en dur dans monitor.py.
--
-- Sur le Pi :  mariadb -u root -p logger < create_tmonitor_curves.sql
-- Ensuite, par exemple :
--   UPDATE tmonitor_curves SET shown = 1 WHERE curve_key = 'from_pac';
--   SELECT * FROM tmonitor_curves ORDER BY sort_no;
-- =============================================================================
CREATE TABLE IF NOT EXISTS tmonitor_curves (
  curve_key   VARCHAR(30) NOT NULL,        -- nom interne (ne pas modifier)
  curve_txt   VARCHAR(40) NOT NULL,        -- libellé, pour information
  sort_no     TINYINT     NOT NULL,
  shown       TINYINT(1)  NOT NULL DEFAULT 0,
  PRIMARY KEY (curve_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

INSERT IGNORE INTO tmonitor_curves (curve_key, curve_txt, sort_no, shown) VALUES
('salon',          'Salon (t12)',                  1, 1),
('bureau',         'Bureau (t13)',                 2, 1),
('ext',            'Extérieur (t14)',              3, 1),
('from_pac',       'From PAC (t0)',                4, 0),
('to_pac',         'To PAC (t1)',                  5, 0),
('from_accu',      'From accu (t2)',               6, 0),
('pac_ft',         'PAC from-to (t0 - t1)',        7, 0),
('on_bypass',      'On bypass (t3)',               8, 0),
('to_home',        'To home (t4)',                 9, 0),
('from_home_rez',  'From home rez (t5)',          10, 0),
('from_home_1er',  'From home 1er (t6)',          11, 0),
('from_home',      'From home (t7)',              12, 0),
('from_bypass',    'From bypass (t8)',            13, 0),
('home_ft',        'Home from-to (t4 - t7)',      14, 0),
('to_boiler',      'To boiler (t9)',              15, 0),
('in_boiler',      'In boiler (t10)',             16, 0),
('from_boiler',    'From boiler (t11)',           17, 0),
('boiler_ft',      'Boiler from-to (t11 - t9)',   18, 0),
('pump_boiler',    'Pompe boiler (s10)',          19, 1),
('pump_home',      'Pompe home (s11)',            20, 1),
('pac_on',         'PAC on-off (s20)',            21, 1),
('boiler_on',      'Boiler on-off (s21)',         22, 1);

-- droits de lecture pour l'utilisateur de monitor (adapter le nom si besoin ;
-- inutile s'il a déjà les droits sur toute la base logger)
-- GRANT SELECT ON logger.tmonitor_curves TO 'pi'@'%';
