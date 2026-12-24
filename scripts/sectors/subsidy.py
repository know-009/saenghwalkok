#!/usr/bin/env python3
"""지원금·정책 섹터 — data.go.kr 보조금24(대한민국 공공서비스) 수집 결과로 plan 생성."""
from __future__ import annotations

import re
from datetime import date

from .common import (DEFAULT_CONSTRAINTS, add_days, clean, clip_mid, fingerprint,
                     guard_fact_line, kr_date, make_plan, parse_day)

CENTRAL_ORGS = (
    "보건복지부", "고용노동부", "국토교통부", "기획재정부", "행정안전부",
    "여성가족부", "중소벤처기업부", "교육부", "과학기술정보통신부", "산업통상자원부",
    "금융위원회", "서민금융진흥원", "국세청", "문화체육관광부", "농림축산식품부",
)
LIFE_KEYWORDS = ("청년", "주거", "에너지", "출산", "육아", "건강", "장려금", "바우처", "감면", "지원")


def _deadline_text(raw) -> tuple[str, date | None, bool]:
    """보조금24 신청기한 문자열을 사람이 읽는 형태와 종료일로 바꾼다."""
    s = clean(raw)
    if not s:
        return "별도 공고 확인", None, False
    if "상시" in s:
        return "상시 신청", None, True
    if "예산" in s and "소진" in s:
        return "예산 소진 시까지", None, True
    nums = re.findall(r"(20\d{2})(\d{2})(\d{2})", s)
    if nums:
        def fmt(t):
            return f"{t[0]}-{t[1]}-{t[2]}"
        if len(nums) >= 2:
            return f"{fmt(nums[0])}~{fmt(nums[1])}", date.fromisoformat(fmt(nums[1])), False
        return fmt(nums[0]), date.fromisoformat(fmt(nums[0])), False
    return s, None, False


def _score(item: dict, today_d: date) -> float:
    score = 0.0
    dl, end, always = _deadline_text(item.get("deadline"))
    if end is not None:
        days = (end - today_d).days
        if 0 <= days <= 30:
            score += 50
        elif 30 < days <= 60:
            score += 30
        elif days < 0:
            score -= 100
    elif always:
        score += 20
    try:
        views = int(item.get("views") or 0)
    except Exception:
        views = 0
    score += min(views / 25000.0, 30)
    org = clean(item.get("org"))
    if any(o in org for o in CENTRAL_ORGS):
        score += 10
    name = clean(item.get("name"))
    if any(k in name for k in LIFE_KEYWORDS):
        score += 5
    if clean(item.get("benefit")):
        score += 5
    return score


def build_candidates(collected: dict, today: str, state: dict | None = None) -> list[dict]:
    sources = (collected or {}).get("sources") or {}
    gov = sources.get("gov24") or {}
    items = gov.get("items") or []
    if len(items) < 4:
        return []
    today_d = parse_day(today) or date.today()
    y = int(today[:4])

    clean_items = []
    seen = set()
    for it in items:
        name = clean(it.get("name"))
        if not name or name in seen:
            continue
        url = clean(it.get("url"))
        if not url.startswith("https://"):
            continue
        seen.add(name)
        clean_items.append(it)
    if len(clean_items) < 4:
        return []

    ranked = sorted(clean_items, key=lambda it: _score(it, today_d), reverse=True)
    top = ranked[:6]
    total_count = int(gov.get("total_count") or len(items))
    matched = int(gov.get("count") or len(items))

    facts: list[str] = []
    facts.append(guard_fact_line(
        f"{today} 공공데이터포털 보조금24(대한민국 공공서비스) 조회 결과 전체 서비스는 {total_count:,}건이고, "
        f"생활 밀착 키워드로 추린 항목은 {matched:,}건이다.", y))
    for it in top:
        name = clean(it.get("name"))
        org = clean(it.get("org"))
        summary = clip_mid(it.get("summary"), 110)
        target = clip_mid(it.get("target") or it.get("criteria"), 100)
        benefit = clip_mid(it.get("benefit"), 120)
        apply_method = clean(it.get("apply_method"), 40) or "공고 확인"
        dl, _end, _always = _deadline_text(it.get("deadline"))
        phone = clean(it.get("phone"), 50)
        user_type = clean(it.get("user_type"), 30)
        url = clean(it.get("url"))
        line = (f"{name}({org or '발표 기관 확인 필요'}): {summary}. "
                f"대상: {target or '공고 확인 필요'}. 지원 내용: {benefit or '공고 확인 필요'}. "
                f"신청 방법: {apply_method}. 신청 기한: {dl}."
                + (f" 대상 유형: {user_type}." if user_type else "")
                + (f" 문의: {phone}." if phone else "")
                + f" 상세 안내: {url}")
        facts.append(guard_fact_line(line, y))

    facts.append(guard_fact_line(
        f"위 조건과 기한은 {today} 보조금24 API에 등록된 내용이다. "
        "예산·기간·금액은 바뀔 수 있으므로 신청 전 보조금24와 각 부처 공고를 다시 확인해야 한다.", y))

    top_names = [clean(it.get("name")) for it in top]
    slug = f"subsidy-digest-{today}"
    title = f"{kr_date(today)} 지원금 모음 — 신청 기한 임박 정부혜택 {len(top)}선"
    description = (f"행정안전부 보조금24 공공서비스 {total_count:,}건 중 신청 기한이 임박했거나 "
                   f"많이 찾는 지원금 {len(top)}건을 골라 대상·지원 내용·신청 방법을 정리했습니다.")
    faq = [
        "신청 기한이 가장 임박한 지원금은 무엇인가요?",
        "소득이나 나이 조건은 어디에서 확인하나요?",
        "여러 지원금을 함께 신청할 수 있나요?",
        "신청은 온라인으로만 할 수 있나요?",
    ]
    outline = [
        f"① 한눈에 결론: {kr_date(today)} 보조금24 기준 신청 기한이 임박했거나 많이 찾는 지원금 {len(top)}건을 정리합니다.",
        "② 본문: 지원금 비교 표(지원금명·대상·지원 내용·신청 기한) → 항목별 대상과 지원 내용 → 신청 방법",
        "③ 주의사항: 마감 임박 항목의 기한, 중복 수혜 여부, 예산 소진 가능성",
        "④ FAQ 4개",
    ]
    notes = (
        f"{kr_date(today)} 기준 보조금24 항목입니다. 팩트 카드에 있는 지원금만 다루고, "
        "표에는 지원금명·대상·지원 내용·신청 기한 열을 넣으세요. "
        "기한이 지났거나 임박한 항목은 '공고 확인이 필요하다'고 안내하세요. "
        "모든 수치와 기한은 조회일 기준이며 변경될 수 있다고 쓰세요. "
        "본문에는 공식 출처 링크를 하나 이상 넣으세요."
    )
    plan = make_plan(
        slug=slug, section="subsidy", title=title, description=description, today=today, year=y,
        source_org="행정안전부·공공데이터포털(보조금24)",
        source_url="https://www.data.go.kr/data/15113968/openapi.do",
        review_days=7, facts=facts, outline=outline, faq=faq, notes=notes,
        constraints=DEFAULT_CONSTRAINTS + ["지원금 비교 표(|)를 1개 이상 넣으세요."],
    )
    topic_key = fingerprint("subsidy", top_names)
    return [{"bucket": "subsidy", "topic_key": topic_key, "priority": 70.0, "plan": plan}]
