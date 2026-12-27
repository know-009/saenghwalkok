#!/usr/bin/env python3
"""본문 인포그래픽 SVG 생성기 — 외부 폰트·이미지 없이 순수 SVG 문자열을 만든다.

- viewBox 폭 400(모바일 375px 화면에서 약 0.86배로 축소되어 글자가 12px 이상으로 보임)
- 글자색·배경색은 docs/DESIGN_SYSTEM.md 토큰 값과 같다.
- 유형: stat(핵심 숫자) · steps(절차) · timeline(일정) · rank(순위·금리 막대)
        · cards(비교 카드) · list(번호 목록) · grid(띠·분류 칩) · table(한글 비교표)
"""
from __future__ import annotations

import html
import math
import re

W = 400
PAD = 18
CONTENT_W = W - 2 * PAD
FONT = "-apple-system, 'Apple SD Gothic Neo', 'Noto Sans KR', 'Malgun Gothic', 'Segoe UI', sans-serif"

C = {
    "primary": "#1d4ed8",
    "primary_dark": "#1e40af",
    "primary_soft": "#eff6ff",
    "primary_line": "#dbeafe",
    "accent": "#f59e0b",
    "accent_soft": "#fffbeb",
    "accent_line": "#fde68a",
    "accent_strong": "#92400e",
    "accent_text": "#78350f",
    "text": "#111827",
    "sub": "#374151",
    "muted": "#6b7280",
    "line": "#e5e7eb",
    "line_strong": "#d1d5db",
    "bg": "#ffffff",
    "bg_soft": "#f8fafc",
    "bg_muted": "#f3f4f6",
    "success": "#047857",
    "success_soft": "#ecfdf5",
    "success_line": "#a7f3d0",
}


def esc(value) -> str:
    return html.escape(str(value), quote=True)


def tw(text: str, size: float) -> float:
    """글자 폭 어림(한글=1em, 영문·숫자≈0.56em, 공백 0.32em)."""
    w = 0.0
    for ch in str(text):
        o = ord(ch)
        if ch == " ":
            w += size * 0.32
        elif o < 128:
            if ch.isupper() or ch.isdigit():
                w += size * 0.62
            else:
                w += size * 0.54
        elif ch in "·|.,:!?'":
            w += size * 0.35
        else:
            w += size * 1.0
    return w


def wrap(text: str, size: float, max_w: float, max_lines: int | None = None) -> list[str]:
    text = str(text or "").strip()
    if not text:
        return []
    words = text.split()
    lines: list[str] = []
    cur = ""
    for word in words:
        trial = word if not cur else cur + " " + word
        if tw(trial, size) <= max_w:
            cur = trial
            continue
        if cur:
            lines.append(cur)
            cur = ""
        if tw(word, size) <= max_w:
            cur = word
            continue
        piece = ""
        for ch in word:
            if tw(piece + ch, size) <= max_w:
                piece += ch
            else:
                if piece:
                    lines.append(piece)
                piece = ch
        cur = piece
    if cur:
        lines.append(cur)
    if max_lines is not None and len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and tw(last + "…", size) > max_w:
            last = last[:-1]
        lines[-1] = last + "…"
    return lines


def _t(x, y, s, size, fill, weight=400, anchor="start", extra="") -> str:
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" '
            f'fill="{fill}" text-anchor="{anchor}"{extra}>{esc(s)}</text>')


def _rect(x, y, w, h, r, fill, stroke=None, sw=1) -> str:
    st = f' stroke="{stroke}" stroke-width="{sw}"' if stroke else ""
    return f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{r}" fill="{fill}"{st}/>'


def _header(out: list[str], eyebrow: str, title: str, subtitle: str | None) -> float:
    y = PAD
    if eyebrow:
        out.append(_t(PAD, y + 12, eyebrow, 12.5, C["primary"], 800))
        y += 22
    tf = 21.0
    lines = wrap(title, tf, CONTENT_W, 3)
    for ln in lines:
        out.append(_t(PAD, y + 21, ln, tf, C["text"], 800))
        y += 27
    if subtitle:
        y += 4
        for ln in wrap(subtitle, 13.5, CONTENT_W, 2):
            out.append(_t(PAD, y + 13, ln, 13.5, C["sub"], 500))
            y += 19
    y += 12
    return y


def _stat(out, items, y, cfg):
    single = len(items) == 1
    for it in items:
        label = it.get("label", "")
        value = it.get("value", "")
        sub = it.get("sub")
        h = 118 if single else 82
        if sub:
            h += 20
        out.append(_rect(PAD, y, CONTENT_W, h, 12, C["bg_soft"], C["line"]))
        out.append(f'<rect x="{PAD}" y="{y}" width="5" height="{h}" rx="2.5" fill="{C["primary"]}"/>')
        x0 = PAD + 18
        out.append(_t(x0, y + 24, label, 13.5, C["sub"], 700))
        vsize = 42 if single else 32
        max_vw = CONTENT_W - 34
        while tw(value, vsize) > max_vw and vsize > 20:
            vsize -= 2
        out.append(_t(x0, y + (78 if single else 60), value, vsize, C["primary_dark"], 800))
        if sub:
            out.append(_t(x0, y + h - 10, sub, 12.5, C["muted"], 400))
        y += h + 10
    return y - 10 + 6


def _steps(out, items, y, cfg):
    cx = PAD + 15
    rows = []
    for i, it in enumerate(items, 1):
        title_lines = wrap(it.get("title", ""), 15.5, CONTENT_W - 42, 2)
        desc_lines = wrap(it.get("desc", ""), 14, CONTENT_W - 42, 3) if it.get("desc") else []
        h = 14 + len(title_lines) * 21 + (4 + len(desc_lines) * 19 if desc_lines else 0) + 14
        rows.append((y, h, i, title_lines, desc_lines))
        y += h
    # 연결선(첫 원 → 마지막 원)
    if len(rows) > 1:
        out.append(f'<line x1="{cx}" y1="{rows[0][0] + 16}" x2="{cx}" y2="{rows[-1][0] + 16}" '
                   f'stroke="{C["primary_line"]}" stroke-width="2.5"/>')
    for top, h, num, title_lines, desc_lines in rows:
        out.append(f'<circle cx="{cx}" cy="{top + 16}" r="15" fill="{C["primary"]}"/>')
        out.append(_t(cx, top + 21, str(num), 15, "#ffffff", 800, "middle"))
        tx = PAD + 42
        ty = top + 21
        for ln in title_lines:
            out.append(_t(tx, ty, ln, 15.5, C["text"], 700))
            ty += 21
        for ln in desc_lines:
            ty += 1
            out.append(_t(tx, ty + 13, ln, 14, C["sub"], 400))
            ty += 18
    return y + 6


def _timeline(out, items, y, cfg):
    rail = PAD + 5
    rows = []
    for it in items:
        title_lines = wrap(it.get("title", ""), 15.5, CONTENT_W - 22, 2)
        desc_lines = wrap(it.get("desc", ""), 14, CONTENT_W - 22, 3) if it.get("desc") else []
        h = 26 + len(title_lines) * 21 + (4 + len(desc_lines) * 19 if desc_lines else 0) + 12
        rows.append((y, h, it.get("date", ""), title_lines, desc_lines))
        y += h
    if len(rows) > 1:
        out.append(f'<line x1="{rail}" y1="{rows[0][0] + 10}" x2="{rail}" y2="{rows[-1][0] + 10}" '
                   f'stroke="{C["line_strong"]}" stroke-width="2"/>')
    for top, h, date, title_lines, desc_lines in rows:
        out.append(f'<circle cx="{rail}" cy="{top + 10}" r="4.5" fill="{C["primary"]}"/>')
        tx = PAD + 18
        out.append(_t(tx, top + 15, date, 13, C["primary_dark"], 800))
        ty = top + 36
        for ln in title_lines:
            out.append(_t(tx, ty, ln, 15.5, C["text"], 700))
            ty += 21
        for ln in desc_lines:
            out.append(_t(tx, ty + 4, ln, 14, C["sub"], 400))
            ty += 19
    return y + 4


def _num(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    try:
        return float(str(v).replace("%", "").replace(",", "").strip())
    except ValueError:
        return None


def _rank(out, items, y, cfg):
    nums = []
    for it in items:
        top = _num(it.get("top", it.get("value")))
        base = _num(it.get("base")) if it.get("base") is not None else None
        nums.append((base, top))
    scale_max = cfg.get("scale_max")
    if not scale_max:
        scale_max = max((t or 0) for _, t in nums) or 1.0
    for it, (base, top) in zip(items, nums):
        label = it.get("label", "")
        value = it.get("value", "")
        sub = it.get("sub")
        lsize = 15
        while tw(label, lsize) > CONTENT_W - 86 and lsize > 11:
            lsize -= 1
        out.append(_t(PAD, y + 15, label, lsize, C["text"], 700))
        out.append(_t(W - PAD, y + 15, value, 15.5, C["primary_dark"], 800, "end"))
        out.append(_rect(PAD, y + 24, CONTENT_W, 10, 5, C["bg_muted"]))
        top = top or 0.0
        top_w = max(4.0, min(CONTENT_W, CONTENT_W * top / scale_max))
        if base is not None:
            base_w = max(0.0, min(CONTENT_W, CONTENT_W * base / scale_max))
            if base_w > 0:
                out.append(_rect(PAD, y + 24, base_w, 10, 5, C["primary_line"]))
            out.append(_rect(PAD + base_w, y + 24, max(1.0, top_w - base_w), 10, 5, C["primary"]))
        else:
            out.append(_rect(PAD, y + 24, top_w, 10, 5, C["primary"]))
        y += 40
        if sub:
            out.append(_t(PAD, y + 12, sub, 12, C["muted"], 400))
            y += 18
        y += 12
    return y + 2


def _cards(out, items, y, cfg):
    for it in items:
        label = it.get("label", "")
        value = it.get("value", "")
        desc_lines = wrap(it.get("desc", ""), 14, CONTENT_W - 34, 4) if it.get("desc") else []
        vsize = 24
        while tw(value, vsize) > CONTENT_W - 34 and vsize > 15:
            vsize -= 1
        h = 14 + 18 + 8 + vsize + 8 + (len(desc_lines) * 19 if desc_lines else 0) + 14
        out.append(_rect(PAD, y, CONTENT_W, h, 12, C["bg_soft"], C["line"]))
        out.append(f'<rect x="{PAD}" y="{y}" width="5" height="{h}" rx="2.5" fill="{C["primary"]}"/>')
        x0 = PAD + 16
        out.append(_t(x0, y + 22, label, 13.5, C["primary_dark"], 700))
        out.append(_t(x0, y + 22 + 8 + vsize, value, vsize, C["text"], 800))
        ty = y + 22 + 8 + vsize + 8
        for ln in desc_lines:
            ty += 14
            out.append(_t(x0, ty, ln, 14, C["sub"], 400))
            ty += 5
        y += h + 10
    return y - 4


def _list(out, items, y, cfg):
    for i, it in enumerate(items, 1):
        title_lines = wrap(it.get("title", ""), 15.5, CONTENT_W - 38, 2)
        desc_lines = wrap(it.get("desc", ""), 14, CONTENT_W - 38, 3) if it.get("desc") else []
        h = 19 + len(title_lines) * 21 + (2 + len(desc_lines) * 17 if desc_lines else 0) + 12
        chip = f'<rect x="{PAD}" y="{y + 1}" width="26" height="26" rx="8" fill="{C["primary_soft"]}" stroke="{C["primary_line"]}" stroke-width="1"/>'
        out.append(chip)
        out.append(_t(PAD + 13, y + 19, str(it.get("num", i)), 13, C["primary_dark"], 800, "middle"))
        tx = PAD + 36
        ty = y + 19
        for ln in title_lines:
            out.append(_t(tx, ty, ln, 15.5, C["text"], 700))
            ty += 21
        for ln in desc_lines:
            ty += 2
            out.append(_t(tx, ty, ln, 14, C["sub"], 400))
            ty += 17
        y += h
    return y + 4


def _grid(out, items, y, cfg):
    cols = int(cfg.get("cols") or 4)
    gap = 8
    cell_w = (CONTENT_W - gap * (cols - 1)) / cols
    has_sub = any(it.get("sub") for it in items)
    cell_h = 56 if has_sub else 42
    rows = math.ceil(len(items) / cols)
    for idx, it in enumerate(items):
        r, c = divmod(idx, cols)
        x = PAD + c * (cell_w + gap)
        top = y + r * (cell_h + gap)
        tone = it.get("tone", "plain")
        if tone == "accent":
            fill, stroke, label_c, sub_c = C["accent_soft"], C["accent_line"], C["accent_text"], C["accent_strong"]
        elif tone == "primary":
            fill, stroke, label_c, sub_c = C["primary_soft"], C["primary_line"], C["primary_dark"], C["primary"]
        elif tone == "success":
            fill, stroke, label_c, sub_c = C["success_soft"], C["success_line"], C["success"], C["success"]
        else:
            fill, stroke, label_c, sub_c = C["bg_soft"], C["line"], C["text"], C["muted"]
        out.append(_rect(x, top, cell_w, cell_h, 10, fill, stroke))
        label = it.get("label", "")
        lsize = 14.5
        while tw(label, lsize) > cell_w - 10 and lsize > 10:
            lsize -= 0.5
        base_y = top + (21 if has_sub else 27)
        out.append(_t(x + cell_w / 2, base_y, label, lsize, label_c, 700, "middle"))
        if it.get("sub"):
            out.append(_t(x + cell_w / 2, top + cell_h - 9, it["sub"], 11.5, sub_c, 700, "middle"))
    return y + rows * (cell_h + gap) - gap + 8


RENDERERS = {
    "stat": _stat,
    "steps": _steps,
    "timeline": _timeline,
    "rank": _rank,
    "cards": _cards,
    "list": _list,
    "grid": _grid,
    "table": None,  # 아래에서 정의
}


def _table(out, items, y, cfg):
    """한글 비교표(최대 4열) — columns + rows. highlight_col(1부터)는 강조 열.

    정렬 규칙(2026-12-27 통일):
    - 모든 셀을 행 높이의 세로 정중앙에 둔다(한글 글리프 시각 중심 = 기준선 위 0.375em).
    - 첫 열(행 제목)은 왼쪽, 짧은 값 열은 가운데, 긴 숫자 열은 오른쪽, 긴 문장 열은 왼쪽.
    - 헤더는 그 열의 본문 정렬을 그대로 따라 통일감을 유지한다.
    """
    cols = [str(c) for c in ((cfg.get("columns") or []))][:4]
    rows = [[str(c) for c in r][:len(cols)] for r in (cfg.get("rows") or []) if r]
    if len(cols) < 2 or not rows:
        return _list(out, items, y, cfg)
    n = len(cols)
    head_size = 12.0
    body_size = 12.5
    pad_x = 9.0
    head_pad_y = 9.0
    body_pad_y = 9.0
    head_line_h = 16.0
    body_line_h = 17.0
    baseline_shift = 0.375  # 한글 글리프 시각 중심까지의 기준선 거리(em)
    short_w = body_size * 7.6    # 이 폭 이하의 짧은 값은 가운데 정렬
    num_re = re.compile(
        r"^[+\-±]?(?:\d[\d,]*(?:\.\d+)?\s*(?:만|천|억|조)?\s*)+"
        r"(?:원|%|개|명|건|일|년|개월|회|점|배|위|시간|분|초|호|차|개소|곳|℃|도)?$"
    )

    def is_num(text):
        return bool(num_re.match(str(text).strip()))

    def col_align(ci):
        if ci == 0:
            return "left"
        vals = [str(r[ci]).strip() for r in rows if ci < len(r) and str(r[ci]).strip()]
        if not vals:
            return "center"
        if max(tw(v, body_size) for v in vals) <= short_w:
            return "center"
        if all(is_num(v) for v in vals):
            return "right"
        return "left"

    aligns = [col_align(ci) for ci in range(n)]
    anchors = {"left": "start", "center": "middle", "right": "end"}
    weights = []
    for ci in range(n):
        texts = [cols[ci]] + [(r[ci] if ci < len(r) else "") for r in rows]
        m = max(tw(t, head_size if i == 0 else body_size) for i, t in enumerate(texts))
        weights.append(max(44.0, min(m, 140.0)) + 2 * pad_x)
    total = sum(weights) or 1.0
    widths = [CONTENT_W * w / total for w in weights]
    xs = [PAD]
    for w in widths[:-1]:
        xs.append(xs[-1] + w)
    hl = cfg.get("highlight_col")
    try:
        hl = int(hl) if hl else None
    except (TypeError, ValueError):
        hl = None

    def row_lines(cells, fs):
        return [wrap(cells[ci] if ci < len(cells) else "", fs, widths[ci] - 2 * pad_x, 3) for ci in range(n)]

    def draw(cells, top, head=False, stripe=False):
        fs = head_size if head else body_size
        lh = head_line_h if head else body_line_h
        py = head_pad_y if head else body_pad_y
        sets = row_lines(cells, fs)
        lines = max(1, max(len(s) for s in sets))
        h = lines * lh + 2 * py
        if head:
            out.append(_rect(PAD, top, CONTENT_W, h, 8, C["primary"]))
        elif stripe:
            out.append(_rect(PAD, top, CONTENT_W, h, 6, C["bg_soft"]))
        for ci in range(n):
            fill = "#ffffff" if head else (C["primary_dark"] if (hl and ci == hl - 1) or ci == 0 else C["sub"])
            weight = 800 if head or ci == 0 or (hl and ci == hl - 1) else 400
            al = aligns[ci]
            if al == "center":
                tx = xs[ci] + widths[ci] / 2
            elif al == "right":
                tx = xs[ci] + widths[ci] - pad_x
            else:
                tx = xs[ci] + pad_x
            for li, ln in enumerate(sets[ci] or [""]):
                if not ln:
                    continue
                baseline = top + py + li * lh + lh / 2 + fs * baseline_shift
                out.append(_t(tx, baseline, ln, fs, fill, weight, anchors[al]))
        return top + h

    y2 = draw(cols, y, head=True)
    for ri, r in enumerate(rows):
        y2 = draw(r, y2, head=False, stripe=(ri % 2 == 1))
        out.append(f'<line x1="{PAD}" y1="{y2:.1f}" x2="{W - PAD}" y2="{y2:.1f}" '
                   f'stroke="{C["line"]}" stroke-width="1"/>')
    return y2 + 8


RENDERERS["table"] = _table


def build_svg(diagram: dict, section_label: str = "") -> tuple[str, int, int]:
    """diagram 스펙(dict)으로 SVG 문자열과 (width, height)를 돌려준다."""
    dtype = diagram.get("type", "list")
    title = diagram.get("title", "")
    subtitle = diagram.get("subtitle")
    note = diagram.get("note")
    items = diagram.get("items") or []

    out: list[str] = []
    y = _header(out, section_label, title, subtitle)
    renderer = RENDERERS.get(dtype, _list)
    y = renderer(out, items, y, diagram)

    if note:
        y += 6
        for ln in wrap(note, 12.5, CONTENT_W, 3):
            out.append(_t(PAD, y + 12, ln, 12.5, C["muted"], 400))
            y += 17

    y += 12
    out.append(f'<line x1="{PAD}" y1="{y:.1f}" x2="{W - PAD}" y2="{y:.1f}" stroke="{C["line"]}" stroke-width="1"/>')
    out.append(_t(W - PAD, y + 17, "생활콕 · koktip.com", 11.5, C["muted"], 400, "end"))
    y += 28
    height = int(math.ceil(y))

    alt = diagram.get("alt") or title
    desc = subtitle or note or title
    body = "\n".join(out)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {height}" width="{W}" height="{height}" '
        f'role="img" aria-labelledby="diagram-title diagram-desc" font-family="{FONT}">\n'
        f'<title id="diagram-title">{esc(alt)}</title>\n'
        f'<desc id="diagram-desc">{esc(desc)}</desc>\n'
        f'<rect x="0.5" y="0.5" width="{W - 1}" height="{height - 1}" rx="14" fill="{C["bg"]}" stroke="{C["line"]}" stroke-width="1"/>\n'
        f'{body}\n'
        f'</svg>\n'
    )
    return svg, W, height
