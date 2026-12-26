#!/usr/bin/env python3
"""생활콕 2단계 글 생성 파이프라인 — LG EXAONE 초안 → Gemini 검수·정제 → validate_post.

- 팩트 카드(plan JSON)의 공식 수치·출처만 사용한다.
- 두 단계 모두 환경변수 기반 프로바이더 추상화(scripts/writers/llm.py)를 쓰며,
  키가 없으면 로컬 AI/다른 무료 프로바이더로 폴백한다.
- 결과: content/<section>/<slug>.md, 실행 기록: scripts/writers/runs/<timestamp>-<slug>.json

사용법:
    python3 scripts/writers/generate.py --plan scripts/writers/plans/2026-12-24/01-xxx.json
    python3 scripts/writers/generate.py --all
    python3 scripts/writers/generate.py --plan ... --review-only   # 기존 글을 Gemini로 다시 마감
    python3 scripts/writers/generate.py --plan ... --no-write      # 검증만
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
if str(SCRIPTS_DIR / "writers") not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR / "writers"))

import validate_post  # noqa: E402
from markdown_lite import parse_front_matter  # noqa: E402
import llm  # noqa: E402
from media import pipeline as media_pipeline  # noqa: E402

KST = timezone(timedelta(hours=9))
BANNED = ", ".join(validate_post.AI_CLICHE_PHRASES)
RUNS_DIR = SCRIPTS_DIR / "writers" / "runs"

# 카테고리별 목표 분량(공백 포함, FAQ·출처 박스 제외) — 검증 하한 위에 넉넉히 잡은 목표 기준
# 정보·지원금·세금·달력·일정·도구 가이드 3,000~3,600자(하한 1,800자), 운세·꿈해몽 2,400~3,000자(하한 1,600자)
TARGET_CHARS = {
    "calendar": (3000, 3600), "subsidy": (3000, 3600), "schedule": (3000, 3600),
    "trend": (3000, 3600), "tools": (3000, 3600), "fortune": (2400, 3000),
}


def target_chars_label(section: str, plan: dict | None = None) -> str:
    tc = (plan or {}).get("target_chars")
    if isinstance(tc, (list, tuple)) and len(tc) == 2:
        lo, hi = int(tc[0]), int(tc[1])
    else:
        lo, hi = TARGET_CHARS.get(section, (3000, 3600))
    return f"{lo:,}~{hi:,}자"

GUIDE_SUMMARY = """[생활콕 글쓰기 표준 요약]
- 고정 5단 뼈대:
  ① 한눈에 결론(front matter summary 정확히 3줄: 대상·조건 / 핵심 수치·결론 / 예외·다음 행동, 각 60자 이내)
  ② 본문: ## 소제목 본문 7~9개 + 맨 끝 FAQ 1개(총 8~10개, FAQ 소제목 포함) + 비교 표(|) 또는 체크리스트(- / 1.) 1개 이상 + 공식 출처 https 링크 1개 이상
  ③ 올해 변경 포인트·주의사항: 달라진 점, 마감·자격·중복·환수 등 함정
  ④ 자주 묻는 질문(FAQ): 본문에 ## 자주 묻는 질문 아래 ### Q1. ... 형식 3~5개, 답은 1~3문장
  ⑤ 공식 출처·기준일·확인일·재검토일·면책은 글 하단에 사이트가 자동 표시하므로 본문에 출처 박스·면책 문단·기준일 머리말을 따로 만들지 말 것(단, 본문에 공식 출처 링크 1개는 넣는다)
- 분량(공백 포함, FAQ 제외): 정보·지원금·세금·달력·일정·도구 가이드 3,000~3,600자, 운세·꿈해몽 2,400~3,000자. 검증 하한(정보 1,800자·운세/도구 1,600자)보다 넉넉하게, 1차 초안부터 목표 하한을 넘겨 쓴다.
- H2 간격: 각 ## 소제목 구간은 300~430자. 어떤 구간도 450자를 넘기지 않는다. 3,000자 이상이면 본문 소제목을 8개 안팎으로 잡는다.
- 모바일 가독성:
  · 한 문장은 30~45자 안팎(평균 55자 이하). 50자를 넘기면 두 문장으로 나눈다.
  · 한 문단은 2~3문장(모바일 2~5줄, 300자 이하)마다 빈 줄로 확실히 구분한다.
  · 목록 항목은 1~2문장, 표는 2~4열로 간결하게.
  · 숫자·단위 표기 통일(예: 10,700원, 3.5%, 2027-01-01).
- 어미 톤(전면 존댓말): 모든 문장은 존댓말로 쓴다. 평서형(~다. ~한다. ~이다.)은 금지한다. calendar·subsidy·schedule·tools는 합니다체, trend·fortune은 해요체로 한 글 안에서 통일한다. 인용·법령만 예외 표시.
- 알맹이 있게: 실제 절차, 조건별 비교표, 신청 방법, 주의사항, 2026~2027년 변경 포인트를 채워 목표 분량이 자연스럽게 나오게 한다. 억지 늘리기·상투어 금지.
- AI 상투어 금지(제목·설명·본문 전체에서 되도록 쓰지 말 것): __BANNED__
- 금지: 번역투("~에 대해", "~를 통해", "~에 의해"), 과장·광고 문구, 원문 복사, 팩트 카드에 없는 숫자·날짜·기관명·제도 만들기, 이전 연도 상수 값, 미확정 상수 숫자.
- 소제목-본문 일치: 각 ## 소제목은 바로 아래 첫 문단의 대상(은행·상품·제도)과 정확히 대응한다. '## 케이뱅크 궁금한 적금 …' 아래에 농협은행처럼 다른 은행 문단을 끼워 넣지 않는다. 대상별 내용은 그 대상의 소제목 아래에만 쓴다.
- AI 작업 지시 문구 금지: '팩트 카드'·'프롬프트'·'작성 지침'·'가이드라인'·'검증기' 같은 내부 지시 용어와 '팩트 카드에 없는 내용은 임의로 해석하지 않는다' 같은 메타 설명을 제목·설명·본문에 쓰지 않는다(즉시 반려).
- 이미지 금지: 사진·도표는 사이트 파이프라인이 자동으로 삽입한다. 본문에 이미지 줄(![설명](경로))이나 <img>·<figure> 태그를 직접 쓰지 말고, /assets/images/posts/lead-image.png 같은 임의 이미지 경로를 지어내지 않는다(즉시 반려).
- 톤: 담백하고 실용적인 전문가 톤. 사람이 직접 쓴 한국어 존댓말. 친근하되 가볍지 않게.""".replace("__BANNED__", BANNED)


def now_kst() -> datetime:
    return datetime.now(KST)


def load_plan(path: Path) -> dict:
    plan = json.loads(Path(path).read_text(encoding="utf-8"))
    for k in ("slug", "section", "title", "description", "date", "updated", "year", "facts"):
        if k not in plan:
            raise ValueError(f"plan 필수 키 누락: {k} ({path})")
    return plan


def fact_card(plan: dict) -> str:
    lines = [
        f"[팩트 카드]",
        f"- 섹션: {plan['section']}",
        f"- 기준 연도: {plan['year']}",
        f"- 공식 발표 기관: {plan.get('source_org', '')}",
        f"- 공식 출처 URL: {plan.get('source_url', '')}",
        f"- 자료 확인일: {plan.get('retrieved_at', '')} / 재검토 예정일: {plan.get('review_date', '')}",
        f"- 제목 초안(다듬어도 되지만 길이 8~80자, 핵심 유지): {plan['title']}",
        f"- 설명 초안(다듬어도 되지만 길이 30~160자): {plan['description']}",
        "",
        "[반드시 지킬 사실 — 여기 없는 숫자·날짜·기관명은 새로 만들지 말 것]",
    ]
    for i, f in enumerate(plan.get("facts") or [], 1):
        lines.append(f"{i}. {f}")
    if plan.get("outline"):
        lines.append("")
        lines.append("[구성 힌트]")
        for o in plan["outline"]:
            lines.append(f"- {o}")
    if plan.get("faq"):
        lines.append("")
        lines.append("[FAQ 질문 힌트 — 자연스럽게 다듬어 3~5개]")
        for q in plan["faq"]:
            lines.append(f"- {q}")
    if plan.get("notes"):
        lines.append("")
        lines.append("[추가 주의]")
        lines.append(plan["notes"])
    if plan.get("constraints"):
        lines.append("")
        lines.append("[검증기 제약]")
        for c in plan["constraints"]:
            lines.append(f"- {c}")
    return "\n".join(lines)


JSON_SPEC = """출력은 오직 JSON 객체 하나만. 코드 펜스·설명·인사말 금지.
형식: {"title": "제목", "description": "요약", "summary": ["대상·조건", "핵심 수치·결론", "예외·다음 행동"], "body": "마크다운 본문"}
- summary는 정확히 3줄(각 60자 이내)로 쓴다. 줄을 줄이거나 늘리지 않는다.
- body는 반드시 "## " 소제목으로 시작하거나 첫 "## " 소제목을 포함한다. front matter(---)는 넣지 않는다.
- body 안의 표는 마크다운 파이프(|) 문법만 사용한다. HTML 태그 금지.
- body 안에 이미지 줄(![설명](경로))이나 <img>·<figure> 태그를 새로 쓰지 않는다. 사진·도표는 사이트가 자동 삽입한다. /assets/images/posts/lead-image.png 같은 임의 이미지 경로가 보이면 지운다. (2차 검수에서는 파이프라인이 이미 넣은 이 글의 /assets/images/posts/<slug>/ 경로 사진·도표 줄만 그대로 둔다.)
- body 안에 "사이트 출처 박스"·면책 문단·기준일 머리말을 따로 만들지 않는다(사이트가 자동으로 붙인다)."""


def draft_prompt(plan: dict) -> str:
    target = target_chars_label(plan.get("section", ""), plan)
    return f"""너는 대한민국 생활·금융·정책 정보를 10년 넘게 취재해 온 전문 기자다.
아래 팩트 카드만 근거로 생활콕 블로그 글의 1차 초안을 한국어로 작성하라.

{GUIDE_SUMMARY}

{fact_card(plan)}

[작성 지시 — 검증기 1차 통과 체크리스트]
1. 고정 5단 뼈대를 그대로 따른다. ① 한눈에 결론은 front matter summary 정확히 3줄(각 60자 이내)로 정리한다.
2. ## 소제목은 본문 7~9개 + 맨 끝 ## 자주 묻는 질문 1개(총 8~10개). 그중 최소 한 곳에 비교 표(|) 또는 체크리스트 목록을 넣는다. calendar·subsidy·tools 글은 비교 표(|)가 필수다.
3. 각 ## 소제목 구간은 300~430자로 고르게 나누고, 어떤 구간도 450자를 넘기지 않는다. 문장은 30~45자 안팎(평균 55자 이하)으로 짧게 끊고, 문단은 2~3문장(300자 이하)마다 빈 줄로 구분한다.
4. 팩트 카드의 숫자·날짜·기관명·출처를 정확히 지킨다. 팩트 카드에 없는 수치·날짜·제도는 쓰지 않는다. 이전 연도 상수 값은 쓰지 말고, 미확정 상수는 숫자 없이 '확인 필요'로만 쓴다.
5. 본문 {target} 분량(공백 포함, FAQ 제외)으로 1차 초안부터 목표 하한을 200자 이상 넘겨 쓴다. 모자라면 절차·조건별 비교·주의사항·체크리스트·예시로 채우고, 억지로 늘리지 않는다.
6. ## 자주 묻는 질문 아래 ### Q1. ... 형식으로 3~5개, 답은 1~3문장으로 쓴다.
7. 본문에 공식 출처 https 링크를 1개 이상 넣는다(운세 글은 제외).
8. 제목은 8~80자, description은 30~160자.
9. AI 상투어 금지 목록의 표현을 제목·설명·본문 어디에도 쓰지 않는다.
10. 어미는 카테고리 기준 톤(합니다체 또는 해요체)으로 한 글 안에서 통일하고, 평서형 종결(~다. ~한다. ~이다.)은 쓰지 않는다.
11. 이미지 줄(![설명](경로))과 <img>·<figure> 태그를 본문에 절대 쓰지 않는다. 사진·도표는 사이트가 자동 삽입한다. /assets/images/posts/lead-image.png 같은 임의 이미지 경로를 넣으면 즉시 반려된다.
12. 기준일·확인일·재검토일·출처 박스·면책 문단은 사이트가 자동으로 붙이므로 본문에 따로 쓰지 않는다.
13. ## 소제목과 바로 아래 첫 문단은 같은 대상을 다룬다. '## 케이뱅크 궁금한 적금 …' 아래에 다른 은행(농협은행 등) 문단을 넣는 식의 소제목-본문 불일치를 만들지 않는다. 한 대상의 내용은 그 대상의 소제목 아래에만 쓴다.
14. '팩트 카드'·'프롬프트'·'작성 지침'·'가이드라인'·'검증기' 같은 AI 작업 지시 용어와 '팩트 카드에 없는 내용은 임의로 해석하지 않는다' 같은 메타 설명을 본문·제목·설명에 쓰지 않는다.

{JSON_SPEC}"""


def review_prompt(plan: dict, draft: dict, errors: list[str] | None = None) -> str:
    target = target_chars_label(plan.get("section", ""), plan)
    err_block = ""
    if errors:
        err_block = "\n[검증기에서 잡힌 오류 — 반드시 모두 고쳐라]\n" + "\n".join(f"- {e}" for e in errors) + "\n"
    return f"""너는 생활콕의 최종 편집자다. 아래 1차 초안을 모바일 가독성과 문장 품질 기준으로 최종 마감하라.

{GUIDE_SUMMARY}

{fact_card(plan)}

[1차 초안 JSON]
{json.dumps(draft, ensure_ascii=False)}
{err_block}
[최종 마감 지시 — 검증기 1차 통과 체크리스트]
1. 사실·숫자·날짜·기관명은 팩트 카드와 정확히 일치시킨다. 새로운 사실을 추가하지 않는다.
2. 긴 문장은 30~45자 안팎으로 나누고(평균 55자 이하), 문단은 2~3문장(300자 이하)마다 빈 줄로 확실히 구분한다.
3. AI 상투어·번역투·어색한 띄어쓰기·조사 반복을 지우고 자연스러운 한국어 존댓말로 다듬는다. AI 상투어 금지 목록은 제목·설명·본문에서 0건이어야 한다.
4. summary 정확히 3줄(각 60자 이내), 제목 8~80자, description 30~160자.
5. 5단 뼈대(결론 3줄 → ## 소제목 → 변경·주의 → FAQ 3~5개)와 카테고리 존댓말 톤(합니다체/해요체, 평서형 0건)을 유지한다.
6. ## 소제목은 본문 7~9개 + FAQ 1개(총 8~10개), 각 ## 소제목 구간은 300~430자(어떤 구간도 450자 초과 금지)로 맞춘다.
7. 본문 분량(공백 포함, FAQ 제외)을 {target} 안팎으로 맞춘다. 모자라면 절차·비교 기준·주의사항·체크리스트를 보강하고, 넘치면 긴 구간을 나누거나 덜어낸다.
8. 표(|) 또는 체크리스트 1개 이상(calendar·subsidy·tools는 표 필수), FAQ 3~5개, 본문 공식 출처 https 링크 1개 이상(운세 제외)을 유지한다.
9. body에 이미지 줄·<img>·<figure>를 새로 넣지 않는다. 초안에 있던 이미지 줄 중 이 글의 /assets/images/posts/<slug>/ 경로가 아닌 임의 경로(예: /assets/images/posts/lead-image.png)는 모두 지운다.
10. 검증기 오류가 있으면 전부 해결한다. 특히 금지 문구는 같은 뜻의 다른 표현으로 바꾼다.
11. ## 소제목과 바로 아래 첫 문단의 대상(은행·상품·제도)이 일치하는지 확인한다. 다른 대상의 문단이 끼어 있는 소제목-본문 불일치는 제자리로 옮기거나 소제목을 본문에 맞게 고친다.
12. 본문·제목·설명에 '팩트 카드'·'프롬프트'·'작성 지침'·'가이드라인'·'검증기' 같은 AI 작업 지시·메타 문구가 남아 있으면 그 문장을 지우고 자연스러운 확인 안내로 바꾼다.

{JSON_SPEC}"""


def parse_llm_json(text: str) -> dict:
    t = (text or "").strip()
    t = re.sub(r"^```(?:json)?\s*", "", t, flags=re.I)
    t = re.sub(r"\s*```$", "", t)
    start = t.find("{")
    end = t.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("JSON 객체를 찾지 못했습니다")
    raw = t[start:end + 1]
    try:
        # 모델이 문자열 안에 줄바꿈·탭을 이스케이프 없이 넣는 경우가 있어 strict=False로 읽는다.
        obj = json.loads(raw, strict=False)
    except Exception:
        # 후행 쉼표 제거 등 흔한 오류 보정
        fixed = re.sub(r",\s*([}\]])", r"\1", raw)
        obj = json.loads(fixed, strict=False)
    if not isinstance(obj, dict):
        raise ValueError("JSON 최상위가 객체가 아닙니다")
    for k in ("title", "description", "body"):
        if not isinstance(obj.get(k), str) or not obj[k].strip():
            raise ValueError(f"JSON 필드 누락: {k}")
    summary = obj.get("summary")
    if not isinstance(summary, list):
        summary = []
    summary = [str(x).strip() for x in summary if str(x).strip()]
    return {"title": obj["title"].strip(), "description": obj["description"].strip(),
            "summary": summary, "body": obj["body"].strip()}


def yaml_quote(s: str) -> str:
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'


def front_matter(plan: dict, title: str, description: str, summary: list[str] | None = None,
                 cover_image: str | None = None) -> str:
    lines = ["---", f"title: {yaml_quote(title)}", f"description: {yaml_quote(description)}",
             f"date: {plan['date']}", f"updated: {plan['updated']}", f"year: {plan['year']}"]
    if summary:
        lines.append("summary:")
        for item in summary:
            lines.append(f"  - {yaml_quote(item)}")
    for k in ("source_org", "source_url", "retrieved_at", "review_date"):
        if plan.get(k):
            lines.append(f"{k}: {plan[k]}")
    if cover_image:
        lines.append(f"cover_image: {cover_image}")
    lines.append("---")
    return "\n".join(lines) + "\n\n"


def lint_metrics(body: str) -> dict:
    paragraphs = [p for p in re.split(r"\n\s*\n", body.strip()) if p.strip() and not p.strip().startswith(("#", "|", ">", "-", "1."))]
    sentences = [s for s in re.split(r"(?<=[.!?다요])\s+", re.sub(r"\n+", " ", body)) if s.strip()]
    sent_lens = [len(s.strip()) for s in sentences]
    long_sentences = sum(1 for n in sent_lens if n > 80)
    para_sent_counts = []
    for p in paragraphs:
        cnt = len([s for s in re.split(r"(?<=[.!?])\s+", p) if s.strip()])
        para_sent_counts.append(cnt)
    long_paragraphs = sum(1 for c in para_sent_counts if c > 4)
    return {
        "chars": len(body), "paragraphs": len(paragraphs), "sentences": len(sent_lens),
        "avg_sentence_len": round(sum(sent_lens) / len(sent_lens), 1) if sent_lens else 0,
        "long_sentences_over_80": long_sentences, "paragraphs_over_4_sentences": long_paragraphs,
    }


def attach_media(plan: dict, art: dict) -> str:
    """생성 글이 저장되기 전에 대표 이미지·본문 도표를 만들고 이미지 줄을 넣는다(멱등).

    - data/media_specs.json에 큐레이션 스펙이 있으면 사용하고, 없으면 제목·요약으로 자동 스펙.
      plan["media"]로 cover/diagram 일부를 직접 지정할 수도 있다.
    - 돌려주는 값은 front matter에 넣을 cover_image 경로.
    """
    front = {
        "title": art.get("title", ""), "description": art.get("description", ""),
        "summary": art.get("summary") or [], "date": plan.get("date", ""),
        "updated": plan.get("updated", ""), "year": str(plan.get("year", "")),
    }
    res = media_pipeline.attach_post(ROOT, plan["section"], plan["slug"], front, art["body"],
                                     spec=plan.get("media") or None)
    art["body"] = res["body"]
    return res["cover_image"]


def validate_article(plan: dict, art: dict, constants: list[dict], cover_image: str | None = None) -> list[str]:
    front = {
        "title": art["title"], "description": art["description"], "date": plan["date"],
        "updated": plan["updated"], "year": str(plan["year"]),
    }
    for k in ("source_org", "source_url", "retrieved_at", "review_date"):
        if plan.get(k):
            front[k] = plan[k]
    if art.get("summary"):
        front["summary"] = art["summary"]
    if cover_image:
        front["cover_image"] = cover_image
    return validate_post.validate_text(front, art["body"], constants, section=plan["section"], name=plan["slug"], root=ROOT)


def read_existing(plan: dict) -> dict | None:
    p = ROOT / "content" / plan["section"] / f"{plan['slug']}.md"
    if not p.is_file():
        return None
    front, body = parse_front_matter(p.read_text(encoding="utf-8"))
    summary = front.get("summary") if isinstance(front.get("summary"), list) else []
    return {"title": front.get("title", ""), "description": front.get("description", ""),
            "summary": summary, "body": body.strip()}


def _stash_rejected_draft(plan: dict, art: dict, record: dict, cover_image: str | None = None) -> None:
    """검증·검수에서 반려된 초안을 라이브(content/) 밖 스테이징에 남긴다.

    daily_pipeline이 record["rejected_draft"] 파일을 `drafts/rejected/{date}/{slug}.md`로
    옮겨 plan·반려 사유 메타와 함께 보관한다. 실패해도 원래 반려 흐름은 막지 않는다.
    """
    try:
        date = str(plan.get("date") or "").strip() or now_kst().strftime("%Y-%m-%d")
        slug = Path(str(plan.get("slug") or "draft")).name
        d = SCRIPTS_DIR / "writers" / "drafts" / date
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"{slug}.rejected.md"
        text = front_matter(plan, art["title"], art["description"], art.get("summary"),
                            cover_image=cover_image) + art["body"].strip() + "\n"
        p.write_text(text, encoding="utf-8")
        try:
            record["rejected_draft"] = str(p.relative_to(ROOT))
        except ValueError:
            record["rejected_draft"] = str(p)
    except Exception as e:  # noqa: BLE001 — 초안 보관 실패로 반려 처리를 막지 않는다
        record["rejected_draft_error"] = f"{type(e).__name__}: {e}"


def generate_one(plan_path: Path, *, review_only: bool = False, no_write: bool = False, force: bool = False, draft_file: Path | None = None) -> dict:
    plan = load_plan(plan_path)
    constants = validate_post.load_constants()
    started = now_kst()
    record = {
        "slug": plan["slug"], "section": plan["section"], "plan": str(plan_path),
        "started_at": started.isoformat(timespec="seconds"), "steps": [], "ok": False,
    }
    target = ROOT / "content" / plan["section"] / f"{plan['slug']}.md"
    if target.exists() and not force and not review_only and not no_write:
        record["error"] = "이미 글이 있습니다(--force로 덮어쓰기)"
        return record

    art = None
    if draft_file is not None:
        # 외부(예: EXAONE 느린 응답을 따로 받아 둔 파일)에서 1차 초안 JSON을 읽는다.
        try:
            art = parse_llm_json(draft_file.read_text(encoding="utf-8"))
            art = validate_post.sanitize_article(art, plan["section"])
            record["steps"].append({"step": "draft", "ok": True, "provider": "saved_draft", "model": str(draft_file.name)})
        except Exception as e:
            record["error"] = f"저장된 초안 JSON 파싱 실패: {e}"
            return record
    elif review_only:
        art = read_existing(plan)
        if not art:
            record["error"] = "기존 글이 없어 --review-only 불가"
            return record
        art = validate_post.sanitize_article(art, plan["section"])
        record["steps"].append({"step": "load_existing", "ok": True})
    else:
        res = llm.call("draft", draft_prompt(plan), max_tokens=8000)
        record["steps"].append({"step": "draft", "ok": res.get("ok"), "provider": res.get("provider"),
                                "model": res.get("model"), "sec": res.get("sec"), "error": res.get("error"),
                                "attempts": res.get("attempts")})
        if not res.get("ok"):
            record["error"] = "1차 초안 생성 실패: " + json.dumps(res.get("attempts"), ensure_ascii=False)[:400]
            return record
        try:
            art = parse_llm_json(res["text"])
        except Exception as e:
            record["error"] = f"1차 초안 JSON 파싱 실패: {e}"
            record["raw_preview"] = res["text"][:500]
            return record
        art = validate_post.sanitize_article(art, plan["section"])

    # 이미지 파이프라인: 대표 이미지·본문 도표 생성 + 본문 이미지 줄 삽입 (검증 전에 실제 파일 기준으로)
    cover_image: str | None = None
    try:
        cover_image = attach_media(plan, art)
        record["steps"].append({"step": "media", "ok": True, "cover": cover_image})
    except Exception as e:  # noqa: BLE001
        record["media_error"] = f"{type(e).__name__}: {e}"
    errors = validate_article(plan, art, constants, cover_image=cover_image)
    record["draft_errors"] = errors[:]
    record["draft_warnings"] = validate_post.cliche_warnings(
        {"title": art["title"], "description": art["description"]}, art["body"])
    record["draft"] = {"title": art["title"], "description": art["description"], "chars": len(art["body"])}

    # 2차: Gemini 검수·정제 + 검증 오류 수정(최대 5회 — 무인 Actions에서 일시적 상투어·분량 실패를 더 끈질기게 고친다)
    # 1차 검수부터 초안 검증 오류를 알려 줘서 분량·H2 간격·상투어를 한 번에 고치게 한다.
    for attempt in range(1, 6):
        prompt = review_prompt(plan, art, errors or None)
        res = llm.call("review", prompt, max_tokens=8000)
        record["steps"].append({"step": f"review_{attempt}", "ok": res.get("ok"), "provider": res.get("provider"),
                                "model": res.get("model"), "sec": res.get("sec"), "error": res.get("error"),
                                "attempts": res.get("attempts")})
        if not res.get("ok"):
            record["error"] = "2차 검수 실패: " + json.dumps(res.get("attempts"), ensure_ascii=False)[:400]
            if not no_write:
                _stash_rejected_draft(plan, art, record, cover_image)
            return record
        try:
            new_art = parse_llm_json(res["text"])
        except Exception as e:
            record["steps"].append({"step": f"review_{attempt}_parse", "ok": False, "error": str(e)})
            record["raw_preview"] = res["text"][:500]
            continue
        art = validate_post.sanitize_article(new_art, plan["section"])
        cover_image = attach_media(plan, art)
        errors = validate_article(plan, art, constants, cover_image=cover_image)
        record["steps"].append({"step": f"validate_{attempt}", "ok": not errors, "errors": errors[:]})
        if not errors:
            break

    record["final_errors"] = errors
    record["metrics"] = lint_metrics(art["body"])
    record["final"] = {"title": art["title"], "description": art["description"], "chars": len(art["body"])}
    if errors:
        record["error"] = "검증 실패로 저장하지 않음"
        if not no_write:
            _stash_rejected_draft(plan, art, record, cover_image)
        return record
    record["ok"] = True
    if not no_write:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(front_matter(plan, art["title"], art["description"], art.get("summary"), cover_image=cover_image)
                          + art["body"].strip() + "\n", encoding="utf-8")
        record["written"] = str(target.relative_to(ROOT))
    record["cover_image"] = cover_image
    record["finished_at"] = now_kst().isoformat(timespec="seconds")
    return record


def save_record(record: dict) -> Path:
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    ts = now_kst().strftime("%Y%m%d-%H%M%S")
    p = RUNS_DIR / f"{ts}-{record.get('slug', 'unknown')}.json"
    p.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return p


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="생활콕 2단계 글 생성 파이프라인")
    ap.add_argument("--plan", action="append", default=[], help="plan JSON 경로(반복 가능)")
    ap.add_argument("--all", action="store_true", help="scripts/writers/plans/ 아래 모든 plan 실행")
    ap.add_argument("--draft-file", default=None, help="저장된 1차 초안 JSON 파일(단일 --plan과 함께)")
    ap.add_argument("--review-only", action="store_true")
    ap.add_argument("--no-write", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--no-log", action="store_true", help="runs/ 기록 파일을 남기지 않음")
    args = ap.parse_args(argv)

    paths = [Path(p) for p in args.plan]
    if args.all:
        paths += sorted((SCRIPTS_DIR / "writers" / "plans").rglob("*.json"))
    if not paths:
        ap.error("--plan 또는 --all 이 필요합니다")
    print("[writers] providers:", json.dumps(llm.configured_providers(), ensure_ascii=False))
    failures = 0
    for p in paths:
        rec = generate_one(p, review_only=args.review_only, no_write=args.no_write, force=args.force,
                           draft_file=Path(args.draft_file) if args.draft_file else None)
        if not args.no_log:
            rp = save_record(rec)
        else:
            rp = None
        status = "OK" if rec.get("ok") else "FAIL"
        print(f"[{status}] {rec.get('section')}/{rec.get('slug')} "
              f"steps={[(s.get('step'), s.get('provider'), s.get('ok')) for s in rec.get('steps', []) if s.get('step') != 'load_existing']} "
              f"final={rec.get('final')} errors={rec.get('final_errors') or rec.get('error')}")
        if rp:
            print(f"        log: {rp.relative_to(ROOT)}")
        if not rec.get("ok"):
            failures += 1
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
