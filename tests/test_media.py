# -*- coding: utf-8 -*-
"""이미지 파이프라인 회귀 테스트 — 대표 사진·도표·마크다운 렌더·검증·빌드 연동 (오프라인)."""
import json
import shutil
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from PIL import Image

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO / "scripts"))

import build as site_build  # noqa: E402
import markdown_lite as md  # noqa: E402
import validate_post  # noqa: E402
from media import diagrams, manifest as mf, pipeline, thumbs  # noqa: E402

SAMPLE = REPO / "content" / "tools" / "2027-minimum-wage.md"


def _sample():
    front, body = md.parse_front_matter(SAMPLE.read_text(encoding="utf-8"))
    return dict(front), body


def _strip_directives(body: str) -> str:
    return "\n".join(ln for ln in body.split("\n") if not ln.lstrip().startswith("!["))


# ── 매니페스트·실제 파일 ────────────────────────────────────────────────

def test_all_posts_have_cover_and_body_image_with_real_files():
    manifest = mf.load_manifest(REPO)
    images = manifest["images"]
    files = validate_post.iter_post_files()
    # 일일 자동 발행으로 글이 계속 늘어나므로 초기 17편 이상인지만 확인한다.
    assert len(files) >= 17
    for path in files:
        front, body = md.parse_front_matter(path.read_text(encoding="utf-8"))
        cover = front.get("cover_image", "")
        assert cover.startswith("/assets/images/posts/"), f"{path.name}: cover_image 누락"
        assert mf.url_to_disk(cover, REPO).is_file(), f"{path.name}: 대표 이미지 파일 없음"
        directives = validate_post.IMAGE_LINE_RE.findall(body)
        assert len(directives) >= 1, f"{path.name}: 본문 이미지 없음"
        for alt, src, _caption in directives:
            assert len(alt.strip()) >= validate_post.IMAGE_MIN_ALT, f"{path.name}: alt 짧음"
            fp = mf.url_to_disk(src, REPO)
            assert fp.is_file() and fp.stat().st_size > 200, f"{path.name}: 본문 이미지 파일 없음 {src}"
        for url in [cover] + [d[1] for d in directives]:
            meta = images.get(url)
            assert meta, f"매니페스트 누락: {url}"
            assert meta["width"] > 0 and meta["height"] > 0, f"크기 누락: {url}"
            assert len(meta.get("alt", "").strip()) >= validate_post.IMAGE_MIN_ALT, f"alt 누락: {url}"
    # 글당 이미지 2장 이상, 총합
    assert len(images) >= 2 * len(files)


def test_photo_credits_are_cc0_or_public_domain():
    manifest = mf.load_manifest(REPO)
    photos = [e for e in manifest["images"].values() if e["kind"] == "cover-photo"]
    assert len(photos) >= 10
    for e in photos:
        lic = (e.get("license") or "").lower()
        assert lic.startswith("cc0") or lic.startswith("public domain") or lic.startswith("pd"), lic
        assert e.get("credit") and e.get("credit_url", "").startswith("https://")
        assert e.get("source") in ("Wikimedia Commons", "Openverse")


def test_media_stats_reports_posts_matching_content():
    st = pipeline.media_stats(REPO)
    assert st["posts"] == len(validate_post.iter_post_files())
    assert st["posts"] >= 17
    assert st["total_bytes"] > 100_000
    for slug, meta in st["per_post"].items():
        assert meta["cover_type"] in ("photo", "card")
        assert meta["diagram_type"] in diagrams.RENDERERS


# ── 마크다운 이미지 렌더 ────────────────────────────────────────────────

def test_image_directive_renders_responsive_figure():
    manifest = mf.load_manifest(REPO)
    url = "/assets/images/posts/2027-minimum-wage/diagram-1.svg"
    html = md.render_markdown(f'![최저임금 도표]({url} "확정 금액 도표입니다.")', manifest["images"])
    assert '<figure class="post-figure">' in html
    assert f'src="{url}"' in html
    assert 'alt="최저임금 도표"' in html
    assert 'width="400"' in html and "aspect-ratio: 400 /" in html
    assert 'loading="lazy"' in html and 'decoding="async"' in html
    assert "<figcaption>확정 금액 도표입니다.</figcaption>" in html


def test_image_directive_with_credit_and_external_url_rejected():
    media = {"/assets/x/a.jpg": {"width": 1200, "height": 630, "alt": "사진 설명", "credit": "사진: 작가 (CC0)",
                                 "credit_url": "https://example.com/a"}}
    html = md.render_markdown('![사진 설명](/assets/x/a.jpg)', media)
    assert 'class="figure-credit"' in html and 'rel="noopener noreferrer nofollow"' in html
    ext = md.render_markdown('![외부](https://evil.example/a.png)')
    assert "<img" not in ext and "&lt;img" not in ext  # 이미지로 렌더하지 않고 일반 문단으로 이스케이프


# ── 도표 SVG·썸네일 카드 ────────────────────────────────────────────────

SAMPLES = {
    "stat": {"type": "stat", "title": "통계 도표", "items": [{"label": "항목", "value": "10,700원"}]},
    "steps": {"type": "steps", "title": "순서 도표", "items": [{"title": "첫 단계", "desc": "설명"}, {"title": "둘째 단계"}]},
    "timeline": {"type": "timeline", "title": "일정 도표", "items": [{"date": "1월 1일", "title": "시행", "desc": "내용"}]},
    "rank": {"type": "rank", "title": "순위 도표", "items": [{"label": "은행", "value": "4.25%", "base": 4.0, "top": 4.25}]},
    "cards": {"type": "cards", "title": "비교 도표", "items": [{"label": "지원", "value": "100만원", "desc": "내용"}]},
    "list": {"type": "list", "title": "목록 도표", "items": [{"title": "항목 하나", "desc": "설명"}]},
    "grid": {"type": "grid", "title": "분류 도표", "cols": 4, "items": [{"label": "동물", "sub": "7종", "tone": "accent"}]},
}


@pytest.mark.parametrize("dtype", sorted(SAMPLES))
def test_diagram_svg_types_are_valid_responsive_svg(dtype):
    svg, w, h = diagrams.build_svg(SAMPLES[dtype], "무료 도구")
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg")
    assert root.attrib["viewBox"] == f"0 0 {w} {h}"
    assert w == 400 and h > 80
    assert "<title" in svg and "<desc" in svg
    assert "font-family=" in svg


def test_diagram_list_advances_height_with_items():
    one = diagrams.build_svg({"type": "list", "title": "하나", "items": [{"title": "항목", "desc": "설명"}]})[2]
    five = diagrams.build_svg({"type": "list", "title": "다섯", "items": [{"title": "항목", "desc": "설명"}] * 5})[2]
    assert five > one + 100


def test_all_spec_diagrams_build():
    specs = mf.load_specs(REPO)["posts"]
    assert len(specs) == 17
    for slug, spec in specs.items():
        svg, w, h = diagrams.build_svg(spec["diagram"], "생활콕")
        ET.fromstring(svg)
        assert len(spec["diagram"].get("alt", "")) >= 5, slug
        assert len(spec["diagram"].get("caption", "")) >= 5, slug
        assert "insert_before_h2" in spec["diagram"], slug


def test_thumbnail_card_is_1200x630_png(tmp_path):
    img = thumbs.render_card(title="2027년 최저임금 확정", badge="무료 도구", highlight="10,700원",
                             highlight_label="시간급")
    assert img.size == (1200, 630)
    out = thumbs.save_card(img, tmp_path / "cover.png", as_png=True)
    assert out.stat().st_size > 5_000
    with Image.open(out) as im:
        assert im.format == "PNG" and im.size == (1200, 630)
    # 번들 한글 폰트가 저장소에 있어야 한다(OFL).
    assert (REPO / "assets" / "fonts" / "BlackHanSans-Regular.ttf").is_file()
    assert (REPO / "assets" / "fonts" / "BlackHanSans-OFL.txt").is_file()


# ── 검증기 이미지 규칙 ──────────────────────────────────────────────────

def test_validate_requires_cover_image():
    front, body = _sample()
    front.pop("cover_image", None)
    errs = validate_post.validate_text(front, body, validate_post.load_constants(), section="tools")
    assert any("대표 이미지(cover_image)" in e for e in errs), errs


def test_validate_requires_body_image_and_alt():
    front, body = _sample()
    errs = validate_post.validate_text(front, _strip_directives(body), validate_post.load_constants(), section="tools")
    assert any("본문 중간 이미지" in e for e in errs), errs
    short_alt = body.replace("![2027년 최저임금 시간급 10,700원과 월 환산액 2,236,300원 도표]", "![]")
    errs2 = validate_post.validate_text(front, short_alt, validate_post.load_constants(), section="tools")
    assert any("alt 텍스트" in e for e in errs2), errs2


def test_validate_blocks_missing_file_external_url_and_raw_html():
    front, body = _sample()
    f2 = dict(front)
    f2["cover_image"] = "/assets/images/posts/2027-minimum-wage/nope.jpg"
    assert any("파일이 없습니다" in e for e in validate_post.validate_text(f2, body, validate_post.load_constants(), section="tools"))
    f3 = dict(front)
    f3["cover_image"] = "https://cdn.example.com/x.jpg"
    assert any("로컬 /assets/images/posts/" in e for e in validate_post.validate_text(f3, body, validate_post.load_constants(), section="tools"))
    raw = body + "\n<figure><img src=\"/x.png\" alt=\"x\"></figure>\n"
    assert any("원시 HTML 이미지 태그" in e for e in validate_post.validate_text(front, raw, validate_post.load_constants(), section="tools"))
    # 매니페스트에 없는 파일(가짜 로컬 경로)
    bad = body.replace("/assets/images/posts/2027-minimum-wage/diagram-1.svg", "/assets/images/posts/2027-minimum-wage/fake.svg")
    assert validate_post.validate_text(front, bad, validate_post.load_constants(), section="tools")
    # 실제 파일 존재 검증: validate_file 전체 17편 통과
    for p in validate_post.iter_post_files():
        assert validate_post.validate_file(p) == [], p.name


# ── 파이프라인 멱등성·자동 스펙 ─────────────────────────────────────────

@pytest.fixture()
def site_root(tmp_path):
    root = tmp_path / "site"
    for name in ("content", "data", "templates", "assets"):
        shutil.copytree(REPO / name, root / name)
    (root / "data" / "db.json").write_text(json.dumps({"schema": 1, "engine_version": "", "global_hash": "", "pages": {}}), encoding="utf-8")
    return root


def test_apply_all_is_idempotent_on_copy(site_root):
    # 이미 적용된 글 사본에 다시 돌려도 마크다운은 그대로(이미지 줄 1개·cover_image 1개)
    pipeline.apply_all(site_root, slugs=["2027-minimum-wage"], force=True)
    text1 = (site_root / "content" / "tools" / "2027-minimum-wage.md").read_text(encoding="utf-8")
    second = pipeline.apply_all(site_root, slugs=["2027-minimum-wage"])
    text2 = (site_root / "content" / "tools" / "2027-minimum-wage.md").read_text(encoding="utf-8")
    assert second[0]["changed"] is False
    assert text1 == text2
    assert text1.count("diagram-1.svg") == 1
    assert text1.count("cover_image:") == 1
    front, body = md.parse_front_matter(text1)
    assert front["cover_image"] == "/assets/images/posts/2027-minimum-wage/cover.png"
    assert "post-figure" not in body  # 마크다운에는 지시줄만
    # 이미지 줄을 지운 뒤 다시 적용하면 지시줄이 원래 자리(앞 소제목 사이)로 돌아온다
    stripped = text1.replace("![2027년 최저임금 시간급 10,700원과 월 환산액 2,236,300원 도표](/assets/images/posts/2027-minimum-wage/diagram-1.svg \"2027년 최저임금 확정 금액을 정리한 도표입니다.\")\n\n", "")
    (site_root / "content" / "tools" / "2027-minimum-wage.md").write_text(stripped, encoding="utf-8")
    third = pipeline.apply_all(site_root, slugs=["2027-minimum-wage"])
    assert third[0]["changed"] is True
    assert (site_root / "content" / "tools" / "2027-minimum-wage.md").read_text(encoding="utf-8") == text1


def test_auto_spec_and_attach_for_new_post(site_root):
    front = {"title": "2027년 새 지원금 안내", "summary": ["대상: 새 지원금 대상자", "핵심: 최대 100만원", "다음: 공고 확인"]}
    sp = pipeline.resolve_spec({"posts": {}}, "brand-new-post", "subsidy", front)
    assert sp["cover"]["type"] == "photo" and sp["cover"]["queries"]
    assert sp["diagram"]["type"] == "list" and len(sp["diagram"]["items"]) == 3
    # 네트워크 없이 카드 대표 이미지로 강제해 생성 경로를 확인한다.
    res = pipeline.attach_post(site_root, "subsidy", "brand-new-post", front,
                               "## 1. 안내\n\n본문입니다.\n\n## 2. 둘째\n\n본문입니다.\n\n## 3. 셋째\n\n본문입니다.\n",
                               spec={"cover": {"type": "card", "title": "새 지원금 안내"}})
    cover = site_root / res["cover_image"].lstrip("/")
    diagram = site_root / "/assets/images/posts/brand-new-post/diagram-1.svg".lstrip("/")
    assert cover.is_file() and diagram.is_file()
    assert res["cover_image"].endswith("cover.png")
    assert "![2027년 새 지원금 안내 핵심 요약 도표](/assets/images/posts/brand-new-post/diagram-1.svg" in res["body"]
    m = mf.load_manifest(site_root)
    assert m["posts"]["brand-new-post"]["cover_type"] == "card"
    assert m["images"][res["cover_image"]]["width"] == 1200


def test_generate_attach_media_returns_cover_and_injects_directive(site_root, monkeypatch):
    sys.path.insert(0, str(REPO / "scripts" / "writers"))
    import generate  # noqa: E402
    monkeypatch.setattr(generate, "ROOT", site_root)
    plan = {"slug": "gen-media-test", "section": "tools", "date": "2026-12-24", "updated": "2026-12-24", "year": 2027,
            "media": {"cover": {"type": "card", "title": "생성 글 표지"}}}
    art = {"title": "생성 글 제목 테스트", "description": "설명", "summary": ["대상: 테스트", "핵심: 수치", "다음: 확인"],
           "body": "## 1. 하나\n\n본문입니다.\n\n## 2. 둘\n\n본문입니다.\n\n## 3. 셋\n\n본문입니다.\n"}
    cover = generate.attach_media(plan, art)
    assert cover == "/assets/images/posts/gen-media-test/cover.png"
    assert (site_root / cover.lstrip("/")).is_file()
    assert "/assets/images/posts/gen-media-test/diagram-1.svg" in art["body"]
    fm = generate.front_matter(plan, art["title"], art["description"], art["summary"], cover_image=cover)
    assert f"cover_image: {cover}" in fm


# ── 빌드 연동 (대표 이미지·도표·og:image) ───────────────────────────────

def test_build_renders_cover_figure_diagram_and_og_image(site_root):
    site_build.build(site_root)
    html = (site_root / "public" / "tools" / "2027-minimum-wage" / "index.html").read_text(encoding="utf-8")
    assert '<figure class="post-cover">' in html
    assert 'src="/assets/images/posts/2027-minimum-wage/cover.png"' in html
    assert 'fetchpriority="high"' in html and 'style="aspect-ratio: 1200 / 630;"' in html
    assert '<figure class="post-figure">' in html
    assert 'src="/assets/images/posts/2027-minimum-wage/diagram-1.svg"' in html
    assert 'loading="lazy"' in html and "aspect-ratio: 400 /" in html
    assert 'property="og:image" content="https://saenghwalkok.pages.dev/assets/images/posts/2027-minimum-wage/cover.png"' in html
    assert 'property="og:image:width" content="1200"' in html
    assert 'name="twitter:card" content="summary_large_image"' in html
    assert '"image":["https://saenghwalkok.pages.dev/assets/images/posts/2027-minimum-wage/cover.png"]' in html
    # 홈은 사이트 기본 og 카드
    home = (site_root / "public" / "index.html").read_text(encoding="utf-8")
    assert 'property="og:image" content="https://saenghwalkok.pages.dev/assets/images/og-default.png"' in home
    # 사진 글에는 출처 캡션
    photo_html = (site_root / "public" / "schedule" / "2026-deposit-rates-top" / "index.html").read_text(encoding="utf-8")
    assert '<span class="figure-credit">' in photo_html and "사진: " in photo_html
    # 이미지 파일이 public으로 복사된다
    assert (site_root / "public" / "assets" / "images" / "posts" / "2026-deposit-rates-top" / "cover.jpg").is_file()
    assert (site_root / "public" / "assets" / "images" / "og-default.png").is_file()
    # CSS 규칙
    css = (site_root / "public" / "assets" / "style.css").read_text(encoding="utf-8")
    for needle in (".post-cover", ".post-figure", "aspect-ratio: 1200 / 630", ".figure-credit"):
        assert needle in css, needle
