#!/usr/bin/env python3
"""쇼츠 음성 자동 검수·컷 분할.

1) Whisper 생략 0% 검증 — 1.0배속 원본 전사문과 대본(발음 표기)을 문자 단위 정렬:
   누락 글자 0개 · 컷별 문장이 전사문에 그대로 존재 · 유사도 ≥ 0.97.
2) 컷 분할 — Whisper 단어 시각을 앵커로 발화 onset/offset 을 검출해 앞 0.20s · 뒤 0.22s 무음 여유를 붙이고
   FFmpeg `atempo=1.20` 로 배속한다.
3) 끝음절 잘림 0% — 각 컷(1.2배속) 앞·뒤 0.15초 평균 RMS 가 -40 dBFS 이하여야 통과.
"""
from __future__ import annotations

import difflib
import math
import re
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

try:
    from . import config, speech
except ImportError:  # 스크립트로 직접 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import config  # type: ignore[no-redef]
    import speech  # type: ignore[no-redef]


class VerifyError(RuntimeError):
    pass

# 2026-12-29 최종 합의 정렬 게이트 — '1글자 치환도 탈락' 폐기, 전체/컷별 유사도 + 핵심 토큰 exact.
ALIGN_PRECISION_MIN = config.ALIGN_PRECISION_MIN
ALIGN_COVERAGE_MIN = config.ALIGN_COVERAGE_MIN
ALIGN_CUT_SIM_MIN = config.ALIGN_CUT_SIM_MIN
ALIGN_CUT_SIM_WARN = config.ALIGN_CUT_SIM_WARN
ALIGN_OMITTED_RATE_MAX = config.ALIGN_OMITTED_RATE_MAX
SPEECH_RATE_MIN = config.SPEECH_RATE_MIN
SPEECH_RATE_MAX = config.SPEECH_RATE_MAX

POLARITY_WORDS = ("불가", "제외", "이상", "이하", "초과", "미만", "인상", "인하", "상승", "하락",
                  "없", "않", "안", "못")
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
_TAG_LEAK_RE = re.compile(r"long\s*pause|롱\s*포즈", re.I)
# 극성 한 글자(안·못)는 관용 부사 형태만 인정 — '안내·안전·안심·안경' 같은 일반 낱말 오탐 방지
_AN_MO_FOLLOW = frozenset("되하합했한받보챙지가남오먹들쓸쓰잘맞싶")
# 두 글자 이상 극성어 뒤에 붙는 어미·조사(어절 경계 검사)
_POL_TAILS = ("이", "은", "는", "도", "을", "를", "부터", "까지", "인", "이면", "이라", "이었", "입",
              "에", "만", "씩", "과", "와", "나", "로", "라", "었", "였", "으", "되", "됩", "하",
              "했", "해", "한", "할", "함", "합", "일", "임")


def norm_text(s: str) -> str:
    """비교용 정규화 — 숫자를 TTS 발음 표기로 맞춘 뒤 한글 수사도 아라비아 숫자로 통일하고 영숫자만 남긴다.

    대본의 tts_text("구백만 원", "십육 자리")와 Whisper 전사("900만 원", "열여섯 자리")처럼
    숫자 표기가 달라도 speech.canonical_numbers 를 양쪽에 똑같이 적용해 같은 문자열로 비교한다.
    "삼 년간"·"삼년간"·"3 년간"·"3년간" 은 모두 "3년간" 하나로 통일된다.
    """
    return "".join(ch.lower() for ch in speech.canonical_numbers(s) if ch.isalnum())


# ---------------------------------------------------------------- 1) 정렬 게이트(2026-12-29 새 설계)
def _eojeol_has_polarity(tok: str, w: str) -> bool:
    """한 어절이 극성어 w 를 '어절 경계'로 포함하는지 — 안내·안전·이상한 같은 오탐을 막는다."""
    if tok == w:
        return True
    if not tok.startswith(w):
        return False
    rest = tok[len(w):]
    if w in ("안", "못"):
        return bool(rest) and rest[0] in _AN_MO_FOLLOW
    if w in ("없", "않"):
        return True
    if w == "이상" and rest.startswith(("한", "하게", "해", "했", "합", "히", "함")):
        return False     # '이상한' = strange
    return any(rest.startswith(t) for t in _POL_TAILS)


def polarity_tokens(text: str) -> list[str]:
    """텍스트의 극성어를 등장 순서대로 뽑는다(어절 경계 기준)."""
    s = speech.canonical_numbers(text)
    out: list[str] = []
    for m in re.finditer(r"[가-힣]+", s):
        tok = m.group(0)
        for w in POLARITY_WORDS:
            if _eojeol_has_polarity(tok, w):
                out.append(w)
                break
    return out


def _number_tokens(norm: str) -> list[str]:
    return _NUM_RE.findall(norm or "")


def _subsequence(expected: list[str], got: list[str]) -> bool:
    """expected 숫자 토큰이 got 토큰에 같은 순서·같은 값으로 모두 존재하는지."""
    it = iter(got)
    return all(any(x == y for y in it) for x in expected)


def _best_window(cue: str, got: str, cursor: int) -> tuple[float, int]:
    """컷 정규화 문자열과 전사문의 길이±4 창 중 최댓값 — cursor 를 단조 증가시켜 순서를 보장한다."""
    n = len(cue)
    if n == 0:
        return 1.0, cursor
    if cursor >= len(got):
        return 0.0, cursor
    best_r, best_p = -1.0, cursor
    lo_len, hi_len = max(2, n - 4), n + 4
    for L in range(lo_len, hi_len + 1):
        if L > len(got) - cursor + 4:
            break
        last_p = len(got) - L
        if last_p < cursor:
            if best_r < 0:
                # 남은 전사문이 창보다 짧으면 남은 전체와 비교
                r = difflib.SequenceMatcher(None, cue, got[cursor:]).ratio() if cursor < len(got) else 0.0
                if r > best_r:
                    best_r, best_p = r, cursor
            break
        for p in range(cursor, last_p + 1):
            r = difflib.SequenceMatcher(None, cue, got[p:p + L]).ratio()
            if r > best_r:
                best_r, best_p = r, p
                if r >= 0.999:
                    return round(r, 4), p
    return round(max(best_r, 0.0), 4), best_p


def _apply_pron_map(norm_s: str, pairs: list[tuple[str, str]]) -> str:
    """발음 표기↔원어 약어를 한쪽 표기로 통일한다 — 예: '아이알피'↔'irp'(Whisper 가 IRP 로 적는 경우)."""
    for k, v in pairs:
        if k and v and k != v and k in norm_s:
            norm_s = norm_s.replace(k, v)
    return norm_s


def alignment_check(tts_texts: list[str], whisper_text: str, *, duration: float | None = None,
                    locked_tokens: list[str] | None = None, pron_map: dict | None = None,
                    similarity_min: float = config.ALIGN_SIMILARITY_MIN) -> dict:
    """2026-12-29 최종 합의 정렬 게이트.

    폐기: omitted_chars==0 단독 탈락 · '모든 컷 exact substring' 단독 조건.
    통과(모두 만족): coverage≥0.97 · precision≥0.85 · 컷별 best-window 유사도≥0.90(단조 커서) ·
    숫자 토큰 순서·값 exact · 극성어 어절 경계 exact · locked_tokens(고유명사·약어) exact ·
    omitted_rate≤0.01 · 말속도 0.13~0.30초/정규화글자(1.0x WAV duration) · <long pause> 태그 낭독 흔적 없음.
    """
    texts = [str(t) for t in (tts_texts or [])]
    exp_raw = " ".join(texts)
    exp = norm_text(exp_raw)
    got = norm_text(whisper_text)
    # pron_map(발음↔원어 약어) 쌍은 양쪽을 같은 표기로 통일해 비교한다.
    # Whisper 는 TTS 가 '아이알피'라고 읽은 것을 'IRP' 로 적기 때문에, 이 통일이 없으면 약어 한 곳만으로
    # 컬 마다 유사도가 0.90 아래로 떨어진다(2026-12-30 IRP 실사고: min_cut 0.8955 — 실제 발음은 정상).
    pmap_early = pron_map if isinstance(pron_map, dict) else {}
    pron_pairs: list[tuple[str, str]] = []
    for k, v in pmap_early.items():
        vals = [v] if isinstance(v, str) else ([str(x) for x in v] if isinstance(v, (list, tuple)) else [])
        for vv in vals:
            nk, nv = norm_text(str(k)), norm_text(vv)
            if nk and nv and nk != nv:
                pron_pairs.append((nk, nv))
    if pron_pairs:
        exp = _apply_pron_map(exp, pron_pairs)
        got = _apply_pron_map(got, pron_pairs)
    sm = difflib.SequenceMatcher(None, exp, got, autojunk=False)
    missing, extra, subs = [], [], []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        e_txt, g_txt = exp[i1:i2], got[j1:j2]
        if tag == "delete":
            missing.append({"expected": e_txt, "at_char": i1})
        elif tag == "insert":
            extra.append({"got": g_txt, "at_char": j1})
        elif tag == "replace":
            subs.append({"expected": e_txt, "got": g_txt, "at_char": i1})
    matched = sum(i2 - i1 for tag, i1, i2, _j1, _j2 in sm.get_opcodes() if tag == "equal")
    omitted_chars = sum(len(m["expected"]) for m in missing)
    omitted_rate = round(omitted_chars / max(1, len(exp)), 4)
    coverage = round(matched / max(1, len(exp)), 4)
    precision = round(matched / max(1, len(got)), 4)
    similarity = round(sm.ratio(), 4)

    # 2) 컷별 best-window 유사도 (단조 커서)
    cut_sims: list[float] = []
    cuts: list[dict] = []
    cursor = 0
    for i, t in enumerate(texts):
        nt = norm_text(t)
        if pron_pairs:
            nt = _apply_pron_map(nt, pron_pairs)
        r, p = _best_window(nt, got, cursor)
        cut_sims.append(round(float(r), 4))
        cuts.append({"index": i, "chars": len(nt), "found_in_transcript": bool(nt) and nt in got,
                     "best_sim": round(float(r), 4), "best_pos": p, "warn": bool(r < ALIGN_CUT_SIM_WARN)})
        cursor = max(cursor, p + max(1, len(nt) - 4))
    min_cut_sim = min(cut_sims) if cut_sims else 1.0
    order_ok = bool(cut_sims) and all(s >= ALIGN_CUT_SIM_MIN for s in cut_sims)
    cut_sim_ok = min_cut_sim >= ALIGN_CUT_SIM_MIN

    # 3) 숫자 토큰 순서·값 exact
    exp_nums = _number_tokens(exp)
    got_nums = _number_tokens(got)
    nums_ok = _subsequence(exp_nums, got_nums)

    # 4) 극성어 어절 경계 exact
    exp_pol = polarity_tokens(exp_raw)
    got_pol = polarity_tokens(whisper_text)
    polarity_ok = exp_pol == got_pol

    # 5) 고유명사·약어 locked_tokens exact (pron_map 역매핑 허용)
    locked_list = [str(x) for x in (locked_tokens or []) if str(x).strip()]
    locked_missing: list[str] = []
    pmap = pron_map if isinstance(pron_map, dict) else {}
    for tok in locked_list:
        variants = [tok]
        pv = pmap.get(tok)
        if isinstance(pv, str):
            variants.append(pv)
        elif isinstance(pv, (list, tuple)):
            variants.extend(str(x) for x in pv)
        # 역매핑(발음 -> 원어)도 허용: pron_map 의 값이 tok 인 키들
        for k, v in pmap.items():
            if v == tok or (isinstance(v, (list, tuple)) and tok in v):
                variants.append(str(k))
        norms = [norm_text(v) for v in variants]
        if not any(vn and vn in got for vn in norms):
            locked_missing.append(tok)
    locked_ok = not locked_missing

    # 6) omitted_rate
    omitted_ok = omitted_rate <= ALIGN_OMITTED_RATE_MAX

    # 7) 말속도 0.13~0.30초/정규화글자 (atempo 전 1.0x WAV duration 기준)
    sec_per_char = round(float(duration) / max(1, len(exp)), 4) if duration else None
    dur_ok = None if sec_per_char is None else (SPEECH_RATE_MIN <= sec_per_char <= SPEECH_RATE_MAX)

    # 8) <long pause> 태그 낭독 흔적
    tag_leak = bool(_TAG_LEAK_RE.search(str(whisper_text or "")))

    # 통과 조건
    coverage_ok = coverage >= similarity_min and coverage >= ALIGN_COVERAGE_MIN
    precision_ok = precision >= ALIGN_PRECISION_MIN
    fail_reasons: list[str] = []
    if not coverage_ok:
        fail_reasons.append("coverage")
    if not precision_ok:
        fail_reasons.append("precision")
    if not cut_sim_ok:
        fail_reasons.append("cut_sim")
    if not nums_ok:
        fail_reasons.append("numbers")
    if not polarity_ok:
        fail_reasons.append("polarity")
    if not locked_ok:
        fail_reasons.append("locked")
    if not omitted_ok:
        fail_reasons.append("omitted_rate")
    if dur_ok is False:
        fail_reasons.append("speech_rate")
    if tag_leak:
        fail_reasons.append("tag_leak")
    warnings: list[str] = []
    for c in cuts:
        if ALIGN_CUT_SIM_MIN <= c["best_sim"] < ALIGN_CUT_SIM_WARN:
            warnings.append(f"cut {c['index']} 유사도 {c['best_sim']:.3f} (0.90~0.93 비핵심 1자 치환 가능 — 통과·확인 권장)")
    passed = not fail_reasons
    return {
        "expected_chars": len(exp), "got_chars": len(got),
        "similarity": similarity, "similarity_min": similarity_min,
        "coverage": coverage, "coverage_min": ALIGN_COVERAGE_MIN,
        "precision": precision, "precision_min": ALIGN_PRECISION_MIN,
        "omitted_count": len(missing), "omitted_chars": omitted_chars, "omitted_rate": omitted_rate,
        "omitted_rate_max": ALIGN_OMITTED_RATE_MAX,
        "substituted_expected_chars": sum(len(s["expected"]) for s in subs),
        "omitted": missing[:20], "extra_count": len(extra), "extra": extra[:10],
        "substituted_count": len(subs), "substituted": subs[:10],
        "cuts": cuts, "cut_sims": cut_sims, "min_cut_sim": round(float(min_cut_sim), 4),
        "order_ok": order_ok,
        "nums_ok": nums_ok, "expected_numbers": exp_nums, "got_numbers": got_nums,
        "polarity_ok": polarity_ok, "pol_ok": polarity_ok,
        "expected_polarity": exp_pol, "got_polarity": got_pol,
        "locked_ok": locked_ok, "locked_tokens": locked_list, "locked_missing": locked_missing,
        "sec_per_char": sec_per_char, "dur_ok": dur_ok,
        "tag_leak": tag_leak,
        "warnings": warnings, "fail_reasons": fail_reasons,
        # 예전 키 호환(정보용 — 통과 조건에는 쓰지 않는다)
        "pass_omission_zero": omitted_chars == 0 and all(c["found_in_transcript"] for c in cuts),
        "pass_similarity": coverage >= similarity_min,
        "pass": passed,
        "expected_raw": exp, "whisper_raw": got,
    }


# ---------------------------------------------------------------- 2) 컷 경계(Whisper 단어 시각)
def _word_stream(words: list[dict]) -> tuple[str, list[tuple[int, int, int]]]:
    stream, spans = "", []
    for wi, w in enumerate(words):
        t = norm_text(w.get("word") or "")
        if not t:
            continue
        spans.append((len(stream), len(stream) + len(t), wi))
        stream += t
    return stream, spans


def cut_spans(tts_texts: list[str], words: list[dict], log=print) -> list[dict]:
    """전사 단어 스트림에서 컷별 (첫 단어 시작, 마지막 단어 끝)을 찾는다. 못 찾으면 VerifyError."""
    stream, spans = _word_stream(words)
    if not stream:
        raise VerifyError("Whisper 단어 타임스탬프가 비어 있습니다")

    def char_to_word(idx: int) -> int:
        for a, b, wi in spans:
            if a <= idx < b:
                return wi
        raise VerifyError(f"문자 위치 매핑 실패: {idx}")

    cuts = []
    cursor = 0
    for ci, t in enumerate(tts_texts):
        cue = norm_text(t)
        if not cue:
            raise VerifyError(f"컷 {ci} 대본이 비어 있습니다")
        pos = stream.find(cue, cursor)
        matched = cue
        ratio = 1.0
        if pos < 0:
            best = (-1.0, -1, "")
            lo = max(cursor, 0)
            for L in range(max(2, len(cue) - 4), len(cue) + 5):
                hi = min(len(stream) - L, len(stream) - 1)
                for p in range(lo, hi + 1):
                    cand = stream[p:p + L]
                    r = difflib.SequenceMatcher(None, cue, cand).ratio()
                    if r > best[0]:
                        best = (r, p, cand)
            if best[1] < 0 or best[0] < 0.75:
                raise VerifyError(f"컷 {ci} 문장을 전사 단어열에서 찾지 못했습니다 (ratio={best[0]:.2f})")
            _, pos, matched = best
            ratio = round(best[0], 3)
            log(f"  [verify] fuzzy cut {ci}: ratio={ratio}")
        end = pos + len(matched) - 1
        w0, w1 = char_to_word(pos), char_to_word(end)
        cuts.append({"index": ci, "start": float(words[w0]["start"]), "end": float(words[w1]["end"]),
                     "w0": w0, "w1": w1, "matched_ratio": ratio})
        cursor = pos + len(matched)
    return cuts


# ---------------------------------------------------------------- 오디오 유틸
def decode_mono(path: str | Path, sr: int = config.FS) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "s16le", "-ac", "1", "-ar", str(sr), "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def rms_frames(x: np.ndarray, sr: int, win_ms: int = 10) -> np.ndarray:
    w = sr * win_ms // 1000
    n = len(x) // w
    if n == 0:
        return np.zeros(0, dtype=np.float32)
    return np.sqrt(np.mean(x[: n * w].reshape(n, w) ** 2, axis=1) + 1e-12)


def to_db(x):
    return 20 * np.log10(np.maximum(x, 1e-12))


def write_wav(path: str | Path, x: np.ndarray, sr: int = config.FS) -> None:
    pcm = np.clip(np.round(x * 32767.0), -32767, 32767).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def probe_duration(path: str | Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True, check=True)
    return float(r.stdout.strip())


def _find_word_start(cue: str, words: list[dict], word_stream: str, wspans: list[tuple[int, int, int]],
                     cursor_char: int, limit_char: int) -> tuple[float | None, int]:
    c = norm_text(cue)
    if not c:
        return None, cursor_char
    p = word_stream.find(c, cursor_char, limit_char)
    matched_len = len(c)
    if p < 0:
        # Whisper 가 한 글자를 빠뜨린 경우(조사·단위) 한 글자 삭제 변형 허용
        cands = []
        for i in range(len(c)):
            v = c[:i] + c[i + 1:]
            if len(v) < 2:
                continue
            q = word_stream.find(v, cursor_char, limit_char)
            if q >= 0:
                cands.append((q, len(v)))
        if not cands:
            return None, cursor_char
        p, matched_len = min(cands)
    for a, b, wi in wspans:
        if a <= p < b:
            return float(words[wi]["start"]), p + matched_len
    return None, cursor_char


# ---------------------------------------------------------------- 3) 컷 분할 + 잘림 체크 + atempo
def _quiet_run(fdb: np.ndarray, lo: int, hi: int, anchor_db: float = config.ANCHOR_DB) -> tuple[int, int] | None:
    """[lo,hi) 프레임에서 anchor_db 이하가 가장 길게 이어지는 무음 구간 (start, end_exclusive) 를 찾는다."""
    seg = fdb[lo:hi] <= anchor_db
    best: tuple[int, int] | None = None
    s = None
    for i, v in enumerate(seg):
        if v and s is None:
            s = i
        elif not v and s is not None:
            if best is None or (i - s) > (best[1] - best[0]):
                best = (s, i)
            s = None
    if s is not None and (best is None or (len(seg) - s) > (best[1] - best[0])):
        best = (s, len(seg))
    if best is None:
        return None
    return lo + best[0], lo + best[1]


def find_cut_boundaries(fdb: np.ndarray, spans: list[dict], dur_total: float, *,
                        anchor_db: float = config.ANCHOR_DB, search_sec: float = config.BOUNDARY_SEARCH_SEC,
                        min_gap_sec: float = config.MIN_GAP_SEC, log=print) -> list[float]:
    """컷 사이 무음 구간의 한가운데를 경계로 잡는다.

    Whisper 단어 시각은 앞뒤로 0.1~0.5초 틀어지기도 해(실측: 단어 시작 0.5초 이른 경우 있음),
    단어 시각은 찾기(앵커)에만 쓰고 실제 분할 경계는 오디오 에너지의 가장 긴 무음 구간으로 정한다.
    """
    bounds: list[float] = []
    for k in range(len(spans) - 1):
        mid = (spans[k]["end"] + spans[k + 1]["start"]) / 2.0
        lo = max(0, int(math.floor((mid - search_sec) * 100)))
        hi = min(len(fdb), int(math.ceil((mid + search_sec) * 100)))
        run = _quiet_run(fdb, lo, hi, anchor_db)
        if run is None or (run[1] - run[0]) < int(round(min_gap_sec * 100)):
            raise VerifyError(
                f"컷 {k}→{k + 1} 사이에 무음 간격이 없습니다 (mid={mid:.2f}s, "
                f"run={'none' if run is None else f'{(run[1] - run[0]) / 100:.2f}s'})")
        center = (run[0] + run[1]) / 2.0 * 0.01
        bounds.append(center)
        log(f"  [verify] boundary {k}→{k + 1}: silence {run[0] * 0.01:.2f}–{run[1] * 0.01:.2f}s "
            f"({(run[1] - run[0]) / 100:.2f}s) → cut at {center:.2f}s")
    return bounds


def _seg_db(seg: np.ndarray) -> float:
    if len(seg) == 0:
        return -120.0
    return float(20 * np.log10(max(float(np.sqrt(np.mean(seg.astype(np.float64) ** 2))), 1e-12)))


def decay_grade(speech: np.ndarray, sr: int = config.FS) -> dict:
    """끝 30ms decay 이중 판정(2026-12-29 최종 합의).

    - decay ≤ -30dB → PASS
    - -30 < decay ≤ -26dB → 끝 40ms 피크·감쇠 슬로프 재검사 → 통과 시 15ms 페이드아웃 + WARN
    - decay > -26dB 또는 끝 20ms RMS > -28 dBFS → FAIL
    """
    n30, n20, n40 = max(1, int(0.030 * sr)), max(1, int(0.020 * sr)), max(1, int(0.040 * sr))
    seg = speech[-min(len(speech), n40):]
    last30 = _seg_db(speech[-min(len(speech), n30):])
    last20 = _seg_db(speech[-min(len(speech), n20):])
    peak40 = float(to_db(np.max(np.abs(seg)) + 1e-12)) if len(seg) else -120.0
    out = {"decay_db": round(last30, 1), "last20_db": round(last20, 1), "peak40_db": round(peak40, 1),
           "slope_db": None, "fade_ms": 0}
    if last20 > config.DECAY_END20_DB:
        out.update(grade="fail", reason="end20_loud")
        return out
    if last30 <= config.DECAY_CHECK_DB:
        out.update(grade="pass", reason="ok")
        return out
    if last30 <= config.DECAY_WARN_DB:
        if len(seg) >= 2 * n20:
            slope = _seg_db(seg[:n20]) - _seg_db(seg[-n20:])
        else:
            slope = _seg_db(seg[: max(1, len(seg) // 2)]) - _seg_db(seg[max(1, len(seg) // 2):])
        out["slope_db"] = round(slope, 1)
        if slope >= 3.0:
            out.update(grade="warn", reason="slope_ok", fade_ms=config.FADE_WARN_MS)
            return out
        out.update(grade="fail", reason="slope_flat")
        return out
    out.update(grade="fail", reason="decay_loud")
    return out


def split_cuts(wav_path: str | Path, whisper: dict, cuts: list[dict], out_dir: str | Path, *,
               atempo: float = config.ATEMPO, lead_sil: float = config.LEAD_SIL,
               trail_sil: float = config.TRAIL_SIL, tail_keep: float = config.TAIL_KEEP,
               log=print) -> tuple[dict, dict]:
    """cuts: [{"id","tts_text","steps":[{"lines","cue","hl"}]}]. 반환 (meta, report)."""
    out = Path(out_dir)
    pre_dir = out / "pre_1.0x"
    pre_dir.mkdir(parents=True, exist_ok=True)
    x = decode_mono(wav_path, config.FS)
    fr = rms_frames(x, config.FS, 10)
    fdb = to_db(fr)
    words = whisper.get("words") or []
    dur_total = len(x) / config.FS
    tts_texts = [c["tts_text"] for c in cuts]

    spans = cut_spans(tts_texts, words, log=log)
    bounds = find_cut_boundaries(fdb, spans, dur_total, log=log)

    word_stream, wspans = _word_stream(words)
    cut_char_ranges = []
    cur = 0
    for c in cuts:
        nt = norm_text(c["tts_text"])
        p = word_stream.find(nt, cur)
        if p < 0:
            p = cur
        cut_char_ranges.append((p, p + len(nt)))
        cur = p + len(nt)

    scenes_meta: list[dict] = []
    cut_reports: list[dict] = []
    n_cuts = len(cuts)
    for k, cut in enumerate(cuts):
        cid = cut["id"]
        ws_start, ws_end = spans[k]["start"], spans[k]["end"]
        rs = 0.0 if k == 0 else bounds[k - 1]
        re_ = dur_total if k == n_cuts - 1 else bounds[k]

        def _loud(a: float, b: float) -> np.ndarray:
            ia_ = max(0, int(math.floor(a * 100)))
            ib_ = min(len(fdb), int(math.ceil(b * 100)))
            if ib_ <= ia_:
                return np.zeros(0, dtype=int)
            return np.where(fdb[ia_:ib_] > config.ANCHOR_DB)[0] + ia_

        # Whisper 단어 시각 주변 ±창(단어 시각이 조금 틀어지는 것 보정)에서 발화 첫 프레임을 찾고,
        # 창이 비면 컷 영역 전체에서 다시 찾는다. 구간은 옆 컷과의 무음 경계(bounds) 안으로 제한한다.
        cand = _loud(max(rs, ws_start - 0.25), min(re_, ws_start + 0.60))
        if len(cand) == 0:
            cand = _loud(rs, re_)
        if len(cand) == 0:
            raise VerifyError(f"컷 {cid}: 발화 시작(onset)을 찾지 못했습니다")
        on_f = int(cand[0])
        cand2 = _loud(max(rs, ws_end - 0.60), min(re_, ws_end + 0.40))
        if len(cand2) == 0:
            cand2 = _loud(rs, re_)
        if len(cand2) == 0:
            raise VerifyError(f"컷 {cid}: 발화 끝(offset)을 찾지 못했습니다")
        off_f = int(cand2[-1]) + 1
        if off_f <= on_f:
            off_f = int(_loud(rs, re_)[-1]) + 1
        onset, offset = on_f * 0.01, off_f * 0.01
        if offset <= onset + 0.15:
            raise VerifyError(f"컷 {cid}: 발화 구간이 너무 짧습니다({onset:.2f}~{offset:.2f})")

        s_idx = int(round(onset * config.FS))
        # 자연 감쇠 꼬리: 발화 끝(offset) 뒤 마지막 소리가 -48dB 아래로 내려갈 때까지,
        # 최대 0.15초까지만 더 유지한다(빠른 감쇠는 기존 0.05초 그대로).
        tail_limit = (bounds[k] if k < n_cuts - 1 else dur_total) - 0.01
        tail_max = min(offset + 0.15, tail_limit)
        tail_end = min(offset + tail_keep, tail_limit)
        if tail_max > tail_end:
            # offset 뒤로 소리가 -48dB 아래 30ms 이상 이어지면 그 지점까지 꼬리로 보고,
            # 소리가 계속 높게 이어지면(=끝음절이 잘릴 위험) 최대 0.15초까지 따라간다.
            j = off_f
            j1 = min(len(fdb), int(math.ceil(tail_max * 100)))
            last_loud = off_f
            quiet_run = 0
            while j < j1:
                if fdb[j] > -48.0:
                    last_loud = j + 1
                    quiet_run = 0
                else:
                    quiet_run += 1
                    if quiet_run >= 3:
                        break
                j += 1
            if last_loud > off_f:
                tail_end = max(tail_end, last_loud * 0.01)
        tail_end = max(offset + 0.01, min(tail_end, tail_max))
        # ---- 2026-12-29: 끝 30ms decay 이중 판정 + tail_clip 이면 끝점을 뒤쪽으로만 0~+0.18초 연장 재검사
        def _slice(e_t: float) -> np.ndarray:
            ei = min(len(x), int(round(e_t * config.FS)))
            return x[s_idx:ei]

        base_end = tail_end
        grade = decay_grade(_slice(base_end), config.FS)
        extended = 0.0
        if grade["grade"] == "fail":
            next_ws = float(spans[k + 1]["start"]) if k < n_cuts - 1 else dur_total
            hard_limit = min(dur_total, next_ws - config.TAIL_NEXT_CLAMP_SEC) if k < n_cuts - 1 else dur_total
            max_end = min(base_end + config.TAIL_EXTEND_MAX_SEC, hard_limit)
            e_try = base_end + 0.005
            while e_try <= max_end + 1e-9:
                g2 = decay_grade(_slice(e_try), config.FS)
                if g2["grade"] != "fail":
                    grade = g2
                    extended = round(e_try - base_end, 3)
                    tail_end = e_try
                    break
                e_try += 0.005
        tail_end = max(offset + 0.01, min(tail_end, max(offset + 0.01, dur_total)))
        e_idx = min(len(x), int(round(tail_end * config.FS)))
        speech = x[s_idx:e_idx].copy()
        decay_db = grade["decay_db"]
        fi, fo = int(config.FS * 0.002), int(config.FS * 0.008)
        fade_ms = int(grade.get("fade_ms") or 0)
        if fade_ms:
            fo = int(config.FS * fade_ms / 1000.0)
        if fi > 0:
            speech[:fi] *= np.linspace(0, 1, fi, dtype=np.float32)
        if fo > 0 and len(speech) > fo:
            speech[-fo:] *= np.linspace(1, 0, fo, dtype=np.float32)
        decay_pass = grade["grade"] != "fail"
        decay_warn = grade["grade"] == "warn"
        if extended or decay_warn or not decay_pass:
            log(f"  [cuts] {cid}: decay {decay_db:.1f}dB grade={grade['grade']} "
                f"ext=+{extended:.2f}s fade={fade_ms}ms")

        lead_n = int(round(lead_sil * config.FS))
        trail_keep_n = int(round(tail_keep * config.FS))
        trail_pad_n = int(round((trail_sil - tail_keep) * config.FS))
        pre = np.concatenate([np.zeros(lead_n, dtype=np.float32), speech,
                              np.zeros(max(0, trail_pad_n), dtype=np.float32)])
        pre_wav = pre_dir / f"{cid}.wav"
        write_wav(pre_wav, pre, config.FS)
        pre_dur = probe_duration(pre_wav)
        trail_from_offset = pre_dur - ((offset - s_idx / config.FS) + lead_n / config.FS)

        out_wav = out / f"{cid}.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(pre_wav), "-af", f"atempo={atempo}",
                        "-ar", str(config.FS), "-ac", "1", "-c:a", "pcm_s16le", str(out_wav)], check=True)
        out_dur = probe_duration(out_wav)
        y = decode_mono(out_wav, config.FS)
        n_chk = int(round(config.CUT_CHECK_SEC * config.FS))
        n_chk = max(1, min(n_chk, len(y) // 2))
        tail_db = float(to_db(np.sqrt(np.mean(y[-n_chk:] ** 2) + 1e-18)))
        head_db = float(to_db(np.sqrt(np.mean(y[:n_chk] ** 2) + 1e-18)))

        # 자막 스텝 시각 — Whisper 단어 시작 시각 기준
        c0, c1 = cut_char_ranges[k]
        step_starts = []
        cur_char = c0
        for si, st in enumerate(cut.get("steps") or []):
            if si == 0:
                step_starts.append({"start": 0.0, "sync": "first"})
                continue
            cue = st.get("cue") or ""
            ws, cur_char = _find_word_start(cue, words, word_stream, wspans, cur_char, c1 + 20)
            if ws is None:
                frac = (cur_char - c0) / max(1, (c1 - c0))
                ws = onset + frac * (offset - onset)
                sync = "ratio-fallback"
            else:
                sync = f"word({ws:.2f})"
            t_post = max(0.0, (ws - onset + lead_sil - 0.04) / atempo)
            step_starts.append({"start": round(t_post, 3), "sync": sync})
        starts = [s["start"] for s in step_starts]
        for i in range(1, len(starts)):
            starts[i] = max(starts[i], starts[i - 1] + 0.45)
        starts = [min(a, max(0.0, out_dur - 0.25)) for a in starts]
        steps_out = []
        for i, st in enumerate(cut.get("steps") or []):
            a = starts[i]
            b = starts[i + 1] if i + 1 < len(starts) else out_dur
            steps_out.append({"lines": st.get("lines") or [], "cue": st.get("cue") or "",
                              "hl": st.get("hl") or [], "start": round(a, 3), "end": round(b, 3),
                              "sync": step_starts[i]["sync"]})

        gap_after = {"from": round(offset + tail_keep, 2), "to": None, "max_db": None}
        if k < n_cuts - 1:
            next_i1 = min(len(fdb), int(math.ceil(bounds[k] * 100)))
            gap = fdb[off_f:next_i1]
            gap_after["to"] = round(bounds[k], 2)
            gap_after["max_db"] = round(float(gap.max()), 1) if len(gap) else None

        rec = {
            "id": cid,
            "onset_1.0x": round(onset, 3), "offset_1.0x": round(offset, 3),
            "speech_1.0x": round(offset - onset, 3),
            "tail_kept_1.0x": round(tail_end - offset, 3),
            "tail_extended_sec": extended,
            "dur_1.2x": round(out_dur, 3),
            "trail_sil_from_offset_1.0x": round(trail_from_offset, 3),
            "tail_0.15s_rms_dbfs": round(tail_db, 1),
            "head_0.15s_rms_dbfs": round(head_db, 1),
            "last_30ms_speech_dbfs": round(decay_db, 1),
            "last_20ms_speech_dbfs": grade["last20_db"],
            "decay_grade": grade["grade"], "decay_warn": decay_warn, "decay_reason": grade["reason"],
            "decay_slope_db": grade["slope_db"], "fade_out_ms": fade_ms or 8,
            "tail_pass": tail_db <= config.CUT_CHECK_DB,
            "head_pass": head_db <= config.CUT_CHECK_DB,
            "decay_pass": decay_pass,
            "discarded_gap_after": gap_after,
        }
        rec["pass"] = rec["tail_pass"] and rec["head_pass"] and rec["decay_pass"]
        cut_reports.append(rec)
        log(f"[cuts] {cid}: {onset:.2f}-{offset:.2f}s -> {out_dur:.2f}s(1.2x) "
            f"tail={tail_db:.1f}dB head={head_db:.1f}dB decay={decay_db:.1f}dB pass={rec['pass']}")
        scenes_meta.append({
            "id": cid,
            "tts_text": cut["tts_text"],
            "wav": str(out_wav),
            "duration": round(out_dur, 3),
            "lead_sil_1.0x": lead_sil, "trail_sil_1.0x": trail_sil, "atempo": atempo,
            "tail_0.15s_rms_dbfs": round(tail_db, 1), "head_0.15s_rms_dbfs": round(head_db, 1),
            "steps": steps_out,
        })

    tail_all = all(c["tail_pass"] for c in cut_reports)
    head_all = all(c["head_pass"] for c in cut_reports)
    decay_all = all(c["decay_pass"] for c in cut_reports)
    report = {
        "source": {"file": str(wav_path), "dur_1.0x": round(dur_total, 3), "atempo": atempo,
                   "sample_rate": config.FS, "tail_check_db": config.CUT_CHECK_DB,
                   "tail_check_sec": config.CUT_CHECK_SEC, "decay_check_db": config.DECAY_CHECK_DB,
                   "lead_sil_1.0x": lead_sil, "trail_sil_1.0x": trail_sil},
        "whisper": {"model": whisper.get("model"), "word_count": len(words), "text": whisper.get("text", "")},
        "cut_checks": cut_reports,
        "all_tail_pass": tail_all, "all_head_pass": head_all, "all_decay_pass": decay_all,
        "all_pass": tail_all and head_all and decay_all,
    }
    meta = {"atempo": atempo, "scenes": scenes_meta, "total_speech_1.2x": round(sum(s["duration"] for s in scenes_meta), 3)}
    return meta, report


# ---------------------------------------------------------------- 4) 하이브리드 복구(단일 컷 재합성 스플라이스)
def defective_cuts(align: dict) -> list[int]:
    """정렬 게이트 결과에서 '그 컷만 결함'으로 의심되는 컷 인덱스 목록(컷 best-window 유사도 < 0.90)."""
    out: list[int] = []
    for c in align.get("cuts") or []:
        if float(c.get("best_sim", 1.0)) < ALIGN_CUT_SIM_MIN:
            out.append(int(c.get("index", 0)))
    return out


def _active_rms_db(x: np.ndarray, sr: int = config.FS, anchor_db: float = config.ANCHOR_DB) -> float:
    fr = rms_frames(x, sr, 10)
    if len(fr) == 0:
        return -120.0
    w = sr * 10 // 1000
    db = to_db(fr)
    sel = x[: len(fr) * w].reshape(len(fr), w)[db > anchor_db]
    if len(sel) == 0:
        return _seg_db(x)
    return _seg_db(sel.reshape(-1))


def _cos_join(a: np.ndarray, b: np.ndarray, n: int) -> np.ndarray:
    """a 끝 n샘플과 b 앞 n샘플을 코사인(사인/코사인) 크로스페이드로 잇는다."""
    if n <= 0 or len(a) < n or len(b) < n:
        return np.concatenate([a, b])
    t = np.linspace(0, np.pi / 2, n, dtype=np.float32)
    mix = a[-n:] * np.cos(t) + b[:n] * np.sin(t)
    return np.concatenate([a[:-n], mix, b[n:]])


def splice_cut(full_wav: str | Path, cut_wav: str | Path, cut_index: int, spans: list[dict],
               out_wav: str | Path, *, crossfade_ms: int | None = None,
               rms_tol_db: float = config.SPLICE_RMS_TOL_DB, log=print) -> dict:
    """TTS 결함이 확정된 컷 1개를 같은 모델·보이스로 단독 재합성한 wav 로 교체한다.

    - 교체 구간: 인접 컷과의 무음 경계(가운데) 사이 슬롯.
    - 15~30ms 코사인 크로스페이드(기본 20ms), RMS 매칭 ±1.5dB 이내.
    """
    xf_ms = int(crossfade_ms if crossfade_ms is not None else 20)
    xf_ms = max(config.SPLICE_XFADE_MS[0], min(config.SPLICE_XFADE_MS[1], xf_ms))
    xf = int(round(xf_ms / 1000.0 * config.FS))
    if not spans or cut_index < 0 or cut_index >= len(spans):
        raise VerifyError(f"스플라이스 컷 인덱스 오류: {cut_index}")
    x = decode_mono(full_wav, config.FS)
    fdb = to_db(rms_frames(x, config.FS, 10))
    dur_total = len(x) / config.FS
    bounds = find_cut_boundaries(fdb, spans, dur_total, log=lambda *a, **k: None)
    slot_s = 0.0 if cut_index == 0 else bounds[cut_index - 1]
    slot_e = dur_total if cut_index == len(spans) - 1 else bounds[cut_index]
    si, ei = int(round(slot_s * config.FS)), int(round(slot_e * config.FS))
    si, ei = max(0, si), min(len(x), ei)
    orig_slot = x[si:ei]
    y = decode_mono(cut_wav, config.FS)
    yfr = to_db(rms_frames(y, config.FS, 10))
    loud = np.where(yfr > config.ANCHOR_DB)[0]
    if len(loud) == 0:
        raise VerifyError("재합성 컷에서 발화 구간을 찾지 못했습니다")
    on = max(0, int(loud[0] * 0.01 * config.FS) - int(0.04 * config.FS))
    off = min(len(y), int((loud[-1] + 1) * 0.01 * config.FS) + int(0.04 * config.FS))
    y_trim = y[on:off].astype(np.float32).copy()
    orig_db = _active_rms_db(orig_slot)
    repl_db = _active_rms_db(y_trim)
    gain_db = max(-30.0, min(30.0, orig_db - repl_db))
    gain = float(10 ** (gain_db / 20.0))
    y_trim = np.clip(y_trim * gain, -1.0, 1.0).astype(np.float32)
    after_db = _active_rms_db(y_trim)
    diff_db = round(after_db - orig_db, 2)
    # 경계는 무음 슬롯 안이므로 앞뒤를 코사인 크로스페이드로 잇는다
    left, right = x[:si].astype(np.float32), x[ei:].astype(np.float32)
    merged = _cos_join(_cos_join(left, y_trim, xf), right, xf)
    write_wav(out_wav, merged, config.FS)
    info = {"output": str(out_wav), "cut_index": cut_index, "slot": [round(slot_s, 3), round(slot_e, 3)],
            "crossfade_ms": xf_ms, "gain_db": round(gain_db, 2), "rms_orig_db": round(orig_db, 2),
            "rms_repl_db": round(repl_db, 2), "rms_after_db": round(after_db, 2), "rms_diff_db": diff_db,
            "rms_ok": abs(diff_db) <= rms_tol_db, "dur_before": round(dur_total, 3),
            "dur_after": round(len(merged) / config.FS, 3)}
    log(f"[splice] cut {cut_index} → {info['output']} gain={info['gain_db']}dB rms_diff={diff_db}dB "
        f"xfade={xf_ms}ms dur {info['dur_before']}→{info['dur_after']}s")
    return info
