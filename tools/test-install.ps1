#Requires -Version 5.1
param([string]$PythonExe)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Assert-True([bool]$Condition, [string]$Message) {
    if (-not $Condition) { throw $Message }
}

function Assert-Refused([scriptblock]$Action, [string]$Pattern) {
    try { & $Action | Out-Null }
    catch {
        if ($_.Exception.Message -notmatch $Pattern) { throw }
        return
    }
    throw "Expected refusal matching $Pattern"
}

function Remove-TestTree([string]$Path) {
    $full = [IO.Path]::GetFullPath($Path)
    if (-not ("$full\").StartsWith("$sandbox\", [StringComparison]::OrdinalIgnoreCase) -or
        ([IO.File]::GetAttributes($full) -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Unsafe fixture cleanup path: $full"
    }
    foreach ($dir in [IO.Directory]::GetDirectories($full)) { Remove-TestTree $dir }
    foreach ($file in [IO.Directory]::GetFiles($full)) { [IO.File]::Delete($file) }
    [IO.Directory]::Delete($full, $false)
}

function Get-RecordPath {
    $records = [IO.Directory]::GetFiles($dest, '.codex-review-team-*.json')
    Assert-True ($records.Length -eq 1) 'Expected one installation record'
    return $records[0]
}

$project = [IO.Path]::GetDirectoryName($PSScriptRoot)
$sandbox = "$project\.install-test-$([guid]::NewGuid().ToString('N'))"
$source = "$sandbox\source"
$dest = "$sandbox\app [test] $([char]0x6D4B)"
$skills = "$sandbox\skill collection"
$skill = "$skills\codex-review-team\SKILL.md"
$install = "$source\install.ps1"
$remove = "$source\uninstall.ps1"
$run = "$dest\run.ps1"
$options = @{ Destination = $dest }
if ($PythonExe) { $options.PythonExe = $PythonExe }
$oldPath = $env:PATH
New-Item -Path $sandbox -ItemType Directory | Out-Null
try {
    # Use a synthetic payload. Do not read any real skill or user configuration.
    foreach ($folder in 'docs', 'review_team', 'examples\gain', 'skills\codex-review-team') {
        [IO.Directory]::CreateDirectory("$source\$folder") | Out-Null
    }
    [IO.File]::Copy("$project\install.ps1", $install)
    [IO.File]::Copy("$project\uninstall.ps1", $remove)
    [IO.File]::WriteAllText("$source\review_team\__main__.py", @'
import json, os, sys
assert sys.version_info >= (3, 12)
assert sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
print(json.dumps([os.getcwd(), sys.argv[1:]]))
raise SystemExit(13 if '--fail' in sys.argv else 0)
'@)
    [IO.File]::WriteAllText("$source\skills\codex-review-team\SKILL.md", 'Run {{RUNNER}}')
    # Populate the remaining required files using the public runtime set.
    foreach ($folder in 'docs', 'review_team', 'examples\gain') {
        foreach ($path in [IO.Directory]::GetFiles("$project\$folder")) {
            $name = [IO.Path]::GetFileName($path)
            if ($name -ne '__main__.py') { [IO.File]::WriteAllText("$source\$folder\$name", 'fixture') }
        }
    }
    [IO.File]::Copy("$project\Start-Smart.cmd", "$source\Start-Smart.cmd")
    foreach ($sample in 'README.md', 'README.zh-CN.md', 'SECURITY.md', 'LICENSE', 'examples\gain\sample.json', 'examples\gain\text.txt',
                        'examples\gain\ignore.py', 'review_team\ignore.txt', 'review_team\extra.py', 'ignore.ps1') {
        [IO.File]::WriteAllText("$source\$sample", 'fixture')
    }

    Assert-Refused { & $install -Destination $dest -PythonExe "$sandbox\absent.exe" } 'Python 3\.12'
    Assert-True (-not (Test-Path -LiteralPath $dest)) 'Interpreter refusal created a destination'
    Assert-Refused { & $install @options -SkillRoot "$source\README.md" } '.'
    Assert-True (-not (Test-Path -LiteralPath $dest)) 'Invalid skill root left a partial installation'
    & $install @options -SkillRoot $skills
    Assert-True ($env:PATH -ceq $oldPath) 'PATH changed'
    Assert-True ([IO.File]::ReadAllText("$dest\Start-Smart.cmd").Contains('set "CRT_INSTALLED=1"')) 'Launcher did not bind to runner'
    try {
        $env:PATH = "$env:SystemRoot\System32"
        $launchOutput = & "$dest\Start-Smart.cmd" --check
        Assert-True ($LASTEXITCODE -eq 0) 'Installed launcher lost its configured Python'
        $launch = $launchOutput | ConvertFrom-Json
        Assert-True (($launch[1] -join ' ') -ceq 'smart demo') 'Unexpected installed launcher mode'
    }
    finally { $env:PATH = $oldPath }
    Assert-True ([IO.File]::ReadAllText($skill) -ceq "Run $run") 'Skill template was not resolved'
    foreach ($file in 'run.ps1', 'Start-Smart.cmd', 'review_team\smart.py', 'docs\preview.svg', 'docs\checks.zh-CN.svg', 'docs\routing.md', 'README.md', 'README.zh-CN.md', 'SECURITY.md', 'docs\workflow.md', 'LICENSE', 'examples\gain\job.json', 'examples\gain\report.txt', 'review_team\engine.py') {
        Assert-True ([IO.File]::Exists("$dest\$file")) "Missing $file"
    }
    foreach ($file in 'examples\gain\sample.json', 'examples\gain\text.txt', 'review_team\extra.py', 'examples\gain\ignore.py', 'review_team\ignore.txt', 'ignore.ps1') {
        Assert-True (-not [IO.File]::Exists("$dest\$file")) "Unexpected $file"
    }
    Assert-Refused { & $install @options } 'already exists'
    Assert-Refused { & $install -Destination "$sandbox\second" -SkillRoot $skills } 'Skill already exists'
    Assert-True (-not (Test-Path -LiteralPath "$sandbox\second")) 'Skill conflict created a destination'

    $argv = @('--flag', 'two words', '', 'quote" c', 'space \', 'a\"b', '--', "arg$([char]0x6D4B)")
    $json = & $run @argv
    Assert-True ($LASTEXITCODE -eq 0) 'Runner failed'
    $seen = $json | ConvertFrom-Json
    Assert-True ($seen[0] -eq (Get-Location).ProviderPath) 'Runner changed working directory'
    Assert-True ($seen[1].Count -eq $argv.Count) 'Argument count changed'
    for ($i = 0; $i -lt $argv.Count; $i++) {
        Assert-True ($seen[1][$i] -ceq $argv[$i]) "Argument $i changed"
    }
    & $run --fail | Out-Null
    Assert-True ($LASTEXITCODE -eq 13) 'Runner lost the exit code'
    Assert-Refused { & $remove -Destination $dest -SkillRoot "$sandbox\elsewhere" } 'does not match'
    Assert-True ([IO.File]::Exists($run)) 'Wrong skill root caused a partial uninstall'
    Assert-Refused { & $remove -Destination $dest } 'original -SkillRoot'
    Assert-True ([IO.File]::Exists($skill) -and [IO.File]::Exists($run)) 'Missing skill root broke a live runner'
    $busy = [IO.File]::Open("$dest\review_team\engine.py", 'Open', 'Read', 'None')
    try {
        Assert-Refused { & $remove -Destination $dest -SkillRoot $skills } '.'
        Assert-True ([IO.File]::Exists("$dest\Start-Smart.cmd")) 'A locked file caused partial removal'
        Assert-True ([IO.File]::Exists($run)) 'A locked file broke the runner'
    }
    finally { $busy.Dispose() }
    & $remove -Destination $dest -SkillRoot $skills
    Assert-True (-not [IO.Directory]::Exists($dest) -and -not [IO.File]::Exists($skill)) 'Incomplete cleanup'

    [IO.File]::Move("$source\examples\gain\check.py", "$source\check.saved")
    Assert-Refused { & $install @options } 'Incomplete source distribution'
    Assert-True (-not (Test-Path -LiteralPath $dest)) 'Missing files left a partial installation'
    [IO.File]::Move("$source\check.saved", "$source\examples\gain\check.py")
    & $install @options
    Assert-True ([IO.File]::Exists("$dest\examples\gain\check.py")) 'Missing example checker'
    $record = Get-RecordPath
    $original = [IO.File]::ReadAllBytes($record)
    [IO.File]::AppendAllText($record, ' ')
    Assert-Refused { & $remove -Destination $dest } 'manifest has changed'
    Assert-True ([IO.File]::Exists($run)) 'Changed manifest triggered deletion'
    [IO.File]::WriteAllBytes($record, $original)
    $outside = "$sandbox\outside"
    [IO.Directory]::CreateDirectory($outside) | Out-Null
    [IO.File]::WriteAllText("$outside\extra.py", 'fixture')

    # A checksum is not authentication. Reject an out-of-tree path even with a new checksum.
    $forged = [Text.Encoding]::UTF8.GetString($original).Replace('review_team\\engine.py', '..\\outside\\extra.py')
    [IO.File]::WriteAllText($record, $forged)
    $hash = [Security.Cryptography.SHA256]::Create()
    try { $digest = [BitConverter]::ToString($hash.ComputeHash([IO.File]::ReadAllBytes($record))).Replace('-', '') }
    finally { $hash.Dispose() }
    $renamed = "$dest\.codex-review-team-$digest.json"
    [IO.File]::Move($record, $renamed)
    Assert-Refused { & $remove -Destination $dest } 'Unexpected file'
    Assert-True ([IO.File]::Exists("$outside\extra.py") -and [IO.File]::Exists($run)) 'Allowed path traversal'
    [IO.File]::Move($renamed, $record)
    [IO.File]::WriteAllBytes($record, $original)

    [IO.Directory]::Move("$dest\review_team", "$dest\saved")
    $junction = "$dest\review_team"
    New-Item -ItemType Junction -Path $junction -Target $outside | Out-Null
    try {
        Assert-Refused { & $install -Destination "$junction\new" } 'reparse point'
        Assert-True (-not (Test-Path -LiteralPath "$outside\new")) 'Installed through a junction'
        Assert-Refused { & $remove -Destination $dest } 'reparse point'
        Assert-True ([IO.File]::Exists("$outside\extra.py") -and [IO.File]::Exists($run)) 'Followed a junction'
    }
    finally { [IO.Directory]::Delete($junction, $false) }
    [IO.Directory]::Move("$dest\saved", "$dest\review_team")
    & $remove -Destination $dest
    Assert-True (-not [IO.Directory]::Exists($dest)) 'Plain uninstall left files behind'

    & $install @options -SkillRoot $skills
    [IO.File]::WriteAllText("$dest\review_team\user.py", 'user')
    [IO.File]::WriteAllText("$dest\README.md", 'edited')
    [IO.File]::WriteAllText($skill, 'edited')
    & $remove -Destination $dest -SkillRoot $skills
    Assert-True ([IO.File]::ReadAllText("$dest\review_team\user.py") -ceq 'user') 'Untracked file removed'
    Assert-True ([IO.File]::ReadAllText("$dest\README.md") -ceq 'edited') 'Modified README removed'
    Assert-True ([IO.File]::ReadAllText($skill) -ceq 'edited') 'Modified skill removed'
    Assert-True (-not [IO.File]::Exists($run)) 'Unmodified runner retained'
}
finally { Remove-TestTree $sandbox }
Write-Output "PASS: isolated installation and removal on PowerShell $($PSVersionTable.PSVersion)"
