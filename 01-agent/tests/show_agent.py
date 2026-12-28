"""Opt-in: print what the model is given in each mode. Not collected by pytest.

    python 01-agent/tests/show_agent.py   # tools, input schemas, prompt size per mode

Uses the pack in AGENT_PACK_DIR, or the default pack. Offline: no model is called.
"""

import os

from dotenv import load_dotenv
from model_swap.agent import MODES, build_agent

load_dotenv()
# building a model needs a credential to exist; it is never used
os.environ.setdefault("OPENAI_API_KEY", "offline-placeholder")
os.environ.setdefault("MEMORY_STORE", "none")

for mode in MODES:
    agent = build_agent(mode, f"show-{mode}")
    print(f"===== {mode}")
    for name, spec in sorted(agent.tool_registry.get_all_tools_config().items()):
        print(f"  {name}: {list(spec['inputSchema']['json'].get('properties', {}))}")
    print(f"  system prompt: {len(agent.system_prompt)} chars")
