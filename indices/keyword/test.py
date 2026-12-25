#!/usr/bin/env python3
"""Check the index against a slow, separate search of the corpus files.

    python3 indices/keyword/test.py [--corpus corpus/mass-sjc] [--queries 400] [--seed 1]

Makes random queries from the corpus's own words, works out the right answer by
scanning every opinion, and compares the full set of matching cases.
"""
import argparse, json, multiprocessing, os, random, re, sqlite3, unicodedata
from itertools import product
from pathlib import Path

import search

ROOT = Path(__file__).resolve().parents[2]


def tokens(text):
    text = "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))
    return [t.lower() for t in re.findall(r"[^\W_]+", text)]


def load(corpus):
    docs = {}
    for line in open(corpus / "cases.jsonl", encoding="utf-8"):
        case = json.loads(line)
        raw = (corpus / "text" / f"{case['id']}.txt").read_text(encoding="utf-8")
        body = "\n".join(raw[o["start"]:o["end"]] for o in case["opinions"])
        words = tokens(re.sub(r"(?m)^\[Footnote [^\]\n]+\]", "", body))
        places = {}
        for i, w in enumerate(words):
            places.setdefault(w, []).append(i)
        docs[case["id"]] = (words, places)
    return docs


def spans(doc, term):
    """Where a term (list of words; the last may end in *) occurs, as (first, last) positions."""
    words, places = doc
    if term[-1].endswith("*"):
        starts = [i for w, ps in places.items() if w.startswith(term[-1][:-1]) for i in ps]
        return [(i, i) for i in starts]
    n = len(term)
    return [(i, i + n - 1) for i in places.get(term[0], []) if words[i:i + n] == term]


def near(doc, a, b, distance):
    return any(max(x[0], y[0]) - min(x[1], y[1]) - 1 <= distance
               for x, y in product(spans(doc, a), spans(doc, b)))


def unmarked(text):
    """Take the page markers back out of an excerpt."""
    return re.sub(r" \[\*\w+\](?=\s|$)|\[\*\w+\] ", "", text)


def written(term):
    return term[0] if term[0].endswith("*") else '"' + " ".join(term) + '"'


def random_term(rng, docs, doc):
    words = docs[doc][0]
    i = rng.randrange(len(words) - 4)
    kind = rng.random()
    if kind < 0.2 and len(words[i]) > 4 and words[i].isascii():
        return [words[i][:rng.randint(4, len(words[i]))] + "*"]
    return words[i:i + (rng.randint(2, 4) if kind < 0.5 else 1)]


def random_query(rng, docs):
    doc = rng.choice(sorted(docs))
    a, b, c = (random_term(rng, docs, doc) for _ in range(3))
    A, B, C = map(written, (a, b, c))
    has = lambda t: lambda d: bool(spans(d, t))
    ha, hb, hc = has(a), has(b), has(c)
    d = rng.choice([0, 1, 3, 5, 10, 25, 100])
    return rng.choice([
        (A, ha),
        (f"{A} {B}", lambda x: ha(x) and hb(x)),
        (f"{A} OR {B} AND {C}", lambda x: ha(x) or (hb(x) and hc(x))),
        (f"({A} OR {B}) AND {C}", lambda x: (ha(x) or hb(x)) and hc(x)),
        (f"{A} NOT {B}", lambda x: ha(x) and not hb(x)),
        (f"{A} AND {B} NOT {C}", lambda x: ha(x) and hb(x) and not hc(x)),
        (f"NEAR({A} {B}, {d})", lambda x: near(x, a, b, d)),
        (f"NEAR({A} {B}, {d}) NOT {C}", lambda x: near(x, a, b, d) and not hc(x)),
    ])


def check(docs, corpus, index, queries, seed):
    """Run some random queries; return the number with matches and a list of failures."""
    rng, db = random.Random(seed), sqlite3.connect(index)
    matched, failures = 0, []
    for _ in range(queries):
        query, matches = random_query(rng, docs)
        # Case names are indexed too, but the scan here covers only the opinions.
        full = f"text : ({query})"
        total, page = search.search(db, full, limit=5, context=rng.choice([0, 5, 25, 200]))
        got = {r[0] for r in db.execute(
            "SELECT id FROM cases JOIN fts ON fts.rowid = cases.rowid WHERE fts MATCH ?", (full,))}
        want = {d for d, doc in docs.items() if matches(doc)}
        matched += bool(want)
        problems = []
        if got != want or total != len(want):
            problems.append(f"{len(got - want)} extra, {len(want - got)} missing")
        for r in page:
            raw = (corpus / "text" / f"{r['id']}.txt").read_text(encoding="utf-8")
            if not r["passages"]:
                problems.append(f"no excerpt for {r['id']}")
            problems += [f"excerpt not in {r['id']}" for p in r["passages"] if unmarked(p["text"]) not in raw]
        if problems:
            failures.append(f"FAIL {query}: {'; '.join(problems)}")
    return matched, failures


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", type=Path, default=ROOT / "corpus/mass-sjc")
    ap.add_argument("--index", type=Path, default=Path(__file__).with_name("index.db"))
    ap.add_argument("--queries", type=int, default=400)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--jobs", type=int, default=min(8, max(1, (os.cpu_count() or 1) // 2)))
    args = ap.parse_args()
    docs = load(args.corpus)
    # Forked workers share the loaded corpus. The split is fixed, so a seed always
    # gives the same queries however many jobs run.
    chunks = [args.queries // 16 + (i < args.queries % 16) for i in range(16)]
    global work
    def work(i):
        return check(docs, args.corpus, args.index, chunks[i], args.seed * 1000 + i)
    with multiprocessing.get_context("fork").Pool(args.jobs) as pool:
        results = pool.map(work, range(16), chunksize=1)
    failures = [f for _, fs in results for f in fs]
    print(*failures, sep="\n", end="\n" if failures else "")
    print(f"{args.queries - len(failures)} of {args.queries} queries correct "
          f"({sum(m for m, _ in results)} had matches)")
    raise SystemExit(bool(failures))


if __name__ == "__main__":
    main()
