# The Lambda MicroVM image: the agent (FastAPI adapter + hooks, microvm/main.py) and Ollama with qwen3:4b.
# Lambda runs this file in AWS from the zip that scripts/package.sh makes, so no local Docker is needed
# ("MicroVM images" > "How Lambda builds a MicroVM image"). Zip layout: this Dockerfile at the root, then
# pyproject.toml and uv.lock (from 01-agent), model_swap/, pack/, server/app.py, microvm/.
#
# Container base: the Lambda AL2023 image, whose OpenSSL is the snapshot-safe build ("Working with
# snapshots" > "Handling uniqueness"). Python is the distribution's python3.13, linked to that OpenSSL.
FROM public.ecr.aws/lambda/microvms:al2023-minimal

ARG OLLAMA_VERSION=0.40.25
ARG OLLAMA_SHA256=cdc2e8b70f6550fc42979eafc2dc1b8d1d2ed9343f430660696bb0a81027c373
ARG MODEL=qwen3:4b

RUN dnf install -y python3.13 tar zstd shadow-utils findutils \
 && dnf clean all && rm -rf /var/cache/dnf \
 && useradd --system --uid 10001 --create-home --home-dir /home/agent --shell /sbin/nologin agent

# Ollama: the official Linux arm64 release, checked against the sha256 GitHub publishes; GPU libraries are
# left out (MicroVMs are CPU only).
RUN curl -fsSL -o /tmp/ollama.tar.zst \
      "https://github.com/ollama/ollama/releases/download/v${OLLAMA_VERSION}/ollama-linux-arm64.tar.zst" \
 && echo "${OLLAMA_SHA256}  /tmp/ollama.tar.zst" | sha256sum -c - \
 && tar --zstd -xf /tmp/ollama.tar.zst -C /usr --exclude='lib/ollama/cuda*' --exclude='lib/ollama/rocm*' \
      --exclude='lib/ollama/*vulkan*' \
 && rm /tmp/ollama.tar.zst

# OLLAMA_HOST is NOT set here. For the Ollama server it is a bind address without a scheme
# (127.0.0.1:11434, set in start.sh); the agent (01-agent registry.py) and main.py read the same name as a
# URL. One image-wide value broke /ready: main.py requested "127.0.0.1:11434/api/ps" and never got 200.
# Both defaults (bind 127.0.0.1:11434, URL http://127.0.0.1:11434) already agree; main.py has OLLAMA_URL.
# https://docs.ollama.com/faq ("How can I expose Ollama on my network?")
ENV OLLAMA_MODELS=/opt/ollama/models OLLAMA_KEEP_ALIVE=-1 \
    OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_HOME=/tmp/ollama-home
# The model is pulled at build time, so a MicroVM never downloads it. The identity key this throwaway
# server makes is deleted; the server started by CMD makes another one, removed again by the /run hook.
RUN mkdir -p /opt/ollama/models \
 && { HOME=/tmp/pull ollama serve >/tmp/pull.log 2>&1 & PID=$!; } \
 && for i in $(seq 1 60); do ollama list >/dev/null 2>&1 && break; sleep 1; done \
 && ollama pull "${MODEL}" \
 && kill "$PID" && sleep 2 && rm -rf /tmp/pull /tmp/pull.log \
 && chown -R 10001:10001 /opt/ollama

# The agent: dependencies from uv.lock, no dev tools, the package installed into the venv.
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY model_swap ./model_swap
RUN python3.13 -m venv /opt/uv && /opt/uv/bin/pip install --no-cache-dir uv==0.8.14 \
 && UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy \
    /opt/uv/bin/uv sync --frozen --no-dev --no-editable --extra server --python /usr/bin/python3.13 \
 && rm -rf /opt/uv /root/.cache /app/model_swap
COPY pack /app/pack
COPY server/app.py /app/server/app.py
COPY microvm/main.py microvm/start.sh microvm/mcp.json /app/microvm/
RUN chmod 0755 /app/microvm/start.sh && mkdir -p /data/agent && chown -R 10001:10001 /data

# Conversations and long-term memory on this MicroVM's disk (SESSION_STORE / MEMORY_STORE, 01-agent state.py).
# They survive a suspend and are lost when the MicroVM terminates (maximumDurationInSeconds, at most 8 h).
ENV PATH=/app/.venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/home/agent \
    AGENT_PACK_DIR=/app/pack AGENT_OWNER="" SESSION_STORE=file MEMORY_STORE=file AGENT_STATE_DIR=/data/agent \
    OLLAMA_NUM_CTX=16384 PRELOAD_MODEL=qwen3:4b BEDROCK_ENABLED=true

USER 10001
EXPOSE 8080 9000
CMD ["/app/microvm/start.sh"]
