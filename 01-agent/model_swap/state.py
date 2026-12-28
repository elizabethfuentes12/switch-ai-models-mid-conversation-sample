"""Where the conversation is stored, selected by ``SESSION_STORE``.

The conversation (``agent.messages``) and the agent state (the last model that answered) are saved by a
``SnapshotSessionManager`` on a Strands ``Storage``, so they survive a restart, a Lambda cold start or a
new AgentCore session (https://strandsagents.com/docs/user-guide/sdk/agents/session-management/).

``memory``    in-process ``InMemoryStorage``, lost on restart. The default: enough to try the sample.
``file``      ``LocalFileStorage`` under ``AGENT_STATE_DIR``.
``dynamodb``  ``DynamoDBStorage`` in ``STATE_DYNAMODB_TABLE`` (``strands-dynamodb-storage``, the AWS-maintained
              backend in the Strands integrations catalog, https://strandsagents.com/integrations/), with
              optional expiry ``STATE_TTL_DAYS``.

Every key is scoped to the user the adapter authenticated (``user_id``): sessions live under
``sessions/<user_id>/`` and one user can never load another's conversation by guessing its session id.

Long-term memory is off until ``MEMORY_STORE`` names a storage (``memory``, ``file``, ``dynamodb``; default
``none``). Then ``memory_option(user_id)`` hands the harness one ``FileMemoryStore`` per user, named
``user-<user_id>``, with the store's own key-aware extraction. Strands scopes stores per tenant rather than
sharing one ("Concurrency, isolation, and deletion",
https://strandsagents.com/docs/user-guide/harness/configure/checkpoints-and-memory/; the store name is the
prefix that keeps stores apart, https://strandsagents.com/docs/user-guide/sdk/memory/file-memory-store/).
The harness keeps its policy: injection before each user turn and the ``search_memory`` tool
(https://strandsagents.com/docs/user-guide/harness/configure/memory/ "Swap the memory backend").
"""

from __future__ import annotations

import os
import re
from functools import cache

from strands.session import SnapshotSessionManager
from strands.storage import InMemoryStorage, LocalFileStorage, Storage
from strands.vended_memory_stores.file_memory_store import FileMemoryStore

SESSION_BACKENDS = ("memory", "file", "dynamodb")
MEMORY_BACKENDS = ("none", *SESSION_BACKENDS)


# Cognito ``sub`` values are UUIDs; "local" is the single user of a laptop run. No "/" (it would nest stores).
USER_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


def check_user(user_id: str) -> str:
    if not USER_ID.match(user_id or ""):
        raise ValueError("user id must be 1-128 characters of letters, digits, '-' or '_'")
    return user_id


class BackendConfigError(RuntimeError):
    """A backend was selected but its settings are missing or its name is unknown."""


def _backend(variable: str, default: str, allowed: tuple[str, ...]) -> str:
    value = os.environ.get(variable, default)
    if value not in allowed:
        raise BackendConfigError(f"{variable}={value!r}; supported: {', '.join(allowed)}")
    return value


def session_backend() -> str:
    return _backend("SESSION_STORE", "memory", SESSION_BACKENDS)


def memory_backend() -> str:
    return _backend("MEMORY_STORE", "none", MEMORY_BACKENDS)


@cache
def _storage(backend: str, location: str) -> Storage:
    """One ``Storage`` per backend and location for the life of the process (the in-process one keeps state
    between agent rebuilds; the others hold a client). Storage backends: https://strandsagents.com/docs/user-guide/sdk/storage/
    """
    if backend == "memory":
        return InMemoryStorage()
    if backend == "file":
        return LocalFileStorage(location)
    from strands_dynamodb_storage import DynamoDBStorage

    if not location:
        raise BackendConfigError("dynamodb backend selected but STATE_DYNAMODB_TABLE is not set")
    # STATE_TTL_DAYS: items expire that long after their last write (the package stamps ``expireAt``; the table
    # needs TTL on that attribute, https://github.com/aws/strands-dynamodb-storage#provisioning-and-permissions).
    days = int(os.environ.get("STATE_TTL_DAYS") or 0)
    return DynamoDBStorage(location, ttl_seconds=days * 86400 if days > 0 else None)


def storage(backend: str) -> Storage:
    location = {"file": os.environ.get("AGENT_STATE_DIR", "./.agent")}.get(
        backend, os.environ.get("STATE_DYNAMODB_TABLE", "")
    )
    return _storage(backend, location if backend != "memory" else "")


def user_storage(user_id: str) -> Storage:
    """The user's part of the session storage: their conversations and the context the harness offloads.

    The harness keeps both on one root, because each subsystem namespaces its own keys (``session/``,
    ``context/``); a custom session manager needs that storage passed as ``storage`` too, or offloaded tool
    results are embedded in every snapshot ("How sessions are stored",
    https://strandsagents.com/docs/user-guide/harness/configure/sessions/).
    """
    return storage(session_backend()).namespace(f"sessions/{check_user(user_id)}")


def session_manager(user_id: str, session_id: str) -> SnapshotSessionManager:
    """Session manager for ``session_id`` of ``user_id``, saving after every message as the harness does."""
    return SnapshotSessionManager(session_id, storage=user_storage(user_id), save_latest_on="message")


def memory_option(user_id: str) -> dict | bool:
    """Value for ``create_harness(memory=...)``: ``False``, or the user's own store on the configured storage."""
    backend = memory_backend()
    if backend == "none":
        return False
    store = FileMemoryStore(name=f"user-{check_user(user_id)}", storage=storage(backend), extraction=True)
    return {"stores": [store]}
