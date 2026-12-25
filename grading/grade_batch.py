#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["anthropic==2.25.0"]
# ///
"""Grade one pair of strategies in a whole experiment through Anthropic's Batch API, at half price.

    grading/grade_batch.py runs/NAME keyword embeddings --sentences FILE --limit 270 --max-cost 32 --dry-run
    grading/grade_batch.py runs/NAME keyword embeddings --sentences FILE --limit 270 --max-cost 32

The first run sends the batch. Run it again to fetch the verdicts, usually within an hour and at most after a day,
or add --wait. Pairs that got no verdict are sent again by the run after that. Same-case pairs are ties and are not
sent. The verdicts are grade-*.json files as grade.py writes them, and every reply is kept in batch-*.jsonl.
"""
import argparse, json, os, sys, time, types
from pathlib import Path

import anthropic

sys.path.insert(0, str(Path(__file__).resolve().parent))
import grade as g

DISCOUNT = .5
CHARACTERS_PER_TOKEN, OUTPUT_TOKENS = 2.85, 1300  # for the estimate, from Opus's gradings of the marginal sentences


def pairs(folder, names, sentences, limit):
    """Yield (where the grade goes, contestants, proposition, criterion) for the first `limit` pairs of different cases,
    after recording the ones that need no grader."""
    sent = 0
    for sentence in sentences:
        runs = [folder / sentence["id"] / n for n in names]
        if not all((r / "result.json").exists() for r in runs):
            continue
        contestants = [g.load(r) for r in runs]
        proposition = g.agreed(contestants, "proposition", None, "proposition")
        criterion = g.agreed(contestants, "criterion", None, "grading criterion")
        if proposition != sentence["proposition"]:
            sys.exit(f"{sentence['id']} was run with another sentence than the one in the file.")
        path = folder / sentence["id"] / f"grade-{'-'.join(names)}.json"
        result = g.decided_without_grader(contestants)
        if not result:
            sent += 1
            if sent > limit:
                return
        yield path, contestants, proposition, criterion, result


def save(path, args, criterion, proposition, contestants, result):
    path.write_text(json.dumps(g.record(args, criterion, proposition, contestants, result), ensure_ascii=False, indent=1) + "\n",
                    encoding="utf-8")


def send(client, args, wanted, state):
    requests, estimate = [], 0
    for path, contestants, proposition, criterion, result in wanted:
        if path.exists():
            continue
        if result:
            if not args.dry_run:
                save(path, args, criterion, proposition, contestants, result)
            continue
        for n, prompt in enumerate(g.prompts(criterion, proposition, contestants)[0]):
            requests.append({"custom_id": f"{path.parent.name}_{n}", "params": g.request(args, prompt)})
            tokens = (len(prompt) + len(g.SYSTEM)) / CHARACTERS_PER_TOKEN
            estimate += DISCOUNT * g.cost(args.model, dict(zip(g.TOKENS, (tokens, 0, 0, OUTPUT_TOKENS))))
    print(f"{len(requests) // 2} pairs to grade, about ${estimate:.2f}")
    if not requests or args.dry_run:
        return
    spent = sum(json.loads(p.read_text())["cost_usd"] or 0 for p, *_ in wanted if p.exists())
    if spent + estimate > args.max_cost:
        sys.exit(f"Not sent: with the ${spent:.2f} already spent that is over --max-cost {args.max_cost}.")
    batch = client.messages.batches.create(requests=requests)
    state.write_text(json.dumps({"id": batch.id}) + "\n")
    print(f"Sent as {batch.id}. Run this again to fetch the verdicts.")


def fetch(client, args, wanted, state):
    """Record the verdicts of the batch that was sent. False if it is not finished."""
    batch_id = json.loads(state.read_text())["id"]
    while (batch := client.messages.batches.retrieve(batch_id)).processing_status != "ended":
        print(f"{batch_id}: {batch.request_counts.processing} requests still to do", flush=True)
        if not args.wait:
            return False
        time.sleep(60)
    kept = state.with_name(f"{state.stem}-{batch_id}.jsonl")
    if not kept.exists():
        lines = [r.to_json(indent=None) + "\n" for r in client.messages.batches.results(batch_id)]
        kept.write_text("".join(lines), encoding="utf-8")
    replies = {}
    for line in kept.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        replies[r["custom_id"]] = r["result"]
    graded, spent = 0, 0
    for path, contestants, proposition, criterion, result in wanted:
        got = [replies.get(f"{path.parent.name}_{n}") for n in (0, 1)]
        if result or path.exists() or None in got:
            continue
        readings, texts = [], {c["answer"]["case_id"]: g.case_text(c["answer"]["case_id"]) for c in contestants}
        for order, r in zip(g.ORDERS, got):
            if r["type"] != "succeeded":
                print(f"{path.parent.name}: {r['type']} {json.dumps(r.get('error', ''))[:300]}")
                continue
            m = r["message"]
            usage = {k: m["usage"].get(k) or 0 for k in g.TOKENS}
            dollars = DISCOUNT * g.cost(args.model, usage)
            spent += dollars
            if m["stop_reason"] != "end_turn":
                print(f"{path.parent.name}: no verdict, {m['stop_reason']}")
                continue
            reply = types.SimpleNamespace(content=[types.SimpleNamespace(**b) for b in m["content"]])
            readings.append(g.reading(contestants, texts, order, g.verdict_in(reply), usage, dollars, m["model"]))
        if len(readings) == 2:
            save(path, args, criterion, proposition, contestants, g.decided_by_readings(readings))
            graded += 1
    state.unlink()
    print(f"{graded} pairs graded, ${spent:.2f}")
    return True


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", type=Path, help="the experiment's folder in runs/")
    ap.add_argument("strategies", nargs=2)
    ap.add_argument("--sentences", type=Path, required=True, metavar="FILE", help="the test sentences, in the order to grade them")
    ap.add_argument("--limit", type=int, default=10**9, help="most pairs of different cases to grade (default all)")
    ap.add_argument("--max-cost", type=float, required=True, metavar="DOLLARS", help="send nothing if the estimate goes over this")
    ap.add_argument("--dry-run", action="store_true", help="print the estimate and send nothing")
    ap.add_argument("--wait", action="store_true", help="check every minute until the verdicts are there")
    ap.add_argument("--model", default="claude-opus-5-6")
    ap.add_argument("--effort", default="high", choices=["low", "medium", "high", "xhigh", "max"])
    ap.add_argument("--key-file", type=Path, default=Path.home() / ".keys/anthropic.txt")
    args = ap.parse_args()
    sentences = [json.loads(line) for line in args.sentences.read_text(encoding="utf-8").splitlines()]
    wanted = list(pairs(args.folder, args.strategies, sentences, args.limit))
    state = args.folder / f"batch-{'-'.join(args.strategies)}.json"
    client = None if args.dry_run else anthropic.Anthropic(
        api_key=os.environ.get("ANTHROPIC_API_KEY") or args.key_file.read_text().strip())
    if state.exists() and not args.dry_run:
        fetch(client, args, wanted, state)
        return
    send(client, args, wanted, state)
    if args.wait and state.exists():
        fetch(client, args, wanted, state)


if __name__ == "__main__":
    main()
