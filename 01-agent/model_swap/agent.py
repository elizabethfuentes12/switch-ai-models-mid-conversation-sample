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
from pathlib import Path

from strands import Agent
from strands_harness import create_harness

from .registry import build_model
from .state import memory_option, session_manager

MODES = ("toolbox", "builder", "sdk")
_PACKS = Path(__file__).resolve().parents[1] / "packs"


def pack_dir() -> Path:
    """The pack in use: ``AGENT_PACK_DIR`` (any folder) or ``packs/$AGENT_PACK`` (default travel)."""
    custom = os.environ.get("AGENT_PACK_DIR")
    return Path(custom) if custom else _PACKS / os.environ.get("AGENT_PACK", "travel")


def _tool_files(pack: Path) -> list[str]:
    return [str(path) for path in sorted((pack / "tools").glob("*.py"))]


def build_agent(mode: str, model_spec: str, session_id: str) -> Agent:
    """Return a ready agent. Raises ``ValueError`` for an unknown mode."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    pack = pack_dir()
    model = build_model(model_spec)
    instructions = (pack / "instructions.md").read_text()
    common = {"model": model, "session": session_manager(session_id), "callback_handler": None}

    if mode == "toolbox":
        return create_harness(
            **common,
            instructions=instructions,
            tools=_tool_files(pack),
            builtin_tools=[],
            skills=False,
            memory=memory_option(),
        )
    if mode == "builder":
        return create_harness(
            **common,
            instructions=instructions,
            builtin_tools=["read", "programmatic_tool_caller"],
            skills=str(pack / "skills"),
            memory=memory_option(),
        )
    return Agent(
        model=model,
        tools=_tool_files(pack),
        system_prompt=instructions,
        session_manager=common["session"],
        callback_handler=None,
    )
