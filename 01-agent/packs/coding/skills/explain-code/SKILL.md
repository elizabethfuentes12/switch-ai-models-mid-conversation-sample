---
name: explain-code
description: "Explain what a piece of code does, step by step, at the level the developer needs. Use when the developer asks what code does, how it works, or wants to understand an unfamiliar file or library."
---

# Explain code

1. One sentence: what the code is for.
2. The flow: inputs, the main steps in order, outputs and side effects, referring to names and line numbers.
3. The non-obvious parts: language features, library calls, concurrency, error paths. Explain each once.
4. What could go wrong or surprise a reader: edge cases, performance, hidden state.

Match the developer's level: if they said they are new to the language, explain the syntax; otherwise skip it.
If the code uses a library, AWS service or public repository you are not sure about, check its documentation with your tools before explaining it.
