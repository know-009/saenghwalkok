# -*- coding: utf-8 -*-
"""사주·일진 클라이언트 데이터(data/saju_table.json) 정확성 테스트."""
import base64
import json
from datetime import date

import pytest

import saju

REPO_TABLE = __import__("pathlib").Path(__file__).resolve().parents[1] / "data" / "saju_table.json"


@pytest.fixture(scope="module")
def table():
    t = json.loads(REPO_TABLE.read_text(encoding="utf-8"))
    raw = base64.b64decode(t["data"])
    assert len(raw) == t["days"] * 4
    t["raw"] = raw
    t["start_date"] = date.fromisoformat(t["start"])
    t["transitions_map"] = {x["i"]: x for x in t["transitions"]}
    return t


def _jdn(y, m, d):
    a = (14 - m) // 12
    y2 = y + 4800 - a
    m2 = m + 12 * a - 3
    return d + (153 * m2 + 2) // 5 + 365 * y2 + y2 // 4 - y2 // 100 + y2 // 400 - 32045


def _lookup(t, y, m, d, hour=None, minute=0):
    i = (date(y, m, d) - t["start_date"]).days
    raw = t["raw"]
    b = i * 4
    leap = bool(raw[b] & 0x80)
    lm = raw[b] & 0x7F
    ld = raw[b + 1]
    yp, mp = raw[b + 2], raw[b + 3]
    tr = t["transitions_map"].get(i)
    if hour is not None and tr and (hour * 60 + minute) >= tr["minute"]:
        yp, mp = tr["year"], tr["month"]
    dp = (_jdn(y, m, d) + t["jdn_offset"]) % 60
    hp = None
    if hour is not None:
        hb = ((hour + 1) % 24) // 2
        stem = (((dp % 10) + (1 if hour == 23 else 0)) * 2 + hb) % 10
        hp = next(k for k in range(60) if k % 10 == stem and k % 12 == hb)
    gz = t["ganzhi"]
    return {
        "leap": leap, "lunar_month": lm, "lunar_day": ld,
        "pillars": {
            "year": gz[yp], "month": gz[mp], "day": gz[dp],
            "time": gz[hp] if hp is not None else None,
        },
    }


def test_table_meta(table):
    assert table["days"] == (date(2050, 12, 31) - date(1900, 1, 1)).days + 1
    assert len(table["ganzhi"]) == 60 and table["ganzhi"][0] == "甲子" and table["ganzhi"][59] == "癸亥"
    assert table["source"].startswith("lunar-python")
    assert table["tz"] == "Asia/Seoul" and table["utc_offset_hours"] == 9
    assert len(table["transitions"]) > 0


def test_table_kst_lunar_key_dates(table):
    """KST 보정: 2027년 설날은 2월 7일(음력 1/1), 2월 6일은 음력 2026-12-30."""
    assert (_lookup(table, 2027, 2, 7)["lunar_month"], _lookup(table, 2027, 2, 7)["lunar_day"]) == (1, 1)
    assert (_lookup(table, 2027, 2, 6)["lunar_month"], _lookup(table, 2027, 2, 6)["lunar_day"]) == (12, 30)
    assert (_lookup(table, 2027, 2, 21)["lunar_month"], _lookup(table, 2027, 2, 21)["lunar_day"]) == (1, 15)
    # 2028년 설날 1/27, 윤5월 1일 6/23
    assert (_lookup(table, 2028, 1, 27)["lunar_month"], _lookup(table, 2028, 1, 27)["lunar_day"]) == (1, 1)
    leap = _lookup(table, 2028, 6, 23)
    assert leap["leap"] is True and leap["lunar_month"] == 5 and leap["lunar_day"] == 1
    # 2026년 음력 9/1 = 10/11
    assert (_lookup(table, 2026, 10, 11)["lunar_month"], _lookup(table, 2026, 10, 11)["lunar_day"]) == (9, 1)
    assert (_lookup(table, 2026, 10, 10)["lunar_month"], _lookup(table, 2026, 10, 10)["lunar_day"]) == (8, 30)


def test_table_kst_transition_minutes(table):
    """KST 절입 시각 기준 전환 분: 1992 입춘 22:49, 2027 입춘 10:47."""
    i92 = (date(1992, 2, 4) - table["start_date"]).days
    assert table["transitions_map"][i92]["minute"] == 22 * 60 + 49
    i27 = (date(2027, 2, 4) - table["start_date"]).days
    assert table["transitions_map"][i27]["minute"] == 10 * 60 + 47
    before = _lookup(table, 2027, 2, 4, 10, 46)
    after = _lookup(table, 2027, 2, 4, 10, 47)
    assert before["pillars"]["year"] == "丙午" and after["pillars"]["year"] == "丁未"


@pytest.mark.parametrize("ymd,hour,minute", [
    ((1992, 9, 17), 12, 0), ((1992, 9, 17), 23, 30), ((1992, 9, 17), 0, 30),
    ((2024, 2, 10), 12, 0), ((2025, 1, 29), 12, 0), ((2026, 12, 24), 12, 0),
    ((1900, 6, 1), 0, 0), ((2050, 12, 31), 23, 0),
])
def test_table_matches_saju_vectors(table, ymd, hour, minute):
    y, m, d = ymd
    got = _lookup(table, y, m, d, hour, minute)
    exp = saju.get_four_pillars(y, m, d, hour, minute)
    assert got["pillars"] == exp.pillars
    assert f"{exp.lunar_date[5:7]}" == f"{got['lunar_month']:02d}"
    assert exp.lunar_date.endswith(f"{got['lunar_day']:02d}")


def test_leap_month_flag(table):
    got = _lookup(table, 2025, 7, 25)
    assert got["leap"] is True and got["lunar_month"] == 6 and got["lunar_day"] == 1
    r = saju.get_four_pillars(2025, 7, 25, 12, 0)
    assert r.lunar_date == "2025-06-01"
    assert got["pillars"]["day"] == r.pillars["day"]


def test_solar_term_transition_on_ipchun_day(table):
    # 1992-02-04은 입춘(21:49경)으로 연주·월주가 바뀌는 날
    i = (date(1992, 2, 4) - table["start_date"]).days
    tr = table["transitions_map"][i]
    assert 0 < tr["minute"] < 1440
    before = _lookup(table, 1992, 2, 4, 12, 0)
    after = _lookup(table, 1992, 2, 4, 23, 0)
    assert before["pillars"]["year"] == "辛未" and before["pillars"]["month"] == "辛丑"
    assert after["pillars"]["year"] == "壬申" and after["pillars"]["month"] == "壬寅"
    assert saju.get_four_pillars(1992, 2, 4, 23, 0).pillars["year"] == "壬申"


def test_all_dates_have_valid_lunar_values(table):
    raw = table["raw"]
    for i in range(table["days"]):
        m = raw[i * 4] & 0x7F
        d = raw[i * 4 + 1]
        assert 1 <= m <= 12, i
        assert 1 <= d <= 30, i
        assert raw[i * 4 + 2] < 60 and raw[i * 4 + 3] < 60
