#!/usr/bin/env python3
"""저작권 안전 무료 스톡(CC0/PD) 사진 소스 — API 키 없이 쓰는 공개 API만 사용한다.

소스(2026-12-25 실측):
  * Openverse(api.openverse.org, CC0/PDM만 필터) — 여러 공개 소스를 모은 집계 API, 키 없음(익명 하루 한도 있음).
  * Wikimedia Commons(CC0·Public Domain 파일만 insource 필터) — 키 없음, 영문 검색어에 강함.

안전 규칙(2026-12-25 v3 — 무검수 자동 채택 금지):
  * `search_stock()`은 후보만 모은다. 실제 채택은 pipeline.py의 스톡 게이트가
    다운로드 → 해상도·품질(엔트로피·표준편차) → Gemini 비전 주제 검수(topic_check=pass, 워터마크·합성 글자·
    무관한 장면 탈락) → 글 간 SHA-256·외부 출처 중복 차단을 모두 통과해야 한다. 실패하면 AI 생성으로 대체한다.
  * 라이선스 필터(CC0·Public Domain 계열만)는 모든 경로에 그대로 적용된다.
  * `data/media_specs.json`의 `file` 수동 지정(cover)은 `fetch_commons_file`로 확인한다.
"""
from __future__ import annotations

import html as _html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "SaenghwalkokMediaBot/1.0 (https://koktip.com; rhrms789@gmail.com)"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
OPENVERSE_API = "https://api.openverse.org/v1/images/"
# 후보 제목·URL에 이런 워터마크성 스톡 에이전시 이름이 보이면 즉시 거른다(CC0여도 워터마크·미리보기 이미지인 경우가 있음).
REJECT_TERMS = ("shutterstock", "istock", "gettyimages", "alamy", "dreamstime", "depositphotos",
                "123rf", "watermarked", "stock-photo-preview")

# Wikimedia Commons에서 CC0/PD 파일을 찾는 insource 검색어(파일 문서의 라이선스 틀).
COMMONS_LICENSE_SOURCES = (
    ('insource:"Cc-zero"', "cc0"),
    ('insource:"PD-USGov"', "pd"),
    ('insource:"PD-self"', "pd"),
)


def license_ok(short: str) -> bool:
    """LicenseShortName이 CC0 또는 Public Domain 계열인지 확인한다(CC BY/SA 등은 제외)."""
    s = (short or "").strip().lower()
    return s.startswith("cc0") or s.startswith("public domain") or s.startswith("pd") or s.startswith("cc-pd")


def _strip_html(value: str) -> str:
    text = _html.unescape(re.sub(r"<[^>]+>", " ", value or ""))
    return re.sub(r"\s+", " ", text).strip()


def _clean_artist(value: str) -> str:
    """extmetadata.Artist(HTML 링크 포함)를 짧은 출처 문구로 정리한다."""
    raw = value or ""
    m = re.search(r"<a[^>]*>(.*?)</a>", raw, re.S)
    if m:
        inner = _strip_html(m.group(1))
        if inner:
            raw = inner
        else:
            href = re.search(r'href="([^"]+)"', raw)
            host = urllib.parse.urlparse(href.group(1).strip()).netloc.lower() if href else ""
            host = host[4:] if host.startswith("www.") else host
            raw = host.split(".")[0].capitalize() if host else ""
    else:
        raw = _strip_html(raw)
    raw = re.sub(r"\s+", " ", raw).strip()
    if not raw or "unknown author" in raw.lower() or raw.startswith("http"):
        return "Wikimedia Commons 기여자"
    if len(raw) > 60:
        raw = raw[:57].rstrip() + "…"
    return raw


def _get_json(url: str, timeout: int = 30) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _commons_query(params: dict, retries: int = 4, base_sleep: float = 3.0) -> dict | None:
    url = COMMONS_API + "?" + urllib.parse.urlencode(params)
    for attempt in range(retries):
        try:
            data = _get_json(url)
            if "error" in data:
                code = str(data["error"].get("code", ""))
                if "too-busy" in code or "ratelimit" in code:
                    time.sleep(base_sleep * (attempt + 1))
                    continue
                return None
            return data
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(base_sleep * (attempt + 1))
                continue
            return None
        except (urllib.error.URLError, TimeoutError, ValueError):
            time.sleep(base_sleep * (attempt + 1))
    return None


def _candidate_from_page(page: dict, width: int = 1600) -> dict | None:
    ii = (page.get("imageinfo") or [{}])[0]
    em = ii.get("extmetadata") or {}
    short = _strip_html((em.get("LicenseShortName") or {}).get("value", ""))
    if not license_ok(short):
        return None
    w, h = int(ii.get("width") or 0), int(ii.get("height") or 0)
    if w < 1200 or h < 500:
        return None
    mime = ii.get("mime") or ""
    if mime not in ("image/jpeg", "image/png"):
        return None
    thumb = ii.get("thumburl") or ii.get("url")
    if not thumb:
        return None
    artist = _clean_artist((em.get("Artist") or {}).get("value", ""))
    title_clean = (page.get("title") or "").replace("File:", "")
    if any(t in title_clean.lower() for t in REJECT_TERMS):
        return None
    return {
        "source": "Wikimedia Commons",
        "origin": "Wikimedia Commons",
        "title": title_clean,
        "file_title": page.get("title") or "",
        "page_url": ii.get("descriptionurl") or "",
        "file_url": ii.get("url") or "",
        "thumb_url": thumb,
        "width": w,
        "height": h,
        "mime": mime,
        "license_short": short,
        "license_url": _strip_html((em.get("LicenseUrl") or {}).get("value", "")),
        "artist": artist or "Wikimedia Commons 기여자",
    }


def search_commons(query: str, limit: int = 10, retries: int = 4) -> list[dict]:
    """Wikimedia Commons에서 CC0/PD 사진 후보를 검색한다(검색 순위 유지)."""
    out: list[dict] = []
    seen: set[str] = set()
    for license_filter, _kind in COMMONS_LICENSE_SOURCES:
        params = {
            "action": "query",
            "generator": "search",
            "gsrsearch": f"filetype:bitmap {query} {license_filter}",
            "gsrnamespace": "6",
            "gsrlimit": str(max(limit, 10)),
            "prop": "imageinfo",
            "iiprop": "url|size|mime|extmetadata",
            "iiurlwidth": "1600",
            "format": "json",
        }
        data = _commons_query(params, retries=retries)
        if not data:
            continue
        pages = (data.get("query") or {}).get("pages") or {}
        for page in sorted(pages.values(), key=lambda p: p.get("index", 0)):
            title = page.get("title") or ""
            if title in seen:
                continue
            cand = _candidate_from_page(page)
            if not cand:
                continue
            seen.add(title)
            out.append(cand)
        if len(out) >= limit:
            break
    return out[:limit]


def fetch_commons_file(file_title: str, retries: int = 4) -> dict | None:
    """특정 Commons 파일 제목('File:...')의 라이선스·URL을 확인해 후보로 돌려준다."""
    title = file_title if file_title.startswith("File:") else f"File:{file_title}"
    params = {
        "action": "query",
        "titles": title,
        "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata",
        "iiurlwidth": "1600",
        "format": "json",
    }
    data = _commons_query(params, retries=retries)
    if not data:
        return None
    pages = (data.get("query") or {}).get("pages") or {}
    for page in pages.values():
        if "missing" in page:
            continue
        return _candidate_from_page(page)
    return None


def search_openverse(query: str, limit: int = 8) -> list[dict]:
    """Openverse CC0/PDM 사진 후보. 익명 검색은 하루 10회 제한 → 실패하면 빈 목록."""
    params = {
        "q": query,
        "license": "cc0,pdm",
        "page_size": str(limit),
        "size": "large",
        "aspect_ratio": "wide",
    }
    try:
        data = _get_json(OPENVERSE_API + "?" + urllib.parse.urlencode(params), timeout=25)
    except Exception:  # noqa: BLE001 — 429 등은 조용히 건너뛴다
        return []
    out: list[dict] = []
    for r in data.get("results") or []:
        lic = str(r.get("license") or "").lower()
        if lic not in ("cc0", "pdm"):
            continue
        w, h = int((r.get("width") or 0)), int((r.get("height") or 0))
        if w < 1200 or h < 630:
            continue
        url = r.get("url")
        if not url:
            continue
        title = str(r.get("title") or "").strip()
        if any(t in (title + " " + url).lower() for t in REJECT_TERMS):
            continue
        page_url = r.get("foreign_landing_url") or ""
        ftype = str(r.get("filetype") or "jpg").lower()
        out.append({
            "source": "Openverse",
            "origin": str(r.get("source") or "Openverse")[:40],
            "title": title,
            "file_title": title or page_url,
            "page_url": page_url,
            "file_url": url,
            "thumb_url": r.get("thumbnail") or url,
            "width": w,
            "height": h,
            "mime": "image/png" if ftype == "png" else "image/jpeg",
            "license_short": "CC0" if lic == "cc0" else "Public Domain Mark",
            "license_url": r.get("license_url") or "",
            "artist": (str(r.get("creator") or "") or "Openverse 기여자")[:60],
        })
    return out


def search_stock(query: str, limit: int = 8, *, openverse: bool = True, commons: bool = True) -> list[dict]:
    """무료 스톡(CC0/PD) 통합 검색 — Openverse(집계형, 키 없음) + Wikimedia Commons(키 없음).

    소스별 실패(한도·타임아웃)는 조용히 건너뛰고, URL 기준 중복을 제거한 뒤 점수순으로 돌려준다.
    어느 후보도 자동 채택하지 않는다 — 호출자가 다운로드·품질·Gemini 비전 검수(topic_check=pass)를 거쳐야 한다.
    """
    cands: list[dict] = []
    if openverse:
        try:
            cands += search_openverse(query, limit=max(4, limit // 2))
        except Exception:  # noqa: BLE001 — 429/네트워크 실패는 건너뛴다
            pass
    if commons:
        try:
            cands += search_commons(query, limit=limit)
        except Exception:  # noqa: BLE001
            pass
    seen: set[str] = set()
    uniq: list[dict] = []
    for c in cands:
        key = c.get("page_url") or c.get("file_url") or c.get("title") or ""
        if not key or key in seen:
            continue
        seen.add(key)
        uniq.append(c)
    uniq.sort(key=score_candidate, reverse=True)
    return uniq[:limit]


def score_candidate(c: dict) -> float:
    """가로형·고해상도·JPEG를 선호하는 단순 점수(큰 후보가 크롭에 유리)."""
    w, h = int(c.get("width") or 0), int(c.get("height") or 0)
    ar = (w / h) if h else 0
    s = min(w, 4000) / 1000.0
    if 1.3 <= ar <= 2.1:
        s += 2.0
    elif 0.9 <= ar < 1.3 or 2.1 < ar <= 3.0:
        s += 1.0
    if c.get("mime") == "image/jpeg":
        s += 0.5
    if w < 1600:
        s -= 1.0
    return s


def find_photo(queries: list[str], *, limit_per_query: int = 8, allow_openverse: bool = False,
               min_score: float = 1.0) -> tuple[dict | None, list[dict]]:
    """쿼리 목록을 순서대로 검색해 가장 적합한 CC0/PD 후보 하나를 고른다.

    돌려주는 값: (선택한 후보 또는 None, 검색된 전체 후보 목록)
    """
    all_candidates: list[dict] = []
    for q in queries:
        cands = search_commons(q, limit=limit_per_query)
        if allow_openverse:
            cands += search_openverse(q, limit=4)
        all_candidates.extend(cands)
        good = [c for c in cands if score_candidate(c) >= min_score]
        if good:
            good.sort(key=score_candidate, reverse=True)
            return good[0], all_candidates
    good = [c for c in all_candidates if score_candidate(c) >= min_score]
    if good:
        good.sort(key=score_candidate, reverse=True)
        return good[0], all_candidates
    return None, all_candidates


def download_bytes(url: str, timeout: int = 45) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def credit_text(candidate: dict) -> str:
    """캡션·매니페스트에 넣을 짧은 출처 문구."""
    return f"사진: {candidate.get('artist', '')} / {candidate.get('source', '')} ({candidate.get('license_short', '')})"
