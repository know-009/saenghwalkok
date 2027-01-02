#!/usr/bin/env python3
"""쇼츠 대본 생성 — 기존 writers/llm.py 무료 LLM 체인(Gemini→EXAONE→로컬)으로 JSON 대본을 받고,
규칙 위반은 재시도·결정적 보정하고, 아웃트로(구독·좋아요 유도) 컷은 코드가 항상 덧붙인다.
"""
from __future__ import annotations

import copy
import difflib
import json
import re
import sys
from pathlib import Path

try:
    from . import caption_lines, comments, config, hooks, speech
except ImportError:  # 스크립트로 직접 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import caption_lines  # type: ignore[no-redef]
    import comments  # type: ignore[no-redef]
    import config  # type: ignore[no-redef]
    import hooks  # type: ignore[no-redef]
    import speech  # type: ignore[no-redef]

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from writers import llm as writers_llm  # noqa: E402


class ScriptGenerationError(RuntimeError):
    pass


# ---------------------------------------------------------------- 정규화 유틸
def norm_alnum(s: str) -> str:
    return "".join(ch.lower() for ch in str(s or "") if ch.isalnum())


def _clean_line(s: str) -> str:
    s = re.sub(r"\s+", " ", str(s or "")).strip().strip('"').strip("'").strip()
    return s


# ---------------------------------------------------------------- TTS 대본 필수 규칙 게이트 (2026-12-29)
_TTS_LATIN_RE = re.compile(r"[A-Za-z]")
_TTS_FORBIDDEN_RE = re.compile(r"[\(\)\[\]\{\}\"'\u2018\u2019\u201c\u201d\u300c\u300d~\u00b7\u2027\u2192/<>]")
_TTS_EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF\uFE0F\u20E3]")
_TTS_MD_RE = re.compile(r"(\*\*|__|```|`|\[.*?\]\(.*?\)|[#*_])")
_TTS_NUM_RE = re.compile(r"\d+(?:\.\d+)?")


def sentence_count(text: str) -> int:
    """문장 종결 부호 수 — 소수점·날짜의 점은 마스킹하고 . ? ! 만 센다."""
    masked = _TTS_NUM_RE.sub("N", str(text or ""))
    return len(re.findall(r"[.?!]", masked))


def tts_text_issues(raw: str) -> list[str]:
    """LLM 원문 tts_text 검사 — 1컷 1문장 · 25~45자(하드 50자) · 아라비아 숫자만 · 금지 문자 0."""
    t = str(raw or "").strip()
    issues: list[str] = []
    if not t:
        return ["tts_text 비어 있음"]
    n = len(t)
    if n < config.MIN_TTS_TEXT_CHARS:
        issues.append(f"tts_text 가 너무 짧음({n}자 < {config.MIN_TTS_TEXT_CHARS}자) — 컷당 25~45자가 좋습니다")
    elif n > config.MAX_TTS_TEXT_CHARS:
        issues.append(f"tts_text 가 너무 김({n}자 > {config.MAX_TTS_TEXT_CHARS}자) — 컷당 25~45자(하드 50자)")
    if _TTS_LATIN_RE.search(t):
        letters = "".join(sorted(set(_TTS_LATIN_RE.findall(t))))
        issues.append(f"영문자 금지({letters}) — 영문 약어는 한글 발음으로 쓰세요(IRP→아이알피, ISA→아이에스에이)")
    if _TTS_FORBIDDEN_RE.search(t):
        bad = "".join(sorted(set(_TTS_FORBIDDEN_RE.findall(t))))
        issues.append(f"금지 문자({bad}) — 괄호·따옴표·~··→·/·<태그>는 쓸 수 없습니다")
    if _TTS_EMOJI_RE.search(t):
        issues.append("이모지 금지")
    if _TTS_MD_RE.search(t):
        issues.append("마크다운 기호 금지")
    if not t.endswith((".", "?", "!")):
        issues.append("문장 끝이 . ? ! 로 끝나야 합니다")
    body = t[:-1] if t.endswith(("!", "?", ".")) else t
    if "!" in body:
        issues.append("문장 중간 ! 금지(문장 끝만 허용)")
    sc = sentence_count(t)
    if sc != 1:
        issues.append(f"1컷 1문장이어야 하는데 문장 종결 부호가 {sc}개 — 한 컷에는 한 문장만 쓰세요")
    nums = _TTS_NUM_RE.findall(t)
    if len(nums) > config.MAX_NUMBER_TOKENS_PER_CUT:
        issues.append(f"숫자 토큰 {len(nums)}개(>{config.MAX_NUMBER_TOKENS_PER_CUT}) — 컷당 2개 이하 권장, 3개 초과 금지")
    if t.count(",") > config.MAX_COMMAS_PER_CUT:
        issues.append(f"쉼표 {t.count(',')}개(>{config.MAX_COMMAS_PER_CUT}) — 컷당 1개 이하")
    issues.extend(speech.hangul_numeral_issues(t))
    return issues


def _nospace_len(s: str) -> int:
    return len(re.sub(r"\s+", "", s))


def _clean_hashtag(t: str) -> str:
    t = re.sub(r"[^0-9A-Za-z가-힣_#]", "", str(t or "").replace(" ", ""))
    if not t:
        return ""
    if not t.startswith("#"):
        t = "#" + t
    return t if len(t) > 1 else ""


# ---------------------------------------------------------------- 제목·배너 문구 검증
def _title_base(title: str) -> str:
    """표시 제목에서 #Shorts 를 떼어낸 본문."""
    return re.sub(r"#\s*shorts\b", "", str(title or ""), flags=re.I).strip()


def _title_core(title: str) -> str:
    """끝맺음 판정용 — #Shorts·끝의 해시태그·마지막 문장부호를 떼고 본다."""
    s = _title_base(title)
    s = re.sub(r"(?:\s*#[0-9A-Za-z가-힣_]+)+\s*$", "", s).strip()
    return re.sub(r"[\s!?.~…·\"'”’]+$", "", s)


def _title_dry_ending(title: str) -> str:
    """제목이 건조한 명사형(~안내·~확인·~정리·~상황·~혜택…)으로 끝나는지 — 2027-01-02 제목 강화 규칙.

    물음표로 끝나는 질문형 제목은 건조한 명사형으로 보지 않는다.
    """
    base = _title_base(title)
    if re.search(r"[?？]\s*$", base):
        return ""
    core = _title_core(title)
    for ending in sorted(config.TITLE_DRY_ENDINGS, key=len, reverse=True):
        if core.endswith(ending):
            return ending
    return ""


def _title_hook_signal(title: str) -> str:
    """제목에 하나는 있어야 하는 숫자·기한·손실 회피·경고·행동 촉구 신호(없으면 빈 문자열)."""
    base = _title_base(title)
    m = re.search(r"\d", base)
    if m:
        return m.group(0)
    for mark in ("?", "？", "!"):
        if mark in base:
            return mark
    for cue in config.TITLE_HOOK_SIGNALS:
        if cue == "주의" and not re.search(r"주의(?!보)", base):
            continue  # '한파주의보'의 '주의'는 신호어가 아니다
        if cue in base:
            return cue
    if re.search(r"(?:까지|전에)(?:\s|[,.!?]|$)", base) or re.search(r"\s전(?:\s|[,.!?]|$)", base):
        return "기한"
    return ""


def _title_clickbait_issues(field: str, text: str) -> list[str]:
    """과장·자극적 낚시 금지어(수익화·법적 위험 표현) 검사 — 제목·배너 공용."""
    issues: list[str] = []
    for term in config.TITLE_CLICKBAIT_BANNED:
        if term in text:
            issues.append(
                f"{field}에 과장·낚시 금지 표현({term}) — 허위·과장 없이 사실만으로 손실 회피·숫자·기한을 강조하세요"
            )
    return issues


def _plain_language_issues(field: str, text: str) -> list[str]:
    """행정 용어 직역·모호한 축약 검사(제목·배너 공용) — 2026-12-27 2호 제목 지적 반영."""
    issues: list[str] = []
    for term in config.PLAIN_LANGUAGE_BANNED_TERMS:
        if term in text:
            issues.append(
                f"{field}에 어려운 행정 용어를 그대로 씀({term}) — 초등학생도 아는 일상어로 풀어 쓰세요"
            )
    for phrase in config.AMBIGUOUS_SHORTHAND_PHRASES:
        if re.search(r"\s*".join(map(re.escape, phrase.split())), text):
            issues.append(
                f"{field}에 무엇이 어떻게 되는지 안 보이는 축약({phrase}) — 대상·숫자·이득을 일상어로 풀어 쓰세요"
            )
    return issues


def title_issues(title: str) -> list[str]:
    """유튜브 제목(#Shorts 제외) 검사 — 길이 15~60자, 모바일 잘림선(40자), 일상어, 행정 용어·축약 금지."""
    base = _title_base(title)
    issues: list[str] = []
    if len(base) < config.TITLE_MIN_CHARS:
        issues.append(f"youtube_title 이 너무 짧음({len(base)}자 < {config.TITLE_MIN_CHARS}자): {base!r}")
    elif len(base) > config.TITLE_MAX_CHARS:
        issues.append(
            f"youtube_title 이 너무 김({len(base)}자 > {config.TITLE_MAX_CHARS}자, #Shorts 제외): {base!r}"
        )
    # 모바일 피드 잘림(yt-package/title.py: 모바일은 40자 앞팎에서 잘림) — 넘더라도 핵심 숫자·기한이 앞 40자 안에 있어야 한다
    mobile = config.TITLE_MOBILE_CHARS
    if len(base) > mobile and not re.search(r"\d", base[:mobile]):
        issues.append(
            f"youtube_title 이 모바일 잘림선({mobile}자)을 넘는데 앞 {mobile}자 안에 숫자·기한이 없음({len(base)}자): {base!r} "
            f"— 핵심 숫자·대상을 앞쪽으로 옮기거나 {mobile}자 안으로 줄이세요"
        )
    issues.extend(_plain_language_issues("youtube_title", base))
    # 2027-01-02 근 님 승인 제목 강화 규칙 — 건조한 명사형 끝맺음 금지
    dry = _title_dry_ending(title)
    if dry:
        issues.append(
            f"youtube_title 이 건조한 명사형 끝맺음('~{dry}') — 보도자료 요약이 아니라 손실 회피·숫자·기한으로 "
            f"클릭을 부르는 문장으로 다시 쓰세요: {base!r}"
        )
    # 손실 회피·숫자·기한 자극 요소 필수
    if not _title_hook_signal(title):
        issues.append(
            f"youtube_title 에 숫자·기한이나 손실 회피·경고·행동 촉구 신호어가 없음: {base!r} — 숫자·기한 또는 "
            "'손해·놓치·모르·꼭·이것만·주의·마감' 같은 신호어를 넣으세요"
        )
    # 과장·자극적 낚시 금지(허위·과장·수익화·법적 위험 0%)
    issues.extend(_title_clickbait_issues("youtube_title", base))
    return issues


def _banner_dry_ending(banner: str) -> str:
    """배너 끝의 문장부호를 떼고 봤을 때 건조한 명사형(~연장·~안내·~브리핑…)으로 끝나는지."""
    core = re.sub(r"[\s!?.~…·\"'”’]+$", "", str(banner or ""))
    for ending in config.BANNER_DRY_ENDINGS:
        if core.endswith(ending):
            return ending
    return ""


def _banner_has_hook_signal(banner: str) -> bool:
    """배너에 숫자·기한·이득·경고·궁금증 같은 시선을 끄는 요소가 하나라도 있는지."""
    if re.search(r"\d", banner):
        return True
    if any(mark in banner for mark in ("?", "!", "→")):
        return True
    return any(cue in banner for cue in config.BANNER_HOOK_CUES)


def _banner_px_width(banner: str, size: int = config.BANNER_MIN_FONT) -> float:
    """노란 배너 한 줄 폭(px) 어림값 — 렌더 최소 글자 크기(34px)에서 배너 영역(940px)을 넘는지 본다."""
    em = 0.0
    for ch in str(banner or ""):
        if ch == " ":
            em += 0.30
        elif ch == "·":
            em += 0.45
        elif ch == "→":
            em += 0.72
        elif ch.isdigit() or ch.isascii():
            em += 0.58
        else:
            em += 1.0
    return em * size


def banner_issues(banner: str) -> list[str]:
    """노란 메인 배너(0.5초 훅) 검사 — 길이 6~26자, 한 줄 폭(모바일 잘림), 일상어, 건조한 명사형 끝맺음·후킹 요소 없음 반려."""
    issues: list[str] = []
    n = _nospace_len(banner)
    if n < config.BANNER_MIN_CHARS:
        issues.append(f"banner 가 너무 짧음({n}자 < {config.BANNER_MIN_CHARS}자): {banner!r}")
    elif n > config.MAX_BANNER_CHARS:
        issues.append(f"banner 가 너무 김({n}자 > {config.MAX_BANNER_CHARS}자): {banner!r}")
    px = _banner_px_width(banner)
    if px > config.BANNER_MAX_W:
        issues.append(
            f"banner 가 한 줄 폭({int(config.BANNER_MAX_W)}px, 최소 글자 {config.BANNER_MIN_FONT}px 기준 어림 {int(px)}px)을 "
            f"넘어 모바일에서 잘림: {banner!r} — 더 짧게 줄이세요"
        )
    dry = _banner_dry_ending(banner)
    if dry:
        issues.append(
            f"banner 가 건조한 명사형으로 끝남('~{dry}') — 보도자료 요약이 아니라 0.5초에 이목을 끄는 "
            "훅 한 줄(숫자·기한·이득·경고·질문)로 다시 쓰세요"
        )
    if not _banner_has_hook_signal(banner):
        issues.append(
            f"banner 에 시선을 끄는 요소(숫자·기한·이득·경고·질문)가 없음: {banner!r} — "
            "가장 강한 숫자·기한·이득을 앞세운 훅 한 줄로 다시 쓰세요"
        )
    issues.extend(_plain_language_issues("banner", banner))
    return issues


# ---------------------------------------------------------------- 제목 ↔ 배너 한 쌍 검사
_PARTICLE_SUFFIXES = (
    "에서는", "에서도", "으로는", "까지는", "부터는", "이라고", "이라는", "에서", "에게", "까지",
    "부터", "보다", "처럼", "으로", "라고", "이나", "은", "는", "이", "가", "을", "를", "의",
    "에", "로", "와", "과", "도", "만", "나",
)


def _normalize_pair_text(text: str) -> str:
    """비교용 정규화 — #Shorts 제거, 12/31·12월 31일 → 12월31일, '10만 원'·'10만원' → 10만원."""
    s = _title_base(text)
    s = re.sub(r"(\d{1,2})\s*/\s*(\d{1,2})", r"\1월\2일", s)
    s = re.sub(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일", r"\1월\2일", s)
    s = re.sub(r"(\d[\d,.]*)\s*(만|억|천)\s*(원|년|개월|가지|개|명|회|곳)", r"\1\2\3", s)
    s = re.sub(r"(\d[\d,.]*)\s*(원|년|월|일|개월|가지|개|명|회|곳|%|퍼센트)", r"\1\2", s)
    return s


def _pair_tokens(text: str) -> list[str]:
    """제목·배너 단어 비교용 토큰 — 조사·불용어·한 글자를 뺀 내용어."""
    out: list[str] = []
    for raw in re.findall(r"[0-9A-Za-z가-힣]+", _normalize_pair_text(text)):
        tok = raw.lower()
        if len(tok) < 2:
            continue
        if re.fullmatch(r"[가-힣]+", tok):
            for suf in _PARTICLE_SUFFIXES:
                if tok.endswith(suf) and len(tok) - len(suf) >= 2:
                    tok = tok[: -len(suf)]
                    break
        if tok in config.PAIR_STOPWORDS:
            continue
        if tok not in out:
            out.append(tok)
    return out


def _pair_compact(text: str) -> str:
    """문장 유사도 비교용 — 숫자 표기·띄어쓰기·문장부호를 뺀 영숫자만 남긴다."""
    return "".join(ch.lower() for ch in _normalize_pair_text(text) if ch.isalnum())


def pairing_issues(title: str, banner: str) -> list[str]:
    """제목 ↔ 노란 배너 한 쌍 검사 — 판박이 복붙만 반려한다(2026-12-29 현실화).

    근 님 승인: "오히려 배너에 들어간 글자를 한 번 더 말해주면 기억하기 좋다".
    → 1월·중순·간소화·개통·연말정산 같은 핵심 키워드가 3~4개 겹치는 것은 정상 허용한다.
    두 문장을 그대로 복사했거나(정규화 문자열 완전 일치) 문장 유사도(SequenceMatcher ratio)가
    PAIR_SIMILARITY_MAX(0.78) 이상으로 판박이 수준일 때만 반려한다.
    """
    t_norm = _pair_compact(title)
    b_norm = _pair_compact(banner)
    if not t_norm or not b_norm:
        return []
    ratio = difflib.SequenceMatcher(None, t_norm, b_norm, autojunk=False).ratio()
    exact = t_norm == b_norm
    if not exact and ratio < config.PAIR_SIMILARITY_MAX:
        return []
    t_tokens = set(_pair_tokens(title))
    shared = [t for t in _pair_tokens(banner) if t in t_tokens]
    kind = "정규화 문자열 완전 일치" if exact else f"문장 유사도 {ratio:.2f} ≥ {config.PAIR_SIMILARITY_MAX:.2f}"
    shared_txt = f" (겹친 핵심어: {', '.join(repr(t) for t in shared[:4])})" if shared else ""
    return [
        f"youtube_title 과 banner 가 판박이 복붙 수준({kind}){shared_txt} — "
        "제목=검색·정보 요약, 노란 배너=0.5초 훅으로 서로 다른 문장으로 다시 쓰세요. "
        "핵심 키워드 1~2개가 겹치는 것은 기억에 도움이 되므로 괜찮습니다"
    ]


def normalize_image_key(raw: str, post: dict) -> str:
    """LLM 이 준 이미지 이름을 cover|photo-1|photo-2|diagram|outro 로 정규화. 없으면 빈 문자열."""
    s = str(raw or "").strip().lower()
    s = s.replace("assets/images/posts/", "")
    if not s:
        return ""
    if "outro" in s or s in ("cta", "end", "endcard"):
        return "outro"
    if s.startswith("diagram") or ".svg" in s:
        return "diagram" if post["images"].get("diagram") else ""
    if s.startswith("cover") or s in ("thumbnail", "thumb"):
        return "cover" if post["images"].get("cover") else ""
    m = re.match(r"photo[-_ ]?(\d+)", s)
    if m:
        k = f"photo-{m.group(1)}"
        return k if post["images"].get(k) else ""
    return ""


def outro_cut(index: int) -> dict:
    """마지막 아웃트로 컷 — 구독·좋아요 유도 멘트 고정(근 님 요청 2026-12-27)."""
    return {
        "id": f"s{index}_outro",
        "role": "outro",
        "tts_text": config.OUTRO_TTS_TEXT,
        "tts_hint": config.OUTRO_TTS_TEXT,
        "steps": copy.deepcopy(config.OUTRO_STEPS),
        "chip": None,
        "chip_color": None,
        "image": "outro",
        "highlight_rows": [],
    }


def _norm_index_map(text: str) -> tuple[str, list[int]]:
    """norm_alnum 문자열과 그 글자들이 text 에서 있던 원래 위치 목록."""
    idx = [i for i, ch in enumerate(text) if ch.isalnum()]
    return "".join(text[i].lower() for i in idx), idx


def _literal_cue(cue: str, tts_text: str) -> str:
    """정규화(norm_alnum) 기준으로 tts_text 안에 있으면 실제 부분 문자열을 돌려준다."""
    target = norm_alnum(cue)
    if not target:
        return ""
    if cue in tts_text:
        return cue
    norm, idx = _norm_index_map(tts_text)
    p = norm.find(target)
    if p < 0:
        return ""
    return tts_text[idx[p]: idx[p + len(target) - 1] + 1]


def _normalize_steps(raw_steps, tts_text: str) -> tuple[list[dict], list[str]]:
    errors: list[str] = []
    steps: list[dict] = []
    if not isinstance(raw_steps, list) or not raw_steps:
        return [], ["steps 가 비어 있음"]
    if len(raw_steps) > config.MAX_STEPS_PER_CUT:
        raw_steps = raw_steps[: config.MAX_STEPS_PER_CUT]
    tts_norm = norm_alnum(tts_text)
    for si, st in enumerate(raw_steps):
        if not isinstance(st, dict):
            errors.append(f"step[{si}] 형식 오류")
            continue
        raw_lines = st.get("lines")
        if isinstance(raw_lines, str):
            raw_lines = [raw_lines]
        if not isinstance(raw_lines, list) or not (1 <= len(raw_lines) <= config.MAX_LINES_PER_STEP):
            errors.append(f"step[{si}] lines 는 1~{config.MAX_LINES_PER_STEP}줄")
            continue
        lines = [_clean_line(x) for x in raw_lines]
        lines = [x for x in lines if x]
        if not lines:
            errors.append(f"step[{si}] lines 비어 있음")
            continue
        hl = st.get("hl")
        hl_list = [str(x).strip() for x in hl if str(x).strip()] if isinstance(hl, list) else []
        # 품사 기반 자막 줄바꿈 보정(kiwipiepy, 0토큰) — 너무 긴 줄은 LLM 재요청 없이
        # 어절 경계에서 조사·어미를 붙인 채 다시 나눈다. 쪼갤 수 없으면 기존처럼 오류로 남긴다.
        lines = caption_lines.refit_caption_lines(lines, max_chars=config.MAX_LINE_NOSPACE,
                                                  max_lines=config.MAX_LINES_PER_STEP, protect=hl_list)
        for ln in lines:
            if _nospace_len(ln) > config.MAX_LINE_NOSPACE:
                errors.append(f"step[{si}] 자막 줄이 너무 김({_nospace_len(ln)}자>{config.MAX_LINE_NOSPACE}): {ln}")
        hl_ok = [x for x in hl_list if any(x in ln for ln in lines)][:3]

        cue = speech.speech_text(str(st.get("cue") or "").strip())
        cue_norm = norm_alnum(cue)
        if cue_norm and cue_norm in tts_norm:
            cue = _literal_cue(cue, tts_text)
        else:
            # cue 가 발음 표기와 어긋나면 첫 줄 앞부분으로 대체 시도, 그래도 없으면 None(비율 폴백)
            alt = speech.speech_text(lines[0])
            probe = norm_alnum(alt)[:8]
            alt_cue = _literal_cue(probe, tts_text) if probe else ""
            if probe and probe in tts_norm and alt_cue:
                cue = alt_cue
            else:
                cue = ""
        steps.append({"lines": lines, "cue": cue, "hl": hl_ok})
    return steps, errors


def script_length_issues(cuts: list, *, outro_included: bool = False) -> list[str]:
    """대본 전체 발화 길이 상한(MAX_SCRIPT_TTS_CHARS) 검사 — 아웃트로 포함 모든 cuts tts_text 합계.

    300자(1.2배속 약 35~40초)를 넘으면 게이트에서 반려해 LLM 이 더 짧게 다시 쓰게 한다.
    긴 대본(376~388자)에서 Gemini TTS 가 중간 문단 120~140자를 빼먹은 2026-12-29 실사고 재발 방지.
    """
    # 총 길이는 LLM 원문(tts_hint, 아라비아 숫자 원문) 기준 — TTS 직전 preflight_lint 도 같은 기준을 쓴다.
    total = sum(len(str(c.get("tts_hint") or c.get("tts_text") or "")) for c in (cuts or []) if isinstance(c, dict))
    if not outro_included:
        total += len(config.OUTRO_TTS_TEXT)
    if total > config.MAX_SCRIPT_TTS_CHARS:
        outro = 0 if outro_included else len(config.OUTRO_TTS_TEXT)
        body = total - outro
        budget = config.MAX_SCRIPT_TTS_CHARS - len(config.OUTRO_TTS_TEXT)
        return [
            f"대본 전체 발화 길이가 너무 김({total}자 > {config.MAX_SCRIPT_TTS_CHARS}자, 본문 {body}자 + 아웃트로 {outro}자) "
            f"— 1.2배속 약 35~40초 안에 끝나야 Gemini TTS 가 문장을 빼먹지 않습니다. "
            f"본문 cuts 의 tts_text 합계를 {budget}자 이내(컷당 30~45자)로 짧게 다시 쓰세요"
        ]
    return []


def validate_script(raw: dict, post: dict, comment_style_index: int = 0) -> tuple[dict | None, list[str]]:
    """LLM 원본 JSON 을 검증·보정한다. 치명 오류가 있으면 (None, errors)."""
    if not isinstance(raw, dict):
        return None, ["응답이 JSON 객체가 아님"]
    errors: list[str] = []

    # 제목 — 초등학생도 바로 이해하는 일상어 클릭형. 위반은 errors 에 넣어 LLM 재생성 유도
    raw_title = _clean_line(raw.get("youtube_title") or raw.get("title") or "")
    title = raw_title or _clean_line(post.get("title") or "생활콕 정보")
    if not raw_title:
        errors.append("youtube_title 없음 — 일상어 클릭형 제목(25~40자, 핵심 숫자·대상·이득) 필요")
    errors.extend(title_issues(title))

    # 요약 줄 — 첫 두 줄이 유튜브 검색 스니펫·미리보기에 그대로 보인다(yt-seo)
    dlines = raw.get("description_lines") or raw.get("summary") or []
    if isinstance(dlines, str):
        dlines = [dlines]
    dlines = [_clean_line(x) for x in dlines if _clean_line(x)][:2]
    if not dlines:
        dlines = [_clean_line(x) for x in (post.get("summary") or []) if _clean_line(x)][:2]
    if not dlines:
        dlines = [_clean_line(post.get("description") or post.get("title") or "")] if (post.get("description") or post.get("title")) else []

    # 해시태그
    tags = raw.get("hashtags") or []
    if isinstance(tags, str):
        tags = tags.split()
    hashtags: list[str] = []
    for t in tags if isinstance(tags, list) else []:
        h = _clean_hashtag(t)
        if h and h not in hashtags:
            hashtags.append(h)
    hashtags = hashtags[:5]

    top_pill = _clean_line(raw.get("top_pill") or "")
    if not top_pill or _nospace_len(top_pill) > config.MAX_PILL_CHARS:
        top_pill = "생활콕 · 핵심 3분 정리"
    default_banner = top_pill if top_pill != "생활콕 · 핵심 3분 정리" else "생활콕 · 핵심 정리"
    raw_banner = _clean_line(raw.get("banner") or raw.get("banner_title") or "")
    banner = raw_banner or default_banner
    if not raw_banner:
        errors.append("banner 없음 — 0.5초에 이목을 끄는 숫자·기한·이득 훅 한 줄(공백 제외 8~20자)로")
    else:
        errors.extend(banner_issues(raw_banner))
        errors.extend(pairing_issues(title, raw_banner))
        if _nospace_len(banner) > config.MAX_BANNER_CHARS:
            banner = banner[: config.MAX_BANNER_CHARS].strip()

    # 컷
    raw_cuts = raw.get("cuts")
    if not isinstance(raw_cuts, list) or not raw_cuts:
        return None, ["cuts 가 없음"]
    # LLM 이 아웃트로 컷을 스스로 만든 경우 잘라낸다(아웃트로는 코드가 항상 덧붙임)
    while len(raw_cuts) > config.MIN_BODY_CUTS and isinstance(raw_cuts[-1], dict):
        last_tts = str(raw_cuts[-1].get("tts_text") or "")
        if "구독" in last_tts or "좋아요" in last_tts:
            raw_cuts = raw_cuts[:-1]
        else:
            break
    if len(raw_cuts) > config.MAX_BODY_CUTS:
        raw_cuts = raw_cuts[: config.MAX_BODY_CUTS]
    if len(raw_cuts) < config.MIN_BODY_CUTS:
        errors.append(f"본문 컷이 {len(raw_cuts)}개뿐(최소 {config.MIN_BODY_CUTS}개)")

    avail = [k for k in ("cover", "photo-1", "photo-2", "diagram") if post["images"].get(k)]
    used_images: set[str] = set()
    cuts: list[dict] = []
    raw_cut_texts: list[str] = []
    for ci, rc in enumerate(raw_cuts):
        if not isinstance(rc, dict):
            errors.append(f"cuts[{ci}] 형식 오류")
            continue
        raw_tts_text = _clean_line(rc.get("tts_text") or rc.get("spoken") or "")
        if not raw_tts_text:
            errors.append(f"cuts[{ci}] tts_text 비어 있음")
            continue
        # 2026-12-29 최종 합의 게이트: 1컷 1문장 · 25~45자(하드 50) · 아라비아 숫자+%·℃만 · 금지문자 0 · 한글 수사 금지
        errors.extend(f"cuts[{ci}] {e}" for e in tts_text_issues(raw_tts_text))
        # 숫자 표기는 코드가 100% 통일한다 — LLM 이 한글 수사로 써도(유효한 값이면) 아라비아 숫자로 되돌리고,
        # TTS 발음용 한글 띄어 읽기는 speech.speech_text 가 일관되게 만든다.
        digit_text = speech.hangul_to_digits(raw_tts_text)
        tts_text = speech.speech_text(digit_text)
        errors.extend(f"cuts[{ci}] 발화형 {e}" for e in speech.speech_lint_issues(tts_text))
        steps, serr = _normalize_steps(rc.get("steps"), tts_text)
        errors.extend(f"cuts[{ci}] {e}" for e in serr)
        if not steps:
            continue
        chip = _clean_line(rc.get("chip") or "") or None
        if chip and _nospace_len(chip) > config.MAX_CHIP_CHARS:
            chip = chip[: config.MAX_CHIP_CHARS].strip()
        chip_color = str(rc.get("chip_color") or "blue").strip().lower()
        if chip_color not in config.CHIP_COLORS:
            chip_color = "blue"
        img = normalize_image_key(rc.get("image"), post)
        if img == "outro" or img not in avail:
            img = "cover" if (ci == 0 and "cover" in avail) else (avail[0] if avail else "cover")
        if ci > 0 and img == "cover" and "cover" in used_images and len(avail) > 1:
            # 같은 이미지 반복을 줄인다: 아직 안 쓴 이미지가 있으면 그쪽으로
            for k in avail:
                if k not in used_images:
                    img = k
                    break
        used_images.add(img)
        hl_rows: list[int] = []
        if img == "diagram" and post.get("diagram_is_table") and isinstance(rc.get("highlight_rows"), list):
            for v in rc["highlight_rows"]:
                try:
                    iv = int(v)
                except (TypeError, ValueError):
                    continue
                if 0 <= iv <= 12 and iv not in hl_rows:
                    hl_rows.append(iv)
            hl_rows = sorted(hl_rows)[:3]
        role = "hook" if ci == 0 else "body"
        cid = "s1_hook" if ci == 0 else f"s{ci + 1}"
        cuts.append({
            "id": cid, "role": role, "tts_text": tts_text,
            # Whisper 힌트는 아라비아 숫자 원문 — LLM 이 수사로 쓴 경우에도 숫자로 되돌려 준다(숫자로 전사 유도)
            "tts_hint": digit_text,
            "steps": steps,
            "chip": chip, "chip_color": chip_color if chip else None, "image": img,
            "highlight_rows": hl_rows,
        })
        raw_cut_texts.append(raw_tts_text)

    # 전체 발화 길이 상한(300자, 아웃트로 포함) — 넘으면 반려·재작성
    if cuts:
        errors.extend(script_length_issues(cuts))

    # 훅 검사 — cuts[0] 의 첫 문장(0~3초 훅)이 밋밋·건조하면 점수 미달로 반려(재생성)
    # 훅 점수는 숫자("12월 31일", "1만 원")가 보이는 원문 기준으로 채점한다(한글 수사 변환 전).
    hook_check = None
    if cuts:
        first_raw = raw_cut_texts[0]
        hook_check = hooks.score_hook(hooks.first_sentence(first_raw))
        errors.extend(hooks.hook_issues(first_raw))

    if errors:
        return None, errors

    total = len(cuts) + 1
    cuts.append(outro_cut(total))

    # 첫 고정 댓글 문구(스타일 로테이션 + 주제 맞춤 질문) — 5개 스타일을 돌아가며 배정
    topic = comments.topic_of(post, {"topic": raw.get("topic"), "hashtags": hashtags})
    comment_options = comments.normalize_comment_options(raw.get("comment_options"), topic)
    locked_raw = raw.get("locked_tokens")
    locked_tokens = ([str(x).strip() for x in locked_raw if str(x).strip()]
                     if isinstance(locked_raw, list) else [])
    pron_raw = raw.get("pron_map")
    pron_map = pron_raw if isinstance(pron_raw, dict) else {}
    script = {
        "youtube_title": title,
        "description_lines": dlines,
        "hashtags": hashtags,
        "top_pill": top_pill,
        "banner": banner,
        "topic": topic,
        "comment_options": comment_options,
        "hook_check": hook_check,
        "locked_tokens": locked_tokens,
        "pron_map": pron_map,
        "cuts": cuts,
    }
    comment = comments.build_comment(post, script, comment_style_index)
    script["comment"] = comment
    script["comment_text"] = comment["text"]
    script["comment_style"] = comment["style"]
    return script, []


# ---------------------------------------------------------------- 제목·설명
def finalize_title(raw_title: str, post: dict) -> str:
    t = re.sub(r"\s+", " ", str(raw_title or "").strip()).strip('"').strip()
    if not t:
        t = re.sub(r"\s+", " ", str(post.get("title") or "생활콕 정보")).strip()
    if len(t) > config.MAX_TITLE_CHARS:
        t = t[: config.MAX_TITLE_CHARS].rstrip()
    if "#shorts" not in t.lower():
        suffix = " #Shorts"
        t = t[: config.MAX_TITLE_CHARS - len(suffix)].rstrip() + suffix
    return t


def full_hashtags(script: dict) -> list[str]:
    out: list[str] = []
    for t in list(script.get("hashtags") or []) + list(config.YT_BASE_HASHTAGS):
        h = _clean_hashtag(t)
        if h and h.lower() not in {x.lower() for x in out}:
            out.append(h)
    return out[:10]


def build_description(script: dict, post: dict) -> str:
    """설명란 — 유튜브가 접기 전에 보여 주는 앞 두 줄(검색 스니펫)에 요약, 바로 밑에 원문 링크를 둔다(yt-seo)."""
    lines = [f"· {ln}" for ln in (script.get("description_lines") or [])[:2]]
    parts = []
    if lines:
        parts.append("\n".join(lines))
    parts.append(f"자세한 내용과 정리 표는 블로그에서 확인하세요 👉 {post['url']}")
    if script.get("comment_text"):
        # 첫 고정 댓글 문구를 설명란에도 같은 내용으로 남긴다(댓글 API 스코프 없이도 팬이 볼 수 있게)
        parts.append(str(script["comment_text"]))
    parts.append(" ".join(full_hashtags(script)))
    return "\n\n".join(parts)


def build_tags(script: dict) -> list[str]:
    """검색 태그 — 주제어를 맨 앞에 두고 해시태그·브랜드 태그를 이어 붙인다(중복 제거, 최대 YT_MAX_TAGS개)."""
    out: list[str] = []
    raw = [script.get("topic")] + list(script.get("hashtags") or []) + list(config.YT_BASE_HASHTAGS)
    for t in raw:
        t = re.sub(r"\s+", " ", str(t or "")).strip().lstrip("#").strip()
        if not t or t.lower() in {x.lower() for x in out}:
            continue
        out.append(t)
    return out[: config.YT_MAX_TAGS]


# ---------------------------------------------------------------- 프롬프트
def _image_desc(post: dict) -> str:
    notes = post.get("image_notes") or {}
    rows = []
    for k in ("cover", "photo-1", "photo-2"):
        if post["images"].get(k):
            rows.append(f"- {k}: {notes.get(k) or k}")
    if post["images"].get("diagram"):
        diag_note = notes.get("diagram") or "본문 도표"
        kind = "표(데이터 행 강조 가능)" if post.get("diagram_is_table") else "도표(그래픽)"
        nrows = max(0, len(post["tables"][0]["rows"])) if post.get("tables") else 0
        rows.append(f"- diagram: {diag_note} — {kind}, 표 데이터 행 수 {nrows}")
    return "\n".join(rows) or "- (이미지 없음: cover 사용)"


def build_prompt(post: dict, prev_errors: list[str] | None = None) -> str:
    summary = "\n".join(f"- {s}" for s in (post.get("summary") or []))
    body = (post.get("body_text") or "")[:3600]
    schema = (
        '{\n'
        ' "youtube_title": "유튜브 제목: 초등학생도 바로 이해하는 일상어 클릭형(25~40자, 핵심 숫자·대상·이득 포함, #Shorts 는 시스템이 붙임)",\n'
        ' "description_lines": ["핵심 요약 2줄(각 40자 이내) — 첫 두 줄이 검색 스니펫·미리보기에 그대로 보임"],\n'
        ' "hashtags": ["#핵심해시태그 3~5개 — 제도명·대상·기간 등 검색에 쓸 실제 단어"],\n'
        ' "topic": "이 글의 핵심 주제어(10자 이내, 예: 고향사랑기부제)",\n'
        ' "comment_options": ["댓글 선택형 질문에 쓸 갈림길 A(14자 이내)", "갈림길 B(14자 이내)"],\n'
        ' "top_pill": "맨 위 흰색 pill 문구(예: 고향사랑기부제 · 핵심 3분 정리, 24자 이내)",\n'
        ' "banner": "노란 배너(0.5초 훅): 시선을 끄는 숫자·기한·이득 한 줄(공백 제외 8~20자, 최대 26자, '
        '예: 12/31 마감! 놓치면 손해 / 안 챙기면 손해! 연말정산 3가지)",\n'
        ' "cuts": [\n'
        '   {"tts_text": "이 컷에서 읽을 말(1문장만, 25~45자 최대 50자, 존댓말, 숫자·날짜·금액·%·℃는 아라비아 숫자와 기호 그대로: 2027년, 10%, 3년간)",\n'
        '    "steps": [{"lines": ["자막 1줄", "자막 2줄"], "cue": "tts_text 에 그대로 있는 첫 구절", "hl": ["강조어"]}],\n'
        '    "chip": "프레임 위 짧은 배지(12자 이내) 또는 null", "chip_color": "red|blue|amber|green|pink|purple|teal|orange|slate",\n'
        '    "image": "cover|photo-1|photo-2|diagram", "highlight_rows": [0]}\n'
        ' ],\n'
        ' "locked_tokens": ["대본에 나오는 고유명사·약어의 TTS 표기(예: 국민연금, 아이알피) — 없으면 []"],\n'
        ' "pron_map": {"아이알피": "IRP"}\n'
        '}'
    )
    banned = ", ".join(config.PLAIN_LANGUAGE_BANNED_TERMS)
    ambig = " / ".join(config.AMBIGUOUS_SHORTHAND_PHRASES)
    tlo, thi = config.TITLE_TARGET_CHARS
    blo, bhi = config.BANNER_TARGET_CHARS
    banner_good = " / ".join(f'"{x}"' for x in config.BANNER_GOOD_EXAMPLES)
    banner_bad = " / ".join(f'"{x}"' for x in config.BANNER_BAD_EXAMPLES)
    dry_endings = "·".join(f"~{x}" for x in config.BANNER_DRY_ENDINGS)
    title_dry_endings = "·".join(f"~{x}" for x in config.TITLE_DRY_ENDINGS)
    title_clickbait = ", ".join(config.TITLE_CLICKBAIT_BANNED)
    title_pairs = " / ".join(
        f'❌ "{b}" → ✅ "{a}"' for b, a in zip(config.TITLE_BEFORE_EXAMPLES, config.TITLE_AFTER_EXAMPLES)
    )
    hook_good = " / ".join(f'"{x}"' for x in config.HOOK_GOOD_EXAMPLES)
    hook_bad = " / ".join(f'"{x}"' for x in config.HOOK_BAD_EXAMPLES)
    formula_lines = "\n".join(
        f"     · {f['name']}: {f['shape']} (예: \"{f['example']}\")" for f in hooks.HOOK_FORMULAS
    )
    h_lo, h_hi = config.HOOK_BREVITY_CHARS
    mobile = config.TITLE_MOBILE_CHARS
    max_chars = config.MAX_SCRIPT_TTS_CHARS
    body_budget = max_chars - len(config.OUTRO_TTS_TEXT)
    tts_required = """[TTS 대본 필수 규칙]
1) 본문 5~6컷, 각 컷은 1문장만. 컷당 25~45자(최대 50자). 아웃트로(57자) 포함 전체 300자 이내.
2) 금액·날짜·비율·측정·법적 수치만 아라비아 숫자로 쓰고 %·℃ 기호는 그대로 둔다. 한글 수사(이십이십칠년, 삼 년간, 십 퍼센트)는 쓰지 않는다. 관용 수량사(한 명, 두 가지, 첫째)는 한글 허용.
3) 컷당 숫자 토큰은 2개 이하(3개 초과 금지), 쉼표는 1개 이하.
4) 금지 문자: 영문자, 괄호()[]{} , 모든 따옴표, ~ · → / ! (문장 끝 제외), 이모지, 마크다운, <태그>. 영문 약어는 한글 발음으로 쓴다(IRP→아이알피).
5) 문장은 반드시 마침표(.)로 끝낸다."""
    rules = f"""규칙:
1) "cuts" 는 정확히 5~6개(권장 6컷). 각 컷은 1문장만, 25~45자(하드 50자). 아웃트로(구독·좋아요 멘트)는 시스템이 자동으로 덧붙이므로 넣지 마세요.
1-0) 전체 분량 상한(필수): 모든 cuts 의 tts_text 를 합친 길이(아웃트로 {len(config.OUTRO_TTS_TEXT)}자 포함, 공백·기호 포함)가 {max_chars}자 이내여야 합니다(1.2배속 약 35~40초). 본문 5~6컷 합계 {body_budget}자 이내, 컷당 25~45자로 짧고 굵게 쓰세요. {max_chars}자를 넘으면 반려·재작성됩니다(Gemini TTS 가 긴 대본에서 문장을 빼먹기 때문).
1-1) youtube_title 작성 규칙(시청자는 영상 전에 제목만 보고 누릅니다):
   · 초등학생도 바로 이해하는 일상어로, '누가·얼마·언제까지·무엇이 달라지는지(또는 무엇을 받는지)'가 제목만 봐도 보이게 씁니다. 공백 포함 {tlo}~{thi}자(#Shorts 제외, {config.TITLE_MIN_CHARS}~{config.TITLE_MAX_CHARS}자 범위 밖이면 반려), 모바일 피드 잘림선인 앞 {mobile}자 안에 핵심 숫자·대상이 다 보이게(숫자·기한이 앞 {mobile}자 밖에만 있으면 반려), 궁금증이나 이득이 느껴지는 클릭형(질문·느낌표 허용).
   · 행정 용어를 그대로 쓰거나 줄여 쓰지 마세요. 금지 용어: {banned}. 쉬운 말로 바꿔 쓰세요(예: '부탄가스 판매부과금 면제' → '부탄가스 값 부담 덜어', '국세 납부기한 연장' → '세금 내는 기한 늘려', '장애인 고용부담금' → '회사가 내는 장애인 고용 부담금').
   · 주어·대상이 빠져 뜻이 안 통하는 축약 금지: {ambig} 같은 조합은 쓰지 마세요(나쁜 예: "부탄가스 면제 연장" — 무엇이 면제되는지 안 보임). 좋은 예: "우박 피해 세금 2년 연장! 부탄가스 값 부담 덜어주는 정책 3가지", "12월 31일 마감! 고향사랑기부제 10만 원 내면 13만 원 돌려받는 법".
   · 글에 없는 숫자·사실, 과장·낚시('충격', '무조건', '역대급') 금지. 금지 표현: {title_clickbait}.
   · 건조한 명사형 끝맺음 금지({title_dry_endings}) — '~안내·~확인·~정리·~상황·~혜택'으로 밋밋하게 끝나면 반려·재생성됩니다.
   · 제목에는 숫자·기한 또는 손실 회피·경고·행동 촉구 신호어(손해·놓치·못 받·날아·깎·터지·주의·마감·전·모르·그냥·안 하면·꼭·이것만·왜·?)가 최소 1개 있어야 합니다(없으면 반려).
   · 제목 Before/After(오늘 1/2 실제 게시물): {title_pairs}
1-2) banner(노란 배너)는 영상 맨 위에서 시청자가 0.5초 만에 눈에 담는 '쇼츠 메인 훅'입니다. 보도자료 제목·요약처럼 쓰지 말고, 스크롤을 멈추게 하는 강한 한 줄(질문·느낌표·경고·숫자·기한·이득)로 쓰세요.
   · 공백 제외 {blo}~{bhi}자(최대 {config.MAX_BANNER_CHARS}자, 한 줄에 들어가야 하므로 최소 글자 {config.BANNER_MIN_FONT}px에서도 영상 폭 안에 들어가는 길이). 숫자·금액·기한·이득·경고·변화·궁금증 중 최소 하나가 반드시 보여야 합니다. 좋은 예: {banner_good}
   · 건조한 행정 명사형 끝맺음 금지({dry_endings}). 나쁜 예: {banner_bad} — 모두 반려·재생성됩니다.
   · 행정 용어·축약 금지(제목과 동일). 글에 없는 숫자·사실, 과장·낚시('충격', '무조건', '역대급') 금지.
1-3) cuts[0] 의 첫 문장은 영상이 시작되자마자 0~3초 안에 나오는 '훅'입니다. 인사·자기소개·"이번 영상에서는 ~알아보겠습니다" 같은 예고로 시작하지 말고, 아래 훅 공식 중 글에 맞는 것을 골라 첫 문장을 쓰세요(첫 문장은 공백 제외 {h_lo}~{h_hi}자, cuts[0] 전체는 1~2문장):
{formula_lines}
   · 좋은 훅은 다섯 가지 중 셋 이상을 갖습니다: ①구체성(숫자·금액·기한) ②시청자 지목(여러분·~시나요?·~라면) ③손실·이득(손해·놓치면·못 받는) ④궁금증(질문·'아직도·모르셨죠?') ⑤짧음(0~3초에 끝나는 한 문장).
   · 좋은 예: {hook_good}
   · 나쁜 예(반려): {hook_bad}
1-4) youtube_title 과 banner 는 한 쌍입니다. 제목 = 검색창에 칠 말과 정보 요약, 노란 배너 = 0.5초에 시선을 끄는 이득·기한·경고 훅.
   · 배너에 들어간 핵심 키워드(예: '1월', '중순', '간소화', '개통', '연말정산')를 제목이 한 번 더 말해 주는 것은 기억에 도움이 되므로 정상 허용합니다(3~4개가 겹쳐도 괜찮습니다).
   · 다만 제목과 배너를 통째로 복사하거나 문장 대부분이 같은 판박이 복붙(문장 유사도 0.78 이상)은 반려됩니다. 두 문장은 서로 다른 역할로 다시 쓰세요.
   · 좋은 예: 제목 "1월 중순 홈택스 간소화 개통! 연말정산 미리 준비할 3가지" + 배너 "1월 중순 간소화 개통, 놓치면 손해!".
   · 나쁜 예(복붙): 제목 "1월 중순 홈택스 간소화 개통! 연말정산 미리 준비할 3가지" + 배너 "1월 중순 홈택스 간소화 개통! 연말정산 미리 준비할 3가지".
1-5) description_lines 는 딱 2줄(각 40자 이내). 첫 두 줄이 유튜브 검색 스니펫·미리보기에 그대로 보입니다. 시청자가 검색창에 칠 핵심 검색어(제도 이름·대상·숫자·기한)를 넣어 '이 영상이 무엇을 주는지'를 두 줄 안에 보여 주세요.
3) cuts[1:] 은 핵심 포인트를 한 컷에 하나씩. 글에 있는 숫자·기한·대상만 정확히 쓰고, 글에 없는 사실은 절대 만들지 마세요.
4) tts_text: 구어체 존댓말 1문장만, 25~45자(하드 50자). 숫자·날짜·금액·비율·개수는 반드시 아라비아 숫자와 기호 그대로 쓰세요 — 예: "2027년", "10%", "3년간", "12월 31일", "900만 원", "1,485,000원", "119개월". 한글로 숫자를 풀어 쓰지 마세요("이십이십칠년", "이천이십육년", "삼 년간", "십 퍼센트", "열여섯 자리", "백십구 개월" 모두 금지 — 잘못 쓰면 TTS·검수에서 다른 숫자로 읽힙니다). %·℃ 기호도 그대로 두고 "퍼센트"·"도"로 바꾸지 마세요. 영문자(A-Za-z), 괄호()[]{{}}, 모든 따옴표, ~ · → / (문장 끝 제외), 이모지, 마크다운, <태그> 금지. 영문 약어는 한글 발음으로 쓰세요("IRP"→"아이알피", "ISA"→"아이에스에이"). TTS 발음용 한글 띄어 읽기는 시스템이 코드로 자동 변환합니다. 화면 자막 steps.lines 도 아라비아 숫자 그대로 쓰세요.
5) 각 컷 steps 는 1~3개. step 하나가 자막 화면 한 장입니다. lines 는 1~2줄, 각 줄은 공백 제외 16자 이내로 짧고 굵게.
6) cue 는 그 step 이 말해질 때 tts_text 에 그대로 들어 있는 첫 구절(2~10자, tts_text 와 똑같은 표기). hl 은 lines 안에 글자 그대로 있는 핵심 단어 1~2개(노란색 강조).
7) chip 은 프레임 위 컬러 배지(예: "12/31 마감", "세액공제 100%", "3분 신청"), 없으면 null. chip_color 는 제시한 색 이름 중 하나.
8) image: cuts[0] 은 "cover". 숫자·표 설명 컷은 "diagram". 나머지는 "photo-1"/"photo-2" 중 아직 안 쓴 것.
9) highlight_rows: image 가 "diagram" 이고 표일 때만 강조할 데이터 행 번호 배열(헤더 제외, 첫 행=0). 아니면 생략.
10) comment_options: 영상 주제에서 나오는 실제 갈림길 두 가지를 A, B 선택지로(예: "10만 원만 내기", "20만 원까지 내기"). 댓글의 "A vs B" 질문에 쓰입니다.
11) 금지: 글에 없는 추측·과장, 이모지, "구독·좋아요" 문구(아웃트로와 첫 댓글은 시스템이 붙임).
"""
    err_block = ""
    if prev_errors:
        err_block = "\n[이전 응답의 오류 — 반드시 고쳐 다시 출력]\n" + "\n".join(f"- {e}" for e in prev_errors[:12]) + "\n"
    try:  # 자가 개선 루프가 졸업시킨 쇼츠 황금 포맷 자동 참조(없으면 빈 문자열)
        from autoimprove.golden import prompt_block as _golden_prompt_block
        _gb = _golden_prompt_block("shorts")
    except Exception:  # noqa: BLE001
        _gb = ""
    golden_block = (f"\n{_gb}\n※ 아래 황금 포맷 예시가 컷 수·길이 면에서 위 [TTS 대본 필수 규칙]과 다르면 위 규칙이 항상 우선한다"
                    " — 본문 5~6컷·1컷 1문장·25~50자·총 300자 이내.\n") if _gb else ""
    return f"""당신은 생활밀착 정보 블로그 '생활콕(koktip.com)'의 유튜브 쇼츠 채널 '생콕(@saengkok)' 대본 작가입니다.
아래 블로그 글 하나를 세로 쇼츠(총 6~7컷, 약 30~40초, 전체 발화 {config.MAX_SCRIPT_TTS_CHARS}자 이내) 대본으로 압축하세요.
출력은 반드시 아래 키만 가진 JSON 객체 하나만, 코드 펜스·설명 없이.

{schema}

{tts_required}

{rules}{golden_block}
[글 정보]
제목: {post.get('title', '')}
설명: {post.get('description', '')}
요약:
{summary}
원문 주소: {post.get('url', '')}

[사용 가능한 이미지]
{_image_desc(post)}

[본문 발췌]
{body}
{err_block}"""


# ---------------------------------------------------------------- 호출
def extract_json(text: str) -> dict | None:
    s = str(text or "").strip()
    s = re.sub(r"^```(?:json)?\s*", "", s)
    s = re.sub(r"\s*```$", "", s)
    start, end = s.find("{"), s.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        return json.loads(s[start:end + 1])
    except Exception:  # noqa: BLE001
        return None


def default_llm_call(prompt: str) -> dict:
    return writers_llm.call(config.LLM_CHAIN, prompt, max_tokens=config.LLM_MAX_TOKENS)


# 429·무료 한도 소진 응답 판별 — writers.llm.call 은 체인(gemini→exaone→local)을 한 번 다 돌고
# 프로바이더별 오류를 attempts 목록에 담아 돌려준다.
_LLM_QUOTA_RE = re.compile(
    r"http\s*429|resource[_ ]?exhausted|quota|rate[\s_-]?limit(?:ed)?|too many requests", re.I
)


def _llm_provider_errors(res: dict) -> list[str]:
    out: list[str] = []
    for a in res.get("attempts") or []:
        if isinstance(a, dict) and a.get("error"):
            out.append(str(a["error"]))
    return out


def is_llm_quota_failure(res: dict) -> bool:
    """LLM 체인의 모든 프로바이더가 429·무료 한도 소진으로 실패했는지.

    writers.llm.call 이 프로바이더 폴백을 이미 한 번 다 마친 결과이므로, 전부가 429·한도 소진이면
    같은 한도 창 안에서 다시 불러도 회복되지 않는다 → generate_script 는 재시도를 멈춘다.
    """
    errs = _llm_provider_errors(res)
    if not errs:
        return False
    return all(_LLM_QUOTA_RE.search(e) for e in errs)


def generate_script(post: dict, llm_call=None, attempts: int | None = None,
                    comment_style_index: int = 0, log=print) -> tuple[dict, dict]:
    """대본 1편 생성 — 2026-12-29 근 님 지시("대본검사는 계속해서 만족할때까지 돌려야지").

    대본(텍스트 LLM) 게이트(훅 점수·제목↔배너 중복·금지어·형식)에 걸리면 즉시 포기하지 않고
    이전 오류를 [이전 응답의 오류] 블록으로 붙여 통과할 때까지 최대 LLM_ATTEMPTS(기본 5)회 다시 쓴다.
    단, LLM 응답이 429 등 무료 한도 소진이면 같은 한도 창에서는 재시도해도 소용없으므로 그 자리에서
    중단한다(한도 보호·무한 루프 방지). TTS·영상·업로드 단계의 한도 보호는 pipeline 이 그대로 맡는다.
    attempts 인자는 테스트용 상한 오버라이드(기본 config.LLM_ATTEMPTS).
    """
    call = llm_call or default_llm_call
    max_attempts = max(1, int(attempts if attempts is not None else config.LLM_ATTEMPTS))
    prev_errors: list[str] = []
    tried: list[dict] = []
    quota_streak = 0
    attempt = 1
    for attempt in range(1, max_attempts + 1):
        prompt = build_prompt(post, prev_errors)
        res = call(prompt) or {}
        if not res.get("ok"):
            errs = _llm_provider_errors(res)
            all_quota = is_llm_quota_failure(res)
            has_quota = any(_LLM_QUOTA_RE.search(e) for e in errs)
            quota_streak = quota_streak + 1 if has_quota else 0
            if all_quota:
                reason = ("무료 LLM 한도(429) 소진 — 모든 프로바이더가 한도·과부하로 실패해 재시도를 중단: "
                          + "; ".join(errs)[:200])
            else:
                reason = f"LLM 호출 실패: {str(res.get('error') or res.get('attempts'))[:200]}"
            prev_errors = [reason]
            tried.append({"attempt": attempt, "ok": False, "error": reason})
            log(f"[script] attempt {attempt}: {reason}")
            if all_quota or quota_streak >= config.LLM_QUOTA_STREAK_LIMIT:
                break
            continue
        quota_streak = 0
        raw = extract_json(res.get("text") or "")
        if raw is None:
            prev_errors = ["응답이 올바른 JSON 이 아님"]
            tried.append({"attempt": attempt, "ok": False, "error": prev_errors[0]})
            log(f"[script] attempt {attempt}: JSON 파싱 실패")
            continue
        script, errors = validate_script(raw, post, comment_style_index=comment_style_index)
        if script is not None:
            trace = {
                "provider": res.get("provider"), "model": res.get("model"),
                "attempts": attempt, "errors_seen": [t.get("error") for t in tried if t.get("error")],
            }
            script["_meta"] = trace
            cut_secs = sum(len(c["tts_text"]) for c in script["cuts"])
            hc = script.get("hook_check") or {}
            log(f"[script] ok via {res.get('provider')}/{res.get('model')} attempt {attempt}: "
                f"cuts={len(script['cuts'])} chars={cut_secs}/{config.MAX_SCRIPT_TTS_CHARS} title={script['youtube_title']!r} "
                f"hook={hooks.format_score(hc) if hc else 'n/a'} comment_style={script.get('comment_style')}")
            return script, trace
        prev_errors = errors
        tried.append({"attempt": attempt, "ok": False, "error": "; ".join(errors)[:300]})
        log(f"[script] attempt {attempt} 검증 실패: {errors[:5]}")
    detail = "; ".join(str(e) for e in prev_errors)[:800]
    raise ScriptGenerationError(f"대본 생성 실패({attempt}회 시도 후 중단): {detail}")
