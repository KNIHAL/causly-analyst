# Causly Analyst

**Ask your data why.** An open-source desktop AI data analyst: connect your files and tools, ask a question in plain language, and see every step it takes to reach the answer.

[**Download for Windows**](https://github.com/KNIHAL/causly-analyst/releases/latest) · [Contribute](CONTRIBUTING.md) · [Share an idea](https://github.com/KNIHAL/causly-analyst/issues/new?template=feature_request.yml) · [Report a bug](https://github.com/KNIHAL/causly-analyst/issues/new?template=bug_report.yml)

> **Early release (v1).** Answers can be wrong, so check numbers that matter. Questions about causes ("why did this drop?") are the least reliable.

## What you can do

- Ask questions about CSV and Excel files, databases and business tools.
- Watch each tool call as it happens, and stop a run at any time.
- Get charts, Excel and CSV exports, and PDF reports.
- Use your own Gemini, Claude or Groq API key.

## Get started

1. **Install.** Download the `.exe` from [the latest release](https://github.com/KNIHAL/causly-analyst/releases/latest) and run it. The installer is not code-signed yet, so Windows may show a warning: choose **More info**, then **Run anyway**. Later updates arrive inside the app.
2. **Add a model key.** Open **Settings** and add a Gemini, Claude or Groq key. Free tiers have low rate limits.
3. **Add data.** Put a CSV or Excel file on the **Data** page, or add a connection.
4. **Ask.** For example: *"Total sales by region, as a chart."*

## Measured results

**A "why" question** (v0.1.5, `gemini-3.5-flash-lite`, 31 December 2026). Orders and a change log were stored in Notion, with a cause planted in synthetic data, and no file was attached. In 5 runs of the same question:

- 5 of 5 found the cause (a payment gateway switch in one region).
- 4 of 5 also showed the failed payments behind it.
- It used 124.7k tokens in total, about 25k per question. That is high, and [reducing it](https://github.com/KNIHAL/causly-analyst/issues/139) is open work.

One run with Groq `gpt-oss-120b` did not find the cause.

**AnalystBench** (our own benchmark, not public yet; one run each, `gemini-3.1-flash-lite`, 28–30 December 2026):

| Suite (synthetic) | Causly Analyst | Model alone |
|---|---|---|
| SaaSCo | 37/39 | 38/39 |
| ShopCo | 38/42 | 40/42 |

The agent scored slightly below the model on its own here. Closing that gap is open work too.

## Data sources

| Checked against a real account or database | Beta: less verified |
|---|---|
| CSV, Excel, PostgreSQL, MySQL, WooCommerce, Shopify, Notion, Slack, Google Drive, HubSpot, Mixpanel | GA4, Stripe, BigQuery, Snowflake, Microsoft Teams, Salesforce, QuickBooks |

## Your data and safety

- The app, your files and your keys stay on your computer. Keys are stored encrypted.
- To answer, your questions, table names and the results of computations (which can include rows of your data) are sent to the model provider you chose.
- Numbers are computed with pandas, numpy and DuckDB, not by the model.
- Code written by the model is checked first and runs in a separate process with time and memory limits, without shell, network or package installs.

Details: [privacy](docs/PRIVACY.md), [threat model](docs/THREAT_MODEL.md), [security policy](SECURITY.md).

## How it works

```
Question → Agent loop → Tool gateway → Connectors · Data catalog · Sandbox · Investigation · Artifacts
```

One agent reasons and tools do the work. The loop is plain Python, with no agent framework. The desktop app is Tauri and Next.js, with a bundled FastAPI runtime.

## Roadmap

| Now | Next | Ideas |
|---|---|---|
| Make v1 solid on Windows | More reliable "why" answers, verify Beta connectors, code signing | macOS and Linux, team features, anything you propose |

Have an idea? [Open a feature request](https://github.com/KNIHAL/causly-analyst/issues/new?template=feature_request.yml). Say what you want to do and why; you do not need to know how to build it.

## Contribute

V1 is meant to be ready to use. Making it enterprise-ready needs more people. [CONTRIBUTING.md](CONTRIBUTING.md) explains how to run it from source, add a connector, and improve the app, agent, landing page or docs. Everyone follows the [code of conduct](CODE_OF_CONDUCT.md).

## License

[Apache License 2.0](LICENSE). Releases up to v0.1.5 were published under the MIT license.
