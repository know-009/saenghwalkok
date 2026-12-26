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


def test_generate_one_stashes_rejected_draft_outside_content(tmp_path, monkeypatch):
    root = tmp_path / "site"
    (root / "scripts" / "writers").mkdir(parents=True)
    (root / "content").mkdir()
    monkeypatch.setattr(generate, "ROOT", root)
    monkeypatch.setattr(generate, "SCRIPTS_DIR", root / "scripts")
    plan = {
        "slug": "rejected-draft-sample", "section": "fortune", "title": "반려 초안 샘플 제목",
        "description": "반려 초안 저장을 확인하는 테스트용 설명입니다.", "date": "2026-12-25",
        "updated": "2026-12-25", "year": 2026, "facts": ["사실 1", "사실 2", "사실 3"],
    }
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    art = {"title": "테스트 제목", "description": "테스트 설명", "summary": [],
           "body": "## 1. 테스트\n\nMARKER-REJECTED-DRAFT 본문"}

    def fake_call(role, prompt, **kw):
        return {"ok": True, "text": json.dumps(art, ensure_ascii=False), "provider": "fake", "model": "fake"}

    monkeypatch.setattr(generate.llm, "call", fake_call)
    monkeypatch.setattr(generate, "attach_media", lambda plan_, art_: "")
    monkeypatch.setattr(generate, "validate_article", lambda *a, **k: ["검증 실패 테스트"])

    rec = generate.generate_one(plan_path)
    assert rec["ok"] is False and rec["final_errors"] == ["검증 실패 테스트"]
    rel = rec["rejected_draft"]
    assert rel == "scripts/writers/drafts/2026-12-25/rejected-draft-sample.rejected.md"
    draft = root / rel
    assert draft.is_file() and "MARKER-REJECTED-DRAFT" in draft.read_text(encoding="utf-8")
    # 라이브 content/에는 쓰지 않는다.
    assert not (root / "content" / "fortune" / "rejected-draft-sample.md").exists()
    # no_write면 초안 스테이징도 남기지 않는다.
    rec2 = generate.generate_one(plan_path, no_write=True)
    assert rec2["ok"] is False and "rejected_draft" not in rec2


def test_prompts_encode_raised_targets_and_validation_checklist():
    """2026-12-26 반려 기준 현실화: 프롬프트 목표는 넉넉히 유지하되 검증 하한을 낮춰 여유를 둔다."""
    for sec in ("calendar", "subsidy", "schedule", "trend"):
        assert generate.TARGET_CHARS[sec] == (3000, 3600)
        assert validate_post.MIN_CHARS[sec] == 1800
        assert generate.TARGET_CHARS[sec][0] - validate_post.MIN_CHARS[sec] >= 500
    assert generate.TARGET_CHARS["tools"] == (3000, 3600)
    assert validate_post.MIN_CHARS["tools"] == 1600
    assert generate.TARGET_CHARS["fortune"] == (2400, 3000)
    assert validate_post.MIN_CHARS["fortune"] == 1600
    assert validate_post.H2_MAX >= 10  # 3,000~3,600자를 450자 이하 구간으로 나눌 여유

    plans = sorted(PLAN_DIR.rglob("*.json"))
    plan = generate.load_plan(plans[0])
    draft = generate.draft_prompt(plan)
    review = generate.review_prompt(plan, {"title": "t", "description": "d", "body": "b"})
    for prompt in (draft, review):
        for needle in ("lead-image.png", "이미지 줄", "summary", "450자", "표(|)", "FAQ", "공식 출처"):
            assert needle in prompt, f"프롬프트 누락: {needle}"
    # 초안 프롬프트에는 이미지 줄 금지가 "절대 쓰지 않는다"로 명시된다
    assert "절대 쓰지 않는다" in draft and "임의 이미지 경로" in draft


def test_first_review_receives_draft_validation_errors(tmp_path, monkeypatch):
    root = tmp_path / "site"
    (root / "scripts" / "writers").mkdir(parents=True)
    (root / "content").mkdir()
    monkeypatch.setattr(generate, "ROOT", root)
    monkeypatch.setattr(generate, "SCRIPTS_DIR", root / "scripts")
    plan = {"slug": "first-review-errors", "section": "fortune", "title": "반려 오류 전달 테스트 제목",
            "description": "1차 검수에 초안 검증 오류가 전달되는지 확인하는 테스트 설명입니다.",
            "date": "2026-12-25", "updated": "2026-12-25", "year": 2026,
            "facts": ["사실 1", "사실 2", "사실 3"]}
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    art = {"title": "테스트 제목", "description": "테스트 설명", "summary": [],
           "body": "## 1. 테스트\n\n본문"}
    prompts = []

    def fake_call(role, prompt, **kw):
        if role == "review":
            prompts.append(prompt)
        return {"ok": True, "text": json.dumps(art, ensure_ascii=False), "provider": "fake", "model": "fake"}

    monkeypatch.setattr(generate.llm, "call", fake_call)
    monkeypatch.setattr(generate, "attach_media", lambda plan_, art_: "")
    monkeypatch.setattr(generate, "validate_article", lambda *a, **k: ["검증 실패 테스트"])
    generate.generate_one(plan_path, no_write=True)
    assert prompts, "검수 호출이 있어야 한다"
    assert "검증기에서 잡힌 오류" in prompts[0] and "검증 실패 테스트" in prompts[0]


def test_prompts_ban_ai_meta_phrases_and_h2_body_mismatch():
    plans = sorted(PLAN_DIR.rglob("*.json"))
    plan = generate.load_plan(plans[0])
    prompts = (generate.draft_prompt(plan),
               generate.review_prompt(plan, {"title": "t", "description": "d", "body": "b"}))
    for prompt in prompts:
        for needle in ("소제목-본문 일치", "소제목", "팩트 카드", "프롬프트", "작성 지침", "가이드라인", "검증기", "케이뱅크"):
            assert needle in prompt, f"프롬프트 누락: {needle}"
        assert "불일치" in prompt


def test_generate_one_strips_ai_meta_phrases_before_validate(tmp_path, monkeypatch):
    root = tmp_path / "site"
    (root / "scripts" / "writers").mkdir(parents=True)
    (root / "content").mkdir()
    monkeypatch.setattr(generate, "ROOT", root)
    monkeypatch.setattr(generate, "SCRIPTS_DIR", root / "scripts")
    plan = {"slug": "meta-leak-sample", "section": "fortune", "title": "AI 메타 문구 제거 테스트 제목",
            "description": "생성 후처리에서 AI 메타 문구가 지워지는지 확인하는 테스트 설명입니다.",
            "date": "2026-12-26", "updated": "2026-12-26", "year": 2026,
            "facts": ["사실 1", "사실 2", "사실 3"]}
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    art = {"title": "테스트 제목", "description": "테스트 설명", "summary": ["팩트 카드에 근거한 요약입니다."],
           "body": "## 1. 테스트\n\n본문 문장입니다. 팩트 카드에 없는 내용은 임의로 해석하지 않습니다."}
    captured: dict = {}

    def fake_call(role, prompt, **kw):
        return {"ok": True, "text": json.dumps(art, ensure_ascii=False), "provider": "fake", "model": "fake"}

    def fake_validate(plan_, art_, constants_, cover_image=None):
        captured["body"] = art_["body"]
        captured["summary"] = list(art_.get("summary") or [])
        return ["검증 실패 테스트"]

    monkeypatch.setattr(generate.llm, "call", fake_call)
    monkeypatch.setattr(generate, "attach_media", lambda plan_, art_: "")
    monkeypatch.setattr(generate, "validate_article", fake_validate)
    generate.generate_one(plan_path, no_write=True)
    assert "팩트 카드" not in captured["body"]
    assert "본문 문장입니다." in captured["body"]
    assert "팩트 카드" not in " ".join(captured["summary"])
