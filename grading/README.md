# Grader

Compares two agents' answers to the same proposition and says which citation is better. The grader is Claude Haiku 5.5, unless `--model` says otherwise.

    grading/grade.py runs/keyword-run runs/embeddings-run --out grade.json
    grading/grade.py a/answer.json b/answer.json --proposition 'Testimony that ...'

It takes run folders or `result.json` files from the agent runner, or `answer.json` files from `submit-answer`. It
needs [uv](https://docs.astral.sh/uv/), and an Anthropic API key in `ANTHROPIC_API_KEY` or `~/.keys/anthropic.txt`.

## How it decides

- The model reads the pair twice, with the order of the citations and the cases swapped. An agent wins if both
  readings prefer it. **If they disagree, the result is a tie**, and both readings are kept.
- Each request contains the full text of both cited cases, as `get-case` prints it.
- For each citation the model copies the passage that matters most. The script checks that the passage is really in
  the case (`passage_found`), and prints a warning if not. This does not change the result.
- The model is not told which strategy produced which answer, or that there are strategies.
- If only one agent submitted an answer, that agent wins (`missing answer`).
- If both cited the same case, it is a tie (`same case`), whatever their pin cites and parentheticals. The model is not
  asked in either of these situations.
- If either reading fails, nothing is recorded. There is no fallback to another model.

`winner` in the output is `a`, `b` or `tie`. `decided_by` says why: `both readings`, `readings disagree`, `same case` or
`missing answer`.

## Criteria

Each file in `criteria/` is one grading criterion, for one use case. The grader and the agents are given the same file,
word for word: pass it to the agent runner as `--grading-prompt`. The grader then uses the criterion recorded in the
runs, and refuses to compare two runs that were shown different ones.

`following-citation.md` is a placeholder until the real criteria are written.

## Propositions

`propositions.jsonl` has one test sentence per line. `source_case` and `source_pages` say where it came from. Do not
show these to the agents or the grader. The source case is in the corpus and is a valid answer, though not
necessarily the best one. Write each sentence in different words from the opinion, so that searching for its exact words
does not lead straight to the source. `other_cases` lists cases that also look citable for the sentence. It is not complete.

`candidates.py` lists raw material for more sentences: a random sample of points for which a judge in the corpus cited
another case in it that few opinions cite. It never uses a search index, so the choice favors neither search strategy.

The 50 sentences with `cited_in` were written from it. `source_case` is the case the judge cited, and `cited_in` is the
opinion that cited it. Candidates were read in the order of the list. These were skipped:

- standards of review and other points that many opinions repeat
- citations to the facts or to an earlier stage of the same dispute
- citations where the cited page does not support a clear point that stands alone

The rest were reworded in plain language, avoiding phrases of five or more words from either opinion except for names
of crimes. Nobody checked how hard they are to find, since that would have meant using an index.

### Marginally supported sentences

`propositions-marginal.jsonl` is a draft of 20 sentences that the corpus should support only in part, so that the search
is for the closest authority. It has no reference answers. Two sources, neither using an index:

- `left_open_in`: Massachusetts opinions from 2008 on that say the question has not been decided, listed by pattern and
  shuffled. The sentence takes one side of the question. Some opinions that cite each one were checked for a later answer.
- `decided_elsewhere`: courts in other states deciding a question of first impression there, from a sample of volumes of
  the Caselaw Access Project. Whether Massachusetts has decided the point was not checked.

`criteria/closest-authority.md` is a draft criterion for them. It prefers the closest authority and counts it against a
citation if it overstates the support.

`make_marginal.py` writes more of them from the points `candidates.py` samples. Each point gives two sentences:

- `special_case`: the point applied to a specific situation the corpus may not have
- `stretch`: the point pushed a little further than the case goes

`propositions-made.jsonl` is its output for 15 points. `method` says which kind a sentence is, and `experiment.py` splits
its counts by it. `point_case` is the case that was cited for the original point. It uses Sonnet 5.6, at under a cent a
sentence; Haiku 5.5's sentences were a tenth of the price but often referred to something the reader cannot see, or
were plainly false.

## How far to trust the cheap grader

Haiku 5.5 graded the 31 pairs of different cases that Opus had graded, twice each, at about $0.006 a pair against $0.18.
Where Opus picked a winner, Haiku picked the same one in 38 of 54 gradings, the other one in 8, and called 8 ties. On the
marginal pairs alone (five sentences) it was 10, 5 and 5 of 20. There Sonnet 5.6 at medium effort got 13, 4 and 3 of 20
for $0.11 a pair, and Opus graded again got 9, 0 and 1 of 10 for $0.22. Haiku is fine for trying things out. Use Opus
(`--model claude-opus-5-6`, or `--grader` in `experiment.py`) for results that matter.

## Testing

    grading/test.py
