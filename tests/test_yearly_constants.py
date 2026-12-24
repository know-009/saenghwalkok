# -*- coding: utf-8 -*-
"""yearly_constants.json 스키마·확인값 검증."""
import re

import pytest

import validate_post

REQUIRED = ("key", "year", "value", "confirmed", "source_org")
ALLOWED_CONFIRMED = {"confirmed", "scheduled", "unconfirmed"}


@pytest.fixture(scope="module")
def constants():
    return validate_post.load_constants()


def test_schema_and_required_fields(constants):
    assert len(constants) >= 10
    keys = [c["key"] for c in constants]
    assert len(keys) == len(set(keys)), "key 중복"
    for c in constants:
        for f in REQUIRED:
            assert f in c, f"{c.get('key')}: 필수 필드 {f} 누락"
        assert c["confirmed"] in ALLOWED_CONFIRMED
        assert c["year"] == 2027
        assert isinstance(c["source_org"], str) and c["source_org"].strip()
        assert c.get("source_url", "").startswith("https://")
        assert isinstance(c.get("keywords"), list) and c["keywords"]
        # 확정 항목은 숫자, 미확정 항목은 '확인 필요'(숫자 지어내기 금지)
        if c["confirmed"] == "unconfirmed":
            assert c["value"] == "확인 필요", f"{c['key']}: 미확정인데 숫자가 있음"
        if c["confirmed"] == "confirmed":
            assert isinstance(c["value"], (int, float)) and not isinstance(c["value"], bool)


def test_minimum_wage_2027_confirmed(constants):
    by_key = {c["key"]: c for c in constants}
    h = by_key["minimum_wage_hourly_2027"]
    assert h["confirmed"] == "confirmed"
    assert h["value"] == 10700
    assert h["unit"] == "원"
    assert h["source_org"] == "고용노동부"
    assert "2026-60" in h["notes"]
    assert h["effective_from"] == "2027-01-01"
    # 이전 연도(2026) 최저임금은 10,320원 — 현재 값과 달라야 함
    assert h["previous"]["year"] == 2026 and h["previous"]["value"] == 10320 != h["value"]

    m = by_key["minimum_wage_monthly_2027"]
    assert m["confirmed"] == "confirmed"
    assert m["value"] == 2236300
    assert m["value"] == 10700 * 209


def test_unconfirmed_core_constants_present(constants):
    by_key = {c["key"]: c for c in constants}
    for k in (
        "median_income_2027", "earned_income_tax_credit_2027", "child_tax_credit_2027",
        "employment_insurance_rate_2027", "housing_subscription_2027", "housing_finance_program_2027",
    ):
        assert k in by_key, f"누락: {k}"
        assert by_key[k]["confirmed"] == "unconfirmed", f"{k}는 2027년 확정 전이므로 unconfirmed여야 함"


def test_confirmed_2027_insurance_and_tax_constants(constants):
    by_key = {c["key"]: c for c in constants}
    assert by_key["national_pension_rate_2027"]["confirmed"] == "confirmed"
    assert by_key["national_pension_rate_2027"]["value"] == 10
    assert by_key["health_insurance_rate_2027"]["confirmed"] == "confirmed"
    assert by_key["health_insurance_rate_2027"]["value"] == 7.19
    assert by_key["long_term_care_rate_2027"]["confirmed"] == "confirmed"
    assert by_key["long_term_care_rate_2027"]["value"] == 0.9994
    assert by_key["car_tax_annual_discount_rate_2027"]["confirmed"] == "confirmed"
    assert by_key["car_tax_annual_discount_rate_2027"]["value"] == 5
    assert by_key["income_tax_lowest_bracket_2027"]["confirmed"] == "confirmed"
    assert by_key["income_tax_lowest_bracket_2027"]["value"] == 14000000
    for k in (
        "national_pension_rate_2027", "health_insurance_rate_2027", "long_term_care_rate_2027",
        "car_tax_annual_discount_rate_2027", "income_tax_lowest_bracket_2027",
    ):
        assert by_key[k]["retrieved_at"].startswith("2026-12-25")
        assert by_key[k]["source_url"].startswith("https://")
        assert by_key[k]["notes"]


def test_no_2026_value_disguised_as_2027(constants):
    for c in constants:
        if c["confirmed"] == "confirmed" and c.get("previous"):
            assert c["value"] != c["previous"]["value"], f"{c['key']}: 이전 연도 값과 동일"
    # 2025년 최저임금(10,030원) 같은 옛 값이 2027 확정값으로 들어오지 않았는지
    h = next(c for c in constants if c["key"] == "minimum_wage_hourly_2027")
    assert h["value"] not in (10030, 10320, 9860)
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", h["effective_from"])
