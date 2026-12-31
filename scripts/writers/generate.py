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
REVIEW_MAX_ATTEMPTS = 7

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

# 검색 유입·클릭률(CTR)을 높이는 제목 규칙(2026-12-27) — 초안·검수 프롬프트와 팩트 카드에 함께 넣는다.
TITLE_GUIDE = """- 검색 유입형 제목 규칙(초안·검수 공통):
  · 제목 앞에 날짜를 습관적으로 붙이지 않는다. '2026년 12월 27일 … 이슈/소식 … 핵심 정보 정리' 같은 날짜 나열형 기계 제목은 쓰지 않는다(연도·월 표기는 자연스러울 때만 포함).
  · 실제 검색 질의형 롱테일 키워드를 제목 앞부분에 자연스럽게 두고, 독자가 바로 눌러 보고 싶은 구체적 혜택·대상·숫자·해결책(신청 방법·조건·기간·얼마·차이)을 담는다.
  · 과장·낚시성 표현('충격', '무조건', '역대급', '경악' 등)과 AI 상투어는 금지한다.
  · 조사·연결이 자연스러운 한국어 구문으로 쓴다('A 기준과 B 조건 대처 방법'처럼 명사만 이어 붙인 어색한 제목 금지).
  · 모바일 검색 결과에서 잘리지 않게 25~42자 안팎의 실용적인 한국어 제목을 우선한다(검증 기준 8~80자는 그대로 유지)."""

GUIDE_SUMMARY = """[생활콕 글쓰기 표준 요약]
- 고정 5단 뼈대:
  ① 한눈에 결론(front matter summary 정확히 3줄: ① 대상·조건 ② 핵심 수치·결론 ③ 다음 행동 — 각 60자 이내, '~예요/~해요/~합니다'로 읽히는 자연스러운 문장. '국민 대상'·'특보 충족' 같은 명사 나열·축약 금지. ① 줄은 '~를 대상으로 해요' 같은 문구 대신 '누가·어떤 조건일 때'를 자연스럽게 풀어 쓰고, 각 줄에 가능한 한 구체적인 기관명·수치·기간을 넣어 '~확인해요'처럼 두루뭉술한 문장을 쓰지 않는다)
  ② 본문: ## 소제목 본문 7~9개 + 맨 끝 FAQ 1개(총 8~10개, FAQ 소제목 포함) + 비교 표(|) 또는 체크리스트(- / 1.) 1개 이상 + 공식 출처 https 링크 1개 이상(반드시 마크다운 링크 [기관명](https://...) 형식)
  ③ 올해 변경 포인트·주의사항: 달라진 점, 마감·자격·중복·환수 등 함정
  ④ 자주 묻는 질문(FAQ): 본문에 ## 자주 묻는 질문 아래 ### Q1. ... 형식 3~5개, 답은 1~3문장
  ⑤ 공식 출처·기준일·확인일·재검토일·면책은 글 하단에 사이트가 자동 표시하므로 본문에 출처 박스·면책 문단·기준일 머리말을 따로 만들지 말 것(단, 본문에 공식 출처 링크 1개는 넣는다)
- 분량(공백 포함, FAQ 제외): 정보·지원금·세금·달력·일정·도구 가이드 3,000~3,600자, 운세·꿈해몽 2,400~3,000자. 검증 하한(정보 1,800자·운세/도구 1,600자)보다 넉넉하게, 1차 초안부터 목표 하한을 넘겨 쓴다. 분량은 링크 URL·마크다운 기호를 뺀 '독자가 읽는 본문 글자 수'가 기준이다(긴 URL·표 기호로 분량을 채우면 검증에서 모자란다).
- H2 간격: 각 ## 소제목 구간은 300~430자. 어떤 구간도 450자를 넘기지 않는다. 3,000자 이상이면 본문 소제목을 8개 안팎으로 잡는다.
- 모바일 가독성:
  · 한 문장은 30~45자 안팎(평균 55자 이하). 50자를 넘기면 두 문장으로 나눈다.
  · 한 문단은 2~3문장(모바일 2~5줄, 300자 이하)마다 빈 줄로 확실히 구분한다.
  · 목록 항목은 1~2문장, 표는 2~4열로 간결하게. 표 구분선은 `| :--- |`으로 쓰고, 셀에는 짧은 구·숫자만 넣는다(사이트가 첫 열·긴 문장은 왼쪽, 짧은 값은 가운데, 숫자 열은 오른쪽으로 자동 정렬하고 세로 여백도 통일한다).
  · 숫자·단위 표기 통일(예: 10,700원, 3.5%, 2027-01-01).
- 어미 톤(전면 존댓말): 모든 문장은 존댓말로 쓴다. 평서형(~다. ~한다. ~이다.)은 금지한다. calendar·subsidy·schedule·tools는 합니다체, trend·fortune은 해요체로 한 글 안에서 통일한다. 인용·법령만 예외 표시.
- 알맹이 있게: 실제 절차, 조건별 비교표, 신청 방법, 주의사항, 2026~2027년 변경 포인트를 채워 목표 분량이 자연스럽게 나오게 한다. 억지 늘리기·상투어 금지.
- AI 상투어 금지(제목·설명·본문 전체에서 되도록 쓰지 말 것): __BANNED__
- 금지: 번역투("~에 대해", "~를 통해", "~에 의해"), 과장·광고 문구, 원문 복사, 팩트 카드에 없는 숫자·날짜·기관명·제도 만들기, 이전 연도 상수 값, 미확정 상수 숫자.
- 소제목-본문 일치: 각 ## 소제목은 바로 아래 첫 문단의 대상(은행·상품·제도)과 정확히 대응한다. '## 케이뱅크 궁금한 적금 …' 아래에 농협은행처럼 다른 은행 문단을 끼워 넣지 않는다. 대상별 내용은 그 대상의 소제목 아래에만 쓴다.
- AI 작업 지시 문구 금지: '팩트 카드'·'프롬프트'·'작성 지침'·'가이드라인'·'검증기' 같은 내부 지시 용어와 '팩트 카드에 없는 내용은 임의로 해석하지 않는다' 같은 메타 설명을 제목·설명·본문에 쓰지 않는다(즉시 반려).
- 이미지 금지: 사진·도표는 사이트 파이프라인이 자동으로 삽입한다. 본문에 이미지 줄(![설명](경로))이나 <img>·<figure> 태그를 직접 쓰지 말고, /assets/images/posts/lead-image.png 같은 임의 이미지 경로를 지어내지 않는다(즉시 반려).
- 톤: 담백하고 실용적인 전문가 톤. 사람이 직접 쓴 한국어 존댓말. 친근하되 가볍지 않게.
- 1편 1주제: 한 글에는 한 이슈(한 키워드)만 다룬다. 다른 키워드·다른 이슈의 기사·정보를 섞지 않는다. 한 소제목에서 풀어 쓴 기준·조건은 다른 소제목에서 다시 설명하지 않는다(소제목마다 새 정보 하나씩).
- 질문 직답: 제목·롱테일 검색어가 묻는 핵심 질문(기준·방법·조건·대상·기간 등)에는 그 검색어가 들어간 소제목의 첫 문단과 FAQ 답변에서 숫자·조건·절차로 바로 답한다(공식 기준이 제시되면 그 수치를 그대로 인용하고, 없는 수치는 지어내지 않는다).
- 공식 기준 인용: 공식 기준 문장(수치·조건)을 인용할 때 '이상·이하·평년값·기간' 같은 조건어를 줄이거나 바꾸지 말고 원문 그대로 옮긴다. summary와 FAQ에서도 조건을 생략하지 않는다. 공식 기준의 '수치+비교어'(예: 10℃ 이상, 3℃ 이하, 3℃ 이상, -12℃ 이하, 2일 이상)는 검증기가 본문에 모두 있는지 검사한다('영하 12도'·'10도 이상' 표기는 허용).
- 반복·filler 금지: 같은 사실(같은 기사·기관 발표·수치)을 두 문장 이상 또는 인접 문단에서 반복하지 않는다. 기사 하나는 날짜·매체·핵심을 담은 한 문장으로만 쓴다. 일반 대처 수칙을 여러 소제목으로 나눠 반복하지 않는다. '오늘 검색에서 많이 찾는…', '~을 함께 살펴봐요', '~하는 것이 중요해요' 같은 공허한 도입·마무리 문장을 쓰지 않고 핵심 사실부터 쓴다. 분량이 모자라면 반복 대신 새 기준·지역 사례·확인 절차·표로 새 정보를 보탠다.
- 기사 인용 문체: '2026년 12월 27일 ○○ 보도에 따르면'처럼 날짜로 시작하는 문장을 반복하지 않는다(최대 2개). '○○ 보도에 따르면' 문장도 2개 이하로 묶고, 기사 날짜·매체는 처음 나올 때 한 번만 밝히거나 표에 정리한다. 소제목에 매체명·날짜를 넣지 않는다('○○와 △△의 소식' 금지).
- 조언 문장은 한 곳에: 각 소제목·문단 끝마다 '~해야 해요'·'수시로 확인해요' 같은 일반 조언 문장을 붙이지 않는다. 조언·대처는 '주의사항·대처 수칙' 소제목 한 곳에만 모으고, 다른 소제목은 사실·수치·사례로 끝낸다.
- 첫 소제목 금지 filler: 첫 소제목 아래 첫 문단은 배경 설명('날씨 변화가 심해지면서 관심이 높아요', '이번 글에서는 ~ 살펴봅니다', '정확한 기준을 알고 대비하는 것이 필요해요') 없이 핵심 사실·공식 수치로 바로 시작한다(예: '한파주의보는 아침 최저기온이 -12℃ 이하로 2일 이상 지속될 때 발표됩니다.').
- 링크 위치: 긴 링크 URL(뉴스 검색 링크 등)은 본문 문장 안에 넣지 말고 글 하단 '참고 기사' 목록에만 `- [제목](URL)` 로 둔다. 본문 속 공식 출처는 `[기관명](https://공식도메인/...)`처럼 짧은 공식 주소만 쓴다.
- 추론 금지: 표·팩트 카드에 없는 내용을 추정해 '유지'·'전망'처럼 단정하지 않는다. 기사 제목에 적힌 사실만 쓴다.
__TITLE_GUIDE__""".replace("__BANNED__", BANNED).replace("__TITLE_GUIDE__", TITLE_GUIDE)


def now_kst() -> datetime:
    return datetime.now(KST)


def clean_search_keyword(value) -> str:
    """plan.search_keywords 항목이 문자열이든 dict든 검색어 텍스트만 꺼낸다."""
    if isinstance(value, dict):
        return str(value.get("keyword") or "").strip()
    return str(value or "").strip()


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
        f"- 제목 초안(다듬어도 되지만 길이 8~80자, 검색 유입형 제목 규칙 적용, 핵심 유지): {plan['title']}",
        f"- 설명 초안(다듬어도 되지만 길이 30~160자): {plan['description']}",
        "",
        "[반드시 지킬 사실 — 여기 없는 숫자·날짜·기관명은 새로 만들지 말 것]",
    ]
    if plan.get("search_keywords"):
        lines.append("")
        lines.append("[실제 검색 질의형 롱테일 키워드 — 제목·소제목·FAQ 질문에 자연스럽게 반영]")
        for kw in plan["search_keywords"][:5]:
            lines.append(f"- {clean_search_keyword(kw)}")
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


# ── LLM 글 JSON 응답 계약(2026-12-27, jsonschema 4.26.0) ────────────────────
# parse_llm_json 반환 직전 — 즉 attach_media(이미지 생성) 전에 — 1회 선검증한다.
# 구조 위반이면 ArticleSchemaError(ValueError)를 올려 _parse_with_json_retry가 즉시 JSON 재시도를 한다.
# lower bound 1500자는 validate_post.MIN_CHARS(정보 1800·운세/도구 1600)보다 여유를 둔 값,
# upper bound 8000자는 validate_post.MAX_CHARS(FAQ 제외 순수 텍스트 5000자)에 마크다운·FAQ 여유
# (실측 최대 2,023자)를 더한 실제 원문 최대치(~7,000자)를 넘기지 않도록 잡은 값이다.
ARTICLE_BODY_MIN = 1500
ARTICLE_BODY_MAX = 8000
ARTICLE_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "required": ["title", "description", "summary", "body"],
    "properties": {
        "title": {"type": "string", "minLength": 8, "maxLength": 80},
        "description": {"type": "string", "minLength": 30, "maxLength": 160},
        "summary": {
            "type": "array", "minItems": 3, "maxItems": 3,
            "items": {"type": "string", "minLength": 1, "maxLength": 60},
        },
        "body": {
            "type": "string", "minLength": ARTICLE_BODY_MIN, "maxLength": ARTICLE_BODY_MAX,
            "pattern": r"^\s*##\s+\S",
        },
    },
}

try:  # jsonschema 미설치 환경에서도 생성 파이프라인은 깨지지 않게(스키마 검사만 건너뜀)
    from jsonschema import Draft202012Validator as _Draft202012Validator
except Exception:  # pragma: no cover - requirements.txt에 jsonschema==4.26.0 핀
    _Draft202012Validator = None

_ARTICLE_VALIDATOR = None


class ArticleSchemaError(ValueError):
    """LLM 응답이 글 JSON 계약(필드·길이·형식)을 어겼을 때 — JSON 재시도 신호."""


def _article_validator():
    global _ARTICLE_VALIDATOR
    if _Draft202012Validator is None:
        return None
    if _ARTICLE_VALIDATOR is None:
        _ARTICLE_VALIDATOR = _Draft202012Validator(ARTICLE_SCHEMA)
    return _ARTICLE_VALIDATOR


def _format_schema_error(e) -> str:
    loc = ".".join(str(x) for x in e.absolute_path) or "(root)"
    if e.validator == "required":
        missing = [x for x in e.validator_value if x not in e.instance]
        return f"필수 필드 누락: {', '.join(missing)}"
    if e.validator == "minLength":
        return f"{loc}: {len(e.instance)}자로 최소 {e.validator_value}자 미만"
    if e.validator == "maxLength":
        return f"{loc}: {len(e.instance)}자로 최대 {e.validator_value}자 초과"
    if e.validator == "minItems":
        exact = e.validator_value == e.schema.get("maxItems")
        return (f"{loc}: {len(e.instance)}줄로 기준 {e.validator_value}줄과 다름" if exact
                else f"{loc}: {len(e.instance)}개로 최소 {e.validator_value}개 미만")
    if e.validator == "maxItems":
        return f"{loc}: {len(e.instance)}개로 최대 {e.validator_value}개 초과"
    if e.validator == "pattern":
        return f"{loc}: 본문이 '## ' 소제목으로 시작하지 않음"
    if e.validator == "type":
        return f"{loc}: 타입 오류({e.message})"
    return f"{loc}: {e.message}"


def article_schema_errors(art: dict) -> list[str]:
    """글 JSON dict가 ARTICLE_SCHEMA를 만족하는지 검사해 한국어 오류 목록을 돌려준다."""
    validator = _article_validator()
    if validator is None:
        return []
    errs = sorted(validator.iter_errors(art), key=lambda e: [str(x) for x in e.absolute_path])
    return [_format_schema_error(e) for e in errs]


def writing_guide(root=None) -> str:
    """표준 글쓰기 요약 + 자가 개선 루프가 졸업시킨 황금 포맷(golden_templates/blog_post.json) 블록.

    golden_templates/blog_post.json 이 있으면 새 글 초안·마감 프롬프트가 자동으로 참조한다(없으면 기존과 동일).
    """
    try:
        from autoimprove.golden import prompt_block as _golden_prompt_block
        block = _golden_prompt_block("blog_post", root)
    except Exception:  # noqa: BLE001
        block = ""
    return GUIDE_SUMMARY + ("\n\n" + block if block else "")


def draft_prompt(plan: dict) -> str:
    target = target_chars_label(plan.get("section", ""), plan)
    return f"""너는 대한민국 생활·금융·정책 정보를 10년 넘게 취재해 온 전문 기자다.
아래 팩트 카드만 근거로 생활콕 블로그 글의 1차 초안을 한국어로 작성하라.

{writing_guide()}

{fact_card(plan)}

[작성 지시 — 검증기 1차 통과 체크리스트]
1. 고정 5단 뼈대를 그대로 따른다. ① 한눈에 결론은 front matter summary 정확히 3줄(각 60자 이내)로 정리한다. 각 줄은 '~예요/~해요/~합니다'로 읽히는 자연스러운 문장으로 쓰고, ① 대상·조건 ② 핵심 수치·결론 ③ 다음 행동이 드러나게 하며 구체적인 기관명·수치·기간을 넣는다('국민 대상'·'특보 충족' 같은 명사 나열·축약과 '~를 대상으로 해요'·'~확인해요' 같은 두루뭉술한 문장 금지).
2. ## 소제목은 본문 7~9개 + 맨 끝 ## 자주 묻는 질문 1개(총 8~10개). 그중 최소 한 곳에 비교 표(|) 또는 체크리스트 목록을 넣는다. calendar·subsidy·tools 글은 비교 표(|)가 필수다.
3. 각 ## 소제목 구간은 300~430자로 고르게 나누고, 어떤 구간도 450자를 넘기지 않는다. 문장은 30~45자 안팎(평균 55자 이하)으로 짧게 끊고, 문단은 2~3문장(300자 이하)마다 빈 줄로 구분한다.
4. 팩트 카드의 숫자·날짜·기관명·출처를 정확히 지킨다. 팩트 카드에 없는 수치·날짜·제도는 쓰지 않는다. 이전 연도 상수 값은 쓰지 말고, 미확정 상수는 숫자 없이 '확인 필요'로만 쓴다.
5. 본문 {target} 분량(공백 포함, FAQ 제외·링크 URL과 마크다운 기호 제외)으로 1차 초안부터 목표 하한을 200자 이상 넘겨 쓴다. 검증 하한은 독자 글자 수 1,800자 이상이므로 짧은 초안은 반려된다. 모자라면 같은 말을 반복하지 말고 조건별 풀어쓰기·비교 표·확인 절차·주의사항·체크리스트로 새 정보를 보탠다.
6. ## 자주 묻는 질문 아래 ### Q1. ... 형식으로 3~5개, 답은 1~3문장으로 쓴다.
7. 본문에 공식 출처 https 링크를 1개 이상 넣는다(반드시 마크다운 링크 [기관명](https://...) 형식 — 맨 URL만 쓰면 검증에서 반려된다. 운세 글은 제외).
8. 제목은 8~80자(권장 25~42자)로 쓰고, 검색 질의형 롱테일 키워드를 앞부분에 두어 날짜 나열형('2026년 12월 27일 … 이슈/소식 …')·과장·낚시 표현을 쓰지 않는다. description은 30~160자.
9. AI 상투어 금지 목록의 표현을 제목·설명·본문 어디에도 쓰지 않는다.
10. 어미는 카테고리 기준 톤(합니다체 또는 해요체)으로 한 글 안에서 통일하고, 평서형 종결(~다. ~한다. ~이다.)은 쓰지 않는다.
11. 이미지 줄(![설명](경로))과 <img>·<figure> 태그를 본문에 절대 쓰지 않는다. 사진·도표는 사이트가 자동 삽입한다. /assets/images/posts/lead-image.png 같은 임의 이미지 경로를 넣으면 즉시 반려된다.
12. 기준일·확인일·재검토일·출처 박스·면책 문단은 사이트가 자동으로 붙이므로 본문에 따로 쓰지 않는다.
13. ## 소제목과 바로 아래 첫 문단은 같은 대상을 다룬다. '## 케이뱅크 궁금한 적금 …' 아래에 다른 은행(농협은행 등) 문단을 넣는 식의 소제목-본문 불일치를 만들지 않는다. 한 대상의 내용은 그 대상의 소제목 아래에만 쓴다.
14. '팩트 카드'·'프롬프트'·'작성 지침'·'가이드라인'·'검증기' 같은 AI 작업 지시 용어와 '팩트 카드에 없는 내용은 임의로 해석하지 않는다' 같은 메타 설명을 본문·제목·설명에 쓰지 않는다.
15. 제목·롱테일 검색어가 묻는 핵심 질문(기준·방법·조건·대상 등)에 실질적으로 답한다. 예: 제목에 '한파주의보 기준'이 있으면 한파주의보 발령 기준(수치·조건)을 해당 소제목 첫 문단과 FAQ 답변에 바로 제시한다. 공식 기준 문장은 '이상·이하·평년값·기간' 같은 조건어까지 원문 그대로 인용한다(적당히 줄여 쓰지 않는다). 한 글에는 한 이슈(한 키워드)만 다루고 다른 키워드의 기사·정보를 섞지 않는다.
16. 같은 사실을 두 번 쓰지 않는다. 기사 하나는 날짜·매체·핵심을 담은 한 문장으로만 쓰고, 같은 기사·기관 발표를 다른 문단에서 다시 풀지 않는다. 앞 소제목에서 풀어 쓴 기준·조건을 다른 소제목에서 또 설명하지 않는다(소제목마다 새 정보 하나씩). 일반 대처 수칙은 한 소제목(또는 표)에 모으고 다른 소제목에서 반복하지 않는다. '오늘 검색에서 많이 찾는…', '~을 함께 살펴봐요', '~하는 것이 중요해요' 같은 공허한 도입·마무리 문장을 쓰지 않는다. 분량이 모자라면 반복 대신 새 기준·지역 사례·확인 절차로 보탠다.
17. 기사 날짜·매체는 처음 나올 때 한 번만 밝히거나 표에 정리한다. '2026년 12월 27일 ○○ 보도에 따르면'처럼 날짜로 시작하는 문장과 '보도에 따르면' 문장을 반복하지 않는다(각 2개 이하). 소제목에 매체명·날짜를 넣지 않고, 표·팩트 카드에 없는 추정('~유지', '~전망')을 단정하지 않는다.
18. 첫 소제목 아래 첫 문단을 '날씨 변화가 심해지면서 관심이 높아요', '이번 글에서는 ~ 살펴봅니다' 같은 배경 설명 filler 없이 핵심 사실·공식 수치로 바로 시작한다. 긴 뉴스 링크 URL은 본문 문장 안에 넣지 말고 글 하단 참고 기사 목록에만 둔다.
19. 각 소제목 끝에 '~해야 해요'·'수시로 확인해요' 같은 일반 조언 문장을 붙이지 않는다. 조언·대처는 대처 수칙 소제목 한 곳에만 모으고, 다른 소제목은 사실·수치·사례로 끝낸다.

{JSON_SPEC}"""


def review_prompt(plan: dict, draft: dict, errors: list[str] | None = None) -> str:
    target = target_chars_label(plan.get("section", ""), plan)
    err_block = ""
    if errors:
        err_block = "\n[검증기에서 잡힌 오류 — 반드시 모두 고쳐라]\n" + "\n".join(f"- {e}" for e in errors) + "\n"
    return f"""너는 생활콕의 최종 편집자다. 아래 1차 초안을 모바일 가독성과 문장 품질 기준으로 최종 마감하라.

{writing_guide()}

{fact_card(plan)}

[1차 초안 JSON]
{json.dumps(draft, ensure_ascii=False)}
{err_block}
[최종 마감 지시 — 검증기 1차 통과 체크리스트]
1. 사실·숫자·날짜·기관명은 팩트 카드와 정확히 일치시킨다. 새로운 사실을 추가하지 않는다.
2. 긴 문장은 30~45자 안팎으로 나누고(평균 55자 이하), 문단은 2~3문장(300자 이하)마다 빈 줄로 확실히 구분한다.
3. AI 상투어·번역투·어색한 띄어쓰기·조사 반복을 지우고 자연스러운 한국어 존댓말로 다듬는다. AI 상투어 금지 목록은 제목·설명·본문에서 0건이어야 한다.
4. summary 정확히 3줄(각 60자 이내), 제목 8~80자(권장 25~42자), description 30~160자. 제목에는 날짜를 습관적으로 앞에 붙이지 않고, 실제 검색 질의형 롱테일 키워드와 구체적 혜택·대상·해결책을 앞부분에 둔다. '충격'·'무조건' 같은 과장·낚시 표현은 지운다.
5. 5단 뼈대(결론 3줄 → ## 소제목 → 변경·주의 → FAQ 3~5개)와 카테고리 존댓말 톤(합니다체/해요체, 평서형 0건)을 유지한다.
6. ## 소제목은 본문 7~9개 + FAQ 1개(총 8~10개), 각 ## 소제목 구간은 300~430자(어떤 구간도 450자 초과 금지)로 맞춘다.
7. 본문 분량(공백 포함, FAQ 제외, 링크 URL·마크다운 기호 제외)을 {target} 안팎으로 맞춘다. 검증 하한은 독자 글자 수 1,800자 이상이다. 모자라면 분량 오류에 적힌 부족 글자를 채워야 한다 — 긴 링크나 같은 말 반복이 아니라 기준 조건을 항목별로 풀어쓰기·지역별 수치 사례·확인 절차·체크리스트·주의사항을 새 문장으로 보태고, 넘치면 긴 구간을 나누거나 덜어낸다. 빠른 방법: FAQ 앞에 '## 확인 체크리스트' 소제목을 두고 '- [ ] 기상청 날씨누리에서 내 지역 특보 확인' 같은 실행 항목 4개를 쓴다. 긴 뉴스 링크는 문장 안에 넣지 말고 글 하단 참고 기사 목록에만 둔다.
8. 표(|) 또는 체크리스트 1개 이상(calendar·subsidy·tools는 표 필수), FAQ 3~5개, 본문 공식 출처 https 링크 1개 이상(마크다운 링크 [기관명](https://...) 형식 유지, 운세 제외)을 유지한다.
9. body에 이미지 줄·<img>·<figure>를 새로 넣지 않는다. 초안에 있던 이미지 줄 중 이 글의 /assets/images/posts/<slug>/ 경로가 아닌 임의 경로(예: /assets/images/posts/lead-image.png)는 모두 지운다.
10. 검증기 오류가 있으면 전부 해결한다. 특히 금지 문구는 같은 뜻의 다른 표현으로 바꾼다.
11. ## 소제목과 바로 아래 첫 문단의 대상(은행·상품·제도)이 일치하는지 확인한다. 다른 대상의 문단이 끼어 있는 소제목-본문 불일치는 제자리로 옮기거나 소제목을 본문에 맞게 고친다.
12. 본문·제목·설명에 '팩트 카드'·'프롬프트'·'작성 지침'·'가이드라인'·'검증기' 같은 AI 작업 지시·메타 문구가 남아 있으면 그 문장을 지우고 자연스러운 확인 안내로 바꾼다.
13. 제목·롱테일 검색어가 묻는 핵심 질문(기준·방법·조건·대상 등)에 대한 실질적 답(수치·조건·절차)이 해당 소제목·FAQ 답변에 들어 있는지 확인한다. 답이 없으면 팩트 카드의 공식 기준을 그대로 인용해 보강하고, 팩트 카드에 없는 수치는 지어내지 말고 '공식 발표 확인 필요'로 안내한다. 다른 이슈·다른 키워드의 기사·정보가 섞여 있으면 지운다.
14. 공식 기준을 인용한 문장·summary·FAQ에서 '이상·이하·평년값·기간' 같은 조건어를 원문 그대로 유지한다(예: '평년값보다 3℃ 이상 낮을 것으로'를 '평년보다 3℃ 낮을 것으로'로 줄이지 않는다). 부정확하게 요약한 문장은 팩트 카드 문장으로 되돌린다.
15. 같은 사실의 반복과 공허한 문장을 지운다: 같은 기사·기관 발표(예: 같은 지역 특보 해제, 같은 부처 위기경보 격상)가 두 문장·인접 문단에 겹치면 날짜·매체·핵심을 담은 한 문장으로 합친다. 같은 일반 대처 수칙을 두 소제목으로 나눠 쓰지 말고 한 소제목으로 모은다. '오늘 검색에서 많이 찾는…', '함께 살펴봐요', '~하는 것이 중요해요' 같은 filler를 지우고, 내용이 모자라면 반복 대신 새 기준·사례·확인 절차를 넣는다.
16. 제목의 조사·연결이 자연스러운지 확인한다('A 기준과 B 조건 대처 방법'처럼 명사만 이어 붙였으면 'A 기준과 B 조건, 대처 방법'처럼 고친다).
17. summary 3줄을 다시 읽고 어색한 명사 나열('국민 대상'·'특보 충족')이나 조건 누락이 없게 자연스러운 문장으로 다듬는다(각 60자 이내).
18. 기사 나열형 문체를 고친다: '2026년 12월 27일 ○○ 보도에 따르면'처럼 날짜로 시작하는 문장과 '보도에 따르면' 문장은 각 2개 이하로 줄이고(같은 날짜·매체 기사는 한 문장·표로 묶는다), 소제목에 매체명·날짜가 있으면 내용·질문 중심으로 바꾼다. 표·팩트 카드에 없는 추정('~유지', '~전망')은 지운다. '안전 수치'(→ 안전 수칙) 같은 흔한 오타와 '~과정이 중요해요' 같은 filler도 점검한다.
19. 공식 기준의 수치 조건(예: 10℃ 이상, 3℃ 이하, 3℃ 이상, -12℃ 이하, 2일 이상)이 본문·FAQ에서 하나도 빠지지 않았는지 확인한다('도'·'영하' 표기는 허용, '이상' 같은 조건어 누락은 불가).
20. 긴 뉴스 링크 URL이 본문 문장 안에 들어 있으면 `[매체명](URL)` 링크를 걷어내고 글 하단 참고 기사 목록으로 옮긴다(분량은 링크 URL을 뺀 독자가 읽는 글자 수로 판단).
21. 첫 소제목 아래 첫 문단에 배경 설명 filler('날씨 변화가 심해지면서 관심이 높아요', '이번 글에서는 ~ 살펴봅니다', '~하는 것이 필요해요')가 있으면 지우고 핵심 사실·공식 수치로 시작하게 고친다. summary 3줄에도 구체적인 기관명·수치·기간을 넣어 두루뭉술한 표현과 '~를 대상으로 해요' 같은 문구를 없앤다.
22. 각 소제목·문단 끝에 붙은 '~해야 해요'·'수시로 확인해요' 같은 일반 조언 문장이 여러 소제목에 반복되면 '주의사항·대처 수칙' 소제목 한 곳에만 모으고, 다른 소제목은 사실·수치·사례로 끝낸다.
23. 앞 소제목에서 풀어 쓴 기준·조건(예: 주의보 기준의 10℃ 이상·-12℃ 이하)을 다른 소제목에서 또 설명하면 겹치는 기준을 지우고 그 소제목을 새 정보(현황·사례·대처·확인 방법)로 바꾼다. FAQ·비교 표의 재요약은 허용한다.

{JSON_SPEC}"""


def _clean_llm_text(text: str) -> str:
    """모델 출력에서 think 블록·제어문자·마크다운 코드 펜스를 걷어낸다."""
    t = (text or "").lstrip("\ufeff").strip()
    t = re.sub(r"<think(?:ing)?>.*?</think(?:ing)?>", "", t, flags=re.S | re.I).strip()
    # 탭·줄바꿈·CR을 뺀 제어문자는 JSON 문자열 안에서 파싱 오류를 낸다(2026-12-27 실사고 계열).
    t = "".join(ch for ch in t if ch in "\n\r\t" or ord(ch) >= 0x20)
    # ```json ... ``` 코드 펜스가 앞·뒤 또는 문장 사이에 섞여도 떼어낸다.
    t = re.sub(r"```[A-Za-z0-9_+-]*", "", t)
    return t.strip()


def _fix_trailing_commas(raw: str) -> str:
    """후행 쉼표(, } · , ])를 지운다 — 가장 흔한 LLM JSON 문법 오류."""
    return re.sub(r",\s*([}\]])", r"\1", raw)


def _normalize_smart_quotes(raw: str) -> str:
    """구조 구분자로 쓴 스마트 따옴표(“ ”)를 일반 큰따옴표로 바꿔 본다(마지막 보정)."""
    return raw.replace("\u201c", '"').replace("\u201d", '"')


def _loads_json_with_repair(raw: str) -> dict | None:
    """기존 파서가 모두 실패한 LLM JSON 조각을 json_repair로 문법만 복구한다(2027-01-01).

    - json_repair 기본(skip_json_loads=False)이라 내부에서 표준 json.loads()를 먼저 시도하고
      실패할 때만 복구를 수행한다.
    - 완전히 깨진 비JSON 텍스트(json_repair가 "" 반환)·비객체·미설치 환경은 None(거짓 통과 금지).
    - 의미 검증(필수 필드·ARTICLE_SCHEMA)은 호출부 parse_llm_json이 그대로 수행한다.
    """
    s = (raw or "").strip()
    if not s:
        return None
    try:
        import json_repair
    except ImportError:
        return None
    try:
        obj = json_repair.loads(s, skip_json_loads=False)
    except Exception:
        return None
    return obj if isinstance(obj, dict) and obj else None


def _scan_json_tail(s: str) -> tuple[bool, bool, list[str]]:
    """문자열·이스케이프·열린 괄호 스택 상태를 센다."""
    in_str = esc = False
    stack: list[str] = []
    for ch in s:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append(ch)
        elif ch in "}]":
            if stack:
                stack.pop()
    return in_str, esc, stack


def _last_structural_comma(s: str) -> int:
    """문자열 밖에서 마지막 쉼표 위치(없으면 -1)."""
    in_str = esc = False
    last = -1
    for i, ch in enumerate(s):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == ",":
            last = i
    return last


def _repair_truncated_json(raw: str) -> dict | None:
    """닫는 괄호·따옴표가 빠진 채 잘린 JSON(MAX_TOKENS 등)을 최소 보정해 되살린다."""
    s = raw.strip()
    for _ in range(80):
        s = s.rstrip().rstrip(",").rstrip()
        if not s.startswith("{"):
            return None
        in_str, esc, stack = _scan_json_tail(s)
        t = s
        if in_str:
            if esc:
                # 잘린 이스케이프(\\ 또는 \\u12)를 떼고 문자열을 닫는다.
                t = re.sub(r"\\u?[0-9a-fA-F]{0,3}$", "", t)
            t += '"'
        closers = "".join("}" if c == "{" else "]" for c in reversed(stack))
        try:
            obj = json.loads(t + closers, strict=False)
        except Exception:
            obj = None
        if isinstance(obj, dict):
            return obj
        cut = _last_structural_comma(s)
        if cut <= 0:
            return None
        s = s[:cut]
    return None


def _has_article_fields(obj: dict) -> bool:
    return all(isinstance(obj.get(k), str) and obj[k].strip() for k in ("title", "description", "body"))


def _decode_candidate(seg: str) -> dict | None:
    """'{'부터 시작하는 조각 하나를 유효한 JSON 객체로 읽는다."""
    dec = json.JSONDecoder(strict=False)
    for cand in (seg, _fix_trailing_commas(seg), _normalize_smart_quotes(seg)):
        try:
            # raw_decode는 첫 유효 JSON 값에서 멈춘다 → Extra data(뒤 여분 텍스트·두 번째 객체)를 버린다.
            obj, _end = dec.raw_decode(cand)
        except Exception:
            continue
        if isinstance(obj, dict):
            return obj
    # 여기까지 실패하면 중간에 잘린 JSON으로 보고 괄호를 닫아 복구한다.
    for cand in (seg, _normalize_smart_quotes(seg)):
        obj = _repair_truncated_json(cand)
        if isinstance(obj, dict):
            return obj
    return None


def parse_llm_json(text: str, *, validate_schema: bool = True) -> dict:
    """LLM 출력에서 글 JSON 객체를 추출한다.

    기본(validate_schema=True)은 ARTICLE_SCHEMA(제목·설명·summary 3줄·본문 길이·'## ' 시작)를
    1회 검증해 위반 시 ArticleSchemaError를 올린다 — _parse_with_json_retry가 즉시 JSON 재시도한다.
    JSON 추출·복구 로직만 단위 테스트할 때는 validate_schema=False로 끈다.
    """
    t = _clean_llm_text(text)
    idx = t.find("{")
    if idx < 0:
        raise ValueError("JSON 객체를 찾지 못했습니다")
    obj = None
    fallback = None
    tried = 0
    while idx >= 0 and tried < 40:
        tried += 1
        cand = _decode_candidate(t[idx:])
        if isinstance(cand, dict):
            if _has_article_fields(cand):
                obj = cand
                break
            if fallback is None:
                fallback = cand
        idx = t.find("{", idx + 1)
    if obj is None:
        # 기존 단계별 복구(_decode_candidate·_repair_truncated_json)가 모두 실패했을 때만
        # json_repair로 문법 복구를 한 번 더 시도한다(유료 재시도 API 호출 절감).
        candidates = [t]
        if not t.lstrip().startswith("{"):
            candidates += [t[i:] for i, ch in enumerate(t) if ch == "{"][:40]
        for cand in candidates:
            repaired = _loads_json_with_repair(cand)
            if repaired is None:
                continue
            if _has_article_fields(repaired):
                obj = repaired
                break
            if fallback is None:
                fallback = repaired
    obj = obj or fallback
    if obj is None:
        raise ValueError("JSON 객체를 찾지 못했습니다")
    if not isinstance(obj, dict):
        raise ValueError("JSON 최상위가 객체가 아닙니다")
    for k in ("title", "description", "body"):
        if not isinstance(obj.get(k), str) or not obj[k].strip():
            raise ValueError(f"JSON 필드 누락: {k}")
    summary = obj.get("summary")
    if not isinstance(summary, list):
        summary = []
    summary = [str(x).strip() for x in summary if str(x).strip()]
    art = {"title": obj["title"].strip(), "description": obj["description"].strip(),
           "summary": summary, "body": obj["body"].strip()}
    if validate_schema:
        schema_errs = article_schema_errors(art)
        if schema_errs:
            raise ArticleSchemaError("LLM JSON 스키마 위반: " + "; ".join(schema_errs[:8]))
    return art


JSON_REPAIR_NOTE = (
    "\n\n[JSON 복구 재시도 — 직전 출력이 글 JSON 계약을 충족하지 못했습니다: {error}]\n"
    "설명·코드 펜스·인사말을 붙이지 말고, 같은 내용을 유효한 JSON 객체 하나로만 다시 출력하세요. "
    "title 8~80자, description 30~160자, summary 정확히 3줄(각 1~60자), "
    f"body {ARTICLE_BODY_MIN}~{ARTICLE_BODY_MAX}자로 '## ' 소제목부터 시작해야 합니다. "
    "문자열 안의 줄바꿈은 \\n으로 이스케이프하고, 닫는 중괄호 }}까지 반드시 출력하세요."
)


def _parse_with_json_retry(which: str, prompt: str, text: str, record: dict, step: str,
                           max_tokens: int = 8000) -> tuple[dict | None, Exception | None]:
    """LLM 출력 JSON을 파싱한다. 실패하면 JSON-only 복구 재시도를 1회 한다(2중 안전망)."""
    try:
        return parse_llm_json(text), None
    except Exception as first_err:  # noqa: BLE001
        error: Exception = first_err
        record["steps"].append({"step": f"{step}_parse", "ok": False, "error": str(first_err)[:200]})
    repair_prompt = prompt + JSON_REPAIR_NOTE.format(error=str(error)[:160])
    res = llm.call(which, repair_prompt, max_tokens=max_tokens)
    record["steps"].append({"step": f"{step}_json_retry", "ok": bool(res.get("ok")),
                            "provider": res.get("provider"), "model": res.get("model"),
                            "sec": res.get("sec"), "error": res.get("error"),
                            "attempts": res.get("attempts")})
    if not res.get("ok"):
        return None, error
    try:
        return parse_llm_json(res["text"]), None
    except Exception as second_err:  # noqa: BLE001
        record["steps"].append({"step": f"{step}_json_retry_parse", "ok": False,
                                "error": str(second_err)[:200]})
        return None, second_err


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
    errors = validate_post.validate_text(front, art["body"], constants, section=plan["section"], name=plan["slug"], root=ROOT)
    # 2026-12-27: 롱테일 질의(기준·조건·금액·기간 등)에 질문 직답(수치·조건)이 들어갔는지 확인
    errors.extend(validate_post.longtail_answer_errors(art["body"], plan.get("search_keywords") or []))
    # 2026-12-27(2차 회의): 공식 기준 수치 조건 원문 유지 + 기사 나열형 문체 차단
    criteria = official_criteria_texts(plan)
    if criteria:
        errors.extend(validate_post.official_criteria_errors(art["body"], criteria))
        errors.extend(validate_post.official_criteria_repeat_errors(art["body"], criteria))
    errors.extend(validate_post.mechanical_news_style_errors(art["body"]))
    return errors


_OFFICIAL_CRITERIA_FACT_RE = re.compile(
    r"^공식 기준 — .+?: (.+?) 제목·롱테일 질의가 묻는 기준에 대한 공식 답이므로"
)


def official_criteria_texts(plan: dict) -> list[str]:
    """팩트 카드의 '공식 기준 — …: <원문 문장> …' 줄에서 공식 기준 원문을 꺼낸다."""
    out: list[str] = []
    for f in (plan.get("facts") or []):
        m = _OFFICIAL_CRITERIA_FACT_RE.match(str(f).strip())
        if m:
            text = m.group(1).strip()
            if text and text not in out:
                out.append(text)
    return out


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
        art, parse_err = _parse_with_json_retry("draft", draft_prompt(plan), res["text"], record, "draft")
        if art is None:
            record["error"] = f"1차 초안 JSON 파싱 실패: {parse_err}"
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
    record["draft_warnings"] = (validate_post.cliche_warnings(
        {"title": art["title"], "description": art["description"]}, art["body"])
        + validate_post.repetition_warnings(art["body"])
        + validate_post.filler_warnings(art["body"]))
    record["draft"] = {"title": art["title"], "description": art["description"], "chars": len(art["body"])}

    # 2차: Gemini 검수·정제 + 검증 오류 수정(최대 7회 — 무인 Actions에서 일시적 상투어·분량 실패를 더 끈질기게 고친다)
    # 2026-12-27: 5회로는 분량·조건 누락을 하나씩 고치다 끝나는 경우가 있어 7회로 늘렸다.
    for attempt in range(1, REVIEW_MAX_ATTEMPTS + 1):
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
        new_art, _parse_err = _parse_with_json_retry("review", prompt, res["text"], record, f"review_{attempt}")
        if new_art is None:
            record["raw_preview"] = res["text"][:500]
            continue
        art = validate_post.sanitize_article(new_art, plan["section"])
        try:
            cover_image = attach_media(plan, art)
        except Exception as e:  # noqa: BLE001 — 일시적 이미지 생성 실패로 마감을 중단하거나 글을 버리지 않는다
            record["steps"].append({"step": f"media_{attempt}", "ok": False,
                                    "error": f"{type(e).__name__}: {str(e)[:200]}"})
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
