#!/usr/bin/env python3
"""수집기 공통 유틸 — 표준 라이브러리만 사용(urllib, xml.etree, html.parser).

- 비밀값 마스킹: 오류 메시지·저장 데이터에 키가 남지 않도록 sanitize()를 거친다.
- 결과는 data/collected/YYYY-MM-DD.json에 기록한다.
"""
from __future__ import annotations

import gzip
import html as HTML
import http.cookiejar
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COLLECTED_DIR = ROOT / "data" / "collected"
KST = timezone(timedelta(hours=9))
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)

_SECRET_VALUES: set[str] = set()


def now_kst() -> datetime:
    return datetime.now(KST)


def register_secret(value: str | None) -> None:
    """마스킹 대상 값으로 등록한다(값 자체는 어디에도 출력하지 않는다)."""
    v = (value or "").strip()
    if len(v) >= 4:
        _SECRET_VALUES.add(v)
        # URL 인코딩 변형도 함께 마스킹
        _SECRET_VALUES.add(urllib.parse.quote(v, safe=""))
        _SECRET_VALUES.add(urllib.parse.quote_plus(v))


def sanitize(text) -> str:
    s = str(text or "")
    for v in sorted(_SECRET_VALUES, key=len, reverse=True):
        if v:
            s = s.replace(v, "[secret]")
    # 쿼리스트링의 키류 파라미터도 한 번 더 가린다.
    s = re.sub(r"((?:serviceKey|auth|crtfc_key|key)=)[^&\s'\"]+", r"\1[secret]", s, flags=re.I)
    return s


def get_env_key(name: str) -> str:
    val = (os.environ.get(name) or "").strip()
    if val:
        register_secret(val)
    return val


def fetch(
    url: str,
    *,
    method: str = "GET",
    headers: dict | None = None,
    params: dict | None = None,
    data: bytes | None = None,
    timeout: int = 20,
    retries: int = 1,
) -> dict:
    """HTTP 요청. 반환: {ok, status, body(bytes), text, content_type, error, url}."""
    full = url
    if params:
        qs = urllib.parse.urlencode(params, safe="")
        full = url + ("&" if "?" in url else "?") + qs
    h = {
        "User-Agent": UA,
        "Accept-Language": "ko-KR,ko;q=0.9",
        "Accept-Encoding": "gzip",
    }
    if headers:
        h.update(headers)
    last_err = ""
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(full, data=data, headers=h, method=method)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
                    try:
                        raw = gzip.decompress(raw)
                    except Exception:
                        pass
                return {
                    "ok": True,
                    "status": r.status,
                    "body": raw,
                    "text": raw.decode("utf-8", "replace"),
                    "content_type": r.headers.get("Content-Type", ""),
                    "error": "",
                    "url": sanitize(full),
                }
        except urllib.error.HTTPError as e:
            raw = b""
            try:
                raw = e.read()
            except Exception:
                pass
            return {
                "ok": False,
                "status": e.code,
                "body": raw,
                "text": raw.decode("utf-8", "replace"),
                "content_type": e.headers.get("Content-Type", "") if e.headers else "",
                "error": sanitize(f"HTTP {e.code}: {raw.decode('utf-8', 'replace')[:200]}"),
                "url": sanitize(full),
            }
        except Exception as e:  # URLError, timeout, ssl ...
            last_err = f"{type(e).__name__}: {sanitize(str(e))[:200]}"
            if attempt < retries:
                time.sleep(1.5)
    return {
        "ok": False,
        "status": None,
        "body": b"",
        "text": "",
        "content_type": "",
        "error": last_err,
        "url": sanitize(full),
    }


def fetch_cookie(url: str, *, timeout: int = 25, retries: int = 1) -> dict:
    """쿠키 항아리를 유지하는 GET — 국토교통부처럼 첫 요청에 쿠키를 심고 같은 주소로
    307 자기리다이렉트하는 사이트용. 반환 형식은 fetch()와 같다.
    """
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    h = {"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9", "Accept-Encoding": "gzip"}
    last_err = ""
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=h, method="GET")
            with opener.open(req, timeout=timeout) as r:
                raw = r.read()
                if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
                    try:
                        raw = gzip.decompress(raw)
                    except Exception:
                        pass
                return {
                    "ok": True, "status": r.status, "body": raw,
                    "text": raw.decode("utf-8", "replace"),
                    "content_type": r.headers.get("Content-Type", ""),
                    "error": "", "url": sanitize(url),
                }
        except urllib.error.HTTPError as e:
            return {
                "ok": False, "status": e.code, "body": b"", "text": "",
                "content_type": e.headers.get("Content-Type", "") if e.headers else "",
                "error": sanitize(f"HTTP {e.code}"), "url": sanitize(url),
            }
        except Exception as e:  # noqa: BLE001
            last_err = f"{type(e).__name__}: {sanitize(str(e))[:200]}"
            if attempt < retries:
                time.sleep(1.5)
    return {"ok": False, "status": None, "body": b"", "text": "", "content_type": "",
            "error": last_err, "url": sanitize(url)}


def normalize_date(value) -> str:
    """RSS pubDate(RFC822)·dc:date·한국식 표기·압축 표기를 YYYY-MM-DD로 정규화한다."""
    s = str(value or "").strip()
    if not s:
        return ""
    if re.match(r"^[A-Za-z]{3},", s) or re.search(r"\d{1,2}\s+[A-Za-z]{3}\s+20\d{2}", s):
        try:
            return parsedate_to_datetime(s).astimezone(KST).strftime("%Y-%m-%d")
        except Exception:
            pass
    # 행안부 등 한국어 요일·월 표기: '목, 24 12월 2026 18:00:00 KST'
    m = re.match(r"^\S+,\s*(\d{1,2})\s+(\d{1,2})월\s+(20\d{2})", s)
    if m:
        return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    m = re.search(r"(20\d{2})[-/.]\s?(\d{1,2})[-/.]\s?(\d{1,2})", s)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.match(r"\s*(20\d{2})(\d{2})(\d{2})", s)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return ""


def clean_text(s: str | None) -> str:
    if not s:
        return ""
    t = re.sub(r"<[^>]+>", " ", str(s))
    t = HTML.unescape(t)
    return re.sub(r"\s+", " ", t).strip()


def clip(s: str | None, n: int = 200) -> str:
    t = clean_text(s)
    return t if len(t) <= n else t[: n - 1] + "…"


def parse_json(res: dict):
    try:
        return json.loads(res.get("text") or "")
    except Exception:
        return None


def today_tag() -> str:
    return now_kst().strftime("%Y-%m-%d")


def save_collected(payload: dict, tag: str | None = None) -> Path:
    COLLECTED_DIR.mkdir(parents=True, exist_ok=True)
    p = COLLECTED_DIR / f"{tag or today_tag()}.json"
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return p


def load_latest_collected() -> dict | None:
    if not COLLECTED_DIR.is_dir():
        return None
    files = sorted(COLLECTED_DIR.glob("*.json"))
    if not files:
        return None
    try:
        return json.loads(files[-1].read_text(encoding="utf-8"))
    except Exception:
        return None
