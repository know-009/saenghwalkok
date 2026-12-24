#!/usr/bin/env python3
"""트렌드 섹터 — korea.kr 정책·보도자료, 보건복지부 RSS, OpenDART 공시로 plan 생성."""
from __future__ import annotations

from collections import Counter

from .common import (DEFAULT_CONSTRAINTS, clean, clip_mid, fingerprint, guard_fact_line,
                     kr_date, make_plan, short_title)

TREND_CONSTRAINTS = DEFAULT_CONSTRAINTS + [
    "이 글은 해요체로 통일하세요. 인용·법령 표시 없이 평서형(~다.) 종결을 쓰지 마세요.",
    "본문에 공식 출처 https 링크를 1개 이상 넣으세요.",
]


def _policy_candidate(sources: dict, today: str, y: int) -> dict | None:
    pol = sources.get("korea_policy") or {}
    press = sources.get("korea_press") or {}
    picked: list[dict] = []
    seen = set()
    for src in (pol, press):
        for it in (src.get("items") or []):
            title = clean(it.get("title"))
            url = clean(it.get("url"))
            if not title or not url.startswith("https://") or title in seen:
                continue
            seen.add(title)
            picked.append({
                "title": title, "url": url, "date": clean(it.get("date")),
                "dept": clean(it.get("dept")), "summary": clip_mid(it.get("summary"), 150),
            })
            if len(picked) >= (5 if src is pol else 7):
                break
    if len(picked) < 3:
        return None
    top = picked[:6]
    slug = f"policy-digest-{today}"
    title = f"{kr_date(today)} 정책·정부 소식 — {short_title(top[0]['title'], 34)}"
    description = (
        f"대한민국 정책브리핑에 올라온 정책뉴스·보도자료 중 생활에 닿는 {len(top)}건을 골라 "
        "시행 시점과 확인처를 정리했어요."
    )
    facts = [guard_fact_line(
        f"대한민국 정책브리핑(korea.kr) 정책뉴스·보도자료를 {today}에 확인해 고른 {len(top)}건이다.", y)]
    for it in top:
        facts.append(guard_fact_line(
            f"{it['date'] or today} {it['dept'] or '정부'}: {it['title']}. {it['summary']} 링크: {it['url']}", y))
    notes = (
        "보도자료 제목과 요약만 근거로 쓰고, 없는 수치·정책 내용을 지어내지 마세요. "
        "항목마다 발표 부처와 시행 시점을 함께 적고, 각 항목의 출처 링크를 본문에 넣으세요. "
        "요약에 없으면 '공고 확인이 필요하다'고 안내하세요."
    )
    plan = make_plan(
        slug=slug, section="trend", title=title, description=description, today=today, year=y,
        source_org="대한민국 정책브리핑(korea.kr)", source_url=top[0]["url"], review_days=7,
        facts=facts,
        outline=["① 한눈에 결론: 오늘 정책브리핑에서 생활에 닿는 변화를 먼저 짚습니다.",
                 "② 본문: 항목별 핵심 내용 표(발표 기관·제목·시행 시점·확인처) → 항목별 해설 → 확인 방법",
                 "③ 주의사항: 발표 시점과 시행 시점의 차이, 세부 기준은 공고 확인",
                 "④ FAQ 4개"],
        faq=["오늘 발표된 정책 중 생활에 바로 닿는 것은 무엇인가요?",
             "시행 시점은 언제인가요?",
             "혜택을 받으려면 어디에서 확인해야 하나요?",
             "발표 내용과 실제 시행 기준이 다를 수 있나요?"],
        notes=notes, constraints=TREND_CONSTRAINTS,
    )
    return {"bucket": "trend", "topic_key": fingerprint("policy", [it["title"] for it in top]),
            "priority": 54.0, "plan": plan}


def _mohw_candidate(sources: dict, today: str, y: int) -> dict | None:
    press = sources.get("mohw_press") or {}
    notice = sources.get("mohw_notice") or {}
    picked: list[dict] = []
    seen = set()
    for src, limit in ((press, 4), (notice, 2)):
        for it in (src.get("items") or []):
            title = clean(it.get("title"))
            link = clean(it.get("link"))
            if not title or not link.startswith("https://") or title in seen:
                continue
            seen.add(title)
            picked.append({"title": title, "url": link,
                           "summary": clip_mid(it.get("description"), 150)})
            if len(picked) >= limit + (4 if src is press else 6):
                break
    # press 4 + notice 2 순서 보장
    press_items = picked[:4]
    notice_items = [p for p in picked[4:] if p["title"] not in {q["title"] for q in press_items}][:2]
    top = press_items + notice_items
    if len(top) < 3:
        return None
    slug = f"mohw-briefing-{today}"
    title = f"{kr_date(today)} 보건복지부 소식 — {short_title(top[0]['title'], 34)}"
    description = (
        f"보건복지부 {kr_date(today)} 보도자료와 공지 중 생활에 닿는 {len(top)}건을 골라 "
        "핵심 내용과 확인처를 정리했어요."
    )
    facts = [guard_fact_line(
        f"보건복지부 보도자료·공지 RSS를 {today}에 확인해 고른 {len(top)}건이다.", y)]
    for it in top:
        facts.append(guard_fact_line(f"{it['title']}. {it['summary']} 링크: {it['url']}", y))
    notes = ("보도자료·공지 제목과 요약만 근거로 쓰고, 없는 수치나 제도를 지어내지 마세요. "
             "보도자료와 공지를 구분해 정리하고, 각 항목의 출처 링크를 본문에 넣으세요.")
    plan = make_plan(
        slug=slug, section="trend", title=title, description=description, today=today, year=y,
        source_org="보건복지부", source_url=top[0]["url"], review_days=7,
        facts=facts,
        outline=["① 한눈에 결론: 보건복지부의 오늘 주요 소식을 먼저 짚습니다.",
                 "② 본문: 보도자료·공지 비교 표(구분·제목·핵심 내용) → 항목별 해설 → 확인 방법",
                 "③ 주의사항: 공고·사업별 신청 기간과 대상 확인",
                 "④ FAQ 4개"],
        faq=["보건복지부의 오늘 주요 발표는 무엇인가요?",
             "새로 모집하거나 신청할 수 있는 사업은 무엇인가요?",
             "자세한 내용은 어디에서 확인하나요?",
             "공고 내용은 언제까지 유효한가요?"],
        notes=notes, constraints=TREND_CONSTRAINTS,
    )
    return {"bucket": "trend", "topic_key": fingerprint("mohw", [it["title"] for it in top]),
            "priority": 52.0, "plan": plan}


def _dart_candidate(sources: dict, today: str, y: int) -> dict | None:
    dart = sources.get("opendart") or {}
    if dart.get("status") != "ok":
        return None
    major = dart.get("major") or {}
    offering = dart.get("offering") or {}
    mitems = major.get("items") or []
    oitems = offering.get("items") or []
    if len(mitems) < 5:
        return None

    # 종목코드가 있는 상장사 공시를 우선해 중복 기업을 줄인다.
    seen_corp = set()
    picks: list[dict] = []
    for it in mitems:
        corp = clean(it.get("corp_name"))
        key = (corp, clean(it.get("report_nm")))
        if not corp or key in seen_corp:
            continue
        seen_corp.add(key)
        picks.append(it)
        if len(picks) >= 8:
            break
    if len(picks) < 4:
        return None

    bgn = clean(dart.get("bgn_de"))
    end = clean(dart.get("end_de"))
    def dash(s):
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) == 8 and s.isdigit() else s
    report_counts = Counter(clean(it.get("report_nm")) for it in mitems)
    top_reports = ", ".join(f"{name} {cnt}건" for name, cnt in report_counts.most_common(4))

    slug = f"dart-disclosures-{today}"
    title = f"{kr_date(today)} DART 주요 공시 — {short_title(clean(picks[0].get('report_nm')), 24)} 등"
    description = (
        f"금융감독원 전자공시에서 {dash(bgn)}~{dash(end)} 접수된 주요사항보고 {int(major.get('total_count') or 0):,}건 중 "
        f"눈여겨볼 공시 {len(picks)}건과 유형별 건수를 정리했어요."
    )
    facts = [
        guard_fact_line(f"OpenDART에서 {dash(bgn)}~{dash(end)} 발행공시(C) {int(offering.get('total_count') or 0):,}건, "
                        f"주요사항보고 {int(major.get('total_count') or 0):,}건을 조회했다.", y),
        guard_fact_line(f"주요사항보고 유형별 건수 상위: {top_reports}.", y),
    ]
    for it in picks:
        code = clean(it.get("stock_code"))
        corp = clean(it.get("corp_name"))
        facts.append(guard_fact_line(
            f"{dash(clean(it.get('rcept_dt')))} {corp}{'(' + code + ')' if code else ''}: "
            f"{clean(it.get('report_nm'))} (접수번호 {clean(it.get('rcept_no'))}).", y))
    if oitems:
        matched = ", ".join(f"{clean(it.get('corp_name'))}{'(' + clean(it.get('stock_code')) + ')' if it.get('stock_code') else ''}"
                            f" {clean(it.get('report_nm'))}" for it in oitems[:3])
        facts.append(guard_fact_line(f"발행공시 중 공모 관련 항목 {int(offering.get('matched_ipo_count') or len(oitems))}건: {matched}.", y))
    facts.append(guard_fact_line(
        f"위 내용은 {today} OpenDART 접수 목록의 공시명과 접수 정보만 정리한 것이다. "
        "공시 원문의 세부 내용은 DART에서 직접 확인해야 한다. 공식 출처: https://opendart.fss.or.kr/", y))

    notes = ("공시명과 접수일·기업명만 근거로 쓰고, 공시 내용의 세부 금액·조건은 추측하지 마세요. "
             "유형별 건수 표와 주요 공시 목록 표를 넣고, 원문 확인은 DART에서 하라고 안내하세요.")
    plan = make_plan(
        slug=slug, section="trend", title=title, description=description, today=today, year=y,
        source_org="금융감독원 전자공시(DART)", source_url="https://opendart.fss.or.kr/",
        review_days=7, facts=facts,
        outline=["① 한눈에 결론: 오늘 DART 주요사항보고에서 눈여겨볼 공시를 정리합니다.",
                 "② 본문: 공시 유형별 건수 표 → 주요 공시 목록 표(기업·공시명·접수일) → 확인 방법",
                 "③ 주의사항: 공시명만으로 세부 내용을 단정하지 말 것, 원문 확인",
                 "④ FAQ 4개"],
        faq=["오늘 DART 주요사항보고는 몇 건인가요?",
             "어떤 유형의 공시가 많았나요?",
             "공시 내용은 어디에서 확인하나요?",
             "공시명만으로 내용을 알 수 있나요?"],
        notes=notes, constraints=TREND_CONSTRAINTS,
    )
    topic = fingerprint("dart", [clean(it.get("rcept_no")) for it in picks])
    return {"bucket": "trend", "topic_key": topic, "priority": 56.0, "plan": plan}


def build_candidates(collected: dict, today: str, state: dict | None = None) -> list[dict]:
    sources = (collected or {}).get("sources") or {}
    y = int(today[:4])
    out: list[dict] = []
    for fn in (_policy_candidate, _mohw_candidate, _dart_candidate):
        try:
            c = fn(sources, today, y)
        except Exception:
            c = None
        if c:
            out.append(c)
    return out
