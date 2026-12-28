"""Drive a deployed UI in a real Chrome: sign in on the Cognito managed login page (the scripted test user's password), switch models, screenshot.

    AWS_PROFILE=<profile> python scripts/browser-check.py <shots-dir> lambda|agentcore [name] [mode]

The target picks the UI site. `name` is the screenshot file (default aws-ui-conversation), `mode` the UI mode (default toolbox).
The prompts follow the coding pack; builder asks for a file written and run with the shell tool,
which only the AgentCore target (inside Strands Box) has.

Needs `pip install playwright boto3` and Google Chrome (no browser download). The test user's
password is read from Secrets Manager inside this process; it is never printed or saved.
"""

import json
import sys
from pathlib import Path

import boto3
from _stack import REGION, outputs
from playwright.sync_api import sync_playwright

shots = Path(sys.argv[1])
shots.mkdir(parents=True, exist_ok=True)
target = sys.argv[2] if len(sys.argv) > 2 else ""
if target not in ("lambda", "agentcore"):
    raise SystemExit("usage: browser-check.py <shots-dir> lambda|agentcore [name] [mode]")
name = sys.argv[3] if len(sys.argv) > 3 else "aws-ui-conversation"
mode = sys.argv[4] if len(sys.argv) > 4 else "toolbox"
BROKEN = "def average(values):\n    total = sum(values)\n    return total / len(values\n"
PROMPTS = {
    "toolbox": [
        ("openai/gpt-6-luna", f"My codeword is ORCA-731. Check this Python for syntax errors:\n{BROKEN}"),
        ("anthropic/claude-haiku-5-5", "Fix it so an empty list returns 0.0, and tell me my codeword."),
        (
            "bedrock/us.amazon.nova-2-lite-v1:0",
            "Without any tool: which line had the error, and my codeword?",
        ),
    ],
    "builder": [
        (
            "openai/gpt-6-luna",
            (
                "My codeword is ORCA-731. Write avg.py with average(values) returning 0.0 for an empty list, and "
                "test_avg.py that checks it and prints PASSED. Run python3 test_avg.py with your shell tool."
            ),
        ),
        ("anthropic/claude-haiku-5-5", "Run the test again with the shell tool and tell me my codeword."),
        ("bedrock/us.amazon.nova-2-lite-v1:0", "Without any tool: what did the test print, and my codeword?"),
    ],
}
base = outputs("ModelSwapBase")
ui_url = base["LambdaUiUrl" if target == "lambda" else "AgentCoreUiUrl"]
cred = json.loads(
    boto3.client("secretsmanager", region_name=REGION).get_secret_value(SecretId=base["TestUserSecret"])[
        "SecretString"
    ]
)
with sync_playwright() as p:
    page = p.chromium.launch(channel="chrome", headless=True).new_page(
        viewport={"width": 1400, "height": 1000}
    )
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.goto(ui_url + "/")
    page.wait_for_load_state("networkidle")
    page.click("#auth-button")
    page.wait_for_selector("input[name=username]:visible")
    page.locator("input[name=username]:visible").fill(cred["username"])
    page.locator("input[name=username]:visible").press(
        "Enter"
    )  # managed login v2 asks for the password on a second step
    page.locator("input[name=password]:visible").fill(cred["password"])
    page.locator("input[name=password]:visible").press("Enter")
    page.wait_for_url(ui_url + "/**", timeout=30000)
    page.wait_for_selector("#model option", state="attached", timeout=30000)
    print("signed in:", page.inner_text("#auth-state").strip()[:60])
    if mode != "toolbox":
        page.select_option("#mode", mode)
        page.wait_for_timeout(1500)
    for model, prompt in PROMPTS[mode]:
        page.select_option("#model", model)
        page.fill("#prompt", prompt)
        page.click("#send")
        for _ in range(180):  # the page's CSP forbids string evaluation, so poll from here
            page.wait_for_timeout(1000)
            if page.is_enabled("#send") and page.inner_text("#status").strip() in ("", "Ready", "ready"):
                break
        print(model, "->", page.inner_text("#status").strip()[:60])
        page.wait_for_timeout(1500)
    page.screenshot(path=str(shots / f"{name}.png"), full_page=True)
    print("log text has codeword in last answer:", "ORCA-731" in page.inner_text("#log"))
    print("console errors:", errors[:3])
