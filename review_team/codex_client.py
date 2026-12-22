"""A short-lived stdio client for the official Windows Codex app server.

Only ChatGPT sign-in is accepted. No login flow, credential files, app history,
reset methods, API-key fallback, credit purchases or retry loop.
"""
import hashlib
import json
import os
from pathlib import Path
import queue
import subprocess
import tempfile
import threading
import time

from . import __version__
from .routing import RouteError, choose, inspect_access

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# Scoped to this child process. Start in an empty working directory and ask for
# a single text answer. Do not modify the user's desktop preferences.
_OPTIONS = (
    "analytics.enabled=false", "model_provider=\"openai\"", "service_tier=\"default\"",
    "features.plugins=false", "features.plugin_hooks=false", "features.apps=false",
    "features.multi_agent=false", "features.memories=false", "features.shell_tool=false",
    "features.js_repl=false", "features.image_generation=false",
    "features.browser_use=false", "features.computer_use=false",
    "mcp_servers={}", "web_search=\"disabled\"", "project_doc_max_bytes=0",
)
_METHODS = frozenset({
    "initialize", "initialized", "account/read", "account/rateLimits/read",
    "model/list", "thread/start", "turn/start", "turn/interrupt",
})
_MAX_LINE = 4_194_304


def _environment():
    return {k: v for k, v in os.environ.items() if k.upper() not in (
                "OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL", "CODEX_THREAD_ID",
                "CODEX_ACCESS_TOKEN", "CODEX_API_BASE_URL", "CODEX_INTERNAL_ORIGINATOR_OVERRIDE")}


def find_codex(executable=None):
    """Never execute a command shim from a project folder or relative PATH."""
    def usable(file):
        return (file.is_absolute() and file.name.lower() == "codex.exe" and file.is_file()
                and file.resolve().name.lower() == "codex.exe"
                and not str(file).startswith(("\\\\", "//")))

    if executable is not None:
        file = Path(executable)
        if usable(file):
            return file.resolve()
        raise RouteError("codex_missing")
    cwd = Path.cwd().resolve()
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        entry = Path(directory.strip('"'))
        if not entry.is_absolute() or str(entry).startswith(("\\\\", "//")):
            continue
        candidate = entry / "codex.exe"
        if usable(candidate) and cwd not in (entry.resolve(), candidate.resolve().parent):
            return candidate.resolve()

    # A shortcut launched by Explorer may not inherit the Codex desktop PATH.
    if os.name == "nt" and os.environ.get("SYSTEMROOT"):
        ps = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        cmd = ("[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
               "(Get-AppxPackage -Name OpenAI.Codex | "
               "Select-Object -First 1 -ExpandProperty InstallLocation)")
        try:
            r = subprocess.run([str(ps), "-NoProfile", "-NonInteractive", "-Command", cmd],
                               stdin=subprocess.DEVNULL, capture_output=True, timeout=12,
                               creationflags=_NO_WINDOW)
            candidate = Path(r.stdout.decode("utf-8-sig").strip()) / "app/resources/codex.exe"
            if not r.returncode and usable(candidate) and candidate.resolve().parent != cwd:
                return candidate.resolve()
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    raise RouteError("codex_missing")


def _normalise_json(line):
    def unique(pairs):
        values = dict(pairs)
        if len(values) != len(pairs):
            raise ValueError
        return values
    try:
        value = json.loads(line.decode("utf-8"), object_pairs_hook=unique)
        if isinstance(value, dict):
            return value
    except (UnicodeError, ValueError, RecursionError):
        pass
    raise RouteError("protocol_error")


class Server:
    def __init__(self, executable=None, cancelled=None):
        self.executable = find_codex(executable)
        self.cancelled = cancelled or threading.Event()
        self.messages = queue.Queue(maxsize=128)
        self.halt = threading.Event()
        self.request_id = 0
        self.proc = self.temp = self.reader = None
        self.sent = False
        self.bound = False

    def __enter__(self):
        try:
            self.temp = tempfile.TemporaryDirectory(prefix="crt-session-", ignore_cleanup_errors=True)
            self.cwd = Path(self.temp.name)
            env = _environment()
            args = [str(self.executable), "app-server", "--stdio",
                    "--forced-login-method", "chatgpt", "--log-dir", str(self.cwd)]
            for setting in _OPTIONS:
                args.extend(["-c", setting])
            self.proc = subprocess.Popen(
                args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                cwd=self.cwd, env=env, shell=False, creationflags=_NO_WINDOW)
            self.reader = threading.Thread(target=self._read, daemon=True)
            self.reader.start()
            self.request("initialize", {"clientInfo": {"name": "codex_review_team",
                         "version": __version__, "title": "Codex Review Team"}})
            self._write({"method": "initialized"})
            return self
        except BaseException:
            self.close()
            raise

    def __exit__(self, *args):
        self.close()

    def close(self):
        self.halt.set()
        if self.proc is not None:
            try:
                self.proc.stdin.close()
            except OSError:
                pass
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
            if self.reader is not None:
                self.reader.join(timeout=1)
            if self.reader is None or not self.reader.is_alive():
                self.proc.stdout.close()
        if self.temp:
            # A Windows child can briefly retain its process working directory.
            for delay in (0, .08, .25):
                if delay:
                    time.sleep(delay)
                try:
                    self.temp.cleanup()
                except OSError:
                    pass
                if not self.cwd.exists():
                    break

    def _read(self):
        try:
            while not self.halt.is_set():
                line = self.proc.stdout.readline(_MAX_LINE + 1)
                if not line or len(line) > _MAX_LINE:
                    break
                self.messages.put(_normalise_json(line), timeout=2)
        except (OSError, ValueError, queue.Full):
            pass
        finally:
            try:
                self.messages.put(None, timeout=1)
            except queue.Full:
                pass

    def guard(self):
        """Reject already queued changes immediately before an irreversible dispatch."""
        if self.cancelled.is_set():
            raise RouteError("cancelled")
        for _ in range(128):
            try:
                notice = self.messages.get_nowait()
            except queue.Empty:
                return
            if notice is None:
                raise RouteError("client_failed")
            if "id" in notice:
                raise RouteError("interaction_required")
            method = notice.get("method")
            if method == "account/updated":
                raise RouteError("account_changed")
            if method == "account/rateLimits/updated":
                raise RouteError("usage_changed")
            if method == "model/rerouted":
                raise RouteError("model_changed")
            if method in ("error", "thread/closed"):
                raise RouteError("client_failed")
        raise RouteError("protocol_error")

    def _write(self, obj):
        if obj.get("method") not in _METHODS:
            raise RouteError("protocol_error")
        if self.cancelled.is_set() and obj["method"] != "turn/interrupt":
            raise RouteError("cancelled")
        if obj["method"] == "turn/start":
            if self.sent:
                raise RouteError("already_sent")
            if self.bound:
                self.guard()
            self.sent = True
        try:
            self.proc.stdin.write(json.dumps(obj, allow_nan=False).encode("utf-8") + b"\n")
            self.proc.stdin.flush()
        except OSError:
            raise RouteError("client_failed") from None

    def receive(self, deadline):
        while time.monotonic() < deadline:
            if self.cancelled.is_set():
                raise RouteError("cancelled")
            try:
                message = self.messages.get(timeout=.2)
            except queue.Empty:
                continue
            if message is None:
                raise RouteError("client_failed")
            if "method" in message and "id" in message:
                # The text-only client cannot grant permissions or handle tool calls.
                raise RouteError("interaction_required")
            if message.get("method") == "model/rerouted":
                raise RouteError("model_changed")
            # A startup account notification can precede the first account/read result.
            if self.bound and message.get("method") == "account/updated":
                raise RouteError("account_changed")
            return message
        raise RouteError("timeout")

    def request(self, method, params=None, on_event=None):
        self.request_id += 1
        body = {"method": method, "id": self.request_id}
        if params is not None:
            body["params"] = params
        self._write(body)
        deadline = time.monotonic() + 35
        while True:
            msg = self.receive(deadline)
            if "id" in msg:
                result = msg.get("result")
                if msg["id"] != self.request_id or "error" in msg or not isinstance(result, dict):
                    raise RouteError("rpc_error")
                return result
            # There is no ordering token that could prove which snapshot is newer.
            # Never discard a usage notification racing the response we rely on.
            if method == "account/rateLimits/read" and msg.get("method") == "account/rateLimits/updated":
                raise RouteError("usage_changed")
            if on_event:
                on_event(msg)

    def inspect(self):
        account = self.request("account/read", {"refreshToken": False}).get("account")
        if not isinstance(account, dict) or account.get("type") != "chatgpt":
            raise RouteError("chatgpt_required")
        self.bound = True
        cursor, rows = None, []
        for _ in range(8):
            params = {"limit": 100, "includeHidden": False}
            if cursor:
                params["cursor"] = cursor
            response = self.request("model/list", params)
            if not isinstance(response.get("data"), list):
                raise RouteError("bad_catalogue")
            rows.extend(response["data"])
            cursor = response.get("nextCursor")
            if not cursor:
                break
            if not isinstance(cursor, str):
                raise RouteError("bad_catalogue")
        else:
            raise RouteError("bad_catalogue")
        rates = self.request("account/rateLimits/read")
        return inspect_access(account, rates, rows)

    def prepare(self, route):
        """Start an ephemeral, read-only thread. No task text or turn is sent."""
        if route.blocked or not route.model or not route.effort:
            raise RouteError("not_ready")
        info = self.request("thread/start", {
            "model": route.model, "modelProvider": "openai", "serviceTier": "default",
            "config": {"model_reasoning_effort": route.effort},
            "cwd": str(self.cwd), "ephemeral": True, "sandbox": "read-only",
            "approvalPolicy": "never",
            "developerInstructions": (
                "Answer the user's task as text only. Do not use tools, delegate, act on files, "
                "browse, or contact third parties. Never claim to have run a command, verified "
                "an external review, approved or delivered a file. State any untested assumptions.")
        })
        thread = info.get("thread")
        box = info.get("sandbox")
        if (not isinstance(thread, dict) or thread.get("ephemeral") is not True
                or not isinstance(thread.get("id"), str) or not thread["id"]
                or not isinstance(box, dict) or box.get("type") != "readOnly"
                or box.get("networkAccess", False) is not False
                or info.get("approvalPolicy") != "never"
                or info.get("modelProvider") != "openai"):
            raise RouteError("session_mismatch")
        if (info.get("model") != route.model or info.get("reasoningEffort") != route.effort
                or info.get("serviceTier") != "default"):
            raise RouteError("model_changed")
        return thread["id"]

    def answer(self, thread, route, task):
        """One user-initiated turn. Ignore commentary and unrelated threads."""
        early = []
        started = self.request("turn/start", {
            "threadId": thread, "input": [{"type": "text", "text": task, "text_elements": []}],
            "model": route.model, "effort": route.effort, "serviceTierForTurn": "default",
            "approvalPolicy": "never",
            "sandboxPolicy": {"type": "readOnly", "networkAccess": False},
        }, on_event=early.append)
        turn = started.get("turn")
        if not isinstance(turn, dict) or not isinstance(turn.get("id"), str) or not turn["id"]:
            raise RouteError("turn_failed")
        turn_id = turn["id"]
        deadline = time.monotonic() + 900
        try:
            last_text = ""
            while True:
                event = early.pop(0) if early else self.receive(deadline)
                method = event.get("method")
                data = event.get("params")
                if not isinstance(data, dict) or data.get("threadId") != thread:
                    continue
                if data.get("turnId", turn_id) != turn_id:
                    continue
                if method in ("error", "thread/closed"):
                    raise RouteError("turn_failed")
                if method == "item/completed" and data.get("turnId") == turn_id:
                    msg = _final_text(data.get("item"))
                    if msg:
                        last_text = msg
                if method == "turn/completed":
                    done = data.get("turn")
                    if not isinstance(done, dict) or done.get("id") != turn_id:
                        continue
                    if done.get("status") != "completed" or done.get("error"):
                        raise RouteError("turn_failed")
                    for item in done.get("items") or ():
                        last_text = _final_text(item) or last_text
                    if not last_text:
                        raise RouteError("empty_answer")
                    return last_text
        except RouteError:
            try:
                self._write({"method": "turn/interrupt", "id": self.request_id + 1,
                             "params": {"threadId": thread, "turnId": turn_id}})
            except RouteError:
                pass
            raise


def _final_text(item):
    if (isinstance(item, dict) and item.get("type") == "agentMessage"
            and item.get("phase") in ("final_answer", None)
            and isinstance(item.get("text"), str) and item["text"].strip()):
        return item["text"]
    return ""



def project_args(exe, folder, route):
    """Build native interactive arguments without putting the task on the command line."""
    folder = Path(folder)
    if (not folder.is_absolute() or str(folder).startswith(("\\\\", "//"))
            or not folder.is_dir() or folder.is_symlink() or folder.is_junction()
            or folder.resolve() != folder or folder == folder.parent):
        raise RouteError("bad_project")
    return [str(exe), "--cd", str(folder), "--model", route.model,
            "-c", 'model_reasoning_effort="' + route.effort + '"',
            "-c", 'service_tier="default"', "-c", 'forced_login_method="chatgpt"',
            "-c", 'model_provider="openai"', "--sandbox", "read-only",
            "--ask-for-approval", "on-request"]


def open_project(exe, folder, route):
    args = project_args(exe, folder, route)
    env = _environment()
    # User-initiated interactive session. Never use the user's command shell.
    subprocess.Popen(args, cwd=folder, env=env, shell=False, close_fds=True,
                     creationflags=subprocess.CREATE_NEW_CONSOLE)


def selection_id(access, choice, task):
    """Local consent check. Not an approval, authentication token or signature."""
    left = access.headroom(choice.model)
    band = "exhausted" if left <= 0 else "reserved" if left <= 10 else "low" if left <= 25 else "normal"
    snapshot = [__version__, access.plan, access.identity, choice.public(), band, task]
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()


def execute(task, minimum="auto", *, mode="plan", executable=None, expected=None,
            cancelled=None, factory=Server, folder=None, preview_id=None, on_access=None,
            preview_only=False):
    """Use the same signed-in process for catalogue, handshake, recheck and turn."""
    if mode not in ("plan", "check", "send", "project"):
        raise RouteError("bad_mode")
    if preview_only and mode in ("send", "project"):
        raise RouteError("preview_only")
    with factory(executable, cancelled) as server:
        def observe():
            state = server.inspect()
            if on_access is not None:
                on_access(state)
            return state

        access = observe()
        choice = choose(access, task, minimum)
        out = {**choice.public(), "plan": access.plan, "sent": False}
        if choice.blocked:
            return out
        out["preview_id"] = selection_id(access, choice, task)
        if preview_id is not None and preview_id != out["preview_id"]:
            raise RouteError("preview_changed")
        if mode == "plan":
            return out
        if expected is not None and expected != (access.plan, choice):
            raise RouteError("preview_changed")
        if mode in ("send", "project") and not access.identity:
            raise RouteError("missing_identity")
        thread = server.prepare(choice)
        out["status"] = "SESSION_CHECKED"
        if mode == "check":
            return out
        fresh = observe()
        updated = choose(fresh, task, minimum)
        if updated.blocked:
            raise RouteError(updated.blocked)
        if selection_id(fresh, updated, task) != out["preview_id"]:
            raise RouteError("preview_changed")
        if mode == "project":
            if not folder or (cancelled and cancelled.is_set()):
                raise RouteError("cancelled" if folder else "bad_project")
            server.guard()
            open_project(server.executable, folder, choice)
            return dict(out, status="TERMINAL_STARTED")
        try:
            out.update(status="ANSWER", sent=True, text=server.answer(thread, choice, task))
        except (RouteError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            if getattr(server, "sent", False):
                raise RouteError("turn_uncertain") from None
            raise
        return out
