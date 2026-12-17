[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$InstallRoot,
    [Parameter(Mandatory = $true)][string]$OperatorGroup,
    [ValidateSet("Allowed", "Denied")][string]$ExpectedAccess = "Allowed",
    [string]$SecretsPath
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

function Resolve-PlanningGenieGroupSid {
    param([Parameter(Mandatory = $true)][string]$Name)

    $wellKnownGroups = @{
        "BUILTIN\Users" = "S-1-5-32-545"
        "BUILTIN\Utilisateurs" = "S-1-5-32-545"
        "BUILTIN\Administrators" = "S-1-5-32-544"
        "BUILTIN\Administrateurs" = "S-1-5-32-544"
    }
    foreach ($alias in $wellKnownGroups.Keys) {
        if ([string]::Equals($Name, $alias, [StringComparison]::OrdinalIgnoreCase)) {
            return [Security.Principal.SecurityIdentifier]::new($wellKnownGroups[$alias])
        }
    }
    return ([Security.Principal.NTAccount]::new($Name)).Translate([Security.Principal.SecurityIdentifier])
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

    $full = [int][Security.AccessControl.FileSystemRights]::FullControl
    $readExecute = [int][Security.AccessControl.FileSystemRights]::ReadAndExecute
    $sync = [int][Security.AccessControl.FileSystemRights]::Synchronize
    $writeMask = [int](
        [Security.AccessControl.FileSystemRights]::WriteData -bor
        [Security.AccessControl.FileSystemRights]::AppendData -bor
        [Security.AccessControl.FileSystemRights]::WriteAttributes -bor
        [Security.AccessControl.FileSystemRights]::WriteExtendedAttributes -bor
        [Security.AccessControl.FileSystemRights]::Delete -bor
        [Security.AccessControl.FileSystemRights]::DeleteSubdirectoriesAndFiles -bor
        [Security.AccessControl.FileSystemRights]::ChangePermissions -bor
        [Security.AccessControl.FileSystemRights]::TakeOwnership
    )
    $expected = @{
        $ProvisionerSid = $full
        "S-1-5-18" = $full
        "S-1-5-32-544" = $full
        $OperatorSid = ($readExecute -bor $sync)
    }

    foreach ($path in @($parent, $InstallRoot)) {
        $acl = Get-Acl -Path $path -ErrorAction Stop
        if (-not $acl.AreAccessRulesProtected) {
            throw "La DACL du répertoire doit être protégée contre l'héritage : $path"
        }
        $seen = @{}
        foreach ($rule in $acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])) {
            $sid = $rule.IdentityReference.Value
            if (-not $expected.ContainsKey($sid) -or $rule.AccessControlType -ne [Security.AccessControl.AccessControlType]::Allow) {
                throw "Identité ou règle ACL inattendue dans $path : $sid"
            }
            $actual = [int]$rule.FileSystemRights
            $required = [int]$expected[$sid]
            if (($actual -band $required) -ne $required) {
                throw "Droits ACL insuffisants dans $path pour $sid."
            }
            if ($sid -eq $OperatorSid -and ($actual -band $writeMask) -ne 0) {
                throw "Le groupe opérateur peut modifier ou supprimer du contenu dans $path."
            }
            $seen[$sid] = $true
        }
        foreach ($sid in $expected.Keys) {
            if (-not $seen.ContainsKey($sid)) {
                throw "Entrée ACL obligatoire absente de $path : $sid"
            }
        }
        $ownerSid = ([Security.Principal.NTAccount]::new($acl.Owner)).Translate([Security.Principal.SecurityIdentifier]).Value
        if ($ownerSid -ne $ProvisionerSid -and $ownerSid -ne "S-1-5-32-544") {
            throw "Propriétaire inattendu pour $path : $($acl.Owner)"
        }
    }
}

function Assert-ExactAcl {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][bool]$IsDirectory,
        [Parameter(Mandatory = $true)][string]$ProvisionerSid,
        [Parameter(Mandatory = $true)][string]$OperatorSid
    )

    $acl = Get-Acl -Path $Path -ErrorAction Stop
    if (-not $acl.AreAccessRulesProtected) {
        throw "ACL non protégée contre l'héritage : $Path"
    }

    $full = [int][Security.AccessControl.FileSystemRights]::FullControl
    $groupRights = if ($IsDirectory) {
        [int][Security.AccessControl.FileSystemRights]::ReadAndExecute
    } else {
        [int][Security.AccessControl.FileSystemRights]::Read
    }
    # Windows commonly adds Synchronize to file-system allow ACEs.
    $sync = [int][Security.AccessControl.FileSystemRights]::Synchronize
    $expected = @{
        $ProvisionerSid = $full
        "S-1-5-18" = $full
        "S-1-5-32-544" = $full
        $OperatorSid = ($groupRights -bor $sync)
    }
    $seen = @{}
    $rules = $acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])
    foreach ($rule in $rules) {
        $sid = $rule.IdentityReference.Value
        if (-not $expected.ContainsKey($sid)) {
            throw "Identité inattendue dans la DACL de $Path : $sid"
        }
        if ($rule.AccessControlType -ne [Security.AccessControl.AccessControlType]::Allow) {
            throw "Règle Deny inattendue dans la DACL de $Path : $sid"
        }

        $actual = [int]$rule.FileSystemRights
        $required = [int]$expected[$sid]
        if (($actual -band $required) -ne $required) {
            throw "Droits insuffisants dans la DACL de $Path pour $sid."
        }

        if ($sid -eq $OperatorSid) {
            $writeMask = [int](
                [Security.AccessControl.FileSystemRights]::WriteData -bor
                [Security.AccessControl.FileSystemRights]::AppendData -bor
                [Security.AccessControl.FileSystemRights]::WriteAttributes -bor
                [Security.AccessControl.FileSystemRights]::WriteExtendedAttributes -bor
                [Security.AccessControl.FileSystemRights]::Delete -bor
                [Security.AccessControl.FileSystemRights]::DeleteSubdirectoriesAndFiles -bor
                [Security.AccessControl.FileSystemRights]::ChangePermissions -bor
                [Security.AccessControl.FileSystemRights]::TakeOwnership
            )
            if (($actual -band $writeMask) -ne 0) {
                throw "Le groupe opérateur possède des droits de modification interdits sur $Path."
            }
        }
        $seen[$sid] = $true
    }

    foreach ($sid in $expected.Keys) {
        if (-not $seen.ContainsKey($sid)) {
            throw "Entrée ACL obligatoire absente de $Path : $sid"
        }
    }

    if ($acl.Owner -ne $null) {
        try {
            $ownerSid = ([Security.Principal.NTAccount]::new($acl.Owner)).Translate([Security.Principal.SecurityIdentifier]).Value
            if ($ownerSid -ne $ProvisionerSid -and $ownerSid -ne "S-1-5-32-544") {
                throw "Propriétaire inattendu pour $Path : $($acl.Owner)"
            }
        } catch {
            if ($_.Exception.Message -like "Propriétaire inattendu*") { throw }
            throw "Impossible de résoudre le propriétaire ACL de $Path : $($acl.Owner)"
        }
    }
}

$root = (Resolve-Path -LiteralPath $InstallRoot -ErrorAction Stop).Path
if ($root.StartsWith("\\")) { throw "InstallRoot doit être local, pas un partage UNC/SMB." }
if ([string]::IsNullOrWhiteSpace($SecretsPath)) {
    $SecretsPath = Join-Path $root "security\secrets.machine.dpapi.json"
}
elseif (-not [IO.Path]::IsPathRooted($SecretsPath)) {
    $SecretsPath = Join-Path $root $SecretsPath
}
$SecretsPath = [IO.Path]::GetFullPath($SecretsPath)
$securityDirectory = Split-Path -Parent $SecretsPath

$groupSid = Resolve-PlanningGenieGroupSid -Name $OperatorGroup
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
$isMember = $principal.IsInRole($groupSid)

Write-Output "Identity: $($identity.Name)"
Write-Output "Identity SID: $($identity.User.Value)"
Write-Output "Operator group: $OperatorGroup ($($groupSid.Value))"
Write-Output "Current membership: $isMember"
Write-Output "Expected access: $ExpectedAccess"

if ($ExpectedAccess -eq "Denied") {
    if ($isMember) { throw "ÉCHEC : le compte de test est membre du groupe opérateur ; choisir un compte réellement extérieur." }
    try {
        $null = Get-Content -LiteralPath $SecretsPath -Raw -ErrorAction Stop
        throw "ÉCHEC : un compte extérieur au groupe peut lire le fichier de secrets."
    }
    catch [System.UnauthorizedAccessException] {
        Write-Output "PASS: lecture refusée pour le compte extérieur au groupe."
        return
    }
    catch [System.Management.Automation.ItemNotFoundException] {
        throw "Résultat non concluant : fichier absent ou chemin inaccessible."
    }
}

if (-not $isMember) {
    throw "ÉCHEC : le compte courant n'appartient pas au groupe opérateur."
}
if (-not (Test-Path -LiteralPath $SecretsPath -PathType Leaf)) {
    throw "Fichier de secrets absent ou non lisible : $SecretsPath"
}
$document = Get-Content -LiteralPath $SecretsPath -Raw -ErrorAction Stop | ConvertFrom-Json
if ([int]$document.schemaVersion -ne 2 -or [string]$document.protection -ne "DPAPI-LocalMachine") {
    throw "Format de secrets incorrect (schema 2 DPAPI-LocalMachine requis)."
}
if ([string]$document.operatorGroupSid -ne $groupSid.Value) {
    throw "Le SID du groupe fourni ne correspond pas au SID enregistré dans le fichier."
}

Assert-PlanningGenieInstallPathAcl -InstallRoot $root -ProvisionerSid ([string]$document.provisionerSid) -OperatorSid $groupSid.Value
$pfxPath = Join-Path $securityDirectory "gateway.pfx"
if (-not (Test-Path -LiteralPath $pfxPath -PathType Leaf)) { throw "PFX absent : $pfxPath" }
Assert-ExactAcl -Path $SecretsPath -IsDirectory $false -ProvisionerSid ([string]$document.provisionerSid) -OperatorSid $groupSid.Value
Assert-ExactAcl -Path $pfxPath -IsDirectory $false -ProvisionerSid ([string]$document.provisionerSid) -OperatorSid $groupSid.Value
Assert-ExactAcl -Path $securityDirectory -IsDirectory $true -ProvisionerSid ([string]$document.provisionerSid) -OperatorSid $groupSid.Value

$cipherBytes = [Convert]::FromBase64String([string]$document.payload)
$entropy = [Text.Encoding]::UTF8.GetBytes("PlanningGenie|SharedSecrets|v2")
$plainBytes = $null
$hmacBytes = $null
try {
    Add-Type -AssemblyName System.Security -ErrorAction Stop
    $plainBytes = [Security.Cryptography.ProtectedData]::Unprotect(
        $cipherBytes, $entropy, [Security.Cryptography.DataProtectionScope]::LocalMachine
    )
    $payload = [Text.Encoding]::UTF8.GetString($plainBytes) | ConvertFrom-Json
    $hmacBytes = [Convert]::FromBase64String([string]$payload.identityHmacKey)
    if ($hmacBytes.Length -lt 32) { throw "Clé HMAC trop courte : $($hmacBytes.Length) octets." }
    if ([string]::IsNullOrWhiteSpace([string]$payload.pfxPassword)) { throw "Mot de passe PFX absent." }
    $pfxCert = [System.Security.Cryptography.X509Certificates.X509Certificate2]::new($pfxPath, [string]$payload.pfxPassword, [System.Security.Cryptography.X509Certificates.X509KeyStorageFlags]::EphemeralKeySet)
    try { if (-not $pfxCert.HasPrivateKey) { throw "Le PFX ne contient pas de clé privée." }; if ($pfxCert.NotAfter -le [DateTime]::Now) { throw "Le certificat PFX est expiré." } } finally { $pfxCert.Dispose() }

    Write-Output "PASS: compte membre autorisé."
    Write-Output "PASS: DACL fichier et dossier protégées et conformes."
    Write-Output "PASS: DPAPI LocalMachine déchiffré."
    Write-Output "PASS: clé HMAC valide ($($hmacBytes.Length) octets); PFX lisible, clé privée et certificat valides."
}
finally {
    if ($null -ne $hmacBytes) { [Array]::Clear($hmacBytes, 0, $hmacBytes.Length) }
    if ($null -ne $plainBytes) { [Array]::Clear($plainBytes, 0, $plainBytes.Length) }
    if ($null -ne $cipherBytes) { [Array]::Clear($cipherBytes, 0, $cipherBytes.Length) }
    $payload = $null
    $document = $null
}
