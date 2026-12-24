# -*- coding: utf-8 -*-
import markdown_lite as md


def test_front_matter_parse():
    front, body = md.parse_front_matter('---\ntitle: "제목: 콜론"\ndate: 2026-12-24\nyear: 2027\n---\n\n## 소제목\n\n본문\n')
    assert front == {"title": "제목: 콜론", "date": "2026-12-24", "year": "2027"}
    assert body.startswith("\n## 소제목")


def test_renders_table_list_quote_and_links():
    src = """## 제목

문단 **굵게** 와 *기울임* 과 `코드` 그리고 [공식](https://example.com/a?b=1&c=2).

| 구분 | 금액 |
| --- | ---: |
| 시간급 | 10,700원 |

- 항목 하나
- 항목 둘

> **주의**
> - 내용

[내부](/about/) [메일](mailto:a@example.com) [위험](javascript:alert(1))
"""
    html = md.render_markdown(src)
    assert "<h2>제목</h2>" in html
    assert "<strong>굵게</strong>" in html
    assert "<em>기울임</em>" in html
    assert "<code>코드</code>" in html
    assert 'href="https://example.com/a?b=1&amp;c=2"' in html
    assert 'rel="noopener noreferrer nofollow"' in html
    assert '<div class="table-wrap"><table class="table--scroll" data-cols="2">' in html
    assert '<td class="num" data-label="금액"><span class="cell-value">10,700원</span></td>' in html
    assert 'data-label="구분"' in html
    assert "table--cards" not in html
    assert "<ul><li>항목 하나</li><li>항목 둘</li></ul>" in html
    assert "<blockquote>" in html and "<strong>주의</strong>" in html
    assert 'href="/about/"' in html
    assert 'href="mailto:a@example.com"' in html
    assert 'href="javascript:' not in html


def test_escapes_raw_html():
    html = md.render_markdown("<script>alert(1)</script>")
    assert "&lt;script&gt;" in html
    assert "<script>" not in html


def test_front_matter_parses_summary_list():
    front, body = md.parse_front_matter(
        '---\ntitle: "제목"\nsummary:\n  - "대상: 모든 사업장"\n  - "핵심: 10,700원"\n  - "다음: 확인"\nretrieved_at: 2026-12-24\n---\n\n## 소제목\n'
    )
    assert front["summary"] == ["대상: 모든 사업장", "핵심: 10,700원", "다음: 확인"]
    assert front["retrieved_at"] == "2026-12-24"


def test_html_comment_lines_are_hidden():
    html = md.render_markdown("<!-- tone-exempt:start -->\n본문입니다.\n<!-- tone-exempt:end -->\n")
    assert "tone-exempt" not in html
    assert "<p>본문입니다.</p>" in html


def _table(cols: int) -> str:
    header = " | ".join(f"열{i}" for i in range(1, cols + 1))
    sep = " | ".join(":---" for _ in range(cols))
    row = " | ".join(f"값{i}" for i in range(1, cols + 1))
    return f"| {header} |\n| {sep} |\n| {row} |\n"


def test_wide_table_gets_card_template_and_column_count():
    html = md.render_markdown(_table(5))
    assert '<div class="table-wrap table-wrap--cards"><table class="table--cards" data-cols="5">' in html
    # 본문 셀 5개 모두 헤더 텍스트를 data-label로 가진다.
    for i in range(1, 6):
        assert f'data-label="열{i}"' in html
    assert html.count("data-label=") == 5
    assert '<td data-label="열1"><span class="cell-value">값1</span></td>' in html
    # 4열 경계도 카드형이다.
    four = md.render_markdown(_table(4))
    assert 'class="table--cards" data-cols="4"' in four
    assert "table-wrap--cards" in four
    # 2~3열은 가로 스크롤 표를 유지한다.
    for cols in (2, 3):
        small = md.render_markdown(_table(cols))
        assert f'<div class="table-wrap"><table class="table--scroll" data-cols="{cols}">' in small
        assert "table--cards" not in small
        assert small.count("data-label=") == cols


def test_table_data_label_strips_inline_markdown_and_escapes():
    src = (
        '| **구분** | `2027년` | 증감률 "변화" | 비고 |\n'
        "| :--- | :---: | ---: | :--- |\n"
        '| 최저임금 | 10,700원 | 3.68% | [출처](https://example.com) |\n'
    )
    html = md.render_markdown(src)
    assert 'class="table--cards" data-cols="4"' in html
    assert 'data-label="구분"' in html and "<strong>구분</strong>" in html
    assert 'data-label="2027년"' in html and "<code>2027년</code>" in html
    assert 'data-label="증감률 &quot;변화&quot;"' in html
    assert '<td class="num" data-label="증감률 &quot;변화&quot;">' in html
    assert 'data-label="비고"><span class="cell-value"><a href="https://example.com"' in html
