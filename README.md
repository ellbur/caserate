# Abstract

This is a proof-of-concept procedure for comparing search indices to assist an AI agent in performing legal research. It uses a unique strategy to abstract away agent decision-making and focus on the utility of the search index.

An agent is given a legal research task which involves finding support for a proposition in a corpus of cases. It is told its solution will be graded by another agent and shown the grading prompt. It has access to a search index, such as a keyword index, that it can use to find a case to solve the task. In fact, the grader is never run. Instead, the searcher agent is rerun with an additional case artificially seeded into its search results. If the seeding changes the agent’s solution, this may indicate a weakness in the index: a better case that was never returned as a search result.

By running this experiment on multiple tasks, it can be measured how often the agent changes its solution when seeded a possibly better case. The less often the agent switches, the better the index is inferred to be.

The experiment was run on keyword and embeddings indices. Embeddings performed better than keywords, while giving the agent access to both indices led to no measurable improvement.

# Methodology

## A Coding Agent as a Legal Researcher

Coding agents are extremely versatile: given a set of tools, they can combine them to answer a question even in an unfamiliar domain.

A legal researcher, then, can be constructed as simply a coding agent with the necessary tools:

- Search for cases;
- Read a case into the agent’s context window;
- Return a solution.

Here is a sample session showing how this can work:

> 

## Keyword and Embeddings Indices



## The Searcher Agent’s Prompt



## Choosing Difficult Propositions Without Biasing Results



# Results

## Embeddings Versus Keywords



## Embeddings and Keywords Versus Embeddings Alone

