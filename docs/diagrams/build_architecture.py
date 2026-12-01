#!/usr/bin/env python3
"""
Generates the ARCHITECTURE diagram of PR Guardian (trigger -> processing -> AI ->
external integrations -> result, with the data exchanged on every arrow), in two formats:
  - architecture.excalidraw  (editable: https://excalidraw.com -> Open)
Then `cd docs/diagrams && npm install && npm run render` draws it with the real Excalidraw library
(render_excalidraw.mjs) into architecture.svg and architecture.png.
Same visual language as build_diagram.py:
  black ink only · grey fill = Generative-AI step · dashed = human step · small text = data exchanged
"""
import json
import random
from pathlib import Path

OUT = Path(__file__).resolve().parent
BLACK, GREY = "#1e1e1e", "#e9ecef"
BLUE = MUTED = BLACK          # one ink colour only
FONT = 5
random.seed(11)
elements: list[dict] = []
svg_shapes: list[str] = []
svg_lines: list[str] = []
svg_texts: list[str] = []


def _base(kind, x, y, w, h, **kw):
    el = {"id": f"{kind}-{len(elements)}", "type": kind, "x": x, "y": y, "width": w, "height": h, "angle": 0,
          "strokeColor": kw.pop("stroke", BLACK), "backgroundColor": kw.pop("bg", "transparent"),
          "fillStyle": "solid", "strokeWidth": kw.pop("sw", 2), "strokeStyle": kw.pop("style", "solid"),
          "roughness": 1, "opacity": 100, "groupIds": [], "frameId": None, "roundness": kw.pop("roundness", None),
          "seed": random.randint(1, 2**31), "version": 1, "versionNonce": random.randint(1, 2**31),
          "isDeleted": False, "boundElements": [], "updated": 1764600000000, "link": None, "locked": False}
    el.update(kw)
    elements.append(el)
    return el


def text(x, y, s, size=15, color=BLACK, bold=False, align="left", container=None, x_center=None, y_top=None):
    lines = s.split("\n")
    w = max(len(l) for l in lines) * size * 0.55
    h = len(lines) * size * 1.25
    if x_center is not None:
        x, y = x_center - w / 2, y_top
    if container is not None:
        x = container["x"] + container["width"] / 2 - w / 2
        y = container["y"] + container["height"] / 2 - h / 2
        align = "center"
    el = _base("text", x, y, w, h, stroke=color, text=s, originalText=s, fontSize=size, fontFamily=FONT,
               textAlign=align, verticalAlign="middle", containerId=container["id"] if container else None,
               lineHeight=1.25, autoResize=True)
    if container is not None:
        container["boundElements"].append({"type": "text", "id": el["id"]})
    anchor = "middle" if align == "center" else "start"
    tx = x + w / 2 if align == "center" else x
    weight = ' font-weight="bold"' if bold else ""
    for i, line in enumerate(lines):
        safe = line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        svg_texts.append(f'<text x="{tx:.0f}" y="{y + size * (1.0 + 1.25 * i):.0f}" font-size="{size}" '
                         f'text-anchor="{anchor}" fill="{color}"{weight}>{safe}</text>')
    return el


def box(x, y, w, h, label, ai=False, human=False, size=15, title=None, align="center"):
    el = _base("rectangle", x, y, w, h, bg=GREY if ai else "transparent", style="dashed" if human else "solid",
               roundness={"type": 3})
    dash = ' stroke-dasharray="8 6"' if human else ""
    svg_shapes.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="{GREY if ai else "white"}" '
                      f'stroke="{BLACK}" stroke-width="2"{dash}/>')
    if align == "left":      # title centred, then a left-aligned list
        if title:
            text(0, 0, title, size=size, container=None, bold=True, align="center",
                 x_center=x + w / 2, y_top=y + 14)
        lines = label.split("\n")
        text(x + 22, y + (44 if title else 16), label, size=size)
        return el
    body = f"{title}\n{label}" if title else label
    text(0, 0, body, size=size, container=el)
    if title:   # bold first line in the SVG
        first = next(i for i in range(len(svg_texts) - 1, -1, -1) if f">{title}<" in svg_texts[i].replace("&amp;", "&"))
        svg_texts[first] = svg_texts[first].replace("<text ", '<text font-weight="bold" ', 1)
    return el


def arrow(points, a=None, b=None, label=None, label_at=None, both=False):
    x0, y0 = points[0]
    rel = [[px - x0, py - y0] for px, py in points]
    el = _base("arrow", x0, y0, max(abs(p[0]) for p in rel), max(abs(p[1]) for p in rel), stroke=BLACK,
               points=rel, lastCommittedPoint=None, startArrowhead="arrow" if both else None, endArrowhead="arrow",
               startBinding={"elementId": a["id"], "focus": 0, "gap": 4} if a else None,
               endBinding={"elementId": b["id"], "focus": 0, "gap": 4} if b else None, elbowed=False)
    for t in (a, b):
        if t:
            t["boundElements"].append({"type": "arrow", "id": el["id"]})
    d = " ".join(f"{px},{py}" for px, py in points)
    start = ' marker-start="url(#as)"' if both else ""
    svg_lines.append(f'<polyline points="{d}" fill="none" stroke="{BLACK}" stroke-width="2"{start} marker-end="url(#ae)"/>')
    if label:
        lx, ly = label_at
        text(lx, ly, label, size=13, color=BLUE)
    return el


def right(a, b, label=None, dy=0, label_dy=-46):
    """Horizontal arrow from box a to box b, label (data exchanged) above it."""
    y = a["y"] + a["height"] / 2 + dy
    x1, x2 = a["x"] + a["width"], b["x"]
    return arrow([(x1, y), (x2, y)], a, b, label, label_at=(x1 + 8, y + label_dy))


# --------------------------------------------------------------------------- layout
X = [40, 450, 920, 1350, 1780]          # column x
WD = [270, 330, 290, 290, 290]          # column widths (gaps of ~140 px hold the data labels)
COLS = ["1. TRIGGER", "2. PROCESSING", "3. GENERATIVE AI", "4. EXTERNAL INTEGRATIONS", "5. RESULT"]
LANE_W = 2050
text(40, 0, "PR Guardian - architecture", size=28, bold=True)
text(40, 42, "trigger -> processing -> AI -> external integrations -> result   (small text on arrows = data exchanged)", size=16)
for title, x, w in zip(COLS, X, WD):
    text(x, 95, title, size=17, bold=True)
    _base("line", x, 122, w, 0, stroke=MUTED, points=[[0, 0], [w, 0]], lastCommittedPoint=None,
          startBinding=None, endBinding=None, startArrowhead=None, endArrowhead=None)
    svg_lines.append(f'<line x1="{x}" y1="122" x2="{x + w}" y2="122" stroke="{MUTED}" stroke-width="2"/>')


def lane(y, h, title):
    text(40, y, title, size=18, bold=True)
    svg_shapes.append(f'<rect x="20" y="{y - 12}" width="{LANE_W}" height="{h}" rx="18" fill="none" stroke="{BLACK}" stroke-width="1"/>')
    _base("rectangle", 20, y - 12, LANE_W, h, sw=1, roundness={"type": 3})


def col(i, y, h, label, **kw):
    return box(X[i], y, WD[i], h, label, **kw)


def flow(a, b, label):
    """Horizontal arrow a -> b; the data label sits above the arrow, inside the gap."""
    y = a["y"] + a["height"] / 2
    n = label.count("\n") + 1
    return arrow([(a["x"] + a["width"], y), (b["x"], y)], a, b, label,
                 label_at=(a["x"] + a["width"] + 10, y - 8 - n * 16))


# ---------------- Lane A: n8n workflow (server side)
lane(150, 600, "A. Server side - n8n workflow, on every Pull Request event (n8n/pr-guardian.workflow.json)")
a1 = col(0, 280, 150, "pull_request event\n(opened, edited,\nsynchronize, reopened)\n-> n8n Webhook node", title="GitHub webhook")
a2 = col(1, 220, 270, "1. Settings: API URLs, model,\n    secret, file paths\n2. Parse PR event: HMAC check,\n    filter, answer 202 at once\n"
         "3. Collect the PR data\n4. Rule checks (Code node):\n    branch, commits, title, PR\n    sections, tests, changelog,\n    secrets, debug code...",
         title="n8n processing", align="left")
gh_read = box(465, 600, 300, 110, "GET commits, files (+ patch)\nGET CONTRIBUTING.md and\n.prguard.toml (BASE branch)", title="GitHub REST API (read)")
a3 = col(2, 220, 160, "HTTP Request -> Gemini API\ngemini-3.8-flash (free tier)\nquota used up -> fallback\nmodel gemini-3.5-flash-lite\nJSON schema output",
         ai=True, title="Gemini review")
a3b = col(2, 480, 130, "merge findings, AI = advisory\n(unless ai_blocking), verdict,\nMarkdown report", title="Build report")
a4 = col(3, 280, 170, "POST /statuses/{sha}\n   context 'PR Guardian'\nGET + POST / PATCH comment\n   (one comment, kept updated)",
         title="GitHub REST API (write)")
a5 = col(4, 255, 220, "red / green check on the PR\n(can be a required check)\n+ one report comment,\nupdated on every push\n\n"
         "maintainer reads, decides", human=True, title="On the Pull Request")
flow(a1, a2, "JSON payload: repo,\nPR #, head SHA,\nbranch, title, body\n+ HMAC signature")
arrow([(615, 490), (615, 600)], a2, gh_read, "commits[], files[]\nwith patch, guidelines\ntext, TOML config", label_at=(628, 505), both=True)
arrow([(780, 300), (920, 300)], a2, a3, "POST to Gemini:\nguidelines + diff\n+ rule findings", label_at=(790, 240))
arrow([(1065, 380), (1065, 480)], a3, a3b, "JSON {summary,\nfindings[],\nsuggested_description}", label_at=(1078, 388))
arrow([(780, 460), (850, 460), (850, 545), (920, 545)], a2, a3b, "AI off / down:\nrule findings only", label_at=(790, 560))
arrow([(1210, 545), (1280, 545), (1280, 365), (1350, 365)], a3b, a4, "state, description,\nMarkdown report", label_at=(1222, 560))
flow(a4, a5, "check + comment\nvisible on the PR")

# ---------------- Lane B: local CLI (before the PR exists)
lane(780, 280, "B. Local - before the Pull Request exists: git pre-push hook / CLI (pr_guard.py)")
b1 = col(0, 840, 150, "pre-push hook\n(or manual run, or the\nGitHub Action on the PR)", title="git push")
b2 = col(1, 830, 170, "collect via git: branch,\ncommits, diff vs base,\nPR title / description\n+ same rule checks (Python)", title="pr_guard.py")
b3 = col(2, 840, 150, "Gemini API over HTTPS\n(standard library), same\nprompt + JSON schema,\n3 free models in turn", ai=True, title="Gemini review")
b4 = col(3, 840, 150, "report.md\nPR_DESCRIPTION.md (AI draft)\nGitHub job summary", title="Local files / CI")
b5 = col(4, 830, 170, "console report + exit code\n0 = push continues\n1 = push blocked: fix, retry\n(--no-verify = bypass)",
         human=True, title="Developer terminal")
flow(b1, b2, "refs being\npushed (stdin)")
flow(b2, b3, "guidelines + diff\n+ rule findings")
flow(b3, b4, "JSON findings,\nsummary, draft")
flow(b4, b5, "verdict,\nexit code")

# ---------------- Lane C: one-time setup for any project
lane(1090, 240, "C. Setup once per project: pr_guard.py --init (transfer to any repository)")
c1 = col(0, 1145, 140, "of ANY project\n(or .github/CONTRIBUTING.md)", title="CONTRIBUTING.md")
c2 = col(1, 1145, 140, "regex extractor = offline\nfallback when no API key", title="Heuristic extraction")
c3 = col(2, 1145, 140, "guidelines -> settings\n(JSON schema) + quoted\nevidence per setting", ai=True, title="Gemini extraction")
c4 = col(3, 1145, 140, "TOML parse + every regex\ncompiled before writing", title="Validation")
c5 = col(4, 1145, 140, "with '# >' guideline quotes,\nreviewed and committed\nby the maintainer", human=True, title=".prguard.toml")
flow(c1, c2, "Markdown text")
flow(c2, c3, "same text\n(AI if available)")
flow(c3, c4, "settings JSON")
flow(c4, c5, "TOML file")

# Legend
LY = 1365
text(40, LY, "Legend", size=17, bold=True)
box(130, LY - 10, 160, 44, "automated step", size=14)
box(310, LY - 10, 160, 44, "Generative AI", ai=True, size=14)
box(490, LY - 10, 160, 44, "human step", human=True, size=14)
text(680, LY + 2, "small text on arrows = data exchanged  ·  rule errors block, AI remarks only advise", size=14)

# --------------------------------------------------------------------------- write
scene = {"type": "excalidraw", "version": 2, "source": "https://excalidraw.com", "elements": elements,
         "appState": {"viewBackgroundColor": "#ffffff", "gridSize": None}, "files": {}}
(OUT / "architecture.excalidraw").write_text(json.dumps(scene, indent=1), encoding="utf-8")
print(f"wrote architecture.excalidraw ({len(elements)} elements) - render it: cd docs/diagrams && npm run render")
