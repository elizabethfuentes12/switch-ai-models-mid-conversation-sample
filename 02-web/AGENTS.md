# AGENTS.md (02-web)

Static web UI for the model-swap agent: two pages, no framework, no build step, no third-party script.
It talks only the request contract in `docs/API.md`, so one set of files serves every deployment.

```mermaid
flowchart LR
  P["Pages: index.html, compare.html + client.js"] --> C["config.json (read with no-store)"]
  C --> S["Sign in: OIDC discovery, code + PKCE"]
  S --> T["Access token in sessionStorage"]
  T --> B["Broker (MicroVM only) returns MicroVM id + token; calls go to same-origin /mvm/id"]
  T --> A["POST apiBase + invocationsPath"]
  B --> A
  A --> R["Response: SSE or JSON events"]
  R --> E["Event rendering with textContent"]
```

## Key files

- `index.html`: page, CSP meta tag, frog as inline SVG.
- `client.js`: shared by both pages, loaded first. `net.cfg`, sign-in, MicroVM broker, `invoke()` (SSE and `{"events": [...]}`). Pages set `net.status` to show broker progress.
- `app.js`: chat page: rendering, sessions, per-model totals (time, first text measured with `performance.now()`, tokens/s).
- `compare.html`, `compare.js`: runs (model, prompt, run) as separate sessions, 1 to 3 at a time, summary, charts, JSON and CSV export.
- `style.css`: look and the pond animation (CSS only).
- `config.json`: `apiBase`, `invocationsPath`, `auth.*`, optional `broker.url` and `broker.proxyPath` (MicroVM: `/mvm`; the page never calls the MicroVM endpoint directly, because its CORS preflight gets 403). Deploy scripts overwrite it per deployment.
- `demo/record_demo.py`: opt-in GIF recorder (Playwright, `ffmpeg`, `gifski`, `gifsicle`); not published.

## Commands

From the repo root:

```bash
uv sync --project 01-agent --extra dev --extra aws --extra server
uv run --project 01-agent uvicorn --app-dir 03-open-source/server app:app --host 127.0.0.1 --port 8080 --env-file .env
# open http://127.0.0.1:8080/   (file:// does not work)
uv pip install --python 01-agent/.venv/bin/python playwright==1.66.1 && 01-agent/.venv/bin/playwright install chromium
01-agent/.venv/bin/python 02-web/demo/record_demo.py --url http://127.0.0.1:8080 --out images/demo   # live models, costs money
AWS_PROFILE=<your-profile> bash 04-aws/scripts/deploy-ui.sh lambda    # and: agentcore, each to its own site (deploys; ask first)
```

There is no build or lint step for the page. Check changes by loading it in a browser against the local server.
`BEDROCK_ENABLED=true` in `.env` is required for Bedrock models on the laptop.

## Gotchas

- `config.json` is public. It holds the issuer, the public client id and URLs, never a secret.
- Model text goes into the DOM through `textContent` and DOM nodes. No `innerHTML`, `eval` or `document.write`.
- The page sends the access token (not the ID token) as `Authorization: Bearer`. A 401 or 403 clears it.
- A mode change starts a new session id: a session keeps its mode.
- Both pages carry the same CSP meta; `connect-src` lists `'self'`, `*.amazonaws.com`, `*.amazoncognito.com` (MicroVM calls are same-origin). A new API host needs both changed, or an HTTP CSP header. The MicroVM track sends the same policy as a header (`03-open-source/opentofu/web.tf`, `local.page_csp`): change it with the meta tags.
- When `apiBase` contains `bedrock-agentcore`, the page adds `X-Amzn-Bedrock-AgentCore-Runtime-Session-Id` (session id padded to 33 characters).
- `04-aws/scripts/deploy-ui.sh` and `03-open-source/opentofu/web.tf` publish a fixed file list. A new page file goes in both, or the deployed page breaks.
- The compare link opens in the same tab: the token is in `sessionStorage`, which a new tab does not get. Cognito's callback is the chat page.
- Compare writes CSV cells starting with `=`, `+`, `-`, `@` with a leading apostrophe. Keep that.
- Playwright on these pages: `wait_for_function` with a string fails (CSP blocks eval); wait on selectors.
- The frog is the Strands frog (Apache-2.0); keep its credit.

## Boundaries

- Always: keep the page free of build tooling and third-party scripts; keep the events in sync with `docs/API.md`.
- Ask first: adding a dependency or external script, widening the CSP, changing the sign-in flow or the token storage.
- Never: commit keys, tokens, account ids, user pool ids or CloudFront domains into `config.json` or any tracked file; render model text as HTML.

- `demo/record_demo.py --modes ollama` records against a deployment with Ollama (the MicroVM page): `--url` plus `AGENT_TOKEN` (a Cognito access token, stored in `sessionStorage` as if signed in). It waits for real model options, not the select's placeholder.

## State

- Checked on 2026-12-28: the chat page with real models in the three modes and the compare page against the local server; both pages served by the two deployed UIs. Sign-in was checked against a stub identity provider and, for the MicroVM email code, by script.

Not verified: a browser sign-in against Cognito (including the broker flow); an automated browser test of the XSS check.
