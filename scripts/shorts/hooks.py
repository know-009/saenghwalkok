"""한국어 쇼츠 훅(0~3초 첫 문장) 품질 검사 — youtube-agent-skill 번안.

원본: github.com/Jakeschincariol/youtube-agent-skill — `skills/yt-script/hookscore.py` · `hooks.json`
영어권 훅 공식 21개 중 생활콕(세금·정책·생활정보) 쇼츠에 맞는 10개를 한국어로 번안하고,
영어 단어장(you / lose / how…) 대신 한국어 생활정보 훅의 신호어로 5가지 요소를 채점한다.

- 5요소(각 0~100): 구체성(specificity) · 시청자 지목(address) · 손실·이득(stakes)
  · 궁금증(curiosity) · 짧음(brevity)
- 최종 점수 = 평균의 60% + 가장 약한 요소의 40% (가장 약한 고리가 점수를 끌어내리게)
- config.HOOK_MIN_VERDICT 미달이면 반려·재생성, 그 이상은 WORKABLE, 70 이상은 STRONG
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

try:
    from . import config
except ImportError:  # 스크립트로 직접 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import config  # type: ignore[no-redef]

# ---------------------------------------------------------------- 신호어
_NUMBER_RE = re.compile(
    r"\d[\d,.]*\s?(?:%|퍼센트|만\s?원|억\s?원|천\s?원|원|년|월|일|개월|가지|개|명|회|곳|초|분|배|위|차|만|억|천)?"
)
_ADDRESS_RE = re.compile(
    r"여러분|당신|본인|분들|사람|라면|시나요|셨나요|신가요|나요|까요|세요|인가요|보셨|아셨|하셨|"
    r"있으신|받으시는|사시는|이시죠|거든요|계셨|해당(?:되시|되신|이신)"
)
_STAKES_CUES = (
    "손해", "놓치", "못 받", "지나면", "마감", "날리", "날아", "잃", "없어", "끝나", "사라",
    "오르", "인상", "부과", "가산", "과태료", "환급", "돌려", "받는", "받을", "이득", "벌",
    "아끼", "아낄", "절약", "무료", "공짜", "지원금", "지원", "혜택", "할인", "면제", "감면",
    "챙기", "챙겨", "붙는", "위험", "불이익", "주의", "서둘러", "꼭", "않으면", "안 하면", "안 내면",
    "안 하셨", "안 챙", "안 받", "안 내", "모르고", "아깝", "부담",
)
_CURIOSITY_CUES = (
    "왜", "어떻게", "무엇", "뭐", "이유", "사실", "비밀", "숨은", "아직", "모르", "알고 계셨",
    "정체", "방법", "줄 알았", "인 줄", "인데", "는데", "어디", "언제", "얼마나", "누가",
    "알려주지", "아무도", "진짜", "대체", "혹시",
)
_VAGUE_WORDS = (
    "놀라운", "충격", "엄청", "대박", "미친", "역대급", "무조건", "완전", "진짜", "최고",
    "초간단", "갓", "핵", "꿀", "필수", "역시", "드디어", "이제부터",
)
_FILLER_WORDS = (
    "이번 영상", "오늘은", "알아보겠습니다", "소개합니다", "말씀드리겠습니다", "전해드립니다",
    "정리해보겠습니다", "시작합니다", "설명해", "살펴보겠습니다", "영상에서는",
)
# 인사·예고·채널 소개로 시작하는 첫 문장 — 점수와 별개로 바로 반려
_META_OPENER_RE = re.compile(
    r"이번 영상|이 영상|안녕하세요|반갑습니다|구독|좋아요|알아보겠습니다|소개합니다|"
    r"말씀드리겠습니다|전해드리|정리해\s?보겠습니다|살펴보겠습니다|시작하겠습니다"
)
# 문장 나눔: '!' 는 한 훅 안에서 강조로 쓰이므로(예: "12월 31일 마감! 아직도 안 챙기셨나요?") 나누지 않는다
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.?])\s+|\n+")


# ---------------------------------------------------------------- 훅 공식 (생활콕 한국어판)
HOOK_FORMULAS = (
    {
        "id": "statistic", "name": "숫자·금액",
        "shape": "글에 있는 가장 강한 숫자·금액을 첫 문장에 바로 꺼낸다",
        "example": "연말정산 900만 원 챙기면 148만 원 돌려받습니다",
        "match": (r"\d[\d,.]*\s?(?:만|억|천)?\s?원", r"\d[\d,.]*\s?(?:%|퍼센트)",
                  r"\d[\d,.]*\s?(?:년|개월|가지|개|명)"),
    },
    {
        "id": "deadline", "name": "기한·마감",
        "shape": "날짜가 지나면 사라지는 것을 알린다",
        "example": "12월 31일 지나면 못 받는 돈이 있습니다",
        "match": (r"마감", r"까지", r"지나면", r"전에", r"넘기면", r"이번 (?:주|달|해)",
                  r"\d{1,2}월\s?\d{1,2}일"),
    },
    {
        "id": "loss-aversion", "name": "손실 회피",
        "shape": "안 챙기면 잃는 돈·불이익을 말한다",
        "example": "이거 안 챙기면 13만 원 그냥 날아갑니다",
        "match": (r"손해", r"놓치", r"못 받", r"안 챙", r"안 받", r"날아", r"날리", r"잃", r"사라", r"없어",
                  r"끝나", r"가산세", r"과태료"),
    },
    {
        "id": "contrarian", "name": "통념 뒤집기",
        "shape": "다들 아는 것과 반대로 말하며 시선을 끈다",
        "example": "다들 5월에 한다는데, 사실은 지금 챙겨야 148만 원 더 받습니다",
        "match": (r"사실은", r"그게 아니", r"아닙니다", r"하지만", r"반대로", r"다들 .*는데",
                  r"생각하셨다면", r"알고 보면"),
    },
    {
        "id": "direct-address", "name": "시청자 호명",
        "shape": "해당하는 사람을 콕 집어 부른다",
        "example": "월소득 200만 원 이하라면 이 지원금 꼭 받으세요",
        "match": (r"여러분", r"당신", r"\S+라면", r"\S+분들", r"\S+사람", r"해당(?:되시|되신|이신)"),
    },
    {
        "id": "question", "name": "질문",
        "shape": "시청자가 검색할 질문을 그대로 묻는다",
        "example": "아직도 연말정산 준비 안 하셨나요?",
        "match": (r"\?$", r"(?:나요|까요|세요|신가요|셨나요)\s*\?$"),
    },
    {
        "id": "warning", "name": "경고",
        "shape": "모르고 지나치면 생기는 손해를 경고한다",
        "example": "이거 모르고 신청하면 가산세 20% 붙습니다",
        "match": (r"하면 큰일", r"후회", r"위험", r"주의", r"불이익", r"모르고 .*하면", r"안 하면", r"않으면"),
    },
    {
        "id": "hidden", "name": "숨은 혜택",
        "shape": "아무도 안 알려준 혜택·비법을 꺼낸다",
        "example": "전기세 아끼는 숨은 혜택, 아직도 안 쓰고 계셨나요?",
        "match": (r"숨은", r"아무도", r"모르는", r"알려주지", r"꿀팁", r"비밀", r"아직도"),
    },
    {
        "id": "list", "name": "숫자 리스트",
        "shape": "챙길 것을 숫자로 약속한다",
        "example": "12월에 꼭 챙겨야 할 돈 3가지",
        "match": (r"\d+\s?가지", r"\d+\s?개", r"첫 번째", r"세 가지"),
    },
    {
        "id": "reveal", "name": "공개·방법",
        "shape": "방법을 바로 보여주겠다고 한다",
        "example": "아직도 모르셨다면, 10만 원으로 13만 원 받는 법 알려드릴게요",
        "match": (r"알려드릴게요", r"보여드릴게요", r"공개", r"정리했습니다", r"하는 법", r"받는 법"),
    },
)

# 가장 약한 요소별 한 줄 처방(hookscore.py FIX 번안)
FIX = {
    "specificity": "형용사 대신 글에 있는 숫자·금액·날짜를 첫 문장에 하나 넣으세요(예: '10만 원', '12월 31일', '3가지')",
    "address": "'여러분'·'~시나요?'·'~라면'처럼 시청자를 콕 집어 부르세요",
    "stakes": "'안 챙기면 손해'·'못 받는 돈'·'지나면 사라지는'처럼 안 챙겼을 때 잃는 것을 말하세요",
    "curiosity": "질문('~나요?')이나 '아직도'·'모르셨죠?'로 궁금증의 빈틈을 남기세요",
    "brevity": "0~3초 안에 끝나게 첫 문장을 공백 제외 10~28자로 줄이세요",
}


# ---------------------------------------------------------------- 5요소 채점
def _clamp(v: float) -> int:
    return max(0, min(100, int(v)))


def specificity(t: str) -> int:
    nums = len(_NUMBER_RE.findall(t))
    vague = sum(1 for w in _VAGUE_WORDS if w in t)
    filler = sum(1 for w in _FILLER_WORDS if w in t)
    return _clamp(34 + nums * 22 - vague * 16 - filler * 6)


def address(t: str) -> int:
    n = len(_ADDRESS_RE.findall(t))
    return _clamp(26 + n * 20 + (30 if n else 0))


def stakes(t: str) -> int:
    n = sum(1 for c in _STAKES_CUES if c in t)
    return _clamp(22 + n * 26 + (14 if _NUMBER_RE.search(t) else 0))


def curiosity(t: str) -> int:
    n = sum(1 for c in _CURIOSITY_CUES if c in t)
    q = 18 if "?" in t else 0
    closed = -18 if re.search(r"때문에|그래서|결론은", t) else 0
    return _clamp(24 + n * 17 + q + closed)


def brevity(t: str) -> int:
    n = len(re.sub(r"\s+", "", t))
    lo, hi = config.HOOK_BREVITY_CHARS
    if lo <= n <= hi:
        return 100
    if n < lo:
        return max(30, 100 - (lo - n) * 10)
    return max(10, 100 - (n - hi) * 6)


_PROPS = (
    ("specificity", specificity),
    ("address", address),
    ("stakes", stakes),
    ("curiosity", curiosity),
    ("brevity", brevity),
)


def classify_hook(t: str) -> tuple[str, int]:
    """첫 문장이 어떤 훅 공식에 가장 가까운지(패턴 일치 수 최대) 돌려준다."""
    best_name, best_hits = "미분류", 0
    for f in HOOK_FORMULAS:
        hits = sum(1 for p in f["match"] if re.search(p, t))
        if hits > best_hits:
            best_name, best_hits = f["name"], hits
    return best_name, best_hits


def band(verdict: int) -> str:
    if verdict >= config.HOOK_STRONG_VERDICT:
        return "STRONG"
    if verdict >= config.HOOK_MIN_VERDICT:
        return "WORKABLE"
    return "WEAK"


def first_sentence(text: str) -> str:
    """훅 컷 tts_text 에서 0~3초 첫 문장만 떼어낸다(마침표·물음표 뒤 공백이나 줄바꿈 기준, 느낌표는 강조로 본다)."""
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    if not s:
        return ""
    parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(s) if p.strip()]
    return parts[0] if parts else s


def score_hook(text: str) -> dict:
    """한국어 훅 한 문장을 5요소로 채점한다.

    verdict = round(0.6 * 평균 + 0.4 * 가장 약한 요소) — 네 요소가 좋아도 하나가 죽으면 점수가 깎인다.
    """
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    props = {name: fn(t) for name, fn in _PROPS}
    vals = list(props.values())
    weakest = min(props, key=lambda k: props[k])
    verdict = round(0.6 * (sum(vals) / len(vals)) + 0.4 * props[weakest])
    formula, hits = classify_hook(t)
    return {
        "text": t, "properties": props, "verdict": verdict, "band": band(verdict),
        "weakest": weakest, "formula": formula, "formula_hits": hits,
    }


def hook_issues(tts_text: str) -> list[str]:
    """훅 컷의 첫 문장(0~3초 훅)을 검사해 반려 사유 목록을 돌려준다(없으면 통과)."""
    first = first_sentence(tts_text)
    if not first:
        return ["cuts[0] 훅 문장이 비어 있음"]
    issues: list[str] = []
    meta = _META_OPENER_RE.search(first)
    if meta:
        issues.append(
            f"첫 문장이 인사·예고·채널 소개('{meta.group(0)}')로 시작함 — 바로 본론 훅으로 다시 쓰세요: {first!r}"
        )
    sc = score_hook(first)
    if sc["verdict"] < config.HOOK_MIN_VERDICT:
        p = sc["properties"]
        issues.append(
            f"훅 점수 미달({sc['verdict']}점 < {config.HOOK_MIN_VERDICT}점, 약점 {sc['weakest']}) "
            f"[구체성 {p['specificity']}·지목 {p['address']}·손익 {p['stakes']}·궁금 {p['curiosity']}·짧음 {p['brevity']}] — "
            f"첫 문장 {first!r} 이(가) 밋밋합니다. {FIX[sc['weakest']]}"
        )
    return issues


def format_score(sc: dict) -> str:
    """로그·보고용 한 줄 요약."""
    p = sc["properties"]
    return (
        f"{sc['verdict']}점({sc['band']}, {sc['formula']}) "
        f"spec={p['specificity']} addr={p['address']} stake={p['stakes']} "
        f"curio={p['curiosity']} brev={p['brevity']}"
    )
