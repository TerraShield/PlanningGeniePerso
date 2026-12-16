[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$PythonBuildExecutable,
    [Parameter(Mandatory = $true)][string]$PythonEmbeddableZip,
    [Parameter(Mandatory = $true)][string]$OutputRuntimePath,
    [string]$RequirementsFile = (Join-Path $PSScriptRoot "..\..\requirements.txt"),
    [switch]$Force
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$python = (Resolve-Path -LiteralPath $PythonBuildExecutable).Path
$archive = (Resolve-Path -LiteralPath $PythonEmbeddableZip).Path
$requirements = (Resolve-Path -LiteralPath $RequirementsFile).Path
$output = [System.IO.Path]::GetFullPath($OutputRuntimePath)
$parent = Split-Path -Parent $output

if (-not (Test-Path -LiteralPath $parent)) {
    New-Item -ItemType Directory -Path $parent -Force | Out-Null
}

$pythonVersionOutput = @(& $python -c "import platform, struct; print(platform.python_version()); print(struct.calcsize('P') * 8)")
if ($LASTEXITCODE -ne 0 -or $pythonVersionOutput.Count -lt 2) {
    throw "Impossible de lire la version du Python de préparation."
}

$buildVersion = [version]$pythonVersionOutput[0].Trim()
if ($pythonVersionOutput[1].Trim() -ne "64") {
    throw "Le Python de préparation doit être en 64 bits."
}

Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [System.IO.Compression.ZipFile]::OpenRead($archive)
try {
    $pythonEntry = $zip.Entries |
        Where-Object { $_.FullName -eq "python.exe" } |
        Select-Object -First 1
    $pthEntry = $zip.Entries |
        Where-Object { $_.FullName -match '^python\d+\._pth } |
        Select-Object -First 1

    if (-not $pythonEntry -or -not $pthEntry) {
        throw "L'archive fournie n'est pas le package Python embeddable Windows attendu."
    }

    $pthName = $pthEntry.Name
    if ($pthName -notmatch '^python(\d+)\._pth$') {
        throw "Nom de fichier _pth Python inattendu."
    }

    $embeddedVersionDigits = $Matches[1]
    $buildVersionDigits = "$($buildVersion.Major)$($buildVersion.Minor)"
    if ($buildVersionDigits -ne $embeddedVersionDigits) {
        throw "Le Python de préparation ($buildVersion) et l'archive embeddable doivent avoir la même version majeure et mineure."
    }
}
finally {
    $zip.Dispose()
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
    $pthLines += "Lib\site-packages"
    $pthLines += "import site"
    Set-Content -LiteralPath $pthPath -Value $pthLines -Encoding ASCII

    & $python -m pip --version
    if ($LASTEXITCODE -ne 0) {
        throw "pip est requis sur le Python de préparation."
    }

    & $python -m pip install --disable-pip-version-check --only-binary=:all: --target $sitePackages --requirement $requirements
    if ($LASTEXITCODE -ne 0) {
        throw "Installation des dépendances impossible."
    }

    $embeddedPython = Join-Path $stage "python.exe"
    & $embeddedPython -c "import fastapi, uvicorn, multipart, openpyxl; print('Imports applicatifs OK')"
    if ($LASTEXITCODE -ne 0) {
        throw "Les imports échouent dans le runtime embarqué."
    }

    $manifest = @(
        "Runtime Python embarqué PlanningGénie"
        "Python de préparation : $buildVersion (64 bits)"
        "Archive embeddable : $([System.IO.Path]::GetFileName($archive))"
        "Date de construction UTC : $([DateTime]::UtcNow.ToString('o'))"
        ""
        "Dépendances demandées :"
        (Get-Content -LiteralPath $requirements)
        ""
        "Paquets installés (.dist-info) :"
        (Get-ChildItem -LiteralPath $sitePackages -Directory -Filter "*.dist-info" |
            Select-Object -ExpandProperty Name |
            Sort-Object)
    )

    Set-Content -LiteralPath (Join-Path $stage "runtime-manifest.txt") -Value $manifest -Encoding UTF8

    if (Test-Path -LiteralPath $output) {
        if (-not $Force) {
            throw "Le dossier existe déjà. Utilisez -Force pour le remplacer : $output"
        }
        Remove-Item -LiteralPath $output -Recurse -Force
    }

    Move-Item -LiteralPath $stage -Destination $output
    Write-Output "Runtime portable construit : $output"
    Write-Output "Version Python : $buildVersion (64 bits)"
}
finally {
    if (Test-Path -LiteralPath $stage) {
        Remove-Item -LiteralPath $stage -Recurse -Force
    }
}
 } |
        Select-Object -First 1

    if (-not $pythonEntry -or -not $pthEntry) {
        throw "L'archive fournie n'est pas le package Python embeddable Windows attendu."
    }

    $pthName = $pthEntry.Name
    if ($pthName -notmatch '^python(\d+)\._pth$') {
        throw "Nom de fichier _pth Python inattendu."
    }

    $embeddedVersionDigits = $Matches[1]
    $buildVersionDigits = "$($buildVersion.Major)$($buildVersion.Minor)"
    if ($buildVersionDigits -ne $embeddedVersionDigits) {
        throw "Le Python de préparation ($buildVersion) et l'archive embeddable doivent avoir la même version majeure et mineure."
    }
}
finally {
    $zip.Dispose()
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
    $pthLines += "Lib\site-packages"
    $pthLines += "import site"
    Set-Content -LiteralPath $pthPath -Value $pthLines -Encoding ASCII

    & $python -m pip --version
    if ($LASTEXITCODE -ne 0) {
        throw "pip est requis sur le Python de préparation."
    }

    & $python -m pip install --disable-pip-version-check --only-binary=:all: --target $sitePackages --requirement $requirements
    if ($LASTEXITCODE -ne 0) {
        throw "Installation des dépendances impossible."
    }

    $embeddedPython = Join-Path $stage "python.exe"
    & $embeddedPython -c "import fastapi, uvicorn, multipart, openpyxl; print('Imports applicatifs OK')"
    if ($LASTEXITCODE -ne 0) {
        throw "Les imports échouent dans le runtime embarqué."
    }

    $manifest = @(
        "Runtime Python embarqué PlanningGénie"
        "Python de préparation : $buildVersion (64 bits)"
        "Archive embeddable : $([System.IO.Path]::GetFileName($archive))"
        "Date de construction UTC : $([DateTime]::UtcNow.ToString('o'))"
        ""
        "Dépendances demandées :"
        (Get-Content -LiteralPath $requirements)
        ""
        "Paquets installés (.dist-info) :"
        (Get-ChildItem -LiteralPath $sitePackages -Directory -Filter "*.dist-info" |
            Select-Object -ExpandProperty Name |
            Sort-Object)
    )

    Set-Content -LiteralPath (Join-Path $stage "runtime-manifest.txt") -Value $manifest -Encoding UTF8

    if (Test-Path -LiteralPath $output) {
        if (-not $Force) {
            throw "Le dossier existe déjà. Utilisez -Force pour le remplacer : $output"
        }
        Remove-Item -LiteralPath $output -Recurse -Force
    }

    Move-Item -LiteralPath $stage -Destination $output
    Write-Output "Runtime portable construit : $output"
    Write-Output "Version Python : $buildVersion (64 bits)"
}
finally {
    if (Test-Path -LiteralPath $stage) {
        Remove-Item -LiteralPath $stage -Recurse -Force
    }
}
