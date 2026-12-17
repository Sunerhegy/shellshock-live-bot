# ShellShock-Live-Bot – Installer (Windows)
# Braucht das Bot Control Center (Dashboard). Fehlt es oder ist es älter als $MinDashboard, installiert bzw. aktualisiert dieser Installer es zuerst:
#   1. aus -DashboardQuelle <Ordner>, 2. aus dem Nachbarordner ..\Dashboard (beide Repos nebeneinander entpackt),
#   3. sonst als ZIP von GitHub ($DashboardRepo).
# Installiert den Bot nach <Dashboard>\bots\shellshock-live, legt eine eigene Python-Umgebung an und
# meldet den Bot im Dashboard an (Kachel „ShellShock Live“ erscheint sofort).
#
#   Install.bat                          (Doppelklick, fragt nach deinem Spielernamen)
#   Install.bat -Spielername "MeinName"
#   Install.bat -DashboardQuelle D:\Downloads\Dashboard
param(
  [string]$Spielername = '',
  [string]$DashboardQuelle = '',
  [switch]$OhneStart
)
# GitHub-Repo des Dashboards (Besitzer/Name). Wird nur gebraucht, wenn kein Dashboard und kein Nachbarordner da ist.
$DashboardRepo = 'Sunerhegy/bot-control-center'
$ErrorActionPreference = 'Stop'
$Quelle = Split-Path -Parent $PSScriptRoot
$Home_ = if ($env:DASHBOARD_CONTROL_HOME) { $env:DASHBOARD_CONTROL_HOME } else { Join-Path $HOME '.bot-control-center' }
# Ab 1.4.0 gibt es die Startknöpfe je Modus (4,08x Farm / 3,42x 1 gegen 1).
$MinDashboard = [version]'1.4.0'

function Info($de, $en) { Write-Host "  $de" -ForegroundColor Cyan; Write-Host "  $en" -ForegroundColor DarkGray }
function Ok($de, $en)   { Write-Host "  OK  $de / $en" -ForegroundColor Green }
function Stopp($de, $en) {
  Write-Host ""; Write-Host "  FEHLER: $de" -ForegroundColor Red; Write-Host "  ERROR:  $en" -ForegroundColor Red; Write-Host ""
  exit 1
}

Write-Host ""
Write-Host "  =============================================" -ForegroundColor White
Write-Host "   ShellShock Live Bot  -  Installer" -ForegroundColor White
Write-Host "   By:Sunerhegy" -ForegroundColor Green
Write-Host "  =============================================" -ForegroundColor White
Write-Host ""

function PfadNeuLaden {
  $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
}

# ---------------------------------------------------------------- 1. Dashboard installiert? Sonst zuerst installieren.
$markerDatei = Join-Path $Home_ 'install.json'

# Liefert $null, wenn das Dashboard brauchbar installiert ist, sonst den Grund (DE, EN).
function DashboardProblem {
  if (-not (Test-Path $markerDatei)) { return @('nicht installiert', 'not installed') }
  try { $m = Get-Content $markerDatei -Raw -Encoding UTF8 | ConvertFrom-Json } catch { return @('Installations-Marker defekt', 'install marker broken') }
  $app_ = $m.app_dir
  $pruef = @(
    (Join-Path $app_ 'shared\python\dashboard_link.py'),
    (Join-Path $app_ 'shared\python\kein_fenster.py'),
    (Join-Path $app_ 'dist\hub.cjs'),
    (Join-Path $app_ 'node_modules\electron\dist\electron.exe'),
    $m.config
  )
  if ($pruef | Where-Object { -not $_ -or -not (Test-Path $_) }) { return @('unvollständig', 'incomplete') }
  try { $v_ = [version]$m.version } catch { $v_ = [version]'0.0.0' }
  if ($v_ -lt $MinDashboard) { return @("veraltet ($v_)", "outdated ($v_)") }
  return $null
}

# Ordner eines schon installierten Dashboards (auch bei einer älteren Version), sonst $null.
function DashboardOrdner {
  if (-not (Test-Path $markerDatei)) { return $null }
  try { $o = [string](Get-Content $markerDatei -Raw -Encoding UTF8 | ConvertFrom-Json).app_dir } catch { return $null }
  if ($o -and (Test-Path (Join-Path $o 'package.json'))) { return $o.TrimEnd('\') }
  return $null
}

function DashboardInstallieren {
  $inst = $null; $tmp = $null
  # Ein vorhandenes Dashboard wird in seinem Ordner aktualisiert, nicht ein zweites Mal woanders installiert.
  $ordner = DashboardOrdner
  if ($ordner) {
    $offen_ = Get-CimInstance Win32_Process -Filter "Name='electron.exe' OR Name='node.exe'" -ErrorAction SilentlyContinue |
      Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf($ordner, [StringComparison]::OrdinalIgnoreCase) -ge 0 }
    if ($offen_) {
      Stopp 'Das Dashboard muss aktualisiert werden, läuft aber noch. Bitte Bots stoppen, das Dashboard schließen und den Installer erneut starten.' `
            'The dashboard needs an update but is still running. Please stop the bots, close the dashboard and run the installer again.'
    }
  }
  $kand = @()
  if ($DashboardQuelle) { $kand += $DashboardQuelle }
  $kand += (Join-Path (Split-Path -Parent $Quelle) 'Dashboard')
  foreach ($k in $kand) {
    $f = Join-Path $k 'installer\install.ps1'
    if (-not ((Test-Path $f) -and (Test-Path (Join-Path $k 'dashboard-core')))) { continue }
    try { $kv = [version](Get-Content (Join-Path $k 'package.json') -Raw -Encoding UTF8 | ConvertFrom-Json).version } catch { $kv = [version]'0.0.0' }
    if ($kv -lt $MinDashboard) {
      Info "Der Ordner $k enthält nur Version $kv und wird übersprungen." "The folder $k only contains version $kv and is skipped."
      continue
    }
    $inst = $f; break
  }
  if ($inst) {
    Info "Installiere das Dashboard aus $(Split-Path -Parent (Split-Path -Parent $inst)) ..." "Installing the dashboard from $(Split-Path -Parent (Split-Path -Parent $inst)) ..."
  } else {
    $url = if ($env:BCC_DASHBOARD_ZIP) { $env:BCC_DASHBOARD_ZIP } else { "https://github.com/$DashboardRepo/archive/refs/heads/main.zip" }
    Info "Lade das Dashboard herunter ($url) ..." "Downloading the dashboard ($url) ..."
    $tmp = Join-Path $env:TEMP ('bcc-dashboard-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
    New-Item -ItemType Directory -Force -Path $tmp | Out-Null
    $zip = Join-Path $tmp 'dashboard.zip'
    try {
      if (Test-Path $url) { Copy-Item $url $zip }
      else {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing
      }
      Expand-Archive -Path $zip -DestinationPath $tmp -Force
    } catch {
      Stopp "Das Dashboard konnte nicht geladen werden ($url). Lade das Dashboard-Repo selbst herunter, entpacke es neben diesen Ordner (Name: Dashboard) und starte den Installer erneut." `
            "The dashboard could not be downloaded ($url). Download the dashboard repo yourself, unzip it next to this folder (name: Dashboard) and run the installer again."
    }
    $f = Get-ChildItem -Path $tmp -Recurse -Filter 'install.ps1' |
      Where-Object { $_.Directory.Name -eq 'installer' -and (Test-Path (Join-Path $_.Directory.Parent.FullName 'dashboard-core')) } |
      Select-Object -First 1
    if (-not $f) { Stopp 'Im heruntergeladenen Paket ist kein Dashboard-Installer.' 'The downloaded package contains no dashboard installer.' }
    $inst = $f.FullName
  }
  $opt = @('-OhneStart')
  if ($ordner) { $opt += @('-Ziel', $ordner) }
  & powershell -NoProfile -ExecutionPolicy Bypass -File $inst @opt
  $rc = $LASTEXITCODE
  if ($tmp) { Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue }
  if ($rc -ne 0) { Stopp 'Die Dashboard-Installation ist fehlgeschlagen (Meldungen oben).' 'The dashboard installation failed (see messages above).' }
}

$problem = DashboardProblem
if ($problem) {
  Info "Bot Control Center (Dashboard): $($problem[0]) - wird jetzt zuerst $(if (DashboardOrdner) { 'aktualisiert' } else { 'installiert' })." "Bot Control Center (dashboard): $($problem[1]) - $(if (DashboardOrdner) { 'updating' } else { 'installing' }) it first."
  Write-Host ""
  DashboardInstallieren
  Write-Host ""
  $problem = DashboardProblem
  if ($problem) { Stopp "Dashboard nach der Installation: $($problem[0])." "Dashboard after installing: $($problem[1])." }
}
$marker = Get-Content $markerDatei -Raw -Encoding UTF8 | ConvertFrom-Json
$app = $marker.app_dir
$dv = [version]$marker.version
$cfg = Get-Content $marker.config -Raw -Encoding UTF8 | ConvertFrom-Json
$Ziel = Join-Path $cfg.bots_path 'shellshock-live'
Ok "Bot Control Center $dv gefunden ($app)" "Bot Control Center $dv found ($app)"

# ---------------------------------------------------------------- 2. Python 3.11+
$py = $null
$kandidaten = @(
  @{ exe = 'py'; args = @('-3.13') }, @{ exe = 'py'; args = @('-3.12') }, @{ exe = 'py'; args = @('-3.11') },
  @{ exe = 'python'; args = @() }
)
foreach ($k in $kandidaten) {
  if (-not (Get-Command $k.exe -ErrorAction SilentlyContinue)) { continue }
  try {
    $a = $k.args + @('-c', "import sys; print('%d.%d' % sys.version_info[:2])")
    $v = @(& $k.exe @a 2>$null)[0]      # kein Select-Object -First: das bricht den Prozess ab (Exitcode -1)
    if ($LASTEXITCODE -eq 0 -and $v -and [version]$v -ge [version]'3.11') { $py = $k; break }
  } catch { }
}
if (-not $py -and (Get-Command winget -ErrorAction SilentlyContinue)) {
  Write-Host "  Python 3.11+ fehlt. Jetzt automatisch installieren (winget)? [J/n]" -ForegroundColor Yellow
  Write-Host "  Python 3.11+ is missing. Install it automatically now (winget)? [Y/n]" -ForegroundColor DarkYellow
  $antwort = Read-Host '  '
  if ($antwort -notmatch '^(n|no|nein)$') {
    & winget install -e --id Python.Python.3.12 --silent --accept-source-agreements --accept-package-agreements
    PfadNeuLaden
    foreach ($k in $kandidaten) {
      if (-not (Get-Command $k.exe -ErrorAction SilentlyContinue)) { continue }
      try {
        $a = $k.args + @('-c', "import sys; print('%d.%d' % sys.version_info[:2])")
        $v = @(& $k.exe @a 2>$null)[0]
        if ($LASTEXITCODE -eq 0 -and $v -and [version]$v -ge [version]'3.11') { $py = $k; break }
      } catch { }
    }
  }
}
if (-not $py) {
  Stopp 'Python 3.11 oder neuer fehlt. Bitte von https://www.python.org installieren (Haken bei "py launcher") und den Installer erneut starten.' `
        'Python 3.11 or newer is missing. Please install it from https://www.python.org (tick "py launcher") and run the installer again.'
}
Ok "Python $v gefunden" "Python $v found"

# ---------------------------------------------------------------- 3. Läuft der Bot gerade?
$laeuft = Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue |
  Where-Object { $_.CommandLine -and $_.CommandLine -like "*$Ziel*" }
if ($laeuft) {
  Stopp 'Der ShellShock-Bot läuft noch. Bitte im Dashboard stoppen und den Installer erneut starten.' `
        'The ShellShock bot is still running. Please stop it in the dashboard and run the installer again.'
}

# ---------------------------------------------------------------- 4. Spielername
$spielerDatei = Join-Path $Ziel 'daten\spieler.json'
$alt = ''
if (Test-Path $spielerDatei) { try { $alt = (Get-Content $spielerDatei -Raw -Encoding UTF8 | ConvertFrom-Json).name } catch { } }
if (-not $Spielername) {
  Write-Host ""
  Write-Host "  Dein Spielername in ShellShock Live (genau wie im Spiel):" -ForegroundColor Yellow
  Write-Host "  Your player name in ShellShock Live (exactly as in the game):" -ForegroundColor DarkYellow
  $eingabe = Read-Host ("  " + $(if ($alt) { "[$alt]" } else { "Name" }))
  $Spielername = if ($eingabe) { $eingabe.Trim() } else { $alt }
}
if (-not $Spielername) { Stopp 'Ohne Spielernamen kann der Bot den eigenen Panzer nicht sicher erkennen.' 'Without a player name the bot cannot reliably find its own tank.' }

# ---------------------------------------------------------------- 5. Dateien kopieren
Info "Kopiere den Bot nach $Ziel ..." "Copying the bot to $Ziel ..."
New-Item -ItemType Directory -Force -Path $Ziel | Out-Null
& robocopy (Join-Path $Quelle 'sslbot') (Join-Path $Ziel 'sslbot') /MIR /NFL /NDL /NJH /NJS /NP /XD __pycache__ | Out-Null
if ($LASTEXITCODE -ge 8) { Stopp 'Kopieren fehlgeschlagen (sslbot).' 'Copy failed (sslbot).' }
Copy-Item (Join-Path $Quelle 'main.py'), (Join-Path $Quelle 'requirements.txt') -Destination $Ziel -Force
# Daten: Messwerte und Tabellen kommen immer aus dem Paket. Was der Bot selbst lernt, wird nie überschrieben.
$Gelernt = @('waffen_lernen.json', 'waffen_profil.tsv')
& robocopy (Join-Path $Quelle 'daten') (Join-Path $Ziel 'daten') /E /IS /IT /XF @Gelernt /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { Stopp 'Kopieren fehlgeschlagen (daten).' 'Copy failed (daten).' }
& robocopy (Join-Path $Quelle 'daten') (Join-Path $Ziel 'daten') @Gelernt /XC /XN /XO /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { Stopp 'Kopieren fehlgeschlagen (daten).' 'Copy failed (daten).' }
[IO.File]::WriteAllText($spielerDatei, (@{ name = $Spielername } | ConvertTo-Json), (New-Object Text.UTF8Encoding($false)))
Ok 'Dateien kopiert' 'Files copied'

# ---------------------------------------------------------------- 6. Python-Umgebung
$venvPy = Join-Path $Ziel '.venv\Scripts\python.exe'
if (-not (Test-Path $venvPy)) {
  Info 'Lege Python-Umgebung an ...' 'Creating Python environment ...'
  $a = $py.args + @('-m', 'venv', (Join-Path $Ziel '.venv'))
  & $py.exe @a
  if ($LASTEXITCODE -ne 0 -or -not (Test-Path $venvPy)) { Stopp 'Python-Umgebung konnte nicht angelegt werden.' 'Python environment could not be created.' }
}
Info 'Installiere Python-Pakete (einige Minuten beim ersten Mal) ...' 'Installing Python packages (a few minutes the first time) ...'
$ok = $false
foreach ($versuch in 1..3) {
  & $venvPy (Join-Path $PSScriptRoot 'pip_ipv4.py') install --disable-pip-version-check -q -r (Join-Path $Ziel 'requirements.txt')
  if ($LASTEXITCODE -eq 0) { $ok = $true; break }
  if ($versuch -lt 3) { Info "Neuer Versuch in 10 s ($versuch/3) ..." "Retrying in 10 s ($versuch/3) ..."; Start-Sleep 10 }
}
if (-not $ok) { Stopp 'pip install fehlgeschlagen (Internetverbindung?).' 'pip install failed (internet connection?).' }
& $venvPy -c "import numpy, cv2, PIL, yaml; from winrt.windows.media.ocr import OcrEngine; print('ok')" | Out-Null
if ($LASTEXITCODE -ne 0) { Stopp 'Python-Pakete fehlen nach der Installation.' 'Python packages missing after installation.' }
Ok 'Python-Pakete installiert' 'Python packages installed'

# ---------------------------------------------------------------- 7. Im Dashboard anmelden
Info 'Melde den Bot im Dashboard an ...' 'Registering the bot in the dashboard ...'
$env:DASHBOARD_CONFIG = $marker.config
$env:PYTHONIOENCODING = 'utf-8'
Push-Location $Ziel
try {
  & $venvPy -u main.py --publish | Out-Null
  if ($LASTEXITCODE -ne 0) { Stopp 'Anmeldung im Dashboard fehlgeschlagen (main.py --publish).' 'Registering in the dashboard failed (main.py --publish).' }
} finally { Pop-Location }
Ok 'ShellShock Live erscheint jetzt im Dashboard' 'ShellShock Live now shows up in the dashboard'

# ---------------------------------------------------------------- 8. Hinweise
Write-Host ""
Write-Host "  Fertig! / Done!" -ForegroundColor Green
# Dashboard öffnen (falls es nicht schon läuft) – die Kachel ist schon da
$exe = Join-Path $app 'node_modules\electron\dist\electron.exe'
$offen = Get-CimInstance Win32_Process -Filter "Name='electron.exe'" -ErrorAction SilentlyContinue |
  Where-Object { $_.CommandLine -and $_.CommandLine -like "*$app*" }
if (-not $OhneStart -and -not $offen -and (Test-Path $exe)) { Start-Process -FilePath $exe -ArgumentList "`"$app`"" -WorkingDirectory $app }
Write-Host ""
Write-Host "  Wichtig / Important:" -ForegroundColor Yellow
Write-Host "   - ShellShock Live (Steam) muss installiert sein, Spielsprache: Deutsch." -ForegroundColor White
Write-Host "     ShellShock Live (Steam) must be installed, game language: German." -ForegroundColor DarkGray
Write-Host "   - Starten/Stoppen im Dashboard: Kachel 'ShellShock Live' -> START." -ForegroundColor White
Write-Host "     Start/stop in the dashboard: tile 'ShellShock Live' -> START." -ForegroundColor DarkGray
Write-Host "   - Während der Bot spielt, Maus und Tastatur nicht benutzen (er steuert das Spielfenster)." -ForegroundColor White
Write-Host "     Do not use mouse and keyboard while the bot plays (it controls the game window)." -ForegroundColor DarkGray
Write-Host ""
