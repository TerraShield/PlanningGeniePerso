[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$SharePath,

    [Parameter(Mandatory = $true)]
    [string]$ApplicationUrl,

    [switch]$Force
)

$ErrorActionPreference = "Stop"

$parsedUri = $null
if (-not [System.Uri]::TryCreate($ApplicationUrl, [System.UriKind]::Absolute, [ref]$parsedUri)) {
    throw "ApplicationUrl doit être une URL absolue."
}
if ($parsedUri.Scheme -ne "https" -or
    -not [string]::IsNullOrWhiteSpace($parsedUri.UserInfo) -or
    -not [string]::IsNullOrWhiteSpace($parsedUri.Query) -or
    -not [string]::IsNullOrWhiteSpace($parsedUri.Fragment) -or
    $parsedUri.AbsolutePath -ne "/") {
    throw "ApplicationUrl doit être une origine HTTPS, par exemple https://serveur.exemple.local:8443/."
}

$templatePath = Join-Path $PSScriptRoot "index.html"
if (-not (Test-Path -LiteralPath $templatePath -PathType Leaf)) {
    throw "Modèle du lanceur introuvable : $templatePath"
}

$destinationDirectory = [System.IO.Path]::GetFullPath($SharePath)
if (-not (Test-Path -LiteralPath $destinationDirectory -PathType Container)) {
    throw "Le répertoire du partage doit déjà exister : $destinationDirectory"
}

$destinationPath = Join-Path $destinationDirectory "index.html"
if ((Test-Path -LiteralPath $destinationPath) -and -not $Force) {
    throw "Le fichier existe déjà. Utilisez -Force pour le remplacer après vérification."
}

$template = [System.IO.File]::ReadAllText($templatePath, [System.Text.Encoding]::UTF8)
if (-not $template.Contains("__PLANNINGGENIE_URL_JSON__")) {
    throw "Le marqueur d'URL est absent du modèle."
}

$urlLiteral = ConvertTo-Json -InputObject $parsedUri.AbsoluteUri -Compress
$content = $template.Replace("__PLANNINGGENIE_URL_JSON__", $urlLiteral)

if (Test-Path -LiteralPath $destinationPath) {
    $backupPath = "$destinationPath.$(Get-Date -Format 'yyyyMMdd-HHmmss').bak"
    Copy-Item -LiteralPath $destinationPath -Destination $backupPath
    Write-Output "Ancien lanceur sauvegardé : $backupPath"
}

$tempPath = Join-Path $destinationDirectory ("index.html." + [guid]::NewGuid().ToString("N") + ".tmp")
try {
    [System.IO.File]::WriteAllText(
        $tempPath,
        $content,
        [System.Text.UTF8Encoding]::new($false)
    )
    Move-Item -LiteralPath $tempPath -Destination $destinationPath -Force
}
finally {
    if (Test-Path -LiteralPath $tempPath) {
        Remove-Item -LiteralPath $tempPath -Force
    }
}

Write-Output "Lanceur PlanningGénie configuré : $destinationPath"
Write-Output "Destination HTTPS : $($parsedUri.GetLeftPart([System.UriPartial]::Authority))"
