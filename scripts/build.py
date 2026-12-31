#!/usr/bin/env python3
"""생활콕 정적 사이트 빌더 — 순수 Python + 증분 빌드(data/db.json).

- content/<section>/*.md → /<section>/<slug>/index.html
- content/_pages/*.md → /<policy>/
- 허브(/calendar/ 등), 홈(/), 404(/404.html), robots.txt, sitemap.xml, llms.txt 생성
- data/db.json에 페이지별 fingerprint를 저장해 바뀐 페이지만 다시 만든다.
- 발행 전 모든 글을 validate_post.py로 검증하고, 실패하면 빌드를 멈춘다(우회 플래그 없음).

사용법:
    python3 scripts/build.py            # 증분 빌드
    python3 scripts/build.py --full     # 전체 재생성
    python3 scripts/build.py --clean    # 출력 폴더 비우고 전체 빌드
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import shutil
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from markdown_lite import parse_front_matter, render_markdown  # noqa: E402
import validate_post  # noqa: E402
import tool_pages  # noqa: E402
from media import manifest as media_manifest  # noqa: E402

ENGINE_VERSION = "m3-1"
KST = timezone(timedelta(hours=9))
SECTION_ORDER = ["calendar", "subsidy", "trend", "schedule", "fortune", "tools"]
POLICY_ORDER = ["about", "privacy", "terms", "disclaimer", "contact"]
TEMPLATE_FILES = ["base.html", "base_home.html", "index.html", "hub.html", "article.html", "page.html", "tool.html", "404.html"]
# Cloudflare Pages가 정적 에셋에 4시간 캐시(max-age=14400)를 내려주기 때문에, 새 HTML과
# 옛 CSS/JS가 섞여 화면이 깨지지 않도록 에셋 URL에 파일 내용 해시(앞 8자리)를 ?v=로 붙인다.
VERSIONED_ASSETS = ("style.css", "app.js", "tool-detail.css", "fonts/pretendard/pretendard.css")


class BuildError(RuntimeError):
    pass


def now_kst() -> datetime:
    return datetime.now(KST)


def md5(text: str) -> str:
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def esc(value) -> str:
    return html.escape(str(value), quote=True)


def render_tpl(tpl: str, ctx: dict) -> str:
    """{{key}} 단일 패스 치환(치환된 본문 안의 토큰은 다시 해석하지 않는다)."""
    return re.sub(r"\{\{(\w+)\}\}", lambda m: str(ctx.get(m.group(1), "")), tpl)


def load_json(path: Path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_site(root: Path) -> dict:
    return load_json(root / "data" / "site.json")


def asset_versions(root: Path) -> dict[str, str]:
    """assets/ 정적 파일별 내용 해시(sha256 앞 8자리). 파일이 없으면 그 항목은 생략."""
    versions: dict[str, str] = {}
    for name in VERSIONED_ASSETS:
        p = Path(root) / "assets" / name
        try:
            versions[name] = hashlib.sha256(p.read_bytes()).hexdigest()[:8]
        except OSError:
            continue
    return versions


def apply_asset_versions(text: str, versions: dict[str, str]) -> str:
    """`/assets/style.css` 참조를 `/assets/style.css?v=<8자리 해시>`로 바꾼다.

    이미 ?v= 쿼리가 붙어 있으면 새 해시로 덮어써 중복 `?v=`가 생기지 않게 한다.
    """
    for name, ver in versions.items():
        pattern = re.compile(r"(/assets/" + re.escape(name) + r")(?:\?[^\"'\s>]*)?")
        text = pattern.sub(lambda m, v=ver: f"{m.group(1)}?v={v}", text)
    return text


def load_templates(root: Path) -> dict[str, str]:
    versions = asset_versions(root)
    tpls = {}
    for name in TEMPLATE_FILES:
        raw = (root / "templates" / name).read_text(encoding="utf-8")
        tpls[name] = apply_asset_versions(raw, versions)
    return tpls


def build_headers() -> str:
    """Cloudflare Pages `_headers` — HTML은 항상 재검증하고 에셋은 해시 URL로 버전 관리한다.

    `/*` 규칙이 먼저, 좁은 `/assets/*` 규칙이 뒤에 와야 한다. 같은 헤더를 다시 정의할 때는
    Cloudflare 문서대로 앞 규칙의 Cache-Control을 `! Cache-Control`로 떼어 낸 뒤 설정한다.
    """
    return (
        "# 생활콕 — Cloudflare Pages 커스텀 헤더\n"
        "/*\n"
        "  Cache-Control: public, max-age=0, must-revalidate\n"
        "\n"
        "/assets/*\n"
        "  ! Cache-Control\n"
        "  Cache-Control: public, max-age=14400, must-revalidate\n"
    )


def global_hash(site_raw: str, templates: dict[str, str]) -> str:
    parts = [ENGINE_VERSION, site_raw]
    for name in TEMPLATE_FILES:
        parts.append(name + "\n" + templates[name])
    return md5("\n\x1e\n".join(parts))


# ---------------------------------------------------------------------------
# 데이터 수집
# ---------------------------------------------------------------------------

def collect_posts(root: Path, site: dict) -> list[dict]:
    posts: list[dict] = []
    for sec in SECTION_ORDER:
        d = root / "content" / sec
        if not d.is_dir():
            continue
        for p in sorted(d.glob("*.md")):
            text = p.read_text(encoding="utf-8")
            front, body = parse_front_matter(text)
            if str(front.get("draft", "")).lower() == "true":
                continue
            slug = p.stem
            posts.append({
                "section": sec,
                "source": str(p.relative_to(root)),
                "slug": slug,
                "front": front,
                "body": body,
                "raw": text,
                "url": f"/{sec}/{slug}/",
                "out": f"{sec}/{slug}/index.html",
                "title": front.get("title", slug).strip(),
                "description": front.get("description", "").strip(),
                "date": front.get("date", "").strip(),
                "updated": (front.get("updated") or front.get("date", "")).strip(),
                "year": front.get("year", "").strip(),
            })
    posts.sort(key=lambda x: (x["date"], x["slug"]), reverse=True)
    return posts


def collect_policy_pages(root: Path) -> list[dict]:
    pages = []
    d = root / "content" / "_pages"
    if not d.is_dir():
        return pages
    found = {}
    for p in sorted(d.glob("*.md")):
        text = p.read_text(encoding="utf-8")
        front, body = parse_front_matter(text)
        slug = front.get("slug", p.stem).strip() or p.stem
        found[slug] = {
            "slug": slug,
            "source": str(p.relative_to(root)),
            "front": front,
            "body": body,
            "raw": text,
            "url": f"/{slug}/",
            "out": f"{slug}/index.html",
            "title": front.get("title", slug).strip(),
            "description": front.get("description", "").strip(),
            "updated": (front.get("updated") or front.get("date", "")).strip(),
        }
    ordered = [found[s] for s in POLICY_ORDER if s in found]
    ordered += [v for k, v in found.items() if k not in POLICY_ORDER]
    return ordered


# ---------------------------------------------------------------------------
# 공통 프래그먼트
# ---------------------------------------------------------------------------

def nav_html(site: dict, active: str | None) -> str:
    # 홈은 좌측 로고 링크가 담당한다 — 모바일 한 줄 메뉴(6개 주제)에 공간을 내준다.
    items: list[str] = []
    for key in SECTION_ORDER:
        s = site["sections"][key]
        cls = ' class="nav-pill active"' if active == key else ' class="nav-pill"'
        items.append(f'<a{cls} href="/{key}/">{esc(s["nav"])}</a>')
    return "".join(items)


def ads_fragments(site: dict) -> tuple[str, str]:
    client_raw = (site.get("adsense_client") or "").strip()
    if client_raw:
        client = esc(client_raw)
        head = (
            f'<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={client}" '
            f'crossorigin="anonymous"></script>'
        )
        if site.get("ads_enabled"):
            slot = (
                f'<ins class="adsbygoogle ad-slot" style="display:block" data-ad-client="{client}" '
                f'data-ad-format="auto" data-full-width-responsive="true"></ins>\n'
                '<script>(adsbygoogle = window.adsbygoogle || []).push({});</script>'
            )
            return head, slot
        return head, "<!-- 광고 슬롯 비활성 (애드센스 심사 중) -->"
    head = "<!-- 애드센스 승인 전: 광고 스크립트 비활성 (data/site.json ads_enabled=false) -->"
    slot = "<!-- 광고 슬롯 비활성 -->"
    return head, slot


def analytics_fragment(site: dict) -> str:
    cfg = site.get("analytics") or {}
    parts: list[str] = []
    token = (cfg.get("cloudflare_web_analytics_token") or "").strip()
    if token:
        parts.append(
            f'<script defer src="https://static.cloudflareinsights.com/beacon.min.js" '
            f'data-cf-beacon=\'{{"token":"{esc(token)}"}}\'></script>'
        )
    parts.append(ga4_fragment(site))
    parts.append(tracker_fragment(site))
    return "\n".join(p for p in parts if p)


def ga4_fragment(site: dict) -> str:
    """Google Analytics 4 gtag.js — analytics.ga4_measurement_id(G-XXXXXXXX)가 있을 때만."""
    cfg = site.get("analytics") or {}
    mid = str(cfg.get("ga4_measurement_id") or "").strip()
    if not re.fullmatch(r"G-[A-Z0-9]{4,20}", mid):
        return ""
    mid = esc(mid)
    return (
        f'<script async src="https://www.googletagmanager.com/gtag/js?id={mid}"></script>\n'
        '<script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}'
        f"gtag('js',new Date());gtag('config','{mid}');</script>"
    )


def tracker_fragment(site: dict) -> str:
    """자체 방문자 트래커(koktip-tracker Worker)에 보내는 경량 비동기 스크립트.

    - 1KB 미만, 렌더링을 막지 않는 IIFE. sendBeacon 우선, 없으면 fetch(no-cors).
    - 쿠키·개인식별자 없이 경로(pathname)와 유입 referrer만 보낸다.
    - koktip.com(및 www)에서만 전송한다. tracker_url이 비어 있으면 아무것도 넣지 않는다.
    """
    cfg = site.get("analytics") or {}
    url = str(cfg.get("tracker_url") or "").strip()
    if not url:
        return ""
    hosts = [str(h) for h in (cfg.get("tracker_hosts") or ["koktip.com", "www.koktip.com"]) if h]
    js = (
        "(function(){try{"
        f"var u={json.dumps(url)},h=location.hostname,ok=false,H={json.dumps(hosts)};"
        "for(var i=0;i<H.length;i++){if(h===H[i]){ok=true;break;}}"
        "if(!ok)return;"
        "var d=JSON.stringify({p:location.pathname,r:document.referrer||''});"
        "if(navigator.sendBeacon){navigator.sendBeacon(u,d);}"
        "else{fetch(u,{method:'POST',body:d,keepalive:true,mode:'no-cors'});}"
        "}catch(e){}})();"
    )
    return f'<script data-koktip-tracker="1">{js}</script>'


def indexnow_key_text(root: Path) -> str:
    """data/indexnow.json의 IndexNow 소유권 키(없으면 빈 문자열)."""
    p = Path(root) / "data" / "indexnow.json"
    try:
        key = str(json.loads(p.read_text(encoding="utf-8")).get("key") or "").strip()
    except Exception:
        return ""
    if 8 <= len(key) <= 128 and re.fullmatch(r"[A-Za-z0-9-]+", key):
        return key
    return ""


def base_ctx(site: dict, templates: dict, active: str | None) -> dict:
    ads_head, ad_slot = ads_fragments(site)
    base_url = site["base_url"].rstrip("/")
    return {
        "lang": site.get("language", "ko"),
        "site_name": esc(site["name"]),
        "tagline": esc(site["tagline"]),
        "short_tagline": esc(site.get("short_tagline") or site["tagline"]),
        "locale": site.get("locale", "ko_KR"),
        "nav": nav_html(site, active),
        "ads_head": ads_head,
        "ad_slot_footer": ad_slot,
        "ad_slot_inline": ad_slot,
        "analytics": analytics_fragment(site),
        "copyright_year": str(now_kst().year),
        "year": str(site.get("year", "")),
        # 기본 공유 이미지(사이트 카드). 글 페이지는 대표 이미지로 덮어쓴다.
        "og_image": esc(base_url + media_manifest.OG_DEFAULT),
        "og_image_width": "1200",
        "og_image_height": "630",
        "og_image_alt": esc(f'{site["name"]} — {site.get("short_tagline") or site["tagline"]}'),
        "twitter_card": "summary_large_image",
    }


def jsonld_script(obj: dict) -> str:
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return f'<script type="application/ld+json">{raw}</script>'


def post_list_html(posts: list[dict], site: dict, limit: int | None = None) -> str:
    if not posts:
        return '<p class="empty-state">아직 등록된 글이 없습니다. 공식 자료를 확인한 뒤 첫 글을 준비하고 있습니다.</p>'
    shown = posts[:limit] if limit else posts
    items = []
    for p in shown:
        sec_title = site["sections"][p["section"]]["title"]
        items.append(
            '<li class="post-item"><a class="post-link" href="' + esc(p["url"]) + '">'
            + f'<p class="post-item-title">{esc(p["title"])}</p>'
            + f'<p class="post-item-desc">{esc(p["description"])}</p>'
            + f'<p class="post-item-meta">{esc(p["updated"] or p["date"])} · {esc(sec_title)}</p>'
            + "</a></li>"
        )
    return '<ul class="post-list">' + "".join(items) + "</ul>"


def stable_post_meta(posts: list[dict]) -> str:
    return json.dumps(
        [[p["url"], p["title"], p["description"], p["date"], p["updated"], p["section"]] for p in posts],
        ensure_ascii=False,
    )


# ---------------------------------------------------------------------------
# 벤치마크 P0 프래그먼트 (요약 박스·기준일 메타·FAQ 아코디언·FAQPage)
# ---------------------------------------------------------------------------

FAQ_HEADING_RE = re.compile(r"^##\s+(?:\d+\.\s*)?(.*자주\s*묻는\s*질문.*)$")
FAQ_Q_RE = re.compile(r"^###\s+(?:Q\d+[.)]\s*)?(.+)$")


def split_faq(body: str) -> tuple[str, list[dict]]:
    """본문의 `## 자주 묻는 질문` 섹션을 분리해 (남은 본문, [{q, a}])로 돌려준다.

    FAQ는 본문에서 h2 섹션으로만 쓰고, 화면에는 details 아코디언과 FAQPage JSON-LD로
    따로 렌더링한다. 질문 원문은 하나의 원천(본문)에서만 가져온다.
    """
    lines = body.replace("\r\n", "\n").split("\n")
    start = None
    for i, line in enumerate(lines):
        if FAQ_HEADING_RE.match(line):
            start = i
            break
    if start is None:
        return body, []
    end = len(lines)
    for j in range(start + 1, len(lines)):
        if re.match(r"^##\s+", lines[j]):
            end = j
            break
    faq_lines = lines[start + 1:end]
    rest = lines[:start] + lines[end:]
    items: list[dict] = []
    cur_q: str | None = None
    cur_a: list[str] = []

    def _flush() -> None:
        nonlocal cur_q, cur_a
        if cur_q is not None:
            answer_lines = [ln.strip() for ln in cur_a if ln.strip()]
            if answer_lines:
                answer_lines[0] = re.sub(r"^(?:답변|답)\s*:\s*", "", answer_lines[0])
            items.append({"q": cur_q.strip(), "a": "\n".join(answer_lines).strip()})
        cur_q = None
        cur_a = []

    for line in faq_lines:
        m = FAQ_Q_RE.match(line)
        if m:
            _flush()
            cur_q = m.group(1).strip()
        elif cur_q is not None:
            cur_a.append(line)
    _flush()
    return "\n".join(rest), [it for it in items if it["q"] and it["a"]]


def add_toc(body_html: str) -> tuple[str, str]:
    """본문 h2 헤딩에 앵커 id를 붙이고 목차(TOC) HTML을 만든다.

    헤딩이 3개 이상인 글에만 목차를 표시한다. 정적 HTML로 렌더링하므로
    JS가 없어도 목차 링크가 동작하고, /assets/app.js가 현재 위치 하이라이트를 얹는다.
    """
    headings = re.findall(r"<h2>(.*?)</h2>", body_html, flags=re.S)
    if len(headings) < 3:
        return body_html, ""
    items: list[tuple[str, str]] = []

    def repl(m: re.Match) -> str:
        inner = m.group(1)
        plain = re.sub(r"<[^>]+>", "", inner).strip()
        hid = f"sec-{len(items) + 1}"
        items.append((hid, plain))
        return f'<h2 id="{hid}">{inner}</h2>'

    new_html = re.sub(r"<h2>(.*?)</h2>", repl, body_html, flags=re.S)
    lis = "".join(f'<li><a href="#{hid}">{plain}</a></li>' for hid, plain in items)
    toc = (
        '<nav class="toc" aria-label="이 글의 목차">'
        '<p class="toc-title">이 글의 목차</p>'
        f'<ol>{lis}</ol></nav>'
    )
    return new_html, toc


# 글 주제와 무료 도구를 잇는 키워드(제목·설명·본문에 나오면 관련 도구로 추천).
TOOL_KEYWORDS = {
    "/tools/salary-calc/": ("연봉", "실수령", "최저임금", "급여", "시급", "소득세"),
    "/tools/deposit-calc/": ("예금", "적금", "금리", "이자", "저축", "예적금"),
    "/tools/severance-calc/": ("퇴직금", "퇴직"),
    "/tools/weekly-allowance/": ("주휴", "알바", "아르바이트", "최저임금"),
    "/tools/broker-fee-calc/": ("부동산", "중개", "전세", "월세", "매매"),
    "/tools/car-tax-calc/": ("자동차세", "자동차", "연납", "차량"),
    "/tools/holiday-calc/": ("공휴일", "연차", "연휴", "휴일", "설날", "추석", "달력"),
    "/fortune/saju/": ("사주", "삼재", "만세력", "띠별"),
    "/fortune/daily/": ("운세", "일진", "띠별"),
    "/fortune/dream/": ("꿈", "꿈해몽"),
}
TOOL_POPULAR = ("/tools/salary-calc/", "/tools/deposit-calc/", "/tools/holiday-calc/")


def tool_cards_html(tools: list[dict]) -> str:
    cards = []
    for t in tools:
        cards.append(
            f'<a class="card" href="{esc(t["href"])}">'
            f'<span class="badge">{esc(t.get("status", "무료 도구"))}</span>'
            f'<span class="card-title">{esc(t["name"])}</span>'
            f'<span class="card-desc">{esc(t["desc"])}</span></a>'
        )
    return "".join(cards)


def pick_related_tools(post: dict, site: dict, limit: int = 3) -> list[dict]:
    by_href = {t.get("href"): t for t in (site.get("tools") or []) if t.get("href")}
    text = " ".join([post.get("title", ""), post.get("description", ""), (post.get("body") or "")[:6000]])
    scored: list[tuple[int, str]] = []
    for href, kws in TOOL_KEYWORDS.items():
        if href not in by_href:
            continue
        score = sum(text.count(k) for k in kws)
        if score:
            scored.append((score, href))
    scored.sort(key=lambda x: (-x[0], x[1]))
    picks: list[dict] = []
    seen: set[str] = set()
    for score, href in scored:
        if len(picks) >= limit or score < 2:
            break
        picks.append(by_href[href])
        seen.add(href)
    for href in TOOL_POPULAR:
        if len(picks) >= limit:
            break
        if href in by_href and href not in seen:
            picks.append(by_href[href])
            seen.add(href)
    return picks


TOOL_GROUPS = {
    "money": ("/tools/salary-calc/", "/tools/deposit-calc/", "/tools/severance-calc/", "/tools/weekly-allowance/",
              "/tools/broker-fee-calc/", "/tools/car-tax-calc/", "/tools/holiday-calc/"),
    "fortune": ("/fortune/saju/", "/fortune/daily/", "/fortune/dream/"),
}


def pick_tool_related(current_url: str, site: dict, limit: int = 4) -> list[dict]:
    """도구 페이지의 '다른 무료 도구' 카드 — 같은 분류를 먼저, 그다음 다른 분류."""
    tools = [t for t in (site.get("tools") or []) if t.get("href") and t.get("href") != current_url]
    by_href = {t["href"]: t for t in tools}
    group = next((g for g in TOOL_GROUPS.values() if current_url in g), ())
    picks: list[dict] = []
    for href in group:
        if href in by_href and len(picks) < limit:
            picks.append(by_href[href])
    for t in tools:
        if len(picks) >= limit:
            break
        if t not in picks:
            picks.append(t)
    return picks


def related_tools_section(tools: list[dict], heading: str = "함께 쓰면 좋은 무료 도구") -> str:
    if not tools:
        return ""
    return (
        '<section class="block related-tools" aria-labelledby="related-tools-heading">'
        f'<div class="block-head"><h2 id="related-tools-heading">{esc(heading)}</h2>'
        '<a class="more" href="/tools/">도구 전체 보기</a></div>'
        f'<div class="card-grid tools-grid">{tool_cards_html(tools)}</div></section>'
    )


def author_box_html(site: dict) -> str:
    operator = site.get("operator") or site.get("name", "")
    return (
        '<aside class="author-box" aria-label="작성·검수 정보">'
        '<span class="author-mark" aria-hidden="true">콕</span>'
        '<div><p class="author-name">작성·검수 ' + esc(operator) + '</p>'
        '<p class="author-desc">정부·공공기관의 공식 발표와 고시, 공공데이터를 확인해 정리합니다. '
        '자료 확인일과 재검토일은 글 상단에 적고, 내용이 바뀌면 수정일을 갱신합니다. '
        '<a href="/about/">편집 원칙</a> · <a href="/contact/">문의</a></p></div></aside>'
    )


def summary_box_html(front: dict) -> str:
    items = front.get("summary")
    if not isinstance(items, list) or not items:
        return ""
    lis = "".join(f"<li>{esc(str(x))}</li>" for x in items)
    return (
        '<aside class="callout callout--tip summary-box" aria-label="핵심 요약">'
        '<strong class="callout-title">핵심 요약</strong>'
        f"<ul>{lis}</ul></aside>"
    )


def fact_meta_html(front: dict, site: dict) -> str:
    parts: list[str] = []
    if front.get("retrieved_at"):
        parts.append(f'<span class="fact-meta">기준일 {esc(front["retrieved_at"])}</span>')
    if front.get("review_date"):
        parts.append(f'<span class="fact-meta">재검토일 {esc(front["review_date"])}</span>')
    org = (front.get("source_org") or site.get("operator") or "").strip()
    if org:
        parts.append(f'<span class="fact-meta">발행기관 {esc(org)}</span>')
    return "".join(parts)


def render_faq_box(items: list[dict], media: dict | None = None) -> str:
    if not items:
        return ""
    blocks = []
    for i, it in enumerate(items, 1):
        q = html.escape(it["q"], quote=False)
        blocks.append(
            f'<details><summary><span class="faq-num">Q{i}.</span> {q}</summary>'
            f'<div class="faq-answer">{render_markdown(it["a"], media)}</div></details>'
        )
    return (
        '<section class="faq-box" aria-labelledby="faq-heading">'
        '<h2 id="faq-heading">자주 묻는 질문</h2>' + "".join(blocks) + "</section>"
    )


def cover_figure_html(front: dict, images: dict) -> str:
    """글 상단 대표 이미지 figure — 매니페스트의 alt·출처·크기(CLS 방지)를 사용한다."""
    url = (front.get("cover_image") or "").strip()
    if not url or not url.startswith(media_manifest.POST_IMAGE_PREFIX):
        return ""
    meta = images.get(url) or {}
    w = int(meta.get("width") or 1200)
    h = int(meta.get("height") or 630)
    alt = (meta.get("alt") or front.get("title") or "").strip()
    img = (
        f'<img src="{esc(url)}" alt="{esc(alt)}" width="{w}" height="{h}" '
        f'style="aspect-ratio: {w} / {h};" class="post-cover__img" fetchpriority="high" decoding="async">'
    )
    cap = (meta.get("caption") or "").strip()
    credit_html = ""
    if meta.get("credit"):
        credit = esc(meta["credit"])
        if meta.get("credit_url"):
            credit = (f'<a href="{esc(meta["credit_url"])}" target="_blank" '
                      f'rel="noopener noreferrer nofollow">{credit}</a>')
        credit_html = f' <span class="figure-credit">{credit}</span>'
    cap_html = f'<figcaption>{(esc(cap) + credit_html).strip()}</figcaption>' if (cap or credit_html) else ""
    return f'<figure class="post-cover">{img}{cap_html}</figure>'


def markdown_to_plain(text: str) -> str:
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    s = re.sub(r"[`*_>#]", "", s)
    s = re.sub(r"^\s*[-*]\s+", "", s, flags=re.M)
    s = re.sub(r"^\s*\d+\.\s+", "", s, flags=re.M)
    return re.sub(r"\s+", " ", s).strip()


def faq_page_ld(faq_items: list[dict]) -> dict:
    return {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {
                "@type": "Question",
                "name": it["q"],
                "acceptedAnswer": {"@type": "Answer", "text": markdown_to_plain(it["a"])},
            }
            for it in faq_items
        ],
    }


def quick_tool_cards(site: dict) -> str:
    """홈 '지금 많이 찾는' 빠른 진입 카드(운세·계산기 도구)."""
    order = [
        "/tools/salary-calc/", "/tools/deposit-calc/", "/tools/severance-calc/", "/tools/weekly-allowance/",
        "/tools/car-tax-calc/", "/tools/holiday-calc/", "/tools/broker-fee-calc/",
        "/fortune/saju/", "/fortune/daily/", "/fortune/dream/",
    ]
    by_href = {t.get("href"): t for t in (site.get("tools") or []) if t.get("href")}
    cards = []
    rank = 0
    for href in order:
        t = by_href.get(href)
        if not t:
            continue
        rank += 1
        cards.append(
            f'<a class="card card--ranked" href="{esc(href)}">'
            f'<span class="rank"><span class="rank-label">인기</span>{rank}</span>'
            f'<span class="badge">{esc(t.get("status", "무료 도구"))}</span>'
            f'<span class="card-title">{esc(t["name"])}</span>'
            f'<span class="card-desc">{esc(t["desc"])}</span></a>'
        )
    return "".join(cards)


def confirmed_fact_strip(site: dict, constants: list[dict], posts: list[dict]) -> str:
    year = int(site.get("year", 2027))
    by_key = {c["key"]: c for c in constants}
    h = by_key.get(f"minimum_wage_hourly_{year}")
    m = by_key.get(f"minimum_wage_monthly_{year}")
    if not h or h.get("confirmed") != "confirmed" or not isinstance(h.get("value"), (int, float)):
        return ""
    hourly = f"{int(h['value']):,}{h.get('unit', '원')}"
    monthly = ""
    if m and isinstance(m.get("value"), (int, float)):
        monthly = f" · 월 환산액 {int(m['value']):,}{m.get('unit', '원')}"
    link = f'<a href="{esc(h.get("source_url", "#"))}" target="_blank" rel="noopener noreferrer nofollow">공식 출처 확인</a>'
    # 같은 출처의 글(최저임금 가이드)이 있으면 내부 링크를 함께 건다.
    for p in posts:
        if p["front"].get("source_url") == h.get("source_url"):
            link = f'<a href="{esc(p["url"])}">{esc(p["title"])}</a>'
            break
    return (
        '<aside class="info-banner info-banner--fact fact-strip" aria-label="확정 정보">'
        f'<p class="fact-label">{year}년 확정 정보</p>'
        f'<p>{year}년 최저임금 시간급 <strong>{hourly}</strong>{monthly} ({esc(h.get("source_org", ""))} 고시)</p>'
        f"<p>{link}</p></aside>"
    )


# ---------------------------------------------------------------------------
# 페이지 렌더러
# ---------------------------------------------------------------------------

def render_article(post: dict, site: dict, templates: dict, ctx: dict, related: list[dict],
                   media: dict | None = None) -> str:
    base_url = site["base_url"].rstrip("/")
    sec = site["sections"][post["section"]]
    front = post["front"]
    images = (media or {}).get("images") or {}
    body_without_faq, faq_items = split_faq(post["body"])
    body_html = render_markdown(body_without_faq, images)
    body_html, toc_html = add_toc(body_html)
    cover_html = cover_figure_html(front, images)
    canonical = base_url + post["url"]

    year_badge = ""
    if post.get("year"):
        year_badge = f"<span>&#x1F4CC; {esc(post['year'])}년 기준</span>"
    summary_box = summary_box_html(front)
    fact_meta = fact_meta_html(front, site)
    faq_box = render_faq_box(faq_items, images)

    source_box = ""
    if front.get("source_url"):
        rows = []
        if front.get("source_org"):
            rows.append(f"<li>발표 기관: {esc(front['source_org'])}</li>")
        src = esc(front["source_url"])
        rows.append(
            f'<li>공식 출처: <a href="{src}" target="_blank" rel="noopener noreferrer nofollow">{src}</a></li>'
        )
        if front.get("retrieved_at"):
            rows.append(f"<li>자료 확인일: {esc(front['retrieved_at'])}</li>")
        if front.get("review_date"):
            rows.append(f"<li>재검토 예정일: {esc(front['review_date'])}</li>")
        source_box = (
            '<aside class="source-box" aria-label="공식 출처">'
            f'<h2>공식 출처</h2><ul>{"".join(rows)}</ul></aside>'
        )

    if related:
        items = "".join(
            f'<li class="post-item"><a class="post-link" href="{esc(r["url"])}">'
            f'<p class="post-item-title">{esc(r["title"])}</p>'
            f'<p class="post-item-meta">{esc(r["updated"] or r["date"])}</p></a></li>'
            for r in related
        )
        related_posts = (
            f'<section class="related" aria-labelledby="related-heading">'
            f'<h2 id="related-heading">{esc(sec["title"])} 다른 글</h2>'
            f'<ul class="post-list">{items}</ul></section>'
        )
    else:
        related_posts = ""

    ld = {
        "@context": "https://schema.org",
        "@type": "Article",
        "headline": post["title"],
        "description": post["description"],
        "datePublished": f'{post["date"]}T09:00:00+09:00',
        "dateModified": f'{post["updated"]}T09:00:00+09:00',
        "inLanguage": "ko-KR",
        "mainEntityOfPage": {"@type": "WebPage", "@id": canonical},
        "author": {"@type": "Organization", "name": site.get("operator", site["name"])},
        "publisher": {"@type": "Organization", "name": site["name"], "url": base_url + "/"},
    }
    cover_url = (front.get("cover_image") or "").strip()
    cover_meta = images.get(cover_url) or {}
    if cover_url.startswith(media_manifest.POST_IMAGE_PREFIX):
        ld["image"] = [base_url + cover_url]
    breadcrumb = {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "홈", "item": base_url + "/"},
            {"@type": "ListItem", "position": 2, "name": sec["title"], "item": base_url + f'/{post["section"]}/'},
            {"@type": "ListItem", "position": 3, "name": post["title"], "item": canonical},
        ],
    }
    content = render_tpl(templates["article.html"], {
        "section_url": f'/{post["section"]}/',
        "section_title": esc(sec["title"]),
        "crumb_title": esc(post["title"]),
        "title": esc(post["title"]),
        "description": esc(post["description"]),
        "date": esc(post["date"]),
        "updated": esc(post["updated"]),
        "year_badge": year_badge,
        "fact_meta": fact_meta,
        "cover_image": cover_html,
        "summary_box": summary_box,
        "toc": toc_html,
        "body_html": body_html,
        "source_box": source_box,
        "faq_box": faq_box,
        "related_tools": related_tools_section(pick_related_tools(post, site)),
        "author_box": author_box_html(site),
        "related_posts": related_posts,
    })
    ld_scripts = [jsonld_script(ld), jsonld_script(breadcrumb)]
    if len(faq_items) >= 3:
        ld_scripts.append(jsonld_script(faq_page_ld(faq_items)))
    page_ctx = dict(ctx)
    page_ctx.update({
        "title": f'{esc(post["title"])} | {esc(site["name"])}',
        "description": esc(post["description"]),
        "canonical": esc(canonical),
        "robots": "index,follow,max-image-preview:large",
        "og_type": "article",
        "jsonld": "\n".join(ld_scripts),
        "content": content,
    })
    if cover_url.startswith(media_manifest.POST_IMAGE_PREFIX):
        page_ctx["og_image"] = esc(base_url + cover_url)
        page_ctx["og_image_width"] = str(int(cover_meta.get("width") or 1200))
        page_ctx["og_image_height"] = str(int(cover_meta.get("height") or 630))
        page_ctx["og_image_alt"] = esc(cover_meta.get("alt") or post["title"])
    return render_tpl(templates["base.html"], page_ctx)


def render_policy_page(page: dict, site: dict, templates: dict, ctx: dict) -> str:
    base_url = site["base_url"].rstrip("/")
    canonical = base_url + page["url"]
    body = page["body"]
    if page["slug"] == "contact" and "{{contact_email}}" in body:
        email = str((site.get("contact") or {}).get("email") or "").strip()
        if email:
            replacement = f"[{email}](mailto:{email})로 보내 주세요."
        else:
            replacement = "전용 문의 이메일 주소를 준비 중입니다. 개설되면 이 페이지에 안내합니다."
        body = body.replace("{{contact_email}}", replacement)
    body_html = render_markdown(body)
    content = render_tpl(templates["page.html"], {
        "title": esc(page["title"]),
        "updated": esc(page["updated"]),
        "body_html": body_html,
    })
    ld = {
        "@context": "https://schema.org",
        "@type": "WebPage",
        "name": page["title"],
        "description": page["description"],
        "url": canonical,
        "inLanguage": "ko-KR",
        "dateModified": f'{page["updated"]}T09:00:00+09:00',
        "isPartOf": {"@type": "WebSite", "name": site["name"], "url": base_url + "/"},
    }
    page_ctx = dict(ctx)
    page_ctx.update({
        "title": f'{esc(page["title"])} | {esc(site["name"])}',
        "description": esc(page["description"]),
        "canonical": esc(canonical),
        "robots": "index,follow",
        "og_type": "website",
        "jsonld": jsonld_script(ld),
        "content": content,
    })
    return render_tpl(templates["base.html"], page_ctx)


def render_hub(section: str, posts: list[dict], site: dict, templates: dict, ctx: dict) -> str:
    base_url = site["base_url"].rstrip("/")
    sec = site["sections"][section]
    url = f"/{section}/"
    canonical = base_url + url
    ready_tools = [t for t in (site.get("tools") or []) if t.get("href")]
    indexable = len(posts) > 0 or section == "fortune" or (section == "tools" and bool(ready_tools))

    parts = []
    hub_faq = [f for f in (sec.get("faq") or []) if isinstance(f, dict) and f.get("q") and f.get("a")]
    if sec.get("intro"):
        parts.append(f'<section class="hub-intro" aria-label="{esc(sec["title"])} 소개"><p>{esc(sec["intro"])}</p></section>')
    hub_tool_map = {
        "calendar": ("/tools/holiday-calc/", "/tools/salary-calc/", "/tools/car-tax-calc/"),
        "subsidy": ("/tools/salary-calc/", "/tools/weekly-allowance/", "/tools/severance-calc/"),
        "trend": ("/tools/deposit-calc/", "/tools/broker-fee-calc/", "/tools/salary-calc/"),
        "schedule": ("/tools/deposit-calc/", "/tools/holiday-calc/", "/tools/car-tax-calc/"),
        "fortune": ("/fortune/daily/", "/fortune/saju/", "/fortune/dream/"),
    }
    hub_tools_html = ""
    if section in hub_tool_map:
        by_href = {t.get("href"): t for t in (site.get("tools") or []) if t.get("href")}
        picks = [by_href[h] for h in hub_tool_map[section] if h in by_href]
        if picks:
            hub_tools_html = (
                '<section class="block" aria-labelledby="hub-tools-heading">'
                '<div class="block-head"><h2 id="hub-tools-heading">함께 쓰면 좋은 도구</h2>'
                '<a class="more" href="/tools/">도구 전체 보기</a></div>'
                f'<div class="card-grid tools-grid">{tool_cards_html(picks)}</div></section>'
            )
    if section == "tools":
        # 도구 허브는 도구 목록이 본체이므로 소개 → 도구 → 가이드 글 순서를 유지한다.
        if ready_tools:
            cards = []
            for t in ready_tools:
                status = t.get("status", "무료 도구")
                cards.append(
                    f'<a class="card" id="tool-{esc(t["slug"])}" href="{esc(t["href"])}">'
                    f'<span class="badge">{esc(status)}</span>'
                    f'<span class="card-title">{esc(t["name"])}</span>'
                    f'<span class="card-desc">{esc(t["desc"])}</span></a>'
                )
            parts.append(f'<section class="block" aria-labelledby="tools-ready-heading"><div class="block-head"><h2 id="tools-ready-heading">지금 쓸 수 있는 도구</h2></div><div class="card-grid tools-grid">{"".join(cards)}</div></section>')
        waiting = [t for t in (site.get("tools") or []) if not t.get("href")]
        if waiting:
            cards = []
            for t in waiting:
                status = t.get("status", "준비 중")
                cards.append(
                    f'<div class="card" id="tool-{esc(t["slug"])}">'
                    f'<span class="badge badge-wait">{esc(status)}</span>'
                    f'<span class="card-title">{esc(t["name"])}</span>'
                    f'<span class="card-desc">{esc(t["desc"])}</span></div>'
                )
            parts.append(f'<section class="block" aria-labelledby="tools-wait-heading"><div class="block-head"><h2 id="tools-wait-heading">제공 예정 도구</h2></div><div class="card-grid tools-grid">{"".join(cards)}</div></section>')
        if posts:
            parts.append(f'<section class="block"><div class="block-head"><h2>도구 가이드</h2></div>{post_list_html(posts, site)}</section>')
    else:
        # 카테고리 허브(캘린더·지원금·트렌드·일정·운세): 소개 → 글 목록 → 함께 쓰면 좋은 도구 → FAQ.
        # 목록을 눌러 들어온 방문자에게 글이 먼저 보이고, 도구는 그 뒤에 이어지게 한다.
        if section == "fortune":
            if posts:
                parts.append(f'<section class="block" aria-labelledby="fortune-posts-heading"><div class="block-head"><h2 id="fortune-posts-heading">운세·꿈해몽 글</h2></div>{post_list_html(posts, site)}</section>')
            else:
                parts.append(post_list_html(posts, site))
            cards = []
            for t in tool_pages.FORTUNE_TOOL_CARDS:
                cards.append(
                    f'<a class="card" href="{esc(t["href"])}">'
                    f'<span class="badge">{esc(t["badge"])}</span>'
                    f'<span class="card-title">{esc(t["title"])}</span>'
                    f'<span class="card-desc">{esc(t["desc"])}</span></a>'
                )
            parts.append(f'<section class="block" aria-labelledby="fortune-tools-heading"><div class="block-head"><h2 id="fortune-tools-heading">운세·꿈해몽 도구</h2></div><div class="card-grid section-grid">{"".join(cards)}</div></section>')
        else:
            parts.append(f'<section class="block" aria-labelledby="hub-posts-heading"><div class="block-head"><h2 id="hub-posts-heading">{esc(sec["title"])} 글 목록</h2>'
                         f'<span class="more">글 {len(posts)}개</span></div>{post_list_html(posts, site)}</section>')
        if hub_tools_html:
            parts.append(hub_tools_html)
    if hub_faq:
        faq_blocks = "".join(
            f'<details><summary><span class="faq-num">Q{i}.</span> {esc(f["q"])}</summary>'
            f'<div class="faq-answer"><p>{esc(f["a"])}</p></div></details>'
            for i, f in enumerate(hub_faq, 1)
        )
        parts.append(
            '<section class="faq-box" aria-labelledby="hub-faq-heading">'
            f'<h2 id="hub-faq-heading">{esc(sec["title"])} 자주 묻는 질문</h2>{faq_blocks}</section>'
        )

    content = render_tpl(templates["hub.html"], {
        "section_title": esc(sec["title"]),
        "section_desc": esc(sec["desc"]),
        "hub_body": "\n".join(parts),
    })
    ld = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": sec["title"],
        "description": sec["desc"],
        "url": canonical,
        "inLanguage": "ko-KR",
        "isPartOf": {"@type": "WebSite", "name": site["name"], "url": base_url + "/"},
    }
    ld_scripts = [jsonld_script(ld)]
    if hub_faq:
        ld_scripts.append(jsonld_script(faq_page_ld([{"q": f["q"], "a": f["a"]} for f in hub_faq])))
    page_ctx = dict(ctx)
    page_ctx.update({
        "title": f'{esc(sec["title"])} | {esc(site["name"])}',
        "description": esc(sec["desc"]),
        "canonical": esc(canonical),
        "robots": "index,follow" if indexable else "noindex,follow",
        "og_type": "website",
        "jsonld": "\n".join(ld_scripts),
        "content": content,
    })
    return render_tpl(templates["base.html"], page_ctx)


# ---------------------------------------------------------------------------
# 홈화면 '사람손' 리디자인 (2026-12-30) — 매일 자동 발행으로 자동 갱신
# ---------------------------------------------------------------------------

WEEKDAYS_KO = ["월", "화", "수", "목", "금", "토", "일"]

# 홈 도구 4×2 그리드: 핵심 8종(중복 제거) + 컬러 SVG 아이콘 + 사람 말투 라벨.
# 사이트에 없는 href 는 자동으로 건너뛰고, 새 도구는 site.json 도구 목록에서 보충한다.
HOME_TOOL_ORDER = [
    "/tools/salary-calc/", "/tools/deposit-calc/", "/tools/severance-calc/", "/tools/weekly-allowance/",
    "/tools/car-tax-calc/", "/tools/holiday-calc/", "/fortune/saju/", "/fortune/daily/",
]
HOME_TOOL_META = {
    "/tools/salary-calc/": {"tone": "blue", "icon": "salary", "chip": "직장인 필수",
                           "name": "연봉·최저시급 실수령액", "desc": "4대보험·소득세 떼고 실제 받는 월급"},
    "/tools/deposit-calc/": {"tone": "green", "icon": "deposit", "chip": "직접 계산",
                             "name": "예적금 이자 계산기", "desc": "세후 이자와 만기 때 받는 돈 한 번에"},
    "/tools/severance-calc/": {"tone": "amber", "icon": "severance", "chip": "퇴직 준비",
                               "name": "퇴직금 계산기", "desc": "최근 3개월 임금으로 법정 퇴직금 확인"},
    "/tools/weekly-allowance/": {"tone": "coral", "icon": "clock", "chip": "알바생 필수",
                                 "name": "주휴수당 계산기", "desc": "시급·근무시간으로 주휴수당과 월 환산액"},
    "/tools/car-tax-calc/": {"tone": "teal", "icon": "cartax", "chip": "1월 연납",
                             "name": "자동차세 연납 할인", "desc": "1·3·6·9월 연납, 얼마 아끼는지 비교"},
    "/tools/holiday-calc/": {"tone": "violet", "icon": "holiday", "chip": "연차 계획",
                             "name": "2027 공휴일·연차 계산", "desc": "공휴일 24일 기준 황금연휴 찾기"},
    "/fortune/saju/": {"tone": "indigo", "icon": "saju", "chip": "재미로 콕",
                       "name": "사주·만세력·삼재 조회", "desc": "생년월일시로 네 기둥과 삼재 확인"},
    "/fortune/daily/": {"tone": "gold", "icon": "daily", "chip": "매일 아침",
                        "name": "오늘의 운세·띠별 일진", "desc": "날짜를 고르면 12띠 흐름이 한눈에"},
}
HOME_SECTION_META = {
    "calendar": {"tone": "blue", "icon": "calendar", "desc": "월별 제도 변경·납부·신청 일정"},
    "subsidy": {"tone": "green", "icon": "gift", "desc": "정부·지자체 지원금과 정책 공고"},
    "trend": {"tone": "amber", "icon": "chart", "desc": "생활·금융·IT 이슈 해결 방법"},
    "schedule": {"tone": "teal", "icon": "clock", "desc": "공모주·예적금 특판 일정"},
    "fortune": {"tone": "violet", "icon": "sparkle", "desc": "오늘의 운세·띠별 운세·꿈해몽"},
    "tools": {"tone": "coral", "icon": "deposit", "desc": "계산기·사주·운세·꿈해몽 검색"},
}
HOME_ICONS = {
    "salary": '<rect x="3" y="6.5" width="18" height="13" rx="3"/><path d="M3 10.5h18"/>'
              '<circle cx="16.5" cy="15" r="1.4" fill="currentColor" stroke="none"/>'
              '<path d="M6.5 6.5V5.2A1.7 1.7 0 0 1 8.2 3.5h6.6"/>',
    "deposit": '<rect x="5" y="2.8" width="14" height="18.4" rx="3"/><rect x="8.2" y="5.8" width="7.6" height="3.2" rx="1"/>'
               '<circle cx="8.7" cy="13" r=".95" fill="currentColor" stroke="none"/><circle cx="12" cy="13" r=".95" fill="currentColor" stroke="none"/>'
               '<circle cx="15.3" cy="13" r=".95" fill="currentColor" stroke="none"/><circle cx="8.7" cy="17" r=".95" fill="currentColor" stroke="none"/>'
               '<circle cx="12" cy="17" r=".95" fill="currentColor" stroke="none"/><circle cx="15.3" cy="17" r=".95" fill="currentColor" stroke="none"/>',
    "severance": '<rect x="3" y="7" width="18" height="13" rx="3"/><path d="M9 7V5.5A1.5 1.5 0 0 1 10.5 4h3A1.5 1.5 0 0 1 15 5.5V7"/>'
                 '<path d="M3 12.5h18"/><path d="M12 11.5v2"/>',
    "clock": '<circle cx="12" cy="12" r="8.6"/><path d="M12 7.5V12l3.2 2"/>',
    "cartax": '<path d="M5 11l1.5-4A2 2 0 0 1 8.4 5.7h7.2A2 2 0 0 1 17.5 7L19 11"/><rect x="3.5" y="11" width="17" height="5.5" rx="2"/>'
              '<circle cx="7.5" cy="16.5" r="1.7"/><circle cx="16.5" cy="16.5" r="1.7"/><path d="M7.4 13.7h.01M16.6 13.7h.01"/>',
    "holiday": '<rect x="3.5" y="5" width="17" height="15.5" rx="3"/><path d="M3.5 9.5h17"/><path d="M8 3v4M16 3v4"/>'
               '<path d="M8.5 14.5l2.2 2.2 4.3-4.3"/>',
    "saju": '<path d="M11 3.5l1.6 4.4 4.4 1.6-4.4 1.6L11 15.5l-1.6-4.4L5 9.5l4.4-1.6L11 3.5z"/>'
            '<path d="M18 13.5l.8 2.1 2.1.8-2.1.8-.8 2.1-.8-2.1-2.1-.8 2.1-.8.8-2.1z"/>',
    "daily": '<circle cx="12" cy="12" r="4"/><path d="M12 2.8v2.2M12 19v2.2M2.8 12H5M19 12h2.2M5.5 5.5l1.6 1.6M16.9 16.9l1.6 1.6M18.5 5.5l-1.6 1.6M7.1 16.9l-1.6 1.6"/>',
    "calendar": '<rect x="3.5" y="5" width="17" height="15.5" rx="3"/><path d="M3.5 9.5h17M8 3v4M16 3v4"/>',
    "gift": '<rect x="3.5" y="9" width="17" height="11" rx="2"/><path d="M3.5 13h17M12 9v11"/>'
            '<path d="M12 9c-1.5-3-5-3.4-5-.8 0 1.2 1.2 1.8 5 .8zM12 9c1.5-3 5-3.4 5-.8 0 1.2-1.2 1.8-5 .8z"/>',
    "chart": '<path d="M4 19V5M4 19h16"/><path d="M6.5 15l3.7-4 3 2.4L18.5 7"/><path d="M15.5 7h3v3"/>',
    "sparkle": '<path d="M11 3.5l1.6 4.4 4.4 1.6-4.4 1.6L11 15.5l-1.6-4.4L5 9.5l4.4-1.6L11 3.5z"/>'
               '<path d="M18 13.5l.8 2.1 2.1.8-2.1.8-.8 2.1-.8-2.1-2.1-.8 2.1-.8.8-2.1z"/>',
}
HOME_ARROW_SVG = ('<svg class="arrow" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" '
                  'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6"/></svg>')
HOME_TONES = ("blue", "green", "amber", "coral", "teal", "violet", "indigo", "gold")


def _home_icon(name: str, cls: str = "") -> str:
    inner = HOME_ICONS.get(name) or HOME_ICONS["deposit"]
    klass = f' class="{cls}"' if cls else ""
    return (f'<svg{klass} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{inner}</svg>')


def _parse_iso_date(value) -> date | None:
    s = str(value or "").strip()[:10]
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        return None


def _fmt_dot(d: date) -> str:
    return f"{d.year}.{d.month:02d}.{d.day:02d}"


def _fmt_long(d: date) -> str:
    return f"{d.year}년 {d.month}월 {d.day}일 {WEEKDAYS_KO[d.weekday()]}요일"


def _fmt_dot_weekday(d: date) -> str:
    return f"{_fmt_dot(d)} ({WEEKDAYS_KO[d.weekday()]})"


def load_home_ddays(root: Path | None) -> dict:
    """data/ddays.json — 홈 '오늘 챙길 것' D-day 보드 설정."""
    p = Path(root or ROOT) / "data" / "ddays.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"items": [], "window_days": 75}
    if not isinstance(data, dict):
        return {"items": [], "window_days": 75}
    return data


def _home_first_sentence(post: dict, limit: int = 110) -> str:
    """'에디터 한 줄' — 본문 첫 문장을 안전하게 추출(실패 시 description/title 폴백)."""
    body = post.get("body") or ""
    for raw in body.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", "!", "|", ">", "-", "*", "```")):
            continue
        if re.match(r"^\d+\.\s", line):
            continue
        text = markdown_to_plain(line)
        if len(text) < 12:
            continue
        m = re.search(r".+?[.!?](?=\s|$)", text)
        sentence = (m.group(0) if m else text).strip()
        if len(sentence) > limit:
            sentence = sentence[:limit].rstrip() + "…"
        return sentence
    desc = (post.get("description") or "").strip()
    if desc:
        m = re.search(r".+?[.!?](?=\s|$)", desc)
        return (m.group(0) if m else desc)[:limit]
    return post.get("title", "")


def _home_cover(post: dict, media: dict | None) -> tuple[str, str, int, int]:
    """대표/썸네일 이미지 (url, alt, width, height). 커버가 없으면 기본 OG 이미지."""
    images = (media or {}).get("images") or {}
    url = (post["front"].get("cover_image") or "").strip()
    if url.startswith(media_manifest.POST_IMAGE_PREFIX):
        meta = images.get(url) or {}
        alt = (meta.get("alt") or post["title"] or "").strip() or post["title"]
        return url, alt, int(meta.get("width") or 1200), int(meta.get("height") or 630)
    return media_manifest.OG_DEFAULT, (post.get("title") or "생활콕 대표 이미지"), 1200, 630


def _home_has_cover(post: dict, media: dict | None) -> bool:
    images = (media or {}).get("images") or {}
    url = (post["front"].get("cover_image") or "").strip()
    return bool(url) and url.startswith(media_manifest.POST_IMAGE_PREFIX) and url in images


def _home_editor_bar(posts: list[dict], site: dict, today: date) -> tuple[str, str, str]:
    if not posts:
        return "오늘 업데이트", _fmt_dot_weekday(today), "새 글을 준비하고 있어요"
    latest_date = posts[0]["date"]
    d = _parse_iso_date(latest_date) or today
    todays = [p for p in posts if p["date"] == latest_date]
    parts = []
    for key in SECTION_ORDER:
        n = sum(1 for p in todays if p["section"] == key)
        if n:
            parts.append(f"{site['sections'][key]['nav']} {n}편")
    summary = (" · ".join(parts) + " 새로 정리했어요") if parts else "새 글을 준비하고 있어요"
    label = "오늘 업데이트" if d == today else "최근 업데이트"
    return label, _fmt_dot_weekday(d), summary


def _home_feature_card(pick: dict | None, site: dict, media: dict | None) -> str:
    if pick is None:
        name = esc(site["name"])
        return (
            '<article class="feature"><div class="feature-body">'
            f'<h1 class="feature-title" id="hero-title">{name} — {esc(site["tagline"])}</h1>'
            f'<p class="feature-summary">{esc(site["description"])}</p></div></article>'
        )
    url = esc(pick["url"])
    title = esc(pick["title"])
    cover, alt, w, h = _home_cover(pick, media)
    sec_title = site["sections"][pick["section"]]["title"]
    src_org = (pick["front"].get("source_org") or "").strip()
    d = _parse_iso_date(pick["date"]) or _parse_iso_date(pick["updated"])
    date_text = _fmt_dot(d) if d else esc(pick["date"])
    read_min = max(1, round(len(markdown_to_plain(pick["body"])) / 600))
    editor_line = esc(_home_first_sentence(pick))
    chip = (f'<span class="feature-chip"><b>{esc(sec_title)}</b> {esc(src_org)}</span>' if src_org
            else f'<span class="feature-chip"><b>{esc(sec_title)}</b></span>')
    src_meta = (f'<span class="bar src" aria-hidden="true"></span><span class="src">{esc(src_org)}</span>'
                if src_org else "")
    return (
        '<article class="feature">'
        f'<a class="feature-media" href="{url}" aria-label="오늘의 PICK — {title} 글 읽기">'
        f'<img src="{esc(cover)}" alt="{esc(alt)}" width="{w}" height="{h}" fetchpriority="high" decoding="async">'
        '<span class="pick-badge"><span class="star" aria-hidden="true">★</span><span class="hl">오늘의 PICK</span></span>'
        f'{chip}'
        '</a>'
        '<div class="feature-body">'
        '<p class="feature-meta">'
        f'<span>{date_text}</span><span class="bar" aria-hidden="true"></span>'
        f'<span class="cat">{esc(sec_title)}</span><span class="bar" aria-hidden="true"></span>'
        f'<span>읽는 시간 {read_min}분</span>{src_meta}'
        '</p>'
        f'<h1 class="feature-title" id="hero-title"><a href="{url}">{title}</a></h1>'
        f'<p class="feature-summary">{esc(pick["description"])}</p>'
        '<div class="feature-foot">'
        f'<a class="read-more" href="{url}">글 읽어보기 {HOME_ARROW_SVG}</a>'
        f'<p class="editor-note"><span class="mini-avatar" aria-hidden="true">콕</span>'
        f'<span><b>에디터 한 줄</b> · {editor_line}</span></p>'
        '</div>'
        '</div>'
        '</article>'
    )


def _home_today_list(items: list[dict], site: dict, media: dict | None) -> str:
    if not items:
        return '<p class="today-empty">아직 새 글이 없어요. 곧 정리해서 올릴게요.</p>'
    lis = []
    for p in items:
        cover, alt, _w, _h = _home_cover(p, media)
        d = _parse_iso_date(p["date"])
        date_text = _fmt_dot(d) if d else esc(p["date"])
        sec_title = site["sections"][p["section"]]["title"]
        lis.append(
            '<li class="today-item">'
            f'<a href="{esc(p["url"])}">'
            f'<img class="thumb" src="{esc(cover)}" alt="{esc(alt)}" width="86" height="66" loading="lazy" decoding="async">'
            '<span>'
            f'<span class="today-meta">{date_text} · <span class="series">{esc(sec_title)}</span></span>'
            f'<span class="today-title">{esc(p["title"])}</span>'
            f'<span class="today-desc">{esc(p["description"])}</span>'
            '</span>'
            '</a>'
            '</li>'
        )
    return '<ul>' + "".join(lis) + '</ul>'


def _home_tool_cards(site: dict) -> tuple[str, str, int]:
    tools = [t for t in (site.get("tools") or []) if t.get("href")]
    by_href = {t["href"]: t for t in tools}
    cards: list[str] = []
    used: set[str] = set()
    for idx, href in enumerate(HOME_TOOL_ORDER):
        t = by_href.get(href)
        if not t:
            continue
        meta = HOME_TOOL_META.get(href) or {
            "tone": HOME_TONES[idx % len(HOME_TONES)], "icon": "deposit",
            "chip": t.get("status", "무료 도구"), "name": t["name"], "desc": t["desc"],
        }
        cards.append(
            f'<a class="tool-card tone-{meta["tone"]}" href="{esc(href)}">'
            f'<span class="tool-top"><span class="tool-icon">{_home_icon(meta["icon"])}</span>'
            f'<span class="tool-chip">{esc(meta["chip"])}</span></span>'
            f'<strong class="tool-name">{esc(meta["name"])}</strong>'
            f'<span class="tool-desc">{esc(meta["desc"])}</span>{HOME_ARROW_SVG}</a>'
        )
        used.add(href)
    for t in tools:
        if len(cards) >= 8:
            break
        if t["href"] in used:
            continue
        tone = HOME_TONES[len(cards) % len(HOME_TONES)]
        cards.append(
            f'<a class="tool-card tone-{tone}" href="{esc(t["href"])}">'
            f'<span class="tool-top"><span class="tool-icon">{_home_icon("deposit")}</span>'
            f'<span class="tool-chip">{esc(t.get("status", "무료 도구"))}</span></span>'
            f'<strong class="tool-name">{esc(t["name"])}</strong>'
            f'<span class="tool-desc">{esc(t["desc"])}</span>{HOME_ARROW_SVG}</a>'
        )
        used.add(t["href"])
    rest = [t for t in tools if t["href"] not in used]
    more = ""
    if rest:
        links = " · ".join(f'<a href="{esc(t["href"])}">{esc(t["name"])}</a>' for t in rest)
        more = f'<p class="tool-rest">그 외 무료 도구: {links}</p>'
    return "".join(cards), more, len(tools)


def _upcoming_min_wage(constants: list[dict], today: date) -> dict | None:
    """data/yearly_constants.json 의 확정 최저임금 중 앞으로 시행일이 남은 가장 가까운 항목."""
    by_key = {c.get("key"): c for c in constants if isinstance(c, dict)}
    cands = []
    for c in constants:
        if not isinstance(c, dict):
            continue
        key = str(c.get("key") or "")
        if not key.startswith("minimum_wage_hourly_"):
            continue
        if c.get("confirmed") != "confirmed" or not isinstance(c.get("value"), (int, float)):
            continue
        eff = _parse_iso_date(c.get("effective_from"))
        if not eff or eff < today:
            continue
        try:
            year = int(key.rsplit("_", 1)[1])
        except ValueError:
            continue
        cands.append((eff, year, c))
    if not cands:
        return None
    cands.sort(key=lambda x: x[0])
    eff, year, h = cands[0]
    m = by_key.get(f"minimum_wage_monthly_{year}")
    monthly = (f"{int(m['value']):,}{m.get('unit', '원')}"
               if m and isinstance(m.get("value"), (int, float)) else "")
    return {
        "effective": eff, "year": year,
        "hourly": f"{int(h['value']):,}{h.get('unit', '원')}", "monthly": monthly,
        "org": h.get("source_org", ""), "source_url": h.get("source_url", ""),
    }


def _home_dday_block(site: dict, constants: list[dict], posts: list[dict], today: date,
                     root: Path | None) -> tuple[str, str]:
    cfg = load_home_ddays(root)
    try:
        window = int(cfg.get("window_days") or 75)
    except (TypeError, ValueError):
        window = 75
    valid_urls = ({p["url"] for p in posts} | {f"/{s}/" for s in SECTION_ORDER}
                  | {"/about/", "/privacy/", "/terms/", "/disclaimer/", "/contact/"}
                  | {t.get("href") for t in (site.get("tools") or []) if t.get("href")})
    rows: list[tuple[tuple[int, int], str]] = []
    months: list[int] = []
    for it in cfg.get("items") or []:
        if not isinstance(it, dict):
            continue
        href = it.get("href") or it.get("fallback_href") or "/"
        if href not in valid_urls:
            href = it.get("fallback_href") or "/"
        if href not in valid_urls:
            href = "/"
        if it.get("always"):
            badge = esc(it.get("badge", ""))
            if it.get("badge_small"):
                badge += f'<small>{esc(it["badge_small"])}</small>'
            rows.append(((1, 0),
                f'<li><a href="{esc(href)}"><span class="dday dday--blue">{badge}</span>'
                f'<span><span class="dday-title">{esc(it.get("title", ""))}</span>'
                f'<span class="dday-desc">{esc(it.get("desc", ""))}</span></span></a></li>'))
            continue
        if it.get("special") == "minimum_wage":
            mw = _upcoming_min_wage(constants, today)
            if not mw:
                continue
            days = (mw["effective"] - today).days
            if days > window:
                continue
            fmt = {"year": mw["year"], "hourly": mw["hourly"], "monthly": mw["monthly"], "org": mw["org"]}
            title = esc(str(it.get("title", "")).format(**fmt).strip())
            desc = esc(str(it.get("desc", "")).format(**fmt).strip())
            months.append(mw["effective"].month)
        else:
            try:
                m, d = int(it.get("month", 0)), int(it.get("day", 0))
                cand = date(today.year, m, d)
            except (TypeError, ValueError):
                continue
            if cand < today:
                try:
                    cand = date(today.year + 1, m, d)
                except ValueError:
                    continue
            days = (cand - today).days
            if days > window:
                continue
            title = esc(it.get("title", ""))
            desc = esc(it.get("desc", ""))
            months.append(cand.month)
        tone = "red" if days <= 1 else ("amber" if days <= 10 else "gray")
        label = "D-DAY" if days == 0 else f"D-{days}"
        rows.append(((0, days),
            f'<li><a href="{esc(href)}"><span class="dday dday--{tone}">{label}</span>'
            f'<span><span class="dday-title">{title}</span>'
            f'<span class="dday-desc">{desc}</span></span></a></li>'))
    rows.sort(key=lambda r: r[0])
    if not rows:
        return "지금 챙길 것", ('<p class="dday-empty">지금 당장 마감이 임박한 일정은 없어요. '
                            '<a href="/calendar/">생활 캘린더에서 월별 일정 보기 →</a></p>')
    ordered: list[int] = []
    for m in months:
        if m not in ordered:
            ordered.append(m)
    if len(ordered) >= 2:
        heading = f"{ordered[0]}월~{ordered[-1]}월, 놓치면 아쉬운 것들"
    elif ordered:
        heading = f"{ordered[0]}월, 놓치면 아쉬운 것들"
    else:
        heading = "늘 챙겨 두면 좋은 것들"
    return heading, '<ul class="dday-list">' + "".join(r[1] for r in rows) + '</ul>'


FORTUNE_GRADE_CLASS = {"길": "is-good", "대길": "is-good", "소길": "is-mild",
                       "주의": "is-warn", "신중": "is-warn", "흉": "is-warn"}


_ZODIAC_ANIMALS = ("쥐", "소", "호랑이", "토끼", "용", "뱀", "말", "양", "원숭이", "닭", "개", "돼지")
_FORTUNE_PAREN_RE = re.compile(r"[\(（\[][^\)）\]]*[\)）\]]")


def _fortune_clean_cell(text: str) -> str:
    """표 셀의 마크다운 강조·HTML 태그를 걷어 낸다."""
    t = re.sub(r"<[^>]+>", "", text or "")
    t = t.replace("**", "").replace("__", "").replace("`", "").replace("*", "")
    return t.strip()


def _fortune_zodiac_name(cell: str) -> str:
    """'**쥐띠(子)**'·'쥐 띠'·'쥐띠생' 같은 표기를 '쥐띠'로 정규화한다."""
    t = _fortune_clean_cell(cell)
    if not t:
        return ""
    t = _FORTUNE_PAREN_RE.sub("", t)
    t = re.sub(r"\s+", "", t).strip("·-–—:.,")
    if t.endswith("띠생"):
        t = t[:-1]
    elif t.endswith("생") and t[:-1].endswith("띠"):
        t = t[:-1]
    if t.endswith("띠"):
        return t if t[:-1] in _ZODIAC_ANIMALS else ""
    if t in _ZODIAC_ANIMALS:
        return t + "띠"
    return ""


def _fortune_col_map(cells: list[str]) -> dict[str, int] | None:
    """머리글 행이면 '띠·관계·등급·총운' 열 위치를 찾아 돌려준다."""
    cleaned = [_fortune_clean_cell(c).replace(" ", "") for c in cells]
    if not any(("등급" in c) or ("총운" in c) or ("요약" in c) for c in cleaned):
        return None
    cmap: dict[str, int] = {}
    for i, c in enumerate(cleaned):
        if "name" not in cmap and ("띠" in c or "동물" in c or "십이지" in c):
            cmap["name"] = i
        elif "grade" not in cmap and "등급" in c:
            cmap["grade"] = i
        elif "summary" not in cmap and ("총운" in c or "요약" in c or "한줄" in c or "조언" in c):
            cmap["summary"] = i
        elif "rel" not in cmap and ("관계" in c or "일진" in c):
            cmap["rel"] = i
    return cmap if "name" in cmap else None


def _parse_fortune_rows(body: str) -> list[dict]:
    """daily-fortune 글의 '| 띠 | 일진 관계 | 등급 | 총운 요약 |' 표를 12띠 목록으로 파싱.

    - 띠 이름의 **강조**·공백·괄호(한자)·'띠생' 접미사를 허용한다('**쥐띠(子)**' → '쥐띠').
    - 5열 이상 표는 머리글의 '띠·등급·총운' 열을 따르고, 머리글이 없으면 첫 4열을 쓴다.
    - 등급이 비어 있어도 행을 버리지 않는다.
    """
    rows: list[dict] = []
    seen: set[str] = set()
    col_map: dict[str, int] | None = None
    for raw in (body or "").splitlines():
        line = raw.strip().replace("｜", "|")
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 2:
            continue
        if all(not c or set(c) <= set("-: ") for c in cells):
            continue
        maybe_map = _fortune_col_map(cells)
        if maybe_map is not None and not any(_fortune_zodiac_name(c) for c in cells):
            col_map = maybe_map
            continue
        name = grade = summary = ""
        if col_map is not None and col_map.get("name", 0) < len(cells):
            idx = col_map["name"]
            name = _fortune_zodiac_name(cells[idx])
            if name:
                gi = col_map.get("grade")
                if gi is not None and gi < len(cells):
                    grade = _fortune_clean_cell(cells[gi])
                elif not grade and idx + 2 < len(cells):
                    grade = _fortune_clean_cell(cells[idx + 2])
                si = col_map.get("summary")
                if si is not None and si < len(cells):
                    summary = _fortune_clean_cell(cells[si])
                elif not summary and idx + 3 < len(cells):
                    summary = _fortune_clean_cell(cells[idx + 3])
        if not name:
            name = _fortune_zodiac_name(cells[0])
            if name:
                grade = _fortune_clean_cell(cells[2]) if len(cells) > 2 else ""
                summary = _fortune_clean_cell(cells[3]) if len(cells) > 3 else ""
            else:
                for i, c in enumerate(cells[:5]):
                    cand = _fortune_zodiac_name(c)
                    if cand:
                        name = cand
                        grade = _fortune_clean_cell(cells[i + 2]) if i + 2 < len(cells) else ""
                        summary = _fortune_clean_cell(cells[i + 3]) if i + 3 < len(cells) else ""
                        break
        if not name or name in seen:
            continue
        seen.add(name)
        rows.append({"name": name, "grade": grade, "summary": summary})
    return rows


def _home_fortune_card(posts: list[dict], today: date) -> str:
    daily = [p for p in posts if p["section"] == "fortune" and p["slug"].startswith("daily-fortune-")]
    post = next((p for p in daily if p["date"] == today.isoformat()), None) or (daily[0] if daily else None)
    link = esc(post["url"]) if post else "/fortune/daily/"
    d = (_parse_iso_date(post["date"]) if post else None) or today
    rows = _parse_fortune_rows(post["body"]) if post else []
    if len(rows) < 12:
        return (
            '<div class="fortune-card fortune-card--fallback">'
            '<div class="fortune-head"><div><span class="kicker">오늘의 띠별 한 줄 운세</span>'
            f'<h3>{d.month}월 {d.day}일 {WEEKDAYS_KO[d.weekday()]}요일</h3></div>'
            f'<a class="fortune-more" href="{link}">자세히 보기 →</a></div>'
            '<p class="fortune-fallback">오늘의 12띠 흐름을 한눈에 정리해 두었어요. '
            f'<a href="{link}">오늘의 띠별 운세 보러 가기 →</a></p></div>'
        )
    iljin = ""
    if post:
        m = re.search(r"(\d{1,2})일\s+([가-힣]{1,3}일)", post["title"])
        if m:
            iljin = m.group(2)
    head_date = f"{d.month}월 {d.day}일 {WEEKDAYS_KO[d.weekday()]}요일" + (f" · {esc(iljin)}" if iljin else "")
    items = []
    good, warn = [], []
    for r in rows:
        cls = FORTUNE_GRADE_CLASS.get(r["grade"], "")
        if cls == "is-good":
            good.append(r["name"])
        elif cls == "is-warn":
            warn.append(r["name"])
        items.append(
            f'<li class="zodiac-item{" " + cls if cls else ""}">'
            f'<span class="zodiac-top"><span class="z-name">{esc(r["name"])}</span>'
            f'<span class="z-grade">{esc(r["grade"])}</span></span>'
            f'<span class="z-line">{esc(r["summary"])}</span></li>'
        )
    note_parts = []
    if good:
        note_parts.append("길한 띠는 " + "·".join(good))
    if warn:
        note_parts.append("조심할 띠는 " + "·".join(warn))
    note = (", ".join(note_parts) + ". " if note_parts else "") + "운세는 재미와 참고용으로 봐 주세요."
    return (
        '<div class="fortune-card">'
        '<div class="fortune-head"><div><span class="kicker">오늘의 띠별 한 줄 운세</span>'
        f'<h3>{head_date}</h3></div>'
        f'<a class="fortune-more" href="{link}">자세히 보기 →</a></div>'
        '<ul class="zodiac-grid">' + "".join(items) + '</ul>'
        f'<p class="fortune-note">{esc(note)}</p>'
        '</div>'
    )


def _home_section_tiles(posts: list[dict], site: dict) -> str:
    tools = [t for t in (site.get("tools") or []) if t.get("href")]
    tiles = []
    for key in SECTION_ORDER:
        sec = site["sections"][key]
        meta = HOME_SECTION_META.get(key) or {"tone": "blue", "icon": "deposit", "desc": sec.get("desc", "")}
        if key == "tools":
            cnt_text = f"도구 {len(tools)}종"
        else:
            cnt = sum(1 for p in posts if p["section"] == key)
            cnt_text = f"글 {cnt}개" if cnt else "첫 글 준비 중"
        tiles.append(
            f'<a class="cat-tile tone-{meta["tone"]}" href="/{key}/">'
            f'<span class="cat-ico">{_home_icon(meta["icon"])}</span>'
            f'<span class="cat-name">{esc(sec["title"])}</span>'
            f'<span class="cat-count">{esc(cnt_text)}</span>'
            f'<span class="cat-desc">{esc(meta["desc"])}</span></a>'
        )
    return "".join(tiles)


def render_home(posts: list[dict], site: dict, templates: dict, constants: list[dict], ctx: dict,
                 media: dict | None = None, root: Path | None = None) -> str:
    base_url = site["base_url"].rstrip("/")
    canonical = base_url + "/"
    today = now_kst().date()
    latest_date = posts[0]["date"] if posts else ""
    today_posts = [p for p in posts if p["date"] == today.isoformat()]
    recent = [p for p in posts if p["date"] == latest_date]

    # 대표 글: 최신 글 중 커버가 있는 글(지원금·정책 우선, 없으면 최신)
    cover_pool = [p for p in recent if _home_has_cover(p, media)] or [p for p in posts if _home_has_cover(p, media)]
    pick = next((p for p in cover_pool if p["section"] == "subsidy"), cover_pool[0] if cover_pool else None)
    if pick is None and posts:
        pick = posts[0]

    # 오늘 올라온 글 4편: 대표 글 제외, 오늘 글·운세 제외 우선(부족하면 이전 글로 보충)
    cands = [p for p in posts if pick is None or p["url"] != pick["url"]]
    cands = sorted(cands, key=lambda p: (1 if p["date"] == latest_date else 0,
                                         1 if p["section"] != "fortune" else 0), reverse=True)
    today_items = cands[:4]
    fortune_today = next((p for p in recent if p["section"] == "fortune"), None)
    today_foot = ""
    if fortune_today is not None:
        today_foot = ('<p class="today-foot">오늘의 띠별 운세 1편은 아래 '
                      '<a href="#revisit">‘오늘 챙길 것’</a>에 한 줄로 정리했어요 ↓</p>')

    editor_label, editor_date, editor_summary = _home_editor_bar(posts, site, today)
    dday_heading, dday_list = _home_dday_block(site, constants, posts, today, root)
    tool_cards, tool_more, tools_count = _home_tool_cards(site)
    count_recent = len(today_posts) or len(recent)
    today_count_line = (f"오늘 올라온 글 {len(today_posts)}편" if today_posts
                        else f"최신 글 {count_recent}편")
    today_heading = "오늘 올라온 글" if today_posts else "최근 올라온 글"

    content = render_tpl(templates["index.html"], {
        "today_long": esc(_fmt_long(today)),
        "today_count_line": esc(today_count_line),
        "today_heading": esc(today_heading),
        "today_list_count": f"{len(today_items)}편",
        "feature_card": _home_feature_card(pick, site, media),
        "today_list": _home_today_list(today_items, site, media),
        "today_foot": today_foot,
        "fact_strip": confirmed_fact_strip(site, constants, posts),
        "tools_count": str(tools_count),
        "tool_cards": tool_cards,
        "tool_more_links": tool_more,
        "dday_heading": esc(dday_heading),
        "as_of": esc(_fmt_dot(today)),
        "dday_list": dday_list,
        "fortune_card": _home_fortune_card(posts, today),
        "section_cards": _home_section_tiles(posts, site),
    })
    ld = {
        "@context": "https://schema.org",
        "@type": "WebSite",
        "name": site["name"],
        "alternateName": site["name"],
        "url": base_url + "/",
        "description": site["description"],
        "inLanguage": "ko-KR",
        "publisher": {"@type": "Organization", "name": site.get("operator", site["name"]), "url": base_url + "/"},
    }
    page_ctx = dict(ctx)
    page_ctx.update({
        "title": f'{esc(site["name"])} — {esc(site["tagline"])}',
        "description": esc(site["description"]),
        "canonical": esc(canonical),
        "robots": "index,follow",
        "og_type": "website",
        "jsonld": jsonld_script(ld),
        "content": content,
        "editor_label": esc(editor_label),
        "editor_date": esc(editor_date),
        "editor_summary": esc(editor_summary),
    })
    return render_tpl(templates["base_home.html"], page_ctx)


def render_tool_page(tool: dict, site: dict, templates: dict, ctx: dict) -> str:
    base_url = site["base_url"].rstrip("/")
    canonical = base_url + tool["url"]
    content = render_tpl(templates["tool.html"], {
        "tool_title": esc(tool["title"]),
        "tool_desc": esc(tool["desc"]),
        "tool_eyebrow": esc(tool["eyebrow"]),
        "tool_section_url": esc(tool["section_url"]),
        "tool_section_title": esc(tool["section_title"]),
        "tool_fields": tool["fields"],
        "tool_submit": esc(tool["submit"]),
        "tool_reset": esc(tool["reset"]),
        "tool_result_label": esc(tool["result_label"]),
        "tool_result_sub": esc(tool["result_sub"]),
        "tool_result_extra": tool.get("result_extra", ""),
        "tool_note": esc(tool["note"]),
        "tool_extra": tool["extra"],
        "related_tools": related_tools_section(
            pick_tool_related(tool["url"], site, limit=4), heading="다른 무료 도구"
        ),
        "tool_meta": tool.get("meta", ""),
        "tool_default_result": esc(tool.get("default_result", "—")),
        "tool_default_sub": esc(tool.get("default_sub", "")),
    })
    ld = {
        "@context": "https://schema.org",
        "@type": tool.get("jsonld_type", "WebApplication"),
        "name": tool["title"],
        "description": tool["desc"],
        "url": canonical,
        "applicationCategory": "UtilityApplication",
        "operatingSystem": "All",
        "offers": {"@type": "Offer", "price": "0", "priceCurrency": "KRW"},
        "inLanguage": "ko-KR",
        "isPartOf": {"@type": "WebSite", "name": site["name"], "url": base_url + "/"},
    }
    breadcrumb = {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "홈", "item": base_url + "/"},
            {"@type": "ListItem", "position": 2, "name": tool["section_title"], "item": base_url + tool["section_url"]},
            {"@type": "ListItem", "position": 3, "name": tool["title"], "item": canonical},
        ],
    }
    page_ctx = dict(ctx)
    page_ctx.update({
        "title": f'{esc(tool["title"])} | {esc(site["name"])}',
        "description": esc(tool["desc"]),
        "canonical": esc(canonical),
        "robots": "index,follow",
        "og_type": "website",
        "jsonld": jsonld_script(ld) + "\n" + jsonld_script(breadcrumb),
        "content": content,
    })
    return render_tpl(templates["base.html"], page_ctx)


def render_404(site: dict, templates: dict, ctx: dict, posts: list[dict] | None = None) -> str:
    base_url = site["base_url"].rstrip("/")
    links = (
        '<nav class="error-links" aria-label="자주 찾는 페이지">'
        '<a class="btn btn-primary" href="/">홈으로</a>'
        '<a class="btn btn-ghost" href="/tools/">무료 도구</a>'
        '<a class="btn btn-ghost" href="/fortune/">운세·꿈해몽</a>'
        '<a class="btn btn-ghost" href="/calendar/">생활 캘린더</a>'
        '</nav>'
    )
    recent_html = ""
    if posts:
        items = "".join(
            f'<li class="post-item"><a class="post-link" href="{esc(p["url"])}">'
            f'<p class="post-item-title">{esc(p["title"])}</p>'
            f'<p class="post-item-meta">{esc(p["updated"] or p["date"])}</p></a></li>'
            for p in posts[:4]
        )
        recent_html = (
            '<section class="block error-recent" aria-labelledby="error-recent-heading">'
            '<div class="block-head"><h2 id="error-recent-heading">최신 글</h2></div>'
            f'<ul class="post-list">{items}</ul></section>'
        )
    content = templates["404.html"].replace("{{error_links}}", links).replace("{{error_recent}}", recent_html)
    page_ctx = dict(ctx)
    page_ctx.update({
        "title": f'페이지를 찾을 수 없습니다 | {esc(site["name"])}',
        "description": "요청하신 페이지를 찾을 수 없습니다.",
        "canonical": esc(base_url + "/404.html"),
        "robots": "noindex,follow",
        "og_type": "website",
        "jsonld": "",
        "content": content,
    })
    return render_tpl(templates["base.html"], page_ctx)


# ---------------------------------------------------------------------------
# 사이트맵·robots·llms.txt
# ---------------------------------------------------------------------------

def build_search_index(posts: list[dict], tool_pages_list: list[dict], site: dict, policy_pages: list[dict]) -> str:
    """사이트 내 클라이언트 검색용 경량 인덱스(/search-index.json).

    글·도구·카테고리 허브·안내 페이지의 제목/주소/설명/키워드만 담는다(본문 전문 제외¹).
    /assets/app.js가 이 파일을 필요할 때 한 번만 읽어 필터링한다.
    """
    items: list[dict] = []
    sections = site.get("sections") or {}
    for key, sec in sections.items():
        items.append({"t": sec.get("title", key), "u": f"/{key}/", "c": "카테고리",
                      "d": sec.get("desc", ""), "k": sec.get("nav", "") + " " + (sec.get("title") or "")})
    for p in posts:
        sec = sections.get(p["section"], {})
        summary = p["front"].get("summary") or []
        kws = " ".join([str(x) for x in summary]) if isinstance(summary, list) else ""
        items.append({"t": p["title"], "u": p["url"], "c": sec.get("title", p["section"]),
                      "d": p["description"], "k": kws, "v": p["updated"] or p["date"]})
    for tool in tool_pages_list:
        items.append({"t": tool["title"], "u": tool["url"], "c": "무료 도구",
                      "d": tool["desc"], "k": tool.get("eyebrow", "")})
    for pg in policy_pages:
        items.append({"t": pg["title"], "u": pg["url"], "c": "안내", "d": pg["description"], "k": ""})
    return json.dumps({"version": 1, "items": items}, ensure_ascii=False, separators=(",", ":"))


def build_sitemap(site: dict, pages: dict) -> str:
    base_url = site["base_url"].rstrip("/")
    entries = []
    for out_path, meta in sorted(pages.items(), key=lambda kv: kv[1]["url"]):
        if not meta.get("indexable"):
            continue
        loc = html.escape(base_url + meta["url"])
        lastmod = meta.get("lastmod", "")
        entries.append(
            f"  <url><loc>{loc}</loc>" + (f"<lastmod>{html.escape(lastmod)}</lastmod>" if lastmod else "") + "</url>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(entries)
        + "\n</urlset>\n"
    )


def build_robots(site: dict) -> str:
    base_url = site["base_url"].rstrip("/")
    return (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /404.html\n"
        "# AI 검색·크롤러용 사이트 요약: /llms.txt\n"
        f"Sitemap: {base_url}/sitemap.xml\n"
    )


def build_llms_txt(site: dict, posts: list[dict], constants: list[dict], pages: dict) -> str:
    base_url = site["base_url"].rstrip("/")
    lines = [
        f"# {site['name']}",
        "",
        f"> {site['description']}",
        "",
        "## 주요 섹션",
    ]
    for key in SECTION_ORDER:
        s = site["sections"][key]
        lines.append(f"- [{s['title']}]({base_url}/{key}/): {s['desc']}")
    lines += ["", "## 확정 정보(공식 출처 확인)"]
    year = int(site.get("year", 2027))
    for c in constants:
        if c.get("year") == year and c.get("confirmed") == "confirmed" and isinstance(c.get("value"), (int, float)):
            val = f"{int(c['value']):,}" if float(c["value"]).is_integer() else f"{c['value']}"
            lines.append(f"- {c['key']}: {val}{c.get('unit', '')} ({c.get('source_org', '')}, 기준일 {c.get('effective_from', '')}, 출처 {c.get('source_url', '')})")
    lines += ["", "## 운영 원칙", "- 모든 수치는 공식 기관 발표와 기준일, 출처 링크를 함께 표기합니다.",
              "- 확정되지 않은 수치는 임의로 쓰지 않고 '확인 필요'로 표시합니다.",
              "- 운세·사주·꿈해몽과 금융·세무 정보는 참고용이며 전문 자문이 아닙니다."]
    if posts:
        lines += ["", "## 최신 글"]
        for p in posts[:10]:
            lines.append(f"- [{p['title']}]({base_url}{p['url']}): {p['description']}")
    lines += ["", "## 무료 도구"]
    for out_path, meta in sorted(pages.items(), key=lambda kv: kv[1]["url"]):
        if meta.get("type") == "tool":
            lines.append(f"- [{meta['title']}]({base_url}{meta['url']})")
    lines += ["", "## 안내 페이지"]
    for out_path, meta in sorted(pages.items(), key=lambda kv: kv[1]["url"]):
        if meta.get("type") == "page":
            lines.append(f"- [{meta['title']}]({base_url}{meta['url']})")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# 빌드 본체
# ---------------------------------------------------------------------------

def write_if_changed(path: Path, text: str) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            if path.read_text(encoding="utf-8") == text:
                return False
        except (UnicodeDecodeError, OSError):
            pass
    path.write_text(text, encoding="utf-8")
    return True


def _remove_empty_parents(path: Path, stop: Path) -> None:
    parent = path.parent
    while parent != stop and stop in parent.parents:
        try:
            parent.rmdir()
        except OSError:
            break
        parent = parent.parent


def build(root: Path | str = ROOT, out_dir: Path | str | None = None, *, full: bool = False, clean: bool = False) -> dict:
    """사이트를 빌드하고 통계 dict를 돌려준다. 글 검증 실패 시 BuildError."""
    root = Path(root)
    out = Path(out_dir) if out_dir else root / "public"
    site_raw = (root / "data" / "site.json").read_text(encoding="utf-8")
    site = load_site(root)
    constants = validate_post.load_constants(root / "data" / "yearly_constants.json")
    templates = load_templates(root)
    versions = asset_versions(root)

    posts = collect_posts(root, site)
    policy_pages = collect_policy_pages(root)
    media_manifest_data = media_manifest.load_manifest(root)

    # --- 발행 전 검증 (우회 없음) ---
    errors: list[str] = []
    for p in posts:
        section = p["section"]
        for e in validate_post.validate_text(p["front"], p["body"], constants, section=section, name=p["source"], root=root):
            errors.append(f"{p['source']}: {e}")
    if errors:
        raise BuildError("발행 전 검증 실패:\n" + "\n".join("  - " + e for e in errors))

    if clean and out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)

    ghash = global_hash(site_raw, templates)
    db_path = root / "data" / "db.json"
    db = {"schema": 1, "engine_version": ENGINE_VERSION, "global_hash": "", "pages": {}}
    if not full and db_path.exists():
        try:
            loaded = load_json(db_path)
            if loaded.get("schema") == 1:
                db = loaded
        except Exception:
            pass
    prev_pages = dict(db.get("pages") or {})
    changed_global = full or db.get("global_hash") != ghash or db.get("engine_version") != ENGINE_VERSION

    descriptors: list[dict] = []

    def add(out_rel: str, url: str, ptype: str, indexable: bool, lastmod: str, title: str, fingerprint: str, render_fn):
        descriptors.append({
            "out": out_rel, "url": url, "type": ptype, "indexable": indexable,
            "lastmod": lastmod, "title": title,
            "fingerprint": md5(fingerprint + "|" + ghash),
            "render": render_fn,
        })

    home_ctx_active = base_ctx(site, templates, "home")
    latest_post_date = posts[0]["updated"] if posts else site.get("launch_date", "")

    cover_fp = json.dumps({u: (media_manifest_data.get("images", {}).get(u) or {}).get("alt", "")
                           for u in [p["front"].get("cover_image", "") for p in posts[:8]]}, ensure_ascii=False, sort_keys=True)
    add("index.html", "/", "index", True, latest_post_date, site["name"],
        "index|" + stable_post_meta(posts) + "|" + json.dumps([c for c in constants if c.get("confirmed") == "confirmed"], ensure_ascii=False, sort_keys=True)
        + "|today=" + now_kst().date().isoformat() + "|" + cover_fp,
        lambda: render_home(posts, site, templates, constants, home_ctx_active, media_manifest_data, root))

    for key in SECTION_ORDER:
        sec_posts = [p for p in posts if p["section"] == key]
        sec = site["sections"][key]
        sec_ctx = base_ctx(site, templates, key)
        lm = max([p["updated"] for p in sec_posts], default=site.get("launch_date", ""))
        fp = "hub|" + key + "|" + stable_post_meta(sec_posts) + "|" + json.dumps(site.get("tools") if key == "tools" else None, ensure_ascii=False, sort_keys=True)
        add(f"{key}/index.html", f"/{key}/", "hub", bool(sec_posts), lm, sec["title"], fp,
            (lambda k=key, sp=sec_posts, c=sec_ctx: render_hub(k, sp, site, templates, c)))

    for p in posts:
        related = [r for r in posts if r["section"] == p["section"] and r["url"] != p["url"]][:4]
        ctx = base_ctx(site, templates, p["section"])
        fp = "article|" + p["raw"] + "|" + stable_post_meta(related) + "|" + json.dumps(
            media_manifest_data.get("images", {}).get(p["front"].get("cover_image", ""), {}), ensure_ascii=False, sort_keys=True)
        add(p["out"], p["url"], "article", True, p["updated"], p["title"], fp,
            (lambda pp=p, rr=related, c=ctx: render_article(pp, site, templates, c, rr, media_manifest_data)))

    for pg in policy_pages:
        ctx = base_ctx(site, templates, None)
        add(pg["out"], pg["url"], "page", True, pg["updated"], pg["title"], "page|" + pg["raw"],
            (lambda ppg=pg, c=ctx: render_policy_page(ppg, site, templates, c)))

    for tool in tool_pages.get_tool_pages():
        ctx = base_ctx(site, templates, "fortune" if tool["slug"].startswith("fortune/") else "tools")
        fp = "tool|" + tool["slug"] + "|" + tool["desc"] + "|" + tool["fields"] + "|" + tool["extra"]
        add(tool["slug"] + "/index.html", tool["url"], "tool", True, tool.get("lastmod", site.get("launch_date", "")),
            tool["title"], fp, (lambda tt=tool, c=ctx: render_tool_page(tt, site, templates, c)))

    ctx404 = base_ctx(site, templates, None)
    add("404.html", "/404.html", "404", False, site.get("launch_date", ""), "페이지를 찾을 수 없습니다",
        "404|" + stable_post_meta(posts[:4]), lambda: render_404(site, templates, ctx404, posts))

    built = 0
    skipped = 0
    new_pages: dict[str, dict] = {}
    for d in descriptors:
        target = out / d["out"]
        prev = prev_pages.get(d["out"])
        if (not changed_global) and prev and prev.get("fingerprint") == d["fingerprint"] and target.exists():
            skipped += 1
        else:
            html_text = apply_asset_versions(d["render"](), versions)
            write_if_changed(target, html_text)
            built += 1
        new_pages[d["out"]] = {
            "url": d["url"], "type": d["type"], "indexable": d["indexable"],
            "lastmod": d["lastmod"], "title": d["title"], "fingerprint": d["fingerprint"],
        }

    # 삭제된 글·페이지 정리
    removed = 0
    for old_out in list(prev_pages.keys()):
        if old_out not in new_pages:
            old_file = out / old_out
            if old_file.exists():
                old_file.unlink()
                _remove_empty_parents(old_file, out)
            removed += 1

    # 정적 파일: 자산 복사
    assets_src = root / "assets"
    static_written = 0
    if assets_src.is_dir():
        for f in sorted(assets_src.rglob("*")):
            if f.is_file():
                rel = f.relative_to(assets_src)
                target = out / "assets" / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                if (not target.exists()) or target.read_bytes() != f.read_bytes():
                    target.write_bytes(f.read_bytes())
                    static_written += 1

    # 사주·일진 기준표(정적 데이터) 복사
    saju_table = root / "data" / "saju_table.json"
    if saju_table.is_file():
        target = out / "data" / "saju_table.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        if (not target.exists()) or target.read_bytes() != saju_table.read_bytes():
            target.write_bytes(saju_table.read_bytes())
            static_written += 1

    # robots / sitemap / llms / ads.txt
    static_texts = {
        "_headers": build_headers(),
        "robots.txt": build_robots(site),
        "sitemap.xml": build_sitemap(site, new_pages),
        "llms.txt": build_llms_txt(site, posts, constants, new_pages),
        "search-index.json": build_search_index(posts, tool_pages.get_tool_pages(), site, policy_pages),
    }
    client_raw = (site.get("adsense_client") or "").strip()
    if client_raw.startswith("ca-pub-"):
        pub_id = client_raw.replace("ca-", "", 1)
        static_texts["ads.txt"] = f"google.com, {pub_id}, DIRECT, f08c47fec0942fa0\n"
    for name, text in static_texts.items():
        if write_if_changed(out / name, text):
            static_written += 1

    # IndexNow 소유권 확인 파일: 사이트 루트 `/{key}.txt` (내용은 키 한 줄)
    in_key = indexnow_key_text(root)
    if in_key and write_if_changed(out / f"{in_key}.txt", in_key + "\n"):
        static_written += 1

    # db.json 저장
    new_db = {
        "schema": 1,
        "engine_version": ENGINE_VERSION,
        "global_hash": ghash,
        "updated_at": now_kst().isoformat(timespec="seconds"),
        "pages": dict(sorted(new_pages.items())),
    }
    db_text = json.dumps(new_db, ensure_ascii=False, indent=2, sort_keys=False) + "\n"
    if not db_path.exists() or db_path.read_text(encoding="utf-8") != db_text:
        db_path.write_text(db_text, encoding="utf-8")

    return {
        "total_pages": len(descriptors),
        "built": built,
        "skipped": skipped,
        "removed": removed,
        "static_written": static_written,
        "out": str(out),
        "global_changed": changed_global,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="생활콕 정적 사이트 빌더 (증분 빌드)")
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--out", default=None)
    ap.add_argument("--full", action="store_true", help="전체 재생성")
    ap.add_argument("--clean", action="store_true", help="출력 폴더를 비우고 전체 빌드")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    try:
        stats = build(args.root, args.out, full=args.full, clean=args.clean)
    except BuildError as e:
        print(f"[build] 실패 — {e}", file=sys.stderr)
        return 1
    if not args.quiet:
        print(
            f"[build] 완료: 전체 {stats['total_pages']}페이지 · 생성 {stats['built']} · "
            f"증분 스킵 {stats['skipped']} · 삭제 {stats['removed']} · 정적파일 갱신 {stats['static_written']} "
            f"→ {stats['out']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
