#!/usr/bin/env python3
"""쇼츠 영상 조립 — 검은 배경(#000000) + 흰 pill + 노랑 배너 + 세로 정중앙 표/이미지 + 자막 카드 + 푸터.

FFmpeg + Pillow 로 1080×1920 · 30fps · H.264 + AAC · +faststart mp4 를 만든다.
템플릿은 2026-12-27 최종 기준판(hometown_love_shorts_final_zephyr.mp4)과 동일한 배치·색이다.
"""
from __future__ import annotations

import json
import subprocess
import sys
import wave
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

try:
    from . import config
    from . import svg_raster
except ImportError:  # 스크립트로 직접 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import config  # type: ignore[no-redef]
    import svg_raster  # type: ignore[no-redef]

W, H, FPS = config.W, config.H, config.FPS
FX, FY, FW, FH = config.FX, config.FY, config.FW, config.FH
FRAME_ASPECT = config.FRAME_ASPECT

DEFAULT_MOTION = {
    "cover": [(0.62, 0.52, 1.02), (0.64, 0.47, 1.12)],
    "photo": [(0.50, 0.55, 1.00), (0.58, 0.52, 1.12)],
    "diagram": [(0.50, 0.47, 1.00), (0.50, 0.51, 1.05)],
    "outro": [(0.50, 0.50, 1.00), (0.50, 0.50, 1.07)],
}

_font_cache: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}


def font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    key = (weight, size)
    if key not in _font_cache:
        _font_cache[key] = ImageFont.truetype(config.resolve_font(weight), size)
    return _font_cache[key]


def _vgrad(w: int, h: int, top: tuple, bot: tuple) -> Image.Image:
    arr = np.zeros((h, w, 3), dtype=np.float32)
    for c in range(3):
        arr[:, :, c] = np.linspace(top[c], bot[c], h)[:, None]
    return Image.fromarray(arr.astype(np.uint8), "RGB")


# ---------------------------------------------------------------- 카드 자산
def make_outro_card(out_path: str | Path) -> Path:
    w, h = 1200, 900
    img = _vgrad(w, h, (255, 226, 102), (255, 196, 0)).convert("RGBA")
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    d.ellipse([-160, 560, 400, 1120], fill=(255, 255, 255, 55))
    d.ellipse([860, -200, 1400, 340], fill=(255, 255, 255, 60))
    img = Image.alpha_composite(img, ov)
    d = ImageDraw.Draw(img)
    d.text((600, 250), config.BRAND_NAME, font=font("black", 215), fill=config.NAVY, anchor="mm")
    d.text((600, 408), config.BRAND_DOMAIN, font=font("bold", 64), fill=(11, 27, 58, 255), anchor="mm")
    pill_txt = "프로필·설명란에서 확인"
    pf = font("bold", 58)
    tw = pf.getlength(pill_txt)
    pw_, ph_ = int(tw + 100), 112
    d.rounded_rectangle([600 - pw_ // 2, 500, 600 + pw_ // 2, 500 + ph_], radius=56, fill=config.NAVY)
    d.text((600, 500 + ph_ // 2 + 2), pill_txt, font=pf, fill=config.YELLOW, anchor="mm")
    d.polygon([(565, 672), (635, 672), (635, 742), (688, 742), (600, 838), (512, 742), (565, 742)], fill=config.NAVY)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(out)
    return out


def table_row_bounds(svg_path: str | Path) -> list[tuple[float, float]]:
    """도표 SVG 가 표(type=table)면 헤더 아래 데이터 행 경계(top,bottom) 목록을, 아니면 [] 를 돌려준다."""
    try:
        root = ET.parse(str(svg_path)).getroot()
    except Exception:  # noqa: BLE001
        return []
    ns = "{http://www.w3.org/2000/svg}"
    head = None
    lines: list[float] = []
    for el in root:
        tag = el.tag.replace(ns, "")
        if tag == "rect" and (el.attrib.get("fill") or "").lower() == "#1d4ed8":
            head = el
            break
    if head is None:
        return []
    for el in root:
        tag = el.tag.replace(ns, "")
        if tag == "line" and (el.attrib.get("stroke") or "").lower() == "#e5e7eb":
            lines.append(float(el.attrib.get("y1", 0)))
    top = float(head.attrib.get("y", 0)) + float(head.attrib.get("height", 0))
    ys = sorted(y for y in lines if y > top)
    bounds = []
    for y in ys:
        bounds.append((top, y))
        top = y
    # 마지막 줄(푸터 구분선)까지의 여백은 데이터 행이 아니므로 제외한다(행 높이의 65% 미만).
    if len(bounds) >= 3:
        heights = sorted(b - a for a, b in bounds)
        median = heights[len(heights) // 2]
        bounds = [(a, b) for a, b in bounds if (b - a) >= median * 0.65]
    return bounds


def make_diagram_images(post: dict, work_dir: Path, hl_sets: list[tuple[int, ...]], *, log=print) -> dict[tuple[int, ...], Path]:
    """본문 도표 SVG → 검은 배경 패딩 PNG(+ 요청된 데이터 행 노랑 강조)."""
    svg = post["images"].get("diagram")
    result: dict[tuple[int, ...], Path] = {}
    if not svg:
        return result
    svg_path = Path(svg)
    diag_png = work_dir / "assets" / "diagram-1.png"
    if not diag_png.is_file():
        svg_raster.rasterize_svg(svg_path, diag_png)
    diag = Image.open(diag_png).convert("RGB")
    pad_w = int(round(diag.height * FRAME_ASPECT))
    base = Image.new("RGB", (max(pad_w, diag.width), diag.height), config.BLACK)
    offset_x = (base.width - diag.width) // 2
    base.paste(diag, (offset_x, 0))
    vb_w = (post.get("diagram_viewbox") or (400.0, 0.0))[0] or 400.0
    scale = diag.width / float(vb_w)
    ox_units = offset_x / scale
    bounds = table_row_bounds(svg_path) if post.get("diagram_is_table") else []

    for hl in hl_sets:
        name = "diagram_plain.png" if not hl else "diagram_hl_" + "_".join(str(i) for i in hl) + ".png"
        out = work_dir / "assets" / name
        img = base.copy()
        valid = [i for i in hl if 0 <= i < len(bounds)]
        if valid:
            ov = Image.new("RGBA", img.size, (0, 0, 0, 0))
            d = ImageDraw.Draw(ov)
            inset = 1.5
            for row_idx in valid:
                y0u, y1u = bounds[row_idx]
                box = [int((ox_units + 18) * scale), int((y0u + inset) * scale),
                       int((ox_units + vb_w - 18) * scale), int((y1u - inset) * scale)]
                d.rounded_rectangle(box, radius=int(10 * scale), fill=(255, 212, 59, 60),
                                    outline=(255, 170, 0, 255), width=max(6, int(2.0 * scale)))
            img = Image.alpha_composite(img.convert("RGBA"), ov).convert("RGB")
        out.parent.mkdir(parents=True, exist_ok=True)
        img.save(out)
        result[hl] = out
        log(f"[render] asset {name} ({img.size[0]}x{img.size[1]})")
    return result


def prepare_scene_assets(script: dict, post: dict, work_dir: Path, *, log=print) -> dict[str, dict]:
    """컷별 이미지 경로·모션·배지·강조어를 준비한다."""
    diag_cuts = [c for c in script["cuts"] if c["image"] == "diagram"]
    hl_sets = [tuple(c.get("highlight_rows") or []) for c in diag_cuts] or [()]
    diag_map = make_diagram_images(post, work_dir, hl_sets, log=log) if post["images"].get("diagram") else {}
    outro = make_outro_card(work_dir / "assets" / "card_outro.png")

    styles: dict[str, dict] = {}
    for c in script["cuts"]:
        cid, img_key = c["id"], c["image"]
        if img_key == "outro":
            img_path, motion_kind = outro, "outro"
        elif img_key == "diagram":
            hl = tuple(c.get("highlight_rows") or [])
            img_path = diag_map.get(hl) or diag_map.get(()) or next(iter(diag_map.values()))
            motion_kind = "diagram"
        elif img_key == "cover" and post["images"].get("cover"):
            img_path, motion_kind = Path(post["images"]["cover"]), "cover"
        elif post["images"].get(img_key):
            img_path, motion_kind = Path(post["images"][img_key]), "photo"
        elif post["images"].get("cover"):
            img_path, motion_kind = Path(post["images"]["cover"]), "cover"
        else:
            raise FileNotFoundError(f"글 {post['slug']} 에 쓸 이미지가 없습니다")
        chip = c.get("chip")
        bg = config.CHIP_COLORS.get(c.get("chip_color") or "blue", config.BLUE) if chip else None
        styles[cid] = {
            "image": Path(img_path),
            "motion": DEFAULT_MOTION[motion_kind],
            "chip": chip,
            "chip_bg": bg,
            "hl": [list(st.get("hl") or []) for st in c.get("steps") or []],
        }
    return styles


# ---------------------------------------------------------------- 타임라인/오디오
def build_timeline(meta: dict, lead: float = config.LEAD, gap: float = config.GAP, tail: float = config.TAIL):
    t = lead
    out = []
    for sc in meta["scenes"]:
        dur = float(sc["duration"])
        out.append({"id": sc["id"], "tts_text": sc.get("tts_text", ""), "start": round(t, 3),
                    "end": round(t + dur, 3), "dur": dur, "steps": sc["steps"]})
        t += dur + gap
    total = round(t - gap + tail, 3)
    return out, total


def timeline_plan(meta: dict, *, pad: float = config.END_PAD_SEC) -> dict:
    """타임라인·패딩·A/V 계획 — 패딩 전 A/V 차이 ≤0.05s 확인 후 영상·오디오를 함께 0.2s 연장한다."""
    timeline, pre = build_timeline(meta)
    n_pre = int(round(pre * FPS))
    av_diff_pre = round(abs(n_pre / FPS - pre), 4)
    if av_diff_pre > config.AV_MAX_DIFF_SEC:
        raise RuntimeError(f"렌더 A/V 길이차 {av_diff_pre:.3f}s > {config.AV_MAX_DIFF_SEC}s (패딩 전)")
    total = round(pre + pad, 3)
    nframes = int(round(total * FPS))
    av_diff_post = round(abs(nframes / FPS - total), 4)
    return {"timeline": timeline, "duration_prepad": pre, "pad_sec": pad, "total": total,
            "av_diff_pre": av_diff_pre, "av_diff_post": av_diff_post, "nframes": nframes}


def decode_pcm(path: Path) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "s16le", "-ac", "2", "-ar", str(config.MIX_SR), "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.int16).reshape(-1, 2)


def level_match(pcm: np.ndarray, target_db: float = config.MIX_LEVEL_DB) -> np.ndarray:
    xf = pcm.astype(np.float32).mean(axis=1)
    w = config.MIX_SR // 50
    n = len(xf) // w
    if n == 0:
        return pcm
    fr = np.sqrt(np.mean(xf[: n * w].reshape(n, w) ** 2, axis=1) + 1e-9)
    voiced = fr[fr > 32768 * 10 ** (-35 / 20)]
    if len(voiced) == 0:
        return pcm
    rms = float(np.sqrt(np.mean(voiced ** 2)))
    gain = (32768 * 10 ** (target_db / 20)) / rms
    return np.clip(pcm.astype(np.float32) * gain, -32767, 32767).astype(np.int16)


def mix_audio(timeline: list[dict], total: float, audio_dir: Path) -> Path:
    sr = config.MIX_SR
    buf = np.zeros((int(round(total * sr)), 2), dtype=np.int16)
    for sc in timeline:
        src = Path(sc.get("wav") or (audio_dir / f"{sc['id']}.wav"))
        if not src.is_file():
            src = audio_dir / f"{sc['id']}.wav"
        pcm = level_match(decode_pcm(src))
        st = int(round(sc["start"] * sr))
        en = min(len(buf), st + len(pcm))
        buf[st:en] = pcm[: en - st]
    raw_wav = audio_dir / "raw_mix.wav"
    with wave.open(str(raw_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(buf.tobytes())
    norm = audio_dir / "narration_norm.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(raw_wav), "-af", config.LOUDNORM,
                    "-ar", str(sr), "-ac", "2", "-c:a", "pcm_s16le", str(norm)], check=True)
    return norm


# ---------------------------------------------------------------- 정적 레이어
def _fit_font(weight: str, text: str, start: int, min_size: int, max_w: int):
    size = start
    while size > min_size:
        f = font(weight, size)
        if f.getlength(text) <= max_w:
            return f, size
        size -= 2
    return font(weight, min_size), min_size


def make_base(top_pill: str, banner: str) -> Image.Image:
    base = Image.new("RGBA", (W, H), config.BLACK + (255,))
    d = ImageDraw.Draw(base)
    # 상단 pill — 흰색 pill + 검정 글자
    pf, _ = _fit_font("bold", top_pill, 36, 24, W - 120)
    tw = pf.getlength(top_pill)
    pw, ph = int(tw + 76), 64
    py0 = 110
    d.rounded_rectangle([(W - pw) // 2, py0, (W + pw) // 2, py0 + ph], radius=32, fill=config.WHITE)
    d.text((W // 2, py0 + ph // 2 + 1), top_pill, font=pf, fill=config.BLACK, anchor="mm")
    # 메인 배너 — 노랑 배너 + 검정 글자
    bf, _ = _fit_font("black", banner, config.BANNER_FONT_MAX, config.BANNER_MIN_FONT, config.BANNER_MAX_W)
    bw = bf.getlength(banner)
    bx0, bx1, by0, by1 = (W - (bw + 96)) / 2, (W + (bw + 96)) / 2, 190, 306
    d.rounded_rectangle([bx0, by0, bx1, by1], radius=28, fill=config.YELLOW)
    d.text((W // 2, (by0 + by1) // 2 + 2), banner, font=bf, fill=config.BLACK, anchor="mm")
    # 하단 브랜드 — 생활콕(노랑) · koktip.com(흰색)
    ff = font("bold", 32)
    lw, mw, rw = ff.getlength(config.BRAND_NAME), ff.getlength("  ·  "), ff.getlength(config.BRAND_DOMAIN)
    fx = (W - (lw + mw + rw)) / 2
    fy = 1578
    d.text((fx, fy), config.BRAND_NAME, font=ff, fill=config.YELLOW, anchor="lm")
    d.text((fx + lw, fy), "  ·  ", font=ff, fill=config.FOOT_DIM, anchor="lm")
    d.text((fx + lw + mw, fy), config.BRAND_DOMAIN, font=ff, fill=config.FOOT_LIGHT, anchor="lm")
    return base.convert("RGB")


def make_frame_border() -> Image.Image:
    ov = Image.new("RGBA", (FW, FH), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    d.rounded_rectangle([0, 0, FW - 1, FH - 1], radius=36, outline=(255, 255, 255, 95), width=4)
    return ov


def make_rounded_mask() -> Image.Image:
    m = Image.new("L", (FW, FH), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, FW - 1, FH - 1], radius=36, fill=255)
    return m


def make_chip(text: str, bg: tuple) -> Image.Image:
    f = font("bold", 38)
    tw = f.getlength(text)
    w, h = int(tw + 56), 68
    ov = Image.new("RGBA", (w + 24, h + 16), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    d.rounded_rectangle([0, 0, w, h], radius=34, fill=bg + (255,))
    d.ellipse([22, h // 2 - 6, 34, h // 2 + 6], fill=config.YELLOW)
    d.text((42, h // 2 + 1), text, font=f, fill=config.WHITE, anchor="lm")
    return ov


# ---------------------------------------------------------------- 자막 카드
def mark_highlights(line: str, hls: list[str]) -> list[bool]:
    marks = [False] * len(line)
    for hl in hls or []:
        if not hl:
            continue
        start = 0
        while True:
            i = line.find(hl, start)
            if i < 0:
                break
            for k in range(i, i + len(hl)):
                marks[k] = True
            start = i + len(hl)
    return marks


def render_caption(lines: list[str], hls: list[str]) -> Image.Image:
    size = config.CAP_MAX_FONT
    while True:
        f = font("black", size)
        maxw = max(f.getlength(ln) for ln in lines)
        if maxw <= config.CAP_MAX_W or size <= config.CAP_MIN_FONT:
            break
        size -= 2
    f = font("black", size)
    line_h = int(size * 1.24)
    pad_x, pad_y, gap_y = 48, 30, 6
    text_w = max(f.getlength(ln) for ln in lines)
    cw = int(text_w + pad_x * 2)
    ch = int(len(lines) * line_h + (len(lines) - 1) * gap_y + pad_y * 2)
    card = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    d = ImageDraw.Draw(card)
    d.rounded_rectangle([0, 0, cw - 1, ch - 1], radius=38, fill=config.CAP_FILL + (255,),
                        outline=config.CAP_OUTLINE, width=3)
    ascent, descent = f.getmetrics()
    for li, ln in enumerate(lines):
        lw = f.getlength(ln)
        x0 = (cw - lw) / 2
        y0 = pad_y + li * (line_h + gap_y)
        baseline = y0 + (line_h - (ascent + descent)) / 2 + ascent
        marks = mark_highlights(ln, hls)
        i = 0
        while i < len(ln):
            j = i
            while j < len(ln) and marks[j] == marks[i]:
                j += 1
            seg = ln[i:j]
            sx = x0 + f.getlength(ln[:i])
            d.text((sx, baseline), seg, font=f, fill=(config.YELLOW if marks[i] else config.WHITE), anchor="ls")
            i = j
    return card


# ---------------------------------------------------------------- 프레임 합성
def scene_at(t: float, timeline: list[dict], gap: float = config.GAP) -> dict:
    for sc in timeline:
        if t < sc["end"] + gap / 2:
            return sc
    return timeline[-1]


def local_progress(t: float, sc: dict) -> float:
    return min(1.0, max(0.0, (t - sc["start"]) / max(1e-6, sc["dur"])))


def crop_kb(img: Image.Image, motion, p: float) -> Image.Image:
    (cx0, cy0, z0), (cx1, cy1, z1) = motion
    e = p * p * (3 - 2 * p) * 0.35 + p * 0.65
    cx = cx0 + (cx1 - cx0) * e
    cy = cy0 + (cy1 - cy0) * e
    z = max(1.0, z0 + (z1 - z0) * e)
    iw, ih = img.size
    if iw / ih > FRAME_ASPECT:
        base_h, base_w = ih, ih * FRAME_ASPECT
    else:
        base_w, base_h = iw, iw / FRAME_ASPECT
    cw, ch = base_w / z, base_h / z
    left = min(max(cx * iw - cw / 2, 0), iw - cw)
    top = min(max(cy * ih - ch / 2, 0), ih - ch)
    return img.resize((FW, FH), Image.LANCZOS, box=(left, top, left + cw, top + ch))


def render_video(script: dict, meta: dict, post: dict, out_mp4: str | Path, work_dir: str | Path, *,
                 log=print) -> dict:
    work = Path(work_dir)
    out_mp4 = Path(out_mp4)
    styles = prepare_scene_assets(script, post, work, log=log)
    plan = timeline_plan(meta)
    timeline, total_prepad = plan["timeline"], plan["duration_prepad"]
    if total_prepad > config.MAX_SHORTS_SECONDS:
        raise RuntimeError(f"쇼츠 최대 길이({config.MAX_SHORTS_SECONDS}s) 초과: {total_prepad:.1f}s")
    av_diff_pre = plan["av_diff_pre"]
    # MP4 끝 0.2초 무음 패딩 — 영상·오디오를 함께 연장한다
    total = plan["total"]
    # meta.scenes 의 wav 경로를 그대로 타임라인에 넣는다
    wav_by_id = {s["id"]: s.get("wav", "") for s in meta["scenes"]}
    for sc in timeline:
        sc["wav"] = wav_by_id.get(sc["id"], "")
    audio_dir = Path(next((v for v in wav_by_id.values() if v), str(work / "audio"))).parent
    log(f"[render] total {total:.2f}s (pre-pad {total_prepad:.2f}s + pad {config.END_PAD_SEC}s), cuts={len(timeline)}")
    audio = mix_audio(timeline, total, audio_dir)

    base = make_base(script["top_pill"], script["banner"])
    mask = make_rounded_mask()
    border = make_frame_border()
    images = {cid: Image.open(st["image"]).convert("RGB") for cid, st in styles.items()}
    chips = {cid: (make_chip(st["chip"], st["chip_bg"]) if st.get("chip") else None) for cid, st in styles.items()}

    caps: dict[tuple[str, int], Image.Image] = {}
    for sc in timeline:
        style = styles[sc["id"]]
        for si, st in enumerate(sc["steps"]):
            hls = style["hl"][si] if si < len(style["hl"]) else []
            caps[(sc["id"], si)] = render_caption(st["lines"], hls)

    nframes = int(round(total * FPS))
    ff = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
         "-i", "-", "-i", str(audio), "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p",
         "-profile:v", "high", "-level", "4.1", "-r", str(FPS), "-c:a", "aac", "-b:a", "192k", "-ar", "44100",
         "-ac", "2", "-t", f"{total:.3f}", "-movflags", "+faststart", str(out_mp4)],
        stdin=subprocess.PIPE,
    )
    prog_y0, prog_y1 = 1518, 1526
    for fi in range(nframes):
        t = fi / FPS
        sc = scene_at(t, timeline)
        sid = sc["id"]
        style = styles[sid]
        p = local_progress(t, sc)
        frame = base.copy()
        img = crop_kb(images[sid], style["motion"], p)
        frame.paste(img, (FX, FY), mask)
        frame.paste(border, (FX, FY), border)
        chip = chips[sid]
        if chip is not None:
            frame.paste(chip, (FX, FY - 80), chip)
        st_idx = 0
        for si, st in enumerate(sc["steps"]):
            if t - sc["start"] >= st["start"] - 0.02:
                st_idx = si
        card = caps[(sid, st_idx)]
        step = sc["steps"][st_idx]
        dt = t - (sc["start"] + step["start"])
        slide = int(20 * max(0.0, 1 - dt / 0.14))
        cx = (W - card.width) // 2
        cy = config.CAP_ZONE_CENTER_Y - card.height // 2 + slide
        frame.paste(card, (cx, max(FY + FH + 24, cy)), card)
        d = ImageDraw.Draw(frame)
        d.rounded_rectangle([FX, prog_y0, FX + FW, prog_y1], radius=4, fill=config.PROG_TRACK)
        pw = int(FW * min(1.0, t / total))
        if pw > 4:
            d.rounded_rectangle([FX, prog_y0, FX + pw, prog_y1], radius=4, fill=config.YELLOW)
        ff.stdin.write(frame.tobytes())
        if fi % 300 == 0:
            log(f"[render] frame {fi}/{nframes}")
    ff.stdin.close()
    rc = ff.wait()
    if rc != 0 or not out_mp4.is_file():
        raise RuntimeError(f"ffmpeg 인코딩 실패 (rc={rc})")

    # 검수용 대표 프레임 캡처: 훅(컷1 첫 스텝) + 본문(가운데 컷 마지막 스텝)
    frames_dir = work / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    mid_idx = min(2, max(0, len(timeline) - 2))
    cap_points = {
        "verify_hook.png": round(timeline[0]["start"] + 0.55, 2),
        "verify_body.png": round(timeline[mid_idx]["start"] + timeline[mid_idx]["steps"][-1]["start"] + 0.45, 2),
    }
    frames = {}
    for name, sec in cap_points.items():
        out = frames_dir / name
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{sec}", "-i", str(out_mp4), "-frames:v", "1", str(out)],
                       check=True)
        frames[name] = str(out)
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration,size",
                            "-show_entries", "stream=codec_name,codec_type,width,height,duration", "-of", "json", str(out_mp4)],
                           capture_output=True, text=True, check=True)
    info = json.loads(probe.stdout or "{}")
    streams = info.get("streams") or []
    vstream = next((s for s in streams if s.get("width")), {})
    astream = next((s for s in streams if s.get("codec_type") == "audio"), {})
    try:
        av_diff_post = round(abs(float(vstream.get("duration") or 0) - float(astream.get("duration") or 0)), 4)
    except (TypeError, ValueError):
        av_diff_post = None
    if av_diff_post is not None and av_diff_post > config.AV_MAX_DIFF_SEC:
        raise RuntimeError(f"렌더 후 A/V 길이차 {av_diff_post:.3f}s > {config.AV_MAX_DIFF_SEC}s")
    return {
        "mp4": str(out_mp4), "duration": total, "duration_prepad": total_prepad, "pad_sec": config.END_PAD_SEC,
        "av_diff_pre": av_diff_pre, "av_diff_post": av_diff_post,
        "bytes": out_mp4.stat().st_size,
        "width": vstream.get("width"), "height": vstream.get("height"),
        "frames": frames, "timeline": [{"id": s["id"], "start": s["start"], "end": s["end"], "dur": s["dur"]} for s in timeline],
    }
