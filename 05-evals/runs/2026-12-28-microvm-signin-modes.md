# 2026-12-28: Lambda MicroVMs, email-code sign-in and the three modes

Region us-east-1. Real models; Ollama ran only inside the MicroVM (not on the laptop).

## Sign-in

| Check | Result |
|---|---|
| SES sender identity (`ses.tf`) | verified after the owner clicked the SES link |
| Cognito pool after `tofu apply` | Essentials tier, first factors `EMAIL_OTP` and `PASSWORD` (password only for the scripted test users), email `DEVELOPER` (SES), MFA `OFF`, admin-only user creation |
| Managed login | version 2; web client flows `ALLOW_USER_AUTH`, `ALLOW_REFRESH_TOKEN_AUTH` |
| User added with `users.sh add` | status `CONFIRMED`, no password |
| `tofu plan` after the apply | no changes |
| `check-denials.sh` after the change | 7 of 7 checks pass (broker 401 without and with a forged token; two users, two MicroVMs; MicroVM 403 without a token, on the hooks port and with the other user's token; 200 with its own) |

Found during the change: two `tofu apply` runs on the same local state at once; the second failed on the state lock and
re-created the user before the first finished. `deploy-microvm.sh` now runs one apply at a time and waits for the SES
click before it applies Cognito.

## Model switch inside one MicroVM, three modes

Prompt 1 gives a codeword to `openai/gpt-6-luna`; prompts 2 and 3 ask for it from `anthropic/claude-haiku-5-5` and
`ollama/qwen3:4b` (in the MicroVM). Script: one broker session for a test user, `POST /invocations` with the MicroVM token.

| Mode | OpenAI | Anthropic (messages kept) | Ollama (messages kept, latency) | Codeword recalled |
|---|---|---|---|---|
| toolbox (2026-12-27) | ok | 2 | 4, 37 s | yes, all three |
| builder | ok | 2 | 4, 40 s | yes, all three |
| sdk | ok | 2 | 4, 23 s | yes, all three |

Not run by a script: a browser sign-in with a received code (done by hand by the owner).
