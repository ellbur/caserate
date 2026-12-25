# Test corpus

`mass-sjc/` holds every case in volumes 462-477 of the *Massachusetts Reports*: 1,047 opinions of
the Massachusetts Supreme Judicial Court, decided April 2012 to September 2017, about 5.2 million words.
Nothing in those volumes was left out.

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

- **Use `id`, not the citation, to identify a case.** 12 citations are shared by two or more short opinions
  that start on the same page.
- **`head_matter` is not in the text files.** It includes headnotes written by the court's reporter, which
  summarize the holdings and are not part of the opinion. `citations.jsonl` leaves out
  citations that appear only there.
- **The text is scanned.** A few words are misread, such as "ffomes" for "Homes".
- **The corpus is a frozen slice of law.** It does not say whether a case was later overruled.
- Page offsets are slightly out of order in 13 cases, where the scan's layout is irregular.
- `mass-474-1037-01` has only a year for its date, as in the source.

## Rebuilding or enlarging

    python3 corpus/fetch.py --reporter mass --volumes 462-477 --out corpus/mass-sjc

The script needs only Python's standard library. Earlier volumes add older cases from the same court;
`--reporter mass-app-ct` gives the Massachusetts Appeals Court. The source's newest *Massachusetts Reports* volume is
477, so later cases would need another source. Use a new `--out` folder for a different corpus, so that this
one stays frozen.
