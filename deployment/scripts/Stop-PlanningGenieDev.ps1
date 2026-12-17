[CmdletBinding()]
param([string]$StateRoot = (Join-Path $env:LOCALAPPDATA "PlanningGenie\dev"))
$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
$pidFile = Join-Path $StateRoot "processes.json"
if (-not (Test-Path -LiteralPath $pidFile -PathType Leaf)) {
    Write-Host "Aucun PlanningGénie de développement n'est enregistré comme démarré."
    return
}
$state = Get-Content -LiteralPath $pidFile -Raw | ConvertFrom-Json
foreach ($item in @(@{name="Gateway";id=[int]$state.gatewayPid},@{name="FastAPI";id=[int]$state.fastapiPid})) {
    $process = Get-Process -Id $item.id -ErrorAction SilentlyContinue
    if ($process) {
        Stop-Process -Id $item.id -Force -ErrorAction Stop
        Write-Host "$($item.name) arrêté (PID $($item.id))."
    } else {
        Write-Host "$($item.name) déjà arrêté."
    }
}
Remove-Item -LiteralPath $pidFile -Force
Write-Host "PlanningGénie de développement arrêté."
