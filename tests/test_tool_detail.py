# -*- coding: utf-8 -*-
"""도구 4종 상세 풀이 고도화 테스트.

- 사주: 오행 분포·일간 10종 풀이·띠 성향과 2026~2027 흐름·삼재 3년 안내 데이터/렌더링
- 오늘의 운세: 일진 해설·12띠별 총운/일·학업/재물/대인 카드
- 꿈해몽: 24종 × 상황별 세부 해몽 4가지(길몽·주의몽·중립)+현실 조언
- 예적금 계산기: 과세 유형 3종(15.4%·9.9%·0%) 비교 계산·월평균 세후 이자·실질 연 수익률
"""
import json
import math
import shutil
from pathlib import Path

import pytest

import build as site_build
import tool_pages

REPO = Path(__file__).resolve().parents[1]
INTERP = json.loads((REPO / "data" / "fortune_interpretations.json").read_text(encoding="utf-8"))
DREAMS = json.loads((REPO / "data" / "dream_keywords.json").read_text(encoding="utf-8"))

STEMS = "甲乙丙丁戊己庚辛壬癸"
BRANCHES = "子丑寅卯辰巳午未申酉戌亥"
ELEM_ORDER = ["목", "화", "토", "금", "수"]


@pytest.fixture()
def site_root(tmp_path):
    root = tmp_path / "site"
    for name in ("content", "data", "templates", "assets"):
        shutil.copytree(REPO / name, root / name)
    (root / "data" / "db.json").write_text(
        json.dumps({"schema": 1, "engine_version": "", "global_hash": "", "pages": {}}), encoding="utf-8"
    )
    return root


# ── 데이터 완전성 ─────────────────────────────────────────────
def test_interpretation_data_is_complete():
    assert set(INTERP["elements"]) == set(ELEM_ORDER)
    for e, info in INTERP["elements"].items():
        for key in ("hanja", "color", "direction", "numbers", "trait", "advice"):
            assert info.get(key), f"{e} {key} 누락"
    assert set(INTERP["generates"]) == set(ELEM_ORDER)
    assert set(INTERP["controls"]) == set(ELEM_ORDER)
    # 상생: 목→화→토→금→수→목
    for a, b in [("목", "화"), ("화", "토"), ("토", "금"), ("금", "수"), ("수", "목")]:
        assert INTERP["generates"][a] == b
    # 상극: 목→토→수→화→금→목
    for a, b in [("목", "토"), ("토", "수"), ("수", "화"), ("화", "금"), ("금", "목")]:
        assert INTERP["controls"][a] == b

    # 일간 10종: 성격 키워드·강점·대인/일·주의
    assert set(INTERP["stems"]) == set(STEMS)
    for ch, info in INTERP["stems"].items():
        assert info["element"] in ELEM_ORDER
        assert info["polarity"] in ("양(陽)", "음(陰)")
        assert len(info["keywords"]) >= 3
        for key in ("title", "summary", "strengths", "social", "caution"):
            assert len(info[key]) >= 6, f"{ch} {key} 피상적"
    # 천간 오행 배분 2개씩
    counts = {e: sum(1 for ch in STEMS if INTERP["stems"][ch]["element"] == e) for e in ELEM_ORDER}
    assert all(v == 2 for v in counts.values())

    # 지지 12종
    assert set(INTERP["branches"]) == set(BRANCHES)
    for ch, info in INTERP["branches"].items():
        assert info["element"] in ELEM_ORDER
        assert info["hours"] and info["summary"] and len(info["keywords"]) >= 3

    # 띠 12종: 기본 성향 + 2026~2027 흐름
    zodiacs = ["쥐", "소", "호랑이", "토끼", "용", "뱀", "말", "양", "원숭이", "닭", "개", "돼지"]
    assert set(INTERP["zodiacs"]) == set(zodiacs)
    for z in zodiacs:
        info = INTERP["zodiacs"][z]
        assert len(info.get("hanja", "")) == 1, f"{z} hanja"
        for key in ("personality", "year2026", "year2027"):
            assert len(info.get(key, "")) >= 10, f"{z} {key}"
        assert len(info["keywords"]) >= 3

    # 삼재 3단계·일진 관계·띠 관계·일진 등급
    assert set(INTERP["samjae"]) == {"들삼재", "울삼재", "날삼재"}
    for st, info in INTERP["samjae"].items():
        assert info["meaning"] and info["mindset"]
    assert set(INTERP["relations"]) == {"삼합", "육합", "같은 띠", "무난", "형", "파", "해", "충"}
    assert set(INTERP["daily_levels"]) == {"2", "1", "0", "-1", "-2"}
    for k, lv in INTERP["daily_levels"].items():
        for key in ("label", "badge", "total", "study", "money", "people"):
            assert lv.get(key), f"daily_levels[{k}].{key}"
    assert set(INTERP["ganji_relations"]) == {"받침", "발산", "결집", "제어", "주도"}
    assert set(INTERP["day_stem_actions"]) == set(ELEM_ORDER)


def test_dream_keywords_expanded_with_situations_and_advice():
    assert len(DREAMS) == 24
    types = set()
    for d in DREAMS:
        assert d["keyword"] and d["category"] and d["base_meaning"]
        assert d.get("summary") and len(d["summary"]) >= 20
        assert d.get("advice") and len(d["advice"]) >= 20
        sits = d.get("situations") or []
        assert 3 <= len(sits) <= 4, f"{d['keyword']} 상황 수 {len(sits)}"
        assert len(sits) == len(d["variations"])
        for s, v in zip(sits, d["variations"]):
            assert v[:2] in s["title"] or v in s["title"]
            assert s["type"] in ("길몽", "주의몽", "중립")
            assert len(s["meaning"]) >= 30 and len(s["advice"]) >= 15
            types.add(s["type"])
    assert {"길몽", "주의몽"} <= types
    # 검색어로 상황별 해몽까지 찾을 수 있어야 한다.
    pig = next(d for d in DREAMS if d["keyword"] == "돼지")
    assert "돼지가 집에 들어오는 꿈" in [s["title"] for s in pig["situations"]]


# ── 계산 로직 기준값 ──────────────────────────────────────────
def _count_elements(pillars: list[str]) -> dict:
    counts = {e: 0 for e in ELEM_ORDER}
    for gz in pillars:
        counts[INTERP["stems"][gz[0]]["element"]] += 1
        counts[INTERP["branches"][gz[1]]["element"]] += 1
    return counts


def test_saju_element_distribution_reference():
    # 1992-09-17 12:00 예시: 壬申 己酉 丙申 甲午 (8글자)
    assert _count_elements(["壬申", "己酉", "丙申", "甲午"]) == {"목": 1, "화": 2, "토": 1, "금": 3, "수": 1}
    # 시각 모름(3기둥, 6글자): 壬申 己酉 丙申 → 목 0
    assert _count_elements(["壬申", "己酉", "丙申"]) == {"목": 0, "화": 1, "토": 1, "금": 3, "수": 1}
    # 일간 예시 丙(火) 키워드
    assert "표현력" in INTERP["stems"]["丙"]["keywords"]


def _deposit_compare(principal: float, months: int, rate: float) -> dict:
    interest = round(principal * (rate / 100) * (months / 12))
    out = {}
    for r in (15.4, 9.9, 0.0):
        tax = math.floor(interest * r / 100)
        after = interest - tax
        out[r] = {
            "interest": interest,
            "tax": tax,
            "after_tax": after,
            "total": round(principal + after),
            "monthly_avg": math.floor(after / months),
            "annual_yield_pct": round((after / principal) / (months / 12) * 100, 2),
        }
    return out


def test_deposit_calculator_three_tax_types_reference():
    cmp = _deposit_compare(10_000_000, 12, 3.5)
    assert cmp[15.4] == {"interest": 350000, "tax": 53900, "after_tax": 296100, "total": 10296100,
                         "monthly_avg": 24675, "annual_yield_pct": 2.96}
    assert cmp[9.9] == {"interest": 350000, "tax": 34650, "after_tax": 315350, "total": 10315350,
                        "monthly_avg": 26279, "annual_yield_pct": 3.15}
    assert cmp[0.0] == {"interest": 350000, "tax": 0, "after_tax": 350000, "total": 10350000,
                        "monthly_avg": 29166, "annual_yield_pct": 3.5}
    # 세금 원 미만 절사(세금우대 9.9%: 350,000 × 9.9% = 34,650)
    assert cmp[9.9]["tax"] == 34650
    # 적금(매월 50만 원 × 12개월, 3.5%) 비과세
    saving_interest = round(500000 * (3.5 / 100 / 12) * (12 * 13 / 2))
    assert saving_interest == 113750
    assert round(500000 * 12 + saving_interest) == 6113750
    # 적금 15.4%: 세금 절사 17,517 / 세후 96,233, 평균 예치 잔액 325만 원 기준 연 수익률 2.96%
    saving_tax = math.floor(113750 * 15.4 / 100)
    assert saving_tax == 17517 and 113750 - saving_tax == 96233
    avg_balance = 500000 * (12 + 1) / 2
    assert round((96233 / avg_balance) * 100, 2) == 2.96


# ── 빌드 산출물 ───────────────────────────────────────────────
def test_built_tool_pages_have_detailed_interpretations(site_root):
    site_build.build(site_root)
    out = site_root / "public"
    assert (out / "assets" / "tool-detail.css").is_file()

    saju = (out / "fortune/saju/index.html").read_text(encoding="utf-8")
    assert "/assets/tool-detail.css" in saju
    for needle in (
        "오행(五行) 분포", "elem-bars", "일간(日干) 풀이", "기본 성향",
        "2026년(병오년 · 말의 해) 흐름", "2027년(정미년 · 양의 해) 흐름",
        "삼재(三災) 안내", "들삼재", "울삼재", "날삼재",
        "큰 바다와 강의 기운", "원숭이띠", "키워드", "보완 조언",
    ):
        assert needle in saju, f"saju 누락: {needle}"
    assert "__INTERP__" not in saju

    daily = (out / "fortune/daily/index.html").read_text(encoding="utf-8")
    for needle in (
        "오늘의 일진 한눈에", "오늘의 분위기", "추천 행동", "조심할 점", "행운 요소",
        "zodiac-card", "총운", "일·학업", "재물", "대인", "생조(生助)", "발산(發散)",
    ):
        assert needle in daily, f"daily 누락: {needle}"
    assert "__INTERP__" not in daily

    dream = (out / "fortune/dream/index.html").read_text(encoding="utf-8")
    for needle in (
        "상황별 해몽", "돼지가 집에 들어오는 꿈", "현실 조언", "길몽", "주의몽", "중립",
        "dream-situation", "돼지가 도망가는 꿈",
    ):
        assert needle in dream, f"dream 누락: {needle}"

    deposit = (out / "tools/deposit-calc/index.html").read_text(encoding="utf-8")
    for needle in (
        "과세 유형 3종 비교", "월평균 세후 이자", "실질 연 수익률(세후)", "compare-table",
        "세금우대 9.9%", "비과세", "일반과세 15.4%", "세금 원 미만 절사",
    ):
        assert needle in deposit, f"deposit 누락: {needle}"


def test_tool_pages_embed_interpretation_json_without_placeholders():
    pages = {p["slug"]: p for p in tool_pages.get_tool_pages()}
    assert pages["fortune/saju"]["extra"].count("오행(五行) 분포") >= 1
    assert "__INTERP__" not in pages["fortune/saju"]["extra"]
    assert "__INTERP__" not in pages["fortune/daily"]["extra"]
    assert pages["fortune/saju"]["result_extra"].count("saju-detail") == 1
    assert pages["fortune/daily"]["result_extra"].count("daily-ganji") == 1
    assert pages["tools/deposit-calc"]["result_extra"].count("deposit-compare") == 1
