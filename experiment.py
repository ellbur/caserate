#!/usr/bin/env python3
"""Run every strategy on every test sentence, grade every pair, and print a summary.

    python3 experiment.py NAME [--sentences FILE] [--only ID ...] [--jobs 10] [-- options for agent/run.py]

Results go to runs/NAME/<sentence id>/. Run it again with the same name to finish an interrupted
experiment: what is already there is kept. It spends money on the Anthropic key.
"""
import argparse, json, shutil, subprocess, sys, threading
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from pathlib import Path

REPO = Path(__file__).resolve().parent
LIMIT_REACHED = threading.Event()
STRATEGIES = list(json.loads((REPO / "agent/strategies.json").read_text()))


def read(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def run_agent(folder, sentence, strategy, options, name=None):
    name = name or strategy
    out = folder / sentence["id"] / name
    old = read(out / "result.json")
    if old and old["ended"] not in ("error", "timeout"):
        return
    if out.exists():
        shutil.rmtree(out)  # a run that did not finish
    p = subprocess.run([sys.executable, REPO / "agent/run.py", "--strategy", strategy, "--out", out, *options,
                        "--", sentence["proposition"]], capture_output=True, text=True)
    result = read(out / "result.json")
    print(f"{sentence['id']} {name}: " + (result["answer"]["citation"] if result and result["answer"]
                                              else f"no answer. {p.stderr[-300:]}"), flush=True)


def grade(folder, sentence, a, b, grader):
    here = folder / sentence["id"]
    out = here / f"grade-{a}-{b}.json"
    if out.exists() or LIMIT_REACHED.is_set():
        return
    p = subprocess.run([REPO / "grading/grade.py", here / a, here / b, "--out", out, "--model", grader], capture_output=True, text=True)
    result = read(out)
    if not result and "usage limit" in p.stderr:
        LIMIT_REACHED.set()  # the ChatGPT plan's; run the experiment again after it resets
    print(f"{sentence['id']} {a} v. {b}: " + ({"a": a, "b": b}.get(result["winner"], "tie") if result
                                              else f"not graded. {p.stderr[-300:]}"), flush=True)


def summary(folder, sentences):
    wins = {s: 0 for s in STRATEGIES}
    pairs = {p: [0, 0, 0] for p in combinations(STRATEGIES, 2)}
    totals = {s: [0, 0, 0, 0] for s in STRATEGIES}
    grading = 0
    for sentence in sentences:
        here = folder / sentence["id"]
        print(f"\n{sentence['id']}")
        for s in STRATEGIES:
            if r := read(here / s / "result.json"):
                for i, v in enumerate((1, r["cost_usd"], r["context_used"] or 0, r["seconds"])):
                    totals[s][i] += v
                print(f"  {s:<11} {r['answer']['citation'] if r['answer'] else 'no answer (' + r['ended'] + ')'}")
        for (a, b), tally in pairs.items():
            if g := read(here / f"grade-{a}-{b}.json"):
                tally["ab".find(g["winner"]) if g["winner"] in "ab" else 2] += 1
                if g["winner"] in "ab":
                    wins[a if g["winner"] == "a" else b] += 1
                grading += g["cost_usd"] or 0
                print(f"  {a} v. {b}: {({'a': a, 'b': b}.get(g['winner'], 'tie'))} ({g['decided_by']})")
    print("\nPairs (first wins, second wins, ties)")
    methods = sorted({x["method"] for x in sentences if "method" in x})
    for (a, b), (x, y, t) in pairs.items():
        print(f"  {a} v. {b}: {x}, {y}, {t}")
        for m in methods:
            won = [g["winner"] for x in sentences if x.get("method") == m and (g := read(folder / x["id"] / f"grade-{a}-{b}.json"))]
            print(f"    {m}: {won.count('a')}, {won.count('b')}, {len(won) - won.count('a') - won.count('b')}")
    print("\nAverages per run")
    for s, (n, cost, context, seconds) in totals.items():
        if n:
            print(f"  {s:<11} {wins[s]} wins, ${cost / n:.4f}, {context / n:,.0f} tokens of context, {seconds / n:.0f} s ({n} runs)")
    print(f"\nCost: agents ${sum(t[1] for t in totals.values()):.2f}, grading ${grading:.2f}")


def main():
    global STRATEGIES
    argv, options = sys.argv[1:], []
    if "--" in argv:
        argv, options = argv[:argv.index("--")], argv[argv.index("--") + 1:]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name")
    ap.add_argument("--sentences", type=Path, default=REPO / "grading/propositions.jsonl", metavar="FILE",
                    help="test sentences (default grading/propositions.jsonl)")
    ap.add_argument("--only", nargs="+", metavar="ID", help="IDs of the sentences to run (default all in the file)")
    ap.add_argument("--strategies", nargs="+", choices=STRATEGIES, default=STRATEGIES, metavar="NAME",
                    help=f"which to run and compare (default all: {' '.join(STRATEGIES)})")
    ap.add_argument("--no-grading", action="store_true", help="only run the agents, to grade later or with grading/grade_batch.py")
    ap.add_argument("--jobs", type=int, default=10, help="how many runs or gradings at once (default 10)")
    ap.add_argument("--grader", default="claude-haiku-5-5", metavar="MODEL",
                    help="model that grades (default claude-haiku-5-5; chatgpt/gpt-6.1-terra is better and uses the ChatGPT plan)")
    ap.add_argument("--summary", action="store_true", help="only print the summary of what is there")
    args = ap.parse_args(argv)
    STRATEGIES = args.strategies
    sentences = [json.loads(line) for line in args.sentences.read_text().splitlines()]
    if args.only:
        if unknown := set(args.only) - {s["id"] for s in sentences}:
            ap.error(f"no such sentence: {', '.join(unknown)}")
        sentences = [s for s in sentences if s["id"] in args.only]
    folder = REPO / "runs" / args.name
    if not args.summary:
        with ThreadPoolExecutor(args.jobs) as pool:
            list(pool.map(lambda job: run_agent(folder, *job, options), [(x, s) for x in sentences for s in STRATEGIES]))
            if not args.no_grading:
                list(pool.map(lambda job: grade(folder, *job, args.grader), [
                    (x, a, b) for a, b in combinations(STRATEGIES, 2) for x in sentences  # one pair of strategies at a time
                    if all((r := read(folder / x["id"] / s / "result.json")) and r["ended"] not in ("error", "timeout") for s in (a, b))]))
    summary(folder, sentences)


if __name__ == "__main__":
    main()
