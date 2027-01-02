#!/usr/bin/env python3
"""카톡 대화형 2인 쇼츠 — 2026-12-30부터 생콕 쇼츠의 기본 템플릿.

샘플 2탄(`work/shorts_kakao_sample_v2`) 검증판을 운영 코드로 옮긴 것:
- 2인 화자: 상대(정보·알림·아웃트로·흰 말풍선)=`Zephyr`, 나(질문·리액션·노랑 말풍선)=`Puck`
  — Gemini `multiSpeakerVoiceConfig` 로 영상당 정확히 **1회 호출**(자동 재시도 없음)
- 1.0배속 원본 → 무힌트 Whisper 정렬 게이트(`verify.alignment_check`) → `atempo=1.32`
- 화면: 상단 고정 헤더(`< {상대이름} 3`) · 알림 배너(오버레이, 1턴 끝나면 사라짐) · 말풍선 5~6개 + 자동 스크롤 ·
  하단 아웃트로 배너 · 팝/딩/차임 효과음(-26dBFS 안팎)
- 대본: 카톡 대화체 질의응답 5~6턴 + 아웃트로 1턴(6~7턴). 1컷 1문장, 전체 발화 300자 이내.
  화면 글자는 아라비아 숫자 그대로, TTS 발화만 한글 수사로 띄어 읽는다(`speech.speech_text`).
- 렌더: Playwright Chromium 으로 `kakao_template.html` 의 `setTime(t)` 를 결정적으로 구동해 30fps 프레임을 뽑고
  FFmpeg 로 최종 오디오(효과음 포함)와 합친다.
"""
from __future__ import annotations

import html
import json
import os
import re
import subprocess
import sys
import wave
from datetime import datetime
from pathlib import Path

import numpy as np

try:
    from . import caption_lines, comments, config, hooks, script_gen, speech, verify
except ImportError:  # 스크립트로 직접 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import caption_lines  # type: ignore[no-redef]
    import comments  # type: ignore[no-redef]
    import config  # type: ignore[no-redef]
    import hooks  # type: ignore[no-redef]
    import script_gen  # type: ignore[no-redef]
    import speech  # type: ignore[no-redef]
    import verify  # type: ignore[no-redef]

KAKAO_SPEAKERS = ("other", "me")
_WEEKDAYS = ("월", "화", "수", "목", "금", "토", "일")
_NOTI_TIME_RE = re.compile(r"^(오전|오후) (\d{1,2}):(\d{2})$")
_NUM_WRAP_RE = re.compile(r"\d[\d,.]*%?")
_SPEAKER_ALIASES = {
    "other": "other", "상대": "other", "기관": "other", "info": "other", "a": "other", "white": "other",
    "me": "me", "나": "me", "질문": "me", "b": "me", "yellow": "me",
}


# ---------------------------------------------------------------- 작은 유틸
def _clean(s) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip().strip('"').strip("'")


def _nospace(s: str) -> int:
    return len(re.sub(r"\s+", "", str(s or "")))


def _esc(s) -> str:
    return html.escape(str(s or ""), quote=False)


def _approx_px(text: str, size: int, spacing: float = -1.5) -> float:
    """한 줄 텍스트 폭 어림값(px) — 말풍선·알림·아웃트로 넘침 사전 차단."""
    em = 0.0
    for ch in str(text or ""):
        if ch == " ":
            em += 0.30
        elif ch == "·":
            em += 0.45
        elif ch.isdigit() or ch.isascii():
            em += 0.58
        else:
            em += 1.0
    return em * size + spacing * max(0, len(str(text or "")) - 1)


_LATIN_REPAIR_RE = re.compile(r"(?<![A-Za-z])(" + "|".join(sorted(map(re.escape, config.KAKAO_LATIN_REPAIR), key=len, reverse=True)) + r")(?![A-Za-z])")


def repair_latin_speech(text: str) -> str:
    """발화문에 남은 영문 약어를 한글 발음으로 결정적 변환 — IRP→아이알피 등(config.KAKAO_LATIN_REPAIR)."""
    return _LATIN_REPAIR_RE.sub(lambda m: config.KAKAO_LATIN_REPAIR[m.group(1)], str(text or ""))


def _bubble_line_px(line: str, em: list[str] | None = None) -> float:
    """말풍선 한 줄 실폭 어림 — em(빨간 큰 글씨 58px) 구간은 글자 크기 차이를 더한다."""
    px = _approx_px(line, 42)
    for e in em or []:
        if e and e in line:
            px += (58 - 42) * len(e)
    return px


def _norm_speaker(raw) -> str:
    return _SPEAKER_ALIASES.get(str(raw or "").strip().lower(), "")


def _time_next(t: str) -> str:
    """"오후 7:02" → "오후 7:03" (나 말풍선 타임스탬프 1분씩 증가)."""
    m = _NOTI_TIME_RE.match(str(t or "").strip())
    if not m:
        return config.KAKAO_NOTI_TIME_DEFAULT
    ampm, hh, mm = m.group(1), int(m.group(2)), int(m.group(3))
    h24 = (hh % 12) + (12 if ampm == "오후" else 0)
    total = (h24 * 60 + mm + 1) % (24 * 60)
    h2, m2 = divmod(total, 60)
    ap = "오전" if h2 < 12 else "오후"
    h12 = h2 % 12 or 12
    return f"{ap} {h12}:{m2:02d}"


def daychip_text(date_str: str | None) -> str:
    """게시글 날짜 "YYYY-MM-DD" → 카톡 날짜칩 "2026년 12월 30일 수요일"."""
    try:
        d = datetime.strptime(str(date_str or "")[:10], "%Y-%m-%d")
    except Exception:  # noqa: BLE001
        d = datetime.now()
    return f"{d.year}년 {d.month}월 {d.day}일 {_WEEKDAYS[d.weekday()]}요일"


# ---------------------------------------------------------------- 대본 게이트
# 숫자 토큰·쉼표는 쉼표로 묶은 숫자 한 덩어리(2,000만 원 · 18,387,000원)를 토큰 1개로 센다 —
# 발음·검수에서도 한 금액은 한 숫자로 읽히므로 게이트도 그 단위로 본다.
_NUM_TOKEN_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
_COMMA_IN_NUM_RE = re.compile(r"(?<=\d),(?=\d)")


def _num_tokens(text: str) -> list[str]:
    return _NUM_TOKEN_RE.findall(str(text or ""))


def _comma_count(text: str) -> int:
    return _COMMA_IN_NUM_RE.sub("", str(text or "")).count(",")


def turn_tts_issues(raw: str, speaker: str) -> list[str]:
    """턴 발화문 검사 — 기존 tts_text_issues(1컷 1문장·금지문자) + 화자별 최소 길이 + 쉼표 숫자 토큰 1개."""
    t = str(raw or "").strip()
    if not t:
        return ["tts_text 비어 있음"]
    short_prefix = "tts_text 가 너무 짧음"
    num_prefix = "숫자 토큰"
    comma_prefix = "쉼표"
    issues = [e for e in script_gen.tts_text_issues(t)
              if not e.startswith((short_prefix, num_prefix, comma_prefix))]
    lo = config.KAKAO_ME_TURN_MIN_CHARS if speaker == "me" else config.KAKAO_TURN_MIN_CHARS
    if len(t) < lo:
        who = "나(질문·리액션)" if speaker == "me" else "상대(정보)"
        issues.append(f"tts_text 가 너무 짧음({len(t)}자 < {lo}자) — {who} 턴은 {lo}~{config.KAKAO_TURN_MAX_CHARS}자")
    nums = _num_tokens(t)
    if len(nums) > config.MAX_NUMBER_TOKENS_PER_CUT:
        issues.append(f"숫자 토큰 {len(nums)}개(>{config.MAX_NUMBER_TOKENS_PER_CUT}) — 컷당 2개 이하 권장, 3개 초과 금지")
    commas = _comma_count(t)
    if commas > config.MAX_COMMAS_PER_CUT:
        issues.append(f"쉼표 {commas}개(>{config.MAX_COMMAS_PER_CUT}) — 컷당 1개 이하")
    return issues


def outro_tts_issues(raw: str) -> list[str]:
    """아웃트로 턴 발화문 검사 — 1~2문장·62자 이내·'생활콕' 안내 필수·금지문자 0."""
    t = str(raw or "").strip()
    issues: list[str] = []
    if not t:
        return ["outro.tts_text 비어 있음"]
    if len(t) > config.KAKAO_OUTRO_MAX_CHARS:
        issues.append(f"outro.tts_text 가 너무 김({len(t)}자 > {config.KAKAO_OUTRO_MAX_CHARS}자) — "
                      "핵심 숫자 한 줄 + 프로필 생활콕 안내로 짧게")
    if config.KAKAO_OUTRO_MUST_CONTAIN not in t:
        issues.append(f"outro.tts_text 에 '{config.KAKAO_OUTRO_MUST_CONTAIN}' 안내가 없음 — "
                      "예: '2027년 건강보험료율은 7.19% 동결! 더 자세한 조건은 프로필 생활콕에서 확인하세요.'")
    if script_gen._TTS_LATIN_RE.search(t):  # noqa: SLF001
        issues.append("영문자 금지 — 영문 약어는 한글 발음으로 쓰세요")
    if script_gen._TTS_FORBIDDEN_RE.search(t):  # noqa: SLF001
        issues.append("금지 문자(괄호·따옴표·~··→·/·<태그>)")
    if script_gen._TTS_EMOJI_RE.search(t):  # noqa: SLF001
        issues.append("이모지 금지")
    if script_gen._TTS_MD_RE.search(t):  # noqa: SLF001
        issues.append("마크다운 기호 금지")
    if not t.endswith((".", "?", "!")):
        issues.append("문장 끝이 . ? ! 로 끝나야 합니다")
    sc = script_gen.sentence_count(t)
    if sc not in (1, 2):
        issues.append(f"아웃트로는 1~2문장이어야 하는데 문장 종결 부호가 {sc}개")
    nums = _num_tokens(t)
    if len(nums) > config.MAX_NUMBER_TOKENS_PER_CUT:
        issues.append(f"숫자 토큰 {len(nums)}개(>{config.MAX_NUMBER_TOKENS_PER_CUT})")
    commas = _comma_count(t)
    if commas > config.MAX_COMMAS_PER_CUT:
        issues.append(f"쉼표 {commas}개(>{config.MAX_COMMAS_PER_CUT})")
    issues.extend(speech.hangul_numeral_issues(t))
    return issues


def noti_issues(title: str, msg: str) -> list[str]:
    """알림 배너(0.5초 훅) 검사 — 기존 노란 배너 훅 규칙 재사용 + 알림 박스 폭."""
    issues: list[str] = []
    if not title:
        issues.append("noti.title 없음 — 알림 배너 제목(0.5초 훅)이 필요합니다")
    else:
        issues.extend(script_gen.banner_issues(title))
        if _nospace(title) > config.KAKAO_NOTI_TITLE_MAX_CHARS:
            issues.append(f"noti.title 이 너무 김({_nospace(title)}자 > {config.KAKAO_NOTI_TITLE_MAX_CHARS}자, 공백 제외): {title!r}")
        if _approx_px(title, 44) > 780:
            issues.append(f"noti.title 이 알림 제목 한 줄 폭(780px)을 넘어 잘림: {title!r} — 더 짧게")
    if not msg:
        issues.append("noti.msg 없음 — 알림 내용 한 줄(35자 안팎)이 필요합니다")
    else:
        if _nospace(msg) > config.KAKAO_NOTI_MSG_MAX_CHARS:
            issues.append(f"noti.msg 가 너무 김({_nospace(msg)}자 > {config.KAKAO_NOTI_MSG_MAX_CHARS}자, 공백 제외): {msg!r}")
        if _approx_px(msg, 34) > 780:
            issues.append(f"noti.msg 가 알림 내용 한 줄 폭(780px)을 넘어 잘림: {msg!r} — 더 짧게")
    return issues


def _normalize_bubble_lines(lines, hl: list[str], em: list[str]) -> list[str]:
    clean = [_clean(x) for x in lines if _clean(x)]
    if not clean:
        return []
    clean = caption_lines.refit_caption_lines(
        clean, max_chars=config.KAKAO_BUBBLE_LINE_CHARS, max_lines=config.KAKAO_MAX_BUBBLE_LINES,
        protect=list(hl) + list(em))
    return clean


def validate_dialogue(raw: dict, post: dict, comment_style_index: int = 0) -> tuple[dict | None, list[str]]:
    """LLM 원본 JSON 을 카톡 대화형 대본으로 검증·보정한다. 치명 오류가 있으면 (None, errors)."""
    if not isinstance(raw, dict):
        return None, ["응답이 JSON 객체가 아님"]
    errors: list[str] = []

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

    # 상대 이름(헤더·프로필 글자)
    chat_title = _clean(raw.get("chat_title") or "")
    tlo, thi = config.KAKAO_CHAT_TITLE_LEN
    if not (tlo <= len(chat_title) <= thi) or re.search(r"[<>()\[\]{}#~·/]", chat_title):
        errors.append(f"chat_title 은 {tlo}~{thi}자 상대 이름(기관·제도명, 예: 국민연금공단·건강보험공단)이어야 함: {chat_title!r}")

    # 알림 배너
    noti_raw = raw.get("noti") if isinstance(raw.get("noti"), dict) else {}
    noti_title = _clean(noti_raw.get("title") or "")
    noti_msg = _clean(noti_raw.get("msg") or "")
    noti_app = _clean(noti_raw.get("app") or "") or (f"{chat_title} · 지금" if chat_title else "생활콕 · 지금")
    if len(noti_app) > config.KAKAO_NOTI_APP_MAX_CHARS:
        noti_app = noti_app[: config.KAKAO_NOTI_APP_MAX_CHARS].strip()
    noti_time = _clean(noti_raw.get("time") or "") or config.KAKAO_NOTI_TIME_DEFAULT
    if not _NOTI_TIME_RE.match(noti_time):
        noti_time = config.KAKAO_NOTI_TIME_DEFAULT
    msg_hl = _clean(noti_raw.get("msg_hl") or "")
    if msg_hl and msg_hl not in noti_msg:
        msg_hl = ""
    errors.extend(noti_issues(noti_title, noti_msg))
    if noti_title:
        errors.extend(script_gen.pairing_issues(title, noti_title))

    # 말풍선 턴 5~6개
    raw_turns = raw.get("turns")
    if not isinstance(raw_turns, list) or not raw_turns:
        return None, ["turns 가 없음"]
    if len(raw_turns) < config.KAKAO_MIN_BODY_TURNS:
        errors.append(f"말풍선 턴이 {len(raw_turns)}개뿐(최소 {config.KAKAO_MIN_BODY_TURNS}개, 권장 {config.KAKAO_MAX_BODY_TURNS}개)")
    if len(raw_turns) > config.KAKAO_MAX_BODY_TURNS:
        raw_turns = raw_turns[: config.KAKAO_MAX_BODY_TURNS]

    turns: list[dict] = []
    first_raw_texts: list[str] = []
    repaired_acronyms: set[str] = set()   # 발화문에 영문 약어가 남아 한글 발음으로 고친 것(pron_map·locked_tokens 에 자동 반영)
    for ci, rc in enumerate(raw_turns):
        if not isinstance(rc, dict):
            errors.append(f"turns[{ci}] 형식 오류")
            continue
        speaker = _norm_speaker(rc.get("speaker"))
        if speaker not in KAKAO_SPEAKERS:
            errors.append(f"turns[{ci}] speaker 는 other(상대)|me(나) 중 하나여야 함: {rc.get('speaker')!r}")
            continue
        raw_tts = _clean(rc.get("tts_text") or "")
        if not raw_tts:
            errors.append(f"turns[{ci}] tts_text 비어 있음")
            continue
        raw_tts_orig = raw_tts
        raw_tts = repair_latin_speech(raw_tts)
        repaired_acronyms.update(a for a in config.KAKAO_LATIN_REPAIR if a in raw_tts_orig and a not in raw_tts)
        errors.extend(f"turns[{ci}] {e}" for e in turn_tts_issues(raw_tts, speaker))
        digit_text = speech.hangul_to_digits(raw_tts)
        spoken = speech.speech_text(digit_text)
        errors.extend(f"turns[{ci}] 발화형 {e}" for e in speech.speech_lint_issues(spoken))

        raw_lines = rc.get("lines")
        if isinstance(raw_lines, str):
            raw_lines = [raw_lines]
        if not isinstance(raw_lines, list) or not raw_lines:
            errors.append(f"turns[{ci}] lines 없음 — 말풍선 글자 1~{config.KAKAO_MAX_BUBBLE_LINES}줄")
            raw_lines = []
        hl_raw = rc.get("hl")
        hl_in = [str(x).strip() for x in hl_raw if str(x).strip()] if isinstance(hl_raw, list) else []
        em_raw = rc.get("em")
        if isinstance(em_raw, str):
            em_raw = [em_raw]
        em_in = [str(x).strip() for x in em_raw if str(x).strip()] if isinstance(em_raw, list) else []
        lines = _normalize_bubble_lines(raw_lines, hl_in[: config.KAKAO_MAX_HL], em_in[: config.KAKAO_MAX_EM])
        if lines:
            if len(lines) > config.KAKAO_MAX_BUBBLE_LINES:
                errors.append(f"turns[{ci}] 말풍선이 {len(lines)}줄 > {config.KAKAO_MAX_BUBBLE_LINES}줄")
            em_fit = [x for x in em_in if x and any(x in ln for ln in lines)][: config.KAKAO_MAX_EM]
            for ln in lines:
                if _nospace(ln) > config.KAKAO_BUBBLE_LINE_CHARS:
                    errors.append(f"turns[{ci}] 말풍선 줄이 너무 김({_nospace(ln)}자>{config.KAKAO_BUBBLE_LINE_CHARS}): {ln}")
                if _bubble_line_px(ln, em_fit) > 700:
                    errors.append(f"turns[{ci}] 말풍선 줄이 한 줄 폭(700px)을 넘어 잘림: {ln}")
        hl = [x for x in hl_in if x and any(x in ln for ln in lines)][: config.KAKAO_MAX_HL]
        em = [x for x in em_in if x and any(x in ln for ln in lines)][: config.KAKAO_MAX_EM]
        turns.append({
            "id": "t0_hook" if ci == 0 else f"t{ci}", "role": speaker, "speaker": speaker,
            "tts_text": spoken, "tts_hint": digit_text,
            "lines": lines, "hl": hl, "em": em,
        })
        if ci == 0:
            first_raw_texts.append(raw_tts)

    speakers = [t["speaker"] for t in turns]
    if speakers:
        if speakers[0] != "other":
            errors.append("turns[0] 은 상대(other)가 첫 훅 말풍선이어야 합니다")
        if "me" not in speakers:
            errors.append("나(me) 질문·리액션 턴이 최소 1개는 있어야 대화처럼 보입니다")
        for i in range(1, len(speakers)):
            if speakers[i] == "me" and speakers[i - 1] == "me":
                errors.append(f"turns[{i - 1}]·turns[{i}] 가 나(me) 연속 — 두 번 연속 노란 말풍선은 쓰지 마세요")

    # 아웃트로(하단 배너 + 마지막 발화)
    outro_raw = raw.get("outro") if isinstance(raw.get("outro"), dict) else {}
    outro_tts_orig = _clean(outro_raw.get("tts_text") or "")
    outro_tts_raw = repair_latin_speech(outro_tts_orig)
    repaired_acronyms.update(a for a in config.KAKAO_LATIN_REPAIR if a in outro_tts_orig and a not in outro_tts_raw)
    errors.extend(f"outro {e}" for e in outro_tts_issues(outro_tts_raw))
    outro_digit = speech.hangul_to_digits(outro_tts_raw)
    outro_spoken = speech.speech_text(outro_digit)
    errors.extend(f"outro 발화형 {e}" for e in speech.speech_lint_issues(outro_spoken))
    badge = _clean(outro_raw.get("badge") or "")
    big = _clean(outro_raw.get("big") or "")
    sub = _clean(outro_raw.get("sub") or "") or config.KAKAO_OUTRO_SUB_DEFAULT
    if not big:
        errors.append("outro.big 없음 — 아웃트로 배너에 크게 띄울 핵심 숫자 한 줄")
    else:
        if not re.search(r"\d", big):
            errors.append(f"outro.big 에 숫자·금액이 없음: {big!r}")
        big_nums, out_nums = _num_tokens(big), _num_tokens(outro_digit)
        verbatim = script_gen.norm_alnum(big) in script_gen.norm_alnum(outro_digit)
        nums_echo = bool(big_nums) and all(tok in out_nums for tok in big_nums)
        if not (verbatim or nums_echo):
            errors.append(f"outro.big 은 outro.tts_text 에 그대로 읽히는 말이어야 함: {big!r}")
        if _approx_px(big, 66) > 840:
            errors.append(f"outro.big 이 한 줄 폭(840px)을 넘어 잘림: {big!r} — 더 짧게")
    if badge and (_nospace(badge) > 14 or _approx_px(badge, 32) > 800):
        errors.append(f"outro.badge 가 너무 김(공백 제외 14자·800px 이내): {badge!r}")
    if config.KAKAO_OUTRO_MUST_CONTAIN not in sub:
        errors.append(f"outro.sub 에 '{config.KAKAO_OUTRO_MUST_CONTAIN}' 안내가 없음: {sub!r}")
    if _nospace(sub) > config.KAKAO_OUTRO_SUB_MAX_CHARS or _approx_px(sub, 35) > 980:
        errors.append(f"outro.sub 가 너무 김(공백 제외 {config.KAKAO_OUTRO_SUB_MAX_CHARS}자·980px 이내): {sub!r}")

    # 전체 발화 길이 상한(아웃트로 포함 300자)
    total = sum(len(t.get("tts_hint") or t.get("tts_text") or "") for t in turns) + len(outro_digit)
    if total > config.MAX_SCRIPT_TTS_CHARS:
        errors.append(
            f"대본 전체 발화 길이가 너무 김({total}자 > {config.MAX_SCRIPT_TTS_CHARS}자) — "
            "1.32배속 약 25~30초 안에 끝나야 합니다. 턴 길이를 줄여 다시 쓰세요"
        )

    # 훅 검사 — 첫 말풍선(0~3초 훅)
    hook_check = None
    if first_raw_texts:
        hook_check = hooks.score_hook(hooks.first_sentence(first_raw_texts[0]))
        errors.extend(hooks.hook_issues(first_raw_texts[0]))

    if errors:
        return None, errors

    topic = comments.topic_of(post, {"topic": raw.get("topic"), "hashtags": hashtags})
    comment_options = comments.normalize_comment_options(raw.get("comment_options"), topic)
    locked_raw = raw.get("locked_tokens")
    locked_tokens = ([str(x).strip() for x in locked_raw if str(x).strip()]
                     if isinstance(locked_raw, list) else [])
    pron_raw = raw.get("pron_map")
    pron_map = dict(pron_raw) if isinstance(pron_raw, dict) else {}
    # 코드가 영문 약어를 한글 발음으로 고쳤으면(IRP→아이알피) 검수 비교·locked 검사를 위해 pron_map 에 자동 등록.
    # (Whisper 는 '아이알피'를 'IRP' 로 적는다 — verify.alignment_check 가 pron_map 쌍을 같은 표기로 통일한다)
    for acr in sorted(repaired_acronyms):
        hangul = config.KAKAO_LATIN_REPAIR[acr]
        pron_map.setdefault(hangul, acr)
        if acr not in locked_tokens:
            locked_tokens.append(acr)

    script = {
        "template": "kakao",
        "youtube_title": title,
        "description_lines": dlines,
        "hashtags": hashtags,
        "topic": topic,
        "comment_options": comment_options,
        "hook_check": hook_check,
        "chat_title": chat_title,
        "chat_badge": config.KAKAO_CHAT_BADGE,
        "noti": {"app": noti_app, "time": noti_time, "title": noti_title, "msg": noti_msg, "msg_hl": msg_hl},
        "turns": turns,
        "outro": {
            "id": "outro", "role": "other", "speaker": "other",
            "tts_text": outro_spoken, "tts_hint": outro_digit,
            "badge": badge, "big": big, "sub": sub,
        },
        "locked_tokens": locked_tokens,
        "pron_map": pron_map,
    }
    comment = comments.build_comment(post, script, comment_style_index)
    script["comment"] = comment
    script["comment_text"] = comment["text"]
    script["comment_style"] = comment["style"]
    return script, []


# ---------------------------------------------------------------- 발화 목록
def dialogue_turns(script: dict) -> list[dict]:
    """말풍선 턴 + 아웃트로 턴을 발화 순서대로 돌려준다(총 6~7턴)."""
    turns = list(script.get("turns") or [])
    outro = script.get("outro")
    if isinstance(outro, dict) and outro:
        turns = turns + [outro]
    return turns


def tts_texts(script: dict) -> list[str]:
    return [str(t.get("tts_text") or "") for t in dialogue_turns(script)]


def tts_hints(script: dict) -> list[str]:
    return [str(t.get("tts_hint") or t.get("tts_text") or "") for t in dialogue_turns(script)]


def speakers(script: dict) -> list[str]:
    return [str(t.get("speaker") or "other") for t in dialogue_turns(script)]


def voice_tag() -> str:
    return "+".join(config.KAKAO_SPEAKER_VOICES[k] for k in KAKAO_SPEAKERS)


def pause_mode() -> str:
    return "kakao_multispeaker"


def build_multispeaker_parts(script: dict) -> list[tuple[str, str]]:
    """[(speaker_label, spoken_text), ...] — 라벨: other→'상대'(Zephyr), me→'나'(Puck)."""
    out: list[tuple[str, str]] = []
    for t in dialogue_turns(script):
        sp = t.get("speaker") if t.get("speaker") in config.KAKAO_SPEAKER_LABELS else "other"
        out.append((config.KAKAO_SPEAKER_LABELS[sp], speech.speech_text(str(t.get("tts_text") or ""))))
    return out


def preflight_lint(script: dict) -> list[str]:
    """TTS 직전 하드 린트(0원) — 발화형 문자·턴 길이·전체 300자 상한."""
    issues: list[str] = []
    total = 0
    turns = dialogue_turns(script)
    for i, t in enumerate(turns):
        sp = t.get("speaker") or "other"
        spoken = str(t.get("tts_text") or "")
        hint = str(t.get("tts_hint") or spoken)
        for e in speech.speech_lint_issues(spoken):
            issues.append(f"turn[{i}] 발화형 {e}")
        if t.get("id") == "outro" or t is turns[-1]:
            if len(hint) > config.KAKAO_OUTRO_MAX_CHARS:
                issues.append(f"turn[{i}] 아웃트로 길이 {len(hint)}자 > {config.KAKAO_OUTRO_MAX_CHARS}자")
        else:
            lo = config.KAKAO_ME_TURN_MIN_CHARS if sp == "me" else config.KAKAO_TURN_MIN_CHARS
            if len(hint) < lo or len(hint) > config.KAKAO_TURN_MAX_CHARS:
                issues.append(f"turn[{i}] 길이 {len(hint)}자 — {lo}~{config.KAKAO_TURN_MAX_CHARS}자")
        total += len(hint)
    if total > config.MAX_SCRIPT_TTS_CHARS:
        issues.append(f"전체 발화 길이 {total}자 > {config.MAX_SCRIPT_TTS_CHARS}자")
    return issues


# ---------------------------------------------------------------- 프롬프트
def build_prompt(post: dict, prev_errors: list[str] | None = None) -> str:
    summary = "\n".join(f"- {s}" for s in (post.get("summary") or []))
    body = (post.get("body_text") or "")[:3600]
    banned = ", ".join(config.PLAIN_LANGUAGE_BANNED_TERMS)
    ambig = " / ".join(config.AMBIGUOUS_SHORTHAND_PHRASES)
    tlo, thi = config.TITLE_TARGET_CHARS
    hook_good = " / ".join(f'"{x}"' for x in config.HOOK_GOOD_EXAMPLES)
    hook_bad = " / ".join(f'"{x}"' for x in config.HOOK_BAD_EXAMPLES)
    dry_endings = "·".join(f"~{x}" for x in config.BANNER_DRY_ENDINGS)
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
        ' "topic": "이 글의 핵심 주제어(10자 이내, 예: 국민연금)",\n'
        ' "comment_options": ["댓글 선택형 질문에 쓸 갈림길 A(14자 이내)", "갈림길 B(14자 이내)"],\n'
        ' "chat_title": "카톡 상대 이름(기관·제도명 2~12자, 예: 건강보험공단, 국민연금공단)",\n'
        ' "noti": {"title": "알림 배너 제목(0.5초 훅, 공백 제외 6~18자, 알림 박스 한 줄 폭 780px 이내, 예: 퇴직 후 건강보험료 0원 만드는 법)",\n'
        '          "msg": "알림 내용 한 줄(공백 제외 22자 이내, 예: 소득 2,000만 원 이하라면 피부양자 0원!)",\n'
        '          "msg_hl": "msg 중 빨간 글씨로 강조할 핵심 구절 하나(문자 그대로, 예: 피부양자 0원)",\n'
        '          "app": "알림 앱 이름 줄(예: 건강보험공단 · 지금)", "time": "오후 7:02"},\n'
        ' "turns": [\n'
        '   {"speaker": "other", "tts_text": "첫 훅 말풍선: 상대가 던지는 0~3초 훅 1문장(20~45자)", "lines": ["말풍선 1줄", "말풍선 2줄"], "hl": ["노란 형광 강조어"], "em": ["빨간 큰 글씨로 강조할 숫자·금액 1개"]},\n'
        '   {"speaker": "me", "tts_text": "나의 짧은 질문·리액션 1문장(8~40자, 반말 구어체, 예: 에이, 퇴직하면 무조건 비싸게 내는 거 아니야?)", "lines": ["말풍선 1~2줄"], "hl": [], "em": []},\n'
        '   {"speaker": "other", ...}, {"speaker": "me", ...}, {"speaker": "other", ...}, {"speaker": "other", ...}\n'
        ' ],\n'
        ' "outro": {"tts_text": "아웃트로 1~2문장: 핵심 숫자 한 줄 + 프로필 생활콕 안내(62자 이내, 예: 2027년 건강보험료율은 7.19% 동결! 더 자세한 조건은 프로필 생활콕에서 확인하세요.)",\n'
        '           "badge": "아웃트로 배지(14자 이내, 예: 2027년 건강보험료율)", "big": "tts_text 에 그대로 읽히는 핵심 숫자 한 줄(숫자 필수, 66px 한 줄)",\n'
        '           "sub": "프로필 생활콕 안내 한 줄(공백 제외 26자 이내, 예: 더 자세한 조건은 프로필 생활콕에서 확인하세요)"},\n'
        ' "locked_tokens": ["대본에 나오는 고유명사·약어의 TTS 표기 — 없으면 []"],\n'
        ' "pron_map": {}\n'
        '}'
    )
    tts_rules = f"""[카톡 대화체 필수 규칙]
1) turns 는 말풍선 5~6개(권장 6개): 상대(other) 말풍선 안에서 0~3초 훅을 던지고, 나(me)는 짧게 되묻거나 놀라는 리액션을 한다. 아웃트로(outro)는 시스템이 아니라 네가 쓰는 마지막 1턴이다.
2) speaker 규칙: turns[0] 은 반드시 "other". "me" 는 최소 1개, 연속으로 두 번 쓰지 않는다(예: other-me-other-me-other-other). 보통 other 4개 + me 2개.
3) 말투: "other" 는 정보를 알려 주는 상대(존댓말 구어체), "me" 는 궁금한 사람의 짧은 질문·리액션(반말 구어체: "에이, 그건 아니잖아?", "진짜 얼마나 내는데?"). 실제 카카오톡 대화처럼 짧고 자연스럽게.
4) 1컷 1문장: 모든 턴(me 포함)은 문장 부호(. ? !)가 맨 끝에 딱 1개여야 한다. 중간에 . ? ! 를 또 쓰면 반려된다(예: "진짜야? 얼마나 주는데?" 금지 → "진짜 얼마나 주는데?" 처럼 한 문장만). 상대(other) 턴 20~45자(하드 50자), 나(me) 턴 8~40자(하드 50자), 아웃트로 1~2문장 62자 이내.
5) 전체 발화 길이(아웃트로 포함, 공백·기호 포함) 300자 이내. 숫자 토큰은 한 컷 3개 이하(2개 이하 권장) — 금액은 "1,800만 원"처럼 만·억 단위로 줄여 1~2토큰으로 쓴다("18,387,000원" 같은 긴 숫자 금지). 쉼표는 숫자 안 쉼표를 빼고 컷당 1개 이하.
6) 금액·날짜·비율·법적 수치는 아라비아 숫자 그대로(%·℃ 기호 포함). 한글 수사(이십이칠년, 삼 년간, 십 퍼센트, 오십) 금지. 관용 수량사(한 명, 두 가지)는 허용.
7) 금지 문자: 영문자, 괄호()[]{{}}, 따옴표, ~ · → / (문장 끝 제외), 이모지, 마크다운, <태그>. 영문 약어는 한글 발음으로(IRP→아이알피, ISA→아이에스에이), 범위는 ~ 대신 "30%에서 50%"처럼 쓴다.
8) lines: 말풍선 화면 글자 1~3줄, 한 줄 공백 제외 16자 이내. 숫자는 화면에도 아라비아 숫자 그대로 쓴다. hl 은 lines 안에 글자 그대로 있는 강조어 1~2개(노란 형광), em 은 lines 안에 있는 가장 강조할 숫자·금액 1개(빨간 큰 글씨). 없으면 [].
9) noti.title 은 알림 배지의 0.5초 훅: 공백 제외 6~{config.KAKAO_NOTI_TITLE_MAX_CHARS}자 이내(짧을수록 좋다, 예: "퇴직 후 건강보험료 0원 만드는 법"), 숫자·기한·이득·경고·질문 중 하나가 보여야 하고, 건조한 명사형 끝맺음({dry_endings}) 금지. youtube_title 과 판박이 복붙 금지. noti.msg 는 공백 제외 22자 이내 핵심 조건·숫자 한 줄, msg_hl 은 msg 안에 글자 그대로 있는 강조 구절.
10) outro.tts_text 에는 '프로필 생활콕' 안내가 반드시 들어간다. outro.big 은 outro.tts_text 안에 글자 그대로 복사해 들어 있는 핵심 숫자 구절(숫자 표기까지 똑같이 — 바꿔 쓰면 반려). outro.big 은 66px 한 줄에 들어가야 하므로 짧게(예: "7.19% 동결!"). outro.sub 에도 '생활콕' 이 들어간다.
11) 글에 있는 숫자·기한·대상만 정확히 쓰고, 글에 없는 사실은 절대 만들지 마세요. 과장·낚시('충격', '무조건', '역대급') 금지."""
    example = (
        '{"youtube_title":"퇴직 후 건강보험료 0원 만드는 법! 2027년 보험료 줄이는 꿀팁",'
        '"description_lines":["퇴직 후 건강보험료 0원으로 줄이는 방법","임의계속가입 36개월 반값 조건"],'
        '"hashtags":["#건강보험료","#퇴직후건강보험","#피부양자"],"topic":"퇴직 후 건강보험료",'
        '"comment_options":["피부양자 등록","임의계속가입"],"chat_title":"건강보험공단",'
        '"noti":{"title":"퇴직 후 건강보험료 0원 만드는 법","msg":"소득 2,000만 원 이하라면 피부양자 0원!",'
        '"msg_hl":"피부양자 0원","app":"건강보험공단 · 지금","time":"오후 7:02"},'
        '"turns":['
        '{"speaker":"other","tts_text":"퇴직하고 건강보험료 0원이나 반값으로 줄이는 법 알고 계셨나요?",'
        '"lines":["퇴직하고 건강보험료 0원이나","반값으로 줄이는 법","알고 계셨나요?"],"hl":["반값"],"em":["0원"]},'
        '{"speaker":"me","tts_text":"에이, 퇴직하면 무조건 비싸게 내는 거 아니야?",'
        '"lines":["에이, 퇴직하면 무조건","비싸게 내는 거 아니야?"],"hl":[],"em":[]},'
        '{"speaker":"other","tts_text":"소득 2,000만 원 이하라면 가족 피부양자로 보험료 0원이에요!",'
        '"lines":["소득 2,000만 원 이하라면","가족 피부양자로","보험료 0원이에요!"],"hl":[],"em":["0원"]},'
        '{"speaker":"me","tts_text":"2,000만 원 넘으면 어떡해요?","lines":["2,000만 원 넘으면","어떡해요?"],"hl":[],"em":[]},'
        '{"speaker":"other","tts_text":"임의계속가입 신청하면 36개월간 반값만 내면 돼요.",'
        '"lines":["임의계속가입 신청하면","36개월간 반값만 내면 돼요."],"hl":[],"em":["36개월"]},'
        '{"speaker":"other","tts_text":"단, 첫 지역보험료 납부기한에서 2개월 지나기 전에 꼭 신청하세요!",'
        '"lines":["첫 지역보험료 납부기한에서","2개월 지나기 전에 꼭 신청하세요!"],"hl":["첫 지역보험료 납부기한"],"em":["2개월"]}'
        '],'
        '"outro":{"tts_text":"2027년 건강보험료율은 7.19% 동결! 더 자세한 조건은 프로필 생활콕에서 확인하세요.",'
        '"badge":"2027년 건강보험료율","big":"7.19% 동결!","sub":"더 자세한 조건은 프로필 생활콕에서 확인하세요"},'
        '"locked_tokens":[],"pron_map":{}}'
    )

    rules = f"""규칙:
1) youtube_title: 초등학생도 바로 이해하는 일상어 클릭형, 공백 포함 {tlo}~{thi}자(#Shorts 제외, {config.TITLE_MIN_CHARS}~{config.TITLE_MAX_CHARS}자), 모바일 잘림선 앞 {config.TITLE_MOBILE_CHARS}자 안에 핵심 숫자·대상이 다 보이게. 행정 용어 금지: {banned}. 축약 금지: {ambig}. 글에 없는 숫자·사실 금지.
   · 건조한 명사형 끝맺음 금지({title_dry_endings}) — '~안내·~확인·~정리·~상황·~혜택'으로 밋밋하게 끝나면 반려·재생성됩니다.
   · 제목에는 숫자·기한 또는 손실 회피·경고·행동 촉구 신호어(손해·놓치·못 받·날아·깎·터지·주의·마감·전·모르·그냥·안 하면·꼭·이것만·왜·?)가 최소 1개 있어야 합니다(없으면 반려). 과장·낚시 금지(허위·과장·수익화·법적 위험 0%): {title_clickbait}.
   · 제목 Before/After: {title_pairs}
   좋은 예: "12월 31일 마감! 고향사랑기부제 10만 원 내면 13만 원 돌려받는 법"
2) description_lines 는 딱 2줄(각 40자 이내). 검색창에 칠 핵심 검색어(제도 이름·대상·숫자·기한)를 넣어 '이 영상이 무엇을 주는지'를 두 줄 안에 보여 주세요.
3) turns[0] 의 첫 문장은 0~3초 '훅'입니다. 인사·자기소개·"이번 영상에서는 ~알아보겠습니다" 같은 예고로 시작하지 말고 바로 본론 훅으로. 첫 문장에는 숫자·기한(구체성)과 '안 챙기면 손해·놓치면 못 받는·지나면 사라지는' 같은 손익 표현, '~시나요?·아셨나요?' 같은 질문을 함께 넣어 훅 점수 45점을 넘기세요. 좋은 예: {hook_good} / 나쁜 예(반려): {hook_bad}
4) comment_options: 영상 주제에서 나오는 실제 갈림길 두 가지를 A, B 선택지로.
5) 금지: 글에 없는 추측·과장, 이모지, "구독·좋아요" 문구.
6) 반드시 아래 키만 가진 JSON 객체 하나만, 코드 펜스·설명 없이 출력하세요."""

    err_block = ""
    if prev_errors:
        err_block = "\n[이전 응답의 오류 — 반드시 고쳐 다시 출력]\n" + "\n".join(f"- {e}" for e in prev_errors[:14]) + "\n"
    return f"""당신은 생활밀착 정보 블로그 '생활콕(koktip.com)'의 유튜브 쇼츠 채널 '생콕(@saengkok)' 대본 작가입니다.
아래 블로그 글 하나를 카카오톡 대화형 2인 대화 쇼츠(말풍선 5~6개 + 아웃트로 1턴, 약 25~30초, 전체 발화 {config.MAX_SCRIPT_TTS_CHARS}자 이내) 대본으로 압축하세요.
출력은 반드시 아래 키만 가진 JSON 객체 하나만, 코드 펜스·설명 없이.

{schema}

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


def generate_dialogue(post: dict, llm_call=None, attempts: int | None = None,
                      comment_style_index: int = 0, log=print) -> tuple[dict, dict]:
    """카톡 대화형 대본 1편 — 대본 게이트 통과까지 최대 LLM_ATTEMPTS(5)회, 429 한도면 즉시 중단."""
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
            log(f"[kakao] attempt {attempt}: {reason}")
            if all_quota or quota_streak >= config.LLM_QUOTA_STREAK_LIMIT:
                break
            continue
        quota_streak = 0
        raw = script_gen.extract_json(res.get("text") or "")
        if raw is None:
            prev_errors = ["응답이 올바른 JSON 이 아님"]
            tried.append({"attempt": attempt, "ok": False, "error": prev_errors[0]})
            log(f"[kakao] attempt {attempt}: JSON 파싱 실패")
            continue
        script, errors = validate_dialogue(raw, post, comment_style_index=comment_style_index)
        if script is not None:
            trace = {"provider": res.get("provider"), "model": res.get("model"), "attempts": attempt,
                     "errors_seen": [t.get("error") for t in tried if t.get("error")]}
            script["_meta"] = trace
            hc = script.get("hook_check") or {}
            log(f"[kakao] ok via {res.get('provider')}/{res.get('model')} attempt {attempt}: "
                f"turns={len(script['turns'])}+1 chars={sum(len(t) for t in tts_hints(script))}/{config.MAX_SCRIPT_TTS_CHARS} "
                f"title={script['youtube_title']!r} hook={hooks.format_score(hc) if hc else 'n/a'} "
                f"comment_style={script.get('comment_style')}")
            return script, trace
        prev_errors = errors
        tried.append({"attempt": attempt, "ok": False, "error": "; ".join(errors)[:300]})
        log(f"[kakao] attempt {attempt} 검증 실패: {errors[:5]}")
    detail = "; ".join(str(e) for e in prev_errors)[:800]
    raise script_gen.ScriptGenerationError(f"대본 생성 실패({attempt}회 시도 후 중단): {detail}")


# ---------------------------------------------------------------- 오디오·타임라인
def _quiet_runs(fdb: np.ndarray, thr_db: float, min_len_s: float) -> list[tuple[float, float]]:
    q = fdb <= thr_db
    runs: list[tuple[float, float]] = []
    i, n = 0, len(q)
    while i < n:
        if q[i]:
            j = i
            while j < n and q[j]:
                j += 1
            if (j - i) * 0.01 >= min_len_s:
                runs.append((i * 0.01, j * 0.01))
            i = j
        else:
            i += 1
    return runs


def refine_turn_spans(wav_1x: str | Path, spans: list[dict], dur: float | None = None, *,
                      thr_db: float = config.ANCHOR_DB, min_gap_s: float = 0.35,
                      search_s: float = 1.2, log=print) -> list[dict] | None:
    """Whisper 단어 시각 spans → 1.0x 오디오의 긴 무음(≤-42dB·≥0.35s) 경계로 스냅.

    Whisper 단어 시각 글리치(다음 턴 첫 단어가 앞 턴 끝과 겹침)를 실제 쉼 경계로 바로잡는다(샘플 2탄 refine_align).
    근처에 긴 무음이 없으면 None(호출자가 Whisper spans 그대로 사용).
    """
    if len(spans) < 2:
        return None
    x = verify.decode_mono(wav_1x, config.FS)
    dur_total = len(x) / config.FS if dur is None else float(dur)
    fdb = verify.to_db(verify.rms_frames(x, config.FS, 10))
    runs = _quiet_runs(fdb, thr_db, min_gap_s)
    if not runs:
        return None
    gaps: list[tuple[int, float, float]] = []
    used: set[int] = set()
    for k in range(len(spans) - 1):
        mid = (float(spans[k]["end"]) + float(spans[k + 1]["start"])) / 2.0
        cands = sorted((abs((a + b) / 2.0 - mid), idx, a, b)
                       for idx, (a, b) in enumerate(runs) if idx not in used)
        pick = next((c for c in cands if c[0] <= search_s), None)
        if pick is None:
            log(f"[kakao] refine: 경계 {k}→{k + 1} 근처(mid={mid:.2f}s)에 긴 무음 없음 → Whisper 시각 사용")
            return None
        _, idx, a, b = pick
        used.add(idx)
        gaps.append((k, a, b))
    if any(gaps[i][2] > gaps[i + 1][1] for i in range(len(gaps) - 1)):
        return None
    refined: list[dict] = []
    for i, sp in enumerate(spans):
        start = 0.0 if i == 0 else gaps[i - 1][2]
        end = min(float(sp["end"]), dur_total) if i == len(spans) - 1 else gaps[i][1]
        refined.append({
            "index": i, "start": round(start, 3), "end": round(end, 3),
            "whisper_start": float(sp["start"]), "whisper_end": float(sp["end"]),
            "matched_ratio": sp.get("matched_ratio", 1.0),
        })
    if any(r["end"] <= r["start"] + 0.1 for r in refined):
        return None
    for i in range(len(refined) - 1):
        if refined[i]["end"] > refined[i + 1]["start"] + 1e-6:
            return None
    log("[kakao] refine: " + ", ".join(f"t{r['index'] + 1} {r['start']:.2f}-{r['end']:.2f}s" for r in refined))
    return refined


def build_timeline(spans: list[dict], dur_voice_1x: float, *, speed: float | None = None,
                   lead: float | None = None, tail: float | None = None) -> dict:
    """1.0x 턴 spans → 1.32x 타임라인(말풍선 appear/발화 시각·알림 in/out·아웃트로 appear)."""
    speed = float(speed if speed is not None else config.KAKAO_SPEED)
    lead = float(config.KAKAO_LEAD if lead is None else lead)
    tail = float(config.KAKAO_TAIL if tail is None else tail)
    turns = []
    for i, sp in enumerate(spans):
        speech_start = lead + float(sp["start"]) / speed
        speech_end = lead + float(sp["end"]) / speed
        appear = max(0.05, speech_start - config.KAKAO_ANTICIPATE)
        turns.append({"index": i, "speech_start": round(speech_start, 3), "speech_end": round(speech_end, 3),
                      "appear": round(appear, 3)})
    dur_132 = float(dur_voice_1x) / speed
    total = lead + dur_132 + tail
    ni0, ni1 = config.KAKAO_NOTI_IN
    no0 = round(max(0.6, turns[0]["speech_end"] - config.KAKAO_NOTI_OUT_BEFORE), 3)
    return {
        "fps": config.FPS, "lead": round(lead, 3), "tail": round(tail, 3), "total": round(total, 3),
        "speed": speed, "duration_1.0x": round(float(dur_voice_1x), 3), "duration_1.32x": round(dur_132, 3),
        "turns": turns, "outro_appear": turns[-1]["appear"],
        "noti_in": [ni0, ni1], "noti_out": [no0, round(no0 + config.KAKAO_NOTI_OUT_SEC, 3)],
        "sfx": dict(config.KAKAO_SFX_PEAKS),
    }


# ---------------------------------------------------------------- 효과음·최종 오디오
def sfx_pop(sr: int = config.KAKAO_AUDIO_SR, dur: float = 0.085) -> np.ndarray:
    """카톡 말풍선 팝 — 짧은 사인 하강(920→380Hz) + 아주 짧은 노이즈 클릭(샘플 2탄)."""
    n = int(sr * dur)
    t = np.arange(n) / sr
    f = 920 * (380 / 920) ** (t / dur)
    ph = 2 * np.pi * np.cumsum(f) / sr
    env = np.exp(-t / 0.022) * (1 - np.exp(-t / 0.002))
    body = np.sin(ph) * env
    rng = np.random.default_rng(7)
    click = rng.standard_normal(n) * np.exp(-t / 0.003) * 0.25
    x = body + click
    return x / np.max(np.abs(x))


def sfx_ding(sr: int = config.KAKAO_AUDIO_SR, dur: float = 0.55) -> np.ndarray:
    """알림 팝업 딩 — 1320Hz + 1980Hz 종소리 감쇠."""
    n = int(sr * dur)
    t = np.arange(n) / sr
    env = np.exp(-t / 0.13) * (1 - np.exp(-t / 0.003))
    x = 0.72 * np.sin(2 * np.pi * 1318.5 * t) + 0.28 * np.sin(2 * np.pi * 1975.5 * t + 0.4)
    x = x * env
    return x / np.max(np.abs(x))


def sfx_chime(sr: int = config.KAKAO_AUDIO_SR, dur: float = 0.75) -> np.ndarray:
    """아웃트로 배너 — 짧은 3음 아르페지오(도-미-솔)."""
    n = int(sr * dur)
    x = np.zeros(n)
    for k, (f, st) in enumerate([(1046.5, 0.0), (1318.5, 0.09), (1568.0, 0.18)]):
        i0 = int(st * sr)
        tt = np.arange(n - i0) / sr
        tone = np.sin(2 * np.pi * f * tt) * np.exp(-tt / 0.16) * (1 - np.exp(-tt / 0.002))
        x[i0:] += tone * (0.8 if k < 2 else 1.0)
    return x / np.max(np.abs(x))


def _add_at(buf: np.ndarray, sig: np.ndarray, at_sec: float, peak: float, sr: int) -> None:
    i0 = int(round(at_sec * sr))
    if i0 >= len(buf):
        return
    seg = sig[: len(buf) - i0] * peak
    buf[i0:i0 + len(seg)] += seg


def write_wav_stereo(path: str | Path, x: np.ndarray, sr: int = config.KAKAO_AUDIO_SR) -> None:
    pcm = np.clip(x, -1.0, 1.0)
    stereo = np.repeat((pcm * 32700).astype(np.int16)[:, None], 2, axis=1).reshape(-1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(stereo.tobytes())


def build_final_audio(voice_132_wav: str | Path, timeline: dict, out_path: str | Path,
                      *, sr: int = config.KAKAO_AUDIO_SR) -> dict:
    """1.32x 음성 + lead/tail 여유 + 팝/딩/차임 효과음 → 최종 스테레오 WAV."""
    voice = verify.decode_mono(voice_132_wav, sr).astype(np.float32)
    peak = float(np.max(np.abs(voice))) or 1.0
    voice = voice * (10 ** (config.KAKAO_VOICE_PEAK_DB / 20.0) / peak)
    total = float(timeline["total"])
    n_total = int(round(total * sr))
    buf = np.zeros(n_total, dtype=np.float32)
    i_lead = int(round(float(timeline["lead"]) * sr))
    n = min(len(voice), n_total - i_lead)
    if n > 0:
        buf[i_lead:i_lead + n] += voice[:n]
    peaks = timeline.get("sfx") or config.KAKAO_SFX_PEAKS
    sfx = np.zeros(n_total, dtype=np.float32)
    _add_at(sfx, sfx_ding(sr), 0.05, float(peaks.get("ding", 0.055)), sr)
    turns = timeline["turns"]
    for t in turns[:-1]:            # 말풍선 팝(아웃트로 턴 제외)
        _add_at(sfx, sfx_pop(sr), float(t["appear"]), float(peaks.get("pop", 0.050)), sr)
    _add_at(sfx, sfx_chime(sr), float(timeline["outro_appear"]), float(peaks.get("chime", 0.050)), sr)
    buf = buf + sfx
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    write_wav_stereo(out, buf, sr)
    return {"path": str(out), "seconds": round(n_total / sr, 3), "peak": round(float(np.max(np.abs(buf))), 4),
            "sfx_peaks": peaks}


# ---------------------------------------------------------------- HTML
def _mark_spans(line: str, hl: list[str], em: list[str]) -> list[tuple[int, int, str]]:
    spans: list[tuple[int, int, str]] = []

    def overlaps(a: int, b: int) -> bool:
        return any(not (b <= s[0] or a >= s[1]) for s in spans)

    for kind, words in (("em", em), ("hl", hl)):
        for w in words:
            if not w:
                continue
            start = 0
            while True:
                i = line.find(w, start)
                if i < 0:
                    break
                if not overlaps(i, i + len(w)):
                    spans.append((i, i + len(w), kind))
                start = i + len(w)
    spans.sort()
    return spans


def bubble_html(lines: list[str], hl: list[str], em: list[str]) -> str:
    """말풍선 HTML — 줄마다 `<br>`, hl→노란 형광(`.hl`), em→빨간 큰 글씨(`.red.big`)."""
    out_lines: list[str] = []
    for ln in lines or []:
        spans = _mark_spans(ln, hl or [], em or [])
        buf: list[str] = []
        pos = 0
        for a, b, kind in spans:
            buf.append(_esc(ln[pos:a]))
            cls = "red big" if kind == "em" else "hl"
            buf.append(f'<span class="{cls}">{_esc(ln[a:b])}</span>')
            pos = b
        buf.append(_esc(ln[pos:]))
        out_lines.append("".join(buf))
    return "<br>".join(out_lines)


def noti_msg_html(msg: str, msg_hl: str) -> str:
    msg = str(msg or "")
    if msg_hl and msg_hl in msg:
        i = msg.find(msg_hl)
        return _esc(msg[:i]) + f"<b>{_esc(msg_hl)}</b>" + _esc(msg[i + len(msg_hl):])
    return _esc(msg)


def outro_big_html(big: str) -> str:
    """outro.big 의 숫자 토큰을 노란 강조(`span.num`)로 감싼다."""
    big = str(big or "")
    out: list[str] = []
    pos = 0
    for m in _NUM_WRAP_RE.finditer(big):
        out.append(_esc(big[pos:m.start()]))
        out.append(f'<span class="num">{_esc(m.group(0))}</span>')
        pos = m.end()
    out.append(_esc(big[pos:]))
    return "".join(out)


def build_tl_js(script: dict, timeline: dict) -> dict:
    """브라우저 `initTimeline(tl)` 에 넘기는 페이지 타임라인(턴 등장·읽음 시각 포함)."""
    turns = script.get("turns") or []
    tl_turns = timeline["turns"]
    unread: dict[str, float] = {}
    for i, t in enumerate(turns):
        if t.get("speaker") == "me":
            nxt = tl_turns[i + 1]["appear"] if i + 1 < len(tl_turns) else tl_turns[-1]["appear"]
            unread[str(i)] = nxt
    return {
        "turns": [{"appear": t["appear"], "speech_end": t["speech_end"]} for t in tl_turns],
        "noti_in": timeline["noti_in"], "noti_out": timeline["noti_out"],
        "outro_appear": timeline["outro_appear"], "unread": unread,
    }


def build_html(script: dict, timeline: dict, date_str: str | None = None) -> str:
    """kakao_template.html 에 대본·타임라인을 채워 video.html 문자열을 만든다."""
    tpl = Path(config.KAKAO_TEMPLATE_HTML).read_text(encoding="utf-8")
    turns = script.get("turns") or []
    chat_title = str(script.get("chat_title") or "생활콕")
    avatar = chat_title[:1]
    noti = script.get("noti") or {}
    outro = script.get("outro") or {}
    cur_time = str(noti.get("time") or config.KAKAO_NOTI_TIME_DEFAULT)
    rows: list[str] = []
    first_other_seen = False
    for i, t in enumerate(turns):
        bub = bubble_html(t.get("lines") or [], t.get("hl") or [], t.get("em") or [])
        if t.get("speaker") == "me":
            cur_time = _time_next(cur_time)
            rows.append(
                f'      <div class="row right" id="row{i}">\n'
                f'        <div class="meta"><span class="unread" id="unread{i}">1</span>'
                f'<span class="t">{_esc(cur_time)}</span></div>\n'
                f'        <div class="bub yellow">{bub}</div>\n'
                f'      </div>'
            )
        else:
            name_html = ""
            if not first_other_seen:
                name_html = f'<div class="name">{_esc(chat_title)}</div>\n          '
                first_other_seen = True
            rows.append(
                f'      <div class="row" id="row{i}">\n'
                f'        <div class="pf">{_esc(avatar)}</div>\n'
                f'        <div class="col">\n          {name_html}<div class="bub white">{bub}</div>\n        </div>\n'
                f'      </div>'
            )
    badge = str(outro.get("badge") or "")
    badge_html = (f'<div class="ob-badge">{_esc(badge)}</div>' if badge
                  else '<div class="ob-badge empty"></div>')
    font_dir = str(Path(config.KAKAO_FONT_DIR).resolve()).replace("\\", "/")
    repl = {
        "__FONT_DIR__": font_dir,
        "__NOTI_APP__": _esc(noti.get("app") or f"{chat_title} · 지금"),
        "__NOTI_TIME__": _esc(noti.get("time") or config.KAKAO_NOTI_TIME_DEFAULT),
        "__NOTI_TITLE__": _esc(noti.get("title") or ""),
        "__NOTI_MSG__": noti_msg_html(str(noti.get("msg") or ""), str(noti.get("msg_hl") or "")),
        "__CHAT_TITLE__": _esc(chat_title),
        "__CHAT_BADGE__": _esc(script.get("chat_badge") or config.KAKAO_CHAT_BADGE),
        "__DAYCHIP__": _esc(daychip_text(date_str)),
        "__ROWS_HTML__": "\n".join(rows),
        "__OUTRO_BADGE__": badge_html,
        "__OUTRO_BIG__": outro_big_html(str(outro.get("big") or "")),
        "__OUTRO_SUB__": _esc(outro.get("sub") or config.KAKAO_OUTRO_SUB_DEFAULT),
    }
    for k, v in repl.items():
        tpl = tpl.replace(k, v)
    return tpl


# ---------------------------------------------------------------- 프레임 렌더(Playwright)
def _ensure_syslibs_path() -> None:
    """로컬 개발 환경 전용: .syslibs 의 X11/nspr 라이브러리를 LD_LIBRARY_PATH 에 추가(없으면 무시)."""
    here = Path(__file__).resolve()
    bases = list(here.parents) + [Path.cwd()]
    for base in bases:
        lib = base / ".syslibs" / "root" / "usr" / "lib" / "x86_64-linux-gnu"
        if lib.is_dir():
            cur = os.environ.get("LD_LIBRARY_PATH") or ""
            if str(lib) not in cur.split(":"):
                os.environ["LD_LIBRARY_PATH"] = str(lib) + (":" + cur if cur else "")
            return


def _launch_chromium(p, *, log=print):
    """Chromium 실행 — 브라우저가 없으면 그 자리에서 설치한다.

    GitHub Actions 워크플로(짧은 publish)는 이 피클 계정의 GitHub App 에 workflows 파일 쓰기 권한이 없어
    직접 고칠 수 없다. 그래서 requirements.txt 의 playwright 패키지 설치만으로 동작하도록,
    첫 렌더 시 Chromium 이 없으면 `python -m playwright install chromium`(필요 시 --with-deps)을 실행한다.
    """
    args = ["--font-render-hinting=none"]
    try:
        return p.chromium.launch(args=args)
    except Exception as e:  # noqa: BLE001
        log(f"[kakao] chromium 실행 실패 → 브라우저 설치 시도: {str(e)[:160]}")
    for cmd, note in (([sys.executable, "-m", "playwright", "install", "chromium"], "install"),
                      ([sys.executable, "-m", "playwright", "install", "--with-deps", "chromium"], "install --with-deps")):
        r = subprocess.run(cmd, capture_output=True, text=True)
        log(f"[kakao] playwright {note} rc={r.returncode}")
        try:
            return p.chromium.launch(args=args)
        except Exception as e:  # noqa: BLE001
            log(f"[kakao] chromium 실행 재실패({note}): {str(e)[:160]}")
    raise RuntimeError("Playwright Chromium 을 실행하지 못했습니다 — `python -m playwright install --with-deps chromium` 필요")


def render_frames(html_path: str | Path, tl_js: dict, frames_dir: str | Path, *, log=print) -> dict:
    """Playwright Chromium 으로 `setTime(t)` 를 30fps 로 구동해 JPEG 프레임을 뽑는다."""
    _ensure_syslibs_path()
    from playwright.sync_api import sync_playwright  # noqa: PLC0415

    out_dir = Path(frames_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    fps = int(tl_js.get("fps") or config.FPS)
    n_frames = int(round(float(tl_js["total"]) * fps))
    with sync_playwright() as p:
        b = _launch_chromium(p, log=log)
        ctx = b.new_context(viewport={"width": config.W, "height": config.H}, device_scale_factor=1)
        pg = ctx.new_page()
        pg.goto(Path(html_path).resolve().as_uri())
        pg.evaluate("document.fonts.ready")
        pg.wait_for_timeout(200)
        info = pg.evaluate("(tl) => window.initTimeline(tl)", tl_js)
        log(f"[kakao] scroll offsets: {info.get('offsets')}")
        for i in range(n_frames):
            t = i / fps
            pg.evaluate("(t) => window.setTime(t)", t)
            pg.screenshot(path=str(out_dir / f"f_{i:05d}.jpg"), type="jpeg", quality=config.KAKAO_RENDER_QUALITY)
            if i % 200 == 0:
                log(f"[kakao] frame {i}/{n_frames}")
        b.close()
    return {"frames": n_frames, "dir": str(out_dir), "offsets": info.get("offsets")}


# ---------------------------------------------------------------- 최종 렌더
def probe_video(mp4: str | Path) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration,size",
                        "-show_entries", "stream=codec_name,codec_type,width,height,duration",
                        "-of", "json", str(mp4)], capture_output=True, text=True, check=True)
    info = json.loads(r.stdout or "{}")
    streams = info.get("streams") or []
    v = next((s for s in streams if s.get("width")), {})
    a = next((s for s in streams if s.get("codec_type") == "audio"), {})
    try:
        av_diff = round(abs(float(v.get("duration") or 0) - float(a.get("duration") or 0)), 4)
    except (TypeError, ValueError):
        av_diff = None
    return {"width": v.get("width"), "height": v.get("height"),
            "video_duration": v.get("duration"), "audio_duration": a.get("duration"),
            "av_diff": av_diff, "bytes": int((info.get("format") or {}).get("size") or 0),
            "duration": float((info.get("format") or {}).get("duration") or 0)}


def render_video(script: dict, audio_info: dict, post: dict, out_mp4: str | Path, work_dir: str | Path,
                 *, log=print) -> dict:
    """카톡 대화형 영상 조립 — atempo 1.32 → 타임라인 → 효과음 오디오 → HTML → 프레임 → mp4."""
    work = Path(work_dir)
    out_mp4 = Path(out_mp4)
    wav_1x = Path(audio_info["wav"])
    spans = audio_info["spans"]
    dur_1x = float(audio_info.get("duration") or verify.probe_duration(wav_1x))
    audio_dir = work / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    voice = audio_dir / "voice_1.32x.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(wav_1x), "-filter:a", f"atempo={config.KAKAO_SPEED}",
                    "-ar", str(config.KAKAO_AUDIO_SR), "-ac", "1", "-c:a", "pcm_s16le", str(voice)], check=True)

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
    log(f"[kakao] total {total:.2f}s (1.0x {dur_1x:.2f}s / 1.32x {timeline['duration_1.32x']}s), "
        f"{len(timeline['turns'])} turns, peak {ainfo['peak']}")

    html_path = work / "video.html"
    html_path.write_text(build_html(script, timeline, post.get("date")), encoding="utf-8")
    (work / "timeline.json").write_text(json.dumps(timeline, ensure_ascii=False, indent=1), encoding="utf-8")

    tl_js = build_tl_js(script, timeline)
    tl_js.update({"fps": config.FPS, "total": total})
    frames_dir = work / "frames"
    finfo = render_frames(html_path, tl_js, frames_dir, log=log)

    subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", str(config.FPS), "-i", str(frames_dir / "f_%05d.jpg"),
                    "-i", str(final_wav), "-c:v", "libx264", "-preset", "medium", "-crf", str(config.KAKAO_RENDER_CRF),
                    "-pix_fmt", "yuv420p", "-profile:v", "high", "-level", "4.1", "-r", str(config.FPS),
                    "-c:a", "aac", "-b:a", "192k", "-ar", str(config.KAKAO_AUDIO_SR), "-ac", "2",
                    "-t", f"{total:.3f}", "-movflags", "+faststart", str(out_mp4)], check=True)

    pr = probe_video(out_mp4)
    if pr["av_diff"] is not None and pr["av_diff"] > config.AV_MAX_DIFF_SEC:
        raise RuntimeError(f"렌더 후 A/V 길이차 {pr['av_diff']:.3f}s > {config.AV_MAX_DIFF_SEC}s")

    # 검수용 대표 프레임: 훅(첫 말풍선 발화 중) · 본문(가운데 말풍선) · 아웃트로(배너+끝 발화)
    frames: dict[str, str] = {}
    n_turns = len(timeline["turns"])
    hook_sec = timeline["turns"][0]["speech_start"] + 0.9
    body_idx = max(1, min(n_turns - 2, len(script.get("turns") or []) // 2))
    body_sec = timeline["turns"][body_idx]["appear"] + 0.8
    outro_sec = timeline["outro_appear"] + 0.9
    for name, sec in (("verify_hook", hook_sec), ("verify_body", body_sec), ("verify_outro", outro_sec)):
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
    """최종 MP4 오디오를 무힌트 Whisper 로 다시 들어 정렬 유지·턴 onset 델타를 확인한다(무료·정보용)."""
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
        out["onset_within"] = all(abs(d) <= config.KAKAO_FINAL_DELTA_SEC for d in deltas)
    except Exception as e:  # noqa: BLE001
        out["onset_error"] = f"{type(e).__name__}: {str(e)[:120]}"
    log(f"[kakao] final audio whisper: ok={out['ok']} sim={out['similarity']} deltas={out.get('onset_deltas')}")
    return out
