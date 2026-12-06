#!/usr/bin/env bash
# =============================================================================
# Réimporte dans logger.tlog les mesures du 20.01.2025 20:58 au 24.02.2025 09:50
# (UTC) qui manquent dans la base actuelle (référence : 20261123_logger_dump.sql.gz).
#
# Source : mariadb_bak/20250224_logger_dump.sql (contient les 47 851 lignes manquantes).
#
# Principe :
#   1. charge le dump de 2025 dans une base TEMPORAIRE `logger_import`
#      (le dump fait DROP TABLE tlog/tsensor : il ne touche donc QUE logger_import) ;
#   2. copie dans logger.tlog uniquement les lignes de la fenêtre manquante
#      dont le time_stamp n'existe pas encore dans logger.tlog  => pas de doublons,
#      et le script peut être relancé sans risque ;
#   3. les anciens id (1549971..1597967) sont déjà utilisés par les mesures de 2026,
#      donc on NE recopie PAS l'id : MariaDB attribue de nouveaux id (auto-increment).
#
# Par défaut : mode SIMULATION (rien n'est écrit dans logger). Pour importer vraiment :
#   DRY_RUN=0 ./import_logger_manquants.sh /chemin/vers/20250224_logger_dump.sql
#
# Conseil : faire une sauvegarde avant :  mariadb-dump logger | gzip > logger_avant_import.sql.gz
# =============================================================================
set -euo pipefail

DUMP="${1:-./20250224_logger_dump.sql}"
DRY_RUN="${DRY_RUN:-1}"
MYSQL="${MYSQL:-mariadb -u pi -p}"        # adapter utilisateur / hôte si besoin
STAGING_DB="logger_import"
DEBUT="2025-01-20 20:57:48"               # dernière mesure présente avant le trou (UTC)
FIN="2026-06-05 14:30:31"                 # première mesure présente après le trou (UTC)

[ -f "$DUMP" ] || { echo "Dump introuvable : $DUMP"; exit 1; }

COLS="t0,t1,t2,t3,t4,t5,t6,t7,t8,t9,t10,t11,t12,t13,t14,t15,t16,t17,t18,t19,t20,s10,s11,s20,s21,s30,s31,time_stamp"
SEL_COLS="s.$(echo "$COLS" | sed 's/,/,s./g')"

echo ">> 1/3 Chargement de $DUMP dans la base temporaire $STAGING_DB"
$MYSQL -e "CREATE DATABASE IF NOT EXISTS \`$STAGING_DB\`;"
$MYSQL "$STAGING_DB" < "$DUMP"

COMMON="SET time_zone='+00:00';"   # les dumps sont en UTC : on compare en UTC

echo ">> 2/3 Comptage des lignes à importer"
$MYSQL -e "$COMMON
SELECT COUNT(*) AS lignes_a_importer, MIN(s.time_stamp) AS de, MAX(s.time_stamp) AS a
FROM \`$STAGING_DB\`.tlog s
WHERE s.time_stamp > '$DEBUT' AND s.time_stamp < '$FIN'
  AND NOT EXISTS (SELECT 1 FROM logger.tlog r WHERE r.time_stamp = s.time_stamp);"

if [ "$DRY_RUN" = "1" ]; then
  echo ">> SIMULATION : rien n'a été écrit dans logger. Relancer avec DRY_RUN=0 pour importer."
  echo "   (la base $STAGING_DB est conservée ; la supprimer avec : DROP DATABASE $STAGING_DB;)"
  exit 0
fi

echo ">> 3/3 Import dans logger.tlog"
$MYSQL -e "$COMMON
START TRANSACTION;
INSERT INTO logger.tlog ($COLS)
SELECT $SEL_COLS
FROM \`$STAGING_DB\`.tlog s
WHERE s.time_stamp > '$DEBUT' AND s.time_stamp < '$FIN'
  AND NOT EXISTS (SELECT 1 FROM logger.tlog r WHERE r.time_stamp = s.time_stamp)
ORDER BY s.time_stamp, s.id;
SELECT ROW_COUNT() AS lignes_inserees;
COMMIT;
SELECT COUNT(*) AS lignes_fenetre_dans_logger FROM logger.tlog
WHERE time_stamp > '$DEBUT' AND time_stamp < '$FIN';
DROP DATABASE \`$STAGING_DB\`;"

echo ">> Terminé. Attendu : 47851 lignes dans la fenêtre."
