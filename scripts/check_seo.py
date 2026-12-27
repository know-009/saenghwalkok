#!/usr/bin/env python3
"""생활콕 빌드 산출물 SEO·JSON-LD·사이트맵 정합 경량 검사 (표준 라이브러리만, 의존성 0).

검사 항목(2026-12-27 실측 프로토타입 정식 배치):
  - canonical: 404 제외 모든 페이지에 https://koktip.com + 실제 URL과 정확히 일치
  - meta description: 존재, 160자 이하
  - <h1> 정확히 1개(404 제외)
  - Open Graph 4종(og:title·og:description·og:url·og:image) 존재, og:image 파일 존재
  - JSON-LD: 파싱 가능 · @context schema.org · @type 존재
  - sitemap.xml URL ↔ indexable 페이지(noindex·404 제외) 1:1 일치

종료 코드: 0 통과 · 1 문제 발견 · 2 실행 불가(빌드 산출물/사이트맵 없음)

사용법:
    python3 scripts/check_seo.py                # public/ 검사
    python3 scripts/check_seo.py --dir public
    python3 scripts/check_seo.py --quiet        # 요약 한 줄만
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ORIGIN = "https://koktip.com"
OG_REQUIRED = ("og:title", "og:description", "og:url", "og:image")
SITEMAP_NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}


class PageParser(HTMLParser):
    """페이지의 title·meta·link·h1 개수·JSON-LD 스크립트를 모은다."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.metas: list[dict] = []
        self.links: list[dict] = []
        self.h1 = 0
        self.jsonld: list[str] = []
        self._in: str | None = None
        self._buf: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self._in = "title"
            self._buf = []
        elif tag == "meta":
            self.metas.append(a)
        elif tag == "link":
            self.links.append(a)
        elif tag == "h1":
            self.h1 += 1
        elif tag == "script" and a.get("type") == "application/ld+json":
            self._in = "jsonld"
            self._buf = []

    def handle_data(self, data):
        if self._in:
            self._buf.append(data)

    def handle_endtag(self, tag):
        if tag == "title" and self._in == "title":
            self.title = "".join(self._buf).strip()
            self._in = None
        elif tag == "script" and self._in == "jsonld":
            self.jsonld.append("".join(self._buf))
            self._in = None

    def robots(self) -> str:
        return " ".join(m.get("content", "") for m in self.metas if m.get("name") == "robots").lower()

    def meta_description(self) -> str:
        return next((m.get("content", "") for m in self.metas if m.get("name") == "description"), "")

    def canonical(self) -> str:
        return next((l.get("href", "") for l in self.links if l.get("rel") == "canonical"), "")

    def og(self) -> dict[str, str]:
        return {m.get("property"): m.get("content", "") for m in self.metas if m.get("property")}


def url_for(rel: Path) -> str:
    """public/ 기준 상대 경로 → 사이트 URL 경로."""
    if rel.as_posix() == "index.html":
        return "/"
    if rel.name == "index.html":
        return "/" + rel.parent.as_posix() + "/"
    return "/" + rel.as_posix()


def check_site(public_dir: Path | str, origin: str = DEFAULT_ORIGIN) -> dict:
    """public/ 폴더를 검사해 결과 dict를 돌려준다.

    반환: {"ok": bool, "issues": [...], "html_count": int, "sitemap_count": int,
           "indexable_count": int, "jsonld_types": Counter, "missing": str | None, "ms": float}
    """
    t0 = time.perf_counter()
    pub = Path(public_dir)
    out: dict = {"ok": False, "issues": [], "html_count": 0, "sitemap_count": 0,
                 "indexable_count": 0, "jsonld_types": Counter(), "missing": None, "ms": 0.0}
    if not pub.is_dir():
        out["missing"] = f"빌드 산출물 폴더가 없습니다: {pub}"
        return out
    sitemap = pub / "sitemap.xml"
    if not sitemap.is_file():
        out["missing"] = f"sitemap.xml이 없습니다: {sitemap}"
        return out

    files = sorted(pub.rglob("*.html"))
    issues: list[str] = out["issues"]
    page_info: dict[str, PageParser] = {}
    types: Counter = out["jsonld_types"]
    for f in files:
        rel = f.relative_to(pub)
        url = url_for(rel)
        p = PageParser()
        p.feed(f.read_text(encoding="utf-8"))
        page_info[url] = p
        is_404 = rel.as_posix() == "404.html"
        robots = p.robots()
        canonical = p.canonical()
        desc = p.meta_description()
        if not is_404:
            if not canonical.startswith(origin):
                issues.append(f"{url}: canonical 없음/상대경로 ({canonical!r})")
            elif canonical != origin + url:
                issues.append(f"{url}: canonical 불일치 {canonical} ≠ {origin + url}")
            if not desc:
                issues.append(f"{url}: meta description 없음")
            elif len(desc) > 160:
                issues.append(f"{url}: meta description {len(desc)}자(>160)")
            if p.h1 != 1:
                issues.append(f"{url}: <h1> {p.h1}개")
            if "noindex" in robots:
                issues.append(f"{url}: noindex 페이지인데 사이트맵 후보")
        og = p.og()
        for k in OG_REQUIRED:
            if not og.get(k):
                issues.append(f"{url}: {k} 없음")
        if og.get("og:image", "").startswith(origin):
            img_rel = og["og:image"][len(origin):].lstrip("/")
            if not (pub / img_rel).exists():
                issues.append(f"{url}: og:image 파일 없음 {img_rel}")
        for i, raw in enumerate(p.jsonld):
            try:
                data = json.loads(raw)
                if not str(data.get("@context", "")).startswith("https://schema.org"):
                    issues.append(f"{url}: JSON-LD[{i}] @context 누락/불일치")
                elif not data.get("@type"):
                    issues.append(f"{url}: JSON-LD[{i}] @type 누락")
                else:
                    types[data.get("@type")] += 1
            except Exception as e:  # noqa: BLE001
                issues.append(f"{url}: JSON-LD[{i}] 파싱 실패 {e}")

    # sitemap ↔ 실제 indexable 페이지 1:1
    try:
        sm = ET.parse(sitemap).getroot()
        sm_urls = {u.find("s:loc", SITEMAP_NS).text.replace(origin, "") for u in sm.findall("s:url", SITEMAP_NS)}
    except Exception as e:  # noqa: BLE001
        issues.append(f"sitemap.xml 파싱 실패: {e}")
        out["ms"] = (time.perf_counter() - t0) * 1000
        return out
    actual = {u for u, p in page_info.items()
              if u != "/404.html" and "noindex" not in p.robots()}
    for u in sorted(sm_urls - actual):
        issues.append(f"sitemap URL인데 페이지 없음: {u}")
    for u in sorted(actual - sm_urls):
        issues.append(f"페이지가 사이트맵에 누락: {u}")

    out["html_count"] = len(files)
    out["sitemap_count"] = len(sm_urls)
    out["indexable_count"] = len(actual)
    out["ms"] = (time.perf_counter() - t0) * 1000
    out["ok"] = not issues
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="생활콕 SEO·JSON-LD·사이트맵 정합 검사 (표준 라이브러리)")
    ap.add_argument("--dir", default=None, help="검사할 빌드 산출물 폴더(기본: public/)")
    ap.add_argument("--origin", default=DEFAULT_ORIGIN, help=f"사이트 origin (기본 {DEFAULT_ORIGIN})")
    ap.add_argument("--quiet", action="store_true", help="요약 한 줄만 출력")
    ap.add_argument("--max-issues", type=int, default=30)
    args = ap.parse_args(argv)

    pub = Path(args.dir) if args.dir else ROOT / "public"
    res = check_site(pub, origin=args.origin.rstrip("/"))
    if res["missing"]:
        print(f"[check_seo] {res['missing']}\n  - 먼저 `python3 scripts/build.py --full --clean`을 실행하세요.",
              file=sys.stderr)
        return 2
    issues = res["issues"]
    print(f"[check_seo] html {res['html_count']}장 · sitemap {res['sitemap_count']}개 · "
          f"실제 {res['indexable_count']}개 | {res['ms']:.0f}ms | 문제 {len(issues)}건")
    for s in issues[:args.max_issues]:
        print("  -", s)
    if len(issues) > args.max_issues:
        print(f"  … 외 {len(issues) - args.max_issues}건")
    if not args.quiet:
        print("JSON-LD 타입:", dict(res["jsonld_types"]))
    if issues:
        print(f"[check_seo] FAIL — 문제 {len(issues)}건", file=sys.stderr)
        return 1
    print("[check_seo] PASS — canonical·description·h1·OG·JSON-LD·사이트맵 1:1 정합")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
