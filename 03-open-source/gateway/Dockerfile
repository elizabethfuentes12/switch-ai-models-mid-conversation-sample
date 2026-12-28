# The tools image: agentgateway in front of the pack's @tool functions (pack_server.py) and its remote MCP
# servers. It is a plain container: run it on any platform and point the agent's MCP_GATEWAY_URL at port
# 3000. This repository runs it as one shared AWS Lambda MicroVM (opentofu/tools.tf); Lambda builds this file
# from the zip that scripts/package.sh makes. Zip layout: this Dockerfile, pyproject.toml and uv.lock (from
# 01-agent), gateway/ (config.yaml, pack_server.py, hooks.py, start.sh), pack/tools/.
FROM public.ecr.aws/lambda/microvms:al2023-minimal

ARG AGW_VERSION=v1.8.1
ARG AGW_SHA256=c80655859647440468679f93644503860ac232016ebda57364db57cfc22c4a5e

RUN dnf install -y python3.13 shadow-utils && dnf clean all && rm -rf /var/cache/dnf \
 && useradd --system --uid 10001 --create-home --home-dir /home/tools --shell /sbin/nologin tools

# agentgateway: the official release binary, checked against the sha256 the release publishes.
RUN curl -fsSL -o /usr/local/bin/agentgateway \
      "https://github.com/agentgateway/agentgateway/releases/download/${AGW_VERSION}/agentgateway-linux-arm64" \
 && echo "${AGW_SHA256}  /usr/local/bin/agentgateway" | sha256sum -c - && chmod 0755 /usr/local/bin/agentgateway

# Python for pack_server.py: the agent's pinned dependencies (strands, mcp), no project, no dev tools.
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN python3.13 -m venv /opt/uv && /opt/uv/bin/pip install --no-cache-dir uv==0.8.14 \
 && UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy \
    /opt/uv/bin/uv sync --frozen --no-dev --no-install-project --python /usr/bin/python3.13 \
 && rm -rf /opt/uv /root/.cache
COPY pack/tools /app/pack/tools
COPY gateway /app/gateway
# The one change from the laptop config: listen on the MicroVM's interface, where the MicroVM endpoint
# delivers authenticated traffic (the token is scoped to port 3000). The config file stays loopback-only.
RUN sed -i 's/bindAddress: 127.0.0.1/bindAddress: 0.0.0.0/' /app/gateway/config.yaml \
 && grep -q 'bindAddress: 0.0.0.0' /app/gateway/config.yaml && chmod 0755 /app/gateway/start.sh

ENV PATH=/app/.venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/home/tools \
    PACK_TOOLS_DIR=/app/pack/tools
USER 10001
EXPOSE 3000 9000
CMD ["/app/gateway/start.sh"]
