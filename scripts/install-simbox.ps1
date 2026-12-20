# Nida SIM Box: one-command install on Windows 10/11 (double-click scripts\install-simbox.cmd).
#
#   powershell -ExecutionPolicy Bypass -File scripts\install-simbox.ps1 <PAIR-CODE> [<NIDA-API-URL>] [-Yes]
#
# The pairing code and the exact command come from Nida: Phones -> Connect SIM Box.
# Prints a PASS/FAIL checklist at the end. What it does:
#   1. Docker Desktop (installs it with winget if missing)
#   2. the Quectel EC25 on USB (vendor 2C7C, product 0125) and its Windows driver (opens Quectel's
#      official download page when the driver is missing); a quick SIM / signal check on the AT port
#   3. usbipd-win (installs it with winget) and hands the modem to Docker's Linux (WSL 2), where the
#      SIM Box runs; --auto-attach re-attaches it by itself after a replug
#   4. pairs this PC with your Nida account and saves the box token in .env
#   5. builds + starts the SIM Box container (it finds the ports and runs the AT setup: SIM, VoLTE/IMS,
#      operator profile auto-select, voice over USB) and switches the voice worker to the phone line
#   6. waits for the first report and prints the live checklist
param(
    [Parameter(Position = 0)][string]$Code = "",
    [Parameter(Position = 1)][string]$Api = "http://localhost:3000/api",
    [switch]$Yes,
    [switch]$Elevated
)
$ErrorActionPreference = "Continue"
Set-Location (Join-Path $PSScriptRoot "..")
$Api = $Api.TrimEnd("/")
$DriverUrl = "https://quectel.com/download-zone/?_sft_downloads-type=usb-drivers"
$Results = New-Object System.Collections.Generic.List[string]

function Pass($t) { $Results.Add("PASS  $t"); Write-Host "  [OK] $t" -ForegroundColor Green }
function Fail($t, $fix = "") { $Results.Add("FAIL  $t$(if ($fix) { " - $fix" })"); Write-Host "  [X]  $t$(if ($fix) { " - $fix" })" -ForegroundColor Red }
function Wait($t, $fix = "") { $Results.Add("WAIT  $t$(if ($fix) { " - $fix" })"); Write-Host "  [..] $t$(if ($fix) { " - $fix" })" -ForegroundColor Yellow }
function Step($t) { Write-Host ""; Write-Host $t -ForegroundColor Cyan }
function Ask($q) { if ($Yes) { return $true }; $a = Read-Host "$q [Y/n]"; return ($a -eq "" -or $a -match "^[Yy]") }
function Summary {
    Write-Host ""; Write-Host "Nida SIM Box checklist" -ForegroundColor Cyan
    foreach ($r in $Results) {
        $c = if ($r.StartsWith("PASS")) { "Green" } elseif ($r.StartsWith("FAIL")) { "Red" } else { "Yellow" }
        Write-Host "  $r" -ForegroundColor $c
    }
    Write-Host ""
}
function Finish([int]$code) {
    Summary
    if ($Elevated) { Read-Host "Press Enter to close" | Out-Null }  # this window was opened for admin rights
    exit $code
}

# usbipd needs administrator rights: restart elevated, keeping the arguments.
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
    if (-not $Code) { $Code = Read-Host "Pairing code from Nida (Phones -> Connect SIM Box)" }
    $argList = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`"", $Code, $Api)
    if ($Yes) { $argList += "-Yes" }
    $argList += "-Elevated"
    Start-Process powershell -Verb RunAs -ArgumentList $argList -Wait
    exit
}

if (-not $Code) { $Code = Read-Host "Pairing code from Nida (Phones -> Connect SIM Box)" }
$Code = ($Code.ToUpper() -replace "[^A-Z0-9]", "")
if ($Code.Length -ne 8) { Fail "Pairing code" "it has 8 letters/digits, e.g. ABCD-2345"; Finish 2 }

function Have($cmd) { return [bool](Get-Command $cmd -ErrorAction SilentlyContinue) }
function Refresh-Path { $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User") }

# ---------------------------------------------------------------- 1. Docker Desktop
Step "1/6  Docker Desktop"
if (-not (Have docker)) {
    if ((Have winget) -and (Ask "Docker Desktop is not installed. Install it now?")) {
        winget install -e --id Docker.DockerDesktop --accept-source-agreements --accept-package-agreements
        Refresh-Path
    }
    if (-not (Have docker)) {
        Start-Process "https://www.docker.com/products/docker-desktop/"
        Fail "Docker Desktop" "install it (the page just opened), restart Windows, then run this again"; Finish 1
    }
}
docker info *> $null
if ($LASTEXITCODE -ne 0) {
    $dd = Join-Path $env:ProgramFiles "Docker\Docker\Docker Desktop.exe"
    if (Test-Path $dd) { Start-Process $dd }
    Write-Host "  Starting Docker Desktop..."
    for ($i = 0; $i -lt 40; $i++) { Start-Sleep 5; docker info *> $null; if ($LASTEXITCODE -eq 0) { break } }
}
docker info *> $null
if ($LASTEXITCODE -eq 0) { Pass "Docker Desktop running" } else { Fail "Docker Desktop" "open Docker Desktop once and accept its terms, then run this again"; Finish 1 }

# ---------------------------------------------------------------- 2. modem + Windows driver
Step "2/6  Modem and Quectel driver"
$usb = Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | Where-Object { $_.InstanceId -match "VID_2C7C&PID_0125" }
if (-not $usb) {
    $any = Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | Where-Object { $_.InstanceId -match "VID_2C7C" }
    if ($any) { $usb = $any } else { Fail "Modem on USB" "plug the EC25 into a USB port, wait 10 s, run this again"; Finish 1 }
}
Pass "Modem on USB (Quectel)"
$bad = $usb | Where-Object { $_.Status -ne "OK" }
$atPort = Get-CimInstance Win32_SerialPort -ErrorAction SilentlyContinue | Where-Object { $_.Name -match "Quectel USB AT Port" } | Select-Object -First 1
if (-not $atPort) {
    $atPort = Get-CimInstance Win32_PnPEntity -ErrorAction SilentlyContinue | Where-Object { $_.Name -match "Quectel USB AT Port \((COM\d+)\)" } | Select-Object -First 1
}
if ($bad -and -not $atPort) {
    Start-Process $DriverUrl
    Wait "Quectel Windows driver" "optional: Quectel's official page just opened (free sign-up). The SIM Box itself runs in Linux and does not need it"
} elseif ($atPort) {
    Pass "Quectel Windows driver"
}

# Quick SIM + signal check on the Windows AT port (before the modem is handed to Docker).
function Send-AT($port, $cmd) {
    $port.DiscardInBuffer(); $port.Write("$cmd`r"); $buf = ""; $end = (Get-Date).AddSeconds(3)
    while ((Get-Date) -lt $end) { Start-Sleep -Milliseconds 100; $buf += $port.ReadExisting(); if ($buf -match "\r\n(OK|ERROR|\+CME ERROR[^\r]*)\r\n") { break } }
    return $buf
}
$comName = $null
if ($atPort) { if ($atPort.DeviceID -match "^COM\d+$") { $comName = $atPort.DeviceID } elseif ($atPort.Name -match "\((COM\d+)\)") { $comName = $Matches[1] } }
if ($comName) {
    try {
        $sp = New-Object System.IO.Ports.SerialPort $comName, 115200, "None", 8, "One"
        $sp.ReadTimeout = 1000; $sp.Open()
        $cpin = Send-AT $sp "AT+CPIN?"; $csq = Send-AT $sp "AT+CSQ"
        $sp.Close()
        if ($cpin -match "READY") { Pass "SIM ready" } elseif ($cpin -match "SIM PIN") { Fail "SIM" "the SIM asks for a PIN: put it in a phone and turn the PIN off" } else { Fail "SIM" "insert the SIM (gold contacts down), then run this again" }
        if ($csq -match "\+CSQ:\s*(\d+)") { $r = [int]$Matches[1]; if ($r -ge 10 -and $r -lt 99) { Pass "Signal ($r/31)" } else { Wait "Signal ($r/31)" "attach both antennas, move the modem near a window" } }
    } catch { Wait "AT check on $comName" "skipped (port busy); the SIM Box checks again" }
}

# ---------------------------------------------------------------- 3. hand the modem to Docker (usbipd)
Step "3/6  Connect the modem to Docker (usbipd)"
if (-not (Have usbipd)) {
    if (Have winget) { winget install -e --id dorssel.usbipd-win --accept-source-agreements --accept-package-agreements; Refresh-Path }
    if (-not (Have usbipd)) { Start-Process "https://github.com/dorssel/usbipd-win/releases/latest"; Fail "usbipd-win" "install it (the page just opened), then run this again"; Finish 1 }
}
$line = (usbipd list) | Select-String -Pattern "2c7c:0125|2c7c:" | Select-Object -First 1
if (-not $line) { Fail "Modem in usbipd" "unplug and replug the modem, then run this again"; Finish 1 }
$busid = ($line.ToString().Trim() -split "\s+")[0]
usbipd bind --busid $busid --force *> $null
usbipd detach --busid $busid *> $null
# --auto-attach keeps re-attaching after a replug or a Windows restart of WSL (self-heal), so it runs hidden.
Start-Process usbipd -ArgumentList @("attach", "--wsl", "--busid", $busid, "--auto-attach") -WindowStyle Hidden
Start-Sleep 8
$ports = docker run --rm -v /dev:/dev alpine sh -c "ls /dev/ttyUSB* 2>/dev/null" 2>$null
if (-not $ports) {
    # Docker's Linux may need the USB serial driver loaded once.
    docker run --rm --privileged -v /sys:/sys alpine sh -c "modprobe option 2>/dev/null; echo '2c7c 0125' > /sys/bus/usb-serial/drivers/option1/new_id 2>/dev/null" *> $null
    Start-Sleep 4
    $ports = docker run --rm -v /dev:/dev alpine sh -c "ls /dev/ttyUSB* 2>/dev/null" 2>$null
}
if ($ports) { Pass "Modem visible to Docker ($(($ports -join ' ').Trim()))" }
else { Fail "Modem visible to Docker" "Docker's Linux has no driver for the modem. Update WSL (wsl --update), restart, run this again; or use a small Linux PC"; Finish 1 }

# ---------------------------------------------------------------- 4. pair
Step "4/6  Pair with Nida"
if (-not (Test-Path ".env")) { & powershell -NoProfile -ExecutionPolicy Bypass -File scripts\gen-env.ps1 | Out-Null }
try {
    $body = @{ code = $Code; hostname = $env:COMPUTERNAME; os = "windows" } | ConvertTo-Json
    $resp = Invoke-RestMethod -Method Post -Uri "$Api/simbox/pair" -ContentType "application/json" -Body $body
} catch {
    Fail "Pairing" "Nida did not accept the code (it works once, for 30 minutes). Make a new one on Phones -> Connect SIM Box"; Finish 1
}
function Set-EnvLine($key, $value) {
    $lines = @(Get-Content ".env" -Encoding UTF8)
    $found = $false
    $lines = $lines | ForEach-Object { if ($_ -match "^$key=") { $found = $true; "$key=$value" } else { $_ } }
    if (-not $found) { $lines += "$key=$value" }
    [IO.File]::WriteAllLines((Join-Path (Get-Location) ".env"), [string[]]$lines, (New-Object Text.UTF8Encoding $false))
}
Set-EnvLine "SIMBOX_TOKEN" $resp.token
Set-EnvLine "SIMBOX_BOX_NAME" $resp.box
Set-EnvLine "CALL_TRANSPORT" "asterisk"
Set-EnvLine "SIMBOX_AUTODETECT" "1"
Set-EnvLine "SIMBOX_HOST_OS" "windows"
if ($Api -match "^http://(localhost|127\.0\.0\.1)") { Set-EnvLine "SIMBOX_API_URL" "" } else { Set-EnvLine "SIMBOX_API_URL" $Api }
Pass "Paired as box `"$($resp.box)`""

# ---------------------------------------------------------------- 5. start
Step "5/6  Start the SIM Box (first build takes 5-10 minutes)"
docker compose --profile simbox up -d --build simbox voice-worker
if ($LASTEXITCODE -eq 0) { Pass "SIM Box running" } else { Fail "SIM Box" "the build failed; send the last lines above to support"; Finish 1 }

# ---------------------------------------------------------------- 6. live checklist
Step "6/6  Waiting for the first report"
$fix = @{
    box = "the SIM Box is not reporting: docker compose logs simbox"
    modem = "plug the modem in (or use another USB port)"
    at = "the modem does not answer: unplug it, plug it back in, run this again"
    sim = "insert the SIM (contacts down) and remove its PIN in a phone first"
    network = "no operator yet: wait a minute; check the SIM works in a phone"
    signal = "weak signal: attach both antennas, move the box near a window"
    volte = "VoLTE not registered: press Restart modem in Nida, or ask STC to enable VoLTE on the SIM"
    audio = "voice port not ready: press Re-run setup in Nida"
    line = "add the line in Nida (Phones)"
    test_call = "make a test call from Nida: Phones -> Test call"
}
$status = $null
for ($i = 0; $i -lt 36; $i++) {
    try { $status = Invoke-RestMethod -Uri "$Api/simbox/status" -Headers @{ "X-Box-Token" = $resp.token } } catch { $status = $null }
    if ($status -and $status.last_report_at) { break }
    Start-Sleep 5
}
if (-not ($status -and $status.last_report_at)) { Fail "First report" "the box did not report within 3 minutes: docker compose logs simbox"; Finish 1 }
foreach ($c in $status.checklist) {
    $name = $c.id + $(if ($c.device) { " ($($c.device))" } else { "" })
    switch ($c.state) {
        "ok" { Pass $name }
        "fail" { Fail $name $fix[$c.id] }
        default { Wait $name $fix[$c.id] }
    }
}
if ($status.ready) { Finish 0 } else { Finish 1 }
