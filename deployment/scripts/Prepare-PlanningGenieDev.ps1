[CmdletBinding()]
param(
    [string]$RepositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\\..")).Path,
    [string]$PythonExe = "python"
)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
$root = (Resolve-Path -LiteralPath $RepositoryRoot -ErrorAction Stop).Path
$pythonCommand = Get-Command $PythonExe -ErrorAction Stop
$sourcePython = $pythonCommand.Source
$pythonInfo = & $sourcePython -c "import sys,struct; print(sys.version_info.major); print(sys.version_info.minor); print(struct.calcsize('P')*8); print(sys.base_prefix)"
if ($LASTEXITCODE -ne 0) { throw "Impossible d'interroger Python." }
if ($pythonInfo[0] -ne "3" -or $pythonInfo[1] -ne "14" -or $pythonInfo[2] -ne "64") { throw "Python 3.14 x64 est requis pour préparer le runtime embarqué. Détecté : $($pythonInfo -join ' / ')" }
$basePrefix = $pythonInfo[3]
if (-not (Test-Path -LiteralPath (Join-Path $basePrefix "python.exe"))) { throw "Installation Python source incomplète : $basePrefix" }
$project = Join-Path $root "deployment\\gateway\\PlanningGenie.Gateway\\PlanningGenie.Gateway.csproj"
$requirements = Join-Path $root "requirements.txt"
$bundle = Join-Path $root "deployment\\artifacts\\dev-bundle"
$pythonTarget = Join-Path $bundle "python"
$gatewayTarget = Join-Path $bundle "gateway"
if (-not (Get-Command dotnet -ErrorAction SilentlyContinue)) { throw ".NET SDK 10 requis sur la machine de préparation." }
if (-not (Test-Path -LiteralPath $project) -or -not (Test-Path -LiteralPath $requirements)) { throw "Projet Gateway ou requirements.txt absent." }
if (Test-Path -LiteralPath $bundle) { Remove-Item -LiteralPath $bundle -Recurse -Force }
New-Item -ItemType Directory -Path $pythonTarget -Force | Out-Null
New-Item -ItemType Directory -Path $gatewayTarget -Force | Out-Null
Write-Host "Copie du runtime Python 3.14 x64..."
& robocopy $basePrefix $pythonTarget /E /NFL /NDL /NJH /NJS /NP /XD "site-packages" "__pycache__"
$copyCode = $LASTEXITCODE
if ($copyCode -ge 8) { throw "Échec de copie du runtime Python (robocopy $copyCode)." }
$sitePackages = Join-Path $pythonTarget "Lib\\site-packages"
New-Item -ItemType Directory -Path $sitePackages -Force | Out-Null
Write-Host "Installation des dépendances applicatives dans le runtime embarqué..."
& $sourcePython -m pip install --disable-pip-version-check --no-warn-script-location --target $sitePackages -r $requirements
if ($LASTEXITCODE -ne 0) { throw "Échec de préparation des dépendances Python. La machine de préparation doit avoir accès aux packages ou à un index/cache pip." }
& (Join-Path $pythonTarget "python.exe") -c "import sys, fastapi, uvicorn; print(sys.executable); print(fastapi.__file__); print(uvicorn.__file__)"
if ($LASTEXITCODE -ne 0) { throw "Le runtime Python embarqué ne charge pas FastAPI/Uvicorn." }
Write-Host "Compilation autonome du Gateway..."
& dotnet restore $project --ignore-failed-sources
if ($LASTEXITCODE -ne 0) { throw "Échec dotnet restore. Préparez le cache NuGet sur cette machine." }
& dotnet publish $project -c Release -r win-x64 --self-contained true --no-restore -p:PublishSingleFile=true -p:IncludeNativeLibrariesForSelfExtract=true -o $gatewayTarget
if ($LASTEXITCODE -ne 0) { throw "Échec dotnet publish." }
if (-not (Test-Path -LiteralPath (Join-Path $gatewayTarget "PlanningGenie.Gateway.exe"))) { throw "Exécutable Gateway absent." }
@{
    createdAt=(Get-Date).ToString("o")
    pythonVersion=(& (Join-Path $pythonTarget "python.exe") --version 2>&1 | Out-String).Trim()
    gateway="self-contained win-x64"
    pythonRequirements=(Get-Content -LiteralPath $requirements)
} | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $bundle "bundle-manifest.json") -Encoding UTF8
Write-Host "Bundle autonome préparé : $bundle"
Write-Host "Recette isolée : exécuter Test-PlanningGenieDevBundle.ps1 sur une VM Windows sans Python/.NET globaux."
