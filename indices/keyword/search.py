#!/usr/bin/env python3
"""Search the case corpus by keyword.

    python3 indices/keyword/search.py 'NEAR("reasonable suspicion" flight, 15) AND stop*'
"""
import argparse, json, math, re, sqlite3, sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "corpus"))
from cases import CORPUS, label, paginate
from passages import passages

SYNTAX = """\
query syntax (put the whole query in single quotes for the shell):
  search warrant            both words, anywhere in the case (AND is implied)
  "search warrant"          exact phrase
  negligen*                 any word starting with negligen
  a AND b, a OR b, a NOT b  operators must be CAPITALS; use ( ) to group
  NEAR(a b, 10)             a and b within 10 words of each other, in either order.
                            Takes words, phrases and prefixes: NEAR("due process" notice*, 8).
                            It cannot contain OR; write NEAR(a b, 5) OR NEAR(a c, 5)
  name:dotson               word in the case name only

Everything you list must be found in the same case, so each word you add finds fewer
cases, and a long query often finds none. Start with two or three words that an opinion
on the point could hardly avoid, look at the results, and then narrow:
  flight "reasonable suspicion"                    start broad
  NEAR(flight "reasonable suspicion", 25)          then ask for them close together
Courts word things differently. List the alternatives with OR, and use * for endings:
  (flight OR fled OR flee*) AND "reasonable suspicion"
Write AND next to a parenthesis: a AND (b OR c). Without it the query is an error.

Words match exactly as spelled, ignoring case, so use * to catch other endings:
"warrant" does not match "warrants". NOT binds tightest, then AND, then OR.
Put anything with punctuation in double quotes: "G. L. c. 272", "so-called", "§ 53".
AND and NOT look at the whole case, so prefer NEAR or a phrase when words should
appear together. Results are ranked by relevance (BM25), best first.

In the passages, "p. 96" is the page a passage starts on, and [*97] marks where
page 97 begins. The marker is not part of the opinion. The code in brackets after each case is its case ID.
"""
MARK, END = "\x01", "\x02"
STRONG = 0.8  # share of the best passage's score that another passage of the case needs


def clean(query):
    """Undo typographic quotes, which are easy to copy out of an opinion."""
    return re.sub("[“”]", '"', query)


def warnings(query):
    bare = re.sub(r'"[^"]*"', " ", query)
    for word in sorted(set(re.findall(r"\b(?:and|or|not|near)\b", bare))):
        yield f"'{word}' was searched for as an ordinary word. The operator is {word.upper()}."


def hits(marked):
    """Turn highlight() output into (start, end, matched words) in the original text."""
    found, removed = [], 0
    for m in re.finditer(f"{MARK}([^{END}]*){END}", marked):
        start = m.start() - removed
        found.append((start, start + len(m[1]), m[1].lower()))
        removed += 2
    return found


def excerpts(text, sections, found, limit):
    """Pick the passages of a case that contain the most, and the rarest, matches. Best first."""
    counts = Counter(words for _, _, words in found)
    weight = {w: math.log(1 + len(found) / n) for w, n in counts.items()}
    scored, i = [], 0
    for start, end, section in passages(text, sections):
        inside = []
        while i < len(found) and found[i][0] < end:
            inside.append(found[i][2])
            i += 1
        if inside:
            scored.append((sum(weight[w] for w in set(inside)) + 0.01 * len(inside), start, end, section))
    scored.sort(key=lambda s: (-s[0], s[1]))
    # Extra passages are shown only if they are strong in their own right.
    return [s[1:] for s in scored[:limit] if s[0] >= STRONG * scored[0][0]]


def search(db, query, limit=10, offset=0, shown=3):
    """Return (number of matching cases, one page of results)."""
    query = clean(query)
    total = db.execute("SELECT count(*) FROM fts WHERE fts MATCH ?", (query,)).fetchone()[0]
    # Choose the page of results first: highlighting reads the whole case.
    rows = db.execute(
        "SELECT rowid, rank FROM fts WHERE fts MATCH ? ORDER BY rank, rowid LIMIT ? OFFSET ?",
        (query, limit, offset)).fetchall()
    results = []
    for position, (rowid, rank) in enumerate(rows, offset + 1):
        cid, name, citation, date, pages, sections = db.execute(
            "SELECT id, name, citation, date, pages, sections FROM cases WHERE rowid = ?",
            (rowid,)).fetchone()
        marked, text = db.execute(
            "SELECT highlight(fts, 1, ?, ?), text FROM fts WHERE fts MATCH ? AND rowid = ?",
            (MARK, END, query, rowid)).fetchone()
        pages, sections = json.loads(pages), json.loads(sections)
        results.append({
            "rank": position, "id": cid, "name": name, "citation": citation, "date": date,
            "score": round(-rank, 3),
            "passages": [{"page": label(pages, start), "section": section, "text": paginate(text[start:end], pages, start)}
                         for start, end, section in excerpts(text, sections, hits(marked), shown)]})
    return total, results


def main():
    ap = argparse.ArgumentParser(description="Search the case corpus by keyword.", epilog=SYNTAX,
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
    if not args.index.exists():
        sys.exit(f"No index at {args.index}. Build it with: python3 indices/keyword/build.py")

    db = sqlite3.connect(f"{args.index.resolve().as_uri()}?mode=ro", uri=True)
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'about'").fetchone() or \
            db.execute("SELECT corpus FROM about").fetchone()[0] != CORPUS.name:
        sys.exit(f"{args.index} is not an index of corpus/{CORPUS.name}. Rebuild it with: python3 indices/keyword/build.py")
    try:
        total, results = search(db, args.query, args.limit, args.offset, args.passages)
    except sqlite3.OperationalError as e:
        print(f"Could not run that query: {e}\n\n{SYNTAX}", file=sys.stderr)
        sys.exit(2)

    for note in warnings(clean(args.query)):
        print(f"Note: {note}", file=sys.stderr)
    if args.json:
        print(json.dumps({"total": total, "results": results}, ensure_ascii=False, indent=1))
        return
    if not total:
        print("Note: every word, phrase and NEAR group has to be found in the same case. Take some out, "
              "or give alternatives with OR and endings with *.", file=sys.stderr)
    shown = f", showing {results[0]['rank']}-{results[-1]['rank']}" if results else ""
    print(f"{total} matching case{'' if total == 1 else 's'}{shown}")
    for r in results:
        print(f"\n{r['rank']}. {r['name']}, {r['citation']} ({r['date'][:4]})  [{r['id']}]")
        for p in r["passages"]:
            section = "" if p["section"] == "majority" else f" ({p['section'].removeprefix('majority, ')})"
            print(f"   p. {p['page']}{section}: " + p["text"].replace("\n", "\n      "))
    if results and results[-1]["rank"] < total:
        print(f"\n{total - results[-1]['rank']} more. For the next page, add: --offset {results[-1]['rank']}")


if __name__ == "__main__":
    main()
