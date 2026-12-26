# One-command release. Run on main:
#   .\scripts\release.ps1 0.1.2            bump, commit, tag, push (CI makes a DRAFT release)
#   .\scripts\release.ps1 0.1.2 -DryRun    show the version changes, then undo them
#   .\scripts\release.ps1 0.1.2 -Publish   publish the draft, so installed apps get the update
param(
    [Parameter(Mandatory)][ValidatePattern('^\d+\.\d+\.\d+$')][string]$Version,
    [switch]$Publish,
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
$tag = "v$Version"

# Native commands do not throw on failure, so check the exit code.
function Run {
    $exe, $rest = $args
    & $exe @rest
    if ($LASTEXITCODE -ne 0) { throw "Failed: $args" }
}

if ($Publish) {
    $assets = Run gh release view $tag --json assets --jq '.assets[].name'
    if ($assets -notcontains 'latest.json') { throw "$tag has no latest.json; check the CI run." }
    Run gh release edit $tag --draft=false --latest
    Write-Host "$tag is live."
    return
}

$files = @(
    'desktop-app/src-tauri/tauri.conf.json'
    'desktop-app/src-tauri/Cargo.toml'
    'desktop-app/src-tauri/Cargo.lock'
    'desktop-app/package.json'
    'desktop-app/package-lock.json'
)

if (Run git status --porcelain -- $files) { throw 'Version files have uncommitted changes.' }
if (Run git diff --cached --name-only) { throw 'Unstage your staged files first.' }
if (-not $DryRun) {
    if ((Run git branch --show-current) -ne 'main') { throw 'Switch to main first.' }
    Run git pull --ff-only origin main
    if (Run git tag -l $tag) { throw "$tag already exists." }
    $current = (Get-Content $files[0] -Raw | ConvertFrom-Json).version
    if ([version]$Version -le [version]$current) { throw "$Version is not higher than $current." }
}

function Bump($file, $pattern, $count) {
    $path = (Resolve-Path $file).Path
    $text = [IO.File]::ReadAllText($path)
    $regex = [regex]$pattern
    if ($regex.Matches($text).Count -lt $count) { throw "Version not found in $file" }
    # WriteAllText writes UTF-8 without a BOM.
    [IO.File]::WriteAllText($path, $regex.Replace($text, ('${1}' + $Version), $count))
}

$json = '("version":\s*")[^"]+'
Bump $files[0] $json 1
Bump $files[1] '(?m)(^version = ")[^"]+' 1
Bump $files[2] '(name = "app"\r?\nversion = ")[^"]+' 1
Bump $files[3] $json 1
Bump $files[4] $json 2

if ($DryRun) {
    Run git diff --stat -- $files
    Run git diff -U0 -- $files
    Run git checkout -- $files
    return
}

Run git add -- $files
Run git commit -m "Release $tag"
Run git tag $tag
Run git push --atomic origin main $tag
Write-Host "Pushed $tag. When CI finishes, run: .\scripts\release.ps1 $Version -Publish"
