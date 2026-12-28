"""The syntax check itself, with no dependency: `code.py` wraps it as a Strands tool and the AWS track's gateway
Lambda (04-aws/04-gateway) ships this one file, so the logic exists once."""

import ast


def check_syntax(code: str) -> dict:
    try:
        ast.parse(code)
    except SyntaxError as error:
        return {"valid": False, "line": error.lineno, "column": error.offset, "message": error.msg}
    return {"valid": True}
