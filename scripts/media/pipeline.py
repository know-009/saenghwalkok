#!/usr/bin/env python3
"""생활콕 이미지 파이프라인 — 글마다 유형 3종을 섞어 2~3장(대표 1 + 본문 1~2) + 한글 도표 1장.

2026-12-25 혼합 파이프라인(앞으로 새로 발행되는 모든 글에 자동 적용):
  A) 무료 스톡 실사(stock): Openverse·Wikimedia Commons CC0/PD 후보를 영문 핵심어로 검색 →
     다운로드 → 해상도·품질(엔트로피·표준편차) → Gemini 비전 주제 검수(topic_check=pass, 워터마크·합성 글자·
     무관한 장면 탈락) → 글 간 SHA-256·외부 출처 중복 차단을 통과한 사진만 채택. 실패하면 AI로 대체.
  B) AI 다중 화풍(ai): Cloudflare FLUX → HF FLUX Space → Pollinations 무료 경로 + 글 카테고리·슬롯별로
     5가지 화풍(자연광 생활 실사 · 수채화 일러스트 · 플랫 일러스트 · 3D 아이소메트릭 · 미니멀 스튜디오 오브젝트)을
     돌려 배정. 한 글 안에서 화풍이 겹치지 않게 한다.
  C) 한글 인포그래픽 도표(diagram): 핵심 요약·숫자·절차를 담은 반응형 SVG(요약 카드·목록·단계·비교표 등).

슬롯 배정 규칙(plan_mix):
  - 대표(auto) = 스톡 실사 우선 → 실패 시 AI(자연광 실사; 운세는 수채화) 대체
  - 본문 사진 1 = AI 화풍(수채화/3D/플랫/스튜디오 중 slug·분야별 순환); 대표가 AI로 대체되면 본문 1도 스톡 시도
  - 본문 사진 2 = 본문 1과 다른 AI 화풍
  - 대표가 수동 지정(card·photo)이면 본문 사진은 AI 화풍 순환

흐름:
  1) resolve_spec + plan_mix → 슬롯별 유형·화풍 배정
  2) ensure_cover / ensure_photos: 스톡 게이트 또는 무료 AI 생성·검수(부적합 시 재생성)
       - cover.jpg 1200×630 / photo-1.jpg·photo-2.jpg 1024×576(16:9)
  3) ensure_diagram: 글 핵심 내용을 담은 반응형 SVG 인포그래픽(400px viewBox)
  4) 매니페스트 갱신 — 크기·alt·유형(kind)·화풍(style)·생성 경로·검수 기록·SHA-256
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
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from PIL import Image, ImageOps  # noqa: E402

from media import ai_image, diagrams, manifest as mf, sources, thumbs, topic_scenes  # noqa: E402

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
    "한국어": "Korean", "신청": "application documents", "메뉴얼": "guide book",
    "월세": "monthly rent house keys", "전세": "jeonse housing", "청년": "young adult",
    "통신": "smartphone plan", "환급": "tax refund", "카드": "credit card",
    "난방": "winter heating radiator", "에너지": "energy saving", "가스": "gas bill stove",
    "전기": "electricity bill lamp", "건강": "healthy lifestyle", "식단": "healthy meal bowl",
    "여행": "travel suitcase", "태풍": "stormy sky umbrella", "폭염": "hot summer fan",
    "한파": "cold winter frost window", "비": "rainy window umbrella", "눈": "snowy winter street",
    "소득": "income tax documents", "부가세": "vat receipt calculator", "종합소득세": "tax forms calculator",
    "재산세": "property tax house model", "자동차세": "car key documents", "건강보험": "health insurance card",
    "연말정산": "year-end tax documents calculator", "지원": "support documents house keys",
    "공과금": "utility bills envelope", "요금": "bill receipt calculator", "할인": "sale tag shopping bag",
    "주말": "weekend coffee books", "날씨": "weather window sky", "봄": "spring blossom",
    "가을": "autumn leaves", "겨울": "winter window warm tea", "여름": "summer lemonade fan",
    "공휴일": "public holiday calendar", "IPO": "stock IPO", "연금": "pension", "휴가": "vacation",
}
SECTION_SCENES = {
    "calendar": [
        "a blank paper desk calendar and a small green plant on a wooden desk in soft morning light",
        "a cozy home entryway with a tote bag and neatly arranged shoes near the door, warm morning sunlight",
        "a bright kitchen table with a bowl of tangerines and a simple teapot, gentle daylight",
    ],
    "subsidy": [
        "a small ceramic house model next to a plain folder of documents and a pen on a clean wooden desk",
        "a bright public service hall interior with a wooden bench and a potted plant, no signs or screens",
        "hands holding a set of house keys over a wooden table, soft natural light",
    ],
    "trend": [
        "a morning city street with pedestrians crossing, soft daylight, shallow depth of field",
        "an open blank notebook and a pen on a wooden desk near a sunlit window with a green plant",
        "a quiet apartment balcony at dusk with small potted plants and warm string lights",
    ],
    "schedule": [
        "a modern bank counter interior with a small desk lamp and a plain ledger, no signs, soft daylight",
        "a calculator and stacked paper folders on a clean wooden desk, warm light",
        "a tidy desk with a closed plain notebook, a pen and a house key, morning light",
    ],
    "fortune": [
        "a serene Korean river valley at sunrise with soft mist and golden light, wide landscape",
        "a full moon rising over a traditional Korean tiled roof, calm night sky, deep blue tones",
        "a blooming plum branch in a small vase on a wooden table by a sunlit window",
    ],
    "tools": [
        "a simple calculator, a pencil and a blank notebook on a clean wooden desk, soft daylight",
        "a smartphone resting on a wooden table beside a small green plant, soft daylight",
        "a tidy desk corner with a calculator and a tiny potted succulent, warm daylight",
    ],
}

# ── 이미지 유형 3종 혼합 규칙(2026-12-25) ──────────────────────────────────
#  A) 무료 스톡 실사(stock)  B) AI 다중 화풍(ai + style)  C) 한글 인포그래픽 도표(diagram)
#  글 한 편의 실제 사진 2~3장이 모두 같은 유형/화풍이 되지 않게 슬롯별로 배정한다.
STYLIZED_STYLES = ai_image.STYLIZED_AI_STYLES
SECTION_COVER_FALLBACK_STYLE = {"fortune": "watercolor"}   # 스톡 실패 시 대표 AI 화풍(운세는 수채화)
STOCK_MODE_ENV = "MEDIA_STOCK"
MAX_STOCK_QUERIES = 3
MAX_STOCK_DOWNLOADS = 5
# 분야별 최후 폴백 검색어 — 주제별 검색어(topic_scenes)가 없을 때만 영문 키워드 뒤에 하나를 덧붙인다.
# 2026-12-27: 저금통(piggy bank)·머그컵(mug of tea) 같은 고정 소품 예시가 모든 글에 반복돼 제거했다.
STOCK_DEFAULT_QUERIES = {
    "calendar": ["desk calendar plant", "wall calendar kitchen", "planner notebook desk"],
    "subsidy": ["public service center counter", "house keys wooden table", "official documents folder pen"],
    "trend": ["korean city street morning", "korean neighborhood alley", "blank notebook wooden desk"],
    "schedule": ["bank counter interior", "calculator documents desk", "planner notebook desk"],
    "fortune": ["full moon night sky", "plum blossom vase", "sunrise mist mountain"],
    "tools": ["calculator notebook desk", "smartphone wooden table", "pencil ruler desk"],
}

# 대표 이미지가 AI로 대체될 때 번갈아 쓰는 실사 계열 화풍(2026-12-27).
# 최근 발행 글의 대표가 같은 AI 화풍이면 다음 화풍으로 넘어가 연속 배정을 막는다. 운세 대표는 수채화 고정.
COVER_AI_STYLE_POOL = ("editorial_photo", "studio_object")


def stock_enabled() -> bool:
    """무료 스톡 검색 사용 여부(기본 켜짐, MEDIA_STOCK=0/off로 끔다)."""
    return str(os.environ.get(STOCK_MODE_ENV, "1")).strip().lower() not in ("0", "off", "false", "no")


def _mix_seed(slug: str, section: str) -> int:
    return int(hashlib.sha256(f"{section}:{slug}".encode("utf-8")).hexdigest()[:8], 16)


def _pick_cover_ai_style(section: str, recent: list[dict] | None) -> str:
    """대표 AI 화풍 — 최근 두 편이 쓴 화풍은 피해 연속 배정을 막는다(운세는 수채화 고정)."""
    if section == "fortune":
        return SECTION_COVER_FALLBACK_STYLE.get(section, ai_image.DEFAULT_AI_STYLE)
    pool = COVER_AI_STYLE_POOL
    recent_ai = [str(r.get("cover_ai_style") or "") for r in (recent or [])]
    recent_ai = [s for s in recent_ai if s]
    if not recent_ai:
        return pool[0]
    last_two = recent_ai[:2]
    for st in pool:
        if st not in last_two:
            return st
    # 최근 두 편이 풀 전체를 써 버렸다면 바로 앞 글과 다른 화풍을 고른다
    return pool[1] if pool[0] == recent_ai[0] else pool[0]


def _pick_composition(style: str, seed: int, recent_comps: list | tuple | set = (), salt: int = 0) -> int:
    """화풍별 구도(compositions) 순환 인덱스 — 최근 글에서 쓴 구도는 피한다."""
    comps = (ai_image.AI_STYLES.get(style) or {}).get("compositions") or ("",)
    n = max(1, len(comps))
    base = (seed // (salt + 1) + salt * 5) % n
    used = {int(c) for c in recent_comps if isinstance(c, (int, float))}
    for k in range(n):
        c = (base + k) % n
        if c not in used:
            return c
    return base


def plan_mix(slug: str, section: str, n_photos: int, sp: dict, recent: list[dict] | None = None) -> dict:
    """글 한 편의 슬롯별 유형·화풍·구도 배정(결정적·재현 가능).

    - 대표(auto): 스톡 실사 우선 → 실패 시 AI(실사 계열 화풍 2종을 최근 글과 번갈아; 운세는 수채화)
    - 본문 사진: 화풍 4종(수채화·3D·플랫·스튜디오)을 분야·slug 해시로 회전하되 대표 AI 화풍과
      최근 글의 본문 사진 1 화풍은 피해 서로 다른 화풍 배정
    - recent: 최근 발행 글의 화풍·구도 기록(최신순) — 같은 화풍·구도의 연속 배정 회피용
    - 대표가 수동 지정(card·photo)이면 본문은 AI 화풍만 쓴다.
    """
    ctype = str((sp.get("cover") or {}).get("type") or "ai").strip().lower()
    seed = _mix_seed(slug, section)
    ai_style = _pick_cover_ai_style(section, recent)
    pool = [s for s in STYLIZED_STYLES if s != ai_style] or list(STYLIZED_STYLES)
    r = seed % len(pool)
    rot = pool[r:] + pool[:r]
    recent_photo1 = [str((rec.get("photo_styles") or [""])[0] or "") for rec in (recent or [])]
    avoid = {ai_style} | {s for s in recent_photo1[:2] if s}
    for shift in range(len(rot)):
        if rot[shift] not in avoid:
            rot = rot[shift:] + rot[:shift]
            break
    recent_photo_comps = [rec.get("photo_compositions") or [] for rec in (recent or [])[:2]]

    def photo_comp(style: str, i: int) -> int:
        used = [comps[i] for comps in recent_photo_comps if i < len(comps) and comps[i] is not None]
        return _pick_composition(style, seed, used, salt=i + 1)

    photos = [{"slot": i + 1, "source": "ai", "style": rot[i % len(rot)],
               "composition": photo_comp(rot[i % len(rot)], i)} for i in range(n_photos)]
    recent_cover_comps = [rec.get("cover_composition") for rec in (recent or [])[:2]]
    cover_comp = _pick_composition(ai_style, seed, recent_cover_comps, salt=0)
    if ctype == "card":
        cover = {"source": "card", "style": "card", "ai_style": ai_image.DEFAULT_AI_STYLE, "composition": 0}
    elif ctype == "photo":
        cover = {"source": "manual", "style": "real_photo", "ai_style": ai_image.DEFAULT_AI_STYLE, "composition": 0}
    else:
        cover = {"source": "stock", "style": "real_photo", "ai_style": ai_style, "composition": cover_comp}
    return {"cover": cover, "photos": photos, "seed": seed}


def recent_usage(root: Path, slug: str, manifest: dict, limit: int = 8) -> list[dict]:
    """최근 발행 글의 화풍·구도·주제 사용 기록(최신순). 연속 배정 회피 로직의 입력.

    정렬: 글 date 내림차순 → 같은 날이면 대표 이미지 파일 수정시각(생성 순서) 내림차순.
    """
    try:
        from markdown_lite import parse_front_matter  # noqa: E402
    except Exception:  # noqa: BLE001
        return []
    rows: list[tuple] = []
    for sec, p in iter_posts(root):
        if p.stem == slug:
            continue
        try:
            front, _body = parse_front_matter(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        pm = (manifest.get("posts") or {}).get(p.stem) or {}
        mtime = 0.0
        cover_url = pm.get("cover") or ""
        if cover_url:
            try:
                fp = mf.url_to_disk(cover_url, root)
                mtime = fp.stat().st_mtime if fp.is_file() else 0.0
            except ValueError:
                pass
        rows.append((str(front.get("date") or ""), mtime, p.stem, sec, front, pm))
    rows.sort(key=lambda r: (r[0], r[1], r[2]), reverse=True)
    out: list[dict] = []
    for date, _mtime, s, sec, front, pm in rows[:limit]:
        mix = pm.get("mix") or {}
        plan = pm.get("image_plan") or {}
        cplan = plan.get("cover") or {}
        photos_plan = plan.get("photos") or []
        cover_ai = str(cplan.get("style") or "")
        if cover_ai not in ai_image.AI_STYLES:
            cover_ai = ""
        topic = str(cplan.get("topic") or "")
        if not topic:
            t = topic_scenes.match_topic(front.get("title", ""), str(front.get("description") or ""),
                                         front.get("summary") or [])
            topic = t["id"] if t else ""
        out.append({
            "slug": s, "section": sec, "date": date,
            "cover_kind": (mix.get("cover") or {}).get("kind", ""),
            "cover_style": (mix.get("cover") or {}).get("style", ""),
            "cover_ai_style": cover_ai,
            "cover_composition": cplan.get("composition"),
            "cover_scene": str(cplan.get("prompt") or "")[:120],
            "photo_styles": [x.get("style", "") for x in (mix.get("photos") or [])],
            "photo_compositions": [x.get("composition") for x in photos_plan],
            "topic": topic,
        })
    return out


def _external_keys(meta: dict) -> set[str]:
    src = str(meta.get("source") or "")
    if src in ("", "generated", "ai-generated"):
        return set()
    return {str(meta.get(k) or "").strip() for k in ("source_title", "source_url", "credit_url") if meta.get(k)}


def _stock_key(c: dict) -> str:
    return f"{c.get('source', '')}:{c.get('page_url') or c.get('file_url') or c.get('file_title') or c.get('title') or ''}"


def _stock_conflict(c: dict, manifest: dict, slug: str) -> bool:
    """다른 글에서 이미 쓰고 있는 외부 사진(같은 파일·같은 출처)인지 확인."""
    mine = {str(c.get(k) or "").strip() for k in ("file_title", "page_url") if c.get(k)}
    if not mine:
        return False
    for url, e in (manifest.get("images") or {}).items():
        if not isinstance(e, dict) or e.get("slug") == slug:
            continue
        if mine & _external_keys(e):
            return True
    return False


def _stock_queries(front: dict, section: str, item: dict) -> list[str]:
    """스톡 검색어 목록 — 주제 장면 검색어(기획 stock_query) → 주제 사전 검색어 우선.

    주제 사전(topic_scenes)에 맞는 글은 그 주제의 구체 사물 검색어만 쓴다.
    맞지 않으면 기획 검색어 → 영문 키워드 → 분야 최후 폴백 1개 순.
    """
    out: list[str] = []
    sq = str((item or {}).get("stock_query") or "").strip()
    if sq:
        out.append(sq)
    title = clean_inline(front.get("title", ""))
    desc = clean_inline(front.get("description", ""))
    summary = " ".join(clean_inline(s) for s in (front.get("summary") or []) if str(s).strip())
    topic = topic_scenes.match_topic(title, desc, front.get("summary") or [])
    if topic:
        for q in topic["stock"]:
            if q not in out:
                out.append(q)
            if len(out) >= MAX_STOCK_QUERIES:
                break
        return out[:MAX_STOCK_QUERIES]
    kws = [k.strip() for k in _keywords_en(title + " " + desc + " " + summary).split(",") if k.strip()]
    for k in kws[:2]:
        if k not in out and len(out) < MAX_STOCK_QUERIES - 1:
            out.append(k)
    for q in STOCK_DEFAULT_QUERIES.get(section, STOCK_DEFAULT_QUERIES["trend"]):
        if len(out) >= MAX_STOCK_QUERIES:
            break
        if q not in out:
            out.append(q)
            break  # 분야 폴백은 최후 1개만
    return out[:MAX_STOCK_QUERIES]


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
    """요약 3줄로 본문 한글 인포그래픽을 자동 구성한다.

    숫자·금액이 핵심이면 요약 카드(cards), 제목이 절차·방법을 묻고 있으면 단계(steps), 그 밖에는 번호 목록(list).
    """
    items = []
    pairs: list[tuple[str, str]] = []
    for line in front.get("summary") or []:
        s = str(line).strip()
        sep = ":" if ":" in s else ("：" if "：" in s else "")
        if sep:
            k, v = [p.strip() for p in s.split(sep, 1)]
            items.append({"title": k, "desc": v})
            pairs.append((k, v))
        elif s:
            items.append({"title": s})
    if not items:
        items = [{"title": front.get("title", "")}]
    title = front.get("title", "")
    summary_text = " ".join(str(s) for s in (front.get("summary") or []))
    caption = "글의 핵심 내용을 도표로 정리했습니다."
    alt = f"{title} 핵심 요약 도표"
    numeric = bool(re.search(r"\d[\d,.]*\s*(?:원|만원|억원|천원|%|퍼센트|명|개|회|시간|년|개월|세|%p)", summary_text))
    if pairs and numeric and len(pairs) == len(items) and len(pairs) <= 4 and all(len(v) <= 24 for _, v in pairs):
        return {
            "type": "cards", "title": "한눈에 보기",
            "items": [{"label": k, "value": v} for k, v in pairs],
            "alt": alt, "caption": caption,
        }
    if pairs and len(pairs) == len(items) >= 2 and re.search(r"(신청|절차|순서|단계|방법|과정|준비)", title):
        return {
            "type": "steps", "title": "한눈에 보기",
            "items": [{"title": k, "desc": v} for k, v in pairs],
            "alt": alt, "caption": caption,
        }
    return {
        "type": "list",
        "title": "한눈에 보기",
        "items": items,
        "alt": alt,
        "caption": caption,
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


def _fallback_stock_query(front: dict, section: str, idx: int) -> str:
    title = clean_inline(front.get("title", ""))
    desc = clean_inline(front.get("description", ""))
    summary = " ".join(clean_inline(s) for s in (front.get("summary") or []) if str(s).strip())
    kws = [k.strip() for k in _keywords_en(title + " " + desc + " " + summary).split(",") if k.strip()]
    if kws:
        return kws[idx % len(kws)]
    defaults = STOCK_DEFAULT_QUERIES.get(section, STOCK_DEFAULT_QUERIES["trend"])
    return defaults[idx % len(defaults)]


def fallback_plan(front: dict, section: str, body: str, n_photos: int, slots: list[dict] | None = None) -> dict:
    """주제 사전·Gemini 기획이 모두 없을 때: 분야별 장면 + 주제 키워드 + 슬롯 화풍으로 영문 프롬프트를 만든다."""
    title = clean_inline(front.get("title", ""))
    desc = clean_inline(front.get("description", ""))
    summary = [clean_inline(s) for s in (front.get("summary") or []) if str(s).strip()]
    kw = _keywords_en(title + " " + desc + " " + " ".join(summary))
    scenes = SECTION_SCENES.get(section, SECTION_SCENES["trend"])
    h2s = content_h2_titles(body)
    seed_off = int(hashlib.sha256(title.encode("utf-8")).hexdigest()[:4], 16) % len(scenes)
    slots = list(slots or ai_image.default_slots(n_photos))
    cover_style = next((s.get("style") for s in slots if s.get("role") == "cover"), ai_image.DEFAULT_AI_STYLE)
    photo_styles = [s.get("style") for s in slots if s.get("role") == "photo"][:n_photos]
    while len(photo_styles) < n_photos:
        photo_styles.append(STYLIZED_STYLES[len(photo_styles) % len(STYLIZED_STYLES)])

    def one(i: int, alt_fallback: str, style: str) -> dict:
        scene = scenes[(seed_off + i) % len(scenes)]
        extra = f", related to {kw}" if kw else ""
        prompt = f"{scene}{extra}"
        alt = f"{title} — {alt_fallback}" if title else alt_fallback
        caption = (f"{h2s[i % len(h2s)]} 부분을 설명하는 이미지입니다." if h2s else "글의 내용을 담은 이미지입니다.")
        item = {"prompt": prompt, "alt": clean_inline(alt)[:70], "caption": clean_inline(caption)[:70],
                "style": style, "stock_query": _fallback_stock_query(front, section, i), "topic": ""}
        slot = slots[i] if i < len(slots) else {}
        if slot.get("composition") is not None:
            item["composition"] = int(slot["composition"])
        return item

    return {
        "cover": one(0, "대표 이미지", cover_style or ai_image.DEFAULT_AI_STYLE),
        "photos": [one(i + 1, f"본문 사진 {i + 1}", photo_styles[i]) for i in range(n_photos)],
        "model": "fallback-template",
        "planned_at": today_kst(),
        "topic": "",
        "topic_version": topic_scenes.TOPIC_VERSION,
    }


def _plan_matches_styles(previous: dict | None, slots: list[dict] | None, n_photos: int) -> bool:
    if not previous or not isinstance(previous.get("photos"), list) or len(previous["photos"]) < n_photos \
            or not isinstance(previous.get("cover"), dict):
        return False
    if previous.get("topic_version") != topic_scenes.TOPIC_VERSION:
        return False  # 주제 장면 개편 이전의 기획은 재사용하지 않는다
    if not slots:
        return True
    cstyle = next((s.get("style") for s in slots if s.get("role") == "cover"), None)
    if cstyle and previous["cover"].get("style") and previous["cover"].get("style") != cstyle:
        return False
    pstyles = [s.get("style") for s in slots if s.get("role") == "photo"][:n_photos]
    for i, st in enumerate(pstyles):
        it = previous["photos"][i]
        if st and it.get("style") and it.get("style") != st:
            return False
    return True


def _apply_slot_fields(plan: dict, slots: list[dict] | None) -> None:
    """슬롯에 배정된 구도(composition)·화풍을 기획 항목에 채운다."""
    slots = slots or []
    items = [plan.get("cover")] + list(plan.get("photos") or [])
    for i, item in enumerate(items):
        if not isinstance(item, dict) or not item:
            continue
        if i < len(slots) and isinstance(slots[i], dict):
            slot = slots[i]
            if slot.get("composition") is not None:
                item["composition"] = int(slot["composition"])
            if slot.get("style") and not item.get("style"):
                item["style"] = slot["style"]
        item.setdefault("topic", plan.get("topic") or "")


def media_plan_for(root: Path, section: str, slug: str, front: dict, body: str, n_photos: int,
                   previous: dict | None = None, slots: list[dict] | None = None,
                   recent: list[dict] | None = None) -> dict:
    """글 이미지 기획(프롬프트·alt·캡션·스톡 검색어)을 얻는다. 이전 기획이 사진 수·화풍과 맞으면 재사용.

    우선순위: 제목 핵심 주제의 구체 장면 사전(topic_scenes) → Gemini 기획 → 폴백 프롬프트.
    최근 발행 글에서 쓴 주제(avoid_topics)·장면은 피한다.
    """
    if _plan_matches_styles(previous, slots, n_photos):
        return {"cover": previous["cover"], "photos": previous["photos"][:n_photos],
                "model": previous.get("model", ""), "planned_at": previous.get("planned_at", ""),
                "topic": previous.get("topic", ""),
                "topic_version": previous.get("topic_version"),
                "slots": previous.get("slots") or slots}
    title = front.get("title", "")
    recent = recent or []
    avoid_topics = [str(r.get("topic") or "") for r in recent if r.get("topic")]
    plan = topic_scenes.topic_plan(title, front.get("description", ""), front.get("summary") or [],
                                   n_photos, slots=slots, avoid_topics=avoid_topics)
    if plan is None:
        try:
            avoid_scenes = [str(r.get("cover_scene") or "") for r in recent[:3] if r.get("cover_scene")]
            plan = ai_image.plan_media(title, front.get("description", ""), front.get("summary") or [],
                                       SECTION_LABELS.get(section, "생활콕"), content_h2_titles(body), n_photos,
                                       slots=slots, avoid_scenes=avoid_scenes)
        except Exception as e:  # noqa: BLE001 — 기획 실패는 폴백 프롬프트로
            print(f"  ! 이미지 기획(Gemini) 실패({type(e).__name__}) — 폴백 프롬프트 사용: {slug}", file=sys.stderr)
    if not plan:
        plan = fallback_plan(front, section, body, n_photos, slots=slots)
    plan.setdefault("topic_version", topic_scenes.TOPIC_VERSION)
    plan.setdefault("topic", "")
    if not plan.get("planned_at"):
        plan["planned_at"] = today_kst()
    _apply_slot_fields(plan, slots)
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
                      title: str, description: str, label: str, style: str | None = None) -> tuple[Image.Image, dict]:
    """후보 이미지를 생성 → 품질 검사 → Gemini 비전 주제 검수. 부적합하면 프롬프트를 보정해 재생성."""
    base_prompt = item.get("prompt") or ""
    alt = item.get("alt") or f"{title} {label}"
    style = style if style in ai_image.AI_STYLES else ai_image.DEFAULT_AI_STYLE
    best: tuple[float, Image.Image, dict] | None = None
    last_reason = "생성 실패"
    cur_prompt = base_prompt
    variant = seed_index
    comp = item.get("composition")
    if isinstance(comp, int) or (isinstance(comp, str) and str(comp).isdigit()):
        variant = int(comp)  # 슬롯별 구도(compositions) — 최근 글과 같은 구도를 피해 배정된 값
    for attempt in range(4):
        prompt = ai_image.final_prompt(cur_prompt, attempt, style=style, variant=variant)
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
        rv = ai_image.review_image(raw_jpeg, title, description, alt=alt, expected_style=style)
        meta = {
            "provider": gen["provider"], "model": gen["model"], "prompt": prompt, "seed": gen["seed"],
            "attempt": attempt, "quality": q, "style": style,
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
            revised = ai_image.revise_prompt(cur_prompt, title, description, alt, rv.get("reason", ""), style=style)
            if revised:
                cur_prompt = revised
    if best is not None:
        return best[1], best[2]
    raise ai_image.ImageGenError(f"{label} 생성 실패(4회 재시도): {last_reason}")


def _ai_cover(root: Path, section: str, slug: str, front: dict, cover: dict, plan_cover: dict | None,
              style: str | None = None) -> dict:
    title = front.get("title", "")
    description = front.get("description", "")
    style = style if style in ai_image.AI_STYLES else ai_image.DEFAULT_AI_STYLE
    item = dict(plan_cover or {})
    if not item.get("prompt"):
        item = fallback_plan(front, section, "", 1)["cover"]
    # AI 생성 이미지는 기획 alt를 우선한다(외부 사진용 스펙 alt가 실제 이미지와 어긌리지 않게)
    item["alt"] = clean_inline(item.get("alt") or cover.get("alt") or f"{title} 대표 이미지")
    item["caption"] = clean_inline(cover.get("caption") or item.get("caption") or "")
    img, meta = _generate_checked(slug, 0, item, COVER_GEN_W, COVER_GEN_H, COVER_W, COVER_H, title, description,
                                  "대표 이미지", style=style)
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
        "slug": slug, "section": section, "kind": "cover-ai", "requested_type": "ai", "style": style,
        "width": COVER_W, "height": COVER_H, "alt": alt_final, "caption": caption_final,
        "credit": "", "credit_url": "", "license": "AI 생성(생활콕)", "source": "ai-generated",
        "provider": meta["provider"], "model": meta["model"], "prompt": meta["prompt"], "seed": meta["seed"],
        "quality": meta["quality"], "ai_review": meta["ai_review"], "sha256": _sha256(jpg),
        "generated_at": today_kst(),
    }


def _ai_photo(root: Path, section: str, slug: str, front: dict, item: dict, index: int,
              style: str | None = None) -> dict:
    title = front.get("title", "")
    description = front.get("description", "")
    item = dict(item or {})
    style = style if style in ai_image.AI_STYLES else item.get("style") or "studio_object"
    if not item.get("prompt"):
        item = fallback_plan(front, section, "", index, slots=[
            {"role": "photo", "style": style} for _ in range(index)])["photos"][index - 1]
    item.setdefault("alt", f"{title} 본문 사진 {index}")
    item.setdefault("caption", "")
    img, meta = _generate_checked(slug, index, item, PHOTO_GEN_W, PHOTO_GEN_H, PHOTO_W, PHOTO_H,
                                  title, description, f"본문 사진 {index}", style=style)
    alt_final = clean_inline(meta.get("alt") or item.get("alt") or f"{title} 본문 사진 {index}")
    caption_final = clean_inline(meta.get("caption") or item.get("caption") or "")
    sdir = _slug_dir(root, slug)
    sdir.mkdir(parents=True, exist_ok=True)
    jpg = sdir / f"photo-{index}.jpg"
    img.save(jpg, format="JPEG", quality=82, optimize=True, progressive=True)
    return {
        "slug": slug, "section": section, "kind": "photo-ai", "requested_type": "ai", "style": style,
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


# ---------------------------------------------------------------------------
# 유형 A — 무료 스톡 실사 게이트 (후보 → 품질 → 비전 주제 검수 → 중복 차단)
# ---------------------------------------------------------------------------

def _stock_entry_base(slug: str, section: str, kind: str, width: int, height: int,
                      res: dict, item: dict, alt_default: str) -> dict:
    c = res["cand"]
    rv = res["review"]
    alt = clean_inline(rv.get("alt") or item.get("alt") or alt_default)
    caption = clean_inline(rv.get("caption") or item.get("caption") or "")
    return {
        "slug": slug, "section": section, "kind": kind, "requested_type": "stock",
        "style": "real_photo", "width": width, "height": height, "alt": alt, "caption": caption,
        "credit": sources.credit_text(c), "credit_url": c.get("page_url") or "",
        "license": c.get("license_short", ""), "license_url": c.get("license_url", ""),
        "source": c.get("source", ""), "source_origin": c.get("origin", ""),
        "source_title": c.get("file_title") or c.get("title", ""),
        "source_url": c.get("page_url") or "", "artist": c.get("artist", ""),
        "quality": res["quality"], "topic_check": "pass",
        "verified_by": rv.get("model", "gemini-vision"), "ai_review": rv,
        "fetched_at": today_kst(),
    }


def _acquire_stock(slug: str, section: str, front: dict, item: dict, out_w: int, out_h: int,
                   manifest: dict) -> dict | None:
    """무료 스톡 후보를 검색·다운로드·품질 검사·Gemini 비전 검수를 통과한 하나만 돌려준다.

    통과 기준: CC0/PD(소스 단계) + 해상도 ≥ 목표 + 엔트로피·표준편차 통과 +
    Gemini 비전(관련성 score≥6, 글자 깨짐·기괴함·워터마크 없음) + 다른 글과 SHA/출처 중복 없음.
    실패·검수 불가는 None(AI 대체). 탈락 후보는 manifest["stock_rejected"]에 기록해 반복 시도하지 않는다.
    """
    if not stock_enabled():
        return None
    title = front.get("title", "")
    description = front.get("description", "")
    queries = _stock_queries(front, section, item)
    rejected = manifest.setdefault("stock_rejected", {})
    stats = manifest.setdefault("stock_stats", {"queries": 0, "reviewed": 0, "passed": 0, "rejected": 0,
                                                 "download_failed": 0, "vision_unavailable": 0})
    stats["queries"] = int(stats.get("queries") or 0) + 1
    cands: list[dict] = []
    seen_key: set[str] = set()
    for q in queries:
        for c in sources.search_stock(q, limit=8):
            k = _stock_key(c)
            if k in seen_key:
                continue
            seen_key.add(k)
            cands.append(c)
    cands.sort(key=sources.score_candidate, reverse=True)
    tried = 0
    for c in cands:
        key = _stock_key(c)
        if not c or not key or key in rejected:
            continue
        if _stock_conflict(c, manifest, slug):
            rejected[key] = f"다른 글에서 사용 중({today_kst()})"
            continue
        if tried >= MAX_STOCK_DOWNLOADS:
            break
        tried += 1
        url = c.get("thumb_url") or c.get("file_url") or ""
        try:
            raw = sources.download_bytes(url, timeout=30)
            im = Image.open(io.BytesIO(raw))
            im.load()
            im = ImageOps.exif_transpose(im).convert("RGB")
        except Exception as e:  # noqa: BLE001 — 다운로드·디코딩 실패 후보는 건너뛴다
            rejected[key] = f"다운로드 실패({type(e).__name__})"
            stats["download_failed"] = int(stats.get("download_failed") or 0) + 1
            continue
        if im.width < out_w or im.height < out_h:
            rejected[key] = f"해상도 부족({im.width}x{im.height})"
            continue
        fitted = ImageOps.fit(im, (out_w, out_h), method=Image.LANCZOS, centering=(0.5, 0.5))
        q = ai_image.quality_check(fitted)
        if not q["ok"]:
            rejected[key] = f"품질 부적합(entropy={q['entropy']}, stddev={q['stddev']})"
            stats["rejected"] = int(stats.get("rejected") or 0) + 1
            continue
        rv = ai_image.review_image(_jpeg_bytes(fitted), title, description,
                                   alt=item.get("alt") or title, mode="stock")
        if rv is None:
            # 비전 검수 불가 — 무검수 외부 사진은 절대 넣지 않는다(AI 대체)
            stats["vision_unavailable"] = int(stats.get("vision_unavailable") or 0) + 1
            print(f"  · {slug} 스톡 검수 불가(Gemini 비전 응답 없음) — AI 대체", file=sys.stderr)
            return None
        stats["reviewed"] = int(stats.get("reviewed") or 0) + 1
        if not rv.get("ok"):
            rejected[key] = f"비전 검수 탈락(score={rv.get('score')}): {str(rv.get('reason', ''))[:60]}"
            stats["rejected"] = int(stats.get("rejected") or 0) + 1
            print(f"  · {slug} 스톡 탈락 {c.get('source', '')} {c.get('title', '')[:30]} — "
                  f"score={rv.get('score')} {str(rv.get('reason', ''))[:50]}", file=sys.stderr)
            continue
        stats["passed"] = int(stats.get("passed") or 0) + 1
        return {"img": fitted, "cand": c, "quality": q, "review": rv}
    return None


def _stock_cover(root: Path, section: str, slug: str, front: dict, cover: dict, plan_cover: dict | None,
                 manifest: dict) -> dict | None:
    item = dict(plan_cover or {})
    if not item.get("alt"):
        item["alt"] = clean_inline(cover.get("alt") or f"{front.get('title', '')} 대표 이미지")
    res = _acquire_stock(slug, section, front, item, COVER_W, COVER_H, manifest)
    if res is None:
        return None
    sdir = _slug_dir(root, slug)
    sdir.mkdir(parents=True, exist_ok=True)
    jpg = sdir / "cover.jpg"
    res["img"].save(jpg, format="JPEG", quality=82, optimize=True, progressive=True)
    old = sdir / "cover.png"
    if old.exists():
        old.unlink()
    entry = _stock_entry_base(slug, section, "cover-photo", COVER_W, COVER_H, res, item,
                              f"{front.get('title', '')} 대표 이미지")
    entry["sha256"] = _sha256(jpg)
    return entry


def _stock_photo(root: Path, section: str, slug: str, front: dict, item: dict, index: int,
                 manifest: dict) -> dict | None:
    item = dict(item or {})
    item.setdefault("alt", clean_inline(f"{front.get('title', '')} 본문 사진 {index}"))
    res = _acquire_stock(slug, section, front, item, PHOTO_W, PHOTO_H, manifest)
    if res is None:
        return None
    sdir = _slug_dir(root, slug)
    sdir.mkdir(parents=True, exist_ok=True)
    jpg = sdir / f"photo-{index}.jpg"
    res["img"].save(jpg, format="JPEG", quality=82, optimize=True, progressive=True)
    entry = _stock_entry_base(slug, section, "photo-stock", PHOTO_W, PHOTO_H, res, item,
                              f"{front.get('title', '')} 본문 사진 {index}")
    entry["sha256"] = _sha256(jpg)
    return entry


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
    elif kind in ("cover-photo", "photo-stock"):
        if entry.get("topic_check") != "pass":
            return False
    return True


def ensure_cover(root: Path, section: str, slug: str, front: dict, cover: dict,
                 manifest: dict, force: bool = False, plan_cover: dict | None = None,
                 style: str | None = None) -> dict:
    """대표 이미지 확보. 통과한 기존 이미지가 있으면(force가 아니면) 재사용한다.

    want="stock"이면 무료 스톡 실사 게이트를 먼저 시도하고, 실패하면 AI(style)로 대체한다.
    """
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
                entry.setdefault("style", "real_photo")
                return entry
            manifest.setdefault("external_rejected", {})[slug] = cover.get("file")
            want = "ai"

    if want == "stock":
        if not force and entry_existing and entry_existing.get("kind") in ("cover-photo", "cover-ai") \
                and _reusable(entry_existing, url_existing, root, entry_existing.get("kind")):
            return entry_existing
        entry = _stock_cover(root, section, slug, front, cover, plan_cover, manifest)
        if entry is not None:
            return entry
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
    return _ai_cover(root, section, slug, front, cover, plan_cover, style=style)


def ensure_photos(root: Path, section: str, slug: str, front: dict, plan_photos: list[dict], n_photos: int,
                  manifest: dict, force: bool = False, slot_plans: list[dict] | None = None) -> list[dict]:
    """본문 삽입 사진(photo-1.jpg, photo-2.jpg) 확보. 통과한 기존 사진은 재사용한다.

    slot_plans의 각 슬롯: {"source": "stock"|"ai", "style": 화풍}. stock은 무료 스톡 게이트를 먼저
    시도하고 실패하면 같은 화풍의 AI로 대체한다.
    """
    existing = (manifest.get("posts") or {}).get(slug) or {}
    images = manifest.setdefault("images", {})
    entries: list[dict] = []
    for i in range(1, n_photos + 1):
        url = mf.post_image_url(slug, f"photo-{i}.jpg")
        prev = images.get(url)
        if not force and prev and _reusable(prev, url, root, prev.get("kind") or "photo-ai"):
            prev["url"] = url
            entries.append(prev)
            continue
        item = plan_photos[i - 1] if i - 1 < len(plan_photos) else {}
        slot = slot_plans[i - 1] if slot_plans and i - 1 < len(slot_plans) else {}
        style = slot.get("style") or item.get("style") or STYLIZED_STYLES[(i - 1) % len(STYLIZED_STYLES)]
        entry = None
        if slot.get("source") == "stock":
            entry = _stock_photo(root, section, slug, front, item, i, manifest)
        if entry is None:
            try:
                entry = _ai_photo(root, section, slug, front, item, i, style=style)
            except ai_image.ImageGenError as e:
                # 2026-12-27 실사고: 본문 사진 2가 AI 검수 탈락을 반복하면 글 전체를 버리지 않고,
                # 이미 확보한 본문 사진(1장 이상)으로 마무리한다(대표+본문 1장+도표 = 2~3장 기준 충족).
                if entries:
                    print(f"  ! 본문 사진 {i} 생성 실패({str(e)[:120]}) — 확보한 {len(entries)}장으로 대체",
                          file=sys.stderr)
                    break
                raise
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
    """글 하나에 대표 이미지·본문 사진 1~2장·한글 도표를 혼합 규칙으로 만들고 본문을 돌려준다.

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

    # 슬롯별 유형·화풍·구도 배정(스톡 실사 + AI 다중 화풍 + 도표). 최근 발행 글의 화풍·주제를 피한다.
    recent = recent_usage(root, slug, manifest)
    mix = plan_mix(slug, section, n_photos, sp, recent=recent)
    plan_slots = [{"role": "cover", "style": mix["cover"]["ai_style"],
                   "composition": mix["cover"].get("composition", 0)}] + [
        {"role": "photo", "style": ps["style"], "composition": ps.get("composition", i)} for i, ps in enumerate(mix["photos"])]

    prev_cover_entry = manifest["images"].get(prev_post.get("cover")) if prev_post.get("cover") else None
    need_cover = force or not (prev_cover_entry and _reusable(
        prev_cover_entry, prev_post.get("cover"), root, prev_cover_entry.get("kind") or ""))
    need_photos_any = any(
        not (not force and (manifest["images"].get(mf.post_image_url(slug, f"photo-{i}.jpg")) or {}).get("kind")
             and _reusable(manifest["images"].get(mf.post_image_url(slug, f"photo-{i}.jpg")),
                           mf.post_image_url(slug, f"photo-{i}.jpg"), root,
                           manifest["images"][mf.post_image_url(slug, f"photo-{i}.jpg")].get("kind")))
        for i in range(1, n_photos + 1))

    # 기존에 통과한 이미지가 다 있으면 기획(Gemini)을 다시 부르지 않는다.
    plan = None
    prev_plan = prev_post.get("image_plan") if not force else None
    if need_cover or need_photos_any:
        plan = media_plan_for(root, section, slug, front, body, n_photos, prev_plan, slots=plan_slots,
                              recent=recent)
    plan_cover = (plan or {}).get("cover")
    plan_photos = (plan or {}).get("photos") or []

    cover_want = dict(sp["cover"])
    cover_want["type"] = mix["cover"]["source"] if mix["cover"]["source"] in ("stock", "card", "photo") else "ai"
    cover_entry = ensure_cover(root, section, slug, front, cover_want, manifest, force=force,
                               plan_cover=plan_cover, style=mix["cover"]["ai_style"])
    cover_url = mf.post_image_url(slug, "cover.png" if cover_entry["kind"] == "cover-card" else "cover.jpg")
    cover_entry["url"] = cover_url

    # 대표 스톡이 없어 AI로 대체됐다면 본문 사진 1도 스톡 실사를 시도해 실사·AI를 섞는다.
    photo_slots = [dict(x) for x in mix["photos"]]
    if mix["cover"]["source"] == "stock" and cover_entry.get("kind") == "cover-ai" and photo_slots \
            and photo_slots[0].get("source") == "ai":
        photo_slots[0] = {**photo_slots[0], "source": "stock"}

    photo_entries = ensure_photos(root, section, slug, front, plan_photos, n_photos, manifest,
                                  force=force, slot_plans=photo_slots)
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
        "mix": {
            "cover": {"kind": cover_entry["kind"], "style": cover_entry.get("style", "")},
            "photos": [{"url": pe["url"], "kind": pe["kind"], "style": pe.get("style", "")} for pe in photo_entries],
            "diagram": diagram_entry.get("diagram_type", ""),
        },
    }
    if plan:
        post_meta["image_plan"] = {"cover": plan["cover"], "photos": plan["photos"][:n_photos],
                                   "model": plan.get("model", ""), "planned_at": plan.get("planned_at", ""),
                                   "topic": plan.get("topic", ""),
                                   "topic_version": plan.get("topic_version"),
                                   "slots": plan_slots}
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
        "mix": post_meta["mix"],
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


def redraw_diagrams(root: Path = ROOT, slugs: list[str] | None = None) -> list[dict]:
    """기존 글의 SVG 도표(diagram-1.svg)만 현재 템플릿으로 다시 그린다(AI·사진 생성 없음).

    도표 템플릿(글자 정렬·여백 규칙 등)을 바꾼 뒤 기존 발행 글에도 일괄 적용할 때 쓴다.
    매니페스트의 도표 width/height도 새 크기로 갱신한다.
    """
    root = Path(root)
    manifest = mf.load_manifest(root)
    specs = mf.load_specs(root)
    from markdown_lite import parse_front_matter  # noqa: E402

    results = []
    for sec, p in iter_posts(root):
        if slugs and p.stem not in slugs:
            continue
        front, _body = parse_front_matter(p.read_text(encoding="utf-8"))
        sp = merge_partial_spec(resolve_spec(specs, p.stem, sec, front), None)
        url = mf.post_image_url(p.stem, "diagram-1.svg")
        svg, w, h = diagrams.build_svg(sp["diagram"], SECTION_LABELS.get(sec, ""))
        fp = mf.url_to_disk(url, root)
        fp.parent.mkdir(parents=True, exist_ok=True)
        changed = (not fp.exists()) or fp.read_text(encoding="utf-8") != svg
        if changed:
            fp.write_text(svg, encoding="utf-8")
        entry = manifest.get("images", {}).get(url)
        if entry is not None:
            entry["width"], entry["height"] = w, h
        results.append({"section": sec, "slug": p.stem, "height": h, "changed": changed})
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
    ap.add_argument("--redraw-diagrams", action="store_true", help="기존 글의 SVG 도표만 현재 템플릿으로 다시 그리기")
    ap.add_argument("--root", default=str(ROOT))
    args = ap.parse_args(argv)
    root = Path(args.root)

    if args.og_default:
        p = ensure_og_default(root)
        print(f"[media] og 기본 카드 생성: {p.relative_to(root)} ({p.stat().st_size:,}B)")

    if args.redraw_diagrams:
        results = redraw_diagrams(root, slugs=args.slug or None)
        for r in results:
            print(f"[media] {r['section']}/{r['slug']}: diagram {r['height']}px {'재생성' if r['changed'] else '변동없음'}")
        print(f"[media] 도표 {sum(1 for r in results if r['changed'])}/{len(results)}건 다시 그리기")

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

    if args.stats or not (args.all or args.slug or args.og_default or args.redraw_diagrams):
        st = media_stats(root)
        print(f"[media] 등록 글 {st['posts']}편 · 이미지 {st['images']}개 · 총 {st['total_bytes']:,}B "
              f"({st['total_bytes'] / 1024:.1f}KB)")
        for slug, meta in st["per_post"].items():
            print(f"  - {slug}: {meta['cover_type']}/photos {meta.get('photos', 0)}/{meta['diagram_type']} · "
                  f"{meta['bytes'] / 1024:.1f}KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
