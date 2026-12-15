param(
    [switch]$Reset,
    [int]$Port = 8000
)

$ErrorActionPreference = 'Stop'
$repoPath = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$baseDatabase = Join-Path $PSScriptRoot 'planninggenie-test-base.sqlite'
$workingDatabase = Join-Path $PSScriptRoot 'planninggenie-test.sqlite'

if (-not (Test-Path -LiteralPath $baseDatabase)) { throw "Base de test absente : $baseDatabase" }
if ($Reset -or -not (Test-Path -LiteralPath $workingDatabase)) {
    Copy-Item -LiteralPath $baseDatabase -Destination $workingDatabase -Force
    Write-Host 'Base de travail réinitialisée avec les données fictives.'
}

$environment = @{
    APP_DB_PATH = $workingDatabase
    APP_ENV = 'development'
    APP_ENABLE_TEST_LOGIN = 'true'
    APP_PUBLIC_ORIGIN = "http://127.0.0.1:$Port"
    APP_ALLOW_LOCAL_HTTP = 'true'
}
$oldValues = @{}
foreach ($name in $environment.Keys) {
    $oldValues[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
    [Environment]::SetEnvironmentVariable($name, $environment[$name], 'Process')
}
$oldLocation = Get-Location
try {
    Set-Location -LiteralPath $repoPath
    Write-Host "PlanningGenie de test : http://127.0.0.1:$Port"
    Write-Host "Base isolée : $workingDatabase"
    Write-Host 'Arrête le serveur avec Ctrl+C.'
    python -m uvicorn app:app --host 127.0.0.1 --port $Port
}
finally {
    Set-Location -LiteralPath $oldLocation
    foreach ($name in $environment.Keys) {
        [Environment]::SetEnvironmentVariable($name, $oldValues[$name], 'Process')
    }
}
