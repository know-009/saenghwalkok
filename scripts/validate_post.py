#!/usr/bin/env python3
"""생활콕 발행 전 팩트체크·품질 검증 스크립트.

- data/yearly_constants.json(연도별 공식 상수)과 글 본문을 대조한다.
- 확정 상수의 이전 연도 값(예: 2026년 최저임금 10,320원)이 해당 연도 글에 들어가면 차단.
- '확인 필요'(unconfirmed) 상수 주변에 구체적 숫자를 지어내면 차단.
- 확정 상수와 다른 숫자를 쓰면 차단.
- 출처·확인일·재검토일, 필수 구조(제목·표/목록)를 점검한다.
- AI 상투 문구는 반려 사유가 아니라 권장 정리 안내이며, 가벼운 표현은 sanitize_ai_cliches()로 자동 치환한다.
- 우회 플래그는 없다(Muse seq 487 조건: 필수 유지).

사용법:
    python3 scripts/validate_post.py                 # content/ 아래 모든 글 검증
    python3 scripts/validate_post.py path/to/post.md  # 특정 글 검증
"""
from __future__ import annotations

import hashlib
import html as _html
import json
import math
import re
import statistics
import sys
from pathlib import Path

from PIL import Image, ImageStat

ROOT = Path(__file__).resolve().parents[1]

# ── 본문 유사도 중복 차단(2026-12-27, rapidfuzz 4.0.1) ──────────────────────
# 날짜만 바꾼 재발행·문단 일부만 고친 근중복 글을 발행 전에 차단한다.
# 제목은 일일 연재끼리도 90점대(예: 예·적금 상위 글 96~98)라 오탐 위험이 커서 본문으로만 판정한다.
# 기발행 29편 실측: 본문 최고 76.6(12-25↔12-26 예·적금), 다른 시리즈 간 최고 61.6 → 임계 85에서 오탐 0.
BODY_SIMILARITY_THRESHOLD = 85.0
_SIM_IMG_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_SIM_LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_SIM_TAG_RE = re.compile(r"<[^>]+>")
_SIM_NONWORD_RE = re.compile(r"[^0-9A-Za-z\uac00-\ud7a3]+")
_BODY_CORPUS_CACHE: dict[str, tuple[tuple, list[tuple[str, str, str]]]] = {}
try:  # rapidfuzz 미설치 환경에서도 검증기 자체는 깨지지 않게(유사도 검사만 건너뜀)
    from rapidfuzz import fuzz as _rf_fuzz, process as _rf_process
except Exception:  # pragma: no cover - requirements.txt에 rapidfuzz==4.0.1 핀
    _rf_fuzz = None
    _rf_process = None
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from markdown_lite import parse_front_matter, render_markdown  # noqa: E402

CONSTANTS_PATH = ROOT / "data" / "yearly_constants.json"
CONTENT_DIR = ROOT / "content"
SECTIONS = ("calendar", "subsidy", "trend", "schedule", "fortune", "tools")
# 운세·꿈해몽은 계산 데이터(로컬 계산)로 검증하므로 공식 출처 URL 요구에서 제외한다.
SOURCE_EXEMPT_SECTIONS = {"fortune"}

# ── 이미지 규칙(2026-12-25 v3) — 글마다 실제 사진 2~3장(대표 포함: 무료 스톡 실사·AI 다중 화풍) + 한글 SVG 도표 1장 ──
#  * 실제 사진(SVG 도표 제외) 최소 2장 · 최대 3장(대표 1 + 본문 1~2)
#  * SVG 인포그래픽 도표 정확히 1장
#  * 서로 다른 글에 같은 이미지 파일(SHA-256)·같은 외부 사진 출처가 중복되면 실패
#  * AI 생성 이미지는 품질(엔트로피·표준편차)과 Gemini 비전 주제 검수 기록이 있어야 함
#  * 외부 사진(Openverse·Wikimedia Commons, 수동 지정 포함)은 Gemini 주제 검수(topic_check=pass)만 허용(무검수 검색 금지)
MEDIA_MIN_IMAGES = 2
MEDIA_MAX_IMAGES = 3
MEDIA_MIN_BODY_IMAGES = 1
DIAGRAM_REQUIRED = 1
IMAGE_MIN_ALT = 5
POST_IMAGE_PREFIX = "/assets/images/posts/"
MEDIA_MANIFEST_REL = Path("assets") / "images" / "posts" / "manifest.json"
IMAGE_LINE_RE = re.compile(r'^!\[([^\]]*)\]\((\S+?)(?:\s+"([^"]*)")?\)\s*$', re.M)
RAW_IMAGE_TAG_RE = re.compile(r"<\s*(?:img|figure)\b", re.I)
GEN_MIN_FILE_BYTES = 12_000
GEN_MIN_ENTROPY = 5.0
GEN_MIN_STDDEV = 15.0
EXTERNAL_IMAGE_SOURCES = ("Wikimedia Commons", "Openverse")
_SHA_CACHE: dict[tuple, str] = {}
_QUALITY_CACHE: dict[tuple, dict] = {}

# ── 벤치마크 v1.1 규칙(2026-12-24) ────────────────────────────────────────
# 카테고리별 단일 존댓말 톤: 제도·세금·계산=합니다체 / 트렌드·운세=해요체
SECTION_TONE = {
    "calendar": "hamnida", "subsidy": "hamnida", "schedule": "hamnida", "tools": "hamnida",
    "trend": "haeyo", "fortune": "haeyo",
}
TONE_LABEL = {"hamnida": "합니다체", "haeyo": "해요체"}
TONE_MINORITY_MAX = 0.15
# 본문 분량(FAQ 제외·공백 포함) — 통과 하한(2026-12-26 반려 기준 현실화)
# 정보·지원금·세금·달력·일정 1,800자 이상, 운세·계산기·도구 가이드 1,600자 이상.
# 작성 프롬프트(generate.py TARGET_CHARS)는 목표 분량을 3,000~3,600자(운세 2,400~3,000자)로 그대로 두고,
# 검증 하한만 여유 있게 낮춰 1,600/1,800자 미만의 부실 글만 반려한다.
MIN_CHARS = {"calendar": 1800, "subsidy": 1800, "schedule": 1800, "trend": 1800, "tools": 1600, "fortune": 1600}
MAX_CHARS = 5000
# H2 개수는 FAQ 소제목(## 자주 묻는 질문)을 포함해 센다.
# 3,000~3,600자 글을 고르게 나누기 위한 H2 간격 150~450자는 권장 기준이다.
# 2026-12-26 근 님 지시("소제목길이는 통과시켜")로 H2 사이 글자 수 검사는 반려(hard error)에서 뺐다.
H2_MIN, H2_MAX = 5, 10
H2_MEDIAN_RANGE = (150, 450)  # 권장 범위(검증 차단 항목 아님)
TABLE_REQUIRED_SECTIONS = {"calendar", "subsidy", "tools"}
SUMMARY_LINES = 3
SUMMARY_LINE_MAX = 60

FAQ_HEADING_RE = re.compile(r"^##\s+(?:\d+\.\s*)?(.*자주\s*묻는\s*질문.*)$")
FAQ_Q_RE = re.compile(r"^###\s+(?:Q\d+[.)]\s*)?(.+)$")
TONE_EXEMPT_START = "<!-- tone-exempt:start -->"
TONE_EXEMPT_END = "<!-- tone-exempt:end -->"


def split_faq(body: str) -> tuple[str, list[dict]]:
    """본문의 `## 자주 묻는 질문` 섹션을 분리한다(FAQ 아코디언·FAQPage 검증용)."""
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

    def flush() -> None:
        nonlocal cur_q, cur_a
        if cur_q is not None:
            ans = [ln.strip() for ln in cur_a if ln.strip()]
            if ans:
                ans[0] = re.sub(r"^(?:답변|답)\s*:\s*", "", ans[0])
            items.append({"q": cur_q.strip(), "a": "\n".join(ans).strip()})
        cur_q = None
        cur_a = []

    for line in faq_lines:
        m = FAQ_Q_RE.match(line)
        if m:
            flush()
            cur_q = m.group(1).strip()
        elif cur_q is not None:
            cur_a.append(line)
    flush()
    return "\n".join(rest), [it for it in items if it["q"] and it["a"]]


def _html_to_text(fragment: str) -> str:
    text = _html.unescape(re.sub(r"<[^>]+>", " ", fragment))
    return re.sub(r"\s+", " ", text).strip()


def plain_len(markdown_body: str) -> int:
    return len(_html_to_text(render_markdown(markdown_body)))


def _remove_tone_exempt(body: str) -> str:
    """코드 펜스·인라인 코드·tone-exempt 마커 구간·[인용]/[법령] 인용 블록을 뺀다."""
    out: list[str] = []
    in_fence = False
    in_exempt = False
    for line in body.replace("\r\n", "\n").split("\n"):
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if TONE_EXEMPT_START in line:
            in_exempt = True
        if in_exempt:
            if TONE_EXEMPT_END in line:
                in_exempt = False
            continue
        if TONE_EXEMPT_END in line:
            continue
        out.append(line)
    # 인용/법령 예외 블록: `> [인용]`, `> [법령]`으로 시작하는 연속 인용줄 전체
    cleaned: list[str] = []
    skip_blockquote = False
    for line in out:
        if line.lstrip().startswith(">"):
            if re.match(r"^\s*>\s*\[(인용|법령)\]", line):
                skip_blockquote = True
            if skip_blockquote:
                continue
        else:
            skip_blockquote = False
        cleaned.append(line)
    text = "\n".join(cleaned)
    text = re.sub(r"`[^`]*`", " ", text)
    return text


def classify_ending(sentence: str) -> str | None:
    """문장 종결을 합니다체/해요체/평서형으로 분류한다. 의문문(?·!)과 비문장은 None."""
    s = sentence.strip()
    if not s or not s.endswith("."):
        return None
    core = s[:-1].strip()
    if not core:
        return None
    if core.endswith(("요", "죠")):
        return "haeyo"
    if core.endswith("아니다"):
        return "plain"
    if core.endswith(("니다", "십시오", "십시요")):
        return "hamnida"
    if re.search(r"(?:다|까|니라|함|음|임)$", core):
        return "plain"
    return None


def tone_counts(body: str) -> tuple[dict, list[str]]:
    """본문(예외 구간 제외)의 문장 종결 토큰을 센다."""
    text = _remove_tone_exempt(body)
    counts = {"hamnida": 0, "haeyo": 0, "plain": 0}
    plain_examples: list[str] = []
    for raw_line in text.split("\n"):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if re.match(r"^\|?\s*:?-{2,}:?", line) and "|" in line:
            continue
        # 표 행은 셀 단위로, 그 외는 줄 단위로 처리
        if line.startswith("|"):
            segments = [c.strip() for c in line.strip("|").split("|")]
        else:
            line = re.sub(r"^>\s?", "", line)
            line = re.sub(r"^(?:[-*]|\d+\.)\s+", "", line)
            segments = [line]
        for seg in segments:
            if not seg:
                continue
            seg = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", seg)
            seg = seg.replace("**", "").replace("*", "")
            for sent in re.split(r"(?<=[.!?])\s+", seg):
                sent = sent.strip()
                if not sent or sent.endswith(("?", "!")):
                    continue
                kind = classify_ending(sent)
                if kind is None:
                    continue
                counts[kind] += 1
                if kind == "plain" and len(plain_examples) < 3:
                    plain_examples.append(sent[:80])
    return counts, plain_examples


def _prose_for_sentences(content_body: str) -> str:
    """문장 길이 측정용 산문 줄만 남긴다.

    2026-12-27: `##` 소제목 줄은 종결부호가 없어 바로 뒤 첫 문장과 합쳐졌고,
    참고 기사 목록처럼 `- [제목](https://…)` 링크만 있는 목록 줄은 줄바꿈까지 한 문장처럼 붙어
    실제 산문보다 문장이 수십~백여 자 길게 계산됐다(검수 루프 오반려 원인).
    소제목·표·링크만 있는 목록 항목은 빼고 일반 산문·목록 서술만 남긴다.
    """
    keep: list[str] = []
    for ln in content_body.split("\n"):
        s = ln.strip()
        if not s or s.startswith(("#", "|")):
            continue
        if re.match(r"^(?:[-*+]|\d+\.)\s+\[[^\]]+\]\(https?://[^)]+\)\s*$", s):
            continue
        keep.append(ln)
    return "\n".join(keep)


def sentence_metrics(body: str) -> tuple[float, int]:
    """FAQ 제외 본문의 평균 문장 길이(자, 공백 포함)와 최장 문단 길이."""
    content, _ = split_faq(body)
    no_table = _prose_for_sentences(content)
    plain = _html_to_text(render_markdown(no_table))
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", plain) if s.strip()]
    avg = (sum(len(s) for s in sents) / len(sents)) if sents else 0.0
    max_para = 0
    for block in re.split(r"\n\s*\n", content):
        b = block.strip()
        if not b or b.startswith(("#", "|", ">", "-", "*")) or re.match(r"^\d+\.", b):
            continue
        max_para = max(max_para, len(_html_to_text(render_markdown(b))))
    return avg, max_para


# ── 소제목(H2)-본문 불일치 가벼운 검사 ─────────────────────────────────
# 소제목에 특정 은행을 하나만 쓴 경우, 그 아래 첫 산문 문단이 다른 은행 이야기로 시작하면
# 불일치로 본다(예: '## 케이뱅크 궁금한 적금 …' 아래 '농협은행의 …' 문단).
# '지방은행·시중은행' 같은 일반 명칭은 기관으로 세지 않아 오탐을 줄인다.
_BANK_ENTITY_RE = re.compile(r"([가-힣A-Za-z]{2,12}?(?:은행|뱅크))")
_GENERIC_BANK_NAMES = {
    "지방은행", "시중은행", "저축은행", "은행", "인터넷은행", "특수은행", "상업은행", "국책은행",
}


def _bank_entities(text: str) -> list[str]:
    out: list[str] = []
    for m in _BANK_ENTITY_RE.finditer(text):
        name = m.group(1)
        if name in _GENERIC_BANK_NAMES:
            continue
        if name not in out:
            out.append(name)
    return out


def h2_body_mismatch_errors(body: str) -> list[str]:
    """H2 소제목과 바로 아래 첫 문단의 대상(은행)이 어긋나는지 가볍게 점검한다."""
    errors: list[str] = []
    sections: list[tuple[str, list[str]]] = []
    cur_heading: str | None = None
    cur_lines: list[str] = []
    for line in body.replace("\r\n", "\n").split("\n"):
        if re.match(r"^##\s+\S", line):
            if cur_heading is not None:
                sections.append((cur_heading, cur_lines))
            cur_heading = line[2:].strip()
            cur_lines = []
        elif cur_heading is not None:
            cur_lines.append(line)
    if cur_heading is not None:
        sections.append((cur_heading, cur_lines))
    for heading, sec_lines in sections:
        if FAQ_HEADING_RE.match("## " + heading):
            continue
        ents = _bank_entities(heading)
        if len(ents) != 1:
            continue
        bank = ents[0]
        para: list[str] = []
        for ln in sec_lines:
            s = ln.strip()
            if not s:
                if para:
                    break
                continue
            if (s.startswith(("#", "|", "<", "!")) or IMAGE_LINE_RE.match(s)
                    or re.match(r"^(?:[-*+]|\d+\.)\s+", s)):
                if para:
                    break
                continue
            para.append(s)
        if not para:
            continue
        first_para = " ".join(para)
        if bank in first_para:
            continue
        others = [e for e in _bank_entities(first_para) if e != bank]
        if others:
            errors.append(
                f"소제목-본문 불일치: '{heading}' 소제목 아래 첫 문단이 다른 은행({', '.join(others)}) "
                f"이야기로 시작합니다 — 소제목에 쓴 '{bank}' 내용을 바로 아래에 쓰거나 소제목을 본문에 맞게 고치세요."
            )
    return errors


# ── 롱테일 질문 직답 검사(2026-12-27) ───────────────────────────────────
# 제목·핵심 롱테일 검색어가 묻는 기준·조건·금액·기간 같은 질문에는 그 검색어가
# 들어간 소제목 또는 FAQ 구간 안에 숫자·단위(예: '-12℃ 이하', '2일 이상', '13%')가
# 있어야 한다(질문에 직접 답하는 실질적 사실이 빠진 제목-본문 불일치 차단).
LONGTAIL_ANSWER_INTENT_WORDS: tuple[str, ...] = ("기준", "조건", "얼마", "금액", "기간", "언제", "몇")
CONCRETE_ANSWER_RE = re.compile(
    r"[-−]?\d[\d,.]*\s*(?:℃|°C|도|%|퍼센트|원|만\s*원|억\s*원|일|시간|개|회|명|cm|㎝|mm|㎜|m/s|세|년|월)"
)


def _answer_chunks(body: str) -> list[str]:
    """본문을 H2 구간으로 나누고, FAQ 구간은 Q별로 한 번 더 나눈다."""
    chunks: list[str] = []
    for block in re.split(r"(?m)^(?=##\s+\S)", (body or "").replace("\r\n", "\n")):
        if not block.strip():
            continue
        head_line = block.split("\n", 1)[0]
        if FAQ_HEADING_RE.match(head_line):
            parts = re.split(r"(?m)^(?=###\s+)", block)
            chunks.extend(p for p in parts if p.strip())
        else:
            chunks.append(block)
    return chunks


def longtail_answer_errors(body: str, search_keywords) -> list[str]:
    """롱테일 검색어(기준·조건·금액·기간 등)에 대한 실질적 답(수치·조건)이 본문에 있는지 점검한다."""
    errors: list[str] = []
    kws: list[str] = []
    for raw in (search_keywords or []):
        kw = str(raw.get("keyword") if isinstance(raw, dict) else raw or "").strip()
        if kw and kw not in kws:
            kws.append(kw)
    if not kws or not body:
        return errors
    chunks = [(_norm_ws(c), c) for c in _answer_chunks(body)]
    for kw in kws:
        if not any(w in kw for w in LONGTAIL_ANSWER_INTENT_WORDS):
            continue
        needle = kw.replace(" ", "")
        matched = [c for n, c in chunks if needle in n]
        if not matched:
            errors.append(
                f"롱테일 질의 '{kw}'에 대한 직접 답이 확인되지 않습니다 — '{kw}'를 소제목이나 FAQ 질문에 넣고, "
                "그 바로 아래에 기준·조건을 수치·조건(예: '-12℃ 이하가 2일 이상')으로 제시하세요."
            )
            continue
        if not any(CONCRETE_ANSWER_RE.search(c) for c in matched):
            errors.append(
                f"롱테일 질의 '{kw}'가 묻는 기준·조건에 대한 실질적 답(수치·조건)이 '{kw}' 구간에 없습니다 — "
                "공식 기준의 숫자·조건을 그대로 인용해 해당 소제목 첫 문단과 FAQ 답변에 넣으세요."
            )
    return errors


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


# ── 공식 기준 수치 조건 검사(2026-12-27, 2차 회의) ───────────────────
# 공식 기준 문장(예: 기상청 한파 주의보)의 '수치+비교어'(10℃ 이상, 3℃ 이하, -12℃ 이하, 2일 이상)가
# 본문에 원문 그대로 있는지 검사한다. ℃/°C/도, 영하 12/−12/-12 표기 차이는 같게 취급한다.
_CRIT_TEMP_COND_RE = re.compile(r"(-?\d+(?:\.\d+)?)℃(이하|이상|미만|초과)")
_CRIT_DUR_COND_RE = re.compile(r"(\d+)(일|시간|개월|년)(이상|이하|미만|초과)")


def normalize_criteria_numbers(text: str) -> str:
    """수치·단위 표기 차이를 같은 형태로 통일한다('영하 12도' → '-12℃', '10 ℃' → '10℃', 공백 삭제)."""
    s = (text or "").replace("−", "-")
    s = re.sub(r"(?:영하|마이너스)\s*(\d+(?:\.\d+)?)\s*(?:℃|°C|도)?", r"-\1℃", s)
    s = re.sub(r"(?<!\d)-(\d+(?:\.\d+)?)\s*(?:℃|°C|도)", r"-\1℃", s)
    s = re.sub(r"(\d+(?:\.\d+)?)\s*(?:℃|°C|도)", r"\1℃", s)
    return re.sub(r"\s+", "", s)


def official_criteria_conditions(criteria_text: str) -> list[str]:
    """공식 기준 문장에서 필수 '수치+비교어' 조건을 뽑는다(순서 유지·중복 제거)."""
    canon = normalize_criteria_numbers(criteria_text)
    out: list[str] = []
    for num, comp in _CRIT_TEMP_COND_RE.findall(canon):
        out.append(f"{num}℃{comp}")
    for num, unit, comp in _CRIT_DUR_COND_RE.findall(canon):
        out.append(f"{num}{unit}{comp}")
    uniq: list[str] = []
    for x in out:
        if x not in uniq:
            uniq.append(x)
    return uniq


def official_criteria_errors(body: str, criteria_texts) -> list[str]:
    """공식 기준 문장의 수치 조건이 본문에 하나라도 빠졌으면 반려 오류를 돌려준다(기준 팩트가 있을 때만 호출)."""
    errors: list[str] = []
    norm_body = normalize_criteria_numbers(body)
    for crit in (criteria_texts or []):
        conds = official_criteria_conditions(crit)
        missing = [c for c in conds if c not in norm_body]
        if missing:
            errors.append(
                "공식 기준 수치 조건 누락: " + ", ".join(f"'{m}'" for m in missing)
                + " — 공식 기준 문장의 수치와 '이상·이하' 같은 조건어를 원문 그대로 인용하세요"
                "(예: '평년값보다 3℃ 이상 낮을 것으로'). 본문·summary·FAQ 모두에서 조건을 생략하지 마세요."
            )
    return errors


def official_criteria_repeat_errors(body: str, criteria_texts, *, max_sections: int = 1) -> list[str]:
    """같은 공식 기준 조건(수치+비교어)이 여러 소제목 본문에서 반복되는지 점검한다(FAQ·표 제외).

    두 기준(예: 주의보·경보)에 공통으로 들어간 조건(예: '2일 이상')은 어느 기준의 것인지 가릴 수 없어 건너뛴다.
    """
    crit_conds = [official_criteria_conditions(c) for c in (criteria_texts or [])]
    all_conds: list[str] = []
    for conds in crit_conds:
        for c in conds:
            if c not in all_conds:
                all_conds.append(c)
    shared = {c for c in all_conds if sum(1 for conds in crit_conds if c in conds) > 1}
    sections = _prose_sections(body)
    errors: list[str] = []
    for cond in all_conds:
        if cond in shared:
            continue
        hits = [h for h, txt in sections if cond in txt]
        if len(hits) > max_sections:
            errors.append(
                f"공식 기준 조건 '{cond}'이(가) 여러 소제목({', '.join(hits[:3])}) 본문에서 반복됩니다 — "
                "기준은 한 소제목에서 한 번만 풀어 쓰고, 다른 소제목은 최신 현황·대처·확인 방법 같은 새 정보로 채우세요."
            )
    return errors


def _prose_sections(body: str) -> list[tuple[str, str]]:
    """FAQ를 제외한 '## 소제목 → 산문(표·이미지·링크 목록 제외) 정규화 텍스트' 목록."""
    out: list[tuple[str, list[str]]] = []
    cur: str | None = None
    buf: list[str] = []
    for line in (body or "").replace("\r\n", "\n").split("\n"):
        if re.match(r"^##\s+\S", line):
            if cur is not None:
                out.append((cur, buf))
            cur = line[2:].strip()
            buf = []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        out.append((cur, buf))
    res: list[tuple[str, str]] = []
    for heading, lines in out:
        if FAQ_HEADING_RE.match("## " + heading):
            continue
        prose = [ln for ln in lines if not ln.strip().startswith(("|", "!", "- [", "* [")) and not ln.strip().startswith("#")]
        text = _html_to_text(render_markdown("\n".join(prose)))
        res.append((heading, normalize_criteria_numbers(text)))
    return res


# ── 기계적 기사 나열 문체 검사(2026-12-27, 2차 회의) ────────────────────
# 언론사명이 들어간 소제목, 날짜 소제목, 날짜로 시작하는 문장·'○○ 보도에 따르면' 문장의 반복을 막는다.
# 기존 발행 글에는 위배 사례가 있어 validate_text가 아닌 generate.validate_article(신규 생성)에서만 쓴다.
NEWS_MEDIA_NAMES: tuple[str, ...] = (
    "연합뉴스", "뉴시스", "YTN", "KBS", "MBC", "SBS", "JTBC", "조선일보", "중앙일보", "동아일보",
    "한겨레", "경향신문", "한국경제", "매일경제", "머니투데이", "파이낸셜뉴스", "이데일리", "뉴스1",
    "서울신문", "국민일보", "세계일보", "헤럴드경제", "문화일보", "채널A", "TV조선", "뉴스핌",
    "핀포인트뉴스", "AI경기방송", "강원일보", "경남도민일보", "전북도민일보", "전민일보", "지디넷코리아",
)
_H2_DATE_RE = re.compile(r"20\d{2}년\s*\d{1,2}월\s*\d{1,2}일")
_DATE_SENT_START_RE = re.compile(r"^\s*20\d{2}년\s*\d{1,2}월\s*\d{1,2}일")
MAX_DATE_START_SENTENCES = 2
MAX_REPORT_SAYING_SENTENCES = 2


def mechanical_news_style_errors(body: str, *, max_date_starts: int = MAX_DATE_START_SENTENCES,
                                 max_report_sentences: int = MAX_REPORT_SAYING_SENTENCES) -> list[str]:
    """기사 나열형 문체(소제목 매체명·날짜, 날짜로 시작하는 문장·'보도에 따르면' 반복)를 점검한다."""
    errors: list[str] = []
    for heading in re.findall(r"(?m)^##\s+(.+)$", body or ""):
        h = heading.strip()
        if FAQ_HEADING_RE.match("## " + h):
            continue
        hits = [m for m in NEWS_MEDIA_NAMES if m in h]
        if hits:
            errors.append(
                f"소제목에 언론사명({', '.join(hits)})이 들어 있습니다('{h}') — 소제목은 매체명 나열 없이 내용·질문 중심으로 쓰세요."
            )
        if _H2_DATE_RE.search(h):
            errors.append(
                f"소제목에 날짜가 들어 있습니다('{h}') — 날짜는 본문 첫 언급이나 표에만 쓰고 소제목은 내용 중심으로 쓰세요."
            )
    sents: list[str] = []
    for line in (body or "").replace("\r\n", "\n").split("\n"):
        s = line.strip()
        if not s or s.startswith(("#", "|", "!")):
            continue
        s = re.sub(r"^(?:[-*+]|\d+\.)\s+", "", s)
        s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
        sents.extend(x.strip() for x in re.split(r"(?<=[.!?])\s+", s) if x.strip())
    date_starts = [x for x in sents if _DATE_SENT_START_RE.match(x)]
    if len(date_starts) > max_date_starts:
        errors.append(
            f"날짜로 시작하는 문장이 {len(date_starts)}개입니다(최대 {max_date_starts}개) — 날짜·매체는 첫 등장이나 표에서만 밝히고 "
            "같은 날짜로 시작하는 문장을 반복하지 마세요."
        )
    report_sents = [x for x in sents if "보도에 따르면" in x or "보도에 의하면" in x]
    if len(report_sents) > max_report_sentences:
        errors.append(
            f"'○○ 보도에 따르면' 문장이 {len(report_sents)}개입니다(최대 {max_report_sentences}개) — "
            "기사 요약은 한두 문장에 묶고, 나머지는 기준·사실·확인 방법 중심으로 쓰세요."
        )
    return errors


def h2_median_chars(content_body: str) -> float:
    # 이미지 지시줄(사진·도표)은 사이트가 자동 삽입하므로 H2 간 분량 계산에서는 뺀다(alt·캡션 글자가 섞이지 않게).
    body = "\n".join(ln for ln in content_body.split("\n") if not IMAGE_LINE_RE.match(ln.strip()))
    parts = re.split(r"^##\s+.+$", body, flags=re.M)
    segs = parts[1:] if len(parts) > 1 else []
    lens = [len(_html_to_text(render_markdown(s))) for s in segs]
    lens = [n for n in lens if n > 0]
    return float(statistics.median(lens)) if lens else 0.0

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
NUM_UNIT_RE = re.compile(r"(?<![\d,])(\d[\d,]*(?:\.\d+)?)\s*(만\s*원|원|%|퍼센트)")
YEAR_RE = re.compile(r"(20\d{2})\s*년")

# AI 상투 문구(2026-12-26 정책): 어휘 하나 때문에 글 전체를 반려하지 않는다.
#  - 가벼운 표현은 생성 후 자동 치환/정리(sanitize_ai_cliches)하고,
#  - 남은 표현은 cliche_warnings()로 권장 정리 항목만 알린다(반려 사유 아님).
#  반려는 가짜 이미지 경로·마크다운/HTML 깨짐·명백한 중복/사실 오류·분량 미달 같은 구조적 결함만 남긴다.
AI_CLICHE_PHRASES = [
    "결론적으로", "요약하자면", "살펴보겠습니다", "알아보도록 하겠습니다",
    "참고하시기 바랍니다", "도움이 되었기를 바랍니다", "현대 사회에서", "빠질 수 없는",
    "다양한 측면에서", "중요한 역할을 합니다", "가장 먼저", "마지막으로", "이처럼",
    "따라서", "물론", "뿐만 아니라", "눈길을 끈다", "소개합니다", "제공합니다", "기대됩니다",
]
# 자동 치환 대상(가벼운 상투 어휘) — 톤(합니다체/해요체)에 맞는 자연스러운 표현으로 바꾼다.
CLICHE_SOFT_REPLACEMENTS = {
    "hamnida": {
        "제공합니다": "알려드립니다", "제공해요": "알려드립니다", "제공됩니다": "주어집니다",
        "소개합니다": "알려드립니다", "소개해요": "알려드립니다",
        "기대됩니다": "예상됩니다", "기대돼요": "예상됩니다",
    },
    "haeyo": {
        "제공합니다": "알려드려요", "제공해요": "알려드려요", "제공됩니다": "주어져요",
        "소개합니다": "알려드려요", "소개해요": "알려드려요",
        "기대됩니다": "예상돼요", "기대돼요": "예상돼요",
    },
}
# 문장 첫머리 군더더기 '물론,' — '~은 물론 ~도' 구성은 자연스러운 한국어라 건드리지 않는다.
_INITIAL_MULLON_RE = re.compile(r"(^|[.!?]\s+|\n\s*)물론[,，]?\s+")

# AI 작업 지시·메타 문구 혼입(2026-12-26) — 프롬프트·작성 지침·팩트 카드 같은 내부 용어가
# 본문에 새어 나오면 독자에게는 의미 없는 문장이므로 반려(hard error)하고,
# 생성 후처리(strip_ai_meta_leaks)에서 해당 문장을 안전하게 지운다.
AI_META_LEAK_PATTERNS: list[tuple[str, str]] = [
    (r"팩트\s*카드", "팩트 카드"),
    (r"프롬프트", "프롬프트"),
    (r"작성\s*지침", "작성 지침"),
    (r"가이드라인", "가이드라인"),
    (r"검증기", "검증기"),
    (r"프론트\s*매터|front\s*matter", "front matter"),
    (r"JSON\s*(?:객체|형식|스펙)", "JSON 형식"),
    (r"임의로\s*(?:해석|만들|지어|추가|쓰)", "임의로 해석·생성"),
    (r"지어내지\s*(?:마|말)", "지어내지 마세요"),
    (r"근거로\s*쓰세요", "근거로 쓰세요"),
    (r"시스템\s*(?:지시|명령|프롬프트)", "시스템 지시"),
    (r"요약에\s*없으면", "요약에 없으면"),
]
_META_SENT_SPLIT_RE = re.compile(r"(?<=[.!?。！？])\s+")


def _has_ai_meta_leak(sentence: str) -> bool:
    return any(re.search(pat, sentence, re.I) for pat, _ in AI_META_LEAK_PATTERNS)


def find_ai_meta_leaks(text: str) -> list[tuple[str, str]]:
    """AI 작업 지시·메타 문구('팩트 카드'·'프롬프트' 등)가 새어 나온 문장을 찾는다.

    같은 라벨은 첫 문장만 보고해 오류 목록이 길어지지 않게 한다. 이미지 줄·코드 펜스는 건너뛴다.
    """
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    in_fence = False
    for raw in (text or "").replace("\r\n", "\n").split("\n"):
        s = raw.strip()
        if s.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence or not s or IMAGE_LINE_RE.match(s):
            continue
        for sent in _META_SENT_SPLIT_RE.split(s):
            sent = sent.strip()
            if not sent or not _has_ai_meta_leak(sent):
                continue
            for pat, label in AI_META_LEAK_PATTERNS:
                if label in seen or not re.search(pat, sent, re.I):
                    continue
                seen.add(label)
                found.append((label, sent[:90]))
    return found


def strip_ai_meta_leaks(text: str) -> str:
    """AI 작업 지시·메타 문구가 섞인 문장을 생성 후처리에서 제거한다(제목·설명·요약·본문 공통).

    - 이미지 줄·표 행·소제목(#)·코드 펜스는 건드리지 않는다(검증기가 별도로 차단).
    - 목록·인용 줄은 접두어를 살리고 문제 문장만 지운다.
    - 한 줄의 모든 문장이 지워지면 그 줄을 비우고, 3줄 이상 연속 빈 줄은 2줄로 줄인다.
    """
    if not text or not _has_ai_meta_leak(text):
        return text
    out: list[str] = []
    in_fence = False
    for raw in text.replace("\r\n", "\n").split("\n"):
        s = raw.strip()
        if s.startswith("```"):
            in_fence = not in_fence
            out.append(raw)
            continue
        if in_fence or not s or IMAGE_LINE_RE.match(s) or s.startswith(("#", "|")):
            out.append(raw)
            continue
        prefix = ""
        body_line = raw
        m = re.match(r"^(\s*(?:[-*+]|\d+\.)\s+|>\s?)", raw)
        if m:
            prefix = m.group(1)
            body_line = raw[len(prefix):]
        sents = [x for x in _META_SENT_SPLIT_RE.split(body_line) if x.strip()]
        kept = [x.strip() for x in sents if not _has_ai_meta_leak(x)]
        if len(kept) == len(sents):
            out.append(raw)
        elif kept:
            out.append(prefix + " ".join(kept).strip())
        # kept가 비면 그 줄은 지운다.
    result = re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()
    return result + ("\n" if text.endswith("\n") else "")


def load_constants(path: Path | str | None = None) -> list[dict]:
    p = Path(path) if path else CONSTANTS_PATH
    with open(p, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError("yearly_constants.json은 항목 배열이어야 합니다.")
    return data


def _to_number(s: str) -> float:
    unit_free = s.replace(",", "").strip()
    try:
        return float(unit_free)
    except ValueError:
        return float("nan")


def _number_variants(value) -> list[str]:
    """10320 -> ['10320', '10,320']; 9.0 -> ['9', '9.0']; 10700.5 -> ['10700.5', '10,700.5']"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return []
    variants: set[str] = set()
    f = float(value)
    if f.is_integer():
        iv = int(f)
        variants.add(str(iv))
        variants.add(f"{iv:,}")
    else:
        variants.add(f"{f:g}")
        variants.add(f"{f:,.2f}".rstrip("0").rstrip("."))
    expanded = set()
    for v in variants:
        expanded.add(v)
        expanded.add(v.replace(",", ""))
    return sorted(expanded, key=len, reverse=True)


def _unit_regex(unit: str) -> str:
    return r"(?:만\s*원|원)" if unit == "원" else r"(?:%|퍼센트)"


def _target_year(front: dict, body: str) -> int | None:
    y = front.get("year")
    if y and str(y).isdigit():
        return int(str(y))
    m = YEAR_RE.search(front.get("title", "") + "\n" + body)
    return int(m.group(1)) if m else None


def load_media_manifest(root: Path | str | None = None) -> dict:
    """이미지 매니페스트(assets/images/posts/manifest.json). 없으면 빈 사전."""
    p = Path(root or ROOT) / MEDIA_MANIFEST_REL
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _file_sha256(path: Path) -> str:
    st = path.stat()
    key = (str(path), st.st_size, st.st_mtime_ns)
    if key not in _SHA_CACHE:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 16), b""):
                h.update(chunk)
        _SHA_CACHE[key] = h.hexdigest()
    return _SHA_CACHE[key]


def _image_quality(path: Path) -> dict:
    """픽셀 엔트로피·밝기 표준편차 — 단색·깨진 이미지 판별(생성 이미지 품질 재검사용)."""
    st = path.stat()
    key = (str(path), st.st_size, st.st_mtime_ns)
    if key in _QUALITY_CACHE:
        return _QUALITY_CACHE[key]
    try:
        with Image.open(path) as im:
            g = im.convert("L")
            w, h = im.size
        g.thumbnail((256, 256))
        hist = g.histogram()
        total = sum(hist) or 1
        entropy = -sum((c / total) * math.log2(c / total) for c in hist if c)
        stat = ImageStat.Stat(g)
        stddev = float(stat.stddev[0])
        mean = float(stat.mean[0])
        out = {"ok": bool(entropy >= GEN_MIN_ENTROPY and stddev >= GEN_MIN_STDDEV and 12 <= mean <= 246),
               "entropy": round(entropy, 2), "stddev": round(stddev, 1), "width": int(w), "height": int(h)}
    except Exception:  # noqa: BLE001 — 열 수 없는 파일은 품질 실패
        out = {"ok": False, "entropy": 0.0, "stddev": 0.0, "width": 0, "height": 0}
    _QUALITY_CACHE[key] = out
    return out


def _post_image_urls(meta: dict) -> list[str]:
    urls: list[str] = []
    if meta.get("cover"):
        urls.append(meta["cover"])
    urls.extend(u for u in (meta.get("photos") or []) if u)
    if meta.get("diagram"):
        urls.append(meta["diagram"])
    return urls


def media_duplicate_errors(manifest: dict, base: Path, own_urls: list[str]) -> list[str]:
    """manifest.json 기준으로 서로 다른 글에 같은 이미지 파일(SHA-256)·같은 외부 출처가 쓰였는지 검사."""
    errors: list[str] = []
    images = manifest.get("images") or {}
    posts = manifest.get("posts") or {}
    sha_posts: dict[str, set] = {}
    ext_posts: dict[tuple, set] = {}

    def external_keys(meta: dict) -> list[tuple]:
        src = str(meta.get("source") or "")
        if src in ("", "generated", "ai-generated"):
            return []
        keys = []
        for key in ("source_title", "source_url", "credit_url"):
            v = str(meta.get(key) or "").strip()
            if v:
                keys.append((key, v))
        return keys

    for slug, pm in posts.items():
        for url in _post_image_urls(pm or {}):
            fp = base / str(url).lstrip("/")
            if not fp.is_file():
                continue
            sha_posts.setdefault(_file_sha256(fp), set()).add(slug)
            for k in external_keys(images.get(url) or {}):
                ext_posts.setdefault(k, set()).add(slug)

    seen_sha: set[str] = set()
    seen_ext: set[tuple] = set()
    for url in own_urls:
        fp = base / str(url).lstrip("/")
        if fp.is_file():
            sha = _file_sha256(fp)
            if len(sha_posts.get(sha, set())) > 1 and sha not in seen_sha:
                seen_sha.add(sha)
                errors.append(
                    f"다른 글과 동일한 이미지 파일이 중복 사용됐습니다(SHA-256 {sha[:12]}…): {url}"
                )
        for k in external_keys(images.get(url) or {}):
            if len(ext_posts.get(k, set())) > 1 and k not in seen_ext:
                seen_ext.add(k)
                errors.append(
                    f"다른 글과 동일한 외부 이미지 출처가 중복 사용됐습니다({k[0]}: {k[1]}): {url}"
                )
    return errors


def media_errors(front: dict, body: str, root: Path | str | None = None) -> list[str]:
    """이미지 게이트: 실제 사진 2~3장(대표 포함, SVG 제외) + 도표 1장, alt·파일·매니페스트·품질·검수·중복."""
    base = Path(root or ROOT)
    errors: list[str] = []
    manifest = load_media_manifest(base) or {}
    images = manifest.get("images") or {}

    def check_url(url: str, label: str) -> None:
        if not url.startswith(POST_IMAGE_PREFIX):
            errors.append(f"{label} 경로는 로컬 {POST_IMAGE_PREFIX}만 허용합니다: {url}")
            return
        f = base / url.lstrip("/")
        if not f.is_file():
            errors.append(
                f"{label} 파일이 없습니다: {url} — 사진·도표는 파이프라인이 자동 삽입하는 줄만 허용합니다. "
                "본문에 임의 이미지 줄(예: /assets/images/posts/lead-image.png)을 직접 쓰지 마세요."
            )
            return
        if f.stat().st_size < 200:
            errors.append(f"{label} 파일이 비어 있습니다: {url}")
            return
        meta = images.get(url) or {}
        if not meta.get("width") or not meta.get("height"):
            errors.append(f"{label} 이미지 매니페스트(width/height) 누락: {url}")

    cover = (front.get("cover_image") or "").strip()
    if not cover:
        errors.append("대표 이미지(cover_image)가 front matter에 없습니다.")
    else:
        check_url(cover, "대표 이미지")
        if cover in images and len(str(images[cover].get("alt", "")).strip()) < IMAGE_MIN_ALT:
            errors.append(f"대표 이미지 alt 텍스트가 비어 있거나 너무 짧습니다(최소 {IMAGE_MIN_ALT}자): {cover}")

    if RAW_IMAGE_TAG_RE.search(body):
        errors.append("본문에 원시 HTML 이미지 태그(<img>/<figure>)를 쓰지 말고 ![](경로) 이미지 줄을 쓰세요.")

    directives = list(IMAGE_LINE_RE.finditer(body))
    body_real: list[str] = []
    body_diagrams: list[str] = []
    for m in directives:
        alt, src = m.group(1).strip(), m.group(2)
        if len(alt) < IMAGE_MIN_ALT:
            errors.append(
                f"본문 이미지 alt 텍스트가 비어 있거나 너무 짧습니다({len(alt)}자, 최소 {IMAGE_MIN_ALT}자): {src}"
            )
        check_url(src, "본문 이미지")
        if src.lower().endswith(".svg"):
            body_diagrams.append(src)
        else:
            body_real.append(src)

    real_total = (1 if cover else 0) + len(body_real)
    if len(body_real) < MEDIA_MIN_BODY_IMAGES:
        errors.append(
            f"본문 중간 이미지(실사·AI 사진, 도표 제외)가 최소 {MEDIA_MIN_BODY_IMAGES}장 필요합니다"
            f"(대표 이미지와 합쳐 최소 {MEDIA_MIN_IMAGES}장)."
        )
    if real_total < MEDIA_MIN_IMAGES:
        errors.append(
            f"글 실제 이미지(대표 포함, SVG 도표 제외)가 {real_total}장입니다. "
            f"최소 {MEDIA_MIN_IMAGES}장(2~3장)이 필요합니다."
        )
    if real_total > MEDIA_MAX_IMAGES:
        errors.append(
            f"글 실제 이미지가 {real_total}장으로 최대 {MEDIA_MAX_IMAGES}장(2~3장)을 넘습니다."
        )
    if len(body_diagrams) != DIAGRAM_REQUIRED:
        errors.append(
            f"본문 도표(SVG 인포그래픽)가 {len(body_diagrams)}장입니다. 정확히 {DIAGRAM_REQUIRED}장이 필요합니다."
        )

    own_urls = ([cover] if cover else []) + body_real + body_diagrams
    for url in own_urls:
        fp = base / url.lstrip("/")
        if not fp.is_file():
            continue
        meta = images.get(url) or {}
        source = str(meta.get("source") or "")
        if source == "ai-generated":
            if fp.stat().st_size < GEN_MIN_FILE_BYTES:
                errors.append(f"AI 생성 이미지 파일이 너무 작습니다({fp.stat().st_size:,}B): {url}")
            q = _image_quality(fp)
            if not q["ok"]:
                errors.append(
                    f"AI 생성 이미지가 단색/깨진 이미지로 보입니다(entropy={q['entropy']}, stddev={q['stddev']}): {url}"
                )
            rv = meta.get("ai_review")
            if not isinstance(rv, dict) or not (rv.get("ok") or rv.get("skipped")):
                errors.append(f"AI 생성 이미지의 Gemini 비전 주제 검수 기록이 없거나 부적합합니다: {url}")
        elif url.lower().endswith(".svg"):
            continue
        elif source in EXTERNAL_IMAGE_SOURCES or str(meta.get("kind", "")).endswith("-photo"):
            if meta.get("topic_check") != "pass":
                errors.append(
                    f"외부 사진은 Gemini 주제 검수(topic_check=pass)를 통과해야 합니다(무검수 외부 사진 금지): {url}"
                )

    errors.extend(media_duplicate_errors(manifest, base, own_urls))
    return errors


def normalize_body_for_similarity(body: str) -> str:
    """유사도 비교용 본문 정규화: 이미지·태그·링크 URL을 걷어내고 한글·영숫자 토큰만 남긴다."""
    text = _SIM_IMG_RE.sub(" ", body or "")
    text = _SIM_LINK_RE.sub(r"\1", text)
    text = _SIM_TAG_RE.sub(" ", text)
    text = _SIM_NONWORD_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def _load_body_corpus(content_dir: Path) -> list[tuple[str, str, str]]:
    """content/<section>/*.md → [(section, slug, 정규화 본문)] (파일 mtime·size 기준 캐시)."""
    files = iter_post_files(content_dir)
    sig = tuple((str(p), p.stat().st_mtime_ns, p.stat().st_size) for p in files)
    key = str(content_dir)
    cached = _BODY_CORPUS_CACHE.get(key)
    if cached and cached[0] == sig:
        return cached[1]
    corpus: list[tuple[str, str, str]] = []
    for p in files:
        try:
            _front, body = parse_front_matter(p.read_text(encoding="utf-8"))
        except OSError:
            continue
        corpus.append((p.parent.name, p.stem, normalize_body_for_similarity(body)))
    _BODY_CORPUS_CACHE[key] = (sig, corpus)
    return corpus


def body_similarity_errors(body: str, *, section: str = "", name: str = "",
                           root: Path | str | None = None,
                           threshold: float = BODY_SIMILARITY_THRESHOLD) -> list[str]:
    """기발행 글(content/) 대비 본문 유사도가 임계 이상이면 반려 오류를 돌려준다.

    - 비교 대상: `content/<section>/*.md` 발행 글 전체(검증 중인 자기 자신 파일은 제외).
    - 판정: rapidfuzz `fuzz.token_set_ratio(정규화 본문, 기발행 본문) >= threshold`(기본 85.0).
    - rapidfuzz가 없는 환경에서는 빈 목록(검사 건너뜀).
    """
    if _rf_process is None or _rf_fuzz is None:
        return []
    base = Path(root or ROOT)
    corpus = _load_body_corpus(base / "content")
    self_stem = Path(name).stem if name else ""
    texts: list[str] = []
    owners: list[tuple[str, str]] = []
    for sec, slug, norm in corpus:
        if self_stem and sec == section and slug == self_stem:
            continue
        if not norm:
            continue
        texts.append(norm)
        owners.append((sec, slug))
    if not texts:
        return []
    cand = normalize_body_for_similarity(body)
    if not cand:
        return []
    best = _rf_process.extractOne(cand, texts, scorer=_rf_fuzz.token_set_ratio, score_cutoff=threshold)
    if not best:
        return []
    score = float(best[1])
    sec, slug = owners[int(best[2])]
    return [
        f"본문 유사도 중복 의심: 기발행 글 '{slug}'(content/{sec})과 본문 유사도 {score:.1f}"
        f"(기준 {threshold:.0f} 이상) — 같은 내용을 다시 쓰지 말고 다른 주제·관점·구성으로 새로 써 주세요."
    ]


def validate_text(front: dict, body: str, constants: list[dict], *, section: str = "", name: str = "",
                  root: Path | str | None = None) -> list[str]:
    errors: list[str] = []
    title = front.get("title", "").strip()
    desc = front.get("description", "").strip()

    # --- 1. 필수 메타데이터 -------------------------------------------------
    for key in ("title", "description", "date", "updated"):
        if not front.get(key, "").strip():
            errors.append(f"필수 front matter 누락: {key}")
    if not (8 <= len(title) <= 80):
        errors.append(f"제목 길이({len(title)}자)는 8~80자여야 합니다.")
    if not (30 <= len(desc) <= 160):
        errors.append(f"설명 길이({len(desc)}자)는 30~160자여야 합니다.")
    for key in ("date", "updated", "retrieved_at", "review_date"):
        v = front.get(key, "").strip()
        if v and not DATE_RE.match(v):
            errors.append(f"{key}는 YYYY-MM-DD 형식이어야 합니다: {v}")
    if DATE_RE.match(front.get("date", "")) and DATE_RE.match(front.get("updated", "")):
        if front["updated"] < front["date"]:
            errors.append("updated가 date보다 앞섭니다.")
    if DATE_RE.match(front.get("updated", "")) and DATE_RE.match(front.get("review_date", "")):
        if front["review_date"] < front["updated"]:
            errors.append("review_date가 updated보다 앞섭니다.")
    if front.get("draft", "").lower() == "true":
        errors.append("draft: true 글은 발행할 수 없습니다.")

    if section not in SOURCE_EXEMPT_SECTIONS:
        if not front.get("source_org", "").strip():
            errors.append("source_org(공식 발표 기관)가 필요합니다.")
        src = front.get("source_url", "").strip()
        if not src:
            errors.append("source_url(공식 출처 URL)이 필요합니다.")
        elif not src.startswith("https://"):
            errors.append(f"source_url은 https://로 시작해야 합니다: {src}")
        if not front.get("retrieved_at", "").strip():
            errors.append("retrieved_at(공식 자료 확인일)이 필요합니다.")

    # --- 2. 글 구조 품질 게이트 ---------------------------------------------
    if not re.search(r"^##\s+\S", body, re.M):
        errors.append("본문에 '## ' 소제목이 하나 이상 필요합니다.")
    has_table = bool(re.search(r"^\|.+\|\s*$", body, re.M))
    has_list = bool(re.search(r"^\s*(?:-\s+|\d+\.\s+)", body, re.M))
    if not (has_table or has_list):
        errors.append("본문에 표(|) 또는 목록(- / 1.) 같은 구조화 데이터가 필요합니다.")

    # --- 2-1. 벤치마크 P0 검증 규칙(v1.1) ----------------------------------
    # (1) 3줄 핵심 요약
    summary = front.get("summary")
    if not isinstance(summary, list) or len(summary) != SUMMARY_LINES:
        errors.append(
            f"summary(3줄 핵심 요약)가 front matter에 정확히 {SUMMARY_LINES}줄 필요합니다"
            "(summary: 아래 '- 대상/조건' '- 핵심 수치·결론' '- 예외/다음 행동')."
        )
    else:
        for i, line in enumerate(summary, 1):
            line = str(line).strip()
            if not line:
                errors.append(f"summary {i}번째 줄이 비어 있습니다.")
            elif len(line) > SUMMARY_LINE_MAX:
                errors.append(f"summary {i}번째 줄이 {len(line)}자로 {SUMMARY_LINE_MAX}자를 넘습니다.")

    content_body, faq_items = split_faq(body)

    # (2) 본문 글자 수(FAQ 제외·공백 포함)
    if section in MIN_CHARS:
        n_chars = plain_len(content_body)
        if n_chars < MIN_CHARS[section]:
            short = MIN_CHARS[section] - n_chars
            errors.append(
                f"본문 분량이 {n_chars}자로 {section} 최소 기준 {MIN_CHARS[section]}자에 {short}자 모자랍니다(FAQ 제외·공백 포함, 링크 URL·마크다운 기호 제외). "
                "같은 말을 반복하거나 긴 링크를 넣지 말고, 기준 조건을 항목별로 풀어쓰기·지역별 수치 사례·확인 절차·체크리스트·주의사항 같은 새 문장으로 채우세요."
            )
        if n_chars > MAX_CHARS:
            errors.append(f"본문 분량이 {n_chars}자로 최대 기준 {MAX_CHARS}자를 넘습니다.")

    # (3) H2 개수(FAQ 포함) 및 H2 간격
    h2_all = re.findall(r"^##\s+\S", body, re.M)
    if not (H2_MIN <= len(h2_all) <= H2_MAX):
        errors.append(
            f"H2 소제목이 {len(h2_all)}개입니다. {H2_MIN}~{H2_MAX}개(FAQ 소제목 포함)로 맞춰 주세요."
        )
    # (3-1) H2 사이 글자 수 간격(150~450자)은 권장 사항이며 반려 기준으로 쓰지 않는다(2026-12-26).

    # (4) 평균 문장 길이·문단 길이
    avg_sent, max_para = sentence_metrics(body)
    if avg_sent > 55:
        errors.append(f"평균 문장 길이가 {avg_sent:.1f}자로 55자 기준을 넘습니다. 문장을 나눠 주세요.")
    if max_para > 300:
        errors.append(f"문단 하나가 {max_para}자로 300자를 넘습니다. 문단을 나눠 주세요.")

    # (5) 어미 톤: 카테고리 단일 존댓말 + 평서형 금지
    if section in SECTION_TONE:
        wanted = SECTION_TONE[section]
        counts, plain_examples = tone_counts(body)
        polite_total = counts["hamnida"] + counts["haeyo"]
        if counts["plain"]:
            ex = " / ".join(f"'{e}'" for e in plain_examples)
            errors.append(
                f"평서형 종결(~다. ~한다. ~이다.) {counts['plain']}건 감지: {ex} — "
                f"존댓말({TONE_LABEL[wanted]})로 고치고, 인용·법령은 "
                f"'{TONE_EXEMPT_START} … {TONE_EXEMPT_END}' 또는 '> [인용]/[법령]'으로 표시하세요."
            )
        if polite_total == 0:
            errors.append(f"존댓말({TONE_LABEL[wanted]}) 종결 문장이 없습니다.")
        else:
            minority = counts["haeyo"] if wanted == "hamnida" else counts["hamnida"]
            if minority / polite_total > TONE_MINORITY_MAX:
                errors.append(
                    f"어미 톤 혼용: {section} 글은 {TONE_LABEL[wanted]} 기준인데 "
                    f"다른 존댓말이 {minority}/{polite_total}건({minority / polite_total:.0%})입니다."
                )

    # (6) 표·FAQ
    if section in TABLE_REQUIRED_SECTIONS and not has_table:
        errors.append(f"{section} 글은 비교 표(|)가 1개 이상 필요합니다.")
    if faq_items and len(faq_items) < 3:
        errors.append(f"FAQ 항목이 {len(faq_items)}개입니다. 3개 이상으로 채워 주세요.")

    # (6-1) AI 작업 지시·메타 문구 혼입 금지(팩트 카드·프롬프트·작성 지침·가이드라인·검증기 등)
    summary_text = "\n".join(str(s) for s in summary) if isinstance(summary, list) else ""
    for label, snippet in find_ai_meta_leaks("\n".join(x for x in (title, desc, summary_text, body) if x)):
        errors.append(
            f"AI 작업 지시·메타 문구가 본문에 남아 있습니다('{label}'): “{snippet}” — "
            "이런 내부 지시 문구는 지우고, 독자에게 필요한 확인 안내로 다시 쓰세요."
        )

    # (6-2) 소제목(H2)-본문 불일치 가벼운 검사(특정 은행 소제목 아래 다른 은행 첫 문단)
    errors.extend(h2_body_mismatch_errors(body))

    # (7) 외부 공식 출처 링크(본문 링크 1개 이상, 운세 예외)
    if section not in SOURCE_EXEMPT_SECTIONS:
        ext_links = re.findall(r"\]\((https://[^)\s]+)\)", body)
        if not ext_links:
            errors.append("본문에 공식 출처 https 링크가 1개 이상 필요합니다.")

    # (8) 이미지: 대표 1장 + 본문 1장 이상, alt 비어 있지 않음, 실제 파일·매니페스트 존재
    errors.extend(media_errors(front, body, root))

    # (9) 본문 유사도 중복 차단: 기발행 content/ 대비 rapidfuzz token_set_ratio ≥ 85.0
    #     (검증 대상 파일 이름이 있을 때만 — 자기 자신 파일은 제외하고 비교한다.)
    if name:
        errors.extend(body_similarity_errors(body, section=section, name=name, root=root))

    # --- 3. AI 상투 문구 ----------------------------------------------------
    # 2026-12-26: 표현 몇 개로 반려하지 않는다. 생성 단계에서 자동 치환하고,
    # 남은 것은 cliche_warnings()로 권장 정리만 안내한다(반려 사유 아님).

    # --- 4. yearly_constants 대조 ------------------------------------------
    year = _target_year(front, body)
    if year is not None:
        for c in constants:
            if c.get("year") != year:
                continue
            confirmed = c.get("confirmed")
            keywords = c.get("keywords") or []
            value = c.get("value")
            unit = c.get("unit", "")

            # 4-1. 이전 연도 값 차단 (예: 2027년 글에 2026년 최저임금 10,320원)
            prev = c.get("previous")
            if confirmed == "confirmed" and prev and isinstance(prev, dict):
                pv = prev.get("value")
                pu = prev.get("unit", unit)
                for variant in _number_variants(pv):
                    pat = re.compile(r"(?<![\d,])" + re.escape(variant) + r"\s*" + _unit_regex(pu))
                    if pat.search(body):
                        errors.append(
                            f"이전 연도 값 감지: {c['key']}의 {prev.get('year')}년 값 "
                            f"'{variant}{pu}'이(가) {year}년 글 본문에 있습니다."
                        )
                        break

            for kw in keywords:
                for line in body.split("\n"):
                    if kw not in line:
                        continue
                    matches = NUM_UNIT_RE.findall(line)
                    if not matches:
                        continue
                    if confirmed == "unconfirmed":
                        if "확인 필요" not in line:
                            errors.append(
                                f"미확정 상수 '{kw}'({c['key']}) 주변에 숫자가 있습니다: "
                                f"“{line.strip()[:80]}” — '확인 필요'로 표기하거나 숫자를 빼세요."
                            )
                    elif isinstance(value, (int, float)) and not isinstance(value, bool):
                        allowed = {float(value)}
                        for rv in c.get("related_values") or []:
                            if isinstance(rv, (int, float)):
                                allowed.add(float(rv))
                        for raw_num, matched_unit in matches:
                            n = _to_number(raw_num)
                            # 단위가 다르면(예: 원 상수에 '%') 검사하지 않는다.
                            if matched_unit in ("%", "퍼센트") and unit == "원":
                                continue
                            if matched_unit != "%" and matched_unit != "퍼센트" and unit == "%":
                                continue
                            if n not in allowed:
                                errors.append(
                                    f"확정 상수 '{kw}'({c['key']})와 다른 숫자 '{raw_num}{matched_unit}' 감지: "
                                    f"공식 값은 {value:,}{unit if unit != '%' else '%'}입니다. “{line.strip()[:80]}”"
                                )
                                break
    return errors


def sanitize_ai_cliches(text: str, tone: str = "") -> str:
    """가벼운 AI 상투 표현을 자연스러운 표현으로 자동 치환한다(생성 후처리).

    - '제공합니다' → '알려드립니다'(합니다체) / '알려드려요'(해요체) 등 톤에 맞게 치환
    - 문장 첫머리의 '물론,'은 지운다('~은 물론 ~도'는 그대로 둠)
    """
    if not text:
        return text
    out = text
    mapping = CLICHE_SOFT_REPLACEMENTS.get(tone) or CLICHE_SOFT_REPLACEMENTS["hamnida"]
    for src, dst in mapping.items():
        out = out.replace(src, dst)
    out = _INITIAL_MULLON_RE.sub(r"\1", out)
    return out


def sanitize_article(art: dict, section: str = "") -> dict:
    """초안 dict(title·description·summary·body)의 AI 상투 표현·AI 메타 지시 문구를 일괄 정리한다."""
    tone = SECTION_TONE.get(section, "")
    out = dict(art)
    for key in ("title", "description", "body"):
        if isinstance(out.get(key), str):
            out[key] = strip_ai_meta_leaks(sanitize_ai_cliches(out[key], tone))
    if isinstance(out.get("summary"), list):
        out["summary"] = [strip_ai_meta_leaks(sanitize_ai_cliches(str(s), tone)) for s in out["summary"]]
    return out


def cliche_warnings(front: dict, body: str) -> list[str]:
    """남아 있는 AI 상투 문구를 권장 정리 항목으로 돌려준다(반려 사유 아님)."""
    searchable = (front.get("title", "") + "\n" + front.get("description", "") + "\n" + body)
    return [f"AI 상투 문구 권장 정리: '{phrase}'" for phrase in AI_CLICHE_PHRASES if phrase in searchable]


# ── 같은 사실 반복 경고(2026-12-27) ────────────────────────────────────────
# 반려(hard error)가 아닌 권장 정리 항목이다. 정보성 글은 표·본문·FAQ의 재요약이 불가피하고
# 기존 발행 글에도 유사 문장이 있어(실측 최고 93점) 임계 88 + 15자 이상의 '거의 같은 문장'만
# 경고한다. 과검출 위험 때문에 자동 삭제·반려에는 쓰지 않는다.
REPETITION_WARNING_THRESHOLD = 72.0
REPETITION_MIN_CHARS = 12
# 상투·오타 의심 표현(권장 정리용 경고 — 반려 아님). 2026-12-27 2차 회의.
FILLER_WARNING_PHRASES: tuple[str, ...] = (
    "안전 수치", "과정이 중요해", "것이 필요해요", "각별한 주의가 요구되는",
)


def filler_warnings(body: str) -> list[str]:
    """흔한 오타('안전 수치' → '안전 수칙')와 공허한 filler 문장을 권장 정리 항목으로 돌려준다."""
    return [f"상투·오타 의심 표현 권장 정리: '{p}'" for p in FILLER_WARNING_PHRASES if p in (body or "")]


def repetition_warnings(body: str) -> list[str]:
    """본문 산문에 거의 같은 문장이 두 번 이상 나오는지 권장 정리 항목으로 돌려준다.

    - 숫자를 지운 뼈대 문장으로 비교한다(날짜·매체명만 바뀌고 같은 사실을 두 번 쓴 경우를 잡기 위함).
    - 두 문장에 숫자가 있고 서로 다르면(예: 주의보 '-12℃' vs 경보 '-15℃' 기준) 서로 다른 조건을
      나열한 정상 문장이므로 경고하지 않는다(오탐 방지).
    """
    if _rf_fuzz is None:
        return []
    content, _ = split_faq(body)
    plain = _html_to_text(render_markdown(_prose_for_sentences(content)))
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", plain) if s.strip()]
    rows: list[tuple[str, frozenset, str]] = []
    for s in sents:
        n = re.sub(r"[\s\W_]+", "", s)
        base = re.sub(r"\d+", "", n)
        if len(base) < REPETITION_MIN_CHARS:
            continue
        rows.append((base, frozenset(re.findall(r"\d[\d.,]*", s)), s))
    out: list[str] = []
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            di, dj = rows[i][1], rows[j][1]
            if di and dj and di != dj:  # 양쪽 모두 숫자가 있고 다르면 다른 조건·사실
                continue
            score = float(_rf_fuzz.ratio(rows[i][0], rows[j][0]))
            if score >= REPETITION_WARNING_THRESHOLD:
                out.append(
                    f"같은 사실 반복 의심({score:.0f}점): “{rows[i][2][:50]}” ↔ “{rows[j][2][:50]}” — "
                    "기사 하나는 한 문장으로만 쓰고, 새 정보가 없으면 한쪽을 지우세요."
                )
                if len(out) >= 5:
                    return out
    return out


def validate_file(path: Path | str, constants: list[dict] | None = None, root: Path | str | None = None) -> list[str]:
    p = Path(path)
    constants = constants if constants is not None else load_constants()
    text = p.read_text(encoding="utf-8")
    front, body = parse_front_matter(text)
    section = p.parent.name if p.parent.name in SECTIONS else ""
    return validate_text(front, body, constants, section=section, name=p.name, root=root)


def warnings_for_file(path: Path | str) -> list[str]:
    p = Path(path)
    front, body = parse_front_matter(p.read_text(encoding="utf-8"))
    return cliche_warnings(front, body)


def iter_post_files(content_dir: Path | str = CONTENT_DIR) -> list[Path]:
    base = Path(content_dir)
    files: list[Path] = []
    for sec in SECTIONS:
        d = base / sec
        if d.is_dir():
            files.extend(sorted(p for p in d.glob("*.md") if not p.name.startswith("_")))
    return files


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    constants = load_constants()
    files = [Path(a) for a in argv] if argv else iter_post_files()
    if not files:
        print("[validate_post] 검증할 글이 없습니다.")
        return 0
    failed = 0
    for f in files:
        errs = validate_file(f, constants)
        warns = warnings_for_file(f)
        if errs:
            failed += 1
            print(f"[FAIL] {f}")
            for e in errs:
                print(f"  - {e}")
        else:
            print(f"[OK]   {f}")
            for w in warns:
                print(f"  ~ {w}")
    print(f"[validate_post] {len(files) - failed}/{len(files)} 통과")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
