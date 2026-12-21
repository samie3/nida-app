# One-line install of Nida on a Windows PC. Run in PowerShell:
#   irm https://raw.githubusercontent.com/samie3/nida-app/main/scripts/install-nida.ps1 | iex
#
# What it does: installs Docker Desktop with winget if missing, downloads the latest Nida into
# %USERPROFILE%\nida (keeps your .env and data on update), then runs scripts\start-nida.ps1 with
# auto-start at Windows sign-in and opens Nida in the browser. Safe to run again to update.
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
function Say($t) { Write-Host $t -ForegroundColor Cyan }

$Dir = Join-Path $Env:USERPROFILE "nida"
$Zip = "https://codeload.github.com/samie3/nida-app/zip/refs/heads/main"

# ---- Docker Desktop ---------------------------------------------------------------------------
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        Say "Installing Docker Desktop (one time, a few minutes)..."
        winget install -e --id Docker.DockerDesktop --accept-source-agreements --accept-package-agreements
        $Env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
        if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
            Say "Docker Desktop is installed. Restart Windows, open Docker Desktop once, then run the same command again."
            return
        }
    } else {
        Say "Install Docker Desktop from https://www.docker.com/products/docker-desktop/ then run the same command again."
        return
    }
}

# ---- Download / update Nida -------------------------------------------------------------------
Say "Downloading Nida..."
$Tmp = Join-Path $Env:TEMP ("nida-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $Tmp | Out-Null
Invoke-WebRequest -Uri $Zip -OutFile (Join-Path $Tmp "nida.zip") -UseBasicParsing
Expand-Archive -Path (Join-Path $Tmp "nida.zip") -DestinationPath $Tmp -Force
$Src = Get-ChildItem -Path $Tmp -Directory | Select-Object -First 1
New-Item -ItemType Directory -Path $Dir -Force | Out-Null
# copy everything except the local .env (secrets) so updates keep your settings
Get-ChildItem -Path $Src.FullName -Force | Where-Object { $_.Name -ne ".env" } | ForEach-Object {
    Copy-Item -Path $_.FullName -Destination $Dir -Recurse -Force
}
Set-Content -Path (Join-Path $Dir ".nida-updated") -Value (Get-Date -Format o)
Remove-Item -Path $Tmp -Recurse -Force -ErrorAction SilentlyContinue
Say "Nida is in $Dir"

# ---- Start ------------------------------------------------------------------------------------
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Dir "scripts\start-nida.ps1") -AutoStart
