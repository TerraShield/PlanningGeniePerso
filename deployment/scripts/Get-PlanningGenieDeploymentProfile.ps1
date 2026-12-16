[CmdletBinding()]
param(
    [ValidateSet("2016", "2019", "2022", "2025")]
    [string]$TargetVersion,
    [string]$CatalogPath = (Join-Path $PSScriptRoot "..\profiles\windows-server-profiles.json"),
    [string]$OutputPath
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$catalogFile = (Resolve-Path -LiteralPath $CatalogPath).Path
$catalog = Get-Content -LiteralPath $catalogFile -Raw | ConvertFrom-Json
if (-not $catalog.serverVersions -or -not $catalog.runtime) {
    throw "Le catalogue de profils est incomplet : $catalogFile"
}

$os = Get-CimInstance -ClassName Win32_OperatingSystem
if (-not $os) {
    throw "Impossible de détecter le système Windows avec Win32_OperatingSystem."
}

if ($os.OSArchitecture -notmatch "64") {
    throw "PlanningGenie portable nécessite Windows x64. Architecture détectée : $($os.OSArchitecture)"
}

if ([string]::IsNullOrWhiteSpace($TargetVersion)) {
    if ([int]$os.ProductType -eq 1) {
        throw "Ce système est un Windows client, pas Windows Server. Utilisez -TargetVersion uniquement pour tester un profil depuis une machine de préparation."
    }
    if ([int]$os.ProductType -notin @(2, 3)) {
        throw "Type de système Windows non reconnu comme serveur (ProductType=$($os.ProductType))."
    }

    $buildNumber = [int]$os.BuildNumber
    $serverProfile = $catalog.serverVersions | Where-Object { [int]$_.buildNumber -eq $buildNumber } | Select-Object -First 1
    if (-not $serverProfile) {
        throw "Version Windows Server non prise en charge ou non référencée (build $buildNumber, '$($os.Caption)'). Aucun profil ne sera sélectionné automatiquement."
    }
    $selectionMode = "detected"
}
else {
    $serverProfile = $catalog.serverVersions | Where-Object { $_.version -eq $TargetVersion } | Select-Object -First 1
    if (-not $serverProfile) {
        throw "Aucun profil déclaré pour Windows Server $TargetVersion."
    }
    $buildNumber = [int]$serverProfile.buildNumber
    $selectionMode = "simulation"
}

$profile = [pscustomobject]@{
    schemaVersion = [int]$catalog.schemaVersion
    profileId = [string]$serverProfile.profileId
    displayName = [string]$serverProfile.displayName
    windowsServerVersion = [string]$serverProfile.version
    detectedCaption = [string]$os.Caption
    detectedBuildNumber = $buildNumber
    detectedArchitecture = [string]$os.OSArchitecture
    selectionMode = $selectionMode
    pythonVersionLine = [string]$catalog.runtime.pythonVersionLine
    dotnetTargetFramework = [string]$catalog.runtime.dotnetTargetFramework
    dotnetRuntimeIdentifier = [string]$catalog.runtime.dotnetRuntimeIdentifier
    dotnetSelfContained = [bool]$catalog.runtime.dotnetSelfContained
    qualificationStatus = [string]$catalog.qualification.status
}

if ($OutputPath) {
    $resolvedOutput = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputPath)
    $outputDirectory = Split-Path -Parent $resolvedOutput
    if ($outputDirectory -and -not (Test-Path -LiteralPath $outputDirectory)) {
        New-Item -ItemType Directory -Path $outputDirectory -Force | Out-Null
    }
    $profile | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $resolvedOutput -Encoding UTF8
}

Write-Output $profile
