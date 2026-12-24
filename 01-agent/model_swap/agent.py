"""Build the agent for a mode, a model and a session.

Three modes, one pack (instructions, tools, skills):

``toolbox``  harness + the pack's ``@tool`` functions. No skills, no built-in tools.
``builder``  harness + the pack's skills. Built-ins: ``read`` (skills load their references with
             it) and ``programmatic_tool_caller`` (arithmetic in a sandbox). No ``shell``: see
             "Why Builder has no shell" in docs/ARCHITECTURE.md.
``sdk``      a bare ``strands.Agent`` with the pack's tools: the same model without the harness,
             so the difference is visible.

Adding capability needs no code here: drop a ``.py`` with ``@tool`` functions in ``tools/`` or a
folder with a ``SKILL.md`` in ``skills/``.
"""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

from strands import Agent
from strands.tools.loader import load_tools_from_file_path
from strands.vended_plugins.context_injector import ContextInjector
from strands_harness import create_harness

from .registry import build_model
from .state import memory_option, session_manager

MODES = ("toolbox", "builder", "sdk")
_PACKS = Path(__file__).resolve().parents[1] / "packs"


def pack_dir() -> Path:
    """The pack in use: ``AGENT_PACK_DIR`` (any folder) or ``packs/$AGENT_PACK`` (default travel)."""
    custom = os.environ.get("AGENT_PACK_DIR")
    # resolve(): the skill <location> shown to the model is built from this path and the harness `read`
    # tool rejects relative paths. The default (_PACKS) is already absolute.
    return Path(custom).resolve() if custom else _PACKS / os.environ.get("AGENT_PACK", "travel")


def _pack_tools(pack: Path) -> list:
    """Load the pack's ``tools/*.py`` as tool objects, in file-name order.

    The SDK's string form (``Agent(tools=["path.py"])``) loads every file, so a helper module
    breaks the build, and it replaces a duplicate name silently. Loading with the SDK's own
    ``load_tools_from_file_path`` and passing the objects keeps the loader and fixes both:
    files starting with ``_`` are private helpers (a tool may import them), and a duplicate name
    raises here because a bare ``Agent`` replaces it silently (``create_harness`` raises, but its
    message does not name the files).
    """
    tools: list = []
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


# The harness's default "environment" plugin puts the working directory and the AGENTS.md of the
# process into the first user message (see create_harness, builtin_plugins). A travel agent needs
# only the date, which ContextInjector adds to the latest user message (docs: Context Injector).
def _today() -> ContextInjector:
    return ContextInjector(lambda context: f"<date>{date.today().isoformat()}</date>", name="today")


def build_agent(mode: str, model_spec: str, session_id: str | None) -> Agent:
    """Return a ready agent. ``session_id=None`` builds one with no session. Raises ``ValueError`` for an unknown mode."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    pack = pack_dir()
    model = build_model(model_spec)
    if not (pack / "instructions.md").is_file():
        raise FileNotFoundError(
            f"{pack / 'instructions.md'} not found: set AGENT_PACK_DIR to a pack folder "
            "(instructions.md, tools/, skills/)"
        )
    instructions = (pack / "instructions.md").read_text()
    common = {
        "model": model,
        "session": session_manager(session_id) if session_id else None,
        "callback_handler": None,
    }
    # caching=None: the registry configures caching on each model instance, where the harness wants it.
    harness = {"builtin_plugins": [], "plugins": [_today()], "caching": None}

    if mode == "toolbox":
        return create_harness(
            **common,
            **harness,
            instructions=instructions,
            tools=_pack_tools(pack),
            builtin_tools=[],
            skills=False,
            memory=memory_option(),
        )
    if mode == "builder":
        return create_harness(
            **common,
            **harness,
            instructions=instructions,
            builtin_tools=["read", "programmatic_tool_caller"],
            skills=str(pack / "skills"),
            memory=memory_option(),
        )
    return Agent(
        model=model,
        tools=_pack_tools(pack),
        system_prompt=instructions,
        session_manager=common["session"],
        callback_handler=None,
    )
