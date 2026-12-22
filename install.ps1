#Requires -Version 5.1
[CmdletBinding()]
param(
    [string]$Destination = "$env:LOCALAPPDATA\CodexReviewTeam-0.3-beta",
    [ValidateNotNullOrEmpty()][string]$PythonExe,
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

function Find-Python {
    if ($PythonExe) {
        $candidates = @([IO.Path]::GetFullPath([IO.Path]::Combine((Get-Location).ProviderPath, $PythonExe)))
    }
    else {
        $candidates = @(Get-Command python.exe, py.exe -CommandType Application -All -ErrorAction SilentlyContinue |
            Select-Object -ExpandProperty Source)
    }

    # Return the actual interpreter, even if discovery went through the py launcher.
    # ASCII output keeps Unicode paths intact under Windows PowerShell.
    $probe = 'import sys,base64,tkinter; root=tkinter.Tk(); root.withdraw(); root.destroy(); sys.exit(1) if sys.version_info < (3,12) else print(base64.b64encode(sys.executable.encode()).decode())'
    foreach ($candidate in $candidates) {
        if ($candidate -notmatch '^[a-z]:\\' -or $candidate -match '\\Microsoft\\WindowsApps\\(python|py)\.exe$' -or
            [IO.Path]::GetExtension($candidate) -ne '.exe') { continue }
        try {
            if ([IO.DriveInfo]::new([IO.Path]::GetPathRoot($candidate)).DriveType -notin 'Fixed', 'Removable', 'Ram' -or
                -not [IO.File]::Exists($candidate)) { continue }
        }
        catch { continue }
        $prefix = @()
        if ([IO.Path]::GetFileName($candidate) -eq 'py.exe') { $prefix = @('-3') }
        try {
            $output = & $candidate @prefix -B -I -S -c $probe 2>$null
            if ($LASTEXITCODE -ne 0 -or -not $output) { continue }
            $exe = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($output))
            if ($exe -match '^[a-z]:\\' -and [IO.DriveInfo]::new([IO.Path]::GetPathRoot($exe)).DriveType -in 'Fixed', 'Removable', 'Ram' -and [IO.File]::Exists($exe)) { return $exe }
        }
        catch { continue }
    }
    throw 'Python 3.12 or newer with working Tk is required. Specify the full interpreter path with -PythonExe.'
}

function Write-NewFile([string]$Path, [byte[]]$Bytes) {
    Assert-PlainPath $Path
    $stream = [IO.File]::Open($Path, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write)
    try { $stream.Write($Bytes, 0, $Bytes.Length) }
    finally { $stream.Dispose() }
    $created[$Path] = Get-Digest $Bytes
}

function Get-Digest([byte[]]$Bytes) {
    $hash = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($hash.ComputeHash($Bytes)).Replace('-', '') }
    finally { $hash.Dispose() }
}

$Destination = Get-LocalDirectory $Destination
if (Test-Path -LiteralPath $Destination) { throw "Destination already exists: $Destination" }
$runnerPath = "$Destination\run.ps1"
$skill = $null
if ($SkillRoot) {
    $SkillRoot = Get-LocalDirectory $SkillRoot
    $skillDir = "$SkillRoot\codex-review-team"
    Assert-PlainPath $skillDir
    if (Test-Path -LiteralPath $skillDir) { throw "Skill already exists: $skillDir" }
    if (("$skillDir\").StartsWith("$Destination\", [StringComparison]::OrdinalIgnoreCase) -or
        ("$Destination\").StartsWith("$skillDir\", [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Choose separate installation and skill directories.'
    }
    $template = "$PSScriptRoot\skills\codex-review-team\SKILL.md"
    Assert-PlainPath $template
    $content = [IO.File]::ReadAllText($template)
    if (-not $content.Contains('{{RUNNER}}')) { throw 'Missing {{RUNNER}} in skill template.' }
    $skillBytes = [Text.Encoding]::UTF8.GetBytes($content.Replace('{{RUNNER}}', $runnerPath))
    $skill = [ordered]@{ root = $SkillRoot; sha256 = Get-Digest $skillBytes }
}

# Stage an explicit, non-recursive allowlist before creating anything.
$files = [ordered]@{}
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
foreach ($name in $payload) {
    $path = "$PSScriptRoot\$name"
    Assert-PlainPath $path
    if (-not [IO.File]::Exists($path)) { throw "Incomplete source distribution. Missing $name" }
    $files[$name] = [IO.File]::ReadAllBytes($path)
}

$python = Find-Python
# Reuse run.ps1 when installed. Never rely on the PATH of a later Explorer session.
$launcher = [Text.Encoding]::ASCII.GetString($files['Start-Smart.cmd'])
$launcher = $launcher.Replace('set "CRT_INSTALLED=0"', 'set "CRT_INSTALLED=1"')
$files['Start-Smart.cmd'] = [Text.Encoding]::ASCII.GetBytes($launcher)
$runner = "`$python = @'`r`n$python`r`n'@`r`n" + @'
$entry = "$PSScriptRoot\review_team\__main__.py"
$forward = $args
if ($PSVersionTable.PSVersion -lt [version]'7.3' -or $PSNativeCommandArgumentPassing -eq 'Legacy') {
    # Legacy native argument binding drops empty strings and embedded quotes.
    $forward = @(foreach ($arg in $args) {
        '"' + (($arg -replace '(\\*)"', '$1$1""') -replace '(\\+)$', '$1$1') + '"'
    })
}
& $python -B -I -S -X utf8 $entry @forward
exit $LASTEXITCODE
'@
$files['run.ps1'] = [Text.Encoding]::UTF8.GetPreamble() + [Text.Encoding]::UTF8.GetBytes($runner)

$folders = @($Destination, "$Destination\review_team", "$Destination\docs",
             "$Destination\examples", "$Destination\examples\gain")
if ($skill) { $folders += $skillDir }
$createdDirs = @()
$created = @{}
try {
    foreach ($folder in $folders) {
        Assert-PlainPath $folder
        New-Item -ItemType Directory -Path $folder | Out-Null
        $createdDirs = @($folder) + $createdDirs
    }
    $hashes = [ordered]@{}
    foreach ($name in $files.Keys) {
        $path = "$Destination\$name"
        Write-NewFile $path $files[$name]
        $hashes[$name] = $created[$path]
    }
    if ($skill) { Write-NewFile "$skillDir\SKILL.md" $skillBytes }

    # The filename checks for manifest edits without storing state outside this install.
    $record = [ordered]@{ format = 1; destination = $Destination; files = $hashes; skill = $skill }
    $bytes = [Text.Encoding]::UTF8.GetBytes(($record | ConvertTo-Json -Depth 4))
    Write-NewFile "$Destination\.codex-review-team-$(Get-Digest $bytes).json" $bytes
}
catch {
    # A failed install may have created only a subset of the planned paths.
    $failure = $_
    foreach ($path in $created.Keys) {
        Assert-PlainPath $path
        if ([IO.File]::Exists($path) -and (Get-Digest ([IO.File]::ReadAllBytes($path))) -eq $created[$path]) {
            [IO.File]::Delete($path)
        }
    }
    foreach ($folder in $createdDirs) {
        Assert-PlainPath $folder
        if ([IO.Directory]::GetFileSystemEntries($folder).Length -eq 0) {
            [IO.Directory]::Delete($folder, $false)
        }
    }
    throw $failure
}
Write-Output "Installed runner: $runnerPath"
if ($skill) { Write-Output "Installed skill: $skillDir\SKILL.md" }
