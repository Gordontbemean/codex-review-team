"""Interactive, local walkthrough. The same scenes generate the README previews."""
from html import escape

from .routing import Access, EFFORTS, Window, choose


def examples(zh=False):
    """Route three tasks through the real selector, using a synthetic account."""
    from .__main__ import demo

    names = ("gpt-6-luna", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6.3-astra")
    models = {n: EFFORTS[:-1] for n in names}
    casual = "解释信号放大器的工作原理。" if zh else "Explain how a signal amplifier works."
    final = "终审放大器的实验报告。" if zh else "Review the final lab report on the amplifier."
    cases = []
    for remaining, text in ((76, casual), (18, casual), (18, final)):
        snapshot = Access("plus", models, (Window(10080, remaining, 2_000_000_000),), frozenset())
        result = choose(snapshot, text, now=1_900_000_000).public()
        cases.append(dict(result, remaining=remaining, task=text))
    return dict(status="SIMULATED", network=False, approval=False, sent=False,
                cases=cases, checks=demo(), reviewers={"Claude": "PENDING", "Gemini": "PENDING"})


def scene(index, data, zh=False):
    """A 1040 x 544 vector scene shared between the Tk guide and static documentation."""
    if index not in range(4):
        raise ValueError("Select a step between 0 and 3.")
    out = []
    navy, ink, faint, mint = "#122845", "#132740", "#4D6481", "#69DDC7"
    teal, blue = "#00665C", "#234BAB"
    text = lambda en, cn: cn if zh else en

    def box(x, y, width, height, fill):
        out.append(("box", x, y, width, height, fill))

    def label(x, y, value, size=17, fill=ink, weight=400):
        out.append(("label", x, y, str(value), size, fill, weight))

    def pill(x, y, width, caption, bg, fg):
        box(x, y, width, 32, bg)
        label(x + 12, y + 6, caption, 14, fg, 700)

    steps = [text("Route a task", "选择模型"), text("Save allowance", "节省额度"),
             text("Review a report", "保留质量要求"), text("Check the claim", "核对论断")]
    titles = [text("A model for the task", "为任务选择模型"),
              text("Same question, less headroom", "同一个问题，余量变少了"),
              text("A higher bar for final work", "正式工作保留高能力档位"),
              text("A claim that changed in editing", "改稿改变了论断")]
    box(0, 0, 1040, 544, "#F2F6FC")
    box(0, 0, 246, 544, navy)
    box(25, 28, 8, 25, mint)
    box(38, 35, 8, 18, "#BDD6FF")
    box(51, 21, 8, 32, mint)
    label(72, 27, "REVIEW TEAM", 18, "#FFFFFF", 700)
    label(25, 86, text("OFFLINE DEMO", "离线演示"), 14, mint, 700)
    for i, name in enumerate(steps):
        y = 126 + i * 56
        if i == index:
            box(0, y, 246, 47, "#23405F")
            box(0, y, 5, 47, mint)
        label(25, y+12, f"{i+1:02}", 16, mint if i == index else "#C6D4E6", 700)
        label(63, y+11, name, 17, "white" if i == index else "#C6D4E6", 700 if i == index else 400)
    label(25, 443, text("Synthetic data", "模拟数据"), 17, "white", 700)
    label(25, 474, text("No sign-in or network.", "无需登录，全程离线。"), 15, "#C6D4E6")
    label(25, 500, text("No reviews issued.", "不生成审核回执。"), 15, "#C6D4E6")
    label(282, 30, f"{index + 1}   /   4", 15, blue, 700)
    label(282, 62, titles[index], 32, ink, 700)
    if index < 3:
        row = data["cases"][index]
        left = row["remaining"]
        box(282, 128, 722, 100, "white")
        label(304, 143, text("TASK", "任务"), 14, faint, 700)
        label(304, 173, row["task"], 21, ink, 600)
        label(282, 254, text("Plus    /    Weekly allowance", "Plus    /    本周额度"), 16, faint, 600)
        label(899, 254, text(f"{left}% left", f"剩余 {left}%"), 16, teal, 700)
        box(282, 290, 722, 9, "#D9E3EF")
        box(282, 290, round(722 * left / 100), 9, "#008574" if left > 25 else "#D98527")
        box(282, 324, 722, 114, "#E0F4EF")
        label(304, 339, text("LOCAL PREVIEW", "本地预览"), 14, teal, 700)
        base, suffix = row["model"].rsplit("-", 1)
        label(304, 374, base.upper() + " " + suffix.title(), 27, teal, 700)
        pill(688, 374, 126, row["effort"].upper(), "white", teal)
        pill(827, 374, 148, row["speed"].title(), "white", teal)
        notes = [text("An ordinary explanation uses balanced reasoning.", "日常问题使用均衡的推理档位。"),
                 text("At 25% or less, routine work prefers the lighter model.", "余量不超过 25% 时，日常任务优先节省额度。"),
                 text("Even with 18% left, the launcher picks Max for this final review.", "即使只剩 18%，正式任务也不会降到日常档位。")]
        label(282, 466, notes[index], 17, ink, 600)
        label(282, 499, text("Standard speed. Nothing has been sent.", "Standard 标准速度，未发送任何任务。"), 15, faint)
    else:
        checks = data["checks"]
        box(282, 126, 722, 144, "white")
        label(304, 141, text("ORIGINAL", "原文"), 14, faint, 700)
        label(304, 166, "The predicted output was 20.0 mV.", 19, teal, 600)
        label(304, 204, text("PROPOSED EDIT", "拟议修改"), 14, faint, 700)
        label(304, 229, "The measured output was 20.0 mV.", 19, "#9B361D", 600)
        pill(813, 221, 158, checks["prediction_changed_to_measurement"], "#FFE8DC", "#963718")
        label(282, 292, text("10.0 mV × 2 gives 20.0 mV. The number is right, but no test took place.",
                             "10.0 mV × 2 得到 20.0 mV。数字正确，但没有做过实测。"), 17, ink)
        label(282, 330, text("INDEPENDENT REVIEW", "独立审核"), 14, faint, 700)
        for x, name in [(282, "Claude"), (652, "Gemini")]:
            box(x, 358, 352, 69, "white")
            label(x+19, 377, name, 19, ink, 700)
            pill(x+194, 375, 133, data["reviewers"][name], "#FFF1D9", "#815116")
        label(282, 458, text("Draft only. Both reviews are still required.", "仅为草稿，仍需两家独立审核。"), 20, ink, 700)
        label(282, 499, text("We have yet to test the full review workflow with Claude and Gemini.",
                             "本测试版的 Claude 和 Gemini 真实双审联调待补。"), 15, faint)
    return out


def svg(index, data, zh=False):
    """No scripts, external resources, account data or foreign objects."""
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="1040" height="544" viewBox="0 0 1040 544">',
             '<title>Codex Review Team | Offline demo</title>']
    for kind, x, y, *args in scene(index, data, zh):
        if kind == "box":
            w, h, colour = args
            parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{colour}"/>')
        else:
            content, size, colour, weight = args
            parts.append(f'<text x="{x}" y="{y+size}" fill="{colour}" font-size="{size}" '
                         f'font-family="Segoe UI, Microsoft YaHei UI, sans-serif" '
                         f'font-weight="{weight}">{escape(content)}</text>')
    return "\n".join(parts + ['</svg>', ''])


def show(parent=None, language="en", *, hidden=False):
    import tkinter as tk

    window = tk.Toplevel(parent) if parent else tk.Tk()
    window.withdraw()
    zh = language == "zh"
    font = "Microsoft YaHei UI" if zh else "Segoe UI"
    data = examples(zh)
    window.title("Codex Review Team   /   " + ("离线演示" if zh else "Offline demo"))
    window.configure(bg="#F2F6FC")
    scale = min(1.1, (window.winfo_screenwidth()-48)/1040, (window.winfo_screenheight()-158)/544)
    canvas = tk.Canvas(window, width=int(1040*scale), height=int(544*scale), highlightthickness=0)
    canvas.pack()
    footer = tk.Frame(window, bg="#F2F6FC", padx=18, pady=10)
    footer.pack(fill="x")
    index = 0

    def render(change=0):
        nonlocal index
        index = (index+change) % 4
        canvas.delete("all")
        for kind, x, y, *args in scene(index, data, zh):
            if kind == "box":
                w, h, colour = args
                canvas.create_rectangle(x*scale, y*scale, (x+w)*scale, (y+h)*scale, fill=colour, width=0)
            else:
                content, size, colour, weight = args
                canvas.create_text(x*scale, y*scale, text=content, fill=colour, anchor="nw",
                                   font=(font, -int(size*scale), "bold" if weight>=600 else "normal"))
        back.config(state="normal" if index else "disabled")
        end = ("重播" if zh else "Replay") if index == 3 else ("下一步" if zh else "Next")
        forward.config(text=end)

    def button(title, command, primary=False):
        return tk.Button(footer, text=title, command=command, relief="flat", width=11, pady=5,
                         fg="white" if primary else "#184ABE", bg="#184ABE" if primary else "white",
                         font=(font, 10, "bold"))

    button("关闭" if zh else "Close", window.destroy).pack(side="left")
    forward = button("", lambda: render(1), True)
    forward.pack(side="right")
    back = button("上一步" if zh else "Previous", lambda: render(-1))
    back.pack(side="right", padx=8)
    window.bind("<Right>", lambda _: render(1))
    window.bind("<Left>", lambda _: render(-1) if index else None)
    window.bind("<Escape>", lambda _: window.destroy())
    render()
    window.resizable(False, False)
    if hidden:
        window.update_idletasks()
        window.destroy()
        return
    window.deiconify()
    if not parent:
        window.mainloop()
