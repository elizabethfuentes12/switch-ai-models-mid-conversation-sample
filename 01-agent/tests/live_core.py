"""Live checks of the core against real providers. Opt-in, costs cents, not collected by pytest.

    python 01-agent/tests/live_core.py memory    # per-user memory and sessions on MEMORY_STORE=file
    python 01-agent/tests/live_core.py ollama    # Ollama down / up / failing, with its own server on a spare port

Needs the keys of the repo ``.env``, ``AWS_PROFILE`` with Bedrock access and, for ``ollama``, the ``ollama``
binary with ``qwen3:4b`` pulled. State goes under ``.scratch/core/`` (gitignored); the ``ollama`` check starts
its own server on 127.0.0.1:11435 and stops it, so the Ollama you run on 11434 is never touched.
Exit code 1 when a check fails.
"""

from __future__ import annotations

import asyncio
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRATCH = ROOT / ".scratch" / "core"
OPENAI, ANTHROPIC = "openai/gpt-6-luna", "anthropic/claude-haiku-5-5"
BEDROCK, OLLAMA = "bedrock/us.amazon.nova-2-lite-v1:0", "ollama/qwen3:4b"
FAILS: list[str] = []


def check(ok: bool, claim: str, detail: str = "") -> None:
    print(f"  [{'PASS' if ok else 'FAIL'}] {claim}" + (f"  ({detail})" if detail else ""))
    if not ok:
        FAILS.append(claim)


async def turn(session: str, prompt: str, mode: str, spec: str, user: str = "local") -> list[dict]:
    from model_swap import runner

    return [e async for e in runner.run_turn(session, prompt, mode, spec, user)]


def text(events: list[dict]) -> str:
    return "".join(e["text"] for e in events if e["type"] == "text")


def kinds(events: list[dict]) -> list[str]:
    return [e["type"] for e in events]


def errors(events: list[dict]) -> list[str]:
    return [e["message"] for e in events if e["type"] == "error"]


def show(label: str, events: list[dict]) -> None:
    """Print the events the way a client sees them (text joined, long values cut)."""
    slim = [e for e in events if e["type"] != "text"]
    if text(events):
        slim.insert(0, {"type": "text", "text": text(events)[:160]})
    for e in slim:
        if e["type"] == "metrics":
            e = {k: e[k] for k in ("type", "model", "messages", "latency_ms")}
        print(f"    {label}: {json.dumps(e)[:400]}")


def setup(**env: str) -> None:
    from dotenv import load_dotenv
    from model_swap import registry, runner, state

    os.chdir(ROOT)
    load_dotenv()
    os.environ.setdefault("BEDROCK_ENABLED", "true")
    os.environ.setdefault("AGENT_PACK", "coding")
    os.environ["AGENT_MCP"] = "off"  # these checks are about state and routing, not MCP servers
    os.environ.update(env)
    registry.clear_cache()
    runner.reset_cache()
    state._storage.cache_clear()


def flush() -> None:
    """Shut every cached agent down (writes pending memory extraction) and forget it, like an eviction."""
    from model_swap import runner

    for entry in list(runner._CACHE.values()):
        entry.agent.shutdown()
    runner.reset_cache()


# ----------------------------------------------------------------------------------------------- memory
async def memory() -> None:
    state_dir = SCRATCH / f"state-{uuid.uuid4().hex[:6]}"
    shutil.rmtree(state_dir, ignore_errors=True)
    setup(MEMORY_STORE="file", SESSION_STORE="file", AGENT_STATE_DIR=str(state_dir))
    for mode in ("toolbox", "sdk"):
        print(f"\n== memory, mode {mode}")
        tag = uuid.uuid4().hex[:4]
        fact = f"my pet axolotl is called Quillon{tag}"  # a made-up fact only this run can know
        a, b = f"user-a-{tag}", f"user-b-{tag}"
        s1, s2, s3 = (f"{mode}-{n}-{tag}" for n in ("s1", "s2", "s3"))

        ev = await turn(s1, f"Please remember this about me: {fact}. Just confirm.", mode, OPENAI, a)
        show("A s1 openai", ev)
        check(not errors(ev), "user A stores a fact on openai", str(errors(ev)))
        flush()  # eviction writes the extraction; a new session below is a different agent

        ev = await turn(s2, "What is my pet's name? Answer with the name only.", mode, ANTHROPIC, a)
        show("A s2 anthropic", ev)
        check(f"Quillon{tag}".lower() in text(ev).lower(), "user A, new session, other model: fact recalled")
        flush()

        ev = await turn(
            s3, "What is my pet's name? Answer with the name only, or say you do not know.", mode, BEDROCK, b
        )
        show("B s3 bedrock", ev)
        check(f"Quillon{tag}".lower() not in text(ev).lower(), "user B does not get A's fact")

        # Same session id, other user: no history. A's s1 holds the fact turn; B must start from zero.
        from model_swap import runner

        before = len(
            (await runner.get_agent(s1, mode, b)).agent.messages
        )  # loaded from B's own folder, before the turn
        ev = await turn(
            s1,
            "What did I ask you to remember? Say 'nothing' if there is no earlier message.",
            mode,
            BEDROCK,
            b,
        )
        show("B s1 bedrock", ev)
        check(
            f"Quillon{tag}".lower() not in text(ev).lower() and before == 0,
            "user B with A's session id starts empty",
            f"messages before the turn={before}",
        )
        flush()
        agent_a = (await runner.get_agent(s1, mode, a)).agent  # fresh process state: loaded from disk
        check(
            len(agent_a.messages) >= 2 and "Quillon" in json.dumps(agent_a.messages),
            "user A reloads own session s1",
            f"messages={len(agent_a.messages)}",
        )
        flush()

        mine = sorted(str(p.relative_to(state_dir)) for p in state_dir.rglob("*") if p.is_file())
        leak = [p for p in mine if f"sessions/{b}/{s1}" in p and f"sessions/{a}/" in p]
        print(
            "    files:",
            "; ".join(p for p in mine if tag in p or "user-" in p)[:600].replace(a, "<A>").replace(b, "<B>"),
        )
        check(not leak, "files of A and B are in separate folders")
    shutil.rmtree(state_dir, ignore_errors=True)


# ----------------------------------------------------------------------------------------------- ollama
class _Ollama:
    """The server this check starts and stops: ``ollama serve`` on a spare port."""

    port = 11435

    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None

    def start(self) -> None:
        env = {**os.environ, "OLLAMA_HOST": f"127.0.0.1:{self.port}"}
        self.proc = subprocess.Popen(
            ["ollama", "serve"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        import urllib.request

        for _ in range(60):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/tags", timeout=1).read()
                return
            except Exception:  # noqa: BLE001
                time.sleep(0.5)
        raise RuntimeError("ollama did not start")

    def stop(self) -> None:
        if self.proc:
            self.proc.terminate()
            self.proc.wait(timeout=20)
            self.proc = None


class _BrokenOllama(http.server.BaseHTTPRequestHandler):
    """Lists qwen3:4b (so the model looks available) but fails every chat request with a 500."""

    def log_message(self, *args) -> None:
        pass

    def do_GET(self) -> None:
        body = json.dumps({"models": [{"name": "qwen3:4b"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        body = b'{"error":"model runner has unexpectedly stopped"}'
        self.send_response(500)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _remember(events: list[dict], codeword: str) -> bool:
    return re.search(codeword, text(events), re.IGNORECASE) is not None


async def ollama() -> None:
    server = _Ollama()
    setup(OLLAMA_HOST=f"http://127.0.0.1:{server.port}", MEMORY_STORE="none", SESSION_STORE="memory")
    from model_swap import registry, runner

    def offered() -> bool:
        return next(m for m in registry.public_listing() if m["spec"] == OLLAMA)["available"]

    mode = "toolbox"
    word = "TIDEPOOL-" + uuid.uuid4().hex[:3].upper()
    tell = f"My codeword is {word}. Just say OK."
    ask = "What is my codeword? Reply with the codeword only."
    try:
        print("\n== (a) Ollama down when the session is created")
        check(not offered(), "listing marks ollama unavailable")
        s = "ol-a-" + uuid.uuid4().hex[:6]
        ev = await turn(s, tell, mode, OPENAI)
        check(not errors(ev), "session created on openai while ollama is down")
        ev = await turn(s, ask, mode, OLLAMA)
        show("choose ollama", ev)
        check(kinds(ev) == ["error"], "choosing ollama gives one clean error event", str(kinds(ev)))
        ev = await turn(s, ask, mode, ANTHROPIC)
        show("then anthropic", ev)
        check(
            _remember(ev, word) and "model_switched" in kinds(ev),
            "conversation continues on anthropic with the context",
        )

        print("\n== (c) Ollama starts after the session was created")
        server.start()
        check(offered(), "listing now shows ollama available")
        ev = await turn(s, ask, mode, OLLAMA)
        show("old session, choose ollama", ev)
        print("    kinds:", kinds(ev))
        agent = (await runner.get_agent(s, mode)).agent
        print(
            "    messages after the failed turn:",
            len(agent.messages),
            "last_model_spec:",
            agent.state.get("last_model_spec"),
        )
        check(bool(errors(ev)), "an error event reaches the caller")
        ev = await turn(s, ask, mode, OPENAI)
        show("then openai", ev)
        sw = [e for e in ev if e["type"] == "model_switched"]
        check(
            _remember(ev, word) and (not sw or sw[0]["from"] != OLLAMA),
            "next turn keeps context and does not claim ollama answered",
            f"model_switched={sw}",
        )
        s2 = "ol-c-" + uuid.uuid4().hex[:6]
        ev = await turn(s2, "Say OK.", mode, OLLAMA)
        show("new session ollama", ev)
        check(not errors(ev) and "result" in kinds(ev), "a new session can use ollama")

        print("\n== (b) Ollama goes down mid-session, after it answered")
        s3 = "ol-b-" + uuid.uuid4().hex[:6]
        ev = await turn(s3, tell, mode, OLLAMA)
        show("ollama turn 1", ev)
        check(not errors(ev), "ollama answers turn 1")
        ev = await turn(s3, ask, mode, OPENAI)
        show("openai turn 2", ev)
        check(_remember(ev, word), "openai turn 2 recalls what ollama was told")
        server.stop()
        ev = await turn(s3, ask, mode, OLLAMA)
        show("ollama stopped, choose ollama", ev)
        check(kinds(ev) == ["error"], "chosen while down: one clean error (validation)", str(kinds(ev)))
        ev = await turn(s3, ask, mode, BEDROCK)
        show("then bedrock", ev)
        check(_remember(ev, word), "next turn on bedrock keeps context", f"kinds={kinds(ev)}")

        print("\n== (b2) Ollama listed but chat fails (server answers 500)")
        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _BrokenOllama)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        os.environ["OLLAMA_HOST"] = f"http://127.0.0.1:{httpd.server_address[1]}"
        registry.clear_cache()
        runner.reset_cache()
        s4 = "ol-b2-" + uuid.uuid4().hex[:6]
        ev = await turn(s4, tell, mode, OPENAI)
        ev = await turn(s4, ask, mode, OLLAMA)
        show("choose ollama (500)", ev)
        check(
            errors(ev) != [] and "result" not in kinds(ev), "the failure reaches the caller as an error event"
        )
        agent = (await runner.get_agent(s4, mode)).agent
        print(
            "    messages after the failed turn:",
            len(agent.messages),
            "last_model_spec:",
            agent.state.get("last_model_spec"),
        )
        ev = await turn(s4, ask, mode, ANTHROPIC)
        show("then anthropic", ev)
        sw = [e for e in ev if e["type"] == "model_switched"]
        check(_remember(ev, word), "next turn on anthropic keeps context", f"model_switched={sw}")
        httpd.shutdown()
    finally:
        server.stop()


def main() -> int:
    which = sys.argv[1] if len(sys.argv) > 1 else ""
    run = {"memory": memory, "ollama": ollama}.get(which)
    if not run:
        print(__doc__)
        return 2
    SCRATCH.mkdir(parents=True, exist_ok=True)
    asyncio.run(run())
    print("\nFAIL:\n  " + "\n  ".join(FAILS) if FAILS else "\nOK")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
