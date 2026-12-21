# Start Nida on this Windows PC and open it in the browser. Safe to run any time.
#
#   scripts\start-nida.cmd                         (double-click) start, then open the browser
#   scripts\start-nida.cmd -NoBrowser              start without opening the browser
#   scripts\start-nida.cmd -AutoStart              also start Nida by itself when you sign in to Windows
#   scripts\start-nida.cmd -RemoveAutoStart        stop starting by itself
#   scripts\start-nida.cmd -Online https://nida-xxxx.onrender.com   first run: link the online copy
#
# What it does: starts Docker Desktop if it is not running, creates .env with fresh secrets if there is
# none (scripts\gen-env.ps1), runs "docker compose up -d", waits until the website answers, then opens it.
param(
    [switch]$NoBrowser,
    [switch]$AutoStart,
    [switch]$RemoveAutoStart,
    [string]$Online = ""
)
$ErrorActionPreference = "Continue"
Set-Location (Join-Path $PSScriptRoot "..")
$Root = (Get-Location).Path

function Say($t) { Write-Host $t -ForegroundColor Cyan }
function Fail($t) { Write-Host $t -ForegroundColor Red; exit 1 }

# ---- start at sign-in (optional): a shortcut in the Startup folder ------------------------------
$Startup = [Environment]::GetFolderPath("Startup")
$Link = Join-Path $Startup "Nida.lnk"
if ($RemoveAutoStart) {
    if (Test-Path $Link) { Remove-Item $Link -Force }
    Say "Nida no longer starts by itself when you sign in."
    exit 0
}
if ($AutoStart) {
    $shell = New-Object -ComObject WScript.Shell
    $sc = $shell.CreateShortcut($Link)
    $sc.TargetPath = "powershell.exe"
    $sc.Arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$Root\scripts\start-nida.ps1`" -NoBrowser"
    $sc.WorkingDirectory = $Root
    $sc.WindowStyle = 7
    $sc.Save()
    Say "Nida will start by itself when you sign in to Windows."
}

# ---- Docker Desktop -----------------------------------------------------------------------------
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Fail "Docker Desktop is not installed. Install it from https://www.docker.com/products/docker-desktop/ then double-click this file again."
}
docker info *> $null
if ($LASTEXITCODE -ne 0) {
    Say "Starting Docker Desktop..."
    $exe = Join-Path $Env:ProgramFiles "Docker\Docker\Docker Desktop.exe"
    if (Test-Path $exe) { Start-Process $exe | Out-Null }
    for ($i = 0; $i -lt 90; $i++) {
        Start-Sleep -Seconds 2
        docker info *> $null
        if ($LASTEXITCODE -eq 0) { break }
    }
    docker info *> $null
    if ($LASTEXITCODE -ne 0) { Fail "Docker Desktop is not running yet. Open it, wait until it says Engine running, then try again." }
}

# ---- settings file ------------------------------------------------------------------------------
if (-not (Test-Path ".env")) {
    Say "First start: creating the settings file (.env) with new secrets."
    if ($Online) { & "$PSScriptRoot\gen-env.ps1" -Online $Online } else { & "$PSScriptRoot\gen-env.ps1" }
    if (-not (Test-Path ".env")) { Fail "Could not create .env." }
}
$HomeUrl = "http://localhost:3000"
$line = Select-String -Path ".env" -Pattern '^NIDA_HOME_URL=(.*)$' | Select-Object -Last 1
if ($line) {
    $v = ($line.Matches[0].Groups[1].Value -replace '\s+#.*$', '').Trim().Trim('"')
    if ($v) { $HomeUrl = $v }
}
$HomeUrl = $HomeUrl.TrimEnd('/')

# ---- start ----------------------------------------------------------------------------------------
Say "Starting Nida (the first start builds it and takes 5-10 minutes)..."
$Marker = Join-Path $Root ".nida-updated"
if (Test-Path $Marker) {
    Say "New version found: rebuilding (5-10 minutes the first time)..."
    docker compose up -d --build --remove-orphans
    if ($LASTEXITCODE -eq 0) { Remove-Item $Marker -Force -ErrorAction SilentlyContinue }
} else {
    docker compose up -d
}
if ($LASTEXITCODE -ne 0) { Fail "Nida could not start. Send the text above to whoever helps you." }

Write-Host -NoNewline "Waiting for Nida to answer"
$ok = $false
for ($i = 0; $i -lt 300; $i++) {
    try {
        $r = Invoke-WebRequest -Uri "$HomeUrl/ar/health" -UseBasicParsing -TimeoutSec 3
        if ($r.StatusCode -lt 400) { $ok = $true; break }
    } catch { }
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:3000/ar/health" -UseBasicParsing -TimeoutSec 3
        if ($r.StatusCode -lt 400) { $ok = $true; $HomeUrl = "http://localhost:3000"; break }
    } catch { }
    if ($i -eq 45) { Write-Host ""; Say "Still starting. Web status:"; docker compose ps web; docker compose logs --tail 15 web }
    Write-Host -NoNewline "."
    Start-Sleep -Seconds 2
}
Write-Host ""
if (-not $ok) { docker compose logs --tail 40 web; Fail "Nida is not answering yet. Send the text above to whoever helps you." }
Say "Nida is running: $HomeUrl"
if (-not $NoBrowser) { Start-Process "$HomeUrl/ar" }
exit 0
