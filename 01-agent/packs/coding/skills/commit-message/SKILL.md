---
name: commit-message
description: "Write a commit message or pull request description from a diff or a summary of changes. Use when the developer asks for a commit message, a pull request title or a pull request description."
---

# Commit message

Conventional Commits, unless the repository uses another style:

```
<type>(<optional scope>): <imperative summary, at most 72 characters>

<why the change was needed, then what changed, wrapped at 72 columns>

<footer: issue references, BREAKING CHANGE: ...>
```

- `type` is one of feat, fix, docs, test, refactor, perf, build, ci, chore.
- The summary says what the commit does ("Add retry to upload"), not what you did ("Added").
- The body explains why; the diff already shows how.
- One logical change per commit; if the diff mixes several, say so and propose a split.
- Never include secrets, tokens, internal hostnames or account ids.
