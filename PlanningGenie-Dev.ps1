[CmdletBinding()]
param(
    [ValidateSet("Prepare","Test","Start","Stop")]
    [string]$Action = "Test"
)
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$scripts = Join-Path $root "deployment\\scripts"
switch ($Action) {
    "Prepare" { & (Join-Path $scripts "Prepare-PlanningGenieDev.ps1") -RepositoryRoot $root; break }
    "Test" { & (Join-Path $scripts "Test-PlanningGenieDevBundle.ps1") -RepositoryRoot $root; break }
    "Start" { & (Join-Path $scripts "Start-PlanningGenieDev.ps1") -RepositoryRoot $root; break }
    "Stop" { & (Join-Path $scripts "Stop-PlanningGenieDev.ps1"); break }
}
if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) { throw "PlanningGenie action failed with exit code $LASTEXITCODE." }
