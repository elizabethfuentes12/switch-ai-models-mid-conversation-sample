# Local run: coding pack with MCP servers, four providers, three modes (2026-12-24)

Command: `AWS_PROFILE=<your-profile> AWS_REGION=us-east-1 .venv/bin/python 01-agent/tests/live_swap.py`
(default pack `coding`, `mcp.json` on: AWS Knowledge, DeepWiki, Context7; Ollama `qwen3:4b` with
`num_ctx` 16384). Chain per turn: `openai/gpt-6-luna`, `anthropic/claude-haiku-5-5`,
`bedrock/us.amazon.nova-2-lite-v1:0`, `ollama/qwen3:4b`.

## Output

```text
== mode toolbox (session live-toolbox-570e8f23)
[1] openai/gpt-6-luna: tools=['check_python_syntax'] kept=None msgs=4 latency=2730ms cost=$0.000644
    -> 'There’s a syntax error on line 3: the opening parenthesis in `len(values` is never closed.\n\n```python\ndef average(values):\n    total = sum(values)\n    return total / len(values)\n```'
[2] anthropic/claude-haiku-5-5: tools=['check_python_syntax'] kept=4 msgs=8 latency=2149ms cost=$0.001302
    -> 'Your codeword is **ORCA-731**.\n\n```python\ndef average(values):\n    if not values:\n        return 0.0\n    total = sum(values)\n    return total / len(values)\n```\n\nThe `if not values` g
[3] bedrock/us.amazon.nova-2-lite-v1:0: tools=[] kept=8 msgs=10 latency=1488ms cost=$0.009457
    -> 'The syntax error was on **line 3** (the line ending in `len(values`).\n\nYour codeword is **ORCA-731**.'
[4] ollama/qwen3:4b: tools=[] kept=10 msgs=6 latency=80695ms cost=n/a
    -> 'Eli, ORCA-731, Python'
== mode builder (session live-builder-4af1cbb1)
[1] openai/gpt-6-luna: tools=['skills', 'skills'] kept=None msgs=6 latency=9022ms cost=$0.001310
    -> '### Bugs\n\n- **`<snippet>:3` — Syntax error.** The closing parenthesis is missing from `len(values)`, so Python cannot parse the function. Add the `)`.\n- **`<snippet>:3` — Empty input raises
[2] anthropic/claude-haiku-5-5: tools=[] kept=6 msgs=8 latency=4305ms cost=$0.001767
    -> '```python\ndef average(values):\n    values = list(values)\n    if not values:\n        return 0.0\n    return sum(values) / len(values)\n```\n\nThe empty check returns `0.0` before any divisi
[3] bedrock/us.amazon.nova-2-lite-v1:0: tools=[] kept=8 msgs=10 latency=1508ms cost=$0.006956
    -> 'The syntax error was on line **3**, because the closing parenthesis `)` is missing after `len(values)`.\n\nYour codeword is **ORCA-731**.'
[4] ollama/qwen3:4b: tools=[] kept=10 msgs=6 latency=169793ms cost=n/a
    -> 'Eli, ORCA-731, Python'
== mode sdk (session live-sdk-6437a6f7)
[1] openai/gpt-6-luna: tools=['check_python_syntax'] kept=None msgs=4 latency=3407ms cost=$0.000530
    -> 'Syntax error on line 3: the opening parenthesis in `len(values` is never closed.\n\n```python\ndef average(values):\n    total = sum(values)\n    return total / len(values)\n```'
[2] anthropic/claude-haiku-5-5: tools=['check_python_syntax'] kept=4 msgs=8 latency=6805ms cost=$0.001085
    -> 'Your codeword is **ORCA-731**.\n\n```python\ndef average(values):\n    if not values:\n        return 0.0\n    total = sum(values)\n    return total / len(values)\n```\n\nThe empty-list check 
[3] bedrock/us.amazon.nova-2-lite-v1:0: tools=[] kept=8 msgs=10 latency=5330ms cost=$0.008931
    -> 'The syntax error was on line 3.\n\nYour codeword is **ORCA-731**.'
[4] ollama/qwen3:4b: tools=[] kept=10 msgs=12 latency=37957ms cost=n/a
    -> 'Eli  \nORCA-731  \nPython'
OK: context survived every model switch
```

## Findings

- **Ollama truncated the prompt before the fix.** With the MCP tool schemas the prompt reached about
  6000 tokens. Ollama's server cut it to its default window and kept only the recent part
  (`truncating input prompt limit=2050 prompt=6124` in the Ollama log), so `qwen3:4b` lost the
  codeword in two modes and answered as if the message were only the date. Strands had sent the
  whole history. Fix: `OllamaModel(..., options={"num_ctx": OLLAMA_NUM_CTX})`, default 16384.
- **The SDK then manages the smaller window.** Strands reads `num_ctx` as the model's context
  limit, and the harness `ContextManager` (`TruncateStrategy`, `SummarizeStrategy`,
  `EmergencyTruncateStrategy`) trimmed old tool call and result pairs before the Ollama turn:
  10 messages in, 6 after. The trimmed content stays in the archive and is retrievable with
  `retrieve_context` ([context management](https://strandsagents.com/docs/user-guide/sdk/context-management/)).
  The answer was still right: name, codeword and language.
- **Code ran without Strands Box.** In builder mode, Claude ran the fixed function with
  `programmatic_tool_caller` (Monty sandbox, no filesystem or network) and reported its results.
- **Cross-provider reasoning blocks.** After OpenAI, the Anthropic call logged `history edit
  invalidated replayed thinking blocks, retrying with drop_block`: the SDK dropped reasoning blocks
  Anthropic does not accept and retried, with no code of ours.
- Ollama turns took 38 to 170 s on an M2 Pro with about 20 tool schemas in the prompt.
