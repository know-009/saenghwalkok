#!/usr/bin/env python3
"""생활콕 수집 파이프라인 실행기 — 무료 API 3종 + 무키 소스.

사용법:
    DATA_GO_KR_API_KEY="$DATA_GO_KR_API_KEY" DART_API_KEY="$DART_API_KEY" FINLIFE_API_KEY="$FINLIFE_API_KEY" \
        python3 scripts/collectors/run_all.py

- 키 값은 환경변수로만 읽고 출력·파일에 쓰지 않는다(common.sanitize).
- 결과: data/collected/YYYY-MM-DD.json
- API 3종 중 하나가 실패해도 나머지는 계속 수집하고 상태를 정확히 남긴다.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from collectors import finlife, gov24, keyless, opendart  # noqa: E402
from collectors.common import now_kst, save_collected  # noqa: E402


def run(only: list[str] | None = None) -> dict:
    started = now_kst()
    sources: dict = {}
    want = set(only) if only else None

    def add(name: str, fn):
        if want and name not in want:
            return
        try:
            sources[name] = fn()
        except Exception as e:  # 수집기 하나의 예외가 전체를 멈추지 않게 한다.
            sources[name] = {"status": "error", "error": f"{type(e).__name__}: {e}"}

    add("finlife", finlife.collect)
    add("gov24", gov24.collect)
    add("opendart", opendart.collect)
    add("mohw_press", lambda: keyless.collect_mohw("press"))
    add("mohw_notice", lambda: keyless.collect_mohw("notice"))
    add("korea_press", lambda: keyless.collect_korea("press"))
    add("korea_policy", lambda: keyless.collect_korea("policy"))
    add("ipo38", keyless.collect_ipo38)
    add("google_trends", keyless.collect_google_trends)
    add("daum_trend", keyless.collect_daum_trends)

    def brief(v: dict) -> dict:
        if "status" not in v:
            return {"status": "ok"}
        info = {"status": v.get("status")}
        for k in ("http", "count", "raw_count", "total_count", "fetched_count", "matched_count", "error"):
            if k in v and v.get(k) not in (None, "", 0):
                info[k] = v[k]
        if "deposit" in v:
            info["deposit_status"] = v["deposit"].get("status")
            info["deposit_count"] = v["deposit"].get("count", 0)
            info["saving_status"] = v["saving"].get("status")
            info["saving_count"] = v["saving"].get("count", 0)
        if "major" in v:
            info["major_total"] = v["major"].get("total_count", 0)
            info["offering_total"] = v["offering"].get("total_count", 0)
            info["ipo_matched"] = v["offering"].get("matched_ipo_count", 0)
        return info

    payload = {
        "collected_at": started.isoformat(timespec="seconds"),
        "date": started.strftime("%Y-%m-%d"),
        "sources": sources,
        "summary": {k: brief(v) for k, v in sources.items()},
    }
    return payload


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="생활콕 수집 파이프라인")
    ap.add_argument("--only", default="", help="쉼표로 구분한 소스 이름만 실행")
    ap.add_argument("--no-save", action="store_true")
    args = ap.parse_args(argv)
    only = [x.strip() for x in args.only.split(",") if x.strip()] or None
    payload = run(only)
    if not args.no_save:
        p = save_collected(payload)
        print(f"[collectors] saved {p.relative_to(SCRIPTS_DIR.parent)} ({p.stat().st_size} bytes)")
    else:
        print("[collectors] --no-save")
    import json
    print(json.dumps(payload["summary"], ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
