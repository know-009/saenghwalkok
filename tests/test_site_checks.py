# -*- coding: utf-8 -*-
"""빌드 산출물 링크 검사(scripts/check_links.py) · SEO 검사(scripts/check_seo.py) 테스트."""
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO / "scripts"))

import check_links  # noqa: E402
import check_seo  # noqa: E402

ORIGIN = "https://koktip.com"


def _html(canonical=ORIGIN + "/", desc="테스트 페이지의 충분한 설명 문장입니다입니다.", h1=1, og=True,
          jsonld='{"@context":"https://schema.org","@type":"WebPage","name":"테스트"}', robots=None,
          body=""):
    parts = ['<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8">', "<title>테스트 페이지</title>"]
    if canonical is not None:
        parts.append(f'<link rel="canonical" href="{canonical}">')
    if desc is not None:
        parts.append(f'<meta name="description" content="{desc}">')
    if robots:
        parts.append(f'<meta name="robots" content="{robots}">')
    if og:
        parts += ['<meta property="og:title" content="제목">',
                  '<meta property="og:description" content="설명">',
                  f'<meta property="og:url" content="{canonical or ORIGIN + "/"}">',
                  f'<meta property="og:image" content="{ORIGIN}/assets/og.png">']
    if jsonld:
        parts.append(f'<script type="application/ld+json">{jsonld}</script>')
    parts.append("</head><body>")
    parts += ["<h1>제목</h1>"] * h1
    if body:
        parts.append(body)
    parts.append("</body></html>")
    return "\n".join(parts)


def _sitemap(urls):
    items = "".join(f"<url><loc>{ORIGIN}{u}</loc></url>" for u in urls)
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{items}</urlset>')


def _make_site(base: Path) -> Path:
    (base / "assets").mkdir(parents=True, exist_ok=True)
    (base / "assets" / "og.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (base / "index.html").write_text(_html(ORIGIN + "/"), encoding="utf-8")
    (base / "calendar").mkdir(exist_ok=True)
    (base / "calendar" / "index.html").write_text(
        _html(ORIGIN + "/calendar/",
              jsonld='{"@context":"https://schema.org","@type":"CollectionPage"}'), encoding="utf-8")
    (base / "404.html").write_text(_html(canonical=None, jsonld=None), encoding="utf-8")
    (base / "sitemap.xml").write_text(_sitemap(["/", "/calendar/"]), encoding="utf-8")
    return base


# ── check_seo ────────────────────────────────────────────────────────────────

def test_check_seo_passes_valid_site(tmp_path):
    site = _make_site(tmp_path / "public")
    res = check_seo.check_site(site)
    assert res["ok"] is True and res["issues"] == []
    assert res["html_count"] == 3 and res["sitemap_count"] == 2 and res["indexable_count"] == 2
    assert res["jsonld_types"]["WebPage"] == 1 and res["jsonld_types"]["CollectionPage"] == 1
    # CLI 종료 코드 0
    assert check_seo.main(["--dir", str(site), "--quiet"]) == 0


def test_check_seo_detects_each_defect(tmp_path):
    site = _make_site(tmp_path / "public")
    # canonical 불일치
    (site / "calendar" / "index.html").write_text(
        _html("https://other.example/calendar/"), encoding="utf-8")
    # description 누락 + h1 2개 + 깨진 JSON-LD
    (site / "index.html").write_text(_html(ORIGIN + "/", desc=None, h1=2, jsonld="not-json"), encoding="utf-8")
    res = check_seo.check_site(site)
    issues = "\n".join(res["issues"])
    assert res["ok"] is False
    assert "canonical 없음/상대경로" in issues
    assert "meta description 없음" in issues
    assert "<h1> 2개" in issues
    assert "JSON-LD[0] 파싱 실패" in issues
    assert check_seo.main(["--dir", str(site), "--quiet"]) == 1


def test_check_seo_detects_sitemap_mismatch(tmp_path):
    site = _make_site(tmp_path / "public")
    # 페이지 1장 추가(사이트맵 누락) + 사이트맵에 없는 페이지 URL 추가
    (site / "about").mkdir()
    (site / "about" / "index.html").write_text(_html(ORIGIN + "/about/"), encoding="utf-8")
    (site / "sitemap.xml").write_text(_sitemap(["/", "/calendar/", "/ghost/"]), encoding="utf-8")
    res = check_seo.check_site(site)
    issues = "\n".join(res["issues"])
    assert "페이지가 사이트맵에 누락: /about/" in issues
    assert "sitemap URL인데 페이지 없음: /ghost/" in issues


def test_check_seo_checks_og_image_file_and_meta_description_length(tmp_path):
    site = _make_site(tmp_path / "public")
    (site / "assets" / "og.png").unlink()
    (site / "calendar" / "index.html").write_text(_html(ORIGIN + "/calendar/", desc="가" * 161), encoding="utf-8")
    res = check_seo.check_site(site)
    issues = "\n".join(res["issues"])
    assert "og:image 파일 없음 assets/og.png" in issues
    assert "meta description 161자(>160)" in issues


def test_check_seo_missing_build_returns_2(tmp_path, capsys):
    rc = check_seo.main(["--dir", str(tmp_path / "nope")])
    assert rc == 2
    assert "build.py" in capsys.readouterr().err


# ── check_links ──────────────────────────────────────────────────────────────

def _link_site(base: Path) -> Path:
    (base / "calendar").mkdir(parents=True)
    (base / "index.html").write_text(
        _html(ORIGIN + "/", body='<a href="/calendar/">달력</a> <a href="/calendar/#sec">섹션</a>'),
        encoding="utf-8")
    (base / "calendar" / "index.html").write_text(
        _html(ORIGIN + "/calendar/", body='<h2 id="sec">섹션</h2>'), encoding="utf-8")
    return base


def test_check_links_passes_then_detects_broken_link_and_anchor(tmp_path):
    binary = check_links.find_htmltest()
    if not binary:
        pytest.skip("htmltest 미설치 환경 — check_links 통과/검출 시험은 설치 환경에서 실행")
    site = _link_site(tmp_path / "public")
    rc, msg = check_links.run_check_links(site)
    assert rc == 0 and "PASS" in msg, msg

    # 깨진 내부 링크
    (site / "index.html").write_text(
        _html(ORIGIN + "/", body='<a href="/no-such-page-xyz/">없는 페이지</a>'), encoding="utf-8")
    rc, msg = check_links.run_check_links(site)
    assert rc == 1 and "target does not exist" in msg and "no-such-page-xyz" in msg, msg

    # 깨진 해시 앵커
    (site / "index.html").write_text(
        _html(ORIGIN + "/", body='<a href="/calendar/#no-such-anchor">없는 앵커</a>'), encoding="utf-8")
    rc, msg = check_links.run_check_links(site)
    assert rc == 1 and "hash does not exist" in msg, msg

    # 깨진 이미지
    (site / "index.html").write_text(
        _html(ORIGIN + "/", body='<img src="/assets/images/posts/missing-test.jpg" alt="누락 이미지 테스트">'),
        encoding="utf-8")
    rc, msg = check_links.run_check_links(site)
    assert rc == 1 and "missing-test.jpg" in msg, msg

    # CLI 종료 코드 확인(정상 사이트)
    site_ok = _link_site(tmp_path / "public_ok")
    assert check_links.main(["--dir", str(site_ok), "--quiet"]) == 0


def test_check_links_missing_binary_or_build_returns_2(tmp_path):
    site = _link_site(tmp_path / "pub_bin")
    # 바이너리를 찾지 못한 경우
    rc, msg = check_links.run_check_links(site, htmltest="/nonexistent/htmltest-bin")
    assert rc == 2 and "실행 실패" in msg, msg
    # 빌드 산출물이 없는 경우
    empty = tmp_path / "empty"
    empty.mkdir()
    rc, msg = check_links.run_check_links(empty, htmltest="/bin/true")
    assert rc == 2 and "빌드 산출물이 없습니다" in msg, msg


# ── 실제 빌드 산출물 통합 검사 ────────────────────────────────────────────────

def test_built_public_passes_seo_and_links():
    pub = REPO / "public"
    if not (pub / "sitemap.xml").is_file():
        pytest.skip("public/ 빌드 산출물 없음 — build.py 선행 필요")
    res = check_seo.check_site(pub)
    assert res["ok"] is True, res["issues"][:5]
    if check_links.find_htmltest():
        rc, msg = check_links.run_check_links(pub)
        assert rc == 0, msg
