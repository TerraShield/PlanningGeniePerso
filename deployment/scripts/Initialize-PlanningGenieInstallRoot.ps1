[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateNotNullOrEmpty()]
    [string]$InstallRoot,

    [switch]$Apply
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

function Resolve-AbsoluteLocalPath {
    param([string]$Path)

    if ([string]::IsNullOrWhiteSpace($Path)) {
        throw "Le chemin d'installation est vide."
    }

    if (-not [System.IO.Path]::IsPathRooted($Path)) {
        throw "Fournissez un chemin d'installation absolu, par exemple D:\\PlanningGenie."
    }

    $fullPath = [System.IO.Path]::GetFullPath($Path)
    if ($fullPath.StartsWith("\\\\")) {
        throw "Le répertoire d'installation doit être sur un disque local, pas sur un partage UNC/SMB."
    }

    $rootPath = [System.IO.Path]::GetPathRoot($fullPath)
    if ([string]::IsNullOrWhiteSpace($rootPath) -or $rootPath -notmatch "^[A-Za-z]:\\$") {
        throw "Le répertoire doit utiliser un chemin absolu sur un volume Windows local."
    }

    return $fullPath.TrimEnd("\")
}

$root = Resolve-AbsoluteLocalPath -Path $InstallRoot
if ($root -match "^[A-Za-z]:$") {
    throw "La racine d'un volume ne peut pas être utilisée comme répertoire PlanningGénie."
}

$driveLetter = $root.Substring(0, 1)
$disk = Get-CimInstance -ClassName Win32_LogicalDisk -Filter "DeviceID='$($driveLetter):'"
if (-not $disk -or [int]$disk.DriveType -ne 3 -or $disk.FileSystem -ne "NTFS") {
    $fileSystem = if ($disk) { [string]$disk.FileSystem } else { "inconnu" }
    $driveType = if ($disk) { [string]$disk.DriveType } else { "inconnu" }
    throw "Le répertoire doit être sur un disque fixe local NTFS. Détecté : système=$fileSystem, type=$driveType."
}

$directories = @(
    @{ RelativePath = ""; Purpose = "Racine de l'installation" },
    @{ RelativePath = "app"; Purpose = "Code applicatif FastAPI" },
    @{ RelativePath = "runtime\python"; Purpose = "Runtime Python portable" },
    @{ RelativePath = "gateway"; Purpose = "Passerelle .NET autonome" },
    @{ RelativePath = "gateway\config"; Purpose = "Configuration et certificat de la passerelle" },
    @{ RelativePath = "config"; Purpose = "Configuration protégée de l'application" },
    @{ RelativePath = "scripts"; Purpose = "Scripts d'exploitation et de gestion du serveur" },
    @{ RelativePath = "data"; Purpose = "Base SQLite et données persistantes" },
    @{ RelativePath = "logs"; Purpose = "Journaux applicatifs et passerelle" },
    @{ RelativePath = "backups"; Purpose = "Sauvegardes SQLite" },
    @{ RelativePath = "staging"; Purpose = "Préparation des mises à jour" }
)

$plan = New-Object System.Collections.Generic.List[object]
foreach ($entry in $directories) {
    $target = $root
    if (-not [string]::IsNullOrWhiteSpace($entry.RelativePath)) {
        $target = Join-Path $root $entry.RelativePath
    }

    if (Test-Path -LiteralPath $target) {
        if (-not (Test-Path -LiteralPath $target -PathType Container)) {
            throw "Un fichier existe à l'emplacement réservé au répertoire : $target. Aucun changement effectué."
        }
        $state = "EXISTS"
    }
    else {
        $state = "CREATE"
    }

    $plan.Add([pscustomobject]@{
        path = $target
        purpose = $entry.Purpose
        action = $state
    }) | Out-Null
}

if (-not $Apply) {
    [pscustomobject]@{
        installRoot = $root
        mode = "preview"
        applied = $false
        directories = @($plan.ToArray())
        note = "Aucun répertoire n'a été créé. Relancer avec -Apply pour appliquer ce plan."
    }
    return
}

foreach ($entry in $plan) {
    if ($entry.action -eq "CREATE") {
        New-Item -ItemType Directory -Path $entry.path -ErrorAction Stop | Out-Null
    }
}

[pscustomobject]@{
    installRoot = $root
    mode = "applied"
    applied = $true
    directories = @($plan.ToArray())
    note = "Arborescence créée. Aucun fichier, certificat, secret, service ou base SQLite n'a été créé, copié ou modifié."
}
