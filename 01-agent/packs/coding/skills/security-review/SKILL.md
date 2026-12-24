---
name: security-review
description: "Check code or configuration for security problems: secrets, injection, authentication, input validation, dependencies, cloud permissions. Use when the developer asks for a security review, or the code handles credentials, user input, files, the network or IAM."
---

# Security review

Check in this order, and report each finding with `file:line`, the risk and the fix:

- **Secrets:** API keys, tokens, passwords or account ids in code, configuration, logs, tests or the browser. They belong in environment variables or a secrets manager.
- **Injection:** SQL built with string formatting (use parameters), shell commands with user input (`shell=True`, backticks), path traversal (`../` in file names), HTML injection (`innerHTML` with untrusted text), unsafe deserialization (`pickle`, `yaml.load`).
- **Trust boundaries:** every input from a user, a request, a file or a model is validated (type, size, allowed values) before use.
- **Authentication and authorization:** every non-public endpoint checks who the caller is and what they may do; deny by default.
- **Network exposure:** services bind to localhost unless they must be public; no admin or debug endpoint exposed.
- **Cloud permissions:** least-privilege IAM (no `*` actions or resources without a reason); no public storage.
- **Dependencies:** pinned versions; known vulnerable packages (suggest `pip-audit`, `npm audit`, `cargo audit`).

Rank by impact and likelihood. Say clearly when a category has no findings.
