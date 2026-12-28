# Run Evidence for a Strands Agent That Switches Models

This folder holds the written record of each time the agent was run against real models, locally and on AWS, with one file per run in [`runs/`](./runs). Automated evals do not exist yet: the folder has no eval code and no scoring.

## What do I need to read the runs?

The files are Markdown. To repeat a run you need the setup of the root `README.md` and `AGENTS.md`: `uv sync --extra dev --extra aws --extra server`, provider keys in the environment, an AWS profile for Bedrock, and `01-agent/tests/live_swap.py`. A hosted turn costs 0.000424 to 0.007068 USD ([`2026-12-27-core-local.md`](./runs/2026-12-27-core-local.md)). The result depends on the models of that day.

## What does the `runs/` folder contain?

| File | Date | Track | What was checked | Result |
|---|---|---|---|---|
| [`2026-12-24-local.md`](./runs/2026-12-24-local.md) | 2026-12-24 | Local, travel pack | `live_swap.py` with OpenAI, Anthropic, Bedrock Nova and Ollama `qwen3:4b`, three modes; traces in Jaeger | `OK: context survived every model switch`; every model name in the traces; no API key in the exported traces |
| [`2026-12-24-local-coding.md`](./runs/2026-12-24-local-coding.md) | 2026-12-24 | Local, coding pack | the same chain with the three MCP servers on | `OK`. Found: Ollama cut a 6,000-token prompt to its default window; fixed with `num_ctx` 16384 |
| [`2026-12-24-web-local.md`](./runs/2026-12-24-web-local.md) | 2026-12-24 | Web UI, local server | Chrome driving `02-web` through four models in each mode, plus XSS, JSON transport and sign-in against a stub identity provider | Dividers matched `messages_kept`; no key or 12-digit number in any response. Not run against a real Cognito pool |
| [`2026-12-24-aws-lambda.md`](./runs/2026-12-24-aws-lambda.md) | 2026-12-24 | AWS, Lambda | `cdk synth`, 401 without a token, `live_swap.py --url`, cold start, logs, traces, browser | `OK`, 0 credential hits in 318 log events. Found two OpenTelemetry layer problems, fixed |
| [`2026-12-24-aws-agentcore.md`](./runs/2026-12-24-aws-agentcore.md) | 2026-12-24 | AWS, AgentCore Runtime | the same gate against the runtime, travel pack | `OK` over SSE, history kept in a new runtime session, 0 hits in 1,572 log events |
| [`2026-12-24-aws-coding.md`](./runs/2026-12-24-aws-coding.md) | 2026-12-24 | AWS, Lambda and AgentCore | coding pack; Strands Box on AgentCore: a test written and run with `shell`, refused `/proc/self/environ`, `curl` and unlisted hosts | `OK` on both; 0 hits in 120,709 log events. Box cancellation not checked; some Lambda 504s were left open |
| [`2026-12-26-aws-lambda-streaming.md`](./runs/2026-12-26-aws-lambda-streaming.md) | 2026-12-26 | AWS, Lambda | a streaming Lambda and shared MCP connections | **Superseded.** The design was removed; the numbers describe that experiment only |
| [`2026-12-27-core-local.md`](./runs/2026-12-27-core-local.md) | 2026-12-27 | Local, core and FastAPI | `live_swap.py` three times, per-user memory and sessions on file storage, Ollama failure cases, malformed input, the FastAPI server over curl | Context survived every switch; builder loaded the skill in 2 of 3 runs. Found a failed-turn bug (fixed later, see `model_swap/runner.py`); cache limit of a session's models documented |
| [`2026-12-27-all-tracks.md`](./runs/2026-12-27-all-tracks.md) | 2026-12-27 | Laptop, Lambda, AgentCore, Lambda MicroVMs (the file also has rows of a host removed later) | every track after the doc-backed review: 401 checks, `live_swap.py --url`, cold start, new runtime session, MicroVM denial checks, an OpenAI, Anthropic, Ollama switch inside one MicroVM, logs | All checks passed after four fixes (the `model_spec` key, the MicroVM image, `lambda:PassNetworkConnector`, a Unicode dash in the check); 0 hits in 22,495 log events. Not run: browser sign-in with the new UI, Strands Box on macOS |
| [`2026-12-28-microvm-signin-modes.md`](./runs/2026-12-28-microvm-signin-modes.md) | 2026-12-28 | Lambda MicroVMs | email-code sign-in applied (Cognito Essentials, SES sender, managed login v2, no MFA), 7 denial checks, a switch OpenAI, Anthropic, Ollama inside one MicroVM in toolbox, builder and sdk | All passed. Not run by a script: a browser sign-in with a received code |
| [`2026-12-28-microvm-cloudfront.md`](./runs/2026-12-28-microvm-cloudfront.md) | 2026-12-28 | Lambda MicroVMs | the page reaches the MicroVM through CloudFront `/mvm/*` (the endpoint rejects a browser CORS preflight) | Model list, denials and an OpenAI, Anthropic, Ollama switch through CloudFront all passed |
| [`2026-12-28-mode-tokens.md`](./runs/2026-12-28-mode-tokens.md) | 2026-12-28 | Local | input and output tokens per mode for the same question, three models | sdk < toolbox < builder for OpenAI and Anthropic; Bedrock Nova counts not explained |

The AWS rows of 2026-12-27 and the MicroVM rows of 2026-12-27 and 2026-12-28 are the latest evidence for the current code.

## Do automated evals exist?

No. The context-retention and trajectory experiments with the Strands Evals SDK are planned and not written. The only automated checks are the offline `pytest` suite, which uses a fake model, and `live_swap.py`, which you run by hand. The Strands Evals SDK is documented at [strandsagents.com](https://strandsagents.com/docs/user-guide/evals-sdk/index.md?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el).

## How do I add a run?

1. Run the check against real providers. Do not use a fake model for evidence.
2. Create `runs/YYYY-MM-DD-<target>.md`, for example `2026-12-28-aws-lambda.md`.
3. Write, in this order: the title with the date and the target; the code state (commit or "uncommitted"); the exact commands with `<your-profile>` instead of a profile name; a results table (check and result); what failed on the way and how it was fixed; a **Not verified** list.
4. Keep real output short. Mask account ids, ARNs, API ids, domains, emails and passwords. Print costs with 6 decimals.
5. If a run replaces an older design, add a **Superseded** note at the top of the old file instead of deleting it.
6. Add a row to the table above and run `gitleaks detect --source . --redact`. Read its exit code before committing.

## Troubleshooting

| Symptom | Resolution |
|---|---|
| `live_swap.py` reports "codeword lost" for one model | Read the model's text first. A model can write the codeword with a Unicode dash; the check accepts any dash since 2026-12-27 |
| Builder mode fails because the first model did not load a skill | Model-dependent: OpenAI used `programmatic_tool_caller` in 1 of 3 runs. Re-run `--modes builder` |
| An Ollama turn takes minutes | Expected on CPU with the coding pack. Measured values are in the 2026-12-24 and 2026-12-27 runs |
| A local run has no Ollama | Point `OLLAMA_HOST` at an unused port (`http://127.0.0.1:9`) and pass `--models` with the other providers, as the 2026-12-27 local run did |

## Security

Evidence files must not contain credentials, account ids or hostnames. See the Security section of the [root README](../README.md).

## License

MIT-0, see [LICENSE](../LICENSE).
