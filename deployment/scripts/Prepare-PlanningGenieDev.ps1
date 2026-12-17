[CmdletBinding()]
param(
    [string]$RepositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\\..")).Path,
    [string]$PythonExe = "python"
)
$ErrorActionPreference = "Stop"

$root = (Resolve-Path -LiteralPath $RepositoryRoot -ErrorAction Stop).Path
$pythonCommand = Get-Command $PythonExe -ErrorAction Stop
$sourcePython = $pythonCommand.Source
$pythonInfo = & $sourcePython -c "import sys,struct; print(sys.version_info.major); print(sys.version_info.minor); print(struct.calcsize('P')*8); print(sys.base_prefix)"
if ($LASTEXITCODE -ne 0) { throw "Impossible d'interroger Python." }
if ($pythonInfo[0] -ne "3" -or $pythonInfo[1] -ne "14" -or $pythonInfo[2] -ne "64") {
    throw "Python 3.14 x64 est requis. Detecte : $($pythonInfo -join ' / ')"
}
$basePrefix = $pythonInfo[3]
if (-not (Test-Path -LiteralPath (Join-Path $basePrefix "python.exe") -PathType Leaf)) {
    throw "Installation Python source incomplete : $basePrefix"
}
if (-not (Get-Command dotnet -ErrorAction SilentlyContinue)) {
    throw ".NET SDK 10 requis sur la machine de preparation."
}

$project = Join-Path $root "deployment\\gateway\\PlanningGenie.Gateway\\PlanningGenie.Gateway.csproj"
$requirements = Join-Path $root "requirements.txt"
$bundle = Join-Path $root "deployment\\artifacts\\dev-bundle"
$artifactRoot = Split-Path -Parent $bundle
# Le staging est place a la racine du depot (meme volume que artifacts), jamais
# dans artifacts : cela empeche toute copie recursive de sa propre sortie.
$stage = Join-Path $root (".planninggenie-dev-bundle-staging-" + [guid]::NewGuid().ToString("N"))
$pythonTarget = Join-Path $stage "python"
$gatewayTarget = Join-Path $stage "gateway"
$backup = Join-Path $artifactRoot ("dev-bundle.previous-" + [guid]::NewGuid().ToString("N"))

foreach ($path in @($project,$requirements,(Join-Path $root "app.py"),(Join-Path $root "SQL\\initialize_database.py"),(Join-Path $root "SQL\\BDD.sql"))) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Fichier source obligatoire absent : $path" }
}
New-Item -ItemType Directory -Path $artifactRoot -Force | Out-Null
New-Item -ItemType Directory -Path $pythonTarget -Force | Out-Null
New-Item -ItemType Directory -Path $gatewayTarget -Force | Out-Null

Write-Host "0/6 - Copie du projet complet dans le bundle..."
# Les exclusions absolues protegent le depot, ses artefacts et le staging exact.
# Le staging et artifacts sont exclus de la copie source pour eviter toute recursion.
$copyExclusions = @(
    (Join-Path $root ".git"),
    (Join-Path $root ".venv"),
    (Join-Path $root "venv"),
    (Join-Path $root "__pycache__"),
    (Join-Path $root ".pytest_cache"),
    (Join-Path $root "node_modules"),
    $artifactRoot,
    $stage
)
& robocopy.exe $root $stage /E /NFL /NDL /NJH /NJS /NP /XD $copyExclusions /XF "*.pyc" "fichier.sqlite" ".env"
if ($LASTEXITCODE -ge 8) { throw "Echec de copie du projet complet (robocopy $LASTEXITCODE)." }

try {
    Write-Host "1/6 - Copie du runtime Python 3.14 x64 dans le staging..."
    & robocopy.exe $basePrefix $pythonTarget /E /NFL /NDL /NJH /NJS /NP /XD "site-packages" "__pycache__"
    if ($LASTEXITCODE -ge 8) { throw "Echec de copie du runtime Python (robocopy $LASTEXITCODE)." }

    $sitePackages = Join-Path $pythonTarget "Lib\\site-packages"
    New-Item -ItemType Directory -Path $sitePackages -Force | Out-Null
    Write-Host "2/6 - Installation des dependances Python dans le runtime isole..."
    & $sourcePython -m pip install --disable-pip-version-check --no-warn-script-location "--target=$sitePackages" "--requirement=$requirements"
    if ($LASTEXITCODE -ne 0) { throw "Echec pip. La machine de preparation doit disposer des packages ou d'un cache/index pip accessible." }

    $stagedPython = Join-Path $pythonTarget "python.exe"
    $savedPythonEnvironment = @{
        PYTHONNOUSERSITE = [Environment]::GetEnvironmentVariable("PYTHONNOUSERSITE","Process")
        PYTHONPATH = [Environment]::GetEnvironmentVariable("PYTHONPATH","Process")
        PYTHONHOME = [Environment]::GetEnvironmentVariable("PYTHONHOME","Process")
    }
    try {
        $env:PYTHONNOUSERSITE = "1"
        $env:PYTHONPATH = ""
        $env:PYTHONHOME = ""
        & $stagedPython -c "import sys,site,fastapi,uvicorn; print(sys.executable); print('FastAPI:',fastapi.__file__); print('Uvicorn:',uvicorn.__file__); assert not site.ENABLE_USER_SITE"
        $pythonCode = $LASTEXITCODE
    }
    finally {
        foreach ($name in $savedPythonEnvironment.Keys) {
            [Environment]::SetEnvironmentVariable($name,$savedPythonEnvironment[$name],"Process")
        }
    }
    if ($pythonCode -ne 0) { throw "Le runtime Python isole ne charge pas FastAPI/Uvicorn depuis le staging." }

    Write-Host "3/6 - Restauration et publication du Gateway autonome..."
    & dotnet restore $project --ignore-failed-sources
    if ($LASTEXITCODE -ne 0) { throw "Echec dotnet restore. Les packages NuGet doivent etre disponibles localement ou via un flux accessible." }
    & dotnet publish $project -c Release -r win-x64 --self-contained true --no-restore -p:PublishSingleFile=true -p:IncludeNativeLibrariesForSelfExtract=true -o $gatewayTarget
    if ($LASTEXITCODE -ne 0) { throw "Echec dotnet publish." }
    $gatewayExe = Join-Path $gatewayTarget "PlanningGenie.Gateway.exe"
    if (-not (Test-Path -LiteralPath $gatewayExe -PathType Leaf)) { throw "Executable Gateway absent apres publication." }

    Write-Host "4/6 - Verification statique des deux runtimes..."
    if ((Get-Item -LiteralPath $gatewayExe).Length -lt 1000000) { throw "Le Gateway autonome semble incomplet." }
    & $stagedPython -c "import fastapi,uvicorn,sqlite3,ssl; print('Python runtime OK')"
    if ($LASTEXITCODE -ne 0) { throw "Echec du controle final Python." }

    Write-Host "5/6 - Ecriture du manifeste..."
    $sourceCommit = (& git -C $root rev-parse HEAD 2>$null | Out-String).Trim()
    if (-not $sourceCommit) { $sourceCommit = "source-archive" }
    $sourceFiles = @(Get-ChildItem -LiteralPath $stage -Recurse -File | Where-Object { $_.FullName -notlike "*\\python\\*" -and $_.FullName -notlike "*\\gateway\\*" })
    $manifest = @{
        createdAt = (Get-Date).ToString("o")
        sourceCommit = $sourceCommit
        sourceRoot = "complete-project"
        includedSourceFileCount = $sourceFiles.Count
        pythonVersion = (& $stagedPython --version 2>&1 | Out-String).Trim()
        pythonArchitecture = "win-x64"
        gateway = "self-contained win-x64"
        requirementsSha256 = (Get-FileHash -LiteralPath $requirements -Algorithm SHA256).Hash
        gatewayProjectSha256 = (Get-FileHash -LiteralPath $project -Algorithm SHA256).Hash
    }
    $manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $stage "bundle-manifest.json") -Encoding UTF8

    Write-Host "6/6 - Publication atomique du nouveau bundle..."
    if (Test-Path -LiteralPath $bundle) {
        Move-Item -LiteralPath $bundle -Destination $backup
    }
    try {
        Move-Item -LiteralPath $stage -Destination $bundle
    }
    catch {
        if (Test-Path -LiteralPath $backup) {
            if (Test-Path -LiteralPath $bundle) { Remove-Item -LiteralPath $bundle -Recurse -Force }
            Move-Item -LiteralPath $backup -Destination $bundle
        }
        throw
    }
    if (Test-Path -LiteralPath $backup) {
        Remove-Item -LiteralPath $backup -Recurse -Force
    }
    $zipPath = Join-Path $artifactRoot "PlanningGenie-DevBundle-win-x64.zip"
    if (Test-Path -LiteralPath $zipPath) { Remove-Item -LiteralPath $zipPath -Force }
    Compress-Archive -Path (Join-Path $bundle "*") -DestinationPath $zipPath -CompressionLevel Optimal
    Write-Host "Bundle autonome pret : $bundle"
    Write-Host "Archive complete : $zipPath"
    Write-Host "Le bundle precedent n'a ete remplace qu'apres validation du nouveau."
}
catch {
    if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
    throw
}
