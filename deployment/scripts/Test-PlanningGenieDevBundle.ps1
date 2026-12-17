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
foreach ($path in @($python,$gateway,$manifest)) { if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Artefact de bundle absent : $path" } }
$env:PYTHONNOUSERSITE = "1"
$env:PYTHONPATH = ""
$env:PYTHONHOME = ""
$env:DOTNET_ROOT = ""
$env:DOTNET_MULTILEVEL_LOOKUP = "0"
Write-Host "=== Python embarqué (sans site utilisateur ni PYTHONPATH) ==="
& $python -c "import sys,site,os,fastapi,uvicorn; root=os.path.dirname(os.path.abspath(sys.executable)); print('executable=',sys.executable); print('prefix=',sys.prefix); print('user_site_enabled=',site.ENABLE_USER_SITE); print('fastapi=',fastapi.__file__); print('uvicorn=',uvicorn.__file__); assert not site.ENABLE_USER_SITE; assert os.path.commonpath([root,os.path.abspath(fastapi.__file__)])==root; assert os.path.commonpath([root,os.path.abspath(uvicorn.__file__)])==root"
if ($LASTEXITCODE -ne 0) { throw "Échec du test d'isolation Python." }
Write-Host "=== Gateway autonome ==="
if ((Get-Item -LiteralPath $gateway).Length -lt 1000000) { throw "L'exécutable Gateway semble incomplet." }
Write-Host "Exécutable présent : $gateway"
Write-Host "Taille : $((Get-Item -LiteralPath $gateway).Length) octets"
Write-Host "=== Contrôle absence des outils globaux (information) ==="
$globalPython = Get-Command python -ErrorAction SilentlyContinue
$globalDotnet = Get-Command dotnet -ErrorAction SilentlyContinue
Write-Host "python PATH : $(if ($globalPython) {$globalPython.Source} else {'absent'})"
Write-Host "dotnet PATH : $(if ($globalDotnet) {$globalDotnet.Source} else {'absent'})"
Write-Host "OK : les vérifications statiques du bundle sont réussies. Le démarrage complet doit être validé avec Start-PlanningGenieDev.ps1 puis arrêt/redémarrage."
