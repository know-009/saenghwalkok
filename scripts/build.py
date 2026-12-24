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
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from markdown_lite import parse_front_matter, render_markdown  # noqa: E402
import validate_post  # noqa: E402
import tool_pages  # noqa: E402
from media import manifest as media_manifest  # noqa: E402

ENGINE_VERSION = "m2-3"
KST = timezone(timedelta(hours=9))
SECTION_ORDER = ["calendar", "subsidy", "trend", "schedule", "fortune", "tools"]
POLICY_ORDER = ["about", "privacy", "terms", "disclaimer", "contact"]
TEMPLATE_FILES = ["base.html", "index.html", "hub.html", "article.html", "page.html", "tool.html", "404.html"]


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


def load_templates(root: Path) -> dict[str, str]:
    tpls = {}
    for name in TEMPLATE_FILES:
        tpls[name] = (root / "templates" / name).read_text(encoding="utf-8")
    return tpls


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
    items = [f'<a class="nav-pill{" active" if active == "home" else ""}" href="/">홈</a>']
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
    for href in order:
        t = by_href.get(href)
        if not t:
            continue
        cards.append(
            f'<a class="card" href="{esc(href)}">'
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
        "body_html": body_html,
        "source_box": source_box,
        "faq_box": faq_box,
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
    if section == "tools":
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
        parts.append(f'<section class="block"><div class="block-head"><h2>도구 가이드</h2></div>{post_list_html(posts, site)}</section>')
    elif section == "fortune":
        cards = []
        for t in tool_pages.FORTUNE_TOOL_CARDS:
            cards.append(
                f'<a class="card" href="{esc(t["href"])}">'
                f'<span class="badge">{esc(t["badge"])}</span>'
                f'<span class="card-title">{esc(t["title"])}</span>'
                f'<span class="card-desc">{esc(t["desc"])}</span></a>'
            )
        parts.append(f'<section class="block" aria-labelledby="fortune-tools-heading"><div class="block-head"><h2 id="fortune-tools-heading">운세·꿈해몽 도구</h2></div><div class="card-grid section-grid">{"".join(cards)}</div></section>')
        if posts:
            parts.append(f'<section class="block" aria-labelledby="fortune-posts-heading"><div class="block-head"><h2 id="fortune-posts-heading">운세·꿈해몽 글</h2></div>{post_list_html(posts, site)}</section>')
        else:
            parts.append(post_list_html(posts, site))
    else:
        parts.append(post_list_html(posts, site))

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
    page_ctx = dict(ctx)
    page_ctx.update({
        "title": f'{esc(sec["title"])} | {esc(site["name"])}',
        "description": esc(sec["desc"]),
        "canonical": esc(canonical),
        "robots": "index,follow" if indexable else "noindex,follow",
        "og_type": "website",
        "jsonld": jsonld_script(ld),
        "content": content,
    })
    return render_tpl(templates["base.html"], page_ctx)


def render_home(posts: list[dict], site: dict, templates: dict, constants: list[dict], ctx: dict) -> str:
    base_url = site["base_url"].rstrip("/")
    canonical = base_url + "/"
    latest = post_list_html(posts, site, limit=5)

    tool_cards = []
    for t in site.get("tools") or []:
        status = t.get("status", "준비 중")
        badge_cls = "badge badge-wait" if not t.get("href") else "badge"
        href = t.get("href") or f'/tools/#tool-{t["slug"]}'
        tool_cards.append(
            f'<a class="card" href="{esc(href)}">'
            f'<span class="{badge_cls}">{esc(status)}</span>'
            f'<span class="card-title">{esc(t["name"])}</span>'
            f'<span class="card-desc">{esc(t["desc"])}</span></a>'
        )

    section_cards = []
    for key in SECTION_ORDER:
        s = site["sections"][key]
        cnt = sum(1 for p in posts if p["section"] == key)
        cnt_text = f"글 {cnt}개" if cnt else "첫 글 준비 중"
        section_cards.append(
            f'<a class="card" href="/{key}/">'
            f'<span class="badge">{esc(cnt_text)}</span>'
            f'<span class="card-title">{esc(s["title"])}</span>'
            f'<span class="card-desc">{esc(s["desc"])}</span></a>'
        )

    content = render_tpl(templates["index.html"], {
        "site_name": esc(site["name"]),
        "tagline": esc(site["tagline"]),
        "year": esc(site.get("year", "")),
        "site_lead": esc(site["description"]),
        "fact_strip": confirmed_fact_strip(site, constants, posts),
        "quick_cards": quick_tool_cards(site),
        "tool_cards": "".join(tool_cards),
        "latest_posts": latest,
        "section_cards": "".join(section_cards),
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
    })
    return render_tpl(templates["base.html"], page_ctx)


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


def render_404(site: dict, templates: dict, ctx: dict) -> str:
    base_url = site["base_url"].rstrip("/")
    content = templates["404.html"]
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

    add("index.html", "/", "index", True, latest_post_date, site["name"],
        "index|" + stable_post_meta(posts) + "|" + json.dumps([c for c in constants if c.get("confirmed") == "confirmed"], ensure_ascii=False, sort_keys=True),
        lambda: render_home(posts, site, templates, constants, home_ctx_active))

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
        "404", lambda: render_404(site, templates, ctx404))

    built = 0
    skipped = 0
    new_pages: dict[str, dict] = {}
    for d in descriptors:
        target = out / d["out"]
        prev = prev_pages.get(d["out"])
        if (not changed_global) and prev and prev.get("fingerprint") == d["fingerprint"] and target.exists():
            skipped += 1
        else:
            html_text = d["render"]()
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
        "robots.txt": build_robots(site),
        "sitemap.xml": build_sitemap(site, new_pages),
        "llms.txt": build_llms_txt(site, posts, constants, new_pages),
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
