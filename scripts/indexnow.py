#!/usr/bin/env python3
"""생활콕 IndexNow 자동 색인 핑.

새 글·갱신된 허브 URL을 IndexNow(Bing·Naver·Seznam·Yandex 등)로 알린다.
- 키는 data/indexnow.json(공개 소유권 확인 키, 비밀값 아님)에 둔다.
- 소유권 확인 파일은 빌드가 사이트 루트 `/{key}.txt`로 복사한다(build.py).
- 전송 실패·타임아웃은 예외를 삼키고 결과 dict로만 돌려준다(파이프라인 비중단).

CLI:
    python3 scripts/indexnow.py --urls https://koktip.com/a/ https://koktip.com/b/
    python3 scripts/indexnow.py --report data/daily_reports/2026-12-25.json
    python3 scripts/indexnow.py --report data/daily_reports/2026-12-25.json --force
"""
from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KEY_REL = Path("data") / "indexnow.json"
DEFAULT_ENDPOINT = "https://api.indexnow.org/indexnow"
MAX_URLS = 10_000


def load_config(root: Path = ROOT) -> dict:
    """data/indexnow.json 설정을 읽는다(없으면 빈 dict)."""
    p = Path(root) / KEY_REL
    try:
        cfg = json.loads(p.read_text(encoding="utf-8"))
        return cfg if isinstance(cfg, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def key_location(key: str, cfg: dict | None = None) -> str:
    cfg = cfg or {}
    loc = str(cfg.get("key_location") or "").strip()
    if loc:
        return loc
    base = str(cfg.get("base_url") or "https://koktip.com").rstrip("/")
    return f"{base}/{key}.txt"


def build_key_file_text(key: str) -> str:
    """소유권 확인 파일 `/{key}.txt`의 내용(키 문자열 한 줄)."""
    return key.strip() + "\n"


def urls_for_articles(articles: list[dict], base_url: str = "https://koktip.com") -> list[str]:
    """발행 성공 글 목록(articles)에서 새 글 + 갱신된 섹션 허브 + 홈 URL을 만든다."""
    base = base_url.rstrip("/")
    urls: list[str] = [f"{base}/"]
    hubs: set[str] = set()
    for a in articles or []:
        if not a.get("ok") or not a.get("slug") or not a.get("section"):
            continue
        section = str(a["section"]).strip("/")
        slug = str(a["slug"]).strip("/")
        if section not in hubs:
            hubs.add(section)
            urls.append(f"{base}/{section}/")
        urls.append(f"{base}/{section}/{slug}/")
    return urls


def _dedupe(urls: list[str], host: str) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    host_l = host.lower().removeprefix("www.")
    for u in urls or []:
        u = str(u).strip()
        if not u or not u.startswith(("http://", "https://")):
            continue
        try:
            h = urllib.parse.urlparse(u).hostname or ""
        except Exception:  # noqa: BLE001, S112
            continue
        if h.lower().removeprefix("www.") != host_l:
            continue
        if u in seen:
            continue
        seen.add(u)
        out.append(u)
        if len(out) >= MAX_URLS:
            break
    return out


def submit(urls: list[str], *, root: Path = ROOT, timeout: int = 15, opener=None) -> dict:
    """IndexNow API로 URL 목록을 1회 전송. 절대 예외를 던지지 않는다."""
    cfg = load_config(root)
    key = str(os.environ.get("INDEXNOW_KEY") or cfg.get("key") or "").strip()
    host = str(cfg.get("host") or "koktip.com").strip()
    endpoint = str(os.environ.get("INDEXNOW_ENDPOINT") or cfg.get("endpoint") or DEFAULT_ENDPOINT).strip()
    result: dict = {"ok": False, "status": None, "sent": 0, "urls": [], "error": ""}
    if not key:
        result["error"] = "indexnow key missing"
        return result
    url_list = _dedupe(urls, host)
    result["urls"] = url_list
    if not url_list:
        result["error"] = "no urls"
        return result

    payload = {
        "host": host,
        "key": key,
        "keyLocation": key_location(key, cfg),
        "urlList": url_list,
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        endpoint, data=data, method="POST",
        headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": "koktip-indexnow/1.0"},
    )
    do = opener or urllib.request.urlopen
    try:
        with do(req, timeout=timeout) as r:
            status = int(getattr(r, "status", None) or r.getcode())
            body = r.read().decode("utf-8", "replace")[:300]
        result["status"] = status
        result["sent"] = len(url_list)
        result["ok"] = status in (200, 202)
        if not result["ok"]:
            result["error"] = f"HTTP {status}: {body}"
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", "replace")[:300]
        except Exception:  # noqa: BLE001
            body = ""
        result["status"] = int(e.code)
        result["sent"] = len(url_list)
        result["error"] = f"HTTP {e.code}: {body}"
    except Exception as e:  # noqa: BLE001 — 네트워크 오류로 파이프라인을 멈추지 않는다
        result["error"] = f"{type(e).__name__}: {e}"
    return result


def urls_from_report(report: dict, base_url: str = "https://koktip.com") -> list[str]:
    """daily_pipeline 리포트에서 핑할 URL을 뽑는다(articles 우선, 없으면 reported urls)."""
    arts = [a for a in (report.get("articles") or []) if a.get("ok")]
    urls = urls_for_articles(arts, base_url)
    if len(urls) <= 1:
        # 섹션을 알 수 없는 경우 리포트가 남긴 urls를 그대로 쓴다.
        urls = list((report.get("indexnow") or {}).get("urls") or urls)
    return urls


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="생활콕 IndexNow 색인 핑")
    ap.add_argument("--urls", nargs="*", default=None, help="핑할 URL 목록")
    ap.add_argument("--report", default=None, help="daily_pipeline 리포트 JSON 경로")
    ap.add_argument("--force", action="store_true", help="리포트에 이미 성공 기록이 있어도 다시 전송")
    ap.add_argument("--dry-run", action="store_true", help="전송하지 않고 payload URL만 출력")
    args = ap.parse_args(argv)

    urls: list[str] = []
    report: dict | None = None
    if args.report:
        rp = Path(args.report)
        if not rp.is_absolute():
            rp = ROOT / rp
        try:
            report = json.loads(rp.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            print(f"[indexnow] 리포트를 읽지 못했습니다: {type(e).__name__}: {e}")
            return 0
        if (report.get("indexnow") or {}).get("ok") is True and not args.force:
            print("[indexnow] 이미 전송 성공 기록이 있어 건너뜁니다 (--force로 재전송)")
            return 0
        urls.extend(urls_from_report(report))
    if args.urls:
        urls.extend(args.urls)

    if args.dry_run:
        print(json.dumps({"dry_run": True, "urls": _dedupe(urls, load_config().get("host") or "koktip.com")},
                         ensure_ascii=False))
        return 0

    res = submit(urls)
    if report is not None and res.get("ok") and isinstance(report, dict):
        # 성공 결과를 리포트에 남긴다(실패해도 파이프라인 종료 코드는 0).
        report["indexnow"] = {**(report.get("indexnow") or {}), **res}
        try:
            rp = Path(args.report)
            if not rp.is_absolute():
                rp = ROOT / rp
            rp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except Exception:  # noqa: BLE001, S110
            pass
    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
