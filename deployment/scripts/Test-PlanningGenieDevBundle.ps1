[CmdletBinding()]
param(
    [string]$RepositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\\..")).Path
)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$root = (Resolve-Path -LiteralPath $RepositoryRoot -ErrorAction Stop).Path
$bundle = Join-Path $root "deployment\\artifacts\\dev-bundle"
$python = Join-Path $bundle "python\\python.exe"
$gateway = Join-Path $bundle "gateway\\PlanningGenie.Gateway.exe"
$manifest = Join-Path $bundle "bundle-manifest.json"
foreach ($path in @($python,$gateway,$manifest)) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Artefact absent : $path" }
}

Write-Host "=== 1/4 — Python embarqué, isolé des installations utilisateur ==="
$oldPythonNoUserSite = [Environment]::GetEnvironmentVariable("PYTHONNOUSERSITE","Process")
$oldPythonPath = [Environment]::GetEnvironmentVariable("PYTHONPATH","Process")
$oldPythonHome = [Environment]::GetEnvironmentVariable("PYTHONHOME","Process")
$env:PYTHONNOUSERSITE = "1"
$env:PYTHONPATH = ""
$env:PYTHONHOME = ""
try {
    $pythonCheck = @'
import sys, site, os, fastapi, uvicorn, sqlite3, ssl
root = os.path.dirname(os.path.abspath(sys.executable))
print(sys.executable)
print(sys.version)
print(site.ENABLE_USER_SITE)
print(fastapi.__file__)
print(uvicorn.__file__)
assert not site.ENABLE_USER_SITE
assert os.path.commonpath([root, os.path.abspath(fastapi.__file__)]) == root
assert os.path.commonpath([root, os.path.abspath(uvicorn.__file__)]) == root
'@
    & $python -c $pythonCheck
    if ($LASTEXITCODE -ne 0) { throw "Échec d'isolation ou d'import Python." }
}
finally {
    $env:PYTHONNOUSERSITE = $oldPythonNoUserSite
    $env:PYTHONPATH = $oldPythonPath
    $env:PYTHONHOME = $oldPythonHome
}

Write-Host "=== 2/4 — Configuration et manifeste ==="
$null = Get-Content -LiteralPath $manifest -Raw | ConvertFrom-Json
$gatewaySize = (Get-Item -LiteralPath $gateway).Length
if ($gatewaySize -lt 1000000) { throw "Gateway trop petit : $gatewaySize octets." }
Write-Host "Gateway autonome : $gatewaySize octets"

Write-Host "=== 3/4 — Démarrage réel du Gateway sans runtime .NET global ==="
foreach ($port in @(8443)) {
    $probe = [System.Net.Sockets.TcpClient]::new()
    try {
        $probe.Connect("127.0.0.1",$port)
        throw "Le port 127.0.0.1:$port est déjà utilisé ; arrêt du test pour ne pas perturber un service existant."
    }
    catch [System.Net.Sockets.SocketException] { }
    finally { $probe.Dispose() }
}
$envNames = @("ASPNETCORE_ENVIRONMENT","PLANNINGGENIE_GATEWAY_AUTH_MODE","PLANNINGGENIE_GATEWAY_ALLOW_DEVELOPMENT_AUTH","PLANNINGGENIE_IDENTITY_HMAC_KEY","DOTNET_MULTILEVEL_LOOKUP")
$previous = @{}
foreach ($name in $envNames) { $previous[$name] = [Environment]::GetEnvironmentVariable($name,"Process") }
$randomKey = New-Object byte[] 32
$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
$gatewayProcess = $null
try {
    $rng.GetBytes($randomKey)
    $env:ASPNETCORE_ENVIRONMENT = "Development"
    $env:PLANNINGGENIE_GATEWAY_AUTH_MODE = "development"
    $env:PLANNINGGENIE_GATEWAY_ALLOW_DEVELOPMENT_AUTH = "true"
    $env:PLANNINGGENIE_IDENTITY_HMAC_KEY = [Convert]::ToBase64String($randomKey)
    $env:DOTNET_MULTILEVEL_LOOKUP = "0"
    $gatewayProcess = Start-Process -FilePath $gateway -WorkingDirectory (Split-Path $gateway) -PassThru -RedirectStandardOutput (Join-Path $env:TEMP "PlanningGenie-Gateway-Test.out.log") -RedirectStandardError (Join-Path $env:TEMP "PlanningGenie-Gateway-Test.err.log")
    $deadline = [DateTime]::UtcNow.AddSeconds(25)
    $healthy = $false
    do {
        $gatewayProcess.Refresh()
        if ($gatewayProcess.HasExited) {
            $err = Get-Content (Join-Path $env:TEMP "PlanningGenie-Gateway-Test.err.log") -Raw -ErrorAction SilentlyContinue
            throw "Le Gateway autonome s'est arrêté (code $($gatewayProcess.ExitCode)). $err"
        }
        try {
            $response = Invoke-WebRequest -Uri "http://127.0.0.1:8443/gateway/health" -UseBasicParsing -TimeoutSec 2
            if ($response.StatusCode -eq 200) { $healthy = $true; break }
        }
        catch { Start-Sleep -Milliseconds 400 }
    } while ([DateTime]::UtcNow -lt $deadline)
    if (-not $healthy) {
        $err = Get-Content (Join-Path $env:TEMP "PlanningGenie-Gateway-Test.err.log") -Raw -ErrorAction SilentlyContinue
        throw "Le Gateway n'a pas répondu sainement dans le délai. $err"
    }
    Write-Host "Gateway démarré et /gateway/health répond HTTP 200."
}
finally {
    if ($gatewayProcess) {
        $gatewayProcess.Refresh()
        if (-not $gatewayProcess.HasExited) { Stop-Process -Id $gatewayProcess.Id -Force -ErrorAction SilentlyContinue }
    }
    $rng.Dispose()
    [Array]::Clear($randomKey,0,$randomKey.Length)
    foreach ($name in $envNames) { [Environment]::SetEnvironmentVariable($name,$previous[$name],"Process") }
}

Write-Host "=== 4/4 — Détection informative des outils système ==="
$globalPython = Get-Command python -ErrorAction SilentlyContinue
$globalDotnet = Get-Command dotnet -ErrorAction SilentlyContinue
Write-Host "Python global : $(if ($globalPython) {$globalPython.Source} else {'absent'})"
Write-Host ".NET global : $(if ($globalDotnet) {$globalDotnet.Source} else {'absent'})"
Write-Host "SUCCÈS : vérifications Python isolé et démarrage du Gateway autonome réussies."
