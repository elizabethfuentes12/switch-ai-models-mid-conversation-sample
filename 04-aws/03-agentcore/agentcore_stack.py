"""ModelSwapAgentCore: Amazon Bedrock AgentCore Runtime (direct code deployment, JWT authorizer).

The agent is the zip built by `scripts/build-lambda-zip.sh --agentcore`. Callers (the web UI, the
test scripts) call the runtime endpoint directly with the Cognito access token.
"""

import sys
from pathlib import Path

from aws_cdk import CfnOutput, Fn, Stack
from aws_cdk import aws_bedrockagentcore as agentcore
from aws_cdk import aws_cognito as cognito
from aws_cdk import aws_iam as iam
from aws_cdk import aws_secretsmanager as secretsmanager
from cdk_nag import NagPackSuppression, NagSuppressions
from constructs import Construct

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from stack_common import (
    DEFAULT_MODEL,
    REPO,
    STATE_TTL_DAYS,
    bedrock_resources,
    keys_access,
    sessions_access,
    sessions_table,
)

BUILD = REPO / "04-aws" / "build" / "agentcore"
RUNTIME_NAME = "model_swap"
# AgentCore Runtime ends a synchronous request after 15 minutes
# (https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/bedrock-agentcore-limits.html). A turn inside
# Strands Box is cancelled by the agent at this deadline and killed 10 s later (box_runner.TIMEOUT_SECONDS).
TURN_DEADLINE_SECONDS = "270"
# Sids of the statements aws_bedrockagentcore.Runtime adds to any execution role. The role below already has the
# logs, X-Ray and metrics statements; GetAgentAccessToken (AgentCore Identity) is not used by this agent.
CONSTRUCT_SIDS = {
    "LogGroupAccess",
    "DescribeLogGroups",
    "LogStreamAccess",
    "XRayAccess",
    "CloudWatchMetrics",
    "GetAgentAccessToken",
}


class AgentCoreStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        pool = cognito.UserPool.from_user_pool_id(self, "Users", Fn.import_value("ModelSwapBase-UserPoolId"))
        keys = secretsmanager.Secret.from_secret_complete_arn(
            self, "ProviderKeys", Fn.import_value("ModelSwapBase-ProviderKeysSecretArn")
        )
        # The gateway of 04-gateway: the agent's only source of tools. The runtime reads the client secret and
        # fetches the token outside the box (box_runner.gateway_token).
        gateway_secret = secretsmanager.Secret.from_secret_complete_arn(
            self, "GatewayClientSecret", Fn.import_value("ModelSwapGateway-ClientSecretArn")
        )
        table = sessions_table(self)

        # The execution role of the "direct deploy execution role" page, nothing more: logs of this runtime,
        # X-Ray, its CloudWatch metrics namespace, plus the agent's own calls below. The L2 default role also
        # grants AgentCore Identity token actions (GetWorkloadAccessTokenForUserId among them), which the page
        # advises against when they are not used; this agent uses no outbound identity.
        # https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-permissions.html
        # Trust policy of the same page ("AgentCore Runtime trust policy"): this account's runtimes only.
        role = iam.Role(
            self,
            "RuntimeRole",
            assumed_by=iam.ServicePrincipal(
                "bedrock-agentcore.amazonaws.com",
                conditions={
                    "StringEquals": {"aws:SourceAccount": self.account},
                    "ArnLike": {"aws:SourceArn": f"arn:aws:bedrock-agentcore:{self.region}:{self.account}:*"},
                },
            ),
        )
        logs_arn = f"arn:aws:logs:{self.region}:{self.account}:log-group"
        role.add_to_policy(
            iam.PolicyStatement(
                actions=["logs:DescribeLogStreams", "logs:CreateLogGroup"],
                resources=[f"{logs_arn}:/aws/bedrock-agentcore/runtimes/*"],
            )
        )
        role.add_to_policy(
            iam.PolicyStatement(
                actions=["logs:PutResourcePolicy"],
                resources=[f"{logs_arn}:/aws/bedrock-agentcore/runtimes/{RUNTIME_NAME}-*"],
            )
        )
        role.add_to_policy(
            iam.PolicyStatement(actions=["logs:DescribeLogGroups"], resources=[f"{logs_arn}:*"])
        )
        role.add_to_policy(
            iam.PolicyStatement(
                actions=["logs:CreateLogStream", "logs:PutLogEvents"],
                resources=[f"{logs_arn}:/aws/bedrock-agentcore/runtimes/*:log-stream:*"],
            )
        )
        role.add_to_policy(
            iam.PolicyStatement(
                actions=[
                    "xray:PutTraceSegments",
                    "xray:PutTelemetryRecords",
                    "xray:GetSamplingRules",
                    "xray:GetSamplingTargets",
                ],
                resources=["*"],
            )
        )
        role.add_to_policy(
            iam.PolicyStatement(
                actions=["cloudwatch:PutMetricData"],
                resources=["*"],
                conditions={"StringEquals": {"cloudwatch:namespace": "bedrock-agentcore"}},
            )
        )

        runtime = agentcore.Runtime(
            self,
            "Agent",
            runtime_name=RUNTIME_NAME,
            execution_role=role,
            description="One Strands agent that switches model mid-conversation",
            agent_runtime_artifact=agentcore.AgentRuntimeArtifact.from_code_asset(
                path=str(BUILD),
                runtime=agentcore.AgentCoreRuntime.PYTHON_3_13,
                # ADOT is not bundled by the runtime: start the agent under it (AgentCore observability docs).
                entrypoint=["opentelemetry-instrument", "entrypoint.py"],
            ),
            # Cognito access tokens of the two app clients that carry the admin scope (the same rule the Lambda API
            # applies). entrypoint.py trusts the token's claims only because this authorizer validated it:
            # never switch the runtime to IAM inbound auth without changing how the user is read.
            authorizer_configuration=agentcore.RuntimeAuthorizerConfiguration.using_cognito(
                pool,
                [
                    cognito.UserPoolClient.from_user_pool_client_id(
                        self, "WebClient", Fn.import_value("ModelSwapBase-WebClientId")
                    ),
                    cognito.UserPoolClient.from_user_pool_client_id(
                        self, "CliClient", Fn.import_value("ModelSwapBase-CliClientId")
                    ),
                ],
                allowed_scopes=["aws.cognito.signin.user.admin"],
            ),
            # The runtime forwards only allowlisted headers: Authorization lets entrypoint.py read the Cognito
            # `sub` (https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-oauth.html, Step 7).
            request_header_configuration=agentcore.RequestHeaderConfiguration(
                allowlisted_headers=["Authorization"]
            ),
            tracing_enabled=True,
            environment_variables={
                "SESSION_STORE": "dynamodb",
                # Long-term memory per user in the sessions table; "none" turns it off (README, "Memory").
                "MEMORY_STORE": "dynamodb",
                "MEMORY_EXTRACTOR_MODEL": DEFAULT_MODEL,
                "STATE_DYNAMODB_TABLE": table.table_name,
                "STATE_TTL_DAYS": STATE_TTL_DAYS,
                "TURN_DEADLINE_SECONDS": TURN_DEADLINE_SECONDS,
                "PROVIDER_KEYS_SECRET": keys.secret_arn,
                "BEDROCK_ENABLED": "true",
                "MCP_GATEWAY_URL": Fn.import_value("ModelSwapGateway-Url"),
                "GATEWAY_SECRET": gateway_secret.secret_arn,
                "GATEWAY_SCOPE": Fn.import_value("ModelSwapGateway-Scope"),
                "GATEWAY_TOKEN_ENDPOINT": Fn.import_value("ModelSwapGateway-TokenEndpoint"),
                # Turns run inside Strands Box (box_runner.py); "off" runs the agent in the runtime process.
                "BOX": "on",
                "OTEL_SERVICE_NAME": "model-swap-agentcore",
                "AWS_GENAI_CONTENT_EXTRACTION_OPT_OUT": "true",
                # botocore spans carry the role's temporary access key id (aws.auth.account.access_key).
                "OTEL_PYTHON_DISABLED_INSTRUMENTATIONS": "botocore",
            },
        )
        runtime.add_to_role_policy(sessions_access(table))
        runtime.add_to_role_policy(keys_access(keys))
        runtime.add_to_role_policy(keys_access(gateway_secret))
        runtime.add_to_role_policy(
            iam.PolicyStatement(
                actions=["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
                resources=bedrock_resources(self),
            )
        )

        # The Runtime construct adds its own statements to the role even when `execution_role` is given
        # (Runtime.addExecutionRolePermissions in aws-cdk-lib): a second copy of the logs, X-Ray and metrics
        # statements above and the AgentCore Identity token actions (GetWorkloadAccessToken, ...ForJWT,
        # ...ForUserId). This agent uses no outbound identity, so the role's policy drops every statement with one
        # of the construct's Sids. The code asset is bound first (bind is idempotent; the construct binds it again
        # at synth) so its S3 read grant is already in the document. 04-aws/tests/test_agentcore_role.py fails if a
        # removed action or a duplicated statement reappears.
        runtime.agent_runtime_artifact.bind(runtime, runtime)
        policy = role.node.find_child("DefaultPolicy").node.default_child
        statements = self.resolve(policy.policy_document)["Statement"]
        kept = [statement for statement in statements if statement.get("Sid") not in CONSTRUCT_SIDS]
        policy.add_property_override("PolicyDocument", {"Version": "2012-10-17", "Statement": kept})

        CfnOutput(self, "OutRuntimeArn", value=runtime.agent_runtime_arn)
        CfnOutput(self, "OutRuntimeId", value=runtime.agent_runtime_id)
        CfnOutput(self, "OutTable", value=table.table_name)

        NagSuppressions.add_stack_suppressions(
            self,
            [
                NagPackSuppression(
                    id="AwsSolutions-IAM5",
                    reason=(
                        "The statements of the AgentCore direct deploy execution role page: the runtime's own "
                        "log groups and streams, DescribeLogGroups on log-group:*, X-Ray and CloudWatch "
                        "PutMetricData (no resource-level permissions; the metric is limited by namespace), the "
                        "code asset read that CDK grants, and the Bedrock foundation model in any Region a US "
                        "cross-Region inference profile may route to."
                    ),
                ),
                NagPackSuppression(
                    id="AwsSolutions-IAM4", reason="AWS managed policy attached by a CDK-managed resource."
                ),
            ],
        )
