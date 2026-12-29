"""Print a Cognito access token for the test user (valid 1 hour).

    export AGENT_TOKEN=$(AWS_PROFILE=<profile> .venv/bin/python scripts/get-token.py)

It signs in with the password stored in Secrets Manager (see create-test-user.py) through AdminInitiateAuth,
so it needs IAM credentials of the account (cognito-idp:AdminInitiateAuth); the CLI client has no other flow.
The token is the only thing printed, so it can be captured in a shell variable and passed as `Authorization: Bearer`.
"""

import json

import boto3
from _stack import REGION, outputs

base = outputs("ModelSwapBase")
secret = json.loads(
    boto3.client("secretsmanager", region_name=REGION).get_secret_value(SecretId=base["TestUserSecret"])[
        "SecretString"
    ]
)
auth = boto3.client("cognito-idp", region_name=REGION).admin_initiate_auth(
    UserPoolId=base["UserPoolId"],
    ClientId=base["CliClientId"],
    AuthFlow="ADMIN_USER_PASSWORD_AUTH",
    AuthParameters={"USERNAME": secret["username"], "PASSWORD": secret["password"]},
)
print(auth["AuthenticationResult"]["AccessToken"])
