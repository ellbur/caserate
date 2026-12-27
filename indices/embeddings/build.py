#!/usr/bin/env python3
"""Build the embeddings index of a corpus.

    python3 indices/embeddings/build.py [--corpus corpus/mass] [--out indices/embeddings/index.db]

Covers the same text as the keyword index: the name of each case and its
opinions. Each opinion is cut into passages, and each passage gets a vector.
"""
import argparse, hashlib, importlib.util, json, os, sqlite3, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

import embed

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "corpus"))
from cases import CORPUS
from passages import passages
DIMS = 1024  # of 4096; finds cited cases about as well (see README) and searches faster
BATCH = 32

SCHEMA = """
CREATE TABLE cases(id TEXT PRIMARY KEY, name TEXT, citation TEXT, date TEXT, pages TEXT);
CREATE TABLE passages(n INTEGER PRIMARY KEY, case_id TEXT, start INTEGER, section TEXT, text TEXT);
CREATE TABLE vectors(first INTEGER PRIMARY KEY, data BLOB);
CREATE TABLE about(model TEXT, dims INTEGER, corpus TEXT);
"""


def keyword_build():
    """The keyword index's build script, so both indices agree on what counts as the court's words."""
    spec = importlib.util.spec_from_file_location("keyword_build", ROOT / "indices/keyword/build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_vectors(texts, cache_path):
    """Embed texts, keeping every result on disk so that an interrupted or repeated build costs nothing extra."""
    cache = sqlite3.connect(cache_path)
    cache.execute("CREATE TABLE IF NOT EXISTS vectors(key TEXT PRIMARY KEY, data BLOB)")
    keys = [hashlib.sha256(f"{embed.URL}\n{embed.MODEL}\n{t}".encode()).hexdigest() for t in texts]
    have = {k for k, in cache.execute("SELECT key FROM vectors")}
    todo = list({k: t for k, t in zip(keys, texts) if k not in have}.items())
    # Similar lengths together make for quicker batches.
    todo.sort(key=lambda kt: len(kt[1]))
    batches = [todo[i:i + BATCH] for i in range(0, len(todo), BATCH)]
    print(f"{len(texts)} passages, {len(todo)} to embed", flush=True)
    with ThreadPoolExecutor(24) as pool:
        try:
            for n, (batch, rows) in enumerate(zip(batches, pool.map(
                    lambda b: embed.embed([t for _, t in b]), batches)), 1):
                cache.executemany("INSERT INTO vectors VALUES (?,?)",
                                  [(k, r.astype(np.float16).tobytes()) for (k, _), r in zip(batch, rows)])
                cache.commit()
                if n % 100 == 0:
                    print(f"  {n * BATCH} done", flush=True)
        except BaseException:
            pool.shutdown(cancel_futures=True)
            raise
    for k in keys:
        yield np.frombuffer(cache.execute("SELECT data FROM vectors WHERE key = ?", (k,)).fetchone()[0], np.float16)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--corpus", type=Path, default=CORPUS)
    ap.add_argument("--out", type=Path, default=Path(__file__).with_name("index.db"))
    ap.add_argument("--dims", type=int, default=DIMS, help=f"numbers to keep per vector (default {DIMS})")
    args = ap.parse_args()

    tmp = args.out.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    db.executescript(SCHEMA)
    index_text = keyword_build().index_text
    inputs = []
    with open(args.corpus / "cases.jsonl", encoding="utf-8") as f:
        for case in map(json.loads, f):
            raw = (args.corpus / "text" / f"{case['id']}.txt").read_text(encoding="utf-8")
            text, sections = index_text(raw, case["opinions"])
            db.execute("INSERT INTO cases VALUES (?,?,?,?,?)", (
                case["id"], case["name"], case["citation"], case["date"], json.dumps(case["pages"])))
            for start, end, section in passages(text, sections):
                db.execute("INSERT INTO passages VALUES (?,?,?,?,?)",
                           (len(inputs), case["id"], start, section, text[start:end]))
                inputs.append(f"{case['name']}\n\n{text[start:end]}")
    block, first = [], 0
    for n, row in enumerate(load_vectors(inputs, args.out.with_name("cache.db")), 1):
        block.append(row)
        if len(block) == 4096 or n == len(inputs):
            rows = embed.shorten(np.array(block, np.float32), args.dims).astype(np.float16)
            db.execute("INSERT INTO vectors VALUES (?,?)", (first, rows.tobytes()))
            block, first = [], n
    db.execute("INSERT INTO about VALUES (?,?,?)", (embed.MODEL, args.dims, args.corpus.resolve().name))
    db.commit()
    db.close()
    os.replace(tmp, args.out)
    print(f"Indexed {len(inputs)} passages into {args.out} ({args.out.stat().st_size / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
