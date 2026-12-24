#!/usr/bin/env python3
"""생활콕 사주·만세력·삼재 계산 코어 (lunar-python 고정 버전, 로컬 계산 전용).

- 지원 연도: 1900 ~ 2050 (범위 밖은 ValueError로 거부 — 조용히 틀린 값을 내지 않는다)
- 사주 네 기둥(연주·월주·일주·시주)은 절기(입춘 등) 기준, 띠는 음력 설 기준이다.
- 23시(자시) 일주 전환 정책: 일주는 자정(00:00) 전환(조자시설, lunar-python sect=2)으로 고정한다.
  23:00~23:59 출생은 일주를 출생일 그대로 두고, 시주만 다음 날 일간 기준의 자시로 계산한다.
- 서버 전송·저장 없음. 계산 결과는 참고·재미용이다.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

import lunar_python
from lunar_python import Lunar, LunarYear, Solar

SUPPORTED_YEAR_MIN = 1900
SUPPORTED_YEAR_MAX = 2050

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
        Solar.fromYmdHms(year, month, day, hour, minute, second)
    except Exception as e:  # lunar-python은 존재하지 않는 날짜(예: 2월 30일)에 Exception
        raise ValueError(f"존재하지 않는 날짜입니다: {year}-{month:02d}-{day:02d} ({e})") from None


def _validate_lunar(year: int, month: int, day: int, hour: int, minute: int, second: int) -> None:
    check_year(year, "음력 연도")
    if month == 0 or abs(month) > 12:
        raise ValueError(f"음력 월이 올바르지 않습니다: {month}")
    if not (1 <= day <= 30):
        raise ValueError(f"음력 일이 올바르지 않습니다: {day}")
    if month < 0:
        leap = LunarYear.fromYear(year).getLeapMonth()
        if leap != -month:
            raise ValueError(f"{year}년은 음력 {-month}월이 윤달이 아닙니다.")
    try:
        Lunar.fromYmdHms(year, month, day, hour, minute, second)
    except Exception as e:
        raise ValueError(f"존재하지 않는 음력 날짜입니다: {year}-{month}-{day} ({e})") from None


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
    """사주 네 기둥을 계산한다.

    calendar="solar": 양력 (year, month, day)
    calendar="lunar": 음력. 윤달은 month를 음수로 넘긴다(예: 2025년 윤6월 → -6).
    hour=None이면 시주는 계산하지 않는다.
    """
    h = 0 if hour is None else int(hour)
    if calendar not in ("solar", "lunar"):
        raise ValueError("calendar는 'solar' 또는 'lunar'여야 합니다.")
    if calendar == "solar":
        _validate_solar(int(year), int(month), int(day), h, int(minute), int(second))
        solar = Solar.fromYmdHms(int(year), int(month), int(day), h, int(minute), int(second))
        lunar = solar.getLunar()
    else:
        _validate_lunar(int(year), int(month), int(day), h, int(minute), int(second))
        lunar = Lunar.fromYmdHms(int(year), int(month), int(day), h, int(minute), int(second))
        solar = lunar.getSolar()
        check_year(solar.getYear(), "태양력 연도")

    ec = lunar.getEightChar()
    # sect=2: 일주(日柱)가 자정(00:00)에 바뀌는 조자시설. 23시대는 일주를 유지하고 시주만 다음 날 일간 기준.
    ec.setSect(2)
    pillars = {
        "year": ec.getYear(),
        "month": ec.getMonth(),
        "day": ec.getDay(),
        "time": ec.getTime() if hour is not None else None,
    }
    lunar_month = lunar.getMonth()
    return SajuResult(
        solar_date=f"{solar.getYear():04d}-{solar.getMonth():02d}-{solar.getDay():02d}",
        lunar_date=f"{lunar.getYear():04d}-{abs(lunar_month):02d}-{lunar.getDay():02d}",
        lunar_text=lunar.toString(),
        pillars=pillars,
        day_master=ec.getDay()[0],
        zodiac=ZODIAC_HANJA_TO_KO.get(lunar.getYearShengXiao(), lunar.getYearShengXiao()),
        zodiac_hanja=lunar.getYearShengXiao(),
        saju_year=lunar.getYearInGanZhiExact(),
    )


def get_day_ganzhi(year: int, month: int, day: int) -> str:
    """양력 날짜의 일진(60갑자)."""
    _validate_solar(int(year), int(month), int(day), 12, 0, 0)
    return Solar.fromYmd(int(year), int(month), int(day)).getLunar().getDayInGanZhi()


def get_zodiac(year: int, month: int | None = None, day: int | None = None) -> str:
    """띠(음력 설 기준). 월·일을 주면 그 날짜가 속한 음력 해의 띠."""
    check_year(year, "연도")
    if month is None or day is None:
        probe = Solar.fromYmdHms(int(year), 6, 1, 12, 0, 0).getLunar()
    else:
        _validate_solar(int(year), int(month), int(day), 12, 0, 0)
        probe = Solar.fromYmd(int(year), int(month), int(day)).getLunar()
    return ZODIAC_HANJA_TO_KO.get(probe.getYearShengXiao(), probe.getYearShengXiao())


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
    "SUPPORTED_YEAR_MIN", "SUPPORTED_YEAR_MAX", "ZODIAC_ORDER", "SAMJAE_STAGES",
    "SajuResult", "check_year", "get_four_pillars", "get_day_ganzhi", "get_zodiac",
    "get_samjae_years", "samjae_stage", "lunar_python",
]
