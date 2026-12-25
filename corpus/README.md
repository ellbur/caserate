# Test corpus

| Folder | Cases | Words | Contents |
|---|---|---|---|
| `mass/` | 9,921 | 33.4 million | Both Massachusetts appellate courts, 1996 to September 2017: 4,580 opinions of the Supreme Judicial Court (volumes 422-477 of the *Massachusetts Reports*) and 5,341 of the Appeals Court (volumes 40-90 of the *Massachusetts Appeals Court Reports*) |
| `mass-sjc/` | 1,047 | 5.2 million | The first, smaller corpus: the Supreme Judicial Court only, April 2012 to September 2017 (volumes 462-477) |

Every case in `mass-sjc/` is also in `mass/`, with the same id and the same text. Its lines in
`citations.jsonl` differ, because more of the cases it cites are in the larger corpus.

Nothing in those volumes was left out except 40 entries that only list the appeals the
Supreme Judicial Court agreed or declined to hear, and contain no opinion.

The source is Harvard's [Caselaw Access Project](https://case.law), which scanned the printed
reporters and publishes the result for bulk download.

## Files

| File | Contents |
|---|---|
| `text/<id>.txt` | The full opinions, with a short header naming the case. Footnotes follow each opinion as `[Footnote n]`. |
| `cases.jsonl` | One line per case: citation, name, date, page and opinion offsets, and `head_matter`. |
| `citations.jsonl` | One line per authority an opinion cites, with pin cites and parentheticals. `in_corpus` lists the ids of cited cases that are in this corpus. |
| `manifest.json` | Totals, and the hash of each source volume. |

`pages` in `cases.jsonl` lists `[offset, page]` pairs. Each page number applies from that character
offset in the text file until the next pair. Page breaks and footnote markers are not in the text itself, so they
cannot split a quotation.

## Things to know when using it

- **Use `id`, not the citation, to identify a case.** In `mass/`, 148 citations are shared by two or more short opinions
  that start on the same page (12 in `mass-sjc/`).
- **`head_matter` is not in the text files.** It includes headnotes written by the court's reporter, which
  summarize the holdings and are not part of the opinion. `citations.jsonl` leaves out
  citations that appear only there.
- **The text is scanned.** A few words are misread, such as "ffomes" for "Homes".
- **The corpus is a frozen slice of law.** It does not say whether a case was later overruled. `mass/` can hold both an
  Appeals Court decision and the Supreme Judicial Court's later decision in the same case, which replaces it.
- Page offsets are slightly out of order in 119 cases, where the scan's layout is irregular (13 in `mass-sjc/`).
- Five cases have only a year for their date, as in the source.
- A few page numbers have letters, such as `552a`, as printed.

## Rebuilding or enlarging

    python3 corpus/fetch.py --volumes mass/422-477 mass-app-ct/40-90 --out corpus/mass
    python3 corpus/fetch.py --volumes mass/462-477 --out corpus/mass-sjc

The script needs only Python's standard library. The first run downloads about 200 MB, and later runs take
seconds. Earlier volumes add older cases from the same courts. The source has nothing newer
than these volumes for either court, so later cases would need another source. Use a new `--out` folder for a
different corpus, so that these stay frozen.
