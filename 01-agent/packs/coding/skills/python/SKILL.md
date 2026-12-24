---
name: python
description: "Write or fix Python the modern way: project setup with uv, typing, ruff, pytest. Use when the task is Python code, a Python error, packaging or a Python tool choice."
---

# Python

Defaults for new code, unless the project already uses something else (follow the project first):

- **Project and dependencies:** `uv init`, `uv add <pkg>`, `uv run <cmd>`; pin with `uv.lock`. Never `sudo pip`.
- **Version:** target the version in `pyproject.toml` (`requires-python`) and use its syntax (`X | None`, `match`, `list[str]`).
- **Style and lint:** `uv run ruff format` then `uv run ruff check --fix`. No unused imports, no bare `except:`.
- **Types:** annotate public functions; run `uv run mypy` or `pyright` if the project has it. Prefer `dataclass` or `TypedDict` over loose dicts at module boundaries.
- **Tests:** `pytest`, one behavior per test, `tmp_path` for files, `monkeypatch` for environment variables. Run `uv run pytest -q`.
- **Errors:** raise specific exceptions with a message that names the bad value; never swallow an exception silently.
- **I/O:** `pathlib.Path`, `with` for files, `subprocess.run([...], check=True)` with a list (never `shell=True` with user input).
- **Async:** `asyncio` only for real concurrent I/O; no blocking calls inside async code.

When you answer: give the code, the exact command to run it or its tests, and the Python version it assumes.
If a `shell` tool is listed, run the tests and paste the result; otherwise say the code is untested.
