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

function Get-CertificateDnsNames {
    param(
        [Parameter(Mandatory = $true)]
        [System.Security.Cryptography.X509Certificates.X509Certificate2]$Certificate
    )

    $extension = $Certificate.Extensions |
        Where-Object { $_.Oid.Value -eq "2.5.29.17" } |
        Select-Object -First 1
    if (-not $extension) { return @() }

    # Subject Alternative Name is a DER SEQUENCE (0x30) containing
    # GeneralName values. Parse the outer sequence before its DNS entries
    # (context-specific tag 2 / 0x82).
    $bytes = [byte[]]$extension.RawData
    if ($bytes.Length -lt 2 -or $bytes[0] -ne 0x30) {
        throw "Structure DER SAN invalide : séquence externe absente."
    }

    $index = 1
    $lengthByte = [int]$bytes[$index]
    $index++
    if (($lengthByte -band 0x80) -eq 0) {
        $sequenceLength = $lengthByte
    }
    else {
        $lengthOctets = $lengthByte -band 0x7F
        if ($lengthOctets -eq 0 -or $lengthOctets -gt 4 -or
            ($index + $lengthOctets) -gt $bytes.Length) {
            throw "Longueur DER de la séquence SAN invalide."
        }
        $sequenceLength = 0
        for ($n = 0; $n -lt $lengthOctets; $n++) {
            $sequenceLength = ($sequenceLength * 256) + [int]$bytes[$index]
            $index++
        }
    }

    $sequenceEnd = $index + $sequenceLength
    if ($sequenceEnd -ne $bytes.Length) {
        throw "Longueur DER de la séquence SAN incohérente."
    }

    $names = New-Object System.Collections.Generic.List[string]
    while ($index -lt $sequenceEnd) {
        $tag = $bytes[$index]
        $index++
        if ($index -ge $sequenceEnd) { throw "Extension SAN DER tronquée." }

        $lengthByte = [int]$bytes[$index]
        $index++
        if (($lengthByte -band 0x80) -eq 0) {
            $length = $lengthByte
        }
        else {
            $lengthOctets = $lengthByte -band 0x7F
            if ($lengthOctets -eq 0 -or $lengthOctets -gt 4 -or
                ($index + $lengthOctets) -gt $sequenceEnd) {
                throw "Longueur DER SAN invalide."
            }
            $length = 0
            for ($n = 0; $n -lt $lengthOctets; $n++) {
                $length = ($length * 256) + [int]$bytes[$index]
                $index++
            }
        }

        if (($index + $length) -gt $sequenceEnd) {
            throw "Valeur DER SAN tronquée."
        }
        if ($tag -eq 0x82 -and $length -gt 0) {
            $names.Add([System.Text.Encoding]::ASCII.GetString($bytes, $index, $length))
        }
        $index += $length
    }

    return @($names)
}

function Get-CertificateIpAddresses {
    param(
        [Parameter(Mandatory = $true)]
        [System.Security.Cryptography.X509Certificates.X509Certificate2]$Certificate
    )

    $extension = $Certificate.Extensions |
        Where-Object { $_.Oid.Value -eq "2.5.29.17" } |
        Select-Object -First 1
    if (-not $extension) { return @() }

    $bytes = [byte[]]$extension.RawData
    if ($bytes.Length -lt 2 -or $bytes[0] -ne 0x30) {
        throw "Structure DER SAN invalide : séquence externe absente."
    }

    $index = 1
    $lengthByte = [int]$bytes[$index]
    $index++
    if (($lengthByte -band 0x80) -eq 0) {
        $sequenceLength = $lengthByte
    }
    else {
        $lengthOctets = $lengthByte -band 0x7F
        if ($lengthOctets -eq 0 -or $lengthOctets -gt 4 -or ($index + $lengthOctets) -gt $bytes.Length) {
            throw "Longueur DER de la séquence SAN invalide."
        }
        $sequenceLength = 0
        for ($n = 0; $n -lt $lengthOctets; $n++) {
            $sequenceLength = ($sequenceLength * 256) + [int]$bytes[$index]
            $index++
        }
    }

    $sequenceEnd = $index + $sequenceLength
    if ($sequenceEnd -ne $bytes.Length) { throw "Longueur DER de la séquence SAN incohérente." }

    $addresses = New-Object System.Collections.Generic.List[string]
    while ($index -lt $sequenceEnd) {
        $tag = $bytes[$index]
        $index++
        if ($index -ge $sequenceEnd) { throw "Extension SAN DER tronquée." }

        $lengthByte = [int]$bytes[$index]
        $index++
        if (($lengthByte -band 0x80) -eq 0) {
            $length = $lengthByte
        }
        else {
            $lengthOctets = $lengthByte -band 0x7F
            if ($lengthOctets -eq 0 -or $lengthOctets -gt 4 -or ($index + $lengthOctets) -gt $sequenceEnd) {
                throw "Longueur DER SAN invalide."
            }
            $length = 0
            for ($n = 0; $n -lt $lengthOctets; $n++) {
                $length = ($length * 256) + [int]$bytes[$index]
                $index++
            }
        }

        if (($index + $length) -gt $sequenceEnd) { throw "Valeur DER SAN tronquée." }
        if ($tag -eq 0x87) {
            if ($length -ne 4 -and $length -ne 16) { throw "Adresse IP SAN de longueur invalide." }
            $ipBytes = New-Object byte[] $length
            [Array]::Copy($bytes, $index, $ipBytes, 0, $length)
            $addresses.Add(([System.Net.IPAddress]::new($ipBytes)).ToString())
        }
        $index += $length
    }

    return @($addresses)
}

function Test-CertificateDnsName {
    param(
        [string[]]$DnsNames,
        [string]$HostName
    )

    foreach ($dnsName in $DnsNames) {
        $candidate = $dnsName.TrimEnd(".").ToLowerInvariant()
        $hostValue = $HostName.TrimEnd(".").ToLowerInvariant()
        if ($candidate -eq $hostValue) { return $true }

        if ($candidate.StartsWith("*.") -and
            $hostValue.EndsWith($candidate.Substring(1)) -and
            $hostValue.Split(".").Count -eq $candidate.Split(".").Count) {
            return $true
        }
    }
    return $false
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
    $originIp = $null
    if ([System.Net.IPAddress]::TryParse($origin.Host, [ref]$originIp)) {
        if ([System.Net.IPAddress]::IsLoopback($originIp)) {
            if (-not $isSimulation) { throw "Une origine loopback n'est pas admise en production." }
            Add-ReadinessCheck "Origine HTTPS" "WARN" $true "Origine loopback autorisée uniquement pour la simulation : $PublicOrigin"
            Add-ReadinessCheck "Résolution DNS" "WARN" $requiredForThisRun "Sans objet en simulation locale."
        }
        else {
            $b = [byte[]]$originIp.GetAddressBytes()
            $privateIp = $originIp.AddressFamily -eq [System.Net.Sockets.AddressFamily]::InterNetwork -and (($b[0] -eq 10) -or ($b[0] -eq 172 -and $b[1] -ge 16 -and $b[1] -le 31) -or ($b[0] -eq 192 -and $b[1] -eq 168))
            if (-not $privateIp) { throw "L'origine doit utiliser une adresse IPv4 privée du réseau local." }
            Add-ReadinessCheck "Origine HTTPS" "PASS" $true "Adresse IPv4 privée : $($originIp.IPAddressToString)"
            Add-ReadinessCheck "Résolution DNS" "PASS" $true "Sans objet : origine IP littérale."
        }
    }
    elseif ($origin.Host -eq "localhost") {
        if (-not $isSimulation) { throw "Une origine loopback n'est pas admise en production." }
        Add-ReadinessCheck "Origine HTTPS" "WARN" $true "Origine loopback autorisée uniquement pour la simulation : $PublicOrigin"
        Add-ReadinessCheck "Résolution DNS" "WARN" $requiredForThisRun "Sans objet en simulation locale."
    }
    else {
        if ([uri]::CheckHostName($origin.DnsSafeHost) -ne [UriHostNameType]::Dns) { throw "L'origine doit utiliser un nom DNS ou une adresse IPv4 privée." }
        Add-ReadinessCheck "Origine HTTPS" "PASS" $true $origin.AbsoluteUri
        try {
            $addresses = [System.Net.Dns]::GetHostAddresses($origin.DnsSafeHost)
            if (-not $addresses -or $addresses.Count -eq 0) { throw "Aucune adresse IP retournée." }
            Add-ReadinessCheck "Résolution DNS" "PASS" $requiredForThisRun (($addresses | ForEach-Object { $_.IPAddressToString }) -join ", ")
        }
        catch {
            Add-ReadinessCheck "Résolution DNS" "FAIL" $requiredForThisRun $_.Exception.Message
        }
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

    # Start-PlanningGenieServer.ps1 deliberately overrides the appsettings
    # certificate path with this install-root security path through Kestrel's
    # environment configuration. Validate that effective runtime target.
    $installRoot = Split-Path -Parent $gatewayRoot
    $expectedCertificatePath = [System.IO.Path]::GetFullPath((Join-Path $installRoot "security\gateway.pfx"))
    $providedCertificatePath = [System.IO.Path]::GetFullPath((Resolve-LocalPath $CertificatePath))
    if (-not [string]::Equals($providedCertificatePath, $expectedCertificatePath, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "CertificatePath doit désigner le certificat réellement utilisé au démarrage : $expectedCertificatePath. Valeur fournie : $providedCertificatePath"
    }

    $startScript = Join-Path $PSScriptRoot "Start-PlanningGenieServer.ps1"
    if (-not (Test-Path -LiteralPath $startScript -PathType Leaf)) {
        throw "Script de démarrage absent : $startScript"
    }
    $startScriptContent = Get-Content -LiteralPath $startScript -Raw
    if ($startScriptContent -notmatch '(?m)\$env:Kestrel__Endpoints__Https__Certificate__Path\s*=\s*\$certificate') {
        throw "Le script de démarrage ne force pas le chemin Kestrel vers security\gateway.pfx."
    }

    Add-ReadinessCheck "Passerelle .NET autonome" "PASS" $true "$gatewayExe ; YARP limité à 127.0.0.1:8000 ; certificat Kestrel forcé vers security\gateway.pfx (appsettings=$certificateConfiguredPath)"
}
catch {
    Add-ReadinessCheck "Passerelle .NET autonome" "FAIL" $true $_.Exception.Message
}

try {
    $certificate = Resolve-LocalPath $CertificatePath
    if (-not (Test-Path -LiteralPath $certificate -PathType Leaf)) {
        throw "Fichier de certificat absent : $certificate"
    }

    $passwordVariable = "Kestrel__Endpoints__Https__Certificate__Password"
    $pfxPassword = [Environment]::GetEnvironmentVariable($passwordVariable, "Process")
    $certificateCollection = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2Collection
    $certificateFlags = [System.Security.Cryptography.X509Certificates.X509KeyStorageFlags]::EphemeralKeySet

    try {
        if ([string]::IsNullOrEmpty($pfxPassword)) {
            $certificateCollection.Import($certificate, "", $certificateFlags)
        }
        else {
            $certificateCollection.Import($certificate, $pfxPassword, $certificateFlags)
        }
    }
    catch {
        throw "Impossible de charger le PFX. Vérifiez le fichier et la variable protégée $passwordVariable. Le mot de passe n'est jamais inscrit dans le rapport."
    }

    try {
        if ($certificateCollection.Count -ne 1) {
            throw "Le PFX doit contenir exactement un certificat ; nombre détecté=$($certificateCollection.Count)."
        }

        $serverCertificate = $certificateCollection[0]
        if (-not $serverCertificate.HasPrivateKey) {
            throw "Le certificat HTTPS ne possède pas de clé privée."
        }

        $nowUtc = [DateTime]::UtcNow
        if ($nowUtc -lt $serverCertificate.NotBefore.ToUniversalTime() -or
            $nowUtc -gt $serverCertificate.NotAfter.ToUniversalTime()) {
            throw "Le certificat HTTPS n'est pas dans sa période de validité."
        }

        $ekuExtension = $serverCertificate.Extensions |
            Where-Object { $_.Oid.Value -eq "2.5.29.37" } |
            Select-Object -First 1
        if (-not $ekuExtension) {
            throw "L'extension EKU est absente ; l'usage serveur TLS ne peut pas être confirmé."
        }
        $enhancedKeyUsage = [System.Security.Cryptography.X509Certificates.X509EnhancedKeyUsageExtension]$ekuExtension
        $serverAuthPresent = @($enhancedKeyUsage.EnhancedKeyUsages |
            Where-Object { $_.Value -eq "1.3.6.1.5.5.7.3.1" }).Count -gt 0
        if (-not $serverAuthPresent) {
            throw "L'EKU Server Authentication (1.3.6.1.5.5.7.3.1) est absente."
        }

        $dnsNames = @(Get-CertificateDnsNames -Certificate $serverCertificate)
        $ipNames = @(Get-CertificateIpAddresses -Certificate $serverCertificate)
        $originCertificateIp = $null
        if (-not $origin) { throw "Origine HTTPS non valide ; impossible de vérifier le SAN." }
        if ([System.Net.IPAddress]::TryParse($origin.Host, [ref]$originCertificateIp)) {
            if ($ipNames -notcontains $originCertificateIp.ToString()) {
                throw "Le SAN IP du certificat ne correspond pas à l'adresse de PublicOrigin ($($originCertificateIp.ToString())). SAN IP détectés : $($ipNames -join ', ')."
            }
        }
        elseif (-not (Test-CertificateDnsName -DnsNames $dnsNames -HostName $origin.DnsSafeHost)) {
            throw "Le SAN DNS du certificat ne correspond pas à l'hôte de PublicOrigin ($($origin.DnsSafeHost)). SAN DNS détectés : $($dnsNames -join ', ')."
        }

        $chain = New-Object System.Security.Cryptography.X509Certificates.X509Chain
        try {
            $chainOk = $chain.Build($serverCertificate)
            $chainDetails = (($chain.ChainStatus | ForEach-Object {
                "$($_.Status): $($_.StatusInformation.Trim())"
            }) -join "; ")
        }
        finally {
            $chain.Dispose()
        }

        if (-not $chainOk) {
            if ($isSimulation) {
                Add-ReadinessCheck "Chaîne de confiance du certificat" "WARN" $true "Chaîne non approuvée en simulation : $chainDetails"
            }
            else {
                throw "La chaîne du certificat n'est pas approuvée : $chainDetails"
            }
        }
        else {
            Add-ReadinessCheck "Chaîne de confiance du certificat" "PASS" $true "Chaîne approuvée par le magasin de certificats de la machine."
        }

        if ([string]::IsNullOrEmpty($pfxPassword)) {
            if ($isSimulation) {
                Add-ReadinessCheck "Protection du PFX" "WARN" $true "PFX chargé sans mot de passe ; acceptable uniquement pour la recette locale, pas pour la production."
            }
            else {
                throw "Le PFX de production doit être protégé par un mot de passe fourni via $passwordVariable."
            }
        }
        else {
            Add-ReadinessCheck "Protection du PFX" "PASS" $true "PFX chargé via variable d'environnement protégée ; valeur non journalisée."
        }

        $certificateSummary = "PFX chargé ; clé privée présente ; EKU serveur OK ; SAN DNS=$($dnsNames -join ', '), SAN IP=$($ipNames -join ', ') ; validité $($serverCertificate.NotBefore.ToString('o')) à $($serverCertificate.NotAfter.ToString('o'))."
        Add-ReadinessCheck "Certificat HTTPS" "PASS" $true $certificateSummary
    }
    finally {
        $certificateCollection.Dispose()
        $pfxPassword = $null
    }
}
catch {
    Add-ReadinessCheck "Certificat HTTPS" "FAIL" $true $_.Exception.Message
}

# 4. SQLite first-start bootstrap and writable local NTFS directories.
function Test-PlanningGenieDirectoryWriteAccess {
    param([Parameter(Mandatory = $true)][string]$Path)
    if (-not (Test-Path -LiteralPath $Path -PathType Container)) {
        throw "Répertoire absent : $Path. Exécutez Initialize-PlanningGenieInstallRoot.ps1 -Apply avant ce contrôle."
    }
    $probe = Join-Path $Path (".planninggenie-write-test-{0}.tmp" -f [guid]::NewGuid().ToString("N"))
    try {
        $stream = [System.IO.File]::Open($probe, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
        $stream.Dispose()
    }
    finally {
        if (Test-Path -LiteralPath $probe -PathType Leaf) {
            Remove-Item -LiteralPath $probe -Force -ErrorAction Stop
        }
    }
}

try {
    $database = Resolve-LocalPath $DatabasePath
    if ($database.StartsWith('\\')) { throw "La base SQLite ne doit pas être située sur un partage UNC/SMB." }
    $databaseDirectory = Split-Path -Parent $database
    if (-not (Test-Path -LiteralPath $databaseDirectory -PathType Container)) {
        throw "Répertoire de données absent : $databaseDirectory"
    }
    $driveRoot = [System.IO.Path]::GetPathRoot($database)
    $driveLetter = $driveRoot.TrimEnd("\").TrimEnd(":")
    $logicalDisk = Get-CimInstance -ClassName Win32_LogicalDisk -Filter "DeviceID='$($driveLetter):'"
    if (-not $logicalDisk -or [int]$logicalDisk.DriveType -ne 3 -or $logicalDisk.FileSystem -ne "NTFS") {
        throw "La base doit être sur un disque fixe local NTFS. Détecté : $($logicalDisk.FileSystem), type=$($logicalDisk.DriveType)"
    }

    $initializer = Join-Path $appRoot "SQL\initialize_database.py"
    $schema = Join-Path $appRoot "SQL\BDD.sql"
    $migrationEngine = Join-Path $appRoot "SQL\migrate.py"
    foreach ($requiredDatabaseFile in @($initializer, $schema, $migrationEngine)) {
        if (-not (Test-Path -LiteralPath $requiredDatabaseFile -PathType Leaf)) {
            throw "Fichier requis pour l'initialisation SQLite absent : $requiredDatabaseFile"
        }
    }

    if (Test-Path -LiteralPath $database -PathType Leaf) {
        Add-ReadinessCheck "Base SQLite locale" "PASS" $true "$database ; base présente sur disque fixe NTFS."
    }
    else {
        Add-ReadinessCheck "Base SQLite locale" "PASS" $true "Base absente ; elle sera créée et migrée au premier démarrage par initialize_database.py."
    }

    $installRoot = Split-Path -Parent $databaseDirectory
    foreach ($directory in @(
        @{ Name = "Écriture du répertoire data"; Path = $databaseDirectory },
        @{ Name = "Écriture du répertoire backups"; Path = (Join-Path $installRoot "backups") },
        @{ Name = "Écriture du répertoire logs"; Path = (Join-Path $installRoot "logs") }
    )) {
        try {
            Test-PlanningGenieDirectoryWriteAccess -Path $directory.Path
            Add-ReadinessCheck $directory.Name "PASS" $true "Création et suppression temporaires validées pour l'identité Windows courante dans $($directory.Path)."
        }
        catch {
            Add-ReadinessCheck $directory.Name "FAIL" $true $_.Exception.Message
        }
    }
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
