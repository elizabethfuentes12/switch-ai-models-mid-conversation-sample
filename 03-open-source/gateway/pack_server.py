"""Serve a pack's @tool functions as one MCP server over stdio, for agentgateway's `pack` target.

agentgateway starts this file as a subprocess (stdio target, https://agentgateway.dev/docs/standalone/latest/integrations/mcp/servers/stdio/).
A Strands @tool is a plain callable with the original signature, so FastMCP (the official MCP Python SDK)
registers it as is: the tool code lives only in the pack. Same rules as the agent: every `tools/*.py` not
starting with `_`, in file-name order. PACK_TOOLS_DIR names the folder (default: the coding pack).
"""

import os
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from strands.tools.loader import load_tools_from_file_path

DEFAULT = Path(__file__).resolve().parents[2] / "01-agent" / "packs" / "coding" / "tools"
server = FastMCP("pack")
for path in sorted(Path(os.environ.get("PACK_TOOLS_DIR", DEFAULT)).glob("[!_]*.py")):
    for tool in load_tools_from_file_path(str(path)):
        server.add_tool(tool, name=tool.tool_name, description=tool.tool_spec["description"])

if __name__ == "__main__":
    server.run()  # stdio
