#!/usr/bin/env python3
"""결과 우선 카드형 쇼츠(result_first) — 2026-12-31부터 생콕(@saengkok) 쇼츠의 기본 템플릿.

근 님 확정 시안(work/saengkok_result_first/templates/01_hook.html·02_summary.html)을 운영 모듈로 옮긴 것:
- 화면 2장:
    1) 훅 화면 — 1순위 초대형 화이트 주제 2줄 → 2순위 골드 필 카드(결과·숫자) → "딱 3가지만 기억하세요!" +
       미리보기 칩 3개 → "30초 안에 바로 정리" → 출처 한 줄
    2) 3줄 요약 화면 — 상단바 제목 · 헤더(kicker + 한 줄) · 01·02·03 번호 카드 3줄 · 각주 · koktip.com 바
- 나레이션: 단일 Zephyr 목소리 5컷(hook + 포인트 3 + outro), 1.0x 원본 → 무힌트 Whisper 정렬 게이트 →
  `atempo=1.32` → 화면 타임라인(훅 → 요약 전환, 읽는 카드 강조)
- 대본: 무료 LLM 체인이 블로그 글(JSON/마크다운에서 읽은 post)에서 주제 2줄·결과/숫자·핵심 포인트 3개·각주·
  나레이션 5컷·제목·설명·해시태그를 자동 추출 → `validate_script` 게이트(글자 한도·숫자 원문 대조·훅 점수).
- 디자인: 다크 미니멀 배경 #0d0f14 + 화이트 #f5f7fa + 골드 #facc15 1색. 빨강·파랑 정치색 0% · 카톡 말풍선 0개 ·
  YouTube Shorts 안전영역(우측 120px·하단 240px: 콘텐츠 x 60~960, y ≤ 1680) 준수.
- 렌더: Playwright Chromium 으로 `result_first_template.html` 의 `setTime(t)` 를 결정적으로 구동해 30fps
  프레임을 뽑고 FFmpeg 로 최종 오디오(효과음 포함)와 합친다. (프레임 추출·mp4 인코딩은 kakao.py 공용 헬퍼 재사용)
"""
from __future__ import annotations

import html
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

try:
    from . import comments, config, hooks, kakao, script_gen, speech, verify
except ImportError:  # 스크립트로 직접 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import comments  # type: ignore[no-redef]
    import config  # type: ignore[no-redef]
    import hooks  # type: ignore[no-redef]
    import kakao  # type: ignore[no-redef]
    import script_gen  # type: ignore[no-redef]
    import speech  # type: ignore[no-redef]
    import verify  # type: ignore[no-redef]

_NUM_TOKEN_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
_NON_DIGIT_RE = re.compile(r"\D")


# ---------------------------------------------------------------- 작은 유틸
def _clean(s) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip().strip('"').strip("'")


def _nospace(s: str) -> int:
    return len(re.sub(r"\s+", "", str(s or "")))


def _esc(s) -> str:
    return html.escape(str(s or ""), quote=False)


def _char_em(ch: str) -> float:
    """글자 폭 어림(em) — 시안 Chromium 실측을 살짝 보수적으로 올린 값."""
    if ch == " ":
        return 0.30
    if ch == "·":
        return 0.40
    if ch.isdigit() or ("A" <= ch <= "Z") or ("a" <= ch <= "z"):
        return 0.58
    if ch == "%":
        return 0.62
    if ch in "!?":
        return 0.44
    if ch in ".,:;":
        return 0.30
    return 0.90


def _approx_px(text: str, size: int, spacing: float = 0.0) -> float:
    """한 줄 텍스트 폭 어림값(px) — 카드·헤드라인 넘침을 LLM 응답 검증 단계에서 미리 막는다."""
    s = str(text or "")
    px = sum(_char_em(ch) for ch in s) * size + spacing * max(0, len(s) - 1)
    return float(px)


def _num_tokens(text: str) -> list[str]:
    return _NUM_TOKEN_RE.findall(str(text or ""))


def _digits_stream(post: dict) -> str:
    """글 원문(제목·설명·요약·본문)의 숫자만 이어 붙인 문자열 — '글에 없는 숫자' 창작 검사용."""
    parts = [str(post.get("title") or ""), str(post.get("description") or "")]
    parts.extend(str(x) for x in (post.get("summary") or []))
    parts.append(str(post.get("body_text") or ""))
    return _NON_DIGIT_RE.sub("", " ".join(parts))


def _field_limit(errors: list[str], label: str, value: str, kind: str) -> None:
    lim = config.RESULT_FIRST_LIMITS[kind]
    ns = _nospace(value)
    if ns > lim["nospace"]:
        errors.append(f"{label} 이(가) 너무 김({ns}자 > {lim['nospace']}자, 공백 제외): {value!r} — 더 짧게 쓰세요")
    px = _approx_px(value, lim["size"], lim["ls"])
    if px > lim["px"]:
        errors.append(f"{label} 이(가) 한 줄 폭({lim['px']}px)을 넘어 잘림({px:.0f}px): {value!r} — 더 짧게 쓰세요")


def _wrap_hl(text: str, hl: str, cls: str) -> str:
    """text 를 이스케이프하고 hl 이 글자 그대로 있으면 <span class=cls> 로 감싼다(첫 등장만)."""
    text = str(text or "")
    hl = str(hl or "")
    if not hl or hl not in text:
        return _esc(text)
    i = text.find(hl)
    return _esc(text[:i]) + f'<span class="{cls}">{_esc(hl)}</span>' + _esc(text[i + len(hl):])


# ---------------------------------------------------------------- 대본 게이트
def _cut_issues(raw: str) -> list[str]:
    """나레이션 컷 1개 검사 — 기존 TTS 대본 규칙(1컷 1문장·25~50자·숫자/기호·숫자 토큰·쉼표) 그대로."""
    t = str(raw or "").strip()
    if not t:
        return ["발화문 비어 있음"]
    return list(script_gen.tts_text_issues(t))


def validate_script(raw: dict, post: dict, comment_style_index: int = 0) -> tuple[dict | None, list[str]]:
    """LLM 원본 JSON 을 결과 우선 카드형 대본으로 검증·보정한다. 치명 오류가 있으면 (None, errors)."""
    if not isinstance(raw, dict):
        return None, ["응답이 JSON 객체가 아님"]
    errors: list[str] = []

    # ---- 유튜브 메타(카톡 템플릿과 같은 규칙)
    raw_title = _clean(raw.get("youtube_title") or raw.get("title") or "")
    title = raw_title or _clean(post.get("title") or "생활콕 정보")
    if not raw_title:
        errors.append("youtube_title 없음 — 일상어 클릭형 제목(25~40자, 핵심 숫자·대상·이득) 필요")
    errors.extend(script_gen.title_issues(title))

    dlines = raw.get("description_lines") or raw.get("summary") or []
    if isinstance(dlines, str):
        dlines = [dlines]
    dlines = [_clean(x) for x in dlines if _clean(x)][:2]
    if not dlines:
        dlines = [_clean(x) for x in (post.get("summary") or []) if _clean(x)][:2]
    if not dlines:
        dlines = [_clean(post.get("description") or post.get("title") or "")] if (post.get("description") or post.get("title")) else []

    tags = raw.get("hashtags") or []
    if isinstance(tags, str):
        tags = tags.split()
    hashtags: list[str] = []
    for t in tags if isinstance(tags, list) else []:
        h = script_gen._clean_hashtag(t)  # noqa: SLF001
        if h and h not in hashtags:
            hashtags.append(h)
    hashtags = hashtags[:5]

    # ---- 카드 데이터(훅 화면 + 3줄 요약 화면)
    cards_raw = raw.get("cards") if isinstance(raw.get("cards"), dict) else {}
    if not cards_raw:
        errors.append("cards 없음 — 훅 화면·3줄 요약 화면에 바인딩할 카드 데이터가 필요합니다")

    tl_raw = cards_raw.get("topic_lines")
    if isinstance(tl_raw, str):
        tl_raw = [tl_raw]
    topic_lines = [_clean(x) for x in (tl_raw or []) if _clean(x)]
    if len(topic_lines) != 2:
        errors.append(f"cards.topic_lines 는 주제 2줄이어야 함(지금 {len(topic_lines)}줄) — 예: [\"퇴직 후\", \"건강보험료\"]")
    for i, ln in enumerate(topic_lines[:2]):
        _field_limit(errors, f"cards.topic_lines[{i}]", ln, "topic_line")

    r_label = _clean(cards_raw.get("result_label") or "")
    r_value = _clean(cards_raw.get("result_value") or "")
    r_tag = _clean(cards_raw.get("result_tag") or "")
    if not r_label:
        errors.append("cards.result_label 없음 — 골드 카드 왼쪽 라벨(예: 매달 내는 건보료)")
    else:
        _field_limit(errors, "cards.result_label", r_label, "result_label")
    if not r_value:
        errors.append("cards.result_value 없음 — 골드 카드의 핵심 결과·숫자(예: 0원, 36개월, 납부예외)")
    else:
        _field_limit(errors, "cards.result_value", r_value, "result_value")
        # 2026-12-31 v2 게이트 완화: 숫자·금액 강제 해제 — 숫자가 있으면 우선 쓰되, 없으면 2~5자 핵심 결론어
        # (예: 납부예외 · 3가지 · 비상1단계)를 허용한다. 한 글자짜리 값만 반려한다.
        if not re.search(r"\d", r_value) and _nospace(r_value) < 2:
            errors.append(f"cards.result_value 가 너무 짧음: {r_value!r} — 숫자·금액 또는 2~5자 핵심 결론어를 쓰세요(예: 0원, 납부예외)")
    if r_label and r_value:
        total_w = _approx_px(r_label, 46, -1) + _approx_px(r_value, 112, -5) + 34 * 2 + 3
        if total_w > config.RESULT_FIRST_RESULT_CARD_TOTAL:
            errors.append(f"cards.result_label + result_value 가 골드 카드 폭({config.RESULT_FIRST_RESULT_CARD_TOTAL}px)을 넘음"
                          f"({total_w:.0f}px) — 둘 다 더 짧게 쓰세요")
    if r_tag:
        _field_limit(errors, "cards.result_tag", r_tag, "result_tag")

    headline = _clean(cards_raw.get("headline") or "")
    headline_hl = _clean(cards_raw.get("headline_hl") or "")
    if not headline:
        errors.append("cards.headline 없음 — 결론 다음 한 줄(예: 딱 3가지만 기억하세요!)")
    else:
        _field_limit(errors, "cards.headline", headline, "headline")
    if headline_hl and headline_hl not in headline:
        headline_hl = ""

    chips_raw = cards_raw.get("chips")
    if isinstance(chips_raw, str):
        chips_raw = [chips_raw]
    chips = [_clean(x) for x in (chips_raw or []) if _clean(x)]
    if len(chips) != 3:
        errors.append(f"cards.chips 는 3개여야 함(지금 {len(chips)}개) — 01·02·03 카드 키워드와 같은 3개")
    for i, ch in enumerate(chips[:3]):
        _field_limit(errors, f"cards.chips[{i}]", ch, "chip")

    source = _clean(cards_raw.get("source") or "")
    if not source:
        errors.append("cards.source 없음 — 훅 하단 출처 한 줄(예: 2027년 기준 · 출처 국민건강보험공단 피부양자 안내)")
    else:
        _field_limit(errors, "cards.source", source, "source")

    summary_title = _clean(cards_raw.get("summary_title") or "")
    summary_title_hl = _clean(cards_raw.get("summary_title_hl") or "")
    if not summary_title:
        errors.append("cards.summary_title 없음 — 요약 상단바 제목 한 줄(어느 글인지, 예: 퇴직 후 건강보험료 0원 조건 3가지)")
    else:
        _field_limit(errors, "cards.summary_title", summary_title, "summary_title")
    if summary_title_hl and summary_title_hl not in summary_title:
        summary_title_hl = ""

    kicker = _clean(cards_raw.get("kicker") or "")
    if not kicker:
        errors.append("cards.kicker 없음 — 요약 헤더 위 작은 라벨(예: 2027년 기준 · 피부양자 인정기준)")
    else:
        _field_limit(errors, "cards.kicker", kicker, "kicker")

    title_s = _clean(cards_raw.get("title") or "")
    title_hl = _clean(cards_raw.get("title_hl") or "")
    if not title_s:
        errors.append("cards.title 없음 — 요약 헤더 한 줄(예: 이 3가지만 맞으면 0원)")
    else:
        _field_limit(errors, "cards.title", title_s, "title")
    if title_hl and title_hl not in title_s:
        title_hl = ""

    pts_raw = cards_raw.get("points")
    if not isinstance(pts_raw, list) or not pts_raw:
        errors.append("cards.points 없음 — 핵심 포인트 3개(01·02·03)")
        pts_raw = []
    elif len(pts_raw) != config.RESULT_FIRST_POINT_COUNT:
        errors.append(f"cards.points 는 정확히 {config.RESULT_FIRST_POINT_COUNT}개여야 함(지금 {len(pts_raw)}개)")
    points: list[dict] = []
    for i, rp in enumerate(pts_raw[: config.RESULT_FIRST_POINT_COUNT]):
        if not isinstance(rp, dict):
            errors.append(f"cards.points[{i}] 형식 오류")
            continue
        kw = _clean(rp.get("kw") or "")
        val = _clean(rp.get("val") or "")
        val_hl = _clean(rp.get("val_hl") or "")
        sub = _clean(rp.get("sub") or "")
        sub_hl = _clean(rp.get("sub_hl") or "")
        if not kw:
            errors.append(f"cards.points[{i}].kw 없음 — 카드 키워드 1~3자(예: 소득)")
        else:
            _field_limit(errors, f"cards.points[{i}].kw", kw, "kw")
        if not val:
            errors.append(f"cards.points[{i}].val 없음 — 핵심 수치·조건 한 줄(예: 연 2,000만 원 이하)")
        else:
            _field_limit(errors, f"cards.points[{i}].val", val, "val")
        if not sub:
            errors.append(f"cards.points[{i}].sub 없음 — 보조 설명 한 줄")
        else:
            _field_limit(errors, f"cards.points[{i}].sub", sub, "sub")
        if val_hl and val_hl not in val:
            val_hl = ""
        if sub_hl and sub_hl not in sub:
            sub_hl = ""
        points.append({"kw": kw, "val": val, "val_hl": val_hl, "sub": sub, "sub_hl": sub_hl})

    note = _clean(cards_raw.get("note") or "")
    if not note:
        errors.append("cards.note 없음 — 각주 한 줄(예: 국민연금 같은 공적연금도 받은 금액 전부 소득에 합산)")
    else:
        _field_limit(errors, "cards.note", note, "note")

    if len(chips) == 3 and len(points) == 3:
        for i in range(3):
            if chips[i] != points[i]["kw"]:
                errors.append(f"cards.chips[{i}]({chips[i]!r}) 는 cards.points[{i}].kw({points[i]['kw']!r}) 와 글자 그대로 같아야 함")

    # ---- 글에 없는 숫자 창작 금지(카드의 수치·조건만 — 원문 숫자 스트림과 대조)
    article_digits = _digits_stream(post)
    if article_digits:
        grounded: list[tuple[str, str]] = []
        if r_value:
            grounded.append(("cards.result_value", r_value))
        for i, p in enumerate(points):
            grounded.append((f"cards.points[{i}].val", p["val"]))
            grounded.append((f"cards.points[{i}].sub", p["sub"]))
        for label, text in grounded:
            for tok in _num_tokens(text):
                d = tok.replace(",", "").replace(".", "")     # '5.4억' → 54 (원문 '5억 4,000만 원' 숫자열 54000 안에 있음)
                if d and d not in article_digits:
                    errors.append(f"{label} 의 숫자 {tok!r} 가 글(원문)에 없음 — 글에 있는 숫자만 쓰세요: {text!r}")

    # ---- 나레이션 5컷(단일 목소리): hook + point_tts 3 + outro_tts
    repaired_acronyms: set[str] = set()

    hook_raw = _clean(raw.get("hook") or "")
    hook_orig = hook_raw
    hook_raw = kakao.repair_latin_speech(hook_raw)
    repaired_acronyms.update(a for a in config.KAKAO_LATIN_REPAIR if a in hook_orig and a not in hook_raw)
    if not hook_raw:
        errors.append("hook 없음 — 첫 컷 발화문(25~45자, 주제+결과를 먼저 말하는 0~3초 훅)")
    else:
        errors.extend(f"hook: {e}" for e in _cut_issues(hook_raw))

    point_raw = raw.get("point_tts") or []
    if isinstance(point_raw, str):
        point_raw = [point_raw]
    point_tts: list[str] = []
    for i, tx in enumerate(point_raw if isinstance(point_raw, list) else []):
        tx = _clean(tx)
        if not tx:
            continue
        orig = tx
        tx = kakao.repair_latin_speech(tx)
        repaired_acronyms.update(a for a in config.KAKAO_LATIN_REPAIR if a in orig and a not in tx)
        point_tts.append(tx)
    if len(point_tts) != config.RESULT_FIRST_POINT_COUNT:
        errors.append(f"point_tts 는 정확히 {config.RESULT_FIRST_POINT_COUNT}개여야 함(지금 {len(point_tts)}개) — 01·02·03 카드 순서대로")
    for i, tx in enumerate(point_tts[: config.RESULT_FIRST_POINT_COUNT]):
        errors.extend(f"point_tts[{i}]: {e}" for e in _cut_issues(tx))

    outro_orig = _clean(raw.get("outro_tts") or "")
    outro_raw = kakao.repair_latin_speech(outro_orig)
    repaired_acronyms.update(a for a in config.KAKAO_LATIN_REPAIR if a in outro_orig and a not in outro_raw)
    if not outro_raw:
        errors.append("outro_tts 없음 — 아웃트로 발화 1문장(핵심 숫자 + 프로필 생활콕 안내)")
    else:
        errors.extend(f"outro_tts: {e}" for e in kakao.outro_tts_issues(outro_raw))

    # 훅 검사 — 첫 컷(0~3초 훅)
    hook_check = None
    if hook_raw:
        hook_check = hooks.score_hook(hooks.first_sentence(hook_raw))
        errors.extend(hooks.hook_issues(hook_raw))

    # 전체 발화 길이 상한(5컷 합 300자)
    total_chars = len(hook_raw) + sum(len(t) for t in point_tts) + len(outro_raw)
    if total_chars > config.MAX_SCRIPT_TTS_CHARS:
        errors.append(f"나레이션 전체 발화 길이가 너무 김({total_chars}자 > {config.MAX_SCRIPT_TTS_CHARS}자) — "
                      "1.32배속 약 25~35초 안에 끝나야 합니다. 컷을 줄여 다시 쓰세요")

    if errors:
        return None, errors

    def _mk_cut(i: int, role: str, raw_text: str, card_index: int | None = None) -> dict:
        digit_text = speech.hangul_to_digits(raw_text)
        spoken = speech.speech_text(digit_text)
        cut = {"index": i, "id": "hook" if role == "hook" else ("outro" if role == "outro" else f"point{card_index + 1}"),
               "role": role, "tts_text": spoken, "tts_hint": digit_text}
        if card_index is not None:
            cut["card_index"] = card_index
        return cut

    cuts = [_mk_cut(0, "hook", hook_raw)]
    for i, tx in enumerate(point_tts[: config.RESULT_FIRST_POINT_COUNT]):
        cuts.append(_mk_cut(1 + i, "point", tx, i))
    cuts.append(_mk_cut(1 + config.RESULT_FIRST_POINT_COUNT, "outro", outro_raw))

    topic = comments.topic_of(post, {"topic": raw.get("topic"), "hashtags": hashtags})
    comment_options = comments.normalize_comment_options(raw.get("comment_options"), topic)
    locked_raw = raw.get("locked_tokens")
    locked_tokens = ([str(x).strip() for x in locked_raw if str(x).strip()]
                     if isinstance(locked_raw, list) else [])
    pron_raw = raw.get("pron_map")
    pron_map = dict(pron_raw) if isinstance(pron_raw, dict) else {}
    for acr in sorted(repaired_acronyms):
        hangul = config.KAKAO_LATIN_REPAIR[acr]
        pron_map.setdefault(hangul, acr)
        if acr not in locked_tokens:
            locked_tokens.append(acr)

    script = {
        "template": "result_first",
        "youtube_title": title,
        "description_lines": dlines,
        "hashtags": hashtags,
        "topic": topic,
        "comment_options": comment_options,
        "hook_check": hook_check,
        "cards": {
            "topic_lines": topic_lines[:2],
            "result_label": r_label, "result_value": r_value, "result_tag": r_tag,
            "headline": headline, "headline_hl": headline_hl,
            "chips": chips[:3],
            "source": source,
            "summary_title": summary_title, "summary_title_hl": summary_title_hl,
            "kicker": kicker,
            "title": title_s, "title_hl": title_hl,
            "points": points,
            "note": note,
        },
        "cuts": cuts,
        "locked_tokens": locked_tokens,
        "pron_map": pron_map,
    }
    comment = comments.build_comment(post, script, comment_style_index)
    script["comment"] = comment
    script["comment_text"] = comment["text"]
    script["comment_style"] = comment["style"]
    return script, []


# ---------------------------------------------------------------- 발화 목록·린트
def cuts_of(script: dict) -> list[dict]:
    return list(script.get("cuts") or [])


def tts_texts(script: dict) -> list[str]:
    return [str(c.get("tts_text") or "") for c in cuts_of(script)]


def tts_hints(script: dict) -> list[str]:
    return [str(c.get("tts_hint") or c.get("tts_text") or "") for c in cuts_of(script)]


def voice_tag() -> str:
    return config.TTS_VOICE


def pause_mode() -> str:
    return "result_first_single"


def preflight_lint(script: dict) -> list[str]:
    """TTS 직전 하드 린트(0원) — 발화형 문자·컷 길이·5컷 구성·전체 300자 상한."""
    issues: list[str] = []
    cuts = cuts_of(script)
    if len(cuts) != config.RESULT_FIRST_TOTAL_CUTS:
        issues.append(f"컷 수 {len(cuts)}개 ≠ {config.RESULT_FIRST_TOTAL_CUTS}개(훅 1 + 포인트 3 + 아웃트로 1)")
    total = 0
    for i, c in enumerate(cuts):
        role = c.get("role")
        spoken = str(c.get("tts_text") or "")
        hint = str(c.get("tts_hint") or spoken)
        for e in speech.speech_lint_issues(spoken):
            issues.append(f"cut[{i}] 발화형 {e}")
        if role == "outro":
            if len(hint) > config.RESULT_FIRST_OUTRO_MAX_CHARS:
                issues.append(f"cut[{i}] 아웃트로 길이 {len(hint)}자 > {config.RESULT_FIRST_OUTRO_MAX_CHARS}자")
        else:
            if len(hint) < config.MIN_TTS_TEXT_CHARS or len(hint) > config.RESULT_FIRST_CUT_MAX_CHARS:
                issues.append(f"cut[{i}] 길이 {len(hint)}자 — {config.MIN_TTS_TEXT_CHARS}~{config.RESULT_FIRST_CUT_MAX_CHARS}자")
        total += len(hint)
    if total > config.MAX_SCRIPT_TTS_CHARS:
        issues.append(f"전체 발화 길이 {total}자 > {config.MAX_SCRIPT_TTS_CHARS}자")
    return issues


# ---------------------------------------------------------------- 프롬프트·생성
def build_prompt(post: dict, prev_errors: list[str] | None = None) -> str:
    summary = "\n".join(f"- {s}" for s in (post.get("summary") or []))
    body = (post.get("body_text") or "")[:3600]
    banned = ", ".join(config.PLAIN_LANGUAGE_BANNED_TERMS)
    ambig = " / ".join(config.AMBIGUOUS_SHORTHAND_PHRASES)
    tlo, thi = config.TITLE_TARGET_CHARS
    hook_good = " / ".join(f'"{x}"' for x in config.HOOK_GOOD_EXAMPLES)
    hook_bad = " / ".join(f'"{x}"' for x in config.HOOK_BAD_EXAMPLES)
    title_dry_endings = "·".join(f"~{x}" for x in config.TITLE_DRY_ENDINGS)
    title_clickbait = ", ".join(config.TITLE_CLICKBAIT_BANNED)
    title_pairs = " / ".join(
        f'❌ "{b}" → ✅ "{a}"' for b, a in zip(config.TITLE_BEFORE_EXAMPLES, config.TITLE_AFTER_EXAMPLES)
    )
    schema = (
        '{\n'
        ' "youtube_title": "유튜브 제목: 초등학생도 바로 이해하는 일상어 클릭형(25~40자, 핵심 숫자·대상·이득 포함, #Shorts 는 시스템이 붙임)",\n'
        ' "description_lines": ["핵심 요약 2줄(각 40자 이내) — 첫 두 줄이 검색 스니펫·미리보기에 그대로 보임"],\n'
        ' "hashtags": ["#핵심해시태그 3~5개 — 제도명·대상·기간 등 검색에 쓸 실제 단어"],\n'
        ' "topic": "이 글의 핵심 주제어(10자 이내, 예: 건강보험료)",\n'
        ' "comment_options": ["댓글 선택형 질문에 쓸 갈림길 A(14자 이내)", "갈림길 B(14자 이내)"],\n'
        ' "hook": "0~3초 훅 1문장(25~45자): 주제와 결과를 먼저 말하고 숫자·손익·질문으로 훅 점수 45점 이상",\n'
        ' "cards": {\n'
        '   "topic_lines": ["훅 화면 1순위 주제 1줄(공백 제외 7자 이내, 예: 퇴직 후)", "주제 2줄(공백 제외 7자 이내, 예: 건강보험료)"],\n'
        '   "result_label": "골드 카드 왼쪽 라벨(8자 이내, 예: 매달 내는 건보료)",\n'
        '   "result_value": "골드 카드의 핵심 결과(공백 제외 4~5자 이내 — 숫자·금액이 있으면 숫자 우선, 없으면 2~5자 핵심 결론어. 예: 0원 · 36개월 · 납부예외 · 3가지)",\n'
        '   "result_tag": "골드 카드 위 배지(8자 이내, 예: 2027 기준)",\n'
        '   "headline": "결론 다음 한 줄(공백 제외 14자 이내, 예: 딱 3가지만 기억하세요!)",\n'
        '   "headline_hl": "headline 안에서 골드로 강조할 조각 그대로(예: 3가지), 없으면 \\"\\"",\n'
        '   "chips": ["01 카드 키워드(3자 이내, points[0].kw 와 같은 말)", "02 카드 키워드", "03 카드 키워드"],\n'
        '   "source": "훅 맨 아래 출처 한 줄(30자 이내, 예: 2027년 기준 · 출처 국민건강보험공단 피부양자 안내)",\n'
        '   "summary_title": "요약 상단바 제목 한 줄(20자 이내, 어느 글인지, 예: 퇴직 후 건강보험료 0원 조건 3가지)",\n'
        '   "summary_title_hl": "summary_title 안에서 골드로 강조할 조각(예: 0원)",\n'
        '   "kicker": "요약 헤더 위 작은 라벨(20자 이내, 예: 2027년 기준 · 피부양자 인정기준)",\n'
        '   "title": "요약 헤더 한 줄(공백 제외 14자 이내, 예: 이 3가지만 맞으면 0원)",\n'
        '   "title_hl": "title 안에서 골드로 강조할 조각(예: 0원)",\n'
        '   "points": [\n'
        '     {"kw": "키워드 3자 이내", "val": "핵심 수치·조건 한 줄(공백 제외 16자 이내)", "val_hl": "val 안에서 골드로 강조할 숫자 조각 그대로(없으면 \\"\\")",\n'
        '      "sub": "보조 설명 한 줄(공백 제외 26자 이내)", "sub_hl": "sub 안에서 골드로 강조할 숫자 조각(없으면 \\"\\")"},\n'
        '     {"kw": "...", "val": "...", "val_hl": "...", "sub": "...", "sub_hl": "..."},\n'
        '     {"kw": "...", "val": "...", "val_hl": "...", "sub": "...", "sub_hl": "..."}\n'
        '   ],\n'
        '   "note": "각주 한 줄(공백 제외 28자 이내, 예: 국민연금 같은 공적연금도 받은 금액 전부 소득에 합산)"\n'
        ' },\n'
        ' "point_tts": ["포인트 01 나레이션 1문장(25~45자)", "포인트 02 나레이션 1문장(25~45자)", "포인트 03 나레이션 1문장(25~45자)"],\n'
        ' "outro_tts": "아웃트로 1~2문장(62자 이내): 핵심 숫자 한 줄 + 프로필 생활콕 안내",\n'
        ' "locked_tokens": ["대본에 나오는 고유명사·약어의 TTS 표기 — 없으면 []"],\n'
        ' "pron_map": {}\n'
        '}'
    )
    card_rules = f"""- [화면 1 · 훅(0~2초에 다 보여야 함)]
  · topic_lines: 초대형 화이트 주제 2줄. 각 줄 공백 제외 7자 이내(예: "퇴직 후", "건강보험료"). 2줄을 합쳐 무슨 주제인지 0.5초에 보이게.
  · result_label + result_value: 골드 필 카드 안의 결과. result_label 은 8자 이내(예: "매달 내는 건보료"), result_value 는 공백 제외 4~5자 이내의 핵심 결과 — 숫자·금액이 있으면 숫자를 먼저 쓰고(예: "0원", "36개월", "13만 원"), 없으면 2~5자 핵심 결론어(예: "납부예외", "3가지", "비상1단계")를 쓴다. 둘을 합쳐 카드 폭을 넘지 않게 짧게.
  · result_tag: 골드 카드 위 배지(8자 이내, 기준 연도·대상, 예: "2027 기준").
  · headline: 결론 다음 한 줄(공백 제외 14자 이내, 예: "딱 3가지만 기억하세요!"). headline_hl 은 headline 안에서 골드로 강조할 조각 그대로(예: "3가지").
  · chips: 3개(예: "소득", "재산", "가족"). 각 3자 이내이고 points[0..2].kw 와 글자 그대로 같아야 함.
  · source: 훅 맨 아래 출처 한 줄(30자 이내, 예: "2027년 기준 · 출처 국민건강보험공단 피부양자 안내").
- [화면 2 · 3줄 요약]
  · summary_title: 상단바 제목 한 줄(20자 이내, 어느 글인지 한눈에). summary_title_hl 은 그 안의 골드 강조 조각(예: "0원").
  · kicker: 헤더 위 작은 골드 라벨(20자 이내, 예: "2027년 기준 · 피부양자 인정기준").
  · title: 헤더 한 줄(공백 제외 14자 이내, 예: "이 3가지만 맞으면 0원"). title_hl 은 그 안의 골드 강조 조각(예: "0원").
  · points: 정확히 3개(01·02·03). 각 항목: kw(키워드 3자 이내) · val(핵심 수치·조건 한 줄, 공백 제외 16자 이내, 예: "연 2,000만 원 이하") · val_hl(val 안의 골드 강조 숫자 조각, 예: "2,000만 원") · sub(보조 설명 한 줄, 공백 제외 26자 이내) · sub_hl(sub 안의 골드 강조 숫자 조각, 없으면 "").
  · note: 각주 한 줄(공백 제외 28자 이내, 예: "국민연금 같은 공적연금도 받은 금액 전부 소득에 합산").
- 글자 수를 넘기면 화면에서 잘린다 — 위 글자 수를 절대 넘기지 말 것. 금액 표기는 글에 있는 그대로(예: "5억 4,000만 원").
- 카드의 숫자(result_value·val·sub)는 반드시 글에 실제로 있는 숫자만 쓴다. 없는 숫자를 만들면 반려된다.
- 글자 수 한도는 절대 넘기지 말 것 — 특히 result_value 4~5자 · headline 14자 · title 14자."""
    tts_rules = f"""[나레이션 5컷 — 단일 목소리 낭독]
1) 컷 구성은 정확히 5컷: hook 1 + point_tts 3(01→02→03 카드 순서대로) + outro_tts 1. 화면은 훅 → 3줄 요약 2장뿐이다.
2) 1컷 1문장: 모든 컷은 문장 부호(. ? !)가 맨 끝에 딱 1개여야 한다. 중간에 . ? ! 를 또 쓰면 반려된다. 컷 길이 25~45자(하드 50자), outro_tts 는 1~2문장 62자 이내.
3) hook 은 0~3초 훅: 인사·자기소개·"이번 영상에서는" 예고로 시작하지 말고 주제와 결과를 먼저 말한다. 첫 문장에 숫자·기한(구체성), '안 챙기면 손해·놓치면 못 받는' 같은 손익 표현, '~시나요?·아셨나요?' 같은 질문·호기심을 넣어 훅 점수 45점을 넘기세요. 좋은 예: {hook_good} / 나쁜 예(반려): {hook_bad}
4) outro_tts 에는 '프로필 생활콕' 안내가 반드시 들어간다(예: "2027년 건강보험료율은 7.19% 동결! 더 자세한 조건은 프로필 생활콕에서 확인하세요.").
5) 전체 발화 길이(5컷 합, 공백·기호 포함) 300자 이내. 숫자 토큰은 한 컷 3개 이하(2개 이하 권장) — 금액은 "1,800만 원"처럼 만·억 단위로 줄여 쓴다. 쉼표는 한 컷 1개 이하.
6) 금액·날짜·비율·법적 수치는 아라비아 숫자 그대로(%·℃ 기호 포함). 한글 수사(이십이칠년, 삼 년간, 십 퍼센트) 금지. 관용 수량사(한 명, 두 가지)는 허용.
7) 금지 문자: 영문자, 괄호()[]{{}}, 따옴표, ~ · → / (문장 끝 제외), 이모지, 마크다운, <태그>. 영문 약어는 한글 발음으로(IRP→아이알피, ISA→아이에스에이), 범위는 ~ 대신 "30%에서 50%"처럼 쓴다.
8) 글에 있는 숫자·기한·대상만 정확히 쓰고, 글에 없는 사실은 절대 만들지 마세요. 과장·낚시('충격', '무조건', '역대급') 금지. 빨강·파랑 같은 색 표현이나 정치 쪽 표현은 쓰지 마세요."""
    example = (
        '{"youtube_title":"퇴직 후 건강보험료 0원! 모르고 그냥 내면 손해 봅니다",'
        '"description_lines":["퇴직 후 건강보험료 0원으로 줄이는 방법","임의계속가입 36개월 반값 조건"],'
        '"hashtags":["#건강보험료","#퇴직후건강보험","#피부양자"],"topic":"퇴직 후 건강보험료",'
        '"comment_options":["피부양자 등록","임의계속가입"],'
        '"hook":"퇴직 후 건강보험료, 0원으로 줄이는 조건 3가지 아셨나요?",'
        '"cards":{"topic_lines":["퇴직 후","건강보험료"],"result_label":"매달 내는 건보료","result_value":"0원","result_tag":"2027 기준",'
        '"headline":"딱 3가지만 기억하세요!","headline_hl":"3가지","chips":["소득","재산","가족"],'
        '"source":"2027년 기준 · 출처 국민건강보험공단 피부양자 안내",'
        '"summary_title":"퇴직 후 건강보험료 0원 조건 3가지","summary_title_hl":"0원",'
        '"kicker":"2027년 기준 · 피부양자 인정기준","title":"이 3가지만 맞으면 0원","title_hl":"0원",'
        '"points":['
        '{"kw":"소득","val":"연 2,000만 원 이하","val_hl":"2,000만 원","sub":"사업·금융·연금·근로·기타소득 합산","sub_hl":""},'
        '{"kw":"재산","val":"과표 5억 4,000만 원 이하","val_hl":"5억 4,000만 원","sub":"시가 아닌 재산세 과표 기준","sub_hl":""},'
        '{"kw":"가족","val":"직장가입자의 가족","val_hl":"","sub":"배우자·직계존비속 · 90일 내 신고 시 소급","sub_hl":"90일"}'
        '],"note":"국민연금 같은 공적연금도 받은 금액 전부 소득에 합산"},'
        '"point_tts":["피부양자 소득 요건은 합계 연 2,000만 원 이하이면 됩니다.",'
        '"재산은 시가가 아니라 재산세 과표 5억 4,000만 원 이하가 기준입니다.",'
        '"가족은 직장가입자의 배우자와 직계존비속이고 90일 안에 신고하면 소급됩니다."],'
        '"outro_tts":"2027년 건강보험료율은 7.19% 동결! 더 자세한 조건은 프로필 생활콕에서 확인하세요.",'
        '"locked_tokens":[],"pron_map":{}}'
    )
    rules = f"""규칙:
1) youtube_title: 초등학생도 바로 이해하는 일상어 클릭형, 공백 포함 {tlo}~{thi}자(#Shorts 제외, {config.TITLE_MIN_CHARS}~{config.TITLE_MAX_CHARS}자), 모바일 잘림선 앞 {config.TITLE_MOBILE_CHARS}자 안에 핵심 숫자·대상이 다 보이게. 행정 용어 금지: {banned}. 축약 금지: {ambig}. 글에 없는 숫자·사실 금지.
   · 건조한 명사형 끝맺음 금지({title_dry_endings}) — '~안내·~확인·~정리·~상황·~혜택'으로 밋밋하게 끝나면 반려·재생성됩니다.
   · 제목에는 숫자·기한 또는 손실 회피·경고·행동 촉구 신호어(손해·놓치·못 받·날아·깎·터지·주의·마감·전·모르·그냥·안 하면·꼭·이것만·왜·?)가 최소 1개 있어야 합니다(없으면 반려).
   · 과장·자극적 낚시 금지(허위·과장·수익화·법적 위험 0%): {title_clickbait}.
   · 제목 Before/After(오늘 1/2 실제 게시물): {title_pairs}
2) description_lines 는 딱 2줄(각 40자 이내). 검색창에 칠 핵심 검색어(제도 이름·대상·숫자·기한)를 넣어 '이 영상이 무엇을 주는지'를 두 줄 안에 보여 주세요.
3) hashtags: 3~5개(# 포함, 실제 검색 단어).
4) comment_options: 영상 주제에서 나오는 실제 갈림길 두 가지를 A, B 선택지로.
5) 금지: 글에 없는 추측·과장, 이모지, "구독·좋아요" 문구.
6) 반드시 아래 키만 가진 JSON 객체 하나만, 코드 펜스·설명 없이 출력하세요."""

    err_block = ""
    if prev_errors:
        err_block = "\n[이전 응답의 오류 — 반드시 고쳐 다시 출력]\n" + "\n".join(f"- {e}" for e in prev_errors[:14]) + "\n"
    return f"""당신은 생활밀착 정보 블로그 '생활콕(koktip.com)'의 유튜브 쇼츠 채널 '생콕(@saengkok)'의 카드형 정보 쇼츠 작가입니다.
아래 블로그 글 하나를 "결과 우선 카드형" 쇼츠(화면 2장: 훅 화면 → 3줄 요약 화면, 나레이션 5컷: hook 1 + point_tts 3 + outro_tts 1, 약 25~35초, 전체 발화 {config.MAX_SCRIPT_TTS_CHARS}자 이내) 대본으로 압축하세요.
첫 화면 0.5초에 주제와 결과(숫자·금액 또는 핵심 결론어)가 한눈에 보여야 하고, 두 번째 화면은 핵심 포인트 3줄이 한눈에 들어와야 합니다.
출력은 반드시 아래 키만 가진 JSON 객체 하나만, 코드 펜스·설명 없이.

{schema}

[카드 글자 규격 — 화면에 그대로 바인딩됨]
{card_rules}

{tts_rules}

{rules}

[형식 예시 — 다른 주제의 완성본이다. 내용은 반드시 아래 [글 정보]에서 새로 쓰고, 형식·길이·말투만 따라하세요]
{example}
{err_block}
[글 정보]
제목: {post.get('title', '')}
설명: {post.get('description', '')}
요약:
{summary}
원문 주소: {post.get('url', '')}

[본문 발췌]
{body}"""


def generate_script(post: dict, llm_call=None, attempts: int | None = None,
                    comment_style_index: int = 0, log=print) -> tuple[dict, dict]:
    """결과 우선 카드형 대본 1편 — 대본 게이트 통과까지 최대 LLM_ATTEMPTS(5)회, 429 한도면 즉시 중단."""
    call = llm_call or script_gen.default_llm_call
    max_attempts = max(1, int(attempts if attempts is not None else config.LLM_ATTEMPTS))
    prev_errors: list[str] = []
    tried: list[dict] = []
    quota_streak = 0
    attempt = 1
    for attempt in range(1, max_attempts + 1):
        prompt = build_prompt(post, prev_errors)
        res = call(prompt) or {}
        if not res.get("ok"):
            errs = script_gen._llm_provider_errors(res)  # noqa: SLF001
            all_quota = script_gen.is_llm_quota_failure(res)
            has_quota = any(script_gen._LLM_QUOTA_RE.search(e) for e in errs)  # noqa: SLF001
            quota_streak = quota_streak + 1 if has_quota else 0
            if all_quota:
                reason = ("무료 LLM 한도(429) 소진 — 모든 프로바이더가 한도·과부하로 실패해 재시도를 중단: "
                          + "; ".join(errs)[:200])
            else:
                reason = f"LLM 호출 실패: {str(res.get('error') or res.get('attempts'))[:200]}"
            prev_errors = [reason]
            tried.append({"attempt": attempt, "ok": False, "error": reason})
            log(f"[result_first] attempt {attempt}: {reason}")
            if all_quota or quota_streak >= config.LLM_QUOTA_STREAK_LIMIT:
                break
            continue
        quota_streak = 0
        raw = script_gen.extract_json(res.get("text") or "")
        if raw is None:
            prev_errors = ["응답이 올바른 JSON 이 아님"]
            tried.append({"attempt": attempt, "ok": False, "error": prev_errors[0]})
            log(f"[result_first] attempt {attempt}: JSON 파싱 실패")
            continue
        script, errors = validate_script(raw, post, comment_style_index=comment_style_index)
        if script is not None:
            trace = {"provider": res.get("provider"), "model": res.get("model"), "attempts": attempt,
                     "errors_seen": [t.get("error") for t in tried if t.get("error")]}
            script["_meta"] = trace
            hc = script.get("hook_check") or {}
            log(f"[result_first] ok via {res.get('provider')}/{res.get('model')} attempt {attempt}: "
                f"cuts={len(script['cuts'])} chars={sum(len(t) for t in tts_hints(script))}/{config.MAX_SCRIPT_TTS_CHARS} "
                f"title={script['youtube_title']!r} hook={hooks.format_score(hc) if hc else 'n/a'} "
                f"comment_style={script.get('comment_style')}")
            return script, trace
        prev_errors = errors
        tried.append({"attempt": attempt, "ok": False, "error": "; ".join(errors)[:300]})
        log(f"[result_first] attempt {attempt} 검증 실패: {errors[:5]}")
    detail = "; ".join(str(e) for e in prev_errors)[:800]
    raise script_gen.ScriptGenerationError(f"대본 생성 실패({attempt}회 시도 후 중단): {detail}")


# ---------------------------------------------------------------- 타임라인·오디오
def build_timeline(spans: list[dict], dur_voice_1x: float, *, speed: float | None = None,
                   lead: float | None = None, tail: float | None = None) -> dict:
    """1.0x 컷 spans → 1.32x 타임라인(훅→요약 전환 시각·읽는 카드 강조 구간·아웃트로 등장)."""
    speed = float(config.RESULT_FIRST_SPEED if speed is None else speed)
    lead = float(config.RESULT_FIRST_LEAD if lead is None else lead)
    tail = float(config.RESULT_FIRST_TAIL if tail is None else tail)
    turns = []
    for i, sp in enumerate(spans):
        speech_start = lead + float(sp["start"]) / speed
        speech_end = lead + float(sp["end"]) / speed
        appear = max(0.05, speech_start - config.RESULT_FIRST_ANTICIPATE)
        turns.append({"index": i, "speech_start": round(speech_start, 3), "speech_end": round(speech_end, 3),
                      "appear": round(appear, 3)})
    dur_132 = float(dur_voice_1x) / speed
    total = lead + dur_132 + tail
    switch = round((turns[0]["speech_end"] if turns else 1.0) + config.RESULT_FIRST_SCENE_SWITCH_PAD, 3)
    cards_active: list[list[float]] = []
    for k in range(config.RESULT_FIRST_POINT_COUNT):
        idx = 1 + k
        if idx < len(turns):
            start = round(max(switch + 0.20, float(turns[idx]["appear"])), 3)
            end = round(float(turns[idx]["speech_end"]) + 0.15, 3)
            cards_active.append([start, max(start, end)])
        else:
            cards_active.append([1e9, 1e9])
    return {
        "fps": config.FPS, "lead": round(lead, 3), "tail": round(tail, 3), "total": round(total, 3),
        "speed": speed, "duration_1.0x": round(float(dur_voice_1x), 3), "duration_1.32x": round(dur_132, 3),
        "turns": turns, "scene_switch": switch, "cards_active": cards_active,
        "outro_appear": turns[-1]["appear"] if turns else 0.0,
        "sfx": dict(config.RESULT_FIRST_SFX_PEAKS),
    }


def build_final_audio(voice_132_wav: str | Path, timeline: dict, out_path: str | Path,
                      *, sr: int = config.RESULT_FIRST_AUDIO_SR) -> dict:
    """1.32x 음성 + lead/tail 여유 + 팝/딩/차임 효과음 → 최종 스테레오 WAV."""
    voice = verify.decode_mono(voice_132_wav, sr).astype(np.float32)
    peak = float(np.max(np.abs(voice))) or 1.0
    voice = voice * (10 ** (config.RESULT_FIRST_VOICE_PEAK_DB / 20.0) / peak)
    total = float(timeline["total"])
    n_total = int(round(total * sr))
    buf = np.zeros(n_total, dtype=np.float32)
    i_lead = int(round(float(timeline["lead"]) * sr))
    n = min(len(voice), n_total - i_lead)
    if n > 0:
        buf[i_lead:i_lead + n] += voice[:n]
    peaks = timeline.get("sfx") or config.RESULT_FIRST_SFX_PEAKS
    sfx = np.zeros(n_total, dtype=np.float32)
    turns = timeline.get("turns") or []
    kakao._add_at(sfx, kakao.sfx_ding(sr), 0.05, float(peaks.get("ding", 0.052)), sr)          # 훅 등장
    if turns:
        kakao._add_at(sfx, kakao.sfx_pop(sr), max(0.15, float(turns[0]["appear"]) + 0.32),
                      float(peaks.get("pop", 0.046)), sr)                                         # 골드 결과 카드 팝
    kakao._add_at(sfx, kakao.sfx_ding(sr), max(0.2, float(timeline.get("scene_switch", 1.0)) + 0.03),
                  float(peaks.get("ding", 0.052)) * 0.8, sr)                                      # 요약 화면 전환
    for a in timeline.get("cards_active") or []:
        if float(a[0]) < 1e8:
            kakao._add_at(sfx, kakao.sfx_pop(sr), float(a[0]), float(peaks.get("pop", 0.046)), sr)   # 읽는 카드 강조
    kakao._add_at(sfx, kakao.sfx_chime(sr), float(timeline.get("outro_appear", total - 1.0)),
                  float(peaks.get("chime", 0.050)), sr)                                           # 아웃트로
    buf = buf + sfx
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    kakao.write_wav_stereo(out, buf, sr)
    return {"path": str(out), "seconds": round(n_total / sr, 3), "peak": round(float(np.max(np.abs(buf))), 4),
            "sfx_peaks": peaks}


# ---------------------------------------------------------------- HTML·타임라인 JS
def _chips_html(chips: list[str]) -> str:
    rows = []
    for i, ch in enumerate(chips[:3]):
        rows.append(f'        <div class="chip" id="chip{i}"><span class="no">{i + 1}</span>'
                    f'<span class="nm">{_esc(ch)}</span></div>')
    return "\n".join(rows)


def _cards_html(points: list[dict]) -> str:
    blocks = []
    for i, p in enumerate(points[:3]):
        val_html = _wrap_hl(p.get("val") or "", p.get("val_hl") or "", "n")
        sub_html = _wrap_hl(p.get("sub") or "", p.get("sub_hl") or "", "n")
        blocks.append(
            f'      <!-- {i + 1:02d} {_esc(p.get("kw") or "")} -->\n'
            f'      <div class="card c{i + 1}" id="card{i}">\n'
            f'        <div class="num">{i + 1:02d}</div>\n'
            f'        <div class="vsep"></div>\n'
            f'        <div class="body">\n'
            f'          <span class="kw">{_esc(p.get("kw") or "")}</span>\n'
            f'          <div class="val">{val_html}</div>\n'
            f'          <div class="sub">{sub_html}</div>\n'
            f'        </div>\n'
            f'      </div>'
        )
    return "\n\n".join(blocks)


def build_html(script: dict, timeline: dict | None = None, post: dict | None = None) -> str:
    """result_first_template.html 에 카드 데이터(글에서 자동 추출한 값)를 바인딩해 video.html 문자열을 만든다."""
    tpl = Path(config.RESULT_FIRST_TEMPLATE_HTML).read_text(encoding="utf-8")
    cards = script.get("cards") or {}
    topic_lines = list(cards.get("topic_lines") or ["", ""])[:2]
    while len(topic_lines) < 2:
        topic_lines.append("")
    points = list(cards.get("points") or [])
    tag = str(cards.get("result_tag") or "")
    tag_html = f'        <div class="tag">{_esc(tag)}</div>' if tag else '        <div class="tag" style="display:none"></div>'
    font_dir = str(Path(config.RESULT_FIRST_FONT_DIR).resolve()).replace("\\", "/")
    repl = {
        "__FONT_DIR__": font_dir,
        "__TOPIC_L1__": _esc(topic_lines[0]),
        "__TOPIC_L2__": _esc(topic_lines[1]),
        "__RESULT_LABEL__": _esc(cards.get("result_label") or ""),
        "__RESULT_VALUE__": _esc(cards.get("result_value") or ""),
        "__RESULT_TAG_HTML__": tag_html,
        "__HEADLINE_HTML__": _wrap_hl(cards.get("headline") or "", cards.get("headline_hl") or "", "g"),
        "__CHIPS_HTML__": _chips_html(cards.get("chips") or []),
        "__SOURCE__": _esc(cards.get("source") or ""),
        "__TOPBAR_TITLE_HTML__": _wrap_hl(cards.get("summary_title") or "", cards.get("summary_title_hl") or "", "b"),
        "__KICKER__": _esc(cards.get("kicker") or ""),
        "__TITLE_HTML__": _wrap_hl(cards.get("title") or "", cards.get("title_hl") or "", "g"),
        "__CARDS_HTML__": _cards_html(points),
        "__NOTE__": _esc(cards.get("note") or ""),
        "__FOOTER_HINT__": _esc(config.RESULT_FIRST_FOOTER_HINT),
    }
    return re.sub(r"__[A-Z0-9_]+__", lambda m: repl.get(m.group(0), m.group(0)), tpl)


def build_tl_js(script: dict, timeline: dict) -> dict:
    """브라우저 `initTimeline(tl)` 에 넘기는 페이지 타임라인(화면 전환·카드 강조·아웃트로)."""
    return {
        "fps": config.FPS,
        "total": float(timeline["total"]),
        "turns": [{"appear": t["appear"], "speech_end": t["speech_end"]} for t in timeline["turns"]],
        "scene_switch": timeline["scene_switch"],
        "cards_active": timeline["cards_active"],
        "outro_appear": timeline["outro_appear"],
    }


# ---------------------------------------------------------------- 최종 렌더
def render_video(script: dict, audio_info: dict, post: dict, out_mp4: str | Path, work_dir: str | Path,
                 *, log=print) -> dict:
    """결과 우선 카드형 영상 조립 — atempo 1.32 → 타임라인 → 효과음 오디오 → HTML → 프레임 → mp4."""
    work = Path(work_dir)
    out_mp4 = Path(out_mp4)
    wav_1x = Path(audio_info["wav"])
    spans = audio_info["spans"]
    dur_1x = float(audio_info.get("duration") or verify.probe_duration(wav_1x))
    audio_dir = work / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    voice = audio_dir / "voice_1.32x.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(wav_1x), "-filter:a", f"atempo={config.RESULT_FIRST_SPEED}",
                    "-ar", str(config.RESULT_FIRST_AUDIO_SR), "-ac", "1", "-c:a", "pcm_s16le", str(voice)], check=True)

    timeline = build_timeline(spans, dur_1x)
    total = float(timeline["total"])
    if total > config.MAX_SHORTS_SECONDS:
        raise RuntimeError(f"쇼츠 최대 길이({config.MAX_SHORTS_SECONDS}s) 초과: {total:.1f}s")
    n_frames = int(round(total * config.FPS))
    av_diff_plan = abs(n_frames / config.FPS - total)
    if av_diff_plan > config.AV_MAX_DIFF_SEC:
        raise RuntimeError(f"렌더 A/V 길이차 {av_diff_plan:.3f}s > {config.AV_MAX_DIFF_SEC}s")
    timeline["nframes"] = n_frames

    final_wav = audio_dir / "final_audio.wav"
    ainfo = build_final_audio(voice, timeline, final_wav)
    log(f"[result_first] total {total:.2f}s (1.0x {dur_1x:.2f}s / 1.32x {timeline['duration_1.32x']}s), "
        f"{len(timeline['turns'])} cuts, switch {timeline['scene_switch']}s, peak {ainfo['peak']}")

    html_path = work / "video.html"
    html_path.write_text(build_html(script, timeline, post), encoding="utf-8")
    (work / "timeline.json").write_text(json.dumps(timeline, ensure_ascii=False, indent=1), encoding="utf-8")

    tl_js = build_tl_js(script, timeline)
    frames_dir = work / "frames"
    finfo = kakao.render_frames(html_path, tl_js, frames_dir, log=log)

    subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", str(config.FPS), "-i", str(frames_dir / "f_%05d.jpg"),
                    "-i", str(final_wav), "-c:v", "libx264", "-preset", "medium", "-crf", str(config.RESULT_FIRST_RENDER_CRF),
                    "-pix_fmt", "yuv420p", "-profile:v", "high", "-level", "4.1", "-r", str(config.FPS),
                    "-c:a", "aac", "-b:a", "192k", "-ar", str(config.RESULT_FIRST_AUDIO_SR), "-ac", "2",
                    "-t", f"{total:.3f}", "-movflags", "+faststart", str(out_mp4)], check=True)

    pr = kakao.probe_video(out_mp4)
    if pr["av_diff"] is not None and pr["av_diff"] > config.AV_MAX_DIFF_SEC:
        raise RuntimeError(f"렌더 후 A/V 길이차 {pr['av_diff']:.3f}s > {config.AV_MAX_DIFF_SEC}s")

    # 검수용 대표 프레임: 훅 화면 · 3줄 요약 화면 · 아웃트로 강조
    sw = float(timeline["scene_switch"])
    frames: dict[str, str] = {}
    for name, sec in (("verify_hook", min(1.6, max(0.2, sw - 0.1))),
                      ("verify_summary", sw + 1.2),
                      ("verify_outro", float(timeline["outro_appear"]) + 0.5)):
        sec = max(0.1, min(float(sec), total - 0.1))
        out = frames_dir / f"{name}.jpg"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{sec:.2f}", "-i", str(out_mp4),
                        "-frames:v", "1", str(out)], check=True)
        frames[name] = str(out)
    return {
        "mp4": str(out_mp4), "duration": total, "bytes": out_mp4.stat().st_size if out_mp4.is_file() else pr["bytes"],
        "width": pr["width"], "height": pr["height"], "frames": frames, "timeline": timeline,
        "av_diff": pr["av_diff"], "audio_final": str(final_wav), "n_frames": finfo["frames"],
    }


def verify_final_audio(mp4: str | Path, texts: list[str], timeline: dict, work_dir: str | Path,
                       *, locked_tokens: list[str] | None = None, pron_map: dict | None = None,
                       log=print) -> dict:
    """최종 MP4 오디오를 무힌트 Whisper 로 다시 들어 정렬 유지·컷 onset 델타를 확인한다(무료·정보용)."""
    try:
        from . import whisper as _whisper
    except ImportError:
        import whisper as _whisper  # type: ignore[no-redef]
    work = Path(work_dir)
    wav = work / "audio" / "final_check.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(mp4), "-vn", "-ac", "1", "-ar", str(config.FS),
                    "-c:a", "pcm_s16le", str(wav)], check=True)
    dur = verify.probe_duration(wav)
    res = _whisper.transcribe(wav, model=config.WHISPER_MODELS[0], log=log)
    align = verify.alignment_check(texts, res.get("text", ""), duration=dur,
                                   locked_tokens=locked_tokens, pron_map=pron_map)
    out: dict = {"ok": bool(align.get("pass")), "similarity": align.get("similarity"),
                 "coverage": align.get("coverage"), "min_cut_sim": align.get("min_cut_sim"),
                 "fail_reasons": align.get("fail_reasons"), "whisper_model": res.get("model")}
    try:
        spans = verify.cut_spans(texts, res.get("words") or [], log=lambda *a, **k: None)
        deltas = [round(float(sp["start"]) - float(tl["speech_start"]), 2)
                  for sp, tl in zip(spans, timeline["turns"])]
        out["onset_deltas"] = deltas
        out["onset_within"] = all(abs(d) <= config.RESULT_FIRST_FINAL_DELTA_SEC for d in deltas)
    except Exception as e:  # noqa: BLE001
        out["onset_error"] = f"{type(e).__name__}: {str(e)[:120]}"
    log(f"[result_first] final audio whisper: ok={out['ok']} sim={out['similarity']} deltas={out.get('onset_deltas')}")
    return out
