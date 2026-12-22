"""Render the same local walkthrough that appears in the desktop application."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from review_team import tour


def main():
    for zh, suffix in ((False, ""), (True, ".zh-CN")):
        data = tour.examples(zh)
        for index, name in ((2, "preview"), (3, "checks")):
            dest = ROOT / "docs" / f"{name}{suffix}.svg"
            dest.write_text(tour.svg(index, data, zh), encoding="utf-8", newline="\n")
            print(dest.name)


if __name__ == "__main__":
    main()
