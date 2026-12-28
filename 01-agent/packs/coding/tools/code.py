"""Pack tool for the coding assistant: a check that needs no code execution.

It runs in the server process, so it only parses text and never executes it. Running code is the
job of the harness ``shell`` tool, which the agent gets only inside a sandbox (docs/ARCHITECTURE.md).
"""

import ast

from strands import tool


@tool
def check_python_syntax(code: str) -> dict:
    """Parse Python source without running it and report the first syntax error, if any.

    Args:
        code: Python source code.
    """
    try:
        ast.parse(code)
    except SyntaxError as error:
        return {"valid": False, "line": error.lineno, "column": error.offset, "message": error.msg}
    return {"valid": True}
