# Abstract

This is a proof-of-concept procedure for comparing search indices to assist an AI agent in performing legal research. It uses a unique strategy to abstract away agent decision-making and focus on the utility of the search index.

An agent is given a legal research task which involves finding support for a proposition in a corpus of cases. It is told its solution will be graded by another agent and shown the grading prompt. It has access to a search index, such as a keyword index, that it can use to find a case to solve the task. In fact, the grader is never run. Instead, the searcher agent is rerun with an additional case artificially planted in its search results. The planted case is derived from an alternative search strategy, such as a different index, that is being used as a comparator. If the planted case changes the agent’s solution, this may indicate a weakness in the index: a better case that was never returned as a search result.

By running this experiment on multiple tasks, it can be measured how often the agent changes its solution when shown a planted, possibly better case. The less often the agent switches, the better the index is inferred to be.

The experiment was run on keyword and embeddings indices. Embeddings performed better than keywords, while giving the agent access to both indices led to no measurable improvement.

# Methodology

## A Coding Agent as a Legal Researcher

Coding agents are extremely versatile: given a set of tools, they can combine them to answer a question even in an unfamiliar domain.

A legal researcher, then, can be constructed as simply a coding agent with the [necessary tools](tools/README.md):

- Search for cases;
- Read a case into the agent’s context window;
- Return a solution.

Here is a sample session showing how this can work ([full transcript](https://owenhealy.com/caserate/results/main-haiku/s4-592-stretch/keyword/)):

> ### System prompt
> 
> `````text
> You are a legal researcher. You work by running shell commands with the bash tool.
> `````
>
> ### Tool definitions
>
> \[bash tool definition\] 
>
> ### Task
> 
> `````text
> Find the best case to cite for this legal proposition:
>
> <proposition>
> Changes to Massachusetts laws protecting creditors against debtors' asset transfers do not reach
> debts incurred before the change took effect, although the challenged transfer happened afterward.
> </proposition>
>
> [...]
>
> # What to submit
>
> [submission instructions]
>
> # Your tools
>
> You have a shell with no internet access. Your working folder is empty and is yours to use for
> files. The usual Linux programs are there, plus these commands, which are the only way to reach the
> cases:
>
> <command name="keyword-search">
> usage: keyword-search [-h] [-n LIMIT] [--offset OFFSET] [--passages PASSAGES] [--json] query
>
> Search the case corpus by keyword.
>
> [more tool description]
> `````
> 
>  ### Turn 1
>  
>  > *\[I'm starting the search through the corpus. The point I need to check is whether Massachusetts' fraudulent transfer law changes apply to debts that were already incurred before the change, even when the transfer itself happened afterward.\]*
>  
> > *\[Next I'll run the search.\]* 
> 
> #### Command
> 
> `````bash
> keyword-search -n 15 '"fraudulent conveyance" AND retroactive*'; echo ---;
> keyword-search -n 15 '"fraudulent transfer" AND retroactive*'; echo ---;
> keyword-search -n 15 '"uniform fraudulent" AND (retroactive* OR "prior to" OR "before the effective")'
> `````
> 
> #### Output
> 
> `````text
> 4 matching cases, showing 1-4
>
> 1. First Federal Savings & Loan Ass'n of Galion v. Napoleon, 428 Mass. 371 (1998)
> [mass-428-0371-01]
>    p. 374 (footnote 3): In those jurisdictions where the UFTA has been found to be retroactive, the
>    [...]
>   `````
>   
>   ### Turn 2
>   
>   > *\[I'm checking whether the proposition holds: debts created before the change would stay outside the new law even if the transfer happens after it. Napoleon covers the opposite timing, a transfer made before the change, so it only partly fits. The real question is how this proposition differs from that situation.\]*
>   
>   \[…\]
>   
>   ### Turn 3
>   
>   > *\[I'm going to read Napoleon all the way through first, since it's fairly short. Then I'll save it to a file and pull up the section that matters most.\]*
>   
>   **Command**
>
> `````bash
> get-case mass-428-0371-01 > /tmp/nap.txt; wc -c /tmp/nap.txt; grep -n "\[\*37[2-5]\]" /tmp/nap.txt; sed -n '1,200p' /tmp/nap.txt | cut -c1-1500 | head -c 9000
> `````
> 
> \[…\]
>   
>   ### Turn 5
>   
>   #### Command
>   
>   `````bash
> submit-answer mass-428-0371-01 'First Fed. Sav. & Loan Ass'\''n of Galion v. Napoleon, 428 Mass. 371, 373-374 (1998)' --parenthetical 'Declines to apply the new Uniform Fraudulent Transfer Act (St. 1996, c. 157) retroactively; general rule that Massachusetts statutes are prospective unless retrospective intent appears, and the new act is treated as substantive, not remedial. Facts are reversed (conveyance predated the act), so the support is by analogy from the retroactivity reasoning.'
> `````
 
Notice that the platform doesn’t need any legal-special tools for the agent to retrieve and read cases: existing file management and shell commands accomplish this.

## Keyword and Embeddings Indices

Two types of indices were tested:

1. A classic terms-and-connectors [keyword index](indices/keyword/README.md).
2. A vector [embeddings index](indices/embeddings/README.md) built with Qwen3-Embedding-8B.

## The Searcher Agent’s Prompt

The searcher agent is told that its answer will be graded, and it is shown the [prompt the grader will purportedly use](grading/criteria/closest-authority.md). This is part of the searcher’s [full prompt](agent/prompt.md):

> `````text
> Another agent has been given the same proposition and the same collection of cases. A grader will
> read both answers and the cases they cite, and pick the better one. Your goal is to submit a better
> citation than the other agent does.
>
> This is the prompt the grader will be given:
>
> <grading_prompt>
> The proposition is a sentence from a legal document. The goal is to find the best case to cite after
> that sentence. The collection may hold no case that decides the point, so the best available case
> may support it only in part, by analogy or in dicta.
>
> Read each cited case in full, then decide which of the two cases is the better one to cite for the
> sentence. Judge the case, and the page the citation points to.
>
> Prefer the case whose holding or reasoning comes closest to supporting the sentence. A case that
> rejects the point, or only says that the question is open, does not support it.
>
> A parenthetical is a pointer, not part of what is judged. Use it to see how the case might support
> the sentence in a way that is easy to miss, then check that against the case itself. Do not count
> its wording, its length, its form, or its absence for or against a citation, nor a signal such as
> "Cf.". If it claims support that the case does not give, ignore the claim and judge the case by what
> it says.
>
> Assume every case is still good law.
> </grading_prompt>
> `````

In fact, there is no grader. Rather, index performance is judged by planting cases in the search results, as described below.

## Judging Index Effectiveness Through Planted Search Results

The theory is that a search index is good if it doesn’t miss a case that’s better than the ones it finds. If outside help could point to a better case than any the index returned, it wasn’t a good search.

The key insight is that no grader is needed to tell whether a missing search result would be better. If the searcher agent prefers the case that came from outside help, that case is better than the index’s results at accomplishing the agent’s goal.

Suppose searcher agent **A** is using a keyword index and searcher agent **B** is using an embeddings index. Each is asked to support the same proposition. Agent **A** chooses *Smith* and **B** chooses *Doe*. Now we look at **A**’s and **B**’s searches. If each saw both *Smith* and *Doe*, we can assume that the difference in selection was not due to any deficiency in the index—the agents simply arrived at different conclusions as to which case better supported the proposition.

But suppose agent **A** never saw the *Doe* case in its search results. Did it cite *Smith* just because it didn’t know about *Doe*?

To test this, we run agent **A** again on the same prompt. But this time, the first time **A** runs a search, we artificially [plant *Doe* in the search results](agent/plant.py). Now if agent **A** prefers *Doe*, this is evidence that the keyword index was inadequate to the task.

Averaged over many propositions, how often an agent changes its solution when shown a planted case turns into a [score of the index](planted.py).

## Choosing Difficult Propositions Without Biasing Results

If the agents always find the same best case, there won’t be any data for a score: an agent won’t change its recommendation if it already has the best case found by any agent. That means that gathering data requires using propositions that are difficult enough to support that agents sometimes fail to find the best authority.

What makes a proposition difficult to support? The natural answer is it should be one where agents in a trial run sometimes fail to find authority as good as that found by other agents.

The problem with using search results to assess difficulty, though, is that there is a risk that the choice of indices will influence the choice of propositions. Then, the scores might start to reflect the test setup more than how the indices would perform on real research work.

To avoid this bias, we use [strategies for finding difficult propositions](grading/make_marginal.py) that are not based on the indices themselves:

1. Find a general proposition in a case from the corpus and make it more specific in a way that is not known to be in the corpus.
2. Find a proposition in a case from the corpus and make it stronger in a way that is not known to be in the corpus.

Below are examples:

1. **More specific**: 
	1. ***Before:*** “A challenge to a court’s subject matter jurisdiction may be raised at any stage, including very late on appeal, despite the practical problems the delay causes.”
	2. ***After:*** “A party may first contest the Probate and Family Court’s authority over a dead person’s estate on appeal, although the estate’s assets have already been paid out in reliance on the judgment.”
2. **Stronger**: 
	1. ***Before:*** “In deciding whether to transfer an intellectually disabled person to a new residential placement, the proposed placement must be compared with the existing one, weighing the transfer’s benefits against its disadvantages.”
	2. ***After:*** “Before changing an intellectually disabled person’s day program, without any change of residence, the Department of Developmental Services must show that it weighed the new program’s advantages and drawbacks against the current one.”

Of course, the process of generating propositions and the choice of wording can still produce a test set that favors one index over another differently than real-world queries would. For example, the propositions were deliberately written in different words than appear in the cases themselves. A better test would incorporate real-world queries from field testing.

# Results

The experiment used [597 propositions](grading/propositions-600.jsonl), written by Claude Sonnet 5.6, and a [corpus](corpus/README.md) of 9,921 Massachusetts appellate cases from 1996 to 2017. The searcher agent was Claude Haiku 5.5. The [transcripts of every run](https://owenhealy.com/caserate/results/main-haiku/) are available online.

## Embeddings Versus Keywords

The embeddings index scored better than the keyword index. That is, the agent using the keyword index changed its answer more often when shown the case the agent using the embeddings index had selected.

In the table below, a “weak” switch means the agent had already seen the planted case in a search result, but with a different excerpt, and had not read the relevant part of the case. This signal is only weak because agents often change their solutions even without a planted case, so a switch based on a different excerpt alone does not strongly indicate a deficiency in the index.

A “chance” result means the agent had already read the relevant part of the planted case, either in a search result or by opening the case, but passed over it for reasons that cannot be explained by a deficiency in the index. Sometimes, the agent would cite a third case, which also failed to indicate any strength or weakness in the index; those numbers are not shown in the table.

The strongest signal is the number of “strong” switches, which occur when an agent switched to a planted case it had failed to even find in its own run.

| Agent      | Group  | Runs | Took planted case |
| ---------- | ------ | ---- | ----------------- |
| Keyword    | Strong | 66   | 39 (59%)          |
| Embeddings | Strong | 57   | 17 (30%)          |
| Keyword    | Weak   | 106  | 61 (58%)          |
| Embeddings | Weak   | 82   | 23 (28%)          |
| Keyword    | Chance | 81   | 35 (43%)          |
| Embeddings | Chance | 108  | 29 (27%)          |

The above table shows that in both “strong” and “weak” switches, the agent with the keyword index was more likely to change its solution when shown what the embeddings agent had come up with.

The difference in strong switches is unlikely to be luck. On 37 propositions only the keyword agent made a strong switch, compared with 15 where only the embeddings agent did. If the two indices were equally good, a gap that large would come up only about 3 times in 1,000 (p = 0.003).

## Embeddings and Keywords Versus Embeddings Alone

The experiment was also tried with an agent that could use either embeddings or keywords at its preference. It did not score measurably differently than when given access to an embeddings index alone:

| Agent      | Group  | Runs | Took planted case |
| ---------- | ------ | ---- | ----------------- |
| Both       | Strong | 13   | 8 (62%)           |
| Embeddings | Strong | 25   | 14 (56%)          |
| Both       | Weak   | 45   | 22 (49%)          |
| Embeddings | Weak   | 44   | 14 (32%)          |
| Both       | Chance | 130  | 59 (45%)          |
| Embeddings | Chance | 122  | 51 (42%)          |

(The embeddings agent’s scores differ from the prior table because it is being compared with a different competitor, so the set of propositions where the two agents disagreed is different and, as may be expected, tended to be more difficult for the embeddings agent.)

There is some small difference in the above table: on 6 propositions only the agent with both indices made a strong switch, compared with 12 where only the embeddings agent did. A gap that size could easily be luck (p = 0.24). It is possible that, with more data, the difference may become measurable.