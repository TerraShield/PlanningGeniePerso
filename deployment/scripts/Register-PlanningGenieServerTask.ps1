[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$InstallRoot,
    [Parameter(Mandatory = $true)][string]$PublicOrigin,
    [Parameter(Mandatory = $true)][string]$CertificateFile,
    [Parameter(Mandatory = $true)][string]$PrivateKeyFile,
    [int]$Port = 8443,
    [string]$RunAsUser = "$env:USERDOMAIN\$env:USERNAME",
    [string]$TaskName = "PlanningGenie - Serveur Web"
)
$ErrorActionPreference = "Stop"
Import-Module ScheduledTasks -ErrorAction Stop
$root = (Resolve-Path -LiteralPath $InstallRoot).Path
$startScript = Join-Path $PSScriptRoot "Start-PlanningGenie.ps1"
if (-not (Test-Path -LiteralPath $startScript -PathType Leaf)) { throw "Script de démarrage introuvable : $startScript" }
$credential = Get-Credential -UserName $RunAsUser -Message "Compte de service qui exécutera le serveur PlanningGénie"
$password = [System.Net.NetworkCredential]::new("", $credential.Password).Password
$escapedScript = [System.IO.Path]::GetFullPath($startScript)
$taskArguments = '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + $escapedScript + '" -InstallRoot "' + $root + '" -PublicOrigin "' + $PublicOrigin + '" -CertificateFile "' + [System.IO.Path]::GetFullPath($CertificateFile) + '" -PrivateKeyFile "' + [System.IO.Path]::GetFullPath($PrivateKeyFile) + '" -Port ' + $Port
try {
    $action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $taskArguments -WorkingDirectory $root
    $trigger = New-ScheduledTaskTrigger -AtStartup
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartInterval (New-TimeSpan -Minutes 1) -RestartCount 3 -MultipleInstances IgnoreNew
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -User $credential.UserName -Password $password -RunLevel Limited -Force | Out-Null
    Write-Output "Tâche enregistrée : $TaskName"
    Write-Output "Compte : $($credential.UserName)"
    Write-Output "Déclenchement : au démarrage de Windows."
    Write-Warning "Vérifier le droit Ouvrir une session en tant que tâche, les ACL NTFS et l'accès en lecture à la clé privée."
    Write-Warning "Tester le redémarrage automatique et l'arrêt du processus sur le Windows Server cible."
}
finally {
    $password = $null
    $credential = $null
}
