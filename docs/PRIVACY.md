last updated: 2026-12-18

# Privacy and telemetry

## Decision for v0.1
- No telemetry, no analytics, no crash reporting in the app. Nothing is sent to Causly.
- If this ever changes: opt-in only, off by default, documented here before it ships.

## What stays on the device
- Data files, previews, query results, charts, reports and chat history live in the app data folder (`~/.causly-analyst`) and the user's data folder.
- API keys and connection secrets are encrypted at rest (Fernet; key in the OS credential store, fallback `secret.key` next to the database).
- The runtime listens on 127.0.0.1 only.

## What leaves the device
- Prompts, tool results and data snippets go to the LLM provider the user chose (Claude, Gemini or Groq), using the user's own API key. Provider terms apply.
- Connectors (Postgres, Stripe, Notion, etc.) talk to those services directly, only after the user adds a connection.
- Nothing else. No third-party calls at runtime (fonts are bundled since PR "self-host fonts").

## To tell users (README / website)
- "Your data stays on your machine; only what the model needs for a question goes to the provider you pick."
- Using a local model keeps everything offline (not supported yet).

## Open
- Add a short privacy page on analyst.causly.in that copies the section above.
- Updater (when added) will contact GitHub releases only; document it then.
