# [SECTOR: autoimprove/blog] 1차 대상 ① 생활콕 게시글 — 반려·대기 초안을 반복 개선해 황금 포맷을 뽑는다.
from __future__ import annotations

import json
import re
from pathlib import Path

from .. import config, facts
from ..jsonutil import extract_json_object
from ..models import CandidateError
from . import base

SECTOR = "blog_post"

# 팩트 가드는 원본 초안 기준. 아래 문구들은 품질 게이트에서 반려한다.
_CLICHE_HARD = (
    "결론적으로", "요약하자면", "살펴보겠습니다", "알아보도록 하겠습니다",
    "참고하시기 바랍니다", "도움이 되었기를 바랍니다", "현대 사회에서", "빠질 수 없는",
    "다양한 측면에서", "중요한 역할을 합니다", "이처럼", "뿐만 아니라", "눈길을 끈다",
)
_META_LEAK = ("팩트 카드", "프롬프트", "작성 지침", "가이드라인", "검증기")
_SOURCE_LINK_RE = re.compile(r"\[[^\]]+\]\(https?://[^)\s]+\)")
_LIST_RE = re.compile(r"^\s*(?:-\s+|\d+\.\s+|-\s*\[[ xX]\]\s*)", re.M)
_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?\s*$", re.M)


# ---------------------------------------------------------------- 저장소 입력
def _parse_md(text: str) -> tuple:
    from markdown_lite import parse_front_matter
    return parse_front_matter(text)


def _yaml_str(s) -> str:
    return json.dumps(str(s), ensure_ascii=False)


def _iter_draft_paths(repo_root: Path) -> list:
    out = []
    rej = repo_root / config.REJECTED_DIR
    if rej.is_dir():
        out += sorted(rej.glob("*/*.md"), reverse=True)
    pend = repo_root / "drafts" / "pending"
    if pend.is_dir():
        out += sorted(pend.rglob("*.md"), reverse=True)
    return out


def list_items(repo_root: Path, known_keys=None) -> list:
    """반려(drafts/rejected)·대기(drafts/pending) 초안 가운데 본문이 있는 .md를 항목으로 올린다."""
    refs = []
    seen = set()
    for p in _iter_draft_paths(repo_root):
        slug = p.stem
        if slug in seen:
            continue
        seen.add(slug)
        rel = p.relative_to(repo_root).as_posix()
        meta = {}
        mp = p.with_suffix(".meta.json")
        if mp.is_file():
            try:
                meta = json.loads(mp.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                meta = {}
        if meta.get("has_draft") is False:
            continue
        refs.append({
            "sector": SECTOR, "id": slug, "source_path": rel,
            "title": str(meta.get("title") or slug),
            "date": str(meta.get("date") or (p.parent.name if p.parent.name[:2] == "20" else "")),
        })
    return refs


def load_item(repo_root: Path, ref: dict) -> dict:
    path = repo_root / ref["source_path"]
    front, body = _parse_md(path.read_text(encoding="utf-8"))
    summary = front.get("summary") or []
    if isinstance(summary, str):
        summary = [summary]
    meta = {}
    mp = path.with_suffix(".meta.json")
    if mp.is_file():
        try:
            meta = json.loads(mp.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            meta = {}
    section = str(meta.get("section") or "trend")
    original = {
        "title": str(front.get("title") or meta.get("title") or ""),
        "description": str(front.get("description") or ""),
        "summary": [str(s) for s in summary][:3],
        "body": body.strip(),
    }
    return {
        "sector": SECTOR, "id": ref["id"], "title": original["title"],
        "source_path": ref["source_path"], "date": str(front.get("date") or meta.get("date") or ""),
        "section": section, "min_body_chars": 1600 if section == "fortune" else 1800,
        "source_url": str(front.get("source_url") or meta.get("source_url") or ""),
        "source_org": str(front.get("source_org") or meta.get("source_org") or ""),
        "front": {k: v for k, v in front.items() if k != "summary"},
        "reject_reason": str(meta.get("reason") or ""),
        "original": original,
    }


def baseline_candidate(item: dict) -> dict:
    return dict(item["original"])


# ---------------------------------------------------------------- 후보 텍스트·게이트
def candidate_text(cand: dict) -> str:
    return "\n".join([
        str(cand.get("title") or ""),
        str(cand.get("description") or ""),
        "\n".join(str(s) for s in (cand.get("summary") or [])),
        str(cand.get("body") or ""),
    ])


def item_text(item: dict) -> str:
    # front matter의 공식 source_url은 원본이 쓰기 허용된 출처 링크(반려 사유가 '공식 출처 링크 누락'일 때 보강用)
    return candidate_text(item["original"]) + "\n" + str(item.get("source_url") or "")


def parse_candidate(text: str, item: dict) -> dict:
    obj = extract_json_object(text)
    if not isinstance(obj, dict):
        raise CandidateError("작성 응답이 JSON 객체가 아님")
    title = str(obj.get("title") or "").strip()
    desc = str(obj.get("description") or "").strip()
    summary = obj.get("summary")
    if isinstance(summary, str):
        summary = [s.strip(" -•") for s in summary.splitlines() if s.strip()]
    summary = [str(s).strip() for s in (summary or []) if str(s).strip()][:3]
    body = str(obj.get("body") or obj.get("content") or "").strip()
    if not title or not body:
        raise CandidateError("title 또는 body 누락")
    return {"title": title, "description": desc, "summary": summary, "body": body}


def gate(cand: dict, item: dict) -> list:
    """결정적 품질 게이트 — 위반 목록을 돌려준다(빈 목록이면 통과)."""
    v: list = []
    title, desc, summary, body = cand.get("title", ""), cand.get("description", ""), cand.get("summary") or [], cand.get("body", "")
    if not (8 <= len(title) <= 80):
        v.append(f"제목 길이 {len(title)}자(8~80자 필요)")
    if not (30 <= len(desc) <= 160):
        v.append(f"description 길이 {len(desc)}자(30~160자 필요)")
    if len(summary) != 3:
        v.append(f"summary가 {len(summary)}줄(정확히 3줄 필요)")
    for i, s in enumerate(summary, 1):
        if len(s) > 60:
            v.append(f"summary {i}줄이 {len(s)}자(60자 이하 필요)")
    if not body.lstrip().startswith("## "):
        v.append("본문이 '## ' 소제목으로 시작하지 않음")
    hs = base.headings(body)
    if not (6 <= len(hs) <= 14):
        v.append(f"## 소제목이 {len(hs)}개(6~14개 필요)")
    if not any("자주 묻는 질문" in h for h in hs):
        v.append("## 자주 묻는 질문 섹션 없음")
    has_table = bool(_TABLE_SEP_RE.search(body))
    has_list = bool(_LIST_RE.search(body))
    if not (has_table or has_list):
        v.append("비교 표(|) 또는 체크리스트/목록 1개 이상 필요")
    if item.get("section") != "fortune" and not _SOURCE_LINK_RE.search(body):
        v.append("본문에 공식 출처 https 링크([기관명](https://...)) 1개 이상 필요")
    if "![" in body or "<img" in body.lower() or "<figure" in body.lower():
        v.append("본문에 이미지 줄/태그 금지(사이트가 자동 삽입)")
    chars = base.body_char_count(body)
    if chars < int(item.get("min_body_chars") or 1800):
        v.append(f"본문 분량 {chars}자(하한 {item.get('min_body_chars')}자 미달)")
    searchable = f"{title}\n{desc}\n{body}"
    for w in _CLICHE_HARD:
        if w in searchable:
            v.append(f"AI 상투어 사용: '{w}'")
    for w in _META_LEAK:
        if w in searchable:
            v.append(f"AI 작업 지시·메타 문구 노출: '{w}'")
    # 팩트 가드: 숫자·날짜·금액·비율은 원본과 정확히 일치(유실·추가 0), URL은 '원본/공식 source_url 밖의 새 URL'만 금지
    cand_text = candidate_text(cand)
    diff = facts.compare_facts(item_text(item), cand_text, require_all_original=True, forbid_new=True)
    if diff["lost"]:
        v.append("팩트 훼손(원본 숫자·날짜 유실/변경): " + ", ".join(facts.format_token(t) for t in diff["lost"][:6]))
    if diff["added"]:
        msg = "팩트 훼손(원본에 없는 숫자·날짜 추가): " + ", ".join(facts.format_token(t) for t in diff["added"][:6])
        hints = facts.sign_hints(item_text(item), diff["added"])
        if hints:
            msg += " — " + "; ".join(hints[:3])
        v.append(msg)
    if diff["added_urls"]:
        v.append("팩트 훼손(원본에 없는 URL 추가): " + ", ".join(diff["added_urls"][:3]))
    missing_keep = [k for k in (item.get("must_keep") or ()) if k and k not in cand_text]
    if missing_keep:
        v.append("고정 요소 누락: " + ", ".join(missing_keep[:6]))
    return v


# ---------------------------------------------------------------- 프롬프트
def writer_prompt(item: dict, best: dict, feedback: list, golden_block: str, turn: int) -> str:
    fb = "\n".join(f"- {x}" for x in (feedback or [])[:10]) or "- (첫 회전 — 아래 원고를 더 좋게 다듬어라)"
    gb = f"\n{golden_block}\n" if golden_block else ""
    original_json = json.dumps(best, ensure_ascii=False)
    src_url = str(item.get("source_url") or "").strip()
    src_org = str(item.get("source_org") or "공식 안내").strip() or "공식 안내"
    src_block = ("\n[공식 출처 링크 — 본문에 반드시 1개 이상 마크다운 링크로 넣는다]\n"
                 f"- 기관: {src_org}\n- URL: {src_url}\n"
                 f"- 형식 예: [{src_org}]({src_url})  (이미 본문에 있으면 그대로 유지)\n"
                 "- 원고에 있는 URL만 쓸 수 있고 새 URL은 만들지 않는다.\n") if src_url else ""
    return f"""너는 생활콕(koktip.com) 생활·알뜰·세금·경제 블로그의 베테랑 편집장이다.
아래 [현재 원고]를 '사람이 직접 쓴 글'처럼 더 자연스럽고 읽고 싶게, 그러나 팩트는 한 치도 바꾸지 말고 다듬어라.
이번은 자가 개선 {turn}회전이다.
{gb}
[절대 지킬 것 — 팩트 가드]
- 현재 원고에 있는 모든 숫자·날짜·금액·비율·기온·기관명·공식 URL·법률/세금 조건은 하나도 바꾸지도, 지우지도, 새로 지어내지도 않는다.
- '영하 12도'·'이상'·'이하'처럼 조건어·부호가 붙은 숫자는 조건어·부호까지 그대로 옮긴다('영하 12도'를 '12도'로 쓰면 반려).
- 원고에 없는 숫자·날짜·금액·비율은 절대 추가하지 않는다. 새 숫자가 필요하면 쓰지 말고 문장으로 풀어 쓴다.
- 공식 출처 링크([기관명](https://...))는 그대로 유지한다. 이미지 줄(![...])·<img>·<figure>는 쓰지 않는다.
{src_block}

[품질 기준 — 100점 채점 5축]
1) 사람 말투: AI 상투어('결론적으로', '살펴보겠습니다', '이처럼', '뿐만 아니라' 등)·번역투·기계적 나열을 없앤다.
2) 자연스러움: 어색한 조사·띄어쓰기·명사 나열·억지 문장을 고쳐 한국어가 매끄럽게 읽히게 한다.
3) 가독성: 문장은 30~45자 안팎으로 짧게 끊고, 문단은 2~3문장마다 빈 줄로 구분한다. ## 소제목 구간은 300~430자 안팎.
4) 흥미도: 첫 문장부터 핵심 사실·구체 사례로 바로 들어가 끝까지 읽게 한다. 공허한 도입·마무리 filler를 지운다.
5) 클릭 유도: 제목은 실제 검색 질의형 롱테일을 앞에 두고 대상·혜택·숫자·기한을 보여 주는 25~42자 클릭형(과장·낚시 금지). description은 30~160자.

[형식 규칙]
- 출력 JSON: {{"title": "...", "description": "...", "summary": ["줄1","줄2","줄3"], "body": "## ..."}}
- summary는 정확히 3줄(각 60자 이하, 해요체 자연스러운 문장).
- body는 반드시 '## ' 소제목으로 시작하고 ## 소제목 7~9개 + '## 자주 묻는 질문' 1개(### Q1. 형식 3~5개), 비교 표(|) 또는 체크리스트/목록 1개 이상, 공식 출처 링크 1개 이상을 갖춘다.
- 본문 분량은 독자 글자 수 {int(item.get('min_body_chars') or 1800)}자 이상(가능하면 3,000~3,600자). 모자라면 같은 말을 반복하지 말고 절차·확인 방법·체크리스트·주의사항을 새 문장으로 보탠다.
- 기준일·면책·출처 박스·이미지 줄은 본문에 쓰지 않는다.

[직전 비평에서 고칠 점]
{fb}

[현재 원고 JSON — 원문 그대로의 팩트 기준]
{original_json}

이제 개선한 최종 원고 JSON 하나만 출력하라(코드 펜스·설명 금지)."""


def critic_focus() -> str:
    return ("생활콕 블로그 글: 제목·요약 3줄·본문 전체를 함께 본다. 모바일 가독성(문단·문장 길이), "
            "사람 말투, 공식 정보 글다운 신뢰감, 검색 클릭을 부르는 제목을 중점 채점한다.")


# ---------------------------------------------------------------- 황금 포맷
def golden_template(best: dict, item: dict, meta: dict, strengths: list, cautions: list) -> dict:
    body = str(best.get("body") or "")
    hs = base.headings(body)
    stats = base.sentence_metrics(body)
    stats["body_chars"] = base.body_char_count(body)
    opening = base.first_sentences(body, 2)
    pattern = {
        "title_example": best.get("title"),
        "title_rule": "검색 질의형 롱테일을 앞에, 대상·혜택·숫자·기한을 담은 25~42자 클릭형. 날짜 나열·과장·낚시 금지.",
        "summary_example": list(best.get("summary") or []),
        "summary_rule": "정확히 3줄: ① 대상·조건 ② 핵심 수치·결론 ③ 다음 행동. 각 60자 이하 해요체.",
        "structure": hs,
        "opening_pattern": opening,
        "stats": {
            "body_chars": stats["body_chars"], "sentences": stats["sentences"],
            "avg_sentence_chars": stats["avg_sentence_chars"], "paragraphs": stats["paragraphs"],
            "headings": len(hs),
        },
        "strengths": list(strengths or [])[:4],
        "cautions": list(cautions or [])[:4],
    }
    block_lines = [
        f"- 제목 예시: {best.get('title')}",
        f"- 요약 3줄 예시: {' / '.join(best.get('summary') or [])}",
        f"- 본문 뼈대(## 소제목 {len(hs)}개): " + " → ".join(hs[:10]),
        f"- 첫 문단 시작 방식: {base.clip(opening, 120)}",
        f"- 문장·문단: 평균 문장 {stats['avg_sentence_chars']}자, 문단 {stats['paragraphs']}개, 본문 {stats['body_chars']}자",
    ]
    if strengths:
        block_lines.append("- 이 글이 높은 점수를 받은 강점: " + " / ".join(str(s) for s in strengths[:3]))
    if cautions:
        block_lines.append("- 같은 실수 주의: " + " / ".join(str(s) for s in cautions[:3]))
    return {
        "sector": SECTOR, "source_item": item["id"],
        "baseline_score": meta.get("baseline_score"), "best_score": meta.get("best_score"),
        "turns": meta.get("turns"), "target_met": bool(meta.get("target_met")),
        "graduated_at": meta.get("graduated_at"),
        "pattern": pattern,
        "prompt_block": "\n".join(block_lines),
        "stats": stats,
        "example": base.clip(f"{best.get('title')} | " + body, 700),
    }


# ---------------------------------------------------------------- 저장소 산출물
def dump_markdown(item: dict, best: dict, meta: dict) -> str:
    front = dict(item.get("front") or {})
    lines = ["---", f"title: {_yaml_str(best.get('title'))}", f"description: {_yaml_str(best.get('description'))}"]
    for key in ("date", "updated", "year"):
        if key in front and not isinstance(front[key], list):
            lines.append(f"{key}: {front[key]}")
    lines.append("summary:")
    for s in best.get("summary") or []:
        lines.append(f"  - {_yaml_str(s)}")
    for k, val in front.items():
        if k in ("title", "description", "date", "updated", "year", "summary"):
            continue
        if isinstance(val, list):
            lines.append(f"{k}:")
            for it in val:
                lines.append(f"  - {_yaml_str(it)}")
        else:
            lines.append(f"{k}: {val}")
    lines.append(f"autoimprove_score: {meta.get('best_score')}")
    lines.append(f"autoimprove_turns: {meta.get('turns')}")
    lines += ["---", "", str(best.get("body") or "").strip(), ""]
    return "\n".join(lines)


def write_outputs(repo_root: Path, item: dict, best: dict, template: dict, meta: dict) -> list:
    out_dir = repo_root / config.IMPROVED_DIR / SECTOR
    out_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / f"{item['id']}.md"
    meta_path = out_dir / f"{item['id']}.meta.json"
    md_path.write_text(dump_markdown(item, best, meta), encoding="utf-8")
    record = {
        "sector": SECTOR, "id": item["id"], "source_path": item.get("source_path"),
        "title": best.get("title"), "baseline_score": meta.get("baseline_score"),
        "best_score": meta.get("best_score"), "turns": meta.get("turns"),
        "target_met": meta.get("target_met"), "graduated_at": meta.get("graduated_at"),
        "template": f"{config.GOLDEN_DIR}/{SECTOR}.json",
        "note": "자가 개선 루프가 다듬은 추가·대기 초안 — 발행 전 validate_post 재검증 필요",
    }
    meta_path.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    return [md_path.relative_to(repo_root).as_posix(), meta_path.relative_to(repo_root).as_posix()]


def status_line(cand: dict) -> str:
    return f"title={base.clip(cand.get('title', ''), 60)!r} body={base.body_char_count(cand.get('body', ''))}자"
