#!/usr/bin/env python3
"""대표 이미지용 1200×630 썸네일 카드 자체 생성(Pillow).

실사 사진을 쓰기 어려운 주제(사주·계산기·정책 숫자 등)나 사진 검색 실패 시 폴백으로 쓴다.
- 한글 폰트: 저장소에 번들한 OFL 폰트 assets/fonts/BlackHanSans-Regular.ttf
  (없으면 시스템 Noto Sans CJK KR을 찾는다 — 피클 없이 GitHub Actions에서도 동작)
- 색: docs/DESIGN_SYSTEM.md 토큰과 같은 값(주 색 #1d4ed8, 강조 #f59e0b 계열).
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
W, H = 1200, 630

FONT_CANDIDATES = (
    ROOT / "assets" / "fonts" / "BlackHanSans-Regular.ttf",
    Path("/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.ttf"),
    Path("/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.otf"),
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"),
)

C_PRIMARY = "#1d4ed8"
C_PRIMARY_DARK = "#1e40af"
C_PRIMARY_SOFT = "#eff6ff"
C_PRIMARY_LINE = "#dbeafe"
C_ACCENT_SOFT = "#fffbeb"
C_ACCENT_LINE = "#fde68a"
C_ACCENT_STRONG = "#92400e"
C_ACCENT_TEXT = "#78350f"
C_TEXT = "#111827"
C_SUB = "#374151"
C_MUTED = "#6b7280"
C_BG = "#f8fafc"
C_WHITE = "#ffffff"
C_LINE = "#e5e7eb"


def font_path() -> Path | None:
    for p in FONT_CANDIDATES:
        if p.is_file():
            return p
    return None


@lru_cache(maxsize=64)
def _font(size: int) -> ImageFont.FreeTypeFont:
    path = font_path()
    if path is None:
        return ImageFont.load_default()
    return ImageFont.truetype(str(path), size)


def text_width(draw: ImageDraw.ImageDraw, text: str, font) -> float:
    return draw.textlength(text, font=font)


def words_width(draw: ImageDraw.ImageDraw, text: str, font, gap: float) -> float:
    """어절 단위로 그린 폭(Black Han Sans의 넓은 공백 글자 대신 좁은 어절 간격을 쓴다)."""
    parts = str(text).split(" ")
    if not parts:
        return 0.0
    return sum(draw.textlength(p, font=font) for p in parts) + gap * (len(parts) - 1)


def draw_words(draw: ImageDraw.ImageDraw, xy: tuple[float, float], text: str, font, fill, gap_ratio: float = 0.3) -> None:
    x, y = xy
    gap = font.size * gap_ratio
    for i, part in enumerate(str(text).split(" ")):
        if i:
            x += gap
        draw.text((x, y), part, font=font, fill=fill)
        x += draw.textlength(part, font=font)


def wrap_text(draw: ImageDraw.ImageDraw, text: str, font, max_width: float) -> list[str]:
    """한국어 어절 단위 줄바꿈. 한 어절이 폭을 넘으면 글자 단위로 나눈다."""
    gap = font.size * 0.3
    words = str(text).split()
    lines: list[str] = []
    cur = ""
    for word in words:
        trial = word if not cur else cur + " " + word
        if words_width(draw, trial, font, gap) <= max_width:
            cur = trial
            continue
        if cur:
            lines.append(cur)
            cur = ""
        if words_width(draw, word, font, gap) <= max_width:
            cur = word
            continue
        piece = ""
        for ch in word:
            if draw.textlength(piece + ch, font=font) <= max_width:
                piece += ch
            else:
                if piece:
                    lines.append(piece)
                piece = ch
        cur = piece
    if cur:
        lines.append(cur)
    return lines


def _fit_title(draw: ImageDraw.ImageDraw, title: str, max_width: float, max_lines: int = 3,
               start: int = 66, floor: int = 44) -> tuple[ImageFont.FreeTypeFont, list[str], int]:
    size = start
    while size >= floor:
        font = _font(size)
        lines = wrap_text(draw, title, font, max_width)
        if len(lines) <= max_lines:
            return font, lines, size
        size -= 4
    font = _font(floor)
    lines = wrap_text(draw, title, font, max_width)
    return font, lines[:max_lines], floor


def _fit_single(draw: ImageDraw.ImageDraw, text: str, max_width: float, start: int, floor: int = 28):
    size = start
    while size >= floor:
        font = _font(size)
        if text_width(draw, text, font) <= max_width:
            return font, size
        size -= 2
    return _font(floor), floor


def render_card(*, title: str, badge: str, highlight: str | None = None,
                highlight_label: str | None = None, subtitle: str | None = None,
                footer: str = "saenghwalkok.pages.dev", brand: str = "생활콕") -> Image.Image:
    """1200×630 대표 카드 이미지를 그려 PIL.Image로 돌려준다."""
    img = Image.new("RGB", (W, H), C_BG)
    d = ImageDraw.Draw(img)

    # 왼쪽 브랜드 리본 + 얇은 하단 라인
    d.rectangle([0, 0, 16, H], fill=C_PRIMARY)
    d.rectangle([16, H - 8, W, H], fill=C_PRIMARY_LINE)

    x = 64
    max_text_w = W - x - 64  # 1072

    # 섹션 배지 (알약)
    badge_font = _font(26)
    bw = int(words_width(d, badge, badge_font, badge_font.size * 0.3)) + 48
    d.rounded_rectangle([x, 50, x + bw, 100], radius=25, fill=C_PRIMARY_SOFT, outline=C_PRIMARY_LINE, width=2)
    draw_words(d, (x + 24, 62), badge, badge_font, C_PRIMARY_DARK)

    # 제목
    y = 128
    tfont, lines, tsize = _fit_title(d, title, max_text_w)
    line_h = int(tsize * 1.26)
    for ln in lines:
        draw_words(d, (x, y), ln, tfont, C_TEXT)
        y += line_h
    y += 6

    # 부제(선택)
    if subtitle:
        sfont = _font(30)
        sub_lines = wrap_text(d, subtitle, sfont, max_text_w)[:2]
        for sl in sub_lines:
            draw_words(d, (x, y + 4), sl, sfont, C_SUB)
            y += 40
        y += 6

    # 강조 숫자 박스(선택) — 남는 공간 안에 들어갈 때만
    bottom_limit = H - 110  # 브랜드 줄 위까지
    if highlight:
        hlabel_font = _font(26)
        hfont, hsize = _fit_single(d, highlight, max_text_w - 64, start=86, floor=44)
        box_top = y + 14
        label_h = 36 if highlight_label else 0
        box_h = 24 + label_h + hsize + 26
        if box_top + box_h <= bottom_limit:
            d.rounded_rectangle([x, box_top, x + max_text_w, box_top + box_h], radius=24,
                                fill=C_ACCENT_SOFT, outline=C_ACCENT_LINE, width=3)
            ty = box_top + 20
            if highlight_label:
                draw_words(d, (x + 30, ty), highlight_label, hlabel_font, C_ACCENT_STRONG)
                ty += label_h
            draw_words(d, (x + 30, ty - 4), highlight, hfont, C_ACCENT_TEXT, gap_ratio=0.18)
        else:
            # 자리가 모자라면 강조 문구를 부제처럼 한 줄로
            small, _ = _fit_single(d, highlight, max_text_w, start=44, floor=30)
            d.text((x, bottom_limit - 54), highlight, font=small, fill=C_ACCENT_TEXT)

    # 브랜드 줄
    by = H - 92
    d.rounded_rectangle([x, by, x + 56, by + 56], radius=14, fill=C_PRIMARY)
    mark_font = _font(30)
    mw = text_width(d, "콕", mark_font)
    d.text((x + (56 - mw) / 2, by + 10), "콕", font=mark_font, fill=C_WHITE)
    brand_font = _font(34)
    d.text((x + 72, by + 9), brand, font=brand_font, fill=C_PRIMARY_DARK)
    foot_font = _font(24)
    fw = text_width(d, footer, foot_font)
    d.text((W - 64 - fw, by + 16), footer, font=foot_font, fill=C_MUTED)

    return img


def save_card(img: Image.Image, path: Path, *, as_png: bool = True) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if as_png:
        img.save(path, format="PNG", optimize=True)
    else:
        img.save(path, format="JPEG", quality=88, optimize=True, progressive=True)
    return path


def render_og_default(*, site_name: str = "생활콕", tagline: str = "생활·알뜰·세금·경제 정보를 콕 집어 드립니다",
                      subtitle: str = "지원금 · 생활 캘린더 · 금융 일정 · 운세 · 무료 도구",
                      footer: str = "saenghwalkok.pages.dev") -> Image.Image:
    return render_card(title=tagline, badge=f"{site_name} · 대한민국 생활정보 블로그", subtitle=subtitle,
                       footer=footer, brand=site_name)
