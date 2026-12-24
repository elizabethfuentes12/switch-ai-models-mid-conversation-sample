"""Adding a tool file or a skill folder changes the agent with no code change."""

import re
import shutil
import tomllib
from datetime import date
from pathlib import Path

import pytest
from conftest import collect
from model_swap.agent import _mcp_config, build_agent, pack_dir

PACKS = Path(__file__).resolve().parents[1] / "packs"
TRAVEL, CODING = PACKS / "travel", PACKS / "coding"
A = "openai/gpt-6-luna"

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


def test_default_pack_is_coding(monkeypatch):
    monkeypatch.delenv("AGENT_PACK")
    assert pack_dir() == CODING


def test_coding_pack_tools_skills_and_mcp_config(fakes, monkeypatch):
    monkeypatch.setenv("AGENT_PACK", "coding")
    assert "check_python_syntax" in tool_names(build_agent("toolbox", A, "c1"))
    assert "check_python_syntax" in tool_names(build_agent("sdk", A, "c2"))
    assert _mcp_config(CODING) is None  # AGENT_MCP=off
    monkeypatch.setenv("AGENT_MCP", "on")
    assert _mcp_config(CODING) == str(CODING / "mcp.json")
    assert _mcp_config(TRAVEL) is None  # no mcp.json


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("def f(x):\n    return x\n", {"valid": True, "definitions": ["f"]}),
        ("def f(x)\n    return x\n", {"valid": False, "line": 1}),
        ("x" * 20_001, {"valid": False}),
    ],
)
def test_check_python_syntax_parses_without_running(code, expected):
    from strands.tools.loader import load_tools_from_file_path

    (check,) = load_tools_from_file_path(str(CODING / "tools" / "code.py"))
    result = check._tool_func(code)
    assert expected.items() <= result.items()


def test_toolbox_and_sdk_expose_the_pack_tools_and_builder_does_not(fakes):
    travel = {"search_flights", "search_hotels", "get_weather", "convert_currency"}
    assert travel <= tool_names(build_agent("toolbox", A, "t1"))
    assert travel <= tool_names(build_agent("sdk", A, "t2"))
    builder = tool_names(build_agent("builder", A, "t3"))
    assert not travel & builder
    assert {"skills", "programmatic_tool_caller"} <= builder
    assert "shell" not in tool_names(build_agent("toolbox", A, "t4"))


def test_builder_gets_host_file_and_shell_tools_only_inside_strands_box(fakes, monkeypatch):
    host_tools = {"read", "write", "edit", "shell"}
    assert not host_tools & tool_names(build_agent("builder", A, "s1"))
    monkeypatch.setenv("AGENT_SANDBOX", "box")
    assert host_tools <= tool_names(build_agent("builder", A, "s2"))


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


async def test_relative_agent_pack_dir_gives_the_model_absolute_skill_locations(fakes, monkeypatch, tmp_path):
    # The harness `read` tool rejects relative paths, and the skill <location> is built from pack_dir().
    shutil.copytree(TRAVEL, tmp_path / "rel-pack")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AGENT_PACK_DIR", "rel-pack")
    assert pack_dir().is_absolute()
    await collect("r1", "plan an itinerary", "builder", A)
    locations = re.findall(r"<location>(.*?)</location>", fakes[A].seen_system_prompts[0])
    assert locations and all(Path(p).is_absolute() for p in locations)


def pack_copy(monkeypatch, tmp_path):
    pack = tmp_path / "pack"
    shutil.copytree(TRAVEL, pack)
    monkeypatch.setenv("AGENT_PACK_DIR", str(pack))
    return pack


def tool_file(name: str, tool_name: str) -> str:
    return f"from strands import tool\n\n@tool\ndef {tool_name}(x: str) -> str:\n    '{name}'\n    return x\n"


@pytest.mark.parametrize("mode", ["toolbox", "sdk"])
def test_private_helper_module_is_ignored_and_importable_by_a_tool(fakes, monkeypatch, tmp_path, mode):
    pack = pack_copy(monkeypatch, tmp_path)
    (pack / "tools" / "_helpers.py").write_text("VALUE = 'ok'\n")
    (pack / "tools" / "uses_helper.py").write_text(
        "from strands import tool\nfrom _helpers import VALUE\n\n@tool\n"
        "def uses_helper(x: str) -> str:\n    'Return VALUE.'\n    return VALUE\n"
    )
    assert "uses_helper" in tool_names(build_agent(mode, A, "h1"))


def test_public_file_without_a_tool_names_the_file(fakes, monkeypatch, tmp_path):
    pack = pack_copy(monkeypatch, tmp_path)
    (pack / "tools" / "helpers.py").write_text("VALUE = 1\n")
    with pytest.raises(ValueError, match="helpers.py"):
        build_agent("toolbox", A, "h2")


@pytest.mark.parametrize("mode", ["toolbox", "sdk"])
def test_duplicate_tool_names_across_files_raise(fakes, monkeypatch, tmp_path, mode):
    pack = pack_copy(monkeypatch, tmp_path)
    (pack / "tools" / "zdup.py").write_text(tool_file("again", "get_weather"))
    with pytest.raises(ValueError, match=r"get_weather.*travel\.py.*zdup\.py"):
        build_agent(mode, A, "d1")


def test_pack_tool_named_like_a_harness_builtin_raises(fakes, monkeypatch, tmp_path):
    monkeypatch.setenv("MEMORY_STORE", "memory")
    pack = pack_copy(monkeypatch, tmp_path)
    (pack / "tools" / "mine.py").write_text(tool_file("mine", "search_memory"))
    with pytest.raises(ValueError, match="search_memory"):
        build_agent("toolbox", A, "d2")


def test_pack_without_instructions_says_how_to_point_at_one(fakes, monkeypatch, tmp_path):
    pack = pack_copy(monkeypatch, tmp_path)
    (pack / "instructions.md").unlink()
    with pytest.raises(FileNotFoundError, match="AGENT_PACK_DIR"):
        build_agent("toolbox", A, "i1")


def test_models_json_is_declared_as_package_data():
    # Config guard only: it reads pyproject.toml. It cannot catch a wrong path or a broken wheel.
    pyproject = tomllib.loads((Path(__file__).resolve().parents[2] / "pyproject.toml").read_text())
    assert "models.json" in pyproject["tool"]["setuptools"]["package-data"]["model_swap"]


@pytest.mark.parametrize("mode", ["toolbox", "builder"])
async def test_model_sees_the_date_and_not_the_host_agents_md(fakes, monkeypatch, tmp_path, mode):
    marker = "UNIQUE-HOST-AGENTS-MARKER"
    (tmp_path / "AGENTS.md").write_text(f"# AGENTS.md\n{marker}\n")
    monkeypatch.chdir(tmp_path)
    await collect("e1", "hello", mode, A)
    sent = str(fakes[A].seen_messages[0])
    assert marker not in sent and str(tmp_path) not in sent
    assert f"<date>{date.today().isoformat()}</date>" in sent


@pytest.mark.parametrize("mode", ["toolbox", "sdk"])
def test_pack_without_a_tools_folder_builds_with_no_pack_tools(fakes, monkeypatch, tmp_path, mode):
    pack = pack_copy(monkeypatch, tmp_path)
    shutil.rmtree(pack / "tools")
    names = tool_names(build_agent(mode, A, "n1"))
    assert "search_flights" not in names and "get_weather" not in names
