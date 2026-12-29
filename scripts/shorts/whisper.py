#!/usr/bin/env python3
"""무료 Groq Whisper 전사 — 1.0배속 원본 WAV 의 단어 타임스탬프를 받아 검수·분할 앵커로 쓴다.

2026-12-29 최종 합의(TTS·검수 95%+ 재설계):
- **`prompt` 필드를 보내지 않는다(키 삭제, 빈 문자열도 보내지 않음).** 12-28~29 실패 대부분의
  최대 원인은 대본 전체(≤840B)를 prompt 힌트로 넣은 것이었다(무힌트 재전사 시 누락 0·sim 0.985~1.0).
- 파라미터: language="ko", temperature=0, response_format="verbose_json", word 타임스탬프.
- 모델 순서: `whisper-large-v3-turbo` 우선 → 정렬 게이트 탈락 시에만 `whisper-large-v3`(무힌트) 1회 추가.
  두 모델 결과는 `(pass, min_cut_sim, coverage, precision)` 사전식으로 고른다.
  `|sim 차| > 0.05` 또는 핵심 토큰(숫자·극성어·고유명사) 불일치면 자동 합격 대신 WARN을 남긴다.
- Whisper 재전사는 TTS 무료 한도를 쓰지 않는다.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

try:
    from . import config
except ImportError:  # 스크립트로 직접 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import config  # type: ignore[no-redef]

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0.0.0 Safari/537.36")


class WhisperError(RuntimeError):
    pass


def _urlopen(req: urllib.request.Request, timeout: float = 180):
    return urllib.request.urlopen(req, timeout=timeout)


def transcribe(wav_path: str | Path, *, model: str = config.WHISPER_MODELS[0],
               lang: str = "ko", key: str | None = None, timeout: float = config.WHISPER_TIMEOUT,
               retries: int = 3, log=print) -> dict:
    """Whisper 전사 — prompt 는 절대 보내지 않는다(language=ko · temperature=0 · word 타임스탬프)."""
    api_key = (key or os.environ.get("GROQ_API_KEY") or "").strip()
    if not api_key:
        raise WhisperError("GROQ_API_KEY 환경변수가 없습니다")
    wav = Path(wav_path)
    boundary = "----koktip" + uuid.uuid4().hex

    def text_part(name: str, val: str) -> bytes:
        return (f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{val}\r\n').encode("utf-8")

    # prompt 키는 넣지 않는다 — 빈 문자열도 보내지 않는다.
    fields = [("model", model), ("language", lang), ("response_format", "verbose_json"),
              ("timestamp_granularities[]", "word"), ("temperature", "0")]
    head = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{wav.name}"\r\n'
            f"Content-Type: audio/wav\r\n\r\n").encode()
    wav_bytes = wav.read_bytes()
    body = (head + wav_bytes + b"\r\n" + b"".join(text_part(k, v) for k, v in fields)
            + f"--{boundary}--\r\n".encode())

    last = ""
    for attempt in range(1, retries + 1):
        req = urllib.request.Request(config.GROQ_URL, data=body, headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "User-Agent": UA,
        })
        try:
            with _urlopen(req, timeout=timeout) as r:
                d = json.loads(r.read().decode("utf-8", "replace"))
            return {
                "text": (d.get("text") or "").strip(),
                "duration": d.get("duration"),
                "model": model,
                "language": lang,
                "temperature": 0,
                "words": [
                    {"word": w.get("word", ""), "start": round(float(w["start"]), 3), "end": round(float(w["end"]), 3)}
                    for w in (d.get("words") or [])
                ],
                "segments": [
                    {"text": (s.get("text") or "").strip(), "start": round(float(s["start"]), 3),
                     "end": round(float(s["end"]), 3), "no_speech_prob": s.get("no_speech_prob")}
                    for s in (d.get("segments") or [])
                ],
            }
        except urllib.error.HTTPError as e:
            try:
                detail = e.read().decode("utf-8", "replace")[:200]
            except Exception:  # noqa: BLE001
                detail = ""
            last = f"HTTP {e.code}: {detail}"
            log(f"[whisper] {model} try {attempt}: {last}")
            if e.code in (429, 500, 502, 503) and attempt < retries:
                time.sleep(min(15 * attempt, 40))
                continue
            raise WhisperError(last) from None
        except Exception as e:  # noqa: BLE001
            last = f"{type(e).__name__}: {str(e)[:200]}"
            log(f"[whisper] {model} try {attempt}: {last}")
            if attempt < retries:
                time.sleep(5 * attempt)
                continue
            raise WhisperError(last) from None
    raise WhisperError(last or "whisper 실패")


def compare_key(align: dict) -> tuple:
    """두 모델 비교 사전식 키 — (pass, min_cut_sim, coverage, precision)."""
    return (bool(align.get("pass")), float(align.get("min_cut_sim") or 0.0),
            float(align.get("coverage") or 0.0), float(align.get("precision") or 0.0))


def _core_token_signature(align: dict) -> tuple:
    return (tuple(align.get("expected_numbers") or ()), tuple(align.get("expected_polarity") or ()),
            tuple(align.get("locked_tokens") or ()))


def transcribe_best(wav_path: str | Path, tts_texts: list[str], *, duration: float | None = None,
                    locked_tokens=None, pron_map=None, models: tuple[str, ...] = config.WHISPER_MODELS,
                    key: str | None = None, log=print) -> dict:
    """turbo 우선 전사 → 정렬 게이트 탈락 시에만 차순위 v3(무힌트) 1회 추가 후 사전식 선택.

    반환: 선택된 전사 dict(res) 에 `align`(게이트 결과), `compare`(모델 비교 메타), `attempts` 를 붙여 돌려준다.
    모든 모델이 전사 자체에 실패하면 WhisperError.
    """
    try:
        from . import verify
    except ImportError:  # 스크립트로 직접 실행
        import verify  # type: ignore[no-redef]

    errors: list[str] = []
    results: list[dict] = []
    for model in models:
        try:
            res = transcribe(wav_path, model=model, key=key, log=log)
        except WhisperError as e:
            errors.append(f"{model}: {str(e)[:120]}")
            log(f"[whisper] {model} 실패: {str(e)[:120]}")
            continue
        align = verify.alignment_check(tts_texts, res["text"], duration=duration,
                                       locked_tokens=locked_tokens, pron_map=pron_map)
        res["align"] = align
        results.append(res)
        log(f"[whisper] ok {model}: words={len(res['words'])} pass={align['pass']} "
            f"cov={align['coverage']} prec={align['precision']} min_cut={align.get('min_cut_sim')} "
            f"reasons={align.get('fail_reasons')}")
        if align["pass"]:
            break   # turbo 가 통과하면 v3 는 부르지 않는다(Whisper 호출 절약)
    if not results:
        raise WhisperError("Whisper 전사 실패: " + " | ".join(errors)[:400])

    chosen = max(results, key=lambda r: compare_key(r["align"]))
    compare: dict = {"models": [r["model"] for r in results], "selected": chosen["model"], "warn": False,
                     "sim_delta": 0.0, "core_token_mismatch": False, "reasons": []}
    if len(results) >= 2:
        # 두 모델 중 게이트 통과 결과가 있으면 그쪽을 비교 기준으로 삼는다(사전식 키가 이미 우선순위).
        a0, a1 = results[0]["align"], results[1]["align"]
        sim_delta = round(abs(float(a0.get("similarity") or 0) - float(a1.get("similarity") or 0)), 4)
        core_mismatch = _core_token_signature(a0) != _core_token_signature(a1)
        compare.update(sim_delta=sim_delta, core_token_mismatch=core_mismatch,
                       pass_flags=[bool(r["align"].get("pass")) for r in results])
        if sim_delta > config.WHISPER_COMPARE_DELTA:
            compare["warn"] = True
            compare["reasons"].append(f"모델 간 유사도 차 {sim_delta} > {config.WHISPER_COMPARE_DELTA}")
        if core_mismatch:
            compare["warn"] = True
            compare["reasons"].append("모델 간 핵심 토큰(숫자·극성어·고유명사) 불일치")
        if compare["warn"]:
            chosen["align"].setdefault("warnings", []).append(
                "whisper_compare: " + "; ".join(compare["reasons"]))
            log(f"[whisper] WARN 모델 비교: {compare['reasons']} (선택 {chosen['model']})")
    chosen["compare"] = compare
    chosen["attempts"] = [{"model": r["model"], "pass": bool(r["align"].get("pass")),
                           "min_cut_sim": r["align"].get("min_cut_sim"),
                           "coverage": r["align"].get("coverage"), "precision": r["align"].get("precision")}
                          for r in results]
    chosen["errors"] = errors
    return chosen
