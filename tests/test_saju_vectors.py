# -*- coding: utf-8 -*-
"""사주·만세력·삼재 고정 테스트 벡터 (Muse seq 489 게이트 4).

모든 날짜·시각은 한국 표준시(KST, UTC+9) 기준이다(scripts/kst_lunar.py).

기대값 출처(독립 검증):
- 양음력 변환: 한국천문연구원 음양력 기반 korean_lunar_calendar 패키지 대조 + 설날(2024-02-10, 2025-01-29)
  + KST 경계 사례(2027-02-07 설날, 2028-01-27 설날, 2026-10-11 음력 9/1)
- 일진(60갑자): 율리우스일(JDN) 공식 (JDN+49) mod 60 독립 계산과 일치 확인
- 연주·월주·일주: KARI getGapJaString("임신년 기유월 병신일")과 대조
- 절입 시각: 1992년 입춘 KST 22:48:16(한국만세력 대조) — 22:48 이전 辛未, 22:49부터 壬申
- 시주: 일간 병(丙) → 丙辛之日 戊子起 규칙으로 午時=甲午 독립 산출
- 삼재: 삼합 그룹 역삼합 규칙(신자진→사오미 등)으로 계산한 고정값
"""
import pytest

import saju

# (양력 y, m, d) -> (음력 y, m, d)
LUNAR_VECTORS = [
    ((1992, 9, 17), (1992, 8, 21)),
    ((2000, 1, 1), (1999, 11, 25)),
    ((2024, 2, 10), (2024, 1, 1)),
    ((2025, 1, 29), (2025, 1, 1)),
    ((2026, 12, 24), (2026, 11, 16)),
    ((2030, 6, 15), (2030, 5, 15)),
]

# 양력 날짜 -> 일진(60갑자)
DAY_GANZHI_VECTORS = [
    ((1992, 9, 17), "丙申"),
    ((2000, 1, 1), "戊午"),
    ((2024, 2, 10), "甲辰"),
    ((2025, 1, 29), "戊戌"),
    ((2026, 12, 24), "壬申"),
    ((2030, 6, 15), "辛巳"),
]


@pytest.mark.parametrize("solar,lunar", LUNAR_VECTORS)
def test_solar_to_lunar(solar, lunar):
    res = saju.get_four_pillars(*solar, calendar="solar")
    assert res.solar_date == f"{solar[0]:04d}-{solar[1]:02d}-{solar[2]:02d}"
    assert res.lunar_date == f"{lunar[0]:04d}-{lunar[1]:02d}-{lunar[2]:02d}"


def test_lunar_to_solar_and_leap_month():
    res = saju.get_four_pillars(1992, 8, 21, calendar="lunar")
    assert res.solar_date == "1992-09-17"
    # 2025년 윤6월 1일 = 양력 2025-07-25
    leap = saju.get_four_pillars(2025, -6, 1, calendar="lunar")
    assert leap.solar_date == "2025-07-25"


@pytest.mark.parametrize("ymd,expected", DAY_GANZHI_VECTORS)
def test_day_ganzhi(ymd, expected):
    assert saju.get_day_ganzhi(*ymd) == expected


def test_four_pillars_1992_09_17_noon():
    res = saju.get_four_pillars(1992, 9, 17, 12, 0, calendar="solar")
    assert res.pillars == {"year": "壬申", "month": "己酉", "day": "丙申", "time": "甲午"}
    assert res.day_master == "丙"
    assert res.saju_year == "壬申"
    assert res.zodiac == "원숭이"


def test_four_pillars_without_hour():
    res = saju.get_four_pillars(1992, 9, 17)
    assert res.pillars["time"] is None
    assert res.pillars["day"] == "丙申"


def test_year_pillar_uses_ipchun_boundary():
    # 1992년 입춘(2/4) 이전은 임신년, 이후는 임신년(1992) — 전날은 신미년
    assert saju.get_four_pillars(1992, 2, 3, 12, 0).pillars["year"] == "辛未"
    assert saju.get_four_pillars(1992, 2, 4, 12, 0).pillars["year"] == "辛未"  # 입춘 시각 이전
    assert saju.get_four_pillars(1992, 2, 5, 12, 0).pillars["year"] == "壬申"
    # 2025-01-29(설날)은 입춘 전이라 사주 연주는 갑진년이지만 띠(음력 설 기준)는 뱀띠
    r = saju.get_four_pillars(2025, 1, 29, 12, 0)
    assert r.pillars["year"] == "甲辰"
    assert r.zodiac == "뱀"
    assert saju.get_four_pillars(2026, 12, 24, 12, 0).pillars["year"] == "丙午"


def test_zodiac_vector():
    assert saju.get_zodiac(1992, 9, 17) == "원숭이"
    assert saju.get_zodiac(2024, 2, 10) == "용"
    assert saju.get_zodiac(2025, 1, 29) == "뱀"
    assert saju.get_zodiac(2000, 1, 1) == "토끼"
    assert saju.get_zodiac(2026, 12, 24) == "말"


def test_samjae_vectors():
    # 1992년 원숭이띠(신자진 삼합): 2025 들삼재 · 2026 울삼재 · 2027 날삼재
    assert saju.samjae_stage(1992, 2025) == "들삼재"
    assert saju.samjae_stage(1992, 2026) == "울삼재"
    assert saju.samjae_stage(1992, 2027) == "날삼재"
    assert saju.samjae_stage(1992, 2024) is None
    assert saju.samjae_stage(1992, 2028) is None
    assert saju.get_samjae_years(1992, 2027) == {"들삼재": 2025, "울삼재": 2026, "날삼재": 2027}

    # 1993년 닭띠(사유축 삼합): 2022 들 · 2023 울 · 2024 날
    assert saju.samjae_stage(1993, 2022) == "들삼재"
    assert saju.samjae_stage(1993, 2023) == "울삼재"
    assert saju.samjae_stage(1993, 2024) == "날삼재"
    assert saju.samjae_stage(1993, 2027) is None

    # 1990년 말띠(인오술 삼합): 2019 들 · 2020 울 · 2021 날
    assert saju.samjae_stage(1990, 2019) == "들삼재"
    assert saju.samjae_stage(1990, 2021) == "날삼재"
    assert saju.samjae_stage(1990, 2027) is None

    # 2020년 쥐띠(신자진 삼합): 2025 들 · 2026 울 · 2027 날
    assert saju.samjae_stage(2020, 2027) == "날삼재"

    # 1999년 토끼띠(해묘미 삼합): 2028 들 · 2029 울 · 2030 날
    assert saju.samjae_stage(1999, 2028) == "들삼재"
    assert saju.samjae_stage(1999, 2030) == "날삼재"


@pytest.mark.parametrize("year", [1899, 1800, 2051, 2100])
def test_year_guard_rejects_out_of_range(year):
    with pytest.raises(ValueError):
        saju.get_four_pillars(year, 6, 1, 12, 0)
    with pytest.raises(ValueError):
        saju.get_zodiac(year, 6, 1)
    with pytest.raises(ValueError):
        saju.get_samjae_years(year, 2027)
    with pytest.raises(ValueError):
        saju.check_year(year)


def test_year_guard_accepts_boundaries():
    assert saju.get_four_pillars(1900, 6, 1, 12, 0).solar_date == "1900-06-01"
    assert saju.get_four_pillars(2050, 12, 31, 12, 0).solar_date == "2050-12-31"
    assert saju.check_year(1900) == 1900 and saju.check_year(2050) == 2050


def test_invalid_inputs_rejected():
    with pytest.raises(ValueError):
        saju.get_four_pillars(2024, 2, 30)  # 존재하지 않는 날짜
    with pytest.raises(ValueError):
        saju.get_four_pillars(2024, 13, 1)
    with pytest.raises(ValueError):
        saju.get_four_pillars(2024, -3, 1, calendar="lunar")  # 2024년은 윤3월 없음
    with pytest.raises(ValueError):
        saju.get_four_pillars(2025, 6, 31, calendar="lunar")  # 음력 30일 초과
    with pytest.raises(ValueError):
        saju.get_four_pillars(1992, 9, 17, calendar="julian")


def test_ipchun_minute_boundary():
    """1992-02-04 입춘(KST 22:48:16) 직전·당일 분 단위로 연주·월주가 바뀐다.

    lunar-python 원값은 베이징 시각(21:48)이라 1시간 빠르게 바뀌었다 — KST 보정 후
    22:48까지는 辛未·辛丑, 22:49부터 壬申·壬寅이다.
    """
    before = saju.get_four_pillars(1992, 2, 4, 22, 48)
    at = saju.get_four_pillars(1992, 2, 4, 22, 49)
    assert before.pillars["year"] == "辛未" and before.pillars["month"] == "辛丑"
    assert at.pillars["year"] == "壬申" and at.pillars["month"] == "壬寅"
    assert at.pillars["day"] == before.pillars["day"]  # 절기 경계와 일주는 별개


def test_ipchun_boundary_2027_kst():
    """2027년 입춘은 KST 2월 4일 10:46:18 — 10:46까지 丙午, 10:47부터 丁未."""
    before = saju.get_four_pillars(2027, 2, 4, 10, 46)
    at = saju.get_four_pillars(2027, 2, 4, 10, 47)
    assert before.pillars["year"] == "丙午" and before.pillars["month"] == "辛丑"
    assert at.pillars["year"] == "丁未" and at.pillars["month"] == "壬寅"


def test_23h_jasi_day_pillar_policy():
    """23시(자시) 정책: 일주는 자정 전환(조자시설, sect=2), 시주만 다음 날 일간 기준."""
    r2259 = saju.get_four_pillars(1992, 9, 17, 22, 59)
    r2300 = saju.get_four_pillars(1992, 9, 17, 23, 0)
    r2330 = saju.get_four_pillars(1992, 9, 17, 23, 30)
    r0030 = saju.get_four_pillars(1992, 9, 18, 0, 30)
    assert r2259.pillars["day"] == "丙申" and r2259.pillars["time"] == "己亥"
    assert r2300.pillars["day"] == "丙申" and r2300.pillars["time"] == "庚子"
    assert r2330.pillars["day"] == "丙申" and r2330.pillars["time"] == "庚子"
    assert r0030.pillars["day"] == "丁酉" and r0030.pillars["time"] == "庚子"


def test_leap_month_absent_year_rejected():
    """윤달이 없는 해(2024년)에 윤달을 입력하면 거부한다."""
    import kst_lunar
    assert kst_lunar.leap_month(2024) == 0
    with pytest.raises(ValueError, match="윤달이 아닙니다"):
        saju.get_four_pillars(2024, -3, 1, calendar="lunar")
    # 2028년은 윤5월(6/23~7/21) — KST 기준
    assert kst_lunar.leap_month(2028) == 5
    r = saju.get_four_pillars(2028, -5, 1, calendar="lunar")
    assert r.solar_date == "2028-06-23"


def test_boundary_dates_1900_2050():
    assert saju.get_four_pillars(1900, 1, 1, 12, 0).solar_date == "1900-01-01"
    assert saju.get_four_pillars(2050, 12, 31, 23, 30).solar_date == "2050-12-31"
    with pytest.raises(ValueError):
        saju.get_four_pillars(1899, 12, 31, 12, 0)
    with pytest.raises(ValueError):
        saju.get_four_pillars(2051, 1, 1, 0, 0)
    with pytest.raises(ValueError):
        saju.get_four_pillars(1899, 12, 1, calendar="lunar")


def test_example_1992_09_17_fixed():
    r = saju.get_four_pillars(1992, 9, 17, 12, 0)
    assert r.pillars == {"year": "壬申", "month": "己酉", "day": "丙申", "time": "甲午"}
    assert r.lunar_date == "1992-08-21"
