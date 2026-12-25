# 2026-12-24: AWS track with the coding pack, Strands Box on AgentCore Runtime

Account `2226****7169` is masked. Region us-east-1. Stacks `ModelSwapBase` (unchanged), `ModelSwapLambda`,
`ModelSwapAgentCore`. Pack: `coding` (`instructions.md`, `tools/`, nine skills, `mcp.json` with AWS Knowledge,
DeepWiki, Context7). Box v0.4.1 (`box-v0.4.1-linux-arm64.tar.gz`, SHA-256 checked against the release's
`SHA256SUMS.txt`). Costs are model tokens as reported by the `metrics` events.

## Packages

| Target | Unzipped | Zipped | Limit |
|---|---|---|---|
| Lambda | 124 MB | 41.0 MB | 250 MB unzipped with layers |
| AgentCore, without Box | 183 MB | 65.5 MB | 750 MB unzipped, 250 MB zipped |
| AgentCore, with Box | 251 MB | not measured | same |

Both packages contain `pack/mcp.json`.

## Lambda (`ModelSwapLambda`)

- No token: `401`.
- `live_swap.py --url <ApiUrl> --models openai/gpt-6-luna,anthropic/claude-haiku-5-5,bedrock/us.amazon.nova-2-lite-v1:0,bedrock/openai.gpt-oss-120b-1:0`:
  `OK: context survived every model switch` in toolbox, builder and sdk, 49 s, $0.034927. Every turn after the
  first reported `model_switched` with growing `messages_kept`; every model repeated `ORCA-731`.
- MCP: `action: agent` lists 13 tools in toolbox (`check_python_syntax`, five `aws_knowledge_*`, three
  `deepwiki_*`, two `context7_*`, `retrieve_context`, `manage_background_task`), 14 in builder, 11 in sdk. The
  function log shows `Negotiated protocol version` from all three servers.
- `cold-start-check.py`: `OK: history survived a cold start` (Bedrock turn on a new environment, 8.7 s).
- 29 s timeout, 18 MCP-heavy turns (3 modes x 3 models x 2 prompts, one turn per new session):

| Prompt | Results |
|---|---|
| AWS docs (Lambda runtimes for Python 3.13) | 9 of 9 answered, 4.9 s to 21.4 s |
| DeepWiki + Context7 | 4 of 9 answered (slowest 28.5 s), **5 returned 504 at 29.3 s** (OpenAI in all three modes, Anthropic in builder and sdk) |

  The longest init was 4.6 s (`Init Duration` in `REPORT`).

## AgentCore (`ModelSwapAgentCore`), first without Box

- No token: `401`. Gate green in three modes. `agentcore-session-check.py`: `OK: history survived a new
  runtime session`.
- The same 18 MCP-heavy turns: 18 of 18 answered, slowest 36.2 s (SSE, no 29 s limit).

## AgentCore with Strands Box (`BOX=on`, final build)

- Runtime facts (probe, then disabled): uid 991, gid 991, no effective capabilities, aarch64, kernel
  `6.1.189-236.400.amzn2023.aarch64.microvm`, glibc 2.34, `/usr/bin/python3` 3.13.16, `unshare -Ur true` ok,
  `strands-box 0.4.1` loads.
- No token: `401`.
- `live_swap.py --url` with the four models: `OK: context survived every model switch` in toolbox, builder and
  sdk, $0.034808. Builder mode used `shell` (Anthropic turn: `tools=['shell', 'shell', 'shell']`).
- `agentcore-session-check.py`: `OK: history survived a new runtime session`.
- `action: agent`, builder: `shell`, `read`, `write`, `edit`, `programmatic_tool_caller`, then the MCP tools and `skills`.
- Builder turn, Claude Haiku 5.5: wrote `stats.py` and `test_stats.py` and ran them with the `shell` tool:

  ```text
  cat > stats.py <<'EOF' ... EOF
  cat > test_stats.py <<'EOF' ... EOF
  python3 test_stats.py; echo "exit_code=$?"
  -> PASSED
     exit_code=0
  ```

- Refusals, same session, each command one `shell` call:

| Command | Result |
|---|---|
| `cat /proc/self/environ` | `policy denied this operation on '/proc/self/environ' [default-deny]` |
| `curl -s https://example.com` | `policy denied this operation on 'curl' [default-deny]` (exit 126) |
| `python3 -c "urllib.request.urlopen('https://example.com')"` | `OSError: Tunnel connection failed: 403 Forbidden`; decision `deny net:connect example.com:443 <default-deny>` |
| `head -3 /var/task/entrypoint.py` | `policy denied this operation on '/var/task/entrypoint.py' [default-deny]` |
| `python3 -c "open('/var/task/entrypoint.py')"` | `FileNotFoundError` (outside the tool's grants) |

- A real `python3` child that reads its own `/proc/self/environ` sees only Box placeholders: the provider
  variables carry `sk-ant-...` placeholders and the AWS variables carry the AWS documentation example values.
  No real credential is in the workload.
- Traces: CloudWatch `aws/spans` holds the agent's spans with service `model-swap-agentcore-box`
  (`invoke_agent Strands Agents`, `chat`, `execute_event_loop_cycle`, `gen_ai.request.model`) and Box's
  `strands-box` control and policy records.
- `check-logs.py` over the Lambda function log, `/model-swap/lambda/spans`, the AgentCore runtime log and
  `aws/spans`, last 240 minutes: `scanned 120709 log events in 4 log group(s): 0 hits`.
- Box overhead: a `Say pong.` turn reported 358 to 646 ms of model latency and took about 9.5 s end to end,
  of which about 2 s was fetching a token. Box start, imports and three MCP handshakes take about 7 s.

Problems found on the way and fixed (each was a refusal from Box on the real runtime):

1. `policy compares an inert literal`: a path under HOME must be spelled `~/`. The policy names only the workspace.
2. `contains a credential store but does not name its exact anchor`: HOME is no longer a filesystem grant.
3. `Linux cannot enforce write-only access`: TMPDIR has `read` and `write`.
4. Monty `ModuleNotFoundError: No module named 'calc'`: `monty = false` plus `[tool.python3]`.
5. `env name "OTEL_EXPORTER_OTLP_PROTOCOL" is set by the box itself`: removed.
6. Anthropic `403 blocked by egress control`, reason `no phantom token found at the harness credential location`:
   the anthropic SDK of `uv.lock` sends `Authorization: Bearer`, so the route keeps the default header.

## Web UI (real Chrome, Cognito hosted sign-in)

- `04-aws/screenshots/lambda-ui-coding.png`: toolbox, OpenAI then Anthropic then Nova; Nova names the error line
  and `ORCA-731`.
- `04-aws/screenshots/agentcore-box-ui-coding.png`: builder inside Box; the test printed `PASSED`, Nova recalls it
  and `ORCA-731`. In this run Claude reported that `avg.py` had disappeared between turns: the request landed
  on another microVM (no runtime session header), so the workspace was new. After `rm` was refused, it deleted a
  file with `python3 -c "os.remove(...)"`. That led to the policy change that grants delete and move inside the
  workspace, to match what `python3` can already do there.
- One console error on both: a `404` for a resource the page asks for. It does not affect the page.

## Not verified

- Box cancellation, timeout and forced-termination cleanup (`cloud-deployments.md`, "Check the deployment" 4 to 6).
- The Lambda 504s are open, not fixed.
