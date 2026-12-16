[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$InstallRoot,
    [Parameter(Mandatory = $true)][string]$PythonRuntimeSourcePath,
    [Parameter(Mandatory = $true)][string]$GatewaySourcePath,
    [string]$ExpectedProfileId,
    [switch]$Apply
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

function Resolve-Directory {
    param([string]$Path, [string]$Label)
    if ([string]::IsNullOrWhiteSpace($Path)) { throw "$Label : chemin vide." }
    $resolved = (Resolve-Path -LiteralPath $Path -ErrorAction Stop).Path
    if (-not (Test-Path -LiteralPath $resolved -PathType Container)) { throw "$Label doit être un répertoire." }
    return $resolved
}

$root = [System.IO.Path]::GetFullPath($InstallRoot)
if (-not [System.IO.Path]::IsPathRooted($InstallRoot) -or $root.StartsWith("\\")) {
    throw "InstallRoot doit être un chemin absolu local."
}
$root = $root.TrimEnd("\")
if (-not (Test-Path -LiteralPath $root -PathType Container)) {
    throw "La racine cible n'existe pas. Exécutez d'abord Initialize-PlanningGenieInstallRoot.ps1."
}

$pythonSource = Resolve-Directory $PythonRuntimeSourcePath "Runtime Python source"
$gatewaySource = Resolve-Directory $GatewaySourcePath "Passerelle source"
$pythonExe = Join-Path $pythonSource "python.exe"
$pythonManifest = Join-Path $pythonSource "runtime-manifest.txt"
$pythonProfile = Join-Path $pythonSource "deployment-profile.json"
$gatewayExe = Join-Path $gatewaySource "PlanningGenie.Gateway.exe"
$gatewaySettings = Join-Path $gatewaySource "appsettings.json"

foreach ($required in @($pythonExe, $pythonManifest, $pythonProfile, $gatewayExe, $gatewaySettings)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Artefact obligatoire absent : $required"
    }
}

$profile = Get-Content -LiteralPath $pythonProfile -Raw | ConvertFrom-Json
if ($null -eq $profile.profileId -or [string]::IsNullOrWhiteSpace([string]$profile.profileId)) {
    throw "deployment-profile.json ne contient pas profileId."
}
if ($ExpectedProfileId -and [string]$profile.profileId -ne $ExpectedProfileId) {
    throw "Profil runtime '$($profile.profileId)' différent du profil attendu '$ExpectedProfileId'."
}
if ([string]$profile.architecture -ne "x64" -or [string]$profile.dotnetRuntimeIdentifier -ne "win-x64" -or
    -not [bool]$profile.dotnetSelfContained) {
    throw "Le runtime ou le profil ne cible pas un déploiement x64 autonome."
}

$gatewayJson = Get-Content -LiteralPath $gatewaySettings -Raw | ConvertFrom-Json
$backendAddress = [string]$gatewayJson.ReverseProxy.Clusters.fastapi.Destinations.local.Address
if ($backendAddress -ne "http://127.0.0.1:8000/") {
    throw "Destination YARP inattendue : '$backendAddress'. Seul http://127.0.0.1:8000/ est autorisé."
}

$targets = @(
    @{ name = "Python"; source = $pythonSource; destination = (Join-Path $root "runtime\python"); exclude = @() },
    @{ name = "Gateway"; source = $gatewaySource; destination = (Join-Path $root "gateway"); exclude = @("config") }
)
$plan = @()
foreach ($item in $targets) {
    if (-not (Test-Path -LiteralPath $item.destination -PathType Container)) {
        throw "Répertoire cible absent : $($item.destination). Initialisez d'abord l'arborescence."
    }
    $existing = @(Get-ChildItem -LiteralPath $item.destination -Force -ErrorAction Stop |
        Where-Object { $item.exclude -notcontains $_.Name })
    if ($existing.Count -gt 0) {
        throw "Destination non vide : $($item.destination). Aucun fichier ne sera écrasé."
    }
    foreach ($excludedName in $item.exclude) {
        $excludedPath = Join-Path $item.destination $excludedName
        if (Test-Path -LiteralPath $excludedPath) {
            if (-not (Test-Path -LiteralPath $excludedPath -PathType Container) -or
                @(Get-ChildItem -LiteralPath $excludedPath -Force).Count -gt 0) {
                throw "Le répertoire exclu doit être un dossier vide préexistant : $excludedPath"
            }
        }
    }
    $files = @(Get-ChildItem -LiteralPath $item.source -Recurse -File -Force |
        Where-Object {
            $relativePath = $_.FullName.Substring($item.source.Length).TrimStart("\\")
            $firstSegment = ($relativePath -split "[\\\\/]")[0]
            $item.exclude -notcontains $firstSegment
        })
    $plan += [pscustomobject]@{
        component = $item.name
        source = $item.source
        destination = $item.destination
        fileCount = $files.Count
        excludedDirectories = ($item.exclude -join ",")
        action = if ($Apply) { "COPY" } else { "PREVIEW" }
    }
}

if (-not $Apply) {
    [pscustomobject]@{
        mode = "preview"
        applied = $false
        profileId = [string]$profile.profileId
        components = $plan
        note = "Aucun fichier copié. Vérifiez les sources, le profil et les destinations, puis relancez avec -Apply."
    }
    return
}

foreach ($item in $targets) {
    $sourceItems = @(Get-ChildItem -LiteralPath $item.source -Force)
    foreach ($sourceItem in $sourceItems) {
        if ($item.exclude -contains $sourceItem.Name) { continue }
        Copy-Item -LiteralPath $sourceItem.FullName -Destination $item.destination -Recurse -Force:$false -ErrorAction Stop
    }
}

foreach ($item in $targets) {
    if (-not (Test-Path -LiteralPath (Join-Path $item.destination "python.exe")) -and $item.name -eq "Python") {
        throw "Vérification après copie échouée : python.exe absent."
    }
    if ($item.name -eq "Gateway" -and -not (Test-Path -LiteralPath (Join-Path $item.destination "PlanningGenie.Gateway.exe"))) {
        throw "Vérification après copie échouée : exécutable de passerelle absent."
    }
}

[pscustomobject]@{
    mode = "applied"
    applied = $true
    profileId = [string]$profile.profileId
    components = $plan
    note = "Runtime Python et passerelle copiés. Le dossier gateway\config est volontairement exclu ; certificats, secrets, base SQLite et données ne sont pas copiés."
}
