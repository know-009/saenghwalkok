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
from decimal import Decimal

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
    return word + (" " if spaced else "") + spoken


def speech_text(text: str) -> str:
    """아라비아 숫자를 TTS 발음용 한국어 수사 띄어 읽기로 바꾼다(멱등)."""
    s = str(text or "")
    if not s or not re.search(r"\d", s):
        return s
    return _NUMBER_EXPR.sub(_replace_number, s)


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


def _sino_value(tok: str) -> int | None:
    """한자어 수사 토큰 전체의 값 — "십육"→16, "백사십팔만오천"→1485000. 숫자가 숫자 바로 뒤에 오면 무효."""
    if not tok or any(ch not in _SINO_NUM_CHARS for ch in tok):
        return None
    prev_digit = False
    for ch in tok:
        is_dig = ch in _SINO_DIGIT
        if is_dig and prev_digit:
            return None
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
    """수사 뒤에 붙은 부분이 단위(+조사)이거나 조사인지."""
    if rest in _PARTICLES:
        return True
    for uw in _UNIT_WORDS:
        if rest.startswith(uw):
            tail = rest[len(uw):]
            return tail == "" or tail in _PARTICLES
    return False


def _canon_hangul_run(run: str) -> str:
    for fn in (_sino_value, _native_value):
        v = fn(run)
        if v is not None:
            return str(v)
    for cut in range(len(run) - 1, 0, -1):
        prefix, rest = run[:cut], run[cut:]
        v = _sino_value(prefix)
        if v is None:
            v = _native_value(prefix)
        if v is not None and _suffix_ok(rest):
            return str(v) + rest
    return run


def canonical_numbers(text: str) -> str:
    """검수 비교용 정규화 — 숫자를 TTS 표기로 바꾼 뒤 한글 수사(한자어·고유어)를 아라비아 숫자로 통일.

    "16자리" → "열여섯 자리" → "16자리", "십육자리" → "16자리", "열여섯자리" → "16자리".
    수사가 아닌 낱말은 건드리지 않는다("네이버"·"한국"·"세금" 그대로) — 단위·조사가 붙은 수사만 바꾼다.
    "백사십팔만 오천"처럼 만/억/조 뒤에 이어지는 수사는 더해 하나로 묶는다(1485000 = "1,485,000").
    """
    s = speech_text(text)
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
        conv = _canon_hangul_run(run)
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
                nconv = _canon_hangul_run(nrun)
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

