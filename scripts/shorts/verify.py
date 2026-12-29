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

# Whisper 환각(문장 중복 덧붙임)은 있어도 대본과 맞는 비중(precision)이 이 이상이면 통과
ALIGN_PRECISION_MIN = 0.80


def norm_text(s: str) -> str:
    """비교용 정규화 — 숫자를 TTS 발음 표기로 맞춘 뒤 한글 수사도 아라비아 숫자로 통일하고 영숫자만 남긴다.

    대본의 tts_text("구백만 원", "십육 자리")와 Whisper 전사("900만 원", "열여섯 자리")처럼
    숫자 표기가 달라도 speech.canonical_numbers 를 양쪽에 똑같이 적용해 같은 문자열로 비교한다.
    "삼 년간"·"삼년간"·"3 년간"·"3년간" 은 모두 "3년간" 하나로 통일된다.
    """
    return "".join(ch.lower() for ch in speech.canonical_numbers(s) if ch.isalnum())


# ---------------------------------------------------------------- 1) Whisper 생략 체크
def alignment_check(tts_texts: list[str], whisper_text: str,
                    similarity_min: float = config.ALIGN_SIMILARITY_MIN) -> dict:
    exp = norm_text(" ".join(str(t) for t in tts_texts))
    got = norm_text(whisper_text)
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
    cuts = []
    for i, t in enumerate(tts_texts):
        nt = norm_text(t)
        cuts.append({"index": i, "chars": len(nt), "found_in_transcript": bool(nt) and nt in got})
    omitted_chars = sum(len(m["expected"]) for m in missing)
    substituted_expected = sum(len(s["expected"]) for s in subs)
    matched = sum(i2 - i1 for tag, i1, i2, _j1, _j2 in sm.get_opcodes() if tag == "equal")
    omitted_rate = round(omitted_chars / max(1, len(exp)), 4)
    similarity = round(sm.ratio(), 4)
    # Whisper 가 문장을 중복·환각으로 덧붙이는 경우(대본은 전부 그대로 전사됨)를 탈락시키지 않도록
    # '대본을 얼마나 덮었는가(coverage)' 와 '전사문 중 대본과 맞는 비율(precision)' 을 따로 본다.
    coverage = round(matched / max(1, len(exp)), 4)
    precision = round(matched / max(1, len(got)), 4)
    return {
        "expected_chars": len(exp), "got_chars": len(got),
        "similarity": similarity, "similarity_min": similarity_min,
        "coverage": coverage, "precision": precision,
        "omitted_count": len(missing), "omitted_chars": omitted_chars, "omitted_rate": omitted_rate,
        "substituted_expected_chars": substituted_expected,
        "omitted": missing[:20],
        "extra_count": len(extra), "extra": extra[:10],
        "substituted_count": len(subs), "substituted": subs[:10],
        "cuts": cuts,
        "pass_omission_zero": omitted_chars == 0 and all(c["found_in_transcript"] for c in cuts),
        "pass_similarity": coverage >= similarity_min,
        "pass": (omitted_chars == 0 and all(c["found_in_transcript"] for c in cuts)
                 and coverage >= similarity_min and precision >= ALIGN_PRECISION_MIN),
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
                        anchor_db: float = config.ANCHOR_DB, search_sec: float = 1.0,
                        min_gap_sec: float = 0.08, log=print) -> list[float]:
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
        e_idx = min(len(x), int(round(tail_end * config.FS)))
        speech = x[s_idx:e_idx].copy()
        decay_db = float(np.mean(to_db(np.sqrt(np.mean(speech[-int(0.03 * config.FS):] ** 2) + 1e-18))))
        fi, fo = int(config.FS * 0.002), int(config.FS * 0.008)
        if fi > 0:
            speech[:fi] *= np.linspace(0, 1, fi, dtype=np.float32)
        if fo > 0 and len(speech) > fo:
            speech[-fo:] *= np.linspace(1, 0, fo, dtype=np.float32)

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
            "dur_1.2x": round(out_dur, 3),
            "trail_sil_from_offset_1.0x": round(trail_from_offset, 3),
            "tail_0.15s_rms_dbfs": round(tail_db, 1),
            "head_0.15s_rms_dbfs": round(head_db, 1),
            "last_30ms_speech_dbfs": round(decay_db, 1),
            "tail_pass": tail_db <= config.CUT_CHECK_DB,
            "head_pass": head_db <= config.CUT_CHECK_DB,
            "decay_pass": decay_db <= config.DECAY_CHECK_DB,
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
