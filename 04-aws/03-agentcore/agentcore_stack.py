"""ModelSwapAgentCore: Amazon Bedrock AgentCore Runtime (direct code deployment, JWT authorizer).

The agent is the zip built by `scripts/build-lambda-zip.sh --agentcore`. Callers (the web UI, the
test scripts) call the runtime endpoint directly with the Cognito access token.
"""

import json
from pathlib import Path

from aws_cdk import CfnOutput, Fn, RemovalPolicy, Stack
from aws_cdk import aws_bedrockagentcore as agentcore
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_iam as iam
from aws_cdk import aws_secretsmanager as secretsmanager
from cdk_nag import NagPackSuppression, NagSuppressions
from constructs import Construct

REPO = Path(__file__).resolve().parents[2]
BUILD = REPO / "04-aws" / "build" / "agentcore"


def bedrock_resources(stack: Stack) -> list[str]:
    """ARNs of the Bedrock models in models.json (and nothing else)."""
    listing = json.loads((REPO / "01-agent" / "model_swap" / "models.json").read_text())
    arns: list[str] = []
    for item in listing["models"]:
        provider, _, model = item["spec"].partition("/")
        if provider != "bedrock":
            continue
        if model.startswith("us."):  # cross-Region inference profile: the profile and its models
            arns.append(f"arn:aws:bedrock:{stack.region}:{stack.account}:inference-profile/{model}")
            arns.append(f"arn:aws:bedrock:*::foundation-model/{model.removeprefix('us.')}")
        else:
            arns.append(f"arn:aws:bedrock:{stack.region}::foundation-model/{model}")
    return arns


class AgentCoreStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        pool_id = Fn.import_value("ModelSwapBase-UserPoolId")
        keys = secretsmanager.Secret.from_secret_complete_arn(
            self, "ProviderKeys", Fn.import_value("ModelSwapBase-ProviderKeysSecretArn")
        )
        table = dynamodb.Table(
            self,
            "Sessions",
            partition_key=dynamodb.Attribute(name="pk", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="sk", type=dynamodb.AttributeType.STRING),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            point_in_time_recovery_specification=dynamodb.PointInTimeRecoverySpecification(
                point_in_time_recovery_enabled=True
            ),
            removal_policy=RemovalPolicy.DESTROY,
        )

        runtime = agentcore.Runtime(
            self,
            "Agent",
            runtime_name="model_swap",
            description="One Strands agent that switches model mid-conversation",
            agent_runtime_artifact=agentcore.AgentRuntimeArtifact.from_code_asset(
                path=str(BUILD),
                runtime=agentcore.AgentCoreRuntime.PYTHON_3_13,
                # ADOT is not bundled by the runtime: start the agent under it (AgentCore observability docs).
                entrypoint=["opentelemetry-instrument", "entrypoint.py"],
            ),
            authorizer_configuration=agentcore.RuntimeAuthorizerConfiguration.using_jwt(
                discovery_url=f"https://cognito-idp.{self.region}.amazonaws.com/{pool_id}/.well-known/openid-configuration",
                allowed_clients=[
                    Fn.import_value("ModelSwapBase-WebClientId"),
                    Fn.import_value("ModelSwapBase-CliClientId"),
                ],
            ),
            tracing_enabled=True,
            environment_variables={
                "SESSION_STORE": "dynamodb",
                "MEMORY_STORE": "none",
                "STATE_DYNAMODB_TABLE": table.table_name,
                "PROVIDER_KEYS_SECRET": keys.secret_arn,
                "BEDROCK_ENABLED": "true",
                "AWS_REGION": self.region,
                # Turns run inside Strands Box (box_runner.py); "off" runs the agent in the runtime process.
                "BOX": "on",
                "BOX_PROBE": "off",
                "OTEL_SERVICE_NAME": "model-swap-agentcore",
                "AWS_GENAI_CONTENT_EXTRACTION_OPT_OUT": "true",
                # botocore spans carry the role's temporary access key id (aws.auth.account.access_key).
                "OTEL_PYTHON_DISABLED_INSTRUMENTATIONS": "botocore",
            },
        )
        table.grant_read_write_data(runtime.role)
        keys.grant_read(runtime.role)
        runtime.add_to_role_policy(
            iam.PolicyStatement(
                actions=["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
                resources=bedrock_resources(self),
            )
        )

        CfnOutput(self, "OutRuntimeArn", value=runtime.agent_runtime_arn)
        CfnOutput(self, "OutRuntimeId", value=runtime.agent_runtime_id)
        CfnOutput(self, "OutTable", value=table.table_name)

        NagSuppressions.add_stack_suppressions(
            self,
            [
                NagPackSuppression(
                    id="AwsSolutions-IAM5",
                    reason=(
                        "Scoped wildcards only: the sessions table index, the runtime's own log groups and "
                        "X-Ray/ECR/Bedrock-AgentCore actions that have no resource-level permissions, and the Bedrock "
                        "foundation model in any Region a US cross-Region inference profile may route to."
                    ),
                ),
                NagPackSuppression(
                    id="AwsSolutions-IAM4", reason="AWS managed policy attached by a CDK-managed resource."
                ),
            ],
        )
