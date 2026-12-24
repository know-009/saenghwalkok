# -*- coding: utf-8 -*-
"""이미지 파이프라인 회귀 테스트 — 대표 사진·도표·마크다운 렌더·검증·빌드 연동 (오프라인)."""
import io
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
from media import ai_image, diagrams, manifest as mf, pipeline, thumbs  # noqa: E402

SAMPLE = REPO / "content" / "tools" / "2027-minimum-wage.md"


def _patch_ai(monkeypatch):
    """네트워크 없이 AI 이미지 생성·검수·기획을 흉내 낸다(테스트용)."""
    def fake_generate(prompt, width, height, seed, **kw):
        # 호출마다 다른 잡음 이미지(엔트로피·표준편차 충분, 글마다 해시 다름)
        img = Image.effect_noise((width, height), 160).convert("RGB")
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        return {"bytes": buf.getvalue(), "provider": "test", "model": "test-model", "seed": seed}

    def fake_review(image_bytes, title, description="", *, alt="", **kw):
        return {"ok": True, "relevant": True, "score": 9, "garbled_text": False, "weird": False,
                "reason": "테스트 통과", "model": "test-vision", "checked_at": "2026-12-25T00:00:00+09:00"}

    monkeypatch.setattr(ai_image, "generate_image", fake_generate)
    monkeypatch.setattr(ai_image, "review_image", fake_review)
    monkeypatch.setattr(ai_image, "plan_media", lambda *a, **k: None)


def _sample():
    front, body = md.parse_front_matter(SAMPLE.read_text(encoding="utf-8"))
    return dict(front), body


def _strip_directives(body: str) -> str:
    return "\n".join(ln for ln in body.split("\n") if not ln.lstrip().startswith("!["))


# ── 매니페스트·실제 파일 ────────────────────────────────────────────────

def _real_image_directives(body: str) -> list:
    return [d for d in validate_post.IMAGE_LINE_RE.findall(body) if not d[1].lower().endswith(".svg")]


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
        real = _real_image_directives(body)
        diagrams = [d for d in directives if d[1].lower().endswith(".svg")]
        assert len(real) >= 1, f"{path.name}: 본문 실제 사진 없음"
        assert len(diagrams) == 1, f"{path.name}: 본문 도표(SVG) 1장 아님"
        for alt, src, _caption in directives:
            assert len(alt.strip()) >= validate_post.IMAGE_MIN_ALT, f"{path.name}: alt 짧음"
            fp = mf.url_to_disk(src, REPO)
            assert fp.is_file() and fp.stat().st_size > 200, f"{path.name}: 본문 이미지 파일 없음 {src}"
        for url in [cover] + [d[1] for d in directives]:
            meta = images.get(url)
            assert meta, f"매니페스트 누락: {url}"
            assert meta["width"] > 0 and meta["height"] > 0, f"크기 누락: {url}"
            assert len(meta.get("alt", "").strip()) >= validate_post.IMAGE_MIN_ALT, f"alt 누락: {url}"
    # 글당 실제 사진 2장 이상(대표 + 본문), 매니페스트 풍부
    assert len(images) >= 2 * len(files)


def test_generated_images_are_reviewed_and_external_photos_verified():
    manifest = mf.load_manifest(REPO)
    gen = [e for e in manifest["images"].values() if e.get("source") == "ai-generated"]
    assert len(gen) >= 20
    for e in gen:
        assert e.get("kind") in ("cover-ai", "photo-ai")
        assert e.get("provider") and e.get("license")
        assert (e.get("quality") or {}).get("ok") is True
        rv = e.get("ai_review") or {}
        assert rv.get("ok") or rv.get("skipped"), e.get("url")
        assert len(e.get("sha256") or "") == 64
    ext = [e for e in manifest["images"].values() if e.get("kind") == "cover-photo"]
    for e in ext:
        lic = (e.get("license") or "").lower()
        assert lic.startswith("cc0") or lic.startswith("public domain") or lic.startswith("pd"), lic
        assert e.get("topic_check") == "pass" and e.get("verified_by")
        assert e.get("credit") and e.get("credit_url", "").startswith("https://")


def test_no_image_file_is_shared_between_posts():
    manifest = mf.load_manifest(REPO)
    seen = {}
    for slug, meta in manifest["posts"].items():
        for url in validate_post._post_image_urls(meta):
            fp = mf.url_to_disk(url, REPO)
            if not fp.is_file():
                continue
            h = validate_post._file_sha256(fp)
            assert h not in seen, f"이미지 해시 중복: {slug} ↔ {seen[h]} ({url})"
            seen[h] = slug
        # 무검수 외부 사진 금지: 외부 사진은 모두 topic_check=pass
        for url in validate_post._post_image_urls(meta):
            e = manifest["images"].get(url) or {}
            if e.get("source") in validate_post.EXTERNAL_IMAGE_SOURCES:
                assert e.get("topic_check") == "pass", url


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
    assert any("도표(SVG 인포그래픽)" in e for e in errs), errs
    short_alt = body.replace("![2027년 최저임금 시간급 10,700원과 월 환산액 2,236,300원 도표]", "![]")
    errs2 = validate_post.validate_text(front, short_alt, validate_post.load_constants(), section="tools")
    assert any("alt 텍스트" in e for e in errs2), errs2


def test_validate_requires_two_real_images_and_one_diagram():
    front, body = _sample()
    photo_lines = [ln for ln in body.split("\n") if ln.startswith("![") and not ln.split("](", 1)[1].startswith("/assets/images/posts/2027-minimum-wage/diagram-1.svg")]
    assert photo_lines, "샘플 글에 본문 실제 사진 지시줄이 있어야 한다"
    no_photo = "\n".join(ln for ln in body.split("\n") if ln not in photo_lines)
    errs = validate_post.validate_text(front, no_photo, validate_post.load_constants(), section="tools")
    assert any("실제 이미지" in e for e in errs), errs
    no_diagram = "\n".join(ln for ln in body.split("\n") if "diagram-1.svg" not in ln)
    errs2 = validate_post.validate_text(front, no_diagram, validate_post.load_constants(), section="tools")
    assert any("도표(SVG 인포그래픽)" in e for e in errs2), errs2


def test_validate_blocks_duplicate_sha_between_posts(site_root):
    manifest = mf.load_manifest(site_root)
    a, b = "2027-minimum-wage", "2027-lunar-holidays-seollal"
    a_url = manifest["posts"][a]["photos"][0]
    b_url = manifest["posts"][b]["photos"][0]
    src = site_root / a_url.lstrip("/")
    dst = site_root / b_url.lstrip("/")
    dst.write_bytes(src.read_bytes())  # 다른 글과 똑같은 이미지 파일로 바꿔치기
    entry = dict(manifest["images"][a_url])
    entry["alt"] = manifest["images"][b_url].get("alt", entry.get("alt"))
    manifest["images"][b_url] = entry
    mf.save_manifest(manifest, site_root)
    front, body = md.parse_front_matter((site_root / "content" / "calendar" / f"{b}.md").read_text(encoding="utf-8"))
    errs = validate_post.media_errors(front, body, site_root)
    assert any("SHA-256" in e for e in errs), errs


def test_validate_blocks_unverified_or_duplicate_external_photo(site_root):
    manifest = mf.load_manifest(site_root)
    a_cover = manifest["posts"]["2027-minimum-wage"]["cover"]
    b_cover = manifest["posts"]["2027-lunar-holidays-seollal"]["cover"]
    for u in (a_cover, b_cover):
        e = dict(manifest["images"][u])
        e.update({"source": "Wikimedia Commons", "source_title": "File:dup.jpg",
                  "source_url": "https://commons.wikimedia.org/wiki/File:dup.jpg",
                  "credit_url": "https://commons.wikimedia.org/wiki/File:dup.jpg",
                  "topic_check": "pass", "verified_by": "test"})
        manifest["images"][u] = e
    mf.save_manifest(manifest, site_root)
    front, body = md.parse_front_matter(
        (site_root / "content" / "calendar" / "2027-lunar-holidays-seollal.md").read_text(encoding="utf-8"))
    errs = validate_post.media_errors(front, body, site_root)
    assert any("외부 이미지 출처" in e for e in errs), errs
    # 검수 표시 제거 → 무검수 외부 사진 차단
    manifest["images"][b_cover]["topic_check"] = "skipped"
    manifest["images"][a_cover]["source_title"] = "File:other.jpg"
    manifest["images"][a_cover]["source_url"] = "https://commons.wikimedia.org/wiki/File:other.jpg"
    manifest["images"][a_cover]["credit_url"] = "https://commons.wikimedia.org/wiki/File:other.jpg"
    mf.save_manifest(manifest, site_root)
    errs2 = validate_post.media_errors(front, body, site_root)
    assert any("topic_check=pass" in e for e in errs2), errs2


def test_validate_blocks_flat_or_unreviewed_generated_image(site_root):
    manifest = mf.load_manifest(site_root)
    cover = manifest["posts"]["2027-minimum-wage"]["cover"]
    manifest["images"][cover]["ai_review"] = {"ok": False, "score": 2, "reason": "부적합"}
    mf.save_manifest(manifest, site_root)
    front, body = md.parse_front_matter(
        (site_root / "content" / "tools" / "2027-minimum-wage.md").read_text(encoding="utf-8"))
    errs = validate_post.media_errors(front, body, site_root)
    assert any("비전 주제 검수" in e for e in errs), errs
    manifest["images"][cover]["ai_review"] = {"ok": True, "score": 9}
    mf.save_manifest(manifest, site_root)
    Image.new("RGB", (1200, 630), (40, 60, 90)).save(site_root / cover.lstrip("/"), format="JPEG")
    errs2 = validate_post.media_errors(front, body, site_root)
    assert any("단색/깨진" in e for e in errs2), errs2


def test_quality_check_rejects_flat_and_accepts_noisy_image():
    assert not ai_image.quality_check(Image.new("RGB", (1200, 630), (20, 30, 40)))["ok"]
    noisy = Image.effect_noise((256, 144), 90).convert("RGB")
    assert ai_image.quality_check(noisy)["ok"]


def test_final_prompt_forbids_text_and_retries_add_constraints():
    p0 = ai_image.final_prompt("a coin jar on a desk", 0)
    assert "no text" in p0 and "no logos" in p0 and "no watermarks" in p0
    p1 = ai_image.final_prompt("a coin jar on a desk", 1)
    assert p1 != p0 and "no text" in p1


def test_assignment_slots_do_not_collide():
    d, slots = pipeline.assignment_slots(7, 2, 3)
    assert d == 3 and len(slots) == 2 and len(set(slots + [d])) == 3
    d2, s2 = pipeline.assignment_slots(3, 2, 2)
    assert len(set(s2 + [d2])) == 3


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


def test_apply_all_is_idempotent_on_copy(site_root, monkeypatch):
    _patch_ai(monkeypatch)
    # 이미 적용된 글 사본에 다시 돌려도 마크다운은 그대로(지시줄 각 1개·cover_image 1개)
    pipeline.apply_all(site_root, slugs=["2027-minimum-wage"], force=True)
    text1 = (site_root / "content" / "tools" / "2027-minimum-wage.md").read_text(encoding="utf-8")
    second = pipeline.apply_all(site_root, slugs=["2027-minimum-wage"])
    text2 = (site_root / "content" / "tools" / "2027-minimum-wage.md").read_text(encoding="utf-8")
    assert second[0]["changed"] is False
    assert text1 == text2
    assert text1.count("diagram-1.svg") == 1
    assert text1.count("photo-1.jpg") == 1
    assert text1.count("cover_image:") == 1
    front, body = md.parse_front_matter(text1)
    assert front["cover_image"] == "/assets/images/posts/2027-minimum-wage/cover.jpg"
    assert "post-figure" not in body  # 마크다운에는 지시줄만
    # 이미지 지시줄을 모두 지운 뒤 다시 적용하면 원래 자리로 돌아온다
    stripped_lines = [ln for ln in text1.split("\n")
                      if not (ln.startswith("![") and "/assets/images/posts/2027-minimum-wage/" in ln)]
    stripped = "\n".join(stripped_lines)
    (site_root / "content" / "tools" / "2027-minimum-wage.md").write_text(stripped, encoding="utf-8")
    third = pipeline.apply_all(site_root, slugs=["2027-minimum-wage"])
    assert third[0]["changed"] is True
    assert (site_root / "content" / "tools" / "2027-minimum-wage.md").read_text(encoding="utf-8") == text1


def test_auto_spec_and_attach_for_new_post(site_root, monkeypatch):
    _patch_ai(monkeypatch)
    front = {"title": "2027년 새 지원금 안내", "summary": ["대상: 새 지원금 대상자", "핵심: 최대 100만원", "다음: 공고 확인"]}
    sp = pipeline.resolve_spec({"posts": {}}, "brand-new-post", "subsidy", front)
    # 무검수 외부 검색(queries)은 제거 — 기본은 AI 생성
    assert sp["cover"]["type"] == "ai" and "queries" not in sp["cover"]
    assert sp["diagram"]["type"] == "list" and len(sp["diagram"]["items"]) == 3
    res = pipeline.attach_post(site_root, "subsidy", "brand-new-post", front,
                               "## 1. 안내\n\n본문입니다.\n\n## 2. 둘째\n\n본문입니다.\n\n## 3. 셋째\n\n본문입니다.\n",
                               spec={"cover": {"type": "card", "title": "새 지원금 안내"}})
    cover = site_root / res["cover_image"].lstrip("/")
    diagram = site_root / "/assets/images/posts/brand-new-post/diagram-1.svg".lstrip("/")
    photo = site_root / "/assets/images/posts/brand-new-post/photo-1.jpg".lstrip("/")
    assert cover.is_file() and diagram.is_file() and photo.is_file()
    assert res["cover_image"].endswith("cover.png")
    assert "![2027년 새 지원금 안내 핵심 요약 도표](/assets/images/posts/brand-new-post/diagram-1.svg" in res["body"]
    assert "/assets/images/posts/brand-new-post/photo-1.jpg" in res["body"]
    m = mf.load_manifest(site_root)
    assert m["posts"]["brand-new-post"]["cover_type"] == "card"
    assert m["posts"]["brand-new-post"]["photos"] == ["/assets/images/posts/brand-new-post/photo-1.jpg"]
    assert m["images"][res["cover_image"]]["width"] == 1200
    assert m["images"]["/assets/images/posts/brand-new-post/photo-1.jpg"]["source"] == "ai-generated"


def test_generate_attach_media_returns_cover_and_injects_directive(site_root, monkeypatch):
    _patch_ai(monkeypatch)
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
    assert "/assets/images/posts/gen-media-test/photo-1.jpg" in art["body"]
    fm = generate.front_matter(plan, art["title"], art["description"], art["summary"], cover_image=cover)
    assert f"cover_image: {cover}" in fm


# ── 빌드 연동 (대표 이미지·도표·og:image) ───────────────────────────────

def test_build_renders_cover_figure_diagram_and_og_image(site_root):
    site_build.build(site_root)
    html = (site_root / "public" / "tools" / "2027-minimum-wage" / "index.html").read_text(encoding="utf-8")
    assert '<figure class="post-cover">' in html
    assert 'src="/assets/images/posts/2027-minimum-wage/cover.jpg"' in html
    assert 'fetchpriority="high"' in html and 'style="aspect-ratio: 1200 / 630;"' in html
    assert '<figure class="post-figure">' in html
    assert 'src="/assets/images/posts/2027-minimum-wage/diagram-1.svg"' in html
    assert 'src="/assets/images/posts/2027-minimum-wage/photo-1.jpg"' in html
    assert 'loading="lazy"' in html and "aspect-ratio: 400 /" in html
    assert 'property="og:image" content="https://saenghwalkok.pages.dev/assets/images/posts/2027-minimum-wage/cover.jpg"' in html
    assert 'property="og:image:width" content="1200"' in html
    assert 'name="twitter:card" content="summary_large_image"' in html
    assert '"image":["https://saenghwalkok.pages.dev/assets/images/posts/2027-minimum-wage/cover.jpg"]' in html
    # 홈은 사이트 기본 og 카드
    home = (site_root / "public" / "index.html").read_text(encoding="utf-8")
    assert 'property="og:image" content="https://saenghwalkok.pages.dev/assets/images/og-default.png"' in home
    # 검수 통과한 외부 사진 글에는 출처 캡션
    photo_html = (site_root / "public" / "schedule" / "2026-saving-rates-top" / "index.html").read_text(encoding="utf-8")
    if (site_root / "assets/images/posts/2026-saving-rates-top/cover.jpg").is_file() and \
            (mf.load_manifest(site_root)["images"].get("/assets/images/posts/2026-saving-rates-top/cover.jpg") or {}).get("kind") == "cover-photo":
        assert '<span class="figure-credit">' in photo_html and "사진: " in photo_html
    # AI 생성 글은 출처 캡션이 없다
    ai_html = (site_root / "public" / "tools" / "2027-minimum-wage" / "index.html").read_text(encoding="utf-8")
    assert '<span class="figure-credit">' not in ai_html
    # 이미지 파일이 public으로 복사된다
    assert (site_root / "public" / "assets" / "images" / "posts" / "2027-minimum-wage" / "cover.jpg").is_file()
    assert (site_root / "public" / "assets" / "images" / "og-default.png").is_file()
    # CSS 규칙
    css = (site_root / "public" / "assets" / "style.css").read_text(encoding="utf-8")
    for needle in (".post-cover", ".post-figure", "aspect-ratio: 1200 / 630", ".figure-credit"):
        assert needle in css, needle
