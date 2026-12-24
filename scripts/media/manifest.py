#!/usr/bin/env python3
"""이미지 매니페스트 — assets/images/posts/manifest.json.

모든 글 이미지는 이 매니페스트에 등록한다.
- images[url] = {width, height, alt, caption, credit, credit_url, license, source, kind, slug, section ...}
- posts[slug] = {section, cover, cover_type, diagram, diagram_type}

빌더(build.py)는 width/height로 CLS 방지 속성을 넣고, og:image·캡션·출처를 매니페스트에서 읽는다.
검증기(validate_post.py)는 글에 쓰인 모든 이미지가 매니페스트에 width/height와 함께 있는지 확인한다.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST_REL = Path("assets") / "images" / "posts" / "manifest.json"
SPECS_REL = Path("data") / "media_specs.json"
OG_DEFAULT = "/assets/images/og-default.png"
POST_IMAGE_PREFIX = "/assets/images/posts/"


def manifest_path(root: Path | str = ROOT) -> Path:
    return Path(root) / MANIFEST_REL


def specs_path(root: Path | str = ROOT) -> Path:
    return Path(root) / SPECS_REL


def empty_manifest() -> dict:
    return {"schema": 1, "images": {}, "posts": {}}


def load_manifest(root: Path | str = ROOT) -> dict:
    p = manifest_path(root)
    if not p.is_file():
        return empty_manifest()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty_manifest()
    if not isinstance(data, dict):
        return empty_manifest()
    data.setdefault("schema", 1)
    data.setdefault("images", {})
    data.setdefault("posts", {})
    if not isinstance(data["images"], dict):
        data["images"] = {}
    if not isinstance(data["posts"], dict):
        data["posts"] = {}
    return data


def save_manifest(manifest: dict, root: Path | str = ROOT) -> Path:
    p = manifest_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    out = dict(manifest)  # external_rejected 같은 보조 키 보존
    out.update({
        "schema": 1,
        "images": dict(sorted((manifest.get("images") or {}).items())),
        "posts": dict(sorted((manifest.get("posts") or {}).items())),
    })
    p.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return p


def url_to_disk(url: str, root: Path | str = ROOT) -> Path:
    """'/assets/images/posts/x/cover.jpg' → <root>/assets/images/posts/x/cover.jpg"""
    if not url.startswith("/") or url.startswith("//"):
        raise ValueError(f"로컬 절대경로가 아닙니다: {url}")
    return Path(root) / url.lstrip("/")


def post_image_url(slug: str, filename: str) -> str:
    return f"{POST_IMAGE_PREFIX}{slug}/{filename}"


def load_specs(root: Path | str = ROOT) -> dict:
    p = specs_path(root)
    if not p.is_file():
        return {"version": 1, "posts": {}}
    data = json.loads(p.read_text(encoding="utf-8"))
    data.setdefault("posts", {})
    return data
