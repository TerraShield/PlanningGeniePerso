param(
    [string]$ProjectPath = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path,
    [string]$PythonExecutable = (Join-Path (Resolve-Path (Join-Path $PSScriptRoot "..")).Path ".venv\Scripts\python.exe"),
    [string]$RunAsUser = "$env:USERDOMAIN\$env:USERNAME"
)

$ErrorActionPreference = "Stop"
$ProjectPath = (Resolve-Path -LiteralPath $ProjectPath).Path
$PythonExecutable = (Resolve-Path -LiteralPath $PythonExecutable).Path
$credential = Get-Credential -UserName $RunAsUser -Message "Compte de service qui exécutera les notifications PlanningGénie"
$plainPassword = [System.Net.NetworkCredential]::new("", $credential.Password).Password

try {
    $taskName = "PlanningGenie - Vérification des notifications"
    $taskRun = '"{0}" -m jobs.send_scheduled_notification scheduler' -f $PythonExecutable
    $output = & schtasks.exe /Create /TN $taskName /TR $taskRun /SC MINUTE /MO 1 `
        /RU $credential.UserName /RP $plainPassword /RL LIMITED /F 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw "Échec de création de la tâche planifiée : $output"
    }
    Write-Output "Tâche enregistrée : vérification chaque minute ; les horaires d'envoi sont lus depuis la configuration Admin."
    Write-Output "Vérifier que le fuseau du serveur Windows est Europe/Paris."
    Write-Output "Configurer APP_DB_PATH, SMTP_HOST, SMTP_PORT, SMTP_SECURITY, SMTP_FROM et les identifiants SMTP éventuels dans l'environnement du compte de service."
}
finally {
    $plainPassword = $null
    $credential = $null
}
