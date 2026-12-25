"""Shared by the agent's commands: finding a page in a case, and marking page breaks in its text."""
import json
from pathlib import Path

# The corpus in use. After changing it, rebuild both indices; the searches refuse an index of another corpus.
CORPUS = Path(__file__).resolve().with_name("mass")


def load(case_id, corpus=CORPUS):
    """Return a case's record and its text, or None if there is no such case."""
    with open(corpus / "cases.jsonl", encoding="utf-8") as f:
        for line in f:
            if f'"{case_id}"' in line and (case := json.loads(line))["id"] == case_id:
                return case, (corpus / "text" / f"{case_id}.txt").read_text(encoding="utf-8")


def label(pairs, offset):
    """The value of the last [offset, value] pair at or before an offset."""
    before = [p for p in pairs if p[0] <= offset]
    return max(before, key=lambda p: p[0])[1] if before else None


def paginate(text, pages, start=0):
    """Insert "[*97]" where page 97 begins. `start` is where this text begins in its case.

    A break inside a word is marked after the word, so that words stay searchable.
    """
    out, done = [], 0
    for offset, page in sorted(pages, key=lambda p: p[0]):
        at = offset - start
        if not 0 < at < len(text):
            continue
        inside = not text[at - 1].isspace() and not text[at].isspace()
        while at < len(text) and text[at].isspace() != inside:
            at += 1
        if at == len(text):
            continue
        out += [text[done:at], f" [*{page}]" if inside else f"[*{page}] "]
        done = at
    return "".join(out) + text[done:]
