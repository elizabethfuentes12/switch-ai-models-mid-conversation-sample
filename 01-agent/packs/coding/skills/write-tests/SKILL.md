---
name: write-tests
description: "Write unit or integration tests for existing code, covering behavior and edge cases with the project's test framework. Use when the developer asks for tests, coverage, or a regression test for a bug."
---

# Write tests

- Use the framework and file layout the project already has.
- A regression test must fail before the fix and pass after it.
- No network or clock in unit tests: inject or mock them.
- Give the test file and the exact command to run it. If a `shell` tool is listed, run the tests and show the output.
