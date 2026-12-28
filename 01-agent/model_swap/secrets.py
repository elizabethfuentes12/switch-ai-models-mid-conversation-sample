"""Single place where credentials are read.

Resolution order for a credential named ``NAME``:

1. Environment variable ``NAME`` (locally from your shell or ``uvicorn --env-file .env``; under Strands Box
   the value is a placeholder and Box injects the real key at egress).
2. AWS Secrets Manager: the JSON secret named by ``PROVIDER_KEYS_SECRET`` (id or ARN), key ``NAME``.
   Used by the Lambda and AgentCore targets, where keys never live in environment variables. The secret is
   read once per process, as AWS recommends caching secrets in the client
   (https://docs.aws.amazon.com/secretsmanager/latest/userguide/retrieving-secrets_cache-python.html): a
   rotated key is picked up by the next execution environment or process, not by a running one.

Nothing in this module returns a credential to a caller outside the server process. ``redact`` masks every
credential it has handed out, plus common key shapes. Strands does not redact its own logs or traces
(https://strandsagents.com/docs/user-guide/sdk/safety-security/pii-redaction/), so ``install_log_redaction``
masks every log record of the process.
"""

from __future__ import annotations

import json
import logging
import os
import re
import traceback
from functools import lru_cache

logger = logging.getLogger(__name__)

_RESOLVED: set[str] = set()
# OpenAI and Anthropic keys both start with "sk-"; AWS access key ids; bearer tokens.
_KEY_SHAPES = re.compile(r"(sk-[A-Za-z0-9_\-]{16,}|(?:AKIA|ASIA)[0-9A-Z]{16}|Bearer\s+[A-Za-z0-9._\-]{20,})")
# The value ModelSwapBase writes into the secret until set-provider-keys.py stores the real keys.
_PLACEHOLDER = "REPLACE_ME"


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
    """Return the credential ``name`` or ``None``. Empty strings and the placeholder count as unset."""
    value = os.environ.get(name) or _secrets_manager_blob().get(name)
    if not value or value == _PLACEHOLDER:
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


def redact_value(value):
    """``redact`` applied to every string inside a JSON-like value (tool inputs)."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {k: redact_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_value(v) for v in value]
    return value


_installed = False


def _plain_args(args: object) -> bool:
    """A tuple of strings, numbers and None: each string can be masked on its own and the tuple kept."""
    return (
        isinstance(args, tuple)
        and bool(args)
        and all(a is None or isinstance(a, (str, int, float)) for a in args)
    )


def install_log_redaction() -> None:
    """Mask credentials in every log record of the process, whichever logger or handler emits it.

    A record factory (https://docs.python.org/3/library/logging.html#logging.setLogRecordFactory) sees every
    record when it is created, so it covers child loggers and handlers added later (uvicorn's, the Lambda
    runtime's), which a filter on the root logger does not: logger filters do not apply to records of
    descendant loggers (https://docs.python.org/3/library/logging.html#filter-objects). The message is merged
    with its arguments first (``getMessage``) and the traceback is formatted and masked into ``exc_text``,
    the attribute ``Formatter.format`` reuses.
    """
    global _installed
    if _installed:
        return
    _installed = True
    create = logging.getLogRecordFactory()

    def factory(*args, **kwargs) -> logging.LogRecord:
        record = create(*args, **kwargs)
        try:
            if _plain_args(record.args):
                # Keep the arguments: some formatters read them (uvicorn's access log unpacks five).
                record.msg = redact(str(record.msg))
                record.args = tuple(redact(a) if isinstance(a, str) else a for a in record.args)
            else:
                record.msg, record.args = redact(record.getMessage()), ()
        except Exception:  # noqa: BLE001 - a malformed record must still be logged, not raise here
            record.msg, record.args = redact(str(record.msg)), ()
        if record.exc_info and record.exc_info[0] is not None:
            record.exc_text = redact("".join(traceback.format_exception(*record.exc_info)).rstrip("\n"))
        if record.stack_info:
            record.stack_info = redact(record.stack_info)
        return record

    logging.setLogRecordFactory(factory)
