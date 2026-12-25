#!/usr/bin/env python3
"""생활콕 사주·만세력·삼재 계산 코어 (한국 표준시 KST 기준, 로컬 계산 전용).

- 모든 음양력 변환·절기·띠·연주/월주 경계는 `kst_lunar`(KST 보정)를 거친다.
  lunar-python 1.5.0 의 계산값은 중국 표준시(UTC+8) 기준이라 그대로 쓰지 않는다.
  (예: 2027년 설날은 KST 2월 7일 — lunar-python 원값은 2월 6일)
- 지원 연도: 1900 ~ 2050 (범위 밖은 ValueError로 거부 — 조용히 틀린 값을 내지 않는다)
- 사주 네 기둥(연주·월주·일주·시주)은 절기(입춘 등) 기준, 띠는 음력 설 기준이다.
- 일진(60갑자)은 율리우스일(JDN) 기준으로 (JDN + 49) % 60 — 날짜만의 함수다.
- 23시(자시) 일주 전환 정책: 일주는 자정(00:00) 전환(조자시설)으로 고정한다.
  23:00~23:59 출생은 일주를 출생일 그대로 두고, 시주만 다음 날 일간 기준의 자시로 계산한다.
- 서버 전송·저장 없음. 계산 결과는 참고·재미용이다.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime

from kst_lunar import (
    BRANCHES,
    GANZHI,
    SUPPORTED_YEAR_MAX,
    SUPPORTED_YEAR_MIN,
    UTC_OFFSET_HOURS,
    day_pillar_index,
    hour_pillar_index,
    leap_month,
    lunar_text,
    lunar_to_solar,
    pillar_indexes,
    solar_to_lunar,
)

ZODIAC_HANJA_TO_KO = {
    "鼠": "쥐", "牛": "소", "虎": "호랑이", "兔": "토끼",
    "龍": "용", "龙": "용", "蛇": "뱀", "馬": "말", "马": "말", "羊": "양",
    "猴": "원숭이", "雞": "닭", "鸡": "닭", "狗": "개", "豬": "돼지", "猪": "돼지",
}
# 0=쥐(자) … 11=돼지(해)
ZODIAC_ORDER = ["쥐", "소", "호랑이", "토끼", "용", "뱀", "말", "양", "원숭이", "닭", "개", "돼지"]
ZODIAC_TO_BRANCH = {name: i for i, name in enumerate(ZODIAC_ORDER)}
# 삼합 그룹: (생지, 왕지, 묘지) — 삼재 해는 이 그룹의 '역삼합' 3개 지지다.
_SAMHAP_GROUPS = [
    (8, 0, 4),    # 신(원숭이)·자(쥐)·진(용)  -> 삼재: 사·오·미
    (5, 9, 1),    # 사(뱀)·유(닭)·축(소)      -> 삼재: 인·묘·진
    (2, 6, 10),   # 인(호랑이)·오(말)·술(개)  -> 삼재: 해·자·축
    (11, 3, 7),   # 해(돼지)·묘(토끼)·미(양)  -> 삼재: 신·유·술
]
SAMJAE_STAGES = ("들삼재", "울삼재", "날삼재")


def check_year(year: int, label: str = "연도") -> int:
    """지원 범위(1900~2050)를 벗어나면 ValueError."""
    try:
        y = int(year)
    except (TypeError, ValueError):
        raise ValueError(f"{label}가 숫자가 아닙니다: {year!r}") from None
    if not (SUPPORTED_YEAR_MIN <= y <= SUPPORTED_YEAR_MAX):
        raise ValueError(
            f"{label} {y}는 지원 범위({SUPPORTED_YEAR_MIN}~{SUPPORTED_YEAR_MAX})를 벗어났습니다."
        )
    return y


def _validate_solar(year: int, month: int, day: int, hour: int, minute: int, second: int) -> None:
    check_year(year, "태양력 연도")
    if not (1 <= month <= 12):
        raise ValueError(f"월이 올바르지 않습니다: {month}")
    if not (1 <= day <= 31):
        raise ValueError(f"일이 올바르지 않습니다: {day}")
    if not (0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59):
        raise ValueError("시각이 올바르지 않습니다.")
    try:
        date(year, month, day)
    except ValueError:
        raise ValueError(f"존재하지 않는 날짜입니다: {year}-{month:02d}-{day:02d}") from None


def _validate_lunar(year: int, month: int, day: int) -> None:
    check_year(year, "음력 연도")
    if month == 0 or abs(month) > 12:
        raise ValueError(f"음력 월이 올바르지 않습니다: {month}")
    if not (1 <= day <= 30):
        raise ValueError(f"음력 일이 올바르지 않습니다: {day}")
    if month < 0 and leap_month(year) != -month:
        raise ValueError(f"{year}년은 음력 {-month}월이 윤달이 아닙니다.")
    # 존재 여부·일수 검증까지 겸한다(없거나 일수가 넘치면 ValueError).
    lunar_to_solar(year, month, day)


@dataclass
class SajuResult:
    solar_date: str
    lunar_date: str
    lunar_text: str
    pillars: dict = field(default_factory=dict)
    day_master: str = ""
    zodiac: str = ""
    zodiac_hanja: str = ""
    saju_year: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def get_four_pillars(
    year: int,
    month: int,
    day: int,
    hour: int | None = None,
    minute: int = 0,
    second: int = 0,
    *,
    calendar: str = "solar",
) -> SajuResult:
    """사주 네 기둥을 KST 기준으로 계산한다.

    calendar="solar": 양력 (year, month, day)
    calendar="lunar": 음력. 윤달은 month를 음수로 넘긴다(예: 2025년 윤6월 → -6).
    hour=None이면 시주는 계산하지 않는다.
    """
    h = 0 if hour is None else int(hour)
    if calendar not in ("solar", "lunar"):
        raise ValueError("calendar는 'solar' 또는 'lunar'여야 합니다.")
    if calendar == "solar":
        _validate_solar(int(year), int(month), int(day), h, int(minute), int(second))
        y, m, d = int(year), int(month), int(day)
    else:
        _validate_lunar(int(year), int(month), int(day))
        solar = lunar_to_solar(int(year), int(month), int(day))
        y, m, d = solar.year, solar.month, solar.day

    lunar_year, lunar_month, lunar_day = solar_to_lunar(y, m, d)
    dt = datetime(y, m, d, h, int(minute), int(second))
    yp, mp = pillar_indexes(dt)
    dp = day_pillar_index(y, m, d)
    pillars = {
        "year": GANZHI[yp],
        "month": GANZHI[mp],
        "day": GANZHI[dp],
        "time": GANZHI[hour_pillar_index(dp, h)] if hour is not None else None,
    }
    zb = (lunar_year - 4) % 12
    return SajuResult(
        solar_date=f"{y:04d}-{m:02d}-{d:02d}",
        lunar_date=f"{lunar_year:04d}-{abs(lunar_month):02d}-{lunar_day:02d}",
        lunar_text=lunar_text(lunar_year, lunar_month, lunar_day),
        pillars=pillars,
        day_master=pillars["day"][0],
        zodiac=ZODIAC_ORDER[zb],
        zodiac_hanja=BRANCHES[zb],
        saju_year=pillars["year"],
    )


def get_day_ganzhi(year: int, month: int, day: int) -> str:
    """양력 날짜의 일진(60갑자). 날짜만의 함수라 시간대와 무관하다."""
    _validate_solar(int(year), int(month), int(day), 12, 0, 0)
    return GANZHI[day_pillar_index(int(year), int(month), int(day))]


def get_zodiac(year: int, month: int | None = None, day: int | None = None) -> str:
    """띠(음력 설 기준, KST). 월·일을 주면 그 날짜가 속한 음력 해의 띠."""
    check_year(year, "연도")
    if month is None or day is None:
        m, d = 6, 1
    else:
        _validate_solar(int(year), int(month), int(day), 12, 0, 0)
        m, d = int(month), int(day)
    lunar_year = solar_to_lunar(int(year), m, d)[0]
    return ZODIAC_ORDER[(lunar_year - 4) % 12]


def _branch_index(year: int) -> int:
    return (int(year) - 4) % 12  # 4년(갑자년) = 쥐


def _samjae_branches_for_zodiac(zodiac: str) -> list[int]:
    if zodiac not in ZODIAC_TO_BRANCH:
        raise ValueError(f"알 수 없는 띠입니다: {zodiac}")
    z = ZODIAC_TO_BRANCH[zodiac]
    for g in _SAMHAP_GROUPS:
        if z in g:
            first = g[0]
            return [(first + 9) % 12, (first + 10) % 12, (first + 11) % 12]
    raise ValueError(f"삼합 그룹을 찾지 못했습니다: {zodiac}")


def get_samjae_years(birth_year: int, around_year: int | None = None) -> dict[str, int]:
    """출생 연도(띠) 기준 삼재 3개 연도(들·울·날)를 around_year에 가장 가까운 주기로 돌려준다."""
    check_year(birth_year, "출생 연도")
    ref = check_year(around_year if around_year is not None else 2027, "기준 연도")
    zodiac = get_zodiac(int(birth_year), 6, 1)
    branches = _samjae_branches_for_zodiac(zodiac)
    out: dict[str, int] = {}
    for stage, br in zip(SAMJAE_STAGES, branches):
        # (y-4) % 12 == br 인 y 중 ref와 가장 가까운 해
        base = 4 + br
        k = round((ref - base) / 12)
        out[stage] = base + 12 * k
    return out


def samjae_stage(birth_year: int, target_year: int) -> str | None:
    """target_year가 출생 띠 기준 삼재라면 '들삼재'/'울삼재'/'날삼재', 아니면 None."""
    check_year(target_year, "대상 연도")
    years = get_samjae_years(birth_year, target_year)
    for stage, y in years.items():
        if y == int(target_year):
            return stage
    return None


__all__ = [
    "SUPPORTED_YEAR_MIN", "SUPPORTED_YEAR_MAX", "UTC_OFFSET_HOURS", "ZODIAC_ORDER", "SAMJAE_STAGES",
    "SajuResult", "check_year", "get_four_pillars", "get_day_ganzhi", "get_zodiac",
    "get_samjae_years", "samjae_stage",
]
