"""2026-12-25 AI 팀 현장 방문 회의 반영분 회귀 테스트(목차·관련 도구·검색 인덱스·허브 FAQ)."""
import json
import shutil

import pytest

from scripts import build as site_build


@pytest.fixture()
def site_root(tmp_path):
    root = tmp_path / "site"
    for name in ("content", "data", "templates", "assets"):
        shutil.copytree(site_build.ROOT / name, root / name)
    (root / "data" / "db.json").write_text(
        json.dumps({"schema": 1, "engine_version": "", "global_hash": "", "pages": {}}), encoding="utf-8"
    )
    return root


def test_add_toc_adds_anchor_ids_and_nav():
    body = "<h2>첫째</h2><p>a</p><h2>둘째</h2><p>b</p><h2>셋째</h2>"
    new_html, toc = site_build.add_toc(body)
    assert 'id="sec-1"' in new_html and 'id="sec-3"' in new_html
    assert 'href="#sec-2"' in toc and "이 글의 목차" in toc
    # h2가 2개 이하면 목차를 만들지 않는다
    small, none = site_build.add_toc("<h2>하나</h2><h2>둘</h2>")
    assert none == "" and small == "<h2>하나</h2><h2>둘</h2>"


def test_pick_related_tools_matches_keywords_and_falls_back():
    site = json.loads((site_build.ROOT / "data" / "site.json").read_text(encoding="utf-8"))
    holiday = site_build.pick_related_tools(
        {"title": "2027년 설날·대보름 날짜", "description": "설 연휴와 공휴일", "body": "설날 연휴와 대체공휴일 안내"}, site)
    assert holiday[0]["href"] == "/tools/holiday-calc/"
    fallback = site_build.pick_related_tools({"title": "무관한 제목", "description": "설명", "body": "본문"}, site)
    assert len(fallback) == 3 and fallback[0]["href"] == "/tools/salary-calc/"


def test_build_emits_search_index_and_hub_faq(site_root):
    site_build.build(site_root)
    idx = json.loads((site_root / "public" / "search-index.json").read_text(encoding="utf-8"))
    assert idx["version"] == 1 and len(idx["items"]) >= 10
    urls = {it["u"] for it in idx["items"]}
    assert "/tools/deposit-calc/" in urls and "/calendar/" in urls
    hub = (site_root / "public" / "calendar" / "index.html").read_text(encoding="utf-8")
    assert 'class="hub-intro"' in hub and "FAQPage" in hub and "캘린더 글 목록" in hub
    article = (site_root / "public" / "calendar" / "2027-lunar-holidays-seollal" / "index.html").read_text(encoding="utf-8")
    assert 'class="toc"' in article and "related-tools" in article and "author-box" in article and "data-share" in article
    assert (site_root / "public" / "assets" / "app.js").is_file()


def test_category_hub_puts_posts_before_related_tools(site_root):
    """카테고리 허브는 소개 → 글 목록 → 함께 쓰면 좋은 도구 → FAQ 순서(도구 허브는 예외)."""
    site_build.build(site_root)
    out = site_root / "public"
    for section in ("calendar", "subsidy", "trend", "schedule"):
        html = (out / section / "index.html").read_text(encoding="utf-8")
        intro = html.index('class="hub-intro"')
        posts = html.index('id="hub-posts-heading"')
        tools = html.index('id="hub-tools-heading"')
        faq = html.index('id="hub-faq-heading"')
        assert intro < posts < tools < faq, f"허브 순서 위반: {section}"

    fortune = (out / "fortune" / "index.html").read_text(encoding="utf-8")
    intro = fortune.index('class="hub-intro"')
    posts = fortune.index('id="fortune-posts-heading"')
    tools = fortune.index('id="fortune-tools-heading"')
    related = fortune.index('id="hub-tools-heading"')
    faq = fortune.index('id="hub-faq-heading"')
    assert intro < posts < tools < related < faq

    tools_hub = (out / "tools" / "index.html").read_text(encoding="utf-8")
    # 도구 허브는 도구 목록이 먼저(기존 순서 유지)
    assert tools_hub.index('id="tools-ready-heading"') < tools_hub.index("도구 가이드")
