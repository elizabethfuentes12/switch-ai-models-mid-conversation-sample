#!/usr/bin/env bash
# Run agentgateway on this machine with 03-open-source/gateway/config.yaml (loopback only).
#
#   03-open-source/scripts/gateway.sh          # downloads the pinned release once, checks its sha256, runs it
#
# Then start the agent with:
#   AGENT_PACK_TOOLS=off AGENT_MCP_CONFIG=03-open-source/gateway/mcp.json MCP_GATEWAY_URL=http://127.0.0.1:3000/mcp
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
VERSION=v1.8.1
case "$(uname -s)-$(uname -m)" in
  Darwin-arm64) ASSET=agentgateway-darwin-arm64 ;;
  Linux-aarch64 | Linux-arm64) ASSET=agentgateway-linux-arm64 ;;
  Linux-x86_64) ASSET=agentgateway-linux-amd64 ;;
  *) echo "no agentgateway release for $(uname -s)-$(uname -m)" >&2; exit 1 ;;
esac
BIN="$ROOT/03-open-source/.build/gateway/$VERSION/agentgateway"
if [ ! -x "$BIN" ]; then
  mkdir -p "$(dirname "$BIN")"
  BASE="https://github.com/agentgateway/agentgateway/releases/download/$VERSION"
  curl -fsSL -o "$BIN.tmp" "$BASE/$ASSET"
  WANT="$(curl -fsSL "$BASE/$ASSET.sha256" | awk '{print $1}')"
  echo "$WANT  $BIN.tmp" | shasum -a 256 -c - >/dev/null || { rm -f "$BIN.tmp"; echo "checksum mismatch" >&2; exit 1; }
  mv "$BIN.tmp" "$BIN" && chmod 755 "$BIN"
fi
# The session key encrypts MCP session ids; a new one per start is enough for one local client.
# The `pack` target runs pack_server.py with python3 from this folder: the 01-agent venv has strands and mcp.
cd "$ROOT/03-open-source/gateway"
PATH="$ROOT/01-agent/.venv/bin:$PATH" SESSION_KEY="${SESSION_KEY:-$(openssl rand -hex 32)}" exec "$BIN" -f config.yaml
