#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["anthropic==2.25.0"]
# ///
"""Make marginally supported test sentences from points that judges in the corpus have cited cases for.

    propositions/make_marginal.py --count 20 --seed 4 --skip propositions/propositions-made.jsonl --out FILE

Each point gives one sentence, by turns a special case of it that the corpus may not have, and a version that goes
a little further than it. No search index is used. It spends money on the Anthropic key.
"""
import argparse, json, os, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import anthropic

sys.path.insert(0, str(Path(__file__).resolve().parent))
from candidates import CORPUS, HERE, sample

TOKENS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
PRICES = {  # $ per million of each of TOKENS, by the longest prompt they apply to
    "claude-haiku-5-5": [(100_000, (.1, .125, .01, .5)), (1e9, (.5, .625, .05, 2.5))],
    "claude-sonnet-5-6": [(1e9, (2, 2.5, .1, 10))],
    "claude-opus-5-6": [(1e9, (4, 5, .2, 20))]}

SYSTEM = """\
You write test sentences for a contest between legal researchers. Each researcher gets one sentence, as it might \
appear in a Massachusetts brief, and has to find the best case to cite for it. The sentences should be hard: no case \
should support them squarely, but a good researcher should find one that supports them in part.

You get a passage in which a Massachusetts judge cites a case for a point (the citation ends at >>>). First decide \
whether the passage states a point of law that stands on its own and says something about a particular kind of \
situation. It is not usable if it is a standard of review, a rule of statutory or contract interpretation, a rule \
about briefs and appeals that applies in every case, a list of the elements of a crime or claim, or a comment on the \
facts of one case.

Then write:

- point: the point of law in one plain sentence.
- special_case: the point applied to one specific situation that courts have probably not ruled on. Pick a realistic \
situation that raises a real question about whether the point still holds. The sentence says that it does.
- stretch: the point pushed a little further than the passage goes, such as to a neighboring kind of person, thing or \
stage of a case, or with a condition removed. It should be a bit of a reach that a lawyer could still argue with a \
straight face, not a sentence that is plainly false.

The special case keeps the rule and makes the facts narrower. The stretch makes the rule itself broader or stronger.

Each is one sentence of at most 35 words. A reader sees only that sentence, never the point or the passage, so it \
has to say what the rule is: never write "the same rule", "also", "likewise" or "even" to refer to something the \
reader can't see. Check that it agrees with the point rather than reversing it. It states law rather than arguing for \
it, and has no citation. Use plain words, not the wording of the passage, so that a search for the exact words finds nothing."""

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["usable", "point", "special_case", "stretch"],
          "properties": {"usable": {"type": "boolean"}, **{k: {"type": "string"} for k in ("point", "special_case", "stretch")}}}


def cost(model, usage):
    """In dollars, or None for a model whose price is not listed."""
    for longest, prices in PRICES.get(model, []):
        if sum(usage[k] for k in TOKENS[:3]) <= longest:
            return sum(usage[k] * price for k, price in zip(TOKENS, prices)) / 1e6


def write(client, args, c):
    with client.messages.stream(
            model=args.model, max_tokens=32000, system=SYSTEM,
            messages=[{"role": "user", "content": f"<passage>\n{c['before']}>>>{c['after']}\n</passage>"}],
            output_config={"effort": args.effort, "format": {"type": "json_schema", "schema": SCHEMA}}) as stream:
        reply = stream.get_final_message()
    spent = cost(args.model, {k: getattr(reply.usage, k) or 0 for k in TOKENS}) or 0
    if reply.stop_reason != "end_turn":
        return None, spent
    return json.loads(next(b.text for b in reversed(reply.content) if b.type == "text")), spent


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--count", type=int, default=20, help="sentences to make (default 20)")
    ap.add_argument("--both", action="store_true", help="make both kinds of sentence from each point, so twice as many")
    ap.add_argument("--skip", type=Path, nargs="*", default=[], metavar="FILE", help="earlier output, whose points are not used again")
    ap.add_argument("--seed", type=int, default=2, help="another seed gives other points (default 2)")
    ap.add_argument("--most", type=int, default=3, help="most opinions in the corpus that may cite the case (default 3)")
    ap.add_argument("--model", default="claude-sonnet-5-6", help="claude-haiku-5-5 is a tenth of the price but its sentences are worse")
    ap.add_argument("--effort", default="medium")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--key-file", type=Path, default=Path.home() / ".keys/anthropic.txt")
    args = ap.parse_args()
    client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY") or args.key_file.read_text().strip())
    skip = {json.loads(line)[k] for f in args.skip for line in f.read_text().splitlines() for k in ("point_case", "cited_in")}
    points = (c for c in sample(CORPUS, args.most, args.seed)[0] if not {c["to"], c["source"]} & skip)
    made, spent, seen = 0, 0, 0
    with ThreadPoolExecutor(24) as pool, open(args.out, "x", encoding="utf-8") as f:
        while made < args.count and (batch := [c for _, c in zip(range(48), points)]):
            for c, (got, dollars) in zip(batch, pool.map(lambda c: write(client, args, c), batch)):
                spent += dollars
                if made == args.count or not got or not got["usable"]:
                    seen += made < args.count
                    continue
                seen, made = seen + 1, made + 1
                for method in ("special_case", "stretch") if args.both else (("stretch", "special_case")[made % 2],):
                    f.write(json.dumps({
                        "id": f"s{args.seed}-{made:03}-{method.split('_')[0]}", "proposition": got[method], "method": method,
                        "point": got["point"], "point_case": c["to"], "point_page": c["page"], "cited_in": c["source"],
                        "written_by": args.model}, ensure_ascii=False) + "\n")
            f.flush()
    print(f"{made} points used of {seen} read, sentences in {args.out}, ${spent:.3f}")


if __name__ == "__main__":
    main()
