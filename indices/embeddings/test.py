#!/usr/bin/env python3
"""Check the index against the corpus files, and measure how often it finds a known case.

    python3 indices/embeddings/test.py [--quality]

The first part embeds 20 passages again. --quality embeds the short descriptions that opinions
give of the cases they cite, and looks for the cited case. It takes about a minute.
"""
import argparse, json, random
from concurrent.futures import ThreadPoolExecutor
from itertools import groupby
from pathlib import Path

import numpy as np

import build, embed, search

SAMPLE = 600


def check_text(db, corpus):
    """Passages must be verbatim, in place, and together cover every word the keyword index covers."""
    index_text, count = build.keyword_build().index_text, 0
    stored = groupby(db.execute("SELECT case_id, start, text FROM passages ORDER BY n"), key=lambda row: row[0])
    for case in map(json.loads, open(corpus / "cases.jsonl", encoding="utf-8")):
        raw = (corpus / "text" / f"{case['id']}.txt").read_text(encoding="utf-8")
        # Reading each case's passages by its id would scan the whole table every time.
        found_id, group = next(stored)
        assert found_id == case["id"]
        rows = sorted((start, text) for _, start, text in group)
        assert all(raw[start:start + len(text)] == text for start, text in rows), case["id"]
        everything = index_text(raw, case["opinions"])[0]
        assert "".join("".join(t.split()) for _, t in rows) == "".join(everything.split()), case["id"]
        count += len(rows)
    return count


def descriptions(corpus):
    """(description, citing case, cited case) for the citations that come with one."""
    found = []
    for c in map(json.loads, open(corpus / "citations.jsonl", encoding="utf-8")):
        for text in sorted({p["parenthetical"] for p in c["pin_cites"] if p.get("parenthetical")}):
            # Skip short ones, which are mostly names, and citations shared by several cases.
            if len(c["in_corpus"]) == 1 and c["in_corpus"][0] != c["from"] and len(text.split()) >= 6:
                found.append((text, c["from"], c["in_corpus"][0]))
    return found


def quality(case_of, vectors, queries, asked):
    """The rank of each cited case, given one row of vectors per passage and one of asked per query."""
    # Passages of a case are stored together, so each case's best score is a maximum over one stretch.
    starts = np.flatnonzero(np.concatenate([[True], case_of[1:] != case_of[:-1]]))
    place = {c: i for i, c in enumerate(case_of[starts].tolist())}
    assert len(place) == len(starts)
    with ThreadPoolExecutor(6) as pool:
        best = np.concatenate(list(pool.map(
            lambda i: np.maximum.reduceat(asked[i:i + 16] @ vectors.T, starts, axis=1), range(0, len(asked), 16))))
    ranks = []
    for row, (_, source, target) in zip(best, queries):
        # The citing case contains the description itself, so leave it out.
        row[place[source]] = -1
        ranks.append(1 + int((row > row[place[target]]).sum()))
    return np.array(ranks)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", type=Path, default=build.CORPUS)
    ap.add_argument("--index", type=Path, default=Path(__file__).resolve().with_name("index.db"))
    ap.add_argument("--quality", action="store_true")
    args = ap.parse_args()
    index = search.Index(args.index)
    count = check_text(index.db, args.corpus)
    vectors = np.concatenate([np.frombuffer(d, np.float16).reshape(-1, index.dims)
                              for d, in index.db.execute("SELECT data FROM vectors ORDER BY first")]).astype(np.float32)
    assert len(vectors) == len(index.case_of) == count
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=0.01)
    # Each passage must be its own closest match, which fails if vectors and passages are out of step.
    sample = np.random.default_rng(1).choice(count, 20, replace=False)
    inputs = [index.db.execute("SELECT name || char(10, 10) || text FROM passages JOIN cases "
                               "ON id = case_id WHERE n = ?", (int(n),)).fetchone()[0] for n in sample]
    for n, vector in zip(sample, embed.shorten(embed.embed(inputs), index.dims)):
        scores = vectors @ vector
        assert scores[n] > 0.98 and scores[n] >= scores.max() - 0.001, (n, scores[n], scores.max())
    print(f"{count} passages match the corpus and their vectors")
    if args.quality:
        queries = descriptions(args.corpus)
        queries = random.Random(1).sample(queries, min(SAMPLE, len(queries)))
        texts = [embed.QUERY + q for q, _, _ in queries]
        asked = np.concatenate([embed.embed(texts[i:i + 32]) for i in range(0, len(texts), 32)])
        ranks = quality(index.case_of, vectors, queries, embed.shorten(asked, index.dims))
        print(f"{len(queries)} descriptions: cited case first {np.mean(ranks == 1):.0%}, "
              f"in top 5 {np.mean(ranks <= 5):.0%}, in top 10 {np.mean(ranks <= 10):.0%}, "
              f"in top 50 {np.mean(ranks <= 50):.0%}")


if __name__ == "__main__":
    main()
