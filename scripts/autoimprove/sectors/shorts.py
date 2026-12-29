# [SECTOR: autoimprove/shorts] 1차 대상 ② 생콕 쇼츠 — 대본 실패·대기 항목의 훅·대본·제목·배너를 반복 개선한다.
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from .. import config, facts
from ..jsonutil import extract_json_object
from ..models import CandidateError
from . import base

SECTOR = "shorts"

_SCRIPTS_DIR = str(Path(__file__).resolve().parents[2])
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from shorts import config as shorts_config  # noqa: E402
from shorts import posts as shorts_posts  # noqa: E402
from shorts import script_gen  # noqa: E402
from shorts import speech as shorts_speech  # noqa: E402


# ---------------------------------------------------------------- 저장소 입력
def _find_section(repo_root: Path, slug: str):
    content = repo_root / "content"
    if not content.is_dir():
        return None
    for sec_dir in sorted(content.iterdir()):
        if sec_dir.is_dir() and (sec_dir / f"{slug}.md").is_file():
            return sec_dir.name
    return None


def _short_state(repo_root: Path) -> dict:
    p = repo_root / "data" / "shorts" / "state.json"
    if not p.is_file():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def list_items(repo_root: Path, known_keys=None) -> list:
    """data/shorts/state.json의 미업로드 실패·대기 항목(대본 있는 content 글)을 항목으로 올린다."""
    st = _short_state(repo_root)
    uploads = st.get("uploads") or {}
    failures = st.get("failures") or {}
    refs = []
    for key, info in failures.items():
        if ":" not in key or key in uploads:
            continue
        date, slug = key.split(":", 1)
        if _find_section(repo_root, slug) is None:
            continue
        info = info or {}
        reason = str(info.get("reason") or "")
        refs.append({
            "sector": SECTOR, "id": f"{date}-{slug}", "date": date, "slug": slug,
            "reason": reason, "last_error": str(info.get("error") or info.get("reason") or "")[:300],
            "script_failed": 0 if "script" in reason or "script" in str(info.get("error") or "") else 1,
            "title": slug,
        })
    refs.sort(key=lambda r: r["date"], reverse=True)
    refs.sort(key=lambda r: r["script_failed"])   # 대본 생성 실패 → 최신 날짜 순(안정 정렬)
    return refs


def load_item(repo_root: Path, ref: dict) -> dict:
    section = _find_section(repo_root, ref["slug"]) or "trend"
    post = shorts_posts.load_post(repo_root, section, ref["slug"])
    # 파일 경로는 저장소 상대값만 남겨 다른 기계에서도 같은 JSON을 쓸 수 있게 한다
    img = {k: (Path(v).name if v else None) for k, v in (post.get("images") or {}).items()}
    post_clean = dict(post)
    post_clean["images"] = img
    return {
        "sector": SECTOR, "id": ref["id"], "date": ref["date"], "slug": ref["slug"],
        "section": section, "title": post.get("title", ""),
        "last_error": ref.get("last_error", ""), "reason": ref.get("reason", ""),
        "post": post_clean,
    }


def baseline_candidate(item: dict) -> dict:
    """기준선(0회전): 글의 제목·요약을 그대로 옮긴 '손대지 않은 기본 초안'."""
    post = item["post"]
    summary = [str(s) for s in (post.get("summary") or []) if str(s).strip()]
    if not summary:
        summary = [str(post.get("description") or post.get("title") or "")]
    banner = re.sub(r"\s+", " ", (summary[0] or post.get("title") or ""))[:26].strip()
    cuts = []
    for i, s in enumerate(summary[:4]):
        cuts.append({
            "id": "s1_hook" if i == 0 else f"s{i + 1}", "role": "hook" if i == 0 else "body",
            "tts_text": s, "tts_hint": s,
            "steps": [{"lines": [s[:16]], "cue": s[:4], "hl": []}],
            "chip": None, "chip_color": None, "image": "cover" if i == 0 else "photo-1",
            "highlight_rows": [],
        })
    return {
        "_baseline": True,
        "youtube_title": str(post.get("title") or ""),
        "banner": banner,
        "description_lines": summary[:2],
        "hashtags": [],
        "topic": "",
        "comment_options": [],
        "top_pill": "생활콕 · 핵심 3분 정리",
        "hook_check": None,
        "cuts": cuts,
    }


# ---------------------------------------------------------------- 후보 텍스트·게이트
def _script_text(script: dict) -> str:
    """팩트 비교용 텍스트 — 검증 전 원본(raw_candidate)이 있으면 그것을 쓴다.

    정규화된 cuts.tts_hint 는 Whisper 힌트용이라 한글 수사가 숫자로 바뀌는 부작용이 있다
    (예: '조건' → '1000000000000건'). 그래서 아라비아 숫자 원문이 그대로 남은 raw_candidate의
    tts_text·steps.lines 를 기준으로 본다.
    """
    src = script.get("raw_candidate") if isinstance(script.get("raw_candidate"), dict) else script
    parts = [str(src.get("youtube_title") or ""), str(src.get("banner") or "")]
    parts += [str(x) for x in (src.get("description_lines") or [])]
    parts += [str(x) for x in (src.get("hashtags") or [])]
    for c in src.get("cuts") or []:
        if not isinstance(c, dict):
            continue
        parts.append(str(c.get("tts_text") or c.get("tts_hint") or ""))
        for st in c.get("steps") or []:
            parts += [str(x) for x in (st.get("lines") or [])]
        if c.get("chip"):
            parts.append(str(c.get("chip")))
    return "\n".join(parts)


def candidate_text(cand: dict) -> str:
    if cand.get("_valid") or cand.get("_baseline") or "cuts" in cand:
        return _script_text(cand)
    draft = cand.get("draft") if isinstance(cand.get("draft"), dict) else {}
    return _script_text(draft) if draft else ""


def item_text(item: dict) -> str:
    post = item["post"]
    parts = [str(post.get("title") or ""), str(post.get("description") or "")]
    parts += [str(s) for s in (post.get("summary") or [])]
    parts.append(str(post.get("body_text") or ""))
    parts.append(json.dumps(post.get("tables") or [], ensure_ascii=False))
    return "\n".join(parts)


def parse_candidate(text: str, item: dict) -> dict:
    obj = extract_json_object(text)
    if not isinstance(obj, dict):
        raise CandidateError("작성 응답이 JSON 객체가 아님")
    try:
        script, errors = script_gen.validate_script(obj, item["post"], comment_style_index=0)
    except CandidateError:
        raise
    except Exception as e:  # noqa: BLE001
        raise CandidateError(f"대본 검증 중 오류: {type(e).__name__}: {str(e)[:200]}") from None
    if script is None:
        return {"_valid": False, "errors": errors or ["대본 검증 실패"], "draft": obj}
    script["_valid"] = True
    script["_gate_errors"] = list(errors or [])
    # 승격 파일은 '검증 전 원본 JSON'을 그대로 저장한다 — shorts/pipeline.py가 다시 validate_script로
    # 검증할 때 훅 점수가 아라비아 숫자 원문 기준으로 정확히 다시 계산되기 때문(tts_text 한글 수사 변환 전).
    script["raw_candidate"] = obj
    return script


def gate(cand: dict, item: dict) -> list:
    if not cand.get("_valid"):
        errs = list(cand.get("errors") or [])
        if not errs:
            errs = ["대본 검증 실패"]
        return errs[:12]
    v = list(cand.get("_gate_errors") or [])
    # 2026-12-29 근본 대책 동기화 — parse_candidate 가 script_gen.validate_script 를 그대로 타지만,
    # 황금 포맷 루프에서도 같은 게이트를 한 번 더 못 박는다:
    # ① 대본 전체 발화 길이 300자 상한(아웃트로 포함) ② LLM 이 쓴 엉터리 한글 수사("이십이십칠년") 반려.
    cuts = [c for c in (cand.get("cuts") or []) if isinstance(c, dict)]
    v.extend(script_gen.script_length_issues(
        cuts, outro_included=any(c.get("role") == "outro" for c in cuts)))
    raw = cand.get("raw_candidate") if isinstance(cand.get("raw_candidate"), dict) else {}
    for i, c in enumerate(raw.get("cuts") or []):
        if isinstance(c, dict):
            v.extend(f"cuts[{i}] {e}" for e in shorts_speech.hangul_numeral_issues(c.get("tts_text") or ""))
    hc = cand.get("hook_check") or {}
    if not hc:
        v.append("훅 점수 없음 — cuts[0] 첫 문장이 필요")
    elif int(hc.get("verdict") or 0) < shorts_config.HOOK_MIN_VERDICT:
        v.append(f"훅 점수 미달({hc.get('verdict')}점 < {shorts_config.HOOK_MIN_VERDICT}점)")
    v.extend(facts.fact_violations(item_text(item), candidate_text(cand),
                                   require_all_original=False, forbid_new=True))
    return v


# ---------------------------------------------------------------- 프롬프트
def _script_summary(script: dict) -> str:
    cuts = [c for c in (script.get("cuts") or []) if isinstance(c, dict)]
    rows = []
    for i, c in enumerate(cuts[:8], 1):
        lines = " / ".join(line for st in (c.get("steps") or []) for line in (st.get("lines") or []))
        rows.append(f"  {i}. {c.get('tts_hint') or c.get('tts_text')}  [자막: {lines}]")
    return "\n".join([
        f"제목: {script.get('youtube_title')}", f"배너: {script.get('banner')}",
        f"요약 2줄: {' / '.join(script.get('description_lines') or [])}",
        "컷:", *rows,
    ])


def writer_prompt(item: dict, best: dict, feedback: list, golden_block: str, turn: int) -> str:
    # 검증기 오류(이전 응답의 오류)는 script_gen 프롬프트의 전용 블록에 그대로 넣는다 —
    # 대본 파이프라인이 재시도할 때와 같은 자리에 들어가 모델이 누락을 덜 보고 고친다.
    base_prompt = script_gen.build_prompt(item["post"], prev_errors=(feedback or None))
    fb = "\n".join(f"- {x}" for x in (feedback or [])[:10]) or "- (첫 회전 — 아래 기본 초안보다 훅·제목·배너·전개를 더 강하게)"
    gb = f"\n{golden_block}\n" if golden_block else ""
    return f"""{base_prompt}

================================================================
[자가 개선 {turn}회전 — 반드시 반영]
아래 [현재 최고 버전]을 출발점으로, [직전 비평]에서 지적한 약점을 고쳐 같은 JSON 스키마로 더 좋은 대본을 다시 쓰라.
숫자·날짜·대상·기한은 블로그 글 원문에 있는 것만 쓰고(원문에 없는 숫자·날짜를 새로 만들면 즉시 반려), 글의 사실을 바꾸지 마라.
원문에 '영하 12도'·'이상'·'이하'처럼 조건어·부호가 붙은 숫자는 조건어·부호까지 그대로 옮겨라('영하 12도'를 '12도'로 쓰면 반려).
제목·노란 배너·0~3초 첫 문장 훅·컷 자막을 서로 보완해 클릭과 끝까지 보기를 높여라.
{gb}
[현재 최고 버전]
{_script_summary(best)}

[직전 비평에서 고칠 점]
{fb}

이제 개선한 대본 JSON 하나만 출력하라(코드 펜스·설명 금지)."""


def critic_focus() -> str:
    return ("생콕 쇼츠 대본: 제목·노란 배너·0~3초 첫 문장 훅·검색 스니펫 2줄·컷 자막의 흐름을 함께 본다. "
            "처음 3초에 스크롤을 멈추게 하는지, 끝까지 볼 이유(이득·손실·궁금증)가 있는지, "
            "글에 없는 수치를 지어내지 않았는지를 중점 채점한다.")


# ---------------------------------------------------------------- 황금 포맷
def golden_template(best: dict, item: dict, meta: dict, strengths: list, cautions: list) -> dict:
    src = best.get("raw_candidate") if isinstance(best.get("raw_candidate"), dict) else best
    cuts = [c for c in (src.get("cuts") or []) if isinstance(c, dict)]
    body_cuts = [c for c in cuts if "구독" not in str(c.get("tts_text") or "")][:8]
    hook_cut = body_cuts[0] if body_cuts else {}
    hc = best.get("hook_check") or {}
    cut_struct = []
    for i, c in enumerate(body_cuts, 1):
        add = {"cut": i, "chip": c.get("chip"), "image": c.get("image"),
               "subtitle_lines": [ln for st in (c.get("steps") or []) for ln in (st.get("lines") or [])],
               "tts_example": str(c.get("tts_text") or c.get("tts_hint") or "")[:80]}
        cut_struct.append(add)
    pattern = {
        "title_example": best.get("youtube_title"),
        "banner_example": best.get("banner"),
        "hook_example": str(hook_cut.get("tts_text") or ""),
        "hook_formula": hc.get("formula"),
        "hook_score": hc.get("verdict"),
        "description_lines_example": list(best.get("description_lines") or []),
        "hashtags": list(best.get("hashtags") or []),
        "cut_count": len(body_cuts),
        "cut_structure": cut_struct,
        "strengths": list(strengths or [])[:4],
        "cautions": list(cautions or [])[:4],
    }
    block = [
        f"- 제목 예시: {best.get('youtube_title')}",
        f"- 노란 배너 예시: {best.get('banner')}",
        f"- 0~3초 훅 예시: {hook_cut.get('tts_text', '')} (훅 공식 {hc.get('formula')}, {hc.get('verdict')}점)",
        f"- 검색 스니펫 2줄: {' / '.join(best.get('description_lines') or [])}",
        f"- 컷 구성({len(body_cuts)}컷): " + " | ".join(
            f"{(c.get('chip') or '-')}: " + " ".join(" ".join(st.get('lines') or []) for st in (c.get('steps') or []))[:40]
            for c in body_cuts[:6]),
    ]
    if strengths:
        block.append("- 높은 점수를 받은 강점: " + " / ".join(str(s) for s in strengths[:3]))
    if cautions:
        block.append("- 같은 실수 주의: " + " / ".join(str(s) for s in cautions[:3]))
    return {
        "sector": SECTOR, "source_item": item["id"],
        "baseline_score": meta.get("baseline_score"), "best_score": meta.get("best_score"),
        "turns": meta.get("turns"), "target_met": bool(meta.get("target_met")),
        "graduated_at": meta.get("graduated_at"),
        "pattern": pattern,
        "prompt_block": "\n".join(block),
        "stats": {"cut_count": len(body_cuts), "hook_score": hc.get("verdict"), "hook_formula": hc.get("formula")},
        "example": base.clip(f"{best.get('youtube_title')} | {best.get('banner')} | "
                             + " ".join(str(c.get("tts_text") or "") for c in body_cuts[:2]), 700),
    }


# ---------------------------------------------------------------- 저장소 산출물
def clean_script(script: dict) -> dict:
    """내부 표시(_valid 등)를 뺀 정규화 대본만 남긴다."""
    keys = ("youtube_title", "description_lines", "hashtags", "top_pill", "banner", "topic",
            "comment_options", "hook_check", "cuts")
    out = {k: script.get(k) for k in keys}
    if script.get("comment") is not None:
        out["comment"] = script.get("comment")
    if script.get("comment_text"):
        out["comment_text"] = script.get("comment_text")
    if script.get("comment_style"):
        out["comment_style"] = script.get("comment_style")
    return out


def improved_path(repo_root: Path, date: str, slug: str) -> Path:
    return Path(repo_root) / config.IMPROVED_DIR / SECTOR / f"{date}-{slug}.json"


def write_outputs(repo_root: Path, item: dict, best: dict, template: dict, meta: dict) -> list:
    out_dir = Path(repo_root) / config.IMPROVED_DIR / SECTOR
    out_dir.mkdir(parents=True, exist_ok=True)
    raw = best.get("raw_candidate") if isinstance(best.get("raw_candidate"), dict) else None
    script = dict(raw) if raw else clean_script(best)
    script["_meta"] = {
        "provider": "autoimprover", "model": "golden-template-v1",
        "autoimprove_score": meta.get("best_score"), "autoimprove_turns": meta.get("turns"),
        "graduated_at": meta.get("graduated_at"),
    }
    sp = improved_path(repo_root, item["date"], item["slug"])
    sp.write_text(json.dumps(script, ensure_ascii=False, indent=1), encoding="utf-8")
    mp = out_dir / f"{item['date']}-{item['slug']}.meta.json"
    record = {
        "sector": SECTOR, "id": item["id"], "slug": item["slug"], "date": item["date"],
        "youtube_title": script.get("youtube_title"), "banner": script.get("banner"),
        "hook_score": (script.get("hook_check") or {}).get("verdict"),
        "baseline_score": meta.get("baseline_score"), "best_score": meta.get("best_score"),
        "turns": meta.get("turns"), "target_met": meta.get("target_met"),
        "graduated_at": meta.get("graduated_at"),
        "template": f"{config.GOLDEN_DIR}/{SECTOR}.json",
        "note": "자가 개선 루프가 다듬은 쇼츠 대본 — shorts/pipeline.py가 대본 생성 전에 자동 재사용",
    }
    mp.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    return [sp.relative_to(repo_root).as_posix(), mp.relative_to(repo_root).as_posix()]


def status_line(cand: dict) -> str:
    hc = cand.get("hook_check") or {}
    return (f"title={base.clip(cand.get('youtube_title', ''), 50)!r} banner={cand.get('banner', '')!r} "
            f"hook={hc.get('verdict')}")
