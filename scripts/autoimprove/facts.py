# [SECTOR: autoimprove/facts] 팩트 훼손 가드 — 숫자·날짜·비율·금액·URL·필수 고정어를 원본과 대조한다.
"""LLM 비평과 별개로 결정적(규칙 기반)으로 팩트 훼손을 잡는 가드.

- 원본에 있던 숫자·날짜·비율·금액이 후보에서 사라지거나 바뀌면 '유실'
- 원본에 없던 숫자·날짜·비율·금액이 후보에 새로 생기면 '추가(지어냄)'
- URL, must_keep(인물·제도명 등 꼭 지켜야 할 말)이 사라져도 위반
표기 차이("2026년 12월 27일" ↔ "2026-12-27", "10,000원" ↔ "1만 원")는 같은 값으로 본다.
"""
from __future__ import annotations

import re

_FULL_KO = r"(?P<y>\d{4})\s?년\s?(?P<m>\d{1,2})\s?월\s?(?P<d>\d{1,2})\s?일"
_FULL_ISO = r"(?P<y2>\d{4})[-./](?P<m2>\d{1,2})[-./](?P<d2>\d{1,2})"
_MONTH_DAY = r"(?P<mdm>\d{1,2})\s?월\s?(?P<mdd>\d{1,2})\s?일"
_YEAR_MONTH = r"(?P<ymy>\d{4})\s?년\s?(?P<ymm>\d{1,2})\s?월"
_YEAR = r"(?P<year>\d{4})\s?년"
_PCT = r"(?P<pctv>(?:(?<![\w./-])-)?\d+(?:\.\d+)?)\s?(?:%|퍼센트)"
_MONEY = r"(?P<ms>(?:\d[\d,]*(?:\.\d+)?\s?(?:(?:억|만|천)\s?)*)+)원"
_DEG = r"(?P<degv>(?:(?<![\w./-])-)?\d+(?:\.\d+)?)\s?(?:℃|도씨|도)"
_DEG_SUB = r"영하\s?(?P<degn>\d+(?:\.\d+)?)\s?(?:℃|도씨|도)"
# 음수 부호는 앞이 글자·경로 구분자가 아닐 때만(위생랩-9·brief-2026 같은 경로 하이픈을 음수로 오인하지 않게)
_PLAIN = r"(?P<num>(?:(?<![\w./-])-)?\d[\d,]*(?:\.\d+)?)"

_MASTER = re.compile("|".join([
    _FULL_KO, _FULL_ISO, _MONTH_DAY, _YEAR_MONTH, _YEAR, _PCT, _MONEY, _DEG_SUB, _DEG, _PLAIN,
]))
_URL_RE = re.compile(r"https?://[^\s\)\]\"'<>]+")
_URL_TRIM = ".,;:!?…'\"’”)」』>"
_IMG_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINK_TXT_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")


def _num(s: str) -> float:
    v = float(str(s).replace(",", ""))
    return round(v, 4)


def _canon(v: float):
    if abs(v - round(v)) < 1e-9:
        return int(v)
    return round(v, 4)


def _money_value(chunk: str) -> float:
    """'148만 5,000' · '5천만' · '1억 2,000만' 같은 금액 덩어리를 원 단위 값으로 바꾼다."""
    total = 0.0
    for m in re.finditer(r"(\d[\d,]*(?:\.\d+)?)\s*((?:억|만|천)*)", chunk):
        value = _num(m.group(1))
        mult = 1.0
        for unit in m.group(2) or "":
            mult *= {"억": 100000000.0, "만": 10000.0, "천": 1000.0}[unit]
        total += value * mult
    return total


def strip_links_and_images(text: str) -> str:
    """팩트 토큰 추출 전 이미지·링크 URL·번호표(목록/Q1)의 숫자를 걷어낸다(링크 글자는 남김)."""
    t = _IMG_RE.sub(" ", text or "")
    t = _LINK_TXT_RE.sub(r"\1", t)
    t = _URL_RE.sub(" ", t)
    t = re.sub(r"(?m)^\s*#{1,4}\s*", " ", t)
    t = re.sub(r"(?m)^\s*Q\s*\d+\s*[.)]\s*", " ", t)
    t = re.sub(r"(?m)^\s*\d+[.)]\s+", " ", t)
    return t


def extract_fact_tokens(text: str) -> set:
    """텍스트에서 팩트 토큰 집합을 뽑는다. 토큰 = (종류, 값...) 튜플."""
    out: set = set()
    for m in _MASTER.finditer(strip_links_and_images(text or "")):
        g = m.groupdict()
        if g.get("y"):
            out.add(("date", int(g["y"]), int(g["m"]), int(g["d"])))
        elif g.get("y2"):
            out.add(("date", int(g["y2"]), int(g["m2"]), int(g["d2"])))
        elif g.get("mdm"):
            out.add(("md", int(g["mdm"]), int(g["mdd"])))
        elif g.get("ymy"):
            out.add(("ym", int(g["ymy"]), int(g["ymm"])))
        elif g.get("year"):
            out.add(("year", int(g["year"])))
        elif g.get("pctv") is not None:
            out.add(("pct", _canon(_num(g["pctv"]))))
        elif g.get("ms"):
            out.add(("won", _canon(_money_value(g["ms"]) + 0.0)))
        elif g.get("degn") is not None:
            out.add(("deg", _canon(-_num(g["degn"]))))
        elif g.get("degv") is not None:
            out.add(("deg", _canon(_num(g["degv"]))))
        elif g.get("num") is not None:
            out.add(("num", _canon(_num(g["num"]))))
    return out


def format_token(tok) -> str:
    kind = tok[0]
    if kind == "date":
        return f"{tok[1]}-{tok[2]:02d}-{tok[3]:02d}"
    if kind == "md":
        return f"{tok[1]}월 {tok[2]}일"
    if kind == "ym":
        return f"{tok[1]}년 {tok[2]}월"
    if kind == "year":
        return f"{tok[1]}년"
    if kind == "pct":
        return f"{tok[1]}%"
    if kind == "won":
        return f"{tok[1]:,}원"
    if kind == "deg":
        return f"{tok[1]}도"
    return f"{tok[1]}"


def extract_urls(text: str) -> set:
    urls = set()
    for m in _URL_RE.finditer(text or ""):
        urls.add(m.group(0).rstrip(_URL_TRIM))
    return urls


def compare_facts(original_text: str, candidate_text: str, *,
                  require_all_original: bool = True, forbid_new: bool = True) -> dict:
    """원본 ↔ 후보 팩트 토큰을 비교해 유실/추가 목록을 돌려준다."""
    orig = extract_fact_tokens(original_text)
    cand = extract_fact_tokens(candidate_text)
    lost = sorted(orig - cand, key=format_token) if require_all_original else []
    added = sorted(cand - orig, key=format_token) if forbid_new else []
    o_urls, c_urls = extract_urls(original_text), extract_urls(candidate_text)
    lost_urls = sorted(o_urls - c_urls) if require_all_original else []
    added_urls = sorted(c_urls - o_urls) if forbid_new else []
    return {"lost": lost, "added": added, "lost_urls": lost_urls, "added_urls": added_urls}


def sign_hints(original_text: str, added: list) -> list:
    """부호가 바뀐 숫자(예: 원본 '영하 12도' → 후보 '12도')에 붙일 안내 문장."""
    orig = extract_fact_tokens(original_text)
    hints = []
    for tok in added or []:
        if tok[0] == "deg" and ("deg", -tok[1]) in orig:
            hints.append(f"{tok[1]}도 → 원본은 영하 {tok[1]}도(-{tok[1]}도), 부호·조건어를 빼지 말고 그대로")
        elif tok[0] == "pct" and ("pct", -tok[1]) in orig:
            hints.append(f"{tok[1]}% → 원본은 -{tok[1]}%, 부호를 빼지 말 것")
    return hints


def fact_violations(original_text: str, candidate_text: str, *,
                    must_keep=(), require_all_original: bool = True,
                    forbid_new: bool = True, limit: int = 6) -> list:
    """팩트 훼손 위반을 사람이 읽는 한국어 문장 목록으로 돌려준다(없으면 빈 목록)."""
    diff = compare_facts(original_text, candidate_text,
                         require_all_original=require_all_original, forbid_new=forbid_new)
    out: list = []
    if diff["lost"]:
        sample = ", ".join(format_token(t) for t in diff["lost"][:limit])
        out.append(f"팩트 훼손(원본 숫자·날짜 유실/변경): {sample}")
    if diff["added"]:
        sample = ", ".join(format_token(t) for t in diff["added"][:limit])
        msg = f"팩트 훼손(원본에 없는 숫자·날짜 추가): {sample}"
        hints = sign_hints(original_text, diff["added"])
        if hints:
            msg += " — " + "; ".join(hints[:3])
        out.append(msg)
    if diff["lost_urls"]:
        out.append(f"팩트 훼손(원본 출처 URL 누락): {', '.join(diff['lost_urls'][:3])}")
    if diff["added_urls"]:
        out.append(f"팩트 훼손(원본에 없는 URL 추가): {', '.join(diff['added_urls'][:3])}")
    if must_keep:
        missing = [k for k in must_keep if k and k not in (candidate_text or "")]
        if missing:
            out.append(f"고정 요소 누락: {', '.join(missing[:limit])}")
    return out
