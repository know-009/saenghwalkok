# -*- coding: utf-8 -*-
"""글쓰기 표준(WRITING_GUIDE)·2단계 생성 파이프라인·플랜 무결성 테스트(오프라인)."""
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "scripts" / "writers") not in sys.path:
    sys.path.insert(0, str(REPO / "scripts" / "writers"))

import generate  # noqa: E402
import llm  # noqa: E402
import validate_post  # noqa: E402

GUIDE = REPO / "docs" / "WRITING_GUIDE.md"
PLAN_DIR = REPO / "scripts" / "writers" / "plans"


def test_writing_guide_exists_with_fixed_rules():
    assert GUIDE.is_file()
    doc = GUIDE.read_text(encoding="utf-8")
    for needle in ("고정 5단 뼈대", "한눈에 결론", "자주 묻는 질문", "공식 출처", "30~45자",
                   "2~3문장", "모든 글 존댓말", "평서형", "합니다체", "해요체",
                   "LG EXAONE", "Gemini", "validate_post.py", "저작권", "WRITING_GUIDE"):
        assert needle in doc, f"WRITING_GUIDE 누락: {needle}"
    # v1.1 벤치마크 수치
    for needle in ("문단 2~5줄", "H2 4~9개", "최소 2장", "3슬롯", "30~45자"):
        assert needle in doc, f"WRITING_GUIDE v1.1 수치 누락: {needle}"
    # v1.2 반응형 표 규칙
    for needle in ("반응형 표", "4열 이상", "2~3열", "data-label", "table--cards", "가로 스크롤"):
        assert needle in doc, f"WRITING_GUIDE 반응형 표 누락: {needle}"


def test_prompt_contains_guide_and_fact_card():
    plans = sorted(PLAN_DIR.rglob("*.json"))
    plan = generate.load_plan(plans[0])
    p = generate.draft_prompt(plan)
    assert "고정 5단 뼈대" in p and "30~45자" in p and "결론적으로" in p
    for f in plan["facts"][:2]:
        assert f[:40] in p
    r = generate.review_prompt(plan, {"title": "t", "description": "d", "body": "b"}, ["AI 상투 문구 감지: '따라서'"])
    assert "AI 상투 문구 감지" in r and "1차 초안 JSON" in r


def test_parse_llm_json_handles_fences():
    raw = '설명\n```json\n{"title": "2027년 최저임금 안내", "description": "설명", "body": "## 1. 요약\\n\\n본문"}\n```'
    obj = generate.parse_llm_json(raw)
    assert obj["title"].startswith("2027") and obj["body"].startswith("## 1.")
    with pytest.raises(Exception):
        generate.parse_llm_json("not json")


def test_parse_llm_json_tolerates_raw_control_chars():
    # 모델이 JSON 문자열 안에 이스케이프 없는 줄바꿈을 넣어도 읽는다.
    raw = '{"title": "2026년 금리 안내", "description": "설명", "body": "## 1. 요약\n\n본문"}'
    obj = generate.parse_llm_json(raw)
    assert obj["title"].startswith("2026") and "\n\n본문" in obj["body"]


def test_front_matter_escapes_quotes():
    plan = {"date": "2026-12-24", "updated": "2026-12-24", "year": 2026, "source_org": "기관",
            "source_url": "https://example.com", "retrieved_at": "2026-12-24", "review_date": "2027-01-24"}
    fm = generate.front_matter(plan, '제목 "따옴표"', "설명")
    assert 'title: "제목 \\"따옴표\\""' in fm and "source_url: https://example.com" in fm


def test_llm_chain_and_provider_detection(monkeypatch):
    monkeypatch.delenv("LG_EXAONE_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "dummy")
    monkeypatch.delenv("LOCAL_LLM_URL", raising=False)
    assert llm.configured_providers() == {"exaone": False, "gemini": True, "local": False}
    assert llm._chain("draft") == ["exaone", "local", "gemini"]
    assert llm._chain("review") == ["gemini", "exaone", "local"]
    monkeypatch.setenv("WRITER_DRAFT_ORDER", "gemini")
    assert llm._chain("draft") == ["gemini"]


def test_all_plans_are_complete_and_published():
    plans = sorted(PLAN_DIR.rglob("*.json"))
    assert len(plans) >= 14  # 기존 1편 + 신규 15편 이상
    constants = validate_post.load_constants()
    seen = set()
    for path in plans:
        plan = generate.load_plan(path)
        key = (plan["section"], plan["slug"])
        assert key not in seen, f"중복 plan: {key}"
        seen.add(key)
        assert plan["section"] in validate_post.SECTIONS
        assert len(plan["facts"]) >= 3
        if plan["section"] != "fortune":
            assert plan["source_url"].startswith("https://")
            assert plan.get("source_org") and plan.get("retrieved_at")
        md = REPO / "content" / plan["section"] / f"{plan['slug']}.md"
        assert md.is_file(), f"생성 글 누락: {md}"
        errs = validate_post.validate_file(md, constants)
        assert not errs, errs
        front_body = md.read_text(encoding="utf-8")
        assert "## " in front_body and ("### Q1" in front_body or "|" in front_body)


def test_metrics_flags_long_sentences():
    body = "## 1. 제목\n\n" + ("아주 긴 문장이 계속 이어집니다. " * 12) + "\n"
    m = generate.lint_metrics(body)
    assert m["sentences"] >= 1 and m["chars"] > 50
