import os

import aws_cdk as cdk
from agentcore_stack import BUILD, AgentCoreStack
from cdk_nag import AwsSolutionsChecks

if not (BUILD / "entrypoint.py").exists():
    raise SystemExit("run `bash 04-aws/scripts/build-lambda-zip.sh --agentcore` first")

app = cdk.App()
AgentCoreStack(
    app,
    "ModelSwapAgentCore",
    env=cdk.Environment(account=os.environ.get("CDK_DEFAULT_ACCOUNT"), region="us-east-1"),
)
cdk.Aspects.of(app).add(AwsSolutionsChecks(verbose=True))
app.synth()
