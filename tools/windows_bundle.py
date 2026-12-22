"""Bundle first-party source and a local, pinned, unmodified PSF Windows runtime."""
import argparse
import hashlib
import json
import io
from pathlib import Path
import re
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from review_team import __version__
from tools.build import FILES

# Python.org Windows install manager index, PythonCore 3.14.11 x64.
RUNTIME = "https://www.python.org/ftp/python/3.14.11/python-3.14.11-amd64.zip"
PIN = "3cc72b5a42e613a1927f9fcf8c595760164fb488ec86db37bda4d6c6f0e75d6e"


def launcher(mode):
    command = r"""@echo off
setlocal
set "NoDefaultCurrentDirectoryInExePath=1"
set "CRT_HOME=%~dp0support"
set "CRT_APP=%CRT_HOME%\app\review_team\__main__.py"
set "CRT_PY=%CRT_HOME%\python"
"""
    if mode in ("ui", "tour"):
        command += r"""if /i "%~1"=="--check" (
  start "" /b /wait "%CRT_PY%\pythonw.exe" -B -I -S -X utf8 "%CRT_HOME%\app\tools\setup_windows.py" check-MODE
  if errorlevel 1 exit /b 1
  "%CRT_PY%\python.exe" -B -I -S -X utf8 "%CRT_APP%" smart tour --json
  if errorlevel 1 exit /b 1
  exit /b 0
)
""".replace("check-MODE", "check-" + mode)
        command += r'start "" "%CRT_PY%\pythonw.exe" -B -I -S -X utf8 "%CRT_APP%" smart ' + mode + "\n"
    else:
        command += r'echo Codex Review Team - ' + mode + ' ...\n'
        command += 'set "CRT_OPTION="\n'
        if mode == "install":
            command += 'if /i "%~1"=="--no-shortcut" set "CRT_OPTION=--no-shortcut"\n'
            command += 'if /i "%~2"=="--no-shortcut" set "CRT_OPTION=--no-shortcut"\n'
        command += r'"%CRT_PY%\python.exe" -B -I -S -X utf8 "%CRT_HOME%\app\tools\setup_windows.py" ' + mode + " %CRT_OPTION%\n"
        command += """set "CRT_EXIT=%ERRORLEVEL%"
if /i not "%~1"=="--quiet" pause
exit /b %CRT_EXIT%
"""
    return command.replace("\n", "\r\n").encode("ascii")


def entries(runtime):
    with runtime.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != PIN:
            raise ValueError("Runtime checksum mismatch. Use " + RUNTIME)
        stream.seek(0)
        with zipfile.ZipFile(stream) as archive:
            if not {"python.exe", "pythonw.exe", "LICENSE.txt", "DLLs/_tkinter.pyd"} <= set(archive.namelist()):
                raise ValueError("Expected the complete official Windows runtime.")
            for member in sorted(archive.namelist()):
                name = member.replace("\\", "/")
                if name.endswith("/"):
                    continue
                if re.search(r"(^|/)\.{1,2}(/|$)|:|^/|//", name):
                    raise ValueError("Unexpected runtime member")
                raw = archive.read(member)
                yield "support/python/" + name, raw
                # Tcl 9 embeds its licence files inside the DLLs. Also expose plain copies.
                for kind, binary in (("tcl", "DLLs/tcl90.dll"), ("tk", "DLLs/tcl9tk90.dll")):
                    if name == binary:
                        with zipfile.ZipFile(io.BytesIO(raw)) as embedded:
                            terms = embedded.read(kind + "_library/license.terms")
                        yield "support/python/" + kind + "-license.terms", terms
    for name in sorted(FILES):
        source = ROOT / name
        if not source.is_file() or source.resolve() != source or source.stat().st_nlink != 1:
            raise ValueError("Invalid source: " + name)
        data = source.read_bytes().replace(b"\r\n", b"\n")
        data.decode("utf-8")
        yield "support/app/" + name, data.replace(b"\n", b"\r\n") if name.endswith(".cmd") else data
    for name, mode in (("Install", "install"), ("Uninstall", "uninstall"), ("Start", "ui"), ("Demo", "tour")):
        yield name + ".cmd", launcher(mode)
    yield "Read me.txt", (
        "CODEX REVIEW TEAM  " + __version__ + "   |   WINDOWS x64\n\n"
        "Extract the entire folder first. Keep this download for removal.\n"
        "Use or redistribute the bundled Windows runtime only if you agree to its terms,\n"
        "including the Microsoft code restrictions in support/python/LICENSE.txt.\n"
        "See support/app/docs/provenance.md for notices. Project source is MIT-licensed.\n\n"
        "Demo.cmd           Take the offline tour. No sign-in or model use.\n"
        "Start.cmd          Use the portable launcher. Preview only is on by default.\n"
        "Install.cmd        Optional, install for your user and add a Start menu shortcut.\n"
        "                   Use Install.cmd --no-shortcut to skip the Start menu.\n"
        "Uninstall.cmd      Close the app first. Use this original, separate download.\n\n"
        "Read support/app/README.md and support/app/SECURITY.md before sending any task.\n"
        "Live generation, editing and Claude + Gemini end-to-end reviews remain unverified.\n"
        "Codex and Antigravity are optional external clients, not bundled.\n"
        "Python 3.14.11 and its notices are included unchanged in support/python/.\n\n"
        "请先完整解压，保留原始下载文件夹用于卸载。\n"
        "使用或再分发 Windows 运行环境前，请先阅读并同意 support/python/LICENSE.txt 中的适用条款。\n"
        "Demo.cmd 离线演示。Start.cmd 便携启动，默认仅检查。\n"
        "Install.cmd 安装至个人目录并添加开始菜单快捷方式。Uninstall.cmd 从原解压目录卸载。\n"
        "中文版说明在 support/app/README.zh-CN.md。真实生成、润色及 Claude 和 Gemini 双审联调待补。\n"
    ).replace("\n", "\r\n").encode("utf-8-sig")


def build(runtime, target):
    prefix = "CodexReviewTeam-" + __version__ + "/"
    hashes, seen = {}, set()

    def add(archive, name, content):
        if name.casefold() in seen:
            raise ValueError("Duplicate release entry.")
        seen.add(name.casefold())
        info = zipfile.ZipInfo(prefix + name, (2026, 1, 1, 0, 0, 0))
        info.create_system = 3
        info.external_attr = 0o100644 << 16
        archive.writestr(info, content, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)

    with target.open("xb") as stream:
        with zipfile.ZipFile(stream, "w") as archive:
            for name, content in entries(runtime):
                add(archive, name, content)
                hashes[name] = hashlib.sha256(content).hexdigest()
            manifest = json.dumps({"version": __version__, "files": hashes}, sort_keys=True,
                                  separators=(",", ":")).encode()
            add(archive, "support/package.json", manifest)
    with zipfile.ZipFile(target) as archive:
        if (len(archive.namelist()) != len(hashes) + 1 or
                archive.read(prefix + "support/package.json") != manifest or
                any(hashlib.sha256(archive.read(prefix + n)).hexdigest() != h for n, h in hashes.items())):
            raise ValueError("Package check failed.")
    print(f"Verified {len(hashes)} files. SHA-256 {hashlib.sha256(target.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--runtime", required=True, type=Path, help="Already downloaded from " + RUNTIME)
    cli.add_argument("--out", required=True, type=Path, help="A new, non-existing ZIP file.")
    args = cli.parse_args()
    try:
        build(args.runtime, args.out)
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        cli.error(str(exc))
