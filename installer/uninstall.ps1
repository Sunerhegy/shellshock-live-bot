# ShellShock-Live-Bot – Deinstallation. Entfernt den Bot aus dem Dashboard-Ordner.
# Die Einträge im Vault (Einstellungen, Logs) bleiben, außer du startest mit -VaultLoeschen.
param([switch]$VaultLoeschen)
$ErrorActionPreference = 'Stop'
$Home_ = if ($env:DASHBOARD_CONTROL_HOME) { $env:DASHBOARD_CONTROL_HOME } else { Join-Path $HOME '.bot-control-center' }
$markerDatei = Join-Path $Home_ 'install.json'
if (-not (Test-Path $markerDatei)) { Write-Host "  Kein Dashboard gefunden – nichts zu tun. / No dashboard found – nothing to do."; exit 0 }
$marker = Get-Content $markerDatei -Raw -Encoding UTF8 | ConvertFrom-Json
$cfg = Get-Content $marker.config -Raw -Encoding UTF8 | ConvertFrom-Json
$Ziel = Join-Path $cfg.bots_path 'shellshock-live'
$laeuft = Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -and $_.CommandLine -like "*$Ziel*" }
if ($laeuft) { Write-Host "  Bitte den Bot erst im Dashboard stoppen. / Please stop the bot in the dashboard first." -ForegroundColor Red; exit 1 }
if (Test-Path $Ziel) { Remove-Item $Ziel -Recurse -Force }
$vault = Join-Path (Join-Path $cfg.obsidian_vault $cfg.vault_root_folder) 'shellshock-live'
if ($VaultLoeschen -and (Test-Path $vault)) { Remove-Item $vault -Recurse -Force }
elseif (Test-Path $vault) {
  # ohne Programm kann das Dashboard den Bot nicht starten -> Kachel ausblenden (Manifest entfernen, Daten bleiben)
  Remove-Item (Join-Path $vault 'manifest.yaml') -Force -ErrorAction SilentlyContinue
}
Write-Host "  ShellShock-Bot entfernt. / ShellShock bot removed." -ForegroundColor Green
