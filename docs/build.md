# Installation and verification

## Verify a Windows download

Choose the asset ending in `-windows-x64.zip` on the [release page](https://github.com/Gordontbemean/codex-review-team/releases/tag/v0.3.0-beta.1). Save `SHA256SUMS.txt` in the same folder. Run these PowerShell commands from that folder.

```powershell
$file = 'codex-review-team-v0.3.0-beta.1-windows-x64.zip'
$folder = (Get-Location).ProviderPath
$hash = [Security.Cryptography.SHA256]::Create()
$stream = [IO.File]::OpenRead((Join-Path $folder $file))
try {
    $sum = [BitConverter]::ToString($hash.ComputeHash($stream)).Replace('-', '').ToLowerInvariant()
}
finally {
    $stream.Dispose()
    $hash.Dispose()
}
if ((Get-Content -LiteralPath '.\SHA256SUMS.txt') -cnotcontains "$sum  $file") {
    throw 'Checksum mismatch. Stop and check the download.'
}
"SHA-256 matches $file"
```

Both files come from the same publisher. This detects a different or damaged download. It cannot independently authenticate the author. The project scripts are unsigned. Run only code you trust and follow your organisation's security policy.

完整解压前，在保存压缩包和校验文件的目录中打开 PowerShell，运行以上命令。看到 `SHA-256 matches` 才表示下载内容与清单一致。若提示不匹配，请停止操作。项目脚本未签名，校验值不能独立证明发布者身份。请遵守设备的安全策略。

## Windows x64 package

Extract to a short local path outside cloud-sync folders. Keep the directory structure intact.

| Entry | Purpose |
| --- | --- |
| `Demo.cmd` | Four screens of simulated data. No sign-in or request to a model. |
| `Start.cmd` | Portable launcher. It tries to read account and model information from an installed Codex client. |
| `Install.cmd` | Installs in `%LOCALAPPDATA%\CodexReviewTeam-0.3.0-beta.1` and adds a Start menu shortcut where available. |
| `Uninstall.cmd` | Run from the original download after closing the app. Removes matching installed files and the unchanged shortcut. |

To skip the shortcut, run `.\Install.cmd --no-shortcut`. If the shortcut cannot be created, open the installed `Start.cmd` directly. Keep your jobs outside either copy. To uninstall after losing the original download, extract the **same verified version** again. Inspect remaining files yourself. If a file was in use, close the program and retry with the original package.

The package includes the official [Python 3.14.11 x64 runtime](https://www.python.org/ftp/python/3.14.11/python-3.14.11-amd64.zip) with Tk, the original licence and third-party notices. The installer leaves system Python, PATH and Codex preferences alone. To run the CLI example from the Windows package, use `.\support\python\python.exe -B -I -S .\support\app\review_team\__main__.py demo`.

## Source installation

Use the source ZIP or a checkout with Python 3.12, 3.13 or 3.14. The command-line tools use the standard library. The desktop interface and source installer require Tk. From the source root, open `Start-Smart.cmd` or run these commands in PowerShell. The second command starts account discovery.

```powershell
$entry = ".\review_team\__main__.py"
python -B -I -S $entry smart tour --lang en
python -B -I -S $entry smart ui --lang zh
```

You can install a separate copy with a trusted interpreter. Keep the original scripts for removal.

```powershell
$dest = Join-Path $env:LOCALAPPDATA 'CodexReviewTeam-0.3-beta'
$python = (Get-Command python.exe -CommandType Application).Source
.\install.ps1 -Destination $dest -PythonExe $python
& (Join-Path $dest 'run.ps1') smart tour --json
```

To register the optional Codex skill, read [the template](../skills/codex-review-team/SKILL.md) and supply `-SkillRoot` with your chosen local skills directory **during installation**. The installer refuses to overwrite an existing installation or skill. To uninstall, run the following command. If you installed the skill, include the same `-SkillRoot` argument when removing it.

```powershell
.\uninstall.ps1 -Destination $dest
```

## Test and build

Start in a clean source tree. The tests use temporary fixtures and simulated model responses. Run the installer test in both Windows PowerShell 5.1 and PowerShell 7.

```powershell
python -B -I -S -X utf8 -m unittest discover -s tests -v
.\Start-Smart.cmd --check
.\tools\test-install.ps1 -PythonExe (Get-Command python.exe).Source
python -B -I -S tools\build.py --out .\source.zip
```

The source archive uses the explicit file list in [build.py](../tools/build.py). To regenerate the four SVGs from the same scenes as the offline tour, run `python -B -I -S tools\draw_guide.py`.

To build the Windows ZIP, first obtain the runtime linked above. The [packager](../tools/windows_bundle.py) verifies its SHA-256 against a value pinned from the [Python Windows distribution index](https://www.python.org/ftp/python/index-windows.json). Both build scripts require new output paths.

```powershell
python -B -I -S tools\windows_bundle.py --runtime .\python-3.14.11-amd64.zip --out .\windows.zip
```

In an extracted Windows package, run `.\Demo.cmd --check` and `.\Start.cmd --check`. Each initialises its own hidden Tk interface and prints offline JSON. Neither runs a model. Verify the package with `.\support\python\python.exe -B -I -S .\support\app\tools\setup_windows.py check`.

The [Windows workflow](../.github/workflows/windows.yml) runs on manual dispatch and pull requests to main. Its jobs require a public repository and a standard Windows runner. There are no provider credentials, automatic uploads or release steps.
