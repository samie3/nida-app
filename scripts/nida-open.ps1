# Open Nida: the copy on this PC when it is running, otherwise the online copy (waking it if asleep).
#   Right-click > Run with PowerShell, or make a desktop shortcut to:
#   powershell -ExecutionPolicy Bypass -File "C:\nida\scripts\nida-open.ps1"
# Addresses come from .env (NIDA_HOME_URL, ONLINE_URL) or the same-named environment variables.
$ErrorActionPreference = "SilentlyContinue"
$root = Split-Path -Parent $PSScriptRoot

function EnvVal($name) {
  $v = [Environment]::GetEnvironmentVariable($name)
  if ($v) { return $v }
  $file = Join-Path $root ".env"
  if (Test-Path $file) {
    $line = Get-Content $file | Where-Object { $_ -match "^$name=" } | Select-Object -Last 1
    if ($line) { return (($line -split "=", 2)[1] -replace "\s+#.*$", "").Trim('"', ' ') }
  }
  return ""
}

function IsUp($url, $seconds) {
  try {
    $r = Invoke-WebRequest -Uri "$url/ar/health" -UseBasicParsing -TimeoutSec $seconds
    return $r.StatusCode -lt 400
  } catch { return $false }
}

$homeUrl = (EnvVal "NIDA_HOME_URL"); if (-not $homeUrl) { $homeUrl = "http://localhost:3000" }
$online = EnvVal "ONLINE_URL"
$homeUrl = $homeUrl.TrimEnd("/"); $online = $online.TrimEnd("/")

$pick = $null
if (IsUp $homeUrl 3) { $pick = $homeUrl }
elseif ($online) {
  Write-Host "This PC's copy is not running. Opening the online copy (it can take a minute to wake up)..."
  for ($i = 0; $i -lt 6 -and -not $pick; $i++) { if (IsUp $online 20) { $pick = $online } }
}
if (-not $pick) {
  Write-Host "Neither copy answers. Start this PC's copy with: docker compose up -d"
  Read-Host "Press Enter to close"
  exit 1
}
Start-Process "$pick/ar"
