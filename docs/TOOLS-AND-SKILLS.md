# Tools and skills: how a pack reaches the model

A **pack** is a folder: `instructions.md`, `tools/*.py` and `skills/<name>/SKILL.md`. It is the only
domain input of the agent, so a different domain needs no code change. This page says what the
model actually receives from a pack in each mode, how to add your own tool or skill, how the pack
travels to each runtime, and what was and was not verified.

Evidence rule: every output quoted here was printed by a run in this repository's build session
(OpenAI `gpt-4.1-mini`, `gpt-4.1`, `gpt-5.1`, or the offline `FakeModel`), against `strands-agents`
1.71.0 and `strands-harness` 0.8.0. Anything else is labeled "design, not run" or "not verified".
The design context is in [ARCHITECTURE.md](./ARCHITECTURE.md#1b-tools-and-skills-how-the-pack-reaches-the-agent).

## 1. What reaches the model, and how

| Piece of the pack | What the model receives | Where it appears |
|---|---|---|
| `instructions.md` | the text | system prompt |
| `tools/*.py` (`@tool`) | name, description and parameter schema (from the docstring and type hints), never the code | `tool_specs` of every model request |
| Skill metadata (`SKILL.md` frontmatter) | `name`, `description` and the absolute `<location>` of each skill, in an `<available_skills>` XML block | system prompt, added by the `AgentSkills` plugin in a BeforeInvocation hook |
| Skill body (the markdown below the frontmatter) | returned as the result of the **`skills` tool**, followed by `Location:` and the list of resource files | tool result, only when the model calls `skills(skill_name=...)` |
| Skill references (`references/*.md`) | file text, returned by the **`read` tool** with an absolute path | tool result, only when the model calls `read` |

Consequences, each seen in a run:

- `<available_skills>` is **not** in `agent.system_prompt` after `build_agent`. It appears after the
  first invocation. `show_agent.py` prints 2177 characters before and the XML block after one live turn.
- The body of `SKILL.md` is delivered by the `skills` tool, not by `read`. `read` is only for the
  files the body points to. The model's first read of a reference often uses the relative name that
  the `skills` tool lists (`references/packing-rules.md`), and `read` rejects relative paths with
  `Error: The path references/packing-rules.md is not absolute`. Models that then retry with the
  absolute path succeed (section 8).
- Sources: [harness skills](https://strandsagents.com/docs/user-guide/harness/configure/skills/),
  [skills plugin](https://strandsagents.com/docs/user-guide/sdk/plugins/skills/index.md),
  [using tools](https://strandsagents.com/docs/user-guide/sdk/tools/using-tools/index.md).

Real `<available_skills>` block, printed by `01-agent/tests/show_agent.py` after one live turn
(builder, `gpt-4.1-mini`, prompt "Plan a day-by-day itinerary for 2 days in Lisbon."):
The absolute paths in the quoted outputs were edited: `<repo>` stands for the checkout and `<pack>` for a pack folder.

```xml
<available_skills>
<skill>
<name>budget-check</name>
<description>Check whether a trip fits a budget and split the money per day. Use when the traveler gives a total budget or asks how much they can spend per day, or whether something is affordable.</description>
<location><repo>/01-agent/packs/travel/skills/budget-check/SKILL.md</location>
</skill>
<skill>
<name>trip-itinerary</name>
<description>Build a day-by-day trip itinerary in a fixed format. Use when the traveler asks for an itinerary, a plan for each day, or "what should I do each day".</description>
<location><repo>/01-agent/packs/travel/skills/trip-itinerary/SKILL.md</location>
</skill>
</available_skills>
```

The same turn called `skills(trip-itinerary)`, then `read` with the relative reference name (error),
then `read` with the absolute path (success).

## 2. The three modes compared

Tool names are the real output of `python 01-agent/tests/show_agent.py` (offline, `MEMORY_STORE`
unset so the memory store is `none`).

| | Toolbox | Builder | SDK Agent |
|---|---|---|---|
| Built with | `create_harness(tools=..., builtin_tools=[], skills=False)` | `create_harness(builtin_tools=["read", "programmatic_tool_caller"], skills=<pack>/skills)` | `strands.Agent(tools=..., system_prompt=...)` |
| Tools the model sees | `convert_currency`, `get_weather`, `search_flights`, `search_hotels` (pack) + `manage_background_task`, `retrieve_context` (harness) | `read`, `programmatic_tool_caller`, `skills` + `manage_background_task`, `retrieve_context` (harness) | the four pack tools only |
| Skills arrive as | not used | `<available_skills>` in the prompt, body through the `skills` tool | not used |
| Shell | off | off (on purpose, [why](./ARCHITECTURE.md#why-builder-has-no-shell)) | none |
| Date in the model input | yes, `<date>...</date>` block | yes | no |
| System prompt (chars, before first invocation) | 2177 | 2177 | 510 (`instructions.md` alone) |
| Right choice when | you have ready capabilities as code | you have domain knowledge to teach as text | you want the contrast without the harness |
| Optional tool pool hook (section 8b) | applies | applies, but never trim `skills`, `read` | applies |

Harness tools that the pack does not control:

- `retrieve_context` and `manage_background_task` were present in toolbox and builder even with
  `builtin_tools=[]` or a two-tool list.
- `search_memory` is added by the harness when a memory store is configured. It was absent in the
  runs above because `MEMORY_STORE=none`. A pack tool named `search_memory` fails at build with
  the harness's own message (tested; a pack tool named `read` was not tested).
- `background_tasks=False` is a documented parameter of `create_harness` (signature in
  `strands_harness/agent.py`). This repository does not set it and did not measure the effect, so
  the claim that it removes `manage_background_task` is **not verified**.
- The SDK Agent mode has none of the harness tools and no date block.

Environment plugin: `create_harness` defaults to a built-in `environment` plugin. It put the
platform, the date, the working directory and the full text of the process's `AGENTS.md` into the
first user message. For this sample that was the repository's coding-agent guide and the server's
paths. `build_agent` passes `builtin_plugins=[]` and adds a `ContextInjector` that writes only
`<date>YYYY-MM-DD</date>`
([Context Injector](https://strandsagents.com/docs/user-guide/sdk/plugins/context-injector/index.md)).
Measured live (`gpt-4.1-mini`, toolbox, weather in Lisbon in May plus 200 USD to EUR): input tokens
3594 before, 2608 after; total tokens 3706 before, 2715 after. The "after" run reported
`cacheReadInputTokens` 1280, so part of the gap may be provider caching accounting; the injected
text itself is what shrank. Asked for the date, working directory and platform, the model gave the
date and said it had no access to the other two.

## 3. The pack folder contract

```
my-pack/
├── instructions.md          required: becomes the system prompt
├── tools/
│   ├── travel.py            @tool functions, loaded
│   └── _helpers.py          starts with "_": private helper, NOT loaded, importable by tools
└── skills/
    └── packing-list/
        ├── SKILL.md         required frontmatter: name, description
        └── references/      files the SKILL.md tells the model to read
```

`tools/` rules (code in `01-agent/model_swap/agent.py`, `_pack_tools`; tests in
`01-agent/tests/test_pack.py`). Running those tests against the base `agent.py` made 9 fail:
relative pack dir, private helper (2 modes), duplicates (2 modes), a built-in name, a missing
`instructions.md`, and the date block (2 modes). Two rules below are existing SDK behavior whose
test also passes on the base code, and one has no test. The last column says which.

| Rule | Behavior | Test |
|---|---|---|
| Files are loaded as objects | `strands.tools.loader.load_tools_from_file_path` per file. Path strings would mark every tool dynamic and duplicates would be replaced silently. | covered by the rows below |
| A file whose name starts with `_` | skipped. Use it for helpers; a tool file can import it. | yes, fails without the change |
| A public file with no `@tool` and no `TOOL_SPEC` | build fails with a `ValueError` that names the file | yes, but it also passes on the base code (the SDK loader already names the file) |
| Module-based tool (`TOOL_SPEC`) | needs a function named like the **file**, not like the spec name ([module based tools](https://strandsagents.com/docs/user-guide/sdk/tools/custom-tools/index.md)) | none |
| The same tool name in two files | build fails with a `ValueError` naming both files, in toolbox and sdk. Builder loads no pack tools, so it has no such check. | yes, fails without the change |
| A tool named like a harness built-in | the harness raises at construction. Tested with `search_memory` and memory on. A pack tool named `read` was not tested: no mode here loads pack tools and `read` together. | `search_memory` only, fails without the change |
| No `tools/` folder | works: no pack tools. | yes, but it also passes on the base code |

`load_tools_from_file_path` is read from the installed strands 1.71.0 source
(`strands/tools/loader.py`). It is not described on a docs page, so it may change between versions.

`SKILL.md` frontmatter) | `name`, `description` and the absolute `<location>` of each skill, in an `<available_skills>` XML block | system prompt, added by the `AgentSkills` plugin in a BeforeInvocation hook |
| Skill body (the markdown below the frontmatter) | returned as the result of the **`skills` tool**, followed by `Location:` and the list of resource files | tool result, only when the model calls `skills(skill_name=...)` |
| Skill references (`references/*.md`) | file text, returned by the **`read` tool** with an absolute path | tool result, only when the model calls `read` |

Consequences, each seen in a run:

- `<available_skills>` is **not** in `agent.system_prompt` after `build_agent`. It appears after the
  first invocation. `show_agent.py` prints 2177 characters before and the XML block after one live turn.
- The body of `SKILL.md` is delivered by the `skills` tool, not by `read`. `read` is only for the
  files the body points to. The model's first read of a reference often uses the relative name that
  the `skills` tool lists (`references/packing-rules.md`), and `read` rejects relative paths with
  `Error: The path references/packing-rules.md is not absolute`. Models that then retry with the
  absolute path succeed (section 8).
- Sources: [harness skills](https://strandsagents.com/docs/user-guide/harness/configure/skills/),
  [skills plugin](https://strandsagents.com/docs/user-guide/sdk/plugins/skills/index.md),
  [using tools](https://strandsagents.com/docs/user-guide/sdk/tools/using-tools/index.md).

Real `<available_skills>` block, printed by `01-agent/tests/show_agent.py` after one live turn
(builder, `gpt-4.1-mini`, prompt "Plan a day-by-day itinerary for 2 days in Lisbon."):

```xml
<available_skills>
<skill>
<name>budget-check</name>
<description>Check whether a trip fits a budget and split the money per day. Use when the traveler gives a total budget or asks how much they can spend per day, or whether something is affordable.</description>
<location><repo>/01-agent/packs/travel/skills/budget-check/SKILL.md</location>
</skill>
<skill>
<name>trip-itinerary</name>
<description>Build a day-by-day trip itinerary in a fixed format. Use when the traveler asks for an itinerary, a plan for each day, or "what should I do each day".</description>
<location><repo>/01-agent/packs/travel/skills/trip-itinerary/SKILL.md</location>
</skill>
</available_skills>
```

The same turn called `skills(trip-itinerary)`, then `read` with the relative reference name (error),
then `read` with the absolute path (success).

## 2. The three modes compared

Tool names are the real output of `python 01-agent/tests/show_agent.py` (offline, `MEMORY_STORE`
unset so the memory store is `none`).

| | Toolbox | Builder | SDK Agent |
|---|---|---|---|
| Built with | `create_harness(tools=..., builtin_tools=[], skills=False)` | `create_harness(builtin_tools=["read", "programmatic_tool_caller"], skills=<pack>/skills)` | `strands.Agent(tools=..., system_prompt=...)` |
| Tools the model sees | `convert_currency`, `get_weather`, `search_flights`, `search_hotels` (pack) + `manage_background_task`, `retrieve_context` (harness) | `read`, `programmatic_tool_caller`, `skills` + `manage_background_task`, `retrieve_context` (harness) | the four pack tools only |
| Skills arrive as | not used | `<available_skills>` in the prompt, body through the `skills` tool | not used |
| Shell | off | off (on purpose, [why](./ARCHITECTURE.md#why-builder-has-no-shell)) | none |
| Date in the model input | yes, `<date>...</date>` block | yes | no |
| System prompt (chars, before first invocation) | 2177 | 2177 | 510 (`instructions.md` alone) |
| Right choice when | you have ready capabilities as code | you have domain knowledge to teach as text | you want the contrast without the harness |
| Optional tool pool hook (section 8b) | applies | applies, but never trim `skills`, `read` | applies |

Harness tools that the pack does not control:

- `retrieve_context` and `manage_background_task` were present in toolbox and builder even with
  `builtin_tools=[]` or a two-tool list.
- `search_memory` is added by the harness when a memory store is configured. It was absent in the
  runs above because `MEMORY_STORE=none`. A pack tool named `search_memory` fails at build with
  the harness's own message (tested; a pack tool named `read` was not tested).
- `background_tasks=False` is a documented parameter of `create_harness` (signature in
  `strands_harness/agent.py`). This repository does not set it and did not measure the effect, so
  the claim that it removes `manage_background_task` is **not verified**.
- The SDK Agent mode has none of the harness tools and no date block.

Environment plugin: `create_harness` defaults to a built-in `environment` plugin. It put the
platform, the date, the working directory and the full text of the process's `AGENTS.md` into the
first user message. For this sample that was the repository's coding-agent guide and the server's
paths. `build_agent` passes `builtin_plugins=[]` and adds a `ContextInjector` that writes only
`<date>YYYY-MM-DD</date>`
([Context Injector](https://strandsagents.com/docs/user-guide/sdk/plugins/context-injector/index.md)).
Measured live (`gpt-4.1-mini`, toolbox, weather in Lisbon in May plus 200 USD to EUR): input tokens
3594 before, 2608 after; total tokens 3706 before, 2715 after. The "after" run reported
`cacheReadInputTokens` 1280, so part of the gap may be provider caching accounting; the injected
text itself is what shrank. Asked for the date, working directory and platform, the model gave the
date and said it had no access to the other two.

## 3. The pack folder contract

```
my-pack/
├── instructions.md          required: becomes the system prompt
├── tools/
│   ├── travel.py            @tool functions, loaded
│   └── _helpers.py          starts with "_": private helper, NOT loaded, importable by tools
└── skills/
    └── packing-list/
        ├── SKILL.md         required frontmatter: name, description
        └── references/      files the SKILL.md tells the model to read
```

`tools/` rules (code in `01-agent/model_swap/agent.py`, `_pack_tools`; tests in
`01-agent/tests/test_pack.py`). Running those tests against the base `agent.py` made 9 fail:
relative pack dir, private helper (2 modes), duplicates (2 modes), a built-in name, a missing
`instructions.md`, and the date block (2 modes). Two rules below are existing SDK behavior whose
test also passes on the base code, and one has no test. The last column says which.

| Rule | Behavior |
|---|---|
| Files are loaded as objects | `strands.tools.loader.load_tools_from_file_path` per file. Path strings would mark every tool dynamic and duplicates would be replaced silently. |
| A file whose name starts with `_` | skipped. Use it for helpers; a tool file can import it. |
| A public file with no `@tool` and no `TOOL_SPEC` | build fails with a `ValueError` that names the file |
| Module-based tool (`TOOL_SPEC`) | needs a function named like the **file**, not like the spec name ([module based tools](https://strandsagents.com/docs/user-guide/sdk/tools/custom-tools/index.md)) |
| The same tool name in two files | build fails with a `ValueError` naming both files, in all three modes |
| A tool named like a harness built-in | the harness raises at construction (checked with `search_memory` with memory on, and `read`) |
| No `tools/` folder | works: toolbox shows only the harness tools |

`SKILL.md` frontmatter ([skills docs](https://strandsagents.com/docs/user-guide/harness/configure/skills/)):

| Field | Rule |
|---|---|
| `name` | must equal the directory name, otherwise a warning |
| `description` | required, a skill without it is skipped with a warning. Write what the skill does **and when to use it**: it is the only text the model sees before deciding to load the skill. |
| `allowed-tools` | informational, not enforced |
| `license`, `compatibility`, `metadata` | optional, [agentskills.io](https://agentskills.io) format |

Other folders:

- `skills/<name>/references/`: files the body asks the model to read with `read`.
- `scripts/` and `assets/`: allowed by the format, but the Builder mode has no shell, so scripts are not runnable. The skills docs say resources need your own tools.
- No `skills/` folder: builder works with a warning and zero skills. A missing `instructions.md` raises `FileNotFoundError` naming the path and saying to set `AGENT_PACK_DIR`.
- `AGENT_PACK_DIR` is resolved to an absolute path (a relative value would put a relative `<location>` in front of a `read` tool that rejects relative paths). The default pack is `01-agent/packs/travel`.

## 4. Diagrams

What the model sees, per mode, with the optional tool pool:

```mermaid
flowchart LR
    P[Pack folder<br/>instructions.md, tools/, skills/] --> B[build_agent<br/>mode, model spec, session id]
    B --> TB[Toolbox]
    B --> BU[Builder]
    B --> SD[SDK Agent]
    TB --> TP{{Optional tool pool hook<br/>BeforeInvocation trims pack tools}}
    BU --> TP
    SD --> TP
    TP -. off by default .-> M
    TB --> M[Model request]
    BU --> M
    SD --> M
    M --- TS[Tool specs:<br/>pack tools and harness tools]
    M --- SP[System prompt:<br/>instructions, date, available_skills]
    BU -. skills tool returns SKILL.md body .-> M
    BU -. read tool returns references .-> M
```

How the pack gets to each runtime (the pack is not inside the wheel; every artifact copies the
folder and sets `AGENT_PACK_DIR`):

```mermaid
flowchart TB
    P[Pack folder + AGENT_PACK_DIR] --> N[Native or Strands Box<br/>folder on disk]
    P --> C[Docker Compose<br/>COPY into image or bind mount]
    P --> L[Lambda zip<br/>folder inside the zip]
    P --> A[AgentCore Runtime<br/>folder inside the code zip or image]
    P --> K[Kubernetes<br/>image, or ConfigMap/volume]
    P --> T[OpenTofu VM<br/>folder copied to the VM]
    N --> F[FastAPI adapter]
    C --> F
    K --> F
    T --> F
    L --> LH[Lambda handler]
    A --> AE[AgentCore entrypoint]
    F --> R[run_turn, get_agent, build_agent]
    LH --> R
    AE --> R
```

## 5. The pack per architecture

Status column: **run** means executed in this task; **design** means it follows from the code
(`run_turn -> get_agent -> build_agent` reads the pack when an agent is built) but nothing of that
architecture exists or was run. FastAPI, the Lambda handler and the AgentCore entrypoint do not
exist yet (PLAN.md phases 2, 4, 5).

| Architecture | Where the pack lives | How it gets there | Env vars | When it is loaded | Swap in your own pack | Status |
|---|---|---|---|---|---|---|
| Local Python (what the tests and probes use) | folder on disk | nothing to do, default `01-agent/packs/travel` | `AGENT_PACK`, `AGENT_PACK_DIR` | at `build_agent`: once per agent (one agent per session id, per process) | set `AGENT_PACK_DIR` to your folder, start a new session id | **run** (live and FakeModel) |
| Non-editable install (what a Lambda zip or an image built with `pip install .` contains) | outside the package | copy the folder, set `AGENT_PACK_DIR` | `AGENT_PACK_DIR` | same | same | **run**: wheel built, installed with `uv pip install --no-deps --target`, `AGENT_PACK_DIR` pointing at a copy, all three modes built from a directory that is not the repo root |
| Native with Strands Box | folder on the host | nothing | as above | per agent build | restart the process or use a new session id | design |
| Docker Compose | in the image or a bind mount | `COPY` the folder, or mount it | as above | per agent build | rebuild the image, or change the mount and restart | design |
| Lambda zip | inside the zip | put the folder in the zip, set `AGENT_PACK_DIR` to its path in the function | as above | cold start builds an agent per session id; a warm environment keeps the cache | rezip and redeploy | design |
| AgentCore Runtime | inside the code zip or the container image | same as Lambda | as above | per runtime session (new session id, new build) | publish a new runtime version; versions are immutable ([how it works](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-how-it-works.html)) | design |
| Kubernetes | in the image, or a ConfigMap or volume | build or mount | as above | per agent build | roll the Deployment | design |
| OpenTofu VM | folder on the VM | copy at provision time | as above | per agent build | re-provision or copy and restart | design |

Packaging facts, with the page that states them (read in this task):

- The wheel contains `model_swap/*.py` and `model_swap/models.json` (package data, built with
  `uv build --wheel`). It does **not** contain `packs/`. Every deployment must copy the pack.
- Lambda: a `.zip` deployment package is limited to 50 MB zipped when uploaded through the API or
  SDKs, and 250 MB unzipped including layers ([Lambda quotas](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html)).
  The Strands Lambda guide says its example does not implement response streaming and shows an
  official Lambda layer with the base `strands-agents` package ([Strands Lambda deploy](https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_aws_lambda/index.md)).
- AgentCore Runtime: direct code deployment is limited to 250 MB; container packages up to 2 GB
  (V1) or 10 GB (V2), compressed ([code deploy](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-get-started-code-deploy.html),
  [how it works](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-how-it-works.html)).
  The default CPU architecture is ARM64, and native binaries in the package must match it.
- **Not checked**: whether `strands-agents` plus `strands-harness` plus their dependencies fit in
  the 50 MB or 250 MB limits. The size was not measured.

## 6. Add your own tool, add your own skill

Both examples ran on `openai/gpt-4.1-mini`. The pack was a copy of the travel pack; nothing but the
new files changed.

### Add a tool

1. Copy the pack: `cp -r 01-agent/packs/travel /path/to/mypack`.
2. Add `tools/visa.py` (verbatim from the run):

```python
"""Visa lookup: a deterministic stand-in for a real entry-requirements service.

Same convention as travel.py: the model reads the docstring and the type hints, not the code.
Replace the body with a real service and keep the signature.
"""

from __future__ import annotations

from strands import tool

# (nationality, destination) -> rule. Illustrative data, not legal advice.
_RULES = {
    ("colombia", "japan"): "Visa required for tourism; apply at a Japanese consulate before travel.",
    ("colombia", "portugal"): "No visa for stays up to 90 days within 180 days (Schengen area).",
    ("united states", "japan"): "No visa for tourist stays up to 90 days.",
}


@tool
def visa_requirements(nationality: str, destination: str) -> str:
    """Entry visa rule for a tourist stay of a nationality in a destination country.

    Args:
        nationality: Passport country, for example "Colombia".
        destination: Destination country, for example "Japan".
    """
    rule = _RULES.get((nationality.lower(), destination.lower()))
    return rule or f"No data for {nationality} to {destination}; check the official embassy site."
```

3. Run with `AGENT_PACK_DIR=/path/to/mypack`, toolbox mode, prompt "Do I need a visa to visit Japan
   with a Colombian passport?". Output:

```
tool_names: ['convert_currency', 'get_weather', 'manage_background_task', 'retrieve_context', 'search_flights', 'search_hotels', 'visa_requirements']
tool calls: [('visa_requirements', '{"nationality": "Colombia", "destination": "Japan"}')]
answer: Yes, if you have a Colombian passport, you need to apply for a visa at a Japanese consulate before traveling to Japan for tourism.
usage: {'inputTokens': 2625, 'outputTokens': 51, 'totalTokens': 2676, 'cacheReadInputTokens': 1152}
```

Control run, original pack, same prompt: no `visa_requirements` in the tool list, no tool call, a
hedged answer from model memory ("visa requirements can vary ..."), `totalTokens` 1341.
The data in `_RULES` is illustrative.

### Add a skill

1. Add `skills/packing-list/SKILL.md` (verbatim):

```markdown
---
name: packing-list
description: Build a packing list for a trip. Use when the traveler asks what to pack, bring or take on a trip.
---

# Packing list

1. Read `references/packing-rules.md` with the `read` tool before answering. The quantities come
   from that file only.
2. Use the trip length and the weather (from the `get_weather` tool when it is available) to
   apply the rules.
3. Answer with one line per category and the exact quantity.
```

2. Add `skills/packing-list/references/packing-rules.md` (verbatim):

```markdown
# Packing rules

- Clothes: one outfit per two days, rounded up, maximum 7.
- Shoes: 2 pairs for any trip, 3 if rain days are 8 or more.
- Rain: a compact umbrella when rain days are 8 or more.
- Documents: passport, one printed copy, travel insurance number.
- Electronics: one universal adapter, one power bank.
```

3. Run builder mode with an absolute `AGENT_PACK_DIR`, prompt "What should I pack for 6 days in Lisbon in June?":

```
tool_names: ['manage_background_task', 'programmatic_tool_caller', 'read', 'retrieve_context', 'skills']
skills in system prompt (after the first invocation): ['<name>budget-check</name>', '<name>packing-list</name>', '<name>trip-itinerary</name>']
tool calls: [('skills', {"skill_name": "packing-list"}), ('read', {"path": "references/packing-rules.md"}), ('read', {"path": "<pack>/skills/packing-list/references/packing-rules.md"}), ('programmatic_tool_caller', ...)]
answer: For your 6 days in Lisbon in June, pack the following: - 3 outfits - 2 pairs of shoes - Passport, one printed copy, travel insurance number - One universal adapter - One power bank
usage: {'inputTokens': 9808, 'outputTokens': 304, 'totalTokens': 10112, 'cacheReadInputTokens': 5632}
```

"3 outfits" (6 days divided by two) and "2 pairs of shoes" come from `packing-rules.md`, so the
reference file was read. The first `read` used the relative name and failed; the second used the
absolute path.

### What changes per architecture

| Where | To pick up a new tool or skill |
|---|---|
| Local | start a new session id (or restart the process). No hot reload, section 7. |
| Docker Compose, Kubernetes | rebuild the image or change the mounted folder, then restart (design) |
| Lambda | rezip and redeploy (design) |
| AgentCore Runtime | publish a new runtime version (design) |
| OpenTofu VM | copy the folder and restart (design) |

## 7. Lifecycle and hot reload

What the SDK offers, from its docs ([using tools](https://strandsagents.com/docs/user-guide/sdk/tools/using-tools/index.md)):
`Agent(load_tools_from_directory=True)` watches `./tools/` of the process working directory; it is
disabled by default. The same page warns that with automatic loading every `.py` file in `./tools/`
is executed by the agent, so only trusted code should be able to write there. The `AgentSkills`
plugin has `set_available_skills`.

What this repository does: neither. `build_agent` loads the pack once per agent. Evidence, from a
FakeModel script (no network) on two copies of the pack:

| Action | Result |
|---|---|
| New `tools/*.py` after an agent was built | existing agent unchanged (`has extra_tool: False`); a second agent built afterwards has it (`True`) |
| New `skills/<name>` after the first invocation | not visible on the next invocation: the plugin loads the skill paths once per agent, in the first BeforeInvocation |
| `plugin.set_available_skills(<skills dir>)` then another invocation | visible, and the prompt keeps a single `<available_skills>` block |
| `AGENT_PACK_DIR` changed | read on every `build_agent`; an agent already built keeps its pack, a new one uses the new pack |

The plugin is reachable only through the private attribute
`agent._plugin_registry._plugins['agent_skills']`, so a skills hot reload would rely on a private
API. It is not offered as a feature. In the server design the agent is cached per session
(`runner.get_agent`), so a changed pack reaches an existing session only after `runner.reset_cache()`
or a process restart (follows from the code, not run).

## 8. Known limits

- **Skill use depends on the model.** Builder mode, prompt "What should I pack for 6 days in
  Lisbon in June?", `packing-list` skill, a fresh agent and session id per run:

| Model | Earlier session (environment plugin on, pack copy, similar prompt): skill called | New, environment plugin off, absolute path: skill called | Reference file read | Total tokens per run |
|---|---|---|---|---|
| `openai/gpt-4.1-mini` | 1/3 | 3/3 | 2/3 | 10275, 10260, 7682 |
| `openai/gpt-4.1` | 1/3 | 3/3 | 0/3 | 5618, 5628, 5676 |
| `openai/gpt-5.1` | 3/3 | 3/3 | 3/3 | 6062, 6144, 6064 |

  N=3 per cell, one prompt. The earlier 1/3 numbers were not reproduced; the plugin change is one
  difference, prompt wording and the pack copy may be others, and the cause was not isolated.
  `gpt-4.1` (0/3 reads): in the traced run it called `read` with
  `.../mypack/skills/references/packing-rules.md`, dropping the `packing-list` folder, got
  `FileNotFoundError` and stopped. `gpt-4.1-mini` failed the read in 1 of 3 runs (not traced).
- **Relative `AGENT_PACK_DIR`.** Before the fix, the `<location>` was relative and `gpt-4.1-mini`
  could not read the reference in two runs. After `pack_dir()` returns an absolute path, with a
  relative `AGENT_PACK_DIR` and `gpt-4.1-mini`: skill called 3/3, reference read 2/3 (tokens 10214,
  10249, 7688). Two traced runs: one recovered after the relative read failed, one did not. With an
  absolute path re-run: `gpt-4.1-mini` 3/3 and 2/3; `gpt-4.1` 3/3 and 0/3 (tokens 5639, 5649, 5709).
  So the old `gpt-4.1` 0/3 was **not** caused by a relative path. What remains is that the `skills`
  tool lists resources by relative name and some models use that name as given.
- **No shell in Builder** and why: [ARCHITECTURE.md](./ARCHITECTURE.md#why-builder-has-no-shell).
- **`allowed-tools` is not enforced.**
- **Tools run with the server's permissions.** A pack file is imported by the server process, so a
  pack is code you trust. The SDK's own note says the same about `./tools/`: only safe, trusted code
  should be able to write there ([using tools](https://strandsagents.com/docs/user-guide/sdk/tools/using-tools/index.md)).
- **Absolute `<location>` paths are visible to the model** in the system prompt, and they are the
  server's file paths. A deployment that cares should place the pack at a neutral path.
- **Environment plugin disabled**, and why: section 2.
- **Harness tools you did not ask for**: `retrieve_context`, `manage_background_task`, and
  `search_memory` when memory is on (section 2).

## 8b. Tool pool: showing the model fewer tools

Strands lets you change which tools the model sees between invocations. The owner's sample,
[02-semantic-tools-demo](https://github.com/elizabethfuentes12/why-agents-fail-sample-for-amazon-agentcore/tree/main/02-semantic-tools-demo),
does it with a `HookProvider` on `BeforeInvocationEvent` that picks the top 3 tools by FAISS
similarity (Bedrock Nova embeddings over "name: description") and replaces the registry content.
Her README reports about 76% fewer input tokens (69,975 to 16,183 over 10 questions, her notebook
run) and warns that if the ranking drops the right tool out of the top 3 the agent cannot call it.
Those are **her** figures. Her code (FAISS, Bedrock Nova embeddings, Neo4j, her notebook) was read,
not run. Strands also ships an
[AgentCore Tool Search plugin](https://strandsagents.com/docs/integrations/plugins/agentcore-tool-search/index.md)
that asks an AgentCore Gateway for the relevant tools before each invocation and clears the
previously loaded tools. That plugin was not run (it needs a Gateway and AWS credentials).

Status in this repository: **optional, off by default, not one of the three modes, no product
code**. It belongs with PLAN.md phase 7 (agentgateway tool pool, AgentCore Gateway in
`04-aws/04-extras`). What was run is a scratch script (not in the repository) on the harness agent,
toolbox mode, `gpt-4.1-mini`, with a keyword selector instead of embeddings. The agent is built
with every tool; two callbacks change the registry per invocation (`agent.add_hook(cb, BeforeInvocationEvent)`
is the documented hook API in strands 1.71.0):

```python
def select(query: str) -> set[str]:
    q = query.lower()
    return {tool for tool, words in KEYS.items() if any(w in q for w in words)}


def attach(agent, selector=select, owner_style=False):
    """Trim before each invocation, restore after. owner_style also drops non-pack tools."""
    full = dict(agent.tool_registry.registry)  # snapshot of every tool the agent was built with
    seen = []

    def trim(event: BeforeInvocationEvent) -> None:
        text = "".join(b.get("text", "") for m in event.messages or [] for b in m["content"])
        keep = selector(text)
        reg = event.agent.tool_registry
        reg.registry.clear()
        reg.registry.update({n: t for n, t in full.items() if n in keep or (n not in PACK and not owner_style)})

    def restore(event: AfterInvocationEvent) -> None:
        event.agent.tool_registry.registry.clear()
        event.agent.tool_registry.registry.update(full)

    agent.add_hook(trim, BeforeInvocationEvent)
    agent.add_hook(restore, AfterInvocationEvent)
    return full
```

`KEYS` mapped `get_weather` to ("weather", "climate") and `convert_currency` to ("convert", "usd",
"eur"); `PACK` was the set of pack tool names. The `seen` list was a spy and is unused here.

What was observed (N=1 per scenario, `gpt-4.1-mini`; the pool was the 6 pack tools plus the 2
harness tools `manage_background_task` and `retrieve_context`):

| Scenario | Tools in the model request | Result | Input tokens (cumulative for that agent) |
|---|---|---|---|
| Full pool, weather prompt | all 8 | `get_weather` called | 2733 |
| Pack-only trim, weather prompt | `get_weather`, `manage_background_task`, `retrieve_context` | `get_weather` called | 1983 |
| Owner-style (clear the whole registry, keep only selected), weather prompt | `get_weather` | `get_weather` called | 1199 |
| Full pool, currency prompt | all 8 | `convert_currency` called | 2981 |
| Pack-only trim, currency prompt | `convert_currency`, `manage_background_task`, `retrieve_context` | `convert_currency` called | 1999 |
| Selector keeps only `convert_currency`, weather prompt | `convert_currency`, `manage_background_task`, `retrieve_context` | **no tool call**, answered from model knowledge, no error | 969 |

These token numbers include a provider cache effect that was not isolated and come from one run
each, so they show the order of magnitude only. With 8 tools the saving was about 0.7k to 1k tokens
per invocation; it grows with the number of tools and the length of their docstrings. The 76%
figure is for about 40 tools and was **not** reproduced.

Rules that follow from the runs:

1. **Never trim `retrieve_context`.** With a tool result above the 1500-token truncation threshold
   (a scratch `big_report` tool, about 14k tokens), the full pool let the model call `retrieve_context`
   and answer `TANGERINE-42` (5768 input tokens). With the owner-style hook (only `big_report` in the
   request) the model could not retrieve the offloaded text and said it found no access code (1884
   input tokens). Trim pack tools only.
2. **Never trim `skills` (or `read`) in Builder.** With the owner-style hook in builder mode the
   request carried an empty tool list; the model wrote a packing list from memory and made no
   `skills` call. By the plugin code the `<available_skills>` block is written to the prompt
   independently of the registry, so the model most likely still saw the skill list with no tool to
   activate it (inferred from code, not printed).
3. **Have a fallback when no selector matches.** A wrong selection fails silently: no error, the
   model answers without the tool. Keeping all pack tools when nothing matches is the safe default
   (recommendation, not run).
4. **Restore the registry** after the invocation if later code reads `agent.tool_names`. With the
   `AfterInvocationEvent` callback the full list was back after every run. Without it the registry
   stays trimmed and the hook selects again from its saved pool on the next request, which is how the owner's hook
   works. Session history is not touched: in a two-turn run 8 messages were kept and the second turn
   (`convert_currency` subset) still answered "Your name is Eli".
5. **The registry attributes are not documented.** `ToolRegistry.registry` and `dynamic_tools` are
   public attributes, described only in code. The hooks page documents `add_hook`, not registry
   changes. The SDK reads `agent.tool_registry.get_all_tool_specs()` before every model call
   (`strands/event_loop/event_loop.py`), which is why a change in BeforeInvocation reaches every
   request of that invocation.

Trade-off: the right tool must be in the selected set. A smaller pool saves tokens and costs a
risk of a missing tool that nothing reports.

Not run: FAISS, Bedrock embeddings, a semantic ranker of any kind, other models, any deployment.

## 9. What was not verified

| Item | Why |
|---|---|
| Docker and Docker Compose | no Docker in the build sandbox |
| AWS: Lambda, AgentCore Runtime, CDK deploys | no AWS credentials; the handlers and stacks do not exist yet |
| Kubernetes, OpenTofu | not available, not written |
| Anthropic models | no `ANTHROPIC_API_KEY` in the session; the provider is covered by tests with a fake only |
| Ollama and any open-weights model | not run in this task |
| FastAPI server, Lambda handler, AgentCore entrypoint | do not exist yet |
| FAISS, Bedrock embeddings, Neo4j, the owner's notebook | her code was read, not run; her 76% is hers |
| AgentCore Tool Search plugin | needs a Gateway and AWS credentials |
| `background_tasks=False` | documented parameter, effect not measured |
| Package size of `strands-agents` + `strands-harness` against the Lambda and AgentCore limits | not measured |
| Skill trigger rates beyond N=3, one prompt, three OpenAI models | small sample |
| `gpt-5.1` re-run after the absolute-path fix | not re-run (3/3 before) |
