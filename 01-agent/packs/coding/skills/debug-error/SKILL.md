---
name: debug-error
description: "Find the root cause of an error, stack trace, failing test or wrong output, and propose the smallest fix. Use when the developer pastes an error, a traceback, a panic, or says something does not work."
---

# Debug an error

1. Read the full error. Name the exception or error code and the first frame in the developer's code (not in a library).
2. State the most likely cause in one sentence and the evidence in the error that supports it.
3. If more than one cause fits, list them with the one check that tells them apart (a print, a command, a value to inspect).
4. Propose the smallest fix that removes the cause, not the symptom. Never wrap the error in a try/except to hide it.
5. Add a test or a reproduction command that fails before the fix and passes after it.

If a `shell` tool is listed, reproduce the error first, then verify the fix and show both outputs. Otherwise say the fix is untested.
