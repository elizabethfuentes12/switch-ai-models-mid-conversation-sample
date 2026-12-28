"""Run one request of the agent inside Strands Box (the trusted side, outside the box).

Follows the official sample (https://github.com/strands-agents/box/tree/main/examples/cloud-deployments/agentcore-runtime
and https://strandsagents.com/docs/user-guide/box/guides/deploy-to-agentcore-runtime/index.md):
the runtime process stays outside, and each request starts ``box run`` with ``box_agent.py`` as the
workload. Here the runtime process holds every credential and Box holds none of them in the workload:

* AWS calls (Bedrock, DynamoDB): an ``aws://`` egress route signs them with the runtime role.
* OpenAI and Anthropic: ``env://`` routes. The workload sees placeholders, the gateway swaps in the key.
* The AgentCore Gateway of 04-aws/04-gateway, the agent's only source of tools: the same kind of route carries a
  Cognito client-credentials token fetched here, so the client secret never enters the box.
* Everything the workload may reach is named in ``policy.dw`` (generated here): the hosts, the commands
  of the Shell, and the workspace folder.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import sys
import sysconfig
import tempfile
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from model_swap.agent import pack_dir

logger = logging.getLogger(__name__)

APP = Path(__file__).resolve().parent
BOX = APP / "box-core" / "box"
WORK_ROOT = Path("/var/tmp/box-work")
OPERATOR = 991  # AgentCore Runtime already runs the code as this non-root user (Box refuses root)
SESSION_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
# The agent inside Box cancels its own turn at TURN_DEADLINE_SECONDS (a clean `cancelled` result); the process is
# killed only if it is still running 10 s later.
TIMEOUT_SECONDS = int(os.environ.get("TURN_DEADLINE_SECONDS", "270")) + 10

REGION = os.environ.get("AWS_REGION", "us-east-1")
AWS_HOSTS = [f"bedrock-runtime.{REGION}.amazonaws.com", f"dynamodb.{REGION}.amazonaws.com"]


# The MCP servers file the workload reads (build-lambda-zip.sh copies it): only the gateway. Without it (a
# runtime deployed without the gateway) the box reads the pack's mcp.json, as before.
GATEWAY_CONFIG = APP / "mcp.gateway.json"
GATEWAY_URL = os.environ.get("MCP_GATEWAY_URL", "")
GATEWAY_ENV = "GATEWAY_TOKEN"  # the variable the file's Authorization header and the egress route name


def mcp_hosts() -> list[str]:
    """Hosts of the remote MCP servers the workload reads, from its servers file: a server added there is
    reachable from the box with no code change here. ``${VAR}`` is expanded first, and an unset one raises:
    an unexpanded url has no host, and a policy that permits nothing looks like a network failure."""
    from model_swap.agent import _mcp_config

    config = GATEWAY_CONFIG if GATEWAY_CONFIG.is_file() else _mcp_config(pack_dir())
    servers = json.loads(Path(config).read_text()).get("mcpServers", {}) if config else {}
    hosts = set()
    for server in servers.values():
        if not server.get("url"):
            continue
        url = os.path.expandvars(server["url"])
        if "$" in url or not urlparse(url).hostname:
            raise ValueError(
                f"MCP server url {server['url']!r} does not expand to a host (is the variable set?)"
            )
        hosts.add(urlparse(url).hostname)
    return sorted(hosts)


_TOKEN = {"value": "", "expires": 0.0}


def gateway_token() -> str:
    """A Cognito access token for the gateway, cached until 60 s before it expires.

    The OAuth client-credentials grant of the pool's token endpoint, with the client id and secret as HTTP basic
    auth (https://docs.aws.amazon.com/cognito/latest/developerguide/token-endpoint.html). The secret is read from
    Secrets Manager here, outside the box. Failures raise without the response body.
    """
    if time.time() < _TOKEN["expires"] - 60:
        return _TOKEN["value"]
    import boto3
    import httpx

    blob = json.loads(
        boto3.client("secretsmanager").get_secret_value(SecretId=os.environ["GATEWAY_SECRET"])["SecretString"]
    )
    response = httpx.post(
        os.environ["GATEWAY_TOKEN_ENDPOINT"],
        auth=(blob["client_id"], blob["client_secret"]),
        data={"grant_type": "client_credentials", "scope": os.environ["GATEWAY_SCOPE"]},
        timeout=10,
    )
    response.raise_for_status()
    payload = response.json()
    _TOKEN.update(value=payload["access_token"], expires=time.time() + float(payload["expires_in"]))
    return _TOKEN["value"]


# Commands the model's `shell` tool may run: files and text inside the workspace, and python3. No curl, no
# other host program. `python3` has direct read-write access to the workspace (Box makes no per-file
# decision for a tool's own grants), so the Shell gets the same reach there, delete and move included.
PYTHON = str(Path(sys.executable).resolve())
SHELL_COMMANDS = [
    "cd",
    "pwd",
    "ls",
    "cat",
    "echo",
    "printf",
    "head",
    "tail",
    "wc",
    "grep",
    "sed",
    "sort",
    "uniq",
    "cut",
    "tr",
    "find",
    "mkdir",
    "touch",
    "cp",
    "mv",
    "rm",
    "tee",
    "diff",
    "test",
    "true",
    "false",
    "sh",
    "python3",
    "python",
]


def _toml(value: Any) -> str:
    return json.dumps(value)  # JSON strings and arrays are valid TOML


def library_dirs() -> list[str]:
    """Folders the interpreter itself needs: its standard library and the libraries it links."""
    names = [
        sysconfig.get_path("stdlib"),
        sysconfig.get_path("platstdlib"),
        sysconfig.get_config_var("LIBDIR"),
        sysconfig.get_config_var("DESTSHARED"),
        "/usr/lib",
        "/usr/lib64",
    ]
    paths = {str(Path(p).resolve()) for p in names if p and Path(p).is_dir()}
    return sorted(p for p in paths if not any(p != q and Path(q) in Path(p).parents for q in paths))


def shared_objects() -> list[str]:
    """Every native extension of the package folder, and the Monty worker binary: Box wants an explicit ``exec``
    grant for each."""
    monty = APP / "bin" / "monty"
    found = {str(p) for p in APP.rglob("*") if p.is_file() and ".so" in p.name and not p.is_symlink()}
    return sorted(found | ({str(monty)} if monty.is_file() else set()))


def policy_text(workspace: Path, hosts: list[str]) -> str:
    """The whole policy of the box. Anything not permitted here is refused."""
    under = f"context.input.path == {_toml(str(workspace))} || context.input.path like {_toml(str(workspace) + '/*')}"
    host_list = _toml(hosts)
    return f"""// Generated by box_runner.py. Default deny: only the rules below are permitted.

@id("hosts_connect")
@description("Only the model providers, DynamoDB and the tool gateway are reachable.")
permit (principal, action == Box::Action::"net:connect", resource)
when {{ {host_list}.contains(context.input.host) && context.input.port == 443 }};

@id("hosts_request")
permit (principal, action == Box::Action::"http:request", resource)
when {{ {host_list}.contains(context.input.host) }};

@id("shell_commands")
@description("This command is not on the list the coding agent may run.")
permit (principal, action == Box::Action::"shell:exec", resource)
when {{ {_toml(SHELL_COMMANDS)}.contains(context.input.program) }};

@id("python_spawn")
@description("Only the runtime's Python may start as a program of the host.")
permit (principal, action == Box::Action::"shell:spawn", resource)
when {{ context.input.program_path == {_toml(PYTHON)} && ["python3", "python"].contains(context.input.program) }};

@id("workspace_files")
@description("The agent reads and writes only its workspace folder.")
permit (principal, action in [Box::Action::"fs:read", Box::Action::"fs:write", Box::Action::"fs:delete", Box::Action::"fs:move"], resource)
when {{ {under} }};

@id("dev_null")
permit (principal, action in [Box::Action::"fs:read", Box::Action::"fs:write"], resource)
when {{ context.input.path == "/dev/null" }};
"""


def box_config(root: Path, workspace: Path, scratch: list[Path], routes: list[str]) -> str:
    env = {
        "AWS_REGION": REGION,
        "AWS_DEFAULT_REGION": REGION,
        "AWS_EC2_METADATA_DISABLED": "true",
        "HOME": str(scratch[0]),
        "TMPDIR": str(scratch[1]),
        "PATH": "/usr/bin:/bin",
        # Box points OTEL_EXPORTER_OTLP_ENDPOINT at its own receiver and relays to [telemetry.traces].
        "OTEL_TRACES_EXPORTER": "otlp",
        "OTEL_LOGS_EXPORTER": "none",
        "OTEL_METRICS_EXPORTER": "none",
        "OTEL_SERVICE_NAME": "model-swap-agentcore-box",
        "PYTHONDONTWRITEBYTECODE": "1",
        "AGENT_SANDBOX": "box",
        "AGENT_PACK_DIR": str(APP / "pack"),
        # programmatic_tool_caller spawns Monty workers from this binary. pydantic_monty's own lookup ends in
        # Path(__file__).parents[4], which raises IndexError under /var/task; MONTY_BIN is its override.
        "MONTY_BIN": str(APP / "bin" / "monty"),
        # Tools and MCP servers come from the gateway only; the token is a placeholder Box swaps at egress.
        **(
            {
                "AGENT_PACK_TOOLS": "off",
                "AGENT_MCP_CONFIG": str(GATEWAY_CONFIG),
                "MCP_GATEWAY_URL": GATEWAY_URL,
            }
            if GATEWAY_CONFIG.is_file()
            else {}
        ),
        "AGENT_STATE_DIR": str(scratch[1]),
        "SESSION_STORE": "dynamodb",
        # Long-term memory follows the runtime's setting; the extractor model is a chat model the routes reach.
        "MEMORY_STORE": os.environ.get("MEMORY_STORE", "none"),
        **(
            {"MEMORY_EXTRACTOR_MODEL": os.environ["MEMORY_EXTRACTOR_MODEL"]}
            if "MEMORY_EXTRACTOR_MODEL" in os.environ
            else {}
        ),
        "BEDROCK_ENABLED": "true",
        "STATE_DYNAMODB_TABLE": os.environ["STATE_DYNAMODB_TABLE"],
        # The request is a file, not an argument: argv is readable by any process of the microVM.
        "REQUEST_FILE": str(scratch[1] / "request.json"),
        **{
            name: os.environ[name]
            for name in ("TURN_DEADLINE_SECONDS", "AGENT_MAX_TURNS", "STATE_TTL_DAYS")
            if name in os.environ
        },
    }
    reads = sorted(
        {str(APP), str(scratch[1]), *library_dirs()}
    )  # TMPDIR is read-write: Linux wants both grants
    lines = [
        'name = "model-swap"',
        f"box_dir = {_toml(str(root / 'state'))}",
        'policy = "policy.dw"',
        "monty = false",  # see [tool.python3] below
        "[agent]",
        f"command = {_toml([str(Path(sys.executable).resolve()), '-I', '-B', str(APP / 'box_agent.py')])}",
        f"workspace = {_toml(str(workspace))}",
        "env = { " + ", ".join(f"{k} = {_toml(v)}" for k, v in env.items()) + " }",
        "[agent.filesystem]",
        f"read = {_toml(reads)}",
        f"write = {_toml([str(scratch[1])])}",  # TMPDIR only: HOME is named but not granted
        f"exec = {_toml(shared_objects())}",
        # Monty (Box's Python subset) cannot import a file the model just wrote, so `python3` is the
        # runtime's real interpreter, in its own sandbox that can read the standard library and use the
        # workspace, and nothing else: no package folder, no state, no credentials.
        "[tool.python3]",
        f"command = {_toml([PYTHON])}",
        "[tool.python3.filesystem]",
        f"read = {_toml(sorted({str(workspace), *library_dirs()}))}",
        f"write = {_toml([str(workspace)])}",
        *routes,
        # The agent's spans and every Box decision go to CloudWatch (Transaction Search, aws/spans).
        "[telemetry.traces]",
        'kind = "cloudwatch_traces"',
        f"region = {_toml(REGION)}",
        'secret.ref = "aws://"',
        'include = ["deny", "permit", "trace"]',
    ]
    return "\n".join(lines) + "\n"


def egress_routes(keys: dict[str, str]) -> tuple[list[str], list[str]]:
    """The ``[egress.*]`` tables and the hosts they open, for the keys that exist."""
    gateway = []
    if GATEWAY_ENV in keys:  # the default placement is `Authorization: Bearer`, which the gateway expects
        host = urlparse(GATEWAY_URL).hostname
        gateway = [
            "[egress.gateway]",
            f"destinations = {_toml([host])}",
            f'secret.ref = "env://{GATEWAY_ENV}"',
        ]
    routes = ["[egress.aws]", f"destinations = {_toml(AWS_HOSTS)}", 'secret.ref = "aws://"', *gateway]
    hosts = [*AWS_HOSTS, *mcp_hosts()]
    if "OPENAI_API_KEY" in keys:
        routes += [
            "[egress.openai]",
            'destinations = ["api.openai.com"]',
            'secret.ref = "env://OPENAI_API_KEY"',
        ]
        hosts.append("api.openai.com")
    if "ANTHROPIC_API_KEY" in keys:
        routes += [
            "[egress.anthropic]",
            'destinations = ["api.anthropic.com"]',
            'secret.ref = "env://ANTHROPIC_API_KEY"',
            # The anthropic SDK of uv.lock sends the key as `Authorization: Bearer`, the route's default.
            'secret.phantom_prefix = "sk-ant-"',
        ]
        hosts.append("api.anthropic.com")
    return routes, hosts


def _provider_keys() -> dict[str, str]:
    from model_swap import secrets

    found = {}
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        value = secrets.get_secret(name)
        if value:
            found[name] = value
    return found


def _own(path: Path) -> None:
    if os.getuid() != OPERATOR:
        raise RuntimeError(f"expected the runtime to run as uid {OPERATOR}, found {os.getuid()}")


def _workspace(user_id: str, session_id: object) -> Path:
    """One folder per user and session: files the agent writes survive between turns while the microVM lives."""
    if not isinstance(session_id, str) or not SESSION_ID.fullmatch(session_id):
        raise ValueError("session_id must be 1-64 characters of letters, digits, '-' or '_'")
    WORK_ROOT.mkdir(mode=0o755, exist_ok=True)
    user_dir = WORK_ROOT / user_id
    user_dir.mkdir(mode=0o700, exist_ok=True)
    path = user_dir / session_id
    path.mkdir(mode=0o700, exist_ok=True)
    _own(user_dir)
    _own(path)
    return path


async def run(
    body: dict[str, Any], user_id: str, *, command: list[str] | None = None
) -> AsyncIterator[dict[str, Any]]:
    """Yield the wire events of one request, produced by the agent inside Box.

    ``user_id`` is the authenticated user (``entrypoint.py`` reads it from the validated JWT). It travels as
    its own argument, never inside ``body``, so the request cannot choose it.
    """
    from model_swap.secrets import redact
    from model_swap.state import check_user

    try:
        check_user(user_id)  # the id becomes a folder name
        # `agent` only lists tools and has no session: it gets a folder of its own, never another session's.
        workspace = _workspace(
            user_id, body.get("session_id") if body.get("action", "turn") == "turn" else "agent"
        )
    except ValueError as error:
        yield {"type": "error", "message": redact(str(error))}
        return
    keys = _provider_keys()
    if GATEWAY_CONFIG.is_file():
        try:
            keys[GATEWAY_ENV] = await asyncio.to_thread(gateway_token)
        except Exception as error:  # noqa: BLE001 - the log gets the type only: the error may hold the secret
            logger.warning("gateway token unavailable (%s)", type(error).__name__)
            yield {"type": "error", "message": "the tool gateway is unavailable"}
            return
    root = Path(tempfile.mkdtemp(prefix="box-run-", dir="/var/tmp"))
    os.chmod(root, 0o755)
    try:
        scratch = [root / "home", root / "tmp"]
        for p in scratch:
            p.mkdir(mode=0o700)
            _own(p)
        cfg = root / "cfg"
        cfg.mkdir(mode=0o755)  # owned by root: the workload cannot change its own box.toml or policy
        request = scratch[1] / "request.json"
        request.write_text(json.dumps({"body": body, "user_id": user_id}))
        request.chmod(0o600)
        routes, hosts = egress_routes(keys)
        (cfg / "box.toml").write_text(box_config(root, workspace, scratch, routes))
        (cfg / "policy.dw").write_text(policy_text(workspace, hosts))
        for f in cfg.iterdir():
            f.chmod(0o644)
        env = {
            "PATH": "/usr/bin:/bin",
            "HOME": str(scratch[0]),
            "AWS_REGION": REGION,
            "EXPERIMENTAL_LINUX_SUPPORT": "TRUE",
            **keys,
        }
        for name in os.environ:  # the runtime role's credentials reach `box run`, never the workload
            if name.startswith(("AWS_CONTAINER_", "AWS_ACCESS_KEY", "AWS_SECRET", "AWS_SESSION")):
                env[name] = os.environ[name]
        argv = command or [
            str(BOX),
            "run",
            "--config",
            str(cfg / "box.toml"),
        ]
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
            cwd=str(root),
            start_new_session=True,
        )
        stderr_tail: list[str] = []

        async def drain() -> None:
            assert proc.stderr
            async for line in proc.stderr:
                stderr_tail.append(line.decode(errors="replace"))
                del stderr_tail[:-40]

        drainer = asyncio.ensure_future(drain())
        got_event = False
        try:
            async with asyncio.timeout(TIMEOUT_SECONDS):
                assert proc.stdout
                async for raw in proc.stdout:
                    line = raw.decode(errors="replace").rstrip("\n")
                    if line.startswith("EVENT "):
                        got_event = True
                        yield json.loads(line[6:])
                await proc.wait()
        except TimeoutError:
            proc.kill()
            yield {"type": "error", "message": f"the turn exceeded {TIMEOUT_SECONDS} seconds"}
            return
        finally:
            await asyncio.gather(drainer, return_exceptions=True)
            if proc.returncode is None:
                proc.kill()
        if proc.returncode != 0 or not got_event:
            # Box's own output names paths and policy decisions: the log gets it, the browser does not.
            logger.warning(
                "box exited with status %s: %s", proc.returncode, redact("".join(stderr_tail))[-1500:]
            )
            yield {
                "type": "error",
                "message": f"the sandbox exited with status {proc.returncode}; see the runtime log",
            }
    finally:
        shutil.rmtree(root, ignore_errors=True)
