#!/usr/bin/env python3
"""생활콕 공식 소스 확장 수집기 — 무키 RSS·HTML 목록(2026-12-25 실측 검증).

- RSS: 한국은행(보도자료·통화정책·경제통계·금통위), 고용노동부(알려드립니다·정책자료·
  입법·행정예고), 중소벤처기업부(보도자료·사업공고), 행정안전부, 재정경제부,
  식품의약품안전처, 소비자24(비교공감·일반비교정보·식품 리콜), 국토교통부(쿠키 유지)
- HTML 목록: 금융위원회, 금융감독원(보도자료·소비자경보), 국세청, 공정거래위원회,
  산업통상부, 한국소비자원, 국민건강보험공단, 국민연금공단, 국가데이터처(통계청),
  울산광역시, 기업마당, K-Startup

원문 본문은 저장하지 않고 제목·날짜·담당부서·링크(내부 신호)만 기록한다(저작권 안전).
"""
from __future__ import annotations

import re
import urllib.parse
import xml.etree.ElementTree as ET

from .common import clean_text, clip, fetch, fetch_cookie, normalize_date

# ---------------------------------------------------------------------------
# 공통
# ---------------------------------------------------------------------------

def _blank(source: str, url: str, note: str = "") -> dict:
    out = {"source": source, "url": url, "status": "error", "http": None,
           "count": 0, "items": [], "error": ""}
    if note:
        out["note"] = note
    return out


def _httpsify(link: str) -> str:
    link = (link or "").strip().replace("&amp;", "&")
    if link.startswith("http://"):
        return "https://" + link[len("http://"):]
    return link


def _finish(out: dict, items: list[dict], http, limit: int = 20) -> dict:
    out["http"] = http
    dedup: list[dict] = []
    seen = set()
    for it in items:
        title = clean_text(it.get("title"))
        link = _httpsify(it.get("link", ""))
        if not title or not link.startswith("https://") or title in seen:
            continue
        seen.add(title)
        it = dict(it)
        it["title"] = clip(title, 140)
        it["link"] = link
        dedup.append(it)
    out["count"] = len(dedup)
    out["items"] = dedup[:limit]
    out["status"] = "ok" if dedup else "empty"
    return out


# ---------------------------------------------------------------------------
# RSS 파서
# ---------------------------------------------------------------------------

_DC_DATE = "{http://purl.org/dc/elements/1.1/}date"
_CONTENT_ENC = "{http://purl.org/rss/1.0/modules/content/}encoded"


def parse_rss(xml_bytes: bytes) -> list[dict]:
    root = ET.fromstring(xml_bytes)
    items: list[dict] = []
    for it in root.findall("./channel/item"):
        title = clean_text(it.findtext("title"))
        link = (it.findtext("link") or "").strip()
        raw_date = (it.findtext("pubDate") or it.findtext(_DC_DATE) or "").strip()
        desc = clean_text(it.findtext("description") or it.findtext(_CONTENT_ENC))
        src_el = it.find("source")
        items.append({
            "title": title,
            "link": link,
            "date": normalize_date(raw_date),
            "dept": clean_text(src_el.text if src_el is not None else "")[:40],
            "summary": clip(desc, 220),
        })
    return items


_META_CHARSET_RE = re.compile(rb"<meta[^>]+charset=[\"']?\s*([a-zA-Z0-9_\-]+)", re.I)


def _decode(raw: bytes, content_type: str = "") -> str:
    """Content-Type·meta charset을 보고 EUC-KR/UTF-8을 고른다(NPS처럼 본문 중 EUC-KR 문구가
    섞인 UTF-8 페이지를 잘못 디코딩하지 않도록 선언된 charset을 우선한다)."""
    ct = (content_type or "").lower()
    cs = ""
    m = re.search(r"charset=([a-z0-9_\-]+)", ct)
    if m:
        cs = m.group(1)
    if not cs:
        mm = _META_CHARSET_RE.search(raw[:4000])
        if mm:
            cs = mm.group(1).decode("ascii", "ignore").lower()
    if cs in ("euc-kr", "euc_kr", "cp949", "ks_c_5601-1987"):
        return raw.decode("euc-kr", "replace")
    return raw.decode("utf-8", "replace")


def collect_rss(source: str, url: str, *, limit: int = 20, timeout: int = 25,
                cookie: bool = False) -> dict:
    out = _blank(source, url)
    res = fetch_cookie(url, timeout=timeout) if cookie else fetch(url, timeout=timeout)
    out["http"] = res.get("status")
    if not res.get("ok"):
        out["error"] = res.get("error") or "요청 실패"
        return out
    try:
        items = parse_rss(res["body"])
    except Exception as e:  # noqa: BLE001
        out["error"] = f"RSS 파싱 실패: {type(e).__name__}: {e}"
        return out
    return _finish(out, items, res.get("status"), limit=limit)


# 공식 RSS 정의: (source key, 이름, URL)
RSS_SOURCES: tuple[tuple[str, str, str], ...] = (
    ("bok_press", "한국은행 보도자료(전체) RSS",
     "https://www.bok.or.kr/portal/bbs/B0000552/news.rss?menuNo=200690"),
    ("bok_monetary", "한국은행 보도자료(통화정책) RSS",
     "https://www.bok.or.kr/portal/bbs/P0000559/news.rss?menuNo=200690"),
    ("bok_econ", "한국은행 보도자료(경제통계) RSS",
     "https://www.bok.or.kr/portal/bbs/B0000501/news.rss?menuNo=201264"),
    ("bok_meeting", "한국은행 금융통화위원회 의결사항 RSS",
     "https://www.bok.or.kr/portal/bbs/P0000093/news.rss?menuNo=200761"),
    ("moel_notice", "고용노동부 알려드립니다 RSS", "https://www.moel.go.kr/rss/notice.do"),
    ("moel_policy", "고용노동부 정책자료 RSS", "https://www.moel.go.kr/rss/policy.do"),
    ("moel_lawinfo", "고용노동부 입법·행정예고 RSS", "https://www.moel.go.kr/rss/lawinfo.do"),
    ("mss_press", "중소벤처기업부 보도자료 RSS", "https://www.mss.go.kr/rss/smba/board/126.do"),
    ("mss_biz", "중소벤처기업부 사업공고 RSS", "https://mss.go.kr/rss/smba/board/310.do"),
    ("mois_press", "행정안전부 보도자료 RSS",
     "https://www.mois.go.kr/gpms/view/jsp/rss/rss.jsp?ctxCd=1012"),
    ("mofe_press", "재정경제부 보도·참고자료 RSS",
     "https://mofe.go.kr/com/detailRssTagService.do?bbsId=MOSFBBS_000000000028"),
    ("mfds_press", "식품의약품안전처 보도자료 RSS",
     "https://www.mfds.go.kr/www/rss/brd.do?brdId=ntc0021"),
    ("consumer24_compare", "소비자24 비교공감 RSS",
     "http://www.consumer.go.kr/rss/cntnts/rssCntntsInfo.do?cntntsId=00000566"),
    ("consumer24_general", "소비자24 일반비교정보 RSS",
     "http://www.consumer.go.kr/rss/cntnts/rssCntntsInfo.do?cntntsId=00000205"),
    ("consumer24_food", "소비자24 식품 리콜정보 RSS",
     "http://www.consumer.go.kr/rss/cntnts/rssCntntsInfo.do?cntntsId=0201"),
    ("molit_press", "국토교통부 보도자료 RSS",
     "https://www.molit.go.kr/dev/board/board_rss.jsp?rss_id=NEWS"),
)


# ---------------------------------------------------------------------------
# HTML 목록 파서 (사이트별 표 구조에서 제목·날짜·부서·링크만 추출)
# ---------------------------------------------------------------------------

def _blocks(html_text: str, start_re: str, stop_re: str | None = None) -> list[str]:
    """start_re로 시작하는 구간마다 stop_re(또는 다음 start_re)까지 잘라 돌려준다."""
    out: list[str] = []
    starts = [m.start() for m in re.finditer(start_re, html_text, re.S | re.I)]
    for i, s in enumerate(starts):
        e = starts[i + 1] if i + 1 < len(starts) else len(html_text)
        chunk = html_text[s:e]
        if stop_re:
            m = re.search(stop_re, chunk, re.S | re.I)
            if m:
                chunk = chunk[: m.end()]
        out.append(chunk)
    return out


def _first(pattern: str, text: str, group: int = 1, flags=re.S | re.I) -> str:
    m = re.search(pattern, text, flags)
    return m.group(group) if m else ""


def parse_fsc_list(html_text: str) -> list[dict]:
    """금융위원회 보도자료 목록(li > div.inner)."""
    items = []
    for blk in _blocks(html_text, r"<li>\s*<div class=\"inner\">", r"</li>"):
        href = _first(r"<div class=\"subject\">\s*<a href=\"([^\"]+)\"", blk)
        title = _first(r"<div class=\"subject\">\s*<a [^>]*title=\"([^\"]*)\"", blk) or \
            _first(r"<div class=\"subject\">\s*<a [^>]*>(.*?)</a>", blk)
        dept = _first(r"담당부서\s*:\s*([^<]+)", blk)
        date = normalize_date(_first(r"<div class=\"day\">\s*([^<]+)", blk))
        if not href or not title:
            continue
        items.append({"title": title, "link": "https://www.fsc.go.kr" + href.split("?")[0],
                      "date": date, "dept": dept, "summary": ""})
    return items


def parse_fss_list(html_text: str, base: str = "https://www.fss.or.kr") -> list[dict]:
    """금융감독원 보도자료·파인 소비자경보 목록(표 <tr>)."""
    items = []
    for blk in _blocks(html_text, r"<tr>", r"</tr>"):
        if "view.do?" not in blk:
            continue
        href = _first(r"<td class=\"title\">\s*<a href=\"([^\"]+)\"", blk)
        title = _first(r"<td class=\"title\">\s*<a [^>]*>(.*?)</a>", blk)
        date = normalize_date(_first(r"<td[^>]*>\s*(20\d\d-\d\d-\d\d)\s*</td>", blk))
        dept = _first(r"</a>\s*</td>\s*<td>([^<]*)</td>", blk)
        if not href or not title:
            continue
        items.append({"title": title, "link": urllib.parse.urljoin(base, href),
                      "date": date, "dept": dept, "summary": ""})
    return items


def parse_nts_list(html_text: str) -> list[dict]:
    """국세청 보도자료 목록(표 <tr>, 상세는 selectNttInfo.do?nttSn=)."""
    items = []
    for blk in _blocks(html_text, r"<tr>", r"</tr>"):
        if "nttInfoBtn" not in blk:
            continue
        ntt_sn = _first(r"data-id=\"(\d+)\"", blk)
        title = _first(r"class=\"nttInfoBtn\"[^>]*title=\"([^\"]*)\"", blk) or \
            _first(r"class=\"nttInfoBtn\"[^>]*>(.*?)</a>", blk)
        title = re.sub(r"^\s*N\s+", "", clean_text(title))
        dept = clean_text(_first(r"<td data-table=\"write\">(.*?)</td>", blk))
        dept = re.sub(r"<!--.*?-->", " ", dept, flags=re.S).strip()
        date = normalize_date(_first(r"<td data-table=\"date\">\s*([^<]+)", blk))
        if not ntt_sn or not title:
            continue
        link = ("https://www.nts.go.kr/nts/na/ntt/selectNttInfo.do?mi=2201&bbsId=1028"
                f"&nttSn={ntt_sn}")
        items.append({"title": title, "link": link, "date": date, "dept": dept, "summary": ""})
    return items


def parse_ftc_list(html_text: str) -> list[dict]:
    """공정거래위원회 보도자료 목록(표 <tr>, ./selectBbsNttView.do)."""
    base = "https://www.ftc.go.kr/www/selectBbsNttList.do"
    items = []
    for blk in _blocks(html_text, r"<tr>", r"</tr>"):
        if "selectBbsNttView.do" not in blk:
            continue
        href = _first(r"<a href=\"([^\"]*selectBbsNttView\.do[^\"]*)\"", blk)
        title = _first(r"<span class=\"p-table__text\">(.*?)</span>", blk)
        tds = [clean_text(t) for t in re.findall(r"<td[^>]*>(.*?)</td>", blk, re.S | re.I)]
        # 열: 번호, 구분, 제목, 담당부서, 등록일, 첨부파일
        dept = tds[3] if len(tds) > 4 else ""
        date = normalize_date(tds[4]) if len(tds) > 4 else ""
        if not href or not title:
            continue
        items.append({"title": title, "link": urllib.parse.urljoin(base, href),
                      "date": date, "dept": dept, "summary": ""})
    return items


def parse_motie_list(html_text: str) -> list[dict]:
    """산업통상부 보도·참고자료 목록(표 <tr>, /kor/article/.../view)."""
    base = "https://www.motie.go.kr/kor/article/ATCL3f49a5a8c"
    items = []
    for blk in _blocks(html_text, r"<tr>", r"</tr>"):
        if "/view?" not in blk and "/view\"" not in blk:
            continue
        href = _first(r"<div class=\"board-link\">\s*<a href=\"([^\"]+)\"", blk)
        title = _first(r"<div class=\"board-link\">\s*<a [^>]*>\s*<i>(.*?)</i>", blk)
        dept = _first(r"</td>\s*<td><i>([^<]*)</i></td>", blk)
        date = normalize_date(_first(r"</i></td>\s*<td>([^<]*)</td>", blk))
        if not href or not title:
            continue
        items.append({"title": title, "link": urllib.parse.urljoin(base, href),
                      "date": date, "dept": dept, "summary": ""})
    return items


def parse_nhis_list(html_text: str) -> list[dict]:
    """국민건강보험공단 보도자료 목록(표 <tr>, ?mode=view&articleNo=)."""
    base = "https://www.nhis.or.kr/nhis/together/wbhaea01600m01.do"
    items = []
    for blk in _blocks(html_text, r"<tr[^>]*>", r"</tr>"):
        if "articleNo=" not in blk:
            continue
        href = _first(r"<td class=\"a-l\">\s*<a href=\"([^\"]+)\"", blk)
        title = _first(r"<td class=\"a-l\">\s*<a [^>]*>(.*?)</a>", blk)
        tds = [clean_text(t) for t in re.findall(r"<td[^>]*>(.*?)</td>", blk, re.S | re.I)]
        date = ""
        for t in tds:
            d = normalize_date(t)
            if d and len(t) <= 12:
                date = d
                break
        dept = ""
        for t in tds:
            if t and len(t) <= 30 and not normalize_date(t) and not re.fullmatch(r"[\d,]+", t) \
                    and t != clean_text(title):
                dept = t
                break
        if not href or not title:
            continue
        items.append({"title": title, "link": urllib.parse.urljoin(base, href),
                      "date": date, "dept": dept, "summary": ""})
    return items


def parse_nps_list(html_text: str) -> list[dict]:
    """국민연금공단 보도자료 목록(li.list-item)."""
    base = "https://www.nps.or.kr"
    items = []
    starts = [m.start() for m in re.finditer(r"<li class=\"list-item\">", html_text)]
    for i, s in enumerate(starts):
        blk = html_text[s: starts[i + 1] if i + 1 < len(starts) else len(html_text)]
        href = _first(r"<p class=\"title\">\s*<a href=\"([^\"]+)\"", blk)
        title = _first(r"<p class=\"title\">\s*<a [^>]*>(.*?)</a>", blk)
        dept = clean_text(_first(r"<li class=\"writer\">.*?<span class=\"data\">(.*?)</span>", blk))
        date = normalize_date(_first(r"<li class=\"date\">.*?<span class=\"data\">([^<]*)</span>", blk))
        summary = clip(_first(r"<p class=\"summary\">(.*?)</p>", blk), 200)
        if not href or not title:
            continue
        items.append({"title": title, "link": urllib.parse.urljoin(base, href),
                      "date": date, "dept": dept, "summary": summary})
    return items


def parse_kostat_list(html_text: str) -> list[dict]:
    """국가데이터처(통계청) 보도자료 목록(board.es board_link)."""
    base = "https://kostat.go.kr"
    items = []
    for blk in _blocks(html_text, r"<a class=\"board_link\"", r"</a>"):
        path = _first(r"addSearchParam\('([^']+)'\)", blk)
        title = _first(r"</span>\s*(.*?)\s*</span>\s*</a>", blk)
        if not title:
            title = _first(r"<span>\s*(.*?)\s*</span>", blk)
        title = clean_text(re.sub(r"^(?:\s*<!--.*?-->|\s*-->|\s*//\s*-->)+\s*", "", title, flags=re.S))
        if not path or not title:
            continue
        # 같은 게시물 블록의 게시일을 찾는다(다음 board_link 전까지).
        end = html_text.find("<a class=\"board_link\"", html_text.find(path) + 1)
        tail = html_text[html_text.find(path): end if end > 0 else len(html_text)]
        date = normalize_date(_first(r"<strong>게시일</strong>\s*<span>\s*([^<]+)", tail))
        items.append({"title": title, "link": urllib.parse.urljoin(base, path),
                      "date": date, "dept": "", "summary": ""})
    return items


def parse_ulsan_list(html_text: str) -> list[dict]:
    """울산광역시 보도자료 목록(표 <tr>, ./view.do?dataId=)."""
    base = "https://www.ulsan.go.kr/u/rep/bbs/"
    items = []
    for blk in _blocks(html_text, r"<tr>", r"</tr>"):
        if "view.do?" not in blk or "dataId=" not in blk:
            continue
        href = _first(r"<a href=\"([^\"]*view\.do[^\"]*)\"", blk)
        title = _first(r"<a href=\"[^\"]*view\.do[^\"]*\"[^>]*>(.*?)</a>", blk)
        tds = [clean_text(t) for t in re.findall(r"<td[^>]*>(.*?)</td>", blk, re.S | re.I)]
        date = ""
        for t in tds:
            d = normalize_date(t)
            if d and len(t) <= 12:
                date = d
                break
        dept = ""
        for t in tds:
            if t and len(t) <= 20 and not normalize_date(t) and not re.fullmatch(r"[\d,]+", t) \
                    and t != clean_text(title):
                dept = t
                break
        if not href or not title:
            continue
        items.append({"title": title, "link": urllib.parse.urljoin(base, href),
                      "date": date, "dept": dept, "summary": ""})
    return items


def parse_bizinfo_list(html_text: str) -> list[dict]:
    """기업마당 지원사업 공고 목록(표 <tr>, selectSIIA200Detail.do?pblancId=)."""
    base = "https://www.bizinfo.go.kr"
    items = []
    for blk in _blocks(html_text, r"<tr>", r"</tr>"):
        if "selectSIIA200Detail.do" not in blk:
            continue
        href = _first(r"<a href=\s*\"([^\"]*selectSIIA200Detail\.do[^\"]*)\"", blk)
        title = _first(r"<a href=\s*\"[^\"]*\"[^>]*>(.*?)</a>", blk)
        tds = [clean_text(t) for t in re.findall(r"<td[^>]*>(.*?)</td>", blk, re.S | re.I)]
        # 열: 번호, 지원분야, 지원사업명, 신청기간, 소관부처·지자체, 수행기관, 등록일, 조회수
        period = tds[3] if len(tds) > 3 else ""
        org = " ".join(x for x in (tds[4] if len(tds) > 4 else "", tds[5] if len(tds) > 5 else "") if x)
        date = normalize_date(tds[6]) if len(tds) > 6 else ""
        if not href or not title:
            continue
        items.append({"title": title, "link": urllib.parse.urljoin(base, href),
                      "date": date, "dept": clip(org, 40), "period": clip(period, 60),
                      "summary": ""})
    return items


def parse_kstartup_list(html_text: str) -> list[dict]:
    """K-Startup 모집중 사업공고 목록(javascript:go_view(pbancSn))."""
    base = "https://www.k-startup.go.kr/web/contents/bizpbanc-ongoing.do"
    items = []
    for blk in _blocks(html_text, r"<a href='javascript:go_view\(", r"</a>"):
        sn = _first(r"go_view\((\d+)\)", blk, flags=re.I)
        title = _first(r"<p class=\"tit\">(.*?)</p>", blk)
        title = clean_text(re.sub(r"<span class=\"new\">.*?</span>", "", title, flags=re.S))
        deadline = normalize_date(_first(r"마감일자\s*([0-9.\-]{8,12})", blk))
        org = clean_text(_first(r"<ul>.*?<li>.*?</li>\s*<li>(.*?)</li>", blk))
        if not sn or not title:
            continue
        items.append({"title": title, "link": f"{base}?schM=view&pbancSn={sn}",
                      "date": "", "dept": clip(org, 40), "summary": "",
                      "deadline": deadline})
    return items


def parse_kca_list(html_text: str) -> list[dict]:
    """한국소비자원 보도자료 목록(RSS에 날짜가 없어 HTML 목록에서 날짜·부서를 읽는다)."""
    base = "https://www.kca.go.kr/home/sub.do"
    items = []
    for blk in _blocks(html_text, r"<tr>", r"</tr>"):
        if "menukey=4002" not in blk or "mode=view" not in blk:
            continue
        href = _first(r"<td class=\"title\">\s*<a href=\"([^\"]+)\"", blk)
        title = _first(r"<td class=\"title\">\s*<a [^>]*>(.*?)</a>", blk)
        dept = _first(r"<td class=\"b_write\">(.*?)</td>", blk)
        date = normalize_date(_first(r"<td class=\"b_date\">\s*([^<]+)", blk))
        if not href or not title:
            continue
        items.append({"title": title, "link": urllib.parse.urljoin(base, href.replace("&amp;", "&")),
                      "date": date, "dept": dept, "summary": ""})
    return items


# ---------------------------------------------------------------------------
# HTML 소스 정의와 수집 함수
# ---------------------------------------------------------------------------

HTML_SOURCES: tuple[tuple[str, str, str, str], ...] = (
    # (source key, 이름, URL, parser 이름)
    ("fsc_press", "금융위원회 보도자료 목록", "https://www.fsc.go.kr/no010101", "fsc"),
    ("fss_press", "금융감독원 보도자료 목록",
     "https://www.fss.or.kr/fss/bbs/B0000188/list.do?menuNo=200218", "fss"),
    ("fss_alert", "금융감독원 소비자경보 목록",
     "https://fine.fss.or.kr/fine/bbs/B0000175/list.do?menuNo=900512", "fine"),
    ("nts_press", "국세청 보도자료 목록",
     "https://www.nts.go.kr/nts/na/ntt/selectNttList.do?mi=2201&bbsId=1028", "nts"),
    ("ftc_press", "공정거래위원회 보도자료 목록",
     "https://www.ftc.go.kr/www/selectBbsNttList.do?bordCd=3&key=12&searchCtgry=01%2C02", "ftc"),
    ("motie_press", "산업통상부 보도·참고자료 목록",
     "https://www.motie.go.kr/kor/article/ATCL3f49a5a8c", "motie"),
    ("kca_press", "한국소비자원 보도자료 목록",
     "https://www.kca.go.kr/home/sub.do?menukey=4002", "kca"),
    ("nhis_press", "국민건강보험공단 보도자료 목록",
     "https://www.nhis.or.kr/nhis/together/wbhaea01600m01.do", "nhis"),
    ("nps_press", "국민연금공단 보도자료 목록",
     "https://www.nps.or.kr/pnsgdnc/nscvrgdata/getOHAE0002M0List.do", "nps"),
    ("kostat_press", "국가데이터처(통계청) 보도자료 목록",
     "https://kostat.go.kr/board.es?mid=a10301010000&bid=210", "kostat"),
    ("ulsan_press", "울산광역시 보도자료 목록",
     "https://www.ulsan.go.kr/u/rep/bbs/list.ulsan?bbsId=BBS_0000000000000027&mId=001004003001000000",
     "ulsan"),
    ("bizinfo_biz", "기업마당 지원사업 공고 목록",
     "https://www.bizinfo.go.kr/web/lay1/bbs/S1T122C128/AS/74/list.do", "bizinfo"),
    ("kstartup_biz", "K-Startup 모집중 사업공고 목록",
     "https://www.k-startup.go.kr/web/contents/bizpbanc-ongoing.do", "kstartup"),
)

_PARSERS = {
    "fsc": parse_fsc_list,
    "fss": lambda t: parse_fss_list(t, "https://www.fss.or.kr"),
    "fine": lambda t: parse_fss_list(t, "https://fine.fss.or.kr"),
    "nts": parse_nts_list,
    "ftc": parse_ftc_list,
    "motie": parse_motie_list,
    "kca": parse_kca_list,
    "nhis": parse_nhis_list,
    "nps": parse_nps_list,
    "kostat": parse_kostat_list,
    "ulsan": parse_ulsan_list,
    "bizinfo": parse_bizinfo_list,
    "kstartup": parse_kstartup_list,
}


def collect_html(source: str, url: str, parser: str, *, limit: int = 20, timeout: int = 25) -> dict:
    out = _blank(source, url)
    res = fetch(url, timeout=timeout)
    out["http"] = res.get("status")
    if not res.get("ok"):
        out["error"] = res.get("error") or "요청 실패"
        return out
    try:
        text = _decode(res["body"], res.get("content_type", ""))
        items = _PARSERS[parser](text)
    except Exception as e:  # noqa: BLE001
        out["error"] = f"목록 파싱 실패: {type(e).__name__}: {e}"
        return out
    return _finish(out, items, res.get("status"), limit=limit)


# ---------------------------------------------------------------------------
# 수집기 묶음 (run_all에서 호출)
# ---------------------------------------------------------------------------

def collect_all_by_key() -> dict[str, callable]:
    """run_all 등록용 — source key → 제로인자 수집 함수."""
    fns: dict[str, callable] = {}
    for key, _name, url in RSS_SOURCES:
        fns[key] = (lambda k=key, u=url: collect_rss(k, u, cookie=(k == "molit_press")))
    for key, _name, url, parser in HTML_SOURCES:
        fns[key] = (lambda k=key, u=url, p=parser: collect_html(k, u, p))
    return fns


def collect_all() -> dict:
    return {k: fn() for k, fn in collect_all_by_key().items()}
