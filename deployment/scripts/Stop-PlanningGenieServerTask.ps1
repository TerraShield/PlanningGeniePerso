[CmdletBinding()]
param(
    [string]$TaskName = "PlanningGenie - Serveur Web",
    [int]$TimeoutSeconds = 30
)
$ErrorActionPreference = "Stop"
Import-Module ScheduledTasks -ErrorAction Stop
$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if (-not $task) {
    Write-Output "Aucune tâche PlanningGénie enregistrée sous le nom '$TaskName'."
    exit 0
}
if ($task.State -eq "Running") {
    Stop-ScheduledTask -TaskName $TaskName
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    do {
        Start-Sleep -Seconds 1
        $task = Get-ScheduledTask -TaskName $TaskName
    } while ($task.State -eq "Running" -and (Get-Date) -lt $deadline)
    if ($task.State -eq "Running") { throw "La tâche n'est pas arrêtée après $TimeoutSeconds secondes." }
}
Write-Output "Tâche arrêtée : $TaskName"
