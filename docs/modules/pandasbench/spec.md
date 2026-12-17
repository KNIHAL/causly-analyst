# pandasbench: spec

last updated: 2026-12-17

- Open benchmark for AI data-analyst agents; lives in `pandasbench/`
- Questions over a public dataset (v1: Olist), answer key computed by pandas code, never by an LLM
- Deterministic graders: numbers within tolerance, required names, tool-use facts, hedge/admit regex
- Drives the real runtime through `/chat` (private runtime: own app dir, own port, user data folder)
- Measures accuracy, time, tool calls, ungrounded answers, safety refusals, honesty about missing data
- Dataset is not committed (license); user downloads it
- Full usage in `pandasbench/README.md`
