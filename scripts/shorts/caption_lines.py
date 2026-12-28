#!/usr/bin/env python3
"""자막 줄바꿈 — kiwipiepy 품사 기반 분할(오프라인·0토큰) + 안전 폴백.

생활콕 쇼츠 자막은 LLM 대본의 steps.lines(1~2줄, 한 줄 공백 제외 MAX_LINE_NOSPACE 자 이내)로 만든다.
LLM 이 줄을 너무 길게 주었을 때 LLM 을 다시 부르지 않고(0토큰) 여기서 어절(공백) 경계에서만 다시 나눈다.
kiwipiepy 로 각 어절의 품사를 보고
  - 어절 중간은 절대 쪼개지 않는다 → 조사·어미가 줄 첫머리에 홀로 떨어지지 않는다
  - 종결·연결 어미(EF/EC), 문장부호(SF/SP), 조사(J*) 뒤처럼 구(句)가 끝나는 자리에서 끊는다
  - 관형사·관형형(MM/ETM) 뒤, 의존명사(수·것·때…) 앞은 피한다
  - 강조어(hl) 가운데를 가로지르지 않는다
kiwipiepy 가 없는 환경이나 예외 입력에서는 같은 규칙의 어절 경계 DP 폴백으로 동작한다.
Kiwi 모델은 프로세스당 1회만 초기화해 재사용한다(초기화 약 1.5초).

직접 실행으로 결과를 볼 수 있다:
  python3 scripts/shorts/caption_lines.py "전월세 보증금 1억 원 이하 무주택 세대주는 17퍼센트까지 환급이 가능합니다." --max 18
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

try:
    from . import config
except ImportError:  # 스크립트로 직접 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import config  # type: ignore[no-redef]

# ---------------------------------------------------------------- Kiwi 1회 초기화
_KIWI = None
_KIWI_LOADED = False


def reset_kiwi_cache() -> None:
    """테스트용 — 캐시된 Kiwi 인스턴스 초기화."""
    global _KIWI, _KIWI_LOADED
    _KIWI = None
    _KIWI_LOADED = False


def get_kiwi():
    """Kiwi 인스턴스 1회 초기화 후 재사용. kiwipiepy 미설치·로드 실패면 None(폴백)."""
    global _KIWI, _KIWI_LOADED
    if not _KIWI_LOADED:
        _KIWI_LOADED = True
        try:
            from kiwipiepy import Kiwi  # type: ignore[import-not-found]

            _KIWI = Kiwi()
        except Exception:  # noqa: BLE001 — 미설치·모델 파일 없음 등 → 폴백
            _KIWI = None
    return _KIWI


def nospace_len(s: str) -> int:
    return len(re.sub(r"\s+", "", str(s or "")))


# ---------------------------------------------------------------- 품사 점수
_PUNCT_TAGS = frozenset({"SF", "SP", "SE", "SSO", "SSC", "SW"})
_GOOD_END_TAGS = {"EF": 6.0, "EC": 5.0, "ETN": 3.0}
_PARTICLE_TAGS = frozenset({"JKS", "JKO", "JKB", "JKV", "JKQ", "JKG", "JX", "JC"})
_MODIFIER_TAGS = frozenset({"MM", "ETM"})
_STEM_TAGS = frozenset({"VV", "VA", "VX", "XSV", "XSA"})
_NOUN_TAGS = frozenset({"NNG", "NNP", "NNB", "NR", "NP", "SL", "SN"})
# 줄 첫머리로 떨어지면 어색한 의존명사(앞말과 붙여 읽어야 하는 말)
DEPENDENT_NOUNS = frozenset({
    "수", "것", "거", "건", "걸", "줄", "게", "데", "듯", "뻔", "척", "만큼", "때", "때문",
    "분", "명", "년", "월", "일", "개", "가지", "주",
})
# kiwipiepy 가 없을 때의 폴백 어절 판별 — 홀로 쓰인 조사/어미류
BARE_PARTICLE_WORDS = frozenset({
    "은", "는", "이", "가", "을", "를", "에", "에서", "으로", "로", "의", "도", "만",
    "과", "와", "부터", "까지", "처럼", "보다", "이나", "나", "에게", "한테", "께",
    "밖에", "마저", "조차", "이며", "이고", "라서", "서", "고", "며", "지만", "는데",
})
MODIFIER_WORDS = frozenset({"두", "한", "세", "네", "다음", "이", "그", "저", "새", "옛", "첫", "몇", "각", "매", "우리", "제", "내"})
_FALLBACK_PARTICLE_SUFFIXES = (
    "에서는", "에서도", "으로는", "까지는", "부터는", "이라고", "이라는", "에서", "에게", "까지",
    "부터", "보다", "처럼", "으로", "라고", "이나", "은", "는", "이", "가", "을", "를", "의",
    "에", "로", "와", "과", "도", "만", "나", "고", "며", "면", "서", "지만",
)


def _boundary_penalty(last_tags: list[tuple[str, str]], next_tags: list[tuple[str, str]],
                      last_word: str, next_word: str) -> float:
    """어절 경계(앞 어절 뒤)에서 줄을 바꿀 때의 비용 — 낮을수록 자연스러운 줄바꿈."""
    cost = 0.0
    if last_tags:
        lt = last_tags[-1][1]
        if lt in _PUNCT_TAGS:
            cost -= 6.0
        elif lt in _GOOD_END_TAGS:
            cost -= _GOOD_END_TAGS[lt]
        elif lt in _PARTICLE_TAGS:
            cost -= 2.5
        elif lt in _MODIFIER_TAGS:
            cost += 6.0
        elif lt in _STEM_TAGS:
            cost += 4.0
        elif lt in _NOUN_TAGS:
            cost -= 1.0
    if last_word.endswith((",", ".", "!", "?", "…")):
        cost -= 2.0
    if next_tags:
        nt = next_tags[0][1]
        if nt.startswith("J") or nt.startswith("E"):
            cost += 8.0          # 조사·어미가 줄 첫머리에 홀로 오지 않게
        elif nt == "MM":
            cost += 2.0
        elif nt == "VX":
            cost += 6.0          # 보조용언('않았어요'·'있습니다')을 줄 첫머리에 두지 않는다
        elif nt in {"NNG", "NNP", "NNB"} and last_tags and last_tags[-1][1] in {"NNG", "NNP", "NNB"}:
            cost += 2.0          # 명사+명사(합성어·명사구) 경계는 조금 피한다(예: 신혼집 / 보증금)
        if last_tags and last_tags[-1][1] == "JKO" and nt in {"VV", "VA", "VX", "XSV", "XSA"}:
            cost += 4.0          # 목적어(을/를)와 서술어를 떼지 않는다(예: 숨을 / 죽였고)
    if next_word in DEPENDENT_NOUNS:
        cost += 5.0
    return cost


def _fallback_boundary_penalty(last_word: str, next_word: str) -> float:
    """kiwipiepy 없이 어절 표면형만으로 매기는 경계 비용(같은 규칙의 열화 판)."""
    cost = 0.0
    if last_word.endswith((",", ".", "!", "?", "…")):
        cost -= 6.0
    elif last_word.endswith(_FALLBACK_PARTICLE_SUFFIXES):
        cost -= 2.5
    if last_word in MODIFIER_WORDS or (len(last_word) == 1 and last_word in MODIFIER_WORDS):
        cost += 6.0
    if next_word in BARE_PARTICLE_WORDS:
        cost += 8.0
    if next_word in DEPENDENT_NOUNS:
        cost += 5.0
    return cost


def _tokenize_words(kiwi, text: str, words: list[str]) -> list[list[tuple[str, str]]] | None:
    """공백으로 나눈 어절별 [(형태, 품사)] 목록. 토큰화 실패 시 None."""
    spans: list[tuple[int, int]] = []
    pos = 0
    for w in words:
        i = text.find(w, pos)
        if i < 0:
            return None
        spans.append((i, i + len(w)))
        pos = i + len(w)
    try:
        toks = kiwi.tokenize(text)
    except Exception:  # noqa: BLE001 — 예외 입력 → 폴백
        return None
    out: list[list[tuple[str, str]]] = [[] for _ in words]
    for t in toks:
        for wi, (a, b) in enumerate(spans):
            if a <= t.start < b:
                out[wi].append((t.form, t.tag))
                break
    return out


# ---------------------------------------------------------------- 분할
def split_lines(text: str, max_chars: int | None = None, max_lines: int | None = None, *,
                protect=(), measure=None) -> list[str] | None:
    """한국어 문장을 어절(공백) 경계에서만 품사 기반으로 줄바꿈한다.

    - max_chars: 한 줄 최대 길이(기본 공백 제외 MAX_LINE_NOSPACE). measure 로 길이 재는 법을 바꿀 수 있다.
    - max_lines: 최대 줄 수(None 이면 제한 없음). 그 줄 수 안에 들어가지 못하면 None.
    - protect: 이 문자열(강조어 등)의 가운데를 가로지르는 줄바꿈은 피한다.
    - 단어 하나가 max_chars 보다 길면 쪼갤 수 없으므로 None(호출자가 기존 오류 처리).
    """
    max_chars = int(max_chars or config.MAX_LINE_NOSPACE)
    measure = measure or nospace_len
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    if not t:
        return []
    if measure(t) <= max_chars:
        return [t]
    words = t.split(" ")
    n = len(words)
    line_cap = n if max_lines is None else max(1, int(max_lines))

    spans: list[tuple[int, int]] = []
    pos = 0
    for w in words:
        i = t.find(w, pos)
        spans.append((i, i + len(w)))
        pos = i + len(w)

    # 강조어(protect) 가운데를 가로지르는 경계 → 가능한 한 피한다(다른 곳이 없으면 허용)
    forbidden: set[int] = set()
    for p in protect or ():
        p = str(p or "").strip()
        if not p:
            continue
        start = 0
        while True:
            k = t.find(p, start)
            if k < 0:
                break
            for j in range(1, n):
                if k < spans[j][0] < k + len(p):
                    forbidden.add(j)
            start = k + len(p)

    kiwi = get_kiwi()
    wtags = _tokenize_words(kiwi, t, words) if kiwi is not None else None
    if wtags is not None:
        bc = [0.0] + [_boundary_penalty(wtags[j - 1], wtags[j], words[j - 1], words[j]) for j in range(1, n)]
    else:
        bc = [0.0] + [_fallback_boundary_penalty(words[j - 1], words[j]) for j in range(1, n)]

    INF = float("inf")
    line_cost = [[INF] * (n + 1) for _ in range(n)]
    for i in range(n):
        s = ""
        for j in range(i + 1, n + 1):
            s = words[j - 1] if not s else s + " " + words[j - 1]
            m = measure(s)
            if m > max_chars:
                break
            c = 3.0 + 0.05 * (max_chars - m)
            if nospace_len(s) < 2:
                c += 20.0          # 한 글자 고아줄 회피
            line_cost[i][j] = c

    dp = [[INF] * (n + 1) for _ in range(line_cap + 1)]
    prev = [[-1] * (n + 1) for _ in range(line_cap + 1)]
    dp[0][0] = 0.0
    for l in range(1, line_cap + 1):
        for j in range(1, n + 1):
            best, bi = INF, -1
            for i in range(j - 1, -1, -1):
                if dp[l - 1][i] == INF:
                    continue
                lc = line_cost[i][j]
                if lc == INF:
                    continue
                br = 0.0 if i == 0 else bc[i] + (100.0 if i in forbidden else 0.0)
                val = dp[l - 1][i] + lc + br
                if val < best:
                    best, bi = val, i
            dp[l][j] = best
            prev[l][j] = bi

    best_l = min(range(1, line_cap + 1), key=lambda l: dp[l][n] + l * 0.001)
    if dp[best_l][n] == INF:
        return None
    cuts: list[tuple[int, int]] = []
    j, l = n, best_l
    while l > 0:
        i = prev[l][j]
        if i < 0:
            return None
        cuts.append((i, j))
        j, l = i, l - 1
    cuts.reverse()
    return [" ".join(words[i:j]) for i, j in cuts]


def refit_caption_lines(lines, *, max_chars: int | None = None, max_lines: int | None = None,
                        protect=()) -> list[str]:
    """검증 직전 자막 줄 목록 보정 — 너무 긴 줄이 있으면 어절 경계에서 다시 나눈다.

    이미 모든 줄이 길이 규칙에 맞으면 LLM 이 고른 줄바꿈을 그대로 둔다(불필요한 재분할 없음).
    다시 나눈 결과가 max_lines 안에 들어오지 못하거나 쪼갤 수 없는 한 단어면 원래 줄을 돌려주고,
    호출자가 기존처럼 '자막 줄이 너무 김' 오류로 LLM 재요청을 유도한다.
    """
    max_chars = int(max_chars or config.MAX_LINE_NOSPACE)
    max_lines = int(max_lines or config.MAX_LINES_PER_STEP)
    clean = [re.sub(r"\s+", " ", str(x or "")).strip() for x in (lines or [])]
    clean = [x for x in clean if x]
    if not clean or len(clean) > max_lines:
        return clean
    if all(nospace_len(ln) <= max_chars for ln in clean):
        return clean
    split = split_lines(" ".join(clean), max_chars=max_chars, max_lines=max_lines, protect=protect)
    if not split or len(split) > max_lines or not all(nospace_len(ln) <= max_chars for ln in split):
        return clean
    return split


def _main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="한국어 자막 줄바꿈 미리보기(kiwipiepy 품사 기반)")
    ap.add_argument("text", nargs="+")
    ap.add_argument("--max", type=int, default=config.MAX_LINE_NOSPACE, help="한 줄 최대 글자(공백 제외)")
    ap.add_argument("--max-lines", type=int, default=config.MAX_LINES_PER_STEP)
    args = ap.parse_args(argv)
    text = " ".join(args.text)
    lines = split_lines(text, args.max, args.max_lines)
    print("kiwipiepy:", "사용" if get_kiwi() is not None else "없음(폴백)")
    if lines is None:
        print("(분할 불가 — 한 단어가 최대 길이를 넘거나 줄 수 제한 초과)")
        print("  0]", text)
        return 1
    for i, ln in enumerate(lines, 1):
        print(f"  {i}] ({nospace_len(ln):2d}) {ln}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
