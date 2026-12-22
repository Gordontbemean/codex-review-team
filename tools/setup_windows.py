"""Per-user installation from the extracted Windows release. No network or elevation."""
import argparse
import hashlib
import ctypes
import json
import os
from pathlib import Path, PureWindowsPath
import stat
import subprocess
import sys
import tempfile

BUNDLE = Path(__file__).absolute().parents[3]
APP = BUNDLE / 'support' / 'app'
if __name__ == "__main__":
    sys.path.insert(0, str(APP))
from review_team import __version__


META = "support/package.json"
MARKER = "support/installation.json"
TITLE = "Codex Review Team " + __version__
RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
    prefix + digit for prefix in ("COM", "LPT") for digit in "0123456789¹²³"
}
TOP_LEVEL = {"Start.cmd", "Demo.cmd", "Install.cmd", "Uninstall.cmd", "Read me.txt"}


def require(value, why):
    if not value:
        raise ValueError(why)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def local(path):
    """Reject network paths, linked components and redirections, including in parents."""
    path = Path(path)
    require(path.is_absolute() and path != path.parent and ".." not in path.parts
            and not str(path).startswith(("//", "\\\\")), "Expected a local folder.")
    if os.name == "nt":
        require(ctypes.windll.kernel32.GetDriveTypeW(path.anchor) in (2, 3, 6),
                "Choose a local drive.")
    for part in (*reversed(path.parents), path):
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        require(not (stat.S_ISLNK(info.st_mode) or
                     getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT),
                "A linked installation path is not allowed.")
    return path


def item(root, key):
    """Join a strictly relative manifest key to a previously checked local root."""
    require(isinstance(key, str) and key.isprintable(), "Invalid package key.")
    name = PureWindowsPath(key)
    parts = key.split("/")
    require(not name.drive and not name.root and "\\" not in key and ":" not in key and
            all(x and x not in (".", "..") and x == x.rstrip(". ") for x in parts),
            "Invalid package path.")
    require(not any(set(x) & set('<>"|?*') or
                    x.split(".")[0].strip().upper() in RESERVED for x in parts),
            "Reserved package path.")
    require(key in TOP_LEVEL or key in (META, MARKER)
            or key.startswith(("support/python/", "support/app/")), "Unexpected package file.")
    candidate = root.joinpath(*parts)
    require(candidate.is_relative_to(root), "Unexpected parent.")
    return local(candidate)


def paths(with_shortcut=True):
    base = local(os.environ["LOCALAPPDATA"])
    destination = local(base / ("CodexReviewTeam-" + __version__))
    if not with_shortcut:
        return destination, None
    programs = local(Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs")
    return destination, local(programs / (TITLE + ".lnk"))


def package(root):
    raw = item(root, META).read_bytes()
    info = json.loads(raw)
    require(info["version"] == __version__, "Release versions differ.")
    files = info["files"]
    required = TOP_LEVEL | {"support/python/python.exe", "support/python/pythonw.exe",
                            "support/app/review_team/__main__.py", "support/app/LICENSE"}
    require(isinstance(files, dict) and required <= set(files) and
            not {META, MARKER}.intersection(files) and
            len(files) == len({n.casefold() for n in files}), "Incomplete package manifest.")
    for key, expected in files.items():
        item(root, key)
        require(isinstance(expected, str) and len(expected) == 64 and
                all(c in "0123456789abcdef" for c in expected), "Invalid file digest.")
    return raw, files


def write_new(path, raw):
    path.parent.mkdir(exist_ok=True, parents=True)
    local(path)
    with path.open("xb") as stream:
        stream.write(raw)


def create_link(destination, scratch):
    """Create a Start menu shortcut as a file. Nothing is launched."""
    script = r"""
$ErrorActionPreference='Stop'
$dir=$env:CRT_INSTALL
$ws=New-Object -ComObject WScript.Shell
$sh=$ws.CreateShortcut($env:CRT_GUIDE_LINK)
$sh.TargetPath=Join-Path $dir 'support\python\pythonw.exe'
$sh.Arguments='-B -I -S -X utf8 "'+(Join-Path $dir 'support\app\review_team\__main__.py')+'" smart ui'
$sh.WorkingDirectory=$dir
$sh.Description='Codex Review Team | Preview only on startup'
$sh.Save()
"""
    ps = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    output = scratch / "start.lnk"
    env = dict(os.environ, CRT_INSTALL=str(destination), CRT_GUIDE_LINK=str(output))
    subprocess.run([str(ps), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script],
                   cwd=scratch, env=env, stdin=subprocess.DEVNULL, capture_output=True, check=True,
                   timeout=35, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return output.read_bytes()


def install(source, destination, shortcut):
    source, destination = local(source), local(destination)
    require(not os.path.lexists(destination), "Already installed. Move or remove the previous copy first.")
    if shortcut:
        shortcut = local(shortcut)
        require(not os.path.lexists(shortcut), "Shortcut already exists. To keep it, use Install.cmd --no-shortcut.")
    raw, files = package(source)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="crt-", dir=destination.parent) as tmp:
        scratch = local(Path(tmp))
        stage = scratch / "installed"
        stage.mkdir()
        for name, expected in files.items():
            content = item(source, name).read_bytes()
            require(digest(content) == expected, "Changed file in distribution: " + name)
            write_new(item(stage, name), content)
        write_new(item(stage, META), raw)
        link = b""
        if shortcut:
            try:
                link = create_link(destination, scratch)
                require(link, "Could not create shortcut.")
            except (OSError, KeyError, ValueError, subprocess.SubprocessError):
                print("Start menu unavailable. Continuing without a shortcut.", file=sys.stderr)
                shortcut = None
        marker = dict(package=digest(raw), shortcut=None)
        original = json.dumps(marker, sort_keys=True).encode()
        write_new(item(stage, MARKER), original)
        require(not os.path.lexists(destination), "Destination exists.")
        stage.rename(destination)
        if shortcut:
            saved = False
            try:
                updated = scratch / "linked.json"
                marker["shortcut"] = digest(link)
                write_new(updated, json.dumps(marker, sort_keys=True).encode())
                write_new(shortcut, link)
                saved = True
                installed = item(destination, MARKER)
                require(installed.read_bytes() == original, "Installation record changed.")
                updated.replace(installed)
            except (OSError, ValueError):
                if saved:
                    print("Shortcut created but untracked. Remove it manually.", file=sys.stderr)
                else:
                    print("Shortcut unavailable. Use the installed Start.cmd.", file=sys.stderr)
                shortcut = None
    return len(files), bool(shortcut)


def check_unused(path):
    """Probe delete access before the first removal, including locked runtime files."""
    if os.name != "nt":
        return
    from ctypes import wintypes as wt
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = (wt.LPCWSTR, wt.DWORD, wt.DWORD, wt.LPVOID, wt.DWORD, wt.DWORD, wt.HANDLE)
    create.restype = wt.HANDLE
    # DELETE access with sharing disabled, OPEN_EXISTING. Never create or truncate.
    handle = create(str(path), 0x10000, 0, None, 3, 0, None)
    if handle == wt.HANDLE(-1).value:
        raise OSError("File in use or protected. Close the program and retry from the download.")
    kernel.CloseHandle.argtypes = (wt.HANDLE,)
    kernel.CloseHandle(handle)


def remove(source, destination, shortcut):
    """Only remove installed bytes verified against this separate, matching release."""
    source, destination = local(source), local(destination)
    require(not source.is_relative_to(destination),
            "Use Uninstall.cmd from the original extracted download.")
    raw, files = package(source)
    meta, record = item(destination, META), item(destination, MARKER)
    marker = json.loads(record.read_bytes())
    require(marker["package"] == digest(raw) and meta.read_bytes() == raw,
            "Use the original matching download. No files removed.")
    plan = [(item(destination, name), expected) for name, expected in files.items()]
    if marker.get("shortcut"):
        require(shortcut is not None, "Expected the original shortcut location.")
        plan.append((local(shortcut), marker["shortcut"]))
    retained, dirs, verified = [], {destination}, []
    for record_path in (meta, record):
        check_unused(record_path)
    for path, expected in plan:
        if path.is_relative_to(destination):
            dirs.update(p for p in path.parents if p.is_relative_to(destination))
        local(path)
        if not os.path.lexists(path):
            continue
        if path.is_file() and digest(path.read_bytes()) == expected:
            check_unused(path)
            verified.append((path, expected))
        else:
            retained.append(path.name)
    for path, expected in verified:
        # A file could have changed between the preflight and this pass.
        if local(path).is_file() and digest(path.read_bytes()) == expected:
            path.unlink()
        else:
            retained.append(path.name)
    if not retained:
        local(meta).unlink()
        local(record).unlink()
    for folder in sorted(dirs, key=lambda p: len(p.parts), reverse=True):
        if local(folder).is_dir() and not any(folder.iterdir()):
            folder.rmdir()
    return retained


def check_gui(mode):
    """Exercise the actual widgets without showing a window or loading an account."""
    if mode == "check-tour":
        from review_team.tour import show
        show(hidden=True)
    else:
        from review_team.desktop import Desk, tk
        root = tk.Tk()
        root.withdraw()
        desk = Desk(root, language="en", autoload=False)
        root.update_idletasks()
        require(desk.preview_only.get() and desk.send["state"] == "disabled",
                "Unexpected startup state.")
        desk.close()


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("install", "uninstall", "check", "check-ui", "check-tour"))
    cli.add_argument("--no-shortcut", action="store_true")
    args = cli.parse_args()
    try:
        require(os.name == "nt", "Windows is required.")
        root = local(BUNDLE)
        if args.action in ("check-ui", "check-tour"):
            check_gui(args.action)
            return 0
        if args.action == "check":
            _, files = package(root)
            for key, expected in files.items():
                require(digest(item(root, key).read_bytes()) == expected,
                        "Changed file in distribution: " + key)
            print("PACKAGE_OK", __version__, len(files))
            return 0
        destination, shortcut = paths(False)
        if args.action == "install":
            if not args.no_shortcut:
                try:
                    _, shortcut = paths()
                except (KeyError, OSError, ValueError):
                    print("Cannot use the Start menu. Installing without a shortcut.", file=sys.stderr)
            _, linked = install(root, destination, shortcut)
            print("Installed in", destination)
            print("Open", TITLE, "from Start." if linked else "using Start.cmd in the installed folder.")
        else:
            if json.loads(item(destination, MARKER).read_bytes()).get("shortcut"):
                _, shortcut = paths()
            retained = remove(root, destination, shortcut)
            print("Uninstall finished. Review history and personal jobs were left alone.")
            if retained or destination.exists():
                print("Modified or additional files retained. Inspect", destination)
        return 0
    except (OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError) as exc:
        if args.action == "uninstall":
            print("Close the app and retry from the original extracted package.", file=sys.stderr)
        print("Setup stopped:", exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
