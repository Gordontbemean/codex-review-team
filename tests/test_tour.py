"""The preview and tutorial use real local checks and no model calls."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as xml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from review_team import tour


class Tour(unittest.TestCase):
    def test_in_memory_and_denied_network(self):
        with patch("subprocess.Popen", side_effect=AssertionError("Unexpected client")), \
                patch("socket.socket", side_effect=AssertionError("Unexpected network")):
            data = tour.examples()
        self.assertEqual(data["status"], "SIMULATED")
        self.assertFalse(data["sent"] or data["approval"] or data["network"])
        self.assertEqual([r["model"] for r in data["cases"]],
                         ["gpt-6.2-sol", "gpt-6.1-terra", "gpt-6.3-astra"])
        self.assertEqual([r["effort"] for r in data["cases"]], ["medium", "medium", "max"])
        self.assertEqual(set(data["reviewers"].values()), {"PENDING"})
        self.assertEqual(data["checks"]["wrong_calculation"], "FAIL")
        self.assertEqual(data["checks"]["prediction_changed_to_measurement"], "BLOCKED")
        self.assertEqual(data["checks"]["receipts_written"], 0)

    def test_previews_match_offline_view(self):
        for zh, suffix in ((False, ""), (True, ".zh-CN")):
            data = tour.examples(zh)
            for i in range(4):
                raw = tour.svg(i, data, zh)
                tree = xml.fromstring(raw)
                self.assertTrue(all(el.tag.rsplit("}", 1)[-1] in ("svg", "text", "rect", "title")
                                    for el in tree.iter()))
                self.assertNotIn("href", raw)
                for el in tree:
                    if "x" in el.attrib:
                        self.assertLess(int(el.attrib["x"]), 1040)
                        self.assertLess(int(el.attrib["y"]), 544)
                if i >= 2:
                    name = ("preview" if i == 2 else "checks") + suffix + ".svg"
                    self.assertEqual((ROOT / "docs" / name).read_text(encoding="utf-8"), raw)

    def test_unicode_in_legacy_pipes(self):
        r = subprocess.run([sys.executable, "-B", "-I", "-S", str(ROOT/"review_team/__main__.py"),
                            "smart", "tour", "--json", "--lang", "zh"], capture_output=True,
                           env=dict(os.environ, PYTHONIOENCODING="cp1252"), timeout=25,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(r.returncode, 0)
        self.assertIn("终审", json.loads(r.stdout.decode("ascii"))["cases"][2]["task"])


if __name__ == "__main__":
    unittest.main()
