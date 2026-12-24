---
name: write-tests
description: "Write unit or integration tests for existing code, covering behavior and edge cases with the project's test framework. Use when the developer asks for tests, coverage, or a regression test for a bug."
---

# Write tests

1. Identify the behavior under test: inputs, outputs, side effects, errors. Ask for the code if it is not in the conversation.
2. Use the framework the project already uses (pytest, vitest or jest, cargo test, go test) and match its file layout and naming.
3. Cover the main path, each branch, boundaries (empty, one, many, maximum), invalid input and the error it raises, and the bug being fixed (that test must fail before the fix).
4. One behavior per test; the test name states the behavior (`test_rejects_empty_prompt`).
5. No network or clock in unit tests: inject or mock them. Use temporary directories for files.
6. Arrange, act, assert, with the assertion on the observable result, not on internals.

Give the test file and the exact command to run it. If a `shell` tool is listed, run the tests and show the output.
