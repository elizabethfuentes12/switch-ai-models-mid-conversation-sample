# Switch Models Mid-Conversation Without Losing Context: Strands Agents

Switching an AI agent from one model provider to another usually means a new session and a lost conversation. This sample runs one [Strands Agents](https://strandsagents.com/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) harness agent whose `ModelRouter` takes the model you pick on every turn, so OpenAI, Anthropic, Amazon Bedrock and Ollama answer the same conversation.

The agent is open source and runs anywhere: on your laptop, or as one container image (FastAPI, the agent and Ollama) on any container platform. This repository deploys that image on AWS Lambda MicroVMs with OpenTofu, and also runs the agent on AWS Lambda and Amazon Bedrock AgentCore Runtime with AWS CDK.

Out of the box it is a coding assistant: the default pack gives it a Python syntax checker, coding skills (code review, tests, commit messages, debugging, Python, Rust, TypeScript) and three documentation MCP servers. A pack is a folder of instructions, tools, skills and MCP servers, so you turn it into another kind of agent by adding your own `@tool` files, `SKILL.md` skills or MCP servers to a pack, with no code change. The `travel` pack is a second example. See [How do I add a tool, a skill or an MCP server?](01-agent/README.md#how-do-i-add-a-tool-a-skill-or-an-mcp-server-without-changing-code)

> This is a demo, not a production product.

## Projects

| Project | What it is | Stack |
|---|---|---|
| [01-agent](./01-agent/) | The agent: model registry and router, three modes, the pack (tools, skills, MCP servers), sessions per user, the request contract, tests | ![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white) ![Strands Agents](https://img.shields.io/badge/Strands_Agents-harness-006E34) |
| [02-web](./02-web/) | Static web UI with no build step: chat, model picker, switch divider, tokens and cost per model, sign-in with Amazon Cognito | ![JavaScript](https://img.shields.io/badge/JavaScript-no_build-F7DF1E?logo=javascript&logoColor=black) ![Amazon Cognito](https://img.shields.io/badge/Amazon_Cognito-OIDC-DD344C) |
| [03-open-source](./03-open-source/) | Open-source track: one AWS Lambda MicroVM per user with FastAPI, the agent and Ollama inside, deployed with OpenTofu | ![OpenTofu](https://img.shields.io/badge/OpenTofu-IaC-FFDA18?logo=opentofu&logoColor=black) ![Ollama](https://img.shields.io/badge/Ollama-open_weights-000000?logo=ollama) ![AWS Lambda MicroVMs](https://img.shields.io/badge/AWS_Lambda-MicroVMs-ED7100) |
| [04-aws](./04-aws/) | AWS track with AWS CDK (Cloud Development Kit): Amazon API Gateway + AWS Lambda, and Amazon Bedrock AgentCore Runtime with Strands Box | ![AWS CDK](https://img.shields.io/badge/AWS_CDK-Python-FF9900) ![AWS Lambda](https://img.shields.io/badge/AWS_Lambda-ED7100) ![AgentCore](https://img.shields.io/badge/Amazon_Bedrock-AgentCore-01A88D) |
| [05-evals](./05-evals/) | Experiments with the Strands Evals SDK: context after a model switch, tools per mode, tokens per mode | ![Strands Evals](https://img.shields.io/badge/Strands-Evals_SDK-545B64) |

![One agent receives requests from open-source hosts (a laptop, or a container image on any platform, here AWS Lambda MicroVMs) and AWS hosts (AWS Lambda, Amazon Bedrock AgentCore Runtime) and calls OpenAI, Anthropic, Amazon Bedrock or Ollama on each turn, with each user's conversation in storage](images/architecture.png)

## What are the three modes?

Each mode is a different agent, built from the same pack (instructions, tools, skills and MCP, Model Context Protocol, servers). You pick the mode when a conversation starts; the model can change on every turn inside it.

- **Toolbox agent.** A Strands Agents harness agent with a fixed set of tools: the pack's `@tool` functions (in the coding pack, `check_python_syntax`) and the pack's MCP servers. It has no skills and no way to write or run code, so the model can only call the tools it was given. It cannot add a tool. Use it when you know ahead of time what the agent may do.
- **Builder agent.** A harness agent without the pack's tools. It gets the pack's skills (`SKILL.md` files it loads when a task needs one) and makes what it needs as code. It writes Python that runs in an isolated interpreter with no files, network or environment (`programmatic_tool_caller`), to compute or to chain the MCP tools in one step. Inside Strands Box, a sandbox with a policy for files, shell and network, it also writes files and runs them with `shell`, for example a test it wrote. Use it when the agent should solve the task by writing and running its own code.
- **SDK agent.** A bare `strands.Agent`, without the harness, with the same fixed tools as the toolbox agent. It has no harness system prompt and none of the harness's own tools. Use it to see what the harness adds to the same tools and models.

| | Toolbox | Builder | SDK |
|---|---|---|---|
| Built with | `create_harness`, `tools=` the pack's tools | `create_harness`, `skills=` the pack's skills | `strands.Agent` |
| Tools | fixed: pack tools + MCP servers | MCP servers + code it writes; `read`, `write`, `edit`, `shell` only inside Strands Box | fixed: pack tools + MCP servers |
| Skills | no | yes, loaded on demand | no |
| Writes and runs code | no | yes | no |
| Harness system prompt and built-in tools | yes | yes | no |

### How many tokens does each mode use?

Every model call carries the system prompt and the definition of every tool the agent has, so the mode sets a fixed part of the input. These numbers are approximate: one new conversation per run, one question ("In one sentence: what does Python's enumerate() return?"), the coding pack with its three MCP servers on, median of three runs.

| Mode | System prompt (characters) | Number of tools | Input tokens, GPT-6 Luna | Input tokens, Claude Haiku 5.5 |
|---|---|---|---|---|
| SDK | 1,136 | 8 | about 5,300 | about 5,100 |
| Toolbox | 2,803 | 10 | about 7,100 | about 6,800 |
| Builder | 2,803 | 11 | about 9,300 | about 8,500 |

"Number of tools" counts tools, not tokens. Most of the input is tool definitions: the seven tools of the three MCP servers add about 4,900 input tokens in every mode (with `AGENT_MCP=off`, SDK mode sends about 350). The harness adds about 1,700 input tokens (its system prompt and two built-in tools), and builder about 2,000 more (the skill list and `programmatic_tool_caller`). Output tokens depend on the model and the question, not the mode. A builder task that writes and runs code makes more model calls, so its total grows with the task. Run `05-evals/mode_tokens.py` to measure with your own models; it costs a few cents.

Each GIF is one real conversation in the web UI: a project is under way, then two more turns go to two other models, and each answer builds on what an earlier model said or did. The divider shows how many messages the new model receives, and the panel on the right shows tokens and cost per model. Waiting for a model is sped up; typing and finished answers play at normal speed.

![The side panel of the web UI lists the tools and skills the model sees as the mode changes from toolbox to builder to SDK](./images/demo/demo-tour.gif)

**Toolbox.** GPT-6 Luna checks a Python helper with the `check_python_syntax` tool. Claude Haiku fixes it so an empty list returns 0.0 and adds a pytest test. gpt-oss-120b on Amazon Bedrock recalls what was wrong with the first version.

![Toolbox mode: GPT-6 Luna, then Claude Haiku, then gpt-oss-120b answer turns of one conversation about a Python helper, with a switch divider before each new model](./images/demo/demo-toolbox.gif)

**Builder.** Claude Haiku reviews the helper. GPT-6.2 Sol writes the AWS Lambda handler around it. When asked whether a 20-minute batch fits in one invocation, Amazon Nova 2 Lite checks the Lambda limits in the AWS documentation through the AWS Knowledge MCP server.

![Builder mode: Claude Haiku, then GPT-6.2 Sol, then Amazon Nova 2 Lite checking the AWS documentation, in one conversation](./images/demo/demo-builder.gif)

**SDK.** Amazon Nova 2 Lite starts a Rust CLI that reads invoices from a CSV file, GPT-6.2 Sol adds a test for an empty file, and Claude Haiku picks the CSV crate and adapts the function.

![SDK mode: Amazon Nova 2 Lite, then GPT-6.2 Sol, then Claude Haiku work on one Rust project in one conversation](./images/demo/demo-sdk.gif)

## How do I run it on my laptop?

Prerequisites: Python 3.13, [uv](https://docs.astral.sh/uv/), an OpenAI and an Anthropic API key. Amazon Bedrock models need AWS credentials and `BEDROCK_ENABLED=true`; a local [Ollama](https://ollama.com) is optional. Models without a credential or host show as unavailable.

```bash
uv sync --project 01-agent --extra dev --extra aws --extra server     # 01-agent/uv.lock pins every package
(cd 01-agent && .venv/bin/pytest)                                   # offline tests with a fake model, no network
printf 'OPENAI_API_KEY=<your-key>\nANTHROPIC_API_KEY=<your-key>\nBEDROCK_ENABLED=true\n' > .env
uv run --project 01-agent uvicorn --app-dir 03-open-source/server app:app --host 127.0.0.1 --port 8080 --env-file .env
```

Open http://127.0.0.1:8080, pick a model, send a message, pick another model and ask about the first answer.

## How does the model switch work?

The agent's model is a `ModelRouter` whose candidates are the allowlisted models that have a credential. Each turn names the model in `invocation_state`, and a small routing strategy serves exactly that one. The conversation stays on the agent, so the next model receives the whole history ([model routing guide](https://strandsagents.com/docs/user-guide/sdk/model-providers/model-routing/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)).

```python
class UserChoice:
    async def select(self, context: RoutingContext, **kwargs: Any) -> RoutingCandidate | None:
        if context.attempts:
            return None  # a failed call is not routed to another provider
        name = context.invocation_state.get(INVOCATION_KEY)  # "model_spec"
        for candidate in context.candidates:
            if candidate.name == name:
                return candidate
        raise ModelUnavailable(f"{name!r} is not available here")
```

The code passes the model under `model_spec` because the SDK's tool executor overwrites `invocation_state["model"]` with `agent.model` before each tool call. Details in [01-agent](./01-agent/).

## Which deployment should I pick?

| Deployment | Folder | Sign-in | Streams | Open-weights model | Good for |
|---|---|---|---|---|---|
| Laptop (FastAPI) | [03-open-source/server](./03-open-source/server/) | none (local) | yes (server-sent events, SSE) | Ollama on your machine | trying the sample |
| Amazon API Gateway + AWS Lambda | [04-aws/02-lambda](./04-aws/02-lambda/) | Amazon Cognito, access token | no: one JSON answer, 29 s limit | none | short turns, pay per request |
| Amazon Bedrock AgentCore Runtime | [04-aws/03-agentcore](./04-aws/03-agentcore/) | Amazon Cognito, JWT authorizer | yes (SSE) | none | long turns, file and shell tools inside Strands Box |
| AWS Lambda MicroVMs | [03-open-source](./03-open-source/) | Amazon Cognito | yes (SSE) | Ollama inside each MicroVM | one isolated machine per user |

## How is access secured?

| Deployment | Who can call it | Isolation between users |
|---|---|---|
| AWS Lambda | Amazon API Gateway with a Cognito authorizer; the function has no function URL and only API Gateway may invoke it | conversations stored under the user's Cognito `sub` |
| AgentCore Runtime | JWT authorizer with the Cognito pool, allowed clients and scope | per-user storage, and each turn runs inside Strands Box with the provider keys outside the box |
| Lambda MicroVMs | broker behind Amazon API Gateway with a Cognito JWT (JSON Web Token) authorizer; the MicroVM accepts only its owner's 30-minute token for port 8080 | one MicroVM per user |

No deployment accepts self sign-up; an administrator creates every user. Provider keys live in AWS Secrets Manager and never reach the browser, the logs or the traces. These were checked on 2026-12-27.

## Troubleshooting

| Symptom | Resolution |
|---|---|
| A model shows as unavailable | Its credential or host is missing: set `OPENAI_API_KEY` / `ANTHROPIC_API_KEY`, `BEDROCK_ENABLED=true` with AWS credentials, or start Ollama on `127.0.0.1:11434` with `qwen3:4b` |
| `<model> failed (<ExceptionType>)` in the chat | The provider returned an error; the details are in the server log, never in the browser |
| A turn ends with `cancelled` | The turn passed `TURN_DEADLINE_SECONDS` (25 s on Lambda); use AgentCore or the MicroVMs for long turns |
| Ollama forgets the start of the conversation | Its default window is 4k tokens; the sample sets `num_ctx` to 16384 (`OLLAMA_NUM_CTX`) |

## FAQ

### Does the second model see the first model's messages?

Yes. The history lives on the agent, and the offline tests check that the next model receives the earlier turns (`01-agent/tests/test_runner.py`).

### Can I add another provider?

The registry builds four providers, each tested against its live endpoint. A new one needs a builder in `01-agent/model_swap/registry.py`, an entry in `models.json` and a real `live_swap.py` run.

### Why is Amazon Bedrock gpt-oss-120b labeled "managed"?

It has open weights, but Amazon Bedrock runs it. "Open source model" in this sample means open weights on infrastructure you control, such as Ollama.

### Can I change the agent's tools or skills without code?

Yes. Add a `.py` file with `@tool` functions, a folder with a `SKILL.md`, or a server in `mcp.json` to the pack ([docs/TOOLS-AND-SKILLS.md](docs/TOOLS-AND-SKILLS.md)).

## References

- [Strands Agents harness](https://strandsagents.com/docs/user-guide/harness/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) and [model routing](https://strandsagents.com/docs/user-guide/sdk/model-providers/model-routing/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)
- [Deploy Strands Agents to AWS Lambda](https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_aws_lambda/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) and [to Amazon Bedrock AgentCore](https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_bedrock_agentcore/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)
- [Amazon Bedrock AgentCore Developer Guide](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/what-is-bedrock-agentcore.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)
- [AWS Lambda quotas](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)

---

## Contributing

Contributions are welcome! See [CONTRIBUTING](CONTRIBUTING.md) for more information.

---

## Security

If you discover a potential security issue in this project, notify AWS/Amazon Security via the [vulnerability reporting page](http://aws.amazon.com/security/vulnerability-reporting/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el). Please do **not** create a public GitHub issue.

---

## License

This library is licensed under the MIT-0 License. See the [LICENSE](LICENSE) file for details.
