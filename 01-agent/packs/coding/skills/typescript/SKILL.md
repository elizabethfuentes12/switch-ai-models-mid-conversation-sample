---
name: typescript
description: "Write or fix TypeScript and JavaScript for Node.js or the browser: strict types, ESM, tests with vitest, lint. Use when the task is TS/JS code, a type error, npm or pnpm packaging, or a Node runtime problem."
---

# TypeScript and JavaScript

Follow the project's existing tools first. For new code:

- **Compiler:** `"strict": true` in `tsconfig.json`; no `any` (use `unknown` and narrow). Run `npx tsc --noEmit`.
- **Modules:** ESM (`"type": "module"`, `import`/`export`). Node built-ins as `node:fs`, `node:path`.
- **Packages:** use the lockfile the repository has (`package-lock.json` means npm, `pnpm-lock.yaml` means pnpm). `npm ci` in CI.
- **Tests:** vitest (`npx vitest run`) or the runner the repository already uses. Test behavior, not implementation details.
- **Lint and format:** the repository's ESLint and Prettier (or Biome) config. Do not add a second formatter.
- **Async:** `async`/`await` with `try`/`catch` around awaited I/O; never leave a floating promise.
- **Types at boundaries:** validate external input (HTTP bodies, environment variables, JSON files) with a schema such as zod instead of casting.
- **Browser code:** never put secrets in client code; use `textContent`, not `innerHTML`, for untrusted text.

When you answer: give the code, the command that type-checks or tests it, and the Node version it assumes.
