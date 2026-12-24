# Plan 3: open source

Everything here is open-source software, plus hosted APIs that have a free tier. Open-weights
models run in Ollama. The agent is the one in [`../01-agent`](../01-agent); this plan only adds
the process that serves it and the ways to run that process.

| Version | Folder | Needs | Status |
|---------|--------|-------|--------|
| 1. Native, sandboxed with Strands Box (no Docker) | [`01-native-box`](./01-native-box) | Python, Ollama, Box | planned |
| 2. Docker Compose | [`02-docker-compose`](./02-docker-compose) | Docker | planned |
| 3. Kubernetes | [`03-kubernetes`](./03-kubernetes) | a cluster (kind, k3s, any) | planned |
| 4. OpenTofu VM | [`04-opentofu`](./04-opentofu) | OpenTofu, a cloud account | planned |

Shared by all four: the FastAPI adapter in `server/` (to be added with version 1) and the UI in
[`../02-web`](../02-web). Each version folder has its own README with only the steps for that
version.
