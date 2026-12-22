"""Offline proofs, resumable independent reviews, and a no-overwrite release gate."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from decimal import Decimal
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import time

from . import quality
from .antigravity import Antigravity, DEFAULT_MODELS, ReviewError
from .packet import FAMILIES, check_bindings, freeze, plain, read, require, sha


def state_home():
    base = os.environ.get("LOCALAPPDATA")
    return (Path(base) if base else Path.home() / ".local" / "state") / "CodexReviewTeamState-0.3-beta"


def record_path(packet):
    return state_home() / sha(os.path.normcase(str(packet.path)).encode()) / "history.json"


def load(path):
    if not path.exists():
        return []
    content = quality.strict_loads(path.read_text(encoding="utf-8"))
    require(isinstance(content, dict) and isinstance(content.get("runs"), list)
            and content.get("checksum") == sha(content["runs"]), "Local review record damaged")
    return content["runs"]


def save(path, runs):
    data = json.dumps({"checksum": sha(runs), "runs": runs}, ensure_ascii=False, indent=2)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="save-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


@contextmanager
def locked(packet):
    """One local writer per job, including during interactive approval boundaries."""
    path = record_path(packet)
    path.parent.mkdir(exist_ok=True, parents=True)
    with (path.parent / "writer.lock").open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise ValueError("Another operation is running for this job") from None
        require(freeze(packet.path).version == packet.version, "Inputs changed since preflight")
        yield path, load(path)


def example_check(packet):
    """Internal, reproducible computation for the included example, never a live reviewer."""
    data = quality.strict_loads(packet.evidence["measurements.json"])
    value = Decimal(data["input_mV"]) * Decimal(data["gain"])
    require(value.is_finite() and value == Decimal("20.0"), "Example input changed")
    quantity = {"id": "output", "unit": "mV", "value": str(value)}
    return ("FACT " + json.dumps(quantity)).encode()


def _checker(packet, name):
    path = plain(packet.path.parent, name)
    require(path.suffix.lower() == ".py", "Choose a reviewed .py checker in the job directory")
    before = sha(path.read_bytes())
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATHEXT", "COMSPEC", "SYSTEMDRIVE"}}
    # This is an explicitly trusted local program, not a sandbox. No command from job.json.
    proc = subprocess.run([sys.executable, "-B", "-I", "-S", "-X", "utf8", str(path)],
                          cwd=packet.path.parent, env=env, stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=180,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    require(proc.returncode == 0, "Checker failed. Inspect the trusted script locally.")
    require(len(proc.stdout) <= 1_000_000, "Limit checker output to 1 MB")
    require(sha(path.read_bytes()) == before, "Checker changed during execution")
    return {"script": name, "source": before, "stdout": sha(proc.stdout)}, proc.stdout


def prove(packet, checker):
    with locked(packet) as (path, runs):
        reusable = current(packet, runs)
        if runs:
            runs[-1]["active"] = False
            save(path, runs)  # a failed recheck must not leave a previous green light
        proof, output = _checker(packet, checker)
        quality.check_output(packet.evidence, output)
        check_bindings(packet, output)
        require(freeze(packet.path).version == packet.version, "Checker modified the candidate")
        if reusable and runs[-1]["proof"] == proof:
            runs[-1]["active"] = True
        else:
            runs.append({"version": packet.version, "proof": proof, "active": True,
                         "created": int(time.time()), "events": []})
        save(path, runs)
    return {"status": "CHECK_OK", "approval": False, "version": packet.version,
            "checker": proof, "facts": list(packet.evidence.spec["facts"])}


def current(packet, runs):
    if not runs or runs[-1]["version"] != packet.version or not runs[-1]["active"]:
        return False
    proof = runs[-1]["proof"]
    try:
        checker = plain(packet.path.parent, proof["script"])
        return sha(checker.read_bytes()) == proof["source"]
    except (OSError, ValueError):
        return False


def assess(packet, runs):
    """Re-evaluate content; never upgrade offline or outdated checks to a live receipt."""
    if not current(packet, runs):
        return {"status": "STALE" if runs else "UNPROVEN", "version": packet.version,
                "accepted": [], "awaiting": list(FAMILIES)}
    last = runs[-1]
    result = {}
    rejected = False
    for family in FAMILIES:
        events = [e for run in runs if run["version"] == packet.version
                  for e in run["events"] if e["family"] == family]
        latest = [e for e in last["events"] if e["family"] == family]
        counted = [e for run in runs if run["version"] == packet.version and run["proof"] == last["proof"]
                   for e in run["events"] if e["family"] == family]
        answers = sum(bool(e.get("received")) for e in counted)
        failures = len(counted) - answers
        status = "WAITING"
        all_events = [e for run in runs for e in run["events"] if e["family"] == family]
        until = max((e.get("until", 0) for e in all_events), default=0)
        objections = [e for e in events if e.get("decision") == "FAIL"]
        if objections:
            latest = objections
            status, rejected = "FAIL", True
        elif latest:
            e = latest[-1]
            status = "INCOMPLETE"
            if e.get("reply") and e.get("received") and e["model"].startswith(family + "-"):
                prompt = quality.prompt(packet.job, packet.evidence, e["token"], "")
                require(sha(prompt.encode()) == e["prompt_sha256"], "Reviewer instructions changed")
                require(e["reported_model"] in (None, e["model"]), "Provider metadata mismatch")
                decision, _ = quality.evaluate(json.dumps(e["reply"]), e["token"], packet.evidence)
                require(e["decision"] == decision, "Stored and recomputed decisions differ")
                status = ("UNVERIFIED" if decision == "PASS" and not e.get("reported_model")
                          else decision)
                rejected |= decision == "FAIL"
        result[family] = {"decision": status, "answers": answers, "failures": failures,
                          "retry_at": until if until > time.time() else None,
                          "model": latest[-1]["model"] if latest else None,
                          "reported_model": latest[-1].get("reported_model") if latest else None}
    accepted = [f for f, v in result.items() if v["decision"] == "PASS"]
    pending = [f for f in FAMILIES if f not in accepted]
    status = "FAIL" if rejected else ("DRAFT" if pending else "REVIEW_PASS")
    return {"status": status, "version": packet.version, "accepted": accepted,
            "awaiting": pending, "reviewers": result}


def status(packet, show=False):
    runs = load(record_path(packet))
    result = assess(packet, runs)
    if show and runs and current(packet, runs):
        result["receipts"] = runs[-1]["events"]
        result["blocking_receipts"] = [
            {"proof": run["proof"], "event": event}
            for run in runs if run["version"] == packet.version
            for event in run["events"] if event.get("decision") == "FAIL"]
    return result


def _ask(packet, client, event):
    """No other agent's conclusions or previous votes are passed to a reviewer."""
    prompt = quality.prompt(packet.job, packet.evidence, event["token"], "")
    event = dict(event, prompt_sha256=sha(prompt.encode()))
    try:
        reply = client.review(event["family"], event["model"], prompt, quality.schema(), packet.images)
        decision, reason = quality.evaluate(json.dumps(reply), event["token"], packet.evidence)
        event.update(decision=decision, reason=reason, received=True, reply=reply,
                     reported_model=client.reported_model, until=0)
    except ReviewError as exc:
        event.update(reason=str(exc), until=int(time.time()) + exc.retry_after, received=exc.received)
    except (RuntimeError, ValueError, OSError):
        event.update(reason="Provider unavailable or invalid response", until=int(time.time()) + 60)
    return event


def review(packet, version, *, models=None, executable=None, provider=Antigravity):
    require(packet.version == version, "Recheck the packet before authorising this version")
    models = models or DEFAULT_MODELS
    require(set(models) == set(FAMILIES) and all(models[f].startswith(f + "-") for f in FAMILIES),
            "One Claude and one Gemini model are required")
    with locked(packet) as (path, runs):
        result = assess(packet, runs)
        require(result["status"] not in ("UNPROVEN", "STALE"), "Run prove on this version before requesting a review.")
        if result["status"] != "DRAFT":
            return result
        waiting = result["awaiting"]
        skipped, ready = {}, {}
        for family in waiting:
            stats = result["reviewers"][family]
            if stats["decision"] == "UNVERIFIED" and stats["model"] == models[family]:
                skipped[family] = "model identity unverified, no automatic repeat"
                continue
            if stats["answers"] >= 2 or stats["failures"] >= 3:
                skipped[family] = "retry limit reached"
                continue
            if stats["retry_at"]:
                skipped[family] = "cooldown"
                continue
            client = provider(executable)
            available, reason = client.availability(family, models[family])
            if available:
                ready[family] = client
            else:
                skipped[family] = reason
        require(freeze(packet.path).version == version and current(packet, runs), "Review inputs changed")
        if not ready:
            return dict(result, skipped=skipped, attempted=[])
        # Persist the attempted calls and any objections. A crash at any point
        # before the final atomic save leaves this run ineligible for release.
        runs[-1]["active"] = False
        events = runs[-1]["events"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = {}
            for family, client in ready.items():
                event = {"family": family, "model": models[family], "token": secrets.token_hex(16),
                         "started": int(time.time()), "decision": "INCOMPLETE",
                         "reason": "Interrupted or still running", "until": int(time.time()) + 1000}
                events.append(event)
                save(path, runs)
                futures[pool.submit(_ask, packet, client, event)] = len(events) - 1
            for future in as_completed(futures):
                events[futures[future]] = future.result()
                save(path, runs)
        runs[-1]["active"] = True  # local only until the last checks succeed
        require(freeze(packet.path).version == version and current(packet, runs),
                "Candidate changed while being reviewed")
        final = assess(packet, runs)
        save(path, runs)
        return dict(final, skipped=skipped, attempted=list(ready))


def _verify_files(packet, folder):
    require(folder.is_dir() and not folder.is_symlink() and not folder.is_junction(),
            "Expected a plain output directory")
    require({p.name for p in folder.iterdir()} == set(packet.outputs), "Delivery file set mismatch")
    require(all(sha(read(folder, name, 100_000_000)) == expected
                for name, expected in packet.outputs.items()), "Delivered bytes differ from approval")


def deliver(packet, directory, *, version=None):
    """No version means verify only. A release always goes to a new directory."""
    from .packet import name_key
    name_key(directory)
    require("/" not in directory and not directory.startswith("."), "Choose a new directory name")
    parent = packet.path.parent
    target = parent / directory
    with locked(packet) as (_, runs):
        require(assess(packet, runs)["status"] == "REVIEW_PASS",
                "This version requires a live PASS from both reviewers")
        if version is not None:
            require(version == packet.version, "Version mismatch")
            require(not os.path.lexists(target), "Refusing to overwrite any prior delivery")
            with tempfile.TemporaryDirectory(dir=parent, prefix=".crt-release-") as temp:
                stage = Path(temp) / "files"
                stage.mkdir()
                for entry in packet.job["artifacts"]:
                    src = plain(parent, entry["source"])
                    shutil.copyfile(src, stage / entry["target"])
                _verify_files(packet, stage)
                require(current(packet, runs) and freeze(packet.path).version == version,
                        "Approval changed during staging")
                require(not os.path.lexists(target), "Destination already exists")
                stage.rename(target)
        _verify_files(packet, target)
        require(current(packet, runs) and freeze(packet.path).version == packet.version,
                "Approval changed during verification")
    return {"status": "MATCH", "version": packet.version, "files": packet.outputs,
            "directory": directory, "uploaded": False}
