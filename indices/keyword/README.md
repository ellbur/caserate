# Keyword index

A [SQLite FTS5](https://www.sqlite.org/fts5.html) full-text index of the corpus, with a search command.
Building and searching need only Python's standard library.

    python3 indices/keyword/build.py      # about 20 seconds; writes index.db (311 MB), which is not committed
    python3 indices/keyword/search.py 'NEAR("reasonable suspicion" flight, 15) AND stop*'
    python3 indices/keyword/search.py --help

It covers [`corpus/mass`](../../corpus), as `CORPUS` in `corpus/cases.py` says. After that changes, rebuild both indices:
the search refuses an index of another corpus.

`--help` gives the full query syntax: AND, OR, NOT, parentheses, phrases, `*` prefixes, `NEAR(a b, n)`
and `name:`. Add `--json` for machine-readable output.

## What it does

- **What is indexed:** each case's name and the text of its opinions, including concurrences, dissents and footnotes.
  The reporter's headnotes and the parentheticals in `citations.jsonl` are not.
- **What matches:** AND and NOT apply to the whole case. NEAR counts the words between the two terms, in either order.
- **What comes back:** matching cases ranked by BM25, each with up to three passages, best first. They are the same
  passages the embeddings index shows (`corpus/passages.py`: whole paragraphs, joined while short), chosen for the most and
  rarest matches. Each gives its page and says if it is from a concurrence, a dissent or a footnote. They are copied exactly from the corpus, except that
  `[*97]` marks where page 97 begins.
- **How much comes back:** `-n` sets the number of cases, and `--passages` the most per case. `--offset` gets the next page of results.

## Things to know

- **Words are not stemmed.** "warrant" does not match "warrants"; `warrant*` does.
- **NEAR takes words, phrases and prefixes, not OR.** Write `NEAR(a b, 5) OR NEAR(a c, 5)`.
- **There is no "same sentence" or "same paragraph" connector.**
- Some words in the corpus were left hyphenated by the scan ("evi-dentiary"), and are indexed as two words.

## Testing

    python3 indices/keyword/test.py --queries 200      # under a minute; needs numpy

This runs random queries and compares the matching cases with a separate scan of the corpus files.
It also checks that every passage appears word for word in its case.
