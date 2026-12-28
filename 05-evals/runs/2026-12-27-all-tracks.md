# 2026-12-27: every track after the doc-backed review

Code: commit `b0256fc` plus the fixes found by these runs (below). Region us-east-1. Real models only.
Ollama was not run on the laptop (owner's request); it ran only in the cloud (Fargate, Lambda MicroVM).
Model chain where Ollama is absent: `openai/gpt-6-luna`, `anthropic/claude-haiku-5-5`,
`bedrock/us.amazon.nova-2-lite-v1:0`, `bedrock/openai.gpt-oss-120b-1:0` (one provider per turn).

## Found by the runs and fixed

1. Every turn with a tool call failed with `EventLoopException` (local run, then Lambda and AgentCore). Cause:
   the SDK tool executor writes `agent.model` into `invocation_state["model"]` before each tool call
   (`strands/tools/executors/_executor.py`), the key the sample used for the chosen model. The key is now
   `model_spec` (`registry.INVOCATION_KEY`); offline test `test_model_choice_survives_a_tool_call_in_the_turn`
   fails with the old key and passes with the new one. The Lambda and AgentCore packages were rebuilt and
   redeployed after the fix.
2. Lambda MicroVM image never became ready (2026-12-26): `OLLAMA_HOST` without a scheme was read as a URL by
   `microvm/main.py`. Fixed (`OLLAMA_URL`); the image built in 9 min.
3. The MicroVM broker got `AccessDeniedException` on `RunMicrovm`: the role lacked
   `lambda:PassNetworkConnector` on the two AWS-managed connectors (Service Authorization Reference, AWS
   Lambda, `RunMicrovm` dependent actions; the MicroVMs guide's table does not list it). Added to `iam.tf`.
4. `live_swap.py` reported "codeword lost" when gpt-oss-120b wrote `ORCA‑731` with U+2011; the check now
   accepts any Unicode dash.

## Results

| Target | Check | Result |
|---|---|---|
| Laptop (in process, MCP on) | `live_swap.py`, three modes, chain above | OK, context survived every switch (`.scratch/live-local-2026-12-27.log`) |
| Lambda (API Gateway REST, buffered) | no token | 401 |
| Lambda | `live_swap.py --url`, three modes | OK after fix 1 (toolbox re-run after fix 4) |
| Lambda | `cold-start-check.py` | OK, history survived a new execution environment |
| AgentCore Runtime (Box on) | no token | 401 |
| AgentCore | `live_swap.py --url`, three modes | OK, builder used `shell` inside Box |
| AgentCore | `agentcore-session-check.py` | OK, history survived a new runtime session (`model_switched`, 2 messages kept) |
| Lambda MicroVMs | `check-denials.sh` | broker 401 without and with a forged token; two users, two MicroVMs; MicroVM 403 without a token, 403 on the hooks port, 403 with the other user's token, 200 with its own |
| Lambda MicroVMs | switch inside one MicroVM | OpenAI, then Anthropic (2 kept), then `ollama/qwen3:4b` in the MicroVM (4 kept, 37 s): all recalled the codeword |
| ECS Fargate | no password, wrong password | 401, 401 |
| ECS Fargate | headers with password | `X-Frame-Options: DENY`, `Content-Security-Policy: frame-ancestors 'none'`, HSTS, nosniff; `README.md` 404 (only the page files are served) |
| ECS Fargate | deployment | task definition 5, circuit breaker on, rollout COMPLETED |
| ECS Fargate | `live_swap.py --url`, default chain with `ollama/qwen3:4b` last (in the task, CPU) | OK in three modes; Ollama turns 407 s, 573 s, 204 s |
| Logs | `check-logs.py` on Lambda function and spans, AgentCore runtime, MicroVM broker, ECS (last 120 min) | 22,495 events, 0 hits |

Observed, cause not verified: on Fargate the Ollama turn of toolbox and builder reported `messages: 6` after
`messages_kept: 10`, so the history was shortened in that turn (the router's first candidate there is Ollama,
16,384-token window, and the harness context manager runs on it); the codeword was still recalled.

Not run: browser sign-in against Cognito with the new UI (`browser-check.py` needs Playwright, not installed
here); Strands Box on macOS.
