[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$InstallRoot,
    [Parameter(Mandatory = $true)][string]$PublicOrigin,
    [Parameter(Mandatory = $true)][string]$CertificateFile,
    [Parameter(Mandatory = $true)][string]$PrivateKeyFile,
    [int]$Port = 8443,
    [string]$ListenHost = "0.0.0.0"
)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
$root = (Resolve-Path -LiteralPath $InstallRoot).Path
$appPath = Join-Path $root "app"
$python = Join-Path $root "runtime\python\python.exe"
$dbPath = Join-Path $root "data\fichier.sqlite"
$logPath = Join-Path $root "logs"
if (-not (Test-Path -LiteralPath (Join-Path $appPath "app.py"))) { throw "app.py est introuvable dans $appPath." }
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw "Python portable introuvable : $python" }
if (-not (Test-Path -LiteralPath $dbPath -PathType Leaf)) { throw "Base SQLite absente : $dbPath. Aucune base vide ne sera créée." }
if (-not (Test-Path -LiteralPath $CertificateFile -PathType Leaf)) { throw "Certificat PEM introuvable : $CertificateFile" }
if (-not (Test-Path -LiteralPath $PrivateKeyFile -PathType Leaf)) { throw "Clé privée PEM introuvable : $PrivateKeyFile" }
if ($Port -lt 1 -or $Port -gt 65535) { throw "Port TCP invalide : $Port" }
try { $origin = [uri]$PublicOrigin } catch { throw "PublicOrigin n'est pas une URL valide." }
if (-not $origin.IsAbsoluteUri -or $origin.Scheme -ne "https" -or $origin.UserInfo -or $origin.Query -or $origin.Fragment -or $origin.AbsolutePath -ne "/" -or $origin.Port -ne $Port) {
    throw "PublicOrigin doit être une origine HTTPS à la racine, avec le même port que -Port."
}
New-Item -ItemType Directory -Path $logPath -Force | Out-Null
$env:APP_ENV = "production"
$env:APP_PUBLIC_ORIGIN = $origin.GetLeftPart([System.UriPartial]::Authority).TrimEnd("/") + "/"
$env:APP_DB_PATH = $dbPath
$env:APP_ENABLE_TEST_LOGIN = "false"
$env:APP_ALLOW_LOCAL_HTTP = "false"
$env:ALLOW_LOGIN_OVERRIDE = "false"
$arguments = @("-m", "uvicorn", "app:app", "--host", $ListenHost, "--port", "$Port", "--workers", "1", "--ssl-certfile", (Resolve-Path -LiteralPath $CertificateFile).Path, "--ssl-keyfile", (Resolve-Path -LiteralPath $PrivateKeyFile).Path)
$logFile = Join-Path $logPath ("server-" + (Get-Date -Format "yyyyMMdd-HHmmss") + ".log")
Push-Location $appPath
try {
    Write-Output "Démarrage PlanningGénie sur https://$($origin.Authority)/"
    Write-Output "Base SQLite : $dbPath"
    Write-Output "Journal : $logFile"
    & $python @arguments 2>&1 | Tee-Object -FilePath $logFile -Append
    $serverExitCode = $LASTEXITCODE
    if ($serverExitCode -ne 0) { throw "Uvicorn s'est arrêté avec le code $serverExitCode. Consulter $logFile." }
}
finally { Pop-Location }
