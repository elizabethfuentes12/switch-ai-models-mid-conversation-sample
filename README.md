# Switch the Model, Keep the Context: One Strands Agent on Any Infrastructure

Work in progress. The implementation plan and phase order are in [PLAN.md](./PLAN.md).

Docs: [docs/ARCHITECTURE.md](./docs/ARCHITECTURE.md) (design and justification), [docs/TOOLS-AND-SKILLS.md](./docs/TOOLS-AND-SKILLS.md) (what a tool or skill pack gives the model, how to add your own, how it reaches each runtime).

> ⚠ This is a demo, not production code. It is provided "as is" and is not officially
> supported by Amazon.

## What does switching the model look like?

Each GIF is one real conversation with a coding assistant, recorded against real providers with
[`02-web/demo/record_demo.py`](./02-web/demo/record_demo.py). A conversation is already running
when the clip starts; then two more turns go to two other models. Watch the pink divider (how many
messages the new model receives) and the per-model token and cost totals on the right.

**Toolbox mode (tools).** OpenAI found a syntax error with the `check_python_syntax` tool; Claude
fixes it and writes a test; a local Qwen3 4B on Ollama answers which line was wrong, from the
earlier tool result. Ollama's tokens are hidden: it runs on your hardware, with no per-token price.

![Toolbox mode: OpenAI, then Claude, then Qwen3 on Ollama in one conversation](./images/demo/demo-toolbox.gif)

**Builder mode (skills).** Claude Haiku reviewed the function; GPT-6.2 Sol rewrites it in Rust and
says it could not compile it (no Rust toolchain outside a sandbox); Amazon Nova 2 Lite looks up the
current Lambda timeout in the AWS documentation through the AWS Knowledge MCP server and cites the
pages. Skills load only when a task needs them.

![Builder mode: Claude, then GPT-6.2 Sol, then Amazon Nova with the AWS Knowledge MCP server](./images/demo/demo-builder.gif)

**SDK agent mode.** The same model and tools without the harness: Nova checked the code, GPT-6.2
Sol explains the fix, Claude asks the DeepWiki MCP server about a public repository.

![SDK agent mode: Amazon Nova, then GPT-6.2 Sol, then Claude with the DeepWiki MCP server](./images/demo/demo-sdk.gif)

Waiting for a model is sped up in the clips; typing and finished answers play at normal speed.
