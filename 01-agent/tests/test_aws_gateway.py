"""The AWS track reaches every tool through one gateway (04-aws/04-gateway). Offline checks of its client files
and of the Box runner's handling of them."""

import importlib.util
import re
from pathlib import Path

import pytest
from strands.tools.mcp import MCPClient

AWS = Path(__file__).resolve().parents[2] / "04-aws"
FILES = {"lambda": AWS / "gateway" / "mcp.lambda.json", "agentcore": AWS / "gateway" / "mcp.agentcore.json"}
URL = "https://gw-id.gateway.bedrock-agentcore.us-east-1.amazonaws.com/mcp"
ENV = {
    "MCP_GATEWAY_URL": URL,
    "GATEWAY_CLIENT_ID": "id",
    "GATEWAY_CLIENT_SECRET": "secret-value-1234",
    "GATEWAY_ISSUER": "https://issuer.example",
    "GATEWAY_SCOPE": "api/invoke",
    "GATEWAY_TOKEN": "placeholder",
}
ALLOWED = [
    "awsdocs___aws___search_documentation",
    "awsdocs___aws___read_documentation",
    "codecheck___check_python_syntax",
    "deepwiki___ask_wiki_question",
    "context7___resolve-library-id",
]
BLOCKED = [
    "awsdocs___aws___list_regions",
    "awsdocs___aws___retrieve_skill",
    "awsdocs___aws___search_documentation2",
]


@pytest.mark.parametrize("name", FILES)
def test_client_file_loads_and_filters_tools(name, monkeypatch):
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    (client,) = MCPClient.load_servers(str(FILES[name]), prefix_with_server_name=True)
    allowed = client._tool_filters["allowed"]
    assert all(any(p.match(t) for p in allowed) for t in ALLOWED)
    assert not any(p.match(t) for t in BLOCKED for p in allowed)


@pytest.mark.parametrize("name", FILES)
def test_unset_gateway_url_fails_the_build(name, monkeypatch):
    monkeypatch.delenv("MCP_GATEWAY_URL", raising=False)
    with pytest.raises(ValueError, match="MCP_GATEWAY_URL"):
        MCPClient.load_servers(str(FILES[name]))


def test_agentcore_file_holds_no_secret_only_the_placeholder_variable():
    text = FILES["agentcore"].read_text()
    assert "client_secret" not in text and "${GATEWAY_TOKEN}" in text


@pytest.fixture
def runner(monkeypatch):
    monkeypatch.setenv("MCP_GATEWAY_URL", URL)
    monkeypatch.setenv("AGENT_PACK_DIR", str(Path(__file__).resolve().parents[1] / "packs" / "coding"))
    spec = importlib.util.spec_from_file_location("box_runner_t", AWS / "03-agentcore" / "box_runner.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.GATEWAY_CONFIG = FILES["agentcore"]  # the file the build copies next to box_runner.py
    return module


def test_box_policy_opens_only_the_gateway_host(runner):
    assert runner.mcp_hosts() == ["gw-id.gateway.bedrock-agentcore.us-east-1.amazonaws.com"]
    routes, hosts = runner.egress_routes({"GATEWAY_TOKEN": "t"})
    text = "\n".join(routes)
    assert 'secret.ref = "env://GATEWAY_TOKEN"' in text and "gw-id.gateway" in text
    assert (
        "mcp.deepwiki.com" not in " ".join(hosts)
        and "gw-id.gateway.bedrock-agentcore.us-east-1.amazonaws.com" in hosts
    )


def test_unexpanded_gateway_url_raises(runner, monkeypatch):
    monkeypatch.delenv("MCP_GATEWAY_URL")
    with pytest.raises(ValueError, match="does not expand"):
        runner.mcp_hosts()


def test_box_env_carries_the_file_and_no_token(runner, tmp_path, monkeypatch):
    monkeypatch.setenv("STATE_DYNAMODB_TABLE", "t")
    text = runner.box_config(tmp_path, tmp_path, [tmp_path, tmp_path], [])
    assert "AGENT_PACK_TOOLS" in text and "AGENT_MCP_CONFIG" in text and "MCP_GATEWAY_URL" in text
    assert not re.search(
        r"GATEWAY_TOKEN\s*=", text
    )  # the placeholder comes from the egress route, not from here
