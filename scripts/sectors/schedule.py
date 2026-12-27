#!/usr/bin/env python3
"""금융·일정 섹터 — 금감원 예·적금 금리 상위, 공모주 청약 일정으로 plan 생성."""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

from .common import (DEFAULT_CONSTRAINTS, ROOT, add_days, clean, clip_mid, fingerprint,
                     guard_fact_line, kr_date, make_plan, parse_day)

RATE_TOP_N = 8


def _normalize_bank(name) -> str:
    """은행명 표기 흔들림(주식회사·법인 표기)을 지운다 — 지문 비교용."""
    s = re.sub(r"주식회사", "", clean(name))
    return re.sub(r"\s+", " ", s).strip() or clean(name)


def _rate_top(fin: dict, kind: str) -> tuple[list[dict], int]:
    """금리 옵션에서 최고금리 상위 N개를 고른다(후보 생성·중복 지문 공용)."""
    data = fin.get(kind) or {}
    items = data.get("items") or []
    if len(items) < 5:
        return [], 0
    # 정기예금은 12개월 상품 우선. 적금은 1·12·24·36개월이 섞여 있어 전체에서 상위를 고른다.
    if kind == "deposit":
        pool = [it for it in items if str(it.get("term_months")) == "12"] or list(items)
    else:
        pool = list(items)
    dedup: dict[tuple, dict] = {}
    for it in pool:
        key = (clean(it.get("bank")), clean(it.get("product")), str(it.get("term_months")))
        if key not in dedup:
            dedup[key] = it
    # 금리 동률일 때 API 응답 순서가 바뀌어도 지문이 흔들리지 않게 은행·상품명으로 고정한다.
    ranked = sorted(dedup.values(), key=lambda x: (
        -float(x.get("max_rate") or 0), -float(x.get("base_rate") or 0),
        _normalize_bank(x.get("bank")), clean(x.get("product")), str(x.get("term_months"))))
    return ranked[:RATE_TOP_N], int(data.get("count") or len(items))


def rate_signature(kind: str, top: list[dict]) -> str:
    """상위 금리·상품 구성 지문 — 날짜가 아니라 금리 판도(순위·최고금리·상품)가 바뀔 때만 달라진다."""
    rows = [
        "|".join([_normalize_bank(it.get("bank")), clean(it.get("product")), str(it.get("term_months")),
                  f"{float(it.get('base_rate') or 0):g}", f"{float(it.get('max_rate') or 0):g}"])
        for it in top
    ]
    return fingerprint(f"{kind}-rates", rows)


def _signature_from_collected(kind: str, day: str) -> str:
    """그 날 수집 데이터(data/collected/{day}.json)로 만든 금리 지문."""
    p = Path(ROOT) / "data" / "collected" / f"{day}.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return ""
    fin = (data.get("sources") or {}).get("finlife") or {}
    if fin.get("status") not in ("ok", "ok_fallback"):
        return ""
    top, _count = _rate_top(fin, kind)
    if len(top) < 4:
        return ""
    return rate_signature(kind, top)


def _published_rate_duplicates(kind: str, topic_key: str, today: str, state: dict | None) -> str:
    """기존에 발행된 같은 종류 예·적금 글(날짜 기반 주제 키 포함)과 금리 지문이 같으면 그 슬러그를 돌려준다."""
    prefix = f"{kind}-rates-top-"
    days: set[str] = set()
    for slug, meta in ((state or {}).get("published") or {}).items():
        if slug.startswith(prefix):
            d = str((meta or {}).get("date") or slug[len(prefix):])[:10]
            if parse_day(d) and d < today:
                days.add(d)
    content_dir = Path(ROOT) / "content" / "schedule"
    if content_dir.is_dir():
        for p in content_dir.glob(prefix + "*.md"):
            d = p.stem[len(prefix):]
            if parse_day(d) and d < today:
                days.add(d)
    for d in sorted(days, reverse=True):
        if _signature_from_collected(kind, d) == topic_key:
            return f"{prefix}{d}"
    return ""


def _rate_candidate(fin: dict, kind: str, today: str, y: int) -> dict | None:
    label = "정기예금" if kind == "deposit" else "적금"
    slug = f"{kind}-rates-top-{today}"
    top, count = _rate_top(fin, kind)
    if len(top) < 4:
        return None
    top1 = top[0]
    bank1 = re.sub(r"\s*주식회사|주식회사\s*", "", clean(top1.get("bank"))) or clean(top1.get("bank"))
    title = f"{y}년 {int(today[5:7])}월 {int(today[8:10])}일 {label} 금리 상위 — {bank1} 최고 {float(top1.get('max_rate') or 0):g}%"
    description = (
        f"금융감독원 금융상품한눈에에서 {today} 조회한 은행권 {label} {count}개 금리 옵션 중 "
        f"최고금리 상위 {len(top)}개의 기본금리·우대금리와 우대조건을 정리했습니다."
    )

    facts = [guard_fact_line(
        f"금융감독원 금융상품한눈에 {label} API를 {today}에 조회하면 은행권(topFinGrpNo 020000) "
        f"{label} 금리 옵션은 {count}개이고, 이 중 최고금리 상위 {len(top)}개는 아래와 같다.", y)]
    for it in top:
        bank = clean(it.get("bank"))
        product = clean(it.get("product"))
        term = clean(it.get("term_months"))
        base = float(it.get("base_rate") or 0)
        mx = float(it.get("max_rate") or 0)
        join_way = clean(it.get("join_way"), 40)
        cond = clip_mid(it.get("special_condition"), 120)
        line = (f"{bank} {product}: {term}개월, 기본금리 {base:g}%, 최고금리 {mx:g}%, 가입방법 {join_way or '영업점·온라인 확인'}."
                + (f" 우대조건: {cond}" if cond else " 우대조건 없음."))
        facts.append(guard_fact_line(line, y))

    no_pref = [it for it in top if abs(float(it.get("base_rate") or 0) - float(it.get("max_rate") or 0)) < 0.001]
    if no_pref:
        names = ", ".join(f"{clean(it.get('bank'))} {clean(it.get('product'))}" for it in no_pref[:3])
        facts.append(guard_fact_line(
            f"기본금리와 최고금리가 같은(우대조건이 없는) 상품도 있다: {names}. "
            f"이 경우 표시 금리가 별도 우대조건 없이 적용되는 금리다.", y))
    facts.append(guard_fact_line(
        f"최고금리는 대부분 우대조건을 충족해야 받을 수 있다. 금리는 가입 시점과 조건에 따라 달라지므로 "
        f"가입 전 금융회사 공시와 약관을 확인해야 한다. 예적금 이자 계산기는 생활콕 무료 도구 "
        f"/tools/deposit-calc/에서 쓸 수 있다. 공식 출처: https://finlife.fss.or.kr/", y))

    faq = [
        f"{label} 최고금리가 가장 높은 상품은 무엇인가요?",
        "최고금리는 우대조건을 모두 채워야 받을 수 있나요?",
        "우대조건이 없는 상품은 어떻게 찾나요?",
        "금리는 언제까지 유지되나요?",
    ]
    outline = [
        f"① 한눈에 결론: {today} 기준 {label} 최고금리 상위는 {bank1} {float(top1.get('max_rate') or 0):g}%다.",
        f"② {label} 금리 상위 표(은행·상품·기간·기본금리·최고금리)",
        "③ 상위 상품별 우대조건 해설",
        "④ 우대조건이 없는 상품과 기본금리 비교",
        "⑤ 가입 전 확인할 점(예금자보호·중도해지 이율·세금)",
        "⑥ 가입 순서·체크리스트",
        "⑦ 이자 계산기로 내 이자 확인하기(/tools/deposit-calc/)",
        "⑧ 주의사항",
        "⑨ FAQ 4개",
    ]
    notes = (
        f"{today} 조회 기준 금리입니다. 표에는 은행·상품명·기간·기본금리·최고금리 열을 넣으세요. "
        "최고금리와 기본금리를 구분하고, 우대조건이 붙은 상품은 조건을 함께 적으세요. "
        "금리는 수시로 바뀌므로 조회일 기준임을 밝히고 가입 전 공시 확인을 안내하세요. "
        "본문은 FAQ 제외 원고 기준 3,000~3,600자로 쓰세요. "
        "## 소제목은 본문 8개 + FAQ 1개(총 9개 안팎)로 나누어 각 소제목 사이 글자 수가 300~430자가 되게 하고, 어떤 구간도 450자를 넘기지 마세요. "
        "상품별 우대조건을 2~3문장씩 풀어 설명하고, 가입 전 확인할 점과 주의사항을 충분히 쓰세요. "
        "문장은 30~45자 안팎으로 짧게 끊으세요. "
        "본문에 [금융감독원 금융상품한눈에](https://finlife.fss.or.kr/) 공식 출처 링크를 반드시 넣으세요."
    )
    plan = make_plan(
        slug=slug, section="schedule", title=title, description=description, today=today, year=y,
        source_org="금융감독원 금융상품한눈에", source_url="https://finlife.fss.or.kr/",
        review_days=7, facts=facts, outline=outline, faq=faq, notes=notes,
        constraints=DEFAULT_CONSTRAINTS + ["비교 표(|)를 1개 이상 넣으세요."],
        extra={"target_chars": [3000, 3600]},
    )
    return {
        "bucket": "schedule",
        # 날짜가 아니라 상위 8개 상품·은행·금리 요약 지문을 주제 키로 쓴다.
        # 같은 금리 판도면 며칠이 지나도 같은 키 → topic_duplicate로 건너뛰고, 금리가 바뀌면 새 글로 올라온다.
        "topic_key": rate_signature(kind, top),
        "priority": 64.0 if kind == "deposit" else 60.0,
        "plan": plan,
    }


def _parse_ipo_range(text: str, today_d: date) -> tuple[date, date] | None:
    s = clean(text)
    m = re.match(r"(\d{4})\.(\d{1,2})\.(\d{1,2})\s*~\s*(?:(\d{4})\.)?(\d{1,2})\.(\d{1,2})", s)
    if not m:
        return None
    y1, m1, d1, y2, m2, d2 = m.groups()
    try:
        start = date(int(y1), int(m1), int(d1))
        end = date(int(y2) if y2 else int(y1), int(m2), int(d2))
    except ValueError:
        return None
    return start, end


def _ipo_candidate(src: dict, today: str, y: int) -> dict | None:
    items = src.get("items") or []
    today_d = parse_day(today) or date.today()
    upcoming = []
    for it in items:
        rng = _parse_ipo_range(it.get("schedule"), today_d)
        if not rng:
            continue
        start, end = rng
        if end < today_d or (start - today_d).days > 60:
            continue
        upcoming.append((start, it))
    upcoming.sort(key=lambda x: x[0])
    if len(upcoming) < 2:
        return None
    top = [it for _s, it in upcoming[:8]]
    names = [clean(it.get("name")) for it in top]
    slug = f"ipo-upcoming-{today}"
    title = f"{kr_date(today)} 공모주 청약 일정 — 다가오는 {len(top)}종목 희망 공모가·주간사"
    description = (
        f"38커뮤니케이션 공모청약 일정표와 DART 공시를 {today} 기준으로 확인해 "
        f"다가오는 공모주 {len(top)}종목의 청약 일정·희망 공모가·주간사를 정리했습니다."
    )
    facts = [guard_fact_line(
        f"38커뮤니케이션 공모청약일정 표를 {today}에 확인한 결과, 청약 예정 종목은 {len(top)}개(최대 8개 표시)다.", y)]
    for it in top:
        facts.append(guard_fact_line(
            f"{clean(it.get('schedule'))} {clean(it.get('name'))}: 희망 공모가 {clean(it.get('hope_price')) or '미정'}, "
            f"확정 공모가 {clean(it.get('fixed_price')) or '-'}, 주간사 {clean(it.get('sponsor')) or '확인 필요'}.", y))
    facts.append(guard_fact_line(
        f"38커뮤니케이션 일정표는 공개 자료이며 공모 일정·공모가는 변경될 수 있다. "
        "청약 전 각 종목의 증권신고서(투자설명서)를 금융감독원 전자공시(DART)에서 확인해야 한다. "
        "이 글은 공모주 투자 권유가 아니며 청약 결과·수익을 보장하지 않는다. "
        "공식 출처: https://opendart.fss.or.kr/", y))
    faq = [
        "다음 공모주 청약 일정은 언제인가요?",
        "희망 공모가와 확정 공모가는 어떻게 다른가요?",
        "공모주 청약 전에 무엇을 확인해야 하나요?",
        "청약 일정은 바뀔 수 있나요?",
    ]
    plan = make_plan(
        slug=slug, section="schedule", title=title, description=description, today=today, year=y,
        source_org="금융감독원 전자공시(DART)·38커뮤니케이션",
        source_url="https://opendart.fss.or.kr/", review_days=14,
        facts=facts,
        outline=["① 한눈에 결론: 다가오는 공모주 청약 일정과 첫 종목을 정리합니다.",
                 "② 본문: 공모주 일정 표(종목·청약일·희망 공모가·주간사) → 일정 확인 방법 → 투자 전 확인 사항",
                 "③ 주의사항: 일정·공모가 변경 가능, 증권신고서 확인, 투자 손실 위험",
                 "④ FAQ 4개"],
        faq=faq,
        notes=("표에는 종목·청약 일정·희망 공모가·주간사 열을 넣으세요. "
               "일정과 공모가는 변경될 수 있으며 투자 권유가 아니라고 안내하세요."),
        constraints=DEFAULT_CONSTRAINTS + ["비교 표(|)를 1개 이상 넣으세요."],
    )
    return {"bucket": "schedule", "topic_key": fingerprint("ipo", names + [clean(it.get("schedule")) for it in top]),
            "priority": 58.0, "plan": plan}


def build_candidates(collected: dict, today: str, state: dict | None = None) -> list[dict]:
    sources = (collected or {}).get("sources") or {}
    y = int(today[:4])
    out: list[dict] = []
    fin = sources.get("finlife") or {}
    if fin.get("status") in ("ok", "ok_fallback"):
        for kind in ("deposit", "saving"):
            c = _rate_candidate(fin, kind, today, y)
            if not c:
                continue
            # 날짜 기반 주제 키로 이미 발행된 이전 예·적금 글도 수집 데이터 지문으로 비교해 중복을 막는다.
            dup = _published_rate_duplicates(kind, c["topic_key"], today, state)
            if dup:
                c["duplicate_of"] = dup
            out.append(c)
    ipo = sources.get("ipo38") or {}
    if ipo.get("status") == "ok":
        c = _ipo_candidate(ipo, today, y)
        if c:
            out.append(c)
    return out
