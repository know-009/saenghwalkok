# -*- coding: utf-8 -*-
"""디자인 시스템 표준 회귀 테스트 (docs/DESIGN_SYSTEM.md ↔ assets/style.css ↔ templates)."""
import json
import re
import shutil
from pathlib import Path

import pytest

import build as site_build

REPO = Path(__file__).resolve().parents[1]
CSS = (REPO / "assets" / "style.css").read_text(encoding="utf-8")
DOC = (REPO / "docs" / "DESIGN_SYSTEM.md").read_text(encoding="utf-8")

REQUIRED_TOKENS = [
    "--color-primary", "--color-primary-dark", "--color-primary-soft", "--color-primary-line",
    "--color-accent", "--color-accent-soft", "--color-accent-line",
    "--color-text", "--color-text-sub", "--color-muted", "--color-line", "--color-line-strong",
    "--color-bg", "--color-bg-soft", "--color-bg-muted",
    "--color-success", "--color-warning", "--color-danger", "--color-info", "--color-focus",
    "--font-sans", "--text-xs", "--text-sm", "--text-md", "--text-base", "--text-lg",
    "--text-xl", "--text-2xl", "--text-3xl", "--text-4xl",
    "--space-1", "--space-2", "--space-3", "--space-4", "--space-5", "--space-6", "--space-7", "--space-8",
    "--radius-xs", "--radius-sm", "--radius-md", "--radius-lg", "--radius-full",
    "--shadow-sm", "--shadow-md", "--container-max", "--tap-min",
    "--bp-desktop", "--z-base", "--z-overlay", "--z-skip-link",
    "--duration-fast", "--duration-base", "--ease-standard",
    # M1 호환 별칭
    "--primary", "--primary-dark", "--primary-soft", "--accent", "--accent-soft",
    "--text", "--text-sub", "--muted", "--line", "--bg", "--bg-soft",
    "--danger", "--danger-soft", "--radius", "--shadow",
]

REQUIRED_CLASSES = [
    ".btn", ".btn-primary", ".btn-ghost", ".btn-sm", ".btn-block",
    ".info-banner", ".info-banner--fact", ".info-banner--notice", ".info-banner--warn", ".info-banner--danger",
    ".callout", ".callout--tip", ".callout--warn", ".callout--danger", ".callout-title",
    ".card", ".card-title", ".card-desc", ".badge", ".badge-wait",
    ".post-list", ".post-item", ".table-wrap", ".table-wrap--cards", ".table--cards", ".table--scroll", ".cell-value", ".source-box", ".faq-box", ".disclaimer-note", ".related",
    ".tool-panel", ".tool-title", ".field", ".input", ".select", ".textarea", ".hint", ".error",
    ".check-field", ".tool-actions", ".result-card", ".result-label", ".result-value", ".result-sub",
    ".result-row", ".tool-note", ".ad-slot", ".site-footer",
]

DOC_SECTIONS = [
    "브랜드 원칙", "디자인 토큰", "색상 팔레트", "타이포그래피", "간격·그리드·컨테이너",
    "컴포넌트 규격", "정보 배너", "콜아웃", "계산기·도구 UI", "애드센스 슬롯",
    "모바일 375px 0-overflow 원칙", "금지 패턴", "접근성·성능 기준",
    "체크리스트", "템플릿 사용법", "검증·배포 명령",
]


def test_design_system_doc_covers_required_sections():
    for title in DOC_SECTIONS:
        assert title in DOC, f"DESIGN_SYSTEM.md 누락 섹션: {title}"
    assert "v1.0" in DOC and "Gemini" in DOC
    assert "375px" in DOC and "760px" in DOC


def test_css_defines_all_tokens_and_every_var_is_defined():
    for token in REQUIRED_TOKENS:
        assert re.search(rf"{re.escape(token)}\s*:", CSS), f"CSS 토큰 미정의: {token}"
    defined = set(re.findall(r"(--[a-zA-Z0-9-]+)\s*:", CSS))
    used = set(re.findall(r"var\((--[a-zA-Z0-9-]+)\)", CSS))
    missing = sorted(used - defined)
    assert not missing, f"정의 없는 var() 참조: {missing}"


def test_css_has_standard_component_classes():
    for cls in REQUIRED_CLASSES:
        assert cls in CSS, f"CSS 컴포넌트 클래스 누락: {cls}"
    assert "--container-max: 760px" in CSS
    assert "--tap-min: 44px" in CSS
    # 입력 필드는 16px 고정(iOS 자동 확대 방지)
    assert re.search(r"font-size:\s*var\(--text-base\)", CSS)
    # 결과 영역 강조 숫자
    assert re.search(r"\.result-card \.result-value\s*\{[^}]*font-weight:\s*var\(--weight-heavy\)", CSS, re.S)


def test_css_keeps_m1_invariants():
    assert "word-break: keep-all" in CSS
    assert "overflow-wrap: anywhere" in CSS
    assert "min-height: 250px" in CSS
    assert "prefers-reduced-motion: reduce" in CSS
    assert "100vw" not in CSS, "100vw는 375px 가로 스크롤 위험 — 사용 금지"


def test_css_muse_review_rules():
    """과장 Muse 검수(seq 493): 다크모드 명시·숫자 정렬·모션 토큰·z-index·tabular-nums."""
    assert "color-scheme: light" in CSS
    assert "font-variant-numeric: tabular-nums" in CSS
    assert "--z-skip-link" in CSS and "z-index: var(--z-skip-link)" in CSS
    assert "transition: border-color var(--duration-fast)" in CSS
    assert "@media (min-width: 720px)" in CSS  # --bp-desktop: 720px와 일치


def test_templates_use_standard_components_and_no_external_assets():
    templates = {p.name: p.read_text(encoding="utf-8") for p in sorted((REPO / "templates").glob("*.html"))}
    assert set(templates) >= {"base.html", "index.html", "hub.html", "article.html", "page.html", "404.html", "tool.html"}
    for name, text in templates.items():
        assert "http://" not in text and "https://" not in text, f"외부 자산/링크 직접 삽입 금지: {name}"
    tool = templates["tool.html"]
    for needle in ("tool-panel", "field", "input", "tool-actions", "btn btn-primary", "result-card",
                   "aria-live=\"polite\"", "tool-note", "btn-ghost", "inputmode=\"numeric\"",
                   "autocomplete=\"off\"", "aria-describedby", "aria-invalid"):
        assert needle in tool, f"tool.html 표준 누락: {needle}"
    base = templates["base.html"]
    assert "color-scheme" in base and 'role="banner"' in base and 'role="contentinfo"' in base
    assert "skip-link" in base and 'href="/assets/style.css"' in base


def test_css_has_responsive_table_rules():
    """반응형 표 템플릿: 4열↑ 모바일 카드형, 2~3열 최소 너비+가로 스크롤."""
    assert "@media (max-width: 719px)" in CSS
    assert "table--cards" in CSS and "attr(data-label)" in CSS
    assert re.search(r'table\[data-cols="2"\]\s*\{[^}]*min-width:', CSS, re.S)
    assert re.search(r'table\[data-cols="3"\]\s*\{[^}]*min-width:', CSS, re.S)
    assert ".table-wrap {" in CSS and "overflow-x: auto" in CSS and "-webkit-overflow-scrolling: touch" in CSS
    assert re.search(r"table--cards thead\s*\{\s*display:\s*none", CSS)
    # 문서와 고정 샘플에도 반응형 표 규칙이 있다.
    for needle in ("table--cards", "data-label", "data-cols", "반응형 표"):
        assert needle in DOC, f"DESIGN_SYSTEM.md 누락: {needle}"


def test_css_table_cells_vertically_centered_and_alignment_classes():
    """표 글자 정렬·여백 통일: 셀 세로 정중앙, 균등 패딩, 헤더는 열 정렬을 따름, 숫자·가운데 클래스 규칙."""
    m = re.search(r"\.post-body th, \.post-body td\s*\{([^}]*)\}", CSS, re.S)
    assert m, "표 셀 기본 규칙 없음"
    cell = m.group(1)
    assert re.search(r"vertical-align:\s*middle", cell)
    assert re.search(r"padding:\s*11px\s+10px", cell)
    assert re.search(r"line-height:\s*1\.5", cell)
    th = re.search(r"\.post-body th\s*\{([^}]*)\}", CSS, re.S)
    assert th and re.search(r"text-align:\s*left", th.group(1))
    assert re.search(r"\.post-body th\.num,\s*\.post-body td\.num\s*\{[^}]*text-align:\s*right", CSS, re.S)
    assert re.search(r"\.post-body th\.center,\s*\.post-body td\.center\s*\{[^}]*text-align:\s*center", CSS, re.S)
    assert "표 정렬 자동 규칙" in DOC and "vertical-align: middle" in DOC
    tool_css = (REPO / "assets" / "tool-detail.css").read_text(encoding="utf-8")
    cmp = re.search(r"\.compare-table th,\s*\.compare-table td\s*\{([^}]*)\}", tool_css, re.S).group(1)
    assert re.search(r"vertical-align:\s*middle", cmp) and "vertical-align: top" not in cmp


def test_templates_are_listed_for_incremental_hash():
    # 새 템플릿을 추가했으면 build.TEMPLATE_FILES에 등록돼 있어야 증분 빌드가 갱신을 감지한다.
    assert "tool.html" in site_build.TEMPLATE_FILES
    for p in (REPO / "templates").glob("*.html"):
        assert p.name in site_build.TEMPLATE_FILES, f"TEMPLATE_FILES 누락: {p.name}"


@pytest.fixture()
def site_root(tmp_path):
    root = tmp_path / "site"
    for name in ("content", "data", "templates", "assets"):
        shutil.copytree(REPO / name, root / name)
    (root / "data" / "db.json").write_text(
        json.dumps({"schema": 1, "engine_version": "", "global_hash": "", "pages": {}}), encoding="utf-8"
    )
    return root


def test_doc_mentions_fixture_and_accessibility_rules():
    for needle in ("320", "200%", "tabular-nums", "aria-describedby", "aria-invalid", "inputmode",
                   "aspect-ratio", "color-scheme: light", "z-index", "prefers-reduced-motion",
                   "layout_stress.html", "check_layout.py", "#f59e0b", "#6b7280", "keyboard"):
        assert needle in DOC, f"DESIGN_SYSTEM.md 누락: {needle}"
    fixture = REPO / "tests" / "fixtures" / "layout_stress.html"
    assert fixture.is_file()
    text = fixture.read_text(encoding="utf-8")
    for needle in ("table-wrap", "table--cards", "data-label", "data-cols", "result-card", "tool-panel",
                   "info-banner--warn", "callout--danger",
                   "https://", "123,456,789,012,345"):
        assert needle in text, f"고정 샘플 누락: {needle}"


def test_built_home_uses_info_banner_fact_and_ads_stay_off(site_root):
    site_build.build(site_root)
    home = (site_root / "public/index.html").read_text(encoding="utf-8")
    assert 'class="info-banner info-banner--fact fact-strip"' in home
    assert "광고 슬롯 비활성" in home
    # 승인 전에는 .ad-slot 요소 자체가 없어 빈 250px 공간이 생기지 않는다.
    assert 'class="adsbygoogle ad-slot"' not in home
    article = (site_root / "public/tools/2027-minimum-wage/index.html").read_text(encoding="utf-8")
    assert 'class="adsbygoogle ad-slot"' not in article
