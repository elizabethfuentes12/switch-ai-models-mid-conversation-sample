"""ModelSwapGateway: one Amazon Bedrock AgentCore Gateway in front of every tool the AWS track's agent uses.

The three MCP servers of the coding pack are MCP-server targets, its ``check_python_syntax`` is a Lambda target.
The agent on Lambda (02-lambda) and on AgentCore (03-agentcore) sees only this gateway. Callers use an OAuth
client-credentials token from a machine client on the existing Cognito pool of ModelSwapBase.
Choices and the pages they come from: 04-aws/README.md ("What does the gateway do?").
"""

import shutil
import sys
from pathlib import Path

from aws_cdk import CfnOutput, Duration, Fn, RemovalPolicy, SecretValue, Stack
from aws_cdk import aws_bedrockagentcore as agentcore
from aws_cdk import aws_cognito as cognito
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_secretsmanager as secretsmanager
from cdk_nag import NagPackSuppression, NagSuppressions
from constructs import Construct

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from stack_common import REPO

HERE = Path(__file__).resolve().parent
TOOL_BUILD = REPO / "04-aws" / "build" / "gateway-tool"
PACK_TOOLS = REPO / "01-agent" / "packs" / "coding" / "tools"

RESOURCE_SERVER_ID = "model-swap-gateway"
SCOPE_NAME = "invoke"

# Target names use letters and digits only: the name becomes part of every tool name (`<target>___<tool>`) and a
# hyphen would make the tool unusable from the harness's programmatic_tool_caller (it needs a Python identifier).
MCP_TARGETS = {
    "awsdocs": ("https://knowledge-mcp.global.api.aws", "AWS Knowledge: search and read AWS documentation"),
    "deepwiki": ("https://mcp.deepwiki.com/mcp", "DeepWiki: questions about public GitHub repositories"),
    "context7": ("https://mcp.context7.com/mcp", "Context7: current library documentation"),
}


def stage_tool_asset() -> str:
    """The Lambda code: the handler plus the pack's own syntax check (one copy of the logic)."""
    shutil.rmtree(TOOL_BUILD, ignore_errors=True)
    TOOL_BUILD.mkdir(parents=True)
    shutil.copy(HERE / "tool" / "handler.py", TOOL_BUILD)
    shutil.copy(PACK_TOOLS / "_syntax.py", TOOL_BUILD)
    return str(TOOL_BUILD)


class GatewayStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        pool_id = Fn.import_value("ModelSwapBase-UserPoolId")
        pool = cognito.UserPool.from_user_pool_id(self, "Users", pool_id)

        # ---- Inbound auth: a resource server, one scope and a confidential client on the existing pool ----
        # The web client is public (PKCE) and the CLI client uses the password flow; neither can use the
        # client-credentials grant, which needs a resource server scope and a client secret
        # (https://docs.aws.amazon.com/cognito/latest/developerguide/cognito-user-pools-define-resource-servers.html).
        scope_def = cognito.ResourceServerScope(
            scope_name=SCOPE_NAME, scope_description="Call the gateway tools"
        )
        resource_server = cognito.UserPoolResourceServer(
            self,
            "ResourceServer",
            user_pool=pool,
            identifier=RESOURCE_SERVER_ID,
            scopes=[scope_def],
        )
        client = cognito.UserPoolClient(
            self,
            "MachineClient",
            user_pool=pool,
            generate_secret=True,
            auth_flows=cognito.AuthFlow(),
            o_auth=cognito.OAuthSettings(
                flows=cognito.OAuthFlows(client_credentials=True),
                scopes=[cognito.OAuthScope.resource_server(resource_server, scope_def)],
            ),
            access_token_validity=Duration.hours(1),
        )
        client.node.add_dependency(resource_server)
        invoke_scope = f"{RESOURCE_SERVER_ID}/{SCOPE_NAME}"

        # The secret the callers read: Lambda reads it at run time, the AgentCore runtime reads it outside the box.
        client_secret = secretsmanager.Secret(
            self,
            "ClientSecret",
            description="client_id and client_secret of the gateway's Cognito machine client",
            secret_object_value={
                "client_id": SecretValue.unsafe_plain_text(client.user_pool_client_id),  # an id, not a secret
                "client_secret": client.user_pool_client_secret,
            },
            removal_policy=RemovalPolicy.DESTROY,
        )

        # ---- The gateway: JWT authorizer limited to this client and this scope ----
        gateway = agentcore.Gateway(
            self,
            "Gateway",
            gateway_name="model-swap-gateway",
            description="Tools of the model-swap agent: AWS docs, DeepWiki, Context7, Python syntax check",
            authorizer_configuration=agentcore.GatewayAuthorizer.using_cognito(
                user_pool=pool, allowed_clients=[client], allowed_scopes=[invoke_scope]
            ),
            # No search_type: semantic search adds a tool and bills for indexing.
            protocol_configuration=agentcore.McpProtocolConfiguration(
                supported_versions=[
                    agentcore.MCPProtocolVersion.MCP_2025_06_18,
                    agentcore.MCPProtocolVersion.MCP_2025_03_26,
                ]
            ),
        )

        # ---- MCP-server targets: public servers, no outbound credential ----
        for name, (endpoint, description) in MCP_TARGETS.items():
            agentcore.GatewayTarget.for_mcp_server(
                self,
                f"Target-{name}",
                gateway=gateway,
                gateway_target_name=name,
                endpoint=endpoint,
                description=description,
                credential_provider_configurations=[],
            )

        # ---- Lambda target: check_python_syntax, the pack's own code ----
        tool_logs = logs.LogGroup(
            self,
            "CheckSyntaxLogs",
            retention=logs.RetentionDays.ONE_WEEK,
            removal_policy=RemovalPolicy.DESTROY,
        )
        check_fn = lambda_.Function(
            self,
            "CheckSyntax",
            runtime=lambda_.Runtime.PYTHON_3_13,
            architecture=lambda_.Architecture.ARM_64,
            handler="handler.handler",
            code=lambda_.Code.from_asset(stage_tool_asset()),
            memory_size=128,
            timeout=Duration.seconds(5),
            log_group=tool_logs,
        )
        agentcore.GatewayTarget.for_lambda(
            self,
            "Target-codecheck",
            gateway=gateway,
            gateway_target_name="codecheck",
            description="Parse Python source and report the first syntax error",
            lambda_function=check_fn,
            tool_schema=agentcore.ToolSchema.from_inline(
                [
                    agentcore.ToolDefinition(
                        name="check_python_syntax",
                        description="Parse Python source without running it and report the first syntax error, if any.",
                        input_schema=agentcore.SchemaDefinition(
                            type=agentcore.SchemaDefinitionType.OBJECT,
                            properties={
                                "code": agentcore.SchemaDefinition(
                                    type=agentcore.SchemaDefinitionType.STRING,
                                    description="Python source code.",
                                )
                            },
                            required=["code"],
                        ),
                    )
                ]
            ),
        )

        # Exports for 02-lambda and 03-agentcore (no account id or URL is stored in the repository).
        issuer = f"https://cognito-idp.{self.region}.amazonaws.com/{pool_id}"
        for name, value in {
            "Url": gateway.gateway_url,
            "Host": Fn.select(2, Fn.split("/", gateway.gateway_url)),
            "ClientSecretArn": client_secret.secret_arn,
            "Issuer": issuer,
            "Scope": invoke_scope,
            "TokenEndpoint": f"{Fn.import_value('ModelSwapBase-CognitoDomain')}/oauth2/token",
        }.items():
            CfnOutput(self, f"Out{name}", value=value, export_name=f"{construct_id}-{name}")
        CfnOutput(self, "OutGatewayId", value=gateway.gateway_id)

        NagSuppressions.add_stack_suppressions(
            self,
            [
                NagPackSuppression(
                    id="AwsSolutions-SMG4",
                    reason="The secret is the Cognito client secret, which Cognito does not rotate; rotate by recreating the client.",
                ),
                NagPackSuppression(
                    id="AwsSolutions-IAM4",
                    reason="AWS managed policy attached by a CDK-managed Lambda log role.",
                ),
                NagPackSuppression(
                    id="AwsSolutions-IAM5",
                    reason="Scoped wildcards CDK adds for the gateway role (invoke of this function's versions).",
                ),
                NagPackSuppression(
                    id="AwsSolutions-L1",
                    reason="Python 3.13 is the version the whole repo pins; the handler uses nothing version specific.",
                ),
                NagPackSuppression(
                    id="AwsSolutions-COG4",
                    reason="Not an API Gateway authorizer: the gateway checks the JWT itself (client id and scope).",
                ),
            ],
        )
