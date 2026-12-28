import os

import aws_cdk as cdk
from cdk_nag import AwsSolutionsChecks
from gateway_stack import GatewayStack

app = cdk.App()
GatewayStack(
    app,
    "ModelSwapGateway",
    env=cdk.Environment(account=os.environ.get("CDK_DEFAULT_ACCOUNT"), region="us-east-1"),
)
cdk.Aspects.of(app).add(AwsSolutionsChecks(verbose=True))
app.synth()
