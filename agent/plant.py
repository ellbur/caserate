"""Put a case another agent found into this agent's search results, with the snippet that other agent saw.

Used by run.py --plant and by planted.py. The case goes to a random place among the results of the first search
that finds anything. If that search lists the case anyway, it stays where it is and only its snippet changes.
"""
import argparse, json, random, re, sys, threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "corpus"))
import cases

RESULT = re.compile(r"^\d+\. .*\[([a-z][a-z-]*-\d+-\d{4}-\d\d)\]\n((?:   .*(?:\n|\Z))+)", re.M)
PASSAGE = re.compile(r"^   p\. ([^:(]+?)(?: \(([^)]*)\))?: ", re.M)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def parse(command, args):
    """The options of a search as the search command itself reads them, or None if it would not run a search."""
    p = Parser(add_help=False)
    p.add_argument("query")
    p.add_argument("-n", "--limit", type=int, default=10)
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--passages", type=int, default=3)
    if command == "keyword-search":
        p.add_argument("--context", type=int, default=25)
    p.add_argument("--json", action="store_true")
    p.add_argument("-h", "--help", action="store_true")
    try:
        a = p.parse_args(args)
    except ValueError:
        return None
    return None if a.help or min(a.limit, a.offset, a.passages, getattr(a, "context", 0)) < 0 else a


def render(command, total, results):
    """Results as text, exactly as the search commands print them."""
    span = f"{results[0]['rank']}-{results[-1]['rank']}" if results else ""
    if command == "keyword-search":
        out = [f"{total} matching case{'' if total == 1 else 's'}" + (f", showing {span}" if results else "")]
    else:
        out = [f"Closest of {total} cases, showing {span}" if results else "No more cases"]
    for r in results:
        out.append(f"\n{r['rank']}. {r['name']}, {r['citation']} ({r['date'][:4]})  [{r['id']}]")
        for p in r["passages"]:
            section = "" if p["section"] == "majority" else f" ({p['section'].removeprefix('majority, ')})"
            out.append(f"   p. {p['page']}{section}: " + p["text"].replace("\n", "\n      "))
    if results and (left := total - results[-1]["rank"]) > 0:
        out.append(f"\n{f'{left} more. ' if command == 'keyword-search' else ''}"
                   f"For the next page, add: --offset {results[-1]['rank']}")
    return "\n".join(out) + "\n"


class Plant:
    """Answers one agent's searches. `execute(command, args)` runs the real one and returns (code, stdout, stderr)."""

    def __init__(self, spec, execute, log):
        self.spec, self.execute, self.log = spec, execute, log
        self.random, self.lock, self.count = random.Random(spec["seed"]), threading.Lock(), 0
        self.case = cases.load(spec["case_id"])[0]
        self.placed = None  # where the agent first met the case
        self.query = None  # the search it was planted in, which must list it again if it is repeated

    def snippet(self, command, a):
        out = []
        for p in self.spec["passages"] if a.passages else []:
            p = {"page": p["page"], "section": p["section"], "text": p["text"]}
            if command == "keyword-search":
                p["text"] = p["text"].replace("\n", " ")  # its excerpts never run over a paragraph
            else:
                p["last_page"] = (re.findall(r"\[\*(\w+)\]", p["text"]) or [p["page"]])[-1]
            out.append(p)
        return out

    def place(self, how, rank, shown):
        self.placed = {"how": how, "search": self.count, "rank": rank, "of": shown}
        self.log.write_text(json.dumps(self.placed) + "\n")

    def search(self, command, args, opened):
        """`opened` says whether the agent has read the case, after which its own snippets are left alone."""
        a = parse(command, args)
        if not a:
            return self.execute(command, args)
        with self.lock:
            self.count += 1
            again = self.query and self.query[:2] == (command, a.query)
            rank = self.query[2] if again else None
            offset = a.offset - 1 if again and rank <= a.offset else a.offset
            context = ["--context", str(a.context)] if command == "keyword-search" else []
            code, out, err = self.execute(command, ["--json", "-n", str(a.limit), "--offset", str(offset),
                                                    "--passages", str(a.passages), *context, "--", a.query])
            if code:
                return code, out, err
            found = json.loads(out)
            total, results = found["total"], found["results"]
            if not total:
                return self.execute(command, args)
            here = next((r for r in results if r["id"] == self.case["id"]), None)
            if here and not again:
                if not opened:
                    here["passages"] = self.snippet(command, a)
                    for p in here["passages"] if command == "embeddings-search" else []:
                        p["score"] = here["score"]
                    if not self.placed:
                        self.place("already listed", here["rank"], len(results))
            elif not self.placed and results and a.limit > 1 and "name:" not in a.query:
                shown = min(a.limit, len(results) + 1)
                rank = a.offset + self.random.randint(1, shown)
                self.query, again = (command, a.query, rank), True
                self.place("planted", rank, shown)
            if again:
                results = [r for r in results if r is not here]
                if a.offset < rank <= a.offset + a.limit:
                    at = min(rank - a.offset - 1, len(results))
                    near = results[at - 1 if at else 0]["score"] if results else 0
                    passages = self.snippet(command, a)
                    for p in passages if command == "embeddings-search" else []:
                        p["score"] = near
                    results.insert(at, {"rank": 0, **{k: self.case[k] for k in ("id", "name", "citation", "date")},
                                        "score": near, "passages": passages})
                    del results[a.limit:]
                for i, r in enumerate(results, a.offset + 1):
                    r["rank"] = i
                total += command == "keyword-search"
            if a.json:
                return 0, json.dumps({"total": total, "results": results}, ensure_ascii=False, indent=1) + "\n", err
            return 0, render(command, total, results), err


def turns(run):
    """What the agent saw, in order: (its shell command, the output) for each one."""
    asked = {}
    for line in (run / "session.jsonl").read_text(encoding="utf-8").rstrip("\n").split("\n"):
        message = json.loads(line).get("message", {})
        for block in message.get("content", []) if isinstance(message.get("content"), list) else []:
            if block["type"] == "toolCall":
                asked[block["id"]] = block["arguments"].get("command", "")
        if message.get("role") == "toolResult":
            yield asked.get(message["toolCallId"], ""), "".join(b.get("text", "") for b in message["content"])


def shown(output, case_id):
    """Each time an output lists the case with a snippet: its passages."""
    for found, block in RESULT.findall(output):
        if found == case_id:
            starts = list(PASSAGE.finditer(block))
            ends = [m.start() for m in starts[1:]] + [len(block)]
            if starts:
                yield [{"page": m[1], "section": m[2] or "majority",
                        "text": block[m.end():end].rstrip("\n").replace("\n      ", "\n")} for m, end in zip(starts, ends)]
    # A search with --json, on its own or among others
    for m in re.finditer(r'^\{\n "total"', output, re.M):
        try:
            results = json.JSONDecoder().raw_decode(output, m.start())[0]["results"]
        except ValueError:
            continue
        yield from (r["passages"] for r in results if r["id"] == case_id and r["passages"])


def snippet_seen(run, case_id):
    """The snippet from the last search that showed the case before the agent opened it, or None if none did.

    An agent that never opened it: the last search. One that opened it first, from another opinion: the first search after.
    """
    before, after, opened = None, None, False
    for command, output in turns(run):
        for passages in shown(output, case_id):
            if opened:
                after = after or passages
            else:
                before = passages
        opened = opened or bool(re.search(rf"get-case\b.*{case_id}", command, re.S))
    return before or after


def listed(run):
    """IDs of the cases this agent's searches returned."""
    found = set()
    for line in (run / "commands.jsonl").read_text(encoding="utf-8").rstrip("\n").split("\n"):
        entry = json.loads(line)
        if entry["command"].endswith("-search"):
            found.update(entry["cases"])
    for _, output in turns(run):  # logs from before 26 December 2026 left out every Appeals Court case
        found.update(re.findall(r"^\d+\. .*\[(\S+)\]$", output, re.M))
    return found


def overlap(snippet, seen, words=5):
    """How much of a snippet is among passages already seen, by runs of five words."""
    def runs(passages):
        split = [re.findall(r"\w+", re.sub(r"\[\*\w+\]", " ", p["text"].lower())) for p in passages]
        return {tuple(w[i:i + words]) for w in split for i in range(max(1, len(w) - words + 1))}
    wanted = runs(snippet)
    return len(wanted & runs(seen)) / len(wanted)
