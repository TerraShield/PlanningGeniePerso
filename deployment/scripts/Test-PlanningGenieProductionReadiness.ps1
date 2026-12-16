[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$ApplicationPath,
    [Parameter(Mandatory = $true)][string]$PythonRuntimePath,
    [Parameter(Mandatory = $true)][string]$GatewayPath,
    [Parameter(Mandatory = $true)][string]$DatabasePath,
    [Parameter(Mandatory = $true)][string]$PublicOrigin,
    [Parameter(Mandatory = $true)][string]$CertificatePath,
    [ValidateRange(1, 65535)][int]$Port = 8443,
    [string]$ProfileCatalogPath = (Join-Path $PSScriptRoot "..\profiles\windows-server-profiles.json"),
    [string]$OutputPath,
    [ValidateSet("2016", "2019", "2022", "2025")][string]$TargetVersion,
    [switch]$AllowProfileSimulation
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$checks = New-Object System.Collections.Generic.List[object]
function Add-ReadinessCheck {
    param(
        [string]$Name,
        [ValidateSet("PASS", "WARN", "FAIL")][string]$Status,
        [bool]$Required,
        [string]$Detail
    )
    $script:checks.Add([pscustomobject]@{
        name = $Name
        status = $Status
        required = $Required
        detail = $Detail
    }) | Out-Null
}

function Resolve-LocalPath {
    param([string]$Path)
    return $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Path)
}

if ($TargetVersion -and -not $AllowProfileSimulation) {
    throw "-TargetVersion est réservé aux essais. Ajoutez -AllowProfileSimulation pour rendre explicite une simulation ; ce rapport ne pourra alors jamais déclarer la production prête."
}

$isSimulation = [bool]$AllowProfileSimulation
$requiredForThisRun = -not $isSimulation

# 1. Windows Server profile and host prerequisites.
try {
    $profileScript = Join-Path $PSScriptRoot "Get-PlanningGenieDeploymentProfile.ps1"
    if (-not (Test-Path -LiteralPath $profileScript -PathType Leaf)) {
        throw "Script de détection absent : $profileScript"
    }
    if ($TargetVersion) {
        $profile = & $profileScript -TargetVersion $TargetVersion -CatalogPath $ProfileCatalogPath
    }
    else {
        $profile = & $profileScript -CatalogPath $ProfileCatalogPath
    }
    if (-not $profile -or $profile.selectionMode -notin @("detected", "simulation")) {
        throw "Le profil Windows retourné est invalide."
    }
    Add-ReadinessCheck "Profil Windows x64" "PASS" $true "$($profile.profileId), sélection=$($profile.selectionMode), build=$($profile.detectedBuildNumber)"
}
catch {
    $profile = $null
    Add-ReadinessCheck "Profil Windows x64" "FAIL" $true $_.Exception.Message
}

try {
    $computer = Get-CimInstance -ClassName Win32_ComputerSystem
    $isDomainJoined = [bool]$computer.PartOfDomain
    if ($isDomainJoined) {
        Add-ReadinessCheck "Adhésion au domaine AD" "PASS" $requiredForThisRun "$($computer.Domain)"
    }
    else {
        Add-ReadinessCheck "Adhésion au domaine AD" $(if ($isSimulation) { "WARN" } else { "FAIL" }) $requiredForThisRun "Cette machine n'est pas membre d'un domaine."
    }
}
catch {
    Add-ReadinessCheck "Adhésion au domaine AD" "FAIL" $requiredForThisRun $_.Exception.Message
}

try {
    $principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
    $isElevated = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    Add-ReadinessCheck "Exécution administrateur" $(if ($isElevated) { "PASS" } elseif ($isSimulation) { "WARN" } else { "FAIL" }) $requiredForThisRun "Élévation administrateur=$isElevated"
}
catch {
    Add-ReadinessCheck "Exécution administrateur" "FAIL" $requiredForThisRun $_.Exception.Message
}

if ($isSimulation -or ($profile -and $profile.selectionMode -eq "simulation")) {
    Add-ReadinessCheck "Mode de sélection" "WARN" $true "Simulation uniquement : ce rapport ne qualifie pas un serveur de production."
}
else {
    Add-ReadinessCheck "Mode de sélection" "PASS" $true "Profil détecté sur le système réel."
}

# 2. HTTPS origin and DNS.
$origin = $null
try {
    $origin = [uri]$PublicOrigin
    if (-not $origin.IsAbsoluteUri -or
        $origin.Scheme -ne "https" -or
        $origin.UserInfo -or
        $origin.Query -or
        $origin.Fragment -or
        $origin.AbsolutePath -ne "/" -or
        $origin.Port -ne $Port) {
        throw "L'origine doit être https://nom-dns/ avec le port explicite correspondant à -Port, sans chemin ni paramètres."
    }
    if ($origin.Host -in @("localhost", "127.0.0.1", "::1")) {
        if (-not $isSimulation) { throw "Une origine loopback n'est pas admise en production." }
        Add-ReadinessCheck "Origine HTTPS" "WARN" $true "Origine loopback autorisée uniquement pour la simulation : $PublicOrigin"
    }
    else {
        Add-ReadinessCheck "Origine HTTPS" "PASS" $true $origin.AbsoluteUri
    }

    try {
        $addresses = [System.Net.Dns]::GetHostAddresses($origin.DnsSafeHost)
        if (-not $addresses -or $addresses.Count -eq 0) { throw "Aucune adresse IP retournée." }
        Add-ReadinessCheck "Résolution DNS" "PASS" $requiredForThisRun (($addresses | ForEach-Object { $_.IPAddressToString }) -join ", ")
    }
    catch {
        Add-ReadinessCheck "Résolution DNS" $(if ($isSimulation -and $origin.Host -eq "localhost") { "WARN" } else { "FAIL" }) $requiredForThisRun $_.Exception.Message
    }
}
catch {
    Add-ReadinessCheck "Origine HTTPS" "FAIL" $true $_.Exception.Message
}

# 3. Application, portable Python, gateway and certificate artifacts.
try {
    $appRoot = Resolve-LocalPath $ApplicationPath
    $appFile = Join-Path $appRoot "app.py"
    $identityProvider = Join-Path $appRoot "auth\hmac_identity_provider.py"
    if (-not (Test-Path -LiteralPath $appFile -PathType Leaf)) { throw "app.py absent de $appRoot" }
    if (-not (Test-Path -LiteralPath $identityProvider -PathType Leaf)) { throw "auth\hmac_identity_provider.py absent de $appRoot" }
    Add-ReadinessCheck "Code applicatif FastAPI" "PASS" $true $appRoot
}
catch {
    $appRoot = $null
    Add-ReadinessCheck "Code applicatif FastAPI" "FAIL" $true $_.Exception.Message
}

try {
    $pythonRoot = Resolve-LocalPath $PythonRuntimePath
    $pythonExe = Join-Path $pythonRoot "python.exe"
    if (-not (Test-Path -LiteralPath $pythonExe -PathType Leaf)) { throw "python.exe absent de $pythonRoot" }
    $pythonOutput = @(& $pythonExe -c "import fastapi, uvicorn, multipart, openpyxl; print('imports-ok')")
    if ($LASTEXITCODE -ne 0 -or $pythonOutput -notcontains "imports-ok") {
        throw "Les imports FastAPI/Uvicorn/multipart/openpyxl ont échoué."
    }
    Add-ReadinessCheck "Runtime Python portable" "PASS" $true "$pythonExe ; imports applicatifs OK"
}
catch {
    Add-ReadinessCheck "Runtime Python portable" "FAIL" $true $_.Exception.Message
}

try {
    $gatewayRoot = Resolve-LocalPath $GatewayPath
    $gatewayExe = Join-Path $gatewayRoot "PlanningGenie.Gateway.exe"
    $gatewaySettings = Join-Path $gatewayRoot "appsettings.json"
    if (-not (Test-Path -LiteralPath $gatewayExe -PathType Leaf)) { throw "PlanningGenie.Gateway.exe absent de $gatewayRoot" }
    if (-not (Test-Path -LiteralPath $gatewaySettings -PathType Leaf)) { throw "appsettings.json absent de $gatewayRoot" }
    $settings = Get-Content -LiteralPath $gatewaySettings -Raw | ConvertFrom-Json
    $backendAddress = [string]$settings.ReverseProxy.Clusters.fastapi.Destinations.local.Address
    if ($backendAddress -ne "http://127.0.0.1:8000/") {
        throw "La destination YARP doit être exactement http://127.0.0.1:8000/ ; valeur détectée : $backendAddress"
    }
    $certificateConfiguredPath = [string]$settings.Kestrel.Endpoints.Https.Certificate.Path
    if ([string]::IsNullOrWhiteSpace($certificateConfiguredPath)) {
        throw "Le chemin du certificat HTTPS n'est pas configuré dans appsettings.json."
    }
    Add-ReadinessCheck "Passerelle .NET autonome" "PASS" $true "$gatewayExe ; backend YARP limité à 127.0.0.1:8000"
}
catch {
    Add-ReadinessCheck "Passerelle .NET autonome" "FAIL" $true $_.Exception.Message
}

try {
    $certificate = Resolve-LocalPath $CertificatePath
    if (-not (Test-Path -LiteralPath $certificate -PathType Leaf)) {
        throw "Fichier de certificat absent : $certificate"
    }
    Add-ReadinessCheck "Fichier de certificat HTTPS" "PASS" $true "$certificate (présence vérifiée ; mot de passe, SAN, EKU, chaîne et dates à qualifier séparément)"
}
catch {
    Add-ReadinessCheck "Fichier de certificat HTTPS" "FAIL" $true $_.Exception.Message
}

# 4. Existing SQLite database and local NTFS storage.
try {
    $database = Resolve-LocalPath $DatabasePath
    if (-not (Test-Path -LiteralPath $database -PathType Leaf)) {
        throw "Base SQLite existante introuvable : $database. Le contrôle ne crée jamais de base vide."
    }
    if ($database.StartsWith('\\')) { throw "La base SQLite ne doit pas être située sur un partage UNC/SMB." }
    $driveRoot = [System.IO.Path]::GetPathRoot($database)
    $driveLetter = $driveRoot.TrimEnd("\").TrimEnd(":")
    $logicalDisk = Get-CimInstance -ClassName Win32_LogicalDisk -Filter "DeviceID='$($driveLetter):'"
    if (-not $logicalDisk -or [int]$logicalDisk.DriveType -ne 3 -or $logicalDisk.FileSystem -ne "NTFS") {
        throw "La base doit être sur un disque fixe local NTFS. Détecté : $($logicalDisk.FileSystem), type=$($logicalDisk.DriveType)"
    }
    Add-ReadinessCheck "Base SQLite locale" "PASS" $true "$database ; disque fixe NTFS"
}
catch {
    Add-ReadinessCheck "Base SQLite locale" "FAIL" $true $_.Exception.Message
}

# 5. Public TCP port must be available before installation.
try {
    $listener = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Any, $Port)
    try {
        $listener.Start()
        Add-ReadinessCheck "Port TCP $Port disponible" "PASS" $true "Le port peut être réservé sur toutes les interfaces."
    }
    finally {
        $listener.Stop()
    }
}
catch {
    Add-ReadinessCheck "Port TCP $Port disponible" "FAIL" $true "Le port est déjà utilisé ou ne peut pas être réservé : $($_.Exception.Message)"
}

$failedRequired = @($checks | Where-Object { $_.required -and $_.status -eq "FAIL" }).Count
$simulationDetected = [bool]$isSimulation
if ($null -ne $profile -and $profile.selectionMode -eq "simulation") {
    $simulationDetected = $true
}
$productionReady = [bool](($failedRequired -eq 0) -and (-not $simulationDetected))

# Resolve optional values before building the report. Avoid conditional expressions
# inside hashtable values, which can trigger a PowerShell dynamic binder type error.
$profileIdValue = $null
$selectionModeValue = "unknown"
if ($null -ne $profile) {
    $profileIdValue = [string]$profile.profileId
    $selectionModeValue = [string]$profile.selectionMode
}

$checkArray = [object[]]::new($checks.Count)
$checks.CopyTo($checkArray)

$report = [pscustomobject]@{
    schemaVersion = 1
    generatedAtUtc = [DateTime]::UtcNow.ToString("o")
    computerName = $env:COMPUTERNAME
    profileId = $profileIdValue
    selectionMode = $selectionModeValue
    simulation = [bool]$simulationDetected
    productionReady = [bool]$productionReady
    failedRequiredChecks = [int]$failedRequired
    checks = $checkArray
}

if ($OutputPath) {
    $outputFile = Resolve-LocalPath $OutputPath
    $outputDirectory = Split-Path -Parent $outputFile
    if ($outputDirectory -and -not (Test-Path -LiteralPath $outputDirectory)) {
        New-Item -ItemType Directory -Path $outputDirectory -Force | Out-Null
    }
    $report | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $outputFile -Encoding UTF8
}

$report
