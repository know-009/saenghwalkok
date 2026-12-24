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


def test_blocks_ai_cliche_phrase(sample, constants):
    front, body = sample
    body += "\n결론적으로 2027년 최저임금은 10,700원입니다.\n"
    errs = _errs(front, body, constants)
    assert any("AI 상투 문구" in e for e in errs)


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


def test_iter_post_files_finds_sample():
    files = validate_post.iter_post_files()
    assert SAMPLE in files
