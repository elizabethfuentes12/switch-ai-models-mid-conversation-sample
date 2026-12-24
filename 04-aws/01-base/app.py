import os

import aws_cdk as cdk
from base_stack import BaseStack
from cdk_nag import AwsSolutionsChecks

app = cdk.App()
BaseStack(
    app,
    "ModelSwapBase",
    env=cdk.Environment(account=os.environ.get("CDK_DEFAULT_ACCOUNT"), region="us-east-1"),
)
cdk.Aspects.of(app).add(AwsSolutionsChecks(verbose=True))
app.synth()
