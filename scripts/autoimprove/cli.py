# [SECTOR: autoimprove/cli] 명령줄 — run-once(타이머 1틱) · run-item(수동 끝까지) · status · list.
from __future__ import annotations

import argparse
import json

from . import config, store
from .loop import Deps, build_queue, run_item_to_graduation, run_once


def _deps(args) -> Deps:
    return Deps(repo_root=getattr(args, "repo", None), state_dir=getattr(args, "state_dir", None),
                push=(False if getattr(args, "no_push", False) else None),
                pull=(False if getattr(args, "no_pull", False) else None))


def cmd_run_once(args) -> int:
    deps = _deps(args)
    res = run_once(deps, sector=args.sector or None, item_id=args.id or None, pull=not args.no_pull)
    print("AUTOIMPROVE " + json.dumps(res, ensure_ascii=False))
    return 0


def cmd_run_item(args) -> int:
    deps = _deps(args)
    res = run_item_to_graduation(deps, args.sector, args.id, max_iters=args.max_iters)
    print("AUTOIMPROVE " + json.dumps(res, ensure_ascii=False))
    return 0 if res.get("action") == "done" else 1


def cmd_status(args) -> int:
    deps = _deps(args)
    state = store.load_state(deps.state_dir)
    items = []
    for key, e in sorted((state.get("items") or {}).items()):
        items.append({
            "key": key, "status": e.get("status"), "turn": e.get("turn"),
            "baseline_score": e.get("baseline_score"), "best_score": e.get("best_score"),
            "best_turn": e.get("best_turn"), "graduated_at": e.get("graduated_at"),
            "template_path": e.get("template_path"), "last_error": e.get("last_error"),
        })
    out = {"state_dir": str(deps.state_dir), "repo": str(deps.repo_root),
           "providers": deps.available, "pending_push": state.get("pending_push"), "items": items}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


def cmd_list(args) -> int:
    deps = _deps(args)
    state = store.load_state(deps.state_dir)
    order = build_queue(deps.repo_root, state)
    rows = []
    for key in order:
        e = state["items"].get(key) or {}
        rows.append({"key": key, "status": e.get("status"), "turn": e.get("turn"),
                     "best_score": e.get("best_score")})
    print(json.dumps({"order": rows}, ensure_ascii=False, indent=1))
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python3 -m autoimprove",
                                 description="생활콕 3종 자가 개선 & 황금 포맷 루프")
    ap.add_argument("--repo", default="", help="저장소 루트(기본 AUTOIMPROVER_REPO 또는 패키지 상위)")
    ap.add_argument("--state-dir", default="", help="상태 폴더(기본 AUTOIMPROVER_STATE_DIR)")
    ap.add_argument("--no-push", action="store_true", help="커밋·푸시 생략(로컬 시험)")
    ap.add_argument("--no-pull", action="store_true", help="원격 pull 생략")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run-once", help="타이머 1틱: 항목 1개 1턴 순차 처리")
    r.add_argument("--sector", default="", choices=["", *config.SECTORS])
    r.add_argument("--id", default="")
    r.set_defaults(func=cmd_run_once)

    ri = sub.add_parser("run-item", help="한 항목을 졸업까지 연속 실행(수동 검증용)")
    ri.add_argument("--sector", required=True, choices=list(config.SECTORS))
    ri.add_argument("--id", required=True)
    ri.add_argument("--max-iters", type=int, default=12)
    ri.set_defaults(func=cmd_run_item)

    st = sub.add_parser("status", help="항목별 점수·졸업 상태")
    st.set_defaults(func=cmd_status)

    ls = sub.add_parser("list", help="대기 큐 순서")
    ls.set_defaults(func=cmd_list)
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
