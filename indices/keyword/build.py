#!/usr/bin/env python3
"""Build the keyword index of a corpus as a SQLite FTS5 database.

    python3 indices/keyword/build.py [--corpus corpus/mass] [--out indices/keyword/index.db]

One row per case: its name and the text of its opinions. Headnotes, citation
data and the labels our corpus adds to the text files are not indexed.
"""
import argparse, json, os, re, sqlite3, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "corpus"))
from cases import CORPUS
FOOTNOTE = re.compile(r"(?m)^\[Footnote ([^\]\n]+)\]")

SCHEMA = """
CREATE TABLE cases(rowid INTEGER PRIMARY KEY, id TEXT UNIQUE, name TEXT, citation TEXT,
                   date TEXT, pages TEXT, sections TEXT);
CREATE TABLE about(corpus TEXT);
CREATE VIRTUAL TABLE fts USING fts5(name, text, tokenize = 'unicode61 remove_diacritics 2');
"""


def index_text(text, opinions):
    """Blank out everything that is not the court's words, keeping every offset.

    Returns the text and its sections, [offset, label] pairs that say which
    opinion or footnote each stretch belongs to.
    """
    out, sections = re.sub(r"[^\n]", " ", text), []
    for op in opinions:
        start, end = op["start"], op["end"]
        body = text[start:end]
        kind = op["type"].replace("-", " ")
        sections.append([start, kind])
        for m in FOOTNOTE.finditer(body):
            sections.append([start + m.start(), f"{kind}, footnote {m[1]}"])
        body = FOOTNOTE.sub(lambda m: " " * len(m[0]), body)
        out = out[:start] + body + out[end:]
    return out, sections


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--corpus", type=Path, default=CORPUS)
    ap.add_argument("--out", type=Path, default=Path(__file__).with_name("index.db"))
    args = ap.parse_args()

    # Build beside the old index and swap it in, so a failed build leaves no half-made one.
    tmp = args.out.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    db.executescript(SCHEMA)
    count = 0
    with open(args.corpus / "cases.jsonl", encoding="utf-8") as f:
        for count, case in enumerate(map(json.loads, f), 1):
            raw = (args.corpus / "text" / f"{case['id']}.txt").read_text(encoding="utf-8")
            text, sections = index_text(raw, case["opinions"])
            db.execute("INSERT INTO cases VALUES (?,?,?,?,?,?,?)",
                       (count, case["id"], case["name"], case["citation"], case["date"],
                        json.dumps(case["pages"]), json.dumps(sections)))
            db.execute("INSERT INTO fts(rowid, name, text) VALUES (?,?,?)", (count, case["name"], text))
    db.execute("INSERT INTO about VALUES (?)", (args.corpus.resolve().name,))
    db.execute("INSERT INTO fts(fts) VALUES ('optimize')")
    db.commit()
    db.execute("VACUUM")
    db.close()
    os.replace(tmp, args.out)
    print(f"Indexed {count} cases into {args.out} ({args.out.stat().st_size / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
