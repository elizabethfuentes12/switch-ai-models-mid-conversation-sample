---
name: debug-error
description: "Find the root cause of an error, stack trace, failing test or wrong output, and propose the smallest fix. Use when the developer pastes an error, a traceback, a panic, or says something does not work."
---

# Debug an error

- Name the first frame in the developer's code, state the likely cause and the evidence for it.
- Fix the cause, never hide it with a try/except.
- If a `shell` tool is listed, reproduce the error first, then verify the fix and show both outputs. Otherwise say the fix is untested.
