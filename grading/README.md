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
- The model may answer that neither is better. It also rates how far each case supports the proposition (`support`:
  `squarely`, `mostly`, `partly`, `slightly` or `not`), which does not change the result.
- An Appeals Court decision and the Supreme Judicial Court's later decision in it count as the same case.
- If both cited the same case, it is a tie (`same case`), whatever their pin cites and parentheticals. The model is not
  asked in either of these situations.
- If either reading fails, nothing is recorded. There is no fallback to another model.

`winner` in the output is `a`, `b` or `tie`. `decided_by` says why: `both readings`, `readings disagree`,
`neither better`, `same case` or `missing answer`.

## A whole experiment at half price

`grade_batch.py` grades one pair of strategies in an experiment through Anthropic's Batch API. Run the agents first:

    python3 experiment.py NAME --sentences FILE --strategies keyword embeddings --no-grading -- --thinking high --grading-prompt grading/criteria/closest-authority.md
    grading/grade_batch.py runs/NAME keyword embeddings --sentences FILE --limit 270 --max-cost 32 --dry-run

It sends nothing if its estimate is over `--max-cost`. Run it again to fetch the verdicts.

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

`criteria/closest-authority.md` is a draft criterion for them. It prefers the closest authority. A parenthetical is only a pointer to support
that might be missed: its wording is not judged. Before 2026-12-25 the criterion counted its honesty for or against the
citation, and the graders in the table below used that version.

`make_marginal.py` writes more of them from the points `candidates.py` samples. Points take turns giving one of two kinds,
or give both with `--both`:

- `special_case`: the point applied to a specific situation the corpus may not have
- `stretch`: the point pushed a little further than the case goes

`propositions-600.jsonl` is its output for 600 points with `--seed 4`, one sentence each. All were read before any search, and three
were dropped: one about whether to hear a moot appeal, and two that repeated others. About 20 concern the Supreme Judicial
Court's supervisory power, which many opinions discuss.

`propositions-made.jsonl` is its output for 15 points. `method` says which kind a sentence is, and `experiment.py` splits
its counts by it. `point_case` is the case that was cited for the original point. It uses Sonnet 5.6, at under a cent a
sentence; Haiku 5.5's sentences were a tenth of the price but often referred to something the reader cannot see, or
were plainly false.

## Which grader to use

`--model chatgpt/MODEL` (or `--grader` in `experiment.py`) uses an OpenAI model on the ChatGPT plan that Pi is signed in to
(`agent/node_modules/.bin/pi auth login openai`). It costs no money but uses up the plan's allowance. When that runs out,
`experiment.py` stops grading; run it again with the same name after the allowance resets.

Each grader redid pairs that Opus had graded, twice unless noted. Counted against Opus where Opus had picked a winner:

| Grader | Marginal pairs: same, reversed, tie | Other pairs: same, reversed, tie | Per pair |
|---|---|---|---|
| Opus 5.6 again, once | 9, 0, 1 | | $0.22 |
| Sonnet 5.6, medium effort | 13, 4, 3 | | $0.11 |
| GPT-6.1 Terra | 13, 2, 5 | 30, 4, 0 | plan ($0.033 at API prices) |
| GPT-6.2 Sol | 13, 5, 2 | 26, 5, 3 | plan ($0.069) |
| GPT-6 Luna | 11, 7, 2 | 21, 4, 9 | plan ($0.004) |
| Haiku 5.5 | 10, 5, 5 | 28, 3, 3 | $0.006 |

The marginal pairs come from only five sentences and the others from nine. Opus is a reference, not the truth.
Terra is the best of the cheap ones. On 2026-12-25 a Plus plan's allowance ran out after gradings worth about $6.50 at
API prices, which would be about 200 by Terra.

## Testing

    grading/test.py
