"""pandasbench: an open benchmark for AI data-analyst agents.

Each case is a question over a public dataset. The expected answer is computed by plain
pandas code (the "answer key"), never by an LLM, and the agent is graded by deterministic
checks. The benchmark drives the real Causly Analyst runtime through its /chat API, so it
measures the product and not just the model.
"""

__version__ = "0.1.0"
