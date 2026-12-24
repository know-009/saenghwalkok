#!/usr/bin/env python3
"""생활콕 이미지 파이프라인 — 글마다 AI 맞춤 이미지 2~3장(대표 1 + 본문 1~2) + 도표 1장.

흐름:
  1) resolve_spec: data/media_specs.json의 큐레이션 스펙(없으면 자동 스펙)
     - 대표 이미지는 기본 'ai' — 글 제목·요약·소개(H2)로 만든 영문 프롬프트로 무료 AI 생성.
     - 무검수 Wikimedia 검색(SECTION_DEFAULT_QUERIES)은 제거했다.
       외부 실사 사진은 스펙에 파일을 수동 지정(`file`)한 경우에만 쓰고, 내려받은 이미지를
       Gemini 비전으로 주제 일치 판정(topic_check=pass)해서 통과한 것만 허용한다.
       실패하면 AI 대표 이미지로 대체한다.
  2) ensure_cover / ensure_photos: 무료 AI 생성(Cloudflare Workers AI FLUX → HF FLUX Space →
     Pollinations 폴백) + 품질 검사(엔트로피·표준편차) + Gemini 비전 주제 검수. 부적합 시 재생성.
       - cover.jpg 1200×630 / photo-1.jpg·photo-2.jpg 1024×576(16:9)
  3) ensure_diagram: 글 핵심 내용을 담은 반응형 SVG 인포그래픽(400px viewBox)
  4) 매니페스트(assets/images/posts/manifest.json) 갱신 — 모든 이미지의 크기·alt·생성 경로·검수 기록·SHA-256
  5) 마크다운 front matter에 cover_image, 본문 H2 사이에 겹치지 않게 사진·도표 이미지 줄 삽입(멱등)

사용법:
    python3 scripts/media/pipeline.py --all
    python3 scripts/media/pipeline.py --slug 2027-minimum-wage --force
    python3 scripts/media/pipeline.py --stats
    python3 scripts/media/pipeline.py --og-default
"""
from __future__ import annotations

import argparse
import hashlib
import io
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from PIL import Image  # noqa: E402

from media import ai_image, diagrams, manifest as mf, sources, thumbs  # noqa: E402

KST = timezone(timedelta(hours=9))
SECTION_LABELS = {
    "calendar": "생활정보 캘린더",
    "subsidy": "지원금·정책",
    "trend": "트렌드 해결법",
    "schedule": "금융·일정",
    "fortune": "운세·꿈해몽",
    "tools": "무료 도구",
}
SECTIONS = ("calendar", "subsidy", "trend", "schedule", "fortune", "tools")

COVER_W, COVER_H = 1200, 630
COVER_GEN_W, COVER_GEN_H = 1216, 640      # 1200×630 비율(1.905)에 맞춘 생성 크기 → 중앙 크롭
PHOTO_W, PHOTO_H = 1024, 576              # 16:9
PHOTO_GEN_W, PHOTO_GEN_H = 1024, 576
MAX_BODY_PHOTOS = 2
MIN_BODY_PHOTOS = 1
PHOTO_COUNT_H2_THRESHOLD = 7              # 본문 H2가 이만큼 많으면 본문 사진 2장

FM_RE = re.compile(r"^---\n(.*?)\n---\n", re.S)
DIRECTIVE_RE = re.compile(r'^!\[([^\]]*)\]\((\S+?)(?:\s+"([^"]*)")?\)\s*$')
H2_RE = re.compile(r"^##\s+")
FAQ_RE = re.compile(r"자주\s*묻는\s*질문")

# 주제 키워드 → 영문 장면 힌트(Gemini 기획이 실패했을 때 쓰는 폴백 프롬프트용)
KEYWORD_EN = {
    "정기예금": "bank deposit savings", "예금": "bank savings", "적금": "installment savings",
    "금리": "interest rate", "최저임금": "minimum wage", "지원금": "government grant",
    "보조금": "subsidy", "캘린더": "monthly calendar", "설날": "Korean Lunar New Year",
    "공모주": "stock IPO", "공시": "corporate disclosure", "주식": "stock market",
    "세금": "tax", "보험료": "insurance premium", "연말정산": "year-end tax settlement",
    "꿈": "dream", "삼재": "samjae fortune", "사주": "saju fortune", "운세": "daily fortune",
    "건강보험": "national health insurance", "난방비": "home heating", "전기요금": "electricity bill",
    "육아": "childcare", "출산": "birth", "월세": "monthly rent", "정책": "government policy",
    "복지부": "welfare policy", "대출": "loan", "계산기": "calculator", "일진": "daily almanac",
    "공휴일": "public holiday", "IPO": "stock IPO", "연금": "pension", "휴가": "vacation",
}
SECTION_SCENES = {
    "calendar": [
        "a blank paper desk calendar next to a cup of coffee and a small green plant on a wooden desk in soft morning light",
        "a cozy home entryway with a tote bag and neatly arranged shoes near the door, warm morning sunlight",
        "a bright kitchen table with a bowl of tangerines and a simple teapot, gentle daylight",
    ],
    "subsidy": [
        "a small ceramic house model next to a plain folder of documents and a pen on a clean wooden desk",
        "a bright public service hall interior with a wooden bench and a potted plant, no signs or screens",
        "hands holding a set of house keys over a wooden table, soft natural light",
    ],
    "trend": [
        "a warm cup of coffee on a cafe table by a window with soft daylight and a blurred street outside",
        "an open blank notebook and a pen on a wooden desk near a sunlit window with a green plant",
        "a quiet apartment balcony at dusk with small potted plants and warm string lights",
    ],
    "schedule": [
        "a clear glass jar filled with coins next to a small green plant on a wooden desk, soft daylight",
        "stacked coins and a simple ceramic piggy bank on a clean wooden table, warm light",
        "a tidy desk with a closed plain notebook, a coin jar and a house key, morning light",
    ],
    "fortune": [
        "a serene Korean river valley at sunrise with soft mist and golden light, wide landscape",
        "a full moon rising over a traditional Korean tiled roof, calm night sky, deep blue tones",
        "a blooming plum branch in a small vase on a wooden table by a sunlit window",
    ],
    "tools": [
        "a simple calculator, a pencil and a blank notebook on a clean wooden desk, soft daylight",
        "a smartphone resting next to a cup of tea and a small green plant on a wooden table",
        "a tidy desk corner with a calculator, coins and a tiny potted succulent, warm daylight",
    ],
}


def today_kst() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d")


def clean_inline(text: str) -> str:
    """이미지 alt·캡션용 한 줄 텍스트 — 마크다운 이미지 문법을 깨는 문자를 지운다."""
    s = str(text or "").replace("\n", " ")
    for ch in '[]()"':
        s = s.replace(ch, " ")
    return " ".join(s.split()).strip()


def directive(alt: str, url: str, caption: str = "") -> str:
    alt = clean_inline(alt)
    caption = clean_inline(caption)
    if caption and caption[-1] not in ".!?":
        caption += "."
    return f"![{alt}]({url}" + (f' "{caption}"' if caption else "") + ")"


# ---------------------------------------------------------------------------
# 스펙 해석 (큐레이션 → 없으면 자동)
# ---------------------------------------------------------------------------

def auto_cover(front: dict, section: str) -> dict:
    """기본 대표 이미지는 AI 생성. 무검수 검색(queries)으로 외부 사진을 고르지 않는다."""
    return {"type": "ai"}


def auto_diagram(front: dict, section: str) -> dict:
    items = []
    for line in front.get("summary") or []:
        s = str(line).strip()
        if ":" in s:
            k, v = s.split(":", 1)
            items.append({"title": k.strip(), "desc": v.strip()})
        elif "：" in s:
            k, v = s.split("：", 1)
            items.append({"title": k.strip(), "desc": v.strip()})
        elif s:
            items.append({"title": s})
    if not items:
        items = [{"title": front.get("title", "")}]
    return {
        "type": "list",
        "title": "한눈에 보기",
        "items": items,
        "alt": f"{front.get('title', '')} 핵심 요약 도표",
        "caption": "글의 핵심 내용을 도표로 정리했습니다.",
    }


def _normalize_cover_type(cover: dict) -> str:
    """cover 스펙 유형 결정. 'file'이 없으면 queries가 있어도 AI 생성(자동 검색 금지)."""
    t = str(cover.get("type") or "").strip().lower()
    if t == "card":
        return "card"
    if t == "photo" and str(cover.get("file") or "").strip():
        return "photo"
    if t == "photo" and not str(cover.get("file") or "").strip():
        return "ai"  # 예전 queries 자동 검색 스펙은 AI로 전환
    return "ai"


def resolve_spec(specs: dict, slug: str, section: str, front: dict) -> dict:
    post = (specs.get("posts") or {}).get(slug) or {}
    cover = dict(post.get("cover") or {})
    diagram = dict(post.get("diagram") or {})
    if not cover:
        cover = auto_cover(front, section)
    cover["type"] = _normalize_cover_type(cover)
    cover.pop("queries", None)  # 무검수 외부 검색어는 쓰지 않는다
    if not diagram:
        diagram = auto_diagram(front, section)

    title = front.get("title", "").strip()
    if cover.get("alt"):
        cover["alt"] = clean_inline(cover["alt"])
    else:
        cover["alt"] = ""
    cover["caption"] = clean_inline(cover.get("caption") or "")
    diagram["alt"] = clean_inline(diagram.get("alt") or f"{title} 인포그래픽")
    diagram["caption"] = clean_inline(diagram.get("caption") or "글의 핵심 내용을 도표로 정리했습니다.")
    if "insert_before_h2" in post and "insert_before_h2" not in diagram:
        diagram["insert_before_h2"] = post["insert_before_h2"]
    return {"cover": cover, "diagram": diagram}


def merge_partial_spec(base: dict, spec: dict | None) -> dict:
    """plan["media"]처럼 일부 필드만 지정한 스펙을 기본 스펙 위에 덮어쓴다."""
    if not spec:
        return base
    mc = {**base["cover"], **(spec.get("cover") or {})}
    md = {**base["diagram"], **(spec.get("diagram") or {})}
    if spec.get("insert_before_h2") is not None:
        md["insert_before_h2"] = spec["insert_before_h2"]
    mc["type"] = _normalize_cover_type(mc)
    mc.pop("queries", None)
    if mc.get("alt"):
        mc["alt"] = clean_inline(mc["alt"])
    mc["caption"] = clean_inline(mc.get("caption") or "")
    md["alt"] = clean_inline(md.get("alt") or base["diagram"]["alt"])
    md["caption"] = clean_inline(md.get("caption") or base["diagram"]["caption"])
    out = {"cover": mc, "diagram": md}
    if spec.get("photo_count") is not None:
        out["photo_count"] = spec["photo_count"]
    return out


# ---------------------------------------------------------------------------
# 본문 H2 구조 → 이미지 계획
# ---------------------------------------------------------------------------

def _h2_lines(body: str) -> list[int]:
    return [i for i, l in enumerate(body.split("\n")) if H2_RE.match(l)]


def content_h2_titles(body: str) -> list[str]:
    out = []
    for line in body.split("\n"):
        if H2_RE.match(line):
            t = line.lstrip("#").strip()
            if FAQ_RE.search(t):
                continue
            out.append(t)
    return out


def desired_photo_count(body: str, override: int | None = None) -> int:
    if override is not None:
        try:
            n = int(override)
            return max(MIN_BODY_PHOTOS, min(MAX_BODY_PHOTOS, n))
        except (TypeError, ValueError):
            pass
    return MAX_BODY_PHOTOS if len(content_h2_titles(body)) >= PHOTO_COUNT_H2_THRESHOLD else MIN_BODY_PHOTOS


def _keywords_en(text: str) -> str:
    found = []
    low = text.lower()
    for ko, en in KEYWORD_EN.items():
        if ko in text or ko.lower() in low:
            if en not in found:
                found.append(en)
    return ", ".join(found[:3])


KEYWORD_SCENES = {
    "난방": "a portable radiator and a folded warm blanket next to a window with frost and a steaming mug of tea, warm cozy winter light",
    "에너지": "a portable radiator and a folded warm blanket next to a window with frost and a steaming mug of tea, warm cozy winter light",
    "전기요금": "a small bedside lamp and an electric heater beside a cozy frosty winter window, evening light",
    "가스요금": "a portable heater and a warm blanket beside a frosted window with a steaming cup of tea",
    "최저임금": "stacked coins next to a time clock on a clean wooden desk, soft daylight",
    "공모주": "a stack of plain envelopes and a pen beside a small potted plant on a wooden desk",
    "설날": "a snowy traditional Korean hanok roof with warm lantern light at dusk, gentle snow falling",
    "꿈": "a serene bedroom at night with a soft moonlit window and a small dreamcatcher, calm blue tones",
    "삼재": "a traditional Korean tiled roof under a clear winter sky, serene landscape",
    "사주": "a traditional Korean ink painting style scene of a plum branch and a full moon",
    "일진": "a sunrise over a quiet Korean river valley with soft morning mist",
    "캘린더": "a blank desk calendar with a pen and a cup of tea on a wooden desk in soft morning light",
    "보험": "a small umbrella and a plain paper folder on a clean wooden desk, soft daylight",
    "육아": "a wooden toy block and a soft knitted blanket on a bright nursery floor",
    "출산": "a small knitted baby bootie and a soft folded blanket on a white bed, soft daylight",
    "예금": "stacked coins and a simple ceramic piggy bank on a clean wooden desk, soft daylight",
    "적금": "a clear glass jar filling with coins next to a small green plant on a wooden desk",
    "공시": "a clean desk with a closed plain notebook and a cup of coffee by a sunlit window",
    "복지": "a small ceramic house model and a set of house keys on a clean wooden desk",
    "지원금": "a small ceramic house model next to a plain folder and a set of keys on a wooden desk",
}


def _keyword_scene(text: str) -> str | None:
    """글 제목·설명의 핵심어에 맞는 구체적 장면(폴백 프롬프트용)."""
    for ko, scene in KEYWORD_SCENES.items():
        if ko in text:
            return scene
    return None


def fallback_plan(front: dict, section: str, body: str, n_photos: int) -> dict:
    """Gemini 기획 실패 시: 분야별 장면 + 주제 키워드로 영문 프롬프트를 만든다."""
    title = clean_inline(front.get("title", ""))
    desc = clean_inline(front.get("description", ""))
    summary = [clean_inline(s) for s in (front.get("summary") or []) if str(s).strip()]
    kw = _keywords_en(title + " " + desc + " " + " ".join(summary))
    scenes = SECTION_SCENES.get(section, SECTION_SCENES["trend"])
    h2s = content_h2_titles(body)
    seed_off = int(hashlib.sha256(title.encode("utf-8")).hexdigest()[:4], 16) % len(scenes)
    kw_scene = _keyword_scene(title + " " + desc + " " + " ".join(summary))

    def one(i: int, alt_fallback: str) -> dict:
        scene = scenes[(seed_off + i) % len(scenes)]
        if i == 0 and kw_scene:
            scene = kw_scene
        extra = f", inspired by {kw}" if kw else ""
        prompt = f"{scene}{extra}"
        alt = f"{title} — {alt_fallback}" if title else alt_fallback
        caption = (f"{h2s[i % len(h2s)]} 부분을 설명하는 이미지입니다." if h2s else "글의 내용을 담은 이미지입니다.")
        return {"prompt": prompt, "alt": clean_inline(alt)[:70], "caption": clean_inline(caption)[:70]}

    return {
        "cover": one(0, "대표 이미지"),
        "photos": [one(i + 1, f"본문 사진 {i + 1}") for i in range(n_photos)],
        "model": "fallback-template",
        "planned_at": today_kst(),
    }


def media_plan_for(root: Path, section: str, slug: str, front: dict, body: str, n_photos: int,
                   previous: dict | None = None) -> dict:
    """글 이미지 기획(프롬프트·alt·캡션)을 얻는다. 이전 기획이 있고 사진 수가 맞으면 재사용."""
    if previous and isinstance(previous.get("photos"), list) and len(previous["photos"]) >= n_photos \
            and isinstance(previous.get("cover"), dict):
        return {"cover": previous["cover"], "photos": previous["photos"][:n_photos],
                "model": previous.get("model", ""), "planned_at": previous.get("planned_at", "")}
    title = front.get("title", "")
    plan = None
    try:
        plan = ai_image.plan_media(title, front.get("description", ""), front.get("summary") or [],
                                   SECTION_LABELS.get(section, "생활콕"), content_h2_titles(body), n_photos)
    except Exception as e:  # noqa: BLE001 — 기획 실패는 폴백 프롬프트로
        print(f"  ! 이미지 기획(Gemini) 실패({type(e).__name__}) — 폴백 프롬프트 사용: {slug}", file=sys.stderr)
    if not plan:
        plan = fallback_plan(front, section, body, n_photos)
    return plan


# ---------------------------------------------------------------------------
# 이미지 생성·검수
# ---------------------------------------------------------------------------

def _slug_dir(root: Path, slug: str) -> Path:
    return (Path(root) / "assets" / "images" / "posts" / slug)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _jpeg_bytes(img: Image.Image, quality: int = 82) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=True, progressive=True)
    return buf.getvalue()


def _generate_checked(slug: str, seed_index: int, item: dict, gen_w: int, gen_h: int, out_w: int, out_h: int,
                      title: str, description: str, label: str) -> tuple[Image.Image, dict]:
    """후보 이미지를 생성 → 품질 검사 → Gemini 비전 주제 검수. 부적합하면 프롬프트를 보정해 재생성."""
    base_prompt = item.get("prompt") or ""
    alt = item.get("alt") or f"{title} {label}"
    best: tuple[float, Image.Image, dict] | None = None
    last_reason = "생성 실패"
    cur_prompt = base_prompt
    for attempt in range(4):
        prompt = ai_image.final_prompt(cur_prompt, attempt)
        seed = ai_image.slug_seed(slug, seed_index * 10 + attempt)
        try:
            gen = ai_image.generate_image(prompt, gen_w, gen_h, seed)
        except ai_image.ImageGenError as e:
            last_reason = str(e)[:160]
            if attempt < 3:
                time.sleep(6)
                continue
            raise ai_image.ImageGenError(f"{label} 생성 실패: {last_reason}") from None
        img = ai_image.fit_image(ai_image._decode_image(gen["bytes"]), out_w, out_h)
        if gen["provider"] == "pollinations":
            # 익명 무료 Pollinations 결과물의 우하단 워터마크 띠 제거(검수 전에)
            img = ai_image.strip_bottom_watermark(img)
        q = ai_image.quality_check(img)
        if not (q["ok"] and q["width"] >= out_w and q["height"] >= out_h):
            last_reason = f"품질 검사 부적합(entropy={q['entropy']}, stddev={q['stddev']})"
            continue
        raw_jpeg = _jpeg_bytes(img)
        rv = ai_image.review_image(raw_jpeg, title, description, alt=alt)
        meta = {
            "provider": gen["provider"], "model": gen["model"], "prompt": prompt, "seed": gen["seed"],
            "attempt": attempt, "quality": q,
            "alt": (rv or {}).get("alt") or alt,
            "caption": (rv or {}).get("caption") or item.get("caption", ""),
            "ai_review": rv if rv is not None else {"ok": True, "skipped": True,
                                                      "reason": "Gemini 비전 검수 API 사용 불가로 건너뜀"},
        }
        if rv is None or rv.get("ok"):
            return img, meta
        last_reason = f"AI 검수 부적합(score={rv.get('score')}, garbled={rv.get('garbled_text')}, weird={rv.get('weird')}): {rv.get('reason', '')[:80]}"
        print(f"  · {slug} {label} 시도{attempt + 1}: {last_reason} — {gen['provider']}", file=sys.stderr)
        score = float(rv.get("score") or 0)
        # 재생성 모두 실패에 대비해 '글자 깨짐·기괴함 없이 점수 4 이상'인 최선 후보를 기억
        if not rv.get("garbled_text") and not rv.get("weird") and score >= 4:
            if best is None or score > best[0]:
                best = (score, img, dict(meta, prompt=prompt))
        # 다음 시도: 검수 사유를 반영해 Gemini가 프롬프트를 다시 기획(실패 시 정적 보정 문구만 적용)
        if attempt < 3:
            revised = ai_image.revise_prompt(cur_prompt, title, description, alt, rv.get("reason", ""))
            if revised:
                cur_prompt = revised
    if best is not None:
        return best[1], best[2]
    raise ai_image.ImageGenError(f"{label} 생성 실패(4회 재시도): {last_reason}")


def _ai_cover(root: Path, section: str, slug: str, front: dict, cover: dict, plan_cover: dict | None) -> dict:
    title = front.get("title", "")
    description = front.get("description", "")
    item = dict(plan_cover or {})
    if not item.get("prompt"):
        item = fallback_plan(front, section, "", 1)["cover"]
    # AI 생성 이미지는 기획 alt를 우선한다(외부 사진용 스펙 alt가 실제 이미지와 어긌리지 않게)
    item["alt"] = clean_inline(item.get("alt") or cover.get("alt") or f"{title} 대표 이미지")
    item["caption"] = clean_inline(cover.get("caption") or item.get("caption") or "")
    img, meta = _generate_checked(slug, 0, item, COVER_GEN_W, COVER_GEN_H, COVER_W, COVER_H, title, description, "대표 이미지")
    alt_final = clean_inline(meta.get("alt") or item["alt"])
    caption_final = clean_inline(meta.get("caption") or item.get("caption", ""))
    sdir = _slug_dir(root, slug)
    sdir.mkdir(parents=True, exist_ok=True)
    jpg = sdir / "cover.jpg"
    img.save(jpg, format="JPEG", quality=82, optimize=True, progressive=True)
    old = sdir / "cover.png"
    if old.exists():
        old.unlink()
    return {
        "slug": slug, "section": section, "kind": "cover-ai", "requested_type": "ai",
        "width": COVER_W, "height": COVER_H, "alt": alt_final, "caption": caption_final,
        "credit": "", "credit_url": "", "license": "AI 생성(생활콕)", "source": "ai-generated",
        "provider": meta["provider"], "model": meta["model"], "prompt": meta["prompt"], "seed": meta["seed"],
        "quality": meta["quality"], "ai_review": meta["ai_review"], "sha256": _sha256(jpg),
        "generated_at": today_kst(),
    }


def _ai_photo(root: Path, section: str, slug: str, front: dict, item: dict, index: int) -> dict:
    title = front.get("title", "")
    description = front.get("description", "")
    item = dict(item or {})
    if not item.get("prompt"):
        item = fallback_plan(front, section, "", index)["photos"][index - 1]
    item.setdefault("alt", f"{title} 본문 사진 {index}")
    item.setdefault("caption", "")
    img, meta = _generate_checked(slug, index, item, PHOTO_GEN_W, PHOTO_GEN_H, PHOTO_W, PHOTO_H,
                                  title, description, f"본문 사진 {index}")
    alt_final = clean_inline(meta.get("alt") or item.get("alt") or f"{title} 본문 사진 {index}")
    caption_final = clean_inline(meta.get("caption") or item.get("caption") or "")
    sdir = _slug_dir(root, slug)
    sdir.mkdir(parents=True, exist_ok=True)
    jpg = sdir / f"photo-{index}.jpg"
    img.save(jpg, format="JPEG", quality=82, optimize=True, progressive=True)
    return {
        "slug": slug, "section": section, "kind": "photo-ai", "requested_type": "ai",
        "width": PHOTO_W, "height": PHOTO_H, "alt": alt_final,
        "caption": caption_final,
        "credit": "", "credit_url": "", "license": "AI 생성(생활콕)", "source": "ai-generated",
        "provider": meta["provider"], "model": meta["model"], "prompt": meta["prompt"], "seed": meta["seed"],
        "quality": meta["quality"], "ai_review": meta["ai_review"], "sha256": _sha256(jpg),
        "generated_at": today_kst(),
    }


def _card_cover(root: Path, section: str, slug: str, front: dict, cover: dict) -> dict:
    sdir = _slug_dir(root, slug)
    png = sdir / "cover.png"
    img = thumbs.render_card(
        title=cover.get("title") or front.get("title", ""),
        badge=cover.get("badge") or SECTION_LABELS.get(section, "생활콕"),
        highlight=cover.get("highlight"),
        highlight_label=cover.get("highlight_label"),
        subtitle=cover.get("subtitle"),
    )
    thumbs.save_card(img, png, as_png=True)
    old = sdir / "cover.jpg"
    if old.exists():
        old.unlink()
    return {
        "slug": slug, "section": section, "kind": "cover-card", "requested_type": "card",
        "width": thumbs.W, "height": thumbs.H, "alt": cover["alt"] or f"{front.get('title', '')} 대표 이미지",
        "caption": cover.get("caption", ""),
        "credit": "", "credit_url": "", "license": "자체 생성(생활콕)", "source": "generated",
        "sha256": _sha256(png), "generated_at": today_kst(),
    }


def _photo_cover(root: Path, section: str, slug: str, front: dict, cover: dict) -> dict | None:
    """수동 지정 외부 실사 사진 — 내려받아 품질·주제(비전 검수)를 통과한 경우에만 사용한다."""
    cand = sources.fetch_commons_file(cover["file"])
    if cand is None:
        print(f"  ! 지정 사진 확인 실패(라이선스/존재): {cover['file']} — AI 대표 이미지로 대체", file=sys.stderr)
        return None
    try:
        raw = sources.download_bytes(cand["thumb_url"])
        img = Image.open(io.BytesIO(raw)).convert("RGB")
    except Exception as e:  # noqa: BLE001
        print(f"  ! 사진 다운로드 실패({type(e).__name__}) — AI 대표 이미지로 대체", file=sys.stderr)
        return None
    if img.width < 1200 or img.height < 630:
        return None
    centering = cover.get("centering") or [0.5, 0.5]
    from PIL import ImageOps  # noqa: E402
    fitted = ImageOps.fit(img, (COVER_W, COVER_H), method=Image.LANCZOS,
                          centering=(float(centering[0]), float(centering[1])))
    q = ai_image.quality_check(fitted)
    rv = ai_image.review_image(_jpeg_bytes(fitted), front.get("title", ""), front.get("description", ""),
                               alt=cover.get("alt") or "")
    if rv is None:
        print(f"  ! 지정 사진 주제 검수를 할 수 없습니다(Gemini 사용 불가) — AI 대표 이미지로 대체", file=sys.stderr)
        return None
    if not rv.get("ok"):
        print(f"  ! 지정 사진 주제 검수 부적합(score={rv.get('score')}: {rv.get('reason', '')[:60]}) — AI 대표 이미지로 대체",
              file=sys.stderr)
        return None
    sdir = _slug_dir(root, slug)
    sdir.mkdir(parents=True, exist_ok=True)
    jpg = sdir / "cover.jpg"
    fitted.save(jpg, format="JPEG", quality=82, optimize=True, progressive=True)
    old = sdir / "cover.png"
    if old.exists():
        old.unlink()
    return {
        "slug": slug, "section": section, "kind": "cover-photo", "requested_type": "photo",
        "width": COVER_W, "height": COVER_H, "alt": cover["alt"] or f"{front.get('title', '')} 대표 이미지",
        "caption": cover.get("caption", ""),
        "credit": sources.credit_text(cand), "credit_url": cand.get("page_url", ""),
        "license": cand.get("license_short", ""), "license_url": cand.get("license_url", ""),
        "source": cand.get("source", ""), "source_title": cand.get("file_title", ""),
        "source_url": cand.get("page_url", ""), "artist": cand.get("artist", ""),
        "quality": q, "topic_check": "pass",
        "verified_by": rv.get("model", "gemini-vision"), "ai_review": rv, "sha256": _sha256(jpg),
        "fetched_at": today_kst(),
    }


def _reusable(entry: dict | None, url: str | None, root: Path, kind: str) -> bool:
    if not entry or entry.get("kind") != kind or not url:
        return False
    try:
        p = mf.url_to_disk(url, root)
    except ValueError:
        return False
    if not p.is_file() or p.stat().st_size < 200:
        return False
    if kind in ("cover-ai", "photo-ai"):
        q = entry.get("quality") or {}
        if not q.get("ok"):
            return False
        rv = entry.get("ai_review") or {}
        if not (rv.get("ok") or rv.get("skipped")):
            return False
    elif kind == "cover-photo":
        if entry.get("topic_check") != "pass":
            return False
    return True


def ensure_cover(root: Path, section: str, slug: str, front: dict, cover: dict,
                 manifest: dict, force: bool = False, plan_cover: dict | None = None) -> dict:
    """대표 이미지 확보. 통과한 기존 이미지가 있으면(force가 아니면) 재사용한다."""
    existing = (manifest.get("posts") or {}).get(slug) or {}
    url_existing = existing.get("cover")
    entry_existing = (manifest.get("images") or {}).get(url_existing) if url_existing else None
    want = cover.get("type", "ai")

    if want == "photo":
        # 한 번 주제 검수에서 탈락한 수동 지정 사진은 다시 시도하지 않는다(검수 판정 흔들림 방지)
        rejected = (manifest.get("external_rejected") or {}).get(slug)
        if (not force and rejected == cover.get("file")):
            want = "ai"
        elif (not force and entry_existing and entry_existing.get("kind") == "cover-photo"
                and entry_existing.get("source_title", "") == cover.get("file", "")
                and _reusable(entry_existing, url_existing, root, "cover-photo")):
            return entry_existing
        else:
            entry = _photo_cover(root, section, slug, front, cover)
            if entry is not None:
                return entry
            manifest.setdefault("external_rejected", {})[slug] = cover.get("file")
            want = "ai"

    if want == "card":
        if not force and entry_existing and entry_existing.get("kind") == "cover-card" \
                and _reusable(entry_existing, url_existing, root, "cover-card"):
            entry_existing["alt"] = cover["alt"] or entry_existing.get("alt", "")
            return entry_existing
        return _card_cover(root, section, slug, front, cover)

    if not force and _reusable(entry_existing, url_existing, root, "cover-ai"):
        if cover.get("alt") and not entry_existing.get("alt"):
            entry_existing["alt"] = cover["alt"]
        return entry_existing
    return _ai_cover(root, section, slug, front, cover, plan_cover)


def ensure_photos(root: Path, section: str, slug: str, front: dict, plan_photos: list[dict], n_photos: int,
                  manifest: dict, force: bool = False) -> list[dict]:
    """본문 삽입 사진(photo-1.jpg, photo-2.jpg) 확보. 통과한 기존 사진은 재사용한다."""
    existing = (manifest.get("posts") or {}).get(slug) or {}
    images = manifest.setdefault("images", {})
    entries: list[dict] = []
    for i in range(1, n_photos + 1):
        url = mf.post_image_url(slug, f"photo-{i}.jpg")
        prev = images.get(url)
        if not force and _reusable(prev, url, root, "photo-ai"):
            prev["url"] = url
            entries.append(prev)
            continue
        item = plan_photos[i - 1] if i - 1 < len(plan_photos) else {}
        entry = _ai_photo(root, section, slug, front, item, i)
        entry["url"] = url
        entries.append(entry)
    keep = {e["url"] for e in entries}
    for u in existing.get("photos") or []:
        if u not in keep:
            try:
                mf.url_to_disk(u, root).unlink()
            except (OSError, ValueError):
                pass
            images.pop(u, None)
    return entries


def ensure_diagram(root: Path, section: str, slug: str, diagram: dict, force: bool = False) -> dict:
    url = mf.post_image_url(slug, "diagram-1.svg")
    svg, w, h = diagrams.build_svg(diagram, SECTION_LABELS.get(section, ""))
    p = mf.url_to_disk(url, root)
    p.parent.mkdir(parents=True, exist_ok=True)
    if force or (not p.exists()) or p.read_text(encoding="utf-8") != svg:
        p.write_text(svg, encoding="utf-8")
    return {
        "slug": slug, "section": section, "kind": "diagram",
        "diagram_type": diagram.get("type", "list"), "width": w, "height": h,
        "alt": diagram["alt"], "caption": diagram.get("caption", ""),
        "credit": "", "credit_url": "", "license": "자체 생성(생활콕)", "source": "generated",
        "generated_at": today_kst(),
    }


# ---------------------------------------------------------------------------
# 마크다운 반영 (멱등)
# ---------------------------------------------------------------------------

def set_cover_in_front(front_block: str, cover_url: str) -> str:
    inner = front_block[4:].rstrip("\n")
    if inner.endswith("---"):
        inner = inner[:-3].rstrip("\n")
    lines = [ln for ln in inner.split("\n") if ln.strip() != ""]
    found = False
    for i, line in enumerate(lines):
        if line.startswith("cover_image:"):
            lines[i] = f"cover_image: {cover_url}"
            found = True
    if not found:
        while lines and lines[-1].strip() == "":
            lines.pop()
        lines.append(f"cover_image: {cover_url}")
    return "---\n" + "\n".join(lines) + "\n---\n"


def strip_post_directives(body: str, slug: str) -> str:
    prefix = f"/assets/images/posts/{slug}/"
    out = []
    for line in body.split("\n"):
        m = DIRECTIVE_RE.match(line.strip())
        if m and m.group(2).startswith(prefix):
            continue
        out.append(line)
    text = "\n".join(out)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text


def _slot_targets(lines: list[str]) -> list[int]:
    """이미지 삽입 슬롯: FAQ를 뺀 ## 소제목 + FAQ 소제목 1개(마지막 자리)."""
    h2 = [i for i, l in enumerate(lines) if H2_RE.match(l)]
    content_h2 = [i for i in h2 if not FAQ_RE.search(lines[i])]
    faq_h2 = [i for i in h2 if FAQ_RE.search(lines[i])]
    return content_h2 + faq_h2[:1]


def assignment_slots(n_slots: int, n_photos: int, diagram_before: int | None) -> tuple[int, list[int]]:
    """도표·사진이 겹치지 않게 1부터 세는 슬롯 번호를 배정한다(도표 먼저 고정)."""
    if n_slots <= 0:
        return 0, []
    d = int(diagram_before) if diagram_before else min(3, n_slots)
    d = max(1, min(d, n_slots))
    used = {d}
    slots: list[int] = []
    for j in range(n_photos):
        p = int(round(n_slots * (j + 1) / (n_photos + 1)))
        p = max(1, min(p, n_slots))
        guard = 0
        while p in used and guard < n_slots:
            p = p % n_slots + 1
            guard += 1
        used.add(p)
        slots.append(p)
    return d, slots


def insert_directives(body: str, slug: str, items: list[dict]) -> str:
    """items: [{"slot": 슬롯번호, "alt", "url", "caption"}] — 각 소제목 앞에 겹치지 않게 삽입."""
    lines = body.split("\n")
    targets = _slot_targets(lines)
    if not targets or not items:
        return body
    n = len(targets)
    inserts: dict[int, list[str]] = {}
    for it in sorted(items, key=lambda x: x["slot"]):
        slot = max(1, min(int(it["slot"]), n))
        line_idx = targets[slot - 1]
        inserts.setdefault(line_idx, []).append(directive(it["alt"], it["url"], it.get("caption", "")))
    out: list[str] = []
    for i, line in enumerate(lines):
        if i in inserts:
            # 소제목 바로 앞 빈 줄을 정리하고 지시줄 블록을 넣는다
            while out and out[-1].strip() == "":
                out.pop()
            out.append("")
            out.extend(inserts[i])
            out.append("")
        out.append(line)
    text = "\n".join(out)
    return re.sub(r"\n{3,}", "\n\n", text)


def attach_post(root: Path, section: str, slug: str, front: dict, body: str, *,
                spec: dict | None = None, force: bool = False, manifest: dict | None = None,
                save: bool = True) -> dict:
    """글 하나에 대표 이미지·본문 사진 1~2장·도표를 만들고 본문(front cover_image + 이미지 줄)을 돌려준다.

    manifest를 넘기면 호출자가 메모리에서 관리한다(배치 처리용). save=True면 파일에 저장한다.
    """
    root = Path(root)
    own_manifest = manifest is None
    if own_manifest:
        manifest = mf.load_manifest(root)
    specs = mf.load_specs(root)
    sp = merge_partial_spec(resolve_spec(specs, slug, section, front), spec)

    manifest.setdefault("images", {})
    manifest.setdefault("posts", {})
    prev_post = manifest["posts"].get(slug) or {}
    n_photos = desired_photo_count(body, (spec or {}).get("photo_count") or sp.get("photo_count"))

    # 기존에 통과한 이미지가 다 있으면 기획(Gemini)을 다시 부르지 않는다.
    plan = None
    prev_plan = prev_post.get("image_plan") if not force else None
    need_cover_plan = not (not force and _reusable(manifest["images"].get(prev_post.get("cover")),
                                                    prev_post.get("cover"), root, "cover-ai"))
    need_photos_any = any(
        not (not force and _reusable(manifest["images"].get(mf.post_image_url(slug, f"photo-{i}.jpg")),
                                     mf.post_image_url(slug, f"photo-{i}.jpg"), root, "photo-ai"))
        for i in range(1, n_photos + 1))
    if sp["cover"]["type"] == "ai" or need_photos_any:
        if need_cover_plan or need_photos_any:
            plan = media_plan_for(root, section, slug, front, body, n_photos, prev_plan)
    plan_cover = (plan or {}).get("cover")
    plan_photos = (plan or {}).get("photos") or []

    cover_entry = ensure_cover(root, section, slug, front, sp["cover"], manifest, force=force, plan_cover=plan_cover)
    cover_url = mf.post_image_url(slug, "cover.png" if cover_entry["kind"] == "cover-card" else "cover.jpg")
    cover_entry["url"] = cover_url
    photo_entries = ensure_photos(root, section, slug, front, plan_photos, n_photos, manifest, force=force)
    diagram_entry = ensure_diagram(root, section, slug, sp["diagram"], force=force)
    diagram_url = mf.post_image_url(slug, "diagram-1.svg")
    diagram_entry["url"] = diagram_url

    manifest["images"][cover_url] = cover_entry
    manifest["images"][diagram_url] = diagram_entry
    for pe in photo_entries:
        manifest["images"][pe["url"]] = pe

    post_meta = {
        "section": section,
        "cover": cover_url,
        "cover_type": "card" if cover_entry["kind"] == "cover-card" else "photo",
        "cover_alt": cover_entry.get("alt", ""),
        "photos": [pe["url"] for pe in photo_entries],
        "photo_alts": [pe.get("alt", "") for pe in photo_entries],
        "diagram": diagram_url,
        "diagram_type": diagram_entry.get("diagram_type", ""),
        "diagram_alt": diagram_entry.get("alt", ""),
    }
    if plan:
        post_meta["image_plan"] = {"cover": plan["cover"], "photos": plan["photos"][:n_photos],
                                   "model": plan.get("model", ""), "planned_at": plan.get("planned_at", "")}
    elif prev_post.get("image_plan"):
        post_meta["image_plan"] = prev_post["image_plan"]
    manifest["posts"][slug] = post_meta

    new_body = strip_post_directives(body, slug)
    lines = new_body.split("\n")
    n_slots = len(_slot_targets(lines))
    d_slot, p_slots = assignment_slots(n_slots, len(photo_entries), sp["diagram"].get("insert_before_h2"))
    items = [{"slot": d_slot, "alt": diagram_entry["alt"], "url": diagram_url,
              "caption": sp["diagram"].get("caption", "")}]
    for pe, slot in zip(photo_entries, p_slots):
        items.append({"slot": slot, "alt": pe.get("alt", ""), "url": pe["url"], "caption": pe.get("caption", "")})
    new_body = insert_directives(new_body, slug, items)

    if save:
        mf.save_manifest(manifest, root)
    return {
        "cover_image": cover_url,
        "body": new_body,
        "cover": cover_entry,
        "photos": photo_entries,
        "diagram": diagram_entry,
        "manifest": manifest,
    }


def attach_markdown_text(text: str, root: Path, section: str, slug: str, *, force: bool = False,
                         manifest: dict | None = None, save: bool = True) -> dict:
    """마크다운 파일 원문(front matter 포함)을 갱신해 돌려준다."""
    m = FM_RE.match(text)
    if not m:
        raise ValueError(f"front matter를 찾지 못했습니다: {slug}")
    from markdown_lite import parse_front_matter  # noqa: E402

    front, body = parse_front_matter(text)
    res = attach_post(root, section, slug, front, body, force=force, manifest=manifest, save=save)
    front_block = set_cover_in_front(m.group(0), res["cover_image"])
    new_text = front_block + res["body"]
    if not new_text.endswith("\n"):
        new_text += "\n"
    res["text"] = new_text
    res["front_block"] = front_block
    return res


# ---------------------------------------------------------------------------
# 배치·통계
# ---------------------------------------------------------------------------

def iter_posts(root: Path = ROOT):
    root = Path(root)
    for sec in SECTIONS:
        d = root / "content" / sec
        if not d.is_dir():
            continue
        for p in sorted(d.glob("*.md")):
            if p.name.startswith("_"):
                continue
            yield sec, p


def prune_manifest(manifest: dict) -> None:
    """어떤 글도 더 이상 쓰지 않는 이미지 매니페스트 항목을 정리한다."""
    images = manifest.get("images") or {}
    used = set()
    for pm in (manifest.get("posts") or {}).values():
        if pm.get("cover"):
            used.add(pm["cover"])
        used.update(u for u in (pm.get("photos") or []) if u)
        if pm.get("diagram"):
            used.add(pm["diagram"])
    for url in list(images.keys()):
        if url not in used and not str(url).endswith("og-default.png"):
            images.pop(url, None)


def apply_all(root: Path = ROOT, slugs: list[str] | None = None, force: bool = False) -> list[dict]:
    root = Path(root)
    manifest = mf.load_manifest(root)
    results = []
    for sec, p in iter_posts(root):
        if slugs and p.stem not in slugs:
            continue
        text = p.read_text(encoding="utf-8")
        try:
            res = attach_markdown_text(text, root, sec, p.stem, force=force, manifest=manifest, save=False)
        except Exception as e:  # noqa: BLE001
            results.append({"section": sec, "slug": p.stem, "ok": False, "error": f"{type(e).__name__}: {e}",
                            "changed": False, "cover": "", "cover_kind": "", "photos": 0,
                            "diagram": "", "diagram_height": 0})
            if slugs:
                raise
            continue
        if res["text"] != text:
            p.write_text(res["text"], encoding="utf-8")
        mf.save_manifest(manifest, root)  # 중간 종료돼도 완료된 글은 보존
        results.append({
            "ok": True, "section": sec, "slug": p.stem,
            "cover": res["cover_image"], "cover_kind": res["cover"]["kind"],
            "photos": len(res.get("photos") or []),
            "diagram": res["diagram"].get("diagram_type"),
            "diagram_height": res["diagram"]["height"],
            "changed": res["text"] != text,
        })
    prune_manifest(manifest)
    mf.save_manifest(manifest, root)
    return results


def ensure_og_default(root: Path = ROOT) -> Path:
    root = Path(root)
    path = mf.url_to_disk(mf.OG_DEFAULT, root)
    img = thumbs.render_og_default()
    thumbs.save_card(img, path, as_png=True)
    return path


def media_stats(root: Path = ROOT) -> dict:
    root = Path(root)
    manifest = mf.load_manifest(root)
    posts = manifest.get("posts") or {}
    total_bytes = 0
    for f in (root / "assets" / "images").rglob("*"):
        if f.is_file():
            total_bytes += f.stat().st_size
    per_post = {}
    for slug, meta in posts.items():
        files = []
        for key in ("cover", "diagram"):
            url = meta.get(key)
            if url:
                fp = mf.url_to_disk(url, root)
                files.append((url, fp.stat().st_size if fp.is_file() else 0))
        for url in meta.get("photos") or []:
            fp = mf.url_to_disk(url, root)
            files.append((url, fp.stat().st_size if fp.is_file() else 0))
        per_post[slug] = {"cover_type": meta.get("cover_type"), "diagram_type": meta.get("diagram_type"),
                          "photos": len(meta.get("photos") or []), "bytes": sum(s for _, s in files)}
    return {"posts": len(posts), "total_bytes": total_bytes, "per_post": per_post,
            "images": len(manifest.get("images") or {})}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="생활콕 이미지(AI 대표·본문 사진·도표) 파이프라인")
    ap.add_argument("--all", action="store_true", help="content/ 모든 글에 적용")
    ap.add_argument("--slug", action="append", default=[], help="특정 slug만 적용(반복 가능)")
    ap.add_argument("--force", action="store_true", help="이미지를 모두 다시 생성")
    ap.add_argument("--stats", action="store_true", help="적용 현황·용량 출력")
    ap.add_argument("--og-default", action="store_true", help="사이트 기본 og 카드 생성")
    ap.add_argument("--root", default=str(ROOT))
    args = ap.parse_args(argv)
    root = Path(args.root)

    if args.og_default:
        p = ensure_og_default(root)
        print(f"[media] og 기본 카드 생성: {p.relative_to(root)} ({p.stat().st_size:,}B)")

    if args.all or args.slug:
        results = apply_all(root, slugs=args.slug or None, force=args.force)
        for r in results:
            if not r.get("ok", True):
                print(f"[media] {r['section']}/{r['slug']}: 실패 — {r.get('error')}")
                continue
            print(f"[media] {r['section']}/{r['slug']}: cover={r['cover_kind']} photos={r.get('photos', 0)} "
                  f"diagram={r['diagram']} ({r['diagram_height']}px) {'갱신' if r['changed'] else '변동없음'}")
        print(f"[media] {len(results)}편 처리")
        if any(not r.get("ok", True) for r in results):
            return 1

    if args.stats or not (args.all or args.slug or args.og_default):
        st = media_stats(root)
        print(f"[media] 등록 글 {st['posts']}편 · 이미지 {st['images']}개 · 총 {st['total_bytes']:,}B "
              f"({st['total_bytes'] / 1024:.1f}KB)")
        for slug, meta in st["per_post"].items():
            print(f"  - {slug}: {meta['cover_type']}/photos {meta.get('photos', 0)}/{meta['diagram_type']} · "
                  f"{meta['bytes'] / 1024:.1f}KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
