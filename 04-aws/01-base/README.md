# Cognito Sign-In and CloudFront UI Host for a Strands Agent (CDK)

The two agent stacks need the same sign-in and the same place to serve the web UI. `ModelSwapBase` creates them once with the AWS CDK (Cloud Development Kit): an Amazon Cognito user pool, a private Amazon S3 bucket behind Amazon CloudFront, and the AWS Secrets Manager secrets for the provider keys and the test user. The agent is a Strands Agents harness agent; this stack holds no agent code.

![All three stacks of the AWS track (this README covers the base stack): a user signs in with the Cognito user pool and its two app clients, loads the UI from CloudFront backed by a private S3 bucket, and the Lambda and AgentCore stacks import the user pool, client ids and provider-keys secret](../images/architecture.png)

The overview of the three stacks is in [`../README.md`](../README.md).

## What does this stack create?

| Resource | Settings from `base_stack.py` |
|----------|-------------------------------|
| S3 bucket `UiBucket` | All public access blocked, S3-managed encryption, TLS required, `DESTROY` with auto-delete of objects. |
| CloudFront distribution `Ui` | Origin access control to the bucket, `index.html` as root object, HTTP redirected to HTTPS, a custom response headers policy. |
| Response headers policy | `Content-Security-Policy: frame-ancestors 'none'`, HSTS for 365 days with subdomains, `nosniff`, frames denied, no referrer. |
| Cognito user pool `Users` | No self sign-up, username sign-in, passwords of 12+ characters with all four character classes, no account recovery. |
| Cognito domain | Prefix `model-swap-<part of the stack id>`; the suffix keeps it unique in the Region without the account id. |
| App client `WebClient` | Public client (no secret), authorization code grant with PKCE, scopes `openid` and `aws.cognito.signin.user.admin`, callback and logout URL = the CloudFront URL, refresh token 1 day. |
| App client `CliClient` | No secret, `USER_PASSWORD_AUTH` only, used by `scripts/get-token.py`. |
| Secret `TestUser` | A generated 32-character password for the user `model-swap-test`. |
| Secret `ProviderKeys` | Name `model-swap/provider-keys`, created with `REPLACE_ME` values for `OPENAI_API_KEY` and `ANTHROPIC_API_KEY`. |

Access and ID tokens keep Cognito's default of one hour.

## What does it output?

Each output is also exported as `ModelSwapBase-<name>` for the other stacks. The CloudFormation key has an `Out` prefix that `scripts/_stack.py` removes.

| Output | Used by |
|--------|---------|
| `UserPoolId`, `WebClientId`, `CliClientId` | the authorizers of `02-lambda` and `03-agentcore`, `get-token.py`, `deploy-ui.sh` |
| `CognitoDomain` | `deploy-ui.sh` (logout endpoint) |
| `UiUrl` | CORS origin of the Lambda API |
| `BucketName`, `UiDistributionId` | `deploy-ui.sh` |
| `ProviderKeysSecretArn` | both agent stacks, `set-provider-keys.py`, `check-logs.py` |
| `TestUserSecret` | `create-test-user.py`, `get-token.py` |

## How do I deploy and destroy it?

From the repo root, after the setup in [`../README.md`](../README.md#how-do-i-deploy-it):

```bash
(cd 04-aws/01-base && cdk deploy)
OPENAI_API_KEY=<your-openai-key> ANTHROPIC_API_KEY=<your-anthropic-key> 04-aws/.venv/bin/python 04-aws/scripts/set-provider-keys.py
04-aws/.venv/bin/python 04-aws/scripts/create-test-user.py
(cd 04-aws/01-base && cdk destroy -f)   # last, after the other two stacks are gone
```

`set-provider-keys.py` reads the two keys from your shell and writes them to the secret. `create-test-user.py` creates the Cognito user (no invitation message) and sets the generated password as permanent.

## Why is it built this way?

- **Why not the managed `SecurityHeadersPolicy`?** The custom policy is stricter: it denies frames, sends no referrer, and adds a `frame-ancestors 'none'` header, which a `<meta>` CSP (Content Security Policy) in the page cannot carry ([MDN](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Content-Security-Policy/frame-ancestors)).
- **Why the admin scope on the web client?** API Gateway's [Cognito authorizer](https://docs.aws.amazon.com/apigateway/latest/developerguide/apigateway-integrate-with-cognito.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) accepts an access token only through a scope, and `aws.cognito.signin.user.admin` is the one that needs no custom resource server. AgentCore checks the client id and the same scope.
- **Why a second, password-only client?** `get-token.py` signs in with username and password and no browser. The web client has no password flow.
- **Why `REPLACE_ME` in the provider-keys secret?** The placeholder stays on purpose: changing the secret's generator makes CloudFormation regenerate the secret and wipe the stored keys. The registry treats the placeholder as no key.
- **Why does the page find endpoints by discovery?** `config.json` holds the issuer; the page reads the authorize and token endpoints from OIDC discovery. Cognito's discovery document has no end-session endpoint, so `deploy-ui.sh` writes the [logout endpoint](https://docs.aws.amazon.com/cognito/latest/developerguide/logout-endpoint.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) into the config.
- **Which cdk-nag checks run?** The AwsSolutions checks. Each suppression has a reason in the code: no MFA and no advanced security (one scripted test user, no self sign-up), no WAF, geo restriction, access logs or custom certificate for a static sample UI, no rotation for third-party keys and a throwaway password.

## What should I watch for?

- Other stacks import the exports, so `cdk destroy` of this stack fails while `ModelSwapLambda` or `ModelSwapAgentCore` exist.
- The Cognito domain prefix is built from the stack id; a re-created stack gets a new prefix and a new URL.
- Not verified: the headers above on the deployed CloudFront distribution, and browser sign-in through the managed login. See the [evidence](../../05-evals/runs/2026-12-27-all-tracks.md).

## Troubleshooting

| Symptom | Resolution |
|---------|------------|
| `cdk destroy` fails with an export in use | Destroy `03-agentcore` and `02-lambda` first. |
| `get-token.py` fails with `NotAuthorizedException` | Run `create-test-user.py` so the generated password is set on the user. |
| OpenAI or Anthropic models fail with no key | The secret still holds `REPLACE_ME`. Run `set-provider-keys.py`. |

## FAQ

### Can I use my own identity provider instead of the Cognito user pool?

Both agent stacks read the issuer and client ids from the exports of this stack, so another OIDC (OpenID Connect) provider needs changes in both authorizers. Not tested here.

### Can I add more users?

Yes. The pool has no self sign-up; add users in the Cognito console or with `admin-create-user`. The scripted `model-swap-test` user is only for the checks.

### Does the stack hold my OpenAI and Anthropic keys?

It holds the secret `model-swap/provider-keys`. The keys enter it only through `set-provider-keys.py`, from your shell.

### Do I need this stack if I deploy only one agent stack?

Yes. `02-lambda` and `03-agentcore` import its user pool, client ids and secret.

---

## Security

See [Security](../../README.md#security) in the root README.

---

## License

MIT-0. See [LICENSE](../../LICENSE).
