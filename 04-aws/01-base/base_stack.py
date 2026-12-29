"""ModelSwapBase: sign-in (Amazon Cognito) and the static UI host (private S3 + CloudFront).

Both agent stacks (02-lambda, 03-agentcore) import what they need from the outputs of this one.
"""

import os

from aws_cdk import CfnOutput, Duration, Fn, RemovalPolicy, Stack
from aws_cdk import aws_cloudfront as cloudfront
from aws_cdk import aws_cloudfront_origins as origins
from aws_cdk import aws_cognito as cognito
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_secretsmanager as secretsmanager
from aws_cdk import aws_ses as ses
from cdk_nag import NagPackSuppression, NagSuppressions
from constructs import Construct

TEST_USERNAME = "model-swap-test"
SITES = ("Lambda", "AgentCore")  # one UI site per compute stack


class BaseStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # ---- UI hosts: per compute stack, a private bucket that only CloudFront can read (origin access control) ----
        # Stricter than the managed SecurityHeadersPolicy (which sends X-Frame-Options SAMEORIGIN and a
        # strict-origin-when-cross-origin referrer): frames are denied, no referrer is sent, and the CSP header is
        # the pages' <meta> CSP plus frame-ancestors, which a <meta> CSP cannot carry
        # (https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Content-Security-Policy/frame-ancestors).
        # Same policy as the MicroVM site (03-open-source/opentofu/web.tf, local.page_csp).
        page_csp = (
            "default-src 'none'; "
            "script-src 'self'; "
            "style-src 'self'; "
            "img-src 'self' data:; "
            "connect-src 'self' https://*.amazonaws.com https://*.amazoncognito.com; "
            "base-uri 'none'; "
            "form-action 'none'; "
            "frame-ancestors 'none'"
        )
        headers = cloudfront.ResponseHeadersPolicy(
            self,
            "SecurityHeaders",
            security_headers_behavior=cloudfront.ResponseSecurityHeadersBehavior(
                content_security_policy=cloudfront.ResponseHeadersContentSecurityPolicy(
                    content_security_policy=page_csp, override=True
                ),
                strict_transport_security=cloudfront.ResponseHeadersStrictTransportSecurity(
                    access_control_max_age=Duration.days(365), include_subdomains=True, override=True
                ),
                content_type_options=cloudfront.ResponseHeadersContentTypeOptions(override=True),
                frame_options=cloudfront.ResponseHeadersFrameOptions(
                    frame_option=cloudfront.HeadersFrameOption.DENY, override=True
                ),
                referrer_policy=cloudfront.ResponseHeadersReferrerPolicy(
                    referrer_policy=cloudfront.HeadersReferrerPolicy.NO_REFERRER, override=True
                ),
            ),
        )
        sites = {name: self._site(name, headers) for name in SITES}
        ui_urls = [f"https://{d.distribution_domain_name}/" for _, d in sites.values()]

        # ---- Sign-in codes by email: Cognito sends them from a verified Amazon SES identity ----
        # https://docs.aws.amazon.com/cognito/latest/developerguide/user-pool-email.html
        # Fresh account: the identity is created here and SES emails a link to verify it; click it before the pool
        # is created (`cdk deploy -c sesOnly=true` first, see README). An identity that already exists in the account
        # (for example the open-source track's) is reused with `-c sesIdentity=existing`, so both tracks share one sender.
        sender = os.environ.get("EMAIL_SENDER", "")
        if "@" not in sender:
            raise SystemExit(
                "Set EMAIL_SENDER to the address Cognito sends sign-in codes from (an SES identity)."
            )
        if self.node.try_get_context("sesIdentity") != "existing":
            ses.EmailIdentity(self, "Sender", identity=ses.Identity.email(sender))
        if self.node.try_get_context("sesOnly") == "true":
            return

        # ---- Sign-in: no self sign-up; the owner creates users ----
        # Same as 03-open-source/opentofu/auth.tf: Essentials plan, email one-time code (EMAIL_OTP) for people,
        # PASSWORD only for the scripted test user, no MFA, managed login version 2.
        # https://docs.aws.amazon.com/cognito/latest/developerguide/amazon-cognito-user-pools-authentication-flow-methods.html
        pool = cognito.UserPool(
            self,
            "Users",
            self_sign_up_enabled=False,
            sign_in_aliases=cognito.SignInAliases(username=True),
            feature_plan=cognito.FeaturePlan.ESSENTIALS,
            sign_in_policy=cognito.SignInPolicy(
                allowed_first_auth_factors=cognito.AllowedFirstAuthFactors(password=True, email_otp=True)
            ),
            mfa=cognito.Mfa.OFF,
            email=cognito.UserPoolEmail.with_ses(from_email=sender, ses_region="us-east-1"),
            auto_verify=cognito.AutoVerifiedAttrs(email=True),
            password_policy=cognito.PasswordPolicy(
                min_length=12,
                require_lowercase=True,
                require_uppercase=True,
                require_digits=True,
                require_symbols=True,
            ),
            account_recovery=cognito.AccountRecovery.NONE,
            removal_policy=RemovalPolicy.DESTROY,
        )
        # The Cognito domain prefix must be unique in the Region and CDK has no automatic one; the UUID part of
        # the stack id makes it unique without putting the account id in a public URL.
        suffix = Fn.select(2, Fn.split("-", Fn.select(2, Fn.split("/", self.stack_id))))
        domain = pool.add_domain(
            "Domain",
            cognito_domain=cognito.CognitoDomainOptions(domain_prefix=f"model-swap-{suffix}"),
            # Managed login version 2 shows the passwordless options; the classic hosted UI does not.
            managed_login_version=cognito.ManagedLoginVersion.NEWER_MANAGED_LOGIN,
        )
        # The browser signs in with authorization code + PKCE (a public client has no secret).
        # The admin scope is the one API Gateway's Cognito authorizer accepts on an access token
        # without a custom resource server; AgentCore checks the client id instead.
        web_client = pool.add_client(
            "WebClient",
            generate_secret=False,
            # ALLOW_USER_AUTH: choice-based sign-in, which managed login needs for the emailed code.
            auth_flows=cognito.AuthFlow(user=True),
            o_auth=cognito.OAuthSettings(
                flows=cognito.OAuthFlows(authorization_code_grant=True),
                scopes=[cognito.OAuthScope.OPENID, cognito.OAuthScope.COGNITO_ADMIN],
                callback_urls=ui_urls,
                logout_urls=ui_urls,
            ),
            # Access and ID tokens keep Cognito's default of one hour (CreateUserPoolClient API reference).
            refresh_token_validity=Duration.days(1),
            prevent_user_existence_errors=True,
        )
        cognito.CfnManagedLoginBranding(
            self,
            "WebBranding",
            user_pool_id=pool.user_pool_id,
            client_id=web_client.user_pool_client_id,
            use_cognito_provided_values=True,
        )
        # The scripts sign the test user in with AdminInitiateAuth (ADMIN_USER_PASSWORD_AUTH), which needs IAM
        # credentials of this account, so the client cannot be used from the internet; the same shape as the
        # open-source track's ops client (03-open-source/opentofu/auth.tf). OAuth is off: no hosted-UI flow, no
        # callback URL. The CDK default would turn on code and implicit grants with https://example.com.
        # https://docs.aws.amazon.com/cognito/latest/developerguide/amazon-cognito-user-pools-authentication-flow-methods.html
        cli_client = pool.add_client(
            "CliClient",
            generate_secret=False,
            auth_flows=cognito.AuthFlow(admin_user_password=True),
            disable_o_auth=True,
            prevent_user_existence_errors=True,
        )

        # The test user's password is generated by Secrets Manager and never leaves AWS except into
        # `scripts/get-token.py`; `scripts/create-test-user.py` applies it to the Cognito user.
        test_secret = secretsmanager.Secret(
            self,
            "TestUser",
            description="Password of the Cognito test user (generated, never shown)",
            generate_secret_string=secretsmanager.SecretStringGenerator(
                secret_string_template=f'{{"username":"{TEST_USERNAME}"}}',
                generate_string_key="password",
                password_length=32,
                exclude_characters='"\\ /@',
            ),
            removal_policy=RemovalPolicy.DESTROY,
        )

        # Provider API keys for the Lambda and AgentCore stacks. The value is written by
        # `scripts/set-provider-keys.py` from the shell environment, never by CDK or CloudFormation.
        provider_keys = secretsmanager.Secret(
            self,
            "ProviderKeys",
            secret_name="model-swap/provider-keys",
            description="JSON with OPENAI_API_KEY and ANTHROPIC_API_KEY, written by set-provider-keys.py",
            generate_secret_string=secretsmanager.SecretStringGenerator(
                secret_string_template='{"OPENAI_API_KEY":"REPLACE_ME","ANTHROPIC_API_KEY":"REPLACE_ME"}',
                generate_string_key="unused",
                password_length=8,
            ),
            removal_policy=RemovalPolicy.DESTROY,
        )

        for name, value in {
            "ProviderKeysSecretArn": provider_keys.secret_arn,
            "UserPoolId": pool.user_pool_id,
            "WebClientId": web_client.user_pool_client_id,
            "CliClientId": cli_client.user_pool_client_id,
            "CognitoDomain": domain.base_url(),
            "TestUserSecret": test_secret.secret_name,
            **{
                f"{name}{key}": value
                for name, (bucket, dist) in sites.items()
                for key, value in {
                    "UiUrl": f"https://{dist.distribution_domain_name}",
                    "UiBucketName": bucket.bucket_name,
                    "UiDistributionId": dist.distribution_id,
                }.items()
            },
        }.items():
            CfnOutput(self, f"Out{name}", value=value, export_name=f"{construct_id}-{name}")

        NagSuppressions.add_resource_suppressions(
            pool,
            [
                NagPackSuppression(
                    id="AwsSolutions-COG2",
                    reason="One test user created by the owner, no self sign-up; MFA would block the scripted token.",
                ),
                NagPackSuppression(
                    id="AwsSolutions-COG3",
                    reason="Advanced security needs the paid Plus plan; this sample has one test user and no self sign-up.",
                ),
                NagPackSuppression(
                    id="AwsSolutions-COG8",
                    reason="The Plus feature plan is paid; one test user and no self sign-up.",
                ),
            ],
        )
        NagSuppressions.add_resource_suppressions(
            test_secret,
            [
                NagPackSuppression(
                    id="AwsSolutions-SMG4",
                    reason="Password of a throwaway test user; rotating it would break the token script.",
                )
            ],
        )
        NagSuppressions.add_resource_suppressions(
            provider_keys,
            [
                NagPackSuppression(
                    id="AwsSolutions-SMG4",
                    reason="Third-party API keys cannot be rotated by Secrets Manager; the owner replaces them.",
                )
            ],
        )
        NagSuppressions.add_stack_suppressions(
            self,
            [
                NagPackSuppression(
                    id="AwsSolutions-IAM4",
                    reason="Managed policy attached by the CDK auto-delete custom resource.",
                    applies_to=[
                        "Policy::arn:<AWS::Partition>:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
                    ],
                ),
                NagPackSuppression(
                    id="AwsSolutions-L1",
                    reason="Runtime of the CDK-managed auto-delete custom resource, not ours.",
                ),
            ],
        )

    def _site(self, name: str, headers: cloudfront.ResponseHeadersPolicy):
        """One UI site: a private bucket behind CloudFront. Returns (bucket, distribution)."""
        bucket = s3.Bucket(
            self,
            f"{name}UiBucket",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            removal_policy=RemovalPolicy.DESTROY,
            auto_delete_objects=True,
        )
        distribution = cloudfront.Distribution(
            self,
            f"{name}Ui",
            default_root_object="index.html",
            default_behavior=cloudfront.BehaviorOptions(
                origin=origins.S3BucketOrigin.with_origin_access_control(bucket),
                viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
                response_headers_policy=headers,
            ),
        )
        NagSuppressions.add_resource_suppressions(
            bucket,
            [
                NagPackSuppression(
                    id="AwsSolutions-S1",
                    reason="Static UI assets only; access logging adds a second bucket for no information.",
                )
            ],
            apply_to_children=True,
        )
        NagSuppressions.add_resource_suppressions(
            distribution,
            [
                NagPackSuppression(
                    id="AwsSolutions-CFR1",
                    reason="Public static sample UI; no geographic restriction wanted.",
                ),
                NagPackSuppression(
                    id="AwsSolutions-CFR2",
                    reason="A WAF costs more than the whole sample; the UI is static and the API behind it needs a Cognito token.",
                ),
                NagPackSuppression(
                    id="AwsSolutions-CFR3", reason="Access logs of a static sample UI are not needed."
                ),
                NagPackSuppression(
                    id="AwsSolutions-CFR4",
                    reason="The default CloudFront certificate cannot set a minimum TLS version; no custom domain here.",
                ),
            ],
        )
        return bucket, distribution
