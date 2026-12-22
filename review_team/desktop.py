"""Local Windows launcher. Only Send can start an inference turn."""
from datetime import datetime
import locale
from pathlib import Path
from queue import Empty, Queue
import subprocess
from threading import Event, Thread
import tkinter as tk
from tkinter import filedialog, messagebox
from tkinter.scrolledtext import ScrolledText

from . import __version__
from .codex_client import Server, execute, selection_id
from .routing import LEVELS, RouteError, choose
from .smart import ERRORS, read_task

NAVY = "#14243B"
BG = "#F3F6FB"
INK = "#132740"
BLUE = "#184ABE"
TEAL = "#006B63"
SLATE = "#465A72"
LIGHT = "#C0CDDE"
PALE = "#E4F4EF"
WARN = "#923C18"

CHINESE_ERRORS = {
    "preview_only": "仅检查模式已开启，正文不会发送，也不会启动项目终端。",
    "missing_identity": "无法绑定当前账号，仅支持预览和检查。",
    "usage_changed": "发送前余量有变化，请刷新并检查最新预览。",
    "turn_uncertain": "请求可能已发出并计入用量。未自动重试，请先核对 Codex。",
    "invalid_task": "请输入 1 至 60,000 个字符的纯文本。",
    "chatgpt_required": "请先在 Codex 用 ChatGPT 账号登录。这里不使用 API Key。",
    "unknown_plan": "无法识别当前套餐，已暂停。",
    "metered_plan": "当前席位可能按量付费，已暂停。",
    "account_changed": "登录账号或套餐发生变化，请刷新。",
    "missing_usage": "额度信息不完整，请在 Codex 设置中检查用量。",
    "stale_usage": "额度窗口已过期，请刷新。",
    "quota_exhausted": "当前额度或消费上限已用尽。",
    "included_unconfirmed": "服务端未确认可用套餐额度，已暂停。",
    "no_models": "当前没有符合要求的模型和推理档位。",
    "bad_catalogue": "模型列表不完整或重复，请检查 Codex 版本。",
    "quality_floor": "可用模型未达到本任务的能力要求，已暂停。请保留待审状态。",
    "reserve": "有一项额度只剩 10% 或更少，暂缓一般任务。",
    "codex_missing": "未找到官方 codex.exe，请检查 Codex 安装或指定路径。",
    "rpc_error": "Codex 拒绝了请求，请检查 CLI 版本和登录状态。",
    "client_failed": "未连上 Codex，请检查安装和网络。",
    "cancelled": "已停止本地等待。已发出的请求仍可能计入用量。",
    "timeout": "等待超时，请先核对用量。",
    "protocol_error": "Codex 返回了无法识别的内容。",
    "interaction_required": "此次工作需要工具或授权，文本会话已停止。",
    "model_changed": "实际模型、推理档位或速度与选择不符，已停止。",
    "session_mismatch": "未能确认临时只读会话，没有发送正文。",
    "turn_failed": "本次工作未完成，请先检查用量。",
    "empty_answer": "没有收到最终回答，未自动重试。",
    "preview_changed": "当前选择与预览不同，请先刷新后核对。",
    "bad_project": "请选择可信的本地项目文件夹，不能使用链接目录。",
    "bad_input": "请选择 UTF-8 纯文本文件。",
}

LABELS = {
    "auto": ("Auto", "自动"), "quick": ("Quick", "简单"), "routine": ("Routine", "日常"),
    "deep": ("Technical", "复杂"), "final": ("Formal", "正式"),
    "simple": ("Short, self-contained task", "简短独立任务"),
    "balanced": ("Everyday reasoning", "日常推理"),
    "conserve": ("Efficient everyday model", "优先节省日常用量"),
    "technical_floor": ("High-capability model required", "技术任务保留高能力模型"),
    "formal_floor": ("Independent reviews still required", "正式交付仍需独立双审"),
}


def display(name):
    return name.upper().replace("-ASTRA", " Astra").replace(
        "-LUNA", " Luna").replace("-SOL", " Sol").replace("-TERRA", " Terra")


def locale_zh():
    try:
        return (locale.getlocale()[0] or "").lower().startswith(("zh", "chinese"))
    except (ValueError, locale.Error):
        return False


class Desk:
    def __init__(self, root, executable=None, language=None, *, autoload=True):
        self.root, self.executable = root, executable
        self.zh = locale_zh() if not language else language == "zh"
        self.font = "Microsoft YaHei UI" if self.zh else "Segoe UI"
        self.access = self.active = None
        self.current = None
        self.draft = ""
        self.events = Queue()
        self.minimum = tk.StringVar(root, value="auto")
        self.preview_only = tk.BooleanVar(root, value=True)
        self.last_draft = None
        self.draft_task = ""
        self.closed = False
        self.cancelled = Event()
        root.title("Codex Review Team  ·  " + self.tr("Smart routing", "智能调度"))
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.layout()
        root.update_idletasks()
        # Size for small laptop screens as well as high-DPI desktops.
        wide = min(root.winfo_screenwidth() - 28, max(root.winfo_reqwidth() + 14, 1020))
        tall = min(root.winfo_screenheight() - 86, max(root.winfo_reqheight() + 42, 736))
        root.geometry(f"{wide}x{tall}")
        root.minsize(min(wide, 840), min(tall, 650))
        self.refresh_choice()
        if autoload:
            self.begin("status")
        self.timer = root.after(125, self.poll)

    def tr(self, en, cn):
        return cn if self.zh else en

    def word(self, key):
        return self.tr(*LABELS[key])

    def error(self, key):
        return (CHINESE_ERRORS if self.zh else ERRORS).get(key, self.tr("Stopped.", "已暂停。"))

    def label(self, parent, text="", fg=INK, size=10, bold=False, **opts):
        return tk.Label(parent, text=text, bg=parent["bg"], fg=fg, justify="left",
                        font=(self.font, size, "bold" if bold else "normal"), anchor="w", **opts)

    def button(self, parent, title, action, bg="white", fg=BLUE, pad=10):
        return tk.Button(parent, text=title, command=action, bg=bg, fg=fg, relief="flat",
                         borderwidth=0, highlightthickness=1, highlightcolor=BLUE, cursor="hand2",
                         activebackground="#D8E6FC", activeforeground=INK, padx=pad, pady=7,
                         disabledforeground="#8D9CB0", font=(self.font, 10, "bold"))

    def area(self, parent, height, readonly=False):
        box = ScrolledText(parent, height=height, width=40, wrap="word", bg="white",
                           font=(self.font, 11), fg=INK, insertbackground=INK, relief="flat",
                           selectbackground="#C3D9FC", selectforeground=INK, padx=14, pady=11,
                           highlightthickness=1, highlightbackground="#CCDAED", highlightcolor=BLUE,
                           undo=not readonly, state="disabled" if readonly else "normal")
        return box

    def layout(self):
        tr = self.tr
        rail = tk.Frame(self.root, bg=NAVY, padx=22, pady=25)
        rail.pack(side="left", fill="y")
        self.label(rail, "CODEX   /   REVIEW TEAM", "#9FE5D9", 10, True).pack(fill="x")
        self.label(rail, tr("Plan & usage", "套餐与余量"), "white", 17, True).pack(fill="x", pady=(22, 2))
        self.plan = self.label(rail, tr("Waiting", "等待读取"), "#9FE5D9", 12, True)
        self.plan.pack(fill="x")
        self.count = self.label(rail, "", LIGHT, 9)
        self.count.pack(fill="x", pady=(3, 0))
        self.charts = tk.Frame(rail, bg=NAVY, width=190)
        self.charts.pack(fill="x", pady=(13, 11))
        self.reload = self.button(rail, tr("Refresh account", "刷新账号"), lambda: self.begin("status"),
                                  "#263F62", "white")
        self.reload.pack(fill="x", pady=(0, 12))
        self.safe = tk.Checkbutton(rail, variable=self.preview_only, text=tr("Preview only", "仅检查"),
                                   selectcolor=NAVY, fg="white", bg=NAVY, activebackground=NAVY,
                                   activeforeground="white", anchor="w", cursor="hand2",
                                   font=(self.font, 11, "bold"), command=self.refresh_choice)
        self.safe.pack(fill="x")
        self.control = self.label(rail, "", LIGHT, 9, wraplength=186)
        self.control.pack(fill="x", pady=(1, 12))
        self.guide = self.button(rail, tr("Offline demo", "离线演示"), self.open_guide, "#263F62", "white")
        self.guide.pack(fill="x", pady=(1, 6))
        self.label(rail, "v" + __version__ + "    ·    Windows", LIGHT, 9).pack(side="bottom", fill="x")
        self.label(rail, tr("Text only. Each request starts a fresh session. "
                            "No changes to your usual Codex preferences.",
                            "单次文本任务，每次开启独立会话。保留日常 Codex 设置。"),
                   LIGHT, 10, wraplength=182).pack(side="bottom", fill="x", pady=(12, 17))
        self.label(rail, tr("Standard speed", "Standard 标准速度"),
                   "white", 11, True).pack(side="bottom", fill="x")
        panel = tk.Frame(self.root, bg=BG, padx=26, pady=19)
        panel.pack(fill="both", expand=True)
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(2, weight=2)
        panel.rowconfigure(7, weight=3)
        title = tk.Frame(panel, bg=BG)
        title.grid(row=0, column=0, sticky="ew")
        self.label(title, tr("New task", "新任务"), INK, 18, True).pack(side="left")
        self.clear_btn = self.button(title, tr("Clear", "清空"), self.clear, BG, SLATE)
        self.clear_btn.pack(side="right")
        self.load_btn = self.button(title, tr("Load text", "载入文本"), self.load_text)
        self.load_btn.pack(side="right", padx=5)
        self.label(panel, tr("Write or paste the task. Only Send shares this text with Codex.",
                             "输入或粘贴任务。只有点击发送并确认后，正文才会交给 Codex。"), SLATE).grid(
                             row=1, column=0, sticky="ew", pady=(5, 8))
        self.task = self.area(panel, 5)
        self.task.grid(row=2, column=0, sticky="nsew")
        self.task.bind("<<Modified>>", self.modified)
        floor = tk.Frame(panel, bg=BG)
        floor.grid(row=3, column=0, sticky="ew", pady=11)
        self.label(floor, tr("Minimum", "最低要求"), SLATE, 10).pack(side="left", padx=(0, 9))
        self.toggles = []
        for key in ("auto", "routine", "deep", "final"):
            rb = tk.Radiobutton(floor, text=self.word(key), value=key, variable=self.minimum,
                                indicatoron=False, bg="white", fg=INK, font=(self.font, 10),
                                selectcolor="#CDE0FE", borderwidth=0, relief="flat", padx=12, pady=6,
                                cursor="hand2", command=self.refresh_choice)
            rb.pack(side="left", padx=(0, 5))
            self.toggles.append(rb)
        self.strip = tk.Frame(panel, bg=PALE, padx=13, pady=9)
        self.strip.grid(row=4, column=0, sticky="ew")
        self.preview = self.label(self.strip, "", TEAL, 12, True)
        self.preview.pack(fill="x")
        self.why = self.label(self.strip, "", SLATE, 10)
        self.why.pack(fill="x", pady=(2, 0))
        actions = tk.Frame(panel, bg=BG)
        actions.grid(row=5, column=0, sticky="ew", pady=(11, 3))
        self.check = self.button(actions, tr("Check session", "检查会话"), lambda: self.begin("check"))
        self.check.pack(side="left")
        self.project = self.button(actions, tr("Project terminal", "项目终端"), self.pick_project)
        self.project.pack(side="left", padx=(6, 0))
        self.cancel = self.button(actions, tr("Stop", "停止"), self.stop, BG, WARN)
        self.cancel.pack(side="left", padx=5)
        self.send = self.button(actions, tr("Send to Codex", "发送给 Codex"), self.confirm, BLUE, "white", 18)
        self.send.pack(side="right")
        output_header = tk.Frame(panel, bg=BG)
        output_header.grid(row=6, column=0, sticky="ew", pady=(4, 3))
        self.note = self.label(output_header, tr("Result", "结果"), SLATE, 10, True)
        self.note.pack(side="left", fill="x", expand=True)
        self.copy = self.button(output_header, tr("Copy result", "复制结果"), self.copy_answer, BG, BLUE, 3)
        self.copy.pack(side="right")
        self.restore = self.button(output_header, tr("Last draft", "上次草稿"), self.restore_draft, BG, BLUE, 4)
        self.restore.pack(side="right", padx=6)
        self.answer = self.area(panel, 5, True)
        self.answer.grid(row=7, column=0, sticky="nsew")
        self.set_result(tr("Check session verifies the model, effort and speed with an empty thread. "
                           "It does not send your text or generate an answer.\n\n"
                           "Answers are drafts. Release still requires two independent reviews.",
                           "“检查会话”用空白会话验证模型、推理和速度，不发送正文，也不生成回答。\n\n"
                           "生成内容是草稿。正式交付仍需两家独立审核。"))

    def meters(self):
        a = self.access
        for widget in self.charts.winfo_children():
            widget.destroy()
        if a is None:
            self.plan.config(text=self.tr("Unavailable", "暂不可用"))
            self.count.config(text="")
            return
        labels = {"basic": a.plan.title(), "plus": "Plus", "pro": "Pro",
                  "workspace": self.tr("Workspace", "工作区"),
                  "metered": self.tr("Metered", "按量计费"), "unknown": "—"}
        tag = labels[a.family]
        if a.family == "pro" and a.plan != "pro":
            tag += "  ·  " + a.plan
        self.plan.config(text=tag)
        self.count.config(text=self.tr(f"{len(a.models)} compatible models", f"{len(a.models)} 个兼容模型"))
        for w in a.windows:
            name = {0: self.tr("Personal cap", "个人上限"), 10080: self.tr("Weekly", "本周"), 300: self.tr("5 hours", "5 小时")}.get(
                w.minutes, str(w.minutes) + " min")
            line = tk.Frame(self.charts, bg=NAVY)
            line.pack(fill="x", pady=(3, 5))
            self.label(line, name, "white", 10).pack(side="left")
            self.label(line, f"{w.left:g}%", "#9FE5D9", 10, True).pack(side="right")
            track = tk.Frame(self.charts, bg="#355072", width=191, height=6)
            track.pack(fill="x")
            color = "#69D8BB" if w.left > 25 else "#FFBE70"
            tk.Frame(track, bg=color).place(x=0, y=0, relwidth=w.left / 100, relheight=1)
            stamp = datetime.fromtimestamp(w.reset).strftime("%m/%d  %H:%M")
            self.label(self.charts, self.tr("Reset  ", "重置  ") + stamp, LIGHT, 9).pack(fill="x", pady=(4, 9))

    def text(self):
        return self.task.get("1.0", "end-1c")

    def modified(self, event=None):
        if self.task.edit_modified():
            self.task.edit_modified(False)
            self.refresh_choice()

    def open_guide(self):
        from .tour import show
        show(self.root, "zh" if self.zh else "en")

    def restore_draft(self):
        if self.active or not self.last_draft:
            return
        original, title, content = self.last_draft
        self.set_result(content)
        self.draft_task, self.draft = original, title
        self.refresh_choice()

    def refresh_choice(self):
        self.current = None
        task = self.text()
        problem = self.access.available() if self.access else None
        primary = self.tr("Local preview", "本地预览")
        details = self.tr("Enter a task. The minimum control can only raise its level.",
                          "输入任务后自动选模。最低要求只能提高任务等级。")
        if self.active:
            primary = {"status": self.tr("Reading plan and models…", "正在读取套餐和模型…"),
                       "check": self.tr("Checking an empty session…", "正在检查空白会话…"),
                       "project": self.tr("Checking the project route…", "正在核对项目模型…"),
                       "send": self.tr("Rechecking the selection and requesting an answer…",
                                       "正在重新检查选择并请求回答…")}[self.active]
            details = self.tr("You can stop this request.", "可随时停止本次请求。")
            problem = None
        elif not self.access:
            problem = getattr(self, "last_error", None)
        elif not problem and task.strip():
            try:
                route = choose(self.access, task, self.minimum.get())
                if route.blocked:
                    problem = route.blocked
                else:
                    self.current = route
                    primary = f"{display(route.model)}    ·    {route.effort.upper()}    ·    Standard"
                    details = self.word(route.level) + "    /    " + self.word(route.reason)
            except RouteError as exc:
                problem = str(exc)
        if self.current:
            remaining = self.access.headroom(self.current.model)
            details += self.tr(f"   /   {remaining:g}% left", f"   /   最低余量 {remaining:g}%")
        if problem:
            primary = self.tr("Paused", "已暂停")
            details = self.error(problem)
        colour = "#FDEDE3" if problem else PALE
        self.strip.config(bg=colour)
        self.preview.config(text=primary, bg=colour, fg=WARN if problem else TEAL)
        self.why.config(text=details, bg=colour, wraplength=max(390, self.root.winfo_width() - 355))
        idle = "disabled" if self.active else "normal"
        for widget in (self.task, self.reload, self.load_btn, self.clear_btn, self.safe, *self.toggles):
            widget.config(state=idle)
        self.cancel.config(state="normal" if self.active else "disabled")
        locked = self.preview_only.get()
        hint = (self.tr("Untick to enable sending and project sessions.", "取消勾选后可发送任务或打开项目终端。")
                if locked else self.tr("Sending can use allowance or credits.", "发送会占用额度，也可能消耗已有积分。"))
        if self.access and not self.access.identity:
            hint = self.error("missing_identity")
        self.control.config(text=hint)
        self.check.config(state="normal" if self.current else "disabled")
        allowed = self.current and not locked and self.access.identity
        for widget in (self.send, self.project):
            widget.config(state="normal" if allowed else "disabled")
        self.restore.config(state="normal" if self.last_draft and not self.active else "disabled")
        if self.draft and not self.active:
            self.note.config(text=self.draft if task == self.draft_task else
                             self.tr("Previous task · Unreviewed draft", "上次任务 · 未审核草稿"))

    def confirm(self):
        if not self.current or self.active or self.preview_only.get() or not self.access.identity:
            return
        task = self.text()
        expected = self.current
        title = f"{display(expected.model)}   /   {expected.effort.upper()}   /   Standard"
        msg = self.tr("Send the entire input to Codex as one new text task? Do not share private data. "
                      "Your usual plan limits apply. Codex may use credits after a limit. "
                      "If you require a hard zero-spend guarantee, cancel and use Check session.",
                      "确定把输入框的全部内容作为一次新任务发给 Codex 吗？请先删去隐私数据。"
                      "这会占用账号额度。达到上限后，Codex 可能使用已有积分。"
                      "如需保证零额外消耗，请取消并使用“检查会话”。")
        if (messagebox.askokcancel(title, msg, parent=self.root, default="cancel")
                and self.text() == task and self.current == expected):
            self.begin("send")

    def pick_project(self):
        if not self.current or self.active or self.preview_only.get() or not self.access.identity:
            return
        path = filedialog.askdirectory(parent=self.root, mustexist=True,
                                      title=self.tr("Trusted project folder", "选择可信的项目目录"))
        if not path:
            return
        msg = self.tr("Open an interactive Codex terminal in this trusted folder with the selected "
                      "model, effort and Standard speed? It starts read-only and can ask for approval. "
                      "The task text stays here. Enter your project request in the terminal.",
                      "使用当前模型、推理档位和标准速度，在这个可信目录打开 Codex 终端？"
                      "终端从只读模式开始，可请求操作授权。不会传递输入框正文，请在终端输入项目要求。")
        if messagebox.askokcancel(self.root.title(), msg + "\n\n" + path, parent=self.root,
                                  default="cancel"):
            self.begin("project", Path(path))

    def begin(self, mode, folder=None):
        if self.active or (mode != "status" and self.current is None):
            return
        preview_only = self.preview_only.get()
        if mode in ("send", "project") and (preview_only or not self.access.identity):
            return
        task, floor = self.text(), self.minimum.get()
        expected = None if mode == "status" else selection_id(self.access, self.current, task)
        self.active = mode
        self.cancelled = Event()
        self.refresh_choice()
        if mode != "status":
            self.set_result("")
        self.note.config(text=self.draft or self.tr("Working…", "正在处理…"))

        def work():
            # Return the latest observation to Tk without re-querying or resending.
            snapshots = []
            response, error = None, ""
            try:
                if mode == "status":
                    with Server(self.executable, self.cancelled) as server:
                        response = server.inspect()
                else:
                    response = execute(task, floor, mode=mode, preview_id=expected,
                                       executable=self.executable, cancelled=self.cancelled,
                                       folder=folder, on_access=snapshots.append, preview_only=preview_only)
                    if response.get("block"):
                        raise RouteError(response["block"])
            except RouteError as exc:
                error = str(exc)
            except (ValueError, OSError, RuntimeError, subprocess.SubprocessError,
                    TypeError, AttributeError, KeyError):
                error = "client_failed"
            self.events.put((mode, response, error, snapshots[-1] if snapshots else None))

        Thread(target=work, daemon=True).start()

    def poll(self):
        try:
            mode, data, error, latest = self.events.get_nowait()
        except Empty:
            if (self.access and not self.active and self.current
                    and (self.access.available() or self.access.headroom(self.current.model) <= 0)):
                self.refresh_choice()
        else:
            self.active = None
            if self.closed:
                self.root.destroy()
                return
            self.last_error = error
            if latest and not error:
                self.access = latest
                self.meters()
            if error:
                # A real change of eligibility or route deserves a fresh preview.
                # On protocol, transport or authentication failure, discard the binding.
                update = latest and (latest.available() == error or error in (
                    "preview_changed", "reserve", "quality_floor", "no_models"))
                self.access = latest if update else None
                self.meters()
                self.note.config(text=self.draft or self.tr("Paused", "已暂停"))
                if mode != "status":
                    message = self.error(error)
                    if update and error == "preview_changed":
                        message = self.tr(
                            "The account or selection changed. The preview is up to date. "
                            "No text was sent. Check the new selection before continuing.",
                            "账号或选模结果有变化，已自动更新预览。未发送正文，请核对新选择后再继续。")
                    self.set_result(message)
            elif mode == "status":
                self.access = data
                self.meters()
                self.note.config(text=self.draft or self.tr("Result", "结果"))
            elif mode == "project":
                self.note.config(text=self.tr("Project terminal", "项目终端"))
                self.set_result(self.tr("Started Codex with the selected settings. Confirm them in "
                                        "the terminal and enter your project request there. No prompt was sent.",
                                        "已按所选档位启动 Codex。请在终端中核对模型并输入项目要求。没有发送正文。"))
            elif mode == "check":
                self.note.config(text=self.tr("Session checked", "会话检查通过"))
                self.set_result(self.tr("Codex accepted the model and effort. No task text was sent. "
                                        "No review was granted.", "Codex 已接受模型、推理档位与标准速度。"
                                        "未发送任务正文，没有生成审核回执。")
                                + "\n\n" + display(data["model"]) + "  /  " + data["effort"] + "  /  Standard")
            else:
                self.set_result(data["text"])
                self.count.config(text=self.tr("Usage before sending", "本次发送前的余量"))
                self.draft = self.tr("Draft · Unreviewed · ", "草稿 · 未审核 · ") + display(data["model"])
                self.draft_task = self.text()
                self.last_draft = (self.draft_task, self.draft, data["text"])
                self.note.config(text=self.draft)
            self.refresh_choice()
        self.timer = self.root.after(125, self.poll)

    def stop(self):
        self.cancelled.set()
        self.cancel.config(state="disabled")
        self.note.config(text=self.tr("Stopping…", "正在停止…"))

    def close(self):
        if self.active:
            self.closed = True
            self.stop()
            self.root.withdraw()
        else:
            self.root.after_cancel(self.timer)
            self.root.destroy()

    def set_result(self, text):
        self.draft = ""
        self.copy.config(text=self.tr("Copy result", "复制结果"))
        self.answer.config(state="normal")
        self.answer.delete("1.0", "end")
        self.answer.insert("1.0", text)
        self.answer.config(state="disabled")

    def clear(self):
        self.task.delete("1.0", "end")
        self.task.edit_reset()
        self.minimum.set("auto")
        self.last_draft = None
        self.draft_task = ""
        self.set_result("")
        self.note.config(text=self.tr("Result", "结果"))
        self.refresh_choice()

    def load_text(self):
        name = filedialog.askopenfilename(parent=self.root,
            filetypes=[("UTF-8", "*.txt *.md *.csv *.py *.json"), ("All files", "*.*")])
        if name:
            try:
                value = read_task(Path(name))
            except RouteError as exc:
                messagebox.showerror(self.root.title(), self.error(str(exc)), parent=self.root)
                return
            self.clear()
            self.task.insert("1.0", value)
            self.refresh_choice()

    def copy_answer(self):
        value = self.answer.get("1.0", "end-1c")
        if value:
            self.root.clipboard_clear()
            self.root.clipboard_append(value)
            self.copy.config(text=self.tr("Copied", "已复制"))


def open_window(executable=None, language=None):
    root = tk.Tk()
    root.withdraw()
    Desk(root, executable, language)
    root.deiconify()
    root.mainloop()
