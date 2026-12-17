[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$InstallRoot,
    [Parameter(Mandatory = $true)][string]$PublicOrigin,
    [string]$SecretsPath,
    [string]$OperatorGroup,
    [ValidateRange(1, 65535)][int]$PublicPort = 8443,
    [ValidateRange(1, 65535)][int]$BackendPort = 8000,
    [ValidateRange(5, 300)][int]$StartupTimeoutSeconds = 45,
    [string]$ListenAddress = "0.0.0.0"
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

function Assert-PlanningGenieSecretsAcl {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][System.Security.Principal.SecurityIdentifier]$CurrentUserSid
    )

    $acl = Get-Acl -Path $Path -ErrorAction Stop
    if (-not $acl.AreAccessRulesProtected) {
        throw "Le fichier de secrets hérite encore des permissions du dossier parent. Régénérez-le avec Set-PlanningGenieSecrets.ps1."
    }

    $allowed = @($CurrentUserSid.Value, "S-1-5-18", "S-1-5-32-544")
    $seen = @{}
    $rules = $acl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier])
    foreach ($rule in $rules) {
        $sid = $rule.IdentityReference.Value
        if ($sid -notin $allowed) {
            throw "ACL du fichier de secrets non conforme : identité non autorisée $sid."
        }
        if ($rule.AccessControlType -ne [System.Security.AccessControl.AccessControlType]::Allow) {
            throw "ACL du fichier de secrets non conforme : règle de refus inattendue pour $sid."
        }
        if (($rule.FileSystemRights -band [System.Security.AccessControl.FileSystemRights]::FullControl) -ne [System.Security.AccessControl.FileSystemRights]::FullControl) {
            throw "ACL du fichier de secrets non conforme : FullControl est requis pour $sid."
        }
        $seen[$sid] = $true
    }

    foreach ($sid in $allowed) {
        if (-not $seen.ContainsKey($sid)) {
            throw "ACL du fichier de secrets incomplète : autorisation FullControl absente pour $sid."
        }
    }
}


function Assert-PlanningGenieProtectedDirectoryAcl {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$ProvisionerSid,
        [Parameter(Mandatory = $true)][string]$OperatorSid
    )

    $acl = Get-Acl -Path $Path -ErrorAction Stop
    if (-not $acl.AreAccessRulesProtected) {
        throw "La DACL du répertoire doit être protégée contre l'héritage : $Path"
    }

    $full = [int][System.Security.AccessControl.FileSystemRights]::FullControl
    $readExecute = [int][System.Security.AccessControl.FileSystemRights]::ReadAndExecute
    $sync = [int][System.Security.AccessControl.FileSystemRights]::Synchronize
    $writeMask = [int](
        [System.Security.AccessControl.FileSystemRights]::WriteData -bor
        [System.Security.AccessControl.FileSystemRights]::AppendData -bor
        [System.Security.AccessControl.FileSystemRights]::WriteAttributes -bor
        [System.Security.AccessControl.FileSystemRights]::WriteExtendedAttributes -bor
        [System.Security.AccessControl.FileSystemRights]::Delete -bor
        [System.Security.AccessControl.FileSystemRights]::DeleteSubdirectoriesAndFiles -bor
        [System.Security.AccessControl.FileSystemRights]::ChangePermissions -bor
        [System.Security.AccessControl.FileSystemRights]::TakeOwnership
    )
    $expected = @{
        $ProvisionerSid = $full
        "S-1-5-18" = $full
        "S-1-5-32-544" = $full
        $OperatorSid = ($readExecute -bor $sync)
    }
    $seen = @{}
    $rules = $acl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier])
    foreach ($rule in $rules) {
        $sid = $rule.IdentityReference.Value
        if (-not $expected.ContainsKey($sid)) {
            throw "Identité inattendue dans la DACL du répertoire $Path : $sid"
        }
        if ($rule.AccessControlType -ne [System.Security.AccessControl.AccessControlType]::Allow) {
            throw "Règle Deny inattendue dans la DACL du répertoire $Path : $sid"
        }
        $actual = [int]$rule.FileSystemRights
        $required = [int]$expected[$sid]
        if (($actual -band $required) -ne $required) {
            throw "Droits insuffisants dans la DACL du répertoire $Path pour $sid."
        }
        if ($sid -eq $OperatorSid -and ($actual -band $writeMask) -ne 0) {
            throw "Le groupe opérateur peut modifier ou supprimer du contenu dans $Path."
        }
        $seen[$sid] = $true
    }
    foreach ($sid in $expected.Keys) {
        if (-not $seen.ContainsKey($sid)) {
            throw "Entrée ACL obligatoire absente du répertoire $Path : $sid"
        }
    }

    $ownerSid = ([System.Security.Principal.NTAccount]::new($acl.Owner)).Translate([System.Security.Principal.SecurityIdentifier]).Value
    if ($ownerSid -ne $ProvisionerSid -and $ownerSid -ne "S-1-5-32-544") {
        throw "Propriétaire inattendu pour le répertoire $Path : $($acl.Owner)"
    }
}

function Assert-PlanningGenieInstallPathAcl {
    param(
        [Parameter(Mandatory = $true)][string]$InstallRoot,
        [Parameter(Mandatory = $true)][string]$ProvisionerSid,
        [Parameter(Mandatory = $true)][string]$OperatorSid
    )

    $parent = Split-Path -Parent $InstallRoot
    if ([string]::IsNullOrWhiteSpace($parent) -or $parent -eq $InstallRoot) {
        throw "InstallRoot doit être placé dans un répertoire parent dédié et contrôlable."
    }
    Assert-PlanningGenieProtectedDirectoryAcl -Path $parent -ProvisionerSid $ProvisionerSid -OperatorSid $OperatorSid
    Assert-PlanningGenieProtectedDirectoryAcl -Path $InstallRoot -ProvisionerSid $ProvisionerSid -OperatorSid $OperatorSid
}

function Get-SecureStringPlainText {
    param([Parameter(Mandatory = $true)][Security.SecureString]$Value)
    $pointer = [IntPtr]::Zero
    try {
        $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($Value)
        return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
    }
    finally {
        if ($pointer -ne [IntPtr]::Zero) {
            [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
        }
    }
}

function Test-TcpPortAvailable {
    param([System.Net.IPAddress]$Address, [int]$Port)
    $listener = New-Object System.Net.Sockets.TcpListener($Address, $Port)
    try {
        $listener.Start()
        return $true
    }
    finally {
        $listener.Stop()
    }
}

# Last failure is retained so a startup timeout reports the actual network/TLS error.
$script:PlanningGenieLastEndpointError = $null

function Test-HttpEndpoint {
    param([string]$Url)

    # Windows PowerShell 5.1 on .NET Framework may not preload System.Net.Http.
    # Load it explicitly before resolving HttpClientHandler/HttpClient types.
    Add-Type -AssemblyName System.Net.Http -ErrorAction Stop
    $handler = [System.Net.Http.HttpClientHandler]::new()
    $handler.UseProxy = $false
    $client = [System.Net.Http.HttpClient]::new($handler)
    # Hostname resolution on Windows can try several IPv6/IPv4 addresses.
    # Three seconds was too aggressive for the first HTTPS handshake.
    $client.Timeout = [TimeSpan]::FromSeconds(10)
    try {
        $response = $client.GetAsync($Url).GetAwaiter().GetResult()
        try {
            $script:PlanningGenieLastEndpointError = "HTTP $([int]$response.StatusCode)"
            return [int]$response.StatusCode -eq 200
        }
        finally {
            $response.Dispose()
        }
    }
    catch {
        $script:PlanningGenieLastEndpointError = $_.Exception.GetBaseException().Message
        return $false
    }
    finally {
        $client.Dispose()
        $handler.Dispose()
    }
}

function Wait-ForEndpoint {
    param(
        [string]$Url,
        [System.Diagnostics.Process]$Process,
        [string]$Component,
        [int]$TimeoutSeconds
    )
    $deadline = [DateTime]::UtcNow.AddSeconds($TimeoutSeconds)
    $script:PlanningGenieLastEndpointError = "Aucune tentative effectuée."
    do {
        $Process.Refresh()
        if ($Process.HasExited) {
            throw "$Component s'est arrêté pendant son démarrage (code $($Process.ExitCode))."
        }
        if (Test-HttpEndpoint -Url $Url) {
            return
        }
        Start-Sleep -Milliseconds 750
    } while ([DateTime]::UtcNow -lt $deadline)
    throw "$Component n'a pas répondu HTTP 200 dans le délai de $TimeoutSeconds secondes : $Url. Dernière réponse/erreur : $script:PlanningGenieLastEndpointError"
}

function Stop-OwnedProcess {
    param([System.Diagnostics.Process]$Process, [string]$Name)
    if ($null -eq $Process) { return $true }

    $processId = $Process.Id
    try {
        $Process.Refresh()
        if (-not $Process.HasExited) {
            Write-Output "Arrêt de $Name (PID $processId)..."
            # These are child processes created by this orchestrator under the
            # current account. They have no interactive window to close.
            try {
                $Process.Kill()
            }
            catch {
                Write-Warning "Kill() de $Name (PID $processId) : $($_.Exception.GetBaseException().Message)"
            }

            try {
                if (-not $Process.WaitForExit(10000)) {
                    Write-Warning "$Name (PID $processId) ne s'est pas arrêté après Kill(); tentative Stop-Process."
                    Stop-Process -Id $processId -Force -ErrorAction Stop
                    [void]$Process.WaitForExit(10000)
                }
            }
            catch {
                Write-Warning "Arrêt direct de $Name (PID $processId) : $($_.Exception.GetBaseException().Message)"
                try {
                    Stop-Process -Id $processId -Force -ErrorAction Stop
                    [void]$Process.WaitForExit(10000)
                }
                catch {
                    Write-Warning "Stop-Process de $Name (PID $processId) : $($_.Exception.GetBaseException().Message)"
                }
            }
        }

        $Process.Refresh()
        if ($Process.HasExited) {
            Write-Output "$Name arrêté (PID $processId)."
            return $true
        }

        Write-Warning "$Name est toujours actif (PID $processId)."
        return $false
    }
    catch {
        Write-Warning "Vérification/arrêt de $Name (PID $processId) : $($_.Exception.GetBaseException().Message)"
        return $false
    }
}
if ($env:OS -ne "Windows_NT") {
    throw "L'orchestrateur PlanningGénie cible Windows Server."
}
if ($ListenAddress -ne "0.0.0.0") {
    throw "La première version de l'orchestrateur écoute sur toutes les interfaces IPv4 (0.0.0.0) uniquement."
}

$root = (Resolve-Path -LiteralPath $InstallRoot -ErrorAction Stop).Path
if ($root.StartsWith("\\")) {
    throw "InstallRoot doit être situé sur un disque local, pas sur un partage UNC/SMB."
}
if ([string]::IsNullOrWhiteSpace($SecretsPath)) {
    $machineSecretsPath = Join-Path $root "security\secrets.machine.dpapi.json"
    $legacySecretsPath = Join-Path $root "config\secrets.dpapi.json"
    if (Test-Path -LiteralPath $machineSecretsPath -PathType Leaf) {
        $SecretsPath = $machineSecretsPath
    }
    else {
        $SecretsPath = $legacySecretsPath
    }
}
elseif (-not [System.IO.Path]::IsPathRooted($SecretsPath)) {
    $SecretsPath = Join-Path $root $SecretsPath
}
$SecretsPath = [System.IO.Path]::GetFullPath($SecretsPath)

try { $origin = [uri]$PublicOrigin } catch { throw "PublicOrigin n'est pas une URL valide." }
if (-not $origin.IsAbsoluteUri -or
    $origin.Scheme -ne "https" -or
    $origin.UserInfo -or
    $origin.Query -or
    $origin.Fragment -or
    $origin.AbsolutePath -ne "/" -or
    $origin.Port -ne $PublicPort) {
    throw "PublicOrigin doit être une origine HTTPS à la racine, avec le port -PublicPort."
}
$originIp = $null
if ([System.Net.IPAddress]::TryParse($origin.Host, [ref]$originIp)) {
    $b = [byte[]]$originIp.GetAddressBytes()
    $privateIp = $originIp.AddressFamily -eq [System.Net.Sockets.AddressFamily]::InterNetwork -and (($b[0] -eq 10) -or ($b[0] -eq 172 -and $b[1] -ge 16 -and $b[1] -le 31) -or ($b[0] -eq 192 -and $b[1] -eq 168))
    if (-not $privateIp) { throw "PublicOrigin doit utiliser une adresse IPv4 privée du réseau local." }
}
elseif ([uri]::CheckHostName($origin.DnsSafeHost) -ne [UriHostNameType]::Dns -or $origin.DnsSafeHost -eq "localhost") {
    throw "PublicOrigin doit utiliser un nom DNS réseau ou une adresse IPv4 privée, pas localhost."
}

$appRoot = Join-Path $root "app"
$pythonExe = Join-Path $root "runtime\python\python.exe"
$database = Join-Path $root "data\fichier.sqlite"
$gatewayRoot = Join-Path $root "gateway"
$gatewayExe = Join-Path $gatewayRoot "PlanningGenie.Gateway.exe"
$gatewaySettings = Join-Path $gatewayRoot "appsettings.json"
$certificate = Join-Path $root "security\gateway.pfx"
$logs = Join-Path $root "logs"

foreach ($requiredFile in @(
    (Join-Path $appRoot "app.py"),
    (Join-Path $appRoot "auth\hmac_identity_provider.py"),
    $pythonExe,
    (Join-Path $appRoot "SQL\initialize_database.py"),
    (Join-Path $appRoot "SQL\BDD.sql"),
    (Join-Path $appRoot "SQL\migrate.py"),
    $gatewayExe,
    $gatewaySettings,
    $certificate,
    $SecretsPath
)) {
    if (-not (Test-Path -LiteralPath $requiredFile -PathType Leaf)) {
        throw "Fichier obligatoire absent : $requiredFile"
    }
}

$databaseInitializer = Join-Path $appRoot "SQL\initialize_database.py"
$databaseSchema = Join-Path $appRoot "SQL\BDD.sql"
Write-Output "Vérification et préparation de la base SQLite : $database"
$databaseOutput = & $pythonExe $databaseInitializer --db $database --schema $databaseSchema --backup-dir (Join-Path $root "backups") 2>&1
$databaseExitCode = $LASTEXITCODE
$databaseOutput | ForEach-Object { Write-Output $_ }
if ($databaseExitCode -ne 0) {
    throw "La base PlanningGénie n'est pas prête. Arrêt avant le démarrage de FastAPI et de la Gateway."
}
if (-not (Test-Path -LiteralPath $database -PathType Leaf)) {
    throw "L'initialiseur a terminé sans créer la base attendue : $database"
}

$gatewayConfig = Get-Content -LiteralPath $gatewaySettings -Raw | ConvertFrom-Json
$backendAddress = [string]$gatewayConfig.ReverseProxy.Clusters.fastapi.Destinations.local.Address
if ($backendAddress -ne "http://127.0.0.1:8000/") {
    throw "YARP doit cibler exclusivement http://127.0.0.1:8000/. Valeur détectée : $backendAddress"
}
if ($BackendPort -ne 8000) {
    throw "Le port backend doit rester 8000 tant que la destination YARP n'est pas paramétrable dans la configuration."
}
if ($PublicPort -eq $BackendPort) {
    throw "Les ports public et backend doivent être différents."
}
if (-not (Test-TcpPortAvailable -Address ([System.Net.IPAddress]::Loopback) -Port $BackendPort)) {
    throw "Le port backend 127.0.0.1:$BackendPort est déjà utilisé."
}
if (-not (Test-TcpPortAvailable -Address ([System.Net.IPAddress]::Any) -Port $PublicPort)) {
    throw "Le port public $PublicPort est déjà utilisé ou ne peut pas être réservé."
}

$currentUserSid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
$secretDocument = Get-Content -LiteralPath $SecretsPath -Raw | ConvertFrom-Json
$currentIdentity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$hmacKey = $null
$pfxPassword = $null

if ([int]$secretDocument.schemaVersion -eq 1 -and [string]$secretDocument.protection -eq "DPAPI-CurrentUser") {
    # Backward-compatible path: existing CurrentUser secrets remain unchanged.
    Assert-PlanningGenieSecretsAcl -Path $SecretsPath -CurrentUserSid $currentUserSid
    if ([string]$secretDocument.createdFor -ne $currentIdentity) {
        throw "Les secrets DPAPI ont été créés pour '$($secretDocument.createdFor)' mais le processus tourne sous '$currentIdentity'."
    }
    $keySecure = $null
    $pfxSecure = $null
    try {
        $keySecure = ConvertTo-SecureString -String ([string]$secretDocument.identityHmacKey)
        $pfxSecure = ConvertTo-SecureString -String ([string]$secretDocument.pfxPassword)
        $hmacKey = Get-SecureStringPlainText -Value $keySecure
        $pfxPassword = Get-SecureStringPlainText -Value $pfxSecure
    }
    catch {
        throw "Impossible de déchiffrer les secrets DPAPI CurrentUser. $($_.Exception.Message)"
    }
    finally {
        if ($null -ne $keySecure) { $keySecure.Dispose() }
        if ($null -ne $pfxSecure) { $pfxSecure.Dispose() }
        $secretDocument = $null
    }
}
elseif ([int]$secretDocument.schemaVersion -eq 2 -and [string]$secretDocument.protection -eq "DPAPI-LocalMachine") {
    if ([string]::IsNullOrWhiteSpace($OperatorGroup)) { $OperatorGroup = [string]$secretDocument.operatorGroup }
    $wellKnownGroups = @{
        "BUILTIN\Users" = "S-1-5-32-545"
        "BUILTIN\Utilisateurs" = "S-1-5-32-545"
        "BUILTIN\Administrators" = "S-1-5-32-544"
        "BUILTIN\Administrateurs" = "S-1-5-32-544"
    }
    $wellKnownSid = $null
    foreach ($name in $wellKnownGroups.Keys) {
        if ([string]::Equals($OperatorGroup, $name, [System.StringComparison]::OrdinalIgnoreCase)) {
            $wellKnownSid = $wellKnownGroups[$name]
            break
        }
    }
    try {
        if ($wellKnownSid) {
            $configuredGroupSid = [System.Security.Principal.SecurityIdentifier]::new($wellKnownSid)
        }
        else {
            $configuredGroupSid = ([System.Security.Principal.NTAccount]::new($OperatorGroup)).Translate([System.Security.Principal.SecurityIdentifier])
        }
    }
    catch {
        throw "Impossible de résoudre le groupe opérateur '$OperatorGroup' en SID. $($_.Exception.GetBaseException().Message)"
    }
    if ($configuredGroupSid.Value -ne [string]$secretDocument.operatorGroupSid) {
        throw "Le SID du groupe opérateur fourni ne correspond pas au SID enregistré dans les secrets."
    }
    $principal = New-Object System.Security.Principal.WindowsPrincipal([System.Security.Principal.WindowsIdentity]::GetCurrent())
    if (-not $principal.IsInRole($configuredGroupSid)) {
        throw "Le compte '$currentIdentity' n'appartient pas au groupe opérateur '$OperatorGroup'."
    }

    $provisionerSid = [string]$secretDocument.provisionerSid
    Assert-PlanningGenieInstallPathAcl -InstallRoot $root -ProvisionerSid $provisionerSid -OperatorSid $configuredGroupSid.Value
    $allowed = @(
        @{ Sid = $provisionerSid; Rights = [System.Security.AccessControl.FileSystemRights]::FullControl },
        @{ Sid = "S-1-5-18"; Rights = [System.Security.AccessControl.FileSystemRights]::FullControl },
        @{ Sid = "S-1-5-32-544"; Rights = [System.Security.AccessControl.FileSystemRights]::FullControl },
        @{ Sid = $configuredGroupSid.Value; Rights = [System.Security.AccessControl.FileSystemRights]::Read }
    )
    $fileAcl = Get-Acl -Path $SecretsPath -ErrorAction Stop
    if (-not $fileAcl.AreAccessRulesProtected) { throw "La DACL du fichier de secrets machine doit être protégée contre l'héritage." }
    $actualRules = $fileAcl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier])
    $seen = @{}
    foreach ($rule in $actualRules) {
        $sid = $rule.IdentityReference.Value
        $expected = @($allowed | Where-Object { $_.Sid -eq $sid })
        if ($expected.Count -ne 1 -or $rule.AccessControlType -ne [System.Security.AccessControl.AccessControlType]::Allow) {
            throw "DACL du fichier de secrets machine non conforme : identité ou règle inattendue ($sid)."
        }
        $required = [int]$expected[0].Rights
        if (([int]$rule.FileSystemRights -band $required) -ne $required) {
            throw "DACL du fichier de secrets machine insuffisante pour $sid."
        }
        if ($sid -eq $configuredGroupSid.Value) {
            $operatorWriteMask = [int](
                [System.Security.AccessControl.FileSystemRights]::WriteData -bor
                [System.Security.AccessControl.FileSystemRights]::AppendData -bor
                [System.Security.AccessControl.FileSystemRights]::WriteAttributes -bor
                [System.Security.AccessControl.FileSystemRights]::WriteExtendedAttributes -bor
                [System.Security.AccessControl.FileSystemRights]::Delete -bor
                [System.Security.AccessControl.FileSystemRights]::DeleteSubdirectoriesAndFiles -bor
                [System.Security.AccessControl.FileSystemRights]::ChangePermissions -bor
                [System.Security.AccessControl.FileSystemRights]::TakeOwnership
            )
            if (([int]$rule.FileSystemRights -band $operatorWriteMask) -ne 0) {
                throw "DACL du fichier de secrets machine trop permissive pour le groupe opérateur $sid."
            }
        }
        $seen[$sid] = $true
    }
    foreach ($entry in $allowed) {
        if (-not $seen.ContainsKey($entry.Sid)) { throw "DACL du fichier de secrets machine incomplète pour $($entry.Sid)." }
    }

    $securityDirectory = Split-Path -Parent $SecretsPath
    $directoryAcl = Get-Acl -Path $securityDirectory -ErrorAction Stop
    if (-not $directoryAcl.AreAccessRulesProtected) { throw "La DACL du dossier des secrets machine doit être protégée contre l'héritage." }
    $directoryRules = $directoryAcl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier])
    $directoryAllowed = @(
        @{ Sid = $provisionerSid; Rights = [System.Security.AccessControl.FileSystemRights]::FullControl },
        @{ Sid = "S-1-5-18"; Rights = [System.Security.AccessControl.FileSystemRights]::FullControl },
        @{ Sid = "S-1-5-32-544"; Rights = [System.Security.AccessControl.FileSystemRights]::FullControl },
        @{ Sid = $configuredGroupSid.Value; Rights = [System.Security.AccessControl.FileSystemRights]::ReadAndExecute }
    )
    $directorySeen = @{}
    foreach ($rule in $directoryRules) {
        $sid = $rule.IdentityReference.Value
        $expected = @($directoryAllowed | Where-Object { $_.Sid -eq $sid })
        if ($expected.Count -ne 1 -or $rule.AccessControlType -ne [System.Security.AccessControl.AccessControlType]::Allow) {
            throw "DACL du dossier des secrets machine non conforme : identité ou règle inattendue ($sid)."
        }
        $required = [int]$expected[0].Rights
        if (([int]$rule.FileSystemRights -band $required) -ne $required) {
            throw "DACL du dossier des secrets machine insuffisante pour $sid."
        }
        if ($sid -eq $configuredGroupSid.Value) {
            $operatorWriteMask = [int](
                [System.Security.AccessControl.FileSystemRights]::WriteData -bor
                [System.Security.AccessControl.FileSystemRights]::AppendData -bor
                [System.Security.AccessControl.FileSystemRights]::WriteAttributes -bor
                [System.Security.AccessControl.FileSystemRights]::WriteExtendedAttributes -bor
                [System.Security.AccessControl.FileSystemRights]::Delete -bor
                [System.Security.AccessControl.FileSystemRights]::DeleteSubdirectoriesAndFiles -bor
                [System.Security.AccessControl.FileSystemRights]::ChangePermissions -bor
                [System.Security.AccessControl.FileSystemRights]::TakeOwnership
            )
            if (([int]$rule.FileSystemRights -band $operatorWriteMask) -ne 0) {
                throw "DACL du dossier des secrets machine trop permissive pour le groupe opérateur $sid."
            }
        }
        $directorySeen[$sid] = $true
    }
    foreach ($entry in $directoryAllowed) {
        if (-not $directorySeen.ContainsKey($entry.Sid)) { throw "DACL du dossier des secrets machine incomplète pour $($entry.Sid)." }
    }

    $pfxAcl = Get-Acl -Path $certificate -ErrorAction Stop
    if (-not $pfxAcl.AreAccessRulesProtected) { throw "La DACL du PFX doit être protégée contre l'héritage." }
    $pfxAllowed = @(
        @{ Sid = $provisionerSid; Rights = [System.Security.AccessControl.FileSystemRights]::FullControl },
        @{ Sid = "S-1-5-18"; Rights = [System.Security.AccessControl.FileSystemRights]::FullControl },
        @{ Sid = "S-1-5-32-544"; Rights = [System.Security.AccessControl.FileSystemRights]::FullControl },
        @{ Sid = $configuredGroupSid.Value; Rights = [System.Security.AccessControl.FileSystemRights]::Read }
    )
    $pfxSeen = @{}
    foreach ($rule in $pfxAcl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier])) {
        $sid = $rule.IdentityReference.Value
        $expected = @($pfxAllowed | Where-Object { $_.Sid -eq $sid })
        if ($expected.Count -ne 1 -or $rule.AccessControlType -ne [System.Security.AccessControl.AccessControlType]::Allow) {
            throw "DACL du PFX non conforme : identité ou règle inattendue ($sid)."
        }
        $required = [int]$expected[0].Rights
        if (([int]$rule.FileSystemRights -band $required) -ne $required) {
            throw "DACL du PFX insuffisante pour $sid."
        }
        if ($sid -eq $configuredGroupSid.Value) {
            $pfxWriteMask = [int](
                [System.Security.AccessControl.FileSystemRights]::WriteData -bor
                [System.Security.AccessControl.FileSystemRights]::AppendData -bor
                [System.Security.AccessControl.FileSystemRights]::WriteAttributes -bor
                [System.Security.AccessControl.FileSystemRights]::WriteExtendedAttributes -bor
                [System.Security.AccessControl.FileSystemRights]::Delete -bor
                [System.Security.AccessControl.FileSystemRights]::ChangePermissions -bor
                [System.Security.AccessControl.FileSystemRights]::TakeOwnership
            )
            if (([int]$rule.FileSystemRights -band $pfxWriteMask) -ne 0) { throw "Le groupe opérateur peut modifier le PFX." }
        }
        $pfxSeen[$sid] = $true
    }
    foreach ($entry in $pfxAllowed) {
        if (-not $pfxSeen.ContainsKey($entry.Sid)) { throw "DACL du PFX incomplète pour $($entry.Sid)." }
    }

    $cipherBytes = $null
    $plainBytes = $null
    $payload = $null
    try {
        Add-Type -AssemblyName System.Security -ErrorAction Stop
        $cipherBytes = [Convert]::FromBase64String([string]$secretDocument.payload)
        $entropy = [Text.Encoding]::UTF8.GetBytes("PlanningGenie|SharedSecrets|v2")
        $plainBytes = [System.Security.Cryptography.ProtectedData]::Unprotect(
            $cipherBytes, $entropy, [System.Security.Cryptography.DataProtectionScope]::LocalMachine
        )
        $payload = [Text.Encoding]::UTF8.GetString($plainBytes) | ConvertFrom-Json
        $hmacKey = [string]$payload.identityHmacKey
        $pfxPassword = [string]$payload.pfxPassword
    }
    catch {
        throw "Impossible de déchiffrer les secrets DPAPI machine. $($_.Exception.GetBaseException().Message)"
    }
    finally {
        if ($null -ne $cipherBytes) { [Array]::Clear($cipherBytes, 0, $cipherBytes.Length) }
        if ($null -ne $plainBytes) { [Array]::Clear($plainBytes, 0, $plainBytes.Length) }
        $payload = $null
        $secretDocument = $null
    }
}
else {
    throw "Format de secrets non reconnu. Utilisez Set-PlanningGenieSecrets.ps1 (CurrentUser) ou Set-PlanningGenieMachineSecrets.ps1 (LocalMachine)."
}

try {
    $keyBytes = [Convert]::FromBase64String($hmacKey)
}
catch {
    throw "La clé HMAC déchiffrée n'est pas une valeur Base64 valide."
}
if ($keyBytes.Length -lt 32) {
    [Array]::Clear($keyBytes, 0, $keyBytes.Length)
    throw "La clé HMAC doit contenir au moins 32 octets."
}
[Array]::Clear($keyBytes, 0, $keyBytes.Length)

New-Item -ItemType Directory -Path $logs -Force | Out-Null
$stamp = (Get-Date -Format "yyyyMMdd-HHmmss") + "-" + ([guid]::NewGuid().ToString("N").Substring(0, 8))
$stopRequest = Join-Path $logs "orchestrator.stop"
if (Test-Path -LiteralPath $stopRequest) {
    Remove-Item -LiteralPath $stopRequest -Force
}
$pythonStdout = Join-Path $logs "python-$stamp.out.log"
$pythonStderr = Join-Path $logs "python-$stamp.err.log"
$gatewayStdout = Join-Path $logs "gateway-$stamp.out.log"
$gatewayStderr = Join-Path $logs "gateway-$stamp.err.log"

$environmentNames = @(
    "APP_ENV", "APP_PUBLIC_ORIGIN", "APP_DB_PATH", "APP_ENABLE_TEST_LOGIN",
    "APP_ALLOW_LOCAL_HTTP", "ALLOW_LOGIN_OVERRIDE",
    "PLANNINGGENIE_IDENTITY_HMAC_KEY", "PLANNINGGENIE_IDENTITY_AUDIENCE",
    "PLANNINGGENIE_GATEWAY_AUTH_MODE", "PLANNINGGENIE_GATEWAY_ALLOW_DEVELOPMENT_AUTH",
    "ASPNETCORE_ENVIRONMENT", "DOTNET_ENVIRONMENT", "AllowedHosts",
    "Kestrel__Endpoints__Https__Url",
    "Kestrel__Endpoints__Https__Certificate__Path",
    "Kestrel__Endpoints__Https__Certificate__Password",
    "SMTP_HOST", "SMTP_PORT", "SMTP_FROM", "SMTP_SECURITY",
    "SMTP_USERNAME", "SMTP_PASSWORD"
)
$previousEnvironment = @{}
foreach ($name in $environmentNames) {
    $previousEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, "Process")
}

$pythonProcess = $null
$gatewayProcess = $null
$pythonBootstrap = Join-Path $logs "uvicorn-$stamp.py"
try {
    # The embeddable Python _pth file intentionally excludes the current
    # working directory and user site-packages. Insert the deployed app path
    # explicitly from a short-lived bootstrap script instead of weakening
    # runtime isolation or relying on PYTHONPATH (ignored by _pth isolation).
    $appRootPython = ConvertTo-Json -InputObject $appRoot -Compress
    $bootstrapContent = @"
import sys
sys.path.insert(0, $appRootPython)
import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "app:app",
        host="127.0.0.1",
        port=$BackendPort,
        workers=1,
        log_level="info",
        access_log=True,
    )
"@
    Set-Content -LiteralPath $pythonBootstrap -Value $bootstrapContent -Encoding UTF8

    # Production mode: no test identities, no HTTP fallback, no SMTP relay.
    $env:APP_ENV = "production"
    $env:APP_PUBLIC_ORIGIN = $origin.GetLeftPart([System.UriPartial]::Authority)
    $env:APP_DB_PATH = $database
    $env:APP_ENABLE_TEST_LOGIN = "false"
    $env:APP_ALLOW_LOCAL_HTTP = "false"
    $env:ALLOW_LOGIN_OVERRIDE = "false"
    $env:PLANNINGGENIE_IDENTITY_HMAC_KEY = $hmacKey
    $env:PLANNINGGENIE_IDENTITY_AUDIENCE = "planninggenie-api"
    foreach ($name in @("SMTP_HOST", "SMTP_PORT", "SMTP_FROM", "SMTP_SECURITY", "SMTP_USERNAME", "SMTP_PASSWORD")) {
        Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue
    }

    $pythonArguments = '"{0}"' -f $pythonBootstrap
    Write-Output "Démarrage FastAPI sur 127.0.0.1:$BackendPort..."
    Write-Output "Bootstrap Python isolé : $pythonBootstrap"
    $pythonProcess = Start-Process -FilePath $pythonExe -ArgumentList $pythonArguments -WorkingDirectory $appRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput $pythonStdout -RedirectStandardError $pythonStderr
    Wait-ForEndpoint -Url "http://127.0.0.1:$BackendPort/openapi.json" -Process $pythonProcess -Component "FastAPI" -TimeoutSeconds $StartupTimeoutSeconds
    Write-Output "FastAPI opérationnel. Journaux : $pythonStdout ; $pythonStderr"

    $env:ASPNETCORE_ENVIRONMENT = "Production"
    $env:DOTNET_ENVIRONMENT = "Production"
    $env:PLANNINGGENIE_GATEWAY_AUTH_MODE = "negotiate"
    Remove-Item Env:PLANNINGGENIE_GATEWAY_ALLOW_DEVELOPMENT_AUTH -ErrorAction SilentlyContinue
    $env:AllowedHosts = $origin.DnsSafeHost
    $env:Kestrel__Endpoints__Https__Url = "https://0.0.0.0:$PublicPort"
    $env:Kestrel__Endpoints__Https__Certificate__Path = $certificate
    $env:Kestrel__Endpoints__Https__Certificate__Password = $pfxPassword

    Write-Output "Démarrage de la passerelle HTTPS sur 0.0.0.0:$PublicPort..."
    $gatewayProcess = Start-Process -FilePath $gatewayExe -WorkingDirectory $gatewayRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput $gatewayStdout -RedirectStandardError $gatewayStderr
    Wait-ForEndpoint -Url "$($origin.GetLeftPart([System.UriPartial]::Authority))/gateway/health" -Process $gatewayProcess -Component "Passerelle HTTPS" -TimeoutSeconds $StartupTimeoutSeconds
    Write-Output "Passerelle HTTPS opérationnelle. Journaux : $gatewayStdout ; $gatewayStderr"
    Write-Output "PlanningGénie est disponible sur $($origin.GetLeftPart([System.UriPartial]::Authority))/"
    Write-Output "Compte Windows d'exploitation : $currentIdentity"
    Write-Output "SMTP désactivé tant qu'un relais interne n'a pas été approuvé."
    Write-Output "L'orchestrateur reste actif. Interrompez avec Ctrl+C pour arrêter les deux composants."

    while ($true) {
        if (Test-Path -LiteralPath $stopRequest -PathType Leaf) {
            Remove-Item -LiteralPath $stopRequest -Force
            Write-Output "Demande d'arrêt reçue."
            break
        }
        Start-Sleep -Seconds 2
        $pythonProcess.Refresh()
        $gatewayProcess.Refresh()
        if ($pythonProcess.HasExited) {
            throw "FastAPI s'est arrêté inopinément (code $($pythonProcess.ExitCode)). Journaux : $pythonStderr"
        }
        if ($gatewayProcess.HasExited) {
            throw "La passerelle s'est arrêtée inopinément (code $($gatewayProcess.ExitCode)). Journaux : $gatewayStderr"
        }
    }
}
finally {
    $gatewayStopped = Stop-OwnedProcess -Process $gatewayProcess -Name "passerelle Kestrel"
    $pythonStopped = Stop-OwnedProcess -Process $pythonProcess -Name "FastAPI/Uvicorn"

    if ($pythonStopped -and (Test-Path -LiteralPath $pythonBootstrap -PathType Leaf)) {
        Remove-Item -LiteralPath $pythonBootstrap -Force -ErrorAction SilentlyContinue
    }
    elseif (-not $pythonStopped) {
        Write-Warning "Bootstrap conservé car FastAPI n'a pas confirmé son arrêt : $pythonBootstrap"
    }

    if (-not $gatewayStopped -or -not $pythonStopped) {
        Write-Warning "Arrêt incomplet : vérifier les PID et les ports avant tout redémarrage."
    }
    foreach ($name in $environmentNames) {
        $oldValue = $previousEnvironment[$name]
        if ($null -eq $oldValue) {
            Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue
        }
        else {
            [Environment]::SetEnvironmentVariable($name, $oldValue, "Process")
        }
    }
    $hmacKey = $null
    $pfxPassword = $null
    Write-Output "Arrêt de l'orchestrateur PlanningGénie terminé."
}
