# [SECTOR: autoimprove/rubric] 100점 채점표(5축×20점) — 비평 AI 프롬프트 생성·응답 파싱.
from __future__ import annotations

import math

from . import config
from .jsonutil import extract_json_object
from .models import Critique, ScoreParseError

AXIS_DESCRIPTIONS = {
    "tone": "사람 말투 — AI 티(상투어·번역투·기계적 나열·과한 접속부사·설명조) 없이 사람이 직접 쓴 말투인가",
    "naturalness": "자연스러움 — 한국어 문장이 매끄럽게 이어지는가(어색한 조사·띄어쓰기·명사 나열·억지 표현 없음)",
    "readability": "가독성 — 모바일에서 한눈에 읽히는가(문장 길이·문단·소제목·자막 줄·구조)",
    "interest": "흥미도 — 첫 문장부터 끝까지 읽고/보고 싶은가(구체 사례·전개·반전·정보 밀도)",
    "click": "클릭 유도 — 제목·배너·첫 문장·요약이 눌러 보고 싶게 만드는가(숫자·기한·이득·궁금증, 과장·낚시는 감점)",
}

_SCORE_BANDS = (
    "점수 띠(냉정하게): 0~49 읽기 어렵거나 AI 티·팩트 문제가 큼 / 50~64 보통 초안 / "
    "65~79 쓸 만하지만 손볼 곳이 여럿 / 80~89 좋음(사람이 조금만 다듬으면 됨) / "
    "90~94 매우 좋음 / 95~100 황금 포맷급(사람이 쓴 것처럼 자연스럽고 끝까지 보고 싶음). "
    "후하게 주지 말고 90점대는 정말 뛰어날 때만 준다."
)


def build_critic_prompt(sector_label: str, candidate_text: str, source_text: str,
                        focus_note: str = "") -> str:
    """비평 AI에게 보낼 100점 채점 프롬프트."""
    axes = "\n".join(
        f"- {key} ({label}, 0~20): {AXIS_DESCRIPTIONS[key]}" for key, label in config.RUBRIC_AXES
    )
    keys = ", ".join(f'"{k}": 0' for k, _ in config.RUBRIC_AXES)
    focus = f"\n[이 종류의 채점 초점]\n{focus_note}\n" if focus_note else ""
    return f"""너는 대한민국 콘텐츠 품질 심사위원이다. 아래 [후보]를 100점 만점으로 냉정하게 채점하라.
대상: {sector_label}
{_SCORE_BANDS}

[채점 5축 — 각 0~20점, 합계 100점]
{axes}
{focus}
[규칙]
1. 점수는 정수 또는 .5 단위. 모든 축을 반드시 채점한다.
2. strengths: 좋은 점 1~3개(한 줄씩, 구체적으로).
3. improvements: 다음 회전에서 작가가 바로 고칠 수 있는 개선 지시 2~4개(한 줄씩, 실행 가능하게).
4. fact_issues: [원본 팩트]에 없는 숫자·날짜·금액·비율·기관명·조건이 [후보]에 새로 생겼거나, [원본 팩트]의 숫자·날짜·조건과 어긋나면 그 내용을 적는다. 없으면 [].
5. 출력은 아래 키만 가진 JSON 객체 하나만(코드 펜스·설명 금지):
{{"scores": {{{keys}}}, "strengths": ["..."], "improvements": ["..."], "fact_issues": []}}

[원본 팩트]
{source_text}

[후보]
{candidate_text}"""


def _clamp_score(v) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ScoreParseError(f"점수가 숫자가 아님: {v!r}")
    if math.isnan(x):
        raise ScoreParseError("점수가 NaN")
    x = max(0.0, min(config.AXIS_MAX, x))
    return round(x, 1)


def parse_critique(text: str) -> Critique:
    """비평 AI 응답에서 5축 점수·개선점·팩트 문제를 파싱한다. 실패 시 ScoreParseError."""
    obj = extract_json_object(text)
    if not isinstance(obj, dict):
        raise ScoreParseError("비평 응답이 JSON 객체가 아님")
    raw_scores = obj.get("scores")
    if not isinstance(raw_scores, dict):
        raw_scores = {k: obj.get(k) for k, _ in config.RUBRIC_AXES if k in obj}
    scores = {}
    for key, _label in config.RUBRIC_AXES:
        if key not in raw_scores:
            raise ScoreParseError(f"채점 축 누락: {key}")
        scores[key] = _clamp_score(raw_scores[key])

    def _str_list(v):
        if v is None:
            return []
        if isinstance(v, str):
            return [v.strip()] if v.strip() else []
        if isinstance(v, list):
            return [str(x).strip() for x in v if str(x).strip()]
        return [str(v)]

    total = round(sum(scores.values()), 1)
    return Critique(
        scores=scores,
        total=total,
        strengths=_str_list(obj.get("strengths")),
        improvements=_str_list(obj.get("improvements")),
        fact_issues=_str_list(obj.get("fact_issues")),
        raw=str(text or ""),
    )
