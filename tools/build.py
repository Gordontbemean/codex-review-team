"""Create a deterministic, allowlisted source ZIP. Does not publish or use Git."""

import argparse
import hashlib
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from review_team import __version__


# An explicit file list keeps working copies, review state and personal configuration out.
FILES = """
.gitattributes
.github/workflows/windows.yml
.gitignore
LICENSE
README.md
README.zh-CN.md
SECURITY.md
Start-Smart.cmd
docs/antigravity.md
docs/build.md
docs/release.md
docs/routing.md
docs/workflow.md
docs/provenance.md
examples/gain/before.txt
examples/gain/brief.txt
examples/gain/check.py
examples/gain/job.json
examples/gain/measurements.json
examples/gain/quality.json
examples/gain/report.txt
install.ps1
review_team/__init__.py
review_team/__main__.py
review_team/antigravity.py
review_team/smart.py
review_team/desktop.py
review_team/tour.py
review_team/routing.py
review_team/codex_client.py
review_team/edit_guard.py
review_team/engine.py
review_team/judge_eval.py
review_team/packet.py
review_team/quality.py
skills/codex-review-team/SKILL.md
tests/test_antigravity.py
tests/test_codex_client.py
tests/test_routing.py
tests/test_desktop.py
tests/test_tour.py
tests/test_windows_bundle.py
tests/test_edit_guard.py
tests/test_engine.py
tests/test_judge_eval.py
tests/test_packet.py
tests/test_quality.py
tools/build.py
tools/test-install.ps1
tools/draw_guide.py
tools/setup_windows.py
tools/windows_bundle.py
docs/preview.svg
docs/preview.zh-CN.svg
docs/checks.svg
docs/checks.zh-CN.svg
uninstall.ps1
""".split()


def build(archive):
    entries = {}
    prefix = f"codex-review-team-v{__version__}/"
    for name in sorted(FILES):
        source = ROOT / name
        if not source.is_file() or source.resolve() != source or source.stat().st_nlink != 1:
            raise ValueError("Invalid source: " + name)
        # Canonicalise line endings even after a Windows Git checkout.
        raw = source.read_bytes().replace(b"\r\n", b"\n")
        if not raw.strip() or "\x00" in raw.decode("utf-8"):
            raise ValueError("Expected UTF-8 source text: " + name)
        entries[prefix + name] = raw.replace(b"\n", b"\r\n") if name.endswith(".cmd") else raw
    if len(entries) != len(FILES):
        raise ValueError("Duplicate archive member")

    with archive.open("xb") as stream:
        with zipfile.ZipFile(stream, "w") as z:
            for name, payload in entries.items():
                info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                z.writestr(info, payload, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(archive) as z:
        if z.namelist() != list(entries) or any(z.read(k) != v for k, v in entries.items()):
            raise ValueError("Archive verification failed")
    print(f"Verified {len(entries)} files. SHA-256 {hashlib.sha256(archive.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", required=True, type=Path, help="New ZIP path. Existing files are never replaced.")
    args = cli.parse_args()
    try:
        build(args.out)
    except (ValueError, OSError, zipfile.BadZipFile) as exc:
        cli.error(str(exc))
