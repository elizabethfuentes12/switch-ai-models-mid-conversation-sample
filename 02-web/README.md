# Switch AI Models Mid-Chat: Static Web UI for a Strands Agent

This static page lets you change the model between two questions and shows the new model answering from the same conversation. It is a handful of files with no framework, no build step and no third-party script, and it talks only to the contract in [docs/API.md](../docs/API.md), so the same files work against the laptop server and against any backend that implements that contract. This repository tests them with the laptop server, Amazon API Gateway with AWS Lambda, Amazon Bedrock AgentCore Runtime and AWS Lambda MicroVMs.

![The 02-web page served by the deployment's own site: FastAPI on a laptop, or CloudFront and S3 on AWS, one site per option, with a /mvm/* route for MicroVMs. Sign-in goes through Cognito with a one-time code emailed by Amazon SES; the page then calls the back end named in config.json](images/architecture.png)

## What do I need before I start?

- Python 3.13 and [uv](https://docs.astral.sh/uv/), to run the local server (`uv sync --project 01-agent --extra dev --extra aws --extra server` from the repo root).
- A `.env` file at the repo root with at least one provider key (`OPENAI_API_KEY` or `ANTHROPIC_API_KEY`). For Bedrock models, also AWS credentials with Amazon Bedrock model access and `BEDROCK_ENABLED=true` in `.env` (the server does not set it). Never commit this file.
- A current Chrome, Edge, Firefox or Safari. The page uses `fetch` streams, `crypto.subtle` and `TextDecoderStream`.

## What does the page show?

| Part | What you see |
|---|---|
| Pond | One pixel lily pad per provider. The frog jumps to the pad of the model that will answer: when a session starts, when you pick a model, and when the server confirms a switch. A mode change spins it. `prefers-reduced-motion` turns the animation off. |
| Chat | Streamed text, one card per answer with the model name and its kind (hosted API, managed Amazon Bedrock, open weights on your hardware). Tool calls are listed with state, input and result. |
| Footer of each answer | Latency, messages in context, tokens in and out, and cost. Input tokens include cached tokens because the price covers them. Models with `show_tokens: false` show "tokens hidden". If the price list has no entry for a model, the page says "no price data" and never shows `0`. |
| Switch divider | `Switched from A to B · N messages kept`, where N is `messages_kept` from the server. |
| Side panel | Totals per model (turns, median time, time to first text, tokens per second, tokens, cost), the context size, and the tools and skills the model gets in the chosen mode (`{"action":"agent"}`). |
| Mode list | Toolbox, Builder, SDK agent. A mode change starts a new session id, as [docs/API.md](../docs/API.md) requires. |
| Model list | Filled from `{"action":"models"}`. Unavailable models are disabled. |

Model text goes into the page only through `textContent`. A small markdown subset (paragraphs, lists, headings as bold, code fences, `code`, `**bold**`) is built from DOM nodes, so HTML in an answer is shown as text. `app.js` has no `innerHTML`, `eval` or `document.write`. A hand test with a stubbed answer containing `<img onerror>` showed it as text; no automated test covers it.

## How does the page measure response time?

The totals table has one row per model, with these columns:

- **Time (median):** median time from pressing Send to the `metrics` event, the last event of a turn.
- **First text:** median time from pressing Send to the first `text` event.

Both are measured in the browser with `performance.now()`, so they share a clock and include what the user waits for: the network, the build of a new session's agent (it connects the MCP servers) and tool calls. The server's own `latency_ms` starts after the agent is built, so the page does not use it.
- **Tokens/s (approx.):** output tokens divided by turn time, summed over the turns of that model. Tool calls and waits count as turn time, so the value is lower than the model's real generation speed.
- **Tokens in/out and cost:** sums from the `metrics` events. Open-weights models on your hardware show "hidden" and "n/a".

## What does the compare page do?

`compare.html` (linked from the chat page header, opens in the same tab so the sign-in token carries over) runs the same prompts on several models and compares them.

1. Pick a mode, the models (unavailable ones are disabled), one prompt per line (two examples that use tools are prefilled) and 1 to 5 runs.
2. Tick the cost warning. The page shows the number of calls (models × prompts × runs, at most 100). **Every call is a real model turn and costs money**, and a tool-using turn makes several model requests.
3. Each (model, prompt, run) runs in its own new session, 1 to 3 at a time. A failed call is recorded and the run goes on. Stop ends the run after the calls in flight.
4. The results show the run time and mode, a summary per model (median, min and max of time and first text, median tokens/s, token and cost totals and per turn, success rate, tools called), two bar charts (median time, average cost) with the value written on each bar, and the answer, tool calls and numbers of every call.
5. Download JSON or CSV. The files are built in the browser. CSV cells that start with `=`, `+`, `-` or `@` get a leading apostrophe.

## How do I run it on my laptop?

Start the server from the root README: [How do I run it on my laptop?](../README.md#how-do-i-run-it-on-my-laptop). It serves `02-web/` at `/`.

With the default `config.json` the page calls its own origin and sends no `Authorization` header. Open it through a server: `file://` does not work because `fetch("config.json")` and the API calls need an origin.

To serve the files from another folder, set `WEB_DIR` (read by `03-open-source/server/app.py`).

## What is in each file?

| File | What it does |
|---|---|
| `index.html` | The page. A `Content-Security-Policy` meta tag, no inline script or style, and the frog as inline SVG so CSS can recolor it. |
| `client.js` | Shared by both pages: config loading, sign-in, the MicroVM broker and `invoke()` (SSE and JSON). |
| `app.js` | Chat page: rendering, session and model handling, totals. |
| `compare.html`, `compare.js` | The compare page. |
| `style.css` | Look, the pond and the frog animation (CSS only). |
| `config.json` | Where the API is and how to sign in. Read at page load with `cache: "no-store"`, so the same code files work for every deployment. Holds no secret. |
| `demo/record_demo.py` | Opt-in tool that records the root README GIFs. Not part of the page. |

## What does `config.json` contain?

`app.js` reads these keys. Missing keys fall back to: same-origin API, `/invocations`, no sign-in.

```json
{
  "apiBase": "",
  "invocationsPath": "/invocations",
  "auth": {
    "enabled": false,
    "issuer": "",
    "clientId": "",
    "scope": "openid",
    "redirectUri": "",
    "logoutEndpoint": ""
  },
  "broker": { "url": "", "proxyPath": "" }
}
```

| Key | Meaning |
|---|---|
| `apiBase` | Origin and stage path of the API, no trailing slash. `""` means the page's own origin. |
| `invocationsPath` | Route that takes the contract. `/invocations` on the laptop server, API Gateway and the MicroVM server. AgentCore needs its full invocation path. |
| `auth.enabled` | `false`: no sign-in and no header. `true`: the page asks you to sign in before it calls the API. |
| `auth.issuer` | OIDC (OpenID Connect) issuer URL. The page reads the authorization and token endpoints from `<issuer>/.well-known/openid-configuration` ([Cognito endpoints](https://docs.aws.amazon.com/cognito/latest/developerguide/federation-endpoints.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)). |
| `auth.clientId` | Public app client id. No client secret. |
| `auth.scope` | Space-separated scopes. Default `openid`. The API Gateway Cognito authorizer in `04-aws` needs `aws.cognito.signin.user.admin` in the access token. |
| `auth.redirectUri` | Optional. Default is the page's own URL (`origin + pathname`). It must be in the app client's allowed callback URLs. |
| `auth.logoutEndpoint` | Optional. The Cognito `https://<domain>/logout` URL. The page adds `client_id` and `logout_uri` ([logout endpoint](https://docs.aws.amazon.com/cognito/latest/developerguide/logout-endpoint.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)), and `logout_uri` must be an allowed sign-out URL. Without it, Sign out only clears the token and reloads the page. |
| `broker.url` | Optional. When set (MicroVM deployment), the page first asks this URL, with the access token, for your MicroVM `endpoint` and `token`. |
| `broker.proxyPath` | With `broker.url`. The page calls `<proxyPath>/<microvm-id>/invocations` on its own origin with the `X-aws-proxy-auth` header, and CloudFront sends it to the MicroVM. A direct call from the page would be cross-origin, and the MicroVM endpoint rejects the CORS preflight because a preflight carries no token. |

Browser calls to API Gateway and AgentCore need CORS (cross-origin resource sharing) that allows the page's origin, the `Authorization` and `Content-Type` headers, and `POST`. Each deployment sets it. MicroVM calls are same-origin and need no CORS.

## How does each deployment publish the page?

| Deployment | Who writes `config.json` | What it sets |
|---|---|---|
| Any container platform | You write `config.json`. | `apiBase` is your gateway origin, `auth.enabled` follows your proxy. |
| Laptop | You. The committed file is the default. | `apiBase` `""`, `auth.enabled` `false`. |
| AWS Lambda behind API Gateway | `04-aws/scripts/deploy-ui.sh lambda` (its own site) | `apiBase` is the API URL from the `ModelSwapLambda` stack output, `invocationsPath` `/invocations`, Cognito `issuer`, `clientId`, `scope` `openid aws.cognito.signin.user.admin`, `redirectUri` the CloudFront URL, `logoutEndpoint`. |
| Amazon Bedrock AgentCore Runtime | `04-aws/scripts/deploy-ui.sh agentcore` (its own site) | `apiBase` `https://bedrock-agentcore.<region>.amazonaws.com`, `invocationsPath` `/runtimes/<url-encoded-runtime-arn>/invocations?qualifier=DEFAULT`, same Cognito values as above. |
| AWS Lambda MicroVMs | OpenTofu, `aws_s3_object.config` in `03-open-source/opentofu/web.tf` | `invocationsPath` `/invocations`, `broker.url` the broker's `session` route, `broker.proxyPath` `/mvm`, Cognito `issuer`, `clientId`, `scope` `openid email`, `logoutEndpoint`. No `apiBase`: the MicroVM id comes from the broker. |

The AWS track command, from the repo root:

```bash
AWS_PROFILE=<your-profile> bash 04-aws/scripts/deploy-ui.sh lambda      # and: agentcore (each to its own site)
```

The script copies only the page files (`index.html`, `compare.html`, `client.js`, `app.js`, `compare.js`, `style.css`), writes `config.json` from the stack outputs, syncs them to that option's private Amazon S3 bucket and invalidates the Amazon CloudFront cache. The README and `demo/` stay unpublished. It points the page at one deployment at a time; run it again with the other target to switch. Step order and the rest of the AWS deploy: [04-aws/README.md](../04-aws/README.md).

The MicroVM track uploads the same six page files and the generated `config.json` with `tofu apply` (variable `publish_web`, default `true`). Commands: [03-open-source/README.md](../03-open-source/README.md).

AgentCore sessions: when `apiBase` contains `bedrock-agentcore`, the page sends `X-Amzn-Bedrock-AgentCore-Runtime-Session-Id` (the session id padded to 33 characters) so a conversation keeps the same AgentCore session and workspace files. Other targets do not receive the header.

## How does sign-in work?

The page runs the OAuth 2.0 authorization code flow as a public client, with PKCE (Proof Key for Code Exchange, [RFC 7636](https://datatracker.ietf.org/doc/html/rfc7636)) and no secret anywhere. Amazon Cognito documents the [authorization endpoint](https://docs.aws.amazon.com/cognito/latest/developerguide/authorization-endpoint.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) and the [token endpoint](https://docs.aws.amazon.com/cognito/latest/developerguide/token-endpoint.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el).

1. You press **Sign in**. The page fetches the OIDC discovery document, creates a random `code_verifier` (48 random bytes) and a `state`, keeps both in `sessionStorage`, and goes to the authorization endpoint with `response_type=code`, `code_challenge` (S256) and `code_challenge_method=S256`.
2. The identity provider redirects back with `?code&state`. The page checks `state`, removes the query from the URL, and POSTs `grant_type=authorization_code`, `client_id`, `code`, `redirect_uri` and `code_verifier` (form-encoded) to the token endpoint.
3. The page sends the **access token** as `Authorization: Bearer <token>` on every call. It never sends the ID token, because the API authorizers check access-token claims (scope for API Gateway, `client_id` for AgentCore). A 401 or 403 clears the token and asks you to sign in again.
4. **Sign out** clears the token and, if `auth.logoutEndpoint` is set, goes to the Cognito `/logout` URL.

The access token lives in `sessionStorage`: it survives a reload, disappears when the tab closes and is not shared with other tabs. The page requests no refresh token, so a stolen token works for at most its lifetime (Cognito default: 60 minutes). The [IETF guidance](https://datatracker.ietf.org/doc/draft-ietf-oauth-browser-based-apps/) prefers memory only; this page keeps the token in `sessionStorage` so a reload does not force a new sign-in. The Content-Security-Policy (CSP) in [Why is `connect-src` a list of AWS domains?](#why-is-connect-src-a-list-of-aws-domains) limits injected script.

On the MicroVM deployment (AWS Lambda MicroVMs) the access token goes to the broker, which returns a 30-minute MicroVM token for port 8080. The page keeps that token in memory only and asks again a minute before it expires, or when the MicroVM answers 403, 404 or 502.

Not covered by a browser test: sign-in against Cognito. A local stub identity provider covers the PKCE check (`S256(code_verifier) == code_challenge`), the absence of a client secret and the `Authorization` header.

## How does the page talk to the API?

`POST <apiBase><invocationsPath>` with `Accept: text/event-stream, application/json`. The page reads the response `Content-Type`:

| Content-Type | How the page reads it | Who answers this way |
|---|---|---|
| `text/event-stream` (SSE, server-sent events) | A `fetch` stream reader parses `data:` lines and ignores `: ping` comments. | Laptop server, AgentCore, MicroVM server |
| anything else | One JSON document `{"events": [...]}`. | AWS Lambda (buffered handler) |

The events are the ones in [docs/API.md](../docs/API.md): `models`, `agent`, `model_switched`, `text`, `tool_use`, `tool_result`, `result`, `metrics`, `error`. The page ignores any other `type`.

## Why is `connect-src` a list of AWS domains?

Both pages carry the policy as a `<meta http-equiv>` tag. Its `connect-src` is:

```
connect-src 'self' https://*.amazonaws.com https://*.amazoncognito.com
```

`config.json` is read at run time, so the API and identity hosts are not known when the HTML is written, and a meta policy cannot be generated per deployment without a build step. The narrowest static list that covers every deployment here is:

| Source | Covers |
|---|---|
| `'self'` | Laptop server, same-origin API |
| `https://*.amazonaws.com` | API Gateway `execute-api`, AgentCore `bedrock-agentcore`, the Cognito issuer `cognito-idp` |
| `https://*.amazoncognito.com` | The Cognito hosted domain and token endpoint |

This list is still wider than the exact origins. Script injected past `script-src` could send data to any AWS-hosted host, including one an attacker owns.

To pin exact origins, send a `Content-Security-Policy` HTTP header from the server or the CloudFront response headers policy with `connect-src 'self' <api origin> <issuer origin> <cognito domain>`. The browser enforces the meta policy and the header together, so the stricter one wins. A header can also carry `frame-ancestors`, which a meta tag cannot; the `04-aws` base stack sets `frame-ancestors 'none'` that way, and the MicroVM track's CloudFront sends the whole `<meta>` policy plus `frame-ancestors 'none'` as a header (`03-open-source/opentofu/web.tf`, `local.page_csp`), so a change to the meta tag needs the same change there. MDN: [`connect-src`](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Content-Security-Policy/connect-src), [`frame-ancestors`](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Content-Security-Policy/frame-ancestors).

If your API or identity provider is not on AWS, replace the AWS sources in the `connect-src` meta tag with your own origins.

## Where does the frog come from?

The frog is the Strands pixel frog: the paths of [strandsagents.com/favicon.svg](https://strandsagents.com/favicon.svg?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el), copied inline and filled with the primary green. The favicon lives in the Apache-2.0 [strands-agents/docs](https://github.com/strands-agents/docs/tree/main/site/public) repository (`site/public/favicon.svg`); the Strands Agents project made the artwork.

## Troubleshooting

| Symptom | Resolution |
|---|---|
| Blank page or "Could not load the model list" when opened as `file://` | Open the page through a server, for example the uvicorn command above. |
| Model list is empty or every model is disabled | The server has no usable provider. Check the keys in `.env` or the Bedrock access of your AWS profile, then reload. |
| Status says "Sign in to start." | `auth.enabled` is `true`. Press Sign in. On the laptop, set `auth.enabled` to `false` in `config.json`. |
| "Sign-in failed: state mismatch" | The `state` kept in `sessionStorage` is gone (another tab, or a private window that cleared it). Press Sign in again from one tab. |
| "Sign-in failed: token endpoint answered 400" | `auth.redirectUri` (or the page URL) is not in the app client's allowed callback URLs, or `clientId` is wrong. |
| "OIDC discovery failed" | `auth.issuer` is wrong or blocked. Open `<issuer>/.well-known/openid-configuration` in the browser. |
| "Not authorized (HTTP 401)" or 403 after sign-in | The token expired, or the scope is missing. The API Gateway authorizer needs `aws.cognito.signin.user.admin` in `auth.scope`. Sign in again. |
| Browser console shows a CORS or CSP `connect-src` error | CORS: the API must allow the page origin, `Authorization`, `Content-Type` and `POST`. CSP: the API host must match one of the three `connect-src` sources, or you must edit the meta tag. |
| Old `config.json` after a deploy | Run `deploy-ui.sh` again (it invalidates CloudFront) and hard-reload. |
| "Starting your MicroVM…" for a minute | The broker retries every 5 seconds, up to 8 times, while your MicroVM starts. Try again after it ends. |
| Sign out reloads the page but you stay signed in at the identity provider | Set `auth.logoutEndpoint` to the Cognito `/logout` URL and allow the page URL as a sign-out URL. |

## FAQ

### Can I use this page with my own agent backend?

Yes, if the backend implements `POST /invocations` with the `turn`, `models` and `agent` actions of [docs/API.md](../docs/API.md) and answers as SSE or as `{"events": [...]}`. Set `apiBase` in `config.json`.

### Why no framework or build step?

The page is a few small files and a build would add a toolchain to a sample about model switching. The side effect is that the Content-Security-Policy cannot be generated per deployment (see above).

### Does the page store my conversation?

No. The conversation lives on the server, keyed by the session id shown in the header. The browser keeps the access token in `sessionStorage` and nothing else.

### Why are tokens and cost hidden for some models?

The server marks open-weights models that run on your hardware with `show_tokens: false`, because there is no per-token price to show.

### Where do the models come from?

From the allowlist `01-agent/model_swap/models.json` (read by `registry.py`), through `{"action":"models"}`. The page does not hold a model id.

## References

- [RFC 7636: PKCE](https://datatracker.ietf.org/doc/html/rfc7636)
- [MDN: Content Security Policy](https://developer.mozilla.org/en-US/docs/Web/HTTP/Guides/CSP)

---

## Security

See [Security](../README.md#security) in the root README.

---

## License

MIT-0. See [LICENSE](../LICENSE).
