"""Single place where credentials are read.

Resolution order for a credential named ``NAME``:

1. Environment variable ``NAME`` (a local ``.env`` file is loaded into the environment by
   ``load_env``; under Strands Box the value is a placeholder and Box injects the real key at egress).
2. File named by ``NAME_FILE`` (Kubernetes and Docker secrets mounted as files).
3. ``/run/secrets/NAME`` (Docker Compose secrets).
4. AWS Secrets Manager: the JSON secret named by ``PROVIDER_KEYS_SECRET`` (id or ARN), key ``NAME``.
   Used by the Lambda and AgentCore targets, where keys never live in environment variables.

Nothing in this module returns a credential to a caller outside the server process. ``redact``
masks every credential it has handed out, plus common key shapes, so logs and traces stay clean.
"""

from __future__ import annotations

import json
import logging
import os
import re
from functools import lru_cache
from pathlib import Path

logger = logging.getLogger(__name__)

_RESOLVED: set[str] = set()
_KEY_SHAPES = re.compile(
    r"(sk-[A-Za-z0-9_\-]{16,}|sk-ant-[A-Za-z0-9_\-]{16,}|AIza[0-9A-Za-z_\-]{30,}|gsk_[A-Za-z0-9]{20,}|"
    r"AKIA[0-9A-Z]{16}|Bearer\s+[A-Za-z0-9._\-]{20,})"
)


def load_env(path: str | os.PathLike[str] | None = None) -> None:
    """Load a local ``.env`` into the process environment without overriding existing variables."""
    try:
        from dotenv import load_dotenv
    except ImportError:  # pragma: no cover - python-dotenv is a hard dependency
        return
    load_dotenv(path or os.environ.get("ENV_FILE", ".env"), override=False)


@lru_cache(maxsize=1)
def _secrets_manager_blob() -> dict[str, str]:
    secret_id = os.environ.get("PROVIDER_KEYS_SECRET")
    if not secret_id:
        return {}
    try:
        import boto3

        raw = boto3.client("secretsmanager").get_secret_value(SecretId=secret_id)["SecretString"]
        blob = json.loads(raw)
        return {k: v for k, v in blob.items() if isinstance(v, str)}
    except Exception as error:  # noqa: BLE001 - never leak the secret id contents or the error body
        logger.warning("provider key secret unreadable (%s)", type(error).__name__)
        return {}


def get_secret(name: str) -> str | None:
    """Return the credential ``name`` or ``None``. Empty strings and ``REPLACE_ME`` count as unset."""
    value = os.environ.get(name)
    if not value:
        file_var = os.environ.get(f"{name}_FILE")
        for candidate in (file_var, f"/run/secrets/{name}"):
            if candidate and Path(candidate).is_file():
                value = Path(candidate).read_text().strip()
                break
    if not value:
        value = _secrets_manager_blob().get(name)
    if not value or value.startswith("REPLACE_ME") or value == "sk-REPLACE_ME":
        return None
    _RESOLVED.add(value)
    return value


def has_secret(name: str) -> bool:
    """True when a usable credential exists. Safe to expose to a browser."""
    return get_secret(name) is not None


def redact(text: str) -> str:
    """Mask every resolved credential and common key shapes in ``text``."""
    for secret in _RESOLVED:
        if secret and len(secret) >= 8:
            text = text.replace(secret, "***")
    return _KEY_SHAPES.sub("***", text)


class RedactingFilter(logging.Filter):
    """Logging filter that masks credentials in every record."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(str(record.msg))
        if record.args:
            record.args = tuple(redact(str(a)) if isinstance(a, str) else a for a in record.args)
        return True


def install_log_redaction() -> None:
    """Attach the redacting filter to the root logger's handlers and to the logger itself."""
    root = logging.getLogger()
    root.addFilter(RedactingFilter())
    for handler in root.handlers:
        handler.addFilter(RedactingFilter())
