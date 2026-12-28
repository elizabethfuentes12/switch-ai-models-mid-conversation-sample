"""Adding a tool file or a skill folder changes the agent with no code change."""

import json
import re
import shutil
import subprocess
import zipfile
from datetime import date
from pathlib import Path

import pytest
from conftest import collect
from model_swap.agent import _mcp_config, _pack_tools, build_agent, pack_dir
from strands.tools.mcp import MCPClient

PACKS = Path(__file__).resolve().parents[1] / "packs"
TRAVEL, CODING = PACKS / "travel", PACKS / "coding"
A = "openai/gpt-6-luna"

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


def test_coding_pack_tool_and_mcp_config(fakes, monkeypatch):
    monkeypatch.setenv("AGENT_PACK", "coding")
    assert "check_python_syntax" in tool_names(build_agent("toolbox", "c1"))
    assert "check_python_syntax" in tool_names(build_agent("sdk", "c2"))
    assert _mcp_config(CODING) is None  # AGENT_MCP=off
    monkeypatch.setenv("AGENT_MCP", "on")
    assert _mcp_config(CODING) == str(CODING / "mcp.json")
    assert _mcp_config(TRAVEL) is None  # no mcp.json


GATEWAY_MCP = Path(__file__).resolve().parents[2] / "03-open-source" / "gateway" / "mcp.json"


def test_agent_mcp_config_points_at_the_gateway(fakes, monkeypatch):
    monkeypatch.setenv("AGENT_MCP", "on")
    monkeypatch.setenv("AGENT_MCP_CONFIG", str(GATEWAY_MCP))
    assert _mcp_config(CODING) == str(GATEWAY_MCP)  # overrides the pack's mcp.json
    # The gateway entry opts out of continue_on_error: an unset MCP_GATEWAY_URL fails the build.
    monkeypatch.delenv("MCP_GATEWAY_URL", raising=False)
    with pytest.raises(ValueError, match="MCP_GATEWAY_URL"):
        MCPClient.load_servers(_mcp_config(CODING), continue_on_error=True)
    monkeypatch.setenv("AGENT_MCP", "off")
    assert _mcp_config(CODING) is None  # off wins over the override


def test_pack_tools_off_leaves_the_tools_to_the_gateway(monkeypatch):
    monkeypatch.setenv("AGENT_PACK_TOOLS", "off")
    assert _pack_tools(CODING) == []
    monkeypatch.setenv("AGENT_PACK_TOOLS", "on")
    assert [t.tool_name for t in _pack_tools(CODING)] == ["check_python_syntax"]


def test_gateway_allow_list_matches_the_pack():
    # The gateway's mcpAuthorization rule restates the pack's tool_filters for AWS Knowledge.
    pack = json.loads((CODING / "mcp.json").read_text())["mcpServers"]["aws_knowledge"]["tool_filters"][
        "allowed"
    ]
    rule = (GATEWAY_MCP.parent / "config.yaml").read_text()
    assert re.findall(r'"(aws___\w+)"', rule) == pack


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("def f(x):\n    return x\n", {"valid": True}),
        ("def f(x)\n    return x\n", {"valid": False, "line": 1}),
    ],
)
def test_check_python_syntax_parses_without_running(code, expected):
    from strands.tools.loader import load_tools_from_file_path

    (check,) = load_tools_from_file_path(str(CODING / "tools" / "code.py"))
    result = check(code)  # a decorated tool stays directly callable
    assert expected.items() <= result.items()


def test_toolbox_and_sdk_expose_the_pack_tools_and_builder_does_not(fakes):
    travel = {"trip_dates"}
    assert travel <= tool_names(build_agent("toolbox", "t1"))
    assert travel <= tool_names(build_agent("sdk", "t2"))
    builder = tool_names(build_agent("builder", "t3"))
    assert not travel & builder
    assert {"skills", "programmatic_tool_caller"} <= builder
    assert "shell" not in tool_names(build_agent("toolbox", "t4"))


def test_builder_gets_host_file_and_shell_tools_only_inside_strands_box(fakes, monkeypatch):
    host_tools = {"read", "write", "edit", "shell"}
    assert not host_tools & tool_names(build_agent("builder", "s1"))
    monkeypatch.setenv("AGENT_SANDBOX", "box")
    assert host_tools <= tool_names(build_agent("builder", "s2"))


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
    assert "uses_helper" in tool_names(build_agent(mode, "h1"))


def test_public_file_without_a_tool_names_the_file(fakes, monkeypatch, tmp_path):
    pack = pack_copy(monkeypatch, tmp_path)
    (pack / "tools" / "helpers.py").write_text("VALUE = 1\n")
    with pytest.raises(ValueError, match="helpers.py"):
        build_agent("toolbox", "h2")


@pytest.mark.parametrize("mode", ["toolbox", "sdk"])
def test_duplicate_tool_names_across_files_raise(fakes, monkeypatch, tmp_path, mode):
    pack = pack_copy(monkeypatch, tmp_path)
    (pack / "tools" / "zdup.py").write_text(tool_file("again", "trip_dates"))
    with pytest.raises(ValueError, match=r"trip_dates.*trip_dates\.py.*zdup\.py"):
        build_agent(mode, "d1")


def test_pack_without_instructions_says_how_to_point_at_one(fakes, monkeypatch, tmp_path):
    pack = pack_copy(monkeypatch, tmp_path)
    (pack / "instructions.md").unlink()
    with pytest.raises(FileNotFoundError, match="AGENT_PACK_DIR"):
        build_agent("toolbox", "i1")


def test_built_wheel_contains_models_json(tmp_path):
    root = Path(__file__).resolve().parents[1]  # 01-agent: the project with pyproject.toml
    subprocess.run(
        ["uv", "build", "--wheel", "-o", str(tmp_path), str(root)], check=True, capture_output=True
    )
    (wheel,) = tmp_path.glob("*.whl")
    assert "model_swap/models.json" in zipfile.ZipFile(wheel).namelist()


@pytest.mark.parametrize("mode", ["toolbox", "builder"])
async def test_model_sees_the_date_and_not_the_host_agents_md(fakes, monkeypatch, tmp_path, mode):
    marker = "UNIQUE-HOST-AGENTS-MARKER"
    (tmp_path / "AGENTS.md").write_text(f"# AGENTS.md\n{marker}\n")
    monkeypatch.chdir(tmp_path)
    await collect("e1", "hello", mode, A)
    sent = str(fakes[A].seen_messages[0])
    assert marker not in sent and str(tmp_path) not in sent
    assert f"<date>{date.today().isoformat()}</date>" in sent


def test_memory_store_adds_search_memory_and_fixes_the_extraction_model(fakes, monkeypatch):
    monkeypatch.setenv("MEMORY_STORE", "memory")
    monkeypatch.setenv("MEMORY_EXTRACTOR_MODEL", "anthropic/claude-haiku-5-5")
    agent = build_agent("toolbox", "mem1")
    assert "search_memory" in tool_names(agent)
    assert agent.aux_model is fakes["anthropic/claude-haiku-5-5"]


def test_memory_store_is_per_user(fakes, monkeypatch):
    monkeypatch.setenv("MEMORY_STORE", "memory")
    from model_swap import state

    assert [s.name for s in state.memory_option("alice")["stores"]] == ["user-alice"]
    assert [s.name for s in state.memory_option("bob")["stores"]] == ["user-bob"]
    assert "search_memory" in tool_names(build_agent("sdk", "m1", "alice"))  # sdk mode gets the same store


def test_memory_is_off_until_a_storage_is_named(fakes):
    assert build_agent("toolbox", "m3").memory_manager is None


def test_trip_dates_adds_nights_and_names_weekdays():
    from strands.tools.loader import load_tools_from_file_path

    (trip_dates,) = load_tools_from_file_path(str(TRAVEL / "tools" / "trip_dates.py"))
    result = trip_dates("2026-12-30", 3)
    assert result["end"] == "2027-01-02" and result["days"][0] == {
        "date": "2026-12-30",
        "weekday": "Wednesday",
    }
    assert "error" in trip_dates("30/12/2026", 3) and "error" in trip_dates("2026-12-30", 0)
