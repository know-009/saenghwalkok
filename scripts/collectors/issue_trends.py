#!/usr/bin/env python3
"""검색 유입용 '핫한 생활·경제 이슈' 발굴 + 무료 Google News 교차 검색 수집기.

- Google News KR 토픽 RSS(BUSINESS·TECHNOLOGY·HEALTH·SCIENCE) + 기존 Daum 실시간 트렌드 +
  Google Trends KR에서 생활·알뜰·세금·경제·소비자·금융·IT 해결법 키워드만 골라낸다.
- 연예·가십·정치·사건사고·스포츠·루머 키워드/기사는 제외한다.
- 채택 키워드마다 Google News KR 검색 RSS(최근 7일)를 1회 더 조회해 관련 기사 여러 건의
  제목·날짜·매체·링크를 붙인다. 유료 검색 API는 쓰지 않는다(전부 무키 공개 피드).
"""
from __future__ import annotations

import re
import urllib.parse
import xml.etree.ElementTree as ET

from .common import clean_text, clip, fetch, normalize_date

TOPIC_FEEDS: dict[str, str] = {
    "business": "https://news.google.com/rss/headlines/section/topic/BUSINESS?hl=ko&gl=KR&ceid=KR:ko",
    "technology": "https://news.google.com/rss/headlines/section/topic/TECHNOLOGY?hl=ko&gl=KR&ceid=KR:ko",
    "health": "https://news.google.com/rss/headlines/section/topic/HEALTH?hl=ko&gl=KR&ceid=KR:ko",
    "science": "https://news.google.com/rss/headlines/section/topic/SCIENCE?hl=ko&gl=KR&ceid=KR:ko",
}
SEARCH_URL = "https://news.google.com/rss/search"

# 연예·가십·정치·사건사고·스포츠·루머 — 기사 제목/키워드에서 제외
EXCLUDE_WORDS: tuple[str, ...] = (
    # 연예·가십
    "연예", "아이돌", "걸그룹", "보이그룹", "배우", "드라마", "예능", "영화", "가수", "앨범",
    "콘서트", "뮤지컬", "열애", "결별", "스캔들", "루머", "가십", "팬미팅", "시상식", "웹툰",
    # 정치
    "대통령", "탄핵", "국회", "여당", "야당", "민주당", "국민의힘", "대선", "총선", "지방선거",
    "선거", "공천", "정당", "청와대", "국무회의", "의원", "특검", "집회", "시위", "與", "野",
    # 사건사고
    "살인", "살해", "피살", "사망", "숨져", "숨진", "시신", "화재", "폭발", "붕괴", "추락",
    "실종", "익사", "음주운전", "마약", "성폭행", "성범죄", "폭행", "구속", "체포", "기소",
    "재판", "법원", "검찰", "경찰", "압수수색", "수사", "송치",
    # 스포츠
    "축구", "야구", "배구", "농구", "골프", "올림픽", "월드컵", "프로야구", "K리그",
    "메이저리그", "EPL", "NBA", "손흥민", "김하성",
    # 국제 정세
    "우크라이나", "이스라엘", "북한", "트럼프", "바이든",
)

# ---------------------------------------------------------------------------
# 생활 밀착 가중치 — '사람들이 실제로 검색하고 클릭하는 생활 이슈'를 우선한다
# ---------------------------------------------------------------------------
# (2026-12-25) 기존에는 생활·세금·금융·IT 키워드를 한 목록에 두고 똑같이 점수를 줘서
# Google News 제목 빈도가 큰 반도체·비트코인·AI·코스피가 상위를 차지했다.
# 이제 키워드마다 '생활 밀착도(life_score)'를 두고 점수 = 신호점수 × 생활 밀착도로 정렬한다.

# 생활 밀착 카테고리(1.0): 돈·제도·안전이 직접 걸린 검색어
LIFE_KEYWORD_GROUPS: dict[str, tuple[str, ...]] = {
    "공과금·요금": (
        "전기요금", "가스요금", "도시가스", "난방비", "수도요금", "관리비", "에너지바우처",
        "난방", "공과금", "요금",
    ),
    "세금·환급": (
        "연말정산", "종합소득세", "소득세", "재산세", "자동차세", "주민세", "부가가치세",
        "양도소득세", "상속세", "증여세", "세액공제", "국세청", "세금", "세제", "환급",
        "감면", "근로장려금", "자녀장려금", "장려금", "유류세",
    ),
    "지원금·복지": (
        "지원금", "보조금", "복지", "실업급여", "육아", "출산", "주거", "청년", "전세",
        "월세", "수당", "바우처", "부모급여", "아동수당", "기초연금", "기초생활수급",
        "차상위", "긴급복지", "육아휴직", "출산휴가", "소상공인", "정책자금",
        "청년도약계좌", "청년내일저축계좌",
    ),
    "보험·연금": (
        "건강보험", "건강보험료", "건보료", "국민연금", "연금", "실손보험", "보험", "4대보험",
    ),
    "금리·예적금·대출": (
        "금리", "기준금리", "예금", "적금", "대출", "주담대", "전세대출", "신용점수", "채무조정",
    ),
    "청약·공모주·부동산": ("청약", "청약홈", "분양", "공모주", "부동산"),
    "통신비·알뜰폰": ("알뜰폰", "요금제", "통신비", "구독", "자동결제"),
    "최저임금·노무": ("최저임금", "주휴수당", "퇴직금", "연차"),
    "소비자·리콜": (
        "리콜", "품질비교", "주의보", "경보", "환불", "상품권", "캐시백", "포인트", "물가",
        "소비자물가", "소비자", "보이스피싱", "스미싱", "피싱",
    ),
    "생활안전·날씨": (
        "한파", "폭염", "대설", "미세먼지", "황사", "태풍", "장마", "폭우", "폭설",
        "위기경보", "기상특보", "결빙", "한랭",
    ),
}

# 생활 인접(0.5): 생활에 닿지만 이슈성이 옅거나 범용적인 말
LIFE_ADJACENT_KEYWORDS: tuple[str, ...] = (
    "피해", "카드", "신용카드", "유가", "기름값", "대중교통", "교통",
)

# 증시·금융 시장(0.2): 투자·시장 지표 — 생활 이슈 뒤로 밀어 둔다
MARKET_KEYWORDS: tuple[str, ...] = (
    "주식", "증시", "코스피", "코스닥", "채권", "국채", "펀드", "환율", "한국은행", "금융",
)

# 산업·기술 일반(0.12): 생활과 무관한 산업·기술 뉴스가 상위를 차지하지 않게 크게 낮춘다(삭제는 안 함)
INDUSTRY_TECH_KEYWORDS: tuple[str, ...] = (
    "AI", "인공지능", "반도체", "스마트폰", "아이폰", "갤럭시", "삼성전자", "SK하이닉스",
    "통신", "5G", "인터넷", "해킹", "보안", "악성코드", "랜섬웨어", "앱", "구글", "애플",
    "네이버", "카카오", "클라우드", "로봇", "전기차", "배터리", "데이터", "유튜브",
    "비밀번호", "계정", "백업", "업데이트", "와이파이", "비트코인", "가상자산",
)

LIFE_WEIGHT = 1.0
LIFE_ADJACENT_WEIGHT = 0.5
MARKET_WEIGHT = 0.2
INDUSTRY_TECH_WEIGHT = 0.12
DEFAULT_WEIGHT = 0.3


def _build_keyword_weights() -> dict[str, tuple[float, str]]:
    weights: dict[str, tuple[float, str]] = {}
    for cat, words in LIFE_KEYWORD_GROUPS.items():
        for k in words:
            weights.setdefault(k, (LIFE_WEIGHT, cat))
    for k in LIFE_ADJACENT_KEYWORDS:
        weights.setdefault(k, (LIFE_ADJACENT_WEIGHT, "생활인접"))
    for k in MARKET_KEYWORDS:
        weights.setdefault(k, (MARKET_WEIGHT, "증시·금융"))
    for k in INDUSTRY_TECH_KEYWORDS:
        weights.setdefault(k, (INDUSTRY_TECH_WEIGHT, "산업·기술"))
    return weights


KEYWORD_WEIGHTS: dict[str, tuple[float, str]] = _build_keyword_weights()

# 채택 키워드 전체 목록(생활 + 인접 + 증시 + 산업기술) — 긴 키워드부터 매칭
INCLUDE_KEYWORDS: tuple[str, ...] = tuple(sorted(KEYWORD_WEIGHTS, key=len, reverse=True))

# 생활 밀착과 무관한 기업 실적·증시 시황 기사 제목 — 키워드 빈도 집계·기사 수집에서 제외
MARKET_NOISE_WORDS: tuple[str, ...] = (
    "뉴욕증시", "뉴욕마켓", "마켓워치", "시황", "영업이익", "실적", "배당", "주가", "시가총액",
    "시총", "특징주", "상한가", "하한가", "코스피", "코스닥", "나스닥", "다우지수", "증시",
    "채권 혼조",
)

# 실제 트래픽(실시간 검색) 신호 — 뉴스 제목 빈도보다 크게 반영한다.
DAUM_RANK_TIERS: tuple[tuple[int, float], ...] = ((5, 10.0), (10, 6.0), (20, 3.0))
DAUM_DEFAULT_POINTS = 1.2
GTRENDS_DEFAULT_POINTS = 4.0
GTRENDS_TRAFFIC_TIERS: tuple[tuple[int, float], ...] = ((10000, 9.0), (5000, 7.0), (1000, 5.0))
GTRENDS_LOW_POINTS = 3.0
GNEWS_POINTS_PER_HIT = 0.3
GNEWS_MAX_POINTS = 1.5
GNEWS_TOPIC_BONUS = 0.08


def _clean_kw(value: str) -> str:
    s = clean_text(value)
    s = re.sub(r"^[#\[\](){}<>\"'“”‘’\s]+|[#\[\](){}<>\"'“”‘’\s]+$", "", s)
    return clip(s, 40)


def is_excluded(text: str) -> bool:
    t = clean_text(text)
    return any(w in t for w in EXCLUDE_WORDS)


def life_profile(keyword: str) -> tuple[float, str]:
    """키워드의 생활 밀착도(0~1)와 분류. 가장 긴 일치 키워드 기준(동률이면 높은 가중치)."""
    kw = _clean_kw(keyword)
    best: tuple[int, float, str] | None = None
    for word, (weight, cat) in KEYWORD_WEIGHTS.items():
        if word in kw:
            cand = (len(word), weight, cat)
            if best is None or cand[:2] > best[:2]:
                best = cand
    if best is None:
        return DEFAULT_WEIGHT, "기타"
    return best[1], best[2]


def is_market_noise(text: str) -> bool:
    """기업 실적·증시 시황 기사 제목인지. 생활 키워드가 함께 있으면 생활 기사로 본다."""
    t = clean_text(text)
    if not t or not any(w in t for w in MARKET_NOISE_WORDS):
        return False
    return not any(w in t for words in LIFE_KEYWORD_GROUPS.values() for w in words)


def _daum_points(rank: int) -> float:
    for limit, pts in DAUM_RANK_TIERS:
        if rank <= limit:
            return pts
    return DAUM_DEFAULT_POINTS


def _traffic_value(traffic: str) -> int:
    """Google Trends approx_traffic('1000+', '1만+') → 정수."""
    t = clean_text(traffic).replace(",", "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*(만|천|K|M)?", t, re.IGNORECASE)
    if not m:
        return 0
    n = float(m.group(1))
    unit = (m.group(2) or "").upper()
    if unit == "만":
        n *= 10000
    elif unit in ("천", "K"):
        n *= 1000
    elif unit == "M":
        n *= 1000000
    return int(n)


def _trends_points(traffic: str) -> float:
    n = _traffic_value(traffic)
    if n <= 0:
        return GTRENDS_DEFAULT_POINTS
    for threshold, pts in GTRENDS_TRAFFIC_TIERS:
        if n >= threshold:
            return pts
    return GTRENDS_LOW_POINTS


# 부분 문자열 오탐 방지 — 이 결합 안에 들어간 키워드는 다른 뜻이라 매칭하지 않는다
# (예: '물가' ⊂ '현물가격' — 메모리 현물가 기사는 생활 물가 기사가 아니다)
FALSE_POSITIVE_COMPOUNDS: dict[str, tuple[str, ...]] = {
    "물가": ("현물가", "물가격"),
}


def match_keywords(text: str) -> list[str]:
    """제목에서 허용 키워드를 긴 것부터 찾는다(최대 3개)."""
    t = clean_text(text)
    if not t or is_excluded(t):
        return []
    hits: list[str] = []
    for kw in INCLUDE_KEYWORDS:
        if kw in t and not any(fc in t for fc in FALSE_POSITIVE_COMPOUNDS.get(kw, ())) \
                and not any(kw in h for h in hits):
            hits.append(kw)
        if len(hits) >= 3:
            break
    return hits


def allowed_keyword(keyword: str) -> bool:
    kw = _clean_kw(keyword)
    if len(kw) < 2 or is_excluded(kw):
        return False
    return any(k in kw for k in INCLUDE_KEYWORDS)


# ---------------------------------------------------------------------------
# Google News RSS
# ---------------------------------------------------------------------------

def parse_google_rss(xml_bytes: bytes) -> list[dict]:
    """Google News RSS item → {title, link, date, media, summary}."""
    root = ET.fromstring(xml_bytes)
    out: list[dict] = []
    for it in root.findall("./channel/item"):
        src_el = it.find("source")
        media = clean_text(src_el.text if src_el is not None else "")
        title = clean_text(it.findtext("title"))
        if media and title.endswith(" - " + media):
            title = title[: -(len(media) + 3)].strip()
        desc = (it.findtext("description") or "").strip()
        out.append({
            "title": clip(title, 140),
            "link": (it.findtext("link") or "").strip(),
            "date": normalize_date(it.findtext("pubDate") or ""),
            "media": clip(media, 30),
            "summary": "",
            "description": clip(clean_text(desc), 160) if desc and "<" not in desc[:5] else "",
        })
    return out


def collect_google_news_topics(topics: tuple[str, ...] = tuple(TOPIC_FEEDS.keys())) -> dict:
    """Google News KR 토픽 RSS에서 생활·경제 관련 기사만 추린다(연예·정치·사건 제외)."""
    out: dict = {"source": "gnews_topics", "status": "error", "count": 0, "raw_count": 0,
                 "items": [], "by_topic": {}, "errors": []}
    items: list[dict] = []
    seen: set[str] = set()
    for topic in topics:
        url = TOPIC_FEEDS.get(topic)
        if not url:
            continue
        res = fetch(url, timeout=25)
        if not res.get("ok"):
            out["errors"].append({"topic": topic, "error": res.get("error") or "요청 실패"})
            continue
        try:
            parsed = parse_google_rss(res["body"])
        except Exception as e:  # noqa: BLE001
            out["errors"].append({"topic": topic, "error": f"{type(e).__name__}: {e}"})
            continue
        kept = 0
        for it in parsed:
            out["raw_count"] += 1
            kws = match_keywords(it["title"])
            if not kws or not it["link"].startswith("https://") or it["title"] in seen:
                continue
            seen.add(it["title"])
            rec = dict(it)
            rec["topic"] = topic
            rec["keywords"] = kws
            items.append(rec)
            kept += 1
        out["by_topic"][topic] = {"raw": len(parsed), "kept": kept, "http": res.get("status")}
    out["items"] = items[:80]
    out["count"] = len(items)
    out["status"] = "ok" if items else ("error" if len(out["errors"]) == len(topics) else "empty")
    out["error"] = "" if items else "; ".join(e["error"] for e in out["errors"])[:200]
    return out


def collect_keyword_articles(keyword: str, *, days: int = 7, limit: int = 30) -> dict:
    """키워드 하나로 Google News KR 검색 RSS(최근 7일)를 조회한다."""
    q = f"{keyword} when:{days}d" if days else keyword
    url = SEARCH_URL + "?" + urllib.parse.urlencode({"q": q, "hl": "ko", "gl": "KR", "ceid": "KR:ko"})
    out = {"keyword": keyword, "search_url": url, "http": None, "articles": [], "error": ""}
    res = fetch(url, timeout=25)
    out["http"] = res.get("status")
    if not res.get("ok"):
        out["error"] = res.get("error") or "요청 실패"
        return out
    try:
        parsed = parse_google_rss(res["body"])
    except Exception as e:  # noqa: BLE001
        out["error"] = f"RSS 파싱 실패: {type(e).__name__}: {e}"
        return out
    seen: set[str] = set()
    arts: list[dict] = []
    for it in parsed:
        title = it["title"]
        if not title or is_excluded(title) or is_market_noise(title) or not it["link"].startswith("https://"):
            continue
        if title in seen:
            continue
        seen.add(title)
        arts.append({"title": title, "media": it["media"], "date": it["date"],
                     "link": it["link"], "summary": ""})
    # 키워드가 제목에 직접 들어간 기사를 먼저, 그 안에서 최신순
    arts.sort(key=lambda a: (1 if keyword in a["title"] else 0, a["date"] or ""), reverse=True)
    out["articles"] = arts[:limit]
    out["count"] = len(arts)
    return out


# ---------------------------------------------------------------------------
# 키워드 발굴·랭킹
# ---------------------------------------------------------------------------

def extract_issue_keywords(sources: dict) -> list[dict]:
    """Daum 실시간 트렌드 + Google Trends KR + Google News 토픽에서 생활·경제 키워드를 뽑는다.

    - 트래픽 신호(Daum 실시간 순위·Google Trends 검색량)를 뉴스 제목 빈도보다 크게 반영한다.
    - 최종 점수 = 신호점수 × 생활 밀착도(1.0 생활 밀착 ~ 0.12 산업·기술).
    """
    cands: dict[str, dict] = {}

    def add(raw_kw: str, origin: str, points: float, sample: dict | None = None) -> None:
        kw = _clean_kw(raw_kw)
        if not allowed_keyword(kw):
            return
        weight, cat = life_profile(kw)
        c = cands.setdefault(kw, {"keyword": kw, "score": 0.0, "base_score": 0.0,
                                  "life_score": weight, "life_category": cat,
                                  "origins": [], "samples": []})
        if origin not in c["origins"]:
            c["origins"].append(origin)
        c["base_score"] += points
        c["score"] += points * weight
        if sample and len(c["samples"]) < 3:
            c["samples"].append(sample)

    daum = sources.get("daum_trend") or {}
    for it in (daum.get("items") or []):
        kw = clean_text(it.get("keyword"))
        if not kw:
            continue
        rank = int(it.get("rank") or 99)
        add(kw, "daum", _daum_points(rank),
            {"title": kw, "link": "", "date": "", "media": "Daum 실시간 트렌드"})

    gt = sources.get("google_trends") or {}
    for it in (gt.get("matched") or []):
        title = clean_text(it.get("title"))
        # 트렌드 검색어 자체에 생활·경제 키워드가 들어있을 때만 채택한다(연예·가십 기사로
        # 키워드가 튀지 않도록 뉴스 제목의 단어는 키워드 추출에 쓰지 않는다).
        kws = match_keywords(title)
        pts = _trends_points(it.get("traffic") or "")
        for kw in kws[:1]:
            add(kw, "google_trends", pts,
                {"title": clip(it.get("title") or title, 120), "link": "",
                 "date": "", "media": "Google Trends KR"})

    gnews = sources.get("gnews_topics") or {}
    tally: dict[str, dict] = {}
    for it in (gnews.get("items") or []):
        title = clean_text(it.get("title"))
        if not title or is_excluded(title) or is_market_noise(title):
            continue
        topic = clean_text(it.get("topic") or "topic")
        kws = it.get("keywords") or match_keywords(title)
        for kw in kws[:2]:
            t = tally.setdefault(kw, {"count": 0, "topics": set(), "samples": []})
            t["count"] += 1
            t["topics"].add(topic)
            if len(t["samples"]) < 3:
                t["samples"].append({"title": clip(title, 120), "link": clean_text(it.get("link")),
                                      "date": clean_text(it.get("date")), "media": clean_text(it.get("media"))})
    for kw, t in tally.items():
        if not allowed_keyword(kw):
            continue
        # 토픽 기사 제목에서 뽑은 키워드는 뉴스 빈도 상한을 낮게 두고, 긴 키워드(구체적 검색어)에 가중치
        spec = 1.0 if len(kw) >= 3 else 0.5
        pts = min(GNEWS_MAX_POINTS, GNEWS_POINTS_PER_HIT * t["count"]) * spec + GNEWS_TOPIC_BONUS * len(t["topics"])
        add(kw, "gnews_" + "+".join(sorted(t["topics"])[:2]), round(pts, 2), t["samples"][0])

    ranked = sorted(cands.values(),
                    key=lambda c: (-c["score"], -c["life_score"], -len(c["origins"]),
                                   -len(c["keyword"]), c["keyword"]))
    # 더 긴 키워드에 포함되는 짧은 키워드는 중복으로 보고 제거(예: 건강보험 vs 건강보험료)
    keys = [c["keyword"] for c in ranked]
    kept: list[dict] = []
    for c in ranked:
        kw = c["keyword"]
        if any(kw != other and kw in other for other in keys):
            continue
        kept.append(c)
    for i, c in enumerate(kept, 1):
        c["rank"] = i
        c["score"] = round(c["score"], 2)
        c["base_score"] = round(c["base_score"], 2)
    return kept


def collect_issue_trends(sources: dict, *, max_keywords: int = 2, per_keyword: int = 8) -> dict:
    """채택 키워드 상위 N개를 Google News KR 검색 RSS로 교차 검색한다."""
    out: dict = {"source": "issue_trends", "status": "empty", "count": 0, "keywords": [],
                 "candidates": [], "error": ""}
    ranked = extract_issue_keywords(sources)
    out["candidates"] = [{"keyword": c["keyword"], "score": c["score"], "base_score": c["base_score"],
                          "life_score": c["life_score"], "life_category": c["life_category"],
                          "origins": c["origins"]}
                         for c in ranked[:10]]
    if not ranked:
        out["status"] = "empty"
        return out
    errors: list[str] = []
    for cand in ranked[:max_keywords]:
        kw = cand["keyword"]
        res = collect_keyword_articles(kw, limit=30)
        arts = res.get("articles") or []
        rec = {"keyword": kw, "score": cand["score"], "life_score": cand["life_score"],
               "life_category": cand["life_category"], "origins": cand["origins"],
               "search_url": res["search_url"], "http": res.get("http"),
               "articles": arts[:max(per_keyword, 3)], "count": len(arts), "error": res.get("error", "")}
        if res.get("error"):
            errors.append(f"{kw}: {res['error']}")
        out["keywords"].append(rec)
    total = sum(len(k["articles"]) for k in out["keywords"])
    out["count"] = total
    out["status"] = "ok" if total else "error"
    out["error"] = "" if total else "; ".join(errors)[:200]
    return out
