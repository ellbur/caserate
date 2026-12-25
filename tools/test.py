#!/usr/bin/env python3
"""Check get-case and submit-answer against every case in the corpus.

    python3 tools/test.py
"""
import importlib.util, json, os, re, subprocess, sys, tempfile
from importlib.machinery import SourceFileLoader
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "corpus"))
import cases


def command(name):
    loader = SourceFileLoader(name.replace("-", "_"), str(HERE / name))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


submit = command("submit-answer")
MARKER = re.compile(r" \[\*(\w+)\](?=\s|$)|\[\*(\w+)\] ")
count = 0
for line in open(cases.CORPUS / "cases.jsonl", encoding="utf-8"):
    case = json.loads(line)
    text = (cases.CORPUS / "text" / f"{case['id']}.txt").read_text(encoding="utf-8")
    marked = cases.paginate(text, case["pages"])
    assert MARKER.sub("", marked) == text, case["id"]
    want = [p for o, p in sorted(case["pages"], key=lambda p: p[0]) if 0 < o < len(text.rstrip())]
    assert [a or b for a, b in MARKER.findall(marked)] == want, case["id"]
    # Every page of every case can be cited.
    for _, page in case["pages"]:
        cite = f"{case['name']}, {case['citation']}, {page} ({case['date'][:4]})"
        assert submit.check(case, cite) == page, cite
    count += 1

dotson = cases.load("mass-462-0096-01")[0]
GOOD = {
    "Commonwealth v. Dotson, 462 Mass. 96, 99 (2012)": "99",
    "See Commonwealth v. Dotson, 462 Mass. 96, 99-100 (2012).": "99-100",
    "Commonwealth v. Dotson, 462 Mass. 96, 96-7 (Mass. 2012)": "96-7",
    "Commonwealth v. Dotson, 462 Mass. 96, 97 n.1, 99–101 (2012)": "97 n.1, 99–101",
    "Commonwealth v. Dotson, 462 Mass. 96, 97 & n.1 (2012)": "97 & n.1",
    "Commonwealth v. Dotson, 462 Mass. 96, 97 nn.1-2, 99 (2012)": "97 nn.1-2, 99",
}
BAD = [
    "Commonwealth v. Dotson, 462 Mass. 96 (2012)",             # no pin cite
    "Commonwealth v. Dotson, 462 Mass. 96, 102 (2012)",        # page outside the case
    "Commonwealth v. Dotson, 462 Mass. 96, 97 nn.1-2, 102 (2012)",
    "Commonwealth v. Dotson, 462 Mass. 96, 100-99 (2012)",     # backwards
    "Commonwealth v. Dotson, 462 Mass. 96, 99 (2013)",         # wrong year
    "Commonwealth v. Dotson, 462 Mass. 9, 99 (2012)",          # wrong case
    "Commonwealth v. Smith, 462 Mass. 96, 99 (2012)",          # wrong name
    "Commonwealth v. Dotson, 462 Mass. 96, 99 (2012) (text)",  # parenthetical in the citation
]
for cite, pin in GOOD.items():
    assert submit.check(dotson, cite) == pin, cite
for cite in BAD:
    try:
        submit.check(dotson, cite)
    except ValueError:
        continue
    raise AssertionError(f"accepted: {cite}")

with tempfile.TemporaryDirectory() as folder:
    def run(*args):
        return subprocess.run([HERE / args[0], *args[1:]], cwd=folder, text=True, capture_output=True,
                              env={k: v for k, v in os.environ.items() if k != "CASERATE_ANSWER"})
    assert "[*97]" in run("get-case", dotson["id"]).stdout
    assert run("get-case", "mass-1").returncode
    assert run("submit-answer", dotson["id"], BAD[0]).returncode and not os.listdir(folder)
    good = next(iter(GOOD))
    assert run("submit-answer", dotson["id"], good, "--parenthetical", "(text)").returncode == 0
    assert json.load(open(Path(folder) / "answer.json")) == {
        "case_id": dotson["id"], "citation": good, "pin_cite": "99", "parenthetical": "text"}
print(f"All checks passed, over {count} cases")
