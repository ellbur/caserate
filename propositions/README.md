# Propositions

The test sentences, and the scripts that helped write them. The main experiment uses `propositions-600.jsonl`.

`propositions.jsonl` has one test sentence per line. `source_case` and `source_pages` say where it came from. Do not
show these to the agents. The source case is in the corpus and is a valid answer, though not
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

## Marginally supported sentences

`propositions-marginal.jsonl` is a draft of 20 sentences that the corpus should support only in part, so that the search
is for the closest authority. It has no reference answers. Two sources, neither using an index:

- `left_open_in`: Massachusetts opinions from 2008 on that say the question has not been decided, listed by pattern and
  shuffled. The sentence takes one side of the question. Some opinions that cite each one were checked for a later answer.
- `decided_elsewhere`: courts in other states deciding a question of first impression there, from a sample of volumes of
  the Caselaw Access Project. Whether Massachusetts has decided the point was not checked.

`make_marginal.py` writes more of them from the points `candidates.py` samples. Points take turns giving one of two kinds,
or give both with `--both`:

- `special_case`: the point applied to a specific situation the corpus may not have
- `stretch`: the point pushed a little further than the case goes

`propositions-600.jsonl` is its output for 600 points with `--seed 4`, one sentence each. All were read before any search, and three
were dropped: one about whether to hear a moot appeal, and two that repeated others. About 20 concern the Supreme Judicial
Court's supervisory power, which many opinions discuss.

`propositions-made.jsonl` is its output for 15 points. `method` says which kind a sentence is. `point_case` is the
case that was cited for the original point. It uses Sonnet 5.6, at under a cent a
sentence; Haiku 5.5's sentences were a tenth of the price but often referred to something the reader cannot see, or
were plainly false.
