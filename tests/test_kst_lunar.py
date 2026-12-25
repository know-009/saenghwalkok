# -*- coding: utf-8 -*-
"""KST(한국 표준시) 음양력·절기 회귀 테스트.

기대값 출처: 우주항공청·한국천문연구원 「2027년 월력요항」(2026-06-29 발표),
한국천문연구원 2026·2028년 달력자료(우주항공청 월력요항 발표 전 비공식 자료).
- lunar-python 1.5.0 원값은 중국 표준시(UTC+8) 기준이라 합삭이 자정 부근인 달의
  초하루가 하루 앞당겨진다. 2027년 설날(음력 1/1)은 KST 2월 7일, 2028년은 1월 27일,
  2026년 음력 9/1은 10월 11일이 정답이다.
"""
from datetime import date, datetime, timedelta

import pytest

import kst_lunar as K


# 2027년 월력요항 — 음력 1~12월 초하루(양력)와 그날의 일진(월력요항 표)
KASI_2027_MONTH_STARTS = [
    ((2027, 1, 1), (2027, 2, 7), "丁巳"),
    ((2027, 2, 1), (2027, 3, 8), "丙戌"),
    ((2027, 3, 1), (2027, 4, 7), "丙辰"),
    ((2027, 4, 1), (2027, 5, 6), "乙酉"),
    ((2027, 5, 1), (2027, 6, 5), "乙卯"),
    ((2027, 6, 1), (2027, 7, 4), "甲申"),
    ((2027, 7, 1), (2027, 8, 2), "癸丑"),
    ((2027, 8, 1), (2027, 9, 1), "癸未"),
    ((2027, 9, 1), (2027, 9, 30), "壬子"),
    ((2027, 10, 1), (2027, 10, 29), "辛巳"),
    ((2027, 11, 1), (2027, 11, 28), "辛亥"),
    ((2027, 12, 1), (2027, 12, 28), "辛巳"),
]

# 2028년 달력자료(한국천문연구원) — 윤5월 포함, 음력 1~12월 초하루와 일진
KASI_2028_MONTH_STARTS = [
    ((2028, 1, 1), (2028, 1, 27), "辛亥"),
    ((2028, 2, 1), (2028, 2, 25), "庚辰"),
    ((2028, 3, 1), (2028, 3, 26), "庚戌"),
    ((2028, 4, 1), (2028, 4, 25), "庚辰"),
    ((2028, 5, 1), (2028, 5, 24), "己酉"),
    ((2028, -5, 1), (2028, 6, 23), "己卯"),
    ((2028, 6, 1), (2028, 7, 22), "戊申"),
    ((2028, 7, 1), (2028, 8, 20), "丁丑"),
    ((2028, 8, 1), (2028, 9, 19), "丁未"),
    ((2028, 9, 1), (2028, 10, 18), "丙子"),
    ((2028, 10, 1), (2028, 11, 16), "乙巳"),
    ((2028, 11, 1), (2028, 12, 16), "乙亥"),
    ((2028, 12, 1), (2029, 1, 15), "乙巳"),
]

# 명절·세시: (음력 월, 음력 일, 양력 날짜) — 월력요항 2027 / 달력자료 2026·2028
KASI_FESTIVALS = [
    # 2026
    ((2026, 1, 1), (2026, 2, 17)),    # 설날
    ((2026, 1, 15), (2026, 3, 3)),    # 정월대보름
    ((2026, 5, 5), (2026, 6, 19)),    # 단오
    ((2026, 7, 7), (2026, 8, 19)),    # 칠석
    ((2026, 8, 15), (2026, 9, 25)),   # 추석
    ((2026, 9, 1), (2026, 10, 11)),   # 합삭이 KST 자정 직후
    # 2027
    ((2027, 1, 1), (2027, 2, 7)),     # 설날
    ((2027, 1, 15), (2027, 2, 21)),   # 정월대보름
    ((2027, 5, 5), (2027, 6, 9)),     # 단오
    ((2027, 8, 15), (2027, 9, 15)),   # 추석
    ((2027, 7, 7), (2027, 8, 8)),     # 칠석
    # 2028
    ((2028, 1, 1), (2028, 1, 27)),    # 설날
    ((2028, 1, 15), (2028, 2, 10)),   # 정월대보름
    ((2028, 5, 5), (2028, 5, 28)),    # 단오
    ((2028, 7, 7), (2028, 8, 26)),    # 칠석
    ((2028, 8, 15), (2028, 10, 3)),   # 추석
]

# 24절기 시각(KST, 시:분) — 월력요항 2027 / 달력자료 2028
KASI_TERMS = [
    # (양력 날짜, 시, 분) 2027
    ((2027, 1, 5), 23, 10),   # 소한
    ((2027, 2, 4), 10, 46),   # 입춘
    ((2027, 3, 6), 4, 40),    # 경칩
    ((2027, 5, 6), 2, 25),    # 입하
    ((2027, 6, 21), 23, 11),  # 하지
    ((2027, 8, 8), 2, 27),    # 입추
    ((2027, 10, 8), 21, 17),  # 한로
    ((2027, 11, 8), 0, 39),   # 입동
    ((2027, 12, 7), 17, 38),  # 대설
    ((2027, 12, 22), 11, 42), # 동지
    # 2028
    ((2028, 1, 6), 4, 55),    # 소한
    ((2028, 2, 4), 16, 31),   # 입춘
    ((2028, 3, 5), 10, 25),   # 경칩
    ((2028, 5, 5), 8, 12),    # 입하
    ((2028, 6, 21), 5, 2),    # 하지
    ((2028, 8, 7), 8, 21),    # 입추
    ((2028, 10, 8), 3, 9),    # 한로
    ((2028, 11, 7), 6, 27),   # 입동
    ((2028, 12, 6), 23, 25),  # 대설
    ((2028, 12, 21), 17, 20), # 동지
]


@pytest.mark.parametrize("lunar,solar,day_gz", KASI_2027_MONTH_STARTS + KASI_2028_MONTH_STARTS)
def test_month_starts_match_kasi(lunar, solar, day_gz):
    ly, lm, ld = lunar
    assert ld == 1
    assert K.lunar_to_solar(ly, lm, 1) == date(*solar)
    assert K.solar_to_lunar(*solar) == (ly, lm, 1)
    assert K.GANZHI[K.day_pillar_index(*solar)] == day_gz


@pytest.mark.parametrize("lunar,solar", KASI_FESTIVALS)
def test_festival_dates_match_kasi(lunar, solar):
    ly, lm, ld = lunar
    assert K.lunar_to_solar(ly, lm, ld) == date(*solar)
    assert K.solar_to_lunar(*solar) == (ly, lm, ld)


def test_2027_seollal_is_feb_7_not_feb_6():
    """2027년 합삭은 KST 2월 7일 00:56 — 설날은 2월 7일(일), 2월 6일은 음력 12/30."""
    assert K.solar_to_lunar(2027, 2, 7) == (2027, 1, 1)
    assert K.solar_to_lunar(2027, 2, 6) == (2026, 12, 30)
    assert K.lunar_to_solar(2027, 1, 1) == date(2027, 2, 7)
    assert K.lunar_to_solar(2026, 12, 30) == date(2027, 2, 6)
    assert K.lunar_to_solar(2027, 1, 15) == date(2027, 2, 21)
    # 설 연휴 전날·다음 날
    assert K.lunar_to_solar(2026, 12, 29) == date(2027, 2, 5)
    assert K.lunar_to_solar(2027, 1, 2) == date(2027, 2, 8)


def test_2028_seollal_is_jan_27():
    assert K.solar_to_lunar(2028, 1, 27) == (2028, 1, 1)
    assert K.solar_to_lunar(2028, 1, 26) == (2027, 12, 30)
    assert K.leap_month(2028) == 5
    assert K.lunar_to_solar(2028, -5, 1) == date(2028, 6, 23)
    assert K.lunar_month_days(2028, 1) == 29


def test_2026_ninth_month_starts_oct_11():
    assert K.solar_to_lunar(2026, 10, 11) == (2026, 9, 1)
    assert K.solar_to_lunar(2026, 10, 10) == (2026, 8, 30)


@pytest.mark.parametrize("ymd,hh,mm", KASI_TERMS)
def test_solar_term_times_match_kasi(ymd, hh, mm):
    """24절기 시각이 KST 기준 분 단위(반올림, 1분 이내)로 일치한다."""
    target = date(*ymd)
    hits = [t for t in K._solar_terms_kst() if t.date() == target]
    assert hits, f"{ymd} 절기가 없습니다"
    t = hits[0]
    got = t.hour * 60 + t.minute + (1 if t.second >= 30 else 0)
    assert abs(got - (hh * 60 + mm)) <= 1, f"{ymd}: KASI {hh:02d}:{mm:02d}, ours {t.time()}"


def test_leap_months_kasi():
    assert K.leap_month(2025) == 6      # 윤6월 7/25~8/22
    assert K.leap_month(2027) == 0
    assert K.leap_month(2028) == 5      # 윤5월 6/23~7/21
    assert K.leap_month(2020) == 4
    with pytest.raises(ValueError):
        K.lunar_to_solar(2027, -5, 1)   # 2027년은 윤달 없음


def test_pillar_transition_uses_kst_clock():
    """1992-02-04 입춘 KST 22:48:16 → 22:48까지 辛未·辛丑, 22:49부터 壬申·壬寅."""
    def pillars(dt):
        yp, mp = K.pillar_indexes(dt)
        return K.GANZHI[yp], K.GANZHI[mp]

    assert pillars(datetime(1992, 2, 4, 22, 48)) == ("辛未", "辛丑")
    assert pillars(datetime(1992, 2, 4, 22, 49)) == ("壬申", "壬寅")
    # lunar-python 원값(베이징 21:48)과 1시간 차이가 난다
    assert pillars(datetime(1992, 2, 4, 21, 49)) == ("辛未", "辛丑")
    # 2027 입춘 10:46:18 → 10:47부터 丁未년 壬寅월
    assert pillars(datetime(2027, 2, 4, 10, 46)) == ("丙午", "辛丑")
    assert pillars(datetime(2027, 2, 4, 10, 47)) == ("丁未", "壬寅")
    # 표 transitions: 첫 정각 분이 기록된다
    assert K.pillar_transition_on(date(1992, 2, 4))[0] == 22 * 60 + 49
    assert K.pillar_transition_on(date(2027, 2, 4))[0] == 10 * 60 + 47


def test_zodiac_switches_on_kst_seollal():
    import saju
    # 2027-02-06은 음력 2026년(말띠), 2027-02-07 설날부터 양띠
    assert saju.get_zodiac(2027, 2, 6) == "말"
    assert saju.get_zodiac(2027, 2, 7) == "양"
    # 2028-01-26은 음력 2027년(양띠), 2028-01-27 설날부터 원숭이띠
    assert saju.get_zodiac(2028, 1, 26) == "양"
    assert saju.get_zodiac(2028, 1, 27) == "원숭이"
    # 2025 설날 1/29(수능 전 입춘)도 음력 설 기준 뱀띠
    assert saju.get_zodiac(2025, 1, 29) == "뱀"


def test_kst_api_matches_table_uniformly():
    """data/saju_table.json 이 kst_lunar 와 1900~2050 전 구간 일치한다."""
    import base64
    import json
    from pathlib import Path

    t = json.loads((Path(__file__).resolve().parents[1] / "data" / "saju_table.json").read_text(encoding="utf-8"))
    raw = base64.b64decode(t["data"])
    assert t["tz"] == "Asia/Seoul" and t["utc_offset_hours"] == 9
    trs = {x["i"]: x for x in t["transitions"]}
    d = date(1900, 1, 1)
    end = date(2050, 12, 31)
    i = 0
    while d <= end:
        ly, lm, ld = K.solar_to_lunar(d.year, d.month, d.day)
        b = i * 4
        assert (raw[b] & 0x7F) == abs(lm)
        assert bool(raw[b] & 0x80) == (lm < 0)
        assert raw[b + 1] == ld
        yp, mp = K.pillar_indexes(datetime(d.year, d.month, d.day, 0, 0))
        assert raw[b + 2] == yp and raw[b + 3] == mp
        tr = K.pillar_transition_on(d)
        if tr and tr[0] < 1440:
            assert trs[i] == {"i": i, "minute": tr[0], "year": tr[1], "month": tr[2]}
        else:
            assert i not in trs
        d += timedelta(days=1)
        i += 1
