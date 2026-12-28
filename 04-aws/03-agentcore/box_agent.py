"""The agent process that runs INSIDE Strands Box.

``box_runner.py`` (outside Box) starts ``box run`` with this file as the workload and writes the request body
and the authenticated user id to ``REQUEST_FILE`` (in the workload's TMPDIR), not to argv. It runs ``model_swap.api.handle`` and prints one
``EVENT <json>`` line per wire event on stdout; the runner turns those lines into the SSE stream of docs/API.md.

Nothing here holds a credential: the environment carries placeholders, and Box's egress gateway puts
the real key, or the AWS signature, on each permitted request.
"""

import asyncio
import json
import os
import sys
from pathlib import Path

# The interpreter runs with -I (isolated), which ignores PYTHONPATH: add the package folder by hand.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from model_swap import api, secrets, telemetry


async def main(body: object, user_id: str) -> None:
    async for event in api.handle(body, user_id):
        print("EVENT " + json.dumps(event), flush=True)
    from opentelemetry import trace

    provider = trace.get_tracer_provider()
    if hasattr(provider, "force_flush"):  # the process ends after one turn: send its spans first
        provider.force_flush()


if __name__ == "__main__":
    secrets.install_log_redaction()
    telemetry.setup_tracing()  # Box sets OTEL_EXPORTER_OTLP_ENDPOINT to its own receiver
    request = json.loads(Path(os.environ["REQUEST_FILE"]).read_text())
    asyncio.run(main(request["body"], request["user_id"]))
