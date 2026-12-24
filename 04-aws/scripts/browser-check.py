"""Drive the deployed UI in a real Chrome: sign in on the Cognito hosted page, switch models, screenshot.

    AWS_PROFILE=<profile> python scripts/browser-check.py <shots-dir>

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
base = outputs("ModelSwapBase")
cred = json.loads(
    boto3.client("secretsmanager", region_name=REGION).get_secret_value(SecretId=base["TestUserSecret"])[
        "SecretString"
    ]
)
with sync_playwright() as p:
    page = p.chromium.launch(channel="chrome", headless=True).new_page(viewport={"width": 1400, "height": 1000})
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.goto(base["UiUrl"] + "/")
    page.wait_for_load_state("networkidle")
    page.click("#auth-button")
    page.wait_for_selector("input[name=username]:visible")
    page.locator("input[name=username]:visible").fill(cred["username"])
    page.locator("input[name=password]:visible").fill(cred["password"])
    page.locator("input[name=password]:visible").press("Enter")
    page.wait_for_url(base["UiUrl"] + "/**", timeout=30000)
    page.wait_for_selector("#model option", state="attached", timeout=30000)
    print("signed in:", page.inner_text("#auth-state").strip()[:60])
    for model, prompt in (
        ("openai/gpt-6-luna", "My name is Eli and my codeword is ORCA-731. Weather in Lisbon in June? Use your tools."),
        ("anthropic/claude-haiku-5-5", "Convert 200 USD to EUR, and tell me my codeword."),
        ("bedrock/us.amazon.nova-2-lite-v1:0", "Without any tool: what is my codeword and the Lisbon June high?"),
    ):
        page.select_option("#model", model)
        page.fill("#prompt", prompt)
        page.click("#send")
        for _ in range(90):  # the page's CSP forbids string evaluation, so poll from here
            page.wait_for_timeout(1000)
            if page.is_enabled("#send") and page.inner_text("#status").strip() in ("", "Ready", "ready"):
                break
        print(model, "->", page.inner_text("#status").strip()[:60])
        page.wait_for_timeout(1500)
    page.screenshot(path=str(shots / "aws-ui-conversation.png"), full_page=True)
    print("log text has codeword in last answer:", "ORCA-731" in page.inner_text("#log"))
    print("console errors:", errors[:3])
