# -*- coding: utf-8 -*-
"""수집기 파서·비밀값 마스킹 오프라인 테스트."""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO / "scripts"))

from collectors import common, gov24, keyless  # noqa: E402


def test_sanitize_masks_secret_and_query_params():
    common.register_secret("SUPER_SECRET_KEY_123")
    s = common.sanitize("url?serviceKey=SUPER_SECRET_KEY_123&x=1 and SUPER_SECRET_KEY_123")
    assert "SUPER_SECRET_KEY_123" not in s
    assert "[secret]" in s
    s2 = common.sanitize("https://example.com/api?auth=abc123&crtfc_key=zzz")
    assert "abc123" not in s2 and "zzz" not in s2


def test_clean_text_strips_tags_and_spaces():
    assert common.clean_text("<b>안녕</b>\n  세상 &amp; 모두") == "안녕 세상 & 모두"
    assert common.clip("가" * 50, 10).endswith("…")


def test_parse_gov24_fields():
    item = {
        "서비스ID": "S1", "서비스명": "테스트 지원금 " * 20, "서비스목적요약": "요약",
        "지원대상": "청년", "지원내용": "내용", "신청기한": "상시신청", "소관기관명": "고용노동부",
        "상세조회URL": "https://example.com", "수정일시": "2026-12-24",
    }
    picked = gov24._pick(item)
    assert picked["id"] == "S1" and picked["org"] == "고용노동부" and picked["deadline"] == "상시신청"
    assert len(picked["name"]) <= 91


def test_parse_ipo38_table():
    html = """
    <table><tr><td>종목명</td><td>공모주일정</td><td>확정공모가</td><td>희망공모가</td><td>청약경쟁률</td><td>주간사</td></tr>
    <tr><td>가나다</td><td>2027.01.11~01.12</td><td>-</td><td>2,000~2,000</td><td></td><td>BNK투자증권</td></tr>
    <tr><td>안내</td><td>-</td><td>-</td><td>-</td><td></td><td>-</td></tr></table>
    """
    rows = keyless.parse_ipo38(html)
    assert len(rows) == 1
    assert rows[0]["name"] == "가나다" and rows[0]["schedule"] == "2027.01.11~01.12"
    assert rows[0]["sponsor"] == "BNK투자증권"


def test_parse_korea_list_html():
    html = """
    <ul><li>
      <a href="/briefing/pressReleaseView.do?newsId=123&amp;pageIndex=1">
        <span class="text"><strong>보도자료 제목</strong>
        <span class="lead"> 핵심 요약 내용입니다. </span>
        <span class="source"><span>2026.12.24</span><span>고용노동부</span></span></span>
      </a></li>
      <li><a href="/other.do">무시</a></li></ul>
    """
    items = keyless._parse_korea_list(html, "pressReleaseView.do")
    assert len(items) == 1
    assert items[0]["title"] == "보도자료 제목"
    assert items[0]["url"] == "https://www.korea.kr/briefing/pressReleaseView.do?newsId=123"
    assert items[0]["date"] == "2026.12.24"
    assert "고용노동부" in items[0]["dept"] and "핵심 요약" in items[0]["summary"]


def test_topic_filter_matches_life_finance_it():
    assert "금리" in keyless._match_topics("한국은행 기준금리 동결")
    assert "AI" in keyless._match_topics("AI 반도체 투자 확대")
    assert keyless._match_topics("연예인 결혼 소식") == []
