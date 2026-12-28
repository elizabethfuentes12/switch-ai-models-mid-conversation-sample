"""Search a stack's CloudWatch log groups for credentials. Prints counts only, never the values.

    AWS_PROFILE=<profile> .venv/bin/python scripts/check-logs.py [--since-minutes N] <log-group> [...]

Looks for: the provider keys stored in Secrets Manager, the gateway's Cognito client secret (when ModelSwapGateway is deployed), any other key shape (sk-..., AKIA/ASIA...),
a Cognito JWT (eyJ...) and the Authorization header text. Exits 1 on any hit.
"""

import json
import re
import sys
import time

import boto3
from _stack import REGION, outputs

logs = boto3.client("logs", region_name=REGION)
keys = json.loads(
    boto3.client("secretsmanager", region_name=REGION).get_secret_value(
        SecretId=outputs("ModelSwapBase")["ProviderKeysSecretArn"]
    )["SecretString"]
)
literal = [v for v in keys.values() if len(v) >= 8]
try:
    gateway = json.loads(
        boto3.client("secretsmanager", region_name=REGION).get_secret_value(
            SecretId=outputs("ModelSwapGateway")["ClientSecretArn"]
        )["SecretString"]
    )
    literal.append(gateway["client_secret"])
except Exception as error:  # noqa: BLE001 - the gateway stack is optional here
    print(f"gateway client secret not checked ({type(error).__name__})")
shapes = {
    "key shape": re.compile(r"sk-[A-Za-z0-9_\-]{16,}|(?:AKIA|ASIA)[0-9A-Z]{16}"),
    "jwt": re.compile(r"eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,}\."),
    "bearer": re.compile(r"[Bb]earer\s+[A-Za-z0-9._\-]{20,}"),
}
args = sys.argv[1:]
start = None
if args and args[0] == "--since-minutes":
    start = int((time.time() - float(args[1]) * 60) * 1000)
    args = args[2:]
hits = 0
total = 0
for group in args:
    token = None
    while True:
        kwargs = {"logGroupName": group, "limit": 5000}
        if start:
            kwargs["startTime"] = start
        if token:
            kwargs["nextToken"] = token
        page = logs.filter_log_events(**kwargs)
        for event in page["events"]:
            total += 1
            msg = event["message"]
            if any(v in msg for v in literal):
                hits += 1
                print(f"HIT provider key literal in {group}")
            for name, rx in shapes.items():
                if rx.search(msg):
                    hits += 1
                    print(f"HIT {name} in {group}")
        token = page.get("nextToken")
        if not token:
            break
print(f"scanned {total} log events in {len(args)} log group(s): {hits} hits")
sys.exit(1 if hits else 0)
