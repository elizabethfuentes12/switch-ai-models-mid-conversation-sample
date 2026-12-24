# Plan 4: AWS

Everything here is AWS services deployed with the AWS CDK. No FastAPI, no Docker: the agent code
is a zip. The agent is the one in [`../01-agent`](../01-agent).

| Stack | Folder | What it adds | Status |
|-------|--------|--------------|--------|
| 1. Base | [`01-base`](./01-base) | S3 + CloudFront for the UI, Cognito sign-in | planned |
| 2. Version A: Lambda | [`02-lambda`](./02-lambda) | HTTP API with JWT authorizer, Lambda, DynamoDB, Secrets Manager | planned |
| 3. Version B: AgentCore | [`03-agentcore`](./03-agentcore) | AgentCore Runtime and Memory behind the same CloudFront | planned |
| 4. Extras (optional) | [`04-extras`](./04-extras) | AgentCore Gateway tool pool; self-hosted open-weights model on Lambda GPU | planned |

Deploy order: `01-base`, then one of `02-lambda` or `03-agentcore` (or both), then any extra.
Why each service exists: [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md#5-aws-track).

## How the pack gets into this runtime

Design, not run (no handler or stack exists yet). The pack is not inside the wheel: the folder goes
inside the Lambda zip or the AgentCore code zip or image, with `AGENT_PACK_DIR` pointing at it. A
new tool or skill means rezip and redeploy (Lambda) or a new runtime version (AgentCore). Documented
size limits and the per-architecture table:
[docs/TOOLS-AND-SKILLS.md](../docs/TOOLS-AND-SKILLS.md#5-the-pack-per-architecture).
