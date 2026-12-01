#!/usr/bin/env python3
"""
Generates the PR Guardian workflow diagram in two formats from ONE description:
  - pr-guardian-workflow.excalidraw  (open it on https://excalidraw.com -> Open)
  - pr-guardian-workflow.svg         (for the report / README)

Style: black & white, hand-drawn. Only two accents:
  grey fill  = Generative-AI step
  dashed     = human step (human in the loop)
  red        = blocked path
"""
import json
import random
from pathlib import Path

OUT = Path(__file__).resolve().parent
BLACK, GREY, RED = "#1e1e1e", "#e9ecef", "#c92a2a"
FONT = 5          # Excalifont (hand-drawn). Use 1 (Virgil) on old Excalidraw versions.
random.seed(7)

elements: list[dict] = []
svg: list[str] = []


def _base(kind, x, y, w, h, **kw):
    el = {
        "id": kw.pop("id", f"{kind}-{len(elements)}"), "type": kind,
        "x": x, "y": y, "width": w, "height": h, "angle": 0,
        "strokeColor": kw.pop("stroke", BLACK), "backgroundColor": kw.pop("bg", "transparent"),
        "fillStyle": "solid", "strokeWidth": kw.pop("sw", 2),
        "strokeStyle": kw.pop("style", "solid"), "roughness": 1, "opacity": 100,
        "groupIds": [], "frameId": None, "roundness": kw.pop("roundness", None),
        "seed": random.randint(1, 2**31), "version": 1, "versionNonce": random.randint(1, 2**31),
        "isDeleted": False, "boundElements": [], "updated": 1763229600000,
        "link": None, "locked": False,
    }
    el.update(kw)
    elements.append(el)
    return el


def text(x, y, s, size=16, align="left", container=None, color=BLACK, bold=False):
    lines = s.split("\n")
    w = max(len(l) for l in lines) * size * 0.52
    h = len(lines) * size * 1.25
    if container is not None:
        cx = container["x"] + container["width"] / 2
        cy = container["y"] + container["height"] / 2
        x, y = cx - w / 2, cy - h / 2
    el = _base("text", x, y, w, h, stroke=color, text=s, originalText=s, fontSize=size,
               fontFamily=FONT, textAlign=align, verticalAlign="middle",
               containerId=container["id"] if container else None, lineHeight=1.25, autoResize=True)
    if container is not None:
        container["boundElements"].append({"type": "text", "id": el["id"]})
    # SVG
    anchor = {"left": "start", "center": "middle"}[align]
    tx = (x + w / 2) if align == "center" else x
    weight = ' font-weight="bold"' if bold else ""
    for i, line in enumerate(lines):
        ly = y + size * (1.0 + 1.25 * i)
        safe = line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        svg.append(f'<text x="{tx:.0f}" y="{ly:.0f}" font-size="{size}" text-anchor="{anchor}" fill="{color}"{weight}>{safe}</text>')
    return el


def box(x, y, w, h, label, shape="rectangle", human=False, ai=False, stroke=BLACK, size=16, align="center"):
    kw = dict(stroke=stroke, bg=GREY if ai else "transparent", style="dashed" if human else "solid")
    if shape == "rectangle":
        kw["roundness"] = {"type": 3}
    el = _base(shape, x, y, w, h, **kw)
    dash = ' stroke-dasharray="8 6"' if human else ""
    fill = GREY if ai else "white"
    if shape == "rectangle":
        svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="{fill}" stroke="{stroke}" stroke-width="2"{dash}/>')
    elif shape == "ellipse":
        svg.append(f'<ellipse cx="{x+w/2}" cy="{y+h/2}" rx="{w/2}" ry="{h/2}" fill="{fill}" stroke="{stroke}" stroke-width="2"{dash}/>')
    elif shape == "diamond":
        pts = f"{x+w/2},{y} {x+w},{y+h/2} {x+w/2},{y+h} {x},{y+h/2}"
        svg.append(f'<polygon points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="2"{dash}/>')
    text(0, 0, label, size=size, align=align, container=el, color=stroke if stroke != BLACK else BLACK)
    return el


def arrow(points, start=None, end=None, label=None, stroke=BLACK, dashed=False, label_at=None):
    x0, y0 = points[0]
    rel = [[px - x0, py - y0] for px, py in points]
    xs, ys = [p[0] for p in rel], [p[1] for p in rel]
    el = _base("arrow", x0, y0, max(xs) - min(xs), max(ys) - min(ys), stroke=stroke,
               style="dashed" if dashed else "solid", roundness=None,
               points=rel, lastCommittedPoint=None, startArrowhead=None, endArrowhead="arrow",
               startBinding={"elementId": start["id"], "focus": 0, "gap": 4} if start else None,
               endBinding={"elementId": end["id"], "focus": 0, "gap": 4} if end else None,
               elbowed=False)
    for target in (start, end):
        if target:
            target["boundElements"].append({"type": "arrow", "id": el["id"]})
    dash = ' stroke-dasharray="8 6"' if dashed else ""
    d = " ".join(f"{px},{py}" for px, py in points)
    svg.append(f'<polyline points="{d}" fill="none" stroke="{stroke}" stroke-width="2"{dash} marker-end="url(#{"ar" if stroke == RED else "ab"})"/>')
    if label:
        lx, ly = label_at or ((points[0][0] + points[-1][0]) / 2 + 8, (points[0][1] + points[-1][1]) / 2 - 10)
        text(lx, ly, label, size=14, color=stroke)
    return el


def down(a, b, label=None, **kw):
    cx = a["x"] + a["width"] / 2
    return arrow([(cx, a["y"] + a["height"]), (cx, b["y"])], a, b, label, **kw)


# =========================================================================== #
# LEFT - BEFORE (manual process)
# =========================================================================== #
LX, LW = 160, 320
text(LX - 40, 0, "BEFORE - manual process", size=28, bold=True)
text(LX - 40, 40, "for every Pull Request", size=16, color="#868e96")

m1 = box(LX, 100, LW, 70, "Contributor writes code\nand opens a Pull Request", human=True)
m2 = box(LX, 220, LW, 70, "Waits for a reviewer\n(hours ... days)")
m3 = box(LX, 340, LW, 80, "Maintainer re-reads CONTRIBUTING.md\nand checks the PR by hand", human=True)
m4 = box(LX + 60, 470, 200, 120, "Guidelines\nrespected?", shape="diamond")
m5 = box(LX, 650, LW, 70, "Review of the logic\nfinally starts", human=True)
down(m1, m2); down(m2, m3); down(m3, m4)
down(m4, m5, label="yes")
arrow([(LX + 60, 530), (LX - 60, 530), (LX - 60, 135), (LX, 135)], m4, m1, stroke=RED,
      label="no: comments\n'rename branch,\nadd tests,\nupdate changelog'\n-> fix -> push again",
      label_at=(LX - 195, 250))
text(LX - 40, 770,
     "Pain points\n- slow feedback loop (days)\n- same checklist done by hand\n- inconsistent between reviewers\n- review time spent on form, not logic",
     size=16)

# =========================================================================== #
# RIGHT - AFTER (PR Guardian)
# =========================================================================== #
RX = 700
CX = RX + 350                     # centre of the main column
text(RX, 0, "AFTER - PR Guardian", size=28, bold=True)
text(RX, 40, "the branch is checked BEFORE the Pull Request is opened", size=16, color="#868e96")

a1 = box(CX - 180, 90, 360, 80, "Contributor finishes\nwork on a branch", shape="ellipse", human=True)
a2 = box(CX - 180, 220, 360, 70, "git push\npre-push hook runs PR Guardian")
a3 = box(CX - 260, 340, 520, 80, "Collect data\nbranch, commits, diff, PR title & description, CONTRIBUTING.md")
l1 = box(RX, 480, 330, 230,
         "1. Rule-based checks\n(deterministic, no AI)\n\n- branch name, commit format\n- PR title and template sections\n- tests and changelog updated\n- size of the change\n- secrets, forbidden files\n- debug code, TODOs\n- merge commits",
         size=16)
l2 = box(RX + 370, 480, 330, 230,
         "2. LLM review (Gemini)\ninput: CONTRIBUTING.md + diff\n\n- naming, documentation\n- one purpose per PR\n- description matches the diff\n\noutput: JSON findings\nadvisory only, never blocks",
         ai=True, size=16)
a4 = box(CX - 200, 770, 400, 70, "Merge and sort findings\nreport: problem + suggested fix")
a5 = box(CX - 100, 890, 200, 120, "Blocking\nerror?", shape="diamond")
a6 = box(CX + 190, 915, 260, 70, "Push rejected\ncontributor fixes", human=True, stroke=RED)
a7 = box(CX - 200, 1070, 400, 70, "Push accepted\nPull Request opened")
a8 = box(CX - 200, 1190, 400, 70, "GitHub Action re-runs the check\non the server (safety net)")
a9 = box(CX - 200, 1310, 400, 80, "Maintainer reviews the logic\nand decides to merge", human=True)

down(a1, a2); down(a2, a3)
arrow([(CX - 120, 420), (RX + 165, 480)], a3, l1)
arrow([(CX + 120, 420), (RX + 535, 480)], a3, l2)
arrow([(RX + 165, 710), (CX - 120, 770)], l1, a4)
arrow([(RX + 535, 710), (CX + 120, 770)], l2, a4)
down(a4, a5)
arrow([(CX + 100, 950), (CX + 190, 950)], a5, a6, stroke=RED, label="yes", label_at=(CX + 125, 925))
down(a5, a7, label="no")
down(a7, a8); down(a8, a9)
arrow([(CX + 450, 950), (CX + 520, 950), (CX + 520, 130), (CX + 180, 130)], a6, a1, stroke=RED,
      label="fix and retry\n(seconds,\nnot days)", label_at=(CX + 530, 480))

# vertical separator between BEFORE and AFTER
_base("line", 610, 0, 0, 1480, stroke="#ced4da", style="dashed", points=[[0, 0], [0, 1480]],
      lastCommittedPoint=None, startBinding=None, endBinding=None, startArrowhead=None, endArrowhead=None)

# Legend
LGX, LGY = RX, 1440
text(LGX, LGY, "Legend", size=18, bold=True)
lg1 = box(LGX, LGY + 35, 170, 46, "automated step", size=14)
lg2 = box(LGX + 190, LGY + 35, 170, 46, "LLM step", ai=True, size=14)
lg3 = box(LGX + 380, LGY + 35, 170, 46, "human step", human=True, size=14)
text(LGX + 570, LGY + 48, "red = blocked path", size=14, color=RED)

# =========================================================================== #
# Write files
# =========================================================================== #
scene = {"type": "excalidraw", "version": 2, "source": "https://excalidraw.com",
         "elements": elements, "appState": {"viewBackgroundColor": "#ffffff", "gridSize": None},
         "files": {}}
(OUT / "pr-guardian-workflow.excalidraw").write_text(json.dumps(scene, indent=1), encoding="utf-8")

W, H = 1820, 1560
header = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-60 -30 {W} {H}" width="{W}" height="{H}" '
          f'font-family="Arial, Helvetica, sans-serif">'
          f'<defs>'
          f'<marker id="ab" markerWidth="12" markerHeight="10" refX="10" refY="5" orient="auto"><path d="M0,0 L10,5 L0,10" fill="none" stroke="{BLACK}" stroke-width="2"/></marker>'
          f'<marker id="ar" markerWidth="12" markerHeight="10" refX="10" refY="5" orient="auto"><path d="M0,0 L10,5 L0,10" fill="none" stroke="{RED}" stroke-width="2"/></marker>'
          f'</defs><rect x="-60" y="-30" width="{W}" height="{H}" fill="white"/>'
          f'<line x1="610" y1="0" x2="610" y2="1480" stroke="#ced4da" stroke-width="2" stroke-dasharray="4 8"/>')
# draw shapes first, then arrows, then text, for clean layering
shapes = [s for s in svg if s.startswith(("<rect", "<ellipse", "<polygon"))]
lines = [s for s in svg if s.startswith("<polyline")]
texts = [s for s in svg if s.startswith("<text")]
(OUT / "pr-guardian-workflow.svg").write_text(header + "".join(shapes + lines + texts) + "</svg>", encoding="utf-8")
print(f"wrote {len(elements)} Excalidraw elements + SVG to {OUT}")
