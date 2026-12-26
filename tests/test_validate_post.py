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
