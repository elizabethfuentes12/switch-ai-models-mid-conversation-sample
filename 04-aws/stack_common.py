"""Pieces both compute stacks (02-lambda, 03-agentcore) use, so they stay identical."""

import json
from pathlib import Path

from aws_cdk import RemovalPolicy, Stack
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_iam as iam
from aws_cdk import aws_secretsmanager as secretsmanager

REPO = Path(__file__).resolve().parents[1]
MODELS = json.loads((REPO / "01-agent" / "model_swap" / "models.json").read_text())

# The chat model that also extracts long-term memory (MEMORY_EXTRACTOR_MODEL): the default one.
DEFAULT_MODEL = MODELS["default"]

# The only DynamoDB calls strands-dynamodb-storage makes (dynamodb_storage.py: get_item, put_item, update_item,
# delete_item, query), so the roles get these and not grant_read_write_data (Scan, Batch*, stream actions).
SESSIONS_TABLE_ACTIONS = [
    "dynamodb:GetItem",
    "dynamodb:PutItem",
    "dynamodb:UpdateItem",
    "dynamodb:DeleteItem",
    "dynamodb:Query",
]


# Conversations and long-term memory expire this long after their last write (STATE_TTL_DAYS).
STATE_TTL_DAYS = "30"


def sessions_table(scope) -> dynamodb.Table:
    """The table strands-dynamodb-storage needs: string ``pk`` and ``sk``, TTL on ``expireAt``
    (https://github.com/aws/strands-dynamodb-storage#provisioning-and-permissions)."""
    return dynamodb.Table(
        scope,
        "Sessions",
        partition_key=dynamodb.Attribute(name="pk", type=dynamodb.AttributeType.STRING),
        sort_key=dynamodb.Attribute(name="sk", type=dynamodb.AttributeType.STRING),
        billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
        time_to_live_attribute="expireAt",
        point_in_time_recovery_specification=dynamodb.PointInTimeRecoverySpecification(
            point_in_time_recovery_enabled=True
        ),
        removal_policy=RemovalPolicy.DESTROY,
    )


def sessions_access(table: dynamodb.ITable) -> iam.PolicyStatement:
    return iam.PolicyStatement(actions=SESSIONS_TABLE_ACTIONS, resources=[table.table_arn])


def keys_access(keys: secretsmanager.ISecret) -> iam.PolicyStatement:
    """Read the provider keys secret (get_secret_value only)."""
    return iam.PolicyStatement(actions=["secretsmanager:GetSecretValue"], resources=[keys.secret_arn])


def bedrock_resources(stack: Stack) -> list[str]:
    """ARNs of the Bedrock models in models.json (and nothing else)."""
    arns: list[str] = []
    for item in MODELS["models"]:
        provider, _, model = item["spec"].partition("/")
        if provider != "bedrock":
            continue
        if model.startswith("us."):  # cross-Region inference profile: the profile and its models
            arns.append(f"arn:aws:bedrock:{stack.region}:{stack.account}:inference-profile/{model}")
            arns.append(f"arn:aws:bedrock:*::foundation-model/{model.removeprefix('us.')}")
        else:
            arns.append(f"arn:aws:bedrock:{stack.region}::foundation-model/{model}")
    return arns
