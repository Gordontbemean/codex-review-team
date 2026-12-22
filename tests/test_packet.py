"""Packet regression tests use disposable copies of the bundled synthetic example."""
import base64
import hashlib
import io
import json
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from review_team import packet


# A single-pixel PNG, with no EXIF metadata.
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def archive(*entries, body=b"sample data"):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as stream:
        for name in entries:
            stream.writestr(name, b"" if isinstance(name, str) and name.endswith("/") else body)
    return output.getvalue()


class PacketTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        for name in ("brief.txt", "report.txt", "measurements.json", "before.txt", "quality.json", "job.json"):
            (self.root / name).write_bytes((ROOT / "examples" / "gain" / name).read_bytes())
        self.path = self.root / "job.json"
        self.job = json.loads(self.path.read_text(encoding="utf-8-sig"))

    def freeze(self, **changes):
        self.path.write_text(json.dumps({**self.job, **changes}), encoding="utf-8")
        return packet.freeze(self.path)

    def test_preflight_scope(self):
        (self.root / "private-notes.txt").write_bytes(b"\xff")
        frozen = self.freeze()
        preview = frozen.preview()
        self.assertEqual(frozen.path, self.path)
        self.assertEqual(preview["status"], "PREFLIGHT_ONLY")
        self.assertIs(preview["approval"], False)
        self.assertEqual(preview["scope"], "synthetic")
        self.assertEqual(preview["shared_files"], ["brief.txt", "measurements.json", "report.txt"])
        self.assertEqual(preview["purpose"], frozen.job["purpose"])
        self.assertEqual(preview["facts"], ["output"])
        self.assertEqual(preview["requirements"], ["R1", "R2"])
        digest = hashlib.sha256((self.root / "report.txt").read_bytes()).hexdigest()
        self.assertEqual(preview["artifacts"], {"report.txt": digest})
        self.assertNotIn(str(self.root), str(preview))
        self.assertNotIn("countercheck", json.dumps(frozen.evidence))

    def test_shared_fact_id_is_screened_before_dispatch(self):
        path = self.root / "quality.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["facts"][0]["id"] = "ghp_" + "a" * 20
        path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "credential"):
            self.freeze()

    def test_version_binds_public_and_local_inputs(self):
        initial = self.freeze().version
        self.assertRegex(initial, r"^[a-f0-9]{64}$")
        (self.root / "unlisted.txt").write_bytes(b"extra material")
        self.assertEqual(self.freeze().version, initial)
        self.assertNotEqual(self.freeze(purpose="Check the units").version, initial)
        for name in ("brief.txt", "report.txt", "measurements.json", "quality.json", "before.txt"):
            path = self.root / name
            data = path.read_bytes()
            with self.subTest(name=name):
                path.write_bytes(data + b"\n")
                self.assertNotEqual(self.freeze().version, initial)
                path.write_bytes(data)
        self.assertEqual(self.freeze().version, initial)

    def test_artifact_bytes_affect_version_without_being_shared(self):
        path = self.root / "final.zip"
        entries = [dict(source=path.name, target="output.zip", members=["a.txt"], copies=["report.txt"])]
        path.write_bytes(archive("a.txt", body=b"first version"))
        first = self.freeze(artifacts=entries)
        self.assertNotIn(path.name, first.evidence)
        self.assertEqual(set(first.outputs), {"output.zip"})
        path.write_bytes(archive("a.txt", body=b"second version"))
        second = self.freeze(artifacts=entries)
        self.assertNotEqual(first.version, second.version)
        self.assertNotEqual(first.outputs, second.outputs)
        bind = ("BIND " + json.dumps(first.bindings["output.zip"])).encode()
        with self.assertRaises(ValueError):
            packet.check_bindings(second, bind)

    def test_checker_must_bind_every_binary_to_reviewed_copies(self):
        specs, rows = [], []
        copies = ["report.txt", "measurements.json"]
        for i in (1, 2):
            filename = f"work{i}.zip"
            data = archive("a.txt", body=f"version {i}".encode())
            (self.root / filename).write_bytes(data)
            specs.append(dict(source=filename, target=filename, members=["a.txt"], copies=copies))
            rows.append(dict(
                target=filename,
                sha256=hashlib.sha256(data).hexdigest(),
                copies={name: hashlib.sha256((self.root / name).read_bytes()).hexdigest() for name in copies},
            ))
        frozen = self.freeze(artifacts=specs)

        def output(*records):
            return ("Checker running\n" + "".join("BIND " + json.dumps(r) + "\n" for r in records)).encode()

        packet.check_bindings(frozen, output(*reversed(rows)))
        packet.check_bindings(self.freeze(), b"no binary files")
        with self.assertRaises(ValueError):
            packet.check_bindings(self.freeze(), output(rows[0]))
        for raw in [b"", b"BIND null", output(rows[0]), output(*rows, rows[0]),
                    output(rows[0], {**rows[1], "target": "different.zip"}),
                    output(rows[0], {**rows[1], "copies": {}}),
                    output(rows[0], {**rows[1], "sha256": "0" * 64})]:
            with self.subTest(raw=raw[:30]), self.assertRaises(ValueError):
                packet.check_bindings(frozen, raw)

    def test_manifest_rejections(self):
        for change in (dict(share="private"), dict(makers=[]), dict(makers=["claude"]),
                       dict(files=[]), dict(files=["report.txt", "REPORT.txt"]),
                       dict(files=["job.json"]), dict(files=["QUALITY.json"]),
                       dict(files=["brief.txt"]), dict(files=[".hidden.txt"]),
                       dict(files=["missing.txt"]), dict(artifacts=[]), dict(unexpected=True)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.freeze(**change)
        self.path.write_text('{"files": [], "files": []}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Duplicate JSON field"):
            packet.freeze(self.path)

    def test_path_and_alias_rejections(self):
        for name in ("", "/a", "x:/a", "a/", "./b", "a//b", "a/../b", "a\\b", "a/b:stream",
                     "x/CON.txt", "aux", "a .", "a ", "a\x00b", "*", "a" * 513, None):
            with self.subTest(name=name), self.assertRaises(ValueError):
                packet.name_key(name)
        with self.assertRaises(ValueError):
            packet.unique(["folder/café.txt", "Folder/Cafe\u0301.txt"])
        self.assertEqual(packet.name_key("Folder/Notes.txt"), "folder/notes.txt")

    def test_linked_inputs_are_rejected(self):
        link = self.root / "copy.txt"
        try:
            link.hardlink_to(self.root / "before.txt")
        except OSError as exc:
            self.skipTest(f"Hard links unavailable in temporary directory ({exc.errno})")
        with self.assertRaises(ValueError):
            packet.read(self.root, link.name)

    def test_brief_numbering_and_separation(self):
        brief = self.root / "brief.txt"
        for content in ("R2 Start here", "R1 One\nR3 Three", "R1", "R1 One\nR1 Two",
                        "\n".join(f"R{i+1} Task" for i in range(25))):
            with self.subTest(content=content), self.assertRaises(ValueError):
                brief.write_text(content, encoding="utf-8")
                self.freeze()
        brief.write_text("R1 Calculate gain", encoding="utf-8")
        (self.root / "copy.txt").write_bytes(brief.read_bytes())
        with self.assertRaisesRegex(ValueError, "separate"):
            self.freeze(files=[*self.job["files"], "copy.txt"])

    def test_private_files_cannot_be_shared_or_released(self):
        with self.assertRaises(ValueError):
            self.freeze(files=[*self.job["files"], "before.txt"])
        for name in ("before.txt", "quality.json", "brief.txt", "job.json"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.freeze(artifacts=[dict(source=name, target=name)])

    def test_renamed_private_copies_rejected(self):
        copy = self.root / "extra.txt"
        for name in ("quality.json", "before.txt"):
            copy.write_bytes((self.root / name).read_bytes())
            with self.subTest(name=name, role="review"), self.assertRaises(ValueError):
                self.freeze(files=[*self.job["files"], copy.name])
            with self.subTest(name=name, role="release"), self.assertRaises(ValueError):
                self.freeze(artifacts=[dict(source=copy.name, target=copy.name)])
        (self.root / "before.txt").write_bytes((self.root / "report.txt").read_bytes())
        with self.assertRaises(ValueError):
            self.freeze()

    def test_sensitive_content_and_text_limits(self):
        self.freeze(purpose="Check the citation to https://example.org/article")
        for text in ("", "  ", "person@example.invalid", "Patient ID", r"X:\folder\file.txt", "a\x00b"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.freeze(purpose=text)
        path = self.root / "extra.txt"
        for data in (b"", b"\xff", b"x" * 175_001, b"Open the staged picture image7.png",
                     b"person@example.invalid"):
            with self.subTest(data=data[:24]), self.assertRaises(ValueError):
                path.write_bytes(data)
                self.freeze(files=[*self.job["files"], path.name])

    def test_image_clearance_staging_and_limits(self):
        path = self.root / "chart.png"
        files = [path.name, *self.job["files"]]
        path.write_bytes(PNG)
        for clearance in (False, 1, "true"):
            with self.subTest(clearance=clearance), self.assertRaises(ValueError):
                self.freeze(files=files, images_cleared=clearance)
        frozen = self.freeze(files=files, images_cleared=True)
        self.assertEqual(frozen.images, {"image1.png": PNG})
        self.assertEqual(frozen.evidence[path.name], "Open the staged picture image1.png")
        self.assertEqual(frozen.evidence.spec["images"], ["image1.png"])
        self.assertNotIn(path.name, frozen.evidence.spec["texts"])
        for data in (b"invalid header", PNG + b"eXIf", PNG + b"Exif\x00"):
            with self.subTest(data=data[-10:]), self.assertRaises(ValueError):
                path.write_bytes(data)
                self.freeze(files=files, images_cleared=True)

    def test_image_aliases_and_deliverables(self):
        (self.root / "figure.png").write_bytes(PNG)
        # The preflight inspects signatures and aliasing, not JPEG decoding.
        (self.root / "photo.jpeg").write_bytes(b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + bytes(9) + b"\xff\xd9")
        artifacts = [dict(source="figure.png", target="plot.png")]
        frozen = self.freeze(files=[*self.job["files"], "figure.png", "photo.jpeg"],
                             images_cleared=True, artifacts=artifacts)
        self.assertEqual(frozen.evidence.spec["images"], ["image3.png", "image4.jpg"])
        self.assertEqual(frozen.outputs["plot.png"], hashlib.sha256(PNG).hexdigest())
        with self.assertRaises(ValueError):
            self.freeze(artifacts=artifacts)

    def test_release_target_constraints(self):
        def item(target, source="report.txt", **extra):
            return dict(source=source, target=target, **extra)

        (self.root / "unreviewed.txt").write_bytes(b"unreviewed work")
        for artifacts in ([item("out.txt", "unreviewed.txt")],
                          [item("nested/out.txt")], [item("out.pdf")], [item(".hidden.txt")],
                          [item("out.txt", members=[])], [item("out.txt"), item("more.txt")],
                          [item("out.txt"), item("OUT.txt", "brief.txt")]):
            with self.subTest(artifacts=artifacts), self.assertRaises(ValueError):
                self.freeze(artifacts=artifacts)

    def test_zip_release_declares_exact_file_set(self):
        path = self.root / "work.zip"
        data = archive("figures/", "figures/a.txt", "report.txt")
        path.write_bytes(data)
        item = dict(source=path.name, target="submission.zip", copies=["report.txt"])
        members = ["report.txt", "figures/a.txt"]
        frozen = self.freeze(artifacts=[dict(item, members=members)])
        self.assertEqual(frozen.outputs, {"submission.zip": hashlib.sha256(data).hexdigest()})
        with self.assertRaises(ValueError):
            self.freeze(artifacts=[item])
        with self.assertRaises(ValueError):
            self.freeze(artifacts=[dict(source=path.name, target=item["target"], members=members)])
        for copies in ([], ["missing.txt"], ["brief.txt"], ["report.txt", "report.txt"]):
            with self.subTest(copies=copies), self.assertRaises(ValueError):
                self.freeze(artifacts=[dict(item, members=members, copies=copies)])
        for names in ([], ["report.txt"], members + ["extra.txt"], members + ["Report.TXT"]):
            with self.subTest(names=names), self.assertRaises(ValueError):
                self.freeze(artifacts=[dict(item, members=names)])

    def test_zip_contains_renamed_private_files(self):
        for name in ("before.txt", "quality.json", "brief.txt"):
            hidden = (self.root / name).read_bytes()
            (self.root / "bad.zip").write_bytes(archive("copy.txt", body=hidden))
            with self.assertRaisesRegex(ValueError, "embedded in ZIP"):
                self.freeze(artifacts=[dict(source="bad.zip", target="out.zip",
                                           members=["copy.txt"], copies=["report.txt"])])

    def test_zip_invalid_members_and_checksum(self):
        for names in (["A.txt", "a.txt"], ["../outside.txt"], ["x:/file"], ["a\\b"], ["NUL.txt"]):
            with self.subTest(names=names), self.assertRaises(ValueError):
                packet.zip_checks(archive(*names), names)
        link = zipfile.ZipInfo("linked")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        with self.assertRaises(ValueError):
            packet.zip_checks(archive(link), [link.filename])
        damaged = archive("a.txt").replace(b"sample data", b"wrong bytes")
        with self.assertRaises(ValueError):
            packet.zip_checks(damaged, ["a.txt"])

    def test_zip_rejects_directory_conflicts(self):
        for names in (["a", "a/data.txt"], ["Folder//", "folder/file.txt"], ["A", "a/b/c.txt"]):
            with self.subTest(names=names), self.assertRaises(ValueError):
                packet.zip_checks(archive(*names), [name for name in names if not name.endswith("/")])


if __name__ == "__main__":
    unittest.main()
