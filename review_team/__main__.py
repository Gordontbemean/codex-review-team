"""Codex Review Team command line. Offline review tools, optional live review and plan-aware Codex tasks."""

import argparse
from decimal import DecimalException
import json
from pathlib import Path
import subprocess
import sys
import zipfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from review_team import __version__, edit_guard, engine, judge_eval, quality
from review_team.antigravity import DEFAULT_MODELS
from review_team.packet import freeze, read, require


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "gain"
TEMPLATE = ("job.json", "brief.txt", "report.txt", "before.txt", "quality.json", "measurements.json", "check.py")


def demo():
    """Exercise the actual evidence and edit validators without issuing receipts."""
    packet = freeze(EXAMPLE / "job.json")
    quality.check_output(packet.evidence, engine.example_check(packet))
    line = "The predicted output was 20.0 mV."
    evidence = dict(file="report.txt", quote=line, status="PASS")
    result = dict(
        token="synthetic-only", decision="PASS", images=[],
        coverage=[dict(file="report.txt", quote=line, observation="The report labels a prediction.")],
        requirements=[
            dict(evidence, id="R1", reason="The gain of two doubles the input voltage."),
            dict(evidence, id="R2", quote="The device was not tested on a bench.",
                 reason="The disclaimer prevents a claim about physical performance.")],
        facts=[dict(id="output", value="20", unit="mV", work="10.0 mV times a gain of two")],
        challenge=dict(evidence, test="Check for a volts versus millivolts mix-up.",
                       result="A result of 0.020 volts gives the same predicted output."))
    check = lambda: quality.evaluate(json.dumps(result), result["token"], packet.evidence)[0]
    valid_result = check()
    result["facts"][0]["value"] = "200"
    invalid_result = check()
    changed = edit_guard.audit({"segments": [{"id": "one", "before": line,
                                               "after": "The measured output was 20.0 mV."}]})
    require(valid_result == "PASS" and invalid_result == "FAIL" and not changed["ok"],
            "Demo controls failed")
    return {"status": "DEMO_OK", "approval": False, "network": False, "receipts_written": 0,
            "expected": "20.0 mV", "valid_fixture": valid_result,
            "wrong_calculation": invalid_result, "prediction_changed_to_measurement": "BLOCKED"}


def parser():
    cli = argparse.ArgumentParser(prog="codex-review-team", description=__doc__, allow_abbrev=False)
    cli.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = cli.add_subparsers(dest="command", required=True)
    sub.add_parser("smart", help="Plan-aware selection, desktop launcher and optional Codex tasks (smart --help)")
    sub.add_parser("demo", help="Check an offline example and two negative controls")
    sub.add_parser("init", help="Copy the synthetic example to a new directory").add_argument("directory")
    for command, description in [
        ("preflight", "Validate and freeze the local packet without approval"),
        ("prove", "Run a trusted Python checker that you explicitly select"),
        ("status", "Show the current approval state and outstanding checks"),
        ("review", "Contact official Antigravity only with explicit live approval"),
        ("release", "Copy approved artifacts into a NEW directory after inspection"),
        ("verify", "Verify exact output names and contents for an approved version"),
    ]:
        cmd = sub.add_parser(command, help=description, allow_abbrev=False)
        cmd.add_argument("job", type=Path, help="Path to the review job JSON")
        if command == "prove":
            cmd.add_argument("--trusted-checker", required=True,
                             help="Reviewed Python file relative to job. Runs unsandboxed.")
        if command == "status":
            cmd.add_argument("--receipts", action="store_true", help="Show local untrusted reviewer text")
        if command in ("review", "release"):
            cmd.add_argument("--confirm", required=True, help="Full candidate hash from preflight")
        if command == "review":
            cmd.add_argument("--live", action="store_true", required=True,
                             help="Send the listed packet to external models. May use subscription quota.")
            cmd.add_argument("--agy", help="Absolute path to the official agy.exe")
            for f, default in DEFAULT_MODELS.items():
                cmd.add_argument(f"--{f}-model", default=default, help=f"Requested model (default {default})")
        if command == "release":
            cmd.add_argument("--accept-reviews", action="store_true", required=True,
                             help="Confirm you have read the findings, checked metadata and approved this release")
        if command in ("release", "verify"):
            cmd.add_argument("--to", default="submission", help="Directory name beside the job")
    sub.add_parser("edit", help="Check paired text for changed facts (edit FILE.json)")
    sub.add_parser("judge", help="Blind comparisons and synthetic quizzes (judge --help)")
    return cli


def dispatch(args):
    command = args.command
    if command == "demo":
        return demo()
    if command == "init":
        target = Path(args.directory)
        target.mkdir(exist_ok=False)
        for filename in TEMPLATE:
            (target / filename).write_bytes(read(EXAMPLE, filename))
        return {"status": "CREATED", "job": str(target / "job.json"), "approval": False}
    packet = freeze(args.job)
    if command == "preflight":
        return packet.preview()
    if command == "prove":
        return engine.prove(packet, args.trusted_checker)
    if command == "status":
        return engine.status(packet, args.receipts)
    if command == "review":
        require(args.live, "Explicit approval required")
        return engine.review(packet, args.confirm, executable=args.agy,
                             models={"claude": args.claude_model, "gemini": args.gemini_model})
    if command == "release":
        require(args.accept_reviews, "Read both reviews first")
        return engine.deliver(packet, args.to, version=args.confirm)
    return engine.deliver(packet, args.to)


def main():
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8")
    if sys.version_info < (3, 12):
        sys.exit("Python 3.12 or newer is required.")
    if sys.argv[1:2] == ["smart"]:
        from review_team import smart
        return smart.main(sys.argv[2:])
    if sys.argv[1:2] in (["edit"], ["judge"]):
        tool = sys.argv.pop(1)
        return (edit_guard if tool == "edit" else judge_eval).main()
    args = parser().parse_args()
    try:
        result = dispatch(args)
    except (OSError, ValueError, KeyError, IndexError, TypeError, RuntimeError, zipfile.BadZipFile,
            DecimalException, subprocess.TimeoutExpired) as exc:
        reason = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        result = {"status": "ERROR", "approval": False, "reason": reason[:220]}
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if result["status"] == "ERROR":
        return 2
    return 3 if result["status"] in ("FAIL", "STALE", "DRAFT", "UNPROVEN") else 0


if __name__ == "__main__":
    raise SystemExit(main())
