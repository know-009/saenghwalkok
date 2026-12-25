#!/usr/bin/env python3
"""섹터 모듈 공통 유틸 — 날짜·문구 다듬기·지문(멱등성)·팩트 가드."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

KST_OFFSET_DAYS = 0
WEEKDAYS = ("월", "화", "수", "목", "금", "토", "일")

ROOT = Path(__file__).resolve().parents[2]


def today_kst() -> str:
    from datetime import timezone
    return datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d")


def parse_day(s: str) -> date | None:
    try:
        return date.fromisoformat(str(s)[:10])
    except Exception:
        return None


def add_days(day: str, n: int) -> str:
    d = parse_day(day) or date.today()
    return (d + timedelta(days=n)).isoformat()


def kr_date(day: str) -> str:
    d = parse_day(day)
    if not d:
        return str(day)
    return f"{d.year}년 {d.month}월 {d.day}일"


def weekday_ko(day: str) -> str:
    d = parse_day(day)
    return WEEKDAYS[d.weekday()] if d else ""


def clean(value, limit: int | None = None) -> str:
    """한 줄로 정리하고 필요하면 말줄임. HTML 태그·중복 공백을 제거한다."""
    s = re.sub(r"<[^>]+>", " ", str(value or ""))
    s = s.replace("\r", " ").replace("\n", " ")
    s = re.sub(r"\s+", " ", s).strip()
    if limit and len(s) > limit:
        s = s[: max(1, limit - 1)].rstrip() + "…"
    return s


def short_title(text: str, limit: int = 30) -> str:
    s = clean(text)
    s = re.sub(r"^\[[^\]]+\]\s*", "", s)
    s = re.sub(r"^\([^)]+\)\s*", "", s)
    if len(s) <= limit:
        return s
    cut = s[:limit]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,·…") + "…"


def fingerprint(prefix: str, parts) -> str:
    """같은 주제가 다른 날 다시 발행되지 않도록 항목 식별자를 정렬해 해시한다."""
    joined = "|".join(sorted(str(p) for p in parts if str(p).strip()))
    h = hashlib.sha1(joined.encode("utf-8")).hexdigest()[:16]
    return f"{prefix}:{h}"


def clip_mid(value, limit: int = 110) -> str:
    """문장 중간을 줄이지 않고 끝만 말줄임한다(사실 카드용)."""
    return clean(value, limit=limit)


def make_plan(*, slug: str, section: str, title: str, description: str, today: str,
              year: int | None = None, source_org: str = "", source_url: str = "",
              review_days: int = 14, facts: list[str], outline: list[str] | None = None,
              faq: list[str] | None = None, notes: str = "",
              constraints: list[str] | None = None, media: dict | None = None,
              extra: dict | None = None) -> dict:
    y = year if year is not None else int(today[:4])
    plan = {
        "slug": slug,
        "section": section,
        "title": clean(title, 80),
        "description": clean(description, 160),
        "date": today,
        "updated": today,
        "year": y,
        "source_org": source_org,
        "source_url": source_url,
        "retrieved_at": today,
        "review_date": add_days(today, review_days),
        "facts": [clean(f, 420) for f in facts if clean(f)],
        "outline": outline or [],
        "faq": faq or [],
        "notes": clean(notes, 900),
        "constraints": [clean(c, 240) for c in (constraints or []) if clean(c)],
    }
    if media:
        plan["media"] = media
    if extra:
        plan.update(extra)
    return plan


# 확정되지 않은 연도 상수 키워드(validate_post와 같은 출처) — 자동 생성 팩트에서
# 숫자가 붙어 오류가 나지 않도록 사전에 걸러낸다.
def unconfirmed_keywords_for_year(year: int) -> list[str]:
    try:
        data = json.loads((ROOT / "data" / "yearly_constants.json").read_text(encoding="utf-8"))
    except Exception:
        return []
    out: list[str] = []
    for c in data:
        if c.get("year") == year and c.get("confirmed") == "unconfirmed":
            out.extend(c.get("keywords") or [])
    return out


_NUM_UNIT_RE = re.compile(r"(?<![\d,])(\d[\d,]*(?:\.\d+)?)\s*(만\s*원|원|%|퍼센트)")


def guard_fact_line(line: str, year: int) -> str:
    """미확정 상수 키워드 주변에 숫자가 있으면 '확인 필요'를 덧붙여 검증 오류를 막는다."""
    kws = unconfirmed_keywords_for_year(year)
    if not kws:
        return line
    if any(k in line for k in kws) and _NUM_UNIT_RE.search(line) and "확인 필요" not in line:
        return line.rstrip() + " (수치는 확인 필요)"
    return line


def filter_digits_ok(line: str, year: int) -> str:
    return guard_fact_line(line, year)


DEFAULT_CONSTRAINTS = [
    "팩트 카드에 없는 숫자·날짜·기관명·제도는 새로 만들지 마세요.",
    "확정되지 않은 2027년 상수(건강보험료율·장기요양보험료율·국민연금 보험료율·기준중위소득·근로장려금·자녀장려금 등)는 숫자 없이 '확인 필요'로만 표기하세요.",
    "AI 상투어와 번역투를 쓰지 마세요.",
    "본문에 이미지 줄(![설명](경로))과 <img>·<figure> 태그를 직접 쓰지 마세요 — 사진·도표는 파이프라인이 자동 삽입하며, 임의 이미지 경로는 반려됩니다.",
    "summary 3줄(각 60자 이내)·표(|) 또는 체크리스트·FAQ 3~5개·공식 출처 https 링크 1개 이상을 빠뜨리지 마세요.",
]
