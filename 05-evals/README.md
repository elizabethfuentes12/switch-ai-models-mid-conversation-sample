# Evaluate a Model-Switching Agent with Strands Evals

Experiments on the sample's agent with real models. Two use the [Strands Evals SDK](https://strandsagents.com/docs/user-guide/evals-sdk/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) with code-based evaluators (no LLM judge); the third measures tokens. Each answers one question about model switching or the three modes.

## What can I measure?

| Experiment | Question | Evaluator |
|---|---|---|
| `context_after_switch.py` | Does the second model answer from what the first model was told, in each mode? | `Contains` on the second answer |
| `tools_per_mode.py` | Does each mode use the capability it has: the pack tool in toolbox and SDK, a skill in builder? | `ToolCalled` on the tools the model called |
| `mode_tokens.py` | How many input and output tokens does each mode use for the same question? | none: prints a table, median of `--runs` new sessions (default 3) |

All three run turns through `model_swap.api`, the request contract every deployment serves. The two Strands Evals experiments do it through `agent_turns.py`, which returns the answer and the names of the tools called.

## How do I run them?

From the repository root:

```bash
uv sync --project 01-agent --extra dev --extra aws --extra server --extra evals
export OPENAI_API_KEY=... ANTHROPIC_API_KEY=...
cd 05-evals
../01-agent/.venv/bin/python context_after_switch.py
../01-agent/.venv/bin/python tools_per_mode.py
../01-agent/.venv/bin/python mode_tokens.py
```

By default they use `openai/gpt-6-luna` and `anthropic/claude-haiku-5-5`. `--models` takes a comma-separated list of other specs from `01-agent/model_swap/models.json`; `context_after_switch.py` also takes `--modes` and `mode_tokens.py` `--runs`. Bedrock models need `AWS_PROFILE`, `AWS_REGION` and `BEDROCK_ENABLED=true`; Ollama models need Ollama on `127.0.0.1:11434` with the model pulled.

## What does a run look like?

Output of `context_after_switch.py`:

```
PASS  toolbox: openai/gpt-6-luna then anthropic/claude-haiku-5-5  (actual_output contains 'MANGO-17')
...
overall score: 1.00
```

`tools_per_mode.py` fails for a model that answers without the capability. It also counts tools called from inside `programmatic_tool_caller`: GPT-6 Luna, for example, loads a skill by writing `await skills(skill_name="code-review")` in a short program instead of calling `skills` directly.

## How do I add a case or an experiment?

- A case: add a `Case` in the experiment's `main()`, or a prompt to `PROMPTS` in `tools_per_mode.py`.
- An evaluator: the SDK has [deterministic evaluators](https://strandsagents.com/docs/user-guide/evals-sdk/evaluators/deterministic_evaluators/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) and LLM-judged ones such as `OutputEvaluator` and `TrajectoryEvaluator` ([evaluators](https://strandsagents.com/docs/user-guide/evals-sdk/evaluators/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)). LLM judges call a model on every case (Amazon Bedrock by default).
- An experiment: a new file with a task that calls `conversation(mode, [(model, prompt), ...])` from `agent_turns.py` and returns `{"output": ..., "trajectory": ...}`.

---

## Security

See [Security](../README.md#security) in the root README.

---

## License

MIT-0. See [LICENSE](../LICENSE).
