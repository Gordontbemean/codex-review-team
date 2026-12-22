#Requires -Version 5.1
[CmdletBinding()]
param(
    [string]$Destination = "$env:LOCALAPPDATA\CodexReviewTeam-0.3-beta",
    [ValidateNotNullOrEmpty()][string]$SkillRoot
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

# Never follow a junction or symlink, even in an existing parent directory.
function Assert-PlainPath([string]$Path) {
    $parent = [IO.Path]::GetDirectoryName($Path)
    if ($parent) { Assert-PlainPath $parent }
    try {
        if ([IO.File]::GetAttributes($Path) -band [IO.FileAttributes]::ReparsePoint) {
            throw "Refusing a reparse point: $Path"
        }
    }
    catch [IO.FileNotFoundException] {}
    catch [IO.DirectoryNotFoundException] {}
}

function Get-LocalDirectory([string]$Path) {
    if ([string]::IsNullOrWhiteSpace($Path) -or $Path -match '^[\\/]|^[a-z]:[^\\/]|^[a-z]:$') {
        throw "Specify a local directory path: $Path"
    }
    $full = [IO.Path]::GetFullPath([IO.Path]::Combine((Get-Location).ProviderPath, $Path)).TrimEnd('\')
    if ($full -notmatch '\A[a-z]:\\[^:]+\z' -or $full -match '[. ](?:\\|$)') {
        throw "Unsafe directory path: $Path"
    }
    if ([IO.DriveInfo]::new([IO.Path]::GetPathRoot($full)).DriveType -notin 'Fixed', 'Removable', 'Ram') {
        throw 'Choose a local drive.'
    }
    Assert-PlainPath $full
    return $full
}

function Remove-EmptyDirectory([string]$Path) {
    Assert-PlainPath $Path
    if ([IO.Directory]::Exists($Path) -and [IO.Directory]::GetFileSystemEntries($Path).Length -eq 0) {
        [IO.Directory]::Delete($Path, $false)
    }
}

function Get-Digest($Content) {
    $hash = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($hash.ComputeHash($Content)).Replace('-', '') }
    finally { $hash.Dispose() }
}

$Destination = Get-LocalDirectory $Destination
$manifests = @([IO.Directory]::GetFiles($Destination, '.codex-review-team-*.json'))
if ($manifests.Count -ne 1) { throw 'Expected one Codex Review Team installation manifest.' }
$manifest = $manifests[0]
Assert-PlainPath $manifest
$bytes = [IO.File]::ReadAllBytes($manifest)
$digest = Get-Digest $bytes
if ([IO.Path]::GetFileName($manifest) -cne ".codex-review-team-$digest.json") {
    throw 'The installation manifest has changed. No files were removed.'
}
$record = [Text.Encoding]::UTF8.GetString($bytes) | ConvertFrom-Json
if ($record.format -ne 1 -or $record.destination -ne $Destination -or
    -not $record.files.'review_team\__main__.py' -or -not $record.files.'run.ps1') {
    throw 'The manifest does not match this installation.'
}

# Check all actions up front. Never use a manifest path as a deletion root.
$targets = [ordered]@{}
$payload = @(
    'Start-Smart.cmd', 'LICENSE', 'README.md', 'README.zh-CN.md', 'SECURITY.md',
    'docs\preview.svg', 'docs\preview.zh-CN.svg', 'docs\checks.svg', 'docs\checks.zh-CN.svg',
    'docs\build.md', 'docs\release.md',
    'docs\antigravity.md', 'docs\workflow.md', 'docs\provenance.md', 'docs\routing.md',
    'review_team\__init__.py', 'review_team\__main__.py', 'review_team\antigravity.py',
    'review_team\edit_guard.py', 'review_team\engine.py', 'review_team\judge_eval.py',
    'review_team\smart.py', 'review_team\routing.py', 'review_team\desktop.py',
    'review_team\tour.py', 'review_team\codex_client.py', 'review_team\packet.py', 'review_team\quality.py',
    'examples\gain\before.txt', 'examples\gain\brief.txt', 'examples\gain\check.py',
    'examples\gain\job.json', 'examples\gain\measurements.json', 'examples\gain\quality.json',
    'examples\gain\report.txt'
)
foreach ($entry in $record.files.PSObject.Properties) {
    if ($entry.Name -cne 'run.ps1' -and $entry.Name -cnotin $payload) {
        throw "Unexpected file in manifest: $($entry.Name)"
    }
    $targets["$Destination\$($entry.Name)"] = $entry.Value
}
if ($record.skill -and -not $SkillRoot) {
    throw 'This installation includes a skill. Supply the original -SkillRoot. No files were removed.'
}
if ($SkillRoot) {
    $SkillRoot = Get-LocalDirectory $SkillRoot
    if (-not $record.skill -or $record.skill.root -ne $SkillRoot) {
        throw 'The requested skill root does not match this installation.'
    }
    $skillDir = "$SkillRoot\codex-review-team"
    $targets["$skillDir\SKILL.md"] = $record.skill.sha256
}
foreach ($path in $targets.Keys) {
    if ($targets[$path] -isnot [string] -or $targets[$path] -notmatch '\A[0-9a-f]{64}\z') {
        throw "Invalid digest for $path"
    }
    Assert-PlainPath $path
}

# Detect common locks and write protection before removing even the first file.
foreach ($path in (@($targets.Keys) + @($manifest))) {
    Assert-PlainPath $path
    if (-not [IO.File]::Exists($path)) { continue }
    try {
        if ([IO.File]::GetAttributes($path) -band [IO.FileAttributes]::ReadOnly) {
            throw 'Read-only file'
        }
        $probe = [IO.File]::Open($path, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::None)
        $probe.Dispose()
    }
    catch { throw 'A file is in use or protected. Close the app and retry. No files were removed.' }
}

foreach ($path in $targets.Keys) {
    Assert-PlainPath $path
    if (-not [IO.File]::Exists($path)) { continue }
    $stream = [IO.File]::OpenRead($path)
    try { $digest = Get-Digest $stream }
    finally { $stream.Dispose() }
    if ($digest -ne $targets[$path]) {
        Write-Warning "Keeping modified file: $path"
        continue
    }
    [IO.File]::Delete($path)
}
Remove-EmptyDirectory "$Destination\review_team"
Remove-EmptyDirectory "$Destination\docs"
if ($record.files.PSObject.Properties.Name -match '^examples\\') {
    Remove-EmptyDirectory "$Destination\examples\gain"
    Remove-EmptyDirectory "$Destination\examples"
}
if ($SkillRoot) { Remove-EmptyDirectory $skillDir }
Assert-PlainPath $manifest
[IO.File]::Delete($manifest)
Remove-EmptyDirectory $Destination
if ([IO.Directory]::Exists($Destination)) { Write-Output "Retained files under $Destination" }
else { Write-Output "Removed installation: $Destination" }
