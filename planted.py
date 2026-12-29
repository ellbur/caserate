#!/usr/bin/env python3
"""Compare two indices: does an agent switch to the other agent's case once its search shows it?

    python3 planted.py NAME [--sentences FILE] [--only ID ...] [--max-cost 5] [-- options for agent/run.py]
    python3 planted.py NAME --summary

1. An agent with each index looks for a citation. If both cite the same case, the sentence is done.
2. Otherwise each agent is run again with the other's case planted in its results (see agent/plant.py), and once
   more with nothing planted, which shows how often a second try finds that case by itself.

Taking the planted case counts as a miss of the index, by what its first run had shown the agent:
    strong   the case was never in its results: not in its first run, nor in its first search or the repeat run after that
    weak     it was, but with a different snippet, and the agent did not read the part that matters
    chance   it was, and the agent had read that part, in a snippet or in the opinion. Reported, but not a miss.
The part that matters is what the other agent's snippet shows of the pages it cited, or the whole snippet if it shows
none of them. An agent has read it if half of it, counted in runs of five words, was in anything it saw.

Results go to runs/NAME/<sentence id>/. Run it again with the same name to finish an interrupted experiment.
It spends money on the Anthropic key.
"""
import argparse, json, re, shutil, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from math import comb
from pathlib import Path

REPO = Path(__file__).resolve().parent
sys.path[:0] = [str(REPO / "agent"), str(REPO / "corpus")]
import plant
from cases import same_case

STRATEGIES = list(json.loads((REPO / "agent/strategies.json").read_text()))
HAD = 0.5  # share of the part that matters, by runs of five words
TIERS = ("strong", "weak", "chance")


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


def cited(run):
    result = read(run / "result.json")
    return result["answer"]["case_id"] if result and result["answer"] and result["ended"] not in ("error", "timeout") else None


def cited_part(donor, snippet):
    """The passages of the other agent's snippet that are on the pages it cited, or the whole snippet if none are."""
    pins = [(int(a), int(b or a)) for a, b in re.findall(
        r"(?<!n\.)\b(\d+)(?:-(\d+))?", str(read(donor / "result.json")["answer"]["pin_cite"] or ""))]
    kept = []
    for p in snippet:
        pages = [int(n) for n in [p["page"], *re.findall(r"\[\*(\w+)\]", p["text"])] if str(n).isdigit()]
        if pages and any(a <= max(pages) and b >= min(pages) for a, b in pins):
            kept.append(p)
    return kept or snippet


def tier(run, donor, case_id, snippet):
    """What an agent's first run had shown it of the case it did not cite, and how much it had read of the part that matters."""
    read_text = [{"text": output} for _, output in plant.turns(run)]
    had = plant.overlap(cited_part(donor, snippet), read_text)
    met = any(same_case(c, case_id) for c in plant.listed(run) | set(read(run / "result.json")["cases_opened"]))
    return "strong" if not met else "chance" if had >= HAD else "weak", had


def prepare(here, host, donor):
    """Write what to plant for one agent, or return why it cannot be done."""
    out = here / f"plant-{host}-{donor}.json"
    if out.exists():
        return
    case_id = cited(here / donor)
    if not (snippet := plant.snippet_seen(here / donor, case_id)):
        return "the other agent never saw a snippet of its case"
    out.write_text(json.dumps({"case_id": case_id, "passages": snippet, "seed": f"{here.name} {host} {donor}"}, ensure_ascii=False, indent=1) + "\n")


def spent(folder):
    return sum(read(f)["cost_usd"] for f in folder.glob("*/*/result.json"))


def outcome(here, host, donor):
    """(tier, what the agent did with the planted case, what the run without it did), or None if there is no result."""
    spec, run = read(here / f"plant-{host}-{donor}.json"), here / f"{host}+{donor}"
    if not spec or not (result := read(run / "result.json")):
        return None
    did = lambda c: "none" if not c else "took" if same_case(c, spec["case_id"]) else \
        "stayed" if same_case(c, cited(here / host)) else "third"
    placed, again = result["plant"]["placed"], here / f"{host}-again"
    level, had = tier(here / host, here / donor, spec["case_id"], spec["passages"])
    # A case that a second unplanted search does bring up was missed by luck, not by the index.
    if level == "strong" and (placed and placed["how"] != "planted" or (again / "result.json").exists() and
                              any(same_case(c, spec["case_id"]) for c in plant.listed(again))):
        level = "weak"
    seen = placed and any(spec["case_id"] in output for _, output in plant.turns(run))
    return {"tier": level, "did": did(cited(run)) if seen else "unseen", "placed": placed, "had": had,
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
                f"{o['tier']:<7} had {o['had']:4.0%}  {mark.get(o['did'], o['did']):<10} rank {o['placed']['rank']}/{o['placed']['of']}"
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
    ap.add_argument("--sentences", type=Path, default=REPO / "propositions/propositions-made.jsonl", metavar="FILE")
    ap.add_argument("--only", nargs="+", metavar="ID")
    ap.add_argument("--pair", nargs=2, choices=STRATEGIES, default=["keyword", "embeddings"], metavar="NAME")
    ap.add_argument("--no-again", action="store_true", help="skip the second runs with nothing planted")
    ap.add_argument("--jobs", type=int, default=10, help="how many sentences at once (default 10)")
    ap.add_argument("--max-cost", type=float, default=5, help="start no more sentences once the folder's runs cost this much (default $5)")
    ap.add_argument("--summary", action="store_true", help="only print the summary of what is there")
    args = ap.parse_args(argv)
    sentences = [json.loads(line) for line in args.sentences.read_text().splitlines()]
    if args.only:
        sentences = [s for s in sentences if s["id"] in args.only]
    folder = REPO / "runs" / args.name

    def work(s):
        """Everything for one sentence, so that reaching --max-cost leaves none half done."""
        if spent(folder) >= args.max_cost:
            return False
        here = folder / s["id"]
        for strategy in args.pair:
            run_agent(folder, s, strategy, options)
        cases = [cited(here / x) for x in args.pair]
        if all(cases) and not same_case(*cases):
            for host, donor in (args.pair, args.pair[::-1]):
                if problem := prepare(here, host, donor):
                    print(f"{s['id']} {host}: {problem}")
                    continue
                run_agent(folder, s, host, options + ["--plant", str(here / f"plant-{host}-{donor}.json")], f"{host}+{donor}")
                if not args.no_again:
                    run_agent(folder, s, host, options, f"{host}-again")
        return True

    if not args.summary:
        with ThreadPoolExecutor(args.jobs) as pool:
            done = list(pool.map(work, sentences))
        if not all(done):
            print(f"Stopped at --max-cost ${args.max_cost:.2f} with {done.count(False)} sentences not started")
    summary(folder, sentences, args.pair)


if __name__ == "__main__":
    main()
