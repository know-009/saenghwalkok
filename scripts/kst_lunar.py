#!/usr/bin/env python3
"""한국 표준시(KST, UTC+9) 기준 음양력 변환·절기 계산 (생활콕 공통 기준).

왜 따로 두는가
--------------
`lunar-python` 1.5.0 의 천문 계산(합삭·24절기)은 중국 표준시(UTC+8) 기준 시각으로
날짜를 정한다. 한국은 UTC+9라서 합삭이 베이징 23:00~24:00(= KST 00:00~01:00)에
드는 달은 음력 초하루가 중국 달력보다 하루 뒤가 된다. 예를 들어 2027년 합삭은
베이징 2월 6일 23:56(= KST 2월 7일 00:56)이라 KST 기준 음력 1월 1일(설날)은
2월 7일이다. lunar-python 값을 그대로 쓰면 2월 6일로 하루 앞당겨진다.

이 모듈은 lunar-python 의 합삭·절기 천문 함수(ShouXingUtil)만 가져와 시각에
+1시간(KST 보정)을 더해 날짜를 정하고, 한국천문연구원(우주항공청) 월력요항과 같은
규칙으로 음력 월 번호와 윤달을 매긴다.
    - 동지를 포함한 달이 음력 11월
    - 두 동지 사이에 13개월이면 중기(中氣)가 없는 첫 달이 윤달
    - 사주 연주·월주는 절(節)이 드는 KST 시각에 바뀐다(입춘 = 연주 경계,
      입춘·경칩…소한 12절 = 월주 경계)
    - 일진(60갑자)은 날짜(율리우스일)만의 함수라 시간대와 무관하다

기준 범위: 1900-01-01 ~ 2050-12-31 (KST). 시각대는 연중 고정 UTC+9로 통일한다
(과거 서머타임·UTC+8:30 시행 연도도 만세력 관례처럼 고정 UTC+9로 계산).
자세한 배경과 회귀 테스트는 docs/KST_CALENDAR.md, tests/test_kst_lunar.py 참고.

이 모듈을 거치지 않고 lunar_python 의 Solar/Lunar 변환 결과를 사이트 날짜·띠·운세에
직접 쓰지 않는다.
"""
from __future__ import annotations

from bisect import bisect_right
from datetime import date, datetime, timedelta
from functools import lru_cache
from math import floor, pi

from lunar_python import Solar
from lunar_python.util import ShouXingUtil as _SX

UTC_OFFSET_HOURS = 9          # 한국 표준시
_BEIJING_OFFSET_HOURS = 8     # lunar-python 천문 함수가 돌려주는 시계
_KST_SHIFT_DAYS = (UTC_OFFSET_HOURS - _BEIJING_OFFSET_HOURS) / 24.0  # +1시간

SUPPORTED_YEAR_MIN = 1900
SUPPORTED_YEAR_MAX = 2050

# 내부 테이블은 지원 범위보다 앞뒤로 한 해씩 넓게 만든다(월 경계·윤달 판정용).
_TABLE_YEAR_MIN = 1898
_TABLE_YEAR_MAX = 2052

STEMS = "甲乙丙丁戊己庚辛壬癸"
BRANCHES = "子丑寅卯辰巳午未申酉戌亥"
GANZHI = [STEMS[i % 10] + BRANCHES[i % 12] for i in range(60)]
GANZHI_INDEX = {g: i for i, g in enumerate(GANZHI)}
JDN_OFFSET = 49  # (JDN + 49) % 60 = 일진 인덱스 (예: 2000-01-01 戊午)


def jdn(y: int, m: int, d: int) -> int:
    """그레고리력 날짜의 율리우스일 번호(정오 기준)."""
    a = (14 - m) // 12
    y2 = y + 4800 - a
    m2 = m + 12 * a - 3
    return d + (153 * m2 + 2) // 5 + 365 * y2 + y2 // 4 - y2 // 100 + y2 // 400 - 32045


def _check_supported_year(year: int, label: str = "연도") -> int:
    try:
        y = int(year)
    except (TypeError, ValueError):
        raise ValueError(f"{label}가 숫자가 아닙니다: {year!r}") from None
    if not (SUPPORTED_YEAR_MIN <= y <= SUPPORTED_YEAR_MAX):
        raise ValueError(
            f"{label} {y}는 지원 범위({SUPPORTED_YEAR_MIN}~{SUPPORTED_YEAR_MAX})를 벗어났습니다."
        )
    return y


# ---------------------------------------------------------------------------
# 1) 천문 계산: 합삭(음력 초하루)·24절기 시각을 KST로
# ---------------------------------------------------------------------------
_J2000_EPOCH = datetime(2000, 1, 1, 12)  # lunar-python 의 J2000 기준 시각


def _clock_from_days(days_from_j2000: float) -> datetime:
    """lunar-python 천문 함수가 돌려주는 'J2000 이후 일수'(중국 표준시 시계)를
    같은 시계의 datetime 으로 바꾼 뒤 +1시간(KST)으로 옮긴다."""
    beijing_clock = _J2000_EPOCH + timedelta(days=days_from_j2000 - Solar.J2000)
    return beijing_clock + timedelta(days=_KST_SHIFT_DAYS)


@lru_cache(maxsize=1)
def _new_moon_kst_dates() -> tuple[date, ...]:
    """1898~2053년 모든 합삭(신월)의 KST 날짜 = 음력 매달 초하루."""
    out: list[date] = []
    d0 = (date(_TABLE_YEAR_MIN, 1, 1) - date(2000, 1, 1)).days
    d1 = (date(_TABLE_YEAR_MAX + 1, 12, 31) - date(2000, 1, 1)).days
    n0 = floor(d0 / 29.530588853) - 1
    n1 = floor(d1 / 29.530588853) + 2
    for n in range(n0, n1 + 1):
        jd_est = 2451550.09765 + 29.530588853 * n
        w = floor((jd_est + 14 - 2451551) / 29.5306) * 2 * pi
        t = _SX.shuoHigh(w)               # J2000 이후 일수, 중국 표준시 기준
        kst_day = _clock_from_days(t + Solar.J2000).date()
        if not out or out[-1] != kst_day:
            out.append(kst_day)
    if out[0].year > _TABLE_YEAR_MIN or out[-1].year < _TABLE_YEAR_MAX:
        raise RuntimeError("KST 합삭 표 범위가 부족합니다.")
    return tuple(out)


@lru_cache(maxsize=1)
def _solar_terms_kst() -> tuple[datetime, ...]:
    """1899~2053년 24절기 시각(KST). 7일 간격 씨앗으로 절기 하나를 놓치지 않게 찾는다.

    첫 항목은 1899년 소한(절), 그다음 대한(중기), 입춘(절)… 순서라
    짝수 인덱스 = 절(節, 사주 월 경계), 홀수 인덱스 = 중기(中氣)다.
    """
    res: list[datetime] = []
    d_start = (date(_TABLE_YEAR_MIN + 1, 1, 1) - date(2000, 1, 1)).days
    d_end = (date(_TABLE_YEAR_MAX + 1, 12, 31) - date(2000, 1, 1)).days
    seen: set[str] = set()
    seed = float(d_start)
    while seed <= d_end:
        t = _SX.qiAccurate2(seed)         # J2000 이후 일수, 중국 표준시 기준
        dt = _clock_from_days(t + Solar.J2000)
        key = dt.strftime("%Y-%m-%d %H:%M")
        if key not in seen:
            seen.add(key)
            res.append(dt)
        seed += 7
    res.sort()
    years = {dt.year for dt in res}
    if len(res) != 24 * len(years):
        raise RuntimeError(f"KST 24절기 표가 완전하지 않습니다: {len(res)}개 / {len(years)}년")
    return tuple(res)


# ---------------------------------------------------------------------------
# 2) KST 음력 월 표 (음력 월 번호·윤달)
# ---------------------------------------------------------------------------
@lru_cache(maxsize=1)
def _lunar_months() -> tuple[dict, ...]:
    """KST 음력 월 목록. month 가 음수이면 윤달(예: -5 = 윤5월)."""
    nm = _new_moon_kst_dates()
    terms = _solar_terms_kst()
    zhong = [dt.date() for i, dt in enumerate(terms) if i % 2 == 1]  # 중기 날짜
    ws: dict[int, date] = {
        d.year: d for d in zhong if d.month == 12 and 20 <= d.day <= 23
    }

    def month_index_containing(d: date) -> int:
        i = bisect_right(nm, d) - 1
        if i < 0 or i >= len(nm) - 1:
            raise ValueError(f"날짜 {d}가 KST 음력 표 범위 밖입니다.")
        return i

    def contains_zhong(idx: int) -> bool:
        a, b = nm[idx], nm[idx + 1]
        i = bisect_right(zhong, a)
        return i < len(zhong) and zhong[i] < b

    m11 = {y: month_index_containing(ws[y]) for y in sorted(ws)}
    years = sorted(m11)
    label: dict[int, tuple[int, int]] = {}
    for yi in range(len(years) - 1):
        y = years[yi]
        a, b = m11[y], m11[years[yi + 1]]
        count = b - a
        if count not in (12, 13):
            raise RuntimeError(f"{y}년 음력 월 수가 비정상입니다: {count}")
        leap_idx = None
        if count == 13:
            for idx in range(a + 1, b):
                if not contains_zhong(idx):
                    leap_idx = idx
                    break
            if leap_idx is None:
                raise RuntimeError(f"{y}년 윤달을 찾지 못했습니다.")
        seq = [(y, 11), (y, 12)] + [(y + 1, m) for m in range(1, 11)]
        li = 0
        for idx in range(a, b):
            if idx == leap_idx:
                ly, lm = seq[li - 1]
                label[idx] = (ly, -lm)
            else:
                ly, lm = seq[li]
                label[idx] = (ly, lm)
                li += 1

    months: list[dict] = []
    for idx in sorted(label):
        ly, lm = label[idx]
        months.append({
            "lunar_year": ly,
            "month": lm,
            "start": nm[idx],
            "days": (nm[idx + 1] - nm[idx]).days,
        })
    return tuple(months)


@lru_cache(maxsize=1)
def _month_starts() -> tuple[date, ...]:
    return tuple(m["start"] for m in _lunar_months())


@lru_cache(maxsize=1)
def _month_by_ym() -> dict[tuple[int, int], dict]:
    return {(m["lunar_year"], m["month"]): m for m in _lunar_months()}


@lru_cache(maxsize=1)
def _year_months() -> dict[int, tuple[dict, ...]]:
    out: dict[int, list[dict]] = {}
    for m in _lunar_months():
        out.setdefault(m["lunar_year"], []).append(m)
    return {k: tuple(v) for k, v in out.items()}


# ---------------------------------------------------------------------------
# 3) 음력 <-> 양력 공개 API (KST)
# ---------------------------------------------------------------------------
def solar_to_lunar(y: int, m: int, d: int) -> tuple[int, int, int]:
    """양력 날짜 → (음력 연, 음력 월(윤달은 음수), 음력 일). KST 기준."""
    _check_supported_year(y, "태양력 연도")
    try:
        day = date(int(y), int(m), int(d))
    except ValueError:
        raise ValueError(f"존재하지 않는 날짜입니다: {y}-{m:02d}-{d:02d}") from None
    idx = bisect_right(_month_starts(), day) - 1
    if idx < 0 or idx >= len(_month_starts()) - 1:
        raise ValueError(f"날짜 {day}가 KST 음력 표 범위 밖입니다.")
    mon = _lunar_months()[idx]
    return mon["lunar_year"], mon["month"], (day - mon["start"]).days + 1


def lunar_to_solar(lunar_year: int, month: int, day: int) -> date:
    """(음력 연, 음력 월(윤달은 음수), 음력 일) → 양력 date. KST 기준."""
    _check_supported_year(lunar_year, "음력 연도")
    if month == 0 or abs(int(month)) > 12:
        raise ValueError(f"음력 월이 올바르지 않습니다: {month}")
    if not (1 <= int(day) <= 30):
        raise ValueError(f"음력 일이 올바르지 않습니다: {day}")
    key = (int(lunar_year), int(month))
    mon = _month_by_ym().get(key)
    if mon is None:
        if int(month) < 0:
            raise ValueError(f"{lunar_year}년은 음력 {-int(month)}월이 윤달이 아닙니다.")
        raise ValueError(f"존재하지 않는 음력 날짜입니다: {lunar_year}-{month}-{day}")
    if int(day) > mon["days"]:
        raise ValueError(f"존재하지 않는 음력 날짜입니다: {lunar_year}-{month}-{day}")
    return mon["start"] + timedelta(days=int(day) - 1)


def lunar_month_days(lunar_year: int, month: int) -> int:
    """그 음력 달의 일수(29 또는 30)."""
    mon = _month_by_ym().get((int(lunar_year), int(month)))
    if mon is None:
        raise ValueError(f"존재하지 않는 음력 달입니다: {lunar_year}-{month}")
    return mon["days"]


def leap_month(lunar_year: int) -> int:
    """그 음력 연도의 윤달 월 번호(없으면 0)."""
    _check_supported_year(lunar_year, "음력 연도")
    for m in _year_months().get(int(lunar_year), ()):
        if m["month"] < 0:
            return -m["month"]
    return 0


def lunar_text(lunar_year: int, month: int, day: int) -> str:
    """사람이 읽는 음력 표기(예: '2027년 1월 1일', 윤달은 '2025년 윤6월 1일')."""
    leap = "윤" if month < 0 else ""
    return f"{lunar_year}년 {leap}{abs(month)}월 {day}일"


def lunar_year_of(y: int, m: int, d: int) -> int:
    """양력 날짜가 속한 음력 해(설 기준). 예: 2027-02-06 → 2026."""
    return solar_to_lunar(y, m, d)[0]


# ---------------------------------------------------------------------------
# 4) 절기 경계 사주 연주·월주 (KST)
# ---------------------------------------------------------------------------
def _jie_k(indices: tuple[int, ...]) -> int:
    """절(節) 순서 k: 입춘=0, 경칩=1 … 대설=10, 소한=11."""
    for i in indices:
        if i % 2 == 0:
            return ((i // 2) + 11) % 12
    return 11


@lru_cache(maxsize=1)
def _jie_terms() -> tuple[tuple[datetime, int], ...]:
    """(KST 절입 시각, k) 목록. k: 입춘=0 … 소한=11."""
    terms = _solar_terms_kst()
    out = []
    for i in range(0, len(terms), 2):     # 짝수 인덱스 = 절(節)
        out.append((terms[i], ((i // 2) + 11) % 12))
    return tuple(out)


@lru_cache(maxsize=1)
def _jie_when_list() -> tuple[datetime, ...]:
    return tuple(t for t, _ in _jie_terms())


def _lichun_year(dt: datetime) -> int:
    """dt 시점 사주 연주의 해(입춘 기준)."""
    jies = _jie_terms()
    i = bisect_right(_jie_when_list(), dt) - 1
    if i < 0:
        raise ValueError("절기 표 범위 이전 시각입니다.")
    when, k = jies[i]
    # k=11(소한)·10(대설)은 입춘~다음 입춘 사주 연도에 속한다.
    # 그 달이 속한 입춘의 그레고리력 연도를 구한다.
    year = when.year
    if when.month < 2 or (when.month == 2 and when.day < 4):
        # 소한·대설은 그 해 입춘 이전(1월) 또는 이후(12월)다.
        if k == 11:          # 1월 소한 → 같은 해 입춘부터 시작하는 사주 연도
            year = when.year
        else:                # 12월 대설 → 같은 해 입춘이 시작한 사주 연도
            year = when.year
    return year


def pillar_indexes(dt: datetime) -> tuple[int, int]:
    """KST 시각 dt의 (사주 연주 인덱스, 월주 인덱스) — 60갑자 인덱스."""
    if dt.tzinfo is not None:
        raise ValueError("KST 지역 시각(naive datetime)을 넘겨 주세요.")
    jies = _jie_terms()
    i = bisect_right(_jie_when_list(), dt) - 1
    if i < 0:
        raise ValueError("절기 표 범위 이전 시각입니다.")
    _, k = jies[i]
    # 입춘 기준 연도: 절입 시각이 1~12월 중 어느 달인지로 판단
    # k=0(입춘)~10(대설)은 그레고리력 해당 해, k=11(소한)은 전 해 입춘 연도
    when = jies[i][0]
    lichun_year = when.year if k != 11 else when.year - 1
    year_idx = (lichun_year - 4) % 60
    year_stem = year_idx % 10
    yin_stem = ((year_stem % 5) * 2 + 2) % 10     # 五虎遁: 입춘(인월) 천간
    month_stem = (yin_stem + k) % 10
    month_branch = (2 + k) % 12                   # 인월 = 지지 인(2)
    month_idx = next(j for j in range(60) if j % 10 == month_stem and j % 12 == month_branch)
    return year_idx, month_idx


def pillar_transition_on(day: date) -> tuple[int, int, int] | None:
    """그 날 00:00~23:59(KST) 사이에 연주·월주가 바뀌면 (분, 연주, 월주).
    바뀌는 분은 '그 분 이상'이면 새 값이 되는 첫 정각 분(0~1439)이다."""
    d0 = datetime(day.year, day.month, day.day, 0, 0)
    d1 = d0 + timedelta(days=1)
    jies = _jie_terms()
    times = _jie_when_list()
    i = bisect_right(times, d0)
    if i >= len(jies):
        return None
    when, _ = jies[i]
    if when >= d1:
        return None
    minute = when.hour * 60 + when.minute + (1 if (when.second or when.microsecond) else 0)
    if minute >= 1440:
        return None
    yp, mp = pillar_indexes(datetime(day.year, day.month, day.day, when.hour, when.minute) + (
        timedelta(minutes=1) if minute > when.hour * 60 + when.minute else timedelta(0)
    ))
    return minute, yp, mp


def day_pillar_index(y: int, m: int, d: int) -> int:
    """양력 날짜의 일진(60갑자) 인덱스 — 날짜(율리우스일)만의 함수."""
    return (jdn(int(y), int(m), int(d)) + JDN_OFFSET) % 60


def hour_pillar_index(day_idx: int, hour: int) -> int:
    """시주(60갑자) 인덱스. 자시(23:00~00:59)는 다음 날 일간 기준, 일주는 자정 전환."""
    hb = ((int(hour) + 1) % 24) // 2
    stem = (((day_idx % 10) + (1 if int(hour) == 23 else 0)) * 2 + hb) % 10
    for k in range(stem, 60, 10):
        if k % 12 == hb:
            return k
    raise RuntimeError("시주를 계산하지 못했습니다.")


__all__ = [
    "UTC_OFFSET_HOURS", "SUPPORTED_YEAR_MIN", "SUPPORTED_YEAR_MAX",
    "STEMS", "BRANCHES", "GANZHI", "GANZHI_INDEX", "JDN_OFFSET",
    "jdn", "solar_to_lunar", "lunar_to_solar", "lunar_month_days", "leap_month",
    "lunar_text", "lunar_year_of", "pillar_indexes", "pillar_transition_on",
    "day_pillar_index", "hour_pillar_index",
]
