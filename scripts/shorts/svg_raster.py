#!/usr/bin/env python3
"""본문 도표 SVG(단순 rect·line·circle·text)를 Pillow 로 4배 고해상도 PNG 로 렌더한다.

브라우저·카이로 라이브러리 없이(무료 Actions 러너 포함) 한글 폰트(Noto Sans CJK KR)로 깨짐 없이 그린다.
"""
from __future__ import annotations

import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

try:
    from . import config
except ImportError:  # 스크립트로 직접 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import config  # type: ignore[no-redef]

NS = "{http://www.w3.org/2000/svg}"
DEFAULT_SCALE = 4


def _fnum(v, default: float = 0.0) -> float:
    if v is None:
        return default
    try:
        return float(re.sub(r"[^0-9.\-]", "", str(v)) or default)
    except ValueError:
        return default


def _weight_key(w: str) -> str:
    try:
        n = int(round(_fnum(w, 400)))
    except ValueError:
        n = 400
    if n >= 800:
        return "800"
    if n >= 600:
        return "700"
    if n >= 500:
        return "500"
    return "400"


def _font_map() -> dict[str, str]:
    black = config.resolve_font("black")
    bold = config.resolve_font("bold")
    reg = config.resolve_font("regular")
    return {"400": reg, "500": reg, "600": bold, "700": bold, "800": black, "900": black}


def rasterize_svg(svg_path: str | Path, out_png: str | Path, *, scale: int = DEFAULT_SCALE,
                  fonts: dict[str, str] | None = None) -> tuple[int, int]:
    root = ET.parse(str(svg_path)).getroot()
    vb = [float(x) for x in (root.attrib.get("viewBox") or "0 0 400 300").replace(",", " ").split()]
    w_u, h_u = (vb[2], vb[3]) if len(vb) == 4 else (400.0, 300.0)
    W, H = int(round(w_u * scale)), int(round(h_u * scale))
    img = Image.new("RGB", (W, H), "#ffffff")
    d = ImageDraw.Draw(img)
    fmap = fonts or _font_map()
    cache: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}

    def get_font(weight: str, size: float):
        px = max(1, int(round(size)))
        key = (weight, px)
        if key not in cache:
            cache[key] = ImageFont.truetype(fmap[weight], px)
        return cache[key]

    for el in root:
        tag = el.tag.replace(NS, "")
        a = el.attrib
        if tag == "rect":
            x, y = _fnum(a.get("x")), _fnum(a.get("y"))
            w, h = _fnum(a.get("width")), _fnum(a.get("height"))
            rx = _fnum(a.get("rx"))
            fill = a.get("fill")
            stroke = a.get("stroke")
            fill = None if fill in ("none", "") else fill
            stroke = None if stroke in ("none", "") else stroke
            sw = max(1, int(round(_fnum(a.get("stroke-width"), 1) * scale)))
            box = [x * scale, y * scale, (x + w) * scale, (y + h) * scale]
            if rx > 0:
                d.rounded_rectangle(box, radius=rx * scale, fill=fill, outline=stroke, width=sw if stroke else 0)
            else:
                d.rectangle(box, fill=fill, outline=stroke, width=sw if stroke else 0)
        elif tag == "line":
            x1, y1 = _fnum(a.get("x1")), _fnum(a.get("y1"))
            x2, y2 = _fnum(a.get("x2")), _fnum(a.get("y2"))
            sw = max(1, int(round(_fnum(a.get("stroke-width"), 1) * scale)))
            d.line([x1 * scale, y1 * scale, x2 * scale, y2 * scale], fill=a.get("stroke", "#000"), width=sw)
        elif tag == "circle":
            cx, cy, r = _fnum(a.get("cx")), _fnum(a.get("cy")), _fnum(a.get("r"))
            fill = a.get("fill")
            stroke = a.get("stroke")
            box = [(cx - r) * scale, (cy - r) * scale, (cx + r) * scale, (cy + r) * scale]
            d.ellipse(box, fill=None if fill in ("none", "") else fill,
                      outline=None if stroke in ("none", "") else stroke)
        elif tag == "text":
            x, y = _fnum(a.get("x")), _fnum(a.get("y"))
            size = _fnum(a.get("font-size", 12)) * scale
            weight = _weight_key(a.get("font-weight", "400"))
            font = get_font(weight, size)
            txt = "".join(el.itertext())
            if not txt.strip():
                continue
            anchor = a.get("text-anchor", "start")
            pil_anchor = {"start": "ls", "middle": "ms", "end": "rs"}.get(anchor, "ls")
            d.text((x * scale, y * scale), txt, font=font, fill=a.get("fill", "#000"), anchor=pil_anchor)
    out = Path(out_png)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return W, H
