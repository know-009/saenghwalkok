# -*- coding: utf-8 -*-
"""정적 에셋(style.css·app.js) 캐시 버스팅 회귀 테스트.

Cloudflare Pages는 정적 에셋에 4시간 캐시(max-age=14400)를 내려주므로,
새 HTML이 옛 CSS/JS를 캐시에서 그대로 물면 검색 모달·맨 위로 버튼이 풀려 보였다.
빌드 산출 HTML의 에셋 URL에 실제 파일 해시(?v=<8자리>)가 붙는지 검증한다.
"""
import hashlib
import json
import re
import shutil

import pytest

from scripts import build as site_build

REPO = site_build.ROOT
HEX8 = re.compile(r"^[0-9a-f]{8}$")


@pytest.fixture()
def site_root(tmp_path):
    root = tmp_path / "site"
    for name in ("content", "data", "templates", "assets"):
        shutil.copytree(REPO / name, root / name)
    (root / "data" / "db.json").write_text(
        json.dumps({"schema": 1, "engine_version": "", "global_hash": "", "pages": {}}), encoding="utf-8"
    )
    return root


def _sha8(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:8]


def test_built_html_uses_hashed_asset_urls(site_root):
    site_build.build(site_root)
    out = site_root / "public"
    style_hash = _sha8(site_root / "assets" / "style.css")
    app_hash = _sha8(site_root / "assets" / "app.js")
    tool_hash = _sha8(site_root / "assets" / "tool-detail.css")
    assert HEX8.match(style_hash) and HEX8.match(app_hash) and HEX8.match(tool_hash)

    pages = [
        "index.html",
        "404.html",
        "calendar/index.html",
        "about/index.html",
        "fortune/saju/index.html",
        "tools/deposit-calc/index.html",
    ]
    pages += [p.relative_to(out).as_posix() for p in out.glob("*/**/index.html") if p.relative_to(out).as_posix() not in pages]
    for rel in pages:
        html = (out / rel).read_text(encoding="utf-8")
        assert f'href="/assets/style.css?v={style_hash}"' in html, f"style 해시 누락: {rel}"
        assert f'src="/assets/app.js?v={app_hash}"' in html, f"app.js 해시 누락: {rel}"
        # 해시 없는 옛 참조가 남아 있으면 안 된다.
        assert not re.search(r'/assets/style\.css(?!"|\?)', html), f"버전 없는 style.css: {rel}"
        assert not re.search(r'/assets/app\.js(?!"|\?)', html), f"버전 없는 app.js: {rel}"

    saju = (out / "fortune/saju/index.html").read_text(encoding="utf-8")
    assert f'/assets/tool-detail.css?v={tool_hash}' in saju


def test_asset_hash_changes_rebuild_pages_incrementally(site_root):
    site_build.build(site_root)
    out = site_root / "public"
    old_style_hash = _sha8(site_root / "assets" / "style.css")
    home = (out / "index.html").read_text(encoding="utf-8")
    assert f"/assets/style.css?v={old_style_hash}" in home

    # style.css 내용이 바뀌면 증분 빌드에서도 모든 HTML의 ?v= 해시가 새 값으로 바뀐다.
    css_path = site_root / "assets" / "style.css"
    css_path.write_text(css_path.read_text(encoding="utf-8") + "\n/* cache-bust test */\n", encoding="utf-8")
    new_style_hash = _sha8(css_path)
    assert new_style_hash != old_style_hash

    stats = site_build.build(site_root)
    assert stats["global_changed"] is True and stats["built"] == stats["total_pages"]
    for rel in ("index.html", "calendar/index.html", "tools/deposit-calc/index.html"):
        html = (out / rel).read_text(encoding="utf-8")
        assert f"/assets/style.css?v={new_style_hash}" in html
        assert old_style_hash not in html

    # 에셋이 그대로면 다음 빌드는 증분 스킵된다.
    stats2 = site_build.build(site_root)
    assert stats2["built"] == 0 and stats2["skipped"] == stats2["total_pages"]


def test_apply_asset_versions_is_idempotent_and_rewrites_stale_query():
    versions = {"style.css": "abcdef12", "app.js": "34567890"}
    src = '<link rel="stylesheet" href="/assets/style.css"><script src="/assets/app.js?v=old"></script>'
    once = site_build.apply_asset_versions(src, versions)
    assert once == ('<link rel="stylesheet" href="/assets/style.css?v=abcdef12">'
                    '<script src="/assets/app.js?v=34567890"></script>')
    assert site_build.apply_asset_versions(once, versions) == once


def test_build_emits_cloudflare_headers_policy(site_root):
    site_build.build(site_root)
    headers = (site_root / "public" / "_headers").read_text(encoding="utf-8")
    # HTML은 항상 재검증, /assets/* 는 버전 URL 기준 4시간 캐시(좁은 규칙이 뒤에서 override)
    broad, narrow = headers.index("\n/*\n"), headers.index("\n/assets/*\n")
    assert broad < narrow
    assert "Cache-Control: public, max-age=0, must-revalidate" in headers
    assert "! Cache-Control" in headers[narrow:]
    assert "Cache-Control: public, max-age=14400, must-revalidate" in headers[narrow:]
    # _headers 자체는 정적 산출물이어야 한다.
    assert (site_root / "public" / "_headers").is_file()


def test_sample_fixture_still_renders_with_versioned_assets(site_root):
    site_build.build(site_root)
    html = (site_root / "public/index.html").read_text(encoding="utf-8")
    # 검색 모달·맨 위로 버튼은 HTML에서 hidden 속성으로 시작한다.
    assert 'class="search-modal" id="search-modal"' in html
    assert 'id="search-modal"' in html and 'data-to-top' in html
    modal_tag = re.search(r'<div[^>]*id="search-modal"[^>]*>', html).group(0)
    top_tag = re.search(r'<button[^>]*data-to-top[^>]*>', html).group(0)
    assert "hidden" in modal_tag and "hidden" in top_tag


def test_css_hides_hidden_components_by_default():
    css = (REPO / "assets" / "style.css").read_text(encoding="utf-8")
    assert re.search(r"\[hidden\][^{]*\{[^}]*display:\s*none\s*!important", css)
    assert ".search-modal { display: none; }" in css
    assert ".search-modal[hidden] { display: none !important; }" in css
    assert re.search(r"\.search-modal:not\(\[hidden\]\)\s*\{[^}]*display:\s*flex", css, re.S)
    assert ".to-top[hidden] { display: none !important; }" in css
    assert re.search(r"\.to-top:not\(\[hidden\]\)\s*\{[^}]*display:\s*inline-flex", css, re.S)
