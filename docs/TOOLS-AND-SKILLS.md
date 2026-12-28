# Tools and skills: how a pack reaches the model

A **pack** is a folder: `instructions.md`, `tools/*.py`, `skills/<name>/SKILL.md` and an optional
`mcp.json` (standard `mcpServers` format). It is the only domain input of the agent, so a different
domain needs no code change. The default pack is the coding assistant, `01-agent/packs/coding`;
`01-agent/packs/travel` is a second example. This page says what the model receives from a pack in
each mode, how to add your own tool or skill, how the pack travels to each runtime, and what was
not verified. The design context is in
[ARCHITECTURE.md](./ARCHITECTURE.md#1b-tools-and-skills-how-the-pack-reaches-the-agent).

Versions: `strands-agents` 1.71.0 and `strands-harness` 0.8.0 (`01-agent/pyproject.toml`). Anything that
was not run says so.

## What reaches the model, and how?

| Piece of the pack | What the model receives | Where it appears |
|---|---|---|
| `instructions.md` | the text | system prompt |
| `tools/*.py` (`@tool`) | name, description and parameter schema (from the docstring and type hints), never the code | tool specs of every model request |
| Skill metadata (`SKILL.md` frontmatter) | `name`, `description` and the absolute `<location>` of each skill, in an `<available_skills>` XML block | system prompt, added by the skills plugin before the first invocation |
| Skill body (the markdown below the frontmatter) | returned as the result of the **`skills` tool**, followed by `Location:` and the list of resource files | tool result, only when the model calls `skills(skill_name=...)` |
| Skill resources (`references/*.md`) | file text, returned by the **`read` tool** with an absolute path | only inside Strands Box, where `read` exists |
| `mcp.json` servers | their tools | tool specs |

- `<available_skills>` is not in `agent.system_prompt` right after `build_agent`; the plugin adds it
  on the first invocation. `01-agent/tests/show_agent.py` is offline and does not show it.
- The skill body arrives through the `skills` tool, not through `read`, so skills in this sample are
  self-contained.
- Sources: [harness skills](https://strandsagents.com/docs/user-guide/harness/configure/skills/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el),
  [skills plugin](https://strandsagents.com/docs/user-guide/sdk/plugins/skills/index.md?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el),
  [using tools](https://strandsagents.com/docs/user-guide/sdk/tools/using-tools/index.md?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el).

## How do the three modes differ?

Read from `01-agent/model_swap/agent.py`. `uv run --project 01-agent python 01-agent/tests/show_agent.py` prints the tool names, input
schema keys and system prompt size of each mode offline.

| | Toolbox | Builder | SDK Agent |
|---|---|---|---|
| Built with | `create_harness(tools=<pack tools>, builtin_tools=[], skills=False)` | `create_harness(builtin_tools=..., skills=<pack>/skills)` | `strands.Agent(tools=<pack tools + MCP tools>, system_prompt=...)` |
| Built-in tools | none of ours; the harness still adds `manage_background_task` and `retrieve_context` | `programmatic_tool_caller`, plus `read`, `write`, `edit`, `shell` only when `AGENT_SANDBOX=box` (inside Strands Box); plus the `skills` tool | none |
| Pack tools | yes | no | yes |
| MCP servers of the pack | yes | yes | yes (`MCPClient.load_servers`) |
| Skills arrive as | not used | `<available_skills>` in the prompt, body through the `skills` tool | not used |
| Date in the model input | yes, `<date>...</date>` | yes | yes |
| Right choice when | you have ready capabilities as code | you have domain knowledge to teach as text | you want the contrast without the harness |

The harness tools the pack does not control: `retrieve_context` and `manage_background_task` are
present in toolbox and builder, and `search_memory` is added when `MEMORY_STORE` is not `none`. A pack
tool named `search_memory` then fails at build with the harness's own message (tested). The harness
`background_tasks=False` parameter exists in `strands_harness/agent.py`; this repository does not set
it and did not measure whether it removes `manage_background_task`, so that is **not verified**.

The harness default `environment` plugin put the platform, the working directory and the full
text of the process's `AGENTS.md` into the first user message. `build_agent` passes
`builtin_plugins=[]` and adds a `ContextInjector` that writes only `<date>YYYY-MM-DD</date>`
([Context Injector](https://strandsagents.com/docs/user-guide/sdk/plugins/context-injector/index.md?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)).

## What is the pack folder contract?

```
my-pack/
├── instructions.md          required: becomes the system prompt
├── mcp.json                 optional: remote MCP servers
├── tools/
│   ├── my_tool.py           @tool functions, loaded
│   └── _helpers.py          starts with "_": private helper, NOT loaded, importable by tools
└── skills/
    └── my-skill/
        └── SKILL.md         required frontmatter: name, description
```

`tools/` rules (code: `_pack_tools` in `01-agent/model_swap/agent.py`; tests: `01-agent/tests/test_pack.py`):

| Rule | Behavior |
|---|---|
| Files are loaded as objects | `strands.tools.loader.load_tools_from_file_path` per file. Path strings would mark every tool dynamic and duplicates would be replaced silently. The loader is read from the installed 1.71.0 source; no docs page describes it, so it may change |
| A file whose name starts with `_` | skipped. Use it for helpers |
| A public file with no `@tool` | the build fails with a `ValueError` that names the file |
| The same tool name in two files | the build fails with a `ValueError` naming both files (toolbox and sdk; builder loads no pack tools) |
| A tool named like a harness built-in | the harness raises at construction. Tested with `search_memory` |
| No `tools/` folder | works: no pack tools |

`SKILL.md` frontmatter ([skills docs](https://strandsagents.com/docs/user-guide/harness/configure/skills/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)):

| Field | Rule |
|---|---|
| `name` | must equal the directory name, otherwise a warning |
| `description` | required; a skill without it is skipped with a warning. Say what the skill does **and when to use it**: it is the only text the model sees before it decides to load the skill |
| `allowed-tools` | informational, not enforced |
| `license`, `compatibility`, `metadata` | optional, [agentskills.io](https://agentskills.io) format |

Other facts:

- `scripts/` and `assets/` are allowed by the format, but only Box has a shell, so scripts are not
  runnable elsewhere. The skills docs say resources need your own tools.
- A pack with no `skills/` folder works in builder with a warning and zero skills. A missing
  `instructions.md` raises `FileNotFoundError` naming the path and saying to set `AGENT_PACK_DIR`.
- `AGENT_PACK_DIR` is resolved to an absolute path, because the skill `<location>` is built from it and
  the harness `read` tool rejects relative paths. The default pack is `01-agent/packs/coding`.
- Pack code is imported by the server process, so a pack is code you trust. The SDK says the same about
  `./tools/` ([using tools](https://strandsagents.com/docs/user-guide/sdk/tools/using-tools/index.md?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)).
- The skill `<location>` paths are in the system prompt, so the model sees the server's file paths.
  Place the pack at a neutral path if that matters.
- `tool_use.input` and `tool_result.text` are shown to the user (redacted, see [API.md](./API.md)). A tool
  must not return anything the user should not see.
- `allowed-tools` is not enforced.

### What does the coding pack contain?

| Part | Content |
|---|---|
| `tools/code.py` | `check_python_syntax(code)`: parses with `ast.parse` (in `_syntax.py`, a helper with no `strands` import), never runs the code; returns `valid`, and on error `line`, `column`, `message` |
| `skills/` | seven: `python`, `typescript`, `rust`, `code-review`, `write-tests`, `debug-error`, `commit-message`, trimmed to the [agentskills.io best practices](https://agentskills.io) |
| `mcp.json` | AWS Knowledge (filtered to `aws___search_documentation` and `aws___read_documentation`), DeepWiki, Context7; all with `auto_reconnect`. They are third-party hosts that receive the developer's questions: delete an entry to drop one. |

In the deployments the agent loads neither `tools/` nor `mcp.json` (`AGENT_PACK_TOOLS=off`): a gateway serves the
same tools. agentgateway (laptop, tools MicroVM) names them `tools_<target>_<tool>`, such as
`tools_pack_check_python_syntax`; AgentCore Gateway (AWS) names them `gateway_<target>___<tool>`, such as
`gateway_codecheck___check_python_syntax`. Skills must not hardcode a tool name. Adding a tool there:
[03-open-source](../03-open-source/README.md#how-do-i-add-a-tool-or-an-mcp-server) and
[04-aws/04-gateway](../04-aws/04-gateway/README.md#how-do-i-add-a-tool-a-lambda-target).

The travel pack has one tool, `trip_dates(start_date, nights)` (calendar arithmetic, no outside data),
and two skills, `trip-itinerary` and `budget-check`.

## How does a pack get to each runtime?

The pack is not inside the wheel (`model_swap/*.py` and `models.json` only). Every artifact copies the
folder and sets `AGENT_PACK_DIR`.

| Where | How the pack gets there | Status |
|---|---|---|
| Local Python | nothing; default `01-agent/packs/coding` | run |
| Lambda zip | `build-lambda-zip.sh` copies `pack_dir()` to `pack/` in the zip; the stack sets `AGENT_PACK_DIR=/var/task/pack` | run: deployed and tested live on 2026-12-27 (checked on 2026-12-27) |
| AgentCore Runtime | same script with `--agentcore`; `entrypoint.py` defaults `AGENT_PACK_DIR` to `pack/` next to it | run: same 2026-12-27 evidence |
| Lambda MicroVM | copied into the MicroVM image (`03-open-source/microvm/Dockerfile`, `AGENT_PACK_DIR=/app/pack`) | image built and a switch inside one MicroVM run on 2026-12-27 (checked on 2026-12-27) |

Zip limits (read from the AWS pages, not re-measured for this build): Lambda direct upload 50 MB
zipped and 250 MB unzipped including layers ([quotas](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el));
AgentCore direct code deployment 250 MB zipped and 750 MB unzipped
([common issues](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-code-deploy-common-issues.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)).
The current build folders are 124 MB (Lambda) and 251 MB (AgentCore, with Box) unzipped on disk; the
zipped size of the current build was not measured. To pick up a new tool or skill: start a new
session id or restart locally, and rebuild and redeploy on AWS. There is no hot reload. The SDK offers
`load_tools_from_directory`, which this repository does not use.

## How do I add a tool?

1. Copy a pack: `cp -r 01-agent/packs/travel /path/to/mypack`.
2. Add `tools/season.py`:

```python
from strands import tool


@tool
def season(month: int) -> str:
    """Northern-hemisphere season of a month.

    Args:
        month: Month number, 1 to 12.
    """
    if not 1 <= month <= 12:
        return "month must be 1 to 12"
    return ["winter", "spring", "summer", "autumn"][(month % 12) // 3]
```

3. Run with `AGENT_PACK_DIR=/path/to/mypack` in toolbox mode. The model reads the docstring and the
   type hints, not the code, so write them for the model. This example is a sketch of the contract; it
   was not run as written.

For a tool that can take minutes, return a job id at once and give the model a second tool to check
it ([Fix MCP Timeouts: Async HandleId Pattern](https://dev.to/aws/fix-mcp-timeouts-async-handleid-pattern-8ek)).
Not run in this repository. On Lambda a turn is cut at 25 s, so a long tool needs state in an external
store and the work in another function.

## How do I add a skill?

Add `skills/<name>/SKILL.md`; the folder name must equal `name`:

```markdown
---
name: packing-list
description: "Build a packing list for a trip. Use when the traveler asks what to pack, bring or take."
---

# Packing list

Use the trip length and the weather. One line per category, with the exact quantity.
```

Keep the body self-contained: outside Box the model cannot `read` files next to the skill. Put the
trigger words in `description`, because the model decides from it alone.

## What are the known limits?

- **Skill use depends on the model.** In the three runs of 2026-12-27 with the coding pack in
  builder mode, the first model loaded the skill in 2 of 3 runs; OpenAI called `programmatic_tool_caller`
  instead in the other
  (checked on 2026-12-27). Small sample, one prompt.
- Skills trigger on `description`; a vague one is the usual cause of a skill that never loads.
- Earlier trigger-rate tables on `gpt-4.1*` and `gpt-5.1` were removed: those models are not in the
  allowlist and no evidence file holds them.

