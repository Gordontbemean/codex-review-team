"""User-facing actions for plan-aware routing. Default actions never send a turn."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

from .codex_client import Server, execute
from .routing import Access, EFFORTS, LEVELS, Window, RouteError, choose, classify

ERRORS = {
    "preview_only": "Preview only. Sending and new interactive sessions are disabled.",
    "missing_identity": "Cannot bind this preview to the current account. Only checks are available.",
    "usage_changed": "Usage changed before dispatch. Refresh and check the new preview.",
    "turn_uncertain": "The request may already count towards usage. Check Codex before trying again. No automatic retry.",
    "invalid_task": "Enter 1 to 60,000 characters of plain text.",
    "invalid_level": "Unknown minimum task level.",
    "chatgpt_required": "Sign in to Codex with ChatGPT. API key accounts are not supported.",
    "unknown_plan": "The active plan is unknown. No model has been selected.",
    "metered_plan": "This seat may be metered. Automatic dispatch is disabled.",
    "account_changed": "Account or plan changed. Refresh and check the preview.",
    "missing_usage": "Incomplete or invalid usage data. Check Settings > Usage.",
    "stale_usage": "A reset time has passed. Refresh your usage.",
    "quota_exhausted": "An allowance or spending limit has been reached.",
    "included_unconfirmed": "The provider has not confirmed ordinary included usage.",
    "no_models": "Codex reported no compatible combination of text model and reasoning effort.",
    "bad_catalogue": "The model catalogue was ambiguous or incomplete.",
    "quality_floor": "No eligible high-capability model meets the required effort. Work remains pending.",
    "reserve": "At most 10% remains in a usage window. Routine work is paused.",
    "codex_missing": "Install the official Windows codex.exe or supply its absolute path with --codex.",
    "rpc_error": "Codex refused a request. Check the CLI version and ChatGPT sign-in.",
    "client_failed": "Could not start or reach Codex. Check the official local CLI.",
    "cancelled": "Stopped locally. A request already sent may still count towards usage.",
    "timeout": "The local client timed out. Check usage before trying again.",
    "protocol_error": "Unexpected reply from Codex. Check the client version.",
    "interaction_required": "Codex requested a permission or tool interaction. The text session stopped.",
    "model_changed": "Codex did not honour the selected model, speed or effort. Run stopped.",
    "session_mismatch": "Could not verify the temporary read-only session. No turn was sent.",
    "turn_failed": "The model turn did not complete. Check usage before trying again.",
    "empty_answer": "No final answer was received. No automatic retry.",
    "preview_changed": "Model choice or plan changed. Review the new selection before sending.",
    "no_tk": "This Python does not include Tk. Use the CLI or install Python with Tcl/Tk.",
    "bad_project": "Select an ordinary local project folder using its absolute path.",
    "bad_input": "Cannot read the specified UTF-8 text.",
}


def demo():
    # Illustrations only. Never expose simulated accounts to the execution path.
    now = int(time.time())
    catalogue = {name: EFFORTS for name in
                 ("gpt-6-luna", "gpt-6.1-terra", "gpt-6.2-sol", "gpt-6.3-astra")}
    cases = []
    for plan, left in (("free", 80), ("plus", 75), ("plus", 18), ("pro", 60), ("pro", 8)):
        models = {"gpt-6-luna": EFFORTS[:-1]} if plan == "free" else catalogue
        access = Access(plan, models, (Window(10080, left, now + 500),), frozenset())
        for sample in ("2 + 2?", "Explain a sorting method.", "Debug an algorithm.", "Final audit."):
            cases.append({"plan": plan, "remaining_percent": left, **choose(access, sample).public()})
    return {"status": "SIMULATED", "sent": False, "approval": False, "cases": cases}


def read_task(path):
    try:
        if path:
            if not path.is_file() or path.stat().st_size > 240_003:
                raise RouteError("bad_input")
            text = path.read_bytes().decode("utf-8-sig")
        else:
            text = sys.stdin.buffer.read(240_004).decode("utf-8-sig")
    except (OSError, UnicodeError, AttributeError):
        raise RouteError("bad_input") from None
    classify(text)
    return text


def arguments():
    cli = argparse.ArgumentParser(prog="codex-review-team smart", description=__doc__, allow_abbrev=False)
    commands = cli.add_subparsers(dest="action", required=True)
    for name, help_text in [
        ("demo", "Offline synthetic routes. No Codex installation needed."),
        ("tour", "Interactive offline walkthrough. Use --json to print all steps."),
        ("status", "Read plan, usage and compatible models. Does not send a turn."),
        ("plan", "Select a model locally. Task text stays local."),
        ("check", "Verify the selection with a temporary empty thread, without sending text."),
        ("ask", "Send one text task to Codex. Requires --send and may use your allowance."),
        ("project", "Start an interactive Windows Codex terminal with this route. No prompt is passed."),
        ("ui", "Open the desktop planner. Nothing is submitted until you choose Send."),
    ]:
        cmd = commands.add_parser(name, help=help_text, allow_abbrev=False)
        if name not in ("demo", "tour"):
            cmd.add_argument("--codex", help="Trusted absolute path to codex.exe")
        if name in ("plan", "check", "ask", "project"):
            cmd.add_argument("--file", type=Path, help="UTF-8 task file. Default is stdin.")
            cmd.add_argument("--minimum", choices=("auto", *LEVELS), default="auto",
                             help="Raise the task level. Cannot lower an automatic classification.")
        if name in ("check", "ask", "project"):
            cmd.add_argument("--expect", help="Require the preview_id from smart plan for this input.")
        if name == "ask":
            cmd.add_argument("--send", action="store_true", required=True,
                             help="Confirm sharing the text with Codex and use of plan allowance. "
                                  "The provider can charge existing credits after limits.")
        if name == "project":
            cmd.add_argument("--folder", required=True, type=Path,
                             help="Absolute path to a trusted local project.")
        if name == "tour":
            cmd.add_argument("--json", action="store_true", help="Print all sample data, no window.")
        if name in ("ui", "tour"):
            cmd.add_argument("--lang", choices=("en", "zh"), help="Language (otherwise system default)")
    return cli


def main(argv=None):
    args = arguments().parse_args(argv)
    try:
        if args.action == "ui":
            try:
                from .desktop import open_window
            except ImportError:
                raise RouteError("no_tk") from None
            open_window(args.codex, args.lang)
            return 0
        if args.action == "tour":
            from .tour import examples, show
            if args.json:
                out = examples(args.lang == "zh")
            else:
                try:
                    from .desktop import locale_zh
                    show(language=args.lang or ("zh" if locale_zh() else "en"))
                except ImportError:
                    raise RouteError("no_tk") from None
                return 0
        elif args.action == "demo":
            out = demo()
        elif args.action == "status":
            with Server(args.codex) as server:
                access = server.inspect()
            out = {**access.public(), "status": "PAUSED" if access.available() else "READY",
                   "sent": False, "approval": False}
        else:
            out = execute(read_task(args.file), args.minimum, executable=args.codex,
                          mode="send" if args.action == "ask" else args.action,
                          folder=getattr(args, "folder", None), preview_id=getattr(args, "expect", None))
    except (RouteError, OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError) as exc:
        code = str(exc) if isinstance(exc, RouteError) else "client_failed"
        out = {"status": "PAUSED", "approval": False, "block": code}
        if code == "turn_uncertain":
            out.update(sent=None, may_have_used_allowance=True)
    if out.get("block"):
        out["message"] = ERRORS.get(out["block"], "Stopped. No automatic retry.")
    # JSON escapes keep pipe output lossless even on older Windows code pages.
    print(json.dumps(out, ensure_ascii=True, indent=2))
    return 3 if out["status"] == "PAUSED" else 0
