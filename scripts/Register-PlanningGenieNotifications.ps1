param(
    [string]$ProjectPath = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path,
    [string]$PythonExecutable = (Join-Path (Resolve-Path (Join-Path $PSScriptRoot "..")).Path ".venv\Scripts\python.exe"),
    [string]$RunAsUser = "$env:USERDOMAIN\$env:USERNAME"
)

$ErrorActionPreference = "Stop"
Import-Module ScheduledTasks -ErrorAction Stop

$ProjectPath = (Resolve-Path -LiteralPath $ProjectPath).Path
$PythonExecutable = (Resolve-Path -LiteralPath $PythonExecutable).Path
$credential = Get-Credential -UserName $RunAsUser -Message "Compte de service qui exécutera les notifications PlanningGénie"
$plainPassword = [System.Net.NetworkCredential]::new("", $credential.Password).Password

try {
    $taskName = "PlanningGenie - Vérification des notifications"
    $action = New-ScheduledTaskAction -Execute $PythonExecutable `
        -Argument "-m jobs.send_scheduled_notification scheduler" `
        -WorkingDirectory $ProjectPath
    $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
        -RepetitionInterval (New-TimeSpan -Minutes 1) `
        -RepetitionDuration (New-TimeSpan -Days 3650)
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable `
        -ExecutionTimeLimit (New-TimeSpan -Minutes 10)

    Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger `
        -Settings $settings -User $credential.UserName -Password $plainPassword `
        -RunLevel Limited -Force | Out-Null

    Write-Output "Tâche enregistrée : vérification chaque minute ; les horaires d'envoi sont lus depuis la configuration Admin."
    Write-Output "Le répertoire de travail de la tâche est : $ProjectPath"
    Write-Output "Vérifier que le fuseau du serveur Windows est Europe/Paris."
    Write-Output "Configurer APP_DB_PATH, SMTP_HOST, SMTP_PORT, SMTP_SECURITY, SMTP_FROM et les identifiants SMTP éventuels dans l'environnement du compte de service."
}
finally {
    $plainPassword = $null
    $credential = $null
}
