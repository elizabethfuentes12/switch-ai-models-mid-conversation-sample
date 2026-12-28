# 2026-12-28: MicroVM page through CloudFront `/mvm/*`

Problem: after sign-in the page showed no model list. The MicroVM answered `{"action":"models"}` with 200 by
script, but the browser first sends a CORS preflight (`OPTIONS`) without `X-aws-proxy-auth`, and the MicroVM
endpoint answered it with 403 `x-aws-proxy-error: UNAUTHORIZED`. Scripts send no preflight, so earlier checks passed.

Fix (`03-open-source/04-opentofu-microvm/web.tf`): the page calls `/mvm/<microvm-id>/...` on its own CloudFront
origin, and a CloudFront Function (`updateRequestOrigin`) sends it to `<microvm-id>.lambda-microvm.us-east-1.on.aws`.
`tofu apply`: 1 added, 5 changed, 0 destroyed.

| Check, through CloudFront | Result |
|---|---|
| `config.json` `broker.proxyPath` | `/mvm` |
| `POST /mvm/<id>/invocations` `models`, with the MicroVM token | 200, SSE, 7 models |
| Same without a token | 403 |
| `/mvm/not-an-id/ping`, `/mvm/example.com/ping` | 404 (the function routes only MicroVM ids) |
| Hooks port 9000 with a user token | 403 |
| toolbox: OpenAI told a codeword, then Claude Haiku, then `ollama/qwen3:4b` asked for it | both recalled it; `model_switched` on each switch; the Ollama turn took 43 s, longer than CloudFront's 30 s default, and the SSE ping kept it open |

The Lambda and AgentCore UIs were checked the same day for the same problem: both answer the preflight (204 and 200).
Not run: a browser session with a received email code.
