"""Exercise the Windows installer only inside a new synthetic directory."""
from contextlib import redirect_stderr
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import setup_windows as setup
from tools import windows_bundle as bundle


class WindowsBundle(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.source = self.home / "source"
        self.dest = self.home / "installed"
        self.shortcut = self.home / "start.lnk"
        self.files = {}
        for key in sorted(setup.TOP_LEVEL | {
            "support/python/python.exe", "support/python/pythonw.exe",
            "support/app/review_team/__main__.py", "support/app/LICENSE",
        }):
            data = ("test file " + key).encode()
            setup.write_new(setup.item(self.source, key), data)
            self.files[key] = setup.digest(data)
        self.meta = self.source / setup.META
        self.manifest()

    def manifest(self):
        self.meta.write_text(json.dumps(dict(version=setup.__version__, files=self.files)),
                             encoding="utf-8")

    def test_invalid_source_never_publishes_a_partial_installation(self):
        (self.source / "Start.cmd").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Changed file"):
            setup.install(self.source, self.dest, None)
        self.assertFalse(self.dest.exists())

    def test_decline_overwrite_and_keep_user_content(self):
        setup.install(self.source, self.dest, None)
        with self.assertRaisesRegex(ValueError, "Already installed"):
            setup.install(self.source, self.dest, None)
        (self.dest / "notes.txt").write_bytes(b"mine")
        (self.dest / "Read me.txt").write_bytes(b"changed")
        self.assertEqual(setup.remove(self.source, self.dest, None), ["Read me.txt"])
        self.assertEqual((self.dest / "notes.txt").read_bytes(), b"mine")
        self.assertEqual((self.dest / "Read me.txt").read_bytes(), b"changed")
        self.assertFalse((self.dest / "Start.cmd").exists())

    def test_missing_or_changed_records_refuse_removal(self):
        setup.install(self.source, self.dest, None)
        (self.dest / setup.META).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "original matching"):
            setup.remove(self.source, self.dest, None)
        (self.dest / setup.MARKER).unlink()
        with self.assertRaises(FileNotFoundError):
            setup.remove(self.source, self.dest, None)
        self.assertTrue((self.dest / "Start.cmd").is_file())

    def test_no_shortcut_works_without_roaming_profile(self):
        with patch.dict(os.environ, {"LOCALAPPDATA": str(self.home)}, clear=True):
            dest, link = setup.paths(False)
        self.assertIsNone(link)
        count, linked = setup.install(self.source, dest, link)
        self.assertEqual(count, len(self.files))
        self.assertFalse(linked)
        self.assertEqual(setup.remove(self.source, dest, link), [])
        self.assertFalse(dest.exists())
        self.assertIn(b"--no-shortcut", bundle.launcher("install"))

    def test_link_creation_failure_leaves_a_usable_app(self):
        with patch.object(setup, "create_link", side_effect=OSError), redirect_stderr(io.StringIO()):
            _, linked = setup.install(self.source, self.dest, self.shortcut)
        self.assertFalse(linked)
        self.assertTrue((self.dest / "Start.cmd").is_file())
        setup.remove(self.source, self.dest, None)
        self.assertFalse(self.dest.exists())

    def test_failed_shortcut_write_needs_no_profile_on_removal(self):
        original = setup.write_new
        def write(path, data):
            if path == self.shortcut:
                raise PermissionError("cannot save")
            original(path, data)
        with patch.object(setup, "create_link", return_value=b"fixture"), \
                patch.object(setup, "write_new", side_effect=write), redirect_stderr(io.StringIO()):
            _, linked = setup.install(self.source, self.dest, self.shortcut)
        self.assertFalse(linked)
        marker = json.loads((self.dest / setup.MARKER).read_bytes())
        self.assertIsNone(marker["shortcut"])
        self.assertEqual(setup.remove(self.source, self.dest, None), [])
        self.assertFalse(self.dest.exists())

    def test_modified_shortcut_is_never_removed(self):
        with patch.object(setup, "create_link", return_value=b"fixture"):
            setup.install(self.source, self.dest, self.shortcut)
        self.shortcut.write_bytes(b"personal")
        setup.remove(self.source, self.dest, self.shortcut)
        self.assertEqual(self.shortcut.read_bytes(), b"personal")

    def test_existing_link_stops_install_before_staging(self):
        self.shortcut.write_bytes(b"keep")
        with self.assertRaisesRegex(ValueError, "--no-shortcut"):
            setup.install(self.source, self.dest, self.shortcut)
        self.assertFalse(self.dest.exists())
        self.assertEqual(self.shortcut.read_bytes(), b"keep")

    def test_late_lock_is_checked_before_any_removal(self):
        setup.install(self.source, self.dest, None)
        def lock(path):
            if path.name == "pythonw.exe":
                raise PermissionError("locked")
        with patch.object(setup, "check_unused", side_effect=lock), self.assertRaises(PermissionError):
            setup.remove(self.source, self.dest, None)
        self.assertTrue(all((self.dest / key).is_file() for key in self.files))
        setup.remove(self.source, self.dest, None)
        self.assertFalse(self.dest.exists())

    @unittest.skipUnless(os.name == "nt", "Windows file sharing")
    def test_windows_open_file_preflight(self):
        setup.install(self.source, self.dest, None)
        with (self.dest / "support/python/pythonw.exe").open("rb"), self.assertRaises(OSError):
            setup.remove(self.source, self.dest, None)
        self.assertTrue(all((self.dest / key).is_file() for key in self.files))

    def test_windows_path_rules_reject_ambiguous_names(self):
        for key in ("../outside", "C:/remote", "support/python/../../z",
                    "support/app/AUX.txt", "support/app/y. ", "support/app/a:b",
                    "support/app//b", "support/app/*.py", "support/app\\x"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                setup.item(self.dest, key)
        self.files["start.cmd"] = self.files["Start.cmd"]
        self.manifest()
        with self.assertRaisesRegex(ValueError, "manifest"):
            setup.package(self.source)

    def test_reject_unpinned_runtime(self):
        with self.assertRaisesRegex(ValueError, "checksum"):
            list(bundle.entries(self.meta))

    def test_window_checks_exercise_both_graphical_paths(self):
        for mode in ("ui", "tour"):
            script = bundle.launcher(mode).decode("ascii")
            self.assertIn("pythonw.exe", script)
            self.assertIn("check-" + mode, script)
            self.assertIn("smart " + mode, script)
            self.assertNotIn("--send", script)


if __name__ == "__main__":
    unittest.main()
