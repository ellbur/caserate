#!/usr/bin/env python3
"""Search the case corpus by meaning.

    python3 indices/embeddings/search.py 'flight from police is not enough by itself for reasonable suspicion'
"""
import argparse, json, sqlite3, sys
from pathlib import Path

import numpy as np

import embed

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "corpus"))
from cases import CORPUS, paginate

HELP = """\
how to write a query:
  Describe what the passage should say, in a phrase or a full sentence. A legal
  proposition or a question both work, and the words need not match the opinion's.
  AND, OR, NOT, * and quotation marks have no special meaning here.

Every search returns the closest passages in the corpus, even when none is on
point, so read them before relying on them. A passage that states the opposite of the query
can also rank high. Cases are ranked by their single closest passage. The score
(cosine similarity) is only useful for comparing results of the same query.

In the passages, "p. 96" is the page a passage starts on, and [*97] marks where
page 97 begins. The marker is not part of the opinion. The code in brackets after each case is its case ID.
"""


def pages_of(pairs, start, end):
    """The page a stretch starts on, and the page it ends on."""
    def at(offset):
        return max((p for p in pairs if p[0] <= offset), key=lambda p: p[0])[1]
    return at(start), at(end - 1)


class Index:
    def __init__(self, path):
        self.db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        about = self.db.execute("SELECT * FROM about").fetchone()
        self.dims = about[1]
        if (about[0], *about[2:]) != (embed.MODEL, CORPUS.name):
            sys.exit(f"{path} is not an index of corpus/{CORPUS.name} made with {embed.MODEL}. "
                     "Rebuild it with: python3 indices/embeddings/build.py")
        self.case_of = np.array([c for c, in self.db.execute("SELECT case_id FROM passages ORDER BY n")])

    def scores(self, vector):
        """Similarity of every passage to a query vector."""
        parts = [np.frombuffer(data, np.float16).reshape(-1, self.dims).astype(np.float32) @ vector
                 for data, in self.db.execute("SELECT data FROM vectors ORDER BY first")]
        return np.concatenate(parts)

    def search(self, vector, limit=10, offset=0, passages=3):
        scores = self.scores(vector)
        # Extra passages of a case are shown only if they are strong in their own right.
        cases, strong = {}, 3 * (offset + limit)
        for position, n in enumerate(np.argsort(-scores, kind="stable")):
            hits = cases.setdefault(self.case_of[n], [])
            if not hits or position < strong:
                hits.append(int(n))
        results = []
        for rank, (cid, hits) in enumerate(list(cases.items())[offset:offset + limit], offset + 1):
            name, citation, date, pages = self.db.execute(
                "SELECT name, citation, date, pages FROM cases WHERE id = ?", (str(cid),)).fetchone()
            shown = []
            for n in hits[:passages]:
                start, section, text = self.db.execute(
                    "SELECT start, section, text FROM passages WHERE n = ?", (n,)).fetchone()
                pairs = json.loads(pages)
                first, last = pages_of(pairs, start, start + len(text))
                shown.append({"page": first, "last_page": last, "section": section,
                              "score": round(float(scores[n]), 3), "text": paginate(text, pairs, start)})
            results.append({"rank": rank, "id": str(cid), "name": name, "citation": citation, "date": date,
                            "score": round(float(scores[hits[0]]), 3), "passages": shown})
        return results


def main():
    ap = argparse.ArgumentParser(description="Search the case corpus by meaning.", epilog=HELP,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("query")
    ap.add_argument("-n", "--limit", type=int, default=10, help="cases to show (default 10)")
    ap.add_argument("--offset", type=int, default=0, help="skip this many cases, to see the next page of results")
    ap.add_argument("--passages", type=int, default=3, help="most passages per case (default 3)")
    ap.add_argument("--json", action="store_true", help="print results as JSON")
    ap.add_argument("--index", type=Path, default=Path(__file__).resolve().with_name("index.db"),
                    help=argparse.SUPPRESS)
    args = ap.parse_args()
    if min(args.limit, args.offset, args.passages) < 0:
        ap.error("--limit, --offset and --passages cannot be negative")
    if not args.query.strip():
        ap.error("the query is empty")
    if not args.index.exists():
        sys.exit(f"No index at {args.index}. Build it with: python3 indices/embeddings/build.py")

    index = Index(args.index)
    try:
        vector = embed.embed_query(args.query, index.dims)
    except embed.EmbeddingError as e:
        sys.exit(f"Could not embed the query: {e}")
    results = index.search(vector, args.limit, args.offset, args.passages)
    total = len(set(index.case_of.tolist()))
    if args.json:
        print(json.dumps({"total": total, "results": results}, ensure_ascii=False, indent=1))
        return
    print(f"Closest of {total} cases, showing {results[0]['rank']}-{results[-1]['rank']}" if results else "No more cases")
    for r in results:
        print(f"\n{r['rank']}. {r['name']}, {r['citation']} ({r['date'][:4]})  [{r['id']}]")
        for p in r["passages"]:
            section = "" if p["section"] == "majority" else f" ({p['section'].removeprefix('majority, ')})"
            print(f"   p. {p['page']}{section}: " + p["text"].replace("\n", "\n      "))
    if results and results[-1]["rank"] < total:
        print(f"\nFor the next page, add: --offset {results[-1]['rank']}")


if __name__ == "__main__":
    main()
