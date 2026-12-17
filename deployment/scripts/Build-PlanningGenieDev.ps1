[CmdletBinding()]
param(
    [string]$RepositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
if (-not (Get-Command dotnet -ErrorAction SilentlyContinue)) {
    throw ".NET SDK introuvable. Installez/préparez le SDK .NET 10 sur le poste de développement."
}
$project = Join-Path $RepositoryRoot "deployment\gateway\PlanningGenie.Gateway\PlanningGenie.Gateway.csproj"
$output = Join-Path $RepositoryRoot "deployment\artifacts\dev-gateway\win-x64"
if (-not (Test-Path -LiteralPath $project -PathType Leaf)) { throw "Projet Gateway introuvable : $project" }
New-Item -ItemType Directory -Path $output -Force | Out-Null
Write-Host "Restauration .NET (sources NuGet locales/cache uniquement si hors ligne)..."
& dotnet restore $project --ignore-failed-sources
if ($LASTEXITCODE -ne 0) { throw "Échec de dotnet restore ($LASTEXITCODE). En mode hors ligne, les packages requis doivent déjà être présents dans le cache NuGet." }
Write-Host "Publication autonome du Gateway..."
& dotnet publish $project -c Release -r win-x64 --self-contained true --no-restore -p:PublishSingleFile=true -p:IncludeNativeLibrariesForSelfExtract=true -o $output
if ($LASTEXITCODE -ne 0) { throw "Échec de publication du Gateway ($LASTEXITCODE)." }
$exe = Join-Path $output "PlanningGenie.Gateway.exe"
if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { throw "Exécutable Gateway absent après publication : $exe" }
Write-Host "OK : Gateway de développement autonome prêt : $exe"
