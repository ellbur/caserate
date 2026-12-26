# Agent runner

`run.py` gives one [Pi](https://pi.dev) coding agent a proposition and one strategy's search commands, and saves the citation
it submits. It needs Linux with `bwrap`, and an Anthropic key in `~/.keys/anthropic.txt` or `ANTHROPIC_API_KEY`.

    npm ci --ignore-scripts --prefix agent     # once; installs the pinned version of Pi
    python3 agent/run.py --strategy keyword 'PROPOSITION'

Add `--dry-run` to see the prompt without spending anything, and `--help` for the model, thinking level and limits.

The default model is Claude Haiku 5.5. `--model` takes any Anthropic model ID, or `hf/` and an ID listed in `models.json` for
a model on Hugging Face (key in `HF_TOKEN` or `~/.keys/huggingface.txt`).

The agent is shown the [grader](../grading)'s own criterion file, word for word. `--grading-prompt` picks another one from
`grading/criteria/`. The text is recorded in `result.json`, which is where the grader reads it from.

| File | What it is |
|---|---|
| `prompt.md` | What the agent is told: the goal, the grading prompt, its commands (from their `--help`) and its limit |
| `strategies.json` | Which search commands in [`tools/`](../tools) each strategy gets |
| `models.json` | Hugging Face models that `--model hf/ID` can use, with their prices |
| `extension.ts` | Pi extension that sandboxes the shell, reports remaining context and enforces the limit |
| `client.py` | What a command is inside the sandbox: it asks `run.py` to run the real one outside |

## The limit

`--context-limit` (default 100,000 tokens) is how large the conversation may grow. Compaction is off, so everything counts.

- The agent is told what is left each time it uses another 10% of the limit.
- Output that would not fit is cut. The last 3,000 tokens (10% of a limit under 30,000) are kept for submitting.
- At the limit only `submit-answer` works, and an agent that has not submitted gets three more turns to do it.
- An agent that stops without submitting is reminded, at most twice.

Counts come from the API after each response, with an estimate for output it has not seen yet. A single long response can
still pass the limit. `--timeout` (default 30 minutes) only stops runs that hang; the agent is not told about it.

## What the agent can reach

Its shell sees the system's programs and an empty folder. It has no network, home folder, repo, corpus, index or API key,
and it gets only its own strategy's commands.

`get-case` opens at most `--max-cases` different cases (default 50), and the agent is told so. Otherwise it could save the
whole corpus to files and grep them, which would give the embeddings strategy a keyword search.

## Results

Each run makes a folder in `runs/`, which is not committed:

| File | Contents |
|---|---|
| `result.json` | The answer, how the run ended, context used, tokens, cost, time, and the settings used |
| `answer.json` | The answer as `submit-answer` wrote it. Missing if there was none |
| `commands.jsonl` | Each search, case opened and submission, with the case IDs that came back |
| `session.jsonl` | The whole conversation. `agent/node_modules/.bin/pi --export session.jsonl` makes it a web page |
| `prompt.md`, `work/`, `stderr.txt` | The prompt, the agent's own files, and any errors from Pi |

`ended` is `finished`, `context_limit`, `timeout` or `error`.

## A whole experiment

    python3 experiment.py NAME     # from the top folder: every strategy on every test sentence, then every pair graded

## An experiment without a grader

    python3 planted.py NAME --sentences FILE --max-cost 5 -- --thinking high --grading-prompt grading/criteria/closest-authority.md

Where the agents with two indices cite different cases, each runs again with the other's case planted in its results. Switching
to it is a sign that its index missed something. `--help` explains the tiers, and `plant.py` how a case is planted.
A planted run adds `plant.json` (where the case was put) to its folder.

## How the agents searched

    python3 agent/survey.py runs/NAME     # sorts each run by approach and counts its moves; free, only reads

`--help` defines the categories. `--json` lists the searches behind each one.

## Testing

    python3 agent/test.py     # real Pi and sandbox, stand-in for the Anthropic API; free
