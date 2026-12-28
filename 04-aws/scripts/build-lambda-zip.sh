#!/usr/bin/env bash
# Build the Lambda package as a folder that CDK zips: handler + core package + pack + dependencies
# for Linux arm64 / Python 3.13. No container: uv resolves prebuilt wheels for the target platform.
#   bash 04-aws/scripts/build-lambda-zip.sh
# The same dependency set serves AgentCore (03-agentcore) with --agentcore.
set -euo pipefail
cd "$(dirname "$0")/../.."
TARGET=lambda; [ "${1:-}" = "--agentcore" ] && TARGET=agentcore
OUT="04-aws/build/$TARGET"
rm -rf "$OUT" && mkdir -p "$OUT"

# 1. Pinned dependencies from 01-agent/uv.lock: core + the `aws` extra, never the `server` extra, and never
#    FastAPI (the AWS track uses a plain Lambda handler / the AgentCore entrypoint). AgentCore gets
#    uvicorn from bedrock-agentcore.
REQ=$(mktemp)
EXCLUDES=(--no-emit-package fastapi)
if [ "$TARGET" = lambda ]; then
  EXCLUDES+=(--no-emit-package watchfiles --no-emit-package httptools
             --no-emit-package uvloop --no-emit-package websockets --no-emit-package bedrock-agentcore)
fi
uv export --project 01-agent --frozen --no-dev --extra aws --no-emit-project --no-hashes "${EXCLUDES[@]}" \
  | grep -v '^#' | sed 's/ *#.*//' | grep -v '^ *$' > "$REQ"
if [ "$TARGET" = lambda ]; then
  uv pip install --quiet --target "$OUT" --python-platform aarch64-manylinux_2_28 --python-version 3.13 \
    --only-binary :all: --no-deps -r "$REQ"
else
  # AgentCore: the runtime does not bundle ADOT (docs: acv-strands-on-runtime). aws-opentelemetry-distro
  # pins its own OpenTelemetry release, so the OpenTelemetry packages are left out of the lock's list and
  # resolved with the distro, everything else stays at the lock's pins.
  grep -v -E '^(opentelemetry-|pyyaml==|protobuf==)' "$REQ" > "$REQ.agentcore"
  uv pip install --quiet --target "$OUT" --python-platform aarch64-manylinux_2_28 --python-version 3.13 \
    --only-binary :all: -r "$REQ.agentcore" "aws-opentelemetry-distro==0.24.0"
  rm -f "$REQ.agentcore"
fi
rm -f "$REQ"

# 2. The core package as a wheel (pure Python), then the pack and the adapter.
WHEEL_DIR=$(mktemp -d)
uv build --quiet --wheel --out-dir "$WHEEL_DIR" 01-agent
uv pip install --quiet --target "$OUT" --python-platform aarch64-manylinux_2_28 --python-version 3.13 \
  --no-deps "$WHEEL_DIR"/model_swap-*.whl
rm -rf "$WHEEL_DIR"
# The pack the agent code would load on a laptop: AGENT_PACK_DIR, else packs/$AGENT_PACK (model_swap.agent.pack_dir).
PACK=$(01-agent/.venv/bin/python -c "import sys; sys.path.insert(0, '01-agent'); from model_swap.agent import pack_dir; print(pack_dir())")
cp -R "$PACK" "$OUT/pack"
echo "pack: $(basename "$PACK")"
# The agent sees only the gateway (04-aws/04-gateway): its MCP servers file goes next to the adapter. Lambda
# authenticates with the `auth` block, the Box runner injects a bearer header instead.
if [ "$TARGET" = lambda ]; then cp 04-aws/02-lambda/handler.py "$OUT/"; cp 04-aws/gateway/mcp.lambda.json "$OUT/mcp.gateway.json"
else cp 04-aws/03-agentcore/{entrypoint,box_runner,box_agent}.py "$OUT/"; cp 04-aws/gateway/mcp.agentcore.json "$OUT/mcp.gateway.json"; fi

# 2b. AgentCore only: Strands Box (release archive, checksum from the release's SHA256SUMS.txt), the
#     main executable and its two helpers kept together, as the Linux requirements page asks.
if [ "$TARGET" = agentcore ]; then
  BOX_VERSION=v0.4.1
  CACHE="04-aws/build/cache"; mkdir -p "$CACHE"
  ARCHIVE="box-$BOX_VERSION-linux-arm64.tar.gz"
  BASE="https://github.com/strands-agents/box/releases/download/$BOX_VERSION"
  [ -f "$CACHE/$ARCHIVE" ] || curl -fsSL "$BASE/$ARCHIVE" -o "$CACHE/$ARCHIVE"
  curl -fsSL "$BASE/SHA256SUMS.txt" -o "$CACHE/SHA256SUMS.txt"
  (cd "$CACHE" && grep " $ARCHIVE\$" SHA256SUMS.txt | shasum -a 256 -c -) >&2
  mkdir -p "$OUT/box-core" && tar -xzf "$CACHE/$ARCHIVE" -C "$OUT/box-core"
  chmod 755 "$OUT"/box-core/*
  echo "box: $BOX_VERSION"
fi

# 3. Lambda only: the AWS OpenTelemetry layer ships its own OpenTelemetry (a different version than
#    uv.lock). Packages in /var/task shadow the layer's and break its distro at import, so the layer
#    provides every opentelemetry package and this folder ships none of them.
if [ "$TARGET" = lambda ]; then
  find "$OUT" -maxdepth 1 \( -name 'opentelemetry' -o -name 'opentelemetry_*' \) -exec rm -rf {} +
fi

# 4. Console scripts: AgentCore looks for bin/opentelemetry-instrument in the zip. uv writes this
#    machine's Python path in the shebang, so point it at the runtime's Python. Lambda needs none.
#    Both keep bin/monty: the harness's programmatic_tool_caller runs code in Monty workers spawned from that binary,
#    and the stacks point MONTY_BIN at it (pydantic_monty's own lookup fails under /var/task, see the stack comments).
if [ "$TARGET" = lambda ]; then find "$OUT/bin" -type f ! -name monty -delete
else
  for f in "$OUT"/bin/*; do [ -f "$f" ] || continue
    LC_ALL=C sed -i.bak '1s|^#!.*python.*$|#!/usr/bin/env python3|' "$f" && rm -f "$f.bak" && chmod 755 "$f"
  done
fi

# 5. Trim what the runtime never reads.
find "$OUT" -name '__pycache__' -type d -prune -exec rm -rf {} + 2>/dev/null || true
find "$OUT" -name '*.dist-info' -type d -prune -exec sh -c 'rm -f "$1/RECORD" "$1/direct_url.json"' _ {} \;
echo "built $OUT: $(du -sm "$OUT" | cut -f1) MB unzipped"
[ -e "$OUT/fastapi" ] && { echo "FAIL: fastapi is in the package" >&2; exit 1; }
[ -x "$OUT/bin/monty" ] || { echo "FAIL: bin/monty missing (programmatic_tool_caller needs it)" >&2; exit 1; }
[ "$TARGET" = agentcore ] && { [ -d "$OUT/jwt" ] || { echo "FAIL: PyJWT missing (entrypoint.py decodes the Cognito token with it)" >&2; exit 1; }; }
echo "ok: no fastapi"
