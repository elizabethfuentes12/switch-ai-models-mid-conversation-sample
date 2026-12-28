#!/bin/sh
# The tools container: the MicroVM hooks (hooks.py, MicroVM only), then agentgateway on port 3000.
# agentgateway starts pack_server.py itself (stdio target) with python3 from /app/.venv.
set -eu
cd /app/gateway
python3 hooks.py &
# SESSION_KEY encrypts MCP session ids; the platform can pass one, else one per start.
SESSION_KEY="${SESSION_KEY:-$(python3 -c 'import secrets; print(secrets.token_hex(32))')}" exec agentgateway -f config.yaml
