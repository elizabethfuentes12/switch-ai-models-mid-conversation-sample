"""ModelSwapLambda: API Gateway (Cognito authorizer) -> Lambda -> the agent.

Design choices and the pages they come from are in 04-aws/README.md.
"""

import os
import sys
from pathlib import Path

from aws_cdk import CfnOutput, Duration, Fn, RemovalPolicy, Stack
from aws_cdk import aws_apigateway as apigw
from aws_cdk import aws_cognito as cognito
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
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

BUILD = REPO / "04-aws" / "build" / "lambda"

# The AWS Distro for OpenTelemetry Lambda layer (Python). Its ARN is given at deploy time and never stored in
# the repository (no account id in tracked files): take it for your Region from the AWS page that lists it,
# https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-send-ai-agent-telemetry.html ("layer ARNs").
OTEL_LAYER = os.environ.get("OTEL_LAYER_ARN", "")
if not OTEL_LAYER:
    sys.exit("set OTEL_LAYER_ARN to the ADOT Python layer ARN for your Region (see 04-aws/README.md, Deploy)")
# A buffered REST API integration times out at 29 s (Regional default and quota,
# https://docs.aws.amazon.com/apigateway/latest/developerguide/limits.html). The function stops at the same
# limit instead of running on for a caller that already got a 504, and the agent cancels its own turn a few
# seconds earlier (TURN_DEADLINE_SECONDS, agent.cancel signal) so the caller gets a `cancelled` result, not a 504.
TURN_TIMEOUT = Duration.seconds(29)
TURN_DEADLINE_SECONDS = "25"
# Reserved concurrency of the agent function (see the Function below and 04-aws/README.md, "What does it cost?").
RESERVED_CONCURRENCY = 5


class LambdaStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        ui_url = Fn.import_value("ModelSwapBase-LambdaUiUrl")
        pool = cognito.UserPool.from_user_pool_id(self, "Users", Fn.import_value("ModelSwapBase-UserPoolId"))
        keys = secretsmanager.Secret.from_secret_complete_arn(
            self, "ProviderKeys", Fn.import_value("ModelSwapBase-ProviderKeysSecretArn")
        )

        # The gateway of 04-gateway: the agent's only source of tools. Its client secret is read at run time.
        gateway_secret = secretsmanager.Secret.from_secret_complete_arn(
            self, "GatewayClientSecret", Fn.import_value("ModelSwapGateway-ClientSecretArn")
        )

        # Conversation history and long-term memory (strands-dynamodb-storage, pk/sk).
        table = sessions_table(self)

        # Spans of every invocation land here (OTLP endpoint of X-Ray, custom log group header).
        spans = logs.LogGroup(
            self,
            "Spans",
            log_group_name="/model-swap/lambda/spans",
            retention=logs.RetentionDays.ONE_WEEK,
            removal_policy=RemovalPolicy.DESTROY,
        )
        function_logs = logs.LogGroup(
            self,
            "FunctionLogs",
            retention=logs.RetentionDays.ONE_WEEK,
            removal_policy=RemovalPolicy.DESTROY,
        )

        fn = lambda_.Function(
            self,
            "Agent",
            runtime=lambda_.Runtime.PYTHON_3_13,
            architecture=lambda_.Architecture.ARM_64,
            handler="handler.handler",  # the shape of the Strands Lambda guide
            code=lambda_.Code.from_asset(str(BUILD)),
            memory_size=1024,
            timeout=TURN_TIMEOUT,
            # A cost ceiling for a sample: at most RESERVED_CONCURRENCY turns run at once, so one signed-in caller
            # at the API's 5 requests/s cannot fan out to ~145 parallel model calls (5 rps x 29 s). Lambda throttles the
            # extra calls and API Gateway answers them with an error. The same number as the open-source broker.
            # https://docs.aws.amazon.com/lambda/latest/dg/configuration-concurrency.html
            reserved_concurrent_executions=RESERVED_CONCURRENCY,
            log_group=function_logs,
            layers=[
                lambda_.LayerVersion.from_layer_version_arn(self, "Otel", OTEL_LAYER),
            ],
            environment={
                "AGENT_PACK_DIR": "/var/task/pack",
                "SESSION_STORE": "dynamodb",
                # Long-term memory per user in the sessions table; "none" turns it off (README, "Memory").
                "MEMORY_STORE": "dynamodb",
                "MEMORY_EXTRACTOR_MODEL": DEFAULT_MODEL,
                "STATE_DYNAMODB_TABLE": table.table_name,
                "STATE_TTL_DAYS": STATE_TTL_DAYS,
                "TURN_DEADLINE_SECONDS": TURN_DEADLINE_SECONDS,
                "PROVIDER_KEYS_SECRET": keys.secret_arn,
                "BEDROCK_ENABLED": "true",
                "ALLOWED_ORIGIN": ui_url,
                # Tools and MCP servers come from the gateway only (04-aws/gateway/mcp.lambda.json); the Strands
                # `auth` block does the OAuth client-credentials grant and refreshes the token.
                "AGENT_PACK_TOOLS": "off",
                # programmatic_tool_caller runs code in Monty workers. pydantic_monty looks for its binary next to the
                # interpreter, then on PATH, then as a dev build at Path(__file__).parents[4], which raises IndexError
                # under /var/task; MONTY_BIN is its documented override (pydantic_monty/_binary.py, find_monty_binary).
                "MONTY_BIN": "/var/task/bin/monty",
                "AGENT_MCP_CONFIG": "/var/task/mcp.gateway.json",
                "MCP_GATEWAY_URL": Fn.import_value("ModelSwapGateway-Url"),
                "GATEWAY_ISSUER": Fn.import_value("ModelSwapGateway-Issuer"),
                "GATEWAY_SCOPE": Fn.import_value("ModelSwapGateway-Scope"),
                "GATEWAY_SECRET": gateway_secret.secret_arn,
                # Traces: the documented OpenTelemetry settings for an agent on Lambda
                # https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-send-ai-agent-telemetry.html
                "AWS_LAMBDA_EXEC_WRAPPER": "/opt/otel-instrument",  # the layer's wrapper instruments handler.py
                "AGENT_OBSERVABILITY_ENABLED": "true",
                "AWS_GENAI_CONTENT_EXTRACTION_OPT_OUT": "true",
                "OTEL_PYTHON_DISTRO": "aws_distro",
                "OTEL_PYTHON_CONFIGURATOR": "aws_configurator",
                # All agent-framework instrumentations on, except botocore: its AWS SDK spans carry the
                # role's temporary access key id (`aws.auth.account.access_key`), which must not be in traces.
                "OTEL_PYTHON_DISABLED_INSTRUMENTATIONS": "botocore",
                "OTEL_AWS_APPLICATION_SIGNALS_ENABLED": "false",
                "OTEL_SERVICE_NAME": "model-swap-lambda",
                "OTEL_TRACES_EXPORTER": "otlp",
                "OTEL_LOGS_EXPORTER": "none",
                "OTEL_METRICS_EXPORTER": "none",
                "OTEL_EXPORTER_OTLP_PROTOCOL": "http/protobuf",
                "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": f"https://xray.{self.region}.amazonaws.com/v1/traces",
                "OTEL_EXPORTER_OTLP_TRACES_HEADERS": f"x-aws-log-group={spans.log_group_name},x-aws-log-stream=lambda",
            },
        )
        fn.add_to_role_policy(sessions_access(table))
        fn.add_to_role_policy(keys_access(keys))
        fn.add_to_role_policy(keys_access(gateway_secret))
        fn.add_to_role_policy(
            iam.PolicyStatement(
                actions=["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
                resources=bedrock_resources(self),
            )
        )
        fn.add_to_role_policy(iam.PolicyStatement(actions=["xray:PutTraceSegments"], resources=["*"]))
        fn.add_to_role_policy(
            iam.PolicyStatement(
                actions=["logs:CreateLogStream", "logs:PutLogEvents"],
                resources=[spans.log_group_arn, f"{spans.log_group_arn}:*"],
            )
        )

        # ---- API Gateway: REST API, Regional, Cognito authorizer ----
        access_logs = logs.LogGroup(
            self, "ApiAccessLogs", retention=logs.RetentionDays.ONE_WEEK, removal_policy=RemovalPolicy.DESTROY
        )
        api = apigw.RestApi(
            self,
            "Api",
            rest_api_name="model-swap",
            endpoint_types=[apigw.EndpointType.REGIONAL],
            deploy_options=apigw.StageOptions(
                stage_name="v1",
                throttling_rate_limit=5,
                throttling_burst_limit=10,
                logging_level=apigw.MethodLoggingLevel.ERROR,
                data_trace_enabled=False,
                access_log_destination=apigw.LogGroupLogDestination(access_logs),
                access_log_format=apigw.AccessLogFormat.json_with_standard_fields(
                    caller=False,
                    http_method=True,
                    ip=True,
                    protocol=True,
                    request_time=True,
                    resource_path=True,
                    response_length=True,
                    status=True,
                    user=False,
                ),
            ),
            default_cors_preflight_options=apigw.CorsOptions(
                allow_origins=[ui_url],
                allow_methods=["GET", "POST"],
                allow_headers=["Authorization", "Content-Type"],
                max_age=Duration.hours(1),
            ),
            cloud_watch_role=True,
        )
        authorizer = apigw.CognitoUserPoolsAuthorizer(self, "Auth", cognito_user_pools=[pool])
        integration = apigw.LambdaIntegration(fn)  # Lambda proxy, buffered
        method_options = {
            "authorizer": authorizer,
            # Access tokens carry this scope; ID tokens do not and are rejected.
            "authorization_scopes": ["aws.cognito.signin.user.admin"],
        }
        api.root.add_resource("invocations").add_method("POST", integration, **method_options)
        api.root.add_resource("ping").add_method("GET", integration, **method_options)

        # Errors from API Gateway itself (401, 403, 429) need the CORS header for the browser to read them.
        for response_type in (apigw.ResponseType.DEFAULT_4_XX, apigw.ResponseType.DEFAULT_5_XX):
            api.add_gateway_response(
                f"Cors{response_type.response_type}",
                type=response_type,
                response_headers={"Access-Control-Allow-Origin": f"'{ui_url}'"},
            )

        CfnOutput(self, "OutApiUrl", value=api.url.rstrip("/"), export_name=f"{construct_id}-ApiUrl")
        CfnOutput(self, "OutFunctionName", value=fn.function_name)
        CfnOutput(self, "OutTable", value=table.table_name)
        CfnOutput(self, "OutSpansLogGroup", value=spans.log_group_name)
        CfnOutput(self, "OutFunctionLogGroup", value=function_logs.log_group_name)

        NagSuppressions.add_stack_suppressions(
            self,
            [
                NagPackSuppression(
                    id="AwsSolutions-IAM5",
                    reason=(
                        "Scoped wildcards only: the log streams of the spans log group, X-Ray PutTraceSegments "
                        "(no resource-level permissions), and the Bedrock foundation model in any Region a US "
                        "cross-Region inference profile may route to."
                    ),
                ),
                NagPackSuppression(
                    id="AwsSolutions-IAM4",
                    reason="AWS managed policies attached by the CDK-created API Gateway CloudWatch role and Lambda log role.",
                ),
                NagPackSuppression(
                    id="AwsSolutions-APIG2",
                    reason="Request bodies are validated in the handler and in model_swap.api (size, JSON, fields; docs/API.md).",
                ),
                NagPackSuppression(
                    id="AwsSolutions-APIG3",
                    reason="WAF costs more than the sample; the stage is throttled and every call needs a Cognito token.",
                ),
                NagPackSuppression(
                    id="AwsSolutions-APIG4",
                    reason="OPTIONS preflight must be callable without a token; every other method uses the Cognito authorizer.",
                ),
                NagPackSuppression(
                    id="AwsSolutions-COG4",
                    reason="OPTIONS preflight must be callable without a token; every other method uses the Cognito authorizer.",
                ),
                NagPackSuppression(
                    id="AwsSolutions-L1",
                    reason=(
                        "Python 3.13 is pinned on purpose: pyproject.toml requires it, the zip's wheels are built "
                        "for it, and the ADOT layer lists it as compatible. A newer runtime needs a new build."
                    ),
                ),
            ],
        )
