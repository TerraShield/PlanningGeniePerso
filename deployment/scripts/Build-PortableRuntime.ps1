[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$PythonBuildExecutable,
    [Parameter(Mandatory = $true)][string]$PythonEmbeddableZip,
    [Parameter(Mandatory = $true)][string]$OutputRuntimePath,
    [string]$RequirementsFile = (Join-Path $PSScriptRoot "..\..\requirements.txt"),
    [string]$DeploymentProfilePath,
    [switch]$Force
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$python = (Resolve-Path -LiteralPath $PythonBuildExecutable).Path
$archive = (Resolve-Path -LiteralPath $PythonEmbeddableZip).Path
$requirements = (Resolve-Path -LiteralPath $RequirementsFile).Path
# Resolve relative paths against PowerShell's current location, not the process
# working directory used by [System.IO.Path]::GetFullPath().
$output = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputRuntimePath)
$parent = Split-Path -Parent $output
if (-not (Test-Path -LiteralPath $parent)) {
    New-Item -ItemType Directory -Path $parent -Force | Out-Null
}

$deploymentProfile = $null
if (-not [string]::IsNullOrWhiteSpace($DeploymentProfilePath)) {
    $profileFile = (Resolve-Path -LiteralPath $DeploymentProfilePath).Path
    $deploymentProfile = Get-Content -LiteralPath $profileFile -Raw | ConvertFrom-Json

    foreach ($requiredProperty in @(
        "schemaVersion", "profileId", "windowsServerVersion",
        "detectedBuildNumber", "detectedArchitecture", "pythonVersionLine",
        "dotnetTargetFramework", "dotnetRuntimeIdentifier", "dotnetSelfContained",
        "selectionMode", "qualificationStatus"
    )) {
        if ($null -eq $deploymentProfile.PSObject.Properties[$requiredProperty]) {
            throw "Le profil de déploiement ne contient pas la propriété obligatoire '$requiredProperty'."
        }
    }

    if ([int]$deploymentProfile.schemaVersion -ne 1) {
        throw "Version de schéma de profil non prise en charge : $($deploymentProfile.schemaVersion)."
    }
    if ([string]$deploymentProfile.detectedArchitecture -notmatch "64" -or
        [string]$deploymentProfile.dotnetRuntimeIdentifier -ne "win-x64") {
        throw "Le profil ne cible pas une architecture x64 compatible."
    }
    $expectedProfileId = "windows-server-$($deploymentProfile.windowsServerVersion)-x64"
    if ([string]$deploymentProfile.profileId -ne $expectedProfileId -or
        [string]$deploymentProfile.profileId -notmatch "^windows-server-(2016|2019|2022|2025)-x64$") {
        throw "Identifiant de profil incoherent ou inconnu : $($deploymentProfile.profileId)."
    }
    if ([string]$deploymentProfile.selectionMode -notin @("detected", "simulation")) {
        throw "Mode de selection du profil invalide : $($deploymentProfile.selectionMode)."
    }
    if ([string]$deploymentProfile.dotnetTargetFramework -ne "net10.0" -or
        -not [bool]$deploymentProfile.dotnetSelfContained) {
        throw "Le profil .NET doit cibler net10.0 en publication autonome."
    }
    if ([string]$deploymentProfile.pythonVersionLine -notmatch "^[0-9]+\.[0-9]+$") {
        throw "Ligne de version Python invalide dans le profil : $($deploymentProfile.pythonVersionLine)."
    }
}

$versionOutput = @(& $python -c "import platform, struct; print(platform.python_version()); print(struct.calcsize('P') * 8)")
if ($LASTEXITCODE -ne 0 -or $versionOutput.Count -lt 2) {
    throw "Impossible de lire la version du Python de preparation."
}
$buildVersion = [version]$versionOutput[0].Trim()
if ($versionOutput[1].Trim() -ne "64") {
    throw "Le Python de preparation doit etre en 64 bits."
}
if ($deploymentProfile -and
    "$($buildVersion.Major).$($buildVersion.Minor)" -ne [string]$deploymentProfile.pythonVersionLine) {
    throw "Le profil exige Python $($deploymentProfile.pythonVersionLine), mais le Python de preparation est $buildVersion."
}

Add-Type -AssemblyName System.IO.Compression.FileSystem
$zipFile = [System.IO.Compression.ZipFile]::OpenRead($archive)
try {
    $pythonEntry = $zipFile.Entries | Where-Object { $_.FullName -eq "python.exe" } | Select-Object -First 1
    $pthEntry = $zipFile.Entries | Where-Object { $_.FullName -match "^python[0-9]+[.]_pth$" } | Select-Object -First 1
    if (-not $pythonEntry -or -not $pthEntry) {
        throw "L'archive fournie n'est pas le package Python embeddable Windows attendu."
    }
    $pthName = $pthEntry.Name
    if ($pthName -notmatch "^python([0-9]+)[.]_pth$") {
        throw "Nom de fichier _pth Python inattendu."
    }
    $embeddedVersionDigits = $Matches[1]
    $buildVersionDigits = "$($buildVersion.Major)$($buildVersion.Minor)"
    if ($buildVersionDigits -ne $embeddedVersionDigits) {
        throw "Le Python de preparation ($buildVersion) et l'archive embeddable doivent partager la meme version majeure et mineure."
    }
}
finally {
    $zipFile.Dispose()
}

$stage = Join-Path $parent ("runtime-stage-" + [guid]::NewGuid().ToString("N"))
try {
    Expand-Archive -LiteralPath $archive -DestinationPath $stage
    $sitePackages = Join-Path $stage "Lib\site-packages"
    New-Item -ItemType Directory -Path $sitePackages -Force | Out-Null

    $pthPath = Join-Path $stage $pthName
    $pthLines = @(Get-Content -LiteralPath $pthPath)
    $pthLines = @($pthLines | Where-Object {
        $_.Trim() -ne "import site" -and $_.Trim() -ne "Lib\site-packages"
    })
    # Keep the embeddable runtime isolated from the interactive user's
    # roaming site-packages. The application packages are added explicitly above;
    # importing site would append %APPDATA%\Python\PythonXY\site-packages.
    $pthLines += "Lib\site-packages"
    Set-Content -LiteralPath $pthPath -Value $pthLines -Encoding ASCII

    & $python -m pip --version
    if ($LASTEXITCODE -ne 0) {
        throw "pip est requis sur le Python de preparation."
    }
    & $python -m pip install --disable-pip-version-check --only-binary=:all: --target $sitePackages --requirement $requirements
    if ($LASTEXITCODE -ne 0) {
        throw "Installation des dependances impossible."
    }

    $embeddedPython = Join-Path $stage "python.exe"
    $embeddedVersionOutput = @(& $embeddedPython -c "import platform; print(platform.python_version())")
    if ($LASTEXITCODE -ne 0 -or $embeddedVersionOutput.Count -lt 1) {
        throw "Impossible de lire la version du Python embarque."
    }
    $embeddedVersion = $embeddedVersionOutput[0].Trim()
    if ($deploymentProfile -and
        "$(([version]$embeddedVersion).Major).$(([version]$embeddedVersion).Minor)" -ne [string]$deploymentProfile.pythonVersionLine) {
        throw "Le runtime embarque ($embeddedVersion) ne correspond pas au profil Python $($deploymentProfile.pythonVersionLine)."
    }
    & $embeddedPython -c "import fastapi, uvicorn, multipart, openpyxl, sys; assert not any('AppData' in p and 'Roaming' in p and 'site-packages' in p for p in sys.path); print('Imports applicatifs OK; site utilisateur exclu')"
    if ($LASTEXITCODE -ne 0) {
        throw "Les imports echouent ou le runtime n'est pas isole du site utilisateur."
    }

    $manifest = @(
        "Runtime Python embarque PlanningGenie"
        "Python embarque : $embeddedVersion (64-bit)"
        "Archive embeddable : $([System.IO.Path]::GetFileName($archive))"
        "Date de construction UTC : $([DateTime]::UtcNow.ToString('o'))"
    )
    if ($deploymentProfile) {
        $manifest += @(
            "Profil Windows Server : $($deploymentProfile.profileId)"
            "Version cible : Windows Server $($deploymentProfile.windowsServerVersion)"
            "Build cible : $($deploymentProfile.detectedBuildNumber)"
            "Mode de selection : $($deploymentProfile.selectionMode)"
            "Architecture : x64"
            "Cible passerelle .NET : $($deploymentProfile.dotnetTargetFramework)"
            "RID passerelle .NET : $($deploymentProfile.dotnetRuntimeIdentifier)"
            "Publication .NET autonome : $($deploymentProfile.dotnetSelfContained)"
        )

        $runtimeProfile = [pscustomobject]@{
            schemaVersion = [int]$deploymentProfile.schemaVersion
            profileId = [string]$deploymentProfile.profileId
            windowsServerVersion = [string]$deploymentProfile.windowsServerVersion
            targetBuildNumber = [int]$deploymentProfile.detectedBuildNumber
            architecture = "x64"
            selectionMode = [string]$deploymentProfile.selectionMode
            pythonVersion = $embeddedVersion
            dotnetTargetFramework = [string]$deploymentProfile.dotnetTargetFramework
            dotnetRuntimeIdentifier = [string]$deploymentProfile.dotnetRuntimeIdentifier
            dotnetSelfContained = [bool]$deploymentProfile.dotnetSelfContained
            qualificationStatus = [string]$deploymentProfile.qualificationStatus
        }
        $runtimeProfile | ConvertTo-Json -Depth 5 |
            Set-Content -LiteralPath (Join-Path $stage "deployment-profile.json") -Encoding UTF8
    }
    else {
        $manifest += "Profil Windows Server : non renseigne (construction generique)"
    }
    $manifest += @(
        ""
        "Dependances demandees :"
        (Get-Content -LiteralPath $requirements)
        ""
        "Paquets installes (.dist-info) :"
        (Get-ChildItem -LiteralPath $sitePackages -Directory -Filter "*.dist-info" |
            Select-Object -ExpandProperty Name |
            Sort-Object)
    )
    Set-Content -LiteralPath (Join-Path $stage "runtime-manifest.txt") -Value $manifest -Encoding UTF8

    if (Test-Path -LiteralPath $output) {
        if (-not $Force) {
            throw "Le dossier existe deja. Utilisez -Force pour le remplacer : $output"
        }
        Remove-Item -LiteralPath $output -Recurse -Force
    }
    Move-Item -LiteralPath $stage -Destination $output
    Write-Output "Runtime portable construit : $output"
    Write-Output "Version Python embarquee : $embeddedVersion (64-bit)"
    if ($deploymentProfile) {
        Write-Output "Profil de deploiement : $($deploymentProfile.profileId)"
    }
}
finally {
    if (Test-Path -LiteralPath $stage) {
        Remove-Item -LiteralPath $stage -Recurse -Force
    }
}
