#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["anthropic==2.25.0"]
# ///
"""Runs the grader with a stand-in for the model, so it costs nothing.

    grading/test.py
"""
import contextlib, json, os, sys, tempfile, types, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import grade as g

SANTANA = {"case_id": "mass-465-0270-01", "citation": "Commonwealth v. Santana, 465 Mass. 270, 283 (2013)", "parenthetical": "x"}
GONZALEZ = {"case_id": "mass-469-0410-01", "citation": "Commonwealth v. Gonzalez, 469 Mass. 410, 418 (2014)", "parenthetical": None}
ARGS = types.SimpleNamespace(model="m", effort="high")
FOUND = "it should not have been admitted. See Commonwealth v. Beneche"


class Client:
    """Answers each request with choose(prompt), which returns 1 or 2, or a stop reason."""
    def __init__(self, choose):
        self.choose, self.prompts, self.messages = choose, [], self

    def stream(self, messages, **_):
        self.prompts.append(prompt := messages[0]["content"])
        choice = self.choose(prompt)
        side = {"passage": FOUND, "assessment": ""}
        text = json.dumps({"citation_1": side, "citation_2": side, "reason": "", "better": choice})
        reply = types.SimpleNamespace(
            stop_reason="end_turn" if choice in (1, 2) else choice, model="m",
            content=[types.SimpleNamespace(type="text", text=text)], usage=types.SimpleNamespace(**dict.fromkeys(g.TOKENS, 1)))
        return contextlib.nullcontext(types.SimpleNamespace(get_final_message=lambda: reply))


def play(choose, a=SANTANA, b=GONZALEZ):
    client = Client(choose)
    return g.grade(client, ARGS, "CRITERION", "PROPOSITION", [{"answer": a}, {"answer": b}]), client.prompts


class Test(unittest.TestCase):
    def test_same_agent_preferred_in_both_orders(self):
        for name, side in ("Santana", "a"), ("Gonzalez", "b"):
            result, prompts = play(lambda p: 1 if name in p.split('<citation number="1"')[1].split("</citation>")[0] else 2)
            self.assertEqual((result["winner"], result["decided_by"]), (side, "both readings"))
            self.assertEqual([r["first"] for r in result["readings"]], ["a", "b"])
            self.assertEqual(len(prompts), 2)

    def test_position_preferred_is_a_tie(self):
        for position in 1, 2:
            result, _ = play(lambda p: position)
            self.assertEqual((result["winner"], result["decided_by"]), ("tie", "readings disagree"))

    def test_prompt_holds_both_cases_in_full_and_swaps(self):
        _, prompts = play(lambda p: 1)
        for p in prompts:
            for text in "CRITERION", "PROPOSITION", *(g.case_text(x["case_id"]).strip() for x in (SANTANA, GONZALEZ)):
                self.assertIn(text, p)
        starts = sorted(p.index('<case id="mass-465-0270-01">') == 0 for p in prompts)
        self.assertEqual(starts, [False, True])

    def test_same_case_is_a_tie_without_a_model_call(self):
        for b in {**SANTANA}, {**SANTANA, "citation": "Commonwealth v. Santana, 465 Mass. 270, 295 (2013)", "parenthetical": None}:
            result, prompts = play(lambda p: 1, b=b)
            self.assertEqual((result["winner"], result["decided_by"], prompts), ("tie", "same case", []))

    def test_no_model_call_needed(self):
        for a, b, winner in (SANTANA, None, "a"), (None, SANTANA, "b"), (None, None, "tie"):
            result, prompts = play(lambda p: 1, a, b)
            self.assertEqual((result["winner"], prompts), (winner, []))

    def test_no_verdict(self):
        with self.assertRaises(g.GradingError):
            play(lambda p: "refusal")
        with self.assertRaises(g.GradingError):
            play(lambda p: "schema_enforcement_failed")

    def test_chatgpt_model(self):
        """With a stand-in for Pi that checks what it is given."""
        with tempfile.TemporaryDirectory() as folder:
            pi = Path(folder) / "pi"
            side = {"passage": FOUND, "assessment": ""}
            message = {"role": "assistant", "stopReason": "stop", "model": "gpt-x",
                       "usage": {"input": 5, "output": 6, "cacheRead": 7, "cacheWrite": 8, "cost": {"total": .5}}, "content": [
                           {"type": "text", "text": json.dumps({"citation_1": side, "citation_2": side, "reason": "", "better": 1})}]}
            pi.write_text(f"""#!{sys.executable}
import json, os, sys
assert "OPENAI_API_KEY" not in os.environ and json.loads(os.environ["GRADE_SCHEMA"])
assert sys.argv[sys.argv.index("--model") + 1] == "gpt-x" and "PROPOSITION" in sys.stdin.read()
print(json.dumps({{"type": "message_end", "message": {message!r}}}))
""")
            pi.chmod(0o755)
            args = types.SimpleNamespace(model="chatgpt/gpt-x", effort="high")
            pair = [{"answer": SANTANA}, {"answer": GONZALEZ}]
            with mock.patch.object(g, "PI", pi), mock.patch.dict(os.environ, OPENAI_API_KEY="x"):
                result = g.grade(None, args, "CRITERION", "PROPOSITION", pair)
                self.assertEqual((result["decided_by"], result["readings"][0]["cost_usd"]), ("readings disagree", 0))
                self.assertEqual(result["readings"][0]["usage"]["cache_read_input_tokens"], 7)
                message.update(stopReason="error", errorMessage="usage limit")
                pi.write_text(f"#!{sys.executable}\nprint({json.dumps(json.dumps({'type': 'message_end', 'message': message}))})\n")
                with self.assertRaisesRegex(g.GradingError, "usage limit"):
                    g.grade(None, args, "CRITERION", "PROPOSITION", pair)

    def test_cost(self):
        self.assertAlmostEqual(g.cost("claude-haiku-5-5", dict(zip(g.TOKENS, (1e5, 0, 0, 1e4)))), .015)
        self.assertAlmostEqual(g.cost("claude-haiku-5-5", dict(zip(g.TOKENS, (1e5, 0, 1, 1e4)))), .07500005)
        self.assertIsNone(g.cost("another-model", dict.fromkeys(g.TOKENS, 1)))

    def test_quotations(self):
        text = g.case_text("mass-465-0270-01")
        result, _ = play(lambda p: 1)
        self.assertTrue(result["readings"][0]["a"]["passage_found"])
        self.assertFalse(result["readings"][0]["b"]["passage_found"])
        self.assertTrue(g.quoted('See Commonwealth v. DePace, 433 Mass. 379, 384 (2001) . . . "it should not have been admitted."', text))
        self.assertFalse(g.quoted("it should have been admitted", text))

    def test_propositions_name_real_cases(self):
        for line in (g.HERE / "propositions.jsonl").read_text().splitlines():
            p = json.loads(line)
            for case in [p["source_case"], p.get("cited_in"), *p.get("other_cases", [])]:
                self.assertTrue(case is None or (g.HERE.parent / f"corpus/mass/text/{case}.txt").exists(), case)

    def test_marginal_propositions_name_real_cases(self):
        for line in (g.HERE / "propositions-marginal.jsonl").read_text().splitlines():
            p = json.loads(line)
            self.assertTrue(p.get("decided_elsewhere")
                            or (g.HERE.parent / f"corpus/mass/text/{p['left_open_in']}.txt").exists(), p["id"])


if __name__ == "__main__":
    unittest.main()
