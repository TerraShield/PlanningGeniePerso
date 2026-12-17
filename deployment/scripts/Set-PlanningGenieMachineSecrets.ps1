[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$InstallRoot,
    [Parameter(Mandatory = $true)][string]$OperatorGroup,
    [string]$SecretsPath
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

if ($env:OS -ne "Windows_NT") { throw "La protection DPAPI Windows est requise." }

$root = (Resolve-Path -LiteralPath $InstallRoot -ErrorAction Stop).Path
if ($root.StartsWith("\\")) { throw "InstallRoot doit être local, pas un partage UNC/SMB." }

# Match the SessionAgent resolver: the invariant English BUILTIN alias is
# mapped explicitly because BUILTIN aliases are localized on some Windows installs.
$wellKnownGroups = @{
    "BUILTIN\Users" = "S-1-5-32-545"
    "BUILTIN\Utilisateurs" = "S-1-5-32-545"
    "BUILTIN\Administrators" = "S-1-5-32-544"
    "BUILTIN\Administrateurs" = "S-1-5-32-544"
}
$groupSid = $null
$wellKnownSid = $null
foreach ($name in $wellKnownGroups.Keys) {
    if ([string]::Equals($OperatorGroup, $name, [System.StringComparison]::OrdinalIgnoreCase)) {
        $wellKnownSid = $wellKnownGroups[$name]
        break
    }
}
try {
    if ($wellKnownSid) {
        $groupSid = [System.Security.Principal.SecurityIdentifier]::new($wellKnownSid)
    }
    else {
        $groupSid = ([System.Security.Principal.NTAccount]::new($OperatorGroup)).Translate([System.Security.Principal.SecurityIdentifier])
    }
}
catch {
    throw "Impossible de résoudre le groupe Windows '$OperatorGroup' en SID. $($_.Exception.GetBaseException().Message)"
}
$groupSidValue = $groupSid.Value
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
$ownerSid = $identity.User
$systemSid = [System.Security.Principal.SecurityIdentifier]::new("S-1-5-18")
$adminsSid = [System.Security.Principal.SecurityIdentifier]::new("S-1-5-32-544")

if ([string]::IsNullOrWhiteSpace($SecretsPath)) {
    $securityDirectory = Join-Path $root "security"
    $SecretsPath = Join-Path $securityDirectory "secrets.machine.dpapi.json"
}
else {
    if (-not [System.IO.Path]::IsPathRooted($SecretsPath)) { $SecretsPath = Join-Path $root $SecretsPath }
    $SecretsPath = [System.IO.Path]::GetFullPath($SecretsPath)
    $securityDirectory = Split-Path -Parent $SecretsPath
}
if ($SecretsPath.StartsWith("\\")) { throw "Le fichier de secrets doit être sur un disque local." }
if (Test-Path -LiteralPath $SecretsPath) { throw "Le fichier existe déjà et ne sera jamais écrasé : $SecretsPath" }

if (-not (Test-Path -LiteralPath $securityDirectory -PathType Container)) {
    New-Item -ItemType Directory -Path $securityDirectory -ErrorAction Stop | Out-Null
}
$securityDirectory = (Resolve-Path -LiteralPath $securityDirectory).Path

# A dedicated directory is used; do not reuse config/ or a shared data directory.
$directoryAcl = Get-Acl -Path $securityDirectory
$directoryAcl.SetAccessRuleProtection($true, $false)
foreach ($rule in @($directoryAcl.Access)) { [void]$directoryAcl.RemoveAccessRuleSpecific($rule) }
foreach ($entry in @(
    @{ Sid = $ownerSid; Rights = [System.Security.AccessControl.FileSystemRights]::FullControl },
    @{ Sid = $systemSid; Rights = [System.Security.AccessControl.FileSystemRights]::FullControl },
    @{ Sid = $adminsSid; Rights = [System.Security.AccessControl.FileSystemRights]::FullControl },
    @{ Sid = $groupSid; Rights = [System.Security.AccessControl.FileSystemRights]::ReadAndExecute }
)) {
    $rule = [System.Security.AccessControl.FileSystemAccessRule]::new(
        $entry.Sid, $entry.Rights, [System.Security.AccessControl.InheritanceFlags]::ContainerInherit -bor [System.Security.AccessControl.InheritanceFlags]::ObjectInherit,
        [System.Security.AccessControl.PropagationFlags]::None, [System.Security.AccessControl.AccessControlType]::Allow
    )
    $directoryAcl.AddAccessRule($rule)
}
Set-Acl -Path $securityDirectory -AclObject $directoryAcl -ErrorAction Stop

$pfxSecure = Read-Host "Mot de passe du certificat PFX" -AsSecureString
if ($pfxSecure.Length -eq 0) { throw "Le mot de passe PFX ne peut pas être vide." }

$keyBytes = New-Object byte[] 32
$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
try { $rng.GetBytes($keyBytes) } finally { $rng.Dispose() }
$keyBase64 = [Convert]::ToBase64String($keyBytes)
[Array]::Clear($keyBytes, 0, $keyBytes.Length)

$pointer = [IntPtr]::Zero
try {
    $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($pfxSecure)
    $pfxPassword = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
}
finally {
    if ($pointer -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer) }
    $pfxSecure.Dispose()
}

$plainBytes = $null
$cipherBytes = $null
try {
    Add-Type -AssemblyName System.Security -ErrorAction Stop
    $payload = [ordered]@{
        identityHmacKey = $keyBase64
        pfxPassword = $pfxPassword
    } | ConvertTo-Json -Compress
    $plainBytes = [Text.Encoding]::UTF8.GetBytes($payload)
    $entropy = [Text.Encoding]::UTF8.GetBytes("PlanningGenie|SharedSecrets|v2")
    $cipherBytes = [System.Security.Cryptography.ProtectedData]::Protect(
        $plainBytes, $entropy, [System.Security.Cryptography.DataProtectionScope]::LocalMachine
    )
    $document = [ordered]@{
        schemaVersion = 2
        protection = "DPAPI-LocalMachine"
        operatorGroup = $OperatorGroup
        operatorGroupSid = $groupSidValue
        provisionerSid = $ownerSid.Value
        createdUtc = [DateTime]::UtcNow.ToString("o")
        payload = [Convert]::ToBase64String($cipherBytes)
    }
    $json = $document | ConvertTo-Json -Depth 4
    $temporary = Join-Path $securityDirectory ([IO.Path]::GetRandomFileName())
    New-Item -ItemType File -Path $temporary -ErrorAction Stop | Out-Null
    try {
        # The temporary file contains ciphertext only. Apply the final protected DACL before publishing it.
        Set-Content -LiteralPath $temporary -Value $json -Encoding UTF8
        $fileAcl = Get-Acl -Path $temporary
        $fileAcl.SetAccessRuleProtection($true, $false)
        foreach ($rule in @($fileAcl.Access)) { [void]$fileAcl.RemoveAccessRuleSpecific($rule) }
        foreach ($entry in @(
            @{ Sid = $ownerSid; Rights = [System.Security.AccessControl.FileSystemRights]::FullControl },
            @{ Sid = $systemSid; Rights = [System.Security.AccessControl.FileSystemRights]::FullControl },
            @{ Sid = $adminsSid; Rights = [System.Security.AccessControl.FileSystemRights]::FullControl },
            @{ Sid = $groupSid; Rights = [System.Security.AccessControl.FileSystemRights]::Read }
        )) {
            $rule = [System.Security.AccessControl.FileSystemAccessRule]::new(
                $entry.Sid, $entry.Rights, [System.Security.AccessControl.AccessControlType]::Allow
            )
            $fileAcl.AddAccessRule($rule)
        }
        Set-Acl -Path $temporary -AclObject $fileAcl -ErrorAction Stop
        Move-Item -LiteralPath $temporary -Destination $SecretsPath -ErrorAction Stop
    }
    finally {
        if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary -Force }
    }
}
finally {
    if ($null -ne $plainBytes) { [Array]::Clear($plainBytes, 0, $plainBytes.Length) }
    if ($null -ne $cipherBytes) { [Array]::Clear($cipherBytes, 0, $cipherBytes.Length) }
    $keyBase64 = $null
    $pfxPassword = $null
    $payload = $null
    $json = $null
    $document = $null
}

Write-Output "Secrets DPAPI machine créés."
Write-Output "Groupe autorisé : $OperatorGroup ($groupSidValue)"
Write-Output "Provisionneur : $($identity.Name) ($($ownerSid.Value))"
Write-Output "Fichier : $SecretsPath"
Write-Warning "DPAPI LocalMachine permet le déchiffrement à tout utilisateur local qui obtient le blob : la sécurité dépend donc des ACL vérifiées par le lanceur."
Write-Warning "Le dossier parent de security doit lui-même être protégé contre la suppression/remplacement du sous-dossier par des comptes non autorisés."
