"""Lambda target of the gateway: ``check_python_syntax``.

The gateway passes the tool's arguments as the event and names the tool in the client context
(``target___tool``): https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-add-target-lambda.html
The check is the pack's own, ``01-agent/packs/coding/tools/_syntax.py``, copied next to this file at synth time.
"""

from _syntax import check_syntax


def handler(event, context):
    return check_syntax(event["code"])
