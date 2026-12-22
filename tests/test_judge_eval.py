"""Synthetic fixtures only. These are parser tests, not reviews from a provider."""
import contextlib
import copy
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from review_team import judge_eval as j


def ballots(batch, a="A", b="B"):
    return [{"id": packet["id"], "choice": vote}
            for packet, vote in zip(batch["packets"], (a, b))]


class Comparison(unittest.TestCase):
    def test_both_orders_and_reversed_receipt_order(self):
        for bit in (0, 1):
            with patch.object(j.secrets, "token_hex", return_value=f"{bit:032x}"):
                batch = j.pair("原文", "修订", "Accuracy")
            p, q = batch["packets"]
            self.assertEqual(set(p), {"id", "rubric", "instruction", "A", "B"})
            self.assertEqual((p["A"], p["B"]), (q["B"], q["A"]))
            self.assertNotEqual(p["id"], q["id"])
            for text, label in (("原文", "BEFORE"), ("修订", "AFTER")):
                choices = ballots(batch, *("A" if r["A"] == text else "B" for r in [p, q]))
                result = j.merge(batch, *reversed(choices))
                self.assertEqual(result["outcome"], label)
                self.assertFalse(result["approval"])
                self.assertTrue(result["advisory"])

    def test_position_bias_tie_abstention(self):
        batch = j.pair("first", "second", "clear?")
        for a, b, label in (("A", "A", "DISPUTED"), ("B", "B", "DISPUTED"),
                            ("TIE", "B", "DISPUTED"), ("TIE", "TIE", "TIE"),
                            ("A", "UNCHECKED", "UNCHECKED")):
            self.assertEqual(j.merge(batch, *ballots(batch, a, b))["outcome"], label)

    def test_stale_mutated_or_duplicate(self):
        batch = j.pair("old", "new", "facts")
        votes = ballots(batch)
        for flag in (dict(approval=0), dict(advisory=1)):
            with self.assertRaises(ValueError):
                j.merge({**batch, **flag}, *votes)
        same = j.pair("old", "new", "facts")
        changed = j.pair("old", "new", "style")
        self.assertEqual(batch["version"], same["version"])
        self.assertNotEqual(batch["version"], changed["version"])
        for other in [same, changed]:
            with self.assertRaises(ValueError):
                j.merge(other, *votes)
        with self.assertRaises(ValueError):
            j.merge(batch, votes[0], votes[0])
        with self.assertRaises(ValueError):
            j.merge(batch, *ballots(batch, "PASS", "A"))
        batch["packets"][1]["A"] = "other"
        with self.assertRaises(ValueError):
            j.merge(batch, *votes)
        with self.assertRaises(ValueError):
            j.pair("same", "same", "facts")


class Quiz(unittest.TestCase):
    def setUp(self):
        self.batch = j.quiz()
        self.packet = self.batch["packets"][0]
        truth = {(e, c): expected for _, e, c, expected in j.CASES}
        self.answers = {item["id"]: truth[(item["evidence"], item["candidate"])]
                        for item in self.packet["items"]}
        self.reply = {"id": self.packet["id"], "answers": self.answers}

    def test_blind_payload_and_controls(self):
        self.assertEqual(set(self.packet), {"id", "items", "instruction"})
        for item in self.packet["items"]:
            self.assertEqual(set(item), {"id", "evidence", "candidate"})
        topics = {t for t, *_ in j.CASES}
        self.assertEqual(len(topics), 6)
        for topic in topics:
            self.assertEqual(sorted(v for t, _, _, v in j.CASES if t == topic), ["ERROR", "OK"])
        result = j.score(self.batch, self.reply)
        self.assertFalse(result["approval"])
        self.assertEqual(result["correct"], 12)
        self.assertEqual(result["issues"], [])

    def test_missed_and_false_alarms(self):
        faulty = next(uid for uid, choice in self.answers.items() if choice == "ERROR")
        control = next(uid for uid, choice in self.answers.items() if choice == "OK")
        self.answers[faulty], self.answers[control] = "OK", "ERROR"
        result = j.score(self.batch, self.reply)
        self.assertEqual((result["fn"], result["fp"], result["unchecked"]), (1, 1, 0))
        self.assertEqual((result["miss_rate"], result["false_alarm_rate"]), (1/6, 1/6))
        self.assertEqual(result["coverage"], 1)

    def test_unchecked_never_scores_as_correct(self):
        for key in self.answers:
            self.answers[key] = "UNCHECKED"
        result = j.score(self.batch, self.reply)
        self.assertEqual((result["unchecked"], result["coverage"], result["correct"]), (12, 0, 0))
        self.assertIsNone(result["miss_rate"])
        self.assertIsNone(result["false_alarm_rate"])

    def test_mixed_malformed_and_incomplete(self):
        stale = copy.deepcopy(self.batch)
        stale["packets"][0]["items"][0]["candidate"] = "changed"
        for batch in [stale, j.quiz()]:
            with self.assertRaises(ValueError):
                j.score(batch, self.reply)
        uid = next(iter(self.answers))
        self.answers[uid] = "PASS"
        with self.assertRaises(ValueError):
            j.score(self.batch, self.reply)
        del self.answers[uid]
        with self.assertRaises(ValueError):
            j.score(self.batch, self.reply)
        with self.assertRaises(ValueError):
            j.strict_loads('{"id":"A","id":"B"}')

    def test_cli_round_trip_in_memory(self):
        def call(cmd, *inputs):
            stream = io.StringIO()
            data = [(s if isinstance(s, str) else json.dumps(s)).encode("utf-8-sig") for s in inputs]
            with patch.object(Path, "read_bytes", side_effect=data), contextlib.redirect_stdout(stream):
                j.main([cmd, *["input"] * len(inputs)])
            return json.loads(stream.getvalue())
        batch = call("pair", "甲", "乙", "内容正确")
        self.assertEqual(call("merge", batch, *ballots(batch, "A", "A"))["outcome"], "DISPUTED")
        self.assertEqual(call("quiz")["version"], self.batch["version"])
        self.assertEqual(call("score", self.batch, self.reply)["total"], 12)


if __name__ == "__main__":
    unittest.main()
