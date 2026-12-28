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
