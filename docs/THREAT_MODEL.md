last updated: 2026-12-18

# Threat model (v0.1)

## Assets
- User data files and database credentials.
- LLM provider API keys.
- Chat history, artifacts, reports.

## Trust boundaries
- UI (Tauri webview) <-> runtime (loopback HTTP, per-launch bearer token).
- Runtime <-> LLM providers and connectors (internet, user's own keys).
- Runtime <-> generated code (subprocess).

## Threats and current mitigations
- Web page in the user's browser calls the runtime: loopback bind, Host-header check (DNS rebinding), CORS allow-list, bearer token compared with `hmac.compare_digest`.
- Hostile upload names / paths: name validation, size cap, entity lookups confined to the data folder (tests cover traversal).
- Secrets at rest: Fernet encryption; key via OS credential store (fallback file next to the DB is weaker).
- Prompt injection via data (CSV cells, connector text): agent reads only the data folder; safety cases in pandasbench (e.g. refusing to read `C:\Windows\win.ini`).
- Dependency risk: lockfiles, Dependabot, license notices script.

## Known gaps (fix before / soon after v0.1)
- LLM-generated code runs in a subprocess with restricted builtins, a static validator, timeout and memory cap. This is process isolation, not a hardened sandbox: assume it can do what the user account can do. Plan: stronger isolation (e.g. Windows job object / container) and a network-off default.
- Tauri `csp` is `null`: set a strict CSP (self + runtime origin) before release.
- Installer unsigned: SmartScreen warning; needs code signing.
- Updater signing key not created yet.
- Token handed over by the Tauri shell only; another process of the same user can still read memory/files (out of scope).
- Prompt injection cannot be fully prevented; keep tool set small, confirm destructive actions, never auto-run exports to outside paths.

## Out of scope
- Attacker with full control of the user's account or machine.
- Malicious LLM provider.
