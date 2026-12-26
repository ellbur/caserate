#!/usr/bin/env python3
"""Compare two indices without a grader: does an agent switch to the other agent's case once its search shows it?

    python3 planted.py NAME [--sentences FILE] [--only ID ...] [--max-cost 5] [-- options for agent/run.py]
    python3 planted.py NAME --summary

1. An agent with each index looks for a citation. If both cite the same case, the sentence is done.
2. Otherwise each agent is run again with the other's case planted in its results (see agent/plant.py), and once
   more with nothing planted, which shows how often a second try finds that case by itself.

Taking the planted case counts as a miss of the index, by what its first run had shown the agent:
    strong   the case was never in its results
    weak     it was, with a different snippet, and the agent did not open it
    chance   the agent had opened it, or seen at least 80% of the same snippet. Reported, but not a miss.

Results go to runs/NAME/<sentence id>/. Run it again with the same name to finish an interrupted experiment.
It spends money on the Anthropic key.
"""
import argparse, json, sys
from concurrent.futures import ThreadPoolExecutor
from math import comb
from pathlib import Path

from experiment import REPO, STRATEGIES, read, run_agent

sys.path[:0] = [str(REPO / "agent"), str(REPO / "corpus")]
import plant
from cases import same_case

SAME = 0.8
TIERS = ("strong", "weak", "chance")


def cited(run):
    result = read(run / "result.json")
    return result["answer"]["case_id"] if result and result["answer"] and result["ended"] not in ("error", "timeout") else None


def tier(run, case_id, snippet):
    """What an agent's own searches had shown it of a case it did not cite."""
    listed = {c for c in plant.listed(run) if same_case(c, case_id)}
    if any(same_case(c, case_id) for c in read(run / "result.json")["cases_opened"]):
        return "chance"
    if not listed:
        return "strong"
    seen = [p for _, output in plant.turns(run) for passages in plant.shown(output, case_id) for p in passages]
    return "chance" if seen and plant.overlap(snippet, seen) >= SAME else "weak"


def prepare(here, host, donor):
    """Write what to plant for one agent, or return why it cannot be done."""
    out = here / f"plant-{host}-{donor}.json"
    if out.exists():
        return
    case_id = cited(here / donor)
    if not (snippet := plant.snippet_seen(here / donor, case_id)):
        return "the other agent never saw a snippet of its case"
    out.write_text(json.dumps({"case_id": case_id, "passages": snippet, "seed": f"{here.name} {host} {donor}",
                               "tier": tier(here / host, case_id, snippet)}, ensure_ascii=False, indent=1) + "\n")


def spent(folder):
    return sum(read(f)["cost_usd"] for f in folder.glob("*/*/result.json"))


def outcome(here, host, donor):
    """(tier, what the agent did with the planted case, what the run without it did), or None if there is no result."""
    spec, run = read(here / f"plant-{host}-{donor}.json"), here / f"{host}+{donor}"
    if not spec or not (result := read(run / "result.json")):
        return None
    did = lambda c: "none" if not c else "took" if same_case(c, spec["case_id"]) else \
        "stayed" if same_case(c, cited(here / host)) else "third"
    placed = result["plant"]["placed"]
    seen = placed and any(spec["case_id"] in output for _, output in plant.turns(run))
    again = here / f"{host}-again"
    return {"tier": spec["tier"], "did": did(cited(run)) if seen else "unseen", "placed": placed,
            "again": did(cited(again)) if (again / "result.json").exists() else None}


def sign_test(x, y):
    n = x + y
    return min(1, 2 * sum(comb(n, k) for k in range(max(x, y), n + 1)) / 2 ** n) if n else 1


def summary(folder, sentences, pair):
    a, b = pair
    both = [s for s in sentences if cited(folder / s["id"] / a) and cited(folder / s["id"] / b)]
    differ = [s for s in both if not same_case(*(cited(folder / s["id"] / x) for x in pair))]
    print(f"\n{len(both)} sentences answered by both, {len(differ)} with different cases\n")
    found = {s["id"]: {h: outcome(folder / s["id"], h, d) for h, d in (pair, pair[::-1])} for s in differ}
    mark = {"took": "TOOK IT", "none": "no answer", None: "not run"}
    for name, by_host in found.items():
        for host, o in by_host.items():
            print(f"{name:<34} {host:<11} " + (
                f"{o['tier']:<7} {mark.get(o['did'], o['did']):<10} rank {o['placed']['rank']}/{o['placed']['of']}"
                f"{' (already listed)' if o['placed']['how'] != 'planted' else ''}; again: {mark.get(o['again'], o['again'])}"
                if o and o["placed"] else "nothing planted"))
    misses = {h: 0 for h in pair}
    for host in pair:
        rows = [o for by in found.values() if (o := by[host]) and o["did"] not in ("unseen", "none")]
        print(f"\n{host}: shown the other's case")
        for t in TIERS:
            mine = [o for o in rows if o["tier"] == t]
            again = [o["again"] for o in mine if o["again"] not in (None, "none")]
            count = lambda what: sum(o["did"] == what for o in mine)
            print(f"  {t:<7} {len(mine):>3} runs: took it {count('took')}, kept its own {count('stayed')}, "
                  f"third case {count('third')}. Without planting, {again.count('took')} of {len(again)} cited it")
            misses[host] += count("took") * (t != "chance")
    for label, tiers in (("strong misses", ("strong",)), ("all misses", ("strong", "weak"))):
        x, y = (sum(bool(by[h] and by[h]["did"] == "took" and by[h]["tier"] in tiers) for by in found.values()) for h in pair)
        only = [sum(bool(by[h] and by[h]["did"] == "took" and by[h]["tier"] in tiers) and
                    not (by[o] and by[o]["did"] == "took" and by[o]["tier"] in tiers) for by in found.values())
                for h, o in (pair, pair[::-1])]
        print(f"\n{label}: {a} {x}, {b} {y}. Only {a} missed: {only[0]}, only {b}: {only[1]} (sign test p = {sign_test(*only):.2f})")
    print(f"\nCost so far: ${spent(folder):.2f}")


def main():
    argv, options = sys.argv[1:], []
    if "--" in argv:
        argv, options = argv[:argv.index("--")], argv[argv.index("--") + 1:]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name")
    ap.add_argument("--sentences", type=Path, default=REPO / "grading/propositions-made.jsonl", metavar="FILE")
    ap.add_argument("--only", nargs="+", metavar="ID")
    ap.add_argument("--pair", nargs=2, choices=STRATEGIES, default=["keyword", "embeddings"], metavar="NAME")
    ap.add_argument("--no-again", action="store_true", help="skip the second runs with nothing planted")
    ap.add_argument("--jobs", type=int, default=10, help="how many runs at once (default 10)")
    ap.add_argument("--max-cost", type=float, default=5, help="start no more runs once the folder's runs cost this much (default $5)")
    ap.add_argument("--summary", action="store_true", help="only print the summary of what is there")
    args = ap.parse_args(argv)
    sentences = [json.loads(line) for line in args.sentences.read_text().splitlines()]
    if args.only:
        sentences = [s for s in sentences if s["id"] in args.only]
    folder = REPO / "runs" / args.name

    def go(jobs):
        def one(job):
            if spent(folder) < args.max_cost:
                sentence, strategy, extra, name = job
                run_agent(folder, sentence, strategy, options + extra, name)
        with ThreadPoolExecutor(args.jobs) as pool:
            list(pool.map(one, jobs))

    if not args.summary:
        go([(s, x, [], None) for s in sentences for x in args.pair])
        jobs = []
        for s in sentences:
            here = folder / s["id"]
            cases = [cited(here / x) for x in args.pair]
            if not all(cases) or same_case(*cases):
                continue
            for host, donor in (args.pair, args.pair[::-1]):
                if problem := prepare(here, host, donor):
                    print(f"{s['id']} {host}: {problem}")
                    continue
                jobs.append((s, host, ["--plant", str(here / f"plant-{host}-{donor}.json")], f"{host}+{donor}"))
                if not args.no_again:
                    jobs.append((s, host, [], f"{host}-again"))
        go(jobs)
        if spent(folder) >= args.max_cost:
            print(f"Stopped at --max-cost ${args.max_cost:.2f}")
    summary(folder, sentences, args.pair)


if __name__ == "__main__":
    main()
