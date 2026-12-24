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
    assert '<div class="table-wrap"><table>' in html
    assert '<td class="num">10,700원</td>' in html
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
