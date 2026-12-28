"""Build the architecture diagrams of every app as draw.io files and export them to PNG.

    python3 images/diagrams.py            # writes <app>/images/architecture.drawio and .png

AWS services use the official AWS4 icons of draw.io (shape=mxgraph.aws4.resourceIcon). Other products use
their logos from images/logos/ (Simple Icons, CC0; OpenAI from @lobehub/icons, MIT; the Strands frog from
strandsagents.com, Apache-2.0), embedded in each file so a diagram opens without network access.
Export needs the draw.io desktop app (DRAWIO, default /Applications/draw.io.app/Contents/MacOS/draw.io).
"""

from __future__ import annotations

import base64
import os
import subprocess
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
LOGOS = ROOT / "images" / "logos"
DRAWIO = os.environ.get("DRAWIO", "/Applications/draw.io.app/Contents/MacOS/draw.io")

# AWS4 category colours (draw.io AWS template).
COMPUTE, AI, INTEGRATION, DATABASE, STORAGE, SECURITY, NETWORK, MANAGEMENT = (
    "#ED7100",
    "#01A88D",
    "#E7157B",
    "#C925D1",
    "#7AA116",
    "#DD344C",
    "#8C4FFF",
    "#E7157B",
)
# One colour per kind of flow (legend in every diagram).
REQUEST, MODEL, STATE, AUTH, KEYS, LOGS, TOOLS = (
    "#009900",
    "#FF8000",
    "#0066CC",
    "#8C4FFF",
    "#DD344C",
    "#545B64",
    "#00A4A6",
)

ICON = (
    "sketch=0;outlineConnect=0;fontColor=#232F3E;fillColor={color};strokeColor=#ffffff;dashed=0;"
    "verticalLabelPosition=bottom;verticalAlign=top;align=center;html=1;fontSize=12;fontStyle=0;aspect=fixed;"
    "shape=mxgraph.aws4.resourceIcon;resIcon=mxgraph.aws4.{icon};"
)
USER = (
    "sketch=0;outlineConnect=0;fontColor=#232F3E;gradientColor=none;fillColor=#232F3D;strokeColor=none;"
    "dashed=0;verticalLabelPosition=bottom;verticalAlign=top;align=center;html=1;fontSize=12;fontStyle=0;"
    "aspect=fixed;pointerEvents=1;shape=mxgraph.aws4.user;"
)
IMAGE = (
    "shape=image;verticalLabelPosition=bottom;verticalAlign=top;align=center;html=1;fontSize=12;"
    "fontColor=#232F3E;aspect=fixed;imageAspect=0;image={uri};"
)
GROUP = (
    "rounded=1;whiteSpace=wrap;html=1;fillColor=none;strokeColor={color};strokeWidth=2;dashed=1;fontSize=13;"
    "fontStyle=1;fontColor={color};verticalAlign=top;align=left;spacingLeft=10;spacingTop=4;arcSize=4;"
)
REGION = (
    "points=[[0,0],[0.25,0],[0.5,0],[0.75,0],[1,0],[1,0.25],[1,0.5],[1,0.75],[1,1],[0.75,1],[0.5,1],[0.25,1],"
    "[0,1],[0,0.75],[0,0.5],[0,0.25]];outlineConnect=0;gradientColor=none;html=1;whiteSpace=wrap;fontSize=12;"
    "fontStyle=0;container=0;pointerEvents=0;collapsible=0;recursiveResize=0;shape=mxgraph.aws4.group;"
    "grIcon=mxgraph.aws4.group_aws_cloud_alt;strokeColor=#232F3E;fillColor=none;verticalAlign=top;align=left;"
    "spacingLeft=30;fontColor=#232F3E;dashed=0;"
)
BOX = (
    "rounded=1;whiteSpace=wrap;html=1;fillColor=#F5F7FA;strokeColor=#545B64;fontColor=#232F3E;fontSize=12;"
    "align=center;verticalAlign=middle;arcSize=8;"
)
EDGE = (
    "edgeStyle=orthogonalEdgeStyle;rounded=0;orthogonalLoop=1;jettySize=auto;html=1;flowAnimation=1;"
    "strokeWidth=2;strokeColor={color};endArrow=open;endFill=0;{extra}"
)
TEXT = "text;html=1;strokeColor=none;fillColor=#ffffff;align=center;verticalAlign=middle;fontSize=11;fontColor=#545B64;"


def logo(name: str) -> str:
    data = base64.b64encode((LOGOS / f"{name}.svg").read_bytes()).decode()
    return f"data:image/svg+xml,{data}"


class Diagram:
    def __init__(self, name: str) -> None:
        self.name, self.cells, self._n = name, [], 0

    def _id(self) -> str:
        self._n += 1
        return f"c{self._n}"

    def _vertex(self, value: str, style: str, x: float, y: float, w: float, h: float) -> str:
        cid = self._id()
        self.cells.append(
            f'<mxCell id="{cid}" value="{escape(value, {chr(34): "&quot;"})}" style="{style}" vertex="1" parent="1">'
            f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>'
        )
        return cid

    def aws(self, label: str, icon: str, color: str, x: float, y: float, label_pos: str = "") -> str:
        # label_pos "right" or "top" moves the label so an edge can leave that side of the icon.
        extra = {
            "right": "labelPosition=right;verticalLabelPosition=middle;align=left;verticalAlign=middle;",
            "top": "verticalLabelPosition=top;verticalAlign=bottom;",
            "topleft": "labelPosition=left;verticalLabelPosition=top;align=right;verticalAlign=bottom;",
        }.get(label_pos, "")
        return self._vertex(label, ICON.format(color=color, icon=icon) + extra, x, y, 60, 60)

    def brand(self, label: str, name: str, x: float, y: float, size: float = 60) -> str:
        return self._vertex(label, IMAGE.format(uri=logo(name)), x, y, size, size)

    def user(self, label: str, x: float, y: float) -> str:
        return self._vertex(label, USER, x, y, 60, 60)

    def group(
        self, label: str, color: str, x: float, y: float, w: float, h: float, bottom: bool = False
    ) -> str:
        style = GROUP.format(color=color) + (
            "verticalAlign=bottom;spacingBottom=6;align=right;spacingRight=12;" if bottom else ""
        )
        return self._vertex(label, style, x, y, w, h)

    def region(self, label: str, x: float, y: float, w: float, h: float) -> str:
        return self._vertex(label, REGION, x, y, w, h)

    def box(self, label: str, x: float, y: float, w: float, h: float) -> str:
        return self._vertex(label, BOX, x, y, w, h)

    def note(self, label: str, x: float, y: float, w: float = 150, h: float = 20) -> str:
        return self._vertex(label, TEXT, x, y, w, h)

    def edge(
        self,
        a: str,
        b: str,
        color: str,
        points: list[tuple[float, float]] | None = None,
        both: bool = False,
        exit_: str = "",
        entry: str = "",
    ) -> None:
        extra = ("startArrow=open;startFill=0;" if both else "") + exit_ + entry
        pts = "".join(f'<mxPoint x="{x}" y="{y}"/>' for x, y in points or [])
        geo = f'<mxGeometry relative="1" as="geometry"><Array as="points">{pts}</Array></mxGeometry>'
        self.cells.append(
            f'<mxCell id="{self._id()}" style="{EDGE.format(color=color, extra=extra)}" edge="1" parent="1" '
            f'source="{a}" target="{b}">{geo}</mxCell>'
        )

    def legend(self, x: float, y: float, items: list[tuple[str, str]], title: bool = True) -> None:
        if title:
            self._vertex(
                "Flows",
                "text;html=1;strokeColor=none;fillColor=none;fontSize=13;fontStyle=1;align=left;",
                x,
                y,
                60,
                20,
            )
        for i, (color, label) in enumerate(items):
            lx = x + 70 + i * 190
            self.cells.append(
                f'<mxCell id="{self._id()}" style="{EDGE.format(color=color, extra="endArrow=none;")}" edge="1" '
                f'parent="1"><mxGeometry relative="1" as="geometry"><mxPoint x="{lx}" y="{y + 10}" as="sourcePoint"/>'
                f'<mxPoint x="{lx + 40}" y="{y + 10}" as="targetPoint"/></mxGeometry></mxCell>'
            )
            self._vertex(
                label,
                "text;html=1;strokeColor=none;fillColor=none;fontSize=12;align=left;",
                lx + 46,
                y,
                140,
                20,
            )

    def write(self, folder: Path, name: str = "architecture") -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{name}.drawio"
        body = "".join(self.cells)
        path.write_text(
            f'<mxfile host="app.diagrams.net"><diagram name="{escape(self.name)}" id="{self.name}">'
            '<mxGraphModel grid="0" page="0" math="0" shadow="0"><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
            f"{body}</root></mxGraphModel></diagram></mxfile>\n"
        )
        png = path.with_suffix(".png")
        subprocess.run(
            [
                DRAWIO,
                "--export",
                "--format",
                "png",
                "--scale",
                "2",
                "--border",
                "16",
                "--output",
                str(png),
                str(path),
            ],
            check=True,
            capture_output=True,
        )
        return png


LEGEND = [
    (REQUEST, "Request and answer"),
    (MODEL, "Model call"),
    (STATE, "Conversation and state"),
    (AUTH, "Sign-in"),
    (KEYS, "Provider keys"),
    (LOGS, "Logs and traces"),
    (TOOLS, "Tool call (MCP)"),
]


def overview() -> Diagram:
    """The thesis: one agent, four hosts, four model providers, one conversation."""
    d = Diagram("overview")
    rows = [60, 200, 340, 480]  # icon tops; centres at +30, labels below
    you = d.user("You<div>(browser or script)</div>", 0, 300)
    # Open source first: one FastAPI app, run directly on a laptop or as a container image with Ollama.
    d.group("Open source", "#7AA116", 170, 10, 270, 250)
    d.group("AWS (AWS CDK)", "#147EBA", 170, 290, 270, 320)
    hosts = [
        d.brand(
            "FastAPI server (03-open-source)<div>on your laptop, or in a container</div><div>image with Ollama on any platform</div><div>(here: AWS Lambda MicroVMs)</div>",
            "fastapi",
            275,
            70,
        ),
        d.aws("AWS Lambda<div>behind Amazon API Gateway</div>", "lambda", COMPUTE, 275, 340),
        d.aws(
            "Amazon Bedrock AgentCore<div>Runtime + Strands Box</div>",
            "bedrock_agentcore",
            AI,
            275,
            480,
        ),
    ]
    box = d.box("", 500, 10, 260, 600)
    d.brand(
        "One Strands Agents harness agent<div>(01-agent)</div><div>ModelRouter: you pick the</div><div>model on every turn</div>",
        "strands",
        600,
        210,
        60,
    )
    d.group("Model providers", "#FF8000", 820, 10, 300, 700)
    models = [
        d.brand("OpenAI", "openai", 940, rows[0]),
        d.brand("Anthropic", "anthropic", 940, rows[1]),
        d.aws("Amazon Bedrock<div>Nova, gpt-oss-120b</div>", "bedrock", AI, 940, rows[2]),
        d.brand("Ollama<div>open weights you host</div>", "ollama", 940, rows[3]),
    ]
    # Any other provider LiteLLM supports, one allowlist line each (registry.py, _litellm).
    more = d.brand("", "googlegemini", 915, 615, 40)
    d.brand("", "mistralai", 975, 615, 40)
    d.note("Gemini, Mistral and more<div>through LiteLLM</div>", 880, 662, 180, 36)
    store = d.box(
        "The conversation, per user<div>in-process memory, a file, or Amazon DynamoDB</div>",
        495,
        670,
        270,
        50,
    )
    host_rows = [70, 340, 480]
    for h, y in zip(hosts, host_rows):
        d.edge(you, h, REQUEST, both=True, points=[(150, 330), (150, y + 30)], entry="entryX=0;entryY=0.5;")
        d.edge(
            h,
            box,
            REQUEST,
            both=True,
            exit_="exitX=1;exitY=0.5;",
            entry=f"entryX=0;entryY={(y + 30 - 10) / 600:.4f};",
        )
    for m, y in zip(models, rows):
        d.edge(box, m, MODEL, exit_=f"exitX=1;exitY={(y + 30 - 10) / 600:.4f};", entry="entryX=0;entryY=0.5;")
    d.edge(
        box,
        more,
        MODEL,
        exit_="exitX=1;exitY=0.95;",
        entry="entryX=0;entryY=0.5;",
        points=[(790, 580), (790, 635)],
    )
    d.edge(box, store, STATE, both=True, exit_="exitX=0.5;exitY=1;", entry="entryX=0.5;entryY=0;")
    tools = d.box(
        "Tools: the pack on a laptop, or a gateway<div>in a deployment (agentgateway / AgentCore Gateway)</div>",
        100,
        650,
        340,
        56,
    )
    d.edge(
        box,
        tools,
        TOOLS,
        both=True,
        exit_="exitX=0;exitY=0.98;",
        entry="entryX=1;entryY=0.5;",
        points=[(470, 598), (470, 678)],
    )
    mcp = d.brand(
        "MCP servers of the pack<div>AWS Knowledge, DeepWiki, Context7</div>",
        "modelcontextprotocol",
        150,
        780,
        50,
    )
    ptool = d.brand("The pack's @tool<div>functions</div>", "python", 365, 780, 50)
    d.edge(
        tools,
        mcp,
        TOOLS,
        both=True,
        exit_=f"exitX={(175 - 100) / 340:.4f};exitY=1;",
        entry="entryX=0.5;entryY=0;",
    )
    d.edge(
        tools,
        ptool,
        TOOLS,
        both=True,
        exit_=f"exitX={(390 - 100) / 340:.4f};exitY=1;",
        entry="entryX=0.5;entryY=0;",
    )
    d.legend(100, 900, [LEGEND[0], LEGEND[1], LEGEND[2], LEGEND[6]])
    return d


def agent() -> Diagram:
    """Inside 01-agent: adapter -> api.handle -> run_turn -> the agent of the mode -> router -> provider."""
    d = Diagram("agent")
    ad = d.box("Adapter<div>FastAPI, Lambda handler</div><div>or AgentCore entrypoint</div>", 0, 190, 160, 80)
    api = d.box("api.handle(body, user_id)<div>the request contract</div>", 210, 195, 180, 70)
    run = d.box(
        "runner.run_turn<div>input checks, limits, deadline,</div><div>redaction, wire events</div>",
        440,
        185,
        200,
        90,
    )
    cache = d.box("Agent cache<div>one agent per (user, session)</div>", 460, 330, 160, 50)
    ag = d.group("The agent of the chosen mode", "#006E34", 690, 40, 300, 480)
    d.brand("", "strands", 810, 75, 60)
    rt = d.box(
        "ModelRouter + UserChoice<div>serves invocation_state[&quot;model_spec&quot;]</div>",
        710,
        170,
        260,
        60,
    )
    d.note("The pack (packs/&lt;name&gt;/)", 760, 260, 160)
    d.brand("@tool<div>functions</div>", "python", 720, 295, 44)
    d.brand("Skills<div>SKILL.md</div>", "markdown", 818, 295, 44)
    d.brand("MCP servers<div>mcp.json</div><div>or a gateway</div>", "modelcontextprotocol", 916, 295, 44)
    d.box(
        "toolbox: harness + tools + MCP<div>builder: harness + skills + MCP</div><div>sdk: strands.Agent + tools + MCP</div>",
        710,
        410,
        260,
        64,
    )
    d.group("Candidates from the allowlist (models.json)", "#FF8000", 1030, 40, 300, 480)
    rows = [85, 170, 255, 340, 430]
    cands = [
        d.brand("OpenAIResponsesModel", "openai", 1150, rows[0]),
        d.brand("AnthropicModel", "anthropic", 1150, rows[1]),
        d.aws("BedrockModel", "bedrock", AI, 1150, rows[2]),
        d.brand("OllamaModel (num_ctx 16384)", "ollama", 1150, rows[3]),
        d.box("LiteLLMModel<div>Gemini, Mistral and more</div>", 1080, rows[4] + 5, 200, 50),
    ]
    st = d.box(
        "Session manager + storage<div>sessions/&lt;user&gt;/ and memory user-&lt;user&gt;</div><div>SESSION_STORE: memory (default), file, dynamodb</div>",
        680,
        580,
        320,
        64,
    )
    ot = d.brand("Spans per model call<div>OpenTelemetry (OTLP)</div>", "opentelemetry", 1150, 590, 50)
    d.edge(ad, api, REQUEST, both=True)
    d.edge(api, run, REQUEST, both=True)
    d.edge(run, cache, REQUEST, exit_="exitX=0.5;exitY=1;", entry="entryX=0.5;entryY=0;")
    d.edge(cache, ag, REQUEST, exit_="exitX=1;exitY=0.5;", entry="entryX=0;entryY=0.6875;")
    for c, y in zip(cands, rows):
        d.edge(
            rt,
            c,
            MODEL,
            points=[(1060, 200), (1060, y + 30)],
            exit_="exitX=1;exitY=0.5;",
            entry="entryX=0;entryY=0.5;",
        )
    d.edge(ag, st, STATE, both=True, exit_="exitX=0.5;exitY=1;", entry="entryX=0.5;entryY=0;")
    d.edge(
        ag,
        ot,
        LOGS,
        exit_="exitX=1;exitY=0.95;",
        entry="entryX=0;entryY=0.5;",
        points=[(1010, 496), (1010, 615)],
    )
    d.legend(0, 680, [LEGEND[0], LEGEND[1], LEGEND[2], LEGEND[5]])
    return d


def web() -> Diagram:
    """02-web: the page, the site that serves it, email-code sign-in and the back ends it can call."""
    d = Diagram("web")
    u = d.brand(
        "The page in your browser<div>HTML, CSS, JavaScript</div><div>(no build step)</div>",
        "javascript",
        0,
        170,
        60,
    )
    lap = d.brand("Laptop: FastAPI serves<div>the page and the agent,</div><div>no sign-in</div>", "fastapi", 0, 470, 60)
    d.region("AWS Cloud", 110, 0, 860, 640)
    cf = d.aws("Amazon CloudFront<div>the deployment's own site</div><div>(one per option on AWS)</div>", "cloudfront", NETWORK, 220, 60)
    s3 = d.aws("Amazon S3<div>page files and</div><div>config.json (its own</div><div>back end only)</div>", "s3", STORAGE, 440, 60)
    cg = d.aws("Amazon Cognito<div>emailed code + PKCE</div>", "cognito", SECURITY, 220, 250)
    ses = d.aws("Amazon SES<div>emails the code</div>", "simple_email_service", INTEGRATION, 370, 250)
    d.edge(cg, ses, AUTH, exit_="exitX=1;exitY=0.5;", entry="entryX=0;entryY=0.5;")
    d.note("one-time<div>code email</div>", 285, 238, 80, 30)
    bk = d.aws(
        "MicroVM broker<div>API Gateway HTTP API + AWS Lambda</div><div>access token in; MicroVM id + token out</div>",
        "lambda",
        COMPUTE,
        620,
        250,
    )
    d.group("The back end that config.json names", "#147EBA", 180, 410, 760, 210)
    backs = [
        d.aws(
            "Amazon API Gateway + AWS Lambda<div>Bearer access token</div>",
            "api_gateway",
            INTEGRATION,
            260,
            480,
        ),
        d.aws(
            "Amazon Bedrock AgentCore Runtime<div>Bearer access token</div>",
            "bedrock_agentcore",
            AI,
            500,
            480,
        ),
        d.aws(
            "AWS Lambda MicroVM of the user<div>MicroVM token (X-aws-proxy-auth)</div>",
            "lambda",
            COMPUTE,
            780,
            480,
        ),
    ]
    d.edge(u, cf, REQUEST, both=True, points=[(150, 200), (150, 90)], entry="entryX=0;entryY=0.5;")
    d.edge(cf, s3, REQUEST)
    d.edge(u, cg, AUTH, exit_="exitX=1;exitY=0.8;", points=[(170, 218), (170, 280)], entry="entryX=0;entryY=0.5;")
    d.edge(
        u,
        lap,
        REQUEST,
        both=True,
        exit_="exitX=0;exitY=0.5;",
        entry="entryX=0;entryY=0.5;",
        points=[(-60, 200), (-60, 500)],
    )
    for b, x in zip(backs[:2], (290, 530)):
        d.edge(
            u, b, REQUEST, both=True, points=[(150, 200), (150, 450), (x, 450)], entry="entryX=0.5;entryY=0;"
        )
    d.edge(
        u,
        bk,
        REQUEST,
        both=True,
        points=[(150, 200), (150, 380), (520, 380), (520, 280)],
        entry="entryX=0;entryY=0.5;",
    )
    # MicroVM calls are same-origin: the page posts to CloudFront /mvm/<id>/..., a CloudFront Function sends them on.
    d.edge(
        cf,
        backs[2],
        REQUEST,
        both=True,
        exit_="exitX=1;exitY=0.9;",
        entry="entryX=0.5;entryY=0;",
        points=[(380, 114), (380, 200), (810, 200)],
    )
    d.note(
        "POST /mvm/&lt;id&gt;/...: a CloudFront Function<div>picks the MicroVM host</div>", 640, 160, 260, 34
    )
    d.legend(110, 670, [LEGEND[0], LEGEND[3]])
    return d


def open_source() -> Diagram:
    """03-open-source: the open-source container image, deployed as one Lambda MicroVM per user."""
    d = Diagram("open-source")
    u = d.user("You", 0, 400)
    d.region("AWS Cloud (deployed with OpenTofu)", 110, 0, 880, 960)
    d.brand("OpenTofu", "opentofu", 920, 20, 40)
    cf = d.aws(
        "Amazon CloudFront + Amazon S3<div>the page; /mvm/* goes to your MicroVM</div>",
        "cloudfront",
        NETWORK,
        260,
        40,
    )
    gw = d.aws(
        "Amazon API Gateway<div>HTTP API, JWT authorizer</div><div>(checks the Cognito token)</div>",
        "api_gateway",
        INTEGRATION,
        260,
        220,
    )
    bk = d.aws("AWS Lambda<div>broker</div>", "lambda", COMPUTE, 480, 220)
    db = d.aws(
        "Amazon DynamoDB<div>user to MicroVM,</div><div>and the #tools item</div>",
        "dynamodb",
        DATABASE,
        720,
        220,
        label_pos="right",
    )
    vm = d.group(
        "Open-source container image: FastAPI, agent, Ollama (here: one AWS Lambda MicroVM per user)",
        "#7AA116",
        230,
        370,
        720,
        270,
    )
    fa = d.brand("FastAPI :8080<div>model_swap.api</div>", "fastapi", 280, 430, 60)
    ag = d.brand("Strands harness agent", "strands", 480, 430, 60)
    ol = d.brand("Ollama<div>qwen3:4b on loopback</div>", "ollama", 760, 430, 60)
    disk = d.box("Session and memory files<div>on the MicroVM disk</div>", 680, 570, 220, 50)
    sm = d.aws("AWS Secrets Manager<div>provider keys</div>", "secrets_manager", SECURITY, 380, 700)
    cg = d.aws("Amazon Cognito<div>email code, no password</div>", "cognito", SECURITY, 260, 840)
    ses = d.aws("Amazon SES<div>sends the code</div>", "simple_email_service", INTEGRATION, 520, 840)
    d.group("Model providers", "#FF8000", 1020, 370, 260, 420)
    tools = d.group("Tools MicroVM (shared)", TOOLS, 620, 700, 340, 200)
    tgw = d.box("agentgateway :3000<div>one MCP endpoint</div>", 635, 745, 130, 70)
    tpk = d.box(
        "pack_server.py<div>the pack's @tool</div><div>functions, over stdio</div>", 815, 745, 130, 70
    )
    mcp = d.brand(
        "MCP servers of the pack<div>AWS Knowledge, DeepWiki, Context7</div>",
        "modelcontextprotocol",
        1125,
        835,
        50,
    )
    rows = [410, 540, 670]
    providers = [
        d.brand("OpenAI", "openai", 1120, rows[0]),
        d.brand("Anthropic", "anthropic", 1120, rows[1]),
        d.aws("Amazon Bedrock<div>Nova 2 Lite, gpt-oss-120b</div>", "bedrock", AI, 1120, rows[2]),
    ]
    for target, y, flow in ((cf, 70, REQUEST), (gw, 250, REQUEST), (cg, 870, AUTH)):
        d.edge(u, target, flow, points=[(160, 430), (160, y)], entry="entryX=0;entryY=0.5;")
    d.note("Cognito<div>access token</div>", 62, 206, 84, 30)
    d.edge(gw, bk, REQUEST)
    d.edge(bk, db, STATE, both=True)
    d.edge(
        bk,
        vm,
        REQUEST,
        exit_="exitX=1;exitY=0.8;",
        entry=f"entryX={(570 - 230) / 720:.4f};entryY=0;",
        points=[(570, 268)],
    )
    d.edge(
        bk,
        tools,
        REQUEST,
        exit_="exitX=1;exitY=0.8;",
        entry="entryX=1;entryY=0.4;",
        points=[(600, 268), (600, 352), (972, 352), (972, 780)],
    )
    d.note("RunMicrovm<div>(user, tools)</div>", 610, 290, 90, 34)
    d.edge(db, vm, STATE, exit_="exitX=0.75;exitY=1;", entry=f"entryX={(765 - 230) / 720:.4f};entryY=0;")
    d.note("reads the<div>#tools item</div>", 772, 312, 90, 34)
    d.edge(
        bk,
        u,
        REQUEST,
        exit_="exitX=0.5;exitY=0;",
        entry="entryX=0.5;entryY=0;",
        points=[(510, 180), (30, 180)],
    )
    d.note("endpoint + 30-min token, port 8080 only", 300, 170, 230)
    d.edge(
        cf,
        fa,
        REQUEST,
        both=True,
        exit_="exitX=0;exitY=0.85;",
        entry="entryX=0.5;entryY=0;",
        points=[(190, 91), (190, 400), (310, 400)],
    )
    d.note(
        "/mvm/&lt;id&gt;/invocations + MicroVM token<div>(a CloudFront Function picks the MicroVM host)</div>",
        200,
        330,
        280,
        34,
    )
    d.edge(fa, ag, REQUEST, both=True)
    d.edge(ag, ol, MODEL)
    for target, y in zip(providers, rows):
        d.edge(
            ag,
            target,
            MODEL,
            exit_="exitX=0.5;exitY=0;",
            entry="entryX=0;entryY=0.5;",
            points=[(510, 412), (1005, 412), (1005, y + 30)],
        )
    d.edge(
        ag,
        disk,
        STATE,
        both=True,
        exit_="exitX=1;exitY=0.7;",
        entry="entryX=0;entryY=0.5;",
        points=[(625, 472), (625, 595)],
    )
    d.edge(
        ag,
        sm,
        KEYS,
        exit_="exitX=0;exitY=0.75;",
        entry="entryX=0.5;entryY=0;",
        points=[(445, 475), (445, 670), (410, 670)],
    )
    d.edge(
        ag,
        tools,
        TOOLS,
        both=True,
        exit_="exitX=1;exitY=0.9;",
        entry=f"entryX={(900 - 620) / 340:.4f};entryY=0;",
        points=[(590, 484), (590, 670), (900, 670)],
    )
    d.note("MCP + MicroVM token (port 3000)", 640, 660, 220, 20)
    d.edge(tgw, tpk, TOOLS, both=True)
    d.edge(tools, mcp, TOOLS, both=True, exit_="exitX=1;exitY=0.8;", entry="entryX=0;entryY=0.5;")
    d.edge(cg, ses, AUTH)
    d.legend(110, 990, [LEGEND[0], LEGEND[1], LEGEND[2], LEGEND[3]])
    d.legend(110, 1020, [LEGEND[4], LEGEND[6]], title=False)
    return d


def aws() -> Diagram:
    """04-aws: ModelSwapBase, ModelSwapLambda, ModelSwapAgentCore and ModelSwapGateway (AWS CDK)."""
    d = Diagram("aws")
    u = d.user("Browser or script", 0, 300)
    d.region("AWS Cloud (AWS CDK)", 100, 0, 1500, 930)
    d.group("01-base: ModelSwapBase", "#147EBA", 140, 40, 230, 760)
    ui_l = d.aws(
        "CloudFront + S3: Lambda UI<div>config.json: REST API only</div>", "cloudfront", NETWORK, 225, 80
    )
    cg = d.aws(
        "Amazon Cognito<div>user pool, access tokens</div>", "cognito", SECURITY, 225, 370, label_pos="top"
    )
    ses = d.aws("Amazon SES<div>verified sender</div>", "simple_email_service", INTEGRATION, 225, 500)
    d.note("one-time<div>code email</div>", 150, 445, 90, 34)
    ui_a = d.aws(
        "CloudFront + S3: AgentCore UI<div>config.json: Runtime URL only</div>", "cloudfront", NETWORK, 225, 690
    )
    d.group("02-lambda: ModelSwapLambda", "#8C4FFF", 460, 70, 460, 230)
    gw = d.aws(
        "Amazon API Gateway<div>REST API</div><div>Cognito authorizer</div>",
        "api_gateway",
        INTEGRATION,
        520,
        160,
    )
    fn = d.aws(
        "AWS Lambda<div>handler.py + agent</div>", "lambda", COMPUTE, 750, 160, label_pos="topleft"
    )
    gwg = d.group("04-gateway: ModelSwapGateway", TOOLS, 460, 330, 460, 220)
    agw = d.aws("", "bedrock_agentcore", AI, 700, 420)
    d.note("Amazon Bedrock<div>AgentCore Gateway</div><div>Cognito JWT authorizer</div>", 745, 490, 150, 48)
    tool = d.aws("AWS Lambda<div>check_python_syntax</div>", "lambda", COMPUTE, 500, 420)
    d.group("03-agentcore: ModelSwapAgentCore", "#01A88D", 460, 580, 460, 200)
    rt = d.aws(
        "Amazon Bedrock AgentCore Runtime<div>JWT authorizer (Cognito)</div>",
        "bedrock_agentcore",
        AI,
        550,
        630,
    )
    bx = d.box("Strands Box<div>runs each turn</div>", 725, 635, 110, 50)
    d.group("Each agent stack uses", "#C925D1", 1000, 40, 260, 390)
    db = d.aws(
        "Amazon DynamoDB<div>its own sessions table, TTL 30 days</div>", "dynamodb", DATABASE, 1090, 70
    )
    sm = d.aws(
        "AWS Secrets Manager<div>provider keys and the</div><div>gateway client secret</div>",
        "secrets_manager",
        SECURITY,
        1090,
        185,
    )
    cw = d.aws("Amazon CloudWatch<div>logs and traces</div>", "cloudwatch_2", MANAGEMENT, 1090, 315)
    mp = d.group("Model providers", "#FF8000", 1340, 560, 220, 340)
    d.brand("OpenAI", "openai", 1420, 600, 60)
    d.brand("Anthropic", "anthropic", 1420, 700, 60)
    d.aws("Amazon Bedrock<div>Nova 2 Lite, gpt-oss-120b</div>", "bedrock", AI, 1420, 790)
    mcp = d.brand(
        "MCP servers (public)<div>AWS Knowledge, DeepWiki, Context7</div>",
        "modelcontextprotocol",
        1100,
        435,
        50,
    )
    for target, y, flow in (
        (ui_l, 110, REQUEST),
        (cg, 400, AUTH),
        (gw, 190, REQUEST),
        (rt, 660, REQUEST),
        (ui_a, 720, REQUEST),
    ):
        d.edge(
            u, target, flow, both=flow is REQUEST, points=[(120, 330), (120, y)], entry="entryX=0;entryY=0.5;"
        )
    d.edge(gw, fn, REQUEST, both=True)
    d.edge(rt, bx, REQUEST, both=True)
    d.edge(cg, ses, AUTH, exit_="exitX=0.5;exitY=1;", entry="entryX=0.5;entryY=0;")
    # The agents reach every tool through the gateway; Cognito's token is checked there.
    # Each agent has its own teal edge, entering the gateway from a different side.
    d.edge(fn, agw, TOOLS, both=True, exit_="exitX=0.5;exitY=1;", entry="entryX=0.5;entryY=0;")
    d.edge(bx, agw, TOOLS, both=True, exit_="exitX=0.5;exitY=0;", entry="entryX=0.5;entryY=1;")
    d.edge(agw, tool, TOOLS, both=True, exit_="exitX=0;exitY=0.5;", entry="entryX=1;entryY=0.5;")
    d.edge(agw, mcp, TOOLS, both=True, exit_="exitX=1;exitY=0.6667;", entry="entryX=0;entryY=0.5;")
    d.edge(cg, gwg, AUTH, exit_="exitX=1;exitY=0.5;", entry=f"entryX=0;entryY={(400 - 330) / 220:.4f};")
    d.note("client<div>credentials</div>", 374, 383, 82, 34)
    for src, x, sy in ((fn, 950, 190), (bx, 970, 660)):
        for dst, y, flow in ((db, 100, STATE), (sm, 215, KEYS), (cw, 345, LOGS)):
            d.edge(
                src,
                dst,
                flow,
                both=flow is STATE,
                exit_="exitX=1;exitY=0.5;",
                entry="entryX=0;entryY=0.5;",
                points=[(x, sy), (x, y)],
            )
    # Model calls stay inside the AWS frame: the Lambda line climbs over the shared services, the Box line goes straight.
    entry = f"entryX=0;entryY={(675 - 560) / 340:.4f};"
    d.edge(
        fn,
        mp,
        MODEL,
        exit_="exitX=0.5;exitY=0;",
        entry=entry,
        points=[(780, 20), (1300, 20), (1300, 675)],
    )
    d.edge(bx, mp, MODEL, exit_="exitX=1;exitY=0.8;", entry=entry)
    d.legend(100, 960, [LEGEND[0], LEGEND[1], LEGEND[2], LEGEND[3]])
    d.legend(100, 990, [LEGEND[4], LEGEND[5], LEGEND[6]], title=False)
    return d


def gateway() -> Diagram:
    """04-aws/04-gateway: the AgentCore Gateway in front of the tools of the AWS track."""
    d = Diagram("gateway")
    d.group("Client credentials", AUTH, 0, 40, 230, 330)
    cg = d.aws("Amazon Cognito<div>01-base pool: issues the token</div>", "cognito", SECURITY, 85, 80)
    d.aws("AWS Secrets Manager<div>client id and client secret</div>", "secrets_manager", SECURITY, 85, 230)
    d.note("The agent reads the secret,<div>then asks Cognito for a token</div>", 0, 385, 230, 34)
    fn = d.aws("AWS Lambda agent<div>02-lambda</div>", "lambda", COMPUTE, 400, 60)
    rt = d.aws(
        "Amazon Bedrock AgentCore Runtime<div>Strands Box (03-agentcore)</div>",
        "bedrock_agentcore",
        AI,
        400,
        270,
    )
    gw = d.aws(
        "Amazon Bedrock AgentCore Gateway<div>MCP endpoint, Cognito JWT authorizer</div>",
        "bedrock_agentcore",
        AI,
        700,
        185,
    )
    mcp = d.brand(
        "MCP server targets<div>AWS Knowledge, DeepWiki, Context7</div>",
        "modelcontextprotocol",
        1000,
        60,
        60,
    )
    tool = d.aws("Lambda target<div>check_python_syntax</div>", "lambda", COMPUTE, 1000, 300)
    # One token source feeds both agents (a shared bus at x=300).
    d.edge(
        cg, fn, AUTH, exit_="exitX=1;exitY=0.5;", entry="entryX=0;entryY=0.5;", points=[(300, 110), (300, 90)]
    )
    d.edge(
        cg,
        rt,
        AUTH,
        exit_="exitX=1;exitY=0.5;",
        entry="entryX=0;entryY=0.5;",
        points=[(300, 110), (300, 300)],
    )
    d.edge(
        fn,
        gw,
        TOOLS,
        both=True,
        exit_="exitX=1;exitY=0.5;",
        entry="entryX=0;entryY=0.33;",
        points=[(580, 90), (580, 205)],
    )
    d.edge(
        rt,
        gw,
        TOOLS,
        both=True,
        exit_="exitX=1;exitY=0.5;",
        entry="entryX=0;entryY=0.67;",
        points=[(580, 300), (580, 225)],
    )
    d.note("MCP + Bearer token", 470, 62, 110, 20)
    d.note("The Box egress route<div>adds the token</div>", 460, 262, 120, 34)
    d.edge(
        gw,
        mcp,
        TOOLS,
        both=True,
        exit_="exitX=1;exitY=0.5;",
        entry="entryX=0;entryY=0.5;",
        points=[(900, 215), (900, 90)],
    )
    d.edge(
        gw,
        tool,
        TOOLS,
        both=True,
        exit_="exitX=1;exitY=0.5;",
        entry="entryX=0;entryY=0.5;",
        points=[(900, 215), (900, 330)],
    )
    d.legend(0, 470, [LEGEND[3], LEGEND[6]])
    return d


LAPTOP_NOTE = "Laptop view. In a deployment the same tools come through a gateway."
TILE = BOX + "verticalAlign=bottom;spacingBottom=4;spacingLeft=3;spacingRight=3;fontSize=11;"
BAR = BOX + "fillColor=#E9F6F6;strokeColor=#00A4A6;fontSize=12;"


def _mode(d: Diagram, title: str, color: str, bar: str, tiles: list, footer: str, h: int = 300) -> int:
    """Shared layout of the small mode diagrams: a title group, one bar, one row of tiles, one footer."""
    d.group(title, color, 0, 0, 600, h)
    top = d.box(bar, 20, 36, 560, 30)
    d.cells[-1] = d.cells[-1].replace(BOX, BAR)
    n = len(tiles)
    gap = 12
    w = (560 - gap * (n - 1)) / n
    for i, (label, brand) in enumerate(tiles):
        x = 20 + i * (w + gap)
        tile = d._vertex(label, TILE, x, 86, w, 100)
        d.brand("", brand, x + w / 2 - 15, 94, 30)
        d.edge(top, tile, TOOLS, exit_=f"exitX={(i + 0.5) / n};exitY=1;", entry="entryX=0.5;entryY=0;")
    d.note(footer, 20, h - 38, 560, 24)
    return int(w)


def mode_toolbox() -> Diagram:
    d = Diagram("mode-toolbox")
    _mode(
        d,
        "Toolbox agent: create_harness",
        TOOLS,
        "Harness system prompt",
        [
            ("check_python_syntax<div>(pack tool)</div>", "python"),
            ("7 MCP tools<div>AWS Knowledge, DeepWiki, Context7</div>", "modelcontextprotocol"),
            ("retrieve_context<div>manage_background_task</div>", "strands"),
        ],
        "10 tools, fixed. It cannot create tools or run code.",
        h=230,
    )
    d.note(LAPTOP_NOTE, 20, 238, 560, 20)
    return d


def mode_builder() -> Diagram:
    d = Diagram("mode-builder")
    _mode(
        d,
        "Builder agent: create_harness",
        MODEL,
        "Harness system prompt",
        [
            ("7 skills<div>loaded with the skills tool</div>", "markdown"),
            ("7 MCP tools<div>AWS Knowledge, DeepWiki, Context7</div>", "modelcontextprotocol"),
            ("programmatic_tool_caller<div>Python in Monty, no files or network</div>", "python"),
            ("retrieve_context<div>manage_background_task</div>", "strands"),
        ],
        "11 tools, no pack tool. It writes code to do what the tools do not.",
    )
    d.cells[-1] = d.cells[-1].replace('y="262"', 'y="272"')
    d.group("Inside Strands Box only", COMPUTE, 20, 194, 560, 72)
    d.box("read", 40, 228, 90, 26)
    d.box("write", 142, 228, 90, 26)
    d.box("edit", 244, 228, 90, 26)
    d.box("shell (writes files, runs them)", 346, 228, 214, 26)
    d.note(LAPTOP_NOTE, 20, 308, 560, 20)
    return d


def mode_sdk() -> Diagram:
    d = Diagram("mode-sdk")
    d.group("SDK agent: bare strands.Agent", REQUEST, 0, 0, 600, 230)
    d.box("No harness system prompt, no harness tools", 20, 36, 560, 30)
    d.cells[-1] = d.cells[-1].replace(BOX, BAR)
    for i, (label, brand) in enumerate(
        [
            ("check_python_syntax<div>(pack tool)</div>", "python"),
            ("7 MCP tools<div>AWS Knowledge, DeepWiki, Context7</div>", "modelcontextprotocol"),
        ]
    ):
        x = 20 + i * 286
        d._vertex(label, TILE, x, 86, 274, 100)
        d.brand("", brand, x + 122, 94, 30)
    d.note("8 tools, fixed. The same tools as the toolbox agent, without the harness.", 20, 192, 560, 24)
    d.note(LAPTOP_NOTE, 20, 238, 560, 20)
    return d


if __name__ == "__main__":
    for build, folder in [
        (overview, ROOT / "images"),
        (agent, ROOT / "01-agent" / "images"),
        (web, ROOT / "02-web" / "images"),
        (open_source, ROOT / "03-open-source" / "images"),
        (aws, ROOT / "04-aws" / "images"),
        (gateway, ROOT / "04-aws" / "04-gateway" / "images"),
    ]:
        print(build().write(folder))
    for build in (mode_toolbox, mode_builder, mode_sdk):
        print(build().write(ROOT / "images" / "modes", build.__name__.removeprefix("mode_")))
