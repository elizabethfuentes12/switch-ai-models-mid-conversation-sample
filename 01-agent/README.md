# Switch AI Model Per Turn, Keep Context: Strands ModelRouter

Changing the LLM in the middle of a conversation usually means a new agent and an empty history. This agent core builds one Strands harness agent per session and names the model on every turn, so OpenAI, Anthropic, Amazon Bedrock and Ollama answer from the same messages.

![Diagram of the agent core: a request enters api.py, runner.py validates it and finds or builds the agent for the user and session, the agent's ModelRouter serves the model named for the turn, and the session store keeps the messages and the last model](images/architecture.png)

The agent is a [Strands Agents](https://strandsagents.com/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) harness agent, called "the agent" below.

## What do I need before I start?

- Python 3.13 and [uv](https://docs.astral.sh/uv/).
- Familiarity with the Strands Agents SDK: agents, tools and model providers.
- At least one usable model: `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, AWS credentials with Amazon Bedrock access plus `BEDROCK_ENABLED=true`, or an Ollama server with `qwen3:4b` pulled.

## How do I run a turn on one model, then another?

From the repo root:

```bash
uv sync --project 01-agent --extra dev --extra aws --extra server
(cd 01-agent && .venv/bin/pytest)          # offline unit tests, a fake model, no network
```

Run two turns of one session on two providers. The snippet calls `runner.run_turn`, as `01-agent/tests/live_swap.py` does, and needs both keys. A run costs under 0.05 USD:

```bash
export OPENAI_API_KEY=<your-openai-key>
export ANTHROPIC_API_KEY=<your-anthropic-key>
01-agent/.venv/bin/python - <<'PY'
import asyncio
from model_swap import runner

async def turn(prompt: str, model: str) -> None:
    async for event in runner.run_turn("demo-1", prompt, "toolbox", model):
        print(event)

async def main() -> None:
    await turn("My project codeword is ORCA-731. Remember it.", "openai/gpt-6-luna")
    await turn("What is my codeword?", "anthropic/claude-haiku-5-5")

asyncio.run(main())  # one event loop: the cached agent's clients are tied to it
PY
```

The second turn prints a `model_switched` event with `messages_kept`, and the Anthropic model answers with the codeword. Sessions live in memory by default, so both turns must run in one process and one event loop.

## What is in this folder?

| Path | What it does |
|---|---|
| `model_swap/registry.py` | Allowlist, availability checks, one builder per provider, `UserChoice` strategy, `build_router()` |
| `model_swap/models.json` | Default allowlist: seven models, each with `spec`, `label` and `kind` (`api`, `managed`, `local`) |
| `model_swap/agent.py` | `build_agent(mode, session_id, user_id)`: the three modes, pack loading, MCP, memory |
| `model_swap/runner.py` | `run_turn`: input checks, agent cache, switch detection, limits, wire events, `describe_agent` |
| `model_swap/api.py` | `handle(body, user_id)`: the request contract (actions `turn`, `models`, `agent`) |
| `model_swap/state.py` | Session storage (`memory`, `file`, `dynamodb`), per-user namespace, long-term memory |
| `model_swap/secrets.py` | Credential lookup (environment, then AWS Secrets Manager) and redaction |
| `model_swap/telemetry.py` | OpenTelemetry (OTel) export through OTLP (OpenTelemetry Protocol) |
| `packs/coding/` | Default pack: `instructions.md`, `tools/code.py`, seven skills, `mcp.json` |
| `packs/travel/` | Second pack and test fixture: one tool (`trip_dates`), two skills |
| `tests/` | Offline unit tests, `live_swap.py`, `live_core.py`, `show_agent.py` |

## How does the model switch work?

The agent's model is a [`ModelRouter`](https://strandsagents.com/docs/user-guide/sdk/model-providers/model-routing/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) over every usable allowlisted model. Each turn passes the model name in `invocation_state`, and the routing strategy serves that candidate. The messages stay on the agent, so the model that answers is the only thing that changes.

The strategy, from `model_swap/registry.py`:

```python
INVOCATION_KEY = "model_spec"


class UserChoice:
    async def select(self, context: RoutingContext, **kwargs: Any) -> RoutingCandidate | None:
        if context.attempts:
            return None
        name = context.invocation_state.get(INVOCATION_KEY)
        for candidate in context.candidates:
            if candidate.name == name:
                return candidate
        raise ModelUnavailable(f"{name!r} is not available here")
```

The router, from `build_router()`:

```python
return ModelRouter(
    [RoutingCandidate(build_model(i.spec), name=i.spec) for i in usable], strategy=UserChoice()
)
```

And the call in `run_turn` (`model_swap/runner.py`):

```python
async for event in agent.stream_async(
    prompt, invocation_state={INVOCATION_KEY: model_spec}, limits=_limits(), cancel_signal=cancel
):
```

Four decisions in this code:

- **Why the key is `model_spec`.** The SDK tool executor writes `agent.model` into `invocation_state["model"]` before every tool call, so a model chosen under `"model"` would be replaced by the first candidate after the first tool call. `test_model_choice_survives_a_tool_call_in_the_turn` covers it.
- **Why there is no fallback.** After a failed call, `select` returns `None` (`context.attempts` is not empty), the router stops and the model's own error reaches the caller. A conversation never moves to another provider unasked.
- **Why local models go first.** `agent.model` is the first candidate and context estimation uses it, so `build_router()` sorts `kind: local` models first (the smallest window).
- **Where `model_switched` comes from.** An `AfterModelCallEvent` hook stores the model that answered in `agent.state` only when the call succeeded. The session manager saves agent state with the messages, so a new process (a Lambda cold start, a new AgentCore session) still reports the switch.

## What are the three modes?

A mode is chosen per session and cannot change inside it; a mode change needs a new `session_id`. All three modes share the pack's `instructions.md`, MCP servers, router and the current date added to the model input.

| Mode | Built with | Gets from the pack | Use it when |
|---|---|---|---|
| `toolbox` | `create_harness(tools=<pack tools>, builtin_tools=[], skills=False)` | tools, MCP servers | You have ready capabilities as code |
| `builder` | `create_harness(builtin_tools=..., skills=<pack>/skills)` | skills, MCP servers | You have domain knowledge to teach as text |
| `sdk` | `strands.Agent(tools=<pack tools + MCP tools>)` | tools, MCP servers | You want the same model without the harness |

In `builder` mode the harness `read`, `write`, `edit` and `shell` tools exist only with `AGENT_SANDBOX=box`, set inside Strands Box (a sandbox that runs the agent under a policy for files, shell and network). Elsewhere the mode has `programmatic_tool_caller` only, because `read` could reach temporary AWS credentials through `/proc/self/environ`. Details: [docs/TOOLS-AND-SKILLS.md](../docs/TOOLS-AND-SKILLS.md).

## How do I add a tool, a skill or an MCP server without changing code?

Copy a pack, change its files, and point `AGENT_PACK_DIR` at it. A pack is a folder of the agent's instructions, tools, skills and MCP (Model Context Protocol) servers:

```
my-pack/
├── instructions.md          required: becomes the system prompt
├── mcp.json                 optional: remote MCP servers ("mcpServers" format)
├── tools/
│   ├── my_tool.py           @tool functions
│   └── _helpers.py          starts with "_": a helper, not loaded
└── skills/
    └── my-skill/
        └── SKILL.md         frontmatter: name (= folder name), description
```

```bash
cp -r 01-agent/packs/travel /path/to/my-pack
AGENT_PACK_DIR=/path/to/my-pack uv run --project 01-agent uvicorn --app-dir 03-open-source/server app:app --host 127.0.0.1 --port 8080 --env-file .env
```

- **Tool:** a function with `@tool`, type hints and a docstring. The model reads the docstring and the hints, not the code. `packs/coding/tools/code.py` is the reference:

  ```python
  @tool
  def check_python_syntax(code: str) -> dict:
      """Parse Python source without running it and report the first syntax error, if any.

      Args:
          code: Python source code.
      """
  ```

- **Skill:** `skills/<name>/SKILL.md` with `name` and `description` in the frontmatter. Say what the skill does and when to use it, because the model decides from the description alone. Keep the body self-contained: outside Box the model cannot read files next to the skill.
- **MCP server:** an entry in `mcp.json`. The coding pack connects to AWS Knowledge (filtered to two tools), DeepWiki and Context7. Set `AGENT_MCP=off` to skip them.

`_pack_tools` loads each public file with `load_tools_from_file_path` and raises a `ValueError` that names the file when a public file has no tool, or names both files when two tools share a name. There is no hot reload: restart the process or use a new session id. The full contract and what each mode sends to the model are in [docs/TOOLS-AND-SKILLS.md](../docs/TOOLS-AND-SKILLS.md). Pack code runs in the server process, so use packs you trust.

## Which models can a client pick?

Only the ones in the server-side allowlist, `model_swap/models.json` or the file named by `MODEL_ALLOWLIST_FILE`:

| `spec` | `kind` |
|---|---|
| `openai/gpt-6-luna`, `openai/gpt-6.2-sol` | `api` |
| `anthropic/claude-haiku-5-5`, `anthropic/claude-sonnet-5-6` | `api` |
| `bedrock/us.amazon.nova-2-lite-v1:0`, `bedrock/openai.gpt-oss-120b-1:0` | `managed` |
| `ollama/qwen3:4b` | `local` |

Models labeled `managed` run on Amazon Bedrock; `local` runs on your Ollama (see the [root FAQ](../README.md#why-is-amazon-bedrock-gpt-oss-120b-labeled-managed)). A model is usable when its credential or host exists: the API key for `openai` and `anthropic`, `BEDROCK_ENABLED` for `bedrock` (IAM decides the access), a pulled model on the Ollama server for `ollama`, the key named in `key` (and the `litellm` extra) for `litellm`. `run_turn` rejects an unlisted model (`ModelNotAllowed`) and an unusable one (`ModelUnavailable`) before the agent runs.

## Where is the conversation stored, and who can read it?

`SESSION_STORE` picks where the messages and the last model are saved, through a Strands `SnapshotSessionManager` ([session management](https://strandsagents.com/docs/user-guide/sdk/agents/session-management/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)):

| `SESSION_STORE` | Storage | Survives a restart |
|---|---|---|
| `memory` (default) | In process | No |
| `file` | `LocalFileStorage` under `AGENT_STATE_DIR` | Yes |
| `dynamodb` | Amazon DynamoDB (`strands-dynamodb-storage`), table `STATE_DYNAMODB_TABLE`, optional expiry `STATE_TTL_DAYS` | Yes |

Every key is scoped to the user the adapter authenticated: sessions live under `sessions/<user_id>/`, so one user cannot load another's conversation by guessing a session id. The adapter sets `user_id` from its own authentication (a Cognito `sub`, or `local` on a laptop) and the request body cannot. The in-process agent cache is keyed by `(user_id, session_id)`, holds `MAX_CACHED_SESSIONS` agents and evicts the least recently used idle one; a cache miss rebuilds the conversation from the store. `test_users_cannot_read_each_others_session` covers the isolation.

Long-term memory is off until `MEMORY_STORE` names a storage (`memory`, `file` or `dynamodb`). Each user then gets a `FileMemoryStore` named `user-<user_id>` with extraction on. Extraction runs outside the agent loop and cannot use the router, so `MEMORY_EXTRACTOR_MODEL` (default: the default chat model) fixes the model that does it. With memory on, the harness adds a `search_memory` tool, so a pack tool cannot use that name.

## What limits does each turn have?

| Limit | Setting | Behavior |
|---|---|---|
| Model turns per invocation | `AGENT_MAX_TURNS` (default 25) | Passed as `limits={"turns": ...}` |
| Wall-clock time | `TURN_DEADLINE_SECONDS` (unset by default) | A timer sets a `cancel_signal`; the turn ends with `stop_reason: "cancelled"` |
| Prompt size | `MAX_PROMPT_CHARS` (default 4000) | Longer prompts get one `error` event |
| One turn at a time per session | Strands `ConcurrencyException` | The second request gets an `error` event |

The adapters set the deadline from the host's own timeout: 25 s on Lambda (the buffered API Gateway integration times out at 29 s), 270 s inside Strands Box on AgentCore. The source is the [production guide](https://strandsagents.com/docs/user-guide/sdk/deploy/operating-agents-in-production/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el), "Execution Limits".

## How are credentials kept out of events and logs?

`secrets.get_secret(name)` reads the environment first and then the JSON secret named by `PROVIDER_KEYS_SECRET` in AWS Secrets Manager (read once per process). The value `REPLACE_ME` counts as unset. Every credential it hands out is remembered, and `redact` masks those plus common key shapes (`sk-...`, AWS access key ids, bearer tokens).

- Streamed text goes through `_TextRedactor`, which holds back the text after the last whitespace so a key split across two chunks does not get through.
- Tool inputs are redacted with `redact_value`; tool results are redacted and then cut to 2000 characters.
- `install_log_redaction()` installs a `logging` record factory that masks every log record of the process, because Strands does not redact its own logs or traces ([PII redaction](https://strandsagents.com/docs/user-guide/sdk/safety-security/pii-redaction/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)). The FastAPI server, the Lambda handler and the AgentCore entrypoint call it at start-up.
- An error during a turn reaches the client only as `<model> failed (<ExceptionType>); the details are in the server log`. Provider and AWS error text stays in the log.

Redaction masks known shapes. It does not guarantee that a tool never prints some other secret, so write pack tools with that in mind.

## How do I see which model answered each turn?

Set `OTEL_EXPORTER_OTLP_ENDPOINT` to any OTLP (OpenTelemetry Protocol) collector. `telemetry.setup_tracing()` then calls `StrandsTelemetry().setup_otlp_exporter()`, as option 2 of the [Strands traces guide](https://strandsagents.com/docs/user-guide/sdk/observability-evaluation/traces/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el). Each model span carries `gen_ai.request.model`, so one trace shows every model of a conversation that switched. When a global tracer provider already exists (the AWS Distro for OpenTelemetry (ADOT) layer on Lambda), `setup_tracing` does nothing and Strands uses that provider (option 1). Without the variable, tracing stays off. The FastAPI server and the Strands Box agent call `setup_tracing()`.

## What is the request contract?

Every deployment serves `POST /invocations` and `GET /ping`, and the body's `action` picks the operation. `api.handle(body, user_id)` is the only entry point; an adapter parses the body, sets the user and serializes the events it yields.

| `action` | Fields | Events |
|---|---|---|
| `turn` (default) | `session_id`, `prompt`, `mode` (default `toolbox`), `model` (default: the server default) | `model_switched`?, `text`*, `tool_use`*, `tool_result`*, `result`, `metrics` |
| `models` | none | one `models` event with the allowlist and `available` booleans |
| `agent` | `mode` | one `agent` event with the tools and skills the model gets |

Any failure is one `error` event, never an exception. The field list, status codes and per-target differences are in [docs/API.md](../docs/API.md).

## How do I test it?

| Check | Command | Network | Cost |
|---|---|---|---|
| Unit tests | `(cd 01-agent && .venv/bin/pytest)` from the repo root | none, a `FakeModel` | none |
| What the model receives | `01-agent/.venv/bin/python 01-agent/tests/show_agent.py` | none | none |
| Real model switch | `AWS_PROFILE=<your-profile> AWS_REGION=us-east-1 01-agent/.venv/bin/python 01-agent/tests/live_swap.py` | providers | under 0.05 USD per run |
| Memory failure modes | `01-agent/.venv/bin/python 01-agent/tests/live_core.py memory` | providers | not measured |
| Ollama failure modes | `01-agent/.venv/bin/python 01-agent/tests/live_core.py ollama` | providers and a local `ollama` binary | not measured |

`live_swap.py` runs one conversation per mode and moves each turn to the next model of a chain (default: OpenAI, Anthropic, Bedrock, Ollama). It passes only when every turn after the first reports `model_switched`, every model repeats a codeword it was never told directly, the third turn recalls an error line only the first model's tool result held, the builder-mode model loads a skill, and no event carries a credential. The default chain needs Ollama on `127.0.0.1:11434` with `qwen3:4b`. Options:

- `--models a,b,c,d` or `LIVE_MODELS` narrows the model chain, one spec per turn.
- `--modes toolbox` narrows the modes.
- `--url <base-url>`, with `AGENT_TOKEN` set to a Cognito access token, runs it against a deployment.

`live_core.py ollama` needs the `ollama` binary with `qwen3:4b` pulled, and starts its own server on port 11435, so an Ollama on 11434 is not touched. `show_agent.py` prints each mode's tool names, input schema keys and system prompt size without calling a model.

Experiments that use the Strands Evals SDK are in [05-evals](../05-evals/README.md).

## Which environment variables does it read?

No variable is required except one provider credential or host.

| Variable | Default | Effect |
|---|---|---|
| `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` | unset | Makes that provider usable |
| `PROVIDER_KEYS_SECRET` | unset | AWS Secrets Manager secret (JSON) that holds the two keys above when the environment does not |
| `BEDROCK_ENABLED` | unset | `1`, `true` or `yes` makes Bedrock models usable; IAM still decides access |
| `OLLAMA_HOST` | `http://127.0.0.1:11434` | Ollama server |
| `OLLAMA_NUM_CTX` | `16384` | Ollama context window per request; without it Ollama can cut long prompts silently |
| `MODEL_ALLOWLIST_FILE` | `model_swap/models.json` | Another allowlist file |
| `DEFAULT_MODEL` | the file's `default` | Default model when it is usable, else the first usable one |
| `AGENT_PACK` | `coding` | Pack folder name under `01-agent/packs/` |
| `AGENT_PACK_DIR` | unset | Any pack folder; wins over `AGENT_PACK` |
| `AGENT_MCP` | `on` | `off` skips the pack's MCP servers |
| `AGENT_MCP_CONFIG` | unset | An `mcpServers` file that replaces the pack's `mcp.json`, such as `03-open-source/gateway/mcp.json` for agentgateway ([03-open-source](../03-open-source/README.md#how-do-the-tools-reach-the-agent)) |
| `AGENT_PACK_TOOLS` | `on` | `off` loads none of the pack's `tools/*.py`: the tools come from a gateway that serves them |
| `MCP_GATEWAY_URL` | unset | Read by `03-open-source/gateway/mcp.json`: the gateway's MCP endpoint |
| `AGENT_SANDBOX` | unset | `box` gives builder mode `read`, `write`, `edit`, `shell`; set it only inside Strands Box |
| `SESSION_STORE` | `memory` | `memory`, `file` or `dynamodb` |
| `AGENT_STATE_DIR` | `./.agent` | Folder for `file` storage |
| `STATE_DYNAMODB_TABLE` | unset | Table for `dynamodb` storage (sessions and memory) |
| `STATE_TTL_DAYS` | unset | Items expire this many days after their last write; the table needs TTL on `expireAt` |
| `MEMORY_STORE` | `none` | Long-term memory storage: `none`, `memory`, `file`, `dynamodb` |
| `MEMORY_EXTRACTOR_MODEL` | the default chat model | Model that extracts memories |
| `AGENT_MAX_TURNS` | `25` | Model turns per invocation |
| `TURN_DEADLINE_SECONDS` | unset | Cancel a turn after this many seconds |
| `MAX_PROMPT_CHARS` | `4000` | Longest accepted prompt |
| `MAX_CACHED_SESSIONS` | `32` | Agents kept in process |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | unset | Starts OTLP trace export |

## Troubleshooting

| Symptom | Resolution |
|---|---|
| `error`: `'<spec>' has no credential or host here` | Set the provider's key, set `BEDROCK_ENABLED=true` with Bedrock access, or pull the model on the Ollama server. `{"action": "models"}` shows `available` for each model |
| `error`: `model '<spec>' is not in the allowlist` | Add it to `models.json` or to the file in `MODEL_ALLOWLIST_FILE`. Builders: `openai`, `anthropic`, `bedrock`, `ollama` and `litellm` (any other LiteLLM provider) |
| `ModelUnavailable: no allowlisted model has a usable credential or host` when the agent is built | No model is usable. Set at least one credential or host |
| `error`: `session runs in mode '<mode>'; use a new session id` | A session keeps its mode. Send a new `session_id` |
| `error`: `this session is already running a turn; wait for it to finish` | Wait for the running turn. One session runs one turn at a time |
| History is gone after a restart | `SESSION_STORE` defaults to `memory`. Use `file` or `dynamodb` |
| `dynamodb backend selected but STATE_DYNAMODB_TABLE is not set` | Set the table name, and install the `aws` extra |
| `FileNotFoundError: .../instructions.md not found` | `AGENT_PACK_DIR` must point at a folder with `instructions.md` |
| `ValueError: tool '<name>' is defined in <a>.py and <b>.py` | Rename one tool. A public file with no `@tool` also fails and names the file |
| A new tool or skill does not appear | There is no hot reload. Restart the process or use a new session id |
| A long Ollama prompt loses its start | Raise `OLLAMA_NUM_CTX` and size the host for that window |
| `stop_reason: "cancelled"` | `TURN_DEADLINE_SECONDS` expired. Raise it or shorten the task |

## FAQ

### Can I add another model provider?

Yes, through [LiteLLM](https://strandsagents.com/docs/user-guide/sdk/model-providers/litellm/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el), with no code change. Add `--extra litellm` to the `uv sync` command, add the model to the allowlist with `litellm/` before [LiteLLM's model id](https://docs.litellm.ai/docs/providers), and name the variable or Secrets Manager key that holds its API key:

```json
{"spec": "litellm/gemini/gemini-3.8-flash", "label": "Gemini 3.8 Flash", "kind": "api", "key": "GEMINI_API_KEY"}
```

Set `GEMINI_API_KEY` in the environment, or add it to the JSON secret named by `PROVIDER_KEYS_SECRET`. The model shows as unavailable until the key exists. It joins the same conversation as the other models (checked on 2026-12-28: `live_swap.py --models` with `litellm/openai/...` and `litellm/anthropic/...` mixed with the native `openai/...`, three modes, allowlist from `MODEL_ALLOWLIST_FILE`). The container image and the AWS zips install no `litellm` extra; add it to `03-open-source/microvm/Dockerfile` or `04-aws/scripts/build-lambda-zip.sh` to use these entries there. A provider LiteLLM does not cover needs a builder in `_BUILDERS` in `model_swap/registry.py`.

### Does the new model receive the earlier messages?

Yes. The messages are `agent.messages`, saved by the session manager, and the router only decides which model serves the next call. `test_switch_keeps_messages_and_the_new_model_sees_them` checks it with fake models, and `live_swap.py` checks it with live providers by asking each model for a codeword that only an earlier model was told.

### Why not assign `agent.model` between turns?

The Strands docs describe the `ModelRouter` for choosing a model per invocation and do not describe assigning `agent.model` as a way to switch. This code uses the documented path.

### Can I use this with a different agent framework?

The pattern is general: keep the history on the agent or in a session store, and pass the model choice with each call. The code in this folder is written for Strands.

## References

- [Strands model routing](https://strandsagents.com/docs/user-guide/sdk/model-providers/model-routing/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)
- [Strands session management](https://strandsagents.com/docs/user-guide/sdk/agents/session-management/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)
- [Strands traces](https://strandsagents.com/docs/user-guide/sdk/observability-evaluation/traces/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)
- [Strands harness skills](https://strandsagents.com/docs/user-guide/harness/configure/skills/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)
- [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md), [docs/API.md](../docs/API.md) and [docs/TOOLS-AND-SKILLS.md](../docs/TOOLS-AND-SKILLS.md)
- [Operating agents in production](https://strandsagents.com/docs/user-guide/sdk/deploy/operating-agents-in-production/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)

---

## Security

See [Security](../README.md#security) in the root README.

---

## License

MIT-0. See [LICENSE](../LICENSE).
