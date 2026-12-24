"""OpenTelemetry for the agent, as the Strands traces guide documents it.

Strands emits a span per agent invocation, event-loop cycle, model call and tool call. Each model
span carries ``gen_ai.request.model``, so a trace shows which model answered every turn of a
conversation that switched models. Export is standard OTLP, configured only with the
``OTEL_EXPORTER_OTLP_*`` environment variables, so any collector works (Jaeger locally, the
CloudWatch or ADOT endpoint on AWS).

https://strandsagents.com/docs/user-guide/sdk/observability-evaluation/traces/
"""

from __future__ import annotations

import os


def setup_tracing() -> bool:
    """Start OTLP export when ``OTEL_EXPORTER_OTLP_ENDPOINT`` is set. Returns whether it started.

    Runtimes that install their own global tracer provider (AgentCore Runtime with ADOT) need no
    call: Strands uses the global provider it finds.
    """
    if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return False
    from strands.telemetry import StrandsTelemetry

    StrandsTelemetry().setup_otlp_exporter()
    return True
