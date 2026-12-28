# 2026-12-28: tokens per mode

Command, from the repo root (coding pack, its three MCP servers on, `MEMORY_STORE=none`, no Ollama):

```bash
AWS_PROFILE=<your-profile> AWS_REGION=us-east-1 BEDROCK_ENABLED=true OLLAMA_HOST=http://127.0.0.1:9 \
  .venv/bin/python 01-agent/tests/mode_tokens.py --models "openai/gpt-6-luna,anthropic/claude-haiku-5-5,bedrock/us.amazon.nova-2-lite-v1:0"
```

Every run is a new session with one turn, so no history is counted. Values are the median of 3 runs. Input tokens
are `inputTokens + cacheReadInputTokens + cacheWriteInputTokens` from the `metrics` event.

## What each mode sends on every request

| Mode | System prompt (chars) | Tool definitions |
|---|---|---|
| toolbox | 2,803 | 10 |
| builder | 2,803 | 11 |
| sdk | 1,136 | 8 |

## Measured

| Question | Model | Mode | Input tokens | Output tokens | Tool calls |
|---|---|---|---|---|---|
| no tool needed | `openai/gpt-6-luna` | toolbox | 7,100 | 22 | 0 |
| no tool needed | `openai/gpt-6-luna` | builder | 9,288 | 23 | 0 |
| no tool needed | `openai/gpt-6-luna` | sdk | 5,328 | 22 | 0 |
| no tool needed | `anthropic/claude-haiku-5-5` | toolbox | 6,785 | 115 | 0 |
| no tool needed | `anthropic/claude-haiku-5-5` | builder | 8,536 | 144 | 0 |
| no tool needed | `anthropic/claude-haiku-5-5` | sdk | 5,146 | 45 | 0 |
| no tool needed | `bedrock/us.amazon.nova-2-lite-v1:0` | toolbox | 29,710 | 36 | 0 |
| no tool needed | `bedrock/us.amazon.nova-2-lite-v1:0` | builder | 21,393 | 23 | 0 |
| no tool needed | `bedrock/us.amazon.nova-2-lite-v1:0` | sdk | 38,531 | 52 | 0 |
| tool helps | `openai/gpt-6-luna` | toolbox | 7,132 | 57 | 0 |
| tool helps | `openai/gpt-6-luna` | builder | 9,320 | 49 | 0 |
| tool helps | `openai/gpt-6-luna` | sdk | 5,360 | 49 | 0 |
| tool helps | `anthropic/claude-haiku-5-5` | toolbox | 6,813 | 229 | 0 |
| tool helps | `anthropic/claude-haiku-5-5` | builder | 8,564 | 157 | 0 |
| tool helps | `anthropic/claude-haiku-5-5` | sdk | 5,174 | 260 | 0 |
| tool helps | `bedrock/us.amazon.nova-2-lite-v1:0` | toolbox | 55,777 | 91 | 1 |
| tool helps | `bedrock/us.amazon.nova-2-lite-v1:0` | builder | 21,230 | 145 | 0 |
| tool helps | `bedrock/us.amazon.nova-2-lite-v1:0` | sdk | 66,806 | 105 | 1 |

## Findings

- With OpenAI and Anthropic the order is the same: sdk uses the fewest input tokens, toolbox about 1,700 more (the
  harness system prompt and its two built-in tools), builder about 1,700 to 2,200 more again (skills and
  `programmatic_tool_caller`). Output tokens depend on the model and the question, not on the mode.
- Bedrock Nova 2 Lite reports `inputTokens: 0` and the whole prompt as `cacheReadInputTokens`, 4 to 12 times the
  other providers' counts for the same request, and in a different order between modes. Not explained yet; the
  README does not use these numbers.
- One turn only. A builder task that writes and runs code takes more model calls; that cost is not measured here.
