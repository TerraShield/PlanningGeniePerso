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

# Validate all identity and secret prerequisites before changing the install root.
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

$existingTask = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($null -ne $existingTask) {
    throw "La tâche '$TaskName' existe déjà. Aucune modification ne sera effectuée ; inspectez-la et gérez son remplacement explicitement."
}

# The scheduled task must not depend on the preparation workstation's Git clone.
# Install an immutable copy inside the portable root; never overwrite a different
# installed version or any user-managed file. The copy is deferred until after
# credential entry and all read-only preflight checks.
$scriptsDirectory = Join-Path $root "scripts"
$installedStartScript = Join-Path $scriptsDirectory "Start-PlanningGenieServer.ps1"
$sourceHash = (Get-FileHash -LiteralPath $startScript -Algorithm SHA256).Hash
$installScriptCopy = -not (Test-Path -LiteralPath $installedStartScript -PathType Leaf)
if (-not $installScriptCopy) {
    $installedHash = (Get-FileHash -LiteralPath $installedStartScript -Algorithm SHA256).Hash
    if ($installedHash -ne $sourceHash) {
        throw "Un script différent existe déjà dans l'installation et sera préservé : $installedStartScript. Mettez-le à jour explicitement après sauvegarde."
    }
}
$credential = Get-Credential -UserName $RunAsUser -Message "Compte Windows qui exécutera PlanningGénie au démarrage du serveur"
if ($null -eq $credential -or $null -eq $credential.Password) {
    throw "Saisie des identifiants annulée ; aucune tâche n'a été créée."
}
if ($credential.UserName -ne $RunAsUser) {
    throw "Le compte saisi '$($credential.UserName)' ne correspond pas au compte DPAPI '$RunAsUser'."
}
$password = [System.Net.NetworkCredential]::new("", $credential.Password).Password
$taskArguments = '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' +
    [System.IO.Path]::GetFullPath($installedStartScript) +
    '" -InstallRoot "' + $root +
    '" -PublicOrigin "' + $PublicOrigin +
    '" -PublicPort ' + $PublicPort

$createdScriptCopy = $false
try {
    if ($installScriptCopy) {
        New-Item -ItemType Directory -Path $scriptsDirectory -Force | Out-Null
        $temporaryStartScript = Join-Path $scriptsDirectory ([IO.Path]::GetRandomFileName())
        try {
            Copy-Item -LiteralPath $startScript -Destination $temporaryStartScript -ErrorAction Stop
            Move-Item -LiteralPath $temporaryStartScript -Destination $installedStartScript -ErrorAction Stop
            $createdScriptCopy = $true
        }
        finally {
            if (Test-Path -LiteralPath $temporaryStartScript) {
                Remove-Item -LiteralPath $temporaryStartScript -Force
            }
        }
    }

    $action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $taskArguments -WorkingDirectory $root
    $trigger = New-ScheduledTaskTrigger -AtStartup
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartInterval (New-TimeSpan -Minutes 1) -RestartCount 3 -MultipleInstances IgnoreNew
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -User $credential.UserName -Password $password -RunLevel Limited -ErrorAction Stop | Out-Null

    # Do not report success until Task Scheduler confirms that the task exists.
    $registeredTask = Get-ScheduledTask -TaskName $TaskName -ErrorAction Stop
    if ($null -eq $registeredTask) {
        throw "Le Planificateur n'a pas confirmé l'existence de la tâche '$TaskName' après la demande d'enregistrement."
    }

    Write-Output "Tâche enregistrée et vérifiée : $TaskName"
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
