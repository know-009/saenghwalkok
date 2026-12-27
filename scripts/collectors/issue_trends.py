#!/usr/bin/env python3
"""검색 유입용 '핫한 생활·경제 이슈' 발굴 + 무료 Google News 교차 검색 수집기.

3단계 이슈 발굴(2026-12-27 강화):
1. 생활 앵커 5그룹(날씨·안전 / 세금·환급 / 공과금·요금 / 보험·연금·복지 / 소비자·생활)을
   Google News 검색 RSS `(A OR B …) when:2d`로 조회해 match_keywords 빈도를 집계하고,
   최신 기사 수·당일 비중·PR성 기사 비율로 광범위·PR 노이즈를 거른다(무키, stdlib).
2. 상위 8~12개 키워드를 trendspyg(2.0.0) `download_google_trends_explore`로 확장해
   관련 top/rising 검색어와 24시간 급등(surge)을 확보한다. 429·타임아웃·미설치 시
   해당 키워드만 건너뛰고 1+3단계로 정상 진행한다.
3. 상위 키워드 × Google·네이버·YouTube·DDG 자동완성으로 실제 한국 사용자의
   질문형 롱테일 검색어(방법·신청·조건·환급·기간·조회·대상·기준 등)를 모은다.

- 기존 Daum 실시간 트렌드 + Google Trends KR + Google News KR 토픽 RSS 신호도 함께 쓴다.
- 연예·가십·정치·사건사고·스포츠·루머·부고 키워드/기사는 제외한다.
- 채택 키워드마다 Google News KR 검색 RSS(최근 7일)로 관련 기사 제목·날짜·매체·링크를
  붙이고, 실제 검색 질의형 롱테일 키워드 상위 2~3개를 함께 남긴다.
  유료 검색 API는 쓰지 않는다(전부 무키 공개 피드).
"""
from __future__ import annotations

import json
import math
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

from .common import clean_text, clip, fetch, normalize_date, now_kst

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
    # 부고·인사 기사 — 조직명(…금융정보사업본부)이 생활 키워드로 오탐되는 것을 막는다
    "부고", "부음",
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
    # 스포츠 '공격포인트' → 생활 '포인트' 오탐
    "포인트": ("공격포인트", "공격 포인트", "승점포인트", "승점 포인트", "랭킹포인트", "랭킹 포인트", "MVP포인트"),
    # '[부고] …금융정보사업본부' → '금융' 오탐
    "금융": ("금융정보",),
}

# 라틴 문자·숫자로만 된 키워드(AI·5G 등)는 단어 경계에서만 매칭한다
# (예: 'AIoT'·'TRAIN' 속 'AI'는 매칭하지 않고, 'AI 반도체'는 매칭한다)
_ASCII_KW_RE: dict[str, re.Pattern] = {}


def _is_ascii_keyword(kw: str) -> bool:
    return bool(kw) and all(ord(c) < 128 for c in kw)


def keyword_in_text(kw: str, text: str) -> bool:
    """키워드가 텍스트에 있는지 — 라틴 키워드는 영숫자 경계를 지켜서 검사한다."""
    if not kw or not text:
        return False
    if not _is_ascii_keyword(kw):
        return kw in text
    pat = _ASCII_KW_RE.get(kw)
    if pat is None:
        pat = re.compile(rf"(?<![A-Za-z0-9]){re.escape(kw)}(?![A-Za-z0-9])")
        _ASCII_KW_RE[kw] = pat
    return bool(pat.search(text))


# 신문사·방송사 이름은 검색어가 아니라 매체명이므로 키워드로 채택하지 않는다
MEDIA_NAMES: frozenset[str] = frozenset({
    "한국경제", "매일경제", "연합뉴스", "조선일보", "중앙일보", "동아일보", "한겨레", "경향신문",
    "국민일보", "서울신문", "세계일보", "문화일보", "머니투데이", "파이낸셜뉴스", "헤럴드경제",
    "이데일리", "뉴스1", "뉴시스", "KBS", "MBC", "SBS", "JTBC", "YTN", "채널A", "TV조선",
})


def match_keywords(text: str) -> list[str]:
    """제목에서 허용 키워드를 긴 것부터 찾는다(최대 3개)."""
    t = clean_text(text)
    if not t or is_excluded(t) or t.strip() in MEDIA_NAMES:
        return []
    hits: list[str] = []
    for kw in INCLUDE_KEYWORDS:
        if keyword_in_text(kw, t) \
                and not any(fc in t for fc in FALSE_POSITIVE_COMPOUNDS.get(kw, ())) \
                and not any(kw in h for h in hits):
            hits.append(kw)
        if len(hits) >= 3:
            break
    return hits


def allowed_keyword(keyword: str) -> bool:
    kw = _clean_kw(keyword)
    if len(kw) < 2 or is_excluded(kw) or kw in MEDIA_NAMES:
        return False
    return any(keyword_in_text(k, kw) for k in INCLUDE_KEYWORDS)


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

def extract_issue_keywords(sources: dict, *, anchor: dict | None = None) -> list[dict]:
    """Daum 실시간 트렌드 + Google Trends KR + Google News 토픽 + 앵커 검색에서 생활 키워드를 뽑는다.

    - 트래픽 신호(Daum 실시간 순위·Google Trends 검색량)를 뉴스 제목 빈도보다 크게 반영한다.
    - anchor(collect_anchor_news_search 결과)가 있으면 앵커 최신 기사 신호를 더한다.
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

    # ── 1단계: 생활 앵커 Google News 검색 신호 ─────────────────────────────
    anchor = anchor if anchor is not None else (sources.get("anchor_news_search") or {})
    for it in (anchor.get("keywords") or []):
        kw = clean_text(it.get("keyword"))
        pts = float(it.get("score") or 0.0)
        if not kw or pts <= 0:
            continue
        groups = [clean_text(g) for g in (it.get("groups") or []) if clean_text(g)]
        origin = "anchor_" + "+".join(groups[:2]) if groups else "anchor"
        sample = (it.get("samples") or [None])[0]
        add(kw, origin, pts, sample)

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


# ---------------------------------------------------------------------------
# 2026-12-27 강화 — 3단계 이슈 발굴(앵커 검색 → 관련·급상승 질의 → 자동완성 롱테일)
# ---------------------------------------------------------------------------

_KST = timezone(timedelta(hours=9))

# 1단계: 생활 앵커 5그룹 — 각 그룹을 Google News 검색 RSS `(A OR B …) when:2d`로 조회한다.
ANCHOR_GROUPS: dict[str, tuple[str, ...]] = {
    "날씨·안전": ("한파", "폭설", "대설", "주의보", "미세먼지", "태풍", "집중호우", "폭염"),
    "세금·환급": ("연말정산", "세액공제", "종합소득세", "자동차세", "재산세", "환급", "근로장려금", "국세청"),
    "공과금·요금": ("난방비", "전기요금", "가스요금", "도시가스", "관리비", "에너지바우처", "통신비"),
    "보험·연금·복지": ("국민연금", "건강보험료", "실손보험", "기초연금", "지원금", "바우처", "출산지원", "육아수당"),
    "소비자·생활": ("상품권", "리콜", "보이스피싱", "환불", "최저임금", "퇴직금", "연차", "주휴수당"),
}
ANCHOR_LOOKBACK_DAYS = 2
ANCHOR_POINTS_SQRT = 0.25      # pts = 0.25 × √(최신 24시간 기사 수), 상한 1.7
ANCHOR_MAX_POINTS = 1.7
ANCHOR_MULTI_GROUP_BONUS = 0.15  # 앵커 여러 그룹에 동시에 잡힌 키워드 가산
ANCHOR_GENERIC_FACTOR = 0.25     # 지원금·환급·세금 같은 광범위 우산 단어는 신호를 크게 낮춘다
ANCHOR_MIN_FRESH_COUNT = 2
ANCHOR_MIN_FRESH_RATIO = 0.35    # 조회 기사 중 최신 24시간 비중
ANCHOR_PR_RATIO_MAX = 0.5        # PR·브랜드 기사 비중이 절반 이상이면 노이즈로 컷
ANCHOR_GENERIC_TERMS: frozenset[str] = frozenset({
    "지원금", "환급", "세금", "보험", "연금", "요금", "청년", "출산", "육아",
})

# 기업 PR·브랜드 기사 판별 표시(정책·소비자 보도 기사까지 과도하게 거르지 않을 만큼만)
PR_TITLE_MARKERS: tuple[str, ...] = (
    "출시", "선보", "론칭", "신제품", "체험단", "증정", "특가", "업무협약", "후원", "기부",
    "캠페인", "광고", "인수", "합병", "투자유치", "수주", "영업이익", "매출", "모델 발탁",
)
BRAND_MARKERS: tuple[str, ...] = (
    "삼성전자", "SK하이닉스", "현대자동차", "기아", "LG전자", "LG에너지", "롯데", "신세계",
    "쿠팡", "네이버", "카카오", "한국전력", "SK텔레콤", "LG유플러스",
)

# 롱테일 검색어 의도 표시(질문형·실행형 검색어)
LONGTAIL_INTENT_WORDS: tuple[str, ...] = (
    "방법", "신청", "조건", "기간", "환급", "계산", "조회", "대상", "기준", "마감",
    "금액", "인상", "납부", "확인", "서류", "언제", "얼마", "가격", "비교", "차이",
    "사용처", "등록", "발급", "자격", "요건", "절약", "아끼", "혜택", "일정", "날짜",
    "기한", "변경", "취소", "증명서", "확인서", "계산기", "순위", "추천",
    "하는법", "하는 법", "어떻게", "어디서", "어디", "몇", "무료", "가능", "무엇",
)
# AI 질의 문장·잡문처럼 보이는 롱테일 검색어(예: '…에 대해 알려줘')
NOISE_QUERY_MARKERS: tuple[str, ...] = (
    "알려줘", "알려주세요", "정리해줘", "설명해줘", "추천해줘", "비교해줘", "물어봐",
    "뭐야", "뭔가요", "무슨 뜻", "무엇인가요",
)
_SPACING_FIXES: tuple[tuple[str, str], ...] = (
    (r"언제\s+까지", "언제까지"), (r"얼마\s+나", "얼마나"), (r"어디\s+서", "어디서"),
    (r"할\s+까", "할까"), (r"되\s+나요", "되나요"), (r"하\s+나요", "하나요"),
)

TRENDS_RELATED_MAX = 6
TRENDS_EXPAND_SEC = 45.0
AUTOCOMPLETE_SEC = 30.0
AUTOCOMPLETE_URLS: dict[str, str] = {
    "google": "https://www.google.com/complete/search?client=chrome&hl=ko&gl=kr&q={q}",
    "naver": "https://ac.search.naver.com/nx/ac?q={q}&r_format=json&st=100&q_enc=UTF-8&r_enc=UTF-8",
    "youtube": "https://www.google.com/complete/search?client=chrome&ds=yt&hl=ko&gl=kr&q={q}",
    "ddg": "https://duckduckgo.com/ac/?q={q}&kl=kr-kr",
}


def _is_pr_or_brand_title(title: str) -> bool:
    t = clean_text(title)
    return any(w in t for w in PR_TITLE_MARKERS) or any(w in t for w in BRAND_MARKERS)


def _parse_google_rss_timed(xml_bytes: bytes) -> list[dict]:
    """Google News RSS item → {title, link, media, date, published(KST datetime|None)}."""
    root = ET.fromstring(xml_bytes)
    out: list[dict] = []
    for it in root.findall("./channel/item"):
        src_el = it.find("source")
        media = clean_text(src_el.text if src_el is not None else "")
        title = clean_text(it.findtext("title"))
        if media and title.endswith(" - " + media):
            title = title[: -(len(media) + 3)].strip()
        pub = it.findtext("pubDate") or ""
        published: datetime | None = None
        if pub:
            try:
                dt = parsedate_to_datetime(pub)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                published = dt.astimezone(_KST)
            except Exception:  # noqa: BLE001
                published = None
        out.append({
            "title": clip(title, 140),
            "link": (it.findtext("link") or "").strip(),
            "media": clip(media, 30),
            "date": published.strftime("%Y-%m-%d") if published else normalize_date(pub),
            "published": published,
        })
    return out


def collect_anchor_news_search(groups: dict[str, tuple[str, ...]] | None = None,
                               *, now: datetime | None = None) -> dict:
    """1단계 — 생활 앵커 5그룹을 Google News 검색 RSS(최근 2일)로 조회해 키워드 빈도를 집계한다.

    - 최신 24시간 기사 2건 이상이고 비중 35% 이상인 키워드만 남긴다.
    - PR·브랜드 기사 비중이 50% 이상인 키워드는 거른다(예: 삼성전자 히트펌프 기사로 채워진 '난방').
    - 지원금·환급·세금 같은 광범위 우산 단어는 점수를 크게 낮춰 구체 키워드가 위로 오게 한다.
    """
    groups = groups or ANCHOR_GROUPS
    now = now or now_kst()
    if now.tzinfo is None:
        now = now.replace(tzinfo=_KST)
    out: dict = {"source": "anchor_news_search", "status": "error", "raw_count": 0, "kept_count": 0,
                 "groups": {}, "keywords": [], "errors": [], "error": ""}
    tally: dict[str, dict] = {}
    ok_groups = 0
    for gname, terms in groups.items():
        q = "(" + " OR ".join(terms) + f") when:{ANCHOR_LOOKBACK_DAYS}d"
        url = SEARCH_URL + "?" + urllib.parse.urlencode({"q": q, "hl": "ko", "gl": "KR", "ceid": "KR:ko"})
        res = fetch(url, timeout=25)
        if not res.get("ok"):
            out["errors"].append({"group": gname, "error": res.get("error") or "요청 실패"})
            out["groups"][gname] = {"http": res.get("status"), "items": 0, "today_items": 0,
                                    "matched": 0, "top_keywords": []}
            continue
        try:
            parsed = _parse_google_rss_timed(res["body"])
        except Exception as e:  # noqa: BLE001
            out["errors"].append({"group": gname, "error": f"{type(e).__name__}: {e}"})
            out["groups"][gname] = {"http": res.get("status"), "items": 0, "today_items": 0,
                                    "matched": 0, "top_keywords": []}
            continue
        ok_groups += 1
        today_items = 0
        group_tally: dict[str, int] = {}
        for it in parsed:
            out["raw_count"] += 1
            title = it["title"]
            if not title or is_excluded(title) or is_market_noise(title) or not it["link"].startswith("https://"):
                continue
            pub = it.get("published")
            age_h = (now - pub).total_seconds() / 3600 if pub else 999.0
            is_today = bool(pub and pub.date() == now.date())
            if is_today:
                today_items += 1
            kws = match_keywords(title)
            if not kws:
                continue
            for kw in kws[:2]:
                t = tally.setdefault(kw, {
                    "keyword": kw, "count": 0, "fresh_count": 0, "today_count": 0, "pr_count": 0,
                    "groups": [], "samples": [], "fresh_ratio": 0.0, "score": 0.0,
                })
                t["count"] += 1
                if 0 <= age_h <= 24:
                    t["fresh_count"] += 1
                if is_today:
                    t["today_count"] += 1
                if gname not in t["groups"]:
                    t["groups"].append(gname)
                if _is_pr_or_brand_title(title):
                    t["pr_count"] += 1
                if len(t["samples"]) < 2:
                    t["samples"].append({"title": clip(title, 120), "link": clean_text(it["link"]),
                                         "date": it["date"], "media": it["media"], "group": gname})
                group_tally[kw] = group_tally.get(kw, 0) + 1
        out["groups"][gname] = {
            "http": res.get("status"), "items": len(parsed), "today_items": today_items,
            "matched": sum(group_tally.values()),
            "top_keywords": [k for k, _ in sorted(group_tally.items(), key=lambda x: (-x[1], x[0]))[:8]],
        }
    kept: list[dict] = []
    for kw, t in tally.items():
        if not allowed_keyword(kw):
            continue
        fresh_ratio = t["fresh_count"] / t["count"] if t["count"] else 0.0
        t["fresh_ratio"] = round(fresh_ratio, 2)
        if t["fresh_count"] < ANCHOR_MIN_FRESH_COUNT or fresh_ratio < ANCHOR_MIN_FRESH_RATIO:
            continue
        if t["count"] and (t["pr_count"] / t["count"]) >= ANCHOR_PR_RATIO_MAX:
            continue
        pts = min(ANCHOR_MAX_POINTS, ANCHOR_POINTS_SQRT * math.sqrt(t["fresh_count"]))
        if kw in ANCHOR_GENERIC_TERMS:
            pts *= ANCHOR_GENERIC_FACTOR
        else:
            pts += ANCHOR_MULTI_GROUP_BONUS * max(0, len(t["groups"]) - 1)
        t["score"] = round(pts, 2)
        t.pop("pr_count", None)
        kept.append(t)
    kept.sort(key=lambda t: (-t["score"], -t["fresh_count"], -len(t["groups"]), t["keyword"]))
    out["keywords"] = kept[:20]
    out["kept_count"] = len(kept)
    out["status"] = "ok" if kept else ("empty" if ok_groups else "error")
    out["error"] = "" if kept else "; ".join(e["error"] for e in out["errors"])[:200]
    return out


def _normalize_query(value: str) -> str:
    s = clean_text(value)
    s = re.sub(r"\s+", " ", s).strip(" ?!.,\"'“”‘’")
    for pat, rep in _SPACING_FIXES:
        s = re.sub(pat, rep, s)
    return clip(s, 40)


def has_search_intent(query: str) -> bool:
    """질문형·실행형 검색 의도(방법·신청·조건·환급·기간·조회·대상·기준 등)가 있는 검색어인지."""
    q = _normalize_query(query)
    return any(w in q for w in LONGTAIL_INTENT_WORDS)


def is_noise_longtail(query: str, today: str | None = None) -> bool:
    """롱테일 검색어 잡음 필터 — 문장형('…알려줘'), 오래된 과거 연도, 30자 초과, 한글 없음 등."""
    raw = clean_text(query)
    if not raw or "?" in raw or raw.endswith(".") or "\ufffd" in raw:
        return True
    q = _normalize_query(raw)
    if len(q) < 3 or len(q) > 30:
        return True
    if not re.search(r"[가-힣]", q):
        return True
    if is_excluded(q):
        return True
    compact = q.replace(" ", "")
    if any(m in compact for m in NOISE_QUERY_MARKERS):
        return True
    if re.search(r"(?:니다|세요|십시오|한다|이다)[.!?]?$", q):  # 문장형 잡문(예: '…를 입 힙니다')
        return True
    year = int((today or now_kst().strftime("%Y-%m-%d"))[:4])
    for m in re.finditer(r"(?:19|20)\d{2}", q):
        y = int(m.group(0))
        if y <= year - 4 or y >= year + 3:  # 4년 이전 과거 연도·먼 미래 연도
            return True
    return False


def _load_trends_explore():
    """trendspyg(2.0.0) explore 함수 로더 — 미설치 환경에서도 파이프라인이 깨지지 않게 None을 돌려준다."""
    try:
        from trendspyg import download_google_trends_explore  # type: ignore[import-not-found]
        return download_google_trends_explore
    except Exception:  # noqa: BLE001
        return None


def _surge_24h(interest: list) -> float:
    vals: list[float] = []
    for p in interest or []:
        v = p.get("value") if isinstance(p, dict) else None
        try:
            if v is not None:
                vals.append(float(v))
        except (TypeError, ValueError):
            continue
    if not vals:
        return 0.0
    recent = vals[-24:] or vals
    prev = vals[:-24] if len(vals) > 24 else vals
    r_avg = sum(recent) / max(len(recent), 1)
    p_avg = sum(prev) / max(len(prev), 1)
    return round(r_avg / max(p_avg, 1.0), 2)


def _clean_related_rows(rows, today: str) -> list[dict]:
    vals: list[dict] = []
    for row in rows or []:
        if isinstance(row, dict):
            q = _normalize_query(str(row.get("query") or ""))
            if not q or is_noise_longtail(q, today=today):
                continue
            vals.append({"query": q, "value": row.get("value"),
                         "formatted": clip(str(row.get("formatted_value") or ""), 20)})
        elif isinstance(row, str):
            q = _normalize_query(row)
            if q and not is_noise_longtail(q, today=today):
                vals.append({"query": q, "value": None, "formatted": ""})
    seen: set[str] = set()
    out: list[dict] = []
    for v in vals:
        key = v["query"].replace(" ", "")
        if key in seen:
            continue
        seen.add(key)
        out.append(v)
    return out[:TRENDS_RELATED_MAX]


def expand_related_queries(seeds: list[str], *, geo: str = "KR", timeframe: str = "now 7-d",
                           today: str | None = None, max_retries: int = 2, retry_wait: float = 3.0,
                           time_budget: float = TRENDS_EXPAND_SEC) -> dict:
    """2단계 — 상위 키워드의 Google Trends 관련 top/rising 질의와 24시간 급등(surge)을 확보한다.

    429·타임아웃·네트워크 오류·trendspyg 미설치 시에도 절대 예외를 올리지 않고 해당 키워드만
    건너뛴다. 호출 1건의 실패가 전체 파이프라인을 멈추지 않게 한다.
    """
    today = today or now_kst().strftime("%Y-%m-%d")
    explore = _load_trends_explore()
    out: dict = {"available": explore is not None, "ok": 0, "fail": 0, "skipped": 0,
                 "sec": 0.0, "items": {}, "error": ""}
    if explore is None:
        out["error"] = "trendspyg 미설치"
        for seed in seeds:
            out["items"][seed] = {"ok": False, "top": [], "rising": [], "surge_24h": 0.0,
                                  "error": "trendspyg 미설치"}
        return out
    started = time.time()
    for seed in seeds:
        if time.time() - started > time_budget:
            out["skipped"] += 1
            out["items"][seed] = {"ok": False, "top": [], "rising": [], "surge_24h": 0.0,
                                  "error": "시간 예산 초과"}
            continue
        try:
            res = explore(seed, geo=geo, timeframe=timeframe,
                          max_retries=max_retries, retry_wait=retry_wait)
        except Exception as e:  # noqa: BLE001 — 429·타임아웃·네트워크 오류는 그 키워드만 건너뛴다
            out["fail"] += 1
            out["items"][seed] = {"ok": False, "top": [], "rising": [], "surge_24h": 0.0,
                                  "error": clip(f"{type(e).__name__}: {e}", 120)}
            continue
        rq = (res or {}).get("related_queries") or {}
        out["ok"] += 1
        out["items"][seed] = {
            "ok": True,
            "top": _clean_related_rows(rq.get("top"), today),
            "rising": _clean_related_rows(rq.get("rising"), today),
            "surge_24h": _surge_24h((res or {}).get("interest_over_time") or []),
            "error": "",
        }
    out["sec"] = round(time.time() - started, 1)
    return out


def _parse_autocomplete(engine: str, body: bytes) -> list[str]:
    """자동완성 응답 파싱 — 깨진 UTF-8 바이트는 replacement로 안전하게 치환한다."""
    try:
        text = (body or b"").decode("utf-8", "replace")
        data = json.loads(text)
    except Exception:  # noqa: BLE001
        return []
    vals: list[str] = []
    try:
        if engine in ("google", "youtube"):
            rows = data[1] if isinstance(data, list) and len(data) > 1 else []
            vals = [str(x) for x in (rows or [])]
        elif engine == "naver":
            items = data.get("items") if isinstance(data, dict) else None
            rows = (items or [[]])[0] if items else []
            for row in rows or []:
                if isinstance(row, (list, tuple)) and row:
                    vals.append(str(row[0]))
                elif isinstance(row, str):
                    vals.append(row)
        elif engine == "ddg":
            for row in (data if isinstance(data, list) else []):
                if isinstance(row, dict) and row.get("phrase"):
                    vals.append(str(row["phrase"]))
    except Exception:  # noqa: BLE001
        return []
    cleaned = [clean_text(v) for v in vals]
    return [v for v in cleaned if v and "\ufffd" not in v]


def collect_autocomplete(seeds: list[str], *, max_seeds: int = 8, timeout: int = 8,
                         time_budget: float = AUTOCOMPLETE_SEC, today: str | None = None) -> dict:
    """3단계 — 상위 키워드 × Google·네이버·YouTube·DDG 자동완성(무키, stdlib).

    실제 한국 사용자가 입력하는 질문형 롱테일(방법·신청·조건·환급·기간·조회·대상·기준 등)만 모은다.
    """
    today = today or now_kst().strftime("%Y-%m-%d")
    out: dict = {"seeds": [],
                 "engines": {name: {"calls": 0, "ok": 0, "returned": 0} for name in AUTOCOMPLETE_URLS},
                 "by_seed": {}, "longtails": [], "longtail_count": 0, "error": ""}
    started = time.time()
    for seed in seeds[:max_seeds]:
        out["seeds"].append(seed)
        row: dict = {}
        out["by_seed"][seed] = row
        for engine, tmpl in AUTOCOMPLETE_URLS.items():
            if time.time() - started > time_budget:
                row[engine] = {"ok": False, "suggestions": [], "error": "시간 예산 초과"}
                continue
            url = tmpl.replace("{q}", urllib.parse.quote(seed))
            res = fetch(url, timeout=timeout)
            info = out["engines"][engine]
            info["calls"] += 1
            if not res.get("ok"):
                row[engine] = {"ok": False, "suggestions": [],
                               "error": clip(res.get("error") or "요청 실패", 80)}
                continue
            vals = _parse_autocomplete(engine, res.get("body") or b"")
            info["ok"] += 1
            info["returned"] += len(vals)
            row[engine] = {"ok": True, "suggestions": vals[:10], "error": ""}
    cand: dict[str, dict] = {}
    for seed, row in out["by_seed"].items():
        for engine, info in row.items():
            if not isinstance(info, dict):
                continue
            for raw in (info.get("suggestions") or []):
                q = _normalize_query(raw)
                if len(q) < 4 or is_noise_longtail(q, today=today) or not has_search_intent(q):
                    continue
                key = q.replace(" ", "")
                c = cand.setdefault(key, {"keyword": q, "seeds": [], "engines": []})
                if seed not in c["seeds"]:
                    c["seeds"].append(seed)
                if engine not in c["engines"]:
                    c["engines"].append(engine)
    ranked = sorted(cand.values(),
                    key=lambda c: (-(len(c["engines"]) + len(c["seeds"])), -len(c["keyword"]), c["keyword"]))
    out["longtails"] = ranked[:40]
    out["longtail_count"] = len(ranked)
    return out


def build_longtail_keywords(ranked: list[dict], related: dict, ac: dict, *,
                            today: str | None = None) -> list[dict]:
    """2·3단계 결과(관련·급상승 질의 + 자동완성)를 합쳐 검색 질의형 롱테일 키워드를 점수순으로 돌려준다."""
    cand: dict[str, dict] = {}
    rel_items = (related or {}).get("items") or {}
    ac_by_seed = (ac or {}).get("by_seed") or {}

    def add(q: str, seed: str, source: str, score: float, life_w: float) -> None:
        q = _normalize_query(q)
        if not q or is_noise_longtail(q, today=today):
            return
        intent = has_search_intent(q)
        if q == seed:
            return
        if not intent and len(q) < len(seed) + 2:
            return
        key = q.replace(" ", "")
        c = cand.setdefault(key, {"keyword": q, "seeds": [], "sources": [], "score": 0.0,
                                  "life_weight": life_w, "intent": intent})
        if seed not in c["seeds"]:
            c["seeds"].append(seed)
        if source not in c["sources"]:
            c["sources"].append(source)
        c["score"] += score

    for c in ranked:
        seed = c["keyword"]
        life_w = float(c.get("life_score") or 0.3)
        rel = rel_items.get(seed) or {}
        for row in rel.get("rising") or []:
            q = row.get("query") if isinstance(row, dict) else str(row)
            add(q, seed, "trends_rising", round(2.0 * life_w, 2), life_w)
        for row in rel.get("top") or []:
            q = row.get("query") if isinstance(row, dict) else str(row)
            val = row.get("value") if isinstance(row, dict) else 0
            try:
                bonus = 1.0 + min(float(val or 0) / 100.0, 1.0) * 0.5
            except (TypeError, ValueError):
                bonus = 1.0
            add(q, seed, "trends_top", round(1.0 * life_w * bonus, 2), life_w)
        for engine, info in (ac_by_seed.get(seed) or {}).items():
            if not isinstance(info, dict):
                continue
            for raw in (info.get("suggestions") or []):
                q = _normalize_query(raw)
                if not has_search_intent(q):
                    continue
                add(q, seed, f"ac_{engine}", round(0.5 * life_w, 2), life_w)

    for c in cand.values():
        c["score"] = round(c["score"] + (0.5 if c["intent"] else 0.0) + 0.15 * len(c["sources"]), 2)
    ranked_lt = sorted(cand.values(), key=lambda c: (-c["score"], -len(c["sources"]), c["keyword"]))
    for i, c in enumerate(ranked_lt, 1):
        c["rank"] = i
    return ranked_lt


def _longtails_for_seed(seed: str, longtails: list[dict], limit: int = 3) -> list[str]:
    out: list[str] = []
    for lt in longtails:
        kw = lt.get("keyword")
        if kw and seed in (lt.get("seeds") or []) and kw not in out:
            out.append(kw)
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------------------
# 2026-12-27 — 롱테일 검색 질문 팩트 보강(질문에 직접 답하는 수치·조건·절차)
# ---------------------------------------------------------------------------
# 채택된 1순위 키워드의 대표 롱테일 질의(예: '한파주의보 기준', '한파 경보')로
#  1) Google News 검색 RSS를 1~2회 추가 조회해 질문·답에 맞는 보도를 모으고,
#  2) 주제에 맞는 무료 공식 기준 페이지(기상청 기상특보 발표기준)가 있으면 해당 표의
#     주의보·경보 기준 문장(수치·조건)을 그대로 뽑아 facts 보강용으로 돌려준다.
LONGTAIL_SUPPLEMENT_QUERIES = 2
LONGTAIL_NEWS_DAYS = 30
LONGTAIL_NEWS_KEEP = 3
ANSWER_HINT_WORDS: tuple[str, ...] = (
    "기준", "조건", "방법", "절차", "대상", "기간", "금액", "언제", "얼마", "발령", "해제",
    "신청", "확인", "차이", "확대", "인상", "적용", "사용처", "할인", "조회", "총정리",
)

# 무료 공식 기준 페이지(키 없이 공개 HTML) — 표의 종류별 주의보·경보 기준 문장을 파싱한다.
# 새 주제의 공식 기준 표가 생기면 여기 항목을 추가하면 된다.
OFFICIAL_REFERENCE_PAGES: tuple[dict, ...] = (
    {
        "id": "kma_warning_standard",
        "org": "기상청",
        "title": "기상특보 발표기준",
        "url": "https://www.weather.go.kr/w/forecast/guide/standard.do",
        "kind": "weather_warning",
        "match": ("한파", "대설", "폭설", "폭염", "열대야", "태풍", "호우", "강풍", "풍랑",
                  "건조", "황사", "폭풍해일", "특보", "주의보", "경보"),
    },
)
_OFFICIAL_PAGE_CACHE: dict[str, dict] = {}


def parse_warning_criteria_rows(html_text: str) -> dict[str, dict[str, str]]:
    """기상청 기상특보 발표기준 표 HTML → {종류: {'주의보': ..., '경보': ..., '중대경보': ...}}.

    표는 <tr> 안에 <td scope="row">종류</td> + 기준 셀(주의보·경보·중대경보 순) 구조다.
    기준 셀이 '-'뿐인 항목은 넣지 않는다.
    """
    labels = ("주의보", "경보", "중대경보")
    out: dict[str, dict[str, str]] = {}
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html_text or "", flags=re.S | re.I):
        cells_html = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, flags=re.S | re.I)
        if len(cells_html) < 3:
            continue
        cells = [clean_text(c) for c in cells_html]
        kind = cells[0].strip()
        if not kind or kind == "종류" or len(kind) > 8:
            continue
        crit: dict[str, str] = {}
        for i in range(min(len(cells) - 1, len(labels))):
            text = cells[i + 1].strip()
            if text and text != "-":
                crit[labels[i]] = clip(text, 300)
        if crit:
            out[kind] = crit
    return out


def fetch_official_criteria(keyword: str, longtail_queries: list[str] | None = None,
                            *, today: str | None = None) -> list[dict]:
    """키워드·롱테일 질의에 맞는 공식 기준 표 행을 무료 공개 페이지에서 찾아 돌려준다.

    예: '한파'/'한파주의보 기준' → 기상청 기상특보 발표기준의 '한파' 행(주의보·경보 기준 문장).
    맞는 페이지·행이 없거나 조회 실패 시 빈 목록(예외 없음).
    """
    today = today or now_kst().strftime("%Y-%m-%d")
    hay = " ".join([clean_text(keyword)] + [clean_text(q) for q in (longtail_queries or [])])
    if not hay.strip():
        return []
    found: list[dict] = []
    for page in OFFICIAL_REFERENCE_PAGES:
        if not any(clean_text(w) in hay for w in page.get("match") or ()):
            continue
        key = page["id"]
        cached = _OFFICIAL_PAGE_CACHE.get(key)
        if cached is None:
            res = fetch(page["url"], timeout=25)
            if not res.get("ok"):
                cached = {"rows": {}, "error": res.get("error") or "요청 실패", "http": res.get("status")}
            else:
                try:
                    cached = {"rows": parse_warning_criteria_rows(res.get("text") or ""), "error": "",
                              "http": res.get("status")}
                except Exception as e:  # noqa: BLE001
                    cached = {"rows": {}, "error": f"{type(e).__name__}: {e}", "http": res.get("status")}
            _OFFICIAL_PAGE_CACHE[key] = cached
        rows = cached.get("rows") or {}
        # 가장 긴 종류 이름(예: '폭풍해일' > '해일')을 우선 매칭한다.
        matched_kind = next((k for k in sorted(rows, key=len, reverse=True) if clean_text(k) in hay), "")
        if matched_kind:
            found.append({"org": page["org"], "title": page["title"], "url": page["url"],
                          "kind": matched_kind, "criteria": rows[matched_kind],
                          "retrieved_at": today, "matched_query": clean_text(keyword)})
    return found


def _pick_answer_news(query: str, articles: list[dict], limit: int = LONGTAIL_NEWS_KEEP) -> list[dict]:
    """롱테일 질의 검색 결과에서 질문·답에 맞는 기사를 고른다.

    제목에 답 힌트 단어(기준·조건·방법 등)나 숫자가 있으면 우선하고, 없으면 최신 관련 기사로 채운다.
    """
    tokens = [t for t in re.split(r"\s+", clean_text(query)) if len(t) >= 2]
    scored: list[tuple[int, str, dict]] = []
    for a in articles:
        title = clean_text(a.get("title"))
        if not title:
            continue
        score = 0
        if any(w in title for w in ANSWER_HINT_WORDS):
            score += 2
        if re.search(r"\d", title):
            score += 1
        if any(t in title for t in tokens):
            score += 1
        scored.append((score, clean_text(a.get("date")) or "", a))
    scored.sort(key=lambda x: x[1], reverse=True)   # 같은 점수면 최신순(안정 정렬 유지)
    scored.sort(key=lambda x: x[0], reverse=True)
    out: list[dict] = []
    for score, _date, a in scored:
        out.append({"query": query, "title": clip(a.get("title"), 140),
                    "media": clip(a.get("media"), 30), "date": clean_text(a.get("date")),
                    "link": clean_text(a.get("link")), "answer_like": score > 0})
        if len(out) >= limit:
            break
    return out


def supplement_longtail_facts(keyword: str, longtail_queries: list[str] | None = None, *,
                              today: str | None = None) -> dict:
    """채택 키워드의 대표 롱테일 질의로 질문에 직접 답하는 팩트(뉴스+공식 기준)를 보강한다.

    - Google News 검색 RSS를 최대 2개 질의로 추가 조회(질문형 보도 제목 우선).
    - 주제에 맞는 무료 공식 기준 표(예: 기상청 기상특보 발표기준)에서 수치·조건 문장을 뽑는다.
    - 어떤 경로가 실패해도 예외 없이 빈 항목으로 돌려준다(파이프라인 중단 금지).
    """
    today = today or now_kst().strftime("%Y-%m-%d")
    queries = [clean_text(q) for q in (longtail_queries or []) if clean_text(q)]
    queries = queries[:LONGTAIL_SUPPLEMENT_QUERIES]
    out: dict = {"keyword": clean_text(keyword), "queries": queries, "news": [], "official": [],
                 "errors": [], "status": "empty"}
    seen_links: set[str] = set()
    for q in queries:
        try:
            res = collect_keyword_articles(q, days=LONGTAIL_NEWS_DAYS, limit=30)
        except Exception as e:  # noqa: BLE001
            out["errors"].append(f"{q}: {type(e).__name__}: {e}")
            continue
        if res.get("error"):
            out["errors"].append(f"{q}: {res['error']}")
            continue
        for a in _pick_answer_news(q, res.get("articles") or []):
            link = a.get("link") or ""
            if not link or link in seen_links:
                continue
            seen_links.add(link)
            out["news"].append(a)
    try:
        out["official"] = fetch_official_criteria(keyword, queries + [keyword], today=today)
    except Exception as e:  # noqa: BLE001
        out["errors"].append(f"official: {type(e).__name__}: {e}")
    out["status"] = "ok" if (out["news"] or out["official"]) else "empty"
    return out


def collect_issue_trends(sources: dict, *, max_keywords: int = 2, per_keyword: int = 8,
                         expand_seeds: int = 8, today: str | None = None) -> dict:
    """3단계 이슈 발굴 → 채택 키워드 상위 N개를 Google News KR 검색 RSS로 교차 검색한다.

    1) collect_anchor_news_search  2) expand_related_queries  3) collect_autocomplete
    → 롱테일 검색어 점수·검색 신호(급상승·자동완성)로 후보를 다시 정렬해 상위 키워드를 고른다.
    """
    out: dict = {"source": "issue_trends", "status": "empty", "count": 0, "keywords": [],
                 "candidates": [], "anchor_search": {}, "related_queries": {},
                 "autocomplete": {}, "longtail_keywords": [], "error": ""}
    now = now_kst()
    today = today or now.strftime("%Y-%m-%d")
    try:
        anchor = collect_anchor_news_search(now=now)
    except Exception as e:  # noqa: BLE001 — 앵커 검색이 실패해도 기존 소스로 계속한다
        anchor = {"source": "anchor_news_search", "status": "error", "raw_count": 0, "kept_count": 0,
                  "groups": {}, "keywords": [], "errors": [{"group": "*", "error": f"{type(e).__name__}: {e}"}],
                  "error": f"{type(e).__name__}: {e}"}
    out["anchor_search"] = {
        "status": anchor.get("status"), "raw_count": anchor.get("raw_count"),
        "kept_count": anchor.get("kept_count"),
        "groups": {g: {"items": v.get("items"), "today_items": v.get("today_items"),
                       "top_keywords": (v.get("top_keywords") or [])[:5]}
                   for g, v in (anchor.get("groups") or {}).items()},
        "keywords": [{"keyword": k.get("keyword"), "score": k.get("score"),
                      "fresh_count": k.get("fresh_count"), "count": k.get("count"),
                      "groups": k.get("groups")} for k in (anchor.get("keywords") or [])[:12]],
        "errors": anchor.get("errors") or [],
    }
    ranked = extract_issue_keywords(sources, anchor=anchor)
    if not ranked:
        out["candidates"] = []
        return out

    seeds = [c["keyword"] for c in ranked[: max(1, expand_seeds)]]
    related = expand_related_queries(seeds, today=today)
    ac = collect_autocomplete(seeds, max_seeds=len(seeds), today=today)
    longtails = build_longtail_keywords(ranked[: len(seeds)], related, ac, today=today)

    related_items = (related.get("items") or {})
    ac_by_seed = (ac.get("by_seed") or {})
    for c in ranked:
        seed = c["keyword"]
        c["longtails"] = _longtails_for_seed(seed, longtails, limit=3)
        rel = related_items.get(seed) or {}
        rising_n = len(rel.get("rising") or [])
        top_n = len(rel.get("top") or [])
        surge = float(rel.get("surge_24h") or 0.0)
        ac_intent = sum(1 for info in (ac_by_seed.get(seed) or {}).values()
                        if isinstance(info, dict)
                        for raw in (info.get("suggestions") or [])
                        if has_search_intent(_normalize_query(raw)))
        bonus = (min(0.45, rising_n * 0.08) + min(0.1, top_n * 0.02)
                 + min(0.5, surge * 0.25) + min(0.25, ac_intent * 0.03))
        c["search_bonus"] = round(bonus, 2)
        c["final_score"] = round(c["score"] + bonus, 2)
    ranked = sorted(ranked, key=lambda c: (-c["final_score"], -c["life_score"],
                                           -len(c["origins"]), c["keyword"]))
    for i, c in enumerate(ranked, 1):
        c["rank"] = i

    out["candidates"] = [{"rank": c["rank"], "keyword": c["keyword"], "score": c["score"],
                          "base_score": c["base_score"], "final_score": c["final_score"],
                          "search_bonus": c["search_bonus"], "life_score": c["life_score"],
                          "life_category": c["life_category"], "origins": c["origins"],
                          "longtails": c.get("longtails") or []}
                         for c in ranked[:10]]
    out["related_queries"] = {
        "available": related.get("available"), "ok": related.get("ok"), "fail": related.get("fail"),
        "skipped": related.get("skipped"), "sec": related.get("sec"), "error": related.get("error", ""),
        "items": {seed: {"ok": v.get("ok"), "surge_24h": v.get("surge_24h"),
                         "top": [r.get("query") for r in (v.get("top") or [])][:5],
                         "rising": [r.get("query") for r in (v.get("rising") or [])][:5],
                         "error": v.get("error", "")}
                  for seed, v in related_items.items()},
    }
    out["autocomplete"] = {"seeds": ac.get("seeds") or [], "engines": ac.get("engines") or {},
                            "longtail_count": ac.get("longtail_count", 0)}
    out["longtail_keywords"] = [{"keyword": lt["keyword"], "seeds": lt["seeds"],
                                  "sources": lt["sources"], "score": lt["score"],
                                  "intent": lt["intent"]} for lt in longtails[:20]]

    errors: list[str] = []
    for cand in ranked[:max_keywords]:
        kw = cand["keyword"]
        res = collect_keyword_articles(kw, limit=30)
        arts = res.get("articles") or []
        rec = {"keyword": kw, "score": cand.get("final_score", cand["score"]),
               "base_score": cand["score"], "search_bonus": cand.get("search_bonus", 0.0),
               "life_score": cand["life_score"], "life_category": cand["life_category"],
               "origins": cand["origins"], "longtails": cand.get("longtails") or [],
               "search_url": res["search_url"], "http": res.get("http"),
               "articles": arts[:max(per_keyword, 3)], "count": len(arts), "error": res.get("error", "")}
        if res.get("error"):
            errors.append(f"{kw}: {res['error']}")
        # 2026-12-27: 채택 1순위 키워드의 대표 롱테일 질의로 질문 직답 팩트를 자동 보강한다.
        if not out["keywords"] and rec["longtails"]:
            try:
                rec["longtail_facts"] = supplement_longtail_facts(kw, rec["longtails"], today=today)
            except Exception as e:  # noqa: BLE001 — 보강 실패가 수집 전체를 막지 않는다
                rec["longtail_facts"] = {"keyword": kw, "queries": [], "news": [], "official": [],
                                         "errors": [f"{type(e).__name__}: {e}"], "status": "error"}
            out["longtail_facts"] = {k: rec["longtail_facts"].get(k) for k in
                                     ("keyword", "queries", "news", "official", "errors", "status")}
        out["keywords"].append(rec)
    total = sum(len(k["articles"]) for k in out["keywords"])
    out["count"] = total
    out["status"] = "ok" if total else "error"
    out["error"] = "" if total else "; ".join(errors)[:200]
    return out
