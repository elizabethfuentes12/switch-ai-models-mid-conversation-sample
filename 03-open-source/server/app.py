"""FastAPI adapter for the open-source track: the contract of docs/API.md over SSE.

The ``POST /invocations`` + ``GET /ping`` contract of the Strands Kubernetes guide
(https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_kubernetes/) and of AgentCore Runtime,
with FastAPI's own SSE response (https://fastapi.tiangolo.com/tutorial/server-sent-events/). It parses
the body and serializes the events of ``model_swap.api.handle``; nothing else lives here. The AWS track
does not use it.

    uvicorn --env-file .env --app-dir 03-open-source/server app:app --host 127.0.0.1 --port 8080

``--env-file`` loads the local ``.env`` (https://www.uvicorn.org/settings/). One process only: sessions
are in memory, so never add ``--workers`` (https://fastapi.tiangolo.com/deployment/docker/ explains
one process per container).

``WEB_DIR`` (default ``02-web`` next to this folder's parent) is served at ``/`` when it exists, with
``app.frontend()`` (https://fastapi.tiangolo.com/tutorial/frontend/): path operations first, then files.
The images copy only ``index.html``, ``app.js``, ``style.css`` and ``config.json`` into it.
Authentication is the deployment's job and sits in front of this process (03-open-source/README.md).

Whose conversations these are (``owner``): on a laptop the single user ``local``. In a Lambda MicroVM the
image sets ``AGENT_OWNER=""`` and the ``/run`` lifecycle hook sets it once from the broker's run payload
(``microvm/main.py``); until then turns get 503. The request body never chooses the user.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterable
from pathlib import Path
from typing import Annotated, Any

from fastapi import Body, Depends, FastAPI, HTTPException
from fastapi.sse import EventSourceResponse
from model_swap import api
from model_swap.secrets import install_log_redaction
from model_swap.telemetry import setup_tracing

install_log_redaction()
setup_tracing()

# max_body_size: a turn body is a prompt (4000 characters by default) plus four short fields; larger
# bodies get 413 before they are read. Invalid JSON gets FastAPI's 422. No public schema browser.
app = FastAPI(max_body_size=16_384, docs_url=None, redoc_url=None, openapi_url=None)

owner: str | None = os.environ.get("AGENT_OWNER", "local") or None


def _owner() -> str:
    if owner is None:
        raise HTTPException(status_code=503, detail="not assigned to a user yet")
    return owner


# CORS only when the page is served from another origin. The MicroVM deployment does not set it: the page and the
# agent share the CloudFront origin there (03-open-source/04-opentofu-microvm/web.tf).
if os.environ.get("CORS_ORIGIN"):
    from fastapi.middleware.cors import CORSMiddleware

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[os.environ["CORS_ORIGIN"]],
        allow_methods=["GET", "POST"],
        allow_headers=["content-type", "x-aws-proxy-auth"],
        max_age=600,
    )


# GET and HEAD: with the frontend mounted at "/", HEAD would otherwise fall through to the files and 404.
@app.api_route("/ping", methods=["GET", "HEAD"])
def ping() -> dict[str, str]:
    return {"status": "healthy"}


@app.post("/invocations", response_class=EventSourceResponse)
async def invocations(
    body: Annotated[Any, Body()], user: Annotated[str, Depends(_owner)]
) -> AsyncIterable[dict[str, Any]]:
    async for event in api.handle(body, user_id=user):
        yield event


_web = Path(os.environ.get("WEB_DIR", Path(__file__).resolve().parents[2] / "02-web"))
if _web.is_dir():
    # fallback=None: an unknown path is a plain 404, not index.html.
    app.frontend("/", directory=_web, fallback=None)
