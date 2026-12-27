# -*- coding: utf-8 -*-
"""validate_post.py 팩트체크 게이트 테스트."""
from pathlib import Path

import pytest

import validate_post
from markdown_lite import parse_front_matter

REPO = Path(__file__).resolve().parents[1]
SAMPLE = REPO / "content" / "tools" / "2027-minimum-wage.md"


@pytest.fixture(scope="module")
def constants():
    return validate_post.load_constants()


@pytest.fixture()
def sample():
    front, body = parse_front_matter(SAMPLE.read_text(encoding="utf-8"))
    return dict(front), body


def _errs(front, body, constants, section="tools"):
    return validate_post.validate_text(front, body, constants, section=section)


def test_sample_post_passes(sample, constants):
    front, body = sample
    assert _errs(front, body, constants) == []


def test_blocks_previous_year_value(sample, constants):
    front, body = sample
    body += "\n2026년 최저임금은 10,320원이었습니다.\n"
    errs = _errs(front, body, constants)
    assert any("이전 연도 값" in e for e in errs), errs
    # 쉼표 없는 표기도 차단
    front2, body2 = sample
    body2 += "\n작년 최저임금 10320원과 비교하면 오릅니다.\n"
    assert any("이전 연도 값" in e for e in _errs(front2, body2, constants))


def test_blocks_fabricated_unconfirmed_value(sample, constants):
    front, body = sample
    body += "\n2027년 기준중위소득은 6,500,000원입니다.\n"
    errs = _errs(front, body, constants)
    assert any("미확정 상수" in e and "기준중위소득" in e for e in errs), errs


def test_allows_unconfirmed_marked_needed(sample, constants):
    front, body = sample
    body += "\n2027년 기준중위소득은 아직 확인 필요합니다.\n"
    errs = _errs(front, body, constants)
    assert not any("기준중위소득" in e for e in errs), errs
    # 키워드는 나오지만 숫자가 없으면 통과
    front2, body2 = sample
    body2 += "\n2027년 자동차세 연납 할인율은 추후 공고를 확인해야 합니다.\n"
    assert not any("자동차세" in e for e in _errs(front2, body2, constants))


def test_blocks_confirmed_constant_mismatch(sample, constants):
    front, body = sample
    body += "\n2027년 최저임금 시간급은 10,500원입니다.\n"
    errs = _errs(front, body, constants)
    assert any("확정 상수" in e and "최저임금" in e for e in errs), errs


def test_requires_source_fields_for_ymyl_section(sample, constants):
    front = dict(sample[0])
    body = sample[1]
    del front["source_url"]
    errs = _errs(front, body, constants)
    assert any("source_url" in e for e in errs)
    front2 = dict(sample[0])
    del front2["retrieved_at"]
    assert any("retrieved_at" in e for e in _errs(front2, body, constants))
    # 운세 섹션은 공식 출처 URL 예외
    front3 = dict(sample[0])
    del front3["source_url"], front3["retrieved_at"], front3["source_org"]
    assert not any("source" in e or "retrieved_at" in e for e in _errs(front3, body, constants, section="fortune"))


def test_ai_cliche_phrase_is_warning_not_rejection(sample, constants):
    """2026-12-26 반려 기준 현실화: 상투 문구 몇 개로 글 전체를 반려하지 않고 권장 정리로만 안내한다."""
    front, body = sample
    body += "\n결론적으로 2027년 최저임금은 10,700원입니다.\n"
    errs = _errs(front, body, constants)
    assert not any("AI 상투 문구" in e for e in errs), errs
    warns = validate_post.cliche_warnings(front, body)
    assert any("결론적으로" in w for w in warns), warns


def test_ai_meta_instruction_phrase_is_rejected(sample, constants):
    """AI 작업 지시·메타 문구(팩트 카드·프롬프트·작성 지침·가이드라인·검증기)가 본문에 새면 반려한다."""
    for sentence in (
        "팩트 카드에 없는 내용은 임의로 해석하지 않는 것이 가장 안전합니다.",
        "이 문장은 프롬프트 지시를 반영한 결과입니다.",
        "작성 지침을 그대로 따른 문장입니다.",
        "가이드라인에 맞춰 소제목을 붙였습니다.",
        "검증기를 통과한 글입니다.",
    ):
        front, body = sample
        errs = _errs(front, body + "\n" + sentence + "\n", constants)
        assert any("AI 작업 지시" in e for e in errs), (sentence, errs)


def test_strip_ai_meta_leaks_drops_only_the_leaking_sentence():
    para = (
        "발표 시점과 실제 시행 시점에 미세한 차이가 있을 수 있어요. "
        "세부적인 지원 기준이나 대상은 개별 공고를 꼭 확인해야 해요. "
        "팩트 카드에 없는 내용은 임의로 해석하지 않는 것이 가장 안전해요. "
        "정확한 사실관계를 확인하는 태도가 무엇보다 필요해요."
    )
    body = (
        "## 정리\n\n" + para + "\n\n"
        "![사진](/assets/images/posts/x/photo-1.jpg)\n\n"
        "프롬프트에 따라 작성한 문장입니다."
    )
    out = validate_post.strip_ai_meta_leaks(body)
    assert "팩트 카드" not in out and "임의로 해석하지" not in out
    assert "발표 시점과 실제 시행 시점에" in out
    assert "정확한 사실관계를 확인하는 태도" in out
    assert "![사진](/assets/images/posts/x/photo-1.jpg)" in out  # 이미지 줄은 그대로 둔다
    assert "프롬프트" not in out
    # 남은 문장이 없는 줄은 통째로 사라지고 빈 줄이 3줄 이상 이어지지 않는다.
    assert "\n\n\n" not in out


def test_sanitize_article_strips_ai_meta_phrases_in_all_fields():
    art = validate_post.sanitize_article(
        {
            "title": "적금 금리 안내",
            "description": "프롬프트에 맞춰 쓴 요약입니다.",
            "summary": ["팩트 카드에 근거한 요약입니다.", "최고금리는 10%입니다.", "가입 전 공시를 확인하세요."],
            "body": "## 1. 요약\n\n조건을 확인해요. 작성 지침을 따른 문장이에요.",
        },
        section="trend",
    )
    assert "프롬프트" not in art["description"]
    assert art["summary"][0] == "" and art["summary"][1] == "최고금리는 10%입니다."
    assert "작성 지침" not in art["body"] and "조건을 확인해요" in art["body"]
    assert validate_post.find_ai_meta_leaks(art["body"]) == []


def test_h2_body_bank_mismatch_is_rejected():
    """'## 케이뱅크 적금 …' 아래에 농협은행 문단이 먼저 오면 소제목-본문 불일치로 잡는다."""
    bad = (
        "## 케이뱅크 궁금한 적금 랜덤 우대 방식\n\n"
        "농협은행의 NH1934월복리적금은 기본금리 2.9%에 최고 6.4%를 적용합니다.\n\n"
        "케이뱅크의 궁금한 적금은 입금할 때마다 랜덤 우대금리를 줍니다.\n"
    )
    errs = validate_post.h2_body_mismatch_errors(bad)
    assert any("소제목-본문 불일치" in e and "케이뱅크" in e and "농협은행" in e for e in errs), errs
    good = (
        "## 케이뱅크 궁금한 적금 랜덤 우대 방식\n\n"
        "케이뱅크의 궁금한 적금은 입금할 때마다 랜덤 우대금리를 줍니다.\n\n"
        "농협은행의 NH1934월복리적금은 기본금리 2.9%에 최고 6.4%를 적용합니다.\n"
    )
    assert validate_post.h2_body_mismatch_errors(good) == []
    # 첫 문단이 두 은행을 함께 비교하면 불일치가 아니다.
    compare = "## 케이뱅크 궁금한 적금 랜덤 우대 방식\n\n케이뱅크와 비교하면 농협은행 상품은 기간이 깁니다.\n"
    assert validate_post.h2_body_mismatch_errors(compare) == []
    # 소제목에 은행이 둘 이상이면(비교 소제목) 검사하지 않는다.
    multi = "## 토스뱅크와 케이뱅크 주요 상품 조건\n\n농협은행의 상품입니다.\n"
    assert validate_post.h2_body_mismatch_errors(multi) == []
    # 일반 명칭(지방은행)은 기관으로 세지 않는다.
    generic = "## 수협은행 및 지방은행 특판 조건\n\n농협은행 상품 설명입니다.\n"
    assert validate_post.h2_body_mismatch_errors(generic) == ["소제목-본문 불일치: '수협은행 및 지방은행 특판 조건' 소제목 아래 첫 문단이 "
                                                           "다른 은행(농협은행) 이야기로 시작합니다 — 소제목에 쓴 '수협은행' 내용을 "
                                                           "바로 아래에 쓰거나 소제목을 본문에 맞게 고치세요."]


def test_validate_text_reports_h2_body_mismatch(sample, constants):
    front, body = sample
    sec = (
        "## 7. 케이뱅크 궁금한 적금 랜덤 우대\n\n"
        "농협은행의 NH1934월복리적금은 기본금리 2.9%에 최고 6.4%를 적용합니다.\n\n"
        "케이뱅크의 궁금한 적금은 입금할 때마다 랜덤 우대금리를 줍니다.\n\n"
    )
    body2 = body.replace("## 자주 묻는 질문 (FAQ)", sec + "## 자주 묻는 질문 (FAQ)")
    errs = _errs(front, body2, constants)
    assert any("소제목-본문 불일치" in e and "케이뱅크" in e for e in errs), errs


def test_sanitize_light_cliches_by_tone():
    """'제공합니다'·'물론' 같은 가벼운 표현은 톤에 맞게 자동 치환한다."""
    src = "은행이 우대 이율을 제공합니다. 물론, 조건을 채워야 합니다."
    assert validate_post.sanitize_ai_cliches(src, "hamnida") == (
        "은행이 우대 이율을 알려드립니다. 조건을 채워야 합니다.")
    assert validate_post.sanitize_ai_cliches(src, "haeyo") == (
        "은행이 우대 이율을 알려드려요. 조건을 채워야 합니다.")
    # '~은 물론 ~도' 구성은 자연스러운 한국어라 건드리지 않는다.
    keep = "영업점 방문은 물론 인터넷으로도 가입합니다."
    assert validate_post.sanitize_ai_cliches(keep, "hamnida") == keep
    art = validate_post.sanitize_article(
        {"title": "t", "description": "설명을 제공합니다", "summary": ["혜택을 제공합니다"],
         "body": "이 상품은 우대금리를 제공합니다."}, section="schedule")
    assert "제공합니다" not in art["description"] + art["summary"][0] + art["body"]
    assert "알려드립니다" in art["body"]


def test_min_chars_relaxed_thresholds():
    assert validate_post.MIN_CHARS == {
        "calendar": 1800, "subsidy": 1800, "schedule": 1800, "trend": 1800,
        "tools": 1600, "fortune": 1600,
    }


def test_body_below_relaxed_floor_is_rejected(sample, constants):
    front, body = sample
    short = "## 1. 요약\n\n" + "이 문장은 분량 확인용 짧은 본문입니다. " * 20
    errs = _errs(front, short, constants)
    assert any("최소 기준 1600자" in e for e in errs), errs


def test_body_between_1600_and_2000_passes_tools_floor(sample, constants):
    """예전 하한(2,000자)에는 못 미쳐도 새 하한(1,600자)을 넘으면 분량 오류는 없다."""
    front, body = sample
    content_body, faq = validate_post.split_faq(body)
    n = validate_post.plain_len(content_body)
    assert n > 1700, n
    # 본문을 문단 단위로 잘라 1,700자 안팎으로 줄이고 FAQ를 다시 붙인다.
    kept: list[str] = []
    for para in content_body.split("\n\n"):
        if validate_post.plain_len("\n\n".join(kept + [para])) > 1700:
            break
        kept.append(para)
    trimmed = "\n\n".join(kept)
    new_len = validate_post.plain_len(trimmed)
    assert 1600 <= new_len < 2000, new_len
    faq_block = "\n\n## 자주 묻는 질문\n\n" + "\n\n".join(
        f"### Q{i}. 질문인가요?\n답변 문장입니다." for i in range(1, 4))
    errs = _errs(front, trimmed + faq_block, constants)
    assert not any("본문 분량" in e for e in errs), errs


def test_requires_structure_and_description_length(sample, constants):
    front, body = sample
    body = "본문만 있는 글입니다."
    errs = _errs(front, body, constants)
    assert any("소제목" in e for e in errs)
    assert any("구조화 데이터" in e for e in errs)
    front2, body2 = sample
    front2["description"] = "짧은 설명"
    assert any("설명 길이" in e for e in _errs(front2, body2, constants))


def test_year_inferred_from_title_without_front_year(sample, constants):
    front, body = sample
    del front["year"]
    body += "\n2026년 최저임금은 10,320원입니다.\n"
    errs = _errs(front, body, constants)
    assert any("이전 연도 값" in e for e in errs)


def test_draft_blocked(sample, constants):
    front, body = sample
    front["draft"] = "true"
    assert any("draft" in e for e in _errs(front, body, constants))


def test_blocks_invented_image_directive(sample, constants):
    """본문에 임의 이미지 지시줄(/assets/images/posts/lead-image.png 등)을 넣으면 명확히 반려한다."""
    front, body = sample
    body += "\n![임의 대표 이미지](/assets/images/posts/lead-image.png)\n"
    errs = _errs(front, body, constants)
    assert any("파일이 없습니다" in e and "임의 이미지 줄" in e for e in errs), errs


def test_cli_exit_codes(tmp_path, capsys):
    assert validate_post.main([str(SAMPLE)]) == 0
    bad = tmp_path / "bad.md"
    bad.write_text(
        SAMPLE.read_text(encoding="utf-8") + "\n2026년 최저임금은 10,320원입니다.\n",
        encoding="utf-8",
    )
    assert validate_post.main([str(bad)]) == 1
    out = capsys.readouterr().out
    assert "[FAIL]" in out and "이전 연도 값" in out


def test_h2_spacing_over_450_is_not_rejected(sample, constants):
    """2026-12-26 지시: H2 사이 글자 수 제한은 권장일 뿐 반려하지 않는다."""
    front, body = sample
    pad = "구간 분량이 길어져도 소제목 길이 제한으로 반려하지 않는지 확인합니다."
    out: list[str] = []
    for line in body.splitlines():
        out.append(line)
        if line.startswith("## ") and "자주 묻는 질문" not in line:
            out.extend(["", pad, "", pad, "", pad])
    body2 = "\n".join(out) + "\n"
    content_body, _ = validate_post.split_faq(body2)
    assert validate_post.h2_median_chars(content_body) > validate_post.H2_MEDIAN_RANGE[1]
    errs = _errs(front, body2, constants)
    assert not any("중앙값" in e for e in errs), errs
    assert errs == [], errs


def test_iter_post_files_finds_sample():
    files = validate_post.iter_post_files()
    assert SAMPLE in files


def test_requires_summary_three_lines(sample, constants):
    front, body = sample
    front2 = dict(front)
    front2.pop("summary", None)
    assert any("summary" in e for e in _errs(front2, body, constants))
    front3 = dict(front)
    front3["summary"] = ["한 줄", "두 줄"]
    assert any("summary" in e for e in _errs(front3, body, constants))
    front4 = dict(front)
    front4["summary"] = ["가" * 61, "나", "다"]
    assert any("summary" in e for e in _errs(front4, body, constants))


def test_blocks_plain_declarative_ending(sample, constants):
    front, body = sample
    body2 = body.replace(
        "사업의 종류별 구분 없이 모든 사업장에 같은 금액이 적용됩니다.",
        "사업의 종류별 구분 없이 모든 사업장에 같은 금액이 적용된다.",
    )
    errs = _errs(front, body2, constants)
    assert any("평서형" in e for e in errs), errs


def test_allows_tone_exempt_block(sample, constants):
    front, body = sample
    exempt = "<!-- tone-exempt:start -->\n법령 문구를 그대로 옮긴다.\n<!-- tone-exempt:end -->\n\n"
    body2 = body.replace("## 2. 월 환산액", exempt + "## 2. 월 환산액")
    assert not any("평서형" in e for e in _errs(front, body2, constants))
    body3 = body.replace("## 2. 월 환산액", "> [법령] 이 조문은 그대로 인용한다.\n\n## 2. 월 환산액")
    assert not any("평서형" in e for e in _errs(front, body3, constants))


def test_blocks_tone_mixing_on_trend(sample, constants):
    front, _ = sample
    body = (
        "## 1. 소개\n\n이 문장은 합니다체로 씁니다.\n\n"
        "## 2. 내용\n\n이 문장은 해요체로 써요.\n\n"
        "## 3. 정리\n\n이 문장도 해요체로 써요.\n\n"
        "## 자주 묻는 질문\n\n### Q1. 질문인가요?\n답변은 합니다체로 씁니다.\n"
    )
    errs = _errs(front, body, constants, section="trend")
    assert any("어미 톤 혼용" in e for e in errs), errs


def test_blocks_missing_official_link_and_few_faq(sample, constants):
    import re
    front, body = sample
    body2 = re.sub(r"\[([^\]]+)\]\(https://[^)]+\)", r"\1", body)
    assert any("공식 출처 https 링크" in e for e in _errs(front, body2, constants))
    cut = body.split("### Q2.")[0]
    assert any("FAQ 항목" in e for e in _errs(front, cut, constants))


# ---------------------------------------------------------------------------
# 2026-12-27 보완: 본문 유사도 중복 차단(rapidfuzz token_set_ratio ≥ 85.0)
# ---------------------------------------------------------------------------

def _write_post(root: Path, section: str, slug: str, body: str) -> Path:
    d = root / "content" / section
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{slug}.md"
    p.write_text(f'---\ntitle: "테스트 글 제목입니다"\n---\n\n{body}', encoding="utf-8")
    return p


def test_body_similarity_blocks_near_duplicate_and_excludes_self(sample, tmp_path):
    root = tmp_path / "site"
    body = sample[1]
    _write_post(root, "tools", "existing-post", body)
    # 날짜만 바꿔 재발행한 것처럼 거의 같은 본문 → 차단
    dup = body.replace("2027년", "2028년").replace("2026년", "2027년")
    errs = validate_post.body_similarity_errors(dup, section="tools", name="new-post", root=root)
    assert any("본문 유사도 중복" in e and "existing-post" in e for e in errs), errs
    # 자기 자신 파일(확장자 유무 모두)은 비교 대상에서 제외 — 기발행 글 재검증이 자기 자신과 막히지 않는다
    assert validate_post.body_similarity_errors(body, section="tools", name="existing-post", root=root) == []
    assert validate_post.body_similarity_errors(body, section="tools", name="existing-post.md", root=root) == []
    # 무관한 본문은 오탐 없음
    other = "## 다른 주제 안내\n\n" + "서로 다른 내용의 문장을 길게 적어 채웁니다. " * 60
    assert validate_post.body_similarity_errors(other, section="tools", name="other-post", root=root) == []
    # 다른 섹션은 같은 slug라도 별개 파일 — 자기 제외는 section+slug가 둘 다 같을 때만
    _write_post(root, "fortune", "existing-post", other)
    errs_other_section = validate_post.body_similarity_errors(body, section="fortune", name="existing-post", root=root)
    assert any("본문 유사도 중복" in e and "existing-post" in e for e in errs_other_section), errs_other_section


def test_validate_text_integrates_body_similarity_gate(sample, constants, tmp_path):
    front, body = sample
    root = tmp_path / "site"
    _write_post(root, "tools", "existing-post", body)
    errs = validate_post.validate_text(front, body, constants, section="tools", name="new-post", root=root)
    assert any("본문 유사도 중복" in e for e in errs), errs
    # 같은 파일 이름이면 자기 자신 제외 → 유사도 오류 없음
    errs_self = validate_post.validate_text(front, body, constants, section="tools", name="existing-post.md", root=root)
    assert not any("본문 유사도" in e for e in errs_self), errs_self
    # 이름 없는 단위 호출(name="")은 기존처럼 유사도 검사를 건너뛴다
    assert not any("본문 유사도" in e for e in _errs(front, body, constants))
    # 임계값 경계: 어휘 절반만 겹치는 본문은 85 미만이라 통과하고, 그 점수보다 낮은 임계에서는 걸린다
    only = "사과 바나나 포도 딸기 수박 참외 복숭아 자두 살구 체리"
    mixed = "사과 바나나 포도 딸기 수박 자동차 기차 비행기 배 버스 지하철 트럭 오토바이 자전거"
    _write_post(root, "calendar", "token-a", f"## 과일\n\n{only * 6}")
    score = validate_post._rf_fuzz.token_set_ratio(
        validate_post.normalize_body_for_similarity(f"## 과일\n\n{mixed * 6}"),
        validate_post.normalize_body_for_similarity(f"## 과일\n\n{only * 6}"))
    assert 40.0 < score < 85.0, score
    cand = f"## 과일\n\n{mixed * 6}"
    assert validate_post.body_similarity_errors(cand, section="calendar", name="token-b", root=root) == []
    assert validate_post.body_similarity_errors(
        cand, section="calendar", name="token-b", root=root, threshold=score - 1.0)


def test_published_posts_have_no_body_similarity_duplicates():
    """이미 발행한 글 29편은 서로 임계 85 미만(실측 최고 76.6) — 기존 글 오탐 0."""
    files = validate_post.iter_post_files()
    assert len(files) >= 29
    for p in files:
        _front, body = parse_front_matter(p.read_text(encoding="utf-8"))
        errs = validate_post.body_similarity_errors(body, section=p.parent.name, name=p.name)
        assert errs == [], errs
