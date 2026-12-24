"""Session and long-term memory backends, selected by environment variables.

``SESSION_STORE``  keeps the conversation (``agent.messages``). It is what survives a model
                   switch, a restart, or a Lambda cold start.
``MEMORY_STORE``   keeps facts across sessions (harness ``MemoryManager`` policy: injection
                   before each user turn, ``search_memory`` tool, background extraction).

Both default to ``memory``: an in-process ``InMemoryStorage`` that lives as long as the process
and is lost on restart. That is enough to try the sample with no setup and is labeled
"ephemeral" in the UI. The two axes are independent.

Only the backends that are built and tested are listed in ``SESSION_BACKENDS`` and
``MEMORY_BACKENDS``; an unknown value fails at startup with that list.
"""

from __future__ import annotations

import os
from pathlib import Path

from strands.memory import ExtractionConfig, ModelExtractor
from strands.session import SnapshotSessionManager
from strands.storage import InMemoryStorage, LocalFileStorage
from strands.vended_memory_stores import FileMemoryStore

from .registry import build_model, default_spec

SESSION_BACKENDS = ("memory", "file", "s3", "dynamodb")
MEMORY_BACKENDS = ("none", "memory", "file", "s3", "dynamodb")

# One in-process store shared by every agent rebuild, so state survives between turns.
_IN_PROCESS = InMemoryStorage()


class BackendConfigError(RuntimeError):
    """A backend was selected but its settings are missing or its name is unknown."""


def _need(name: str, backend: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise BackendConfigError(f"{backend} backend selected but {name} is not set")
    return value


def _storage(backend: str):
    """The SDK ``Storage`` for a backend name."""
    if backend == "memory":
        return _IN_PROCESS
    if backend == "file":
        return LocalFileStorage(os.environ.get("AGENT_STATE_DIR", "./.agent"))
    if backend == "s3":
        from strands.storage import S3Storage

        return S3Storage(
            _need("STATE_S3_BUCKET", "s3"),
            prefix=os.environ.get("STATE_S3_PREFIX", ""),
            region_name=os.environ.get("AWS_REGION"),
        )
    if backend == "dynamodb":
        from strands_dynamodb_storage import DynamoDBStorage

        return DynamoDBStorage(
            _need("STATE_DYNAMODB_TABLE", "dynamodb"), region_name=os.environ.get("AWS_REGION")
        )
    raise BackendConfigError(f"unknown backend {backend!r}")


def session_backend() -> str:
    value = os.environ.get("SESSION_STORE", "memory")
    if value not in SESSION_BACKENDS:
        raise BackendConfigError(f"SESSION_STORE={value!r}; supported: {', '.join(SESSION_BACKENDS)}")
    return value


def memory_backend() -> str:
    value = os.environ.get("MEMORY_STORE", "memory")
    if value not in MEMORY_BACKENDS:
        raise BackendConfigError(f"MEMORY_STORE={value!r}; supported: {', '.join(MEMORY_BACKENDS)}")
    return value


def session_manager(session_id: str) -> SnapshotSessionManager:
    """Session manager for ``session_id`` on the configured backend."""
    return SnapshotSessionManager(session_id, storage=_storage(session_backend()).namespace("sessions"))


def memory_option():
    """Value for ``create_harness(memory=...)``: ``False`` or ``{"stores": [store]}``.

    Extraction runs on its own model (``MEMORY_EXTRACTOR_MODEL``, default the chat default), so
    switching the chat model does not change what is remembered.
    """
    backend = memory_backend()
    if backend == "none":
        return False
    extractor = build_model(os.environ.get("MEMORY_EXTRACTOR_MODEL") or default_spec())
    store = FileMemoryStore(
        name="memory",
        storage=_storage(backend),
        writable=True,
        extraction=ExtractionConfig(extractor=ModelExtractor(model=extractor)),
    )
    return {"stores": [store]}


def describe() -> dict[str, object]:
    """Browser-safe description of the active backends."""
    session, memory = session_backend(), memory_backend()
    return {
        "session": {"backend": session, "ephemeral": session == "memory"},
        "memory": {"backend": memory, "ephemeral": memory == "memory"},
    }


def reset_in_process() -> None:
    """Forget in-process state. Used by tests."""
    global _IN_PROCESS
    _IN_PROCESS = InMemoryStorage()
    Path("./.agent").mkdir(exist_ok=True)
