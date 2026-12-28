"""Process inside each Lambda MicroVM: the FastAPI app on port 8080 and the lifecycle hooks on port 9000.

One Python process, two uvicorn servers, so the hooks can see and change the app's state (its owner, its
cached agents). Hooks live on their own port because the endpoint routes by port, not by path; the broker's
tokens allow port 8080 only, so a user can never call a hook (Lambda MicroVMs best practices, "Running and
using MicroVMs" > "Lifecycle hooks"). Ollama runs next to it on 127.0.0.1:11434 (start.sh).

Hooks (paths fixed by the service: /aws/lambda-microvms/runtime/v1/<hook>):

- ready     build time: 503 until qwen3 is loaded in Ollama with keep_alive -1 and the agent window
            (num_ctx), then 200 and Lambda takes the snapshot with the model in memory.
- validate  build time, on a MicroVM started from the new snapshot: the model must still be loaded and
            answer one token. This also lets Lambda learn which snapshot pages a request touches.
- run       first start of a user's MicroVM: the payload names the user (set once, never changed),
            Python's random module is reseeded and Ollama's build-time identity key is removed, because
            every MicroVM of an image starts from the same snapshot ("Working with snapshots").
- resume    after a suspend: checks the model is still loaded, reloads it in the background if not.
- suspend,  flush: every cached agent is shut down (pending memory extraction written, MCP connections
  terminate closed). The next turn rebuilds the agent from SESSION_STORE=file on this disk.

Tools: the agent's only MCP server is the shared tools MicroVM (agentgateway, 03-open-source/gateway). The
broker keeps its id and endpoint in the users table under TOOLS_KEY. From the run hook on, a loop reads that
item and mints a MicroVM token for its port 3000 with this MicroVM's role (create-microvm-auth-token, at most
60 minutes), then sets MCP_GATEWAY_URL and MCP_GATEWAY_TOKEN, which microvm/mcp.json reads when an agent is
built. A new token or a new tools MicroVM shuts down the idle cached agents, so the next turn connects with it.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request, Response

sys.path.insert(0, "/app/server")
import app as web
from model_swap import runner, state

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("microvm")

# OLLAMA_URL is a URL. OLLAMA_HOST is the Ollama server's bind address (no scheme) and is not read here.
OLLAMA = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
MODEL = os.environ.get("PRELOAD_MODEL", "qwen3:4b")
NUM_CTX = int(os.environ.get("OLLAMA_NUM_CTX", "16384"))
HOOK = "/aws/lambda-microvms/runtime/v1"
TOOLS_TABLE = os.environ.get("TOOLS_TABLE")  # unset: no tools MicroVM (the pack's own tools and mcp.json)
TOOLS_KEY, TOOLS_PORT = os.environ.get("TOOLS_KEY", "#tools"), int(os.environ.get("TOOLS_PORT", "3000"))
TOKEN_MINUTES, RENEW_SECONDS, CHECK_SECONDS = 60, 45 * 60, 5 * 60

hooks = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
_loading: asyncio.Task | None = None
_validated = False
_tools: dict = {"id": None, "minted": 0.0, "task": None, "wake": None}


def _ollama(path: str, body: dict | None = None, timeout: float = 5) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(OLLAMA + path, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read() or b"{}")


def model_loaded() -> bool:
    # Only "Ollama is not accepting connections yet" means not loaded. Anything else (a bad URL, an HTTP
    # error, bad JSON) is a bug that must show in the log, not become a silent 503 until the ready timeout.
    try:
        return any(m.get("name") == MODEL for m in _ollama("/api/ps").get("models", []))
    except urllib.error.URLError as error:
        if isinstance(error.reason, (ConnectionRefusedError, TimeoutError)):
            return False
        log.error("ollama /api/ps failed: %r", error)
        raise
    except TimeoutError:
        return False


def _load() -> None:
    # An empty generate loads the model. Same num_ctx as the agent's requests, or Ollama reloads it at
    # the first turn; keep_alive -1 keeps it loaded (Ollama FAQ, "How do I keep a model loaded in memory").
    started = time.perf_counter()
    _ollama("/api/generate", {"model": MODEL, "keep_alive": -1, "options": {"num_ctx": NUM_CTX}}, timeout=600)
    log.info("ollama model %s loaded in %.1f s", MODEL, time.perf_counter() - started)


def _ensure_loading() -> None:
    global _loading
    if _loading is None or (_loading.done() and not model_loaded()):
        _loading = asyncio.get_running_loop().create_task(asyncio.to_thread(_load))
        _loading.add_done_callback(_log_load_result)


def _log_load_result(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.error("ollama model load failed: %r", task.exception())


def _flush(reason: str) -> int:
    # runner has no public "shut down every agent"; see the note in 03-open-source/AGENTS.md.
    agents = [entry.agent for entry in runner._CACHE.values()]
    runner.reset_cache()
    for agent in agents:
        try:
            agent.shutdown()
        except Exception as error:  # noqa: BLE001 - a failed flush must not block the hook
            log.warning("agent shutdown failed on %s: %s", reason, type(error).__name__)
    log.info("%s: %d agent(s) shut down", reason, len(agents))
    return len(agents)


def _flush_idle(reason: str) -> None:
    """Shut down the cached agents with no turn running; a busy one goes at the next check."""
    idle = [key for key, entry in runner._CACHE.items() if entry.busy == 0]
    for key in idle:
        try:
            runner._CACHE.pop(key).agent.shutdown()
        except Exception as error:  # noqa: BLE001 - one agent must not stop the others
            log.warning("agent shutdown failed on %s: %s", reason, type(error).__name__)
    runner.describe_agent.cache_clear()
    log.info("%s: %d idle agent(s) shut down", reason, len(idle))


def _tools_refresh() -> None:
    """Point MCP_GATEWAY_URL and MCP_GATEWAY_TOKEN at the current tools MicroVM, with a fresh token."""
    import boto3

    item = boto3.resource("dynamodb").Table(TOOLS_TABLE).get_item(Key={"sub": TOOLS_KEY}).get("Item")
    if not item:
        log.error("no tools MicroVM recorded yet; turns fail until the broker starts one")
        return
    changed = item["microvm_id"] != _tools["id"]
    if not changed and time.monotonic() - _tools["minted"] < RENEW_SECONDS:
        return
    token = boto3.client("lambda-microvms").create_microvm_auth_token(
        microvmIdentifier=item["microvm_id"],
        expirationInMinutes=TOKEN_MINUTES,
        allowedPorts=[{"port": TOOLS_PORT}],
    )["authToken"]["X-aws-proxy-auth"]
    first = _tools["id"] is None
    os.environ["MCP_GATEWAY_URL"] = f"https://{item['endpoint']}/mcp"
    os.environ["MCP_GATEWAY_TOKEN"] = token
    _tools.update(id=item["microvm_id"], minted=time.monotonic())
    if not first:
        _flush_idle("tools token renewed" if not changed else "new tools MicroVM")


async def _tools_loop() -> None:
    while True:
        try:
            await asyncio.to_thread(_tools_refresh)
        except Exception as error:  # noqa: BLE001 - logged; the next check tries again
            log.error("tools refresh failed: %s", type(error).__name__)
        try:
            await asyncio.wait_for(_tools["wake"].wait(), timeout=CHECK_SECONDS)
        except TimeoutError:
            pass
        _tools["wake"].clear()


@hooks.post(f"{HOOK}/ready")
async def ready() -> Response:
    if model_loaded():
        return Response(status_code=200)
    _ensure_loading()
    return Response(status_code=503)  # answered at once; Lambda retries until readyTimeoutInSeconds


@hooks.post(f"{HOOK}/validate")
async def validate() -> Response:
    global _validated
    if not model_loaded():
        _ensure_loading()
        return Response(status_code=503)
    if not _validated:
        body = {
            "model": MODEL,
            "prompt": "ok",
            "stream": False,
            "keep_alive": -1,
            "options": {"num_ctx": NUM_CTX, "num_predict": 1},
        }
        await asyncio.to_thread(_ollama, "/api/generate", body, 120)
        _validated = True
    return Response(status_code=200)


@hooks.post(f"{HOOK}/run")
async def run(request: Request) -> Response:
    body = await request.json()
    try:
        user = state.check_user(json.loads(body.get("runHookPayload") or "{}").get("user_id", ""))
    except (ValueError, AttributeError, TypeError):
        log.error("run hook payload has no valid user id; this MicroVM stays unassigned")
        return Response(status_code=400)
    if web.owner not in (None, user):
        return Response(status_code=409)
    web.owner = user
    if TOOLS_TABLE and _tools["task"] is None:
        try:
            await asyncio.to_thread(_tools_refresh)  # before the first turn, which builds the agent
        except Exception as error:  # noqa: BLE001 - the loop retries; turns fail until then
            log.error("tools refresh failed in run: %s", type(error).__name__)
        _tools["wake"] = asyncio.Event()
        _tools["task"] = asyncio.create_task(_tools_loop())
    random.seed()  # the snapshot holds one random state for every MicroVM of the image
    shutil.rmtree(Path(os.environ.get("OLLAMA_HOME", "/tmp/ollama-home")) / ".ollama", ignore_errors=True)
    log.info("run: assigned to its user; model loaded: %s", model_loaded())
    return Response(status_code=200)


@hooks.post(f"{HOOK}/resume")
async def resume() -> Response:
    loaded = model_loaded()
    log.info("resume: model loaded: %s", loaded)
    if _tools["wake"]:
        _tools["wake"].set()  # the token may have expired while suspended
    if not loaded:
        _ensure_loading()
    return Response(status_code=200)


@hooks.post(f"{HOOK}/suspend")
async def suspend() -> Response:
    await asyncio.wait_for(asyncio.to_thread(_flush, "suspend"), timeout=25)
    return Response(status_code=200)


@hooks.post(f"{HOOK}/terminate")
async def terminate() -> Response:
    await asyncio.wait_for(asyncio.to_thread(_flush, "terminate"), timeout=25)
    return Response(status_code=200)


async def main() -> None:
    # 0.0.0.0: the MicroVM endpoint delivers authenticated traffic on these ports; nothing else reaches
    # the VM. Ollama stays on loopback.
    servers = [
        uvicorn.Server(
            uvicorn.Config(web.app, host="0.0.0.0", port=8080, timeout_keep_alive=75, log_level="warning")
        ),
        uvicorn.Server(uvicorn.Config(hooks, host="0.0.0.0", port=9000, log_level="warning")),
    ]
    await asyncio.gather(*(s.serve() for s in servers))


if __name__ == "__main__":
    asyncio.run(main())
