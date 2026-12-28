"""Build the agent for a mode, a model and a session.

Three modes, one pack (instructions, tools, skills, MCP servers):

``toolbox``  harness + the pack's ``@tool`` functions + the pack's MCP servers. No skills.
``builder``  harness + the pack's skills + the pack's MCP servers. Built-in tools depend on where the
             process runs: inside Strands Box (``AGENT_SANDBOX=box``) it gets ``read``, ``write``,
             ``edit`` and ``shell``, confined by the Box policy; anywhere else only
             ``programmatic_tool_caller`` (a Monty sandbox with no filesystem or network), because the
             harness file and shell tools act on the host and the harness production guide asks for a
             sandbox around them (https://strandsagents.com/docs/user-guide/harness/production/, "Secure").
             See docs/ARCHITECTURE.md, "Running code".
``sdk``      a bare ``strands.Agent`` with the pack's tools and MCP servers: the same model without the
             harness, so the difference is visible.

Adding capability needs no code here: a ``.py`` with ``@tool`` functions in ``tools/``, a folder with
a ``SKILL.md`` in ``skills/``, or a server in ``mcp.json`` (standard ``mcpServers`` format).
"""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

from strands import Agent
from strands.memory import MemoryManager
from strands.tools.loader import load_tools_from_file_path
from strands.tools.mcp import MCPClient
from strands.vended_plugins.context_injector import ContextInjector
from strands_harness import create_harness

from .registry import build_model, build_router, default_spec
from .state import memory_option, session_manager, user_storage

MODES = ("toolbox", "builder", "sdk")
_PACKS = Path(__file__).resolve().parents[1] / "packs"


def pack_dir() -> Path:
    """The pack in use: ``AGENT_PACK_DIR`` (any folder) or ``packs/$AGENT_PACK`` (default coding)."""
    custom = os.environ.get("AGENT_PACK_DIR")
    # resolve(): the skill <location> shown to the model is built from this path and the harness `read`
    # tool rejects relative paths. The default (_PACKS) is already absolute.
    return Path(custom).resolve() if custom else _PACKS / os.environ.get("AGENT_PACK", "coding")


def _pack_tools(pack: Path) -> list:
    """Load the pack's ``tools/*.py`` as tool objects, in file-name order.

    The SDK's string form (``Agent(tools=["path.py"])``) loads every file, so a helper module
    breaks the build. Loading with the SDK's own ``load_tools_from_file_path`` and passing the
    objects keeps the loader: files starting with ``_`` are private helpers (a tool may import
    them). A duplicate name raises here, naming both files, because a bare ``Agent`` given two tool
    objects with one name keeps one silently (checked with strands-agents 1.71.0; ``create_harness``
    raises, but its message does not name the files).
    """
    tools: list = []
    if os.environ.get("AGENT_PACK_TOOLS", "on") == "off":  # the tools come from a gateway instead
        return tools
    owner: dict[str, str] = {}
    for path in sorted((pack / "tools").glob("[!_]*.py")):
        try:
            loaded = load_tools_from_file_path(str(path))
        except AttributeError as error:  # the loader names the module, not the file
            raise ValueError(f"{path}: {error}") from error
        for tool in loaded:
            if tool.tool_name in owner:
                raise ValueError(
                    f"tool {tool.tool_name!r} is defined in {owner[tool.tool_name]} and {path.name}"
                )
            owner[tool.tool_name] = path.name
            tools.append(tool)
    return tools


def _mcp_config(pack: Path) -> str | None:
    """The MCP servers file: ``AGENT_MCP_CONFIG`` if set, else the pack's ``mcp.json``. None with ``AGENT_MCP=off``.

    ``AGENT_MCP_CONFIG`` points the agent at a gateway without changing the pack. ``load_servers`` reads
    the file (``${VAR}`` interpolation, missing file); the gateway entry sets ``"continue_on_error": false``
    so an unset variable or a gateway that is down fails the build instead of dropping the tools.
    """
    if os.environ.get("AGENT_MCP", "on") == "off":
        return None
    override = os.environ.get("AGENT_MCP_CONFIG")
    if override:
        return str(Path(override).expanduser().resolve())
    config = pack / "mcp.json"
    return str(config) if config.is_file() else None


def _builder_tools() -> list[str]:
    """Harness built-ins for builder mode. File and shell tools only when Strands Box confines the process."""
    if os.environ.get("AGENT_SANDBOX") == "box":
        return ["read", "write", "edit", "shell", "programmatic_tool_caller"]
    return ["programmatic_tool_caller"]


# The harness's default "environment" plugin puts the working directory and the AGENTS.md of the
# process into the first user message (see create_harness, builtin_plugins). The agent needs
# only the date, which ContextInjector adds to the latest user message (docs: Context Injector).
def _today() -> ContextInjector:
    return ContextInjector(lambda context: f"<date>{date.today().isoformat()}</date>", name="today")


def _memory(user_id: str) -> dict:
    """Harness long-term memory (``MEMORY_STORE``) and the model that extracts it.

    Extraction runs outside the agent loop, so it cannot use the router: the SDK resolves it to
    ``aux_model`` (a plain ``Model``; a router is rejected there) and otherwise to the router's first
    candidate, the slow local model. ``MEMORY_EXTRACTOR_MODEL`` (default: the default chat model) fixes it,
    so switching the chat model does not change what is remembered (``aux_model`` in the ``Agent`` API).
    """
    memory = memory_option(user_id)
    if not memory:
        return {"memory": False}
    return {
        "memory": memory,
        "aux_model": build_model(os.environ.get("MEMORY_EXTRACTOR_MODEL") or default_spec()),
    }


def build_agent(mode: str, session_id: str | None, user_id: str = "local") -> Agent:
    """Return a ready agent for ``user_id``. ``session_id=None`` builds one with no session.

    Raises ``ValueError`` for an unknown mode or a malformed user id.

    The agent's model is a router over every usable allowlisted model; each turn names the one to use
    (``registry.UserChoice``), so one agent serves them all and keeps the conversation.
    """
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    pack = pack_dir()
    model = build_router()
    if not (pack / "instructions.md").is_file():
        raise FileNotFoundError(
            f"{pack / 'instructions.md'} not found: set AGENT_PACK_DIR to a pack folder "
            "(instructions.md, tools/, skills/)"
        )
    instructions = (pack / "instructions.md").read_text()
    mcp = _mcp_config(pack)  # remote MCP servers: connected when the agent first uses them, closed with it
    session = session_manager(user_id, session_id) if session_id else None
    # A custom session manager goes with ``storage`` (the user's part of the same store), so the context the
    # harness offloads is stored once per user and not embedded in every snapshot ("How sessions are stored",
    # https://strandsagents.com/docs/user-guide/harness/configure/sessions/).
    common = {
        "model": model,
        "session": session,
        "storage": user_storage(user_id) if session else None,
        "callback_handler": None,
    }
    # caching=None: the registry configures caching on each model instance, where the harness wants it.
    harness = {"builtin_plugins": [], "plugins": [_today()], "caching": None, **_memory(user_id)}

    if mode == "toolbox":
        return create_harness(
            **common,
            **harness,
            instructions=instructions,
            tools=_pack_tools(pack),
            mcp_servers=mcp,
            builtin_tools=[],
            skills=False,
        )
    if mode == "builder":
        return create_harness(
            **common,
            **harness,
            instructions=instructions,
            mcp_servers=mcp,
            builtin_tools=_builder_tools(),
            skills=str(pack / "skills"),
        )
    # Same loader and options create_harness uses for mcp_servers (https://strandsagents.com/docs/user-guide/sdk/tools/mcp-tools/)
    servers = MCPClient.load_servers(mcp, continue_on_error=True, prefix_with_server_name=True) if mcp else []
    # The same per-user store through the SDK's own MemoryManager (https://strandsagents.com/docs/user-guide/sdk/memory/overview/)
    memory = {}
    if harness["memory"]:
        memory = {
            "memory_manager": MemoryManager(stores=harness["memory"]["stores"]),
            "aux_model": harness["aux_model"],
        }
    # The same date injector as the harness modes, so the three modes see the same information.
    return Agent(
        model=model,
        tools=[*_pack_tools(pack), *servers],
        system_prompt=instructions,
        session_manager=session,
        storage=common["storage"],
        plugins=[_today()],
        callback_handler=None,
        **memory,
    )
