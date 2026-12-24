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

# 1. Pinned dependencies from uv.lock: core + the `aws` extra, never the `server` extra, and never
#    FastAPI or uvicorn (the AWS track serves with a handler / the AgentCore entrypoint, not a web server).
REQ=$(mktemp)
EXCLUDES=(--no-emit-package fastapi)
if [ "$TARGET" = lambda ]; then
  EXCLUDES+=(--no-emit-package uvicorn --no-emit-package watchfiles --no-emit-package httptools
             --no-emit-package uvloop --no-emit-package websockets --no-emit-package bedrock-agentcore)
fi
uv export --frozen --no-dev --extra aws --no-emit-project --no-hashes "${EXCLUDES[@]}" 2>/dev/null \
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
uv build --wheel --out-dir "$WHEEL_DIR" . >/dev/null 2>&1
uv pip install --quiet --target "$OUT" --python-platform aarch64-manylinux_2_28 --python-version 3.13 \
  --no-deps "$WHEEL_DIR"/model_swap-*.whl
rm -rf "$WHEEL_DIR"
# The pack the agent code would load on a laptop: AGENT_PACK_DIR, else packs/$AGENT_PACK (model_swap.agent.pack_dir).
PACK=$(.venv/bin/python -c "import sys; sys.path.insert(0, '01-agent'); from model_swap.agent import pack_dir; print(pack_dir())")
cp -R "$PACK" "$OUT/pack"
echo "pack: $(basename "$PACK")"
if [ "$TARGET" = lambda ]; then cp 04-aws/02-lambda/handler.py "$OUT/handler.py"
else cp 04-aws/03-agentcore/entrypoint.py "$OUT/entrypoint.py"; fi

# 3. Lambda only: the AWS OpenTelemetry layer ships its own OpenTelemetry (a different version than
#    uv.lock). Packages in /var/task shadow the layer's and break its distro at import, so the layer
#    provides every opentelemetry package and this folder ships none of them.
if [ "$TARGET" = lambda ]; then
  find "$OUT" -maxdepth 1 \( -name 'opentelemetry' -o -name 'opentelemetry_*' \) -exec rm -rf {} +
fi

# 4. Console scripts: AgentCore looks for bin/opentelemetry-instrument in the zip. uv writes this
#    machine's Python path in the shebang, so point it at the runtime's Python. Lambda needs none.
if [ "$TARGET" = lambda ]; then rm -rf "$OUT/bin"
else
  for f in "$OUT"/bin/*; do [ -f "$f" ] || continue
    LC_ALL=C sed -i.bak '1s|^#!.*python.*$|#!/usr/bin/env python3|' "$f" && rm -f "$f.bak" && chmod 755 "$f"
  done
fi

# 5. Trim what the runtime never reads.
find "$OUT" -name '__pycache__' -type d -prune -exec rm -rf {} + 2>/dev/null || true
find "$OUT" -name '*.dist-info' -type d -prune -exec rm -rf {}/RECORD {}/direct_url.json 2>/dev/null || true
echo "built $OUT: $(du -sm "$OUT" | cut -f1) MB unzipped"
for bad in fastapi $([ "$TARGET" = lambda ] && echo uvicorn); do
  [ -e "$OUT/$bad" ] && { echo "FAIL: $bad is in the package" >&2; exit 1; }
done
echo "ok: no fastapi$([ "$TARGET" = lambda ] && echo ', no uvicorn')"
