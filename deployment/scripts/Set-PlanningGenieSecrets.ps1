[CmdletBinding()]
param(
    [string]$SecretsPath = (Join-Path $PSScriptRoot "..\..\config\secrets.dpapi.json")
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

if ($env:OS -ne "Windows_NT") {
    throw "La protection DPAPI Windows est requise."
}

$target = [System.IO.Path]::GetFullPath($SecretsPath)
$directory = Split-Path -Parent $target
if (-not (Test-Path -LiteralPath $directory -PathType Container)) {
    throw "Le répertoire de configuration doit exister : $directory"
}
if (Test-Path -LiteralPath $target) {
    throw "Le fichier de secrets existe déjà et ne sera pas écrasé : $target"
}

$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
$keyBytes = New-Object byte[] 32
try {
    $rng.GetBytes($keyBytes)
}
finally {
    $rng.Dispose()
}
$keyBase64 = [Convert]::ToBase64String($keyBytes)
[Array]::Clear($keyBytes, 0, $keyBytes.Length)

$keySecure = ConvertTo-SecureString -String $keyBase64 -AsPlainText -Force
$keyBase64 = $null
$pfxSecure = Read-Host "Mot de passe du certificat PFX" -AsSecureString
if ($pfxSecure.Length -eq 0) {
    throw "Le mot de passe PFX ne peut pas être vide en production."
}

try {
    $document = [ordered]@{
        schemaVersion = 1
        protection = "DPAPI-CurrentUser"
        createdFor = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
        identityHmacKey = ConvertFrom-SecureString -SecureString $keySecure
        pfxPassword = ConvertFrom-SecureString -SecureString $pfxSecure
    }
    $json = $document | ConvertTo-Json -Depth 4
    $temporary = Join-Path $directory ([IO.Path]::GetRandomFileName())
    try {
        # Protect the temporary file before writing secret material.
        New-Item -ItemType File -LiteralPath $temporary -ErrorAction Stop | Out-Null
        $acl = Get-Acl -LiteralPath $temporary
        $acl.SetAccessRuleProtection($true, $false)
        foreach ($rule in @($acl.Access)) {
            [void]$acl.RemoveAccessRuleSpecific($rule)
        }

        $allowedSids = @(
            [System.Security.Principal.WindowsIdentity]::GetCurrent().User,
            [System.Security.Principal.SecurityIdentifier]::new("S-1-5-18"),
            [System.Security.Principal.SecurityIdentifier]::new("S-1-5-32-544")
        )
        foreach ($sid in $allowedSids) {
            $rule = [System.Security.AccessControl.FileSystemAccessRule]::new(
                $sid,
                [System.Security.AccessControl.FileSystemRights]::FullControl,
                [System.Security.AccessControl.AccessControlType]::Allow
            )
            $acl.SetAccessRule($rule)
        }
        Set-Acl -LiteralPath $temporary -AclObject $acl -ErrorAction Stop

        Set-Content -LiteralPath $temporary -Value $json -Encoding UTF8
        Move-Item -LiteralPath $temporary -Destination $target -ErrorAction Stop
    }
    finally {
        if (Test-Path -LiteralPath $temporary) {
            Remove-Item -LiteralPath $temporary -Force
        }
    }
}
finally {
    $keySecure.Dispose()
    $pfxSecure.Dispose()
    $json = $null
    $document = $null
}

Write-Output "Secrets DPAPI créés pour $([System.Security.Principal.WindowsIdentity]::GetCurrent().Name)."
Write-Output "Fichier : $target"
Write-Warning "Le script de démarrage doit être exécuté sous le même compte Windows. Ne copiez pas ce fichier vers un autre compte ou serveur."
Write-Warning "Vérifiez que les ACL NTFS du dossier config limitent l'accès au compte d'exploitation et aux administrateurs système autorisés."
