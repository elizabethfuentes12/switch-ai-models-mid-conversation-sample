import os

import aws_cdk as cdk
from cdk_nag import AwsSolutionsChecks
from lambda_stack import BUILD, LambdaStack

if not (BUILD / "handler.py").exists():
    raise SystemExit("run `bash 04-aws/scripts/build-lambda-zip.sh` first")

app = cdk.App()
LambdaStack(
    app,
    "ModelSwapLambda",
    env=cdk.Environment(account=os.environ.get("CDK_DEFAULT_ACCOUNT"), region="us-east-1"),
)
cdk.Aspects.of(app).add(AwsSolutionsChecks(verbose=True))
app.synth()
