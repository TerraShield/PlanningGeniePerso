[CmdletBinding()]
param(
    [string]$RepositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\\..")).Path,
    [string]$PythonExe
)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
$root = (Resolve-Path -LiteralPath $RepositoryRoot -ErrorAction Stop).Path
$runtimePython = Join-Path $root "python\\python.exe"
$gatewayExe = Join-Path $root "gateway\\PlanningGenie.Gateway.exe"
if (-not (Test-Path -LiteralPath $runtimePython -PathType Leaf)) {
    $runtimePython = Join-Path $root "deployment\\artifacts\\dev-bundle\\python\\python.exe"
}
if (-not (Test-Path -LiteralPath $gatewayExe -PathType Leaf)) {
    $gatewayExe = Join-Path $root "deployment\\artifacts\\dev-bundle\\gateway\\PlanningGenie.Gateway.exe"
}
$appRoot = $root
$dbPath = Join-Path $root "SQL\\fichier.sqlite"
$initializer = Join-Path $root "SQL\\initialize_database.py"
$schema = Join-Path $root "SQL\\BDD.sql"
$stateRoot = Join-Path $env:LOCALAPPDATA "PlanningGenie\\dev"
if (-not $PythonExe) {
    if (Test-Path -LiteralPath $runtimePython -PathType Leaf) { $PythonExe = $runtimePython }
    else {
        $venvPython = Join-Path $root ".venv\\Scripts\\python.exe"
        if (Test-Path -LiteralPath $venvPython -PathType Leaf) { $PythonExe = $venvPython }
        else { throw "Python embarqué absent. Exécutez Prepare-PlanningGenieDev.ps1. Aucun Python global n'est utilisé automatiquement." }
    }
}
foreach ($file in @((Join-Path $appRoot "app.py"), $PythonExe, $gatewayExe, $initializer, $schema)) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Prérequis absent : $file" }
}
if (-not (Test-Path -LiteralPath (Join-Path $appRoot "requirements.txt") -PathType Leaf)) { throw "requirements.txt absent." }
$savedNoUserSite = [Environment]::GetEnvironmentVariable("PYTHONNOUSERSITE", "Process")
$savedPythonPath = [Environment]::GetEnvironmentVariable("PYTHONPATH", "Process")
$savedPythonHome = [Environment]::GetEnvironmentVariable("PYTHONHOME", "Process")
$env:PYTHONNOUSERSITE = "1"
$env:PYTHONPATH = ""
$env:PYTHONHOME = ""
& $PythonExe -c "import sys, fastapi, uvicorn; print('Python:', sys.executable); print('Prefix:', sys.prefix); print('FastAPI:', fastapi.__file__); print('Uvicorn:', uvicorn.__file__)" 
$pythonCheckCode = $LASTEXITCODE
[Environment]::SetEnvironmentVariable("PYTHONNOUSERSITE", $savedNoUserSite, "Process")
[Environment]::SetEnvironmentVariable("PYTHONPATH", $savedPythonPath, "Process")
[Environment]::SetEnvironmentVariable("PYTHONHOME", $savedPythonHome, "Process")
if ($pythonCheckCode -ne 0) { throw "Les dépendances embarquées sont incomplètes. Relancez Prepare-PlanningGenieDev.ps1." }
if (-not (Test-Path -LiteralPath $dbPath -PathType Leaf)) {
    Write-Host "Initialisation d'une base SQLite vierge..."
    & $PythonExe $initializer --db $dbPath --schema $schema
    if ($LASTEXITCODE -ne 0) { throw "Échec de l'initialisation SQLite ($LASTEXITCODE)." }
}
New-Item -ItemType Directory -Path $stateRoot -Force | Out-Null
$pidFile = Join-Path $stateRoot "processes.json"
if (Test-Path -LiteralPath $pidFile) { throw "Un état de démarrage existe déjà ($pidFile). Lancez Stop-PlanningGenieDev.ps1 avant de redémarrer." }
foreach ($port in @(8000,8443)) {
    $tcp = [System.Net.Sockets.TcpClient]::new()
    try { $tcp.Connect("127.0.0.1",$port); throw "Le port localhost:$port est déjà utilisé." }
    catch [System.Net.Sockets.SocketException] { }
    finally { $tcp.Dispose() }
}
$environmentNames = @(
    "APP_ENV", "APP_PUBLIC_ORIGIN", "APP_DB_PATH", "APP_ENABLE_TEST_LOGIN",
    "APP_ALLOW_LOCAL_HTTP", "ASPNETCORE_ENVIRONMENT",
    "PLANNINGGENIE_GATEWAY_AUTH_MODE", "PLANNINGGENIE_GATEWAY_ALLOW_DEVELOPMENT_AUTH",
    "PLANNINGGENIE_IDENTITY_AUDIENCE", "PLANNINGGENIE_IDENTITY_HMAC_KEY",
    "PYTHONNOUSERSITE", "PYTHONPATH", "PYTHONHOME"
)
$previousEnvironment = @{}
foreach ($name in $environmentNames) { $previousEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, "Process") }
$env:PYTHONNOUSERSITE = "1"
$env:PYTHONPATH = ""
$env:PYTHONHOME = ""
$env:APP_ENV = "development"
$env:APP_PUBLIC_ORIGIN = "http://127.0.0.1:8443"
$env:APP_DB_PATH = $dbPath
$env:APP_ENABLE_TEST_LOGIN = "true"
$env:APP_ALLOW_LOCAL_HTTP = "true"
$env:ASPNETCORE_ENVIRONMENT = "Development"
$env:PLANNINGGENIE_GATEWAY_AUTH_MODE = "development"
$env:PLANNINGGENIE_GATEWAY_ALLOW_DEVELOPMENT_AUTH = "true"
$env:PLANNINGGENIE_IDENTITY_AUDIENCE = "planninggenie-api"
$key = New-Object byte[] 32
$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
try { $rng.GetBytes($key); $env:PLANNINGGENIE_IDENTITY_HMAC_KEY = [Convert]::ToBase64String($key) }
finally { $rng.Dispose(); [Array]::Clear($key,0,$key.Length) }
$pythonOut = Join-Path $stateRoot "fastapi.out.log"
$pythonErr = Join-Path $stateRoot "fastapi.err.log"
$gatewayOut = Join-Path $stateRoot "gateway.out.log"
$gatewayErr = Join-Path $stateRoot "gateway.err.log"
$pythonProcess = $null
$gatewayProcess = $null
try {
    $pythonProcess = Start-Process -FilePath $PythonExe -ArgumentList @("-m","uvicorn","app:app","--host","127.0.0.1","--port","8000","--workers","1") -WorkingDirectory $appRoot -PassThru -RedirectStandardOutput $pythonOut -RedirectStandardError $pythonErr
    Start-Sleep -Seconds 2
    $pythonProcess.Refresh()
    if ($pythonProcess.HasExited) { throw "FastAPI s'est arrêté au démarrage. Voir $pythonErr" }
    $gatewayProcess = Start-Process -FilePath $gatewayExe -WorkingDirectory (Split-Path $gatewayExe) -PassThru -RedirectStandardOutput $gatewayOut -RedirectStandardError $gatewayErr
    $deadline = [DateTime]::UtcNow.AddSeconds(30)
    $ready = $false
    do {
        $gatewayProcess.Refresh()
        if ($gatewayProcess.HasExited) { throw "Gateway arrêté au démarrage. Voir $gatewayErr" }
        try {
            $response = Invoke-WebRequest -Uri "http://127.0.0.1:8443/gateway/health" -UseBasicParsing -TimeoutSec 2
            if ($response.StatusCode -eq 200) { $ready = $true; break }
        } catch { Start-Sleep -Milliseconds 500 }
    } while ([DateTime]::UtcNow -lt $deadline)
    if (-not $ready) { throw "Gateway non prêt après 30 secondes. Voir $gatewayErr" }
    @{ fastapiPid=$pythonProcess.Id; gatewayPid=$gatewayProcess.Id; startedAt=(Get-Date).ToString("o"); root=$root } | ConvertTo-Json | Set-Content -LiteralPath $pidFile -Encoding UTF8
    Write-Host "PlanningGénie démarré en local : http://127.0.0.1:8443"
    Write-Host "FastAPI : 127.0.0.1:8000 (non exposé)"
    Write-Host "Journaux : $stateRoot"
    Write-Host "Arrêt : .\\deployment\\scripts\\Stop-PlanningGenieDev.ps1"
}
catch {
    if ($gatewayProcess -and -not $gatewayProcess.HasExited) { Stop-Process -Id $gatewayProcess.Id -Force -ErrorAction SilentlyContinue }
    if ($pythonProcess -and -not $pythonProcess.HasExited) { Stop-Process -Id $pythonProcess.Id -Force -ErrorAction SilentlyContinue }
    throw
}
finally {
    foreach ($name in $environmentNames) { [Environment]::SetEnvironmentVariable($name, $previousEnvironment[$name], "Process") }
    [Array]::Clear($key, 0, $key.Length)
}
