"""Local task classification and model selection. Nothing here authenticates a user
or awards a review. Do not import the evidence engine into this module.
"""
from dataclasses import dataclass, field
import hashlib
import math
import re
import time
import unicodedata

# Subscription names guide preferences only. model/list decides what is available.
PLANS = {
    "free": "basic", "go": "basic", "plus": "plus",
    "pro": "pro", "prolite": "pro", "promax": "pro",
    "team": "workspace", "business": "workspace",
    "self_serve_business_prolite": "workspace",
    "enterprise": "workspace", "ent26": "workspace",
    "edu": "workspace", "edu_plus": "workspace", "edu_pro": "workspace",
    "sci": "workspace", "sci_plus": "workspace", "law": "workspace", "finserv": "workspace",
    "self_serve_business_usage_based": "metered", "hc_consumption": "metered",
    "enterprise_cbp_automation": "metered", "enterprise_cbp_usage_based": "metered",
}
LEVELS = ("quick", "routine", "deep", "final")
EFFORTS = ("low", "medium", "high", "xhigh", "max", "ultra")
# Explicit candidates. Do not infer capabilities or price from a model's name.
LUNA = ("gpt-6-luna", "gpt-5.6-luna")
SOL = ("gpt-6.2-sol", "gpt-6.1-sol", "gpt-6-sol")
TERRA = ("gpt-6.1-terra",)
ASTRA = ("gpt-6.3-astra", "gpt-6.2-astra", "gpt-6-astra")
KNOWN = frozenset(LUNA + SOL + TERRA + ASTRA)

# ASCII word boundaries let English markers abut Chinese characters, while
# keeping "assignment" distinct from "reassignment".
FINAL = re.compile(
    r"\b(?:final(?:ise|ize)?|submi(?:t|ssion)|coursework|dissertation|thesis|graded|"
    r"assignments?|homework|assessed|assessment|capstone|sign[- ]?off|audit|peer review|"
    r"production|publish|deploy(?:ment)?|release|contracts?|prescriptions?|medications?|"
    r"clinical|diagnos\w*|dosage|medical|patients?|legal|financial|safety[- ]critical|"
    r"security review|compliance|lab report|official report|exam)\b|"
    r"终审|定稿|交付|最终|提交|交作业|要交|课程作业|评分|结课|考核|毕业|论文|实验报告|正式|验收|"
    r"大作业|课程设计|投标文件|发布|投产|生产环境|上线|部署|审计|医疗|临床|诊断|处方|患者|病人|病历|用药|药量|剂量|"
    r"法律|合同|投资|财务|考试|答辩", re.ASCII)
DEEP = re.compile(
    r"\b(?:review|verify|validate|proof|prove|derive|analysis|analyse|analyze|evaluate|"
    r"debug(?:ging)?|refactor(?:ing)?|implement(?:ation|ing)?|investigate|optimise|optimize|architect\w*|regression|"
    r"experiment|statistics|research|security|concurren\w+|citation|migration|"
    r"algorithm|reproduce|codebase|critical|technical report|report|proofread)\b|"
    r"审核|审查|复核|评审|核对|验证|证明|推导|分析|实验|统计|安全|排查|排错|修复|"
    r"优化|重构|算法|实现|开发|架构|并发|研究|引用|文献|报告|技术|代码|润色|复杂|重要|"
    r"作业|计算|脚本|迁移|风控|\x60\x60\x60", re.ASCII)
QUICK = re.compile(
    r"^(?:(?:hi|hello|thanks|hey|你好|谢谢)[!！。,.， ]*|"
    r"(?:(?:what is|calculate|compute|请?算一下|计算|请计算)\s*)?[-+*/×÷()=\d.\s]{3,55}[?？]?|"
    r"(?:please\s+)?(?:translate|rephrase|fix (?:a )?typo|correct spelling|"
    r"uppercase|lowercase|sort|请翻译|翻译|改错别字|改成大写|按字母排序|纠正拼写)"
    r"(?:\b|[:：\s]|成|为|一下).{1,210})$")


class RouteError(ValueError):
    """Only public error identifiers cross the boundary into the CLI and UI."""


def classify(task, minimum="auto"):
    if not isinstance(task, str) or not task.strip() or len(task) > 60_000 or "\0" in task:
        raise RouteError("invalid_task")
    if minimum not in ("auto", *LEVELS):
        raise RouteError("invalid_level")
    s = unicodedata.normalize("NFKC", task).strip().casefold()
    if FINAL.search(s):
        level = "final"
    elif len(s) > 2400 or s.count("\n") >= 30:
        level = "deep"
    elif QUICK.fullmatch(s) and (not DEEP.search(s) or
            re.fullmatch(r"(?:计算|请计算)\s*[-+*/×÷()=\d.\s]{3,55}[?？]?", s)):
        level = "quick"
    elif DEEP.search(s):
        level = "deep"
    else:
        # Unclear prompts stay off the cheapest tier by default.
        level = "routine"
    if minimum != "auto" and LEVELS.index(minimum) > LEVELS.index(level):
        return minimum
    return level


@dataclass(frozen=True)
class Window:
    minutes: int
    left: float
    reset: int


@dataclass(frozen=True)
class Access:
    plan: str
    models: dict
    windows: tuple
    excluded: frozenset
    block: str = ""
    identity: str = field(default="", repr=False)

    model_windows: dict = field(default_factory=dict)

    def headroom(self, model, now=None):
        """Smallest current general, spending or model-specific allowance."""
        now = time.time() if now is None else now
        if model not in self.models or model in self.excluded:
            return 0
        limits = self.windows + self.model_windows.get(model, ())
        if not limits or any(w.reset <= now for w in limits):
            return 0
        return min(w.left for w in limits)

    @property
    def family(self):
        return PLANS.get(self.plan, "unknown")

    def available(self, now=None):
        if self.block:
            return self.block
        now = time.time() if now is None else now
        if not self.windows or any(w.reset <= now for w in self.windows):
            return "stale_usage"
        if any(w.left <= 0 for w in self.windows):
            return "quota_exhausted"
        if not any(self.headroom(name, now) > 0 for name in self.models):
            return "no_models"
        return ""

    def public(self):
        return {"plan": self.plan, "family": self.family,
                "windows": [vars(w) for w in self.windows],
                "models": {k: list(v) for k, v in self.models.items()},
                "model_windows": {k: [vars(w) for w in v] for k, v in self.model_windows.items()},
                "bound": bool(self.identity),
                "excluded": sorted(self.excluded), "block": self.available() or None}


def _clean_models(rows):
    out = {}
    if not isinstance(rows, list):
        raise RouteError("bad_catalogue")
    for m in rows:
        if not isinstance(m, dict) or m.get("hidden") is not False:
            continue
        name = m.get("model")
        if not isinstance(name, str) or name not in KNOWN or m.get("id") != name:
            continue
        modalities = m.get("inputModalities", ["text"])
        if not isinstance(modalities, list) or "text" not in modalities:
            continue
        efforts = m.get("supportedReasoningEfforts")
        if not isinstance(efforts, list):
            continue
        if name in out:
            raise RouteError("bad_catalogue")
        supported = tuple(e for e in EFFORTS if any(
            isinstance(row, dict) and row.get("reasoningEffort") == e for row in efforts))
        if supported:
            out[name] = supported
    return out


def _read_windows(bucket):
    windows = []
    if not isinstance(bucket, dict):
        raise RouteError("missing_usage")
    if (bucket.get("spendControlReached", False) is not False
            or bucket.get("rateLimitReachedType") is not None):
        raise RouteError("quota_exhausted")
    individual = bucket.get("individualLimit")
    if individual is not None:
        if not isinstance(individual, dict) or type(individual.get("remainingPercent")) is not int:
            raise RouteError("missing_usage")
        if not 0 < individual["remainingPercent"] <= 100:
            raise RouteError("quota_exhausted")
    for k in ("primary", "secondary"):
        data = bucket.get(k)
        if data is None:
            continue
        if not isinstance(data, dict):
            raise RouteError("missing_usage")
        used = data.get("usedPercent")
        duration = data.get("windowDurationMins")
        reset = data.get("resetsAt")
        if (type(used) not in (float, int) or not 0 <= used <= 100 or not math.isfinite(used)
                or type(duration) is not int or duration <= 0 or type(reset) is not int
                or not 0 < reset < 32_503_680_000 or any(w.minutes == duration for w in windows)):
            raise RouteError("missing_usage")
        windows.append(Window(duration, 100 - used, reset))
    if not windows:
        raise RouteError("missing_usage")
    if individual is not None and individual.get("limit") != "unlimited":
        reset = individual.get("resetsAt")
        if type(reset) is not int or not 0 < reset < 32_503_680_000:
            raise RouteError("missing_usage")
        # Zero minutes distinguishes a personal spending cap from a rolling window.
        windows.append(Window(0, individual["remainingPercent"], reset))
    return tuple(sorted(windows, key=lambda w: w.minutes))


def inspect_access(account, rates, rows, *, now=None):
    """Reduce account data immediately. Never return an email, identifier or balance."""
    now = time.time() if now is None else now
    if not isinstance(account, dict) or account.get("type") != "chatgpt":
        return Access("unknown", {}, (), frozenset(), "chatgpt_required")
    raw_plan = account.get("planType")
    plan = raw_plan if isinstance(raw_plan, str) and raw_plan in PLANS else "unknown"
    models = _clean_models(rows)
    excluded = set()
    model_windows = {}
    windows = ()
    identity = ""
    block = ""
    if plan == "unknown":
        block = "unknown_plan"
    elif PLANS[plan] == "metered":
        block = "metered_plan"
    try:
        if not isinstance(rates, dict):
            raise RouteError("missing_usage")
        ident = rates.get("accountId")
        if isinstance(ident, str) and ident.strip():
            identity = hashlib.sha256(ident.encode()).hexdigest()
        table = rates.get("rateLimitsByLimitId")
        if table is None:
            table = {}
        if not isinstance(table, dict):
            raise RouteError("missing_usage")
        bucket = table.get("codex") if table else rates.get("rateLimits")
        if not isinstance(bucket, dict) or bucket.get("limitId", "codex") != "codex":
            raise RouteError("missing_usage")
        if bucket.get("planType") not in (None, plan):
            raise RouteError("account_changed")
        windows = _read_windows(bucket)
        if rates.get("ordinaryUsageAllowed") is not True:
            raise RouteError("included_unconfirmed")
        # A separate exhausted model bucket must not be covered by general headroom.
        for key, item in table.items():
            if key == "codex":
                continue
            slug = item.get("normalModelSlug") if isinstance(item, dict) else None
            affected = {s for s in (slug, key) if isinstance(s, str) and s in models}
            if affected:
                try:
                    limits = _read_windows(item)
                    if (item.get("planType") not in (None, plan)
                            or any(w.reset <= now or w.left <= 0 for w in limits)):
                        excluded.update(affected)
                    else:
                        for name in affected:
                            model_windows[name] = model_windows.get(name, ()) + limits
                except RouteError:
                    excluded.update(affected)
    except RouteError as exc:
        block = block or str(exc)
    return Access(plan, models, windows, frozenset(excluded), block, identity, model_windows)


@dataclass(frozen=True)
class Route:
    level: str
    model: str = ""
    effort: str = ""
    reason: str = ""
    blocked: str = ""

    def public(self):
        return {"status": "PAUSED" if self.blocked else "PREVIEW",
                "approval": False, "level": self.level, "model": self.model or None,
                "effort": self.effort or None, "speed": "standard", "reason": self.reason,
                "block": self.blocked or None}


def choose(access, task, minimum="auto", *, now=None):
    level = classify(task, minimum)
    problem = access.available(now)
    if problem:
        return Route(level, blocked=problem)
    headroom = min(w.left for w in access.windows)
    # A local reserve for optional work. Never lower the floor of important work.
    if headroom <= 10 and level in ("quick", "routine"):
        return Route(level, blocked="reserve")
    family = access.family
    if level == "final":
        names = ASTRA
        efforts = ("ultra", "max", "xhigh") if family == "pro" else ("max", "xhigh")
        reason = "formal_floor"
    elif level == "deep":
        names = ASTRA
        efforts = ("xhigh", "high", "max") if family == "pro" else ("high", "xhigh", "max")
        reason = "technical_floor"
    elif level == "quick":
        names, efforts, reason = LUNA + TERRA + SOL + ASTRA, ("low", "medium"), "simple"
    else:
        # A healthy bucket for one Sol must never qualify a different Sol.
        balanced = tuple(name for name in SOL if access.headroom(name, now) > 25
                         and any(e in access.models.get(name, ()) for e in ("medium", "high")))
        if family == "basic" or not balanced:
            names, efforts, reason = TERRA + SOL + LUNA + ASTRA, ("medium", "high"), "conserve"
        else:
            names, reason = balanced + TERRA + ASTRA + LUNA, "balanced"
            efforts = ("medium", "high") if family == "plus" else ("high", "medium")
    reserved = False
    for name in names:
        left = access.headroom(name, now)
        if left <= 0:
            continue
        if left <= 10 and level in ("quick", "routine"):
            reserved = True
            continue
        for effort in efforts:
            if effort in access.models.get(name, ()):
                return Route(level, name, effort, reason)
    if reserved:
        return Route(level, blocked="reserve")
    return Route(level, blocked="quality_floor" if level in ("deep", "final") else "no_models")
