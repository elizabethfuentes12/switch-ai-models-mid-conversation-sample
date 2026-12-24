---
name: code-review
description: "Review a diff, a file or a snippet for bugs, security, tests and readability, ranked by severity. Use when the developer asks for a review, feedback on a pull request, or whether code is OK."
---

# Code review

Read the whole change before commenting. Report findings in this order, most severe first:

1. **Bugs:** wrong results, unhandled errors, off-by-one, race conditions, resource leaks, broken edge cases (empty input, null, unicode, large input, concurrency).
2. **Security:** secrets in code, injection (SQL, shell, path, template), missing authentication or input validation at a trust boundary, unsafe deserialization, overly broad permissions.
3. **Tests:** changed behavior without a test; tests that cannot fail.
4. **Design and readability:** only what makes the code harder to change; skip taste.

For each finding give `file:line`, what is wrong, why it matters, and the fix as code. Write "no issues found" for a category instead of inventing one.
End with a one-line verdict: approve, approve with nits, or request changes.
