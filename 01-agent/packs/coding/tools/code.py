"""Pack tool for the coding assistant: a check that needs no code execution.

It runs in the server process, so it only parses text and never executes it. Running code is the
job of the harness ``shell`` tool, which the agent gets only inside a sandbox (docs/ARCHITECTURE.md).
"""

import ast

from strands import tool

MAX_CHARS = 20_000


@tool
def check_python_syntax(code: str) -> dict:
    """Parse Python source without running it and report the first syntax error, if any.

    Args:
        code: Python source code.
    """
    if len(code) > MAX_CHARS:
        return {"valid": False, "message": f"code is longer than {MAX_CHARS} characters"}
    try:
        tree = ast.parse(code)
    except SyntaxError as error:
        return {"valid": False, "line": error.lineno, "column": error.offset, "message": error.msg}
    except (ValueError, RecursionError, MemoryError) as error:  # null bytes, extreme nesting
        return {"valid": False, "message": type(error).__name__}
    kinds = ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef
    return {
        "valid": True,
        "lines": len(code.splitlines()),
        "definitions": [node.name for node in ast.walk(tree) if isinstance(node, kinds)],
    }
