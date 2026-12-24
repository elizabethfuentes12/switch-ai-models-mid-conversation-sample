# Web UI

One static page that shows the point of the sample: ask something, switch the model in the list,
ask again, and the new model answers from the same conversation. No framework, no build step, no
CDN, no third-party script. The same files are served by the FastAPI app (open-source track), and
uploaded as is to Amazon S3 behind CloudFront (AWS track). Status: verified against the local
server with real models (evidence: [05-evals/runs/2026-12-24-web-local.md](../05-evals/runs/2026-12-24-web-local.md)).
Not yet run against the AWS or the ECS deployments.

## Files

| File | What it does and why it exists |
|---|---|
| `index.html` | The page. A `Content-Security-Policy` meta tag (`script-src 'self'`, `style-src 'self'`, no inline script or style, no eval) so a model answer can never run code even if rendering had a bug. Contains the frog as inline SVG so no extra request or `img-src` rule is needed. |
| `app.js` | Transport (SSE and JSON), the sign-in flow, rendering, session and model handling. One file because there is nothing to share it with. |
| `style.css` | Look and feel, the pond and the frog animation (CSS only). |
| `config.json` | Where the API is and how to sign in. Read at page load, so the same three files work for every deployment. Never holds a secret. |
| `screenshots/` | Evidence images used below. |

## Run it

```bash
MEMORY_STORE=none BEDROCK_ENABLED=true AWS_PROFILE=<your-profile> AWS_REGION=us-east-1 \
  uv run uvicorn --app-dir 03-open-source/server app:app --host 127.0.0.1 --port 8081
# open http://127.0.0.1:8081/
```

The server serves `02-web/` at `/`. With the default `config.json` the page calls the same origin
and sends no `Authorization` header.

## What the page shows

- **Pond.** One pixel lily pad per provider. The frog jumps to the pad of the model that will
  answer: when a session starts, when the model is picked and when the server confirms a switch. A
  mode change spins it. `prefers-reduced-motion` turns the animation off.
- **Chat.** Streamed text, one card per answer with the model name and its kind (hosted API,
  managed Amazon Bedrock, open weights on your hardware). Tool calls are listed with state, input
  and result. Under each answer: latency, messages in context, tokens in and out and cost
  (tokens count cached input too, because the price does). For models with `show_tokens: false`
  the footer says tokens are hidden.
- **Divider.** At each switch: `Switched from A to B · N messages kept` (`messages_kept` from the
  server).
- **Side panel.** Totals per model (turns, tokens, cost; hidden for local models), the context
  size, and the tools and skills the model gets in the chosen mode (`{"action":"agent"}`).
- **Mode.** Toolbox, Builder, SDK agent. A mode change starts a new session id, as
  [docs/API.md](../docs/API.md) requires. The model list comes from `{"action":"models"}`;
  unavailable models are disabled.

Model text is only written with `textContent`. A small markdown subset (paragraphs, lists,
headings as bold, code fences, `code`, `**bold**`) is built from DOM nodes; HTML in an answer is
shown as text (tested: `<img onerror>` stays inert).

## Transports

`POST <apiBase><invocationsPath>` with `Accept: text/event-stream, application/json`. The page
reads the `Content-Type`: `text/event-stream` is parsed with a `fetch` stream reader (`data:`
lines, `: ping` comments ignored); anything else is read as `{"events": [...]}`. Both paths were
tested (SSE against FastAPI, JSON against a stub that returns `{"events": [...]}`).

## config.json

```json
{
  "apiBase": "",
  "invocationsPath": "/invocations",
  "auth": {
    "enabled": false,
    "issuer": "",
    "clientId": "",
    "scope": "openid",
    "tokenUse": "access",
    "redirectUri": "",
    "authorizationEndpoint": "",
    "tokenEndpoint": "",
    "logoutEndpoint": "",
    "logoutRedirectParam": "logout_uri"
  }
}
```

| Field | Meaning |
|---|---|
| `apiBase` | Origin and stage path of the API, no trailing slash. `""` means the page's own origin. |
| `invocationsPath` | Route that takes the contract. `/invocations` everywhere; AgentCore needs its full invocation path (see below). |
| `auth.enabled` | `false`: no sign-in, no header. `true`: the page asks for sign-in before it calls the API. |
| `auth.issuer` | OIDC issuer URL; endpoints come from `<issuer>/.well-known/openid-configuration`. |
| `auth.clientId` | Public app client id (no secret). |
| `auth.scope` | Space-separated scopes. Cognito: `openid`, plus the resource-server scope if the API authorizer asks for one. |
| `auth.tokenUse` | `access` (default) or `id`: which token goes in `Authorization: Bearer`. |
| `auth.redirectUri` | Optional. Default is the page's own URL (`origin + pathname`); it must be in the client's allowed callback URLs. |
| `auth.authorizationEndpoint`, `tokenEndpoint`, `logoutEndpoint` | Optional overrides when discovery is not available. |
| `auth.logoutRedirectParam` | Query parameter that carries the post-logout URL. Cognito: `logout_uri` (default). |

Values per deployment (fill the real URLs after deploy; nothing here is secret, but keep account
ids out of committed files):

| Deployment | `apiBase` | `invocationsPath` | `auth` |
|---|---|---|---|
| Local FastAPI | `""` | `/invocations` | `{"enabled": false}` |
| Open source on ECS Fargate | `""` if the page is served by the same service, else the service's HTTPS origin | `/invocations` | `enabled: true` with the issuer in front of the service, or `false` if the service is private |
| AWS Lambda (API Gateway) | `https://<api-id>.execute-api.<region>.amazonaws.com/<stage>` | `/invocations` | `enabled: true`, `issuer` `https://cognito-idp.<region>.amazonaws.com/<user-pool-id>`, `clientId` of the SPA app client, `tokenUse` `access` (or `id` if the authorizer has no scopes) |
| AWS AgentCore Runtime | `https://bedrock-agentcore.<region>.amazonaws.com` | `/runtimes/<url-encoded-runtime-arn>/invocations?qualifier=DEFAULT` | same Cognito values; `tokenUse` `access` (the JWT authorizer checks the access token's `client_id`) |

The AgentCore row follows the AgentCore Runtime invocation docs and has not been run from this UI
yet. Browser calls to API Gateway and AgentCore need CORS to allow the page's origin, the
`Authorization` and `Content-Type` headers and `POST`; the deployments must set it.

## Sign-in (OAuth 2.0 authorization code + PKCE)

Plain JavaScript, public client, no secret anywhere ([RFC 7636](https://datatracker.ietf.org/doc/html/rfc7636);
Amazon Cognito [authorization endpoint](https://docs.aws.amazon.com/cognito/latest/developerguide/authorization-endpoint.html)
and [token endpoint](https://docs.aws.amazon.com/cognito/latest/developerguide/token-endpoint.html)).

1. **Sign in** button: discovery, then a random `code_verifier` (48 random bytes) and `state` are
   kept in `sessionStorage`, and the browser goes to `/oauth2/authorize?response_type=code&client_id&redirect_uri&scope&state&code_challenge=<S256>&code_challenge_method=S256`.
2. The IdP redirects back with `?code&state`. The page checks `state`, removes the query from the
   URL, and POSTs `grant_type=authorization_code&client_id&code&redirect_uri&code_verifier`
   (form-encoded) to the token endpoint.
3. The token is sent as `Authorization: Bearer <token>` on every call. A 401 or 403 clears it and
   asks to sign in again. **Sign out** clears it and, when the IdP has an end-session endpoint,
   goes there.

Storage: the access token is in `sessionStorage` (this tab only, gone when the tab closes,
survives a reload so the user is not bounced on every refresh). Memory only would force a
redirect on each reload; `localStorage` would keep the token after the browser closes. No refresh
token is requested or kept, so a stolen tab storage is worth at most the token's lifetime
(Cognito default 60 minutes). The CSP (no inline script, same-origin script only) is what protects
that storage from injected code.

Tested against a local stub IdP: the stub verified `S256(code_verifier) == code_challenge`, the
absence of a client secret, and the `Authorization` header on API calls. It was not run against
a real Cognito user pool.

## Look

Follows strandsagents.com and its `og-image.png`: near-black background with a faint green dot
grid, primary green `#00cc60`, pink `#ff70eb` for small labels, JetBrains Mono (used when
installed, otherwise the system monospace; no web font is loaded). The frog is the Strands pixel
frog: the 39 paths of <https://strandsagents.com/favicon.svg> copied inline, outline only, filled
with the dark-mode green `#00cc60`. Credit: the Strands Agents project; the artwork belongs to its
authors.

## Screenshots

| File | Shows |
|---|---|
| `screenshots/01-toolbox-top.png` | Toolbox session, first answer with its tool call |
| `screenshots/02-toolbox-four-models.png` | One conversation across OpenAI, Anthropic, Bedrock, Ollama; dividers with kept messages; tokens hidden for Ollama |
| `screenshots/03-builder-four-models.png` | Same in Builder mode; the skills panel lists `budget-check` and `trip-itinerary` |
| `screenshots/04-sdk-four-models.png` | Same in SDK mode |
| `screenshots/05-frog-mid-jump-toolbox.png`, `06-frog-mid-jump-builder.png` | The frog in the air between pads right after a model is picked |
| `screenshots/07-auth-signed-out.png`, `08-auth-signed-in.png` | Sign-in flow against the stub IdP (no real token or account shown) |
