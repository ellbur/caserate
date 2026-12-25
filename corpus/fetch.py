#!/usr/bin/env python3
"""Download reporter volumes from Harvard's Caselaw Access Project and build a corpus.

    python3 corpus/fetch.py --volumes mass/422-477 mass-app-ct/40-90 --out corpus/mass

Standard library only. Zips are cached in corpus/.cache (not committed); their
hashes are written to <out>/manifest.json, and later builds of the same corpus
stop if a downloaded volume no longer matches. See corpus/README.md for the output format.
"""
import argparse, hashlib, io, json, re, shutil, sys, time, urllib.request, zipfile
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path

BASE = "https://static.case.law"
CACHE = Path(__file__).resolve().parent / ".cache"
BLOCKS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "li", "tr", "pre"}


class CaseHTML(HTMLParser):
    """Splits a case into head-matter paragraphs and opinions.

    Star-page labels and footnote markers are taken out of the running text, so
    they never split a word or a quotation. Page breaks are kept as offsets.
    """

    def __init__(self, first_page, printed):
        super().__init__(convert_charrefs=True)
        self.first_page, self.first_scan = int(first_page), None
        self.printed = printed  # scan number -> printed page, where the source says so
        self.head, self.opinions = [], []
        self.target = None      # paragraph list currently being filled
        self.buf, self.breaks = "", []
        self.pclass = None
        self.skip = None        # tag whose contents are being dropped
        self.note = None        # footnote label waiting for its first paragraph

    def flush(self):
        # Collapse whitespace while carrying page-break offsets along.
        out, marks, pending, last = [], [], sorted(self.breaks), 0
        for i, ch in enumerate(self.buf + "\0"):
            while pending and pending[0][0] <= i:
                marks.append([len(out), pending.pop(0)[1]])
            if ch == "\0":
                break
            if ch.isspace():
                if out and out[-1] != " ":
                    out.append(" ")
            else:
                out.append(ch)
        text = "".join(out).rstrip()
        if (text or marks) and self.target is not None:
            if text and self.note:
                if self.bracketed and text.startswith(self.note):
                    cut = len(self.note) + (text[len(self.note):len(self.note) + 1] == " ")
                    text, marks = text[cut:], [[max(o - cut, 0), p] for o, p in marks]
                prefix = f"[Footnote {self.note}] "
                text, marks = prefix + text, [[o + len(prefix), p] for o, p in marks]
                self.note = None
            self.target.append({"class": self.pclass, "text": text,
                                "breaks": [[min(o, len(text)), p] for o, p in marks]})
        self.buf, self.breaks, self.pclass = "", [], None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = (a.get("class") or "").split()
        if tag == "section" and "head-matter" in cls:
            self.flush(); self.target = self.head
        elif tag == "article":
            self.flush()
            self.opinions.append({"type": a.get("data-type"), "paras": []})
            self.target = self.opinions[-1]["paras"]
        elif tag == "aside":
            self.flush(); self.note = a.get("data-label") or "?"
            self.bracketed = self.note.startswith("[")  # OCR quirk: "[18]", number repeated in text
            self.note = self.note.strip("[]")
        elif tag in BLOCKS:
            self.flush(); self.pclass = cls[0] if cls else None
            if m := re.match(r'\[\["[^"]*",\s*(\d+)', a.get("data-blocks") or ""):
                # The scanned page a paragraph starts on gives its printed page.
                # Footnotes need this: they follow the opinion but sit on earlier pages.
                scan = int(m[1])
                if self.first_scan is None:
                    self.first_scan = scan
                self.breaks.append((0, self.printed.get(scan) or str(self.first_page + scan - self.first_scan)))
        elif tag in ("br", "td", "th"):
            self.buf += " "
        elif tag == "a" and "page-label" in cls:
            self.breaks.append((len(self.buf), a.get("data-label"))); self.skip = "a"
        elif tag == "a" and "footnotemark" in cls:
            self.skip = "a"
        elif tag == "a" and self.note and re.match(r"#ref_footnote", a.get("href") or ""):
            self.skip = "a"

    def handle_endtag(self, tag):
        if tag == self.skip:
            self.skip = None
        elif tag in BLOCKS or tag in ("aside", "article", "section"):
            self.flush()

    def handle_data(self, data):
        if not self.skip:
            self.buf += data


def printed_pages(html):
    """Map scan numbers to printed pages, using paragraphs that run across page breaks."""
    printed = {}
    for m in re.finditer(r"<(p|h\d|blockquote)\b[^>]*data-blocks='([^']*)'[^>]*>(.*?)</\1>", html, re.S):
        scans = list(dict.fromkeys(int(n) for n in re.findall(r'\["[^"]*",\s*(\d+)', m[2])))
        labels = re.findall(r'data-label="([^"]+)"[^>]*class="page-label"', m[3])
        if len(labels) == len(scans) - 1:
            printed.update((n, l) for n, l in zip(scans[1:], labels) if l != "?")
    return printed


def volume_zip(reporter, vol, expected=None):
    path = CACHE / f"{reporter}-{vol}.zip"
    if not path.exists():
        CACHE.mkdir(exist_ok=True)
        req = urllib.request.Request(f"{BASE}/{reporter}/{vol}.zip",
                                     headers={"User-Agent": "caselaw-corpus-builder/1.0"})
        with urllib.request.urlopen(req, timeout=120) as r:
            data = r.read()
        tmp = path.with_suffix(".part"); tmp.write_bytes(data); tmp.rename(path)
        time.sleep(1)
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    if expected and sha != expected:
        sys.exit(f"{path.name}: sha256 {sha} does not match the manifest ({expected})")
    return data, sha


def squash(s):
    return re.sub(r"\s+", "", s)


def bracketed_only(op, source_text):
    """True if the only difference is the repeated footnote number removed above."""
    ours = squash("".join(x["text"] for x in op["paras"]))
    src = squash(source_text)
    for label in re.findall(r"\[Footnote([^\]]*)\]", ours):
        a, b = ours.split(f"[Footnote{label}]", 1)
        ours = a + (label if src[len(a):].startswith(label + b[:20]) else "") + b
    return ours == src


def build_case(reporter, vol, meta, html, warnings):
    cid = f"{reporter}-{vol}-{meta['file_name']}"
    p = CaseHTML(meta["first_page"], printed_pages(html)); p.feed(html); p.close(); p.flush()
    cite = next((c["cite"] for c in meta["citations"] if c["type"] == "official"),
                meta["citations"][0]["cite"])
    text = f"{meta['name_abbreviation']}\n{cite} ({meta['decision_date'][:4]})\n{meta['court']['name']}\nDecided {meta['decision_date']}\n"
    opinions, pages = [], [[0, meta["first_page"]]]  # [offset, page starting there]
    for want, op in zip(meta["casebody"]["opinions"], p.opinions):
        text += f"\n[{(op['type'] or 'opinion').upper()}{' - ' + want['author'] if want['author'] else ''}]\n"
        start = len(text) + 1
        for para in op["paras"]:
            text += "\n"
            for o, pg in para["breaks"]:
                if pg == "?":  # unreadable page number in the scan: count on from the last page
                    pg = str(int(pages[-1][1]) + 1)
                if pages[-1][1] != pg:
                    pages.append([len(text) + o, pg])
            text += para["text"] + "\n"
        opinions.append({"type": op["type"], "author": want["author"], "start": start, "end": len(text)})
        ours = squash("".join(re.sub(r"^\[Footnote [^\]]*\] ", "", x["text"]) for x in op["paras"]))
        if ours != re.sub(r"\s+", "", want["text"]) and not bracketed_only(op, want["text"]):
            warnings.append(f"{cid}: {op['type']} text differs from the source's plain text "
                            f"({len(ours)} vs {len(squash(want['text']))} characters)")
    if len(p.opinions) != len(meta["casebody"]["opinions"]):
        warnings.append(f"{cid}: opinion count differs from the source JSON")
    record = {
        "id": cid,
        "citation": cite,
        "name": meta["name_abbreviation"],
        "full_name": meta["name"],
        "date": meta["decision_date"],
        "court": meta["court"]["name"],
        "first_page": meta["first_page"],
        "last_page": meta["last_page"] if meta["last_page"] != "?" else max((pg for _, pg in pages), key=int),
        "words": sum(len(text[o["start"]:o["end"]].split()) for o in opinions),
        "ocr_confidence": meta["analysis"].get("ocr_confidence"),
        "other_citations": [c["cite"] for c in meta["citations"] if c["cite"] != cite],
        "source": f"{BASE}/{reporter}/{vol}/cases/{meta['file_name']}.json",
        "opinions": opinions,
        "pages": pages,
        "head_matter": [{"kind": x["class"], "text": x["text"]} for x in p.head if x["text"]],
    }
    return record, text


def build_volume(reporter, vol, expected):
    data, sha = volume_zip(reporter, vol, expected)
    cases, warnings, listed = [], [], 0
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for name in sorted(n for n in z.namelist() if re.fullmatch(r"json/[\w-]+\.json", n)):
            meta = json.loads(z.read(name))
            html = z.read(f"html/{meta['file_name']}.html").decode()
            # A few volumes print lists of appeals the court agreed or declined to hear.
            # The source files them as cases, but they hold no opinion.
            if re.match(r"\s*Further appellate review (granted|denied):", meta["casebody"]["opinions"][0]["text"]):
                listed += 1
                continue
            rec, text = build_case(reporter, vol, meta, html, warnings)
            cases.append((rec, text, meta["cites_to"]))
    return sha, cases, warnings, listed


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--volumes", required=True, nargs="+", metavar="REPORTER/VOLUMES",
                    help="reporter slugs as listed on static.case.law, e.g. mass/462-477 mass-app-ct/90")
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    vols = []
    for spec in args.volumes:
        reporter, _, numbers = spec.partition("/")
        for part in numbers.split(","):
            a, _, b = part.partition("-")
            vols += [(reporter, v) for v in range(int(a), int(b or a) + 1)]

    manifest_path = args.out / "manifest.json"
    known = json.loads(manifest_path.read_text())["zip_sha256"] if manifest_path.exists() else {}
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(lambda v: volume_zip(*v) and None, vols))
    print(f"{len(vols)} volumes downloaded", file=sys.stderr)
    hashes, cases, warnings, skipped = {}, [], [], 0
    with ProcessPoolExecutor(6) as pool:
        built = pool.map(build_volume, *zip(*vols), [known.get(f"{r}/{v}") for r, v in vols])
        for (reporter, vol), (sha, more, warned, listed) in zip(vols, built):
            hashes[f"{reporter}/{vol}"] = sha
            cases += more
            warnings += warned
            skipped += listed

    ids = {rec["id"] for rec, _, _ in cases}
    assert len(ids) == len(cases), "duplicate case ids"
    text_dir = args.out / "text"
    if text_dir.exists():
        shutil.rmtree(text_dir)
    text_dir.mkdir(parents=True)
    inside = 0
    with open(args.out / "cases.jsonl", "w") as fc, open(args.out / "citations.jsonl", "w") as fe:
        for rec, text, cites_to in cases:
            (text_dir / f"{rec['id']}.txt").write_text(text)
            fc.write(json.dumps(rec, ensure_ascii=False) + "\n")
            for c in cites_to:
                if c.get("opinion_index", 0) < 0:
                    continue  # cited only in the reporter's headnotes
                to = [i for i in (q.strip("/").replace("/", "-") for q in c.get("case_paths", [])) if i in ids]
                inside += bool(to)
                fe.write(json.dumps({"from": rec["id"], "cite": c["cite"], "year": c.get("year"),
                                     "opinion": c.get("opinion_index"), "times": c.get("weight", 1),
                                     "in_corpus": to, "pin_cites": c.get("pin_cites", [])},
                                    ensure_ascii=False) + "\n")
    dates = sorted(r["date"] for r, _, _ in cases)
    manifest_path.write_text(json.dumps({
        "source": BASE, "volumes": args.volumes, "cases": len(cases),
        "review_lists_skipped": skipped,
        "words": sum(r["words"] for r, _, _ in cases), "earliest": dates[0], "latest": dates[-1],
        "citations_to_cases_in_corpus": inside, "zip_sha256": hashes}, indent=2) + "\n")
    for w in warnings:
        print("warning:", w, file=sys.stderr)
    print(f"{len(cases)} cases, {len(warnings)} warnings", file=sys.stderr)


if __name__ == "__main__":
    main()
