[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$InstallRoot,
    [Parameter(Mandatory = $true)][string]$PublicOrigin,
    [ValidateRange(1, 65535)][int]$PublicPort = 8443,
    [string]$RunAsUser = "$env:USERDOMAIN\$env:USERNAME",
    [string]$TaskName = "PlanningGenie - Serveur Web"
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
Import-Module ScheduledTasks -ErrorAction Stop

$root = (Resolve-Path -LiteralPath $InstallRoot -ErrorAction Stop).Path
if ($root.StartsWith("\\")) {
    throw "La racine PlanningGénie doit être sur un disque local."
}
$secretsPath = Join-Path $root "config\secrets.dpapi.json"
$startScript = Join-Path $PSScriptRoot "Start-PlanningGenieServer.ps1"
if (-not (Test-Path -LiteralPath $startScript -PathType Leaf)) {
    throw "Script d'orchestration source introuvable : $startScript"
}

# The scheduled task must not depend on the preparation workstation's Git clone.
# Install an immutable copy inside the portable root; never overwrite a different
# installed version or any user-managed file.
$scriptsDirectory = Join-Path $root "scripts"
New-Item -ItemType Directory -Path $scriptsDirectory -Force | Out-Null
$installedStartScript = Join-Path $scriptsDirectory "Start-PlanningGenieServer.ps1"
$sourceHash = (Get-FileHash -LiteralPath $startScript -Algorithm SHA256).Hash
if (Test-Path -LiteralPath $installedStartScript -PathType Leaf) {
    $installedHash = (Get-FileHash -LiteralPath $installedStartScript -Algorithm SHA256).Hash
    if ($installedHash -ne $sourceHash) {
        throw "Un script différent existe déjà dans l'installation et sera préservé : $installedStartScript. Mettez-le à jour explicitement après sauvegarde."
    }
}
else {
    $temporaryStartScript = Join-Path $scriptsDirectory ([IO.Path]::GetRandomFileName())
    try {
        Copy-Item -LiteralPath $startScript -Destination $temporaryStartScript -ErrorAction Stop
        Move-Item -LiteralPath $temporaryStartScript -Destination $installedStartScript -ErrorAction Stop
    }
    finally {
        if (Test-Path -LiteralPath $temporaryStartScript) {
            Remove-Item -LiteralPath $temporaryStartScript -Force
        }
    }
}

if (-not (Test-Path -LiteralPath $secretsPath -PathType Leaf)) {
    throw "Secrets DPAPI absents : $secretsPath. Exécutez Set-PlanningGenieSecrets.ps1 sous le compte qui exécutera la tâche."
}

$secretDocument = Get-Content -LiteralPath $secretsPath -Raw | ConvertFrom-Json
$currentIdentity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
if ([string]$secretDocument.createdFor -ne $RunAsUser) {
    throw "Les secrets DPAPI sont créés pour '$($secretDocument.createdFor)' et la tâche est demandée pour '$RunAsUser'. Exécutez ce script et le provisionnement sous le même compte."
}
if ($currentIdentity -ne $RunAsUser) {
    throw "Pour éviter une incohérence DPAPI, enregistrez la tâche depuis la session du compte d'exploitation ($RunAsUser). Compte courant : $currentIdentity."
}

$credential = Get-Credential -UserName $RunAsUser -Message "Compte Windows qui exécutera PlanningGénie au démarrage du serveur"
$password = [System.Net.NetworkCredential]::new("", $credential.Password).Password
$taskArguments = '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' +
    [System.IO.Path]::GetFullPath($installedStartScript) +
    '" -InstallRoot "' + $root +
    '" -PublicOrigin "' + $PublicOrigin +
    '" -PublicPort ' + $PublicPort

try {
    $action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $taskArguments -WorkingDirectory $root
    $trigger = New-ScheduledTaskTrigger -AtStartup
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartInterval (New-TimeSpan -Minutes 1) -RestartCount 3 -MultipleInstances IgnoreNew
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -User $credential.UserName -Password $password -RunLevel Limited -Force | Out-Null
    Write-Output "Tâche enregistrée : $TaskName"
    Write-Output "Compte : $RunAsUser"
    Write-Output "Déclenchement : au démarrage de Windows."
    Write-Warning "L'enregistrement peut être refusé par la stratégie du serveur ou faute du droit Ouvrir une session en tant que tâche."
    Write-Warning "Vérifiez les ACL NTFS de app, runtime, gateway, config, data et logs pour le compte d'exploitation."
    Write-Warning "Le certificat doit être approuvé par les postes et le SPN/Kerberos doit être préparé par l'administrateur AD."
}
finally {
    $password = $null
    $credential = $null
    $secretDocument = $null
}
