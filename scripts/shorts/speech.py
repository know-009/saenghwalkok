#!/usr/bin/env python3
"""쇼츠 TTS 발음용 숫자 한글 띄어 읽기 변환.

화면 글자(youtube_title·banner·steps.lines·chip)는 아라비아 숫자를 그대로 두고,
말로 읽는 tts_text 만 한국어 수사로 풀어 띄어 읽는다(근 님 지시 2026-12-28:
"숫자를 한글로 띄워서('십 사 퍼센트') 읽으면 TTS가 더 잘 될 텐데").

    "14%"         -> "십사 퍼센트"
    "12도"        -> "십이 도"
    "900만 원"    -> "구백만 원"
    "12월 31일"   -> "십이월 삼십일일"
    "148만 5,000원" -> "백사십팔만 오천 원"

같은 변환을 verify.norm_text 에도 적용해서 Whisper 가 숫자("900만 원")로 전사하든
한글("구백만 원")로 전사하든 같은 문자열로 비교되게 한다.
변환은 멱등(이미 한글 수사면 그대로)이라 validate_script 로 한 번 바꾼 대본과
예전 script.json(아라비아 숫자) 어느 쪽이 들어와도 결과가 같다.
"""
from __future__ import annotations

import re
import unicodedata
from decimal import Decimal

# 2026-12-29 최종 합의 버전 — TTS 캐시 키에 포함한다.
SPEECH_VER = "2026-12-29.2"

_SINO_DIGITS = ("영", "일", "이", "삼", "사", "오", "육", "칠", "팔", "구")
_BIG_UNITS = ("", "만", "억", "조")
_MULTIPLIER = {
    "천": 1000,
    "백": 100,
    "십": 10,
    "만": 10000,
    "억": 100000000,
}
# 조(조=10^12)는 배수 접미어에서 뺀다 — 법 조항 '제59조'를 '제오십구조'로 읽지 않도록.
# '1조 원' 은 숫자 1 뒤에 '조'가 글자로 남아 '일조 원' 이 되어 자연스럽다.

_NATIVE_TENS = ("", "열", "스물", "서른", "마흔", "쉰", "예순", "일흔", "여든", "아흔")
_NATIVE_ONES = ("", "한", "두", "세", "네", "다섯", "여섯", "일곱", "여덟", "아홉")


def sino_korean(n: int) -> str:
    """정수를 한자어 수사로 — 14→십사, 9,000,000→구백만, 1,485,000→백사십팔만오천."""
    n = int(n)
    if n < 0:
        return "마이너스 " + sino_korean(-n)
    if n == 0:
        return "영"
    groups: list[int] = []
    while n > 0:
        groups.append(n % 10000)
        n //= 10000
    if len(groups) > len(_BIG_UNITS):
        return "".join(_SINO_DIGITS[int(ch)] for ch in str(n))
    parts: list[str] = []
    for gi in range(len(groups) - 1, -1, -1):
        g = groups[gi]
        if g == 0:
            continue
        s = ""
        for pos, unit in ((1000, "천"), (100, "백"), (10, "십"), (1, "")):
            d = (g // pos) % 10
            if d == 0:
                continue
            if d == 1 and unit:
                s += unit
            else:
                s += _SINO_DIGITS[d] + unit
        parts.append(s + _BIG_UNITS[gi])
    return "".join(parts)


def native_korean(n: int) -> str:
    """1~99 관형사형 고유어 수사 — 1 한, 2 두, 3 세, 10 열, 20 스무, 21 스물한. 100 이상은 한자어."""
    n = int(n)
    if not 1 <= n <= 99:
        return sino_korean(n)
    tens, ones = divmod(n, 10)
    if tens == 2 and ones == 0:
        return "스무"
    return _NATIVE_TENS[tens] + _NATIVE_ONES[ones]


# (단위 표기, 읽는 말, 수사 종류, 숫자와 띄어 쓰는지)
_UNIT_DEFS: tuple[tuple[str, str, str, bool], ...] = (
    # 날짜·서수처럼 숫자에 붙여 읽는 단위
    ("년", "년", "sino", False),
    ("월", "월", "sino", False),
    ("일", "일", "sino", False),
    ("주일", "주일", "sino", False),
    ("인당", "인당", "sino", False),
    ("인", "인", "sino", False),
    ("차", "차", "sino", False),
    ("등", "등", "sino", False),
    # 띄어 읽는 한자어 단위
    ("퍼센트", "퍼센트", "sino", True),
    ("프로", "프로", "sino", True),
    ("%", "퍼센트", "sino", True),
    ("℃", "도", "sino", True),
    ("°C", "도", "sino", True),
    ("°", "도", "sino", True),
    ("개월", "개월", "sino", True),
    ("원", "원", "sino", True),
    ("도", "도", "sino", True),
    ("분", "분", "sino", True),
    ("초", "초", "sino", True),
    ("회", "회", "sino", True),
    ("위", "위", "sino", True),
    ("층", "층", "sino", True),
    ("호", "호", "sino", True),
    ("세", "세", "sino", True),
    ("주", "주", "sino", True),
    ("세대", "세대", "sino", True),
    ("포인트", "포인트", "sino", True),
    ("리터", "리터", "sino", True),
    ("톤", "톤", "sino", True),
    ("킬로그램", "킬로그램", "sino", True),
    ("킬로", "킬로", "sino", True),
    ("미터", "미터", "sino", True),
    ("센티미터", "센티미터", "sino", True),
    ("밀리미터", "밀리미터", "sino", True),
    ("칼로리", "칼로리", "sino", True),
    # 띄어 읽는 고유어 수 단위 (1~99 는 한·두·세·열·스무…)
    ("시간", "시간", "native", True),
    ("가지", "가지", "native", True),
    ("사람", "사람", "native", True),
    ("번째", "번째", "native", True),
    ("마리", "마리", "native", True),
    ("켤레", "켤레", "native", True),
    ("가구", "가구", "native", True),
    ("군데", "군데", "native", True),
    ("조각", "조각", "native", True),
    ("인분", "인분", "native", True),
    ("송이", "송이", "native", True),
    ("포기", "포기", "native", True),
    ("자루", "자루", "native", True),
    ("걸음", "걸음", "native", True),
    ("모금", "모금", "native", True),
    ("자리", "자리", "native", True),
    ("개", "개", "native", True),
    ("명", "명", "native", True),
    ("살", "살", "native", True),
    ("잔", "잔", "native", True),
    ("병", "병", "native", True),
    ("장", "장", "native", True),
    ("권", "권", "native", True),
    ("벌", "벌", "native", True),
    ("채", "채", "native", True),
    ("그루", "그루", "native", True),
    ("곳", "곳", "native", True),
    ("달", "달", "native", True),
    ("번", "번", "native", True),
    ("배", "배", "native", True),
    ("쪽", "쪽", "native", True),
    ("시", "시", "native", True),
    ("건", "건", "native", True),
    ("종", "종", "native", True),
    ("알", "알", "native", True),
    ("줄", "줄", "native", True),
    ("칸", "칸", "native", True),
    ("판", "판", "native", True),
    ("척", "척", "native", True),
    ("차례", "차례", "native", True),
)
_UNIT_LOOKUP: dict[str, tuple[str, str, bool]] = {
    u: (spoken, kind, spaced) for u, spoken, kind, spaced in _UNIT_DEFS
}
_UNIT_ALT = "|".join(re.escape(u) for u, _, _, _ in sorted(_UNIT_DEFS, key=lambda x: -len(x[0])))

_NUMBER_EXPR = re.compile(
    r"(?<![\d,])(?P<int>\d{1,3}(?:,\d{3})+|\d+)"
    r"(?:\.(?P<frac>\d+))?"
    r"(?P<mult>(?:천|백|십|만|억)*)"
    r"(?:(?P<ws>\s?)(?P<unit>" + _UNIT_ALT + r"))?"
)


def _decimal_words(int_part: str, frac_part: str | None) -> str:
    out = sino_korean(int(int_part.replace(",", "")))
    if frac_part:
        out += "점" + "".join(_SINO_DIGITS[int(ch)] for ch in frac_part)
    return out


def _replace_number(match: re.Match) -> str:
    int_s = match.group("int")
    frac = match.group("frac")
    mult = match.group("mult") or ""
    unit = match.group("unit")
    if mult:
        base = Decimal(int_s.replace(",", "") + (("." + frac) if frac else ""))
        factor = 1
        for ch in mult:
            factor *= _MULTIPLIER[ch]
        value = base * factor
        if value == value.to_integral_value() and value < Decimal(10) ** 16:
            word = sino_korean(int(value))
        else:
            word = _decimal_words(int_s, frac)
    else:
        word = _decimal_words(int_s, frac)
    if not unit:
        return word
    spoken, kind, spaced = _UNIT_LOOKUP[unit]
    if kind == "native" and not mult and not frac:
        word = native_korean(int(int_s.replace(",", "")))
    # 2026-12-29 실측: 6월→유월, 10월→시월 (그 밖의 달은 한자어 수사 그대로)
    if unit == "월" and not mult and not frac:
        n = int(int_s.replace(",", ""))
        if n == 6:
            word = "유"
        elif n == 10:
            word = "시"
    return word + (" " if spaced else "") + spoken


# ---------------------------------------------------------------- 방어 정규화(발화형 변환 전처리)
# 2026-12-29 최종 합의: `~`→에서, `·`→공백, `/`→ 또는·당, 괄호·따옴표·<태그> 제거, 단위 확장,
# 날짜(2026.12.29·12/31)·범위(5~10%)·NFC·비가시 문자 제거·중복 공백 정리.
_INVISIBLE_RE = re.compile(r"[\u200b\u200c\u200d\u200e\u200f\ufeff\u00ad]")
_TAG_RE = re.compile(r"<[^>]*>")
_QUOTE_RE = re.compile(r"['\"\u2018\u2019\u201c\u201d\u300c\u300d\u300e\u300f]")
_BRACKET_RE = re.compile(r"[\(\)\[\]\{\}]", re.UNICODE)
_ISO_DATE_RE = re.compile(r"(?<!\d)(\d{4})\s*[./]\s*(\d{1,2})\s*[./]\s*(\d{1,2})(?!\d)")
_YMD_SLASH_RE = re.compile(r"(?<![\d/])(\d{4})/(\d{1,2})/(\d{1,2})(?!\d)")
_MD_SLASH_RE = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?![\d/])")
_RANGE_RE = re.compile(
    r"(?<![\d,])(?P<a>\d[\d,]*(?:\.\d+)?)\s*(?P<am>(?:천|백|십|만|억)*)\s*[~\uff5e]\s*"
    r"(?P<b>\d[\d,]*(?:\.\d+)?)\s*(?P<bm>(?:천|백|십|만|억)*)\s*(?P<unit>" + _UNIT_ALT + r")"
)
_SLASH_PER_RE = re.compile(r"/\s*(?=월|일|시간|개|명|인|회|년|주일)")
_UNIT_EXPANSIONS = (
    ("㎡", "제곱미터"),
    ("㎥", "세제곱미터"),
    ("°C", "도"),
    ("\u2103", "도"),
)
_KM_RE = re.compile(r"(?<![A-Za-z])km(?![A-Za-z])")
_KG_RE = re.compile(r"(?<![A-Za-z])kg(?![A-Za-z])")
_P_RE = re.compile(r"(\d)\s*p(?![A-Za-z0-9])")


def _range_to_korean(m: re.Match) -> str:
    """5~10% → 5 %에서 10 % (이어서 speech_text 가 오 퍼센트에서 십 퍼센트로 읽는다)."""
    a, am = m.group("a"), m.group("am") or ""
    b, bm = m.group("b"), m.group("bm") or ""
    unit = m.group("unit")
    if not am and bm:
        am = bm
    return f"{a}{am} {unit}에서 {b}{bm} {unit}"


def _normalize_surface(text: str) -> str:
    """speech_text 전처리 — 인코딩·태그·괄호·따옴표·단위·날짜·범위·기호 방어 정규화."""
    s = unicodedata.normalize("NFC", str(text or ""))
    s = _INVISIBLE_RE.sub("", s)
    s = _TAG_RE.sub(" ", s)
    s = _QUOTE_RE.sub("", s)
    s = _BRACKET_RE.sub(" ", s)
    for k, v in _UNIT_EXPANSIONS:
        s = s.replace(k, v)
    s = _KM_RE.sub("킬로미터", s)
    s = _KG_RE.sub("킬로그램", s)
    s = _P_RE.sub(r"\1 포인트", s)
    s = _YMD_SLASH_RE.sub(r"\1년 \2월 \3일", s)
    s = _ISO_DATE_RE.sub(r"\1년 \2월 \3일", s)
    s = _MD_SLASH_RE.sub(r"\1월 \2일", s)
    s = _RANGE_RE.sub(_range_to_korean, s)
    s = s.replace("~", "에서").replace("\uff5e", "에서")
    s = s.replace("·", " ").replace("\u2027", " ")
    s = _SLASH_PER_RE.sub(" 당 ", s)
    s = s.replace("/", " 또는 ")
    s = re.sub(r"[ \t]+", " ", s)
    return s.strip()


def speech_text(text: str) -> str:
    """아라비아 숫자를 TTS 발음용 한국어 수사 띄어 읽기로 바꾼다(멱등).

    2026-12-29 보강: 6월→유월·10월→시월, 2026.12.29→이천이십육년 십이월 이십구일,
    12/31→십이월 삼십일일, 5~10%→오 퍼센트에서 십 퍼센트. 방어 기호 정리도 함께 한다.
    """
    s = _normalize_surface(text)
    if not s:
        return s
    out = _NUMBER_EXPR.sub(_replace_number, s) if re.search(r"\d", s) else s
    return re.sub(r"[ \t]+", " ", out).strip()


# ---------------------------------------------------------------- TTS 직전 하드 린트(발화형 기준)
_LATIN_RE = re.compile(r"[A-Za-z]")
_SPEECH_FORBIDDEN_RE = re.compile(r"[~·\u2027→/()\[\]{}\"'\u2018\u2019\u201c\u201d\u300c\u300d\u300e\u300f<>%\u2103℃]")
_EMOJI_RE = re.compile(
    "["
    "\U0001F000-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0001F1E6-\U0001F1FF"
    "\uFE0F\u20E3"
    "]"
)
_MARKDOWN_RE = re.compile(r"(\*\*|__|```|`|~~|\[.*?\]\(.*?\))")


def speech_lint_issues(spoken: str) -> list[str]:
    """발화형(speech_text 결과) 하드 린트 — 영문자·금지 기호·숫자 잔존·이모지·마크다운·<태그>."""
    s = str(spoken or "")
    issues: list[str] = []
    if not s.strip():
        return ["발화문이 비어 있음"]
    if _LATIN_RE.search(s):
        issues.append(f"영문자 잔존({''.join(sorted(set(_LATIN_RE.findall(s))))}) — 영문 약어는 한글 발음으로 쓰세요(IRP→아이알피)")
    if _SPEECH_FORBIDDEN_RE.search(s):
        issues.append(f"금지 기호 잔존({''.join(sorted(set(_SPEECH_FORBIDDEN_RE.findall(s))))})")
    if re.search(r"\d", s):
        left = "".join(re.findall(r"\d+(?:\.\d+)?", s))
        issues.append(f"숫자 잔존({left[:20]}) — 발화형 변환 후 숫자가 남으면 안 됩니다")
    if _EMOJI_RE.search(s):
        issues.append("이모지 잔존")
    if _MARKDOWN_RE.search(s):
        issues.append("마크다운 기호 잔존")
    if _TAG_RE.search(s):
        issues.append("<태그> 잔존")
    return issues


# ---------------------------------------------------------------- 검수 비교용 숫자 정규화
# Whisper 는 같은 발음을 숫자("16자리")로 적기도 하고 고유어 수사("열여섯자리")나
# 한자어 수사("십육자리")로 적기도 한다. verify.norm_text 가 대본과 전사문에
# 똑같이 이 정규화를 적용해 세 표기를 같은 문자열로 맞춘다.
_SINO_NUM_CHARS = set("영일이삼사오육칠팔구십백천만억조")
_SINO_DIGIT = {"영": 0, "일": 1, "이": 2, "삼": 3, "사": 4, "오": 5, "육": 6, "칠": 7, "팔": 8, "구": 9}
_SINO_SMALL = {"십": 10, "백": 100, "천": 1000}
_SINO_BIG = {"만": 10 ** 4, "억": 10 ** 8, "조": 10 ** 12}

_NATIVE_TENS_EXACT = (("스무", 20), ("스물", 20), ("서른", 30), ("마흔", 40), ("쉰", 50),
                      ("예순", 60), ("일흔", 70), ("여든", 80), ("아흔", 90), ("열", 10))
_NATIVE_TENS_COMBINE = _NATIVE_TENS_EXACT[1:]
_NATIVE_ONE_WORDS = (("다섯", 5), ("여섯", 6), ("일곱", 7), ("여덟", 8), ("아홉", 9),
                    ("한", 1), ("두", 2), ("세", 3), ("네", 4))

# 숫자 뒤에 붙는 조사·서술어(고유어 수사+단위가 붙어 적혔을 때만 인정한다)
_PARTICLES = frozenset((
    "은", "는", "이", "가", "을", "를", "도", "만", "와", "과", "나", "로", "으로", "의",
    "부터", "까지", "이랑", "랑", "하고", "보다", "처럼", "마다", "씩", "이나", "이라", "이란",
    "이면", "이고", "이지", "이다", "입니다", "이에요", "예요", "이지만", "이니까", "이라서",
    "이라도", "만큼", "대로", "쯤", "정도", "가량", "뿐", "조차", "마저", "커녕", "밖에",
    "에는", "에도", "에서", "으로는", "까지는", "부터는", "으로도", "이라고", "이라는", "이며",
    "이자", "이네", "이네요", "이죠", "이에", "인데", "인지", "인가", "일까", "일까요",
))
_UNIT_WORDS = tuple(sorted({spoken for _u, spoken, _k, _sp in _UNIT_DEFS if spoken.isalpha() and spoken.isalnum()},
                           key=len, reverse=True))
_HANGUL_RUN = re.compile(r"[가-힣]+")
_BIG_ENDINGS = ("만", "억", "조")
# 수사+단위 뒤에 붙어 쓰는 꼬리말("3년간", "3개월간", "2주째" …) — '삼 년간'과 '삼년간'이
# '3년간' 하나로 같은 문자열이 되게 한다.
_UNIT_TAILS = ("간", "동안", "정도", "이상", "이하", "이내", "마다", "만큼", "째", "씩", "가량", "쯤")
# 수사 글자로만 이뤄졌지만 숫자가 아닌 낱말 — 정규화가 건드리면 "이번"→"2번" 같은 오변환이 난다
_NON_NUMERAL_WORDS = frozenset(("이번", "일주일", "만세", "조건", "만일"))
_SINO_RUN_CHARS = "영일이삼사오육칠팔구십백천만억조"
_SINO_RUN_RE = re.compile(rf"[{_SINO_RUN_CHARS}]+")


def _sino_value(tok: str) -> int | None:
    """한자어 수사 토큰 전체의 값 — "십육"→16, "백사십팔만오천"→1485000. 숫자가 숫자 바로 뒤에 오면 무효.

    "이십이십칠"(2027을 잘못 적은 오타 → 이전에는 47로 읽힘)처럼 같은 자리 단위(십·백·천)가
    다시 오면 잘못된 수사로 보고 해석하지 않는다(None).
    """
    if not tok or any(ch not in _SINO_NUM_CHARS for ch in tok):
        return None
    prev_digit = False
    last_small: int | None = None
    for ch in tok:
        is_dig = ch in _SINO_DIGIT
        if is_dig and prev_digit:
            return None
        if ch in _SINO_SMALL:
            unit = _SINO_SMALL[ch]
            if last_small is not None and unit >= last_small:
                return None
            last_small = unit
        elif ch in _SINO_BIG:
            last_small = None
        prev_digit = is_dig
    total = section = num = 0
    for ch in tok:
        if ch in _SINO_DIGIT:
            num = _SINO_DIGIT[ch]
        elif ch in _SINO_SMALL:
            section += (num if num else 1) * _SINO_SMALL[ch]
            num = 0
        else:
            section += num
            if section == 0:
                section = 1
            total += section * _SINO_BIG[ch]
            section = 0
            num = 0
    return total + section + num


def _native_value(tok: str) -> int | None:
    """고유어 수사 토큰 전체의 값 — "한"→1, "열여섯"→16, "스무"→20."""
    if not tok:
        return None
    if tok in ("스무", "스물"):
        return 20
    for w, v in _NATIVE_TENS_EXACT:
        if tok == w:
            return v
    for w, v in _NATIVE_ONE_WORDS:
        if tok == w:
            return v
    for tw, tv in _NATIVE_TENS_COMBINE:
        if tok.startswith(tw):
            rest = tok[len(tw):]
            for ow, ov in _NATIVE_ONE_WORDS:
                if rest == ow:
                    return tv + ov
    return None


def _suffix_ok(rest: str) -> bool:
    """수사 뒤에 붙은 부분이 단위(+조사·꼬리말)이거나 조사인지."""
    if rest in _PARTICLES:
        return True
    for uw in _UNIT_WORDS:
        if rest.startswith(uw):
            tail = rest[len(uw):]
            if tail == "" or tail in _PARTICLES:
                return True
            for ut in _UNIT_TAILS:
                if tail.startswith(ut):
                    rem = tail[len(ut):]
                    if rem == "" or rem in _PARTICLES:
                        return True
    return False


def _canon_hangul_run(run: str, conservative: bool = False) -> str:
    """한글 낱말 하나를 숫자로 바꾼다.

    conservative=True  — LLM 이 쓴 원문을 숫자로 되돌릴 때(hangul_to_digits): 한 글자 한자어 숫자가
                         단위·조사에 붙은 낱말("사회"·"사랑"·"사번"·"이번")을 건드리지 않는다.
    conservative=False — Whisper 검수 정규화(canonical_numbers): speech_text 가 만들어 낸 표기
                         ("삼 개월간"·"삼년간")를 숫자로 되돌려 양쪽을 같게 맞춘다.
    """
    if run in _NON_NUMERAL_WORDS:
        return run
    for fn in (_sino_value, _native_value):
        v = fn(run)
        if v is not None:
            # "구조"(structure)·"조사"(survey)·"사조" 같은 낱말을 9조·1조4로 읽지 않는다 —
            # 한 글자 숫자+조이거나 '조'로 시작하는 낱말은 수사로 보지 않음
            if run.startswith("조") or (run.endswith("조") and len(run) == 2 and run[0] in _SINO_DIGIT):
                break
            return str(v)
    for cut in range(len(run) - 1, 0, -1):
        prefix, rest = run[:cut], run[cut:]
        v = _sino_value(prefix)
        kind = "sino"
        if v is None:
            v = _native_value(prefix)
            kind = "native"
        if v is None or not _suffix_ok(rest):
            continue
        # 한 글자 한자어 숫자 + 붙여 쓴 단위·조사는 낱말일 가능성이 크다
        # ("이번"=this time·"사회"=society·"사랑"·"사번").
        # LLM 원문 변환에서는 붙여 쓴 수사를 두 글자 이상("십육자리"·"백십구 개월")만 인정하고,
        # 검수 정규화에서는 허용해 "삼 개월간"(speech_text 출력)과 "3개월간"을 같게 맞춘다.
        if conservative and kind == "sino" and len(prefix) == 1 and prefix in _SINO_DIGIT:
            continue
        # 한 글자 배수(만·억·조)는 단위가 붙을 때만 수사로 본다 — "만나"(meet)·"조건" 같은 낱말 보호
        if len(prefix) == 1 and prefix in ("만", "억", "조"):
            unit = next((uw for uw in _UNIT_WORDS if rest.startswith(uw)), "")
            if not unit:
                continue
            if prefix == "조" and not rest.startswith("원"):
                continue
        return str(v) + rest
    return run


def _canon_hangul_runs(s: str, conservative: bool = False) -> str:
    """문자열 안의 한글 낱말(수사)만 아라비아 숫자로 통일한다 — 숫자·기호·영문은 건드리지 않는다."""
    if not s or not re.search(r"[가-힣]", s):
        return s
    matches = list(_HANGUL_RUN.finditer(s))
    if not matches:
        return s
    out: list[str] = []
    pos = 0
    i = 0
    while i < len(matches):
        m = matches[i]
        out.append(s[pos:m.start()])
        run = m.group(0)
        conv = _canon_hangul_run(run, conservative)
        if conv.isdigit() and run.endswith(_BIG_ENDINGS):
            total = int(conv)
            j = i + 1
            prev_end = m.end()
            ends_big = True
            while ends_big and j < len(matches):
                nm = matches[j]
                between = s[prev_end:nm.start()]
                if not between or between.strip() != "":
                    break
                nrun = nm.group(0)
                nconv = _canon_hangul_run(nrun, conservative)
                if not nconv.isdigit():
                    break
                total += int(nconv)
                ends_big = nrun.endswith(_BIG_ENDINGS)
                prev_end = nm.end()
                j += 1
            if j > i + 1:
                out.append(str(total))
                pos = prev_end
                i = j
                continue
        out.append(conv)
        pos = m.end()
        i += 1
    out.append(s[pos:])
    return "".join(out)


def hangul_to_digits(text: str) -> str:
    """LLM 이 숫자 대신 쓴 한글 수사("삼 년간", "일월 십오일", "이천이십칠년")를 아라비아 숫자로 되돌린다.

    값이 유효한 수사만 바꾸고(멱등), "이번"·"조건" 같은 낱말은 그대로 둔다.
    이미 아라비아 숫자에 붙은 단위·배수("2만 원"의 '만', "2027년"의 '년')는 건드리지 않는다.
    엉터리 수사("이십이십칠년")는 hangul_numeral_issues 가 게이트에서 잡는다.
    """
    s = str(text or "")
    if not s or not re.search(r"[가-힣]", s):
        return s
    matches = list(_HANGUL_RUN.finditer(s))
    if not matches:
        return s
    out: list[str] = []
    pos = 0
    i = 0
    while i < len(matches):
        m = matches[i]
        out.append(s[pos:m.start()])
        run = m.group(0)
        before = s[:m.start()].rstrip()
        conv = run if (before and before[-1].isdigit()) else _canon_hangul_run(run, conservative=True)
        if conv == run or not (conv.isdigit() and run.endswith(_BIG_ENDINGS)):
            out.append(conv)
            pos = m.end()
            i += 1
            continue
        total = int(conv)
        j = i + 1
        prev_end = m.end()
        ends_big = True
        while ends_big and j < len(matches):
            nm = matches[j]
            between = s[prev_end:nm.start()]
            nrun = nm.group(0)
            nbefore = s[:nm.start()].rstrip()
            if not between or between.strip() != "" or (nbefore and nbefore[-1].isdigit()):
                break
            nconv = _canon_hangul_run(nrun, conservative=True)
            if not nconv.isdigit():
                break
            total += int(nconv)
            ends_big = nrun.endswith(_BIG_ENDINGS)
            prev_end = nm.end()
            j += 1
        if j > i + 1:
            out.append(str(total))
            pos = prev_end
            i = j
            continue
        out.append(conv)
        pos = m.end()
        i += 1
    out.append(s[pos:])
    return "".join(out)


def canonical_numbers(text: str) -> str:
    """검수 비교용 정규화 — 숫자를 TTS 표기로 바꾼 뒤 한글 수사(한자어·고유어)를 아라비아 숫자로 통일.

    "16자리" → "열여섯 자리" → "16자리", "십육자리" → "16자리", "열여섯자리" → "16자리".
    "삼 년간"·"삼년간"·"3 년간"·"3년간" → 모두 "3년간".
    수사가 아닌 낱말은 건드리지 않는다("네이버"·"한국"·"세금" 그대로) — 단위·조사가 붙은 수사만 바꾼다.
    "백사십팔만 오천"처럼 만/억/조 뒤에 이어지는 수사는 더해 하나로 묶는다(1485000 = "1,485,000").
    """
    return _canon_hangul_runs(speech_text(text))


def hangul_numeral_issues(text: str) -> list[str]:
    """LLM 이 숫자 대신 쓴 한글 수사를 찾는다(2026-12-29: 한글 수사 자체를 게이트에서 반려).

    - 금액·날짜·비율·측정·법적 수치는 아라비아 숫자로만 쓴다: "삼 년간"·"십 퍼센트"·"열여섯 자리"·
      "이천이십칠년" → 반려.
    - 관용 수량사(한/두/세/네/첫/한두/두어/몇 + 단위)는 한글 허용("한 명", "두 가지", "첫째").
    - "일을 하다"·"오는"·"이 문장은"·"사랑과 사회"처럼 수사 글자+조사/일반 낱말은 오탐하지 않는다.
    """
    s = str(text or "")
    issues: list[str] = []
    if not s or not re.search(r"[가-힣]", s):
        return issues
    runs = list(_HANGUL_RUN.finditer(s))
    for idx, m in enumerate(runs):
        run = m.group(0)
        if run in _NON_NUMERAL_WORDS or run in _ALLOWED_QUANTIFIER_RUNS:
            continue
        before = s[:m.start()].rstrip()
        if before and before[-1].isdigit():
            # 아라비아 숫자 뒤에 붙은 단위·배수("1만 원"의 '만', "3년간"의 '년간')는 수사가 아니다
            continue
        next_run = runs[idx + 1].group(0) if idx + 1 < len(runs) else ""
        # ① 기존: 해석 불가한 엉터리 한글 수사("이십이십칠년")
        if _canon_hangul_run(run) == run:
            sm = _SINO_RUN_RE.match(run)
            if sm:
                prefix, rest = sm.group(0), run[len(sm.group(0)):]
                if len(prefix) >= 2 and ((rest and any(rest.startswith(uw) for uw in _UNIT_WORDS))
                                         or (not rest and len(run) >= 3)):
                    issues.append(_numeral_msg(run))
            continue
        # ② 유효한 한글 수사 — 관용 수량사가 아니면 금지
        if _is_hangul_numeral_use(run, next_run):
            issues.append(_numeral_msg(run))
    return issues


def _numeral_msg(run: str) -> str:
    return (f"한글 수사 '{run}' — 숫자는 아라비아 숫자 그대로 쓰세요(예: 2027년 1월 1일, 10%, 3년간). "
            "잘못된 한글 수사는 TTS·Whisper 검수에서 다른 숫자로 읽혀 불일치가 납니다")


# 관용 수량사(한 명·두 가지·세 개·첫째·한두 번·두어 개·몇 명) — 한글 허용
_ALLOWED_QUANTIFIER_RUNS = frozenset(("한", "두", "세", "네", "첫", "첫째", "첫번째", "한두", "두어", "몇",
                                      "한번", "두번", "세번", "네번"))


def _numeral_kind(run: str) -> str | None:
    """낱말 전체가 수사면 'sino'/'native'."""
    if _sino_value(run) is not None:
        return "sino"
    if _native_value(run) is not None:
        return "native"
    return None


def _is_hangul_numeral_use(run: str, next_run: str = "") -> bool:
    """한글 낱말이 '숫자 수사'로 쓰였는지 판단한다(일반 낱말 오탐 방지).

    - 두 글자 이상의 수사(십육·이천이십칠·열여섯·백사십팔만…)는 그 자체로 수사 사용으로 본다.
    - 한 글자 한자어 수사(일·이·삼·사·오·육·칠·팔·구·십·백·천·만·억)는 단위·수 단위가 붙었을 때만
      (붙여 쓴 "삼년간" 또는 다음 어절이 단위로 시작하는 "삼 년간") 수사 사용으로 본다.
    - 한 글자 고유어 수사(한·두·세·네)는 관용 수량사로 허용한다.
    """
    # 붙여 쓴 꼴: prefix(수사) + rest(단위/조사)
    for cut in range(len(run) - 1, 0, -1):
        prefix, rest = run[:cut], run[cut:]
        kind = _numeral_kind(prefix)
        if kind is None or not _suffix_ok(rest):
            continue
        if kind == "native" and prefix in ("한", "두", "세", "네"):
            continue
        # rest 가 조사뿐(단위 없음)이고 prefix 가 한 글자 한자어 숫자면 일반 낱말 가능성(일을·오는·이를)
        if len(prefix) == 1 and prefix in _SINO_DIGIT and not _starts_with_unit(rest):
            continue
        # 붙여 쓴 한 글자 한자어 수사(사회·이번·사주·이월·오후·구조 처럼 일반 낱말과 겹치는 꼴)는
        # 삼·육·칠·팔·십·백·천만 수사로 본다(보수적).
        if len(prefix) == 1 and prefix in _SINO_DIGIT and prefix not in ("삼", "육", "칠", "팔", "십", "백", "천"):
            continue
        if len(prefix) == 1 and kind == "native" and not _starts_with_unit(rest):
            continue
        if len(prefix) == 1 and prefix in ("만", "억", "조") and not _starts_with_unit(rest):
            continue
        return True
    # 낱말 전체가 수사(띄어 쓴 "삼 년간"·"십 퍼센트"·"열여섯 자리")
    kind = _numeral_kind(run)
    if kind is not None:
        if len(run) >= 2:
            return True
        if kind == "native" and run in ("한", "두", "세", "네", "첫"):
            return False
        if next_run and _starts_with_unit(next_run):
            return True
    return False


def _starts_with_unit(token: str) -> bool:
    return any(token.startswith(uw) for uw in _UNIT_WORDS)

