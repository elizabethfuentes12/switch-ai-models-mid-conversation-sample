"""Store the provider API keys from this shell's environment in Secrets Manager.

    AWS_PROFILE=<profile> OPENAI_API_KEY=... ANTHROPIC_API_KEY=... .venv/bin/python scripts/set-provider-keys.py

Reads OPENAI_API_KEY and ANTHROPIC_API_KEY from the environment and writes them to the secret that
ModelSwapBase created. The values are never printed, logged or placed in CDK or CloudFormation.
"""

import json
import os
import sys

import boto3
from _stack import REGION, outputs

NAMES = ("OPENAI_API_KEY", "ANTHROPIC_API_KEY")
missing = [n for n in NAMES if not os.environ.get(n)]
if missing:
    sys.exit(f"set these in the environment first: {', '.join(missing)}")

arn = outputs("ModelSwapBase")["ProviderKeysSecretArn"]
boto3.client("secretsmanager", region_name=REGION).put_secret_value(
    SecretId=arn, SecretString=json.dumps({n: os.environ[n] for n in NAMES})
)
print(f"stored {', '.join(NAMES)} (values not shown)")
