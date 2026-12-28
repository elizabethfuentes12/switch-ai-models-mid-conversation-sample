---
name: code-review
description: "Review a diff, a file or a snippet and report findings in a fixed format, most severe first. Use when the developer asks for a review, feedback on a pull request, or whether code is OK."
---

# Code review

Read the whole change before commenting. Order findings by severity: bugs, security (secrets, injection, missing validation or authorization at a trust boundary), missing tests, then readability.

Per finding: `file:line`, what is wrong, the fix as code. Write "no issues found" for a category instead of inventing one. End with one line: approve, approve with nits, or request changes.
