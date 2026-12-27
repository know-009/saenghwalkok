#!/usr/bin/env python3
"""트렌드 섹터 — korea.kr 정책·보도자료, 보건복지부 RSS, OpenDART 공시로 plan 생성.

제목 규칙(2026-12-27 검색 유입·클릭률 강화): 날짜 나열형('2026년 12월 27일 … 이슈 … 핵심 정보 정리')을
피하고, 구체적인 검색 질의형 롱테일·사안을 앞부분에 둔 25~42자 안팎의 실용 제목을 만든다.
과장·낚시성 표현과 AI 상투어는 쓰지 않는다.
"""
from __future__ import annotations

import re
from collections import Counter

from .common import (DEFAULT_CONSTRAINTS, clean, clip_mid, fingerprint, guard_fact_line,
                     kr_date, make_plan, short_title)

# 연도·월 표기가 필요할 때만 자연스럽게, 제목 앞부분에는 검색 질의·핵심 사안을 둔다.
TITLE_PREFERRED_MAX = 42
TITLE_HARD_MAX = 80
CLICKBAIT_WORDS: tuple[str, ...] = ("충격", "무조건", "역대급", "경악", "난리", "소름", "대박", "미쳤다")
# 제목 앞에 우선 배치할 검색 의도 표현
TITLE_INTENT_WORDS: tuple[str, ...] = (
    "방법", "신청", "조건", "기간", "환급", "조회", "대상", "기준", "마감", "금액", "인상",
    "납부", "확인", "서류", "언제", "얼마", "가격", "비교", "차이", "사용처", "등록", "발급",
    "자격", "요건", "절약", "혜택", "일정", "날짜", "계산", "증명서", "확인서",
)

TREND_CONSTRAINTS = DEFAULT_CONSTRAINTS + [
    "이 글은 해요체로 통일하세요. 인용·법령 표시 없이 평서형(~다.) 종결을 쓰지 마세요.",
    "본문에 공식 출처 https 링크를 1개 이상 넣으세요.",
    "제목은 날짜 나열형('2026년 12월 27일 … 이슈/소식 … 핵심 정보 정리')을 피하고, "
    "검색 질의형 롱테일 키워드를 앞부분에 두어 25~42자 안팎으로 쓰세요. "
    "과장·낚시 표현('충격', '무조건', '역대급')과 AI 상투어는 금지합니다.",
]


def _sanitize_title(title: str) -> str:
    """제목에서 과장·낚시성 단어를 지우고 길이를 8~80자로 맞춘다(검증 하한 유지)."""
    raw = clean(title)
    s = raw
    for w in CLICKBAIT_WORDS:
        s = s.replace(w, "")
    s = re.sub(r"\s{2,}", " ", s).strip(" -—·,")
    if len(s) < 8:
        s = raw
    if len(s) > TITLE_HARD_MAX:
        s = s[: TITLE_HARD_MAX - 1].rstrip() + "…"
    return s


def _search_title(main_kw: str, longtails: list[str]) -> str:
    """검색 질의형 롱테일을 앞부분에 둔 실용 제목 — 날짜 나열형·과장·낚시 문구를 쓰지 않는다."""
    main_kw = clean(main_kw)
    lts: list[str] = []
    for x in longtails:
        s = clean(x).strip(" ?!.,")
        if s and s not in lts:
            lts.append(s)
    primary = next((s for s in lts if 4 <= len(s) <= 30 and any(w in s for w in TITLE_INTENT_WORDS)), "")
    if not primary:
        primary = next((s for s in lts if 4 <= len(s) <= 30), "")
    if not primary:
        base = f"{main_kw} 오늘 확인할 핵심 내용과 방법" if main_kw else "오늘 확인할 생활 정보 핵심"
        return _sanitize_title(base)
    secondary = ""
    for s in lts:
        if s == primary:
            continue
        k1, k2 = s.replace(" ", ""), primary.replace(" ", "")
        if k1 in k2 or k2 in k1:
            continue
        secondary = s
        break
    title = primary
    if secondary and len(f"{primary}, {secondary}") <= TITLE_PREFERRED_MAX:
        title = f"{primary}, {secondary}"
    if len(title) < 25:
        # 짧은 검색어만 있을 때는 과장 없이 실용 꼬리로 25~42자 안팎을 채운다.
        for tail in (" — 지금 확인할 내용과 대처", " — 조건과 신청 방법 확인",
                     " — 확인할 내용 총정리", " 총정리", " 정리"):
            cand = title + tail
            if 25 <= len(cand) <= TITLE_PREFERRED_MAX:
                title = cand
                break
        else:
            for tail in (" — 지금 확인할 내용과 대처", " — 확인할 내용 총정리"):
                cand = title + tail
                if len(cand) <= TITLE_PREFERRED_MAX:
                    title = cand
                    break
    return _sanitize_title(title)


def _issue_longtails(main: dict, issue: dict, limit: int = 3) -> list[str]:
    """이슈 후보의 검색 질의형 롱테일 — 키워드 레코드의 longtails와 전역 longtail_keywords에서 모은다."""
    out: list[str] = []
    main_kw = clean(main.get("keyword"))
    for x in (main.get("longtails") or []):
        s = clean(x.get("keyword") if isinstance(x, dict) else x)
        if s and s not in out:
            out.append(s)
    for x in (issue.get("longtail_keywords") or []):
        if not isinstance(x, dict):
            continue
        s = clean(x.get("keyword"))
        seeds = [clean(y) for y in (x.get("seeds") or [])]
        if s and main_kw in seeds and s not in out:
            out.append(s)
        if len(out) >= limit:
            break
    return out[:limit]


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
    title = _sanitize_title(f"{short_title(top[0]['title'], 30)} — 정책브리핑 {len(top)}건")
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
    title = _sanitize_title(f"{short_title(top[0]['title'], 30)} — 복지부 소식 {len(top)}건")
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
    title = _sanitize_title(
        f"{short_title(clean(picks[0].get('report_nm')), 24)} 등 DART 공시 {len(picks)}건 — "
        f"{clean(picks[0].get('corp_name'))}")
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


# ---------------------------------------------------------------------------
# 2026-12-25 확장 — 공식 기관 소스 메타와 공통 수집 래퍼
# ---------------------------------------------------------------------------

OFFICIAL_SOURCE_META: dict[str, dict] = {
    "bok_press": {"org": "한국은행", "home": "https://www.bok.or.kr/"},
    "bok_monetary": {"org": "한국은행", "home": "https://www.bok.or.kr/"},
    "bok_econ": {"org": "한국은행", "home": "https://www.bok.or.kr/"},
    "bok_meeting": {"org": "한국은행", "home": "https://www.bok.or.kr/"},
    "mofe_press": {"org": "재정경제부", "home": "https://mofe.go.kr/"},
    "fsc_press": {"org": "금융위원회", "home": "https://www.fsc.go.kr/"},
    "fss_press": {"org": "금융감독원", "home": "https://www.fss.or.kr/"},
    "fss_alert": {"org": "금융감독원 소비자경보", "home": "https://fine.fss.or.kr/"},
    "nts_press": {"org": "국세청", "home": "https://www.nts.go.kr/"},
    "motie_press": {"org": "산업통상부", "home": "https://www.motie.go.kr/"},
    "moel_notice": {"org": "고용노동부", "home": "https://www.moel.go.kr/"},
    "moel_policy": {"org": "고용노동부", "home": "https://www.moel.go.kr/"},
    "moel_lawinfo": {"org": "고용노동부", "home": "https://www.moel.go.kr/"},
    "mss_press": {"org": "중소벤처기업부", "home": "https://www.mss.go.kr/"},
    "mss_biz": {"org": "중소벤처기업부", "home": "https://www.mss.go.kr/"},
    "mois_press": {"org": "행정안전부", "home": "https://www.mois.go.kr/"},
    "bizinfo_biz": {"org": "기업마당(중소벤처기업부)", "home": "https://www.bizinfo.go.kr/"},
    "kstartup_biz": {"org": "K-Startup(창업진흥원)", "home": "https://www.k-startup.go.kr/"},
    "kca_press": {"org": "한국소비자원", "home": "https://www.kca.go.kr/"},
    "consumer24_compare": {"org": "소비자24(공정거래위원회)", "home": "https://www.consumer.go.kr/"},
    "consumer24_general": {"org": "소비자24(공정거래위원회)", "home": "https://www.consumer.go.kr/"},
    "consumer24_food": {"org": "소비자24 식품 리콜정보", "home": "https://www.consumer.go.kr/"},
    "mfds_press": {"org": "식품의약품안전처", "home": "https://www.mfds.go.kr/"},
    "ftc_press": {"org": "공정거래위원회", "home": "https://www.ftc.go.kr/"},
    "molit_press": {"org": "국토교통부", "home": "https://www.molit.go.kr/"},
    "kostat_press": {"org": "국가데이터처(통계청)", "home": "https://kostat.go.kr/"},
    "nps_press": {"org": "국민연금공단", "home": "https://www.nps.or.kr/"},
    "nhis_press": {"org": "국민건강보험공단", "home": "https://www.nhis.or.kr/"},
    "ulsan_press": {"org": "울산광역시", "home": "https://www.ulsan.go.kr/"},
}


def _official_items(sources: dict, keys, today: str) -> list[dict]:
    """확장 공식 소스에서 제목·날짜·링크가 유효한 항목만 모아 최신순으로 돌려준다."""
    out: list[dict] = []
    for key in keys:
        src = sources.get(key) or {}
        if src.get("status") != "ok":
            continue
        meta = OFFICIAL_SOURCE_META.get(key) or {"org": key, "home": ""}
        for it in (src.get("items") or []):
            title = clean(it.get("title"))
            link = clean(it.get("link"))
            if not title or not link.startswith("https://"):
                continue
            out.append({
                "org": meta["org"], "home": meta["home"], "source": key,
                "title": title, "link": link, "date": clean(it.get("date")),
                "dept": clean(it.get("dept"), 40),
                "summary": clip_mid(it.get("summary"), 140),
                "deadline": clean(it.get("deadline")),
            })
    out.sort(key=lambda x: (x["date"] or today, x["title"]), reverse=True)
    return out


def _roundup_candidate(sources: dict, today: str, y: int, *, slug_prefix: str, label: str,
                       keys: tuple[str, ...], org_label: str, priority: float) -> dict | None:
    """여러 공식 기관 소스의 최신 항목을 묶어 생활 밀착 브리핑 plan을 만든다."""
    items = _official_items(sources, keys, today)
    seen: set[str] = set()
    top: list[dict] = []
    for it in items:
        if it["title"] in seen:
            continue
        seen.add(it["title"])
        top.append(it)
        if len(top) >= 6:
            break
    if len(top) < 3:
        return None
    slug = f"{slug_prefix}-{today}"
    # 제목에 쓸 대표 항목은 sources 순서상 첫 기관의 최신 항목을 우선한다(예: 소비자는 한국소비자원).
    head = next((it for k in keys for it in top if it["source"] == k), top[0])
    title = _sanitize_title(f"{short_title(head['title'], 30)} — {label} {len(top)}건")
    description = (
        f"{kr_date(today)} {org_label} 공식 소식 가운데 생활에 닿는 최신 {len(top)}건을 골라 "
        "핵심 내용과 확인처를 정리했어요."
    )
    facts = [guard_fact_line(
        f"{today} {org_label} 공식 RSS·게시판 목록에서 고른 최신 {len(top)}건이다.", y)]
    for it in top:
        line = f"{it['date'] or today} {it['org']}: {it['title']}."
        if it["summary"]:
            line += f" {it['summary']}"
        if it["deadline"]:
            line += f" 마감 {it['deadline']}."
        line += f" 링크: {it['link']}"
        facts.append(guard_fact_line(line, y))
    home = head["home"] or head["link"]
    facts.append(guard_fact_line(
        f"위 내용은 {today} 각 기관 공식 공개 목록의 제목·날짜·요약만 정리한 것이다. "
        f"세부 조건·금액·기한은 원문 공고를 확인해야 한다. 공식 출처: {home}", y))
    plan = make_plan(
        slug=slug, section="trend", title=title, description=description, today=today, year=y,
        source_org=org_label, source_url=head["link"], review_days=7, facts=facts,
        outline=["① 한눈에 결론: 오늘 공식 소식에서 생활에 닿는 변화를 먼저 짚습니다.",
                 "② 본문: 항목별 핵심 표(기관·날짜·제목·확인처) → 항목별 해설 → 내게 해당되는지 확인 방법",
                 "③ 주의사항: 발표 시점과 시행 시점의 차이, 세부 기준은 공고 확인",
                 "④ FAQ 4개"],
        faq=["오늘 눈여겨볼 소식은 무엇인가요?",
             "내게 해당되는 제도는 어떻게 확인하나요?",
             "신청이나 확인은 어디에서 하나요?",
             "발표 내용과 실제 시행 기준이 다를 수 있나요?"],
        notes=("팩트 카드의 제목·날짜·요약만 근거로 쓰고, 없는 수치·기간·제도를 지어내지 마세요. "
               "항목마다 날짜와 기관명을 밝히고, 각 항목의 공식 출처 링크를 본문에 넣으세요. "
               "해요체로 쓰세요."),
        constraints=TREND_CONSTRAINTS,
    )
    return {"bucket": "trend", "topic_key": fingerprint(slug_prefix, [it["title"] for it in top]),
            "priority": priority, "plan": plan}


def _finance_candidate(sources: dict, today: str, y: int) -> dict | None:
    return _roundup_candidate(
        sources, today, y, slug_prefix="finance-brief", label="금융·세금 소식",
        keys=("bok_press", "bok_monetary", "bok_econ", "bok_meeting", "mofe_press", "fsc_press",
              "fss_press", "fss_alert", "nts_press", "motie_press"),
        org_label="한국은행·금융위원회·금융감독원·국세청·재정경제부·산업통상부", priority=53.0)


def _work_candidate(sources: dict, today: str, y: int) -> dict | None:
    return _roundup_candidate(
        sources, today, y, slug_prefix="work-biz-brief", label="일자리·지원 소식",
        keys=("moel_notice", "moel_policy", "moel_lawinfo", "mss_press", "mss_biz", "mois_press",
              "bizinfo_biz", "kstartup_biz"),
        org_label="고용노동부·중소벤처기업부·행정안전부·기업마당·K-Startup", priority=51.0)


def _consumer_candidate(sources: dict, today: str, y: int) -> dict | None:
    return _roundup_candidate(
        sources, today, y, slug_prefix="consumer-brief", label="소비자·생활 소식",
        keys=("kca_press", "consumer24_compare", "consumer24_general", "consumer24_food",
              "mfds_press", "ftc_press"),
        org_label="한국소비자원·소비자24·식약처·공정거래위원회", priority=50.0)


def _housing_candidate(sources: dict, today: str, y: int) -> dict | None:
    return _roundup_candidate(
        sources, today, y, slug_prefix="housing-welfare-brief", label="부동산·복지 소식",
        keys=("molit_press", "kostat_press", "nps_press", "nhis_press", "ulsan_press"),
        org_label="국토교통부·통계청·국민연금공단·건강보험공단·울산광역시", priority=49.0)


# ---------------------------------------------------------------------------
# 검색 유입용 — 오늘 뜨는 생활·경제 이슈 + Google News 교차 검색 결과
# ---------------------------------------------------------------------------

def _issue_longtail_fact_lines(main: dict, today: str, y: int) -> list[str]:
    """2026-12-27 — 롱테일 질의 보강 팩트(공식 기준 수치·조건 + 추가 검색 보도)를 팩트 카드에 넣는다."""
    lf = main.get("longtail_facts") or {}
    lines: list[str] = []
    for off in (lf.get("official") or []):
        crit = off.get("criteria") or {}
        org = clean(off.get("org")) or "공식 기관"
        title = clean(off.get("title"))
        url = clean(off.get("url"))
        kind = clean(off.get("kind"))
        for label in ("주의보", "경보", "중대경보"):
            text = clean(crit.get(label))
            if not text:
                continue
            lines.append(guard_fact_line(
                f"공식 기준 — {org} '{title}'({url}) '{kind}' {label}: {text} "
                "제목·롱테일 질의가 묻는 기준에 대한 공식 답이므로 이 수치·조건을 본문과 FAQ에 그대로 인용한다.", y))
    for n in (lf.get("news") or []):
        q = clean(n.get("query"))
        lines.append(guard_fact_line(
            f"롱테일 질의 '{q}' 추가 검색 보도 — {clean(n.get('date')) or today} "
            f"{clean(n.get('media')) or '매체 확인 필요'}: {clean(n.get('title'))}. 링크: {clean(n.get('link'))}", y))
    return lines


def _issue_plan_for(issue: dict, main: dict, today: str, y: int, *, slug: str,
                    crosscheck_facts: list[str] | None = None) -> tuple[dict, list[str]] | None:
    """키워드 레코드 하나만으로 issue 글 plan을 만든다(1편 1주제 — 다른 키워드는 넣지 않는다)."""
    main_kw = clean(main.get("keyword"))
    main_arts = [a for a in (main.get("articles") or [])
                 if clean(a.get("title")) and clean(a.get("link")).startswith("https://")]
    if not main_kw or len(main_arts) < 3:
        return None
    longtails = _issue_longtails(main, issue, limit=3)
    # 날짜 나열형 제목('2026년 12월 27일 생활·경제 이슈 — … 핵심 정리')을 쓰지 않는다.
    # 실제 검색 질의형 롱테일 키워드를 제목 앞부분에 두고, 구체적인 해결책을 담는다.
    title = _search_title(main_kw, longtails)
    if longtails:
        description = (
            f"오늘 많이 찾는 '{main_kw}' 관련 기사 {len(main_arts)}건과 공식 기관 자료를 교차 확인해 "
            f"'{longtails[0]}' 등 검색 질의에 답한 정리예요."
        )
    else:
        description = (
            f"오늘 많이 찾는 '{main_kw}' 관련 기사 {len(main_arts)}건과 공식 기관 자료를 교차 확인해 "
            "날짜·수치·원인만 골라 정리했어요."
        )
    origins = ", ".join(main.get("origins") or []) or "공개 트렌드 피드"
    facts = [guard_fact_line(
        f"{today} 공개 피드(Daum 실시간 트렌드·Google Trends KR·Google News KR 토픽)에서 "
        f"'{main_kw}'가 생활·경제 검색 이슈로 포착됐다. 확인 경로: {origins}.", y)]
    if longtails:
        facts.append(guard_fact_line(
            "실제 검색 질의형 롱테일 키워드 상위: '" + "', '".join(longtails) + "'. "
            "이 검색어에 글 제목·소제목·FAQ가 바로 답하도록 쓰되, 기사·공식 자료로 확인된 내용만 다룬다.", y))
    # 롱테일 질의로 추가 조회한 질문 직답 팩트(공식 기준·추가 보도)
    facts.extend(_issue_longtail_fact_lines(main, today, y))
    for a in main_arts[:6]:
        facts.append(guard_fact_line(
            f"{clean(a.get('date')) or today} {clean(a.get('media')) or '매체 확인 필요'} — "
            f"{clean(a.get('title'))}. 링크: {clean(a.get('link'))}", y))
    for line in (crosscheck_facts or []):
        if clean(line):
            facts.append(guard_fact_line(line, y))
    facts.append(guard_fact_line(
        "기사 제목·날짜·매체만 근거로 쓰고, 기사 본문에 없는 수치·원인·전망은 추측하지 않는다. "
        "기사 날짜·매체는 각 기사가 처음 나올 때 한 번만 밝히거나 표에 정리하고, 같은 날짜·매체를 문장마다 반복하지 않는다. "
        "본문 하단에 참고 기사·공식 자료의 출처 링크를 2개 이상 목록으로 표시한다.", y))

    outline = [f"① 한눈에 결론: 오늘 검색에서 많이 찾는 '{main_kw}' 관련 핵심을 먼저 짚습니다.",
               "② 본문: 관련 기사·공식 자료 표(날짜·매체/기관·핵심 내용) → 확인된 사실 정리(원인·수치·일정) → 내게 해당되는 조건과 확인 방법",
               "③ 주의사항: 기사 시점·수치 변동 가능, 공식 발표·공고 확인, 루머·추측 금지"]
    if longtails:
        outline.append("②-1 검색 질의 반영: " + ", ".join(f"'{lt}'" for lt in longtails[:3])
                       + " — 이 검색 질의를 소제목·첫 문단·FAQ 질문에 자연스럽게 녹이세요.")
        outline.append("②-2 질문 직답: 제목·롱테일 검색어가 묻는 핵심 질문(기준·조건·방법·대상 등)의 답을 "
                       "첫 답 소제목 첫 문단과 FAQ 답변에 수치·조건·절차로 바로 제시합니다(공식 기준이 있으면 그대로 인용).")
        outline.append("②-3 구성 예시(도입 filler 없이): 첫 소제목에서 공식 기준·핵심 수치 바로 제시 → 기준별(주의보·경보 등) 조건 풀어쓰기 → "
                       "최근 지역 현황·사례 → 비교 표 → 공식 출처·확인 방법 → 주의사항 → FAQ. "
                       "긴 뉴스 링크는 문장 안에 넣지 말고 글 하단 참고 기사 목록에만 둡니다.")
        outline.append("④ FAQ 4개 — 이 중 2개는 실제 검색 질의("
                       + " · ".join(f"'{lt}'" for lt in longtails[:2]) + ")에 맞춘 질문으로")
    else:
        outline.append("④ FAQ 4개")
    faq = [f"오늘 '{short_title(main_kw, 20)}' 관련해서 무엇이 가장 큰 변화인가요?",
           "이 소식이 내 생활이나 돈과 어떻게 연결되나요?",
           "어디에서 공식 내용을 확인하나요?",
           "기사 내용과 공식 발표가 다를 수 있나요?"]
    for lt in longtails[:2]:
        faq.append(f"{short_title(lt, 28)} — 기준과 확인 방법")
    note = (f"'{main_kw}' 한 이슈에만 집중한다. 다른 키워드·다른 이슈의 기사·정보는 섞지 않는다. "
            "팩트 카드의 기사 제목·날짜·매체·링크만 근거로 쓰고, "
            "제목에 없는 원인·수치·전망은 지어내지 마세요. "
            "기사 날짜·매체는 각 기사가 처음 나올 때 한 번만 밝히거나 표에 정리하고, '2026년 12월 27일 ○○ 보도에 따르면'처럼 날짜·'보도에 따르면'으로 시작하는 문장을 반복하지 마세요(각 2개 이하). "
            "소제목에 매체명·날짜를 넣지 말고, 표·팩트 카드에 없는 '유지'·'전망' 같은 추정을 단정하지 마세요. "
            "본문 하단에 '- [매체 기사제목](링크)' 형식으로 참고 기사 링크를 2개 이상 목록으로 넣으세요. "
            "연예·정치·사건사고 이야기는 다루지 마세요. 해요체로 쓰세요.")
    if longtails:
        note += (" 제목·소제목·FAQ에는 실제 검색 질의형 롱테일 키워드(" + ", ".join(f"'{lt}'" for lt in longtails[:3])
                 + ")를 자연스럽게 반영해 검색 질의에 바로 답하듯 쓰세요.")
        note += (" 제목·롱테일 검색어가 묻는 질문(기준·방법·조건·대상 등)에 대한 실질적 답을 해당 소제목과 "
                 "FAQ 답변에 숫자·조건·절차로 넣으세요. 팩트 카드에 공식 기준이 있으면 그 수치를 그대로 인용하고, "
                 "없는 수치는 지어내지 말고 '공식 발표 확인 필요'로 안내하세요.")
    note += (" 제목은 날짜 나열형을 피하고 검색 질의·핵심 대상을 앞부분에 둔 "
             "25~42자 안팎의 실용적인 제목으로 다듬으세요. 과장·낚시 표현은 금지합니다.")
    constraints = TREND_CONSTRAINTS + [
        "본문 하단에 '- [매체 기사제목](https://...)' 형식으로 참고 기사·공식 자료 출처 링크를 2개 이상 목록으로 표시하세요.",
        "기사 제목에 없는 수치·원인·전망은 새로 만들지 마세요. 표·팩트 카드에 없는 추정('유지'·'전망')으로 단정하지 마세요.",
        f"1편은 '{main_kw}' 한 이슈에만 집중하세요 — 다른 이슈·다른 키워드의 기사·정보를 섞지 마세요.",
        "제목·롱테일 키워드가 묻는 질문(기준·방법·조건·대상 등)에 대한 실질적 답(수치·조건·절차)을 "
        "해당 소제목·FAQ 답변에 넣으세요. 팩트 카드의 공식 기준은 수치·조건어('이상·이하' 등)까지 원문 그대로 인용하세요.",
        "소제목에 언론사명·날짜를 넣지 말고 내용·질문 중심으로 쓰세요. 날짜로 시작하는 문장·'보도에 따르면' 문장은 각 2개 이하로 줄이세요.",
        "긴 뉴스 링크 URL은 본문 문장 안에 넣지 말고 글 하단 참고 기사 목록에만 두세요. 첫 소제목은 배경 설명 filler 없이 핵심 사실·수치로 시작하세요.",
    ]
    plan = make_plan(
        slug=slug, section="trend", title=title, description=description, today=today, year=y,
        source_org="Google News KR·Daum 실시간 트렌드·공식 기관",
        source_url=clean(main_arts[0].get("link")), review_days=3, facts=facts,
        outline=outline, faq=faq, notes=note, constraints=constraints,
        extra={"search_keywords": longtails},
    )
    topic_parts = [main_kw] + [clean(a.get("title")) for a in main_arts[:4]]
    return plan, topic_parts


def _issue_candidate(sources: dict, today: str, y: int) -> dict | None:
    issue = sources.get("issue_trends") or {}
    if issue.get("status") != "ok":
        return None
    kws = [k for k in (issue.get("keywords") or []) if (k.get("articles") or [])]
    if not kws:
        return None
    main = kws[0]
    main_kw = clean(main.get("keyword"))
    # 공식 기관 교차 확인(1순위 키워드만)
    official = _official_items(sources, list(OFFICIAL_SOURCE_META.keys()), today)
    matches = [it for it in official if main_kw in (it["title"] + " " + it["summary"])]
    if matches:
        cross = [f"공식 기관 교차 확인 — {it['org']} {it['date'] or today}: {it['title']}. 링크: {it['link']}"
                 for it in matches[:4]]
    else:
        cross = [f"오늘 수집한 공식 기관 목록에는 '{main_kw}'가 제목에 직접 들어간 항목이 없다. "
                 "본문에서는 기사 제목 기준 사실만 다루고, 공식 확인처 안내는 일반 원칙으로만 쓰세요."]
    built = _issue_plan_for(issue, main, today, y, slug=f"issue-brief-{today}", crosscheck_facts=cross)
    if not built:
        return None
    plan, topic_parts = built
    return {"bucket": "trend", "topic_key": fingerprint("issue", topic_parts),
            "priority": 61.0, "plan": plan}


def _issue_extra_candidate(sources: dict, today: str, y: int) -> dict | None:
    """2순위 키워드는 예비 후보(별도 슬러그)로 분리한다 — 1순위 글에 섞지 않는다."""
    issue = sources.get("issue_trends") or {}
    if issue.get("status") != "ok":
        return None
    kws = [k for k in (issue.get("keywords") or []) if (k.get("articles") or [])]
    if len(kws) < 2:
        return None
    second = kws[1]
    built = _issue_plan_for(issue, second, today, y, slug=f"issue-extra-{today}")
    if not built:
        return None
    plan, topic_parts = built
    return {"bucket": "trend", "topic_key": fingerprint("issue", topic_parts),
            "priority": 58.0, "plan": plan}


def build_candidates(collected: dict, today: str, state: dict | None = None) -> list[dict]:
    sources = (collected or {}).get("sources") or {}
    y = int(today[:4])
    out: list[dict] = []
    for fn in (_issue_candidate, _issue_extra_candidate, _dart_candidate, _policy_candidate, _mohw_candidate,
               _finance_candidate, _work_candidate, _consumer_candidate, _housing_candidate):
        try:
            c = fn(sources, today, y)
        except Exception:
            c = None
        if c:
            out.append(c)
    return out
