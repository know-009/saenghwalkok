# -*- coding: utf-8 -*-
"""정적 빌드 엔진(증분 빌드·애드센스 비활성·정책 페이지·산출물) 테스트."""
import json
import shutil
from pathlib import Path

import pytest

import build as site_build

REPO = Path(__file__).resolve().parents[1]
SAMPLE_REL = Path("content/tools/2027-minimum-wage.md")


@pytest.fixture()
def site_root(tmp_path):
    root = tmp_path / "site"
    for name in ("content", "data", "templates", "assets"):
        shutil.copytree(REPO / name, root / name)
    (root / "data" / "db.json").write_text(
        json.dumps({"schema": 1, "engine_version": "", "global_hash": "", "pages": {}}), encoding="utf-8"
    )
    return root


def test_full_build_outputs(site_root):
    stats = site_build.build(site_root)
    out = site_root / "public"
    assert stats["built"] == stats["total_pages"] > 0
    assert stats["skipped"] == 0

    expected = [
        "index.html",
        "404.html",
        "robots.txt",
        "sitemap.xml",
        "llms.txt",
        "assets/style.css",
        "assets/favicon.svg",
        "data/saju_table.json",
        "about/index.html",
        "privacy/index.html",
        "terms/index.html",
        "disclaimer/index.html",
        "contact/index.html",
        "tools/2027-minimum-wage/index.html",
        "tools/deposit-calc/index.html",
        "calendar/index.html",
        "subsidy/index.html",
        "trend/index.html",
        "schedule/index.html",
        "fortune/index.html",
        "fortune/daily/index.html",
        "fortune/saju/index.html",
        "fortune/dream/index.html",
        "tools/index.html",
    ]
    for rel in expected:
        assert (out / rel).is_file(), f"누락: {rel}"

    home = (out / "index.html").read_text(encoding="utf-8")
    assert "생활콕" in home
    assert 'href="/calendar/"' in home
    assert 'href="/tools/"' in home
    assert 'rel="canonical" href="https://koktip.com/"' in home
    assert "10,700" in home  # 확정 정보 스트립

    article = (out / "tools/2027-minimum-wage/index.html").read_text(encoding="utf-8")
    assert "고용노동부 고시 제2026-60호" in article
    assert 'type="application/ld+json"' in article
    assert "BreadcrumbList" in article
    assert "공식 출처" in article

    robots = (out / "robots.txt").read_text(encoding="utf-8")
    assert "Sitemap: https://koktip.com/sitemap.xml" in robots
    sitemap = (out / "sitemap.xml").read_text(encoding="utf-8")
    assert "https://koktip.com/tools/2027-minimum-wage/" in sitemap
    assert "https://koktip.com/about/" in sitemap
    assert "/404.html" not in sitemap
    assert "https://koktip.com/fortune/" in sitemap  # 콘텐츠·도구를 갖춘 허브는 색인
    assert "https://koktip.com/fortune/saju/" in sitemap
    assert "https://koktip.com/tools/deposit-calc/" in sitemap
    llms = (out / "llms.txt").read_text(encoding="utf-8")
    assert "# 생활콕" in llms and "## 주요 섹션" in llms and "10,700원" in llms
    assert "## 무료 도구" in llms and "/fortune/saju/" in llms and "/tools/deposit-calc/" in llms

    # 도구 페이지: 접근성 규격·사주·꿈해몽·계산기 흔적
    saju = (out / "fortune/saju/index.html").read_text(encoding="utf-8")
    assert "tool-panel" in saju and 'aria-live="polite"' in saju and "/data/saju_table.json" in saju
    deposit = (out / "tools/deposit-calc/index.html").read_text(encoding="utf-8")
    assert "15.4%" in deposit and "9.9%" in deposit and "aria-describedby" in deposit and "inputmode" in deposit
    dream = (out / "fortune/dream/index.html").read_text(encoding="utf-8")
    assert "돼지" in dream and "dream-list" in dream


def test_hub_tools_links(site_root):
    site_build.build(site_root)
    out = site_root / "public"
    home = (out / "index.html").read_text(encoding="utf-8")
    assert 'href="/tools/deposit-calc/"' in home
    assert 'href="/fortune/saju/"' in home
    fortune = (out / "fortune/index.html").read_text(encoding="utf-8")
    assert 'href="/fortune/daily/"' in fortune and 'href="/fortune/saju/"' in fortune and 'href="/fortune/dream/"' in fortune
    tools = (out / "tools/index.html").read_text(encoding="utf-8")
    assert "지금 쓸 수 있는 도구" in tools and 'href="/tools/deposit-calc/"' in tools


def test_empty_hub_is_noindex(site_root):
    # 빈 허브(글 0개·도구 없음)만 noindex·사이트맵 제외. 콘텐츠·도구가 있는 허브는 index.
    for p in (site_root / "content" / "calendar").glob("*.md"):
        p.unlink()
    site_build.build(site_root)
    out = site_root / "public"
    calendar = (out / "calendar/index.html").read_text(encoding="utf-8")
    assert 'content="noindex,follow"' in calendar
    assert "첫 글을 준비하고 있습니다" in calendar
    sitemap = (out / "sitemap.xml").read_text(encoding="utf-8")
    assert "https://koktip.com/calendar/" not in sitemap
    fortune = (out / "fortune/index.html").read_text(encoding="utf-8")
    assert 'content="index,follow"' in fortune  # 도구·콘텐츠를 갖춘 운세 허브
    tools = (out / "tools/index.html").read_text(encoding="utf-8")
    assert 'content="index,follow"' in tools
    assert "지금 쓸 수 있는 도구" in tools
    # 모든 도구가 열려('무료 도구') '제공 예정 도구'·'준비 중' 배지가 사라졌다.
    assert "제공 예정 도구" not in tools and "준비 중" not in tools


def test_ads_disabled_before_approval(site_root):
    site_build.build(site_root)
    out = site_root / "public"
    for rel in ("index.html", "tools/2027-minimum-wage/index.html", "about/index.html"):
        html = (out / rel).read_text(encoding="utf-8")
        assert 'class="adsbygoogle ad-slot"' not in html
        assert "광고 슬롯 비활성" in html
        assert "ca-pub-4627018129498813" in html
    assert "pub-4627018129498813" in (out / "ads.txt").read_text(encoding="utf-8")
    css = (out / "assets/style.css").read_text(encoding="utf-8")
    assert "word-break: keep-all" in css
    assert "overflow-wrap: anywhere" in css
    assert "min-height: 250px" in css


def test_ads_enabled_toggle(site_root):
    site_json = site_root / "data" / "site.json"
    site = json.loads(site_json.read_text(encoding="utf-8"))
    site["ads_enabled"] = True
    site["adsense_client"] = "ca-pub-1234567890123456"
    site_json.write_text(json.dumps(site, ensure_ascii=False, indent=2), encoding="utf-8")
    site_build.build(site_root)
    html = (site_root / "public/index.html").read_text(encoding="utf-8")
    assert "pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=ca-pub-1234567890123456" in html
    assert 'class="adsbygoogle ad-slot"' in html


def test_policy_pages_content(site_root):
    site_build.build(site_root)
    out = site_root / "public"
    about = (out / "about/index.html").read_text(encoding="utf-8")
    assert "편집 원칙" in about and "공식 출처 우선" in about
    privacy = (out / "privacy/index.html").read_text(encoding="utf-8")
    assert "서버로 전송되거나 저장되지 않습니다" in privacy
    assert "사주" in privacy and "쿠키" in privacy
    terms = (out / "terms/index.html").read_text(encoding="utf-8")
    assert "이용약관" in terms and "준거법" in terms
    disclaimer = (out / "disclaimer/index.html").read_text(encoding="utf-8")
    assert "금융·세무·법률·복지" in disclaimer and "운세" in disclaimer
    contact = (out / "contact/index.html").read_text(encoding="utf-8")
    assert "github.com/know-009/saenghwalkok/issues" in contact and "문의" in contact
    email = json.loads((site_root / "data/site.json").read_text(encoding="utf-8"))["contact"]["email"]
    assert email and email in contact and f"mailto:{email}" in contact


def test_incremental_build_skips_unchanged(site_root):
    first = site_build.build(site_root)
    assert first["built"] == first["total_pages"]
    second = site_build.build(site_root)
    assert second["built"] == 0
    assert second["skipped"] == second["total_pages"]

    db = json.loads((site_root / "data/db.json").read_text(encoding="utf-8"))
    assert db["engine_version"] == site_build.ENGINE_VERSION
    assert db["global_hash"]
    assert "index.html" in db["pages"]


def test_incremental_rebuilds_only_changed_article(site_root):
    site_build.build(site_root)
    post = site_root / SAMPLE_REL
    post.write_text(post.read_text(encoding="utf-8") + "\n## 6. 추가 안내\n\n추가 문단입니다.\n", encoding="utf-8")
    stats = site_build.build(site_root)
    # 글 본문만 바뀌면 해당 글 1페이지만 재생성(홈·허브 목록은 메타가 같아 스킵)
    assert stats["built"] == 1, stats
    html = (site_root / "public/tools/2027-minimum-wage/index.html").read_text(encoding="utf-8")
    assert "추가 문단입니다." in html


def test_full_flag_rebuilds_all(site_root):
    site_build.build(site_root)
    stats = site_build.build(site_root, full=True)
    assert stats["built"] == stats["total_pages"]


def test_deleted_post_is_removed(site_root):
    site_build.build(site_root)
    out = site_root / "public"
    assert (out / "tools/2027-minimum-wage/index.html").exists()
    (site_root / SAMPLE_REL).unlink()
    stats = site_build.build(site_root)
    assert stats["removed"] >= 1
    assert not (out / "tools/2027-minimum-wage/index.html").exists()
    assert not (out / "tools/2027-minimum-wage").exists()
    sitemap = (out / "sitemap.xml").read_text(encoding="utf-8")
    assert "https://koktip.com/tools/2027-minimum-wage/" not in sitemap
    # 도구 페이지가 남아 있으므로 도구 허브는 계속 색인된다
    tools = (out / "tools/index.html").read_text(encoding="utf-8")
    assert 'content="index,follow"' in tools


def test_validation_failure_stops_build(site_root):
    bad = site_root / "content" / "tools" / "bad-post.md"
    bad.write_text(
        "---\n"
        'title: "2027년 최저임금 잘못된 안내 글"\n'
        'description: "2027년 최저임금을 잘못된 이전 연도 값으로 안내하는 테스트용 글입니다. 빌드가 멈춰야 합니다."\n'
        "date: 2026-12-24\nupdated: 2026-12-24\nyear: 2027\n"
        "source_org: 고용노동부\nsource_url: https://www.law.go.kr\nretrieved_at: 2026-12-24\n---\n\n"
        "## 1. 잘못된 값\n\n2027년 최저임금은 10,320원입니다.\n\n- 항목\n"
        + "내용 " * 20 + "\n",
        encoding="utf-8",
    )
    with pytest.raises(site_build.BuildError) as ei:
        site_build.build(site_root)
    assert "이전 연도 값" in str(ei.value)


def test_clean_build_removes_stale_files(site_root):
    out = site_root / "public"
    out.mkdir()
    (out / "stale.html").write_text("old", encoding="utf-8")
    stats = site_build.build(site_root, clean=True)
    assert not (out / "stale.html").exists()
    assert stats["built"] == stats["total_pages"]


def test_article_renders_p0_blocks(site_root):
    """벤치마크 P0: 3줄 요약 박스·기준일 메타·FAQ 아코디언+FAQPage·출처 박스."""
    site_build.build(site_root)
    html = (site_root / "public/tools/2027-minimum-wage/index.html").read_text(encoding="utf-8")
    assert 'class="callout callout--tip summary-box"' in html
    assert "<strong class=\"callout-title\">핵심 요약</strong>" in html
    assert html.count("<li>") >= 3
    for needle in ("기준일 2026-12-24", "재검토일 2027-01-31", "발행기관 고용노동부", "fact-meta"):
        assert needle in html, needle
    assert 'class="faq-box"' in html and "<details>" in html and "<summary>" in html
    assert '"@type":"FAQPage"' in html
    assert '"@type":"Question"' in html
    # 본문 하단 출처 박스: URL·확인일·재검토일
    assert 'class="source-box"' in html
    assert "https://www.law.go.kr/admRulInfoP.do?admRulSeq=2100000283564" in html
    assert "자료 확인일: 2026-12-24" in html and "재검토 예정일: 2027-01-31" in html
    # FAQ 원문이 본문 h3로 중복 출력되지 않는다
    assert "<h3>Q1." not in html


def test_home_has_quick_tool_entry(site_root):
    site_build.build(site_root)
    home = (site_root / "public/index.html").read_text(encoding="utf-8")
    assert "지금 많이 찾는" in home
    assert 'id="quick-heading"' in home
    assert 'href="/tools/deposit-calc/"' in home and 'href="/fortune/saju/"' in home
    assert 'href="/fortune/daily/"' in home and 'href="/fortune/dream/"' in home


def test_bojogeum24_table_uses_responsive_card_template(site_root):
    """5열 표는 모바일 카드형 템플릿(data-cols·data-label·table--cards)으로 렌더링된다."""
    site_build.build(site_root)
    html = (site_root / "public/subsidy/bojogeum24-2026-benefits/index.html").read_text(encoding="utf-8")
    assert '<div class="table-wrap table-wrap--cards"><table class="table--cards" data-cols="5">' in html
    for label in ("제도명", "소관 부처", "지원 대상", "주요 내용", "신청 기한"):
        assert f'data-label="{label}"' in html, label
    assert html.count('data-label="제도명"') == 5  # 본문 행 5개
    assert '<td data-label="제도명"><span class="cell-value">청년일자리도약장려금</span></td>' in html


def test_tool_pages_have_meta_and_default_result(site_root):
    site_build.build(site_root)
    deposit = (site_root / "public/tools/deposit-calc/index.html").read_text(encoding="utf-8")
    assert 'class="result-card result-card--success tool-summary"' in deposit
    assert 'id="tool-summary-value"' in deposit and "10,296,100원" in deposit
    assert 'class="post-meta tool-meta"' in deposit and "기준일 2026.12.24" in deposit
    assert "금융감독원 금융상품한눈에" in deposit and "국세청" in deposit
    assert "세금은 원 단위 미만을 버림(절사)" in deposit
    assert "근사값" in deposit and "실제 은행" in deposit
    saju = (site_root / "public/fortune/saju/index.html").read_text(encoding="utf-8")
    assert "tool-summary-value" in saju and "壬申 己酉 丙申 甲午" in saju
    assert "23시(자시) 일주 전환 정책" in saju and "조자시설" in saju
    daily = (site_root / "public/fortune/daily/index.html").read_text(encoding="utf-8")
    assert "tool-summary-value" in daily and "壬申일" in daily
    dream = (site_root / "public/fortune/dream/index.html").read_text(encoding="utf-8")
    assert "tool-summary-value" in dream and "24개 상징" in dream


def test_indexnow_key_file_is_copied_to_site_root(site_root):
    stats = site_build.build(site_root)
    key = json.loads((site_root / "data" / "indexnow.json").read_text(encoding="utf-8"))["key"]
    kf = site_root / "public" / f"{key}.txt"
    assert kf.is_file()
    assert kf.read_text(encoding="utf-8").strip() == key
    assert stats["static_written"] >= 1


def test_home_redesign_structure_and_dark_mode(site_root):
    """홈 '사람손' 리디자인(2026-12-30): 에디터 바·매거진 히어로·도구 8종·오늘 챙길 것·다크모드."""
    site_build.build(site_root)
    home = (site_root / "public" / "index.html").read_text(encoding="utf-8")
    assert '<body class="home">' in home
    assert 'class="editor-bar"' in home
    assert 'class="hero-mag"' in home
    assert 'class="pick-badge"' in home and "오늘의 PICK" in home
    assert 'id="today-heading"' in home
    assert 'class="revisit"' in home and 'id="revisit-heading"' in home
    assert 'class="dday-list"' in home and "D-" in home
    # 12띠 표가 파싱되면 12개 그리드, 표 형식이 조금 달라 파싱이 안 되면 정상 폴백 카드도 허용한다.
    # (운세 글 한 편의 표 모양 때문에 다른 발행 글이 통째로 폐기되지 않도록 완화)
    has_zodiac_grid = 'class="zodiac-grid"' in home and home.count('class="zodiac-item') >= 12
    has_fortune_fallback = (
        'class="fortune-card fortune-card--fallback"' in home
        and "오늘의 띠별 한 줄 운세" in home
        and "오늘의 띠별 운세 보러 가기" in home
        and 'href="/fortune/daily/"' in home
    )
    assert 'class="fortune-card' in home
    assert has_zodiac_grid or has_fortune_fallback
    assert home.count('class="tool-card tone-') == 8
    assert 'id="search-modal"' in home and 'data-search-open' in home
    # 기존 필수 보존 요소(애드센스·GA4·푸터 링크)
    assert "pub-4627018129498813" in home and "G-61HXGV90TV" in home
    for href in ("/about/", "/privacy/", "/terms/", "/disclaimer/", "/contact/", "/sitemap.xml", "/llms.txt"):
        assert f'href="{href}"' in home
    css = (site_root / "assets" / "style.css").read_text(encoding="utf-8")
    assert "@media (prefers-color-scheme: dark)" in css
    assert ".home .tone-blue" in css and "--paper: #141517" in css
    assert "base_home.html" in site_build.TEMPLATE_FILES


def test_parse_fortune_rows_tolerates_markdown_variants():
    """12띠 표 파서: **강조**·공백·괄호·접미사·빈 등급·5열 이상 표를 모두 견딘다."""
    body = """
## 12띠별 운세 등급 및 총운 요약표
| 띠 | 일진 관계 | 등급 | 총운 요약 |
| :--- | :---: | :---: | :--- |
| **쥐띠(子)** | 무난 | **보통** | 일정 무난, 반복 정리 집중 |
| 소띠 | 무난 |  | 평온한 흐름, 고정비 점검 |
| 호랑이 띠 (寅) | 같은 띠 | 소길 | 중심 잡기, 가벼운 약속 |
| 토끼띠생 | 무난 | 주의 | 부드러운 화합, 표현 필요 |
"""
    rows = site_build._parse_fortune_rows(body)
    by_name = {r["name"]: r for r in rows}
    assert set(by_name) == {"쥐띠", "소띠", "호랑이띠", "토끼띠"}
    assert by_name["쥐띠"]["grade"] == "보통"
    assert by_name["쥐띠"]["summary"] == "일정 무난, 반복 정리 집중"
    assert by_name["소띠"]["grade"] == ""  # 등급이 비어도 행을 버리지 않는다
    assert by_name["소띠"]["summary"] == "평온한 흐름, 고정비 점검"
    assert by_name["호랑이띠"]["grade"] == "소길"
    assert by_name["토끼띠"]["grade"] == "주의"


def test_parse_fortune_rows_handles_five_plus_columns():
    """열이 5개 이상이어도 머리글 열 위치(또는 첫 4열)로 파싱한다."""
    five_cols = """
| 띠 | 일진 관계 | 등급 | 총운 요약 | 추천 행동 |
| --- | --- | --- | --- | --- |
| 쥐띠 | 무난 | 보통 | 무난한 하루 | 정리하기 |
| 소띠 | 삼합 | 길 | 좋은 흐름 | 연락하기 |
"""
    rows = site_build._parse_fortune_rows(five_cols)
    assert [r["name"] for r in rows] == ["쥐띠", "소띠"]
    assert rows[1]["grade"] == "길" and rows[1]["summary"] == "좋은 흐름"

    reordered = """
| 띠 | 총운 요약 | 일진 관계 | 등급 | 비고 |
| --- | --- | --- | --- | --- |
| **용띠(辰)** | 새 시작에 좋아요 | 삼합 | 대길 | - |
"""
    assert site_build._parse_fortune_rows(reordered) == [
        {"name": "용띠", "grade": "대길", "summary": "새 시작에 좋아요"}
    ]

    no_header = """
| 원숭이띠 | 충(沖) | 신중 | 변동 주의 | 논쟁 피하기 |
"""
    assert site_build._parse_fortune_rows(no_header) == [
        {"name": "원숭이띠", "grade": "신중", "summary": "변동 주의"}
    ]
