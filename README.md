# Switch the Model, Keep the Context: One Strands Agent on Any Infrastructure

Work in progress. The implementation plan and phase order are in [PLAN.md](./PLAN.md).

Docs: [docs/ARCHITECTURE.md](./docs/ARCHITECTURE.md) (design and justification), [docs/TOOLS-AND-SKILLS.md](./docs/TOOLS-AND-SKILLS.md) (what a tool or skill pack gives the model, how to add your own, how it reaches each runtime).

> ⚠ This is a demo, not production code. It is provided "as is" and is not officially
> supported by Amazon.

## What does switching the model look like?

Each GIF is one real conversation with the coding assistant, recorded against real providers with
[`02-web/demo/record_demo.py`](./02-web/demo/record_demo.py). A small project is already under way
when the clip starts; then two more turns go to two other models, and each one builds on what an
earlier model said or did. No prompt names a skill or a tool: the agent picks them from the task.
Watch the pink divider (how many messages the new model receives) and the per-model token and cost
totals on the right.

**Toolbox mode (tools).** An invoice-stats API in Python. GPT-6 Luna checked Eli's helper with the
`check_python_syntax` tool; Claude Haiku fixes it so an empty list returns 0.0 and adds a pytest
test; a local Qwen3 4B on Ollama recalls what was wrong with the first version. Ollama's tokens are
hidden: it runs on your hardware, with no per-token price.

![Toolbox mode: OpenAI, then Claude, then Qwen3 on Ollama in one conversation](./images/demo/demo-toolbox.gif)

**Builder mode (skills).** The same helper, now headed for AWS Lambda. Claude Haiku reviewed it;
GPT-6.2 Sol writes the Lambda handler around the fixed function; asked whether a 20-minute batch
fits in one invocation, Amazon Nova 2 Lite checks the current Lambda limits in the AWS
documentation on its own (AWS Knowledge MCP server) and proposes options.

![Builder mode: Claude, then GPT-6.2 Sol, then Amazon Nova checking the AWS documentation](./images/demo/demo-builder.gif)

**SDK agent mode.** The same models and tools without the harness, on a Rust CLI that reads invoices
from a CSV file. Nova wrote the function, GPT-6.2 Sol adds a test for an empty file, and Claude Haiku
picks the CSV crate, adapts the function and corrects two mistakes in the earlier code.

![SDK agent mode: Amazon Nova, then GPT-6.2 Sol, then Claude on one Rust project](./images/demo/demo-sdk.gif)

Waiting for a model is sped up in the clips; typing and finished answers play at normal speed.
