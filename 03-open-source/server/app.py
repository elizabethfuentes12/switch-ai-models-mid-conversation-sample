"""FastAPI adapter for the open-source track: the contract of docs/API.md over SSE.

The deploy shape the Strands guides use (``POST /invocations``, ``GET /ping``;
https://strandsagents.com/docs/user-guide/sdk/deploy/) with FastAPI's own SSE response
(https://fastapi.tiangolo.com/tutorial/server-sent-events/). It parses the body and serializes
the events of ``model_swap.api.handle``; nothing else lives here. The AWS track does not use it.

    uvicorn --app-dir 03-open-source/server app:app --host 127.0.0.1 --port 8080

``WEB_DIR`` (default ``02-web`` next to this folder's parent) is served at ``/`` when it exists.
Authentication is the deployment's job and sits in front of this process (03-open-source/README.md).
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterable
from pathlib import Path
from typing import Annotated, Any

from fastapi import Body, FastAPI
from fastapi.sse import EventSourceResponse
from fastapi.staticfiles import StaticFiles
from model_swap import api
from model_swap.secrets import install_log_redaction, load_env
from model_swap.telemetry import setup_tracing

load_env()
install_log_redaction()
setup_tracing()

# max_body_size: a turn body is a prompt (4000 characters by default) plus four short fields; larger
# bodies get 413 before they are read. Invalid JSON gets FastAPI's 422. No public schema browser.
app = FastAPI(max_body_size=16_384, docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/ping")
def ping() -> dict[str, str]:
    return {"status": "healthy"}


@app.post("/invocations", response_class=EventSourceResponse)
async def invocations(body: Annotated[Any, Body()]) -> AsyncIterable[dict[str, Any]]:
    async for event in api.handle(body):
        yield event


_web = Path(os.environ.get("WEB_DIR", Path(__file__).resolve().parents[2] / "02-web"))
if _web.is_dir():
    app.mount("/", StaticFiles(directory=_web, html=True), name="web")
