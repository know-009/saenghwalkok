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


def _valid_body(head: str = "## 1. 테스트\n\n", marker: str = "", total: int = 1800) -> str:
    """ARTICLE_SCHEMA(1500~8000자 · '## ' 시작)를 만족하는 테스트용 본문."""
    body = head + (marker + "\n\n" if marker else "")
    unit = "생활 정보를 쉽게 정리한 안내 문장입니다. 공식 자료를 기준으로 확인했습니다. "
    while len(body) < total:
        body += unit
    return body.rstrip()


def _valid_article(**over):
    """글 JSON 스키마(제목 8~80 · 설명 30~160 · summary 3줄 · 본문 1500~8000자)를 만족하는 stub."""
    art = {
        "title": "테스트용 생활 정보 안내 제목",
        "description": "테스트에 사용하는 충분히 긴 설명 문장으로 최소 길이를 넉넉히 채운 설명입니다.",
        "summary": ["대상과 조건을 정리한 요약입니다.", "핵심 수치와 결론을 정리한 요약입니다.",
                    "예외와 다음 행동을 정리한 요약입니다."],
        "body": _valid_body(),
    }
    art.update(over)
    return art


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
    obj = generate.parse_llm_json(raw, validate_schema=False)
    assert obj["title"].startswith("2027") and obj["body"].startswith("## 1.")
    with pytest.raises(Exception):
        generate.parse_llm_json("not json")


def test_parse_llm_json_tolerates_raw_control_chars():
    # 모델이 JSON 문자열 안에 이스케이프 없는 줄바꿈을 넣어도 읽는다.
    raw = '{"title": "2026년 금리 안내", "description": "설명", "body": "## 1. 요약\n\n본문"}'
    obj = generate.parse_llm_json(raw, validate_schema=False)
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
    art = _valid_article(body=_valid_body(marker="MARKER-REJECTED-DRAFT 본문"))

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
    art = _valid_article(body=_valid_body(marker="본문"))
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
    art = _valid_article(
        summary=["팩트 카드에 근거한 요약입니다.", "두 번째 요약 문장입니다.", "세 번째 요약 문장입니다."],
        body=_valid_body(marker="본문 문장입니다. 팩트 카드에 없는 내용은 임의로 해석하지 않습니다."),
    )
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


# ---------------------------------------------------------------------------
# 2026-12-27 실사고 회귀: LLM JSON 파싱·복구·Gemini JSON 모드
# ---------------------------------------------------------------------------

def _article(**over):
    art = _valid_article(
        title="2026년 12월 27일 물가 이슈 정리",
        description="오늘 많이 찾는 물가 관련 기사와 공식 자료를 정리한 설명입니다.",
        summary=["대상·조건 요약입니다.", "핵심 수치와 결론 요약입니다.", "예외와 다음 행동 안내입니다."],
        body=_valid_body(head="## 물가 흐름\n\n오늘 오전부터 물가 키워드가 주목을 받고 있습니다.\n\n"
                              "## 다음 지표\n\n다음 주 발표를 앞두고 있습니다.\n\n"),
    )
    art.update(over)
    return art


def test_parse_llm_json_ignores_extra_data_after_first_object():
    """policy-digest 실사고: 완성된 JSON 뒤에 여분 텍스트/두 번째 블록이 붙어 Extra data가 나던 유형."""
    first = json.dumps(_article(), ensure_ascii=False, indent=2)
    raw = first + "\n\n추가 안내: 위 정책은 기관 사정에 따라 달라질 수 있습니다. {\"note\": \"여분 블록\"}"
    obj = generate.parse_llm_json(raw)
    assert obj["title"].startswith("2026년 12월 27일")
    assert obj["body"] == _article()["body"]
    # 두 번째 JSON 객체가 통째로 붙은 경우도 첫 객체만 취한다
    raw2 = first + "\n" + json.dumps({"title": "두 번째", "description": "x", "body": "y"}, ensure_ascii=False)
    assert generate.parse_llm_json(raw2)["title"].startswith("2026년 12월 27일")


def test_parse_llm_json_recovers_truncated_fenced_output():
    """issue-brief 실사고: ```json 펜스 뒤 본문 중간에서 출력이 잘려 닫는 따옴표·중괄호가 없는 유형."""
    art = _article()
    full = "```json\n" + json.dumps(art, ensure_ascii=False, indent=2)
    cut = full.index("물가 키워드가") + len("물가 키워드가")  # 본문 문자열 중간에서 뚝
    truncated = full[:cut]
    assert not truncated.rstrip().endswith("}")
    obj = generate.parse_llm_json(truncated, validate_schema=False)
    assert obj["title"] == art["title"]
    assert obj["description"] == art["description"]
    assert obj["summary"] == art["summary"]
    assert obj["body"].startswith("## 물가 흐름") and "물가 키워드가" in obj["body"]


def test_parse_llm_json_recovers_truncation_inside_array_and_after_comma():
    raw = '{"title": "제목", "description": "설명", "body": "## 본문", "summary": ["첫 줄", "둘째'
    obj = generate.parse_llm_json(raw, validate_schema=False)
    assert obj["summary"] == ["첫 줄", "둘째"] and obj["body"] == "## 본문"
    # 쉼표 뒤에서 잘려도 닫아서 읽는다
    obj2 = generate.parse_llm_json('{"title": "제목", "description": "설명", "body": "## 본문", ', validate_schema=False)
    assert obj2["title"] == "제목" and obj2["body"] == "## 본문"
    # 필수 필드가 아예 없으면 해석하지 않고 오류로 알린다
    with pytest.raises(ValueError) as exc:
        generate.parse_llm_json('{"title": "제목", "description": "설명", ', validate_schema=False)
    assert "JSON 필드 누락" in str(exc.value)


def test_parse_llm_json_tolerates_smart_quotes_and_control_chars():
    ctrl = chr(1)
    raw = ('\ufeff{\u201ctitle\u201d: \u201c스마트따옴표 제목\u201d, \u201cdescription\u201d: \u201c설명\u201d, '
           '\u201cbody\u201d: \u201c## 1. 본문' + ctrl + ' 정리\u201d}')
    obj = generate.parse_llm_json(raw, validate_schema=False)
    assert obj["title"] == "스마트따옴표 제목"
    assert ctrl not in obj["body"] and "## 1. 본문" in obj["body"]


def test_parse_llm_json_recovers_unescaped_quotes_with_json_repair():
    """2027-01-01 json-repair 폴백: 한글 본문 속 이스케이프 없는 큰따옴표를 문법 복구한다."""
    art = _article()
    art["body"] = art["body"].replace(
        "오늘 오전부터", '기상청은 "한파주의보"라고 밝혔습니다. 오늘 오전부터', 1)
    raw = json.dumps(art, ensure_ascii=False).replace('\\"', '"')
    assert '"한파주의보"' in raw  # LLM이 \" 대신 날따옴표를 그대로 출력한 상황
    obj = generate.parse_llm_json(raw)  # ARTICLE_SCHEMA 검증까지 통과해야 한다
    assert obj["title"] == art["title"]
    assert '"한파주의보"' in obj["body"] and obj["summary"] == art["summary"]


def test_json_repair_fallback_still_blocks_schema_violations_and_nonjson():
    """복구는 문법만: 의미 결함(스키마 위반)·비JSON 텍스트는 기존처럼 실패한다."""
    art = _article(summary=["한 줄만 남긴 요약입니다."])
    raw = json.dumps(art, ensure_ascii=False)
    raw = raw.rstrip()[:-1] + ",}"  # 끝 쉼표로 표준 파싱을 깨뜨림 → json_repair가 복구
    with pytest.raises(generate.ArticleSchemaError):
        generate.parse_llm_json(raw)
    with pytest.raises(ValueError):
        generate.parse_llm_json("이건 그냥 일반 텍스트 응답이에요 JSON이 전혀 없습니다.")


def test_json_repair_missing_degrades_gracefully(monkeypatch):
    """json_repair 미설치 환경(ImportError)에서도 기존 동작만 유지하고 죽지 않는다."""
    import builtins
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "json_repair":
            raise ImportError("simulated missing json_repair")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    art = _article()
    raw = json.dumps(art, ensure_ascii=False).replace('\\"', '"').replace("오늘 오전부터", '"인용" 오늘 오전부터', 1)
    with pytest.raises(ValueError):
        generate.parse_llm_json(raw, validate_schema=False)
    assert generate.parse_llm_json(json.dumps(art, ensure_ascii=False))["title"] == art["title"]


def test_call_gemini_uses_json_mime_and_enough_output_tokens(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "dummy")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_JSON_MODE", raising=False)
    calls = []

    def fake_post(url, payload, headers=None, timeout=90):
        calls.append(payload)
        return {"candidates": [{"finishReason": "STOP",
                                "content": {"parts": [{"text": json.dumps(_article(), ensure_ascii=False)}]}}]}

    monkeypatch.setattr(llm, "_post_json", fake_post)
    res = llm.call_gemini("프롬프트", max_tokens=8000)
    assert res["json_mode"] is True
    cfg = calls[0]["generationConfig"]
    assert cfg["responseMimeType"] == "application/json"
    # 2026-12-27 8,000 토큰에서 3,000~3,600자 기사+thinking이 잘리던 문제 → 넉넉히 확보
    assert cfg["maxOutputTokens"] >= 16384
    assert res["truncated"] is False and res["finish_reason"] == "STOP"


def test_call_gemini_retries_with_bigger_budget_on_max_tokens(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "dummy")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    calls = []

    def fake_post(url, payload, headers=None, timeout=90):
        calls.append(payload["generationConfig"])
        if len(calls) == 1:
            return {"candidates": [{"finishReason": "MAX_TOKENS",
                                    "content": {"parts": [{"text": "{\"title\": \"잘린"}]}}]}
        return {"candidates": [{"finishReason": "STOP",
                                "content": {"parts": [{"text": json.dumps(_article(), ensure_ascii=False)}]}}]}

    monkeypatch.setattr(llm, "_post_json", fake_post)
    res = llm.call_gemini("프롬프트", max_tokens=8000)
    assert len(calls) == 2
    assert calls[1]["maxOutputTokens"] > calls[0]["maxOutputTokens"]
    assert calls[1]["responseMimeType"] == "application/json"
    assert res["truncated"] is False and res["text"].startswith("{\"title\"")


def test_call_gemini_falls_back_when_json_mime_unsupported(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "dummy")
    monkeypatch.setenv("GEMINI_MODEL", "old-model")
    calls = []

    def fake_post(url, payload, headers=None, timeout=90):
        calls.append(payload["generationConfig"])
        if "responseMimeType" in payload["generationConfig"]:
            raise llm.LLMError('HTTP 400: {"error":{"message":"Unknown name \\"responseMimeType\\" at \'generation_config\'"}}')
        return {"candidates": [{"finishReason": "STOP",
                                "content": {"parts": [{"text": json.dumps(_article(), ensure_ascii=False)}]}}]}

    monkeypatch.setattr(llm, "_post_json", fake_post)
    res = llm.call_gemini("프롬프트")
    assert len(calls) == 2
    assert "responseMimeType" in calls[0] and "responseMimeType" not in calls[1]
    assert res["json_mode"] is False and res["text"].startswith("{")


def test_generate_one_retries_once_with_json_only_prompt_after_parse_failure(tmp_path, monkeypatch):
    root = tmp_path / "site"
    (root / "scripts" / "writers").mkdir(parents=True)
    (root / "content").mkdir()
    monkeypatch.setattr(generate, "ROOT", root)
    monkeypatch.setattr(generate, "SCRIPTS_DIR", root / "scripts")
    plan = {"slug": "json-retry-sample", "section": "fortune", "title": "JSON 재시도 샘플 제목",
            "description": "JSON 파싱 실패 후 복구 재시도를 확인하는 테스트용 설명입니다.",
            "date": "2026-12-27", "updated": "2026-12-27", "year": 2026,
            "facts": ["사실 1", "사실 2", "사실 3"]}
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    prompts = []

    def fake_call(role, prompt, **kw):
        prompts.append((role, prompt))
        if role == "draft" and sum(1 for r, _ in prompts if r == "draft") == 1:
            return {"ok": True, "text": "죄송합니다. JSON이 아닌 설명만 출력했습니다.",
                    "provider": "fake", "model": "fake"}
        return {"ok": True, "text": json.dumps(_article(), ensure_ascii=False), "provider": "fake", "model": "fake"}

    monkeypatch.setattr(generate.llm, "call", fake_call)
    monkeypatch.setattr(generate, "attach_media", lambda plan_, art_: "")
    monkeypatch.setattr(generate, "validate_article", lambda *a, **k: [])

    rec = generate.generate_one(plan_path)
    assert rec["ok"] is True
    draft_prompts = [p for r, p in prompts if r == "draft"]
    assert len(draft_prompts) == 2 and "JSON 복구 재시도" in draft_prompts[1]
    steps = {s["step"]: s for s in rec["steps"]}
    assert steps["draft_parse"]["ok"] is False and steps["draft_json_retry"]["ok"] is True


def test_generate_one_reports_error_when_json_retry_also_fails(tmp_path, monkeypatch):
    root = tmp_path / "site"
    (root / "scripts" / "writers").mkdir(parents=True)
    (root / "content").mkdir()
    monkeypatch.setattr(generate, "ROOT", root)
    monkeypatch.setattr(generate, "SCRIPTS_DIR", root / "scripts")
    plan = {"slug": "json-retry-fail", "section": "fortune", "title": "JSON 재시도 실패 제목",
            "description": "JSON 파싱이 두 번 모두 실패할 때의 테스트용 설명입니다.",
            "date": "2026-12-27", "updated": "2026-12-27", "year": 2026,
            "facts": ["사실 1", "사실 2", "사실 3"]}
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")

    def fake_call(role, prompt, **kw):
        return {"ok": True, "text": "여전히 JSON 아님", "provider": "fake", "model": "fake"}

    monkeypatch.setattr(generate.llm, "call", fake_call)
    rec = generate.generate_one(plan_path)
    assert rec["ok"] is False and "1차 초안 JSON 파싱 실패" in rec["error"]
    assert sum(1 for s in rec["steps"] if s["step"] == "draft_json_retry") == 1


def test_generate_one_continues_when_review_media_attach_fails(tmp_path, monkeypatch):
    """2026-12-27 실사고: 검수 단계 이미지 생성 예외로 글 전체가 사라지지 않게 한다."""
    root = tmp_path / "site"
    (root / "scripts" / "writers").mkdir(parents=True)
    (root / "content").mkdir()
    monkeypatch.setattr(generate, "ROOT", root)
    monkeypatch.setattr(generate, "SCRIPTS_DIR", root / "scripts")
    plan = {"slug": "media-fail-sample", "section": "fortune", "title": "이미지 예외 처리 테스트 제목",
            "description": "검수 단계 이미지 예외가 글 생성을 중단하지 않는지 확인하는 설명입니다.",
            "date": "2026-12-27", "updated": "2026-12-27", "year": 2026,
            "facts": ["사실 1", "사실 2", "사실 3"]}
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")

    def fake_call(role, prompt, **kw):
        return {"ok": True, "text": json.dumps(_article(), ensure_ascii=False), "provider": "fake", "model": "fake"}

    calls = {"n": 0}

    def fake_attach(plan_, art_):
        calls["n"] += 1
        if calls["n"] == 1:
            return ""
        raise RuntimeError("ImageGenError: 본문 사진 2 생성 실패")

    monkeypatch.setattr(generate.llm, "call", fake_call)
    monkeypatch.setattr(generate, "attach_media", fake_attach)
    monkeypatch.setattr(generate, "validate_article", lambda *a, **k: [])
    rec = generate.generate_one(plan_path)
    assert rec["ok"] is True
    assert any(s.get("step") == "media_1" and s["ok"] is False for s in rec["steps"])


# ---------------------------------------------------------------------------
# 2026-12-27 보완: LLM 글 JSON 스키마 선검증(jsonschema 4.26.0) — 이미지 생성 전 차단
# ---------------------------------------------------------------------------

def test_parse_llm_json_rejects_schema_violations_with_korean_errors():
    good = _article()
    cases = [
        ("summary", {**good, "summary": good["summary"][:2]}),
        ("summary", {**good, "summary": good["summary"] + ["추가 요약 한 줄입니다."]}),
        ("summary", {**good, "summary": ["가" * 61, *good["summary"][1:]]}),
        ("title", {**good, "title": "짧은제목일곱자"[:7]}),
        ("title", {**good, "title": "가" * 81}),
        ("description", {**good, "description": "가" * 29}),
        ("body", {**good, "body": "## 소제목\n\n" + "가" * 1491}),  # 1499자
        ("body", {**good, "body": "소제목 없이 시작하는 본문입니다. " * 100}),
        ("body", {**good, "body": "## 소제목\n\n" + "가" * 7993}),  # 8001자
    ]
    for field, obj in cases:
        with pytest.raises(generate.ArticleSchemaError) as exc:
            generate.parse_llm_json(json.dumps(obj, ensure_ascii=False))
        assert field in str(exc.value) and "스키마" in str(exc.value), str(exc.value)


def test_article_schema_boundaries_accept_valid_values():
    ok = _article(
        title="가" * 8, description="나" * 30,
        summary=["다" * 60, "라", "마"],
        body="## 소제목\n\n" + "바" * 1492,  # 정확히 1500자
    )
    assert generate.article_schema_errors(ok) == []
    ok8000 = _article(body="## 소제목\n\n" + "바" * 7992)  # 정확히 8000자
    assert generate.article_schema_errors(ok8000) == []


def test_article_schema_accepts_all_published_posts_and_rejected_drafts():
    """이미 발행한 글 29편 + 반려 초안 전부가 스키마를 통과해야 한다(정상 글 역반려 0)."""
    from markdown_lite import parse_front_matter
    files = [p for p in (REPO / "content").rglob("*.md") if "_pages" not in p.parts]
    assert len(files) >= 29
    drafts = sorted((REPO / "drafts").rglob("*.md")) if (REPO / "drafts").is_dir() else []
    for p in files + drafts:
        front, body = parse_front_matter(p.read_text(encoding="utf-8"))
        obj = {"title": str(front.get("title", "")), "description": str(front.get("description", "")),
               "summary": front.get("summary") if isinstance(front.get("summary"), list) else [],
               "body": body.strip()}
        assert generate.article_schema_errors(obj) == [], p


def test_schema_violation_triggers_json_retry_before_media(tmp_path, monkeypatch):
    """구조 위반(요약 1줄)은 attach_media(이미지 생성) 전에 JSON 재시도로 바로잡는다."""
    root = tmp_path / "site"
    (root / "scripts" / "writers").mkdir(parents=True)
    (root / "content").mkdir()
    monkeypatch.setattr(generate, "ROOT", root)
    monkeypatch.setattr(generate, "SCRIPTS_DIR", root / "scripts")
    plan = {"slug": "schema-retry-sample", "section": "fortune", "title": "스키마 재시도 테스트 제목",
            "description": "스키마 위반 시 이미지 생성 전에 JSON 재시도하는지 확인하는 테스트 설명입니다.",
            "date": "2026-12-27", "updated": "2026-12-27", "year": 2026,
            "facts": ["사실 1", "사실 2", "사실 3"]}
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    bad = _article(summary=["요약이 한 줄뿐입니다."])
    good = _article()
    events: list[str] = []
    prompts: list[tuple[str, str]] = []

    def fake_call(role, prompt, **kw):
        events.append(f"{role}:{len(prompts)}")
        prompts.append((role, prompt))
        if role == "draft":
            n = sum(1 for r, _ in prompts if r == "draft")
            text = json.dumps(bad if n == 1 else good, ensure_ascii=False)
        else:
            text = json.dumps(good, ensure_ascii=False)
        return {"ok": True, "text": text, "provider": "fake", "model": "fake"}

    def fake_attach(plan_, art_):
        events.append("media")
        return ""

    monkeypatch.setattr(generate.llm, "call", fake_call)
    monkeypatch.setattr(generate, "attach_media", fake_attach)
    monkeypatch.setattr(generate, "validate_article", lambda *a, **k: [])

    rec = generate.generate_one(plan_path)
    assert rec["ok"] is True
    steps = {s["step"]: s for s in rec["steps"]}
    assert steps["draft_parse"]["ok"] is False and "스키마" in steps["draft_parse"]["error"]
    assert steps["draft_json_retry"]["ok"] is True
    # 초안 1차(위반) → JSON 재시도 → 그 다음에야 media(이미지 생성)가 시작된다
    assert events[:3] == ["draft:0", "draft:1", "media"], events
    draft_prompts = [p for r, p in prompts if r == "draft"]
    assert len(draft_prompts) == 2
    assert "JSON 복구 재시도" in draft_prompts[1]
    assert "summary" in draft_prompts[1] or "요약" in draft_prompts[1]
    assert "3줄" in draft_prompts[1]


# ---------------------------------------------------------------------------
# 2026-12-27: 검색 유입형·클릭형 제목 생성 규칙(프롬프트·가이드 회귀 테스트)
# ---------------------------------------------------------------------------

def test_title_guide_is_in_prompts_and_writing_guide():
    doc = GUIDE.read_text(encoding="utf-8")
    for needle in ("롱테일", "날짜 나열형", "25~42자", "충격"):
        assert needle in doc, f"WRITING_GUIDE 제목 규칙 누락: {needle}"
    assert "검색 유입형 제목 규칙" in generate.TITLE_GUIDE
    plans = sorted(PLAN_DIR.rglob("*.json"))
    plan = generate.load_plan(plans[0])
    draft = generate.draft_prompt(plan)
    review = generate.review_prompt(plan, {"title": "t", "description": "d", "body": "b"})
    for p in (draft, review):
        assert "검색 유입형 제목 규칙" in p
        assert "날짜 나열형" in p and "롱테일" in p and "25~42자" in p
        assert "충격" in p  # 과장·낚시 금지 예시
    assert "2026년 12월 27일" in draft  # 기계적 날짜 나열형 금지 예시


def test_fact_card_passes_search_keywords_to_prompts():
    plan = {
        "slug": "search-kw-sample", "section": "trend",
        "title": "연말정산 월세 세액공제 신청 방법, 연말정산 부양가족 기준",
        "description": "검색 질의 키워드 전달을 확인하는 충분히 긴 테스트용 설명 문장입니다.",
        "date": "2026-12-27", "updated": "2026-12-27", "year": 2026,
        "source_org": "테스트", "source_url": "https://example.com", "retrieved_at": "2026-12-27",
        "review_date": "2026-12-30", "facts": ["사실 1", "사실 2", "사실 3"],
        "search_keywords": ["연말정산 월세 세액공제 신청 방법", {"keyword": "연말정산 부양가족 기준"}],
    }
    card = generate.fact_card(plan)
    assert "실제 검색 질의형 롱테일 키워드" in card
    assert "- 연말정산 월세 세액공제 신청 방법" in card
    assert "- 연말정산 부양가족 기준" in card
    p = generate.draft_prompt(plan)
    assert "연말정산 월세 세액공제 신청 방법" in p and "연말정산 부양가족 기준" in p
    assert "검색 유입형 제목 규칙" in p


# ---------------------------------------------------------------------------
# 2026-12-27: 1편 1주제·질문 직답 규칙(프롬프트 + 검증 연동)
# ---------------------------------------------------------------------------

def test_prompts_require_single_topic_and_direct_longtail_answer():
    doc = GUIDE.read_text(encoding="utf-8")
    assert "1편 1주제" in doc and "질문 직답" in doc
    plans = sorted(PLAN_DIR.rglob("*.json"))
    plan = generate.load_plan(plans[0])
    draft = generate.draft_prompt(plan)
    review = generate.review_prompt(plan, {"title": "t", "description": "d", "body": "b"})
    for p in (draft, review):
        assert "한 이슈(한 키워드)만" in p
        assert "실질적" in p and "기준·방법·조건" in p
        assert "조건어" in p and "평년값" in p  # 공식 기준은 조건어까지 원문 그대로
        assert "반복" in p and "살펴봐요" in p  # 같은 사실 반복·filler 금지
    assert "15. 제목·롱테일 검색어가 묻는 핵심 질문" in draft
    assert "16. 같은 사실을 두 번 쓰지 않는다" in draft
    assert "17. 기사 날짜·매체는 처음 나올 때" in draft
    assert "18. 첫 소제목 아래 첫 문단" in draft and "긴 뉴스 링크 URL" in draft
    assert "19. 각 소제목 끝에" in draft and "조언 문장은 한 곳에" in draft
    assert "13. 제목·롱테일 검색어가 묻는 핵심 질문" in review
    assert "15. 같은 사실의 반복과 공허한 문장" in review
    assert "17. summary 3줄을 다시 읽고" in review
    assert "18. 기사 나열형 문체를 고친다" in review
    assert "19. 공식 기준의 수치 조건" in review
    assert "21. 첫 소제목 아래 첫 문단" in review and "두루뭉술" in review
    assert "22. 각 소제목·문단 끝에" in review
    assert "23. 앞 소제목에서 풀어 쓴 기준·조건" in review


def test_validate_article_adds_longtail_answer_errors():
    plan = {
        "slug": "longtail-answer-test", "section": "trend",
        "title": "한파주의보 기준, 한파 경보 — 지금 확인할 내용과 대처",
        "description": "한파주의보 기준과 한파 경보 기준을 정리한 테스트 글입니다.",
        "date": "2026-12-27", "updated": "2026-12-27", "year": 2026,
        "source_org": "테스트", "source_url": "https://example.com", "retrieved_at": "2026-12-27",
        "review_date": "2026-12-30", "facts": ["사실 1"], "search_keywords": ["한파주의보 기준"],
    }
    art = {"title": plan["title"], "description": plan["description"], "summary": ["가", "나", "다"],
           "body": "## 한파주의보 기준\n\n기상청 홈페이지에서 확인할 수 있어요.\n"}
    errs = generate.validate_article(plan, art, validate_post.load_constants())
    assert any("한파주의보 기준" in e and "수치·조건" in e for e in errs)


def test_official_criteria_texts_parsed_from_fact_card_and_validated():
    fact = ("공식 기준 — 기상청 '기상특보 발표기준'(https://www.weather.go.kr/w/forecast/guide/standard.do) "
            "'한파' 주의보: 전날보다 10℃ 이상 하강하여 3℃ 이하이면서 평년값보다 3℃ 이상 낮을 것으로 예상될 때 "
            "제목·롱테일 질의가 묻는 기준에 대한 공식 답이므로 이 수치·조건을 본문과 FAQ에 그대로 인용한다.")
    plan = {"facts": [fact, "일반 사실"]}
    texts = generate.official_criteria_texts(plan)
    assert texts == ["전날보다 10℃ 이상 하강하여 3℃ 이하이면서 평년값보다 3℃ 이상 낮을 것으로 예상될 때"]
    assert generate.official_criteria_texts({"facts": []}) == []
    plan.update({
        "slug": "criteria-test", "section": "trend",
        "title": "한파주의보 기준과 한파 경보 요건, 대처 방법",
        "description": "한파주의보 기준과 한파 경보 기준을 정리한 테스트 글입니다.",
        "date": "2026-12-27", "updated": "2026-12-27", "year": 2026,
        "source_org": "테스트", "source_url": "https://example.com", "retrieved_at": "2026-12-27",
        "review_date": "2026-12-30", "search_keywords": [],
    })
    art = {"title": plan["title"], "description": plan["description"], "summary": ["가", "나", "다"],
           "body": "## 한파주의보 기준\n\n전날보다 10도 이상 하강해 3도 이하이며 평년값보다 3도 낮을 때예요.\n"}
    errs = generate.validate_article(plan, art, validate_post.load_constants())
    assert any("공식 기준 수치 조건 누락" in e and "3℃이상" in e for e in errs)
