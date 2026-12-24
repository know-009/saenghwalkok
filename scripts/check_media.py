#!/usr/bin/env python3
"""생활콕 이미지(대표 사진·도표) 실제 브라우저 검증 — Playwright 375×812 모바일.

- 17편 모든 글을 모바일 375×812로 열어 main 안의 모든 <img>가 실제로 로드(naturalWidth > 0)되고
  alt가 있으며 가로 넘침이 없는지 확인한다.
- 대표 글 몇 편은 전체 페이지 스크린샷을 저장한다(--shots).

사용법:
    python3 scripts/check_media.py
    python3 scripts/check_media.py --shots /workspace/outputs/blog_media_shots
"""
from __future__ import annotations

import argparse
import functools
import http.server
import json
import os
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_SYSLIBS = Path(os.environ.get("PLAYWRIGHT_SYSLIBS", ROOT.parents[1] / ".syslibs" / "root" / "usr" / "lib" / "x86_64-linux-gnu"))
if _SYSLIBS.is_dir():
    _prev = os.environ.get("LD_LIBRARY_PATH", "")
    if str(_SYSLIBS) not in _prev.split(":"):
        os.environ["LD_LIBRARY_PATH"] = str(_SYSLIBS) + (":" + _prev if _prev else "")

SECTIONS = ("calendar", "subsidy", "trend", "schedule", "fortune", "tools")
DEFAULT_SHOT_SLUGS = ("2027-minimum-wage", "2026-deposit-rates-top", "2027-lunar-holidays-seollal")

IMG_JS = r"""
() => {
  const vw = window.innerWidth;
  const doc = document.documentElement;
  const out = { vw, overflow: Math.max(doc.scrollWidth, document.body.scrollWidth) - vw, images: [] };
  for (const im of document.querySelectorAll('main img')) {
    const r = im.getBoundingClientRect();
    const fig = im.closest('figure');
    out.images.push({
      src: im.getAttribute('src'),
      alt: im.getAttribute('alt') || '',
      complete: im.complete,
      naturalWidth: im.naturalWidth,
      naturalHeight: im.naturalHeight,
      renderedWidth: Math.round(r.width),
      renderedHeight: Math.round(r.height),
      figure: fig ? fig.className : '',
      loading: im.getAttribute('loading') || '',
      hasSizeAttrs: !!(im.getAttribute('width') && im.getAttribute('height')),
      aspect: im.style.aspectRatio || '',
    });
  }
  return out;
}
"""


def collect_article_urls(public: Path) -> list[tuple[str, str]]:
    """이미지 매니페스트에 등록된 글만 검사 대상으로 삼는다(도구 페이지 제외)."""
    mp = public / "assets" / "images" / "posts" / "manifest.json"
    if not mp.is_file():
        return []
    manifest = json.loads(mp.read_text(encoding="utf-8"))
    posts = manifest.get("posts") or {}
    urls = []
    for sec in SECTIONS:
        for slug, meta in sorted(posts.items()):
            if meta.get("section") != sec:
                continue
            if (public / sec / slug / "index.html").is_file():
                urls.append((slug, f"/{sec}/{slug}/"))
    return urls


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):  # noqa: D401
        pass


def serve(directory: Path):
    handler = functools.partial(QuietHandler, directory=str(directory))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def load_all_images(page) -> None:
    """lazy 이미지까지 전부 로드되도록 eager로 바꾸고 모든 img.complete를 기다린다."""
    page.evaluate("() => { document.querySelectorAll('main img').forEach(im => { im.loading = 'eager'; }); }")
    page.wait_for_function("() => Array.from(document.querySelectorAll('main img')).every(im => im.complete)", timeout=15000)
    page.wait_for_timeout(120)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="생활콕 이미지 로드 검증(Playwright 375×812)")
    ap.add_argument("--public", default=str(ROOT / "public"))
    ap.add_argument("--shots", default=None, help="스크린샷 저장 폴더")
    ap.add_argument("--shot-slugs", default=",".join(DEFAULT_SHOT_SLUGS))
    ap.add_argument("--width", type=int, default=375)
    ap.add_argument("--height", type=int, default=812)
    args = ap.parse_args(argv)

    public = Path(args.public)
    if not (public / "index.html").exists():
        print("[check_media] public/index.html 없음 — 먼저 scripts/build.py --full 실행")
        return 2
    shot_slugs = [s.strip() for s in args.shot_slugs.split(",") if s.strip()]

    from playwright.sync_api import sync_playwright

    urls = collect_article_urls(public)
    server = serve(public)
    base = f"http://127.0.0.1:{server.server_address[1]}"
    failures: list[dict] = []
    pages_report: list[dict] = []
    shots: list[str] = []
    total_imgs = 0
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            ctx = browser.new_context(viewport={"width": args.width, "height": args.height}, device_scale_factor=2)
            page = ctx.new_page()
            for slug, url in urls:
                page.goto(base + url, wait_until="load")
                load_all_images(page)
                res = page.evaluate(IMG_JS)
                bad_imgs = []
                for im in res["images"]:
                    total_imgs += 1
                    if not im["complete"] or im["naturalWidth"] <= 0:
                        bad_imgs.append({"issue": "not-loaded", **im})
                    if not im["alt"].strip():
                        bad_imgs.append({"issue": "missing-alt", **im})
                    if not im["hasSizeAttrs"] or not im["aspect"]:
                        bad_imgs.append({"issue": "missing-cls-attrs", **im})
                    if im["renderedWidth"] > args.width:
                        bad_imgs.append({"issue": "too-wide", **im})
                ok = (not bad_imgs) and res["overflow"] <= 1 and len(res["images"]) >= 2
                rec = {"slug": slug, "url": url, "images": len(res["images"]), "overflow": res["overflow"],
                       "ok": ok, "details": [{"src": im["src"], "natural": f'{im["naturalWidth"]}x{im["naturalHeight"]}',
                                              "rendered": f'{im["renderedWidth"]}x{im["renderedHeight"]}', "alt": im["alt"]}
                                             for im in res["images"]]}
                pages_report.append(rec)
                if not ok:
                    failures.append({"slug": slug, "bad": bad_imgs, "overflow": res["overflow"],
                                     "image_count": len(res["images"])})
                if args.shots and slug in shot_slugs:
                    outdir = Path(args.shots)
                    outdir.mkdir(parents=True, exist_ok=True)
                    page.evaluate("window.scrollTo(0, 0)")
                    page.screenshot(path=str(outdir / f"{slug}_375x812_top.png"))
                    page.screenshot(path=str(outdir / f"{slug}_375x812_full.png"), full_page=True)
                    shots.append(str(outdir / f"{slug}_375x812_top.png"))
                    shots.append(str(outdir / f"{slug}_375x812_full.png"))
            ctx.close()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()

    summary = {
        "viewport": f"{args.width}x{args.height}",
        "articles": len(urls),
        "images_checked": total_imgs,
        "pass": sum(1 for p in pages_report if p["ok"]),
        "failures": len(failures),
        "screenshots": shots,
        "details": failures,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    if args.shots:
        (Path(args.shots) / "report.json").write_text(json.dumps({"summary": summary, "pages": pages_report}, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
