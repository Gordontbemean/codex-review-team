"""Offline plan, catalogue and task-policy matrix. No real accounts."""
import itertools
from pathlib import Path
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from review_team import routing as r

NOW = 2_000_000_000
MODES = list(r.KNOWN)


def row(name, *efforts, hidden=False):
    return {"id": name, "model": name, "hidden": hidden, "inputModalities": ["text"],
            "supportedReasoningEfforts": [{"reasoningEffort": e} for e in efforts or r.EFFORTS]}


def windows(plan="plus", short=50, week=70, now=NOW):
    def window(minutes, left):
        return dict(windowDurationMins=minutes, usedPercent=100 - left, resetsAt=now + 1200)
    return dict(limitId="codex", planType=plan, primary=window(10080, week),
                secondary=window(300, short) if short is not None else None,
                rateLimitReachedType=None, spendControlReached=False)


def fixture(plan="plus", short=50, week=70, catalog=None, ordinary=True, overrides=None, now=NOW):
    core = windows(plan, short, week, now)
    if overrides:
        core.update(overrides)
    account = dict(type="chatgpt", planType=plan)
    rates = dict(accountId="fixture-account", rateLimitsByLimitId={"codex": core}, ordinaryUsageAllowed=ordinary)
    return r.inspect_access(account, rates, [row(n) for n in MODES] if catalog is None else catalog, now=now)


def route(text, **kwargs):
    return r.choose(fixture(**kwargs), text, now=NOW)


class Tasks(unittest.TestCase):
    def test_bilingual_classification(self):
        groups = {
            "quick": ["2+2?", "翻译：The door is open.", "Translate 'hello' into French.", "请计算 6×8"],
            "routine": ["Explain this paragraph.", "给我一个三天的阅读计划", "ordinary task", "Hi, explain entropy"],
            "deep": ["帮我推导这个公式", "Find a regression in the algorithm",
                     "Proofread these paragraphs", "review code", "a" * 2402, "class Test:\n" * 40],
            "final": ["帮我终审一份实验报告", "Translate the final lab report", "请检查这个上线版本",
                      "Audit my financial statements", "Check my thesis",
                      "Please translate the patient's clinical note", "final coursework report"]
        }
        for expected, samples in groups.items():
            for text in samples:
                with self.subTest(task=text[:40]):
                    self.assertEqual(r.classify(text), expected)


    def test_mixed_language_and_consequential_prompts(self):
        for task in ("帮我把这份coursework做完", "请核对我的assignment报告", "Please finish my assessed assignment",
                     "帮我把大作业做完", "把这次课程设计检查一下", "Translate my prescription",
                     "proofread a contract", "翻译这份处方", "给助教的最终稿", "写一份投标文件"):
            with self.subTest(task=task):
                self.assertEqual(r.classify(task), "final")
        self.assertEqual(r.classify("请帮我debug一下"), "deep")
        self.assertEqual(r.classify("请算一下 2+2"), "quick")
        self.assertEqual(r.classify("An unfinished business idea"), "routine")
        self.assertEqual(r.classify("Explain the word reassignment"), "routine")

    def test_minimum_cannot_weaken(self):
        self.assertEqual(r.classify("final report", "quick"), "final")
        self.assertEqual(r.classify("2*2", "final"), "final")
        self.assertEqual(r.classify("请审核", "routine"), "deep")
        with self.assertRaises(r.RouteError):
            r.classify("test", "ultra")

    def test_invalid_text(self):
        for text in ("", None, "  ", "x" * 60001, "a\0b"):
            with self.assertRaises(r.RouteError):
                r.classify(text)

    def test_simple_never_ultra(self):
        for p in r.PLANS:
            result = route("2+2", plan=p)
            if not result.blocked:
                self.assertEqual((result.model, result.effort), ("gpt-6-luna", "low"))

    def test_plan_effort(self):
        self.assertEqual(route("Experiment analysis", plan="plus").effort, "high")
        self.assertEqual(route("Experiment analysis", plan="prolite").effort, "xhigh")
        self.assertEqual(route("Final thesis", plan="plus").effort, "max")
        self.assertEqual(route("Final thesis", plan="promax").effort, "ultra")
        self.assertEqual(route("Final thesis", plan="pro").effort, "ultra")

    def test_conserve_without_weakening_formal(self):
        self.assertEqual(route("Explain a paragraph").model, "gpt-6.2-sol")
        self.assertEqual(route("Explain a paragraph", short=25).model, "gpt-6.1-terra")
        self.assertEqual(route("Explain a paragraph", week=10).blocked, "reserve")
        self.assertEqual(route("2+2", short=10).blocked, "reserve")
        for level in ("code review", "final audit"):
            self.assertEqual(route(level, week=1), route(level, week=90))

    def test_only_returned_efforts(self):
        opts = [row("gpt-6.3-astra", "persistent", "ultra", "medium")]
        self.assertEqual(route("Final review", catalog=opts).blocked, "quality_floor")
        self.assertEqual(route("technical report", catalog=opts).blocked, "quality_floor")
        self.assertEqual(route("Final review", plan="pro", catalog=opts).effort, "ultra")

    def test_hidden_and_unrecognised_models(self):
        opts = [row("gpt-6.3-astra", hidden=True), row("future-xyz"),
                dict(row("gpt-6.2-astra"), inputModalities=["image"]),
                dict(row("gpt-6-astra"), model="untrusted"), row("gpt-6-luna")]
        self.assertEqual(route("final report", catalog=opts).blocked, "quality_floor")
        self.assertEqual(route("2+2", catalog=opts).model, "gpt-6-luna")
        self.assertEqual(route("3+2", catalog=[]).blocked, "no_models")

    def test_free_go_and_managed_accounts(self):
        for p in ("free", "go"):
            opts = [row("gpt-6-luna")]
            self.assertEqual(route("2*9", plan=p, catalog=opts).model, "gpt-6-luna")
            self.assertEqual(route("release", plan=p, catalog=opts).blocked, "quality_floor")
        for p in ("team", "business", "enterprise", "edu"):
            self.assertEqual(route("final report", plan=p).effort, "max")
        self.assertEqual(route("2+2", plan="self_serve_business_usage_based").blocked, "metered_plan")
        self.assertEqual(route("2+2", plan="future").blocked, "unknown_plan")

    def test_matrix_never_grants_review(self):
        for p, left, prompt in itertools.product(r.PLANS, [0, 5, 20, 90],
                                                 ("2+2", "Explain this", "review code", "final report")):
            result = route(prompt, plan=p, week=left)
            self.assertIs(result.public()["approval"], False)
            if result.blocked:
                self.assertFalse(result.model)
                continue
            self.assertEqual(result.public()["speed"], "standard")
            self.assertGreater(left, 0)
            if p not in ("pro", "prolite", "promax") or result.level != "final":
                self.assertNotIn(result.effort, ("ultra", "persistent"))
            if result.level == "final":
                self.assertIn(result.model, r.ASTRA)
                self.assertIn(result.effort, ("xhigh", "max", "ultra"))


class Eligibility(unittest.TestCase):
    def test_two_windows_in_either_order(self):
        self.assertEqual(route("final", short=0, week=70).blocked, "quota_exhausted")
        self.assertEqual(route("final", short=70, week=0).blocked, "quota_exhausted")
        entry = windows(short=15, week=69)
        a = fixture(overrides=dict(primary=entry["secondary"], secondary=entry["primary"]))
        self.assertEqual([w.left for w in a.windows], [15, 69])

    def test_weekly_only_supported(self):
        a = fixture("prolite", short=None)
        self.assertEqual(a.available(NOW), "")
        self.assertEqual(a.windows[0].minutes, 10080)
        self.assertEqual(a.available(NOW + 1200), "stale_usage")

    def test_negative_provider_signals(self):
        for state in (False, None, "yes", 1):
            self.assertEqual(route("final", ordinary=state).blocked, "included_unconfirmed")
        for override in ({"spendControlReached": True}, {"rateLimitReachedType": "rate_limit_reached"},
                         {"spendControlReached": "false"}):
            self.assertEqual(route("final", overrides=override).blocked, "quota_exhausted")

    def test_unknown_login_or_quota(self):
        account = dict(type="chatgpt", planType="pro")
        for bad in (None, {"type": "apiKey"}, {"type": "unknown"}):
            self.assertEqual(r.inspect_access(bad, {}, []).block, "chatgpt_required")
        for data in (None, {}, {"rateLimitsByLimitId": {"other": windows()}}):
            self.assertEqual(r.inspect_access(account, data, []).block, "missing_usage")
        self.assertEqual(route("2+2", overrides={"planType": "pro"}).blocked, "account_changed")

    def test_malformed_and_stale(self):
        win = windows()["primary"]
        for k, v in [("usedPercent", True), ("usedPercent", -1), ("usedPercent", 101),
                     ("usedPercent", float("nan")), ("usedPercent", None), ("resetsAt", "yesterday"),
                     ("resetsAt", None), ("resetsAt", NOW * 1000), ("windowDurationMins", 0),
                     ("windowDurationMins", 300)]:
            self.assertEqual(route("final", overrides={"primary": dict(win, **{k: v})}).blocked,
                             "missing_usage")
        self.assertEqual(route("final", overrides={"primary": dict(win, resetsAt=NOW)}).blocked,
                         "stale_usage")

    def test_primary_table_beats_stale_legacy_data(self):
        account = dict(type="chatgpt", planType="plus")
        data = dict(rateLimits=windows(short=95), rateLimitsByLimitId={"codex": windows(short=0)},
                    ordinaryUsageAllowed=True)
        a = r.inspect_access(account, data, [row("gpt-6-luna")])
        self.assertEqual(a.available(NOW), "quota_exhausted")
        del data["rateLimitsByLimitId"]
        self.assertFalse(r.inspect_access(account, data, [row("gpt-6-luna")]).available(NOW))

    def test_model_specific_bucket_excluded(self):
        account = dict(type="chatgpt", planType="plus")
        table = {"codex": windows(), "special": dict(windows(short=0), normalModelSlug="gpt-6.3-astra")}
        data = dict(rateLimitsByLimitId=table, ordinaryUsageAllowed=True)
        a = r.inspect_access(account, data, [row(name) for name in r.ASTRA], now=NOW)
        self.assertEqual(r.choose(a, "final audit", now=NOW).model, "gpt-6.2-astra")

    def test_sanitised(self):
        account = dict(type="chatgpt", planType="plus", email="redacted", workspaceName="redacted")
        data = dict(rateLimits=dict(windows(), credits={"balance": "redacted"}),
                    accountId="redacted", ordinaryUsageAllowed=True)
        summary = r.inspect_access(account, data, [row("gpt-6-luna")]).public()
        self.assertNotIn("redacted", str(summary))

    def test_personal_cap_reservation_and_expiry(self):
        def cap(amount, reset=NOW + 2):
            return dict(limit="15", remainingPercent=amount, resetsAt=reset)
        self.assertEqual(route("2+2", overrides=dict(individualLimit=cap(1))).blocked, "reserve")
        self.assertEqual(route("Explain", overrides=dict(individualLimit=cap(25))).model, r.TERRA[0])
        self.assertEqual(route("final", overrides=dict(individualLimit=cap(5))).effort, "max")
        self.assertEqual(route("final", overrides=dict(individualLimit=cap(0))).blocked, "quota_exhausted")
        self.assertEqual(route("final", overrides=dict(individualLimit=cap(85, NOW))).blocked, "stale_usage")
        unbounded = dict(limit="unlimited", remainingPercent=100, resetsAt=0)
        self.assertEqual(route("Explain", overrides=dict(individualLimit=unbounded)).model, r.SOL[0])

    def test_model_windows_are_checked_at_selection_time(self):
        def specific(left, plan="plus", names=(r.SOL[0], r.TERRA[0])):
            item = dict(windows(plan, short=left), normalModelSlug=r.SOL[0])
            item["primary"]["resetsAt"] = NOW+2
            data = {"rateLimitsByLimitId": {"codex": windows(), "special": item},
                    "ordinaryUsageAllowed": True}
            return r.inspect_access(dict(type="chatgpt", planType="plus"), data,
                                    [row(n) for n in names], now=NOW)
        for left in (0, 1, 10, 25):
            self.assertEqual(r.choose(specific(left), "Explain", now=NOW).model, r.TERRA[0])
        self.assertEqual(r.choose(specific(26), "Explain", now=NOW).model, r.SOL[0])
        self.assertEqual(r.choose(specific(26), "Explain", now=NOW+3).model, r.TERRA[0])
        self.assertEqual(r.choose(specific(80, "pro"), "Explain", now=NOW).model, r.TERRA[0])
        self.assertEqual(specific(0, names=(r.SOL[0],)).available(NOW), "no_models")
        self.assertEqual(r.choose(specific(5, names=(r.SOL[0],)), "Explain", now=NOW).blocked, "reserve")

    def test_balanced_selection_checks_each_sol_and_its_efforts(self):
        for effort, expected in (("medium", r.SOL[1]), ("low", r.TERRA[0])):
            table = {"codex": windows(), r.SOL[0]: windows(short=15),
                     r.SOL[1]: windows(short=80)}
            data = dict(rateLimitsByLimitId=table, ordinaryUsageAllowed=True)
            catalog = [row(r.SOL[0]), row(r.SOL[1], effort), row(r.TERRA[0])]
            a = r.inspect_access(dict(type="chatgpt", planType="plus"), data, catalog, now=NOW)
            self.assertEqual(r.choose(a, "Explain", now=NOW).model, expected)

    def test_high_stakes_plurals_and_debugging(self):
        for text in ("请翻译：患者病历", "Translate: patients taking two medications",
                     "Translate medication advice", "翻译病人用药说明"):
            self.assertEqual(r.classify(text), "final")
        self.assertEqual(r.classify("Debugging a bug"), "deep")

    def test_duplicate_model_rows(self):
        with self.assertRaises(r.RouteError):
            fixture(catalog=[row("gpt-6.3-astra"), row("gpt-6.3-astra")])


if __name__ == "__main__":
    unittest.main()
