"""Read the outputs of a deployed ModelSwap stack. Shared by the scripts in this folder."""

import boto3

REGION = "us-east-1"


def outputs(stack: str) -> dict[str, str]:
    """Output values keyed without the ``Out`` prefix, e.g. ``UserPoolId``."""
    cfn = boto3.client("cloudformation", region_name=REGION)
    items = cfn.describe_stacks(StackName=stack)["Stacks"][0].get("Outputs", [])
    return {o["OutputKey"].removeprefix("Out"): o["OutputValue"] for o in items}
