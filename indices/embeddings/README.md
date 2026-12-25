# Embeddings index

Finds passages by meaning. Each passage of the corpus has a vector from
[Qwen3-Embedding-8B](https://huggingface.co/Qwen/Qwen3-Embedding-8B), and a query is matched to the closest ones.

    python3 indices/embeddings/build.py      # about 10 minutes the first time; writes index.db (741 MB)
    python3 indices/embeddings/search.py 'flight from police is not enough by itself for reasonable suspicion'
    python3 indices/embeddings/search.py --help

It needs numpy, network access, and a Hugging Face key in `~/.keys/huggingface.txt` or `HF_TOKEN`.
Searching needs the network too, because each query is embedded when it is asked. A search takes 1 to 3 seconds.

It covers [`corpus/mass`](../../corpus), as `CORPUS` in `corpus/cases.py` says. After that changes, rebuild both indices:
the search refuses an index of another corpus.

`index.db` is not committed. Neither is `cache.db`, which keeps every vector already paid for, so that rebuilding
takes half a minute. It is 2 GB. Embedding the whole corpus cost about $0.50. While a build runs, Hugging Face counts
about $0.01 for each recent request, and lowers that to the real cost a few minutes later. The options and the layout of the results match `indices/keyword/search.py`.

## What it does

- **What is indexed:** the same text as the keyword index: case names, and opinions with their concurrences, dissents
  and footnotes. Headnotes and the parentheticals in `citations.jsonl` are not.
- **Passages:** whole paragraphs, joined up to 250 words. Longer paragraphs are split, at a sentence end where possible.
  A passage never mixes a majority with a dissent, or an opinion with a footnote. The case name is embedded with
  each passage but is not part of its text. There are 235,862 passages.
- **What comes back:** cases ranked by their closest passage, each with up to three passages, copied exactly except
  that `[*97]` marks where page 97 begins.
  `--limit`, `--offset` and `--passages` control how much. The default prints about 3,500 words.
- **Tables:** `passages.start` is the passage's character offset in the case's text file.

## Things to know

- **Every search returns something**, even if nothing in the corpus is on point.
- **A passage that says the opposite of the query can rank high.**
- The model runs on one fixed host (DeepInfra, through Hugging Face), because hosts can run it at different precision.

## Testing

    python3 indices/embeddings/test.py --quality      # about a minute

This checks that the passages are verbatim and cover all the indexed text, and that vectors and passages are in step.
`--quality` takes 600 random parentheticals of six words or more, in which one opinion describes another case in the
corpus, and looks for the described case. The citing case is left out of the results. `BM25` is the keyword index
given the same words joined with OR, which an agent writing its own queries may do better or worse than.

| Cited case is in the top | 1 | 5 | 10 | 50 |
|---|---|---|---|---|
| Embeddings | 35% | 63% | 70% | 86% |
| BM25 | 42% | 68% | 77% | 89% |
| *The 293 without quotation marks:* embeddings | 34% | 64% | 73% | 88% |
| *The 293 without quotation marks:* BM25 | 40% | 63% | 70% | 85% |

Parentheticals often borrow the cited opinion's words, which favors keywords, so this is a check that the index works
and not a result of the experiment. Often other cases state the same point, and those count as misses here.

Vectors keep 1,024 of the model's 4,096 numbers. On 300 of the parentheticals, all 4,096 put the cited case in the top 10
70% of the time, against 69%.
