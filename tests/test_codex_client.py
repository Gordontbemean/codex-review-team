"""Protocol tests use local fakes and never invoke Codex or another model."""
from io import BytesIO, StringIO
import json
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from review_team import codex_client as c, routing as r, smart
from test_routing import fixture, row, windows


def access(plan="plus", **kw):
    return fixture(plan, now=int(time.time()), **kw)


class Script:
    def __init__(self, *snapshots):
        self.snapshots = list(snapshots) or [access()]
        self.log = []
        self.executable = "test"
        self.closed = False

    def __call__(self, *args):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.closed = True

    def inspect(self):
        self.log.append("inspect")
        return self.snapshots.pop(0) if len(self.snapshots) > 1 else self.snapshots[0]

    def guard(self):
        pass

    def prepare(self, route):
        self.log.append("prepare")
        return "empty"

    def answer(self, thread, choice, text):
        self.log.append("send")
        return "4"


def client():
    with patch.object(c, "find_codex", return_value=Path("codex.exe")):
        server = c.Server()
    server.cwd = Path.cwd()
    server.proc = Mock(stdin=BytesIO())
    return server


def session():
    return dict(model="gpt-6-luna", modelProvider="openai", reasoningEffort="low",
                serviceTier="default", approvalPolicy="never", sandbox={"type": "readOnly"},
                thread={"id": "t1", "ephemeral": True})


def event(method, **values):
    return dict(method=method, params=dict(threadId="t1", turnId="turn1", **values))


def complete(status="completed", **fields):
    return event("turn/completed", turn=dict(id="turn1", status=status, **fields))


class Workflow(unittest.TestCase):
    def test_plan_and_check_never_generate(self):
        for mode in ("plan", "check"):
            fake = Script()
            out = c.execute("2+2?", mode=mode, factory=fake)
            self.assertFalse(out["sent"] or out["approval"])
            self.assertEqual(fake.log, ["inspect"] if mode == "plan" else ["inspect", "prepare"])
            self.assertTrue(fake.closed)
            self.assertNotIn("2+2", str(out))

    def test_one_turn_only(self):
        fake = Script()
        out = c.execute("2+2?", mode="send", factory=fake)
        self.assertEqual(fake.log, ["inspect", "prepare", "inspect", "send"])
        self.assertEqual(out["text"], "4")
        self.assertFalse(out["approval"])

    def test_rechecks_gates_before_dispatch(self):
        for second in (access(week=0), access("pro"), access(ordinary=False), access(short=24)):
            fake = Script(access(), second)
            with self.assertRaises(r.RouteError):
                c.execute("Explain this", mode="send", factory=fake)
            self.assertNotIn("send", fake.log)

    def test_block_before_handshake(self):
        fake = Script(access(ordinary=False))
        self.assertEqual(c.execute("2+2", mode="send", factory=fake)["status"], "PAUSED")
        self.assertEqual(fake.log, ["inspect"])

    def test_ui_preview_guard(self):
        fake = Script()
        expected = ("pro", r.choose(access("pro"), "2+2"))
        with self.assertRaisesRegex(r.RouteError, "preview_changed"):
            c.execute("2+2", mode="send", factory=fake, expected=expected)
        self.assertEqual(fake.log, ["inspect"])

    def test_project_starts_terminal_not_turn(self):
        fake = Script()
        with patch.object(c, "open_project") as launch:
            out = c.execute("Do not pass this prompt", mode="project", factory=fake, folder=ROOT)
        self.assertFalse(out["sent"] or out["approval"])
        self.assertNotIn("send", fake.log)
        launch.assert_called_once()
        args = launch.call_args.args
        cmd = c.project_args(*args)
        self.assertNotIn("Do not pass this prompt", str(cmd))
        self.assertIn('service_tier="default"', cmd)
        self.assertIn('forced_login_method="chatgpt"', cmd)
        self.assertIn("on-request", cmd)
        self.assertIn("read-only", cmd)
        with self.assertRaises(r.RouteError):
            c.project_args("test", "../missing", args[-1])

    def test_no_project_after_changed_quota(self):
        with patch.object(c, "open_project") as launch, self.assertRaises(r.RouteError):
            c.execute("Do not launch", mode="project", folder=ROOT, factory=Script(access(), access(week=0)))
        launch.assert_not_called()

    def test_explicit_preview_covers_text_and_plan(self):
        key = c.execute("2+2", mode="plan", factory=Script())["preview_id"]
        for task, user in (("3+3", access()), ("2+2", access("pro"))):
            fake = Script(user)
            with self.assertRaisesRegex(r.RouteError, "preview_changed"):
                c.execute(task, mode="send", factory=fake, preview_id=key)
            self.assertEqual(fake.log, ["inspect"])
        confirmed = c.execute("2+2", mode="send", factory=Script(), preview_id=key)
        self.assertEqual(confirmed["text"], "4")

    def test_account_changes_at_same_plan(self):
        import dataclasses
        changed = dataclasses.replace(access(), identity="other-account")
        fake = Script(access(), changed)
        with self.assertRaisesRegex(r.RouteError, "preview_changed"):
            c.execute("2+2", mode="send", factory=fake)
        self.assertNotIn("send", fake.log)
        self.assertNotIn("other-account", str(changed.public()))
        self.assertNotIn("other-account", repr(changed))

    def test_no_automatic_retry(self):
        fake = Script()
        fake.answer = Mock(side_effect=r.RouteError("timeout"))
        with self.assertRaisesRegex(r.RouteError, "timeout"):
            c.execute("2+2", mode="send", factory=fake)
        fake.answer.assert_called_once()

    def test_missing_account_binding_allows_only_preview_and_check(self):
        from dataclasses import replace
        unbound = replace(access(), identity="")
        for mode in ("plan", "check"):
            self.assertFalse(c.execute("2+2", mode=mode, factory=Script(unbound))["sent"])
        for mode in ("send", "project"):
            fake = Script(unbound)
            with self.assertRaisesRegex(r.RouteError, "missing_identity"):
                c.execute("2+2", mode=mode, factory=fake)
            self.assertNotIn("prepare", fake.log)

    def test_crossing_low_headroom_requires_a_new_preview_for_formal(self):
        fake = Script(access(), access(week=1))
        with self.assertRaisesRegex(r.RouteError, "preview_changed"):
            c.execute("Final review", mode="send", factory=fake)
        self.assertNotIn("send", fake.log)

    def test_read_only_switch_rejects_writes_before_contact(self):
        for action in ("send", "project"):
            fake = Script()
            with self.assertRaisesRegex(r.RouteError, "preview_only"):
                c.execute("hello", mode=action, factory=fake, preview_only=True)
            self.assertFalse(fake.log)

    def test_ambiguous_error_after_turn_warns_about_spend(self):
        fake = Script()
        fake.sent = True
        fake.answer = Mock(side_effect=r.RouteError("account_changed"))
        with self.assertRaisesRegex(r.RouteError, "turn_uncertain"):
            c.execute("hello", mode="send", factory=fake)
        fake.answer.assert_called_once()

    def test_mode_allowlist(self):
        fake = Script()
        with self.assertRaises(r.RouteError):
            c.execute("2+2", mode="buy", factory=fake)
        self.assertEqual(fake.log, [])


class Protocol(unittest.TestCase):
    def setUp(self):
        self.s = client()
        self.route = r.choose(access(), "2+2")

    def reply(self, n, data):
        self.s.messages.put({"id": n, "result": data})

    def written(self):
        return [json.loads(x) for x in self.s.proc.stdin.getvalue().splitlines()]

    def test_queued_changes_stop_dispatch_before_writing(self):
        for signal in ("account/updated", "model/rerouted", "account/rateLimits/updated"):
            s = client()
            s.bound = True
            s.messages.put({"method": signal, "params": {}})
            with self.assertRaises(r.RouteError):
                s.answer("t1", self.route, "2+2")
            self.assertFalse(s.sent)
            self.assertEqual(s.proc.stdin.getvalue(), b"")

    def test_conflicting_notice_on_either_side_of_usage_reply_blocks_send(self):
        for first in (True, False):
            s = client()
            s.bound = True
            s.messages.put({"id": 1, "result": {"account": {"type": "chatgpt", "planType": "plus"}}})
            s.messages.put({"id": 2, "result": {"data": [row(self.route.model)]}})
            reply = {"id": 3, "result": {"ordinaryUsageAllowed": True,
                    "rateLimits": windows(now=int(time.time()))}}
            notice = {"method": "account/rateLimits/updated", "params": {"rateLimits": windows(short=0)}}
            for msg in ([notice, reply] if first else [reply, notice]):
                s.messages.put(msg)
            with self.assertRaisesRegex(r.RouteError, "usage_changed"):
                s.inspect()
                s.guard()
            self.assertFalse(s.sent)
            self.assertNotIn(b"turn/start", s.proc.stdin.getvalue())

    def test_missing_turn_id_is_not_a_final_message(self):
        self.reply(1, {"turn": {"id": "turn1"}})
        self.s.messages.put({"method": "item/completed", "params": {
            "threadId": "t1", "item": {"type": "agentMessage", "text": "other"}}})
        self.s.messages.put(complete())
        with self.assertRaisesRegex(r.RouteError, "empty_answer"):
            self.s.answer("t1", self.route, "2+2")

    def test_session_confirmation(self):
        self.reply(1, session())
        self.assertEqual(self.s.prepare(self.route), "t1")
        sent = self.written()
        self.assertEqual([v["method"] for v in sent], ["thread/start"])
        params = sent[0]["params"]
        self.assertEqual(params["serviceTier"], "default")
        self.assertEqual(params["config"]["model_reasoning_effort"], "low")
        self.assertTrue(params["ephemeral"])
        self.assertNotIn("2+2", str(sent))

    def test_refuse_mismatched_or_insecure_handshake(self):
        for change in (dict(model="gpt-6.3-astra"), dict(serviceTier="priority"),
                       dict(reasoningEffort="ultra"), dict(approvalPolicy="on-request"),
                       dict(modelProvider="custom"), dict(sandbox={"type": "workspaceWrite"}),
                       dict(sandbox={"type": "readOnly", "networkAccess": True}),
                       dict(thread={"id": "t1", "ephemeral": False})):
            self.reply(self.s.request_id + 1, {**session(), **change})
            with self.assertRaises(r.RouteError):
                self.s.prepare(self.route)
        self.assertFalse(self.s.sent)

    def test_no_credentials_and_only_read_methods(self):
        self.s.messages.put({"method": "account/updated", "params": {"authMode": "chatgpt"}})
        self.reply(1, dict(account=dict(type="chatgpt", planType="plus", email="private")))
        self.reply(2, {"data": [row("gpt-6-luna")], "nextCursor": "next"})
        self.reply(3, {"data": [row("gpt-6.3-astra")], "nextCursor": None})
        self.reply(4, dict(rateLimits=windows(now=int(time.time())), ordinaryUsageAllowed=True))
        a = self.s.inspect()
        self.assertNotIn("private", str(a))
        self.assertEqual(len(a.models), 2)
        self.assertEqual([m["method"] for m in self.written()],
                         ["account/read", "model/list", "model/list", "account/rateLimits/read"])
        self.assertIs(self.written()[0]["params"]["refreshToken"], False)
        self.s.messages.put({"method": "account/updated", "params": {"authMode": "apiKey"}})
        with self.assertRaisesRegex(r.RouteError, "account_changed"):
            self.s.inspect()

    def test_api_key_not_accepted(self):
        self.reply(1, {"account": {"type": "apiKey"}})
        with self.assertRaisesRegex(r.RouteError, "chatgpt_required"):
            self.s.inspect()
        self.assertEqual(len(self.written()), 1)
        with patch.dict(c.os.environ, {"OPENAI_API_KEY": "private", "CODEX_API_KEY": "private",
                                       "OPENAI_BASE_URL": "private", "CODEX_THREAD_ID": "private"}):
            self.assertFalse(set(c._environment()) &
                             {"OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL", "CODEX_THREAD_ID"})

    def test_mismatched_id_and_provider_errors_redacted(self):
        self.reply(3, {})
        self.s.messages.put({"id": 2, "error": {"message": "private data"}})
        for _ in range(2):
            with self.assertRaisesRegex(r.RouteError, "^rpc_error$"):
                self.s.request("account/read")

    def test_no_tools_resets_or_billing(self):
        for name in ("account/login/start", "account/rateLimitResetCredit/consume", "command/exec",
                     "account/logout", "account/credits/purchase", "thread/resume"):
            with self.assertRaises(r.RouteError):
                self.s.request(name)
        self.assertEqual(self.written(), [])

    def test_early_completion_and_commentary_ignored(self):
        event1 = event("item/completed", item={"type": "agentMessage", "phase": "commentary", "text": "wait"})
        self.s.messages.put(event1)
        self.s.messages.put(event("item/completed", item={"type": "agentMessage", "text": "4"}))
        self.reply(1, {"turn": {"id": "turn1"}})
        self.s.messages.put(complete())
        self.assertEqual(self.s.answer("t1", self.route, "2+2"), "4")
        sent = self.written()[0]
        self.assertEqual(sent["params"]["model"], "gpt-6-luna")
        self.assertEqual(sent["params"]["effort"], "low")
        self.assertEqual(sent["params"]["serviceTierForTurn"], "default")
        with self.assertRaisesRegex(r.RouteError, "already_sent"):
            self.s.answer("t1", self.route, "2+2")

    def test_no_other_thread_or_partial_result(self):
        self.reply(1, {"turn": {"id": "turn1"}})
        self.s.messages.put(dict(method="item/completed", params=dict(
            threadId="t2", item={"type": "agentMessage", "text": "wrong"})))
        self.s.messages.put(event("item/completed", item={
            "type": "agentMessage", "text": "draft", "phase": "commentary"}))
        self.s.messages.put(complete())
        with self.assertRaisesRegex(r.RouteError, "empty_answer"):
            self.s.answer("t1", self.route, "2+2")

    def test_user_cancelled(self):
        self.s.cancelled.set()
        with self.assertRaisesRegex(r.RouteError, "cancelled"):
            self.s.answer("t1", self.route, "2+2")
        self.assertEqual(self.written(), [])

    def test_rerouting_or_interaction_stops(self):
        for msg in (event("model/rerouted"), {"method": "tool/request", "id": 10}, complete("failed")):
            self.s = client()
            self.reply(1, {"turn": {"id": "turn1"}})
            self.s.messages.put(msg)
            with self.assertRaises(r.RouteError):
                self.s.answer("t1", self.route, "2+2")
            self.assertEqual([m["method"] for m in self.written()], ["turn/start", "turn/interrupt"])

    def test_incomplete_json(self):
        for line in (b'{"id":1,"id":1}', b'{', b'[]', b'\xff'):
            with self.assertRaises(r.RouteError):
                c._normalise_json(line)

    def test_cli_requires_opt_in(self):
        with patch("sys.stderr", StringIO()), patch.object(smart, "execute") as execute:
            with self.assertRaises(SystemExit):
                smart.main(["ask"])
        execute.assert_not_called()

    def test_never_resolve_cwd(self):
        for path in ("codex.exe", "codex.cmd", "C:codex.exe", str(ROOT / "install.ps1")):
            with self.assertRaises(r.RouteError):
                c.find_codex(path)



class LocalTransport(unittest.TestCase):
    """Exercise the actual stdio reader, processes and cancellation-free happy path offline."""

    def test_new_account_route_to_answer_via_local_pipe(self):
        import subprocess
        fake_program = r"""
import json, sys, time

def write(body):
    print(json.dumps(body), flush=True)

def accept(method, response=None):
    raw = sys.stdin.buffer.readline().decode('utf-8')
    packet = json.loads(raw)
    assert packet['method'] == method
    if method != 'turn/start':
        assert 'routing_fixture' not in raw
    if response is not None:
        write(dict(id=packet['id'], result=response))
    return packet.get('params')

def inspect():
    accept('account/read', {'account': {'type': 'chatgpt', 'planType': 'plus'}})
    accept('model/list', {'data': [{'id': 'gpt-6.2-sol', 'model': 'gpt-6.2-sol', 'hidden': False,
        'supportedReasoningEfforts': [{'reasoningEffort':'high'}, {'reasoningEffort':'medium'}]}]})
    window = {'usedPercent': 12, 'resetsAt': int(time.time())+3600, 'windowDurationMins': 300}
    accept('account/rateLimits/read', {'accountId':'synthetic', 'ordinaryUsageAllowed':True,
       'rateLimits': {'limitId':'codex','planType':'plus','primary':window}})

accept('initialize', {})
accept('initialized')
inspect()
init = accept('thread/start', {'thread':{'id':'temp','ephemeral':True}, 'model':'gpt-6.2-sol',
    'sandbox':{'type':'readOnly','networkAccess':False}, 'approvalPolicy':'never',
    'modelProvider':'openai', 'reasoningEffort':'medium', 'serviceTier':'default'})
assert init['model'] == 'gpt-6.2-sol' and init['config']['model_reasoning_effort']=='medium'
assert init['ephemeral'] and init['sandbox']=='read-only'
inspect()
params = accept('turn/start', {'turn':{'id':'n'}})
assert params['model']==init['model'] and params['effort']=='medium'
assert params['serviceTierForTurn']=='default' and params['threadId']=='temp'
assert params['input'][0]['text']=='routing_fixture'
write({'method':'item/completed','params':{'threadId':'temp','turnId':'n',
       'item':{'type':'agentMessage','phase':'final_answer','text':'local synthetic answer'}}})
write({'method':'turn/completed','params':{'threadId':'temp',
       'turn':{'id':'n','status':'completed','items':[]}}})
assert not sys.stdin.buffer.readline()
"""
        actual = subprocess.Popen
        started = []

        def start(args, **kwargs):
            self.assertEqual(args[1:3], ["app-server", "--stdio"])
            self.assertNotIn("routing_fixture", repr(args))
            self.assertNotIn("OPENAI_API_KEY", kwargs["env"])
            self.assertNotIn("CODEX_API_KEY", kwargs["env"])
            self.assertFalse(kwargs["shell"])
            proc = actual([sys.executable, "-B", "-I", "-S", "-c", fake_program], **kwargs)
            started.append((proc, kwargs["cwd"]))
            return proc

        with patch.object(c, "find_codex", return_value=Path("synthetic.exe")), \
                patch.object(c.subprocess, "Popen", side_effect=start):
            out = c.execute("routing_fixture", mode="send")
        self.assertEqual(out["status"], "ANSWER")
        self.assertEqual(out["text"], "local synthetic answer")
        self.assertFalse(out["approval"])
        self.assertNotIn("synthetic.exe", str(out))
        self.assertEqual(len(started), 1)
        self.assertEqual(started[0][0].returncode, 0)
        self.assertFalse(started[0][1].exists())


if __name__ == "__main__":
    unittest.main()
