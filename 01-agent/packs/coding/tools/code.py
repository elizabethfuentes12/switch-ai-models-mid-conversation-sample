"""Pack tool for the coding assistant: a check that needs no code execution.

It runs in the server process, so it only parses text and never executes it. Running code is the
job of the harness ``shell`` tool, which the agent gets only inside a sandbox (docs/ARCHITECTURE.md).
"""

from _syntax import check_syntax  # a private helper of this folder (files starting with "_" are not tools)
from strands import tool


@tool
def check_python_syntax(code: str) -> dict:
    """Parse Python source without running it and report the first syntax error, if any.

    Args:
        code: Python source code.
    """
    return check_syntax(code)
