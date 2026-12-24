"""Opt-in: print what the model is given in each mode. Not collected by pytest.

    python 01-agent/tests/show_agent.py          # offline: tools, input schemas, prompt size
    OPENAI_API_KEY=... python 01-agent/tests/show_agent.py live   # plus one real builder turn

Uses the pack in AGENT_PACK_DIR, or the default pack. The live turn costs a fraction of a cent.
"""

import os
import sys

from model_swap.agent import MODES, build_agent
from model_swap.secrets import load_env

load_env()
os.environ.setdefault("MEMORY_STORE", "none")
LIVE = "live" in sys.argv[1:]
if not LIVE:  # building a model needs a credential to exist; offline it is never used
    os.environ.setdefault("OPENAI_API_KEY", "offline-placeholder")
SPEC = "openai/gpt-4.1-mini"
PROMPT = "Plan a day-by-day itinerary for 2 days in Lisbon."

for mode in MODES:
    agent = build_agent(mode, SPEC, f"show-{mode}")
    print(f"===== {mode}")
    for name, spec in sorted(agent.tool_registry.get_all_tools_config().items()):
        print(f"  {name}: {list(spec['inputSchema']['json'].get('properties', {}))}")
    print(f"  system prompt: {len(agent.system_prompt)} chars")

if LIVE:
    agent = build_agent("builder", SPEC, "show-live")
    result = agent(PROMPT)
    prompt = agent.system_prompt
    print("===== live builder turn")
    print(
        prompt[prompt.find("<available_skills>") :] if "<available_skills>" in prompt else "no skills block"
    )
    calls = [b["toolUse"] for m in agent.messages for b in m["content"] if "toolUse" in b]
    print("tool calls:", [(c["name"], c["input"]) for c in calls])
    print("first user message blocks:", [next(iter(b)) for b in agent.messages[0]["content"]])
    print("usage:", result.metrics.get_summary()["accumulated_usage"])
