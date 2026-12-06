#!/usr/bin/env bash
# =============================================================================
# Ajoute dans logger.tlog l'historique 2016-11-18 -> 2017-06-24 (UTC)
# provenant des anciens dumps dump_tempLogger.sql et tlogger_bak.sql.
#
# Fichier source : tlog_historique_2016_2017.sql (déjà converti, 294 579 lignes) :
#   - colonnes remappées d'après les sensor_id (ancien t1 -> t0, t13 -> t5, ...),
#   - heures converties en UTC (tlogger_bak : heure locale de Suisse -> UTC),
#   - capteurs absents à l'époque (t10, t15..t20) = -333, s10..s31 = NULL,
#   - valeurs d'erreur 85 et 0 (sauf extérieur t14) remplacées par -333.
#
# Principe (comme import_logger_manquants.sh) :
#   1. charge le fichier dans une base TEMPORAIRE `logger_import_hist` ;
#   2. copie dans logger.tlog les lignes dont le time_stamp n'existe pas encore
#      => pas de doublons, relançable sans risque ;
#   3. pas d'id repris : MariaDB attribue de nouveaux id (auto-increment).
#
# ATTENTION : arrêter monitor.py pendant l'import (il lit les "nouvelles" lignes
# avec  id > dernier id  et recevrait les 294 579 lignes anciennes).
#
# Par défaut : SIMULATION (rien n'est écrit dans logger). Pour importer vraiment :
#   DRY_RUN=0 ./import_historique_2016_2017.sh /chemin/tlog_historique_2016_2017.sql
#
# Conseil : sauvegarde avant :  mariadb-dump logger | gzip > logger_avant_import_hist.sql.gz
# =============================================================================
set -euo pipefail

SRC="${1:-./tlog_historique_2016_2017.sql}"
DRY_RUN="${DRY_RUN:-1}"
MYSQL="${MYSQL:-mariadb -u pi -p}"        # adapter utilisateur / hôte si besoin
STAGING_DB="logger_import_hist"

[ -f "$SRC" ] || { echo "Fichier introuvable : $SRC"; exit 1; }

COLS="t0,t1,t2,t3,t4,t5,t6,t7,t8,t9,t10,t11,t12,t13,t14,t15,t16,t17,t18,t19,t20,time_stamp"
SEL_COLS="s.$(echo "$COLS" | sed 's/,/,s./g')"
COMMON="SET time_zone='+00:00';"
FILTRE="NOT EXISTS (SELECT 1 FROM logger.tlog r WHERE r.time_stamp = s.time_stamp)"

echo ">> 1/3 Chargement de $SRC dans la base temporaire $STAGING_DB"
$MYSQL -e "CREATE DATABASE IF NOT EXISTS \`$STAGING_DB\`;"
$MYSQL "$STAGING_DB" < "$SRC"

echo ">> 2/3 Lignes à importer"
$MYSQL -e "$COMMON
SELECT s.source, COUNT(*) AS lignes, MIN(s.time_stamp) AS de, MAX(s.time_stamp) AS a
FROM \`$STAGING_DB\`.tlog_hist s WHERE $FILTRE GROUP BY s.source ORDER BY de;"

if [ "$DRY_RUN" = "1" ]; then
  echo ">> SIMULATION : rien n'a été écrit dans logger. Relancer avec DRY_RUN=0 pour importer."
  echo "   (la base $STAGING_DB est conservée ; la supprimer avec : DROP DATABASE $STAGING_DB;)"
  exit 0
fi

echo ">> 3/3 Import dans logger.tlog"
$MYSQL -e "$COMMON
START TRANSACTION;
INSERT INTO logger.tlog ($COLS)
SELECT $SEL_COLS FROM \`$STAGING_DB\`.tlog_hist s
WHERE $FILTRE
ORDER BY s.time_stamp;
SELECT ROW_COUNT() AS lignes_inserees;
COMMIT;
SELECT COUNT(*) AS lignes_2016_2017_dans_logger, MIN(time_stamp) AS de, MAX(time_stamp) AS a
FROM logger.tlog WHERE time_stamp < '2018-01-01';
DROP DATABASE \`$STAGING_DB\`;"

echo ">> Terminé. Attendu : 294579 lignes de 2016-11-18 12:57:16 à 2017-06-24 08:38:02 (UTC)."
