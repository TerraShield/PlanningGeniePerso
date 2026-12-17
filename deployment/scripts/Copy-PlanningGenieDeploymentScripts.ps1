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
    if ($resolved.StartsWith("\\\\")) {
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
$requiredScripts = @(
    "Start-PlanningGenieServer.ps1",
    "Register-PlanningGenieServerTask.ps1",
    "Stop-PlanningGenieServerTask.ps1",
    "Set-PlanningGenieMachineSecrets.ps1",
    "Set-PlanningGenieSecrets.ps1",
    "Test-PlanningGenieMachineSecretsAccess.ps1",
    "Test-PlanningGenieProductionReadiness.ps1"
)

$plan = @()
foreach ($name in $requiredScripts) {
    $sourceFile = Join-Path $source $name
    if (-not (Test-Path -LiteralPath $sourceFile -PathType Leaf)) {
        throw "Script source obligatoire absent : $sourceFile. Aucun fichier n'a été copié."
    }

    $sourceHash = (Get-FileHash -LiteralPath $sourceFile -Algorithm SHA256 -ErrorAction Stop).Hash
    $destinationFile = Join-Path $destination $name
    $state = "COPY"

    if (Test-Path -LiteralPath $destinationFile -PathType Leaf) {
        $destinationHash = (Get-FileHash -LiteralPath $destinationFile -Algorithm SHA256 -ErrorAction Stop).Hash
        if ($destinationHash -ne $sourceHash) {
            throw "Un script différent existe déjà et sera préservé : $destinationFile. Sauvegardez-le et mettez-le à jour explicitement."
        }
        $state = "IDENTICAL"
    }
    elseif (Test-Path -LiteralPath $destinationFile) {
        throw "Un élément non fichier occupe le chemin réservé : $destinationFile"
    }

    $plan += [pscustomobject]@{
        name = $name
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
        scripts = $plan
        note = "Aucun fichier copié. Relancer avec -Apply pour installer les scripts manquants. Les fichiers existants différents ne seront jamais écrasés."
    }
    return
}

if (-not (Test-Path -LiteralPath $destination -PathType Container)) {
    New-Item -ItemType Directory -Path $destination -Force -ErrorAction Stop | Out-Null
}

foreach ($item in $plan | Where-Object { $_.action -eq "COPY" }) {
    $temporaryFile = Join-Path $destination (".{0}.{1}.tmp" -f $item.name, [guid]::NewGuid().ToString("N"))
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
    scripts = @($verified)
    note = "Scripts d'exploitation copiés et vérifiés. Aucun secret, certificat, tâche planifiée, service ou serveur n'a été créé ou démarré."
}
