#!/usr/bin/env python3
"""Check the index against a slow, separate search of the corpus files.

    python3 indices/keyword/test.py [--corpus corpus/mass] [--queries 400] [--seed 1]

Needs numpy. Makes random queries from the corpus's own words, works out the right answer by
scanning every opinion, and compares the full set of matching cases.
"""
import argparse, json, multiprocessing, os, random, re, sqlite3, unicodedata
from pathlib import Path

import numpy as np

import search
from cases import CORPUS


def tokens(text):
    text = "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))
    return [t.lower() for t in re.findall(r"[^\W_]+", text)]


class Docs:
    """Every word of the corpus as one long array of word numbers, and where each case begins in it."""

    def __init__(self, corpus):
        numbers, words, self.ids, starts = {}, [], [], [0]
        for line in open(corpus / "cases.jsonl", encoding="utf-8"):
            case = json.loads(line)
            raw = (corpus / "text" / f"{case['id']}.txt").read_text(encoding="utf-8")
            body = "\n".join(raw[o["start"]:o["end"]] for o in case["opinions"])
            found = tokens(re.sub(r"(?m)^\[Footnote [^\]\n]+\]", "", body))
            words.append(np.array([numbers.setdefault(w, len(numbers)) for w in found], np.int32))
            self.ids.append(case["id"])
            starts.append(starts[-1] + len(found))
        self.words, self.starts = np.concatenate(words), np.array(starts)
        self.vocabulary, self.numbers = list(numbers), numbers

    def text(self, i, n):
        return [self.vocabulary[w] for w in self.words[i:i + n]]

    def doc(self, places):
        return np.searchsorted(self.starts, places, side="right") - 1

    def spans(self, term):
        """Where a term (list of words; the last may end in *) occurs: positions of its first word."""
        if term[-1].endswith("*"):
            wanted = [n for w, n in self.numbers.items() if w.startswith(term[-1][:-1])]
            return np.flatnonzero(np.isin(self.words, wanted))
        at = np.flatnonzero(self.words == self.numbers[term[0]])
        ends = self.starts[self.doc(at) + 1]
        for k, word in enumerate(term[1:], 1):
            keep = at + k < ends
            at, ends = at[keep], ends[keep]
            keep = self.words[at + k] == self.numbers[word]
            at, ends = at[keep], ends[keep]
        return at

    def having(self, term):
        return set(self.doc(self.spans(term)).tolist())

    def near(self, a, b, distance):
        """Cases where a and b have at most `distance` words between them."""
        first, second = self.spans(a), self.spans(b)
        doc = self.doc(first)
        low = np.maximum(first - distance - len(b), self.starts[doc])
        high = np.minimum(first + distance + len(a), self.starts[doc + 1] - 1)
        found = np.searchsorted(second, low, side="left") < np.searchsorted(second, high, side="right")
        return set(doc[found].tolist())


def unmarked(text):
    """Take the page markers back out of an excerpt."""
    return re.sub(r" \[\*\w+\](?=\s|$)|\[\*\w+\] ", "", text)


def written(term):
    return term[0] if term[0].endswith("*") else '"' + " ".join(term) + '"'


def random_term(rng, docs, doc):
    i = rng.randrange(docs.starts[doc], docs.starts[doc + 1] - 4)
    word, kind = docs.text(i, 1)[0], rng.random()
    if kind < 0.2 and len(word) > 4 and word.isascii():
        return [word[:rng.randint(4, len(word))] + "*"]
    return docs.text(i, rng.randint(2, 4) if kind < 0.5 else 1)


def random_query(rng, docs):
    """Return a query and the cases it should find."""
    doc = rng.choice([d for d in range(len(docs.ids)) if docs.starts[d + 1] - docs.starts[d] > 4])
    a, b, c = (random_term(rng, docs, doc) for _ in range(3))
    A, B, C = map(written, (a, b, c))
    has = docs.having
    d = rng.choice([0, 1, 3, 5, 10, 25, 100])
    query, answer = rng.choice([
        (A, lambda: has(a)),
        (f"{A} {B}", lambda: has(a) & has(b)),
        (f"{A} OR {B} AND {C}", lambda: has(a) | (has(b) & has(c))),
        (f"({A} OR {B}) AND {C}", lambda: (has(a) | has(b)) & has(c)),
        (f"{A} NOT {B}", lambda: has(a) - has(b)),
        (f"{A} AND {B} NOT {C}", lambda: (has(a) & has(b)) - has(c)),
        (f"NEAR({A} {B}, {d})", lambda: docs.near(a, b, d)),
        (f"NEAR({A} {B}, {d}) NOT {C}", lambda: docs.near(a, b, d) - has(c)),
    ])
    return query, {docs.ids[i] for i in answer()}


def check(docs, corpus, index, queries, seed):
    """Run some random queries; return the number with matches and a list of failures."""
    rng, db = random.Random(seed), sqlite3.connect(index)
    matched, failures = 0, []
    for _ in range(queries):
        query, want = random_query(rng, docs)
        # Case names are indexed too, but the scan here covers only the opinions.
        full = f"text : ({query})"
        total, page = search.search(db, full, limit=5, context=rng.choice([0, 5, 25, 200]))
        got = {r[0] for r in db.execute(
            "SELECT id FROM cases JOIN fts ON fts.rowid = cases.rowid WHERE fts MATCH ?", (full,))}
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
    ap.add_argument("--corpus", type=Path, default=CORPUS)
    ap.add_argument("--index", type=Path, default=Path(__file__).with_name("index.db"))
    ap.add_argument("--queries", type=int, default=400)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--jobs", type=int, default=min(8, max(1, (os.cpu_count() or 1) // 2)))
    args = ap.parse_args()
    docs = Docs(args.corpus)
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
