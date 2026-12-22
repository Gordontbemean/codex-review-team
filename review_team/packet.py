"""Freeze only explicitly listed material. Do not discover sibling project files."""

from dataclasses import dataclass
import hashlib
import io
import json
from pathlib import Path
import re
import stat
import unicodedata
import zipfile
import zlib

from . import __version__, quality


FAMILIES = ("claude", "gemini")
TEXT = {".txt", ".md", ".csv", ".json", ".py", ".js", ".ts", ".c", ".h", ".cpp",
        ".ino", ".tex", ".html", ".css", ".toml", ".rs", ".go", ".java", ".m", ".diff"}
IMAGE = {".png", ".jpg", ".jpeg"}
SENSITIVE = re.compile(
    r"(?i)(?:(?<!\w)[A-Z]:[\\/]|/(?:users|home)/[^/\s]+/|\\\\\w+\\|-----BEGIN [^\r\n]*PRIVATE KEY"
    r"|(?:bearer|authorization)\s*[:= ]\s*\S{6,}|(?:sk-|AIza|ghp_|github_pat_)[\w-]{12,}"
    r"|(?:api[_ -]?key|access[_ -]?token|password|cookie|secret[_ -]?key)[\"']?\s*[:=]\s*\S{4,}"
    r"|\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b|(?:patient|subject)[\s_]*(?:id|name|number)\b|\x00)"
)


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha(data):
    if not isinstance(data, bytes):
        data = json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False,
                          separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


def name_key(name):
    require(isinstance(name, str) and 0 < len(name) <= 512 and
            not re.search(r'[\x00-\x1f<>:"\\|?*]', name), "Invalid relative file name")
    for part in name.split("/"):
        reserved = quality.windows_reserved(part)
        require(part and part not in (".", "..") and not part.endswith((" ", "."))
                and not reserved, "Use normal relative paths with / separators")
    return unicodedata.normalize("NFC", name).casefold()


def unique(names):
    require(isinstance(names, list) and names, "Expected a non-empty file list")
    require(len({name_key(n) for n in names}) == len(names), "Repeated or aliased file name")


def plain(root, name):
    """Reject Windows junctions, symlinks, alternate streams and hard links."""
    name_key(name)
    path = root
    for part in name.split("/"):
        path = path / part
        require(not path.is_symlink() and not path.is_junction(), "Linked path rejected")
    require(path.is_file() and path.resolve() == path and path.stat().st_nlink == 1,
            "Missing, external or hard-linked file: " + name)
    return path


def read(root, name, limit=2_000_000):
    path = plain(root, name)
    require(0 < path.stat().st_size <= limit, "Empty or oversized file: " + name)
    data = path.read_bytes()
    require(0 < len(data) <= limit, "Input size changed")
    return data


def zip_checks(data, members, private=()):
    try:
        _validate_archive(data, members, private)
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError) as exc:
        raise ValueError("Damaged or unsupported ZIP archive") from exc


def _validate_archive(data, members, private):
    unique(members)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()
        require(0 < len(entries) <= 2048 and sum(f.file_size for f in entries) <= 200_000_000,
                "Archive exceeds review limits")
        unique([item.orig_filename[:-1] if item.is_dir() else item.orig_filename
                for item in entries])
        require(all(not stat.S_ISLNK(f.external_attr >> 16) and not (f.flag_bits & 1)
                    and f.orig_filename == f.filename for f in entries), "Unsupported ZIP member")
        require(sorted(f.filename for f in entries if not f.is_dir()) == sorted(members),
                "ZIP contents differ from the expected member list")
        file_keys = {name_key(n) for n in members}
        for entry in entries:
            parts = entry.filename.rstrip("/").split("/")
            for index in range(1, len(parts)):
                require(name_key("/".join(parts[:index])) not in file_keys, "ZIP file/directory collision")
        for entry in entries:
            if entry.is_dir():
                continue
            with archive.open(entry) as stream:
                require(hashlib.file_digest(stream, "sha256").hexdigest() not in private,
                        "Local-only material embedded in ZIP")


def artifacts(root, items, private=()):
    require(isinstance(items, list) and 1 <= len(items) <= 48, "Declare 1-48 deliverables")
    require(all(isinstance(x, dict) and set(x) in ({"source", "target"},
                {"source", "target", "copies"},
                {"source", "target", "members", "copies"}) for x in items), "Invalid artifact fields")
    unique([x["source"] for x in items])
    unique([x["target"] for x in items])
    result = {}
    for item in items:
        name, target = item["source"], item["target"]
        require("/" not in target and not target.startswith("."), "Targets must be plain basenames")
        require(Path(target).suffix.lower() == Path(name).suffix.lower(), "Artifact extension changed")
        data = read(root, name, 100_000_000)
        zipped = target.lower().endswith(".zip")
        require(zipped == ("members" in item), "Supply members only and always for ZIP artifacts")
        if zipped:
            zip_checks(data, item["members"], private)
        result[target] = sha(data)
    return result


def shareable(text):
    require(isinstance(text, str) and text.strip() and not SENSITIVE.search(text),
            "Possible personal information, credential, private path or blank content. Redact first.")
    return text


@dataclass(frozen=True)
class Packet:
    path: Path
    job: dict
    version: str
    evidence: quality.Evidence
    images: dict
    outputs: dict
    bindings: dict

    def preview(self):
        return {"status": "PREFLIGHT_ONLY", "approval": False, "version": self.version,
                "scope": self.job["share"], "purpose": self.job["purpose"],
                "shared_files": list(self.evidence),
                "requirements": self.evidence.spec["ids"], "facts": list(self.evidence.spec["facts"]),
                "artifacts": self.outputs}


def freeze(job_path):
    path = Path(job_path).absolute()
    root = path.parent.resolve(strict=True)
    data = read(root, path.name, 100_000)
    job = quality.strict_loads(data.decode("utf-8-sig"))
    keys = {"brief", "files", "purpose", "share", "makers", "artifacts"}
    require(isinstance(job, dict) and keys <= set(job) <= keys | {"images_cleared"},
            "Expected brief, files, purpose, share, makers, artifacts and optional images_cleared")
    require(job["share"] in ("synthetic", "public", "cleared"), "Review requires share clearance")
    makers = job["makers"]
    require(isinstance(makers, list) and makers and all(m in ("gpt", "human") for m in makers),
            "Both reviewer families must be independent. Record only human / gpt work in this workflow.")
    require(len(shareable(job["purpose"])) <= 2000, "Shorten the review focus")
    files, brief = job["files"], job["brief"]
    require(isinstance(files, list) and 1 <= len(files) <= 39, "List 1-39 review copies")
    unique([path.name, "quality.json", brief, *files])
    require(Path(brief).suffix.lower() in (".txt", ".md"), "Brief must be plain text")
    job.update(kind="major", checks="pass", quality="quality.json")
    sections, media, hashes = {}, {}, {}
    total = 0
    for i, name in enumerate([brief, *files]):
        shareable(name)
        require(not any(p.startswith(".") for p in name.split("/")), "No hidden review inputs")
        suffix = Path(name).suffix.lower()
        require(suffix in TEXT | IMAGE, "Use a text transcript or a cleared PNG/JPEG")
        contents = read(root, name, 6_000_000)
        hashes[name] = sha(contents)
        if suffix in IMAGE:
            require(job.get("images_cleared") is True, "Inspect and clear every image before review")
            header = b"\x89PNG\r\n\x1a\n" if suffix == ".png" else b"\xff\xd8\xff"
            require(contents.startswith(header) and b"Exif\x00" not in contents and b"eXIf" not in contents,
                    "Invalid image header or EXIF detected")
            alias = f"image{i}" + (".jpg" if suffix == ".jpeg" else suffix)
            media[alias] = contents
            sections[name] = "Open the staged picture " + alias
        else:
            total += len(contents)
            text = shareable(contents.decode("utf-8-sig"))
            require(not text.startswith("Open the staged picture "), "Reserved image marker")
            sections[name] = text
        require(total <= 175_000 and sum(map(len, media.values())) <= 28_000_000, "Split large packets")
    reqs = [x.strip() for x in sections[brief].splitlines() if x.strip()]
    ids = [f"R{i+1}" for i in range(len(reqs))]
    require(1 <= len(reqs) <= 24 and all(re.fullmatch(rid + r"[ \t]+\S.*", line)
            for rid, line in zip(ids, reqs)), "Number one requirement per line R1, R2, ... (up to 24)")
    require(all(sections[f].strip() != sections[brief].strip() for f in files),
            "Keep original requirements separate from proposed work")
    evidence, local = quality.prepare(job, sections, ids, lambda n: read(root, n))
    for identifier in evidence.spec["facts"]:
        shareable(identifier)  # Included in the recomputation request.
    confidential = set(local.values()) | {sha(data)}
    outputs = artifacts(root, job["artifacts"], confidential | {hashes[brief]})
    require(not confidential.intersection(hashes.values()), "Private document duplicated in reviewer inputs")
    require(not (confidential | {hashes[brief]}).intersection(outputs.values()),
            "A local-only document or brief cannot be delivered")
    bindings = {}
    for item in job["artifacts"]:
        source, target = item["source"], item["target"]
        if Path(source).suffix.lower() in TEXT | IMAGE:
            require(source in files and "copies" not in item and outputs[target] == hashes[source],
                    "Text and image deliverables must be exact review inputs")
        else:
            copies = item.get("copies")
            unique(copies)
            require(all(c in files for c in copies), "Bind binary artifacts to listed review copies")
            bindings[target] = {"target": target, "sha256": outputs[target],
                                "copies": {c: hashes[c] for c in copies}}
    # Share only keys already approved for review. Never export local binary or target names.
    evidence.spec["delivery_copies"] = [item.get("copies", [item["source"]])
                                        for item in job["artifacts"]]
    version = sha([__version__, quality.POLICY, job, hashes, local, outputs])
    return Packet(root / path.name, job, version, evidence, media, outputs, bindings)


def check_bindings(packet, stdout):
    """The trusted checker must verify content correspondence before emitting these hashes."""
    seen = set()
    for line in stdout.decode("utf-8-sig").splitlines():
        if line.startswith("BIND "):
            row = quality.strict_loads(line[5:])
            require(isinstance(row, dict) and isinstance(row.get("target"), str), "Malformed BIND")
            key = row["target"]
            require(key not in seen and packet.bindings.get(key) == row, "Incorrect or repeated BIND")
            seen.add(key)
    require(seen == set(packet.bindings), "Checker must verify all binary-to-copy bindings")
