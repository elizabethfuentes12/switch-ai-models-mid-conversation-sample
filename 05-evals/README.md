# Evaluate a Model-Switching Agent with Strands Evals

Experiments you can run against the sample's agent with the [Strands Evals SDK](https://strandsagents.com/docs/user-guide/evals-sdk/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el). Each one answers one question about switching models and about the three modes, with real models and code-based evaluators (no LLM judge), so a run costs a few cents.

## What can I measure?

| Experiment | Question | Evaluator |
|---|---|---|
| `context_after_switch.py` | Does the second model answer from what the first model was told, in each mode? | `Contains` on the second answer |
| `tools_per_mode.py` | Does each mode use the capability it has: the pack tool in toolbox and SDK, a skill in builder? | `ToolCalled` on the tools the model called |
| `mode_tokens.py` | How many input and output tokens does each mode use for the same question? | none: prints a table |

`agent_turns.py` runs the turns through `model_swap.api`, the same request contract every deployment serves, and returns the answer and the names of the tools called.

## How do I run them?

From the repository root:

```bash
uv sync --project 01-agent --extra dev --extra evals
export OPENAI_API_KEY=... ANTHROPIC_API_KEY=...
cd 05-evals
../01-agent/.venv/bin/python context_after_switch.py
../01-agent/.venv/bin/python tools_per_mode.py
../01-agent/.venv/bin/python mode_tokens.py
```

All three take `--models` with a comma-separated list of model specs from `01-agent/model_swap/models.json`. Bedrock models need `AWS_PROFILE`, `AWS_REGION` and `BEDROCK_ENABLED=true`; Ollama models need Ollama on `127.0.0.1:11434`.

## What does a run look like?

```
PASS  toolbox: openai/gpt-6-luna then anthropic/claude-haiku-5-5  (actual_output contains 'MANGO-17')
...
overall score: 1.00
```

`tools_per_mode.py` can fail for a model that answers without the capability. In one run, GPT-6 Luna in builder mode reviewed the code without loading the `code-review` skill, while Claude Haiku 5.5 loaded it: whether a model loads a skill is its own choice.

## How do I add a case or an experiment?

- A case: add a `Case` in the experiment's `main()`, or a prompt to `PROMPTS` in `tools_per_mode.py`.
- An evaluator: the SDK has [deterministic evaluators](https://strandsagents.com/docs/user-guide/evals-sdk/evaluators/deterministic_evaluators/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) and LLM-judged ones such as `OutputEvaluator` and `TrajectoryEvaluator` ([evaluators](https://strandsagents.com/docs/user-guide/evals-sdk/evaluators/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)). LLM judges call a model on every case (Amazon Bedrock by default).
- An experiment: a new file with a task that calls `conversation(mode, [(model, prompt), ...])` from `agent_turns.py` and returns `{"output": ..., "trajectory": ...}`.
