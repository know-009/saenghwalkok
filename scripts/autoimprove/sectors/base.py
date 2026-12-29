# [SECTOR: autoimprove/base] 섹터 공통 유틸 — 본문 글자 수·문장 통계·요약 자르기.
from __future__ import annotations

import re

_IMG_LINE_RE = re.compile(r"^!\[[^\]]*\]\([^)]*\)\s*$", re.M)
_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_URL_RE = re.compile(r"https?://\S+")
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")


def body_char_count(markdown_text: str) -> int:
    """'독자가 읽는 본문 글자 수' 근사치 — 이미지 줄·링크 URL·마크다운 기호를 뺀 글자 수(공백 포함)."""
    t = _IMG_LINE_RE.sub("", markdown_text or "")
    t = _LINK_RE.sub(r"\1", t)
    t = _URL_RE.sub("", t)
    t = re.sub(r"^#{1,4}\s*", "", t, flags=re.M)
    t = re.sub(r"[|*`>#~_]", "", t)
    t = re.sub(r"^\s*[-+]\s*", "", t, flags=re.M)
    t = re.sub(r"^\s*\d+\.\s*", "", t, flags=re.M)
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n+", "\n", t).strip()
    return len(t.replace("\n", " "))


def sentence_metrics(text: str) -> dict:
    """문장 수·평균 문장 길이(공백 제외)·문단 수."""
    plain = _URL_RE.sub("", text or "")
    plain = re.sub(r"[#*`>_]", "", plain)
    sents = [s.strip() for s in _SENT_SPLIT_RE.split(plain) if s and s.strip()]
    lens = [len(re.sub(r"\s+", "", s)) for s in sents] or [0]
    paras = [p for p in re.split(r"\n\s*\n", plain) if p.strip()]
    return {
        "sentences": len(sents),
        "avg_sentence_chars": round(sum(lens) / max(1, len(lens)), 1),
        "paragraphs": len(paras),
    }


def clip(text: str, limit: int = 600) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    return s if len(s) <= limit else s[: limit - 1].rstrip() + "…"


def headings(markdown_text: str) -> list:
    out = []
    for line in (markdown_text or "").splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            out.append(m.group(1).strip())
    return out


def first_sentences(text: str, n: int = 2) -> str:
    plain = re.sub(r"^#+\s*", "", text or "", flags=re.M)
    plain = re.sub(r"\s+", " ", plain).strip()
    sents = re.split(r"(?<=[.!?])\s+", plain)
    return " ".join(sents[:n]).strip()
