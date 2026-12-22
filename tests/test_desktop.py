"""Widget logic only. No displayed windows, real network, real clipboard or inference."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from test_codex_client import access

try:
    from review_team import desktop as ui
except ImportError:
    ui = None


@unittest.skipIf(ui is None, "Optional Tk is unavailable")
class DeskTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.window = ui.tk.Tk()
            cls.window.withdraw()
        except ui.tk.TclError:
            raise unittest.SkipTest("No Tk display available")

    @classmethod
    def tearDownClass(cls):
        cls.window.destroy()

    def setUp(self):
        self.win = ui.tk.Toplevel(self.window)
        self.win.withdraw()
        self.desk = ui.Desk(self.win, language="zh", autoload=False)
        self.desk.access = access()
        self.desk.meters()

    def tearDown(self):
        self.desk.close()

    def prompt(self, value):
        self.desk.task.insert("1.0", value)
        self.desk.refresh_choice()

    def event(self, mode, result, error=""):
        self.win.after_cancel(self.desk.timer)
        self.desk.events.put((mode, result, error, None))
        self.desk.poll()

    def test_preview_and_manual_raise(self):
        self.assertEqual(self.desk.send["state"], "disabled")
        self.prompt("2+2")
        self.assertIn("Luna", self.desk.preview["text"])
        self.desk.minimum.set("final")
        self.desk.refresh_choice()
        self.assertIn("Astra", self.desk.preview["text"])
        self.assertNotIn("ULTRA", self.desk.preview["text"])
        self.desk.clear()
        self.assertEqual(self.desk.send["state"], "disabled")
        self.assertEqual(self.desk.minimum.get(), "auto")

    def test_formal_floor_and_pause(self):
        self.prompt("请帮我翻译评分报告")
        self.assertEqual(self.desk.current.level, "final")
        self.desk.access = access(week=0)
        self.desk.refresh_choice()
        for action in (self.desk.send, self.desk.project, self.desk.check):
            self.assertEqual(action["state"], "disabled")

    def test_preview_only_default_and_missing_identity(self):
        from dataclasses import replace
        self.prompt("2+2")
        self.assertTrue(self.desk.preview_only.get())
        self.assertEqual(self.desk.check["state"], "normal")
        with patch.object(ui, "execute") as send:
            self.desk.begin("send")
            self.desk.begin("project")
            send.assert_not_called()
        self.desk.preview_only.set(False)
        self.desk.refresh_choice()
        self.assertEqual(self.desk.send["state"], "normal")
        self.desk.access = replace(self.desk.access, identity="")
        self.desk.refresh_choice()
        self.assertEqual(self.desk.send["state"], "disabled")
        self.assertEqual(self.desk.project["state"], "disabled")
        self.assertEqual(self.desk.check["state"], "normal")

    def test_current_model_expiry_updates_an_idle_preview(self):
        from dataclasses import replace
        from review_team.routing import Window
        self.prompt("2+2")
        old = self.desk.current.model
        self.desk.access = replace(self.desk.access, model_windows={old: (Window(1, 80, 1),)})
        self.win.after_cancel(self.desk.timer)
        self.desk.poll()
        self.assertNotEqual(self.desk.current.model, old)
        self.assertEqual(self.desk.send["state"], "disabled")

    def test_retain_previous_draft_and_clear(self):
        self.prompt("2+2")
        self.event("send", {"model": "gpt-6-luna", "text": "4"})
        self.prompt("new task")
        self.assertIn("上次任务", self.desk.note["text"])
        self.event("check", {"model":"gpt-6-luna", "effort":"low"})
        self.desk.restore_draft()
        self.assertEqual(self.desk.answer.get("1.0","end-1c"), "4")
        self.assertIn("上次任务", self.desk.note["text"])
        self.desk.clear()
        self.assertIsNone(self.desk.last_draft)
        self.assertEqual(self.desk.restore["state"], "disabled")

    def test_no_send_on_cancel_or_prompt_edit(self):
        self.desk.preview_only.set(False)
        self.prompt("2+2")
        def change(*args, **kwargs):
            self.desk.task.insert("end", "new text")
            return True
        with patch.object(self.desk, "begin") as begin, patch.object(
                ui.messagebox, "askokcancel", side_effect=change):
            self.desk.confirm()
        begin.assert_not_called()
        with patch.object(self.desk, "begin") as begin, patch.object(
                ui.messagebox, "askokcancel", return_value=False):
            self.desk.confirm()
        begin.assert_not_called()

    def test_draft_stays_a_draft(self):
        self.event("send", {"model": "gpt-6-luna", "text": "4"})
        with patch.object(self.win, "clipboard_clear"), patch.object(self.win, "clipboard_append"):
            self.desk.copy_answer()
        self.assertIn("草稿", self.desk.note["text"])
        self.event("status", access())
        self.assertIn("未审核", self.desk.note["text"])
        self.assertIn("Luna", self.desk.note["text"])
        self.assertEqual(self.desk.answer.get("1.0", "end-1c"), "4")

    def test_local_check_then_error(self):
        self.event("check", {"model": "gpt-6-luna", "effort": "low"})
        self.assertIn("未发送", self.desk.answer.get("1.0", "end-1c"))
        self.event("send", None, "preview_changed")
        self.assertIn("刷新", self.desk.answer.get("1.0", "end-1c"))
        self.assertEqual(self.desk.send["state"], "disabled")


    def test_switch_plans_while_open_never_sends_the_previous_choice(self):
        from review_team import codex_client as client
        from test_codex_client import Script
        self.desk.preview_only.set(False)
        self.desk.access = access("prolite")
        self.desk.meters()
        self.prompt("Finalize a lab report")
        self.assertEqual(self.desk.current.effort, "ultra")
        changed = Script(access("plus"))
        def run(*args, **kwargs):
            return client.execute(*args, **kwargs, factory=changed)
        with patch.object(ui, "execute", side_effect=run):
            self.desk.begin("send")
            item = self.desk.events.get(timeout=3)
        self.win.after_cancel(self.desk.timer)
        self.desk.events.put(item)
        self.desk.poll()
        self.assertEqual(changed.log, ["inspect"])
        self.assertIsNotNone(self.desk.access)
        self.assertEqual(self.desk.access.plan, "plus")
        self.assertEqual(self.desk.current.effort, "max")
        self.assertIn("Plus", self.desk.plan["text"])
        self.assertIn("未发送", self.desk.answer.get("1.0", "end-1c"))
        self.assertEqual(self.desk.text(), "Finalize a lab report")
        self.assertEqual(self.desk.send["state"], "normal")

    def test_quota_updated_during_check_pauses_and_displays_the_new_amount(self):
        from review_team import codex_client as client
        from test_codex_client import Script
        self.desk.preview_only.set(False)
        self.prompt("Explain this paragraph")
        updated = Script(access(), access(week=7))
        def run(*args, **kwargs):
            return client.execute(*args, **kwargs, factory=updated)
        with patch.object(ui, "execute", side_effect=run):
            self.desk.begin("send")
            item = self.desk.events.get(timeout=3)
        self.win.after_cancel(self.desk.timer)
        self.desk.events.put(item)
        self.desk.poll()
        self.assertEqual(updated.log, ["inspect", "prepare", "inspect"])
        self.assertIsNotNone(self.desk.access)
        self.assertEqual(min(w.left for w in self.desk.access.windows), 7)
        self.assertEqual(self.desk.send["state"], "disabled")
        self.assertIn("10%", self.desk.why["text"])
        self.desk.minimum.set("final")
        self.desk.refresh_choice()
        self.assertEqual(self.desk.current.effort, "max")

    def test_english_view(self):
        win = ui.tk.Toplevel(self.window)
        win.withdraw()
        desk = ui.Desk(win, language="en", autoload=False)
        try:
            desk.access = access("prolite", short=None)
            desk.meters()
            desk.task.insert("1.0", "Final review")
            desk.refresh_choice()
            self.assertIn("ULTRA", desk.preview["text"])
            self.assertIn("Pro", desk.plan["text"])
            self.assertIn("Formal", desk.why["text"])
            win.update_idletasks()
            self.assertLessEqual(win.winfo_reqheight(), 800)
        finally:
            desk.close()


if __name__ == "__main__":
    unittest.main()
