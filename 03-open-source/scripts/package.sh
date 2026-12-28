#!/usr/bin/env bash
# Build the three zips OpenTofu uploads: the agent and tools MicroVM build contexts, and the broker function.
#
#   [PACK=coding] 03-open-source/scripts/package.sh  -> 03-open-source/.build/{image,tools}.{zip,tag}, broker.zip
#
# tools.zip: gateway/Dockerfile at the root, gateway/, the pack's tools/ and the agent's lock (pack_server.py).
# image.zip: microvm/Dockerfile at the root plus what it copies. Lambda runs it in AWS; no local Docker.
# broker.zip: broker/handler.py plus boto3 at the version 01-agent/uv.lock pins (it knows the lambda-microvms API;
# the runtime's bundled boto3 may not). Pure-Python wheels only, so the zip is the same on any laptop.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
OUT="$ROOT/03-open-source/.build"
PACK="${PACK:-coding}"
rm -rf "$OUT" && mkdir -p "$OUT/image/pack" "$OUT/image/server" "$OUT/image/microvm" "$OUT/broker" "$OUT/tools/pack"

cd "$ROOT"
test -d "01-agent/packs/$PACK" || { echo "no pack 01-agent/packs/$PACK" >&2; exit 1; }
cp 03-open-source/microvm/Dockerfile 01-agent/pyproject.toml 01-agent/uv.lock "$OUT/image/"
rsync -a --exclude __pycache__ 01-agent/model_swap "$OUT/image/"
rsync -a --exclude __pycache__ "01-agent/packs/$PACK/" "$OUT/image/pack/"
cp 03-open-source/server/app.py "$OUT/image/server/"
cp 03-open-source/microvm/main.py 03-open-source/microvm/start.sh 03-open-source/microvm/mcp.json "$OUT/image/microvm/"
cp 03-open-source/gateway/Dockerfile 01-agent/pyproject.toml 01-agent/uv.lock "$OUT/tools/"
rsync -a --exclude __pycache__ --exclude Dockerfile --exclude mcp.json 03-open-source/gateway "$OUT/tools/"
rsync -a --exclude __pycache__ "01-agent/packs/$PACK/tools" "$OUT/tools/pack/"
# Fixed timestamps: the same inputs give the same zip and the same tag.
for z in image tools; do
  find "$OUT/$z" -exec touch -t 202601010000 {} +  # secrets-scan: allow (fixed timestamp for a reproducible zip)
  (cd "$OUT/$z" && find . -type f | LC_ALL=C sort | zip -q -X "$OUT/$z.zip" -@)
  (cd "$OUT/$z" && find . -type f | LC_ALL=C sort | xargs shasum -a 256) | shasum -a 256 | cut -c1-12 >"$OUT/$z.tag"
done

BOTO3="$(awk '/^name = "boto3"$/{getline; print $3}' 01-agent/uv.lock | tr -d '"')"
python3 -m pip install --quiet --disable-pip-version-check --no-warn-conflicts --no-compile --only-binary=:all: --target "$OUT/broker" "boto3==$BOTO3"
cp 03-open-source/broker/handler.py "$OUT/broker/"
find "$OUT/broker" -exec touch -t 202601010000 {} +  # secrets-scan: allow (fixed timestamp for a reproducible zip)
(cd "$OUT/broker" && find . -type f -not -path '*/__pycache__/*' | LC_ALL=C sort | zip -q -X "$OUT/broker.zip" -@)
rm -rf "$OUT/image" "$OUT/broker" "$OUT/tools"
echo "image.zip $(du -h "$OUT/image.zip" | cut -f1) tag $(cat "$OUT/image.tag"); tools.zip $(du -h "$OUT/tools.zip" | cut -f1) tag $(cat "$OUT/tools.tag"); broker.zip $(du -h "$OUT/broker.zip" | cut -f1)"
