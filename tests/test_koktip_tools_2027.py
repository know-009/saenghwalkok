# -*- coding: utf-8 -*-
"""생활콕 2027 도구 3종(연봉·최저시급 실수령액, 자동차세 연납, 공휴일·연차) 기준값 테스트.

- 모든 계산은 클라이언트 JS로 수행하며, 이 파일은 같은 공식을 Python으로 재현해
  2027년 확정 상수(최저임금 10,700원·국민연금 10%·건강보험 7.19%·장기요양 0.9994%,
  지방세법 자동차세율·연납 이자율 5%, 우주항공청 2027년 월력요항)와 기준값을 고정한다.
- 빌드 산출물에 기본 결과·안내·출처·등록(site.json·도구 허브·홈·사이트맵·llms.txt)이
  반영되고 '준비 중' 문구가 사라졌는지 확인한다.
"""
import json
import math
import shutil
from datetime import date, timedelta
from pathlib import Path

import pytest

import build as site_build
import tool_pages

REPO = Path(__file__).resolve().parents[1]
SITE = json.loads((REPO / "data" / "site.json").read_text(encoding="utf-8"))
CONSTANTS = {c["key"]: c for c in json.loads((REPO / "data" / "yearly_constants.json").read_text(encoding="utf-8"))}


@pytest.fixture()
def site_root(tmp_path):
    root = tmp_path / "site"
    for name in ("content", "data", "templates", "assets"):
        shutil.copytree(REPO / name, root / name)
    (root / "data" / "db.json").write_text(
        json.dumps({"schema": 1, "engine_version": "", "global_hash": "", "pages": {}}), encoding="utf-8"
    )
    return root


# ── 확정 상수 ─────────────────────────────────────────────────
def test_confirmed_constants_used_by_tools():
    assert CONSTANTS["minimum_wage_hourly_2027"]["value"] == 10700
    assert CONSTANTS["minimum_wage_monthly_2027"]["value"] == 10700 * 209 == 2236300
    assert CONSTANTS["national_pension_rate_2027"]["value"] == 10
    assert CONSTANTS["health_insurance_rate_2027"]["value"] == 7.19
    assert CONSTANTS["long_term_care_rate_2027"]["value"] == 0.9994
    assert CONSTANTS["car_tax_annual_discount_rate_2027"]["value"] == 5
    assert CONSTANTS["employment_insurance_rate_2027"]["confirmed"] == "unconfirmed"


# ── 연봉·최저시급 실수령액 ────────────────────────────────────
def _floor10(n):
    return math.floor(n / 10) * 10


_TAX_BRACKETS = [
    (14000000, 0.06, 0), (50000000, 0.15, 1260000), (88000000, 0.24, 5760000),
    (150000000, 0.35, 15440000), (300000000, 0.38, 19940000), (500000000, 0.40, 25940000),
    (1000000000, 0.42, 35940000), (math.inf, 0.45, 65940000),
]


def _earned_deduction(s):
    if s <= 5000000:
        return s * 0.7
    if s <= 15000000:
        return 3500000 + (s - 5000000) * 0.4
    if s <= 45000000:
        return 7500000 + (s - 15000000) * 0.15
    if s <= 100000000:
        return 12000000 + (s - 45000000) * 0.05
    return min(20000000, 14750000 + (s - 100000000) * 0.02)


def _special_deduction(s, family):
    c = min(s, 120000000)
    if family <= 1:
        if c <= 30000000:
            return 3100000 + c * 0.04
        if c <= 45000000:
            return 3100000 + c * 0.04 - (c - 30000000) * 0.05
        if c <= 70000000:
            return 3100000 + c * 0.015
        return 3100000 + c * 0.005
    if family == 2:
        if c <= 30000000:
            return 3600000 + c * 0.04
        if c <= 45000000:
            return 3600000 + c * 0.04 - (c - 30000000) * 0.05
        if c <= 70000000:
            return 3600000 + c * 0.02
        return 3600000 + c * 0.01
    if c <= 30000000:
        return 5000000 + c * 0.07
    if c <= 45000000:
        return 5000000 + c * 0.07 - (c - 30000000) * 0.05
    if c <= 70000000:
        return 5000000 + c * 0.05
    return 5000000 + c * 0.03


def _income_tax(tax_base):
    if tax_base <= 0:
        return 0.0
    for up, rate, cut in _TAX_BRACKETS:
        if tax_base <= up:
            return max(0.0, tax_base * rate - cut)
    return 0.0


def _salary(monthly, nontaxable=200000, family=1, children=0):
    taxable = max(0, monthly - nontaxable)
    pension = _floor10(min(max(taxable, 410000), 6590000) * 0.05)
    health = _floor10(taxable * 0.03595)
    ltc = _floor10(health * 0.1390)
    employ = _floor10(taxable * 0.009)
    s = taxable * 12
    tax_base = max(0, s - _earned_deduction(s) - family * 1500000 - pension * 12 - _special_deduction(s, family))
    computed = _income_tax(tax_base)
    raw_credit = computed * 0.55 if computed <= 1300000 else 1300000 * 0.55 + (computed - 1300000) * 0.3
    limit = 740000 if s <= 33000000 else (660000 if s <= 70000000 else (500000 if s <= 120000000 else 200000))
    decided = max(0, computed - min(raw_credit, limit))
    child = 0 if children <= 0 else (20830 if children == 1 else (45830 if children == 2 else 45830 + (children - 2) * 33330))
    income_tax = max(0, math.floor(decided / 12) - child)
    local_tax = math.floor(income_tax * 0.1)
    total = pension + health + ltc + employ + income_tax + local_tax
    net = monthly - total
    return {
        "taxable": taxable, "pension": pension, "health": health, "ltc": ltc, "employ": employ,
        "income_tax": income_tax, "local_tax": local_tax, "total": total, "net": net, "net_annual": net * 12,
    }


def test_salary_default_annual_and_minimum_wage_hourly():
    # 기본값: 연봉 40,000,000원 → 월 급여 3,333,333원, 비과세 200,000원, 부양가족 1명
    r = _salary(round(40000000 / 12), 200000, 1, 0)
    assert (r["pension"], r["health"], r["ltc"], r["employ"]) == (156660, 112640, 15650, 28190)
    assert (r["income_tax"], r["local_tax"]) == (78825, 7882)
    assert r["total"] == 399847
    assert r["net"] == 2933486 and r["net_annual"] == 35201832

    # 시급 모드: 2027년 최저임금 10,700원 · 주 40시간 → 월 환산 시간 209시간 → 2,236,300원
    monthly_hours = round((40 + min(8, 40 / 40 * 8)) * 365 / 7 / 12)
    assert monthly_hours == 209
    monthly = 10700 * monthly_hours
    assert monthly == 2236300
    m = _salary(monthly, 200000, 1, 0)
    assert (m["pension"], m["health"], m["ltc"], m["employ"]) == (101810, 73200, 10170, 18320)
    assert (m["income_tax"], m["local_tax"]) == (19622, 1962)
    assert m["net"] == 2011216

    # 부양가족이 늘면 소득세가 줄고, 자녀 세액공제(1명 20,830원)가 반영된다.
    f2 = _salary(round(40000000 / 12), 200000, 2, 0)
    assert f2["income_tax"] < r["income_tax"]
    c1 = _salary(round(40000000 / 12), 200000, 2, 1)
    assert c1["income_tax"] == max(0, f2["income_tax"] - 20830)
    # 비과세 식대가 없으면 과세 급여가 늘어 공제가 커진다.
    zero = _salary(round(40000000 / 12), 0, 1, 0)
    assert zero["taxable"] == 3333333 and zero["pension"] > r["pension"]
    # 국민연금 기준소득월액 상한(6,590,000원) 적용
    high = _salary(20000000, 0, 1, 0)
    assert high["pension"] == _floor10(6590000 * 0.05) == 329500


# ── 자동차세 연납 ─────────────────────────────────────────────
def _car_tax(ctype="ice", cc=2000, age=5):
    if ctype == "ev":
        before = 100000
        after = 100000
        edu = 30000
        rate = 0
    else:
        rate = 80 if cc <= 1000 else (140 if cc <= 1600 else 200)
        before = cc * rate
        n = min(max(age, 0), 12)
        rate = 0 if n < 3 else 0.05 * (n - 2)
        after = before - round(before * rate)
        edu = round(after * 0.3)
    total = after + edu
    periods = {}
    for key, days, denom, half in (("jan", 334, 365, False), ("mar", 275, 365, False),
                                   ("jun", 184, 365, True), ("sep", 92, 184, True)):
        target = total / 2 if half else total
        disc = _floor10(target * days / denom * 0.05)
        periods[key] = {"discount": disc, "payment": total - disc}
    return {"before": before, "discount": before - after, "after": after, "edu": edu, "total": total, "periods": periods}


def test_car_tax_reference_values():
    # 기본값: 2,000cc(cc당 200원) · 차령 5년(15% 경감) → 자동차세 340,000원 + 지방교육세 30% 102,000원 = 442,000원
    d = _car_tax("ice", 2000, 5)
    assert (d["before"], d["discount"], d["after"], d["edu"], d["total"]) == (400000, 60000, 340000, 102000, 442000)
    assert d["periods"]["jan"] == {"discount": 20220, "payment": 421780}
    assert d["periods"]["mar"] == {"discount": 16650, "payment": 425350}
    assert d["periods"]["jun"] == {"discount": 5570, "payment": 436430}
    assert d["periods"]["sep"] == {"discount": 5520, "payment": 436480}
    # 배기량 구간 경계: 1,000cc 80원 / 1,600cc 140원 / 1,600cc 초과 200원
    assert _car_tax("ice", 1000, 2)["before"] == 80000
    assert _car_tax("ice", 1001, 2)["before"] == 1001 * 140
    assert _car_tax("ice", 1600, 2)["before"] == 1600 * 140
    assert _car_tax("ice", 1601, 2)["before"] == 1601 * 200
    # 차령 경감: 2년 이하 없음, 3년 5%, 12년 이상 50%
    assert _car_tax("ice", 2000, 2)["after"] == 400000
    assert _car_tax("ice", 2000, 3)["after"] == 380000
    assert _car_tax("ice", 2000, 12)["after"] == 200000
    # 전기자동차: 100,000원 정액 + 지방교육세 30,000원 = 130,000원(차령 경감 없음)
    ev = _car_tax("ev", 0, 15)
    assert (ev["before"], ev["after"], ev["edu"], ev["total"]) == (100000, 100000, 30000, 130000)
    assert ev["periods"]["jan"] == {"discount": 5940, "payment": 124060}


# ── 2027 공휴일·연차 ─────────────────────────────────────────
def test_holiday_2027_official_counts():
    a = tool_pages._holiday_analysis_2027()
    assert a["days"] == 365
    assert a["holidays"] == 24
    assert a["substitutes"] == 7
    assert a["weekday_holidays"] == 15
    assert a["sunday_holidays"] == 4
    assert a["weekend"] == 104
    assert a["off_days"] == 119  # 주 5일제 기준 총 휴일(공식 발표 119일)
    assert len(a["long_runs"]) == 10  # 3일 이상 연휴 10번
    # 가장 긴 연휴는 설 연휴 2월 6일~9일 4일
    longest = max(a["long_runs"], key=lambda r: r[2])
    assert longest[2] == 4
    start = (a["base"] + timedelta(days=longest[0])).isoformat()
    end = (a["base"] + timedelta(days=longest[1])).isoformat()
    assert (start, end) == ("2027-02-06", "2027-02-09")


def test_golden_leave_recommendations_2027():
    one = tool_pages.golden_leaves_2027(1)
    assert (one[0]["start"], one[0]["end"], one[0]["length"]) == ("2027-09-11", "2027-09-16", 6)
    assert one[0]["leaves"] == ["2027-09-13"]
    assert any(g["start"] == "2027-05-01" and g["end"] == "2027-05-05" and g["leaves"] == ["2027-05-04"] for g in one)

    two = tool_pages.golden_leaves_2027(2)
    assert (two[0]["start"], two[0]["end"], two[0]["length"]) == ("2027-09-11", "2027-09-19", 9)
    assert two[0]["leaves"] == ["2027-09-13", "2027-09-17"]

    three = tool_pages.golden_leaves_2027(3)
    assert (three[0]["start"], three[0]["end"], three[0]["length"]) == ("2027-09-10", "2027-09-19", 10)
    assert three[0]["leaves"] == ["2027-09-10", "2027-09-13", "2027-09-17"]
    assert any(g["start"] == "2027-02-06" and g["end"] == "2027-02-14" and g["length"] == 9 for g in three)
    assert any(g["start"] == "2027-05-01" and g["end"] == "2027-05-09" and g["length"] == 9 for g in three)
    # 연차 일수만큼 평일이 빠지므로 연차 일수 = 창 안의 평일 수
    for k, items in ((1, one), (2, two), (3, three)):
        for g in items[:5]:
            assert len(g["leaves"]) == k


# ── 등록·빌드 산출물 ─────────────────────────────────────────
def test_site_tools_registry_has_no_waiting_tools():
    tools = {t["slug"]: t for t in SITE["tools"]}
    for slug, href in (
        ("salary", "/tools/salary-calc/"),
        ("cartax", "/tools/car-tax-calc/"),
        ("holiday", "/tools/holiday-calc/"),
    ):
        assert tools[slug]["href"] == href
        assert tools[slug]["status"] == "무료 도구"
        assert len(tools[slug]["desc"]) >= 20
    assert "준비 중" not in json.dumps(SITE, ensure_ascii=False)
    assert all(t.get("href") for t in SITE["tools"])


def test_tool_pages_js_uses_confirmed_constants_and_no_fetch():
    pages = {p["slug"]: p for p in tool_pages.get_tool_pages()}
    assert set(pages) >= {"tools/salary-calc", "tools/car-tax-calc", "tools/holiday-calc"}
    sal = pages["tools/salary-calc"]
    car = pages["tools/car-tax-calc"]
    hol = pages["tools/holiday-calc"]
    for needle in ("pensionRate: 0.05", "healthRate: 0.03595", "ltcOfHealth: 0.1390",
                   "employRate: 0.009", "minWage: 10700", "minWageMonthly: 2236300",
                   "childTaxCredit", "earnedTaxCredit"):
        assert needle in sal["extra"], f"실수령액 JS 누락: {needle}"
    for needle in ("max: 1000, rate: 80", "max: 1600, rate: 140", "rate: 200",
                   "EV_BASE = 100000", "EDU_RATE = 0.3", "days: 334, denom: 365",
                   "days: 275, denom: 365", "days: 184, denom: 365", "days: 92, denom: 184"):
        assert needle in car["extra"], f"자동차세 JS 누락: {needle}"
    for needle in ('"date":"2027-02-09","name":"대체공휴일(설날)"', "goldenFor", "renderMonths",
                   "offDays: weekend + weekdayHolidays"):
        assert needle in hol["extra"], f"공휴일 JS 누락: {needle}"
    assert "__HOLIDAYS__" not in hol["extra"]
    for p in (sal, car, hol):
        stripped = p["extra"].replace("fetch('/data/saju_table.json')", "")
        assert "fetch(" not in stripped and "XMLHttpRequest" not in stripped and "sendBeacon" not in stripped


def test_built_new_tool_pages_and_links(site_root):
    site_build.build(site_root)
    out = site_root / "public"

    sal = (out / "tools/salary-calc/index.html").read_text(encoding="utf-8")
    for needle in ("2,933,486원", "실수령액 계산 기준 (2027년)", "salary-rows", "국민연금 (근로자 5%)",
                   "건강보험 (근로자 3.595%)", "장기요양보험", "고용보험 (실업급여 0.9%)",
                   "2027년 최저임금 10,700원", "tool-panel", "aria-live=\"polite\"",
                   "입력값은 서버로 전송·저장되지 않습니다", "https://www.nps.or.kr",
                   "https://www.nhis.or.kr", "https://www.nts.go.kr"):
        assert needle in sal, f"실수령액 페이지 누락: {needle}"

    car = (out / "tools/car-tax-calc/index.html").read_text(encoding="utf-8")
    for needle in ("421,780원", "자동차세 연납 계산 기준", "cartax-rows", "cartax-compare",
                   "지방세법 제127조", "지방세법 제128조", "지방교육세", "334/365", "275/365",
                   "입력값은 서버로 전송·저장되지 않습니다", "https://www.wetax.go.kr", "ctype-ev"):
        assert needle in car, f"자동차세 페이지 누락: {needle}"

    hol = (out / "tools/holiday-calc/index.html").read_text(encoding="utf-8")
    for needle in ("119일", "2027년 공휴일·연차 계산 기준", "holiday-rows", "holiday-golden",
                   "holiday-months", "2027년도 월력요항", "대체공휴일", "황금연휴",
                   "입력값은 서버로 전송·저장되지 않습니다", "156768474", "leave-days"):
        assert needle in hol, f"공휴일 페이지 누락: {needle}"

    hub = (out / "tools/index.html").read_text(encoding="utf-8")
    home = (out / "index.html").read_text(encoding="utf-8")
    sitemap = (out / "sitemap.xml").read_text(encoding="utf-8")
    llms = (out / "llms.txt").read_text(encoding="utf-8")
    for href in ("/tools/salary-calc/", "/tools/car-tax-calc/", "/tools/holiday-calc/"):
        assert f'href="{href}"' in hub and f'href="{href}"' in home
        assert f"https://koktip.com{href}" in sitemap
        assert f"https://koktip.com{href}" in llms
    # '준비 중' 문구가 홈·도구 허브에서 완전히 사라졌다.
    assert "준비 중" not in hub and "제공 예정 도구" not in hub
    assert "준비 중" not in home
    assert '"@type":"WebApplication"' in sal and '"@type":"WebApplication"' in car and '"@type":"WebApplication"' in hol
