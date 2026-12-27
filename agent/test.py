#!/usr/bin/env python3
"""Runs the real runner and Pi against a stand-in for the Anthropic API, so it costs nothing.

    python3 agent/test.py
"""
import json, subprocess, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import plant

HERE = Path(__file__).resolve().parent
KEY = "sk-test-stand-in-key"
SUBMIT = "submit-answer mass-462-0096-01 'Commonwealth v. Dotson, 462 Mass. 96, 99-100 (2012)'"


SNIPPET = {"case_id": "mass-app-ct-60-0416-01", "seed": "a", "passages": [
    {"page": "417", "section": "majority", "text": "THE BORROWED\nSNIPPET"},
    {"page": "419", "section": "footnote 4", "text": "SECOND [*420] PART"}]}


def play(turns, limit=100_000, extra=()):
    """Run an agent whose turns are given as (shell commands or None, context tokens), and return what happened."""
    requests = []

    class Api(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            requests.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
            commands, used = turns[min(len(requests), len(turns)) - 1]
            commands = [commands] if isinstance(commands, str) else commands or []
            usage = {"input_tokens": used, "output_tokens": 0, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
            events = [{"type": "message_start", "message": {
                "id": f"msg_{len(requests)}", "type": "message", "role": "assistant", "model": "claude-haiku-5-5",
                "content": [], "stop_reason": None, "stop_sequence": None, "usage": usage}}]
            blocks = [({"type": "tool_use", "id": f"toolu_{len(requests)}_{i}", "name": "bash", "input": {}},
                       {"type": "input_json_delta", "partial_json": json.dumps({"command": c})})
                      for i, c in enumerate(commands)] or [({"type": "text", "text": ""}, {"type": "text_delta", "text": "Done."})]
            for i, (block, delta) in enumerate(blocks):
                events += [{"type": "content_block_start", "index": i, "content_block": block},
                           {"type": "content_block_delta", "index": i, "delta": delta},
                           {"type": "content_block_stop", "index": i}]
            events += [{"type": "message_delta", "delta": {"stop_reason": "tool_use" if commands else "end_turn",
                                                           "stop_sequence": None}, "usage": usage},
                       {"type": "message_stop"}]
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            for e in events:
                self.wfile.write(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n".encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Api)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "grading.md").write_text("GRADING PROMPT with {limit} braces")
        p = subprocess.run([sys.executable, HERE / "run.py", "--strategy", "keyword", "--grading-prompt", d / "grading.md",
                            "--context-limit", str(limit), "--timeout", "2", "--out", d / "out",
                            "--base-url", f"http://127.0.0.1:{server.server_port}", *extra, "THE PROPOSITION"],
                           env={"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(Path.home()), "ANTHROPIC_API_KEY": KEY},
                           capture_output=True, text=True)
        server.shutdown()
        server.server_close()
        if not (d / "out/result.json").exists():
            raise AssertionError(p.stdout + p.stderr)
        lines = lambda f: [json.loads(line) for line in f.read_text().splitlines()] if f.exists() else []
        entries = lines(d / "out/session.jsonl")
        for f in d.rglob("*"):
            if f.is_file() and KEY in f.read_text(errors="replace"):
                raise AssertionError(f"The API key was written to {f.name}")
        return {"result": json.loads((d / "out/result.json").read_text()), "requests": requests, "code": p.returncode,
                "stderr": (d / "out/stderr.txt").read_text(),
                "outputs": [text(e["message"]) for e in entries if e["type"] == "message" and e["message"]["role"] == "toolResult"],
                "notices": [text(e) for e in entries if e["type"] == "custom_message"],
                "log": lines(d / "out/commands.jsonl"),
                "snippet": plant.snippet_seen(d / "out", SNIPPET["case_id"])}


def text(message):
    c = message["content"]
    return c if isinstance(c, str) else "".join(b.get("text", "") for b in c)


class Test(unittest.TestCase):
    def test_answer(self):
        r = play([("keyword-search 'name:dotson' -n 1", 3000), ("get-case mass-462-0096-01 > a.txt; wc -l < a.txt", 4000),
                  (SUBMIT + " --parenthetical \"it's so\"", 5000), (None, 6000)])
        self.assertEqual(r["result"]["answer"]["case_id"], "mass-462-0096-01", r)
        self.assertEqual(r["result"]["answer"]["parenthetical"], "it's so")
        self.assertEqual((r["result"]["ended"], r["code"], r["result"]["turns"]), ("finished", 0, 4))
        self.assertEqual(r["result"]["cases_opened"], ["mass-462-0096-01"])
        self.assertEqual([c["command"] for c in r["log"]], ["keyword-search", "get-case", "submit-answer"])
        self.assertIn("mass-462-0096-01", r["log"][0]["cases"])
        self.assertGreater(int(r["outputs"][1]), 10)
        first = json.dumps(r["requests"][0])
        for part in ("THE PROPOSITION", "GRADING PROMPT with {limit} braces", "100,000 tokens", "NEAR(a b, 10)"):
            self.assertIn(part, first)
        self.assertEqual([t["name"] for t in r["requests"][0]["tools"]], ["bash", "__pi_deferred_placeholder__"])
        self.assertEqual(r["requests"][0]["model"], "claude-haiku-5-5")

    def test_sandbox(self):
        home = Path.home()
        r = play([(f"ls {home} {HERE}; echo listed", 3000), ("env; cat /proc/*/environ | tr '\\0' '\\n'", 3100),
                  ("python3 -c \"import socket; socket.create_connection(('1.1.1.1', 443), 5)\"", 3200),
                  ("embeddings-search x; python3 - <<'X'\nimport json,os,socket\ns=socket.socket(socket.AF_UNIX);"
                   "s.connect(os.environ['CASERATE_SOCKET']);s.sendall(json.dumps({'command':'embeddings-search','args':['x']}).encode()+b'\\n');"
                   "print(s.recv(999))\nX", 3300),
                  ("keyword-search x --ind /etc/passwd; keyword-search x --index=/etc/passwd", 3400),
                  ("ls /tmp/caserate-*/; touch $(echo /tmp/caserate-*/bin)/x", 3500),
                  (SUBMIT, 3600), (None, 3700)])
        out = r["outputs"]
        self.assertEqual(out[0].count("No such file"), 2, out[0])
        self.assertNotIn(KEY, out[1])
        self.assertNotIn("ANTHROPIC", out[1])
        self.assertIn("unreachable", out[2])
        self.assertIn("command not found", out[3])
        self.assertIn("not available", out[3])
        self.assertEqual(out[4].count("--index is not available"), 2, out[4])
        self.assertNotIn("pi\n", out[5])
        self.assertIn("Read-only", out[5])

    def test_reports_context(self):
        r = play([("true", 5000), ("true", 12000), ("true", 19000), (SUBMIT, 35000), ("true", 50000), (None, 51000)])
        self.assertEqual(len(r["notices"]), 3, r["notices"])
        self.assertIn("88,000 left", r["notices"][0])
        self.assertIn("not submitted", r["notices"][0])
        self.assertIn("can still replace", r["notices"][2])
        # The agent sees the notice in its next request.
        self.assertIn("88,000 left", json.dumps(r["requests"][2]))
        self.assertNotIn("88,000 left", json.dumps(r["requests"][1]))

    def test_limit(self):
        r = play([("true", 19000), ("keyword-search law -n 5", 20000), (SUBMIT, 20500), ("true", 20600)], limit=20000)
        self.assertIn("only command", r["notices"][0])
        self.assertIn("used up", r["outputs"][1])
        self.assertEqual(r["result"]["ended"], "context_limit")
        self.assertEqual(r["result"]["answer"]["case_id"], "mass-462-0096-01")
        self.assertEqual(len(r["requests"]), 3)
        self.assertEqual([c["command"] for c in r["log"]], ["submit-answer"])

    def test_limit_without_answer(self):
        r = play([("true", 19000)], limit=20000)
        self.assertEqual((r["result"]["answer"], r["result"]["ended"], r["code"]), (None, "context_limit", 1))
        self.assertEqual(len(r["requests"]), 4)

    def test_big_output_is_cut_to_fit(self):
        # Several commands in one turn cannot run past the limit together.
        r = play([(["head -c 40000 /dev/zero | tr '\\0' x"] * 4, 5000), (SUBMIT, 19000)], limit=20000)
        self.assertIn("does not fit", r["outputs"][-2])
        self.assertLess(sum(map(len, r["outputs"][:4])) / 3, 16000)

    def test_long_output_is_whole(self):
        r = play([("seq 1 20000; echo oops >&2; exit 3", 3000), ("head -c 200000 /dev/zero | tr '\\0' x", 3100), (SUBMIT, 3200), (None, 3300)])
        self.assertTrue(r["outputs"][0].startswith("1\n2\n3\n"), r["outputs"][0][:80])
        self.assertIn("\n20000\noops\n\nCommand exited with code 3", r["outputs"][0])
        self.assertNotIn("Showing lines", r["outputs"][0])
        self.assertIn("over 150 KB", r["outputs"][1][-60:])

    def test_reminder(self):
        r = play([(None, 3000), (SUBMIT, 3100), (None, 3200)])
        self.assertIn("have not submitted", r["notices"][0])
        self.assertTrue(r["result"]["answer"])
        self.assertEqual(len(play([(None, 3000)])["requests"]), 3)

    def test_case_cap(self):
        r = play([("for i in mass-462-0096-01 mass-462-0096-01 mass-462-0001-01; do get-case $i | wc -l; done", 3000),
                  (SUBMIT, 3100), (None, 3200)], extra=["--max-cases", "1"])
        self.assertEqual(r["result"]["cases_opened"], ["mass-462-0096-01"])
        self.assertIn("most allowed", r["outputs"][0])

    def test_plant(self):
        case = plant.cases.load(SNIPPET["case_id"])[0]
        with tempfile.NamedTemporaryFile("w", suffix=".json") as f:
            f.write(json.dumps(SNIPPET))
            f.flush()
            q = "keyword-search 'NEAR(flight \"reasonable suspicion\", 25)'"
            by_name = f"keyword-search 'name:\"{case['name'].split(' v. ')[-1]}\"' -n 50 --passages 1"
            r = play([("keyword-search zzzzqqq", 3000), (q + " -n 5", 3100), (q + " -n 5 --offset 5", 3200), (q + " -n 10", 3300),
                      (by_name, 3400), (f"get-case {case['id']} | head -1", 3500), (by_name, 3600), (SUBMIT, 3700), (None, 3800)],
                     extra=["--plant", f.name])
            plain = play([(q + " -n 10", 3000), (SUBMIT, 3100), (None, 3200)])["outputs"][0]
        out, placed = r["outputs"], r["result"]["plant"]["placed"]
        self.assertIn("0 matching", out[0])
        self.assertEqual((placed["how"], placed["search"], placed["of"]), ("planted", 2, 5))
        self.assertIn(f"\n{placed['rank']}. {case['name']}, {case['citation']} ({case['date'][:4]})  [{case['id']}]\n"
                      "   p. 417: THE BORROWED\n      SNIPPET\n   p. 419 (footnote 4): SECOND [*420] PART\n", out[1])
        ids = lambda text: plant.re.findall(r"^\d+\. .*\[(\S+)\]$", text, plant.re.M)
        self.assertEqual(ids(out[1]) + ids(out[2]), ids(out[3]))  # paging agrees with one longer page
        self.assertEqual([i for i in ids(out[3]) if i != case["id"]], ids(plain)[:9])
        self.assertIn("BORROWED", out[4])  # listed anyway: only the snippet changes
        self.assertNotIn("BORROWED", out[6])  # it has read the case by now
        self.assertEqual(r["snippet"][0]["text"], "THE BORROWED\nSNIPPET")
        self.assertIn(case["id"], r["log"][1]["cases"])

    def test_rendering_is_the_same(self):
        """A search the plant does not touch looks exactly as the command prints it."""
        for command, args in (("keyword-search", ["negligen* AND ice", "-n", "4"]), ("keyword-search", ["name:dotson"]),
                              ("keyword-search", ["Ferrara", "--passages", "0"]), ("keyword-search", ["zzzzq"]),
                              ("keyword-search", ["a AND", "-n", "4"]), ("keyword-search", ["--help"]), ("keyword-search", ["a", "b"]),
                              ("embeddings-search", ["slip on ice", "-n", "6"]), ("embeddings-search", ["slip on ice", "--json", "-n", "2"])):
            with self.subTest(args=args), tempfile.TemporaryDirectory() as d:
                run = lambda c, a: (lambda p: (p.returncode, p.stdout, p.stderr))(
                    subprocess.run([HERE.parent / "tools" / c, *a], capture_output=True, text=True))
                planted = plant.Plant(SNIPPET, run, Path(d) / "x")
                planted.placed = {"how": "planted"}
                # The embedding service's answers vary in the last digits, which can add or drop a passage.
                for _ in range(8 if command == "embeddings-search" else 1):
                    if (mine := planted.search(command, args, True)) == (real := run(command, args)):
                        break
                self.assertEqual(mine, real)

    def test_plant_already_listed(self):
        with tempfile.TemporaryDirectory() as d:
            result = lambda i, cid: {"rank": i, "id": cid, "name": "N", "citation": "C", "date": "2000", "score": 1, "passages": []}
            run = lambda c, a: (0, json.dumps({"total": 9, "results": [result(1, "x"), result(2, SNIPPET["case_id"])]}), "")
            planted = plant.Plant(SNIPPET, run, Path(d) / "x")
            _, out, _ = planted.search("embeddings-search", ["q", "-n", "2"], False)
            self.assertIn("\n2. N, C (2000)  [mass-app-ct-60-0416-01]\n   p. 417: THE BORROWED\n      SNIPPET\n", out)
            self.assertEqual(planted.placed, {"how": "already listed", "search": 1, "rank": 2, "of": 2})
            self.assertEqual(next(plant.shown(out, SNIPPET["case_id"]))[0]["text"], "THE BORROWED\nSNIPPET")


if __name__ == "__main__":
    unittest.main()
