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
     (홈 `/`만 2026-12-30 '사람손' 리디자인으로 max-width 1160px 예외 — 1200px까지 허용)
  5) 키보드 이동: 홈에서 Tab 연속 이동 시 포커스가 문서 밖으로 나가지 않고 :focus-visible 외곽선이 보임
  6) 고정 샘플: 긴 제목·큰 숫자·넓은 표·긴 URL·도구 폼(tests/fixtures/layout_stress.html)을
     320px(WCAG 1.4.10 리플로우 = 1280px 화면 400% 확대와 동등)·375px·1280px에서 검사.
     * 200% 확대는 320px 리플로우 검사와 함께 `--zoom` 시 뷰포트 640×450 + page CSS zoom 2로 근사한다.
  7) 반응형 표: 모든 표 셀이 (a) 뷰포트·스크롤 래퍼 밖으로 넘치거나 잘리지 않는지,
     (b) data-label이 붙어 있는지, (c) 4열 이상은 모바일에서 카드형(table--cards → tr 블록)으로
     바뀌는지, (d) 셀 글자가 2~3자씩 세로로 과도하게 쪼개지지 않는지(줄당 평균 글자 수) 검사.
  8) 숨김 요소: [hidden] 속성 요소(특히 #search-modal, .to-top)의 computed display가 none이 아니거나
     화면에 보이면 즉시 실패(캐시된 옛 CSS와 새 HTML 혼용으로 모달이 풀려 보이는 회귀 방지).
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
  // [hidden] 요소 숨김 검증 — 캐시된 옛 CSS와 새 HTML이 섞이면 검색 모달·맨 위로 버튼이 풀려 보인다.
  out.hidden = { count: 0, leaks: [] };
  for (const el of document.querySelectorAll('[hidden]')) {
    out.hidden.count += 1;
    const cs = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    if (cs.display !== 'none' || (r.width > 0 && r.height > 0 && cs.visibility !== 'hidden')) {
      out.hidden.leaks.push({
        tag: el.tagName.toLowerCase(),
        id: el.id || '',
        cls: (el.className && String(el.className).slice(0, 80)) || '',
        display: cs.display, visibility: cs.visibility,
        w: Math.round(r.width), h: Math.round(r.height),
      });
    }
  }
  // 검색 모달과 맨 위로 버튼은 첫 로드에서 반드시 숨김 상태여야 한다.
  out.exposed = [];
  for (const sel of ['#search-modal', '.to-top']) {
    const el = document.querySelector(sel);
    if (!el) continue;
    const cs = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    if (cs.display !== 'none' && r.width > 0 && r.height > 0) {
      out.exposed.push({ sel, display: cs.display, w: Math.round(r.width), h: Math.round(r.height) });
    }
  }
  // 이미지: alt 누락·깨진 이미지·뷰포트 넘침 검사
  out.images = { count: 0, issues: [] };
  for (const im of document.querySelectorAll('main img')) {
    out.images.count += 1;
    const src = im.getAttribute('src') || '';
    const alt = im.getAttribute('alt');
    if (alt === null || !alt.trim()) out.images.issues.push({ type: 'missing-alt', src });
    if (im.complete && im.naturalWidth === 0) out.images.issues.push({ type: 'broken', src });
    const r = im.getBoundingClientRect();
    if (r.width > 0 && (r.right > vw + 1 || r.left < -1)) {
      out.images.issues.push({ type: 'image-outside-viewport', src, left: Math.round(r.left), right: Math.round(r.right), vw });
    }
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

TABLE_JS = r"""
() => {
  const vw = window.innerWidth;
  const narrowLayout = vw <= 719;  // 모바일 구간(--bp-desktop 720px 미만)에서만 세로 쪼개짐을 검사
  const issues = [];
  let tables = 0, cells = 0, cardTables = 0, scrollTables = 0;
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const lineInfo = (el) => {
    const text = (el.textContent || '').replace(/\s+/g, ' ').trim();
    if (!text) return { text, lines: 0, avg: 0 };
    const tops = [];
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    const range = document.createRange();
    let node;
    while ((node = walker.nextNode())) {
      if (!node.nodeValue || !node.nodeValue.trim()) continue;
      range.selectNodeContents(node);
      for (const r of range.getClientRects()) {
        if (r.width <= 0 || r.height <= 0) continue;
        if (!tops.some((t) => Math.abs(t - r.top) < 2)) tops.push(r.top);
      }
    }
    const lines = tops.length || 1;
    return { text, lines, avg: text.length / lines };
  };
  const badSplit = (info) => info.text.length >= 5 && (
    (info.lines >= 2 && info.avg < 3.5) || (info.lines >= 3 && info.avg < 5)
  );
  for (const table of document.querySelectorAll('.post-body table, .table-wrap table')) {
    tables += 1;
    const wrap = table.closest('.table-wrap');
    const cols = parseInt(table.getAttribute('data-cols') || '0', 10);
    const isCard = table.classList.contains('table--cards');
    const cardMode = isCard && getComputedStyle(table).display === 'block';
    const wrapCs = wrap ? getComputedStyle(wrap) : null;
    const scrollsX = !!wrapCs && (wrapCs.overflowX === 'auto' || wrapCs.overflowX === 'scroll');
    if (wrap) {
      if (wrap.scrollWidth > wrap.clientWidth + 2 && getComputedStyle(wrap).overflowX === 'visible') {
        issues.push({ type: 'wrap-overflow-clipped', scrollWidth: wrap.scrollWidth, clientWidth: wrap.clientWidth, cols });
      }
    }
    if (cols >= 4 && !isCard) issues.push({ type: 'missing-card-class', cols });
    if (isCard) cardTables += 1; else scrollTables += 1;
    if (cardMode) {
      for (const tr of table.querySelectorAll('tbody tr')) {
        if (!visible(tr)) continue;
        if (getComputedStyle(tr).display !== 'block') issues.push({ type: 'row-not-block', cols });
        const rr = tr.getBoundingClientRect();
        if (rr.right > vw + 1 || rr.left < -1) {
          issues.push({ type: 'card-outside-viewport', left: Math.round(rr.left), right: Math.round(rr.right), vw });
        }
      }
    }
    for (const cell of table.querySelectorAll('tbody td')) {
      if (!visible(cell)) continue;
      cells += 1;
      const label = cell.getAttribute('data-label');
      if (!label) issues.push({ type: 'missing-data-label', text: (cell.textContent || '').trim().slice(0, 20) });
      const r = cell.getBoundingClientRect();
      // 2~3열 가로 스크롤 표는 래퍼 안에서 옆으로 밀려 보이는 셀이 정상이므로 뷰포트 이탈로 보지 않는다.
      if ((cardMode || !scrollsX) && (r.right > vw + 1 || r.left < -1)) {
        issues.push({ type: 'cell-outside-viewport', left: Math.round(r.left), right: Math.round(r.right), vw, label });
      }
      if (cell.scrollWidth > cell.clientWidth + 2) {
        issues.push({ type: 'cell-overflow', scrollWidth: cell.scrollWidth, clientWidth: cell.clientWidth, label });
      }
      const info = lineInfo(cell);
      if (narrowLayout && badSplit(info)) {
        issues.push({ type: 'narrow-wrap', label, lines: info.lines, avg: Math.round(info.avg * 10) / 10, text: info.text.slice(0, 30) });
      }
    }
    for (const cell of table.querySelectorAll('thead th')) {
      if (!visible(cell)) continue;
      cells += 1;
      const info = lineInfo(cell);
      if (narrowLayout && badSplit(info)) {
        issues.push({ type: 'narrow-wrap-th', text: info.text.slice(0, 30), lines: info.lines, avg: Math.round(info.avg * 10) / 10 });
      }
    }
  }
  return { tables, cells, cardTables, scrollTables, issues };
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


def check_tables(page, vp_name: str, label: str, kind: str, failures: list, stats: dict) -> None:
    res = page.evaluate(TABLE_JS)
    stats["tables"] = stats.get("tables", 0) + res["tables"]
    stats["cells"] = stats.get("cells", 0) + res["cells"]
    stats["card_tables"] = stats.get("card_tables", 0) + res["cardTables"]
    stats["scroll_tables"] = stats.get("scroll_tables", 0) + res["scrollTables"]
    for issue in res["issues"]:
        failures.append({"kind": "table", "viewport": vp_name, "url": label, "source": kind, **issue})


def check_page(page, base: str, url: str, vp_name: str, label: str, shots: str | None, failures: list, kind: str,
               table_stats: dict | None = None) -> None:
    page.goto(base + url, wait_until="load")
    res = page.evaluate(CHECK_JS)
    bad = res["rootOverflow"] > 1 or res["overflow"] or res["clipped"] or res.get("images", {}).get("issues")
    if vp_name == "desktop" and res.get("container"):
        container_limit = 1200 if url == "/" else 800
        if res["container"]["width"] > container_limit:
            bad = True
    if table_stats is not None:
        table_stats["images"] = table_stats.get("images", 0) + res.get("images", {}).get("count", 0)
    if res.get("hidden", {}).get("leaks") or res.get("exposed"):
        failures.append({"kind": "hidden", "viewport": vp_name, "url": label, "source": kind,
                         "hidden": res["hidden"], "exposed": res["exposed"]})
    if bad:
        failures.append({"kind": kind, "viewport": vp_name, "url": label, **res})
    if table_stats is not None:
        check_tables(page, vp_name, label, kind, failures, table_stats)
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

        # 5) 퇴직금 계산기 — 기본값 23,529,273원, 통상임금 적용, 날짜 오류
        page.goto(base + "/tools/severance-calc/", wait_until="load")
        page.click("#tool-form button[type=submit]")
        ok("23,529,273원" in page.inner_text("#tool-result-value"), "severance: default", page.inner_text("#tool-result-value"))
        ok("111,957원" in page.inner_text("#severance-rows"), "severance: avg daily")
        page.fill("#daily-ordinary", "150000")
        page.click("#tool-form button[type=submit]")
        ok("31,524,658원" in page.inner_text("#tool-result-value"), "severance: ordinary wage", page.inner_text("#tool-result-value"))
        page.fill("#daily-ordinary", "")
        page.fill("#leave-date", "2019-01-01")
        page.click("#tool-form button[type=submit]")
        ok(page.get_attribute("#leave-date", "aria-invalid") == "true", "severance: date error aria-invalid")
        ok(page.is_visible("#leave-date-error") and page.is_hidden("#tool-result"), "severance: error hides result")

        # 6) 주휴수당 계산기 — 40시간 85,600원, 20시간 42,800원, 15시간 미만·결근 0원
        page.goto(base + "/tools/weekly-allowance/", wait_until="load")
        page.click("#tool-form button[type=submit]")
        ok("85,600원" in page.inner_text("#tool-result-value"), "weekly: default", page.inner_text("#tool-result-value"))
        ok("371,952원" in page.inner_text("#weekly-rows"), "weekly: monthly")
        page.fill("#hours", "20")
        page.click("#tool-form button[type=submit]")
        ok("42,800원" in page.inner_text("#tool-result-value"), "weekly: 20h", page.inner_text("#tool-result-value"))
        page.fill("#hours", "14")
        page.click("#tool-form button[type=submit]")
        ok("0원" in page.inner_text("#tool-result-value"), "weekly: under 15h", page.inner_text("#tool-result-value"))
        page.fill("#hours", "40")
        page.check("#attendance-absent")
        page.click("#tool-form button[type=submit]")
        ok("0원" in page.inner_text("#tool-result-value"), "weekly: absent", page.inner_text("#tool-result-value"))

        # 7) 부동산 중개보수 계산기 — 매매 8억 3,520,000원, 한도액, 전세, 월세 재산정
        page.goto(base + "/tools/broker-fee-calc/", wait_until="load")
        page.click("#tool-form button[type=submit]")
        ok("3,520,000원" in page.inner_text("#tool-result-value"), "broker: default", page.inner_text("#tool-result-value"))
        page.fill("#deal-amount", "49000000")
        page.click("#tool-form button[type=submit]")
        ok("275,000원" in page.inner_text("#tool-result-value"), "broker: cap", page.inner_text("#tool-result-value"))
        page.check("#deal-lease")
        page.fill("#deal-amount", "500000000")
        page.click("#tool-form button[type=submit]")
        ok("1,650,000원" in page.inner_text("#tool-result-value"), "broker: lease", page.inner_text("#tool-result-value"))
        page.check("#deal-monthly")
        page.fill("#deposit", "5000000"); page.fill("#rent", "300000")
        page.click("#tool-form button[type=submit]")
        ok("143,000원" in page.inner_text("#tool-result-value"), "broker: monthly", page.inner_text("#tool-result-value"))
        ok("26,000,000원" in page.inner_text("#broker-rows"), "broker: monthly x70")
        page.fill("#rent", "0")
        page.click("#tool-form button[type=submit]")
        ok(page.get_attribute("#rent", "aria-invalid") == "true" and page.is_hidden("#tool-result"), "broker: rent error")

        # 8) 연봉·최저시급 실수령액 계산기 — 연봉 4,000만원 2,933,486원, 시급 모드, 오류
        page.goto(base + "/tools/salary-calc/", wait_until="load")
        page.click("#tool-form button[type=submit]")
        ok(page.is_visible("#tool-result"), "salary: result shown")
        ok("2,933,486원" in page.inner_text("#tool-result-value"), "salary: default", page.inner_text("#tool-result-value"))
        srows = page.inner_text("#salary-rows")
        ok("156,660원" in srows and "112,640원" in srows and "78,825원" in srows, "salary: rows", srows[:200])
        ok(page.get_attribute("#tool-result", "aria-live") == "polite", "salary: aria-live")
        page.check("#mode-hourly")
        ok(page.is_visible("#wage") and page.is_hidden("#annual"), "salary: hourly mode toggle")
        page.fill("#wage", "10700"); page.fill("#hours", "40")
        page.click("#tool-form button[type=submit]")
        ok("2,011,216원" in page.inner_text("#tool-result-value"), "salary: hourly minimum wage", page.inner_text("#tool-result-value"))
        ok("최저임금 10,700원 이상" in page.inner_text("#salary-rows"), "salary: min wage ok", page.inner_text("#salary-rows")[-160:])
        page.fill("#wage", "9000")
        page.click("#tool-form button[type=submit]")
        ok("최저임금 10,700원 미만" in page.inner_text("#salary-rows"), "salary: below min wage")
        page.check("#mode-annual")
        page.fill("#annual", "0")
        page.click("#tool-form button[type=submit]")
        ok(page.get_attribute("#annual", "aria-invalid") == "true" and page.is_visible("#annual-error"), "salary: annual error")
        ok(page.is_hidden("#tool-result"), "salary: error hides result")

        # 9) 자동차세 연납 할인 계산기 — 2,000cc·5년 421,780원, 전기차 124,060원, 오류
        page.goto(base + "/tools/car-tax-calc/", wait_until="load")
        ok("421,780원" in page.inner_text("#tool-summary-value"), "cartax: summary default", page.inner_text("#tool-summary-value"))
        page.click("#tool-form button[type=submit]")
        ok(page.is_visible("#tool-result"), "cartax: result shown")
        ok("421,780원" in page.inner_text("#tool-result-value"), "cartax: default", page.inner_text("#tool-result-value"))
        crows = page.inner_text("#cartax-rows")
        ok("400,000원" in crows and "60,000원" in crows and "102,000원" in crows and "20,220원" in crows, "cartax: rows", crows[:200])
        ok(page.locator("#cartax-compare tbody tr").count() == 4, "cartax: 4 period rows")
        page.select_option("#period", "sep")
        ok("436,480원" in page.inner_text("#tool-summary-value"), "cartax: sep prepay", page.inner_text("#tool-summary-value"))
        page.select_option("#period", "jan")
        page.check("#ctype-ev")
        ok("124,060원" in page.inner_text("#tool-summary-value"), "cartax: ev prepay", page.inner_text("#tool-summary-value"))
        ok(page.is_hidden("#cc-field"), "cartax: ev hides cc")
        page.check("#ctype-ice")
        page.fill("#cc", "0")
        page.click("#tool-form button[type=submit]")
        ok(page.get_attribute("#cc", "aria-invalid") == "true" and page.is_visible("#cc-error"), "cartax: cc error")
        ok(page.is_hidden("#tool-result"), "cartax: error hides result")

        # 10) 2027 공휴일·연차 계산기 — 기본 134일, 연차 0일 119일, 황금연휴·월별 공휴일, 오류
        page.goto(base + "/tools/holiday-calc/", wait_until="load")
        page.click("#tool-form button[type=submit]")
        ok(page.is_visible("#tool-result"), "holiday: result shown")
        ok("134일" in page.inner_text("#tool-result-value"), "holiday: default", page.inner_text("#tool-result-value"))
        hrows = page.inner_text("#holiday-rows")
        ok("119일" in hrows and "231일" in hrows and "10번" in hrows, "holiday: rows", hrows[:200])
        page.fill("#leave-days", "0")
        page.click("#tool-form button[type=submit]")
        ok("119일" in page.inner_text("#tool-result-value"), "holiday: zero leave", page.inner_text("#tool-result-value"))
        page.fill("#leave-days", "99")
        page.click("#tool-form button[type=submit]")
        ok(page.get_attribute("#leave-days", "aria-invalid") == "true" and page.is_visible("#leave-days-error"), "holiday: leave error")
        ok(page.is_hidden("#tool-result"), "holiday: error hides result")
        golden = page.inner_text("#holiday-golden")
        ok("9월 11일(토) ~ 9월 19일(일) · 9일 연속" in golden, "holiday: golden leave", golden[:160])
        ok("5월 1일(토) ~ 5월 5일(수) · 5일 연속" in golden, "holiday: golden 1-day")
        months = page.inner_text("#holiday-months")
        ok("대체공휴일(설날)" in months and "12월" in months, "holiday: monthly list", months[:160])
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
    table_stats: dict = {"tables": 0, "cells": 0, "card_tables": 0, "scroll_tables": 0, "images": 0}
    checked = 0
    tool_checks = 0
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            for vp_name, (w, h) in VIEWPORTS.items():
                ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=1)
                page = ctx.new_page()
                for url in pages:
                    check_page(page, base, url, vp_name, url, args.shots, failures, "page", table_stats)
                    checked += 1
                if stress_base:
                    check_page(page, stress_base, "/", vp_name, "stress", args.shots, failures, "stress", table_stats)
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
                    if res.get("hidden", {}).get("leaks") or res.get("exposed"):
                        failures.append({"kind": "hidden", "viewport": "200%", "url": url, "source": "zoom200",
                                         "hidden": res["hidden"], "exposed": res["exposed"]})
                    if res["rootOverflow"] > 1 or res["overflow"] or res["clipped"] or res.get("images", {}).get("issues"):
                        failures.append({"kind": "zoom200", "viewport": "200%", "url": url, **res})
                    check_tables(page, "200%", url, "zoom200", failures, table_stats)
                if stress_base:
                    page.goto(stress_base + "/", wait_until="load")
                    page.evaluate("document.documentElement.style.zoom = '2'")
                    res = page.evaluate(CHECK_JS)
                    checked += 1
                    if res.get("hidden", {}).get("leaks") or res.get("exposed"):
                        failures.append({"kind": "hidden", "viewport": "200%", "url": "stress", "source": "zoom200",
                                         "hidden": res["hidden"], "exposed": res["exposed"]})
                    if res["rootOverflow"] > 1 or res["overflow"] or res["clipped"] or res.get("images", {}).get("issues"):
                        failures.append({"kind": "zoom200", "viewport": "200%", "url": "stress", **res})
                    check_tables(page, "200%", "stress", "zoom200", failures, table_stats)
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
        "table_checks": table_stats,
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
