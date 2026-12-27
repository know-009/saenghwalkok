#!/usr/bin/env python3
"""생활콕 경량 마크다운 렌더러 (외부 라이브러리 0, 순수 Python).

지원 범위: front matter(key: value), 제목(##/###/####), 문단, 순서/비순서 목록,
인용(>), 표(|), 구분선(---), 코드 펜스(```), 인라인(**굵게**, *기울임*, `코드`, [링크](url)).
원문 HTML 태그는 이스케이프하고, 링크는 http(s)·mailto·사이트 내 상대경로만 허용한다.
"""
from __future__ import annotations

import html
import re

_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_TABLE_SEP_RE = re.compile(r"^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?$")
_UL_RE = re.compile(r"^-\s+(.*)$")
_OL_RE = re.compile(r"^\d+\.\s+(.*)$")
_HEADING_RE = re.compile(r"^(#{2,4})\s+(.*)$")
_LIST_ITEM_RE = re.compile(r"^\s*-\s+(.*)$")
_CLOSE_COMMENT_RE = re.compile(r"^\s*<!--.*-->\s*$")
# 블록 이미지: `![대체 텍스트](/assets/images/posts/slug/diagram-1.svg "캡션")`
_IMAGE_LINE_RE = re.compile(r'^!\[([^\]]*)\]\((\S+?)(?:\s+"([^"]*)")?\)\s*$')


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        inner = value[1:-1]
        if value[0] == '"':
            inner = inner.replace('\\"', '"').replace("\\\\", "\\")
        return inner
    return value


def parse_front_matter(text: str) -> tuple[dict, str]:
    """'---'로 둘러싸인 간단한 key: value front matter를 분리한다.

    - 스칼라: `key: value`
    - 목록(들여쓰기 `- 항목`): `summary:` 아래 3줄 목록 → list[str]
    """
    text = text.replace("\r\n", "\n").lstrip("\ufeff")
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---", 4)
    if end == -1:
        return {}, text
    raw = text[4:end]
    body = text[end + 4:]
    if body.startswith("\n"):
        body = body[1:]
    front: dict = {}
    lines = raw.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip() or line.lstrip().startswith("#") or ":" not in line:
            i += 1
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        if value == "":
            items: list[str] = []
            j = i + 1
            while j < len(lines):
                candidate = lines[j]
                if not candidate.strip():
                    j += 1
                    continue
                m = _LIST_ITEM_RE.match(candidate)
                if m:
                    items.append(_unquote(m.group(1)))
                    j += 1
                else:
                    break
            if items:
                front[key] = items
                i = j
                continue
        front[key] = _unquote(value)
        i += 1
    return front, body


def _inline(text: str) -> str:
    escaped = html.escape(text, quote=False)
    links: list[str] = []

    def _link(m: re.Match) -> str:
        label, url = m.group(1), m.group(2).replace("&amp;", "&")
        if url.startswith(("http://", "https://")):
            attrs = ' target="_blank" rel="noopener noreferrer nofollow"'
        elif url.startswith("mailto:") or (url.startswith("/") and not url.startswith("//")):
            attrs = ""
        else:
            return m.group(0)
        links.append(f'<a href="{html.escape(url, quote=True)}"{attrs}>{label}</a>')
        return f"\x00{len(links) - 1}\x00"

    out = _LINK_RE.sub(_link, escaped)
    out = re.sub(r"`([^`]+)`", r"<code>\1</code>", out)
    out = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", out)
    out = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", out)
    out = re.sub(r"\x00(\d+)\x00", lambda m: links[int(m.group(1))], out)
    return out


def _split_row(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


# 4열 이상 표는 모바일(≤719px)에서 카드형으로 전환하고, 2~3열은 가로 스크롤 표를 유지한다.
CARD_TABLE_MIN_COLS = 4


def _plain_text(text: str) -> str:
    """표 헤더 셀의 인라인 마크다운 기호를 걷어내 data-label용 평문으로 만든다."""
    s = _LINK_RE.sub(r"\1", text)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    s = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"\1", s)
    return re.sub(r"\s+", " ", s).strip()


# 숫자 셀 자동 판별(통화·%·건수·기간 단위 포함). 자동 정렬은 짧은 값=가운데, 숫자 열=오른쪽에 쓴다.
_NUM_CELL_RE = re.compile(
    r"^[+\-±]?(?:\d[\d,]*(?:\.\d+)?\s*(?:만|천|억|조)?\s*)+"
    r"(?:원|%|개|명|건|일|년|개월|회|점|배|위|시간|분|초|호|차|개소|곳|℃|도)?$"
)
_SHORT_CELL_MAX = 10  # 이 길이 이하의 짧은 값 열은 가운데 정렬


def _is_numeric_cell(text: str) -> bool:
    s = _plain_text(text).strip()
    return bool(s) and bool(_NUM_CELL_RE.match(s))


def _auto_aligns(header: list[str], aligns: list[str], rows: list[list[str]]) -> list[str]:
    """명시적이지 않은 왼쪽 정렬 열을 내용에 맞춰 다듬는다(표 정렬 통일 규칙).

    - 첫 열(행 제목)과 긴 문장 열은 왼쪽 그대로.
    - 모든 값이 짧은 글자(≤10자)인 열은 가운데.
    - 모든 값이 숫자(단위 포함)인 열은 오른쪽(num).
    - 마크다운에 `:---:`(가운데)·`---:`(오른쪽)를 명시하면 그 정렬을 그대로 따른다.
    """
    out: list[str] = []
    for ci, a in enumerate(aligns):
        if a != "left" or ci == 0:
            out.append(a)
            continue
        vals = [_plain_text(r[ci]).strip() for r in rows if ci < len(r) and _plain_text(r[ci]).strip()]
        if not vals:
            out.append(a)
        elif all(_is_numeric_cell(v) for v in vals):
            out.append("right")
        elif all(len(v) <= _SHORT_CELL_MAX for v in vals):
            out.append("center")
        else:
            out.append("left")
    return out


def _render_table(header: list[str], aligns: list[str], rows: list[list[str]]) -> str:
    aligns = _auto_aligns(header, aligns, rows)

    def cls(a: str) -> str:
        return ' class="num"' if a == "right" else (' class="center"' if a == "center" else "")

    cols = len(header)
    is_card = cols >= CARD_TABLE_MIN_COLS
    labels = [html.escape(_plain_text(c), quote=True) for c in header]

    head = "".join(f"<th{cls(a)}>{_inline(c)}</th>" for c, a in zip(header, aligns))
    body_rows = []
    for row in rows:
        cells = "".join(
            f'<td{cls(a)} data-label="{labels[i]}"><span class="cell-value">{_inline(c)}</span></td>'
            for i, (c, a) in enumerate(zip(row + [""] * (cols - len(row)), aligns))
        )
        body_rows.append(f"<tr>{cells}</tr>")
    wrap_cls = "table-wrap table-wrap--cards" if is_card else "table-wrap"
    table_cls = "table--cards" if is_card else "table--scroll"
    return (
        f'<div class="{wrap_cls}"><table class="{table_cls}" data-cols="{cols}"><thead><tr>'
        + head
        + "</tr></thead><tbody>"
        + "".join(body_rows)
        + "</tbody></table></div>"
    )


def _figure_html(alt: str, src: str, caption: str, media: dict | None) -> str:
    """이미지 지시줄을 반응형 <figure>로 렌더링한다(로컬 /assets/ 경로만 허용)."""
    meta = (media or {}).get(src) or {}
    alt_text = (alt or meta.get("alt") or "").strip()
    cap_text = (caption or meta.get("caption") or "").strip()
    w, h = meta.get("width"), meta.get("height")
    attrs = [f'src="{html.escape(src, quote=True)}"', f'alt="{html.escape(alt_text, quote=True)}"',
             'class="post-figure__img"', 'loading="lazy"', 'decoding="async"']
    if w and h:
        attrs += [f'width="{int(w)}"', f'height="{int(h)}"', f'style="aspect-ratio: {int(w)} / {int(h)};"']
    img = "<img " + " ".join(attrs) + ">"
    credit = ""
    if meta.get("credit"):
        ctext = html.escape(meta["credit"], quote=False)
        if meta.get("credit_url"):
            ctext = (f'<a href="{html.escape(meta["credit_url"], quote=True)}" target="_blank" '
                     f'rel="noopener noreferrer nofollow">{ctext}</a>')
        credit = f' <span class="figure-credit">{ctext}</span>'
    if cap_text or credit:
        inner = html.escape(cap_text, quote=False) + credit
        return f'<figure class="post-figure">{img}<figcaption>{inner.strip()}</figcaption></figure>'
    return f'<figure class="post-figure">{img}</figure>'


def _is_block_start(line: str) -> bool:
    return bool(
        _CLOSE_COMMENT_RE.match(line)
        or _HEADING_RE.match(line)
        or line.strip() == "---"
        or line.startswith(">")
        or line.startswith("```")
        or _UL_RE.match(line)
        or _OL_RE.match(line)
        or line.lstrip().startswith("|")
        or _IMAGE_LINE_RE.match(line.strip())
    )


def render_markdown(text: str, media: dict | None = None) -> str:
    lines = text.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]

        if not line.strip():
            i += 1
            continue

        # 한 줄 HTML 주석(예: <!-- tone-exempt:start -->)은 화면에 출력하지 않는다.
        if _CLOSE_COMMENT_RE.match(line):
            i += 1
            continue

        # 이미지 지시줄 → <figure> (로컬 /assets/ 이미지 경로만 허용)
        img_m = _IMAGE_LINE_RE.match(line.strip())
        if img_m:
            src = img_m.group(2)
            if src.startswith("/") and not src.startswith("//"):
                out.append(_figure_html(img_m.group(1), src, img_m.group(3) or "", media))
                i += 1
                continue

        # 코드 펜스
        if line.startswith("```"):
            lang = line[3:].strip()
            buf = []
            i += 1
            while i < n and not lines[i].startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1  # 닫는 펜스
            code = html.escape("\n".join(buf))
            cls = f' class="lang-{html.escape(lang, quote=True)}"' if lang else ""
            out.append(f"<pre><code{cls}>{code}</code></pre>")
            continue

        # 제목
        m = _HEADING_RE.match(line)
        if m:
            level = len(m.group(1))
            out.append(f"<h{level}>{_inline(m.group(2).strip())}</h{level}>")
            i += 1
            continue

        # 구분선
        if line.strip() == "---":
            out.append("<hr>")
            i += 1
            continue

        # 표
        if line.lstrip().startswith("|") and i + 1 < n and _TABLE_SEP_RE.match(lines[i + 1].strip()):
            header = _split_row(line)
            sep = _split_row(lines[i + 1])
            aligns = []
            for s in sep:
                if s.startswith(":") and s.endswith(":"):
                    aligns.append("center")
                elif s.endswith(":"):
                    aligns.append("right")
                else:
                    aligns.append("left")
            aligns += ["left"] * (len(header) - len(aligns))
            i += 2
            rows = []
            while i < n and lines[i].lstrip().startswith("|"):
                rows.append(_split_row(lines[i]))
                i += 1
            out.append(_render_table(header, aligns[: len(header)], rows))
            continue

        # 인용문 (내부도 마크다운으로 재귀 렌더링)
        if line.startswith(">"):
            buf = []
            while i < n and lines[i].startswith(">"):
                buf.append(re.sub(r"^>\s?", "", lines[i]))
                i += 1
            out.append("<blockquote>" + render_markdown("\n".join(buf), media) + "</blockquote>")
            continue

        # 비순서 목록
        if _UL_RE.match(line):
            items = []
            while i < n and _UL_RE.match(lines[i]):
                item = _UL_RE.match(lines[i]).group(1).strip()
                i += 1
                while i < n and lines[i].startswith(("  ", "\t")) and lines[i].strip() and not _UL_RE.match(lines[i].strip()):
                    item += " " + lines[i].strip()
                    i += 1
                items.append(f"<li>{_inline(item)}</li>")
            out.append("<ul>" + "".join(items) + "</ul>")
            continue

        # 순서 목록
        if _OL_RE.match(line):
            items = []
            while i < n and _OL_RE.match(lines[i]):
                item = _OL_RE.match(lines[i]).group(1).strip()
                i += 1
                while i < n and lines[i].startswith(("  ", "\t")) and lines[i].strip() and not _OL_RE.match(lines[i].strip()):
                    item += " " + lines[i].strip()
                    i += 1
                items.append(f"<li>{_inline(item)}</li>")
            out.append("<ol>" + "".join(items) + "</ol>")
            continue

        # 문단
        buf = []
        while i < n and lines[i].strip() and (not buf or not _is_block_start(lines[i])):
            buf.append(lines[i].strip())
            i += 1
        if buf:
            out.append("<p>" + _inline(" ".join(buf)) + "</p>")

    return "\n".join(out)


if __name__ == "__main__":  # pragma: no cover
    import sys

    src = sys.stdin.read() if len(sys.argv) < 2 else open(sys.argv[1], encoding="utf-8").read()
    print(render_markdown(src))
