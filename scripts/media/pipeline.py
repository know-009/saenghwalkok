#!/usr/bin/env python3
"""생활콕 이미지 파이프라인 — 글마다 대표 이미지 1장 + 본문 인포그래픽 1장을 자동으로 만든다.

흐름:
  1) resolve_spec: data/media_specs.json의 큐레이션 스펙(없으면 글 제목·요약으로 자동 스펙)
  2) ensure_cover: CC0/PD 실사 사진(Wikimedia Commons) 또는 자체 생성 카드(1200×630)
  3) ensure_diagram: 글 핵심 내용을 담은 반응형 SVG 인포그래픽(400px viewBox)
  4) 매니페스트(assets/images/posts/manifest.json) 갱신
  5) 마크다운 front matter에 cover_image, 본문에 `![alt](...)` 이미지 줄 삽입(멱등)

사용법:
    python3 scripts/media/pipeline.py --all              # content/ 17편 전체에 적용
    python3 scripts/media/pipeline.py --slug 2027-minimum-wage --force
    python3 scripts/media/pipeline.py --stats            # 적용 현황·용량 출력
    python3 scripts/media/pipeline.py --og-default       # 사이트 기본 og 카드 생성
"""
from __future__ import annotations

import argparse
import io
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from PIL import Image, ImageOps  # noqa: E402

from media import diagrams, manifest as mf, sources, thumbs  # noqa: E402

KST = timezone(timedelta(hours=9))
SECTION_LABELS = {
    "calendar": "생활정보 캘린더",
    "subsidy": "지원금·정책",
    "trend": "트렌드 해결법",
    "schedule": "금융·일정",
    "fortune": "운세·꿈해몽",
    "tools": "무료 도구",
}
SECTION_DEFAULT_QUERIES = {
    "calendar": ["desk calendar", "wall calendar"],
    "subsidy": ["government office documents", "application form paper"],
    "trend": ["newspaper finance", "newspaper"],
    "schedule": ["piggy bank savings", "coins jar"],
    "tools": ["calculator desk", "piggy bank savings"],
    "fortune": [],
}
SECTIONS = ("calendar", "subsidy", "trend", "schedule", "fortune", "tools")

FM_RE = re.compile(r"^---\n(.*?)\n---\n", re.S)
DIRECTIVE_RE = re.compile(r'^!\[([^\]]*)\]\((\S+?)(?:\s+"([^"]*)")?\)\s*$')
H2_RE = re.compile(r"^##\s+")


def today_kst() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d")


def clean_inline(text: str) -> str:
    """이미지 alt·캡션용 한 줄 텍스트 — 마크다운 이미지 문법을 깨는 문자를 지운다."""
    s = str(text or "").replace("\n", " ")
    for ch in '[]()"':
        s = s.replace(ch, " ")
    return " ".join(s.split()).strip()


def directive(alt: str, url: str, caption: str = "") -> str:
    alt = clean_inline(alt)
    caption = clean_inline(caption)
    if caption and caption[-1] not in ".!?":
        caption += "."
    return f"![{alt}]({url}" + (f' "{caption}"' if caption else "") + ")"


# ---------------------------------------------------------------------------
# 스펙 해석 (큐레이션 → 없으면 자동)
# ---------------------------------------------------------------------------

def auto_cover(front: dict, section: str) -> dict:
    if section == "fortune":
        return {"type": "card"}
    title = front.get("title", "")
    return {
        "type": "photo",
        "queries": list(SECTION_DEFAULT_QUERIES.get(section, [])) or [title],
    }


def auto_diagram(front: dict, section: str) -> dict:
    items = []
    for line in front.get("summary") or []:
        s = str(line).strip()
        if ":" in s:
            k, v = s.split(":", 1)
            items.append({"title": k.strip(), "desc": v.strip()})
        elif "：" in s:
            k, v = s.split("：", 1)
            items.append({"title": k.strip(), "desc": v.strip()})
        elif s:
            items.append({"title": s})
    if not items:
        items = [{"title": front.get("title", "")}]
    return {
        "type": "list",
        "title": "한눈에 보기",
        "items": items,
        "alt": f"{front.get('title', '')} 핵심 요약 도표",
        "caption": "글의 핵심 내용을 도표로 정리했습니다.",
    }


def resolve_spec(specs: dict, slug: str, section: str, front: dict) -> dict:
    post = (specs.get("posts") or {}).get(slug) or {}
    cover = dict(post.get("cover") or {})
    diagram = dict(post.get("diagram") or {})
    if not cover:
        cover = auto_cover(front, section)
    cover.setdefault("type", "photo" if cover.get("queries") else "card")
    if not diagram:
        diagram = auto_diagram(front, section)

    title = front.get("title", "").strip()
    cover["alt"] = clean_inline(cover.get("alt") or f"{title} 대표 이미지")
    cover["caption"] = clean_inline(cover.get("caption") or "")
    diagram["alt"] = clean_inline(diagram.get("alt") or f"{title} 인포그래픽")
    diagram["caption"] = clean_inline(diagram.get("caption") or "글의 핵심 내용을 도표로 정리했습니다.")
    if "insert_before_h2" in post and "insert_before_h2" not in diagram:
        diagram["insert_before_h2"] = post["insert_before_h2"]
    return {"cover": cover, "diagram": diagram}


def merge_partial_spec(base: dict, spec: dict | None) -> dict:
    """plan["media"]처럼 일부 필드만 지정한 스펙을 기본 스펙 위에 덮어쓴다."""
    if not spec:
        return base
    mc = {**base["cover"], **(spec.get("cover") or {})}
    md = {**base["diagram"], **(spec.get("diagram") or {})}
    if spec.get("insert_before_h2") is not None:
        md["insert_before_h2"] = spec["insert_before_h2"]
    mc["alt"] = clean_inline(mc.get("alt") or base["cover"]["alt"])
    mc["caption"] = clean_inline(mc.get("caption") or "")
    md["alt"] = clean_inline(md.get("alt") or base["diagram"]["alt"])
    md["caption"] = clean_inline(md.get("caption") or base["diagram"]["caption"])
    return {"cover": mc, "diagram": md}


# ---------------------------------------------------------------------------
# 이미지 생성
# ---------------------------------------------------------------------------

def _slug_dir(root: Path, slug: str) -> Path:
    return (Path(root) / "assets" / "images" / "posts" / slug)


def _card_cover(root: Path, section: str, slug: str, front: dict, cover: dict) -> dict:
    sdir = _slug_dir(root, slug)
    png = sdir / "cover.png"
    img = thumbs.render_card(
        title=cover.get("title") or front.get("title", ""),
        badge=cover.get("badge") or SECTION_LABELS.get(section, "생활콕"),
        highlight=cover.get("highlight"),
        highlight_label=cover.get("highlight_label"),
        subtitle=cover.get("subtitle"),
    )
    thumbs.save_card(img, png, as_png=True)
    old = sdir / "cover.jpg"
    if old.exists():
        old.unlink()
    url = mf.post_image_url(slug, "cover.png")
    return {
        "slug": slug, "section": section, "kind": "cover-card", "requested_type": "card",
        "width": thumbs.W, "height": thumbs.H, "alt": cover["alt"], "caption": cover.get("caption", ""),
        "credit": "", "credit_url": "", "license": "자체 생성(생활콕)", "source": "generated",
        "generated_at": today_kst(),
    }


def _photo_cover(root: Path, section: str, slug: str, cover: dict) -> dict | None:
    cand = None
    if cover.get("file"):
        cand = sources.fetch_commons_file(cover["file"])
        if cand is None:
            print(f"  ! 지정 사진 확인 실패(라이선스/존재): {cover['file']} — 검색으로 대체", file=sys.stderr)
    if cand is None:
        queries = [q for q in (cover.get("queries") or []) if str(q).strip()]
        if queries:
            cand, _ = sources.find_photo(queries, limit_per_query=int(cover.get("limit", 8)),
                                         allow_openverse=bool(cover.get("openverse")))
    if cand is None:
        return None
    try:
        raw = sources.download_bytes(cand["thumb_url"])
        img = Image.open(io.BytesIO(raw))
        img = ImageOps.exif_transpose(img).convert("RGB")
    except Exception as e:  # noqa: BLE001 — 다운로드·디코딩 실패는 카드 폴백
        print(f"  ! 사진 다운로드 실패({e}) — 카드로 대체", file=sys.stderr)
        return None
    if img.width < 1200 or img.height < 630:
        return None
    centering = cover.get("centering") or [0.5, 0.5]
    fitted = ImageOps.fit(img, (1200, 630), method=Image.LANCZOS, centering=(float(centering[0]), float(centering[1])))
    sdir = _slug_dir(root, slug)
    sdir.mkdir(parents=True, exist_ok=True)
    jpg = sdir / "cover.jpg"
    fitted.save(jpg, format="JPEG", quality=82, optimize=True, progressive=True)
    old = sdir / "cover.png"
    if old.exists():
        old.unlink()
    url = mf.post_image_url(slug, "cover.jpg")
    return {
        "slug": slug, "section": section, "kind": "cover-photo", "requested_type": "photo",
        "width": 1200, "height": 630, "alt": cover["alt"], "caption": cover.get("caption", ""),
        "credit": sources.credit_text(cand), "credit_url": cand.get("page_url", ""),
        "license": cand.get("license_short", ""), "license_url": cand.get("license_url", ""),
        "source": cand.get("source", ""), "source_title": cand.get("file_title", ""),
        "source_url": cand.get("page_url", ""), "artist": cand.get("artist", ""),
        "fetched_at": today_kst(),
    }


def ensure_cover(root: Path, section: str, slug: str, front: dict, cover: dict,
                 manifest: dict, force: bool = False) -> dict:
    """대표 이미지 확보. 이미 있으면(요청 유형이 같으면) 재사용한다."""
    existing = (manifest.get("posts") or {}).get(slug) or {}
    url_existing = existing.get("cover")
    entry_existing = (manifest.get("images") or {}).get(url_existing) if url_existing else None
    if (not force and entry_existing and entry_existing.get("requested_type") == cover.get("type")
            and mf.url_to_disk(url_existing, root).is_file()):
        return entry_existing

    if cover.get("type") == "photo":
        entry = _photo_cover(root, section, slug, cover)
        if entry is not None:
            return entry
        entry = _card_cover(root, section, slug, front, cover)
        entry["photo_fallback"] = True
        return entry
    return _card_cover(root, section, slug, front, cover)


def ensure_diagram(root: Path, section: str, slug: str, diagram: dict, force: bool = False) -> dict:
    url = mf.post_image_url(slug, "diagram-1.svg")
    svg, w, h = diagrams.build_svg(diagram, SECTION_LABELS.get(section, ""))
    p = mf.url_to_disk(url, root)
    p.parent.mkdir(parents=True, exist_ok=True)
    if force or (not p.exists()) or p.read_text(encoding="utf-8") != svg:
        p.write_text(svg, encoding="utf-8")
    return {
        "slug": slug, "section": section, "kind": "diagram",
        "diagram_type": diagram.get("type", "list"), "width": w, "height": h,
        "alt": diagram["alt"], "caption": diagram.get("caption", ""),
        "credit": "", "credit_url": "", "license": "자체 생성(생활콕)", "source": "generated",
        "generated_at": today_kst(),
    }


# ---------------------------------------------------------------------------
# 마크다운 반영 (멱등)
# ---------------------------------------------------------------------------

def set_cover_in_front(front_block: str, cover_url: str) -> str:
    inner = front_block[4:].rstrip("\n")
    if inner.endswith("---"):
        inner = inner[:-3].rstrip("\n")
    lines = [ln for ln in inner.split("\n") if ln.strip() != ""]
    found = False
    for i, line in enumerate(lines):
        if line.startswith("cover_image:"):
            lines[i] = f"cover_image: {cover_url}"
            found = True
    if not found:
        while lines and lines[-1].strip() == "":
            lines.pop()
        lines.append(f"cover_image: {cover_url}")
    return "---\n" + "\n".join(lines) + "\n---\n"


def strip_post_directives(body: str, slug: str) -> str:
    prefix = f"/assets/images/posts/{slug}/"
    out = []
    for line in body.split("\n"):
        m = DIRECTIVE_RE.match(line.strip())
        if m and m.group(2).startswith(prefix):
            continue
        out.append(line)
    text = "\n".join(out)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text


def insert_diagram_directive(body: str, alt: str, url: str, caption: str, before_h2: int | None) -> str:
    """FAQ를 뺀 ## 소제목 중 before_h2번째(1부터) 앞에 도표를 넣는다."""
    lines = body.split("\n")
    h2 = [i for i, l in enumerate(lines) if H2_RE.match(l)]
    content_h2 = [i for i in h2 if "자주 묻는 질문" not in lines[i]]
    faq_h2 = [i for i in h2 if "자주 묻는 질문" in lines[i]]
    targets = content_h2 + faq_h2[:1]  # 마지막 자리(=FAQ 바로 앞)까지 허용
    if not targets:
        return body
    n = len(targets)
    idx = int(before_h2) if before_h2 else min(3, n)
    idx = max(1, min(idx, n))
    target = targets[idx - 1]
    insert_at = target
    while insert_at > 0 and lines[insert_at - 1].strip() == "":
        insert_at -= 1
    line = directive(alt, url, caption)
    new_lines = lines[:insert_at] + ["", line, ""] + lines[target:]
    return "\n".join(new_lines)


def attach_post(root: Path, section: str, slug: str, front: dict, body: str, *,
                spec: dict | None = None, force: bool = False, manifest: dict | None = None,
                save: bool = True) -> dict:
    """글 하나에 대표 이미지·도표를 만들고 본문(front cover_image + 이미지 줄)을 돌려준다.

    manifest를 넘기면 호출자가 메모리에서 관리한다(배치 처리용). save=True면 파일에 저장한다.
    """
    root = Path(root)
    own_manifest = manifest is None
    if own_manifest:
        manifest = mf.load_manifest(root)
    specs = mf.load_specs(root)
    sp = merge_partial_spec(resolve_spec(specs, slug, section, front), spec)

    cover_entry = ensure_cover(root, section, slug, front, sp["cover"], manifest, force=force)
    cover_url = mf.post_image_url(slug, "cover.png" if cover_entry["kind"] == "cover-card" else "cover.jpg")
    cover_entry["url"] = cover_url
    diagram_entry = ensure_diagram(root, section, slug, sp["diagram"], force=force)
    diagram_url = mf.post_image_url(slug, "diagram-1.svg")
    diagram_entry["url"] = diagram_url

    manifest.setdefault("images", {})
    manifest.setdefault("posts", {})
    manifest["images"][cover_url] = cover_entry
    manifest["images"][diagram_url] = diagram_entry
    manifest["posts"][slug] = {
        "section": section,
        "cover": cover_url,
        "cover_type": "card" if cover_entry["kind"] == "cover-card" else "photo",
        "cover_alt": cover_entry.get("alt", ""),
        "diagram": diagram_url,
        "diagram_type": diagram_entry.get("diagram_type", ""),
        "diagram_alt": diagram_entry.get("alt", ""),
    }

    new_body = strip_post_directives(body, slug)
    new_body = insert_diagram_directive(
        new_body, diagram_entry["alt"], diagram_url, sp["diagram"].get("caption", ""),
        sp["diagram"].get("insert_before_h2"),
    )
    if save:
        mf.save_manifest(manifest, root)
    return {
        "cover_image": cover_url,
        "body": new_body,
        "cover": cover_entry,
        "diagram": diagram_entry,
        "manifest": manifest,
    }


def attach_markdown_text(text: str, root: Path, section: str, slug: str, *, force: bool = False,
                         manifest: dict | None = None, save: bool = True) -> dict:
    """마크다운 파일 원문(front matter 포함)을 갱신해 돌려준다."""
    m = FM_RE.match(text)
    if not m:
        raise ValueError(f"front matter를 찾지 못했습니다: {slug}")
    from markdown_lite import parse_front_matter  # noqa: E402

    front, body = parse_front_matter(text)
    res = attach_post(root, section, slug, front, body, force=force, manifest=manifest, save=save)
    front_block = set_cover_in_front(m.group(0), res["cover_image"])
    new_text = front_block + res["body"]
    if not new_text.endswith("\n"):
        new_text += "\n"
    res["text"] = new_text
    res["front_block"] = front_block
    return res


# ---------------------------------------------------------------------------
# 배치·통계
# ---------------------------------------------------------------------------

def iter_posts(root: Path = ROOT):
    root = Path(root)
    for sec in SECTIONS:
        d = root / "content" / sec
        if not d.is_dir():
            continue
        for p in sorted(d.glob("*.md")):
            if p.name.startswith("_"):
                continue
            yield sec, p


def apply_all(root: Path = ROOT, slugs: list[str] | None = None, force: bool = False) -> list[dict]:
    root = Path(root)
    manifest = mf.load_manifest(root)
    results = []
    for sec, p in iter_posts(root):
        if slugs and p.stem not in slugs:
            continue
        text = p.read_text(encoding="utf-8")
        res = attach_markdown_text(text, root, sec, p.stem, force=force, manifest=manifest, save=False)
        if res["text"] != text:
            p.write_text(res["text"], encoding="utf-8")
        results.append({
            "section": sec, "slug": p.stem,
            "cover": res["cover_image"], "cover_kind": res["cover"]["kind"],
            "diagram": res["diagram"].get("diagram_type"),
            "diagram_height": res["diagram"]["height"],
            "changed": res["text"] != text,
        })
    mf.save_manifest(manifest, root)
    return results


def ensure_og_default(root: Path = ROOT) -> Path:
    root = Path(root)
    path = mf.url_to_disk(mf.OG_DEFAULT, root)
    img = thumbs.render_og_default()
    thumbs.save_card(img, path, as_png=True)
    return path


def media_stats(root: Path = ROOT) -> dict:
    root = Path(root)
    manifest = mf.load_manifest(root)
    posts = manifest.get("posts") or {}
    total_bytes = 0
    for f in (root / "assets" / "images").rglob("*"):
        if f.is_file():
            total_bytes += f.stat().st_size
    per_post = {}
    for slug, meta in posts.items():
        files = []
        for key in ("cover", "diagram"):
            url = meta.get(key)
            if url:
                fp = mf.url_to_disk(url, root)
                files.append((url, fp.stat().st_size if fp.is_file() else 0))
        per_post[slug] = {"cover_type": meta.get("cover_type"), "diagram_type": meta.get("diagram_type"),
                          "bytes": sum(s for _, s in files)}
    return {"posts": len(posts), "total_bytes": total_bytes, "per_post": per_post,
            "images": len(manifest.get("images") or {})}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="생활콕 이미지(대표 사진·도표) 파이프라인")
    ap.add_argument("--all", action="store_true", help="content/ 모든 글에 적용")
    ap.add_argument("--slug", action="append", default=[], help="특정 slug만 적용(반복 가능)")
    ap.add_argument("--force", action="store_true", help="이미지를 다시 생성")
    ap.add_argument("--stats", action="store_true", help="적용 현황·용량 출력")
    ap.add_argument("--og-default", action="store_true", help="사이트 기본 og 카드 생성")
    ap.add_argument("--root", default=str(ROOT))
    args = ap.parse_args(argv)
    root = Path(args.root)

    if args.og_default:
        p = ensure_og_default(root)
        print(f"[media] og 기본 카드 생성: {p.relative_to(root)} ({p.stat().st_size:,}B)")

    if args.all or args.slug:
        results = apply_all(root, slugs=args.slug or None, force=args.force)
        for r in results:
            print(f"[media] {r['section']}/{r['slug']}: cover={r['cover_kind']} diagram={r['diagram']} "
                  f"({r['diagram_height']}px) {'갱신' if r['changed'] else '변동없음'}")
        print(f"[media] {len(results)}편 처리")

    if args.stats or not (args.all or args.slug or args.og_default):
        st = media_stats(root)
        print(f"[media] 등록 글 {st['posts']}편 · 이미지 {st['images']}개 · 총 {st['total_bytes']:,}B "
              f"({st['total_bytes'] / 1024:.1f}KB)")
        for slug, meta in st["per_post"].items():
            print(f"  - {slug}: {meta['cover_type']}/{meta['diagram_type']} · {meta['bytes'] / 1024:.1f}KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
