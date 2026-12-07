<#
copie_locale_db.ps1
Joseph Metrailler, 2026

Recrée sur ce PC Windows une copie locale de la base « logger » à partir du dump
le plus récent du dossier sql\ du projet, pour analyser les données sans accès au Pi.
Lecture et analyse seulement : rien n'est renvoyé vers le Pi.

Ce que fait le script :
  1. trouve mariadb.exe (MariaDB Server installé sur le PC) ;
  2. choisit le dump le plus récent : sql\AAAAMMJJ_logger_dump.sql.gz (ou .sql) ;
  3. supprime la base locale logger (sur CE PC uniquement, host localhost) et la recrée depuis le dump ;
  4. crée la table tmonitor_curves (utils\mysql\create_tmonitor_curves.sql) si le dump ne l'a pas ;
  5. crée l'utilisateur local monitor_local@localhost et écrit logger_config_local.ini
     (git-ignoré) pour lancer : python monitor.py --local

Lancement (PowerShell, depuis le dossier du projet) :
  .\copie_locale_db.bat
  ou : powershell -ExecutionPolicy Bypass -File utils\windows\copie_locale_db.ps1 [-Dump chemin] [-Port 3306]

Prérequis : MariaDB Server pour Windows, par exemple : winget install MariaDB.Server
            (le mot de passe root choisi à l'installation est demandé par ce script).

Historique :
06.12.2026 version 1.2 : journal binaire désactivé pendant l'import, contrôle de la place libre
06.12.2026 version 1.1 : fonctionne aussi avec MySQL Server 8 (plus de CREATE OR REPLACE USER)
06.12.2026 version 1.0 : première version
#>
param(
    [string]$Dump = "",      # dump à charger ; vide = le plus récent de sql\
    [int]$Port = 3306,
    [string]$RootUser = "root"
)

$ErrorActionPreference = "Stop"
$Projet = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$DbName = "logger"           # le dump contient « USE logger » : le nom est imposé

function Stop-Script($msg) { Write-Host "ERREUR : $msg" -ForegroundColor Red; exit 1 }

# --- 1. client MariaDB ------------------------------------------------------
$client = $null
foreach ($nom in "mariadb.exe", "mysql.exe") {
    $c = Get-Command $nom -ErrorAction SilentlyContinue
    if ($c) { $client = $c.Source; break }
}
if (-not $client) {
    $c = Get-ChildItem "$env:ProgramFiles\MariaDB*\bin\mariadb.exe", "${env:ProgramFiles(x86)}\MariaDB*\bin\mariadb.exe" -ErrorAction SilentlyContinue |
         Sort-Object FullName -Descending | Select-Object -First 1
    if ($c) { $client = $c.FullName }
}
if (-not $client) {
    Stop-Script ("MariaDB n'est pas installé sur ce PC.`n" +
                 "  Installer :  winget install MariaDB.Server`n" +
                 "  (noter le mot de passe root demandé à l'installation), puis relancer ce script.")
}
Write-Host "Client MariaDB : $client"

# --- 2. dump le plus récent -------------------------------------------------
if ($Dump) {
    if (-not (Test-Path $Dump)) { Stop-Script "dump introuvable : $Dump" }
    $DumpFile = Get-Item $Dump
} else {
    $DumpFile = Get-ChildItem (Join-Path $Projet "sql") -File -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match '^\d{8}_logger_dump\.sql(\.gz)?$' } |
        Sort-Object Name -Descending | Select-Object -First 1
    if (-not $DumpFile) { Stop-Script "aucun fichier AAAAMMJJ_logger_dump.sql(.gz) dans $Projet\sql" }
}
Write-Host ("Dump choisi    : {0} ({1:N0} Mo, {2:dd.MM.yyyy HH:mm})" -f $DumpFile.Name, ($DumpFile.Length / 1MB), $DumpFile.LastWriteTime)

# --- 3. identifiants root (fichier d'options temporaire, pas de mot de passe sur la ligne de commande)
$cred = Get-Credential -UserName $RootUser -Message "Mot de passe de l'utilisateur $RootUser de MariaDB sur CE PC"
if (-not $cred) { Stop-Script "annulé" }
$utf8 = New-Object System.Text.UTF8Encoding($false)
$optRoot = Join-Path $env:TEMP ("logger_root_{0}.cnf" -f [guid]::NewGuid().ToString("N"))
[IO.File]::WriteAllText($optRoot, "[client]`nuser=$($cred.UserName)`npassword=`"$($cred.GetNetworkCredential().Password)`"`nhost=localhost`nport=$Port`n", $utf8)
$sqlTmp = $null

function Invoke-Sql([string]$sql, [string]$fichier = "") {
    # sql_log_bin=0 : pas de journal binaire pour cette copie (MySQL 8 l'active par défaut ; il remplissait le disque)
    $args_ = @("--defaults-extra-file=$optRoot", "--default-character-set=utf8mb4", "--init-command=SET sql_log_bin=0")
    if ($fichier) { $args_ += @($DbName, "-e", "source $($fichier -replace '\\','/')") }
    else          { $args_ += @("-e", $sql) }
    & $client @args_
    if ($LASTEXITCODE -ne 0) { throw "mariadb a échoué (code $LASTEXITCODE)" }
}

try {
    $version = "$(& $client "--defaults-extra-file=$optRoot" -N -B -e "SELECT VERSION();")"
    if ($LASTEXITCODE -ne 0) { throw "connexion au serveur local impossible (mot de passe root ?)" }
    $estMariaDB = $version -match "MariaDB"
    Write-Host "Serveur local  : $version"

    # place libre : dump décompressé (~7x le .gz) + base importée (~2x) ; journal binaire désactivé ci-dessus
    $besoinGo = [math]::Ceiling($DumpFile.Length * 7 * 3 / 1GB)
    $lecteur = Get-PSDrive -Name ((Split-Path -Qualifier $env:TEMP).TrimEnd(':'))
    $libreGo = [math]::Round($lecteur.Free / 1GB, 1)
    Write-Host "Place libre    : $libreGo Go sur $($lecteur.Name): (environ $besoinGo Go nécessaires)"
    if ($libreGo -lt $besoinGo) { throw "pas assez de place sur $($lecteur.Name): - libérer de la place puis relancer" }
    if (-not $estMariaDB) {
        $binlogs = & $client "--defaults-extra-file=$optRoot" -N -B -e "SHOW BINARY LOGS;" 2>$null
        if ($binlogs) {
            $taille = ($binlogs | ForEach-Object { [long](($_ -split "\t")[1]) } | Measure-Object -Sum).Sum
            Write-Host ("Journaux binaires MySQL existants : {0:N0} Mo (voir PURGE BINARY LOGS)" -f ($taille / 1MB)) -ForegroundColor Yellow
        }
    }

    # --- 4. décompression du dump ------------------------------------------
    # La 1re ligne des dumps récents (/*M!999999\- enable the sandbox mode */) est retirée :
    # les clients MariaDB plus anciens la refusent.
    if ($DumpFile.Extension -eq ".gz") {
        $sqlTmp = Join-Path $env:TEMP "logger_dump_local.sql"
        Write-Host "Décompression  : $sqlTmp ..."
        $in  = [IO.File]::OpenRead($DumpFile.FullName)
        $gz  = New-Object IO.Compression.GZipStream($in, [IO.Compression.CompressionMode]::Decompress)
        $out = [IO.File]::Create($sqlTmp)
        try {
            $ligne = New-Object System.Collections.Generic.List[byte]
            while (($b = $gz.ReadByte()) -ge 0) { $ligne.Add([byte]$b); if ($b -eq 10) { break } }
            $premiere = [Text.Encoding]::ASCII.GetString($ligne.ToArray())
            if (-not $premiere.StartsWith("/*M!999999")) { $out.Write($ligne.ToArray(), 0, $ligne.Count) }
            $gz.CopyTo($out)
        } finally { $out.Close(); $gz.Close(); $in.Close() }
        $aCharger = $sqlTmp
    } else {
        $aCharger = $DumpFile.FullName
    }

    # --- 5. recréation de la base locale -----------------------------------
    Write-Host "Base locale    : DROP + CREATE $DbName sur localhost ..."
    Invoke-Sql "DROP DATABASE IF EXISTS ``$DbName``; CREATE DATABASE ``$DbName`` CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;"
    Write-Host "Import         : quelques minutes (environ 2 millions de lignes) ..."
    $t0 = Get-Date
    Invoke-Sql "" $aCharger
    Write-Host ("Import terminé en {0:N0} s" -f ((Get-Date) - $t0).TotalSeconds)

    $courbes = Join-Path $Projet "utils\mysql\create_tmonitor_curves.sql"
    if (Test-Path $courbes) { Invoke-Sql "" $courbes }   # CREATE TABLE IF NOT EXISTS + INSERT IGNORE

    # --- 6. utilisateur local et logger_config_local.ini -------------------
    $cfgLocal = Join-Path $Projet "logger_config_local.ini"
    $mdp = -join ((48..57) + (65..90) + (97..122) | Get-Random -Count 20 | ForEach-Object { [char]$_ })
    # syntaxe commune MariaDB / MySQL 8 ; sous MySQL 8, mysql_native_password évite à pymysql le paquet cryptography
    $auth = if ($estMariaDB) { "IDENTIFIED BY '$mdp'" } else { "IDENTIFIED WITH mysql_native_password BY '$mdp'" }
    Invoke-Sql ("DROP USER IF EXISTS 'monitor_local'@'localhost'; CREATE USER 'monitor_local'@'localhost' $auth; " +
                "GRANT SELECT, INSERT, UPDATE ON ``$DbName``.* TO 'monitor_local'@'localhost';")
    $ini = "# Créé par utils\windows\copie_locale_db.ps1 le $(Get-Date -Format 'dd.MM.yyyy HH:mm') - copie locale, NE PAS versionner`n" +
           "# Utilisé par : python monitor.py --local`n" +
           "[database]`nhost = localhost`nuser = monitor_local`npassword = $mdp`nname = $DbName`n"
    [IO.File]::WriteAllText($cfgLocal, $ini, $utf8)

    # --- 7. résumé ---------------------------------------------------------
    Invoke-Sql ("SELECT COUNT(*) AS lignes_tlog, MIN(time_stamp) AS debut, MAX(time_stamp) AS fin FROM ``$DbName``.tlog; " +
                "SELECT COUNT(*) AS capteurs FROM ``$DbName``.tsensor;")
    Write-Host ""
    Write-Host "Copie locale prête. Lancer : python monitor.py --local   (ou monitor_local.bat)" -ForegroundColor Green
}
catch {
    Stop-Script $_
}
finally {
    Remove-Item $optRoot -ErrorAction SilentlyContinue
    if ($sqlTmp) { Remove-Item $sqlTmp -ErrorAction SilentlyContinue }
}
