#!/usr/bin/env python3
"""Sort finished agent runs by how they searched, and count what they did.

    python3 agent/survey.py runs/ten [MORE FOLDERS ...] [--json]

Finds every run under the folders given. It only reads, calls no model and costs nothing.

Each run gets one approach:
  direct    reads the case it cites right after its first round of searches, and reads no other
  widen     searches again at least once before opening that case, and reads no other
  compare   reads two or more cases before settling on one

and any number of these moves:
  more            searches again after the case it finally cites was already in its results
  quote           searches for a phrase copied from earlier results: four words or more in quotation marks in a keyword
                  search, or six in a row in an embeddings search
  hunt            looks for a particular case it has in mind, by name or by guessing its ID
  citing          uses a case's name or citation as a keyword, to find opinions that discuss it
  after           runs another search after reading the case it cites
  revise          submits more than once

The moves are found by pattern, so quote can be a coincidence of common legal wording; --json shows what each one
was based on.

A round is one turn of the agent, which may run several commands at once.
"""
import argparse, json, re, statistics
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

APPROACHES = ("direct", "widen", "compare")
MOVES = ("more", "quote", "hunt", "citing", "after", "revise")
SEARCHES = ("keyword-search", "embeddings-search")
# Party names that are also ordinary words in a query
NOT_NAMES = set("""commonwealth district attorney commissioner department board commission court courts city town state united
states police police's legislature mortgage bank appeals health the for new massachusetts a an of near and or not suffolk
superior trial judge juvenile medical hospital association civil service school committee office company boston""".split())


def lines(path):
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def seconds(stamp):
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()


def words(text):
    text = text.lower().replace("’", "'")
    return re.findall(r"[a-z0-9']+", re.sub(r"\[\*?\w+\]", " ", text))


def grams(tokens, n):
    return {tuple(tokens[i:i + n]) for i in range(len(tokens) - n + 1)}


def rounds_of(folder):
    """The agent's turns: when each started and ended, what it ran, and the text it had seen or written by then."""
    turns, before, results = [], "", ""
    for e in lines(folder / "session.jsonl"):
        m = e.get("message", {})
        text = "\n".join(c.get("text") or c.get("thinking") or "" for c in m.get("content") or [] if isinstance(c, dict)) \
            if isinstance(m.get("content"), list) else ""
        if m.get("role") == "assistant":
            before += "\n" + text  # its thinking comes before its commands
            if any(c["type"] == "toolCall" for c in m["content"]):
                turns.append({"start": seconds(e["timestamp"]), "seen": before, "results": results, "commands": []})
        elif m.get("role") == "toolResult":
            before += "\n" + text
            results += "\n" + text
            turns[-1]["end"] = seconds(e["timestamp"])
    return [t for t in turns if "end" in t]


def place(commands, turns):
    """Put each logged command in its turn. The log counts from the start of the run, which the session does not record,
    so use the start that puts the most commands inside a turn."""
    first = turns[0]["start"] - commands[0]["at"]

    def fits(zero):
        return sum(any(t["start"] - .02 <= zero + c["at"] <= t["end"] + .02 for t in turns) for c in commands)
    zero = max((first + i / 50 for i in range(-10, 150)), key=fits)
    for c in commands:
        at = zero + c["at"]
        min(turns, key=lambda t: max(t["start"] - at, at - t["end"], 0))["commands"].append(c)
    return len(commands) - fits(zero)


def query_of(c):
    args, skip, out = c["args"], False, []
    for a in args:
        if skip:
            skip = False
        elif a in ("-n", "--limit", "--offset", "--passages", "--context"):
            skip = True
        elif not a.startswith("-"):
            out.append(a)
    return " ".join(out)


def names_in(text):
    """Parties of cases mentioned in the text, as in 'Commonwealth v. Pina' or 'Pina, 453 Mass. 438'."""
    found = re.findall(r"([A-Z][\w'’]+) v\. ", text) + re.findall(r" v\. ([A-Z][\w'’]+)", text) + \
        re.findall(r"([A-Z][\w'’]+)(?: I+)?, \d+ (?:Mass|U\. ?S)", text)
    return {n for n in found if n.lower() not in NOT_NAMES and len(n) > 3}


def survey(folder):
    result = json.loads((folder / "result.json").read_text())
    commands, turns = lines(folder / "commands.jsonl"), rounds_of(folder)
    submits = [c for c in commands if c["command"] == "submit-answer" and c["code"] == 0]
    if not submits or not turns:
        return None
    final = submits[-1]["cases"][0]
    stray = place(commands, turns)
    moves, evidence, opened = set(), [], {}
    first_open = first_seen = None
    searches, search_rounds, counts, tops = 0, 0, Counter(), None
    for n, turn in enumerate(turns):
        found = [c for c in turn["commands"] if c["command"] in SEARCHES]
        search_rounds += bool(found)
        names = names_in(turn["seen"])
        for c in turn["commands"]:
            q = query_of(c) if c["command"] in SEARCHES else ""
            wanted = re.sub(r"NOT (name:)?\S+", "", q)
            if c["command"] == "get-case":
                if c["code"] == 0:
                    opened.setdefault(c["cases"][0], n)
                    if c["cases"][0] == final and first_open is None:
                        first_open = n
                else:
                    moves.add("hunt")
                    evidence.append(("hunt", "get-case " + " ".join(c["args"])))
            if not q:
                continue
            counts[c["command"]] += 1
            searches += 1
            if first_seen is None and final in c["cases"]:
                first_seen, rank = n, c["cases"].index(final) + 1
            elif first_seen is not None and first_seen < n:
                moves.add("more")
            if first_open is not None and first_open < n:
                moves.add("after")
            called = set(re.findall(r"name:\W*(\w+)", wanted, re.I))
            named = {x for x in names if re.search(rf"\b{re.escape(x)}\b", wanted)}
            cite = re.search(r"\d+ (Mass|U\. ?S|Mass\. App)\b", wanted)
            if called:
                moves.add("hunt"); evidence.append(("hunt", q))
            elif c["command"] == "embeddings-search" and named:
                moves.add("hunt"); evidence.append(("hunt", q))
            elif c["command"] == "keyword-search" and (named - called or cite):
                moves.add("citing"); evidence.append(("citing", q))
            if c["command"] == "keyword-search":
                phrases = {tuple(words(x)) for x in re.findall(r'"([^"*]+)"', q)}
            else:
                phrases = grams(words(q), 6)
            shown = " " + " ".join(words(turn["results"])) + " "
            for phrase in sorted(phrases):
                if len(phrase) >= 4 and f" {' '.join(phrase)} " in shown and not re.search(r" (mass|v) ", " ".join(phrase)):
                    moves.add("quote"); evidence.append(("quote", " ".join(phrase) + "  <-  " + q))
                    break
    if len(submits) > 1:
        moves.add("revise")
    before = sum(any(c["command"] in SEARCHES for c in t["commands"]) for t in turns[:first_open])
    approach = "compare" if len(opened) > 1 else "widen" if before > 1 else "direct"
    return {"run": str(folder), "sentence": folder.parent.name, "setup": result["strategy"], "approach": approach,
            "moves": [m for m in MOVES if m in moves], "case": final, "opened": len(opened), "searches": searches,
            "keyword": counts["keyword-search"], "embeddings": counts["embeddings-search"],
            "first_round": sorted({c["command"] for t in turns[:1] for c in t["commands"] if c["command"] in SEARCHES}),
            "search_rounds": search_rounds, "rounds_before_reading": before,
            "found_in_round": None if first_seen is None else first_seen + 1, "found_at_rank": None if first_seen is None else rank,
            "context": result["context_used"], "cost": result["cost_usd"], "seconds": result["seconds"],
            "unplaced": stray, "evidence": evidence}


def share(n, total):
    return f"{n:>3} ({n / total:4.0%})" if total else "  0"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folders", nargs="+", type=Path)
    ap.add_argument("--json", action="store_true", help="print every run's record, with the searches behind its moves")
    args = ap.parse_args()
    folders = sorted({p.parent for f in args.folders for p in f.rglob("result.json") if (p.parent / "session.jsonl").exists()})
    runs = [r for f in folders if (r := survey(f))]
    if args.json:
        print(json.dumps(runs, indent=1))
        return
    if not runs:
        ap.error("no finished runs there")
    if len(runs) < len(folders):
        print(f"Left out {len(folders) - len(runs)} runs that submitted nothing\n")
    for r in runs:
        print(f"{r['sentence']:<26}{r['setup']:<11}{r['approach']:<8} searches {r['searches']:>2} in {r['search_rounds']} rounds, "
              f"read {r['opened']}, found round {r['found_in_round']} rank {r['found_at_rank']}, {', '.join(r['moves'])}"
              + (f"  [{r['unplaced']} commands placed by guess]" if r["unplaced"] else ""))
    setups = defaultdict(list)
    for r in runs:
        setups[r["setup"]].append(r)
    groups = [("all", runs), *setups.items()]
    print(f"\n{'':<20}" + "".join(f"{f'{n} ({len(g)})':>16}" for n, g in groups))
    for title, key, labels in (("Approach", "approach", APPROACHES), ("Moves", "moves", MOVES)):
        print(title)
        for label in labels:
            print(f"  {label:<18}" + "".join(f"{share(sum(label in r[key] if key == 'moves' else label == r[key] for r in g), len(g)):>16}" for _, g in groups))
    print("Found in round 1    " + "".join(f"{share(sum(r['found_in_round'] == 1 for r in g), len(g)):>16}" for _, g in groups))
    for title, key in (("searches", "searches"), ("search rounds", "search_rounds"), ("cases read", "opened"), ("context", "context"), ("cost $", "cost"), ("seconds", "seconds")):
        print(f"Average {title:<14}" + "".join(f"{statistics.mean(r[key] or 0 for r in g):>14,.2f}" for _, g in groups))
    both = [r for r in runs if r["setup"] == "combined"]
    if both:
        print(f"\nRuns with both indices ({len(both)})")
        for title, want in (("both", list(sorted(SEARCHES))), ("embeddings only", ["embeddings-search"]), ("keyword only", ["keyword-search"])):
            print(f"  first round used {title:<16}{share(sum(r['first_round'] == want for r in both), len(both))}")
        print(f"  searches: {sum(r['keyword'] for r in both)} keyword, {sum(r['embeddings'] for r in both)} embeddings")
    print("\nBy approach" + " " * 9 + "".join(f"{a:>16}" for a in APPROACHES))
    for title, key in (("searches", "searches"), ("context", "context"), ("cost $", "cost"), ("seconds", "seconds")):
        print(f"Average {title:<14}" + "".join(f"{statistics.mean([r[key] or 0 for r in runs if r['approach'] == a] or [0]):>14,.2f}" for a in APPROACHES))


if __name__ == "__main__":
    main()
