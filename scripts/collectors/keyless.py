#!/usr/bin/env python3
"""무키 소스 수집기 — 보건복지부 RSS, korea.kr 정책 목록, 38커뮤 공모주 일정, 트렌드 필터.

원문 본문은 저장하지 않고 제목·메타·링크(내부 신호)만 기록한다(저작권 안전).
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

from .common import clean_text, clip, fetch

MOHW_PRESS = "https://www.mohw.go.kr/rss/board.es?mid=a10503000000&bid=0027&info"
MOHW_NOTICE = "https://www.mohw.go.kr/rss/board.es?mid=a10501010000&bid=0003&cg_code=C01&info"
KOREA_PRESS = "https://www.korea.kr/briefing/pressReleaseList.do"
KOREA_POLICY = "https://www.korea.kr/news/policyNewsList.do"
IPO38_URL = "http://www.38.co.kr/html/fund/index.htm?o=k"
GOOGLE_TRENDS = "https://trends.google.com/trending/rss?geo=KR"
DAUM_NEWS = "https://news.daum.net/"

LIFE_FIN_IT_KEYWORDS = [
    # 생활·복지
    "지원금", "보조금", "복지", "연금", "건강보험", "실업급여", "육아", "출산", "주거",
    "청년", "전세", "월세", "난방", "전기요금", "가스요금", "교통", "요금", "환급", "감면",
    # 금융·재테크
    "주식", "증시", "코스피", "코스닥", "금리", "예금", "적금", "대출", "환율", "세금",
    "연말정산", "공모주", "청약", "채권", "펀드", "은행", "보험", "카드", "물가", "소비자물가",
    "국민연금", "기준금리", "한국은행", "금융",
    # IT·디지털
    "AI", "인공지능", "반도체", "스마트폰", "아이폰", "갤럭시", "삼성전자", "SK하이닉스",
    "통신", "5G", "인터넷", "해킹", "보안", "앱", "구글", "애플", "네이버", "카카오",
    "클라우드", "로봇", "전기차", "배터리", "반도체", "데이터",
]


def _parse_rss(xml_bytes: bytes) -> list[dict]:
    root = ET.fromstring(xml_bytes)
    items = []
    for it in root.findall("./channel/item"):
        items.append({
            "title": clip(it.findtext("title"), 140),
            "link": (it.findtext("link") or "").strip(),
            "description": clip(it.findtext("description"), 220),
            "pub_date": (it.findtext("pubDate") or "").strip(),
            "author": clip(it.findtext("author"), 60),
        })
    return items


def collect_mohw(kind: str) -> dict:
    url = MOHW_PRESS if kind == "press" else MOHW_NOTICE
    out = {"source": f"mohw_{kind}_rss", "url": url, "status": "error", "http": None,
           "count": 0, "items": [], "error": ""}
    res = fetch(url, timeout=20)
    out["http"] = res.get("status")
    if not res.get("ok"):
        out["error"] = res.get("error") or "요청 실패"
        return out
    try:
        items = _parse_rss(res["body"])
    except Exception as e:
        out["error"] = f"RSS 파싱 실패: {type(e).__name__}: {e}"
        return out
    out["count"] = len(items)
    out["items"] = items[:20]
    out["status"] = "ok" if items else "empty"
    return out


_LI_RE = re.compile(r"<li\b[^>]*>(.*?)</li>", re.S | re.I)


def _parse_korea_list(html_text: str, view_type: str) -> list[dict]:
    items = []
    for m in _LI_RE.finditer(html_text):
        block = m.group(1)
        if f"{view_type}?newsId=" not in block:
            continue
        a = re.search(r'<a\b[^>]*href="([^"]+)"[^>]*>(.*?)</a>', block, re.S | re.I)
        if not a:
            continue
        href = a.group(1).replace("&amp;", "&").split("&pageIndex")[0]
        inner = a.group(2)
        strong = re.search(r"<strong[^>]*>(.*?)</strong>", inner, re.S | re.I)
        title = clean_text(strong.group(1)) if strong else ""
        lead = re.search(r'<span[^>]*class="lead"[^>]*>(.*?)</span>', inner, re.S | re.I)
        summary = clip(lead.group(1), 200) if lead else ""
        dates = re.findall(r"20\d{2}[.\-]\d{2}[.\-]\d{2}", inner)
        dept = ""
        # <span class="source"><span>날짜</span><span>부처</span></span> 구조(중첩 span)
        sm = re.search(r'<span[^>]*class="source"[^>]*>', inner, re.S | re.I)
        if sm:
            tail = inner[sm.end():]
            parts = [clean_text(x) for x in re.findall(r"<span[^>]*>(.*?)</span>", tail, re.S | re.I)]
            parts = [p for p in parts if p and not re.fullmatch(r"20\d{2}[.\-]\d{2}[.\-]\d{2}", p)]
            dept = " ".join(parts).strip(" ·|")
            if not dept:
                plain = re.search(r'<span[^>]*class="source"[^>]*>(.*?)</span>', inner, re.S | re.I)
                if plain:
                    text_only = clean_text(plain.group(1))
                    dept = re.sub(r"20\d{2}[.\-]\d{2}[.\-]\d{2}", "", text_only).strip(" ·|")
        if not title:
            continue
        items.append({
            "title": clip(title, 140),
            "url": ("https://www.korea.kr" + href) if href.startswith("/") else href,
            "date": dates[0] if dates else "",
            "dept": clip(dept, 40),
            "summary": summary,
        })
    return items


def collect_korea(kind: str) -> dict:
    url = KOREA_PRESS if kind == "press" else KOREA_POLICY
    view_type = "pressReleaseView.do" if kind == "press" else "policyNewsView.do"
    out = {"source": f"korea_{kind}_html", "url": url, "status": "error", "http": None,
           "count": 0, "items": [], "error": ""}
    res = fetch(url, timeout=25)
    out["http"] = res.get("status")
    if not res.get("ok"):
        out["error"] = res.get("error") or "요청 실패"
        return out
    try:
        items = _parse_korea_list(res["text"], view_type)
    except Exception as e:
        out["error"] = f"목록 파싱 실패: {type(e).__name__}: {e}"
        return out
    out["count"] = len(items)
    out["items"] = items[:20]
    out["status"] = "ok" if items else "empty"
    return out


class _TableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables: list[list[list[str]]] = []
        self._stack: list[list[list[str]]] = []
        self._row = None
        self._cell = None
        self._buf: list[str] = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag == "table":
            self._stack.append([])
        elif tag == "tr" and self._stack:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = tag
            self._buf = []
        elif tag == "br" and self._cell:
            self._buf.append(" ")

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(clean_text("".join(self._buf)))
            self._cell = None
            self._buf = []
        elif tag == "tr" and self._row is not None and self._stack:
            if self._row:
                self._stack[-1].append(self._row)
            self._row = None
        elif tag == "table" and self._stack:
            self.tables.append(self._stack.pop())

    def handle_data(self, data):
        if self._cell:
            self._buf.append(data)


def parse_ipo38(html_text: str) -> list[dict]:
    p = _TableParser()
    p.feed(html_text)
    for rows in p.tables:
        if not rows:
            continue
        hdr = [clean_text(x) for x in rows[0]]
        if "종목명" in hdr and "공모주일정" in hdr:
            out = []
            for r in rows[1:]:
                if len(r) < len(hdr):
                    continue
                rec = dict(zip(hdr, r[: len(hdr)]))
                sched = rec.get("공모주일정", "")
                if not re.search(r"\d{4}\.\d{2}\.\d{2}", sched):
                    continue
                out.append({
                    "name": clip(rec.get("종목명"), 60),
                    "schedule": clip(sched, 60),
                    "fixed_price": clip(rec.get("확정공모가"), 40),
                    "hope_price": clip(rec.get("희망공모가"), 40),
                    "competition": clip(rec.get("청약경쟁률"), 40),
                    "sponsor": clip(rec.get("주간사"), 80),
                })
            return out
    return []


def collect_ipo38() -> dict:
    out = {"source": "38co_ipo_schedule", "url": IPO38_URL, "status": "error", "http": None,
           "count": 0, "items": [], "error": ""}
    res = fetch(IPO38_URL, timeout=25)
    out["http"] = res.get("status")
    if not res.get("ok"):
        out["error"] = res.get("error") or "요청 실패"
        return out
    try:
        text = res["body"].decode("euc-kr", "replace")
        items = parse_ipo38(text)
    except Exception as e:
        out["error"] = f"표 파싱 실패: {type(e).__name__}: {e}"
        return out
    out["count"] = len(items)
    out["items"] = items[:20]
    out["status"] = "ok" if items else "empty"
    out["note"] = "비공식 상업 사이트(38커뮤니케이션) 공개 일정표. 원문 본문은 저장하지 않고 일정·링크 신호만 기록."
    return out


def _match_topics(text: str) -> list[str]:
    t = text or ""
    low = t.lower()
    hits = []
    for kw in LIFE_FIN_IT_KEYWORDS:
        if kw.lower() in low and kw not in hits:
            hits.append(kw)
    return hits


def collect_google_trends() -> dict:
    out = {"source": "google_trends_rss_kr", "url": GOOGLE_TRENDS, "status": "error", "http": None,
           "raw_count": 0, "count": 0, "matched": [], "all_titles": [], "error": ""}
    res = fetch(GOOGLE_TRENDS, timeout=20)
    out["http"] = res.get("status")
    if not res.get("ok"):
        out["error"] = res.get("error") or "요청 실패"
        return out
    try:
        root = ET.fromstring(res["body"])
        ns = {"ht": "https://trends.google.com/trending/rss"}
        items = root.findall("./channel/item")
        matched = []
        titles = []
        for it in items:
            title = clip(it.findtext("title"), 80)
            titles.append(title)
            traffic = clip(it.findtext("ht:approx_traffic", namespaces=ns), 20)
            news = it.findall("ht:news_item", ns)
            news_title = clip(news[0].findtext("ht:news_item_title", namespaces=ns), 140) if news else ""
            topics = _match_topics(title + " " + news_title)
            if topics:
                matched.append({
                    "title": title,
                    "traffic": traffic,
                    "pub_date": (it.findtext("pubDate") or "").strip(),
                    "news_title": news_title,
                    "topics": topics,
                })
        out["raw_count"] = len(items)
        out["matched"] = matched
        out["all_titles"] = titles
        out["count"] = len(matched)
        out["status"] = "ok" if items else "empty"
    except Exception as e:
        out["error"] = f"RSS 파싱 실패: {type(e).__name__}: {e}"
    return out


def collect_daum_trends() -> dict:
    out = {"source": "daum_realtime_trend", "url": DAUM_NEWS, "status": "error", "http": None,
           "raw_count": 0, "count": 0, "matched": [], "items": [], "error": ""}
    res = fetch(DAUM_NEWS, timeout=20)
    out["http"] = res.get("status")
    if not res.get("ok"):
        out["error"] = res.get("error") or "요청 실패"
        return out
    try:
        t = res["text"]
        pat = re.compile(
            r'\{id:"[^"]+",keyword:"([^"]+)",keyCreatedTimestamp:"(\d+)",score:[\d.]+,rank:(\d+),'
            r'status:"([^"]*)",dataType:"([^"]*)",displayRank:(\d+),category:"([^"]*)"'
        )
        rows = pat.findall(t)
        items = []
        for kw, ts, rank, status, dtype, drank, category in rows:
            topics = _match_topics(kw + " " + category)
            items.append({
                "rank": int(rank), "keyword": clip(kw, 60), "category": clip(category, 30),
                "ts": ts, "topics": topics,
            })
        items.sort(key=lambda x: x["rank"])
        matched = [x for x in items if x["topics"] or x["category"] in ("경제", "IT/과학")]
        out["raw_count"] = len(items)
        out["items"] = items
        out["matched"] = matched
        out["count"] = len(matched)
        out["status"] = "ok" if items else "empty"
    except Exception as e:
        out["error"] = f"트렌드 파싱 실패: {type(e).__name__}: {e}"
    return out


def collect_all() -> dict:
    return {
        "mohw_press": collect_mohw("press"),
        "mohw_notice": collect_mohw("notice"),
        "korea_press": collect_korea("press"),
        "korea_policy": collect_korea("policy"),
        "ipo38": collect_ipo38(),
        "google_trends": collect_google_trends(),
        "daum_trend": collect_daum_trends(),
    }
