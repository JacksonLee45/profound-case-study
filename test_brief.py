"""python -m unittest -v    (no data download, no API key)"""
import contextlib
import copy
import io
import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

import brief
import metrics
import review
import verify

CFG = {"weights": {"visibility": 1, "negative": 1, "citation": 0.5}, "min_signal_points": 3}


def row(i, bad=False, prompt="p1", engine="A", day="2026-01-01", topic="Socks", ok=True):
    return metrics.Row(f"a{i}", day, topic, prompt, False, engine, "US", ok,
                       not bad, False, not bad, 0, 0, None, set(), set(), set(), 0)


class Metrics(unittest.TestCase):
    def test_engine_mix_alone_does_not_move_the_matched_rate(self):
        # Engine A is always bad, B never. Only the volume shifts from B to A.
        before = [row(i, True, engine="A") for i in range(10)] + [row(i, engine="B") for i in range(90)]
        after = [row(i, True, engine="A") for i in range(90)] + [row(i, engine="B") for i in range(10)]
        self.assertEqual(metrics.rate(after, "visibility") - metrics.rate(before, "visibility"), -80)
        self.assertEqual(metrics.matched(before, after, "visibility")["change"], 0)

    def test_new_prompts_are_left_out_of_the_matched_rate(self):
        m = metrics.matched([row(1)], [row(2), row(3, True, prompt="new")], "visibility")
        self.assertEqual((m["change"], m["cells"], m["cells_excluded"]), (0, 1, 1))

    def test_negative_rate_is_per_mention_as_in_the_data_dictionary(self):
        rows = [row(i)._replace(negative=i < 2) for i in range(4)] + [row(9, bad=True)] * 6   # four mentions, two negative, ten answers
        self.assertEqual(metrics.rate(rows, "negative"), 50)
        self.assertIsNone(metrics.rate([row(1, bad=True)], "negative"))

    def test_flip_weight_is_where_the_top_two_tie(self):
        t = lambda points, lost: {"signals": {"negative": {"points": points, "loss": points, "counts": True},
                                              "citation": {"points": lost / 2, "loss": lost, "counts": lost > 0}}}
        self.assertEqual(metrics.flip_weight([t(20, 0), t(8, 20)]), 0.6)
        self.assertIsNone(metrics.flip_weight([t(20, 20), t(8, 10)]))

    def test_no_shared_cells_is_unavailable_not_zero(self):
        self.assertIsNone(metrics.matched([row(1)], [row(2, prompt="new")], "visibility"))

    def test_score_uses_weights_and_ignores_small_changes(self):
        before = [row(i) for i in range(100)]
        self.assertEqual(metrics.score(before, [row(i, i < 10) for i in range(100)], CFG)[0], 15)
        self.assertEqual(metrics.score(before, [row(i, i < 2) for i in range(100)], CFG)[0], 0)

    def test_outage_needs_mostly_failed_day(self):
        rows = [row(i, ok=i > 7) for i in range(10)] + [row(i, engine="B", ok=i > 0) for i in range(10)]
        self.assertEqual(metrics.outages(rows, 0.3), {("2026-01-01", "A")})

    def test_status_says_whether_the_issue_is_new_or_ongoing(self):
        cases = [("2026-10-07", 0, "new"), ("2026-09-26", 9, "new"), ("2026-07-29", 1, "steady"), ("2026-07-29", 5, "worse"), ("2026-07-29", -5, "easing")]
        for week, loss, want in cases:
            with self.subTest(want):
                self.assertEqual(metrics.status(week, "2026-10-01", loss, 4), want)

    def test_onset_finds_the_step(self):
        self.assertEqual(metrics.onset([(str(i), 10 if i < 6 else 40) for i in range(12)]), "6")


class Verdict(unittest.TestCase):
    FACTS = {"socks.score": {"value": 1.0, "show": "1.0"}}
    ROWS = {"a1": row(1), "a2": row(2, topic="Hats")}
    GOOD = {"pick": "Socks", "headline": "Socks slipped by {socks.score}.", "why": ["Because.", "Also."], "next_steps": ["Look.", "Fix."],
            "priority_effect": "None set.", "reviews": [{"topic": "Socks", "objection": "Small.", "answer": "Holds.", "evidence_ids": ["a1"]}]}

    def problems(self, **changes):
        v = {**copy.deepcopy(self.GOOD), **changes}
        return review.check_verdict(v, self.FACTS, ["Socks"], self.ROWS)

    def test_good_verdict_passes(self):
        self.assertEqual(self.problems(), [])

    def test_bad_verdicts_are_rejected(self):
        r = self.GOOD["reviews"][0]
        for changes, text in (({"why": ["It fell 40 points.", "Also."]}, "typed digit"), ({"why": ["{socks.made_up}", "Also."]}, "unknown fact"),
                              ({"headline": "word " * 15}, "15 words; the limit is 14"), ({"why": ["One."]}, "2 to 3 bullets"),
                              ({"next_steps": ["Look."] * 4}, "2 to 3 bullets"),
                              ({"pick": "Hats"}, "pick must be"), ({"reviews": []}, "cover each"),
                              ({"reviews": [{**r, "evidence_ids": ["a9"]}]}, "not a usable answer"),
                              ({"reviews": [{**r, "evidence_ids": ["a2"]}]}, "is about Hats")):
            with self.subTest(text):
                self.assertIn(text, " ".join(self.problems(**changes)))


class Agent(unittest.TestCase):
    """Runs the real SDK tool loop against scripted responses, so no key or network is needed."""

    def test_reads_then_is_rejected_then_accepted(self):
        try:
            import anthropic
            import httpx2 as httpx
        except ImportError:
            self.skipTest("anthropic is not installed")
        bad = {**Verdict.GOOD, "why": ["It fell 40 points.", "Also."]}
        script = [("read_answers", {"topic": "Socks", "window": "current"}), ("submit_verdict", bad), ("submit_verdict", Verdict.GOOD)]
        sent = []

        def reply(request):
            sent.append(json.loads(request.content))
            name, args = script[len(sent) - 1]
            return httpx.Response(200, json={"id": "m", "type": "message", "role": "assistant", "model": "test", "stop_reason": "tool_use",
                                             "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1},
                                             "content": [{"type": "tool_use", "id": f"t{len(sent)}", "name": name, "input": args}]})
        client = anthropic.Anthropic(api_key="test", http_client=httpx.Client(transport=httpx.MockTransport(reply)))
        analysis = {"shortlist": [{"topic": "Socks", "signals": {"visibility": {"counts": True}}}],
                    "sensitivity": {}, "weights": CFG["weights"]}
        cfg = {"model": "test", "effort": "medium", "owned_brand": "Us", "priority": "Prefer what we can fix."}
        v = review.run_agent(cfg, analysis, Verdict.FACTS, lambda *a: "[]", Verdict.ROWS, client)
        self.assertEqual(v["why"], ["Because.", "Also."])
        self.assertIn("priority: Prefer what we can fix.", json.dumps(sent[0]["system"]))
        self.assertIn("typed digit", json.dumps(sent[2]["messages"][-1]))


class QuietWeek(unittest.TestCase):
    def test_brief_with_no_flagged_topic_can_be_written_and_verified(self):
        """Sixteen identical weeks, so nothing gets worse and the shortlist is empty."""
        days = [str(date(2026, 1, 1) + timedelta(days=i)) for i in range(112)]
        answer = {"prompt_id": "p1", "country": "US", "model_id": "e1", "status": "success",
                  "response_text": "Two options.\n1. Us is good.\n2. Them is fine.\nSources: https://us.example/socks",
                  "mentions": [{"brand": "Us", "position": 1, "sentiment": "positive"}, {"brand": "Them", "position": 2, "sentiment": "neutral"}],
                  "citations": [{"url": "https://us.example/socks"}]}
        files = {"prompts.json": [{"prompt_id": "p1", "topic": "Socks", "tags": []}],
                 "models.json": [{"model_id": "e1", "model": "A"}],
                 "brands.json": [{"brand": "Us", "domains": ["us.example"]}, {"brand": "Them", "domains": ["them.example"]}],
                 "collection_plan.json": [{"date": d, "model_id": "e1", "prompt_ids": ["p1"]} for d in days]}
        cfg = {**json.loads((brief.HERE / "config.json").read_text()), "owned_brand": "Us", "min_answers": 1, "skip_topics": [],
               "baseline": {"start": days[0], "end": days[55]}, "current_days": 28}
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()) as printed:
            tmp = Path(tmp)
            for name, content in {**files, "config.json": cfg}.items():
                (tmp / name).write_text(json.dumps(content))
            (tmp / "answers.jsonl").write_text("".join(
                json.dumps({**answer, "answer_id": f"a{i}", "observed_at": f"{d}T09:00:00-05:00"}) + "\n" for i, d in enumerate(days)))
            with mock.patch("sys.argv", ["brief.py", str(tmp), "--config", str(tmp / "config.json"), "--out", str(tmp / "out")]):
                brief.main()
            failed = verify.main(tmp, tmp / "out")
        self.assertIn("Pick: none", printed.getvalue())
        self.assertFalse(failed, printed.getvalue())


if __name__ == "__main__":
    unittest.main()
