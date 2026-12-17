[CmdletBinding()]
param(
    [string]$RepositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
)
$ErrorActionPreference = "Stop"

$root = (Resolve-Path -LiteralPath $RepositoryRoot -ErrorAction Stop).Path
$rootPython = Join-Path $root "python\python.exe"
$rootGateway = Join-Path $root "gateway\PlanningGenie.Gateway.exe"
if ((Test-Path -LiteralPath $rootPython -PathType Leaf) -and (Test-Path -LiteralPath $rootGateway -PathType Leaf)) {
    $bundle = $root
} else {
    $bundle = Join-Path $root "deployment\artifacts\dev-bundle"
}
$python = Join-Path $bundle "python\python.exe"
$gateway = Join-Path $bundle "gateway\PlanningGenie.Gateway.exe"
$manifest = Join-Path $bundle "bundle-manifest.json"
$requiredProjectPaths = @(
    "app.py", "requirements.txt", "html", "auth", "routers", "services",
    "repositories", "db", "SQL\\BDD.sql", "SQL\\initialize_database.py",
    "deployment\\gateway\\PlanningGenie.Gateway\\PlanningGenie.Gateway.csproj",
    "deployment\\scripts\\Start-PlanningGenieDev.ps1",
    "deployment\\scripts\\Stop-PlanningGenieDev.ps1"
)
foreach ($relative in $requiredProjectPaths) {
    $candidate = Join-Path $bundle $relative
    if (-not (Test-Path -LiteralPath $candidate)) { throw "Complete project content missing from bundle: $relative" }
}
$sourceFileCount = @(Get-ChildItem -LiteralPath $bundle -Recurse -File | Where-Object { $_.FullName -notlike "*\\python\\*" -and $_.FullName -notlike "*\\gateway\\*" }).Count
if ($sourceFileCount -lt 100) { throw "Project source inventory unexpectedly small: $sourceFileCount files." }
foreach ($path in @($python,$gateway,$manifest)) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Missing bundle artifact: $path" }
}

Write-Host "=== 0/5 - Complete PlanningGenie project ==="`nWrite-Host "Project source files: $sourceFileCount"`nWrite-Host "=== 1/5 - Isolated bundled Python ==="
$pythonCheckPath = Join-Path $env:TEMP ("PlanningGenie-PythonCheck-" + [guid]::NewGuid().ToString("N") + ".py")
$pythonLines = @(
    "import sys, site, os, fastapi, uvicorn, sqlite3, ssl",
    "root = os.path.dirname(os.path.abspath(sys.executable))",
    "print(sys.executable)",
    "print(sys.version)",
    "print(site.ENABLE_USER_SITE)",
    "print(fastapi.__file__)",
    "print(uvicorn.__file__)",
    "assert not site.ENABLE_USER_SITE",
    "assert os.path.commonpath([root, os.path.abspath(fastapi.__file__)]) == root",
    "assert os.path.commonpath([root, os.path.abspath(uvicorn.__file__)]) == root"
)
[System.IO.File]::WriteAllLines($pythonCheckPath, $pythonLines, [System.Text.Encoding]::ASCII)
$pythonEnvNames = @("PYTHONNOUSERSITE","PYTHONPATH","PYTHONHOME")
$pythonPrevious = @{}
foreach ($name in $pythonEnvNames) { $pythonPrevious[$name] = [Environment]::GetEnvironmentVariable($name,"Process") }
try {
    $env:PYTHONNOUSERSITE = "1"
    $env:PYTHONPATH = ""
    $env:PYTHONHOME = ""
    & $python $pythonCheckPath
    if ($LASTEXITCODE -ne 0) { throw "Bundled Python isolation/import check failed." }
}
finally {
    foreach ($name in $pythonEnvNames) { [Environment]::SetEnvironmentVariable($name,$pythonPrevious[$name],"Process") }
    Remove-Item -LiteralPath $pythonCheckPath -Force -ErrorAction SilentlyContinue
}

Write-Host "=== 2/5 - Manifest and executable ==="
$null = Get-Content -LiteralPath $manifest -Raw | ConvertFrom-Json
$gatewaySize = (Get-Item -LiteralPath $gateway).Length
if ($gatewaySize -lt 1000000) { throw "Gateway executable too small: $gatewaySize bytes." }
Write-Host "Self-contained Gateway: $gatewaySize bytes"

Write-Host "=== 3/5 - Gateway runtime smoke test ==="
$port = 8443
$probe = [System.Net.Sockets.TcpClient]::new()
try {
    $probe.Connect("127.0.0.1",$port)
    throw "Port 127.0.0.1:$port is already in use; refusing to disturb an existing process."
}
catch [System.Net.Sockets.SocketException] { }
finally { $probe.Dispose() }

$envNames = @("ASPNETCORE_ENVIRONMENT","PLANNINGGENIE_GATEWAY_AUTH_MODE","PLANNINGGENIE_GATEWAY_ALLOW_DEVELOPMENT_AUTH","PLANNINGGENIE_IDENTITY_HMAC_KEY","DOTNET_MULTILEVEL_LOOKUP")
$previous = @{}
foreach ($name in $envNames) { $previous[$name] = [Environment]::GetEnvironmentVariable($name,"Process") }
$randomKey = New-Object byte[] 32
$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
$gatewayProcess = $null
$outLog = Join-Path $env:TEMP "PlanningGenie-Gateway-Test.out.log"
$errLog = Join-Path $env:TEMP "PlanningGenie-Gateway-Test.err.log"
try {
    $rng.GetBytes($randomKey)
    $env:ASPNETCORE_ENVIRONMENT = "Development"
    $env:PLANNINGGENIE_GATEWAY_AUTH_MODE = "development"
    $env:PLANNINGGENIE_GATEWAY_ALLOW_DEVELOPMENT_AUTH = "true"
    $env:PLANNINGGENIE_IDENTITY_HMAC_KEY = [Convert]::ToBase64String($randomKey)
    $env:DOTNET_MULTILEVEL_LOOKUP = "0"
    $gatewayProcess = Start-Process -FilePath $gateway -WorkingDirectory (Split-Path $gateway) -PassThru -RedirectStandardOutput $outLog -RedirectStandardError $errLog
    $deadline = [DateTime]::UtcNow.AddSeconds(25)
    $healthy = $false
    do {
        $gatewayProcess.Refresh()
        if ($gatewayProcess.HasExited) {
            $err = Get-Content $errLog -Raw -ErrorAction SilentlyContinue
            throw "Gateway exited (code $($gatewayProcess.ExitCode)). $err"
        }
        try {
            $response = Invoke-WebRequest -Uri "http://127.0.0.1:8443/gateway/health" -UseBasicParsing -TimeoutSec 2
            if ($response.StatusCode -eq 200) { $healthy = $true; break }
        }
        catch { Start-Sleep -Milliseconds 400 }
    } while ([DateTime]::UtcNow -lt $deadline)
    if (-not $healthy) {
        $err = Get-Content $errLog -Raw -ErrorAction SilentlyContinue
        throw "Gateway health endpoint did not return HTTP 200. $err"
    }
    Write-Host "Gateway started; /gateway/health returned HTTP 200."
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

Write-Host "=== 4/5 - System tool detection ==="
$globalPython = Get-Command python -ErrorAction SilentlyContinue
$globalDotnet = Get-Command dotnet -ErrorAction SilentlyContinue
Write-Host ("Global Python: " + $(if ($globalPython) {$globalPython.Source} else {"absent"}))
Write-Host ("Global .NET: " + $(if ($globalDotnet) {$globalDotnet.Source} else {"absent"}))
Write-Host "SUCCESS: bundled Python and self-contained Gateway checks passed."
