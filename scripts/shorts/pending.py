#!/usr/bin/env python3
"""생콕 쇼츠 미처리 글 확인 — 서드파티 패키지 0 · 네트워크 호출 0 (Actions 빠른 건너뛰기용).

`pipeline.py --check-only` 와 같은 선택 로직(`posts.collect_pending`)을 쓰지만
Pillow·numpy 등 무거운 의존성을 import 하지 않아 pip install 전에도 바로 돌 수 있다.

사용:
  python scripts/shorts/pending.py --pending-days 7 --retry --count 6
출력:
  SHORTS_PENDING {"dates": [...], "pending": N, "plans": [...]}
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_THIS = Path(__file__).resolve().parent
for _p in (_THIS, _THIS.parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from shorts import config, posts, state as shorts_state  # noqa: E402


def pending_summary(root: str | Path | None = None, *, date: str | None = None, count: int = 1,
                    pending_days: int = 0, retry: bool = False, force: bool = False,
                    slug: str | None = None, slugs: list[str] | None = None) -> dict:
    root = Path(root or config.ROOT)
    dates = (posts.pending_dates(date, int(pending_days)) if pending_days else [date or posts.today_kst()])
    dates = dates or [date or posts.today_kst()]
    state = shorts_state.load_state(root / "data" / "shorts" / "state.json")
    plans = posts.collect_pending(root, dates, count, state, force=force, retry=retry, slug=slug, slugs=slugs)
    return {"dates": dates, "pending": len(plans),
            "plans": [{"date": p["date"], "section": p["section"], "slug": p["slug"], "title": p["title"]}
                      for p in plans]}


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="생콕 쇼츠 미처리 글 확인(빠른 건너뛰기)")
    ap.add_argument("--date", default="", help="대상 날짜 YYYY-MM-DD (기본: 오늘 KST)")
    ap.add_argument("--count", type=int, default=1)
    ap.add_argument("--pending-days", type=int, default=0)
    ap.add_argument("--retry", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="(무시) pipeline.py 와 같은 인자로 호출할 수 있게 받기만 한다")
    ap.add_argument("--slug", default="")
    ap.add_argument("--slugs", default="")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    out = pending_summary(date=args.date or None, count=args.count, pending_days=args.pending_days,
                          retry=args.retry, force=args.force, slug=args.slug or None,
                          slugs=[s.strip() for s in args.slugs.split(",") if s.strip()] or None)
    print("SHORTS_PENDING " + json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
