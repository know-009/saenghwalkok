#!/usr/bin/env python3
"""쇼츠 소재 글 선택·로딩 — 당일 발행 리포트에서 최대 1~2편을 고르고 글 내용·이미지·표를 읽는다."""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from . import config
    from . import state as shorts_state
except ImportError:  # 스크립트로 직접 실행할 때
    import config  # type: ignore[no-redef]
    import state as shorts_state  # type: ignore[no-redef]

from markdown_lite import parse_front_matter  # noqa: E402

KST = timezone(timedelta(hours=config.KST_TZ_OFFSET_HOURS))

IMAGE_KEYS = ("cover", "photo-1", "photo-2")
_IMG_LINE_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"([^\"]*)\")?\)")
_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)]+)\)")


def today_kst(now: datetime | None = None) -> str:
    return (now or datetime.now(KST)).astimezone(KST).strftime("%Y-%m-%d")


def quota_day_kst(now: datetime | None = None) -> str:
    """무료 한도 창(17:00 KST 리셋) 라벨 — 17:00 이전이면 전날 날짜.

    Gemini TTS·YouTube Data API 무료 한도는 태평양 자정(= 17:00 KST, 겨울 PST)에 리셋된다.
    17:00 이전에 잡은 429·소진 표시는 다음 날 17:00 까지 같은 창이므로, 호출 수를 달력 날짜가 아니라
    이 '한도 창' 라벨로 세야 17:30 KST 오라클 재시도가 새 한도를 제대로 쓴다.
    """
    n = (now or datetime.now(KST)).astimezone(KST)
    return (n - timedelta(hours=config.TTS_QUOTA_RESET_HOUR_KST)).strftime("%Y-%m-%d")


def pending_dates(end: str | None = None, days: int = 2, since: str | None = None) -> list[str]:
    """미처리 글을 훑을 날짜 목록 — 최신 날짜부터 내려간다(오늘 → 어제 → …).

    days=1 이면 end 하루만, days=7 이면 end 부터 7일 전까지. 쇼츠 시작일(SHORTS_BACKLOG_SINCE)보다
    앞선 날짜는 제외한다(채널 개설 전 글은 쇼츠로 만들지 않는다).
    """
    last = datetime.strptime(end or today_kst(), "%Y-%m-%d").date()
    floor = datetime.strptime(since or config.SHORTS_BACKLOG_SINCE, "%Y-%m-%d").date()
    first = max(last - timedelta(days=max(0, int(days) - 1)), floor)
    out: list[str] = []
    d = last
    while d >= first:
        out.append(d.strftime("%Y-%m-%d"))
        d -= timedelta(days=1)
    return out


def load_report(root: Path, date: str) -> dict | None:
    p = Path(root) / "data" / "daily_reports" / f"{date}.json"
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _published_articles(report: dict | None) -> list[dict]:
    if not report:
        return []
    out = []
    for a in report.get("articles") or []:
        if a.get("ok") and a.get("status") == "published" and a.get("slug") and a.get("section"):
            out.append(a)
    return out


def content_posts_by_date(root: Path, date: str) -> list[dict]:
    """content/ 글 front matter 의 date 가 date 인 글을 모두 찾는다(하루 여러 번 발행해 리포트가 덮여도 놓치지 않게)."""
    out: list[dict] = []
    cdir = Path(root) / "content"
    if not cdir.is_dir():
        return out
    for sec_dir in sorted(cdir.iterdir()):
        if not sec_dir.is_dir() or sec_dir.name.startswith("_"):
            continue
        for md in sorted(sec_dir.glob("*.md")):
            try:
                front, _ = parse_front_matter(md.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            if str(front.get("date") or "") != date:
                continue
            if str(front.get("draft") or "").lower() in ("true", "1", "yes"):
                continue
            out.append({"section": sec_dir.name, "slug": md.stem, "title": str(front.get("title") or ""),
                        "topic_key": ""})
    return out


def select_posts(root: Path, date: str, count: int, state: dict, *, force: bool = False,
                 retry: bool = False, slug: str | None = None, slugs: list[str] | None = None) -> list[dict]:
    """당일 발행 글(발행 리포트 + content/ date 스캔) 중 아직 쇼츠로 안 만든 글을 섹션 선호 순으로 최대 count 편 고른다."""
    report = load_report(root, date)
    articles = _published_articles(report)
    wanted = set(slugs or []) | ({slug} if slug else set())
    seen: set[tuple[str, str]] = set()
    plans = []
    candidates: list[dict] = []
    for a in articles:
        candidates.append({"section": str(a["section"]), "slug": str(a["slug"]), "title": a.get("title") or "",
                           "topic_key": a.get("topic_key") or ""})
    for c in content_posts_by_date(root, date):
        candidates.append(c)
    for c in candidates:
        sec, sl = c["section"], c["slug"]
        if (sec, sl) in seen:
            continue
        seen.add((sec, sl))
        if wanted and sl not in wanted:
            continue
        if not force:
            if shorts_state.is_uploaded(state, date, sl):
                continue
            # 실패 기록은 원칙상 자동 재시도하지 않는다(연속 재작업 금지 — 사용자 피드백 뒤 수동 --retry).
            # 예외는 무료 한도(quota) 소진뿐 — 그 한도 창을 다 쓴 것일 뿐이라 17:00 KST 리셋 뒤 새 창에서 한 번 더 시도한다.
            if (not retry and shorts_state.is_failed(state, date, sl)
                    and not shorts_state.is_quota_failure(state, date, sl)):
                continue
        md = root / "content" / sec / f"{sl}.md"
        if not md.is_file():
            continue
        if not (root / "assets" / "images" / "posts" / sl / "cover.jpg").is_file():
            continue
        plans.append({
            "date": date, "section": sec, "slug": sl,
            "title": c.get("title") or "", "topic_key": c.get("topic_key") or "",
            "priority": config.SECTION_PRIORITY.get(sec, 5),
            "order": len(plans),
        })
    plans.sort(key=lambda p: (p["priority"], p["order"]))
    if wanted:
        # 명시한 슬러그는 요청한 순서를 존중한다
        rank = {s: i for i, s in enumerate(slugs or ([slug] if slug else []))}
        plans.sort(key=lambda p: rank.get(p["slug"], 999))
    return plans[: max(0, int(count))]


def collect_pending(root: Path, dates: list[str], count: int, state: dict, *, force: bool = False,
                    retry: bool = False, slug: str | None = None, slugs: list[str] | None = None) -> list[dict]:
    """날짜 목록(최신순)을 훑어 아직 쇼츠로 안 만든 글을 최대 count 편 고른다.

    오늘(최신 날짜) 글을 섹션 우선순위대로 먼저 고르고, 남는 칸으로 어제·그제의 밀린 글을 채운다.
    """
    plans: list[dict] = []
    remaining = max(0, int(count))
    for d in dates:
        if remaining <= 0:
            break
        got = select_posts(root, d, remaining, state, force=force, retry=retry, slug=slug, slugs=slugs)
        plans.extend(got)
        remaining -= len(got)
    return plans


def _parse_tables(body: str) -> list[dict]:
    tables: list[dict] = []
    lines = body.split("\n")
    i = 0
    while i < len(lines):
        ln = lines[i].strip()
        if ln.startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|[\s:|-]+\|\s*$", lines[i + 1]):
            header = [c.strip() for c in ln.strip("|").split("|")]
            rows = []
            j = i + 2
            while j < len(lines) and lines[j].strip().startswith("|"):
                rows.append([c.strip() for c in lines[j].strip().strip("|").split("|")])
                j += 1
            tables.append({"headers": header, "rows": rows})
            i = j
            continue
        i += 1
    return tables


def _plain_body(body: str) -> str:
    out = []
    for line in body.split("\n"):
        s = line.rstrip()
        if _IMG_LINE_RE.search(s):
            continue
        s = _LINK_RE.sub(r"\1", s)
        s = re.sub(r"^#{1,6}\s*", "", s)
        s = s.replace("**", "").replace("`", "")
        out.append(s)
    text = "\n".join(out)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text


def _diagram_meta(svg_path: Path) -> dict:
    """도표 SVG 의 제목·설명·표 여부(헤더 rect #1d4ed8)를 읽는다."""
    info = {"title": "", "desc": "", "is_table": False, "viewbox_w": 400.0, "viewbox_h": 0.0}
    try:
        import xml.etree.ElementTree as ET
        root = ET.parse(svg_path).getroot()
    except Exception:  # noqa: BLE001
        return info
    vb = (root.attrib.get("viewBox") or "").replace(",", " ").split()
    if len(vb) == 4:
        try:
            info["viewbox_w"], info["viewbox_h"] = float(vb[2]), float(vb[3])
        except ValueError:
            pass
    ns = "{http://www.w3.org/2000/svg}"
    for el in root:
        tag = el.tag.replace(ns, "")
        if tag == "title":
            info["title"] = "".join(el.itertext()).strip()
        elif tag == "desc":
            info["desc"] = "".join(el.itertext()).strip()
        elif tag == "rect" and (el.attrib.get("fill") or "").lower() == "#1d4ed8":
            info["is_table"] = True
    return info


def load_post(root: Path, section: str, slug: str) -> dict:
    root = Path(root)
    md = root / "content" / section / f"{slug}.md"
    front, body = parse_front_matter(md.read_text(encoding="utf-8"))
    img_dir = root / "assets" / "images" / "posts" / slug

    image_notes: dict[str, str] = {}
    for m in _IMG_LINE_RE.finditer(body):
        alt, src, _cap = m.group(1).strip(), m.group(2), m.group(3) or ""
        name = Path(src).name
        if name == "cover.jpg":
            key = "cover"
        elif name.startswith("photo-") and name.endswith(".jpg"):
            key = name[:-4]
        elif name.startswith("diagram-1"):
            key = "diagram"
        else:
            continue
        image_notes[key] = alt or _cap

    images: dict[str, str | None] = {}
    for k in IMAGE_KEYS:
        p = img_dir / f"{k}.jpg"
        images[k] = str(p) if p.is_file() else None
    diagram = img_dir / "diagram-1.svg"
    images["diagram"] = str(diagram) if diagram.is_file() else None
    dmeta = _diagram_meta(diagram) if diagram.is_file() else {"title": "", "desc": "", "is_table": False}
    if dmeta.get("title"):
        image_notes["diagram"] = dmeta["title"]

    # 대표 이미지 alt 등은 매니페스트에서 보완한다(쇼츠 대본 작성 참고용)
    try:
        manifest = json.loads((root / "assets" / "images" / "posts" / "manifest.json").read_text(encoding="utf-8"))
        mp = (manifest.get("posts") or {}).get(slug) or {}
        if mp.get("cover_alt"):
            image_notes.setdefault("cover", str(mp["cover_alt"]))
        for i, alt in enumerate(mp.get("photo_alts") or []):
            if alt and f"photo-{i + 1}" not in image_notes:
                image_notes[f"photo-{i + 1}"] = str(alt)
        if mp.get("diagram_alt") and "diagram" not in image_notes:
            image_notes["diagram"] = str(mp["diagram_alt"])
    except Exception:  # noqa: BLE001
        pass

    summary = front.get("summary") or []
    if isinstance(summary, str):
        summary = [summary]
    return {
        "slug": slug,
        "section": section,
        "title": str(front.get("title") or ""),
        "description": str(front.get("description") or ""),
        "summary": [str(s) for s in summary],
        "date": str(front.get("date") or ""),
        "url": f"{config.SITE_URL}/{section}/{slug}/",
        "body_text": _plain_body(body),
        "tables": _parse_tables(body),
        "images": images,
        "image_notes": image_notes,
        "diagram_is_table": bool(dmeta.get("is_table")),
        "diagram_viewbox": (dmeta.get("viewbox_w") or 400.0, dmeta.get("viewbox_h") or 0.0),
    }


def available_image_keys(post: dict) -> list[str]:
    keys = [k for k in IMAGE_KEYS if post["images"].get(k)]
    if post["images"].get("diagram"):
        keys.append("diagram")
    return keys
