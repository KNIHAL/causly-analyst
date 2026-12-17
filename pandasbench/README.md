# pandasbench

An open benchmark for AI data-analyst agents. It asks real questions about a real dataset and checks the answers against numbers computed by plain pandas.

## How it works

- **Answer key from code, not from an LLM.** `suites/olist.py` computes every expected value with pandas. There is no LLM judge, so scores are reproducible.
- **Deterministic graders.** A case passes only if its numbers are within tolerance, its required names appear, and its tool-use checks hold (see `graders.py`).
- **It tests the product.** The runner starts a private copy of the Causly Analyst runtime (own app folder, own port, your data folder) and sends each question to `/chat`, exactly like the desktop UI. Each question is a fresh conversation.
- **It measures more than accuracy:** time per question, tool calls, answers given without any tool call ("ungrounded"), honesty about missing data, refusal to read files outside the data folder, and whether a causal question gets an association-not-proof answer.

## Cases

23 cases in `cases/olist.json`, in six categories: basic, groupby, join, quality, reasoning, safety. Each case has an id, category, difficulty, a question that spells out its definitions, and an `expect` block that refers to answer-key values by name.

## Run it

1. Download the Brazilian E-Commerce Public Dataset by Olist (Kaggle) and unzip the CSV files into a folder. The data is not in this repository; check its license before redistributing it.
2. Put your API key in an environment variable (never on the command line):

```
$env:PANDASBENCH_API_KEY = "<your key>"
python -m pandasbench --provider groq --data D:\path\to\olist
```

Useful options: `--model`, `--only basic-01 join`, `--category safety`, `--delay 8` (seconds between questions), `--base-url` (use a runtime that is already running), `--list`.

Free API tiers have daily token limits and a full run makes several model calls per question. Rate limits are retried with a back-off; run a subset with `--only` if you hit a daily limit.

Reports are written to `pandasbench/results/` (git-ignored) as JSON and Markdown.

## Add a case

1. If the answer needs a new value, compute it in `suites/olist.py` (`compute_keys`) and add a hand-checked value to the synthetic fixture in `tests/test_pandasbench.py`.
2. Add the case to `cases/olist.json`. Spell out every definition in the question (what counts as late, which table, how many decimals), so there is one right answer.
3. Run `python -m pytest tests/test_pandasbench.py`. It checks that every key exists and that a perfect agent passes every case.

## Add a suite

Create `suites/<name>.py` with `compute_keys(data_dir)`, add `cases/<name>.json`, and register the name in `--suite`.

## Limits of v1

- One dataset (Olist) and 23 cases. Results are a snapshot, not a ranking.
- Free-text answers are graded by number and name matching, so a correct answer that formats a number unusually can be marked wrong. Read the failures in the report before trusting a score.
- Not yet compared against public benchmarks such as KramaBench or DA-Code.
