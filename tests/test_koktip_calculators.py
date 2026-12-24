# -*- coding: utf-8 -*-
"""생활콕 무료 계산기 3종(퇴직금·주휴수당·부동산 중개보수) 기준값 테스트.

- 모든 계산은 클라이언트 JS로 수행하며, 이 파일은 같은 공식을 Python으로 재현해
  기준값(고용노동부 예제·공인중개사법 시행규칙 요율표·2027년 최저임금)을 고정한다.
- 빌드 산출물에 기본 결과·안내·출처·등록(site.json·도구 허브·홈·사이트맵·llms.txt)이
  반영되는지 확인한다.
"""
import calendar
import json
import math
import shutil
from datetime import date
from pathlib import Path

import pytest

import build as site_build
import tool_pages

REPO = Path(__file__).resolve().parents[1]
SITE = json.loads((REPO / "data" / "site.json").read_text(encoding="utf-8"))
MIN_WAGE_2027 = 10700


@pytest.fixture()
def site_root(tmp_path):
    root = tmp_path / "site"
    for name in ("content", "data", "templates", "assets"):
        shutil.copytree(REPO / name, root / name)
    (root / "data" / "db.json").write_text(
        json.dumps({"schema": 1, "engine_version": "", "global_hash": "", "pages": {}}), encoding="utf-8"
    )
    return root


# ── 퇴직금 기준값 ─────────────────────────────────────────────
def _minus_months(y: int, m: int, d: int, k: int) -> date:
    m -= k
    while m <= 0:
        m += 12
        y -= 1
    return date(y, m, min(d, calendar.monthrange(y, m)[1]))


def _severance(join: date, leave: date, pay3m: float, bonus_year: float = 0,
               leave_pay_year: float = 0, ordinary_daily: float = 0) -> dict:
    days = (leave - join).days
    if days < 365:
        return {"days": days, "eligible": False, "severance": 0, "avg_daily": 0, "period_days": 0}
    start = _minus_months(leave.year, leave.month, leave.day, 3)
    period_days = (leave - start).days
    wage_total = pay3m + bonus_year * 3 / 12 + leave_pay_year * 3 / 12
    avg_daily = wage_total / period_days
    applied = ordinary_daily if ordinary_daily > avg_daily else avg_daily
    return {
        "days": days,
        "eligible": True,
        "period_days": period_days,
        "wage_total": wage_total,
        "avg_daily": avg_daily,
        "applied": applied,
        "severance": round(applied * 30 * (days / 365)),
    }


def test_severance_official_moel_example():
    """고용노동부 퇴직금 계산기 예제: 2014-10-02 ~ 2017-09-16, 3개월 임금 7,080,000원,
    연간 상여금 4,000,000원, 연차수당 300,000원 → 3개월 92일, 1일 평균임금 88,641.30원."""
    r = _severance(date(2014, 10, 2), date(2017, 9, 16), 7_080_000, 4_000_000, 300_000)
    assert r["days"] == 1080
    assert r["period_days"] == 92
    assert r["wage_total"] == 7_080_000 + 1_000_000 + 75_000
    assert round(r["avg_daily"], 2) == 88641.30
    assert r["severance"] == round(88641.30434782609 * 30 * 1080 / 365)


def test_severance_default_and_ordinary_wage_and_under_one_year():
    # 기본값: 2020-01-01 ~ 2027-01-01(2,557일), 3개월 9,000,000 + 상여금 4,000,000·연차 1,200,000의 3/12
    r = _severance(date(2020, 1, 1), date(2027, 1, 1), 9_000_000, 4_000_000, 1_200_000)
    assert r["days"] == 2557
    assert r["period_days"] == 92
    assert r["wage_total"] == 10_300_000
    assert round(r["avg_daily"], 2) == 111956.52
    assert r["severance"] == 23529273
    # 1일 통상임금(150,000원)이 평균임금보다 크면 통상임금 적용
    r2 = _severance(date(2020, 1, 1), date(2027, 1, 1), 9_000_000, 4_000_000, 1_200_000, 150_000)
    assert r2["applied"] == 150_000
    assert r2["severance"] == 31524658
    # 1년 미만 → 지급 대상 아님
    short = _severance(date(2020, 1, 1), date(2020, 6, 1), 9_000_000)
    assert short["days"] == 152 and short["eligible"] is False and short["severance"] == 0


# ── 주휴수당 기준값 ───────────────────────────────────────────
def _weekly(wage: float, hours: float, attended: bool = True) -> dict:
    eligible = hours >= 15 and attended
    holiday_hours = min(8.0, hours / 40 * 8) if eligible else 0.0
    weekly = round(holiday_hours * wage)
    return {
        "eligible": eligible,
        "holiday_hours": holiday_hours,
        "weekly": weekly,
        "weekly_work": round(hours * wage),
        "weekly_total": round(hours * wage) + weekly,
        "monthly": round(weekly * 365 / 12 / 7),
        "below_min_wage": wage < MIN_WAGE_2027,
    }


def test_weekly_allowance_reference_values():
    assert MIN_WAGE_2027 == 10700
    # 2027년 최저임금 · 주 40시간 · 개근 → 주휴 8시간, 85,600원
    base = _weekly(10700, 40)
    assert base["holiday_hours"] == 8 and base["weekly"] == 85600
    assert base["weekly_total"] == 428000 + 85600 == 513600
    assert base["monthly"] == 371952
    assert base["below_min_wage"] is False
    # 단시간: 주 20시간 → 4시간, 42,800원 (주 40시간 비례)
    part = _weekly(10700, 20)
    assert part["holiday_hours"] == 4 and part["weekly"] == 42800 and part["monthly"] == 185976
    # 주 15시간 미만 → 대상 아님
    assert _weekly(10700, 14)["eligible"] is False and _weekly(10700, 14)["weekly"] == 0
    # 결근 → 0원
    assert _weekly(10700, 40, attended=False)["weekly"] == 0
    # 주 40시간 초과해도 주휴시간은 최대 8시간
    assert _weekly(10700, 68)["holiday_hours"] == 8 and _weekly(10700, 68)["weekly"] == 85600
    # 최저임금 미만 시급은 경고
    assert _weekly(9000, 40)["below_min_wage"] is True


# ── 부동산 중개보수 기준값 ────────────────────────────────────
SALE_RATES = [
    (50_000_000, 0.6, 250_000),
    (200_000_000, 0.5, 800_000),
    (900_000_000, 0.4, None),
    (1_200_000_000, 0.5, None),
    (1_500_000_000, 0.6, None),
    (math.inf, 0.7, None),
]
LEASE_RATES = [
    (50_000_000, 0.5, 200_000),
    (100_000_000, 0.4, 300_000),
    (600_000_000, 0.3, None),
    (1_200_000_000, 0.4, None),
    (1_500_000_000, 0.5, None),
    (math.inf, 0.6, None),
]


def _broker(deal: str, amount: float = 0, deposit: float = 0, rent: float = 0) -> dict:
    if deal == "monthly":
        amount = deposit + rent * 100
        if amount < 50_000_000:
            amount = deposit + rent * 70
    table = SALE_RATES if deal == "sale" else LEASE_RATES
    rate = cap = None
    for limit, r, c in table:
        if amount < limit:
            rate, cap = r, c
            break
    fee = round(amount * rate / 100)
    capped = cap is not None and fee > cap
    if capped:
        fee = cap
    vat = round(fee * 0.1)
    return {"amount": amount, "rate": rate, "cap": cap, "capped": capped, "fee": fee, "vat": vat, "total": fee + vat}


def test_broker_fee_reference_values():
    # 기본값: 매매 8억 → 0.4% = 3,200,000원 + VAT 320,000원 = 3,520,000원
    d = _broker("sale", 800_000_000)
    assert (d["rate"], d["fee"], d["vat"], d["total"]) == (0.4, 3_200_000, 320_000, 3_520_000)
    # 매매 4,900만 원 → 0.6%는 294,000원이지만 한도액 25만 원
    cap = _broker("sale", 49_000_000)
    assert cap["capped"] is True and cap["fee"] == 250_000 and cap["total"] == 275_000
    # 매매 5천만 원 이상 2억 원 미만 → 0.5%, 한도 80만 원 (1.8억 원: 90만 원 → 한도 80만 원)
    assert _broker("sale", 180_000_000)["fee"] == 800_000
    # 매매 구간 경계: 2억(0.4%), 9억(0.5%), 12억(0.6%), 15억(0.7%)
    assert _broker("sale", 200_000_000)["rate"] == 0.4
    assert _broker("sale", 900_000_000)["rate"] == 0.5
    assert _broker("sale", 1_200_000_000)["rate"] == 0.6
    assert _broker("sale", 1_500_000_000)["rate"] == 0.7
    assert _broker("sale", 1_500_000_000)["total"] == 10_500_000 + 1_050_000
    # 임대차(전세) 5억 → 0.3% = 1,500,000원 + VAT 150,000원
    lease = _broker("lease", 500_000_000)
    assert (lease["rate"], lease["fee"], lease["total"]) == (0.3, 1_500_000, 1_650_000)
    # 임대차 9천만 원 → 0.4% 360,000원이지만 한도액 30만 원
    lcap = _broker("lease", 90_000_000)
    assert lcap["capped"] is True and lcap["fee"] == 300_000 and lcap["total"] == 330_000
    # 임대차 구간 경계: 1억(0.3%), 6억(0.4%), 12억(0.5%), 15억(0.6%)
    assert _broker("lease", 100_000_000)["rate"] == 0.3
    assert _broker("lease", 600_000_000)["rate"] == 0.4
    assert _broker("lease", 1_200_000_000)["rate"] == 0.5
    assert _broker("lease", 1_500_000_000)["rate"] == 0.6
    # 월세: 보증금 1,000만 원 + 월세 40만 원 × 100 = 5,000만 원 → 임대차 0.4%, 200,000원 + VAT 20,000원
    m1 = _broker("monthly", deposit=10_000_000, rent=400_000)
    assert m1["amount"] == 50_000_000 and m1["rate"] == 0.4 and m1["total"] == 220_000
    # 월세: 보증금 500만 원 + 월세 30만 원 × 100 = 3,500만 원(5천만 원 미만) → ×70 재산정 2,600만 원 → 0.5%
    m2 = _broker("monthly", deposit=5_000_000, rent=300_000)
    assert m2["amount"] == 26_000_000 and m2["rate"] == 0.5
    assert m2["fee"] == 130_000 and m2["total"] == 143_000


# ── 등록·빌드 산출물 ─────────────────────────────────────────
def test_site_tools_registry_has_new_calculators():
    tools = {t["slug"]: t for t in SITE["tools"]}
    for slug, href in (
        ("severance-calc", "/tools/severance-calc/"),
        ("weekly-allowance", "/tools/weekly-allowance/"),
        ("broker-fee-calc", "/tools/broker-fee-calc/"),
    ):
        assert slug in tools, f"site.json 도구 누락: {slug}"
        assert tools[slug]["href"] == href and tools[slug]["status"] == "무료 도구"
        assert len(tools[slug]["desc"]) >= 20
    # 기존 도구는 그대로 유지하고, 준비 중이던 도구 3종은 무료 도구로 연결된다.
    assert tools["deposit-calc"]["href"] == "/tools/deposit-calc/"
    assert tools["saju"]["href"] == "/fortune/saju/"
    for slug, href in (
        ("salary", "/tools/salary-calc/"),
        ("cartax", "/tools/car-tax-calc/"),
        ("holiday", "/tools/holiday-calc/"),
    ):
        assert tools[slug]["href"] == href and tools[slug]["status"] == "무료 도구"
    assert all(t.get("href") for t in SITE["tools"]), "준비 중 도구가 남아 있으면 안 됩니다"


def test_tool_pages_js_uses_confirmed_constants():
    pages = {p["slug"]: p for p in tool_pages.get_tool_pages()}
    assert set(pages) >= {
        "tools/deposit-calc", "tools/severance-calc", "tools/weekly-allowance", "tools/broker-fee-calc",
        "fortune/daily", "fortune/saju", "fortune/dream",
    }
    weekly = pages["tools/weekly-allowance"]
    sev = pages["tools/severance-calc"]
    broker = pages["tools/broker-fee-calc"]
    assert f"MIN_WAGE_2027 = {MIN_WAGE_2027}" in weekly["extra"]
    assert 'value="10700"' in weekly["fields"]
    # 새 계산기 스크립트는 데이터를 불러오지 않고(서버 전송 0) 브라우저에서만 계산한다.
    # (_COMMON_JS의 사주 기준표 로더는 공통 유틸에 포함되어 있으므로 제외하고 확인)
    for p in (sev, weekly, broker):
        stripped = p["extra"].replace("fetch('/data/saju_table.json')", "")
        assert "fetch(" not in stripped and "XMLHttpRequest" not in stripped and "sendBeacon" not in stripped
    assert "ordinary > avgDaily ? ordinary : avgDaily" in sev["extra"]
    assert "bonus * 3 / 12" in sev["extra"] and "leavePay * 3 / 12" in sev["extra"]
    for needle in ("max: 50000000, rate: 0.6, cap: 250000", "max: 900000000, rate: 0.4", "rate: 0.7",
                   "max: 100000000, rate: 0.4, cap: 300000", "rate: 0.3", "rate: 0.6", "rent * 70"):
        assert needle in broker["extra"], f"중개보수 JS 누락: {needle}"


def test_built_calculator_pages_and_links(site_root):
    site_build.build(site_root)
    out = site_root / "public"

    sev = (out / "tools/severance-calc/index.html").read_text(encoding="utf-8")
    for needle in ("23,529,273원", "퇴직금 계산 기준", "severance-rows", "근로자퇴직급여 보장법 제8조",
                   "1일 평균임금", "상여금 가산액 (×3/12)", "https://www.moel.go.kr/retirementpayCal.do",
                   "입력값은 서버로 전송·저장되지 않습니다", "tool-panel", "step=\"10000\""):
        assert needle in sev, f"퇴직금 페이지 누락: {needle}"

    wk = (out / "tools/weekly-allowance/index.html").read_text(encoding="utf-8")
    for needle in ("85,600원", "주휴수당 계산 기준", "weekly-rows", "2027년 최저임금 10,700원",
                   "근로기준법 제55조", "주휴시간", "입력값은 서버로 전송·저장되지 않습니다",
                   "attendance-present", "admRulInfoP.do?admRulSeq=2100000283564"):
        assert needle in wk, f"주휴수당 페이지 누락: {needle}"

    br = (out / "tools/broker-fee-calc/index.html").read_text(encoding="utf-8")
    for needle in ("3,520,000원", "부동산 중개보수 계산 기준", "broker-rows", "공인중개사법 시행규칙 제20조",
                   "주택 매매·교환 상한요율", "주택 임대차 등 상한요율", "한도액", "부가가치세",
                   "입력값은 서버로 전송·저장되지 않습니다", "deal-monthly"):
        assert needle in br, f"중개보수 페이지 누락: {needle}"

    hub = (out / "tools/index.html").read_text(encoding="utf-8")
    home = (out / "index.html").read_text(encoding="utf-8")
    sitemap = (out / "sitemap.xml").read_text(encoding="utf-8")
    llms = (out / "llms.txt").read_text(encoding="utf-8")
    for href in ("/tools/severance-calc/", "/tools/weekly-allowance/", "/tools/broker-fee-calc/"):
        assert f'href="{href}"' in hub and f'href="{href}"' in home
        assert f"https://koktip.com{href}" in sitemap
        assert f"https://koktip.com{href}" in llms
    # 새 도구 6종 모두 '지금 쓸 수 있는 도구'로 등록되고, 준비 중 도구는 없다.
    assert "지금 쓸 수 있는 도구" in hub
    assert "제공 예정 도구" not in hub and "준비 중" not in hub
    assert "준비 중" not in home
    assert '"@type":"WebApplication"' in sev
