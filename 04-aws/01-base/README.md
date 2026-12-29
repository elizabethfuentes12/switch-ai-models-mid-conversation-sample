# Cognito Sign-In and CloudFront UI Host for a Strands Agent (CDK)

`ModelSwapBase` creates what both agent stacks share, with the AWS CDK (Cloud Development Kit): an Amazon Cognito user pool with email one-time code sign-in (email sent through Amazon SES), two web UI sites (one for Lambda, one for AgentCore; each a private Amazon S3 bucket behind Amazon CloudFront), and two AWS Secrets Manager secrets (provider keys, test user). It has no agent code.

![AWS architecture of four CDK stacks. The base stack holds two CloudFront and S3 UI sites, one for Lambda and one for AgentCore, each with a config.json that names only its own API, and Cognito, which emails a one-time code through Amazon SES. The browser calls API Gateway with Lambda, or AgentCore Runtime with Strands Box. Both agents get their tools from the AgentCore Gateway](../images/architecture.png)

## What does this stack create?

| Resource | Settings from `base_stack.py` |
|----------|-------------------------------|
| S3 buckets `LambdaUiBucket`, `AgentCoreUiBucket` | All public access blocked, S3-managed encryption, TLS required, `DESTROY` with auto-delete of objects. |
| CloudFront distributions `LambdaUi`, `AgentCoreUi` | Origin access control to the bucket, `index.html` as root object, HTTP redirected to HTTPS, a custom response headers policy. |
| Response headers policy `SecurityHeaders` (both sites) | `Content-Security-Policy`: the pages' policy plus `frame-ancestors 'none'` (the same header as the MicroVM site), HSTS for 365 days with subdomains, `nosniff`, frames denied, no referrer. |
| SES identity `Sender` | The address in `EMAIL_SENDER`, created unless `-c sesIdentity=existing` ([How do I use an SES identity that already exists?](#how-do-i-use-an-ses-identity-that-already-exists)). |
| Cognito user pool `Users` | Essentials plan, first-factor choices `EMAIL_OTP` and `PASSWORD`, no MFA, no self sign-up, admin-created users, username sign-in (the username is the person's email), email from the SES identity, no account recovery. Same sign-in as `03-open-source/opentofu/auth.tf`. |
| Cognito domain | Prefix `model-swap-<part of the stack id>`; the suffix keeps it unique in the Region without the account id. Managed login version 2, with Cognito's default branding (`WebBranding`). |
| App client `WebClient` | Public client (no secret), authorization code grant with PKCE, scopes `openid` and `aws.cognito.signin.user.admin`, callback and logout URLs = both CloudFront URLs, `ALLOW_USER_AUTH` (choice-based sign-in), refresh token 1 day. |
| App client `CliClient` | No secret, `ADMIN_USER_PASSWORD_AUTH` only (needs IAM credentials of the account), OAuth off (no hosted-UI flow, no callback URL). Used by `scripts/get-token.py` and `check-gateway.py` for the scripted test user. |
| Secret `TestUser` | A generated 32-character password for the user `model-swap-test`. |
| Secret `ProviderKeys` | Name `model-swap/provider-keys`, created with `REPLACE_ME` values for `OPENAI_API_KEY` and `ANTHROPIC_API_KEY`. |

Access and ID tokens keep Cognito's default of one hour.

## What does it output?

Each output is also exported as `ModelSwapBase-<name>` for the other stacks. The CloudFormation key has an `Out` prefix that `scripts/_stack.py` removes.

| Output | Used by |
|--------|---------|
| `UserPoolId`, `WebClientId`, `CliClientId` | `04-gateway`, the authorizers of `02-lambda` and `03-agentcore`, `get-token.py`, `deploy-ui.sh`, `users.sh` |
| `CognitoDomain` | `04-gateway` (token endpoint), `deploy-ui.sh` (logout endpoint) |
| `LambdaUiUrl` | CORS origin of the Lambda API; `AgentCoreUiUrl` is the other site |
| `LambdaUiBucketName`, `LambdaUiDistributionId`, `AgentCoreUiBucketName`, `AgentCoreUiDistributionId` | `deploy-ui.sh` |
| `ProviderKeysSecretArn` | `02-lambda`, `03-agentcore`, `set-provider-keys.py`, `check-logs.py` |
| `TestUserSecret` | `create-test-user.py`, `get-token.py` |

## How do I deploy and destroy it?

From the repo root, after the setup in [`../README.md`](../README.md#how-do-i-deploy-it):

```bash
export EMAIL_SENDER=<sender-address>
(cd 04-aws/01-base && cdk deploy -c sesOnly=true)   # new account only: creates the SES identity, then click the link SES emails
(cd 04-aws/01-base && cdk deploy)
OPENAI_API_KEY=<your-openai-key> ANTHROPIC_API_KEY=<your-anthropic-key> 04-aws/.venv/bin/python 04-aws/scripts/set-provider-keys.py
04-aws/.venv/bin/python 04-aws/scripts/create-test-user.py
(cd 04-aws/01-base && cdk destroy -f)   # last, after the other three stacks are gone
```

`set-provider-keys.py` reads the two keys from your shell and writes them to the secret. `create-test-user.py` creates the Cognito user (no invitation message, a placeholder `example.invalid` address that is never mailed) and sets the generated password as permanent.

## Why is it built this way?

- **Why not the managed `SecurityHeadersPolicy`?** The custom policy is stricter: it denies frames, sends no referrer, and sends the pages' CSP as a header with `frame-ancestors 'none'`, which a `<meta>` CSP (Content Security Policy) in the page cannot carry ([MDN](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Content-Security-Policy/frame-ancestors)).
- **Why the admin scope on the web client?** API Gateway's [Cognito authorizer](https://docs.aws.amazon.com/apigateway/latest/developerguide/apigateway-integrate-with-cognito.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) accepts an access token only through a scope, and `aws.cognito.signin.user.admin` is the one that needs no custom resource server. AgentCore checks the client id and the same scope.
- **Why does the pool still allow `PASSWORD`?** Only for the scripted test user: `get-token.py` signs in with username and password and no browser, through `CliClient` with `AdminInitiateAuth`, so only a caller with IAM credentials of the account can use it. People sign in with the emailed code. The open-source track keeps `PASSWORD` the same way, on its `ops` client.
- **Why is OAuth off on `CliClient`?** CDK turns on the code and implicit grants with an `https://example.com` callback when a client sets no `o_auth`. A public client with the implicit grant could hand tokens to a page nobody here controls, so the stack sets `disable_o_auth=True` ([authentication flows](https://docs.aws.amazon.com/cognito/latest/developerguide/amazon-cognito-user-pools-authentication-flow-methods.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)). To sign people in from a CLI through managed login, add a separate client: [How do I turn on the hosted sign-in for a CLI client?](../README.md#how-do-i-turn-on-the-hosted-sign-in-for-a-cli-client)
- **Why two sites?** Lambda and AgentCore are two applications; each has its own URL and `config.json`. Both live here, not in the compute stacks, because the web client's callback URLs must list both and this stack deploys first.
- **Why does the username pool show "Username" on the sign-in page?** The pool signs in by username and the username is the email. Asking for "Email" needs `username_attributes=email`, which CloudFormation applies only by replacing the pool.
- **Why `REPLACE_ME` in the provider-keys secret?** The placeholder stays on purpose: changing the secret's generator makes CloudFormation regenerate the secret and wipe the stored keys. The registry treats the placeholder as no key.
- **Why does the page find endpoints by discovery?** `config.json` holds the issuer; the page reads the authorize and token endpoints from OIDC discovery. Cognito's discovery document has no end-session endpoint, so `deploy-ui.sh` writes the [logout endpoint](https://docs.aws.amazon.com/cognito/latest/developerguide/logout-endpoint.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) into the config.

## What should I watch for?

- Other stacks import the exports, so `cdk destroy` of this stack fails while `ModelSwapGateway`, `ModelSwapLambda` or `ModelSwapAgentCore` exist.
- Every `cdk` command here needs `EMAIL_SENDER` (the app exits without it).
- The Cognito domain prefix is built from the stack id; a re-created stack gets a new prefix and a new URL.
- A new SES account is in the sandbox: it sends only to verified addresses.
- Creating the pool in a new account needs the SES identity verified first; `cdk deploy -c sesOnly=true` creates only that identity so you can click the link.

## Troubleshooting

| Symptom | Resolution |
|---------|------------|
| `cdk destroy` fails with an export in use | Destroy `03-agentcore`, `02-lambda` and `04-gateway` first. |
| The pool fails to create with an SES error | The sender is not verified. Click the link SES emailed to `EMAIL_SENDER`, then deploy again. |
| A person gets no code | In the SES sandbox, verify their address in SES or request production access. |
| `get-token.py` fails with `NotAuthorizedException` | Run `create-test-user.py` so the generated password is set on the user. |
| OpenAI or Anthropic models fail with no key | The secret still holds `REPLACE_ME`. Run `set-provider-keys.py`. |

## FAQ

### Can I use my own identity provider instead of the Cognito user pool?

Both agent stacks read the issuer and client ids from the exports of this stack, so another OIDC (OpenID Connect) provider needs changes in both authorizers. Not tested here.

### How do I sign in?

1. An administrator adds you with `04-aws/scripts/users.sh add <you@example.com>`. No password is created and no email is sent.
2. Open the UI URL of a deployment (`LambdaUiUrl` or `AgentCoreUiUrl`) and choose sign in. Cognito's managed login asks for your username, which is your email.
3. Cognito emails a one-time code from `EMAIL_SENDER`. Type it. Every later sign-in sends a new code ([sign-in methods](https://docs.aws.amazon.com/cognito/latest/developerguide/amazon-cognito-user-pools-authentication-flow-methods.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)).

### Can I add more users?

Yes: `04-aws/scripts/users.sh add <email>` and `users.sh delete <email>`. The pool has no self sign-up. The scripted `model-swap-test` user is only for the checks.

### Does the stack hold my OpenAI and Anthropic keys?

It holds the secret `model-swap/provider-keys`. The keys enter it only through `set-provider-keys.py`, from your shell.

### How do I use an SES identity that already exists?

Pass `-c sesIdentity=existing` to `cdk deploy`. The stack then skips creating the identity and points Cognito at the one in the account, so the OpenTofu track and this track can share one sender. Without the flag (a new account) the stack creates the identity. Cognito needs it [verified](https://docs.aws.amazon.com/cognito/latest/developerguide/user-pool-email.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) before the pool is created.

### Do I need this stack if I deploy only one agent stack?

Yes. `04-gateway`, `02-lambda` and `03-agentcore` import its user pool, client ids and secret.

---

## Security

See [Security](../../README.md#security) in the root README.

---

## License

MIT-0. See [LICENSE](../../LICENSE).
