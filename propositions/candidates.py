#!/usr/bin/env python3
"""List points of law for which a judge cited a rarely cited case, as raw material for test sentences.

    python3 propositions/candidates.py --count 150 > candidates.md

The choice uses only the corpus and which opinions cite which, never a search index, so it favors neither
search strategy. It is a random sample with a fixed seed: the same corpus gives the same list.
"""
import argparse, json, random, re
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
CORPUS = HERE.parent / "corpus/mass"
# A citation that stands on its own after a sentence: 'It is so. See Smith v. Jones, 462 Mass. 1'.
# 'In Smith v. Jones, 462 Mass. 1, we held' describes the case and is skipped, as are 'But see' and 'Cf.'.
STANDS_ALONE = re.compile(r"[.?!][”\"’)]*\s+(?:See(?: also)?,? (?:e\.g\., )?)?"
                          r"(?!In |But |Cf|Contrast|Compare|Under |As )[A-Z][^;:()]{2,120}?,\s*$")


def lines(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def replaced(cases):
    """Appeals Court cases that the Supreme Judicial Court may have decided again, judging by the name."""
    later = defaultdict(list)
    for c in cases.values():
        if "App. Ct." not in c["citation"]:
            later[c["name"].lower()].append(int(c["date"][:4]))
    return {i for i, c in cases.items() if "App. Ct." in c["citation"]
            and any(0 <= y - int(c["date"][:4]) <= 3 for y in later[c["name"].lower()])}


def candidates(corpus, most, used):
    cases = {c["id"]: c for c in lines(corpus / "cases.jsonl")}
    citations = [c for c in lines(corpus / "citations.jsonl") if c["in_corpus"]]
    cited_by = defaultdict(set)
    for c in citations:
        for to in c["in_corpus"]:
            cited_by[to].add(c["from"])
    texts, gone = {}, replaced(cases)
    for c in citations:
        source, to = c["from"], c["in_corpus"][0]
        if (len(c["in_corpus"]) > 1 or len(cited_by[to]) > most or not c["pin_cites"] or c["opinion"] != 0
                or to in used or to in gone or cases[source]["name"] == cases[to]["name"]):
            continue
        if source not in texts:
            texts[source] = (corpus / "text" / f"{source}.txt").read_text(encoding="utf-8")
        text = texts[source]
        for pin in (p for p in c["pin_cites"] if p.get("page")):
            for m in re.finditer(rf"(?<!\d){re.escape(c['cite'])},\s*{re.escape(str(pin['page']))}", text):
                start = text.rfind("\n", 0, m.start()) + 1
                if "S.C." in text[m.end():m.end() + 60]:
                    continue  # there is a later decision in the same case
                if STANDS_ALONE.search(text[start:m.start()]) and m.start() - start > 100:
                    end = text.find("\n", m.end())
                    yield {"source": source, "to": to, "page": pin["page"], "cited_by": len(cited_by[to]),
                           "before": text[max(start, m.start() - 700):m.end()],
                           "after": text[m.end():min(m.end() + 250, end if end > 0 else len(text))],
                           "source_name": cases[source]["name"], "to_name": cases[to]["name"]}
                    break


def sample(corpus, most, seed):
    """The candidates in random order, using each opinion once, on either side, and how many qualify."""
    used = {json.loads(line).get("source_case") for line in (HERE / "propositions.jsonl").read_text().splitlines()}
    found = sorted(candidates(corpus, most, used), key=lambda c: (c["source"], c["to"], c["page"], c["before"]))
    random.Random(seed).shuffle(found)
    seen, chosen = set(), []
    for c in found:
        if c["source"] not in seen and c["to"] not in seen:
            seen |= {c["source"], c["to"]}
            chosen.append(c)
    return chosen, len(found)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--corpus", type=Path, default=CORPUS)
    ap.add_argument("--count", type=int, default=150)
    ap.add_argument("--most", type=int, default=3, help="most opinions in the corpus that may cite the case (default 3)")
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()
    chosen, qualify = sample(args.corpus, args.most, args.seed)
    for n, c in enumerate(chosen[:args.count], 1):
        print(f"## {n}. {c['to']} at {c['page']} ({c['to_name']}), cited by {c['cited_by']}\n"
              f"In {c['source']} ({c['source_name']}):\n\n{c['before']}>>>{c['after']}\n")
    print(f"{min(args.count, len(chosen))} shown, from {qualify} that qualify.")


if __name__ == "__main__":
    main()
