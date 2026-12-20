# Create .env from .env.example with fresh random secrets (Windows PowerShell 5.1 or PowerShell 7).
#
#   powershell -ExecutionPolicy Bypass -File scripts\gen-env.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\gen-env.ps1 -Domain nida.example.com   # server with HTTPS
#   powershell -ExecutionPolicy Bypass -File scripts\gen-env.ps1 -Force                     # replace .env (keeps .env.bak)
#   powershell -ExecutionPolicy Bypass -File scripts\gen-env.ps1 -Online https://nida-xxxx.onrender.com   # link the online standby copy
#
# Same result as scripts/gen-env.sh: SECRET_KEY, ENCRYPTION_KEY (Fernet), INTERNAL_API_TOKEN, SYNC_TOKEN,
# SIMBOX_ARI_PASSWORD, POSTGRES_PASSWORD (+ DATABASE_URL), FAKE_WEBHOOK_SECRET, MOYASAR_WEBHOOK_SECRET.
# Keys you get from a provider (Stripe whsec_..., API keys) are left empty: paste them yourself.
param(
    [string]$Domain = "",
    [string]$Online = "",
    [switch]$Force
)
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

$Domain = ($Domain -replace '^https?://', '') -replace '/.*$', ''

if ((Test-Path ".env") -and -not $Force) {
    Write-Host ".env already exists. Nothing changed. (Use -Force to replace it; your old one is kept as .env.bak.)" -ForegroundColor Yellow
    Write-Host "WARNING: replacing ENCRYPTION_KEY or POSTGRES_PASSWORD on a running install breaks saved keys / the database." -ForegroundColor Yellow
    exit 1
}
if (Test-Path ".env") { Copy-Item ".env" ".env.bak" -Force }

$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
function New-Bytes([int]$n) { $b = New-Object byte[] $n; $rng.GetBytes($b); return ,$b }
# url-safe random text (no padding)
function New-Secret([int]$n) { ([Convert]::ToBase64String((New-Bytes $n))).TrimEnd('=').Replace('+', '-').Replace('/', '_') }
# a real Fernet key: 32 random bytes, url-safe base64 WITH padding (44 characters)
function New-Fernet { ([Convert]::ToBase64String((New-Bytes 32))).Replace('+', '-').Replace('/', '_') }

$pg = New-Secret 24
$val = [ordered]@{
    SECRET_KEY             = New-Secret 48
    ENCRYPTION_KEY         = New-Fernet
    INTERNAL_API_TOKEN     = New-Secret 32
    SYNC_TOKEN             = New-Secret 32
    SYNC_ROLE              = "primary"
    SIMBOX_ARI_PASSWORD    = New-Secret 24
    POSTGRES_PASSWORD      = $pg
    DATABASE_URL           = "postgresql://nida:$pg@db:5432/nida"
    FAKE_WEBHOOK_SECRET    = New-Secret 32
    MOYASAR_WEBHOOK_SECRET = New-Secret 32
}
$Online = $Online.Trim().TrimEnd('/')
if ($Online) {
    # This PC is the main copy; it syncs with the online copy and keeps it awake.
    $val["SYNC_PEER_URL"] = $Online
    $val["ONLINE_URL"] = $Online
}
if ($Domain) {
    $val["DOMAIN"] = $Domain
    $val["APP_ENV"] = "production"
    $val["APP_URL"] = "https://$Domain"
    $val["CORS_ORIGINS"] = "https://$Domain"
    $val["NEXT_PUBLIC_SITE_URL"] = "https://$Domain"
    $val["VOICE_WORKER_PUBLIC_URL"] = "wss://$Domain"
    $val["COOKIE_SECURE"] = "true"
}

$seen = @{}
$out = foreach ($line in [System.IO.File]::ReadAllLines((Resolve-Path ".env.example"))) {
    if ($line -match '^([A-Z_][A-Z0-9_]*)=(.*)$' -and $val.Contains($Matches[1])) {
        $key = $Matches[1]
        $comment = ""
        if ($Matches[2] -match '(\s+#.*)$') { $comment = $Matches[1] }
        $seen[$key] = $true
        "$key=$($val[$key])$comment"
    } else {
        $line
    }
}
foreach ($key in $val.Keys) { if (-not $seen.ContainsKey($key)) { $out += "$key=$($val[$key])" } }

# LF line endings + UTF-8 without BOM: Docker reads it the same as on Linux.
$text = ($out -join "`n") + "`n"
[System.IO.File]::WriteAllText((Join-Path (Get-Location) ".env"), $text, (New-Object System.Text.UTF8Encoding $false))

Write-Host "Created .env with new random secrets." -ForegroundColor Green
if ($Domain) {
    Write-Host "Set up for https://$Domain (production). Start with:"
    Write-Host "  docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build"
} else {
    Write-Host "Start with:  docker compose up -d --build   then open http://localhost:3000"
}
Write-Host "IMPORTANT: keep a private copy of .env (password manager). Without ENCRYPTION_KEY saved provider keys cannot be read." -ForegroundColor Yellow
