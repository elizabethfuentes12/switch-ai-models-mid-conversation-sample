"""ModelSwapLambda: API Gateway (Cognito authorizer) -> Lambda -> the agent.

Design choices and the pages they come from are in 04-aws/README.md.
"""

import json
from pathlib import Path

from aws_cdk import CfnOutput, Duration, Fn, RemovalPolicy, Stack
from aws_cdk import aws_apigateway as apigw
from aws_cdk import aws_cognito as cognito
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_secretsmanager as secretsmanager
from cdk_nag import NagPackSuppression, NagSuppressions
from constructs import Construct

REPO = Path(__file__).resolve().parents[2]
BUILD = REPO / "04-aws" / "build" / "lambda"

# AWS Lambda Layer for OpenTelemetry (Python), published by AWS for us-east-1:
# https://aws-otel.github.io/docs/getting-started/lambda#adot-lambda-layer-arns
OTEL_LAYER = "arn:aws:lambda:us-east-1:615299751070:layer:AWSOpenTelemetryDistroPython:35"  # secrets-scan: allow (publisher account of the public AWS layer)


class LambdaStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        ui_url = Fn.import_value("ModelSwapBase-UiUrl")
        pool = cognito.UserPool.from_user_pool_id(self, "Users", Fn.import_value("ModelSwapBase-UserPoolId"))
        keys = secretsmanager.Secret.from_secret_complete_arn(
            self, "ProviderKeys", Fn.import_value("ModelSwapBase-ProviderKeysSecretArn")
        )

        # Conversation history: one item per session snapshot (strands-dynamodb-storage, pk/sk).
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
            handler="handler.handler",
            code=lambda_.Code.from_asset(str(BUILD)),
            memory_size=1024,
            timeout=Duration.seconds(60),
            log_group=function_logs,
            layers=[lambda_.LayerVersion.from_layer_version_arn(self, "Otel", OTEL_LAYER)],
            environment={
                "AGENT_PACK_DIR": "/var/task/pack",
                "SESSION_STORE": "dynamodb",
                "MEMORY_STORE": "none",
                "STATE_DYNAMODB_TABLE": table.table_name,
                "PROVIDER_KEYS_SECRET": keys.secret_arn,
                "BEDROCK_ENABLED": "true",
                "ALLOWED_ORIGIN": ui_url,
                # Traces: the documented OpenTelemetry settings for an agent on Lambda
                # https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-send-ai-agent-telemetry.html
                "AWS_LAMBDA_EXEC_WRAPPER": "/opt/otel-instrument",
                "AGENT_OBSERVABILITY_ENABLED": "true",
                "AWS_GENAI_CONTENT_EXTRACTION_OPT_OUT": "true",
                "OTEL_PYTHON_DISTRO": "aws_distro",
                "OTEL_PYTHON_CONFIGURATOR": "aws_configurator",
                # All agent-framework instrumentations on, except botocore: its AWS SDK spans carry the
                # role's temporary access key id (`aws.auth.account.access_key`), which must not be in traces.
                "OTEL_PYTHON_DISABLED_INSTRUMENTATIONS": "botocore",
                "OTEL_AWS_APPLICATION_SIGNALS_ENABLED": "false",
                "OTEL_SERVICE_NAME": "model-swap-lambda",
                # Nothing upstream samples (API Gateway sends no trace header): record every invocation.
                "OTEL_TRACES_SAMPLER": "always_on",
                "OTEL_TRACES_EXPORTER": "otlp",
                "OTEL_LOGS_EXPORTER": "none",
                "OTEL_METRICS_EXPORTER": "none",
                "OTEL_EXPORTER_OTLP_PROTOCOL": "http/protobuf",
                "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": f"https://xray.{self.region}.amazonaws.com/v1/traces",
                "OTEL_EXPORTER_OTLP_TRACES_HEADERS": f"x-aws-log-group={spans.log_group_name},x-aws-log-stream=lambda",
            },
        )
        table.grant_read_write_data(fn)
        keys.grant_read(fn)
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
                    caller=False, http_method=True, ip=True, protocol=True, request_time=True,
                    resource_path=True, response_length=True, status=True, user=False,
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
        validator = api.add_request_validator("Validator", validate_request_body=False, validate_request_parameters=True)
        integration = apigw.LambdaIntegration(fn)
        method_options = apigw.MethodOptions(
            authorizer=authorizer,
            authorization_type=apigw.AuthorizationType.COGNITO,
            # Access tokens carry this scope; ID tokens do not and are rejected.
            authorization_scopes=["aws.cognito.signin.user.admin"],
            request_validator=validator,
        )
        api.root.add_resource("invocations").add_method("POST", integration, **_opts(method_options))
        api.root.add_resource("ping").add_method("GET", integration, **_opts(method_options))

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
                        "Scoped wildcards only: the index of the sessions table, the log streams of the spans "
                        "log group, X-Ray PutTraceSegments (no resource-level permissions), and the Bedrock "
                        "foundation model in any Region a US cross-Region inference profile may route to."
                    ),
                ),
                NagPackSuppression(
                    id="AwsSolutions-IAM4",
                    reason="AWS managed policies attached by the CDK-created API Gateway CloudWatch role and Lambda log role.",
                ),
                NagPackSuppression(
                    id="AwsSolutions-APIG2",
                    reason="Request bodies are validated in the handler against docs/API.md (size, JSON, fields).",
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
                    reason="Python 3.13 is the runtime the sample targets; checked against the layer and wheels.",
                ),
            ],
        )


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


def _opts(options: apigw.MethodOptions) -> dict:
    return {
        "authorizer": options.authorizer,
        "authorization_type": options.authorization_type,
        "authorization_scopes": options.authorization_scopes,
        "request_validator": options.request_validator,
    }
