[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$InstallRoot,
    [string]$SourceScriptsPath = $PSScriptRoot,
    [switch]$Apply
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

function Resolve-LocalDirectory {
    param([string]$Path, [string]$Label)

    if ([string]::IsNullOrWhiteSpace($Path)) {
        throw "$Label : chemin vide."
    }
    if (-not [System.IO.Path]::IsPathRooted($Path)) {
        throw "$Label doit être un chemin absolu."
    }

    $resolved = [System.IO.Path]::GetFullPath($Path)
    if ($resolved.StartsWith("\\")) {
        throw "$Label doit être situé sur un disque local, pas sur un partage UNC/SMB."
    }
    if (-not (Test-Path -LiteralPath $resolved -PathType Container)) {
        throw "$Label introuvable : $resolved"
    }
    return (Resolve-Path -LiteralPath $resolved -ErrorAction Stop).Path.TrimEnd("\")
}

$root = Resolve-LocalDirectory -Path $InstallRoot -Label "InstallRoot"
$source = Resolve-LocalDirectory -Path $SourceScriptsPath -Label "SourceScriptsPath"
$destination = Join-Path $root "scripts"

# Runtime and operator scripts only. Build-time helpers and the legacy direct
# Uvicorn launcher are deliberately excluded from the installed runtime.
$requiredFiles = @(
    @{ Name = "Start-PlanningGenieServer.ps1"; Source = (Join-Path $source "Start-PlanningGenieServer.ps1"); RelativeDestination = "scripts\Start-PlanningGenieServer.ps1" },
    @{ Name = "Register-PlanningGenieServerTask.ps1"; Source = (Join-Path $source "Register-PlanningGenieServerTask.ps1"); RelativeDestination = "scripts\Register-PlanningGenieServerTask.ps1" },
    @{ Name = "Stop-PlanningGenieServerTask.ps1"; Source = (Join-Path $source "Stop-PlanningGenieServerTask.ps1"); RelativeDestination = "scripts\Stop-PlanningGenieServerTask.ps1" },
    @{ Name = "Set-PlanningGenieMachineSecrets.ps1"; Source = (Join-Path $source "Set-PlanningGenieMachineSecrets.ps1"); RelativeDestination = "scripts\Set-PlanningGenieMachineSecrets.ps1" },
    @{ Name = "Set-PlanningGenieSecrets.ps1"; Source = (Join-Path $source "Set-PlanningGenieSecrets.ps1"); RelativeDestination = "scripts\Set-PlanningGenieSecrets.ps1" },
    @{ Name = "Test-PlanningGenieMachineSecretsAccess.ps1"; Source = (Join-Path $source "Test-PlanningGenieMachineSecretsAccess.ps1"); RelativeDestination = "scripts\Test-PlanningGenieMachineSecretsAccess.ps1" },
    @{ Name = "Test-PlanningGenieProductionReadiness.ps1"; Source = (Join-Path $source "Test-PlanningGenieProductionReadiness.ps1"); RelativeDestination = "scripts\Test-PlanningGenieProductionReadiness.ps1" },
    @{ Name = "Get-PlanningGenieDeploymentProfile.ps1"; Source = (Join-Path $source "Get-PlanningGenieDeploymentProfile.ps1"); RelativeDestination = "scripts\Get-PlanningGenieDeploymentProfile.ps1" },
    @{ Name = "windows-server-profiles.json"; Source = (Join-Path $source "..\profiles\windows-server-profiles.json"); RelativeDestination = "profiles\windows-server-profiles.json" }
)

$plan = @()
foreach ($entry in $requiredFiles) {
    $sourceFile = [System.IO.Path]::GetFullPath($entry.Source)
    if (-not (Test-Path -LiteralPath $sourceFile -PathType Leaf)) {
        throw "Fichier source obligatoire absent : $sourceFile. Aucun fichier n'a été copié."
    }

    $sourceHash = (Get-FileHash -LiteralPath $sourceFile -Algorithm SHA256 -ErrorAction Stop).Hash
    $destinationFile = Join-Path $root $entry.RelativeDestination
    $state = "COPY"

    if (Test-Path -LiteralPath $destinationFile -PathType Leaf) {
        $destinationHash = (Get-FileHash -LiteralPath $destinationFile -Algorithm SHA256 -ErrorAction Stop).Hash
        if ($destinationHash -ne $sourceHash) {
            throw "Un fichier différent existe déjà et sera préservé : $destinationFile. Sauvegardez-le et mettez-le à jour explicitement."
        }
        $state = "IDENTICAL"
    }
    elseif (Test-Path -LiteralPath $destinationFile) {
        throw "Un élément non fichier occupe le chemin réservé : $destinationFile"
    }

    $plan += [pscustomobject]@{
        name = $entry.Name
        source = $sourceFile
        destination = $destinationFile
        sha256 = $sourceHash
        action = $state
    }
}

if (-not $Apply) {
    [pscustomobject]@{
        mode = "preview"
        applied = $false
        installRoot = $root
        sourceScriptsPath = $source
        files = $plan
        note = "Aucun fichier copié. Relancer avec -Apply pour installer les scripts et le catalogue de profils manquants. Les fichiers existants différents ne seront jamais écrasés."
    }
    return
}

if (-not (Test-Path -LiteralPath $destination -PathType Container)) {
    New-Item -ItemType Directory -Path $destination -Force -ErrorAction Stop | Out-Null
}

foreach ($item in $plan | Where-Object { $_.action -eq "COPY" }) {
    $itemDirectory = Split-Path -Parent $item.destination
    if (-not (Test-Path -LiteralPath $itemDirectory -PathType Container)) {
        New-Item -ItemType Directory -Path $itemDirectory -Force -ErrorAction Stop | Out-Null
    }
    $temporaryFile = Join-Path $itemDirectory (".{0}.{1}.tmp" -f $item.name, [guid]::NewGuid().ToString("N"))
    try {
        Copy-Item -LiteralPath $item.source -Destination $temporaryFile -ErrorAction Stop
        $copiedHash = (Get-FileHash -LiteralPath $temporaryFile -Algorithm SHA256 -ErrorAction Stop).Hash
        if ($copiedHash -ne $item.sha256) {
            throw "Vérification SHA-256 échouée après copie : $($item.name)"
        }
        Move-Item -LiteralPath $temporaryFile -Destination $item.destination -ErrorAction Stop
    }
    finally {
        if (Test-Path -LiteralPath $temporaryFile -PathType Leaf) {
            Remove-Item -LiteralPath $temporaryFile -Force -ErrorAction SilentlyContinue
        }
    }
}

$verified = foreach ($item in $plan) {
    $actualHash = (Get-FileHash -LiteralPath $item.destination -Algorithm SHA256 -ErrorAction Stop).Hash
    if ($actualHash -ne $item.sha256) {
        throw "Vérification finale SHA-256 échouée : $($item.destination)"
    }
    [pscustomobject]@{
        name = $item.name
        action = $item.action
        verified = $true
        sha256 = $actualHash
    }
}

[pscustomobject]@{
    mode = "applied"
    applied = $true
    installRoot = $root
    scriptsDirectory = $destination
    profilesDirectory = (Join-Path $root "profiles")
    files = @($verified)
    note = "Scripts d'exploitation et catalogue de profils copiés et vérifiés. Aucun secret, certificat, tâche planifiée, service ou serveur n'a été créé ou démarré."
}
