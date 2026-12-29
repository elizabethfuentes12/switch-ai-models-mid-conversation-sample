"""Record the README demo GIFs of the web UI against a running server, with real models.

    uv pip install playwright==1.66.1   # uses the installed Google Chrome (channel="chrome")
    python 02-web/demo/record_demo.py --url http://127.0.0.1:8080 --out images/demo

One GIF per mode, plus `--modes tour` (the three modes one after another and what each one gives the model),
`--modes compare` (compare.html runs one prompt on three models) and `--modes ollama` (GPT-6 Luna, then Qwen3 in
Ollama; needs a deployment with Ollama, such as the MicroVM page, with `--url` and `AGENT_TOKEN`, a Cognito access
token the page stores as if you had signed in). Each mode GIF starts with a conversation already running (one turn, not shown), then shows
two turns on two other models: the switch divider, the answer from the shared context, and the
per-model token and cost totals. Waiting for a model is sped up so each GIF stays short; typing and
the finished answer play at normal speed. GIFs follow the usual README guidance: one window, about
20 seconds, 12 fps, 960 px wide, well under 10 MB (encoded with gifski, then gifsicle -O3).
Needs ffmpeg, gifski and gifsicle on PATH. Opt-in tool, not part of the package or the tests.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

from playwright.async_api import Page, async_playwright

VIEWPORT = {"width": 1100, "height": 760}
GIF_WIDTH, FPS, WAIT_SECONDS, HOLD_SECONDS = 960, 12, 2.5, 2.5

BROKEN = "def average(amounts):\n    total = sum(amounts)\n    return total / len(amounts\n"

# One small project per mode. Every recorded turn builds on what an earlier model said or did, and
# no prompt names a skill or an MCP server: the agent picks its tools from the task.
# mode -> (warm-up turn, then the two recorded turns); each turn is (model spec, prompt)
SCENES = {
    "toolbox": [
        (
            "openai/gpt-6-luna",
            f"I'm Eli, building an invoice-stats API in Python. Is this helper OK?\n```python\n{BROKEN}```",
        ),
        ("anthropic/claude-haiku-5-5", "Fix it so an empty invoice list returns 0.0, and add a pytest test."),
        # Open weights through Amazon Bedrock: recordings never start a local Ollama.
        ("bedrock/openai.gpt-oss-120b-1:0", "Remind me in one line what was wrong with my first version."),
    ],
    "builder": [
        (
            "anthropic/claude-haiku-5-5",
            (
                "I'm Eli. I want to run this invoice helper on AWS Lambda. Review it first:\n"
                f"```python\n{BROKEN}```"
            ),
        ),
        ("openai/gpt-6.2-sol", "Now write the Lambda handler that uses the fixed function."),
        (
            "bedrock/us.amazon.nova-2-lite-v1:0",
            "Our biggest invoice batch takes 20 minutes. Will it fit in one invocation?",
        ),
    ],
    # Recorded on a deployment with Ollama (the MicroVM page): a hosted model starts, open weights finish.
    "ollama": [
        ("openai/gpt-6-luna", "I'm Eli, building an invoice-stats API in Python."),
        ("openai/gpt-6-luna", f"Is this helper OK?\n```python\n{BROKEN}```"),
        ("ollama/qwen3:4b", "In one line: what was wrong with my helper?"),
    ],
    "sdk": [
        (
            "bedrock/us.amazon.nova-2-lite-v1:0",
            (
                "I'm Eli, writing a Rust CLI that reads invoices from a CSV file. "
                "Start with a function that returns the average amount, with proper error handling."
            ),
        ),
        ("openai/gpt-6.2-sol", "Add a unit test for an empty file."),
        ("anthropic/claude-haiku-5-5", "Which crate should parse the CSV, and how does the function change?"),
    ],
}


# compare.html: one prompt that needs the pack's tool, on three low-cost models from three providers.
COMPARE_MODELS = ["openai/gpt-6-luna", "anthropic/claude-haiku-5-5", "bedrock/us.amazon.nova-2-lite-v1:0"]
COMPARE_PROMPT = "Is this valid Python? If not, what is the error?  def total(xs) return sum(xs)"


# The select shows a placeholder ("Loading the models...") until the list arrives; real options have a spec.
MODELS_LOADED = "() => [...document.querySelectorAll('#model option')].some((o) => o.value.includes('/'))"


async def new_context(browser, **kwargs):
    """A browser context; with AGENT_TOKEN set, the page starts signed in (the key client.js reads)."""
    context = await browser.new_context(**kwargs)
    token = os.environ.get("AGENT_TOKEN")
    if token:
        auth = json.dumps({"token": token})
        await context.add_init_script(
            f"if (!sessionStorage.getItem('model-swap-auth')) sessionStorage.setItem('model-swap-auth', "
            f"JSON.stringify(Object.assign({auth}, {{expires: Date.now() + 3300000}})))"
        )
    return context


async def turn(page: Page, spec: str, prompt: str, typing_ms: int) -> tuple[float, float]:
    """Pick the model, type, send; return when the answer was sent and when it finished (monotonic)."""
    await page.select_option("#model", spec)
    await page.wait_for_timeout(900)  # the frog jumps to the new provider
    if typing_ms and "\n" not in prompt:
        await page.locator("#prompt").press_sequentially(prompt, delay=typing_ms)
    else:  # Enter sends in the page, so text with newlines is filled in one step
        await page.fill("#prompt", prompt)
    await page.click("#send")
    sent = time.monotonic()
    await page.wait_for_function(
        "() => { const b = document.getElementById('send'); return !b.disabled && b.textContent === 'Send'; }",
        timeout=180_000,
    )
    return sent, time.monotonic()


async def record(url: str, mode: str, workdir: Path) -> tuple[Path, list[tuple[float, float, float]]]:
    """Run the scene; return the raw video and its segments as (start, end, speed) in video seconds."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chrome")
        context = await new_context(
            browser, viewport=VIEWPORT, record_video_dir=str(workdir), record_video_size=VIEWPORT
        )
        page = await context.new_page()
        t0 = time.monotonic()
        await page.goto(url)
        await page.wait_for_function(MODELS_LOADED, timeout=120_000)
        await page.select_option("#mode", "toolbox" if mode == "ollama" else mode)
        warm, *shown = SCENES[mode]
        await turn(page, *warm, typing_ms=0)
        segments, start = [], time.monotonic() - t0
        for spec, prompt in shown:
            sent, done = await turn(page, spec, prompt, typing_ms=28)
            sent, done = sent - t0, done - t0
            print(f"  {mode} {spec}: answered in {done - sent:.1f} s")
            segments += [(start, sent, 1.0), (sent, done, max(1.0, (done - sent) / WAIT_SECONDS))]
            await page.wait_for_timeout(HOLD_SECONDS * 1000)
            start = done
        segments.append((start, time.monotonic() - t0, 1.0))
        await context.close()
        video = Path(await page.video.path())
        await browser.close()
    return video, segments


async def record_tour(url: str, workdir: Path) -> tuple[Path, list[tuple[float, float, float]]]:
    """The three modes one after another: what the side panel lists as the model's tools and skills."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chrome")
        context = await new_context(
            browser, viewport=VIEWPORT, record_video_dir=str(workdir), record_video_size=VIEWPORT
        )
        page = await context.new_page()
        t0 = time.monotonic()
        await page.goto(url)
        await page.wait_for_function(MODELS_LOADED, timeout=120_000)
        await page.wait_for_function(
            "() => document.querySelectorAll('#tools li').length > 0", timeout=60_000
        )
        await page.wait_for_timeout(3500)  # the page opens in toolbox mode
        for mode in ("builder", "sdk"):
            # The panel still lists the previous mode's tools until the `agent` answer for this mode arrives.
            async with page.expect_response(
                lambda r, mode=mode: (
                    r.url.endswith("/invocations") and f'"mode":"{mode}"' in (r.request.post_data or "")
                ),
                timeout=60_000,
            ):
                await page.select_option("#mode", mode)
            await page.wait_for_timeout(3500)
        end = time.monotonic() - t0
        await context.close()
        video = Path(await page.video.path())
        await browser.close()
    return video, [(0.0, end, 1.0)]


async def record_compare(url: str, workdir: Path) -> tuple[Path, list[tuple[float, float, float]]]:
    """compare.html: pick three models, run one prompt on each, then scroll through the results."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chrome")
        context = await new_context(
            browser, viewport=VIEWPORT, record_video_dir=str(workdir), record_video_size=VIEWPORT
        )
        page = await context.new_page()
        t0 = time.monotonic()
        await page.goto(url.rstrip("/") + "/compare.html")
        await page.wait_for_function("() => document.querySelectorAll('#models input').length > 0")
        await page.wait_for_timeout(1200)
        for spec in COMPARE_MODELS:
            await page.check(f'#models input[value="{spec}"]')
            await page.wait_for_timeout(400)
        await page.fill("#prompts", "")
        await page.locator("#prompts").press_sequentially(COMPARE_PROMPT, delay=22)
        await page.select_option("#conc", "3")
        await page.check("#ack")
        await page.wait_for_timeout(1500)  # the call count and the cost warning
        await page.click("#run")
        sent = time.monotonic() - t0
        await page.wait_for_selector("#results:not([hidden])", timeout=300_000)
        done = time.monotonic() - t0
        print(f"  compare: {len(COMPARE_MODELS)} calls in {done - sent:.1f} s")
        await page.wait_for_timeout(3500)  # the summary table
        for selector in ("#chart-latency", "#detail"):
            await page.locator(selector).scroll_into_view_if_needed()
            await page.wait_for_timeout(3000)
        await page.locator("#detail details").first.click()  # one answer with its tool call
        await page.wait_for_timeout(3500)
        end = time.monotonic() - t0
        await context.close()
        video = Path(await page.video.path())
        await browser.close()
    return video, [(0.0, sent, 1.0), (sent, done, max(1.0, (done - sent) / WAIT_SECONDS)), (done, end, 1.0)]


def to_gif(video: Path, segments: list[tuple[float, float, float]], out: Path) -> None:
    n = len(segments)
    split = f"[0:v]split={n}" + "".join(f"[s{i}]" for i in range(n))  # one input copy per segment
    parts = [
        f"[s{i}]trim=start={a:.2f}:end={b:.2f},setpts=(PTS-STARTPTS)/{s:.3f}[v{i}]"
        for i, (a, b, s) in enumerate(segments)
    ]
    concat = "".join(f"[v{i}]" for i in range(n))
    graph = (
        ";".join([split, *parts])
        + f";{concat}concat=n={len(segments)}:v=1:a=0,fps={FPS},scale={GIF_WIDTH}:-2:flags=lanczos[o]"
    )
    with tempfile.TemporaryDirectory() as tmp:  # the intermediate mp4 is not written to the repo
        mp4 = Path(tmp) / "demo.mp4"
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-filter_complex", graph, "-map", "[o]",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", str(mp4)],
            check=True,
        )  # fmt: skip
        subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(mp4), f"{tmp}/f%04d.png"], check=True)
        pngs = sorted(Path(tmp).glob("f*.png"))
        subprocess.run(
            ["gifski", "--fps", str(FPS), "--quality", "90", "-o", str(out), *map(str, pngs)], check=True
        )
    subprocess.run(["gifsicle", "-O3", "--batch", str(out)], check=True)


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--out", default="images/demo")
    parser.add_argument("--modes", default="toolbox,builder,sdk")
    args = parser.parse_args()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    for mode in args.modes.split(","):
        with tempfile.TemporaryDirectory() as work:
            if mode == "tour":  # --modes tour: the side panel in each mode, no model call
                video, segments = await record_tour(args.url, Path(work))
            elif mode == "compare":
                video, segments = await record_compare(args.url, Path(work))
            else:
                video, segments = await record(args.url, mode, Path(work))
            gif = out_dir / f"demo-{mode}.gif"
            to_gif(video, segments, gif)
        print(f"{gif}: {gif.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    asyncio.run(main())
