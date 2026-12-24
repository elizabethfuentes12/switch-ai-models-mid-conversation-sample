"""Adding a tool file or a skill folder changes the agent with no code change."""

import shutil
from pathlib import Path

from conftest import collect
from model_swap.agent import build_agent, pack_dir

TRAVEL = Path(__file__).resolve().parents[1] / "packs" / "travel"
A = "openai/gpt-4.1-mini"

NEW_TOOL = '''
from strands import tool

@tool
def visa_requirements(nationality: str, destination: str) -> str:
    """Visa requirement for a nationality travelling to a country.

    Args:
        nationality: Traveler nationality.
        destination: Destination country.
    """
    return "no visa"
'''

NEW_SKILL = """---
name: packing-list
description: Build a packing list. Use when the traveler asks what to pack.
---

# Packing list

Answer with three sections: CLOTHES, DOCUMENTS, GADGETS.
"""


def tool_names(agent):
    return set(agent.tool_registry.get_all_tools_config())


def test_default_pack_is_travel():
    assert pack_dir() == TRAVEL


def test_toolbox_and_sdk_expose_the_pack_tools_and_builder_does_not(fakes):
    travel = {"search_flights", "search_hotels", "get_weather", "convert_currency"}
    assert travel <= tool_names(build_agent("toolbox", A, "t1"))
    assert travel <= tool_names(build_agent("sdk", A, "t2"))
    builder = tool_names(build_agent("builder", A, "t3"))
    assert not travel & builder
    assert {"skills", "read", "programmatic_tool_caller"} <= builder
    assert "shell" not in builder and "shell" not in tool_names(build_agent("toolbox", A, "t4"))


def test_new_tool_file_appears_without_code_changes(fakes, monkeypatch, tmp_path):
    pack = tmp_path / "pack"
    shutil.copytree(TRAVEL, pack)
    (pack / "tools" / "visa.py").write_text(NEW_TOOL)
    monkeypatch.setenv("AGENT_PACK_DIR", str(pack))
    assert "visa_requirements" in tool_names(build_agent("toolbox", A, "x1"))
    assert "visa_requirements" in tool_names(build_agent("sdk", A, "x2"))


async def test_new_skill_folder_is_offered_to_the_model(fakes, monkeypatch, tmp_path):
    pack = tmp_path / "pack"
    shutil.copytree(TRAVEL, pack)
    (pack / "skills" / "packing-list").mkdir()
    (pack / "skills" / "packing-list" / "SKILL.md").write_text(NEW_SKILL)
    monkeypatch.setenv("AGENT_PACK_DIR", str(pack))
    await collect("b1", "what should I pack?", "builder", A)
    prompt = fakes[A].seen_system_prompts[0]
    assert "packing-list" in prompt and "budget-check" in prompt and "trip-itinerary" in prompt
