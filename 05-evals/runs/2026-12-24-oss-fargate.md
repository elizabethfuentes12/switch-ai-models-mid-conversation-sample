# Open-source track on ECS Fargate, coding pack (2026-12-24)

Target: `03-open-source` (OpenTofu, ECS Fargate ARM64 8 vCPU / 16 GB, CloudFront + internal ALB, Caddy
basic auth, FastAPI, Ollama `qwen3:4b` baked, Jaeger), us-east-1. Account ids masked.
Deployed with `03-open-source/scripts/deploy.sh` (pack `coding`, images built by AWS CodeBuild).

## Build and images

- CodeBuild (ARM64 large, privileged) built the four images in 3 minutes; local disk was not used.
- Images in ECR: `app-4512565b1f5a-coding`, `proxy-1b1dfb253615`, `ollama-0.40.25-qwen3-4b-r2`, `jaeger-2.23.0`.
- Identity key check, streaming every layer of each Ollama image through `tar -t` (no local copy):
  - old tag `ollama-0.40.25-qwen3-4b`: `tmp/.ollama/id_ed25519` and `.pub` present in the last layer.
  - new tag `...-r2`: no `tmp/.ollama` entry in any of the 5 layers (only `models/.../registry.ollama.ai/...` paths).
  - The old tag was then deleted from ECR (`batch-delete-image`). ECS Exec cannot be used to check this:
    it does not start on a read-only root file system.
- `tofu plan` after the deploy: no changes.

## Gate

| Check | Result |
|---|---|
| `POST /invocations` without credentials | 401 |
| with a wrong password | 401 |
| `GET /` without credentials / with the password | 401 / 200 |
| `GET /ping` | 200 without auth (load balancer health check, by design); `http://` gets 301 |
| `live_swap.py --url https://agent:<password>@<cloudfront-domain>` (no edit needed: httpx turns the URL user info into Basic auth) | `OK: context survived every model switch`, toolbox, builder and sdk |
| Chain | `openai/gpt-6-luna`, `anthropic/claude-haiku-5-5`, `bedrock/us.amazon.nova-2-lite-v1:0`, `ollama/qwen3:4b` |
| Ollama log | 0 occurrences of "truncating input prompt"; the task's runner loaded with `n_ctx = 16384`; five chat calls, prompts of 4,408 to 10,192 tokens, all `truncated = 0` |
| MCP tools | present in all three modes (span attribute `gen_ai.agent.tools`): 5 `aws_knowledge_*`, 2 `context7_*`, 3 `deepwiki_*`, plus `check_python_syntax` (toolbox, sdk) or `skills` and the harness tools (builder) |
| Jaeger (ECS Exec port forward, API v3) | `chat` spans per `gen_ai.request.model`: `gpt-6-luna` 6, `claude-haiku-5-5` 5, `us.amazon.nova-2-lite-v1:0` 3, `qwen3:4b` 3; tool spans `check_python_syntax` 4, `skills` 2 |
| Keys in CloudWatch (`/ecs/model-swap-oss`, 2 h, 5,371 events), CodeBuild log and Jaeger traces | the shell's OpenAI and Anthropic keys and the generated password: not found; `sk-`, `AKIA`, `ASIA` patterns: 0 hits |
| Browser | `03-open-source/screenshots/coding-pack-fargate.png`: Chrome, three models in one session, `8 messages kept` at the last switch, MCP tools in the tools panel |

Latency of the Ollama turn (last of each mode): toolbox 477.8 s, builder 1,184.7 s, sdk 279.7 s. Hosted models answered
in 0.5 to 10 s. Ollama generated at 7 to 8 tokens/s in the long turn (the earlier measurement with a short
prompt was 18 to 21), and `qwen3:4b` thinks at length on coding prompts.

## Strands Box on Fargate

Research only, with links, in `03-open-source/README.md` ("Strands Box on Fargate"). Conclusion: no. Box needs namespace,
`/proc` mount and `unshare`/`mount`/`pivot_root` calls that the container's seccomp and AppArmor profiles must allow;
the tested EKS profile uses pod user namespaces, `procMount: Unmasked` and `seccompProfile: Unconfined`. Fargate allows
no `privileged`, no `dockerSecurityOptions`, and only `SYS_PTRACE` as an added capability. Documented alternative: EKS
on EC2 (Amazon Linux 2023 ARM64) with those Pod settings.

## Not verified

- Strands Box on any target; `AGENT_SANDBOX` is unset here.
- Sessions are in memory: a task restart loses them (`desired_count = 1`).
