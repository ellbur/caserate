#!/usr/bin/env python3
"""Have one agent, with one strategy's commands, find a citation for a proposition.

    python3 agent/run.py --strategy keyword 'A jury may ...'
"""
import argparse, json, os, re, shutil, signal, socketserver, subprocess, sys, tempfile, threading, time
from datetime import datetime
from pathlib import Path

from plant import Plant

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
TOOLS = REPO / "tools"
STRATEGIES = json.loads((HERE / "strategies.json").read_text())
CRITERION = REPO / "grading/criteria/following-citation.md"  # the grader's default too
KEYS = {"anthropic": ("ANTHROPIC_API_KEY", Path.home() / ".keys/anthropic.txt"),
        "hf": ("HF_TOKEN", Path.home() / ".keys/huggingface.txt")}
PI = HERE / "node_modules/.bin/pi"
SYSTEM = "You are a legal researcher. You work by running shell commands with the bash tool."
COMMAND_TIMEOUT = 120


class Broker(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    """Runs the commands for the agent, whose sandbox has no access to the corpus, the indices or any key."""
    daemon_threads = True

    def __init__(self, path, commands, max_cases, answer, log, plant=None):
        self.commands, self.max_cases, self.log = commands, max_cases, log
        self.env = {"PATH": "/usr/bin:/bin", "HOME": os.environ["HOME"], "LANG": "C.UTF-8", "COLUMNS": "100",
                    "CASERATE_ANSWER": str(answer)}
        self.opened, self.lock, self.start = set(), threading.Lock(), time.time()
        self.plant = Plant(plant, self.execute, log.with_name("plant.json")) if plant else None
        super().__init__(str(path), Handler)

    def execute(self, command, args):
        try:
            p = subprocess.run([TOOLS / command, *args], env=self.env, cwd="/", stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=COMMAND_TIMEOUT)
        except subprocess.TimeoutExpired:
            return 124, "", f"{command}: timed out\n"
        except (OSError, ValueError) as e:
            return 1, "", f"{command}: {e}\n"
        return p.returncode, p.stdout, p.stderr

    def run(self, command, args):
        if command not in self.commands:
            return 127, "", f"{command}: not available\n"
        # --index would let the agent open other files. argparse also accepts shortened forms of it.
        if any(re.match(r"--i(n(d(ex?)?)?)?(=|$)", a) for a in args):
            return 2, "", f"{command}: --index is not available\n"
        case = next((a for a in args if not a.startswith("-")), None) if command == "get-case" else None
        with self.lock:
            if case and case not in self.opened and len(self.opened) >= self.max_cases:
                return 1, "", f"You have already opened {self.max_cases} different cases, which is the most allowed.\n"
        if self.plant and command.endswith("-search"):
            return self.plant.search(command, args, self.plant.case["id"] in self.opened)
        code, out, err = self.execute(command, args)
        if case and code == 0:
            with self.lock:
                self.opened.add(case)
        return code, out, err


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        if not (line := self.rfile.readline()):
            return
        request, began, broker = json.loads(line), time.time(), self.server
        code, out, err = broker.run(request["command"], request["args"])
        with broker.lock, open(broker.log, "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": round(began - broker.start, 1), "seconds": round(time.time() - began, 2),
                                **request, "code": code, "chars": len(out), "stderr": err[:500],
                                "cases": list(dict.fromkeys(re.findall(r"\b[a-z][a-z-]*-\d+-\d{4}-\d\d\b", out)))},
                               ensure_ascii=False) + "\n")
        self.wfile.write(json.dumps({"code": code, "stdout": out, "stderr": err}).encode() + b"\n")


def sandbox(box):
    """A shell that sees the system's programs and its own folder: no home, no repo, no network."""
    args = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--ro-bind", "/usr", "/usr", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]
    for link in ("bin", "sbin", "lib", "lib64"):
        if (path := Path("/") / link).is_symlink():
            args += ["--symlink", os.readlink(path), str(path)]
        elif path.exists():
            args += ["--ro-bind", str(path), str(path)]
    if Path("/etc/ld.so.cache").exists():
        args += ["--ro-bind", "/etc/ld.so.cache", "/etc/ld.so.cache"]
    # Pi saves long output to files in tmp and tells the agent the path, so keep the same paths inside.
    args += ["--ro-bind", f"{box}/bin", f"{box}/bin", "--ro-bind", f"{box}/run", f"{box}/run",
             "--bind", f"{box}/work", f"{box}/work", "--ro-bind", f"{box}/tmp", f"{box}/tmp", "--chdir", f"{box}/work"]
    for key, value in {"PATH": f"{box}/bin:/usr/bin", "HOME": f"{box}/work", "LANG": "C.UTF-8",
                       "PYTHONDONTWRITEBYTECODE": "1", "CASERATE_SOCKET": f"{box}/run/socket"}.items():
        args += ["--setenv", key, value]
    return args


def build_prompt(proposition, grading_prompt, commands, broker, limit, max_cases):
    help_texts = []
    for c in commands:
        code, out, err = broker.run(c, ["--help"])
        if code:
            sys.exit(f"{c} --help failed: {err}")
        help_texts.append(f"<command name=\"{c}\">\n{out.strip()}\n</command>\n")
    values = {"proposition": proposition.strip(), "grading_prompt": grading_prompt.strip(),
              "commands": "\n".join(help_texts), "limit": f"{limit:,}", "max_cases": str(max_cases)}
    # One pass, so braces inside a value are left alone.
    return re.sub(r"\{(\w+)\}", lambda m: values[m[1]], (HERE / "prompt.md").read_text(encoding="utf-8"))


def run(args, out):
    commands = STRATEGIES[args.strategy] + ["get-case", "submit-answer"]
    for c in commands:
        if not (TOOLS / c).exists():
            sys.exit(f"The {args.strategy} strategy needs tools/{c}, which does not exist.")
    if not PI.exists():
        sys.exit("Pi is not installed. Run: npm ci --ignore-scripts --prefix agent")
    out.mkdir(parents=True)
    box = Path(tempfile.mkdtemp(prefix="caserate-"))
    for d in ("bin", "run", "work", "tmp", "pi"):
        (box / d).mkdir()
    for c in commands:
        shutil.copy(HERE / "client.py", box / "bin" / c)
        (box / "bin" / c).chmod(0o755)
    (box / "pi/settings.json").write_text(json.dumps({"compaction": {"enabled": False}, "cacheWarming": "off"}))
    answer, status = out / "answer.json", out / "status.json"
    broker = Broker(box / "run/socket", commands, args.max_cases, answer, out / "commands.jsonl",
                    json.loads(args.plant.read_text(encoding="utf-8")) if args.plant else None)
    threading.Thread(target=broker.serve_forever, daemon=True).start()
    try:
        grading_prompt = args.grading_prompt.read_text(encoding="utf-8")
        prompt = build_prompt(args.proposition, grading_prompt, commands, broker, args.context_limit, args.max_cases)
        (out / "prompt.md").write_text(prompt, encoding="utf-8")
        if args.dry_run:
            print(prompt)
            return None
        env = {"PATH": os.environ["PATH"], "HOME": str(box / "pi"), "TMPDIR": f"{box}/tmp", "LANG": "C.UTF-8",
               "PI_CODING_AGENT_DIR": str(box / "pi"), "PI_OFFLINE": "1",
               "CASERATE_RUN": json.dumps({"limit": args.context_limit, "sandbox": sandbox(box),
                                           "answer": str(answer), "status": str(status)})}
        provider = "hf" if args.model.startswith("hf/") else "anthropic"
        variable, key_file = KEYS[provider]
        env[variable] = os.environ.get(variable) or (args.key_file or key_file).read_text().strip()
        models = json.loads((HERE / "models.json").read_text())
        if args.base_url:
            models["providers"].setdefault(provider, {})["baseUrl"] = args.base_url
        (box / "pi/models.json").write_text(json.dumps(models))
        model = args.model if provider == "hf" else f"anthropic/{args.model}"
        cmd = [PI, "--mode", "json", "--session-dir", box / "sessions", "--model", model, "--thinking", args.thinking,
               "--no-extensions", "--no-skills", "--no-prompt-templates", "--no-context-files", "--no-mcp",
               "--extension", HERE / "extension.ts", "--tools", "bash", "--system-prompt", SYSTEM]
        began, late = time.time(), threading.Event()
        with open(out / "stderr.txt", "w") as err:
            p = subprocess.Popen([*map(str, cmd)], cwd=box / "work", env=env, stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=err, start_new_session=True)

            def stop():
                late.set()
                os.killpg(p.pid, signal.SIGKILL)
            timer = threading.Timer(args.timeout * 60, stop)
            timer.start()
            cost, turns, error = 0, 0, None
            tokens = dict.fromkeys(("input", "cacheRead", "cacheWrite", "output"), 0)
            try:
                p.stdin.write(prompt.encode())
                p.stdin.close()
                for line in p.stdout:
                    event = json.loads(line)
                    if event["type"] != "message_end":
                        continue
                    message = event["message"]
                    if message["role"] == "assistant":
                        turns += 1
                        cost += message["usage"]["cost"]["total"]
                        for k in tokens:
                            tokens[k] += message["usage"][k]
                        error = message.get("errorMessage") if message["stopReason"] == "error" else None
                p.wait()
            finally:
                timer.cancel()
                if p.poll() is None:
                    os.killpg(p.pid, signal.SIGKILL)
        for f in (box / "sessions").rglob("*.jsonl"):
            shutil.copy(f, out / "session.jsonl")
        state = json.loads(status.read_text()) if status.exists() else {}
        ended = "timeout" if late.is_set() else "error" if error or not state else state["ended"]
        result = {
            "strategy": args.strategy, "proposition": args.proposition, "grading_prompt": grading_prompt,
            "model": args.model, "thinking": args.thinking, "context_limit": args.context_limit,
            "max_cases": args.max_cases, "answer": json.loads(answer.read_text()) if answer.exists() else None,
            "ended": ended, "error": error, "context_used": state.get("context_used"), "turns": turns,
            "plant": args.plant and {**broker.plant.spec, "placed": broker.plant.placed},
            "cases_opened": sorted(broker.opened), "tokens": tokens, "cost_usd": round(cost, 5),
            "seconds": round(time.time() - began, 1)}
        (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        status.unlink(missing_ok=True)
        shutil.copytree(box / "work", out / "work", symlinks=True)
        return result
    finally:
        broker.shutdown()
        broker.server_close()
        shutil.rmtree(box, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(description="Have one agent find a citation for a proposition.")
    ap.add_argument("proposition")
    ap.add_argument("--strategy", required=True, choices=STRATEGIES)
    ap.add_argument("--grading-prompt", type=Path, default=CRITERION, metavar="FILE",
                    help="criterion shown to the agent word for word (default grading/criteria/following-citation.md)")
    ap.add_argument("--context-limit", type=int, default=100_000, metavar="TOKENS", help="default 100000")
    ap.add_argument("--max-cases", type=int, default=50, help="different cases get-case will open (default 50)")
    ap.add_argument("--model", default="claude-haiku-5-5", 
                    help="a Claude model, or hf/ and an ID from agent/models.json (default claude-haiku-5-5)")
    ap.add_argument("--thinking", default="medium", help="low, medium (default), high, xhigh or max")
    ap.add_argument("--timeout", type=float, default=30, metavar="MINUTES", help="stop a run that hangs (default 30)")
    ap.add_argument("--out", type=Path, help="folder to create for the results (default runs/<time>-<strategy>)")
    ap.add_argument("--key-file", type=Path,
                    help="API key, unless ANTHROPIC_API_KEY or HF_TOKEN is set (default ~/.keys/anthropic.txt or huggingface.txt)")
    ap.add_argument("--plant", type=Path, metavar="FILE",
                    help="put a case in the search results; written by planted.py (see agent/plant.py)")
    ap.add_argument("--dry-run", action="store_true", help="print the agent's prompt and stop")
    ap.add_argument("--base-url", help=argparse.SUPPRESS)  # for the tests' stand-in API
    args = ap.parse_args()
    if args.context_limit < 10_000:
        ap.error("--context-limit must be at least 10000")
    out = args.out or REPO / "runs" / f"{datetime.now():%Y%m%d-%H%M%S}-{args.strategy}"
    if out.exists():
        sys.exit(f"{out} already exists.")
    if args.dry_run:
        with tempfile.TemporaryDirectory() as d:
            run(args, Path(d) / "run")
        return
    result = run(args, out.resolve())
    print(json.dumps({k: result[k] for k in ("answer", "ended", "error", "context_used", "turns", "cost_usd", "seconds")},
                     ensure_ascii=False, indent=1))
    print(f"Details: {out}")
    sys.exit(0 if result["answer"] else 1)


if __name__ == "__main__":
    main()
