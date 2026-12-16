[CmdletBinding()]
param(
    [Parameter()]
    [string]$TailwindCliPath
)

$ErrorActionPreference = "Stop"

$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$configPath = Join-Path $projectRoot "deployment\frontend\tailwind.config.cjs"
$inputPath = Join-Path $projectRoot "deployment\frontend\tailwind.input.css"
$outputDirectory = Join-Path $projectRoot "html\assets\css"
$outputPath = Join-Path $outputDirectory "planninggenie.css"

foreach ($requiredPath in @($configPath, $inputPath)) {
    if (-not (Test-Path -LiteralPath $requiredPath -PathType Leaf)) {
        throw "Fichier requis introuvable : $requiredPath"
    }
}

New-Item -ItemType Directory -Path $outputDirectory -Force | Out-Null

$arguments = @(
    "--input", $inputPath,
    "--output", $outputPath,
    "--config", $configPath,
    "--minify"
)

if (-not [string]::IsNullOrWhiteSpace($TailwindCliPath)) {
    $cli = (Resolve-Path -LiteralPath $TailwindCliPath).Path
    & $cli @arguments
    $exitCode = $LASTEXITCODE
}
else {
    $npx = Get-Command "npx.cmd" -ErrorAction SilentlyContinue
    if (-not $npx) {
        $npx = Get-Command "npx" -ErrorAction SilentlyContinue
    }
    if (-not $npx) {
        throw "Node.js/npm (npx) est requis sur la machine de préparation, ou fournir -TailwindCliPath."
    }

    # Cette commande est réservée à la machine de préparation.
    # Le serveur de production ne doit jamais exécuter npm/npx.
    & $npx.Source --yes "tailwindcss@3.4.17" @arguments
    $exitCode = $LASTEXITCODE
}

if ($exitCode -ne 0) {
    throw "La compilation Tailwind a échoué (code $exitCode)."
}

if (-not (Test-Path -LiteralPath $outputPath -PathType Leaf)) {
    throw "La compilation n'a pas produit le fichier CSS attendu."
}

$output = Get-Item -LiteralPath $outputPath
if ($output.Length -lt 1000) {
    throw "Le CSS généré est anormalement petit ($($output.Length) octets)."
}

$cssText = Get-Content -LiteralPath $outputPath -Raw

# Ignore CSS comments (including Tailwind's MIT license URL): they are not
# fetched by browsers and therefore are not network dependencies.
$cssWithoutComments = [regex]::Replace($cssText, '(?s)/\*.*?\*/', '')

# Reject external URLs only when they are used as CSS resources/imports.
# This avoids false positives from documentation URLs inside comments.
$externalUrlPattern = '(?i)url\(\s*["'']?\s*(?:https?:)?//'
$externalImportPattern = '(?i)@import\s+(?:url\(\s*)?["'']?\s*(?:https?:)?//'

if ($cssWithoutComments -match $externalUrlPattern -or
    $cssWithoutComments -match $externalImportPattern) {
    throw "Le CSS généré contient une ressource réseau externe (url() ou @import) ; génération refusée."
}

[PSCustomObject]@{
    Result = "OK"
    TailwindVersion = "3.4.17"
    OutputPath = $outputPath
    SizeBytes = $output.Length
    ExternalReferences = 0
    CommentsIgnoredForNetworkCheck = $true
    Note = "Compilation effectuée sur la machine de préparation ; le CSS est destiné à être servi localement."
}
