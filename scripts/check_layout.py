#!/usr/bin/env python3
"""생활콕 레이아웃 검증 — 모바일 375×812 / 320×640 / 데스크톱 1280×900에서 넘침 0·잘림 0 확인.

사용법:
    python3 scripts/check_layout.py                 # public/ 전체 페이지 + 고정 샘플 검사
    python3 scripts/check_layout.py --shots DIR     # 스크린샷 저장(선택)
    python3 scripts/check_layout.py --no-stress     # 고정 샘플(tests/fixtures/layout_stress.html) 생략

검사 항목(각 페이지·각 뷰포트):
  1) 가로 넘침: root/body scrollWidth <= viewport width (허용 오차 1px)
  2) 화면 밖 요소: 모든 요소의 getBoundingClientRect가 [0, viewport width] 밖으로 나가지 않음
     (.skip-link, .visually-hidden은 의도적으로 화면 밖 배치라 제외)
  3) 텍스트 잘림: scrollWidth > clientWidth + 1 이면서 스크롤 가능(overflow-x: auto/scroll)이 아닌 요소
     (.table-wrap, pre 및 그 내부는 가로 스크롤 설계라 제외)
  4) 콘텐츠 폭: 데스크톱에서 .container가 --container-max(760px)+패딩 안에 머무름
  5) 키보드 이동: 홈에서 Tab 연속 이동 시 포커스가 문서 밖으로 나가지 않고 :focus-visible 외곽선이 보임
  6) 고정 샘플: 긴 제목·큰 숫자·넓은 표·긴 URL·도구 폼(tests/fixtures/layout_stress.html)을
     320px(WCAG 1.4.10 리플로우 = 1280px 화면 400% 확대와 동등)·375px·1280px에서 검사.
     * 200% 확대는 320px 리플로우 검사와 함께 `--zoom` 시 뷰포트 640×450 + page CSS zoom 2로 근사한다.
종료 코드: 위반 0이면 0, 하나라도 있으면 1.
"""
from __future__ import annotations

import argparse
import functools
import http.server
import json
import os
import shutil
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# 작업 환경에 Playwright용 Chromium 시스템 라이브러리가 번들(.syslibs)돼 있으면 자동으로 잡는다.
_SYSLIBS = Path(os.environ.get("PLAYWRIGHT_SYSLIBS", ROOT.parents[1] / ".syslibs" / "root" / "usr" / "lib" / "x86_64-linux-gnu"))
if _SYSLIBS.is_dir():
    _prev = os.environ.get("LD_LIBRARY_PATH", "")
    if str(_SYSLIBS) not in _prev.split(":"):
        os.environ["LD_LIBRARY_PATH"] = (str(_SYSLIBS) + (":" + _prev if _prev else ""))

VIEWPORTS = {
    "compact": (320, 640),   # 320px 리플로우(WCAG 1.4.10) = 1280px의 400% 확대
    "mobile": (375, 812),
    "desktop": (1280, 900),
}

CHECK_JS = r"""
() => {
  const vw = window.innerWidth;
  const doc = document.documentElement;
  const out = { rootOverflow: Math.max(doc.scrollWidth, document.body.scrollWidth) - vw, overflow: [], clipped: [], container: null };
  const skipSel = '.skip-link, .visually-hidden';
  const scrollSel = '.table-wrap, pre';
  const els = document.querySelectorAll('body *');
  for (const el of els) {
    if (el.matches(skipSel)) continue;
    const rect = el.getBoundingClientRect();
    if (rect.width === 0 && rect.height === 0) continue;
    const inScroll = el.closest(scrollSel) && !el.matches(scrollSel);
    if (!inScroll && (rect.right > vw + 1 || rect.left < -1)) {
      out.overflow.push({
        tag: el.tagName.toLowerCase(),
        cls: (el.className && String(el.className).slice(0, 80)) || '',
        left: Math.round(rect.left), right: Math.round(rect.right), width: Math.round(rect.width),
      });
    }
    const cs = getComputedStyle(el);
    const scrollable = cs.overflowX === 'auto' || cs.overflowX === 'scroll';
    if (!inScroll && !scrollable && !el.matches(scrollSel) && el.scrollWidth > el.clientWidth + 1 && el.clientWidth > 0) {
      if (cs.display !== 'inline') {
        out.clipped.push({
          tag: el.tagName.toLowerCase(),
          cls: (el.className && String(el.className).slice(0, 80)) || '',
          scrollWidth: el.scrollWidth, clientWidth: el.clientWidth,
        });
      }
    }
  }
  const container = document.querySelector('main.container');
  if (container) {
    const r = container.getBoundingClientRect();
    out.container = { left: Math.round(r.left), width: Math.round(r.width), vw };
  }
  return out;
}
"""

KEYBOARD_JS = r"""
() => {
  const el = document.activeElement;
  if (!el || el === document.body) return null;
  const cs = getComputedStyle(el);
  return {
    tag: el.tagName.toLowerCase(),
    cls: (el.className && String(el.className).slice(0, 60)) || '',
    text: (el.textContent || el.getAttribute('aria-label') || '').trim().slice(0, 30),
    outlineStyle: cs.outlineStyle, outlineWidth: cs.outlineWidth,
  };
}
"""


def collect_pages(public: Path) -> list[str]:
    urls = ["/"]
    for p in sorted(public.rglob("index.html")):
        rel = p.relative_to(public).parent.as_posix()
        if rel == ".":
            continue
        urls.append("/" + rel + "/")
    if (public / "404.html").exists():
        urls.append("/404.html")
    return urls


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):  # noqa: D401
        pass


def serve(directory: Path):
    handler = functools.partial(QuietHandler, directory=str(directory))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def check_page(page, base: str, url: str, vp_name: str, label: str, shots: str | None, failures: list, kind: str) -> None:
    page.goto(base + url, wait_until="load")
    res = page.evaluate(CHECK_JS)
    bad = res["rootOverflow"] > 1 or res["overflow"] or res["clipped"]
    if vp_name == "desktop" and res.get("container") and res["container"]["width"] > 800:
        bad = True
    if bad:
        failures.append({"kind": kind, "viewport": vp_name, "url": label, **res})
    if shots:
        Path(shots).mkdir(parents=True, exist_ok=True)
        safe = label.strip("/").replace("/", "_").replace(".", "_") or "home"
        page.screenshot(path=str(Path(shots) / f"{kind}_{vp_name}_{safe}.png"), full_page=True)


def check_tool_interactions(browser, base: str, failures: list) -> int:
    """계산기·운세 도구의 실제 입력/계산 동작과 접근성 속성을 확인한다(모바일 375)."""
    checks = 0
    ctx = browser.new_context(viewport={"width": 375, "height": 812}, device_scale_factor=1)
    page = ctx.new_page()
    page.set_default_timeout(12000)

    def ok(cond, label, detail=""):
        nonlocal checks
        checks += 1
        if not cond:
            failures.append({"kind": "tool", "viewport": "mobile", "url": label, "detail": detail})

    try:
        # 1) 예적금 이자 계산기 — 목돈 예금
        page.goto(base + "/tools/deposit-calc/", wait_until="load")
        page.fill("#principal", "10000000")
        page.fill("#months", "12")
        page.fill("#rate", "3.5")
        page.select_option("#tax", "15.4")
        page.click("#tool-form button[type=submit]")
        ok(page.is_visible("#tool-result"), "deposit: result shown")
        ok("10,296,100원" in page.inner_text("#tool-result-value"), "deposit: total", page.inner_text("#tool-result-value"))
        rows = page.inner_text("#deposit-rows")
        ok("350,000원" in rows and "53,900원" in rows and "296,100원" in rows, "deposit: rows", rows[:200])
        ok(page.get_attribute("#tool-result", "aria-live") == "polite", "deposit: aria-live")
        # 적금 모드 + 비과세
        page.check("#mode-saving")
        page.fill("#monthly", "500000")
        page.fill("#months", "12")
        page.fill("#rate", "3.5")
        page.select_option("#tax", "0")
        page.click("#tool-form button[type=submit]")
        ok("6,113,750원" in page.inner_text("#tool-result-value"), "saving: total", page.inner_text("#tool-result-value"))
        # 오류 검증: aria-invalid + error + 결과 숨김
        page.fill("#months", "0")
        page.click("#tool-form button[type=submit]")
        ok(page.get_attribute("#months", "aria-invalid") == "true", "deposit: aria-invalid")
        ok(page.is_visible("#months-error"), "deposit: error visible")
        ok(page.is_hidden("#tool-result"), "deposit: result hidden on error")
        ok(page.get_attribute("#months", "aria-describedby").find("months-error") >= 0, "deposit: aria-describedby")

        # 2) 간편 사주 — 1992-09-17 12:00 => 壬申 己酉 丙申 甲午
        page.goto(base + "/fortune/saju/", wait_until="load")
        page.wait_for_function("typeof TABLE !== 'undefined' && TABLE !== null")
        page.fill("#year", "1992"); page.fill("#month", "9"); page.fill("#day", "17")
        page.select_option("#hour", "12"); page.fill("#minute", "0")
        page.click("#tool-form button[type=submit]")
        ok(page.inner_text("#tool-result-value").strip() == "壬申 己酉 丙申 甲午", "saju: pillars", page.inner_text("#tool-result-value"))
        ok("원숭이띠" in page.inner_text("#saju-rows"), "saju: zodiac")
        # 음력 1992-08-21, 시각 모름 => 3기둥
        page.select_option("#calendar", "lunar")
        page.fill("#year", "1992"); page.fill("#month", "8"); page.fill("#day", "21")
        page.select_option("#hour", "")
        page.click("#tool-form button[type=submit]")
        ok(page.inner_text("#tool-result-value").strip() == "壬申 己酉 丙申 —", "saju: lunar no-hour", page.inner_text("#tool-result-value"))
        # 범위 가드: 1899년 거부
        page.select_option("#calendar", "solar")
        page.fill("#year", "1899")
        page.click("#tool-form button[type=submit]")
        ok(page.get_attribute("#year", "aria-invalid") == "true", "saju: year guard aria-invalid")
        ok(page.is_visible("#year-error"), "saju: year guard error")

        # 3) 오늘의 운세 — 2026-12-24 = 壬申일, 띠별 12행
        page.goto(base + "/fortune/daily/", wait_until="load")
        page.wait_for_function("typeof TABLE !== 'undefined' && TABLE !== null")
        page.fill("#date", "2026-12-24")
        page.click("#tool-form button[type=submit]")
        ok(page.inner_text("#tool-result-value").strip() == "壬申일", "daily: iljin", page.inner_text("#tool-result-value"))
        ok(page.locator("#daily-rows .result-row").count() == 12, "daily: 12 zodiac rows")
        ok("말띠" in page.inner_text("#tool-result-sub"), "daily: year zodiac")

        # 4) 꿈해몽 검색기 — 24종, 돼지 검색, 0건 안내
        page.goto(base + "/fortune/dream/", wait_until="load")
        ok(page.inner_text("#tool-result-value").strip() == "24개 상징", "dream: initial 24")
        page.fill("#keyword", "돼지")
        page.wait_for_timeout(350)
        ok(page.inner_text("#tool-result-value").strip() == "1개 상징", "dream: pig count", page.inner_text("#tool-result-value"))
        ok("돼지 꿈" in page.inner_text("#dream-list"), "dream: pig result")
        page.fill("#keyword", "없는검색어zz")
        page.wait_for_timeout(350)
        ok(page.inner_text("#tool-result-value").strip() == "0개 상징", "dream: empty count")
        ok("검색 결과가 없습니다" in page.inner_text("#dream-list"), "dream: empty message")
    except Exception as e:  # noqa: BLE001
        failures.append({"kind": "tool", "viewport": "mobile", "url": "exception", "detail": f"{type(e).__name__}: {e}"})
    finally:
        ctx.close()
    return checks


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="생활콕 레이아웃 검증(Playwright)")
    ap.add_argument("--public", default=str(ROOT / "public"))
    ap.add_argument("--shots", default=None, help="스크린샷 저장 폴더(선택)")
    ap.add_argument("--no-stress", action="store_true", help="고정 샘플(tests/fixtures/layout_stress.html) 생략")
    ap.add_argument("--zoom", action="store_true", help="200%% 확대 근사(640×450 + CSS zoom 2) 추가 검사")
    args = ap.parse_args(argv)

    public = Path(args.public)
    if not (public / "index.html").exists():
        print("[check_layout] public/index.html 없음 — 먼저 scripts/build.py --full 실행")
        return 2

    from playwright.sync_api import sync_playwright

    pages = collect_pages(public)
    server = serve(public)
    port = server.server_address[1]
    base = f"http://127.0.0.1:{port}"

    stress_tmp = None
    stress_base = None
    fixture = ROOT / "tests" / "fixtures" / "layout_stress.html"
    if not args.no_stress and fixture.exists():
        stress_tmp = tempfile.TemporaryDirectory(prefix="saenghwalkok_stress_")
        tmp_root = Path(stress_tmp.name)
        shutil.copytree(ROOT / "assets", tmp_root / "assets")
        shutil.copy2(fixture, tmp_root / "index.html")
        stress_server = serve(tmp_root)
        stress_base = f"http://127.0.0.1:{stress_server.server_address[1]}"

    failures: list[dict] = []
    keyboard: list[dict] = []
    checked = 0
    tool_checks = 0
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            for vp_name, (w, h) in VIEWPORTS.items():
                ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=1)
                page = ctx.new_page()
                for url in pages:
                    check_page(page, base, url, vp_name, url, args.shots, failures, "page")
                    checked += 1
                if stress_base:
                    check_page(page, stress_base, "/", vp_name, "stress", args.shots, failures, "stress")
                    checked += 1
                if vp_name == "mobile":
                    # 키보드만으로 이동(홈): Tab 8회, 포커스 외곽선 확인
                    page.goto(base + "/", wait_until="load")
                    for _ in range(8):
                        page.keyboard.press("Tab")
                        info = page.evaluate(KEYBOARD_JS)
                        if not info:
                            keyboard.append({"step": len(keyboard) + 1, "error": "focus lost to body"})
                            failures.append({"kind": "keyboard", "viewport": vp_name, "url": "/",
                                             "overflow": [], "clipped": [], "rootOverflow": 0, "keyboard": "focus lost"})
                            break
                        keyboard.append(info)
                        if info["outlineStyle"] == "none" or info["outlineWidth"] == "0px":
                            failures.append({"kind": "keyboard", "viewport": vp_name, "url": "/",
                                             "overflow": [], "clipped": [], "rootOverflow": 0,
                                             "keyboard": f"no focus outline on {info['tag']}.{info['cls']}"})
                ctx.close()
            if args.zoom:
                # 200% 확대 근사: 640×450 뷰포트에 CSS zoom 2 (레이아웃 폭 320px과 동등)
                ctx = browser.new_context(viewport={"width": 640, "height": 450}, device_scale_factor=1)
                page = ctx.new_page()
                for url in pages:
                    page.goto(base + url, wait_until="load")
                    page.evaluate("document.documentElement.style.zoom = '2'")
                    res = page.evaluate(CHECK_JS)
                    checked += 1
                    if res["rootOverflow"] > 1 or res["overflow"] or res["clipped"]:
                        failures.append({"kind": "zoom200", "viewport": "200%", "url": url, **res})
                if stress_base:
                    page.goto(stress_base + "/", wait_until="load")
                    page.evaluate("document.documentElement.style.zoom = '2'")
                    res = page.evaluate(CHECK_JS)
                    checked += 1
                    if res["rootOverflow"] > 1 or res["overflow"] or res["clipped"]:
                        failures.append({"kind": "zoom200", "viewport": "200%", "url": "stress", **res})
                ctx.close()
            # 도구 실제 입력·계산 동작 검증(모바일 375)
            if (public / "tools/deposit-calc/index.html").is_file():
                tool_checks = check_tool_interactions(browser, base, failures)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        if stress_tmp is not None:
            stress_tmp.cleanup()

    summary = {
        "pages": len(pages),
        "stress_fixture": bool(stress_base),
        "viewports": [f"{w}x{h}" for w, h in VIEWPORTS.values()],
        "zoom200": bool(args.zoom),
        "checks": checked,
        "tool_checks": tool_checks,
        "keyboard_tab_steps": len(keyboard),
        "keyboard_focus_path": [f"{k.get('tag')}.{k.get('cls')}" for k in keyboard],
        "failures": len(failures),
        "details": failures,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
