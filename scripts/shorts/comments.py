#!/usr/bin/env python3
"""쇼츠 첫 고정 댓글 문구 — 5가지 스타일을 돌아가며 주제 맞춤 질문 1개를 만든다.

형식(2줄 이내):
  line 1: '생활콕' 검색 또는 채널 프로필 링크 안내
  line 2: 주제 맞춤 질문 1개 (스타일 로테이션)

스타일: experience(경험 공유) · next_topic(다음 주제 요청) · check(간단 체크·공감)
        · choice(선택형 A vs B) · hidden_tip(숨은 꿀팁 제보)
"""
from __future__ import annotations

import zlib

GUIDE_LINE = "'생활콕' 검색 또는 채널 프로필 링크에서 더 자세히 확인하세요."
COMMENT_STYLES = ("experience", "next_topic", "check", "choice", "hidden_tip")
STYLE_LABELS = {
    "experience": "경험 공유 질문형",
    "next_topic": "다음 주제 요청형",
    "check": "간단 체크·공감형",
    "choice": "선택형 A vs B 질문",
    "hidden_tip": "숨은 꿀팁 제보형",
}
MAX_LINE_CHARS = 70

_TEMPLATES = {
    "experience": [
        "혹시 {t}, 직접 경험해 보셨나요? 꿀팁이나 주의할 점을 댓글로 나눠 주세요!",
        "여러분은 {t} 어떻게 하고 계세요? 실제 경험을 댓글로 알려 주세요!",
    ],
    "next_topic": [
        "다음엔 어떤 주제를 정리해 드릴까요? {t} 관련 궁금한 점을 댓글로 남겨 주세요!",
        "{t} 말고도 궁금한 생활 정보가 있으면 댓글로 요청해 주세요. 다음 편에 다뤄 드릴게요!",
    ],
    "check": [
        "{t}, 오늘 처음 알았다면 댓글에 '확인' 한 번만 남겨 주세요!",
        "{t} 챙기셨나요? 이미 알고 계셨다면 '알고 있었어요' 한 줄 부탁드려요!",
    ],
    "choice": [
        "{a} vs {b}, 여러분의 선택은? 댓글로 알려 주세요!",
        "하나만 고른다면? {a} vs {b} — 댓글로 의견 나눠 주세요!",
    ],
    "hidden_tip": [
        "{t} 하면서 알게 된 숨은 꿀팁이 있으면 댓글로 제보해 주세요!",
        "{t} 관련 아는 꿀팁 하나씩만 댓글로 공유해 주세요. 다음 영상에 소개할게요!",
    ],
}


def _clean(s: str, limit: int = 16) -> str:
    s = " ".join(str(s or "").split()).strip("#").strip()
    if len(s) > limit:
        s = s[:limit].rstrip()
    return s


def topic_of(post: dict, script: dict | None = None) -> str:
    """주제어: 대본의 topic → 첫 해시태그 → 글 제목 앞부분 순으로 고른다."""
    if script and script.get("topic"):
        t = _clean(script["topic"])
        if t:
            return t
    if script:
        for h in script.get("hashtags") or []:
            t = _clean(h)
            if t:
                return t
    title = " ".join(str(post.get("title") or "").split())
    if title:
        return _clean(title.split("…")[0][:14], 14)
    return "생활 정보"


def options_of(script: dict | None, topic: str) -> tuple[str, str]:
    """선택형 질문에 쓸 A/B 선택지. 대본의 comment_options → 기본값."""
    if script:
        opts = [str(x).strip() for x in (script.get("comment_options") or []) if str(x).strip()]
        if len(opts) >= 2:
            a, b = _clean(opts[0], 19), _clean(opts[1], 19)
            if a and b and a.lower() != b.lower():
                return a, b
    return f"{topic} 지금 챙기기", f"{topic} 나중에 챙기기"


def build_comment(post: dict, script: dict | None, style_index: int) -> dict:
    """style_index 를 5개 스타일에 순환 배정해 2줄 댓글을 만든다."""
    idx = int(style_index) % len(COMMENT_STYLES)
    style = COMMENT_STYLES[idx]
    topic = topic_of(post, script)
    a, b = options_of(script, topic)
    variants = _TEMPLATES[style]
    seed = zlib.crc32(str(post.get("slug") or topic).encode("utf-8"))
    question = variants[(seed + idx) % len(variants)].format(t=topic, a=a, b=b)
    question = " ".join(question.split())
    if len(question) > MAX_LINE_CHARS:
        question = question[: MAX_LINE_CHARS - 1].rstrip() + "…"
    text = GUIDE_LINE + "\n" + question
    return {"index": idx, "style": style, "style_label": STYLE_LABELS[style],
            "topic": topic, "question": question, "lines": [GUIDE_LINE, question], "text": text}


def normalize_comment_options(raw, topic: str) -> list[str]:
    if isinstance(raw, str):
        raw = [x.strip() for x in raw.replace("/", " vs ").split(" vs ")]
    opts = [str(x).strip() for x in (raw or []) if str(x).strip()] if isinstance(raw, list) else []
    opts = [_clean(x, 19) for x in opts if _clean(x, 19)]
    # 중복 제거 후 2개만
    out: list[str] = []
    for o in opts:
        if o.lower() not in {x.lower() for x in out}:
            out.append(o)
    if len(out) < 2:
        a, b = options_of(None, topic)
        return [a, b]
    return out[:2]
