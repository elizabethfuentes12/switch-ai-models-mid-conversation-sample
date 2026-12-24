---
name: rust
description: "Write or fix Rust: ownership and borrowing, error handling with Result, cargo, clippy and tests. Use when the task is Rust code, a borrow-checker or compiler error, a crate choice or Cargo configuration."
---

# Rust

- **Build and check:** `cargo check` while iterating, `cargo build --release` for binaries. Use the edition in `Cargo.toml`.
- **Lint and format:** `cargo fmt` and `cargo clippy --all-targets -- -D warnings`. Fix the lint; `#[allow(...)]` only with a comment saying why.
- **Errors:** return `Result<T, E>` and propagate with `?`. Libraries define an error enum (`thiserror`); applications can use `anyhow` with `.context("what failed")`. No `unwrap()` outside tests and examples; `expect("why this cannot fail")` when it truly cannot.
- **Ownership:** borrow (`&T`, `&mut T`) before you clone; take `&str` or `&[T]` as parameters, return owned values. When the borrow checker objects, explain which borrow outlives which, then restructure (shorter scopes, split structs, indices) before reaching for `Rc<RefCell<_>>`.
- **Tests:** unit tests in a `#[cfg(test)] mod tests` next to the code, integration tests in `tests/`. Run `cargo test`.
- **Unsafe:** avoid it. If it is required, keep the block minimal and add a `// SAFETY:` comment with the invariant.
- **Async:** one runtime (usually tokio); never block inside async functions (use `spawn_blocking`).

When you explain a compiler error, quote its code (for example `E0502`) and the line it points at.
