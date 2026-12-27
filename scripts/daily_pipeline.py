#!/usr/bin/env python3
"""생활콕 3단계 — 피클 없이 GitHub Actions에서 매일 무인 자동 발행.

한 번 실행하면:
  1) 수집: 무키 소스 + 무료 API 3종(data.go.kr·OpenDART·FINLIFE) → data/collected/YYYY-MM-DD.json
  2) 후보: scripts/sectors/* 가 수집 결과로 plan 후보 생성 (지원금·금리·공모주·정책·복지부·DART·운세)
  3) 중복 제거: 기발행 슬러그·주제 지문(data/daily_state.json)·오늘 실패분 제외 (멱등)
  4) 하루 2~3편 균형 선택 → plan 저장 → writers/generate.py(2단계 LLM + attach_media)
  5) validate_post.py 통과한 글만 반영, 실패한 초안은 글·이미지·매니페스트를 되돌림
  6) build.py --full → pytest → check_layout.py 검증
  7) 통과하면 상태·리포트 저장. 0편이어도 사이트를 건드리지 않고 안전 종료(exit 0).

비밀값은 환경변수로만 읽고 출력·파일·커밋에 남기지 않는다(collectors.common.sanitize).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
if str(SCRIPTS_DIR / "writers") not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR / "writers"))

import validate_post  # noqa: E402
import sectors  # noqa: E402
import indexnow  # noqa: E402
from sectors.common import add_days  # noqa: E402
from writers import generate  # noqa: E402
from media import manifest as media_manifest  # noqa: E402
from media import pipeline as media_pipeline  # noqa: E402

KST = timezone(timedelta(hours=9))
STATE_REL = Path("data") / "daily_state.json"
REPORT_REL = Path("data") / "daily_reports"
# 반려된 초안 보관소 — 라이브 발행 경로(content/) 밖이라 build.py·배포 대상에 들어가지 않는다.
DRAFTS_REJECTED_REL = Path("drafts") / "rejected"
# 목표 편수(count) 밖 예비 후보로 추가 시도할 수 있는 상한(무한 루프·과도한 LLM 비용 방지).
FALLBACK_EXTRA_ATTEMPTS = 3
# count=2~3 요청 시에는 최소 2편(MIN_PUBLISHED_TARGET)을 보장하기 위해
# 예비 후보를 후보 소진 또는 이 하루 상한까지 이어서 시도한다.
# (예전 count+3 상한은 예: count=3→6회에서 예비 후보가 남아 있어도 일찍 멈췄다.)
MAX_DAILY_ATTEMPTS = 12
MIN_PUBLISHED_TARGET = 2


def now_kst() -> datetime:
    return datetime.now(KST)


def today_kst() -> str:
    return now_kst().strftime("%Y-%m-%d")


# ---------------------------------------------------------------------------
# 상태·수집 데이터
# ---------------------------------------------------------------------------

def default_state() -> dict:
    return {"version": 1, "updated_at": "", "published": {}, "topic_keys": {}, "failures": {}}


def load_state(root: Path = ROOT) -> dict:
    p = Path(root) / STATE_REL
    if p.is_file():
        try:
            st = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(st, dict):
                for k, v in default_state().items():
                    st.setdefault(k, v)
                return st
        except Exception:
            pass
    return default_state()


def save_state(root: Path, state: dict) -> Path:
    state["updated_at"] = now_kst().isoformat(timespec="seconds")
    p = Path(root) / STATE_REL
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return p


def load_collected(root: Path, today: str) -> dict | None:
    d = Path(root) / "data" / "collected"
    p = d / f"{today}.json"
    if p.is_file():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return None
    if d.is_dir():
        files = sorted(d.glob("*.json"))
        for f in reversed(files):
            try:
                return json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
    return None


def save_collected(root: Path, payload: dict, today: str) -> Path:
    p = Path(root) / "data" / "collected" / f"{today}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return p


def do_collect() -> dict:
    """수집기 전체 실행. 반환 payload의 오류는 sanitize된 상태만 담긴다."""
    from collectors import run_all
    return run_all.run()


# ---------------------------------------------------------------------------
# 후보 필터·선택
# ---------------------------------------------------------------------------

def filter_candidates(candidates: list[dict], state: dict, root: Path, today: str,
                      force: bool = False) -> tuple[list[dict], list[dict]]:
    keep: list[dict] = []
    skipped: list[dict] = []
    published = state.get("published") or {}
    topic_keys = state.get("topic_keys") or {}
    failures = state.get("failures") or {}
    for c in candidates:
        plan = c.get("plan") or {}
        slug, section = plan.get("slug", ""), plan.get("section", "")
        reason = ""
        if not slug or not section:
            reason = "invalid_plan"
        elif (Path(root) / "content" / section / f"{slug}.md").exists():
            reason = "slug_exists"
        elif slug in published:
            reason = "already_published_state"
        elif c.get("topic_key") and c["topic_key"] in topic_keys:
            reason = "topic_duplicate"
        elif c.get("duplicate_of"):
            # 예·적금처럼 날짜 기반 키로 이미 발행된 글과 데이터 지문이 같을 때(금리 판도 무변동)
            reason = "topic_duplicate"
        elif slug in failures and (failures[slug].get("date") == today) and not force:
            reason = "failed_today"
        if reason:
            skipped.append({"slug": slug, "section": section, "reason": reason,
                            "topic_key": c.get("topic_key")})
        else:
            keep.append(c)
    return keep, skipped


def select_daily(candidates: list[dict], count: int, today: str, *,
                 pinned_buckets: tuple[str, ...] = ("trend",)) -> list[dict]:
    """섹터 버킷을 날짜에 따라 돌려 가며 한 라운드에 하나씩 고른다(하루 2~3편 균형).

    검색 유입용 트렌드/생활이슈 글(trend)은 매일 빠지지 않게 1석을 먼저 확보한 뒤,
    나머지 칸은 날짜에 따라 회전하는 버킷 순서로 채운다.
    """
    if count <= 0 or not candidates:
        return []
    by_bucket: dict[str, list[dict]] = {}
    for c in candidates:
        by_bucket.setdefault(c.get("bucket", "trend"), []).append(c)
    for b in by_bucket:
        by_bucket[b].sort(key=lambda c: (-float(c.get("priority", 0)), c["plan"]["slug"]))
    order = list(sectors.BUCKET_ORDER) + [b for b in by_bucket if b not in sectors.BUCKET_ORDER]
    try:
        rot = date.fromisoformat(today).toordinal() % len(sectors.BUCKET_ORDER)
    except Exception:
        rot = 0
    order = order[rot:] + order[:rot]
    selected: list[dict] = []
    # 매일 트렌드/검색이슈 글 최소 1편 확보(하루 2편 이상일 때). 나머지 칸은 다른 버킷부터
    # 돌아가게 하고, 고정 버킷은 순서 맨 뒤로 보내 같은 버킷이 연달아 뽑히지 않게 한다.
    pinned_used: set[str] = set()
    if count >= 2:
        for b in pinned_buckets:
            if by_bucket.get(b) and len(selected) < count:
                selected.append(by_bucket[b].pop(0))
                pinned_used.add(b)
    if pinned_used:
        order = [b for b in order if b not in pinned_used] + [b for b in order if b in pinned_used]
    while len(selected) < count:
        progressed = False
        for b in order:
            if by_bucket.get(b):
                selected.append(by_bucket[b].pop(0))
                progressed = True
                if len(selected) >= count:
                    break
        if not progressed:
            break
    return selected


# ---------------------------------------------------------------------------
# 실패 글 정리(되돌리기)
# ---------------------------------------------------------------------------

def _resolve_rejected_draft_source(root: Path, section: str, slug: str, today: str, plan: dict,
                                   draft_path: Path | str | None = None) -> Path | None:
    """반려 초안 마크다운의 원본을 찾는다(라이브 content/ 우선, 다음 생성기 스테이징)."""
    root = Path(root)
    candidates: list[Path] = []
    if draft_path:
        p = Path(draft_path)
        candidates.append(p if p.is_absolute() else root / p)
    candidates.append(root / "content" / section / f"{slug}.md")
    for d in (today, str(plan.get("date") or "")):
        if d:
            candidates.append(root / "scripts" / "writers" / "drafts" / d / f"{slug}.rejected.md")
    for p in candidates:
        try:
            if p.is_file():
                return p
        except OSError:
            continue
    return None


def archive_rejected_draft(root: Path, section: str, slug: str, today: str, plan: dict,
                           errors: list[str] | None = None, *, bucket: str | None = None,
                           topic_key: str | None = None, attempt: int | None = None,
                           fallback: bool = False, draft_path: Path | str | None = None,
                           error: str = "") -> dict:
    """반려된 초안을 라이브(content/) 밖 `drafts/rejected/{today}/`에 보존한다.

    - `{slug}.md`: 반려된 마크다운 초안(있을 때) — content/의 미검증 초안 또는 생성기 스테이징.
    - `{slug}.meta.json`: plan JSON + 반려 사유·검증 오류 메타데이터.
    build.py는 content/만 읽으므로 이 파일들은 라이브 사이트(public/)에 절대 노출되지 않는다.
    애드센스 승인 후 사람이나 AI가 다듬어 재발행(유입 늘리기)할 예비 원고로 남긴다.
    """
    root = Path(root)
    slug = Path(str(slug or "")).name
    errors = [str(e) for e in (errors or [])]
    dest_dir = root / DRAFTS_REJECTED_REL / str(today)
    dest_dir.mkdir(parents=True, exist_ok=True)
    md_dest = dest_dir / f"{slug}.md"

    src = _resolve_rejected_draft_source(root, section, slug, today, plan, draft_path=draft_path)
    if src is not None:
        try:
            text = src.read_text(encoding="utf-8")
        except OSError:
            text = None
        if text is not None:
            md_dest.write_text(text, encoding="utf-8")
            # 생성기가 남긴 스테이징 초안은 정식 보관 위치로 옮겼으니 정리한다.
            if src != md_dest and "writers" in src.parts and "drafts" in src.parts:
                try:
                    src.unlink()
                except OSError:
                    pass

    has_draft = md_dest.is_file()
    meta = {
        "status": "rejected",
        "slug": slug,
        "section": section,
        "bucket": bucket,
        "topic_key": topic_key,
        "date": str(today),
        "rejected_at": now_kst().isoformat(timespec="seconds"),
        "attempt": attempt,
        "fallback": bool(fallback),
        "title": (plan or {}).get("title", ""),
        "reason": (errors[0] if errors else str(error or ""))[:300],
        "errors": errors[:20],
        "error": str(error or "")[:400],
        "has_draft": has_draft,
        "draft_file": f"drafts/rejected/{today}/{slug}.md" if has_draft else "",
        "usage": "미발행 반려 초안 — 애드센스 승인 후 재검토·보강해 추가 발행용. content/로 옮기기 전 validate_post 재검증 필수.",
        "plan": plan or {},
    }
    meta_path = dest_dir / f"{slug}.meta.json"
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "slug": slug, "section": section, "has_draft": has_draft,
        "md": f"drafts/rejected/{today}/{slug}.md" if has_draft else "",
        "meta": f"drafts/rejected/{today}/{slug}.meta.json",
    }


def cleanup_post_artifacts(root: Path, section: str, slug: str) -> None:
    """검증에 실패한 초안이 남긴 글 파일·이미지·매니페스트 항목을 되돌린다."""
    root = Path(root)
    md = root / "content" / section / f"{slug}.md"
    if md.exists():
        try:
            md.unlink()
        except OSError:
            pass
    img_dir = root / "assets" / "images" / "posts" / slug
    if img_dir.is_dir():
        shutil.rmtree(img_dir, ignore_errors=True)
    mf_path = root / media_pipeline.mf.MANIFEST_REL if hasattr(media_pipeline.mf, "MANIFEST_REL") else (
        root / "assets" / "images" / "posts" / "manifest.json")
    if mf_path.is_file():
        try:
            data = json.loads(mf_path.read_text(encoding="utf-8"))
            prefix = f"/assets/images/posts/{slug}/"
            images = data.get("images") or {}
            for url in [u for u in images if u.startswith(prefix)]:
                images.pop(url, None)
            posts = data.get("posts") or {}
            posts.pop(slug, None)
            data["images"] = images
            data["posts"] = posts
            mf_path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        except Exception:
            pass


def _post_mix_summary(root: Path, slug: str) -> dict:
    """발행된 글의 이미지 혼합 구성(실사·AI 화풍·도표)을 리포트용으로 읽는다."""
    try:
        manifest = media_manifest.load_manifest(root)
        meta = (manifest.get("posts") or {}).get(slug) or {}
        return dict(meta.get("mix") or {})
    except Exception:  # noqa: BLE001 — 리포트 부가 정보는 실패해도 발행에 영향 없다
        return {}


def _save_run_record(root: Path, record: dict) -> Path | None:
    try:
        runs = Path(root) / "scripts" / "writers" / "runs"
        runs.mkdir(parents=True, exist_ok=True)
        ts = now_kst().strftime("%Y%m%d-%H%M%S")
        p = runs / f"{ts}-{record.get('slug', 'unknown')}.json"
        n = 1
        while p.exists():
            p = runs / f"{ts}-{record.get('slug', 'unknown')}-{n}.json"
            n += 1
        p.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return p
    except Exception:
        return None


# ---------------------------------------------------------------------------
# 검증 명령
# ---------------------------------------------------------------------------

def _run_cmd(cmd: list[str], cwd: Path, timeout: int = 1800) -> dict:
    try:
        p = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "tail": ((p.stdout or "") + "\n" + (p.stderr or "")).strip()[-1600:]}
    except Exception as e:  # noqa: BLE001
        return {"rc": 99, "tail": f"{type(e).__name__}: {e}"}


def _layout_available() -> bool:
    try:
        import playwright  # noqa: F401
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# 메인 파이프라인
# ---------------------------------------------------------------------------

def _ping_indexnow(root: Path, accepted: list[dict]) -> dict:
    """발행 성공 글 + 갱신 허브를 IndexNow로 알린다(실패해도 파이프라인 비중단).

    INDEXNOW_DEFER=1이면 실제 전송은 배포 뒤 워크플로우 스텝이 맡고,
    여기서는 URL 목록만 리포트에 남긴다.
    """
    try:
        site = json.loads((Path(root) / "data" / "site.json").read_text(encoding="utf-8"))
        urls = indexnow.urls_for_articles(accepted, site.get("base_url") or "https://koktip.com")
        if os.environ.get("INDEXNOW_DEFER") == "1":
            return {"ok": None, "deferred": True, "status": None, "sent": 0, "urls": urls, "error": ""}
        return indexnow.submit(urls, root=root)
    except Exception as e:  # noqa: BLE001 — 색인 핑 실패로 발행을 되돌리지 않는다
        return {"ok": False, "status": None, "sent": 0, "urls": [], "error": f"{type(e).__name__}: {e}"}


def run_pipeline(root: Path = ROOT, *, today: str | None = None, count: int = 3,
                 force: bool = False, skip_collect: bool = False,
                 skip_build: bool = False, skip_tests: bool = False, skip_layout: bool = False,
                 collect_fn=None, generate_fn=None, validate_fn=None,
                 indexnow_fn=None, write_state: bool = True) -> dict:
    root = Path(root)
    today = today or today_kst()
    started = now_kst()
    report: dict = {
        "date": today,
        "started_at": started.isoformat(timespec="seconds"),
        "status": "running",
        "count_requested": count,
        "collect": {},
        "candidates": {"total": 0, "available": 0, "skipped": [], "selected": [], "errors": [],
                       "reserve": [], "max_attempts": 0},
        "articles": [],
        "checks": {},
        "published_count": 0,
        "published_slugs": [],
        "has_changes": False,
        "attempts": 0,
        "fallback_used": 0,
        "drafts_rejected": [],
    }

    # 1) 수집 -------------------------------------------------------------
    collected = None
    if not skip_collect:
        try:
            fn = collect_fn or do_collect
            collected = fn()
            if collected:
                save_collected(root, collected, today)
                report["collect"] = collected.get("summary") or {}
        except Exception as e:  # noqa: BLE001
            report["collect"] = {"status": "error", "error": f"{type(e).__name__}: {e}"}
    if collected is None:
        collected = load_collected(root, today)
        if collected:
            report["collect_note"] = "기존 수집 데이터 사용"

    if not collected:
        report["status"] = "no_data"
        report["finished_at"] = now_kst().isoformat(timespec="seconds")
        report["finished"] = True
        _write_report(root, report)
        _set_github_output(report)
        return report

    # 2) 후보 생성·중복 제거·선택 -----------------------------------------
    state = load_state(root)
    errors: list = []
    candidates = sectors.build_candidates(collected, today, state, errors=errors)
    report["candidates"]["total"] = len(candidates)
    report["candidates"]["errors"] = errors
    available, skipped = filter_candidates(candidates, state, root, today, force=force)
    report["candidates"]["skipped"] = skipped
    report["candidates"]["available"] = len(available)
    selected = select_daily(available, count, today)
    report["candidates"]["selected"] = [
        {"slug": c["plan"]["slug"], "section": c["plan"]["section"], "bucket": c.get("bucket"),
         "topic_key": c.get("topic_key")} for c in selected
    ]

    if not selected:
        report["status"] = "no_candidates"
        report["finished_at"] = now_kst().isoformat(timespec="seconds")
        _write_report(root, report)
        _set_github_output(report)
        return report

    # 예비 후보: 목표 편수(count) 밖 available 후보를 버킷 균형 순서로 대기시킨다.
    # 앞 후보가 반려(errors_final)되면 남은 예비 후보에서 아직 시도하지 않은 다음 후보를 이어서 시도한다.
    chosen = {(c["plan"]["section"], c["plan"]["slug"]) for c in selected}
    reserve_pool = [c for c in available if (c["plan"]["section"], c["plan"]["slug"]) not in chosen]
    reserve = select_daily(reserve_pool, len(reserve_pool), today) if reserve_pool else []
    queue = selected + reserve
    if count >= MIN_PUBLISHED_TARGET:
        # count=2~3이면 최소 2편이 채워질 때까지 예비 후보를 후보 소진/하루 상한까지 시도한다.
        max_attempts = min(len(queue), MAX_DAILY_ATTEMPTS)
    else:
        max_attempts = min(len(queue), count + FALLBACK_EXTRA_ATTEMPTS)
    report["candidates"]["reserve"] = [
        {"slug": c["plan"]["slug"], "section": c["plan"]["section"], "bucket": c.get("bucket"),
         "topic_key": c.get("topic_key")} for c in reserve
    ]
    report["candidates"]["max_attempts"] = max_attempts

    # 3) plan 저장 → 2단계 생성 + 이미지 ----------------------------------
    plan_dir = root / "scripts" / "writers" / "plans" / today
    plan_dir.mkdir(parents=True, exist_ok=True)
    constants = validate_post.load_constants()
    gen_fn = generate_fn or (lambda p, **kw: generate.generate_one(p, **kw))
    val_fn = validate_fn or (lambda p: validate_post.validate_file(p, constants, root=root))

    accepted: list[dict] = []
    rejected: list[dict] = []
    attempted = 0
    fallback_used = 0
    tried: set[tuple[str, str]] = set()
    for cand in queue[:max_attempts]:
        if len(accepted) >= count:
            break
        plan = cand["plan"]
        slug, section = plan["slug"], plan["section"]
        key = (section, slug)
        if key in tried:
            continue
        tried.add(key)
        attempted += 1
        attempt = attempted
        is_fallback = key not in chosen
        if is_fallback:
            fallback_used += 1
        plan_path = plan_dir / f"{attempt:02d}-{slug}.json"
        plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

        try:
            rec = gen_fn(plan_path, force=force)
        except Exception as e:  # noqa: BLE001
            rec = {"ok": False, "slug": slug, "section": section,
                   "error": f"{type(e).__name__}: {e}", "steps": []}
        rec.setdefault("slug", slug)
        rec.setdefault("section", section)
        rec.setdefault("plan", str(plan_path.relative_to(root)))
        rec.setdefault("started_at", now_kst().isoformat(timespec="seconds"))
        rec.setdefault("finished_at", now_kst().isoformat(timespec="seconds"))
        _save_run_record(root, rec)

        target = root / "content" / section / f"{slug}.md"
        errors_final: list[str] = []
        if not rec.get("ok") or not target.is_file():
            errors_final = list(rec.get("final_errors") or rec.get("draft_errors") or [])
            if not errors_final:
                errors_final = [rec.get("error") or "생성 실패"]
        else:
            try:
                errors_final = list(val_fn(target))
            except Exception as e:  # noqa: BLE001
                errors_final = [f"검증 예외: {type(e).__name__}: {e}"]

        if errors_final:
            # 라이브 경로에서 치우기 전에 반려 초안·plan·사유를 drafts/rejected/{today}/에 보관한다.
            arc = archive_rejected_draft(
                root, section, slug, today, plan, errors_final,
                bucket=cand.get("bucket"), topic_key=cand.get("topic_key"),
                attempt=attempt, fallback=is_fallback,
                draft_path=rec.get("rejected_draft") or rec.get("rejected_draft_path"),
                error=str(rec.get("error") or ""),
            )
            report["drafts_rejected"].append(arc)
            cleanup_post_artifacts(root, section, slug)
            try:
                plan_path.unlink()
            except OSError:
                pass
            item = {"slug": slug, "section": section, "bucket": cand.get("bucket"), "ok": False,
                    "status": "rejected", "errors": errors_final[:10],
                    "topic_key": cand.get("topic_key")}
            rejected.append(item)
            report["articles"].append(item)
            state.setdefault("failures", {})[slug] = {
                "date": today, "section": section, "reason": str(errors_final[0])[:200],
                "at": now_kst().isoformat(timespec="seconds"),
            }
        else:
            item = {"slug": slug, "section": section, "bucket": cand.get("bucket"), "ok": True,
                    "status": "published", "title": rec.get("final", {}).get("title", plan.get("title", "")),
                    "chars": rec.get("final", {}).get("chars"),
                    "cover_image": rec.get("cover_image"),
                    "mix": _post_mix_summary(root, slug),
                    "topic_key": cand.get("topic_key")}
            accepted.append(item)
            report["articles"].append(item)

    report["attempts"] = attempted
    report["fallback_used"] = fallback_used
    report["published_count"] = len(accepted)
    report["published_slugs"] = [a["slug"] for a in accepted]

    # 4) 0편이면 사이트를 건드리지 않고 안전 종료 ---------------------------
    if not accepted:
        report["status"] = "no_published"
        report["has_changes"] = False
        if write_state:
            _save_state_with_rejects(root, state, today, rejected, accepted)
        report["finished_at"] = now_kst().isoformat(timespec="seconds")
        _write_report(root, report)
        _set_github_output(report)
        return report

    # 5) 빌드·테스트·레이아웃 검증 ----------------------------------------
    checks_ok = True
    if not skip_build:
        res = _run_cmd([sys.executable, "scripts/build.py", "--full"], root)
        report["checks"]["build"] = res
        checks_ok = checks_ok and res["rc"] == 0
    else:
        report["checks"]["build"] = {"rc": 0, "skipped": True}
    if not skip_tests and checks_ok:
        res = _run_cmd([sys.executable, "-m", "pytest", "-q"], root)
        report["checks"]["pytest"] = res
        checks_ok = checks_ok and res["rc"] == 0
    elif skip_tests:
        report["checks"]["pytest"] = {"rc": 0, "skipped": True}
    if not skip_layout and checks_ok:
        if _layout_available():
            res = _run_cmd([sys.executable, "scripts/check_layout.py"], root, timeout=900)
            report["checks"]["layout"] = res
            checks_ok = checks_ok and res["rc"] == 0
        else:
            report["checks"]["layout"] = {"rc": 0, "skipped": True, "note": "playwright 미설치"}
    elif skip_layout:
        report["checks"]["layout"] = {"rc": 0, "skipped": True}

    report["has_changes"] = checks_ok
    if checks_ok:
        report["status"] = "published"
        if write_state:
            _save_state_with_rejects(root, state, today, rejected, accepted)
        # IndexNow 색인 핑 — 실패·타임아웃을 삼키고 결과만 리포트에 남긴다.
        try:
            report["indexnow"] = (indexnow_fn or _ping_indexnow)(root, accepted)
        except Exception as e:  # noqa: BLE001
            report["indexnow"] = {"ok": False, "status": None, "sent": 0, "urls": [],
                                   "error": f"{type(e).__name__}: {e}"}
    else:
        report["status"] = "checks_failed"
        report["has_changes"] = False
    report["finished_at"] = now_kst().isoformat(timespec="seconds")
    _write_report(root, report)
    _set_github_output(report)
    return report


def _save_state_with_rejects(root: Path, state: dict, today: str, rejected: list[dict],
                             accepted: list[dict]) -> None:
    for a in accepted:
        slug = a["slug"]
        state.setdefault("published", {})[slug] = {
            "section": a["section"], "bucket": a.get("bucket"), "title": a.get("title", ""),
            "url": f"/{a['section']}/{slug}/", "date": today,
            "topic_key": a.get("topic_key", ""), "published_at": now_kst().isoformat(timespec="seconds"),
        }
        if a.get("topic_key"):
            state.setdefault("topic_keys", {})[a["topic_key"]] = slug
        state.get("failures", {}).pop(slug, None)
    for r in rejected:
        state.setdefault("failures", {})[r["slug"]] = {
            "date": today, "section": r["section"], "reason": (r.get("errors") or [""])[0][:200],
            "at": now_kst().isoformat(timespec="seconds"),
        }
    save_state(root, state)


def _write_report(root: Path, report: dict) -> Path:
    p = Path(root) / REPORT_REL / f"{report['date']}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    # 같은 날 여러 번 돌릴 수 있으니 마지막 실행을 덮어쓴다.
    p.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return p


def _set_github_output(report: dict) -> None:
    out = os.environ.get("GITHUB_OUTPUT")
    if not out:
        return
    try:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"published_count={int(report.get('published_count') or 0)}\n")
            rejected_count = sum(1 for a in (report.get("articles") or []) if not a.get("ok"))
            f.write(f"rejected_count={rejected_count}\n")
            f.write(f"has_changes={'true' if report.get('has_changes') else 'false'}\n")
            f.write(f"status={report.get('status', '')}\n")
            f.write("published_slugs=" + ",".join(report.get("published_slugs") or []) + "\n")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# 초기 시드(직전 수동 발행 주제를 '이미 다룸'으로 등록해 중복 발행 방지)
# ---------------------------------------------------------------------------

def seed_state_from_collected(root: Path, collected_path: Path, seed_date: str) -> dict:
    data = json.loads(Path(collected_path).read_text(encoding="utf-8"))
    state = load_state(root)
    cands = sectors.build_candidates(data, seed_date, state)
    added = 0
    for c in cands:
        tk = c.get("topic_key")
        if not tk:
            continue
        slug = c["plan"]["slug"]
        label = f"seed:{seed_date}:{slug}"
        if tk not in state.setdefault("topic_keys", {}):
            state["topic_keys"][tk] = label
            added += 1
    save_state(root, state)
    return {"seed_date": seed_date, "candidates": len(cands), "topic_keys_added": added}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="생활콕 일일 자동 발행 파이프라인")
    ap.add_argument("--count", type=int, default=2, help="하루 생성 글 수(기본 2, 최대 3 권장)")
    ap.add_argument("--date", default=None, help="기준일 YYYY-MM-DD (기본 오늘 KST)")
    ap.add_argument("--force", action="store_true", help="오늘 실패분·기존 글도 강제 재시도")
    ap.add_argument("--skip-collect", action="store_true", help="수집을 건너뛰고 기존 수집 데이터 사용")
    ap.add_argument("--skip-build", action="store_true")
    ap.add_argument("--skip-tests", action="store_true")
    ap.add_argument("--skip-layout", action="store_true")
    ap.add_argument("--seed-collected", default=None, help="과거 수집 JSON으로 주제 시드만 생성")
    ap.add_argument("--seed-date", default=None, help="시드 기준일(seed-collected와 함께)")
    ap.add_argument("--json", action="store_true", help="리포트 JSON만 출력")
    args = ap.parse_args(argv)

    root = ROOT
    if args.seed_collected:
        if not args.seed_date:
            ap.error("--seed-collected에는 --seed-date가 필요합니다")
        out = seed_state_from_collected(root, Path(args.seed_collected), args.seed_date)
        print(json.dumps(out, ensure_ascii=False))
        return 0

    count = max(1, min(int(args.count), 3))
    report = run_pipeline(root, today=args.date or today_kst(), count=count, force=args.force,
                          skip_collect=args.skip_collect, skip_build=args.skip_build,
                          skip_tests=args.skip_tests, skip_layout=args.skip_layout)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
    else:
        print(f"[daily] {report['date']} status={report['status']} "
              f"published={report['published_count']} requested={report['count_requested']}")
        for a in report.get("articles", []):
            print(f"  - {'OK' if a.get('ok') else 'FAIL'} {a.get('section')}/{a.get('slug')} "
                  f"{'' if a.get('ok') else (a.get('errors') or [''])[0]}")
        if report.get("candidates", {}).get("skipped"):
            print("  skipped:", ", ".join(f"{s['slug']}({s['reason']})" for s in report["candidates"]["skipped"]))
        ix = report.get("indexnow")
        if ix:
            print(f"[indexnow] ok={ix.get('ok')} status={ix.get('status')} sent={ix.get('sent', 0)}"
                  + (f" error={ix.get('error')}" if ix.get("error") else ""))
    if report["status"] == "checks_failed":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
