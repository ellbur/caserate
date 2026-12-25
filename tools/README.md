# The agent's commands

The coding agent under test uses these as ordinary shell commands. Each has `--help`.

| Command | What it does |
|---|---|
| `keyword-search QUERY` | Searches the [keyword index](../indices/keyword). |
| `embeddings-search QUERY` | Searches the [embeddings index](../indices/embeddings). It needs the network and a Hugging Face key. |
| `get-case ID` | Prints a case, with page markers. Redirect it to save a file: `get-case ID > case.txt` |
| `submit-answer ID CITATION [--parenthetical TEXT]` | Delivers the answer. |

    keyword-search 'NEAR("reasonable suspicion" flight, 15)' -n 5 --context 40
    keyword-search 'NEAR("reasonable suspicion" flight, 15)' -n 5 --offset 5     # next page
    embeddings-search 'flight alone does not justify a stop' -n 5 --passages 1
    get-case mass-462-0096-01 > dotson.txt
    submit-answer mass-462-0096-01 'Commonwealth v. Dotson, 462 Mass. 96, 99-100 (2012)' --parenthetical '...'

## Pages

`[*97]` marks where page 97 begins, in search excerpts and in `get-case`. The markers are added when text is
printed, from the page offsets in `cases.jsonl`. The corpus files and the indices do not contain them.

## Answers

`submit-answer` rejects an answer, saying why, unless the citation matches the case ID's name, volume, page and year, and
its pin cite names pages that are in the case. It does not judge whether the page supports the proposition.
The answer goes to the file named by `$CASERATE_ANSWER`, or `answer.json` in the current folder:

    {"case_id": "mass-462-0096-01", "citation": "Commonwealth v. Dotson, 462 Mass. 96, 99-100 (2012)",
     "pin_cite": "99-100", "parenthetical": "..."}

## Setting up a run

Put symlinks to the commands a strategy may use in a folder on the agent's `PATH`; they work from anywhere.
The commands do not stop an agent from opening the corpus or the other index directly. The [agent runner](../agent)
runs them outside the sandbox the agent works in, which does.

## Testing

    python3 tools/test.py
