# [SECTOR: autoimprove/story] 1차 대상 ③ 쇼츠 스토리 구상 — 썰/시리즈 줄거리·반전·대사 리듬을 반복 개선한다.
from __future__ import annotations

import json
import re
from pathlib import Path

from .. import config, facts
from ..jsonutil import extract_json_object
from ..models import CandidateError
from . import base

SECTOR = "shorts_story"


# ---------------------------------------------------------------- 저장소 입력
def _seed_paths(repo_root: Path) -> list:
    d = repo_root / config.SEEDS_DIR / config.STORY_SEEDS_SUBDIR
    return sorted(d.glob("*.json")) if d.is_dir() else []


def list_items(repo_root: Path, known_keys=None) -> list:
    refs = []
    for p in _seed_paths(repo_root):
        try:
            seed = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        sid = str(seed.get("id") or p.stem)
        refs.append({
            "sector": SECTOR, "id": sid, "source_path": p.relative_to(repo_root).as_posix(),
            "title": str((seed.get("draft") or {}).get("title") or seed.get("premise") or sid),
            "series": str(seed.get("series") or "사이다 썰"),
        })
    return refs


def load_item(repo_root: Path, ref: dict) -> dict:
    p = repo_root / ref["source_path"]
    seed = json.loads(p.read_text(encoding="utf-8"))
    draft = seed.get("draft") or {}
    original = {
        "title": str(draft.get("title") or ""),
        "hook": str(draft.get("hook") or ""),
        "logline": str(draft.get("logline") or ""),
        "beats": [dict(b) for b in (draft.get("beats") or []) if isinstance(b, dict)],
        "twist": str(draft.get("twist") or ""),
        "ending": str(draft.get("ending") or ""),
        "hashtags": [str(h) for h in (draft.get("hashtags") or [])],
    }
    return {
        "sector": SECTOR, "id": str(seed.get("id") or ref["id"]),
        "source_path": ref["source_path"], "title": original["title"],
        "series": str(seed.get("series") or "사이다 썰"),
        "premise": str(seed.get("premise") or ""),
        "canon": seed.get("canon") or {},
        "format": seed.get("format") or {"target_seconds": 55, "cut_count": 8, "hook_seconds": 3},
        "original": original,
    }


def baseline_candidate(item: dict) -> dict:
    return json.loads(json.dumps(item["original"], ensure_ascii=False))


# ---------------------------------------------------------------- 후보 텍스트·게이트
def _beats_text(beats) -> str:
    rows = []
    for b in beats or []:
        if isinstance(b, dict):
            rows.append(" ".join(str(b.get(k) or "") for k in ("scene", "narration", "dialogue")))
        else:
            rows.append(str(b))
    return "\n".join(rows)


def candidate_text(cand: dict) -> str:
    return "\n".join([
        str(cand.get("title") or ""), str(cand.get("hook") or ""), str(cand.get("logline") or ""),
        _beats_text(cand.get("beats")),
        str(cand.get("twist") or ""), str(cand.get("ending") or ""),
        " ".join(str(h) for h in (cand.get("hashtags") or [])),
    ])


def item_text(item: dict) -> str:
    canon = item.get("canon") or {}
    # 인물 표기(예: '지은(32·...)')의 나이 숫자는 초안에 없을 수 있어 팩트 대조에서는 뺀다.
    # 숫자·날짜 기준은 초안 + 소재 + '사건 사실' 문장이다(인물·고정어는 must_keep으로 따로 검사).
    return "\n".join([
        candidate_text(item["original"]), str(item.get("premise") or ""),
        " ".join(str(x) for x in (canon.get("facts") or [])),
    ])


def parse_candidate(text: str, item: dict) -> dict:
    obj = extract_json_object(text)
    if not isinstance(obj, dict):
        raise CandidateError("작성 응답이 JSON 객체가 아님")
    beats = obj.get("beats")
    if not isinstance(beats, list):
        raise CandidateError("beats 배열 누락")
    norm_beats = []
    for b in beats:
        if isinstance(b, str):
            norm_beats.append({"no": len(norm_beats) + 1, "scene": "", "narration": b.strip(), "dialogue": ""})
        elif isinstance(b, dict):
            norm_beats.append({
                "no": int(b.get("no") or len(norm_beats) + 1),
                "scene": str(b.get("scene") or "").strip(),
                "narration": str(b.get("narration") or b.get("text") or "").strip(),
                "dialogue": str(b.get("dialogue") or "").strip(),
            })
    hashtags = obj.get("hashtags") or []
    if isinstance(hashtags, str):
        hashtags = hashtags.split()
    return {
        "title": str(obj.get("title") or "").strip(),
        "hook": str(obj.get("hook") or "").strip(),
        "logline": str(obj.get("logline") or "").strip(),
        "beats": norm_beats,
        "twist": str(obj.get("twist") or "").strip(),
        "ending": str(obj.get("ending") or "").strip(),
        "hashtags": [str(h).strip() for h in hashtags if str(h).strip()][:5],
    }


def gate(cand: dict, item: dict) -> list:
    v: list = []
    title, hook, logline = cand.get("title", ""), cand.get("hook", ""), cand.get("logline", "")
    beats = cand.get("beats") or []
    if not (10 <= len(title) <= 45):
        v.append(f"제목 길이 {len(title)}자(10~45자 필요)")
    if not hook:
        v.append("hook(0~3초 첫 문장) 없음")
    elif len(hook) > 70:
        v.append(f"hook이 {len(hook)}자(70자 이하 필요)")
    if not logline or len(logline) > 140:
        v.append("logline은 1~140자로 필요")
    if not (6 <= len(beats) <= 10):
        v.append(f"beats가 {len(beats)}개(6~10개 필요)")
    for b in beats:
        if not str(b.get("narration") or "").strip():
            v.append(f"beats[{b.get('no')}] narration 비어 있음")
            break
    dlg_count = sum(1 for b in beats if str(b.get("dialogue") or "").strip())
    if dlg_count < 4:
        v.append(f"대사 있는 컷이 {dlg_count}개(4개 이상 필요)")
    if len(str(cand.get("twist") or "")) < 10:
        v.append("twist(반전)이 없거나 너무 짧음")
    if not str(cand.get("ending") or "").strip():
        v.append("ending(마무리 한 줄) 없음")
    if not (cand.get("hashtags") or []):
        v.append("hashtags 1개 이상 필요")
    total_chars = len(re.sub(r"\s+", "", _beats_text(beats) + hook + str(cand.get("twist") or "")))
    target = int((item.get("format") or {}).get("target_seconds") or 55)
    lo, hi = max(120, target * 2), target * 12
    if not (lo <= total_chars <= hi):
        v.append(f"대본 분량 {total_chars}자(약 {target}초 목표 — {lo}~{hi}자 범위 필요)")
    must_keep = list((item.get("canon") or {}).get("must_keep") or [])
    v.extend(facts.fact_violations(item_text(item), candidate_text(cand), must_keep=must_keep,
                                   require_all_original=True, forbid_new=True))
    return v


# ---------------------------------------------------------------- 프롬프트
def writer_prompt(item: dict, best: dict, feedback: list, golden_block: str, turn: int) -> str:
    canon = item.get("canon") or {}
    fmt = item.get("format") or {}
    fb = "\n".join(f"- {x}" for x in (feedback or [])[:10]) or "- (첫 회전 — 아래 초안보다 훅·전개·반전·대사 리듬을 더 좋게)"
    gb = f"\n{golden_block}\n" if golden_block else ""
    return f"""너는 유튜브 쇼츠 채널 '생콕(@saengkok)'의 썰 시리즈 전문 스토리 작가다.
아래 [{item.get('series')}] 에피소드 초안을 자가 개선 {turn}회전으로 다듬어라. 소설처럼 몰입되게, 하지만 빠르게 터지는 사이다 썰로 써라.

[소재 한 줄]
{item.get('premise')}

[고정 설정 — 절대 바꾸지 않는다]
- 인물: {', '.join(str(x) for x in (canon.get('characters') or []))}
- 꼭 지켜야 할 말: {', '.join(str(x) for x in (canon.get('must_keep') or []))}
- 사건 사실: {' / '.join(str(x) for x in (canon.get('facts') or []))}
- 숫자·날짜·이름은 원본에 있는 것만 쓰고, 없는 숫자·날짜·인물을 새로 만들지 않는다.

[형식]
- 총 {fmt.get('cut_count', 8)}개 컷(beats 6~10개), 약 {fmt.get('target_seconds', 55)}초 분량(나레이션+대사 공백 제외 합계 대략 250~400자).
- hook은 0~3초에 나오는 첫 한 문장(70자 이하) — 궁금증·손익·구체 숫자로 스크롤을 멈추게.
- 각 beat: {{"no": 1, "scene": "장면 한 줄", "narration": "나레이션 1~2문장", "dialogue": "대사(있으면, 큰따옴표 없이)"}}
- 대사가 있는 컷 4개 이상, 대사는 짧고 리듬감 있게(한 줄 25자 안팎).
- twist: 예상을 뒤집는 반전 1~2문장. ending: 통쾌한 마무리 한 줄. hashtags: 1~5개.

[품질 기준 — 100점 채점 5축]
1) 사람 말투: 말하듯 자연스러운 구어체. AI 상투어·설명조·번역투 금지.
2) 자연스러움: 인물 관계와 사건 흐름이 앞뒤 맞고 어색한 문장 없음.
3) 가독성(듣기 편함): 한 컷에 한 사건, 문장 짧게, 이해하기 쉬운 일상어.
4) 흥미도: 초반 갈등 → 오해/불편 → 단서 → 반전 → 사이다 통쾌함의 리듬.
5) 클릭 유도: 제목과 hook만 보고도 무슨 일인지 궁금해지게(과장·낚시 금지).
{gb}
[직전 비평에서 고칠 점]
{fb}

[현재 최고 버전 JSON]
{json.dumps(best, ensure_ascii=False)}

출력은 아래 키만 가진 JSON 하나만(코드 펜스·설명 금지):
{{"title": "...", "hook": "...", "logline": "...", "beats": [{{"no": 1, "scene": "...", "narration": "...", "dialogue": "..."}}], "twist": "...", "ending": "...", "hashtags": ["#..."]}}"""


def critic_focus() -> str:
    return ("쇼츠 썰 스토리 구상: 제목·hook·logline·컷별 나레이션/대사·반전·마무리를 본다. "
            "초반 3초에 궁금증을 만드는지, 갈등→반전→사이다 통쾌함의 리듬이 좋은지, "
            "대사가 짧고 말맛이 살아 있는지, 고정 설정(인물·숫자·사실)이 유지됐는지를 중점 채점한다.")


# ---------------------------------------------------------------- 황금 포맷
def golden_template(best: dict, item: dict, meta: dict, strengths: list, cautions: list) -> dict:
    beats = best.get("beats") or []
    dialogues = [str(b.get("dialogue") or "") for b in beats if str(b.get("dialogue") or "").strip()]
    narrs = [str(b.get("narration") or "") for b in beats if str(b.get("narration") or "").strip()]
    beat_sheet = [f"{b.get('no')}. {base.clip(b.get('scene') or b.get('narration') or '', 36)}" for b in beats]
    rhythm = {
        "beats": len(beats),
        "dialogue_beats": len(dialogues),
        "avg_dialogue_chars": round(sum(len(d) for d in dialogues) / max(1, len(dialogues)), 1),
        "avg_narration_chars": round(sum(len(n) for n in narrs) / max(1, len(narrs)), 1),
        "total_chars": sum(len(re.sub(r"\s+", "", x)) for x in narrs + dialogues),
    }
    pattern = {
        "title_example": best.get("title"),
        "hook_example": best.get("hook"),
        "logline_example": best.get("logline"),
        "beat_sheet": beat_sheet,
        "twist_example": base.clip(best.get("twist", ""), 160),
        "ending_example": base.clip(best.get("ending", ""), 120),
        "dialogue_rhythm": rhythm,
        "hashtags": list(best.get("hashtags") or []),
        "strengths": list(strengths or [])[:4],
        "cautions": list(cautions or [])[:4],
    }
    block = [
        f"- 제목 예시: {best.get('title')}",
        f"- 0~3초 훅 예시: {best.get('hook')}",
        f"- 한 줄 소재(logline): {best.get('logline')}",
        f"- 컷 흐름({len(beats)}컷): " + " → ".join(beat_sheet[:10]),
        f"- 반전 예시: {base.clip(best.get('twist', ''), 140)}",
        f"- 대사 리듬: 대사 컷 {rhythm['dialogue_beats']}개, 대사 평균 {rhythm['avg_dialogue_chars']}자, 나레이션 평균 {rhythm['avg_narration_chars']}자",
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
        "pattern": pattern, "prompt_block": "\n".join(block), "stats": rhythm,
        "example": base.clip(f"{best.get('title')} | {best.get('hook')} | {best.get('twist')}", 700),
    }


# ---------------------------------------------------------------- 저장소 산출물
def write_outputs(repo_root: Path, item: dict, best: dict, template: dict, meta: dict) -> list:
    out_dir = Path(repo_root) / config.IMPROVED_DIR / SECTOR
    out_dir.mkdir(parents=True, exist_ok=True)
    data = dict(best)
    data["id"] = item["id"]
    data["series"] = item.get("series")
    data["autoimprove"] = {"best_score": meta.get("best_score"), "baseline_score": meta.get("baseline_score"),
                           "turns": meta.get("turns"), "target_met": meta.get("target_met"),
                           "graduated_at": meta.get("graduated_at")}
    sp = out_dir / f"{item['id']}.json"
    sp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    mp = out_dir / f"{item['id']}.meta.json"
    record = {
        "sector": SECTOR, "id": item["id"], "title": best.get("title"),
        "baseline_score": meta.get("baseline_score"), "best_score": meta.get("best_score"),
        "turns": meta.get("turns"), "target_met": meta.get("target_met"),
        "graduated_at": meta.get("graduated_at"),
        "template": f"{config.GOLDEN_DIR}/{SECTOR}.json",
        "note": "자가 개선 루프가 다듬은 쇼츠 스토리 구상 — scripts/writers/story.py가 새 스토리 작성 시 황금 포맷 참조",
    }
    mp.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    return [sp.relative_to(repo_root).as_posix(), mp.relative_to(repo_root).as_posix()]


def status_line(cand: dict) -> str:
    return f"title={base.clip(cand.get('title', ''), 50)!r} beats={len(cand.get('beats') or [])}"
