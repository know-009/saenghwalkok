#!/usr/bin/env python3
"""무료 Gemini TTS 발성 — Zephyr 보이스, 1.0배속 정속, 전체 컷을 `...` 쉼으로 이어 통짜 1회 호출.

- 우선 `gemini-3.8-flash-tts`, 429·일일 한도면 `gemini-3.8-flash-lite-tts` 로 폴백(둘 다 Zephyr).
- 모델별 무료 한도 10회/일. 파이프라인 전체 TTS 호출은 하루 8회(소프트 상한)로 스스로 제한한다.
- 피클 유료 `tts` CLI 는 사용하지 않는다(크레딧 0원).
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

try:
    from . import config, speech
    from . import state as shorts_state
except ImportError:  # 스크립트로 직접 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import config  # type: ignore[no-redef]
    import speech  # type: ignore[no-redef]
    import state as shorts_state  # type: ignore[no-redef]

UA = "Mozilla/5.0 (compatible; koktip-shorts-tts/1.0)"


class TTSError(RuntimeError):
    pass


class TTSQuotaError(TTSError):
    """429·일일 한도 소진 — 재시도하지 말고 다음 모델로 넘어가거나 중단한다."""


def _urlopen(req: urllib.request.Request, timeout: float = 280):
    return urllib.request.urlopen(req, timeout=timeout)


def _is_quota_error(code: int, body: str) -> bool:
    low = (body or "").lower()
    return code in (429, 403) or "per day" in low or "quota" in low or "rate limit" in low or "resource_exhausted" in low


def call_tts(text: str, *, model: str, key: str | None = None, voice: str = config.TTS_VOICE,
             style: str = config.TTS_STYLE, timeout: float = config.TTS_TIMEOUT) -> dict:
    api_key = (key or os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        raise TTSError("GEMINI_API_KEY 환경변수가 없습니다")
    url = config.TTS_ENDPOINT.format(model=model) + "?key=" + api_key
    payload = {
        "contents": [{"role": "user", "parts": [{"text": text, "speechMetadata": {"style": style}}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"voice": voice}},
        },
    }
    req = urllib.request.Request(
        url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": UA},
    )
    try:
        with _urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", "replace")[:400]
        except Exception:  # noqa: BLE001
            body = ""
        if _is_quota_error(e.code, body):
            raise TTSQuotaError(f"HTTP {e.code}: {body[:200]}") from None
        raise TTSError(f"HTTP {e.code}: {body[:200]}") from None
    except Exception as e:  # noqa: BLE001
        raise TTSError(f"{type(e).__name__}: {str(e)[:200]}") from None


def extract_audio(resp: dict) -> tuple[str, bytes, str | None]:
    try:
        cand = (resp.get("candidates") or [])[0]
    except Exception:  # noqa: BLE001
        raise TTSError("TTS 응답에 candidates 가 없습니다: " + json.dumps(resp, ensure_ascii=False)[:200]) from None
    finish = cand.get("finishReason")
    for p in (cand.get("content") or {}).get("parts") or []:
        inline = p.get("inlineData") or p.get("inline_data")
        if inline and inline.get("data"):
            return inline.get("mimeType") or inline.get("mime_type") or "", base64.b64decode(inline["data"]), finish
    raise TTSError("TTS 응답에 inlineData 오디오가 없습니다: " + json.dumps(resp, ensure_ascii=False)[:200])


def probe_duration(path: str | Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True, check=True)
    return float(r.stdout.strip())


def save_response_wav(resp: dict, out_wav: str | Path, work_dir: str | Path) -> dict:
    """응답 오디오를 24kHz 모노 16bit WAV 로 저장한다(어떤 포맷이 와도 ffmpeg 로 통일)."""
    mime, data, finish = extract_audio(resp)
    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)
    raw = work / (Path(out_wav).stem + (".raw.wav" if "wav" in mime else ".raw.bin"))
    raw.write_bytes(data)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw), "-ar", str(config.FS), "-ac", "1",
                    "-c:a", "pcm_s16le", str(out_wav)], check=True)
    dur = probe_duration(out_wav)
    return {"mime": mime, "finish": finish, "duration": round(dur, 3), "bytes": Path(out_wav).stat().st_size}


def synthesize(text: str, *, work_dir: str | Path, out_wav: str | Path, state: dict | None = None,
               date: str | None = None, models: tuple[str, ...] = config.TTS_MODELS,
               soft_cap: int = config.TTS_DAILY_SOFT_CAP, key: str | None = None,
               log=print) -> dict:
    """모델 우선순위대로 통짜 1회 호출. 한도 소진 모델은 건너뛰고 다음 모델로 폴백한다."""
    errors: list[str] = []
    for model in models:
        if state is not None and date is not None:
            if (shorts_state.is_model_exhausted(state, date, model)
                    or shorts_state.tts_count(state, date, model) >= config.TTS_DAILY_LIMIT):
                errors.append(f"{model}: daily limit reached")
                log(f"[tts] skip {model}: 오늘 한도({config.TTS_DAILY_LIMIT}) 사용")
                continue
            if shorts_state.tts_total(state, date) >= soft_cap:
                raise TTSQuotaError(f"오늘 TTS 호출 소프트 상한({soft_cap}회) 도달 — 다음 날 다시 시도")
            shorts_state.bump_tts_call(state, date, model)
        for tr in range(2):
            try:
                t0 = time.time()
                resp = call_tts(text, model=model, key=key)
                info = save_response_wav(resp, out_wav, work_dir)
                info.update({"model": model, "elapsed": round(time.time() - t0, 1), "fallbacks": errors})
                log(f"[tts] ok {model} ({info['duration']}s, {info['elapsed']}s)")
                return info
            except TTSQuotaError as e:
                errors.append(f"{model}: {str(e)[:120]}")
                log(f"[tts] quota {model}: {str(e)[:120]} → 다음 모델")
                if state is not None and date is not None:
                    shorts_state.mark_model_exhausted(state, date, model, str(e))
                break
            except TTSError as e:
                errors.append(f"{model}: {str(e)[:160]}")
                log(f"[tts] error {model} try {tr + 1}: {str(e)[:160]}")
                if tr == 0 and "HTTP 5" in str(e):
                    time.sleep(6)
                    if state is not None and date is not None:
                        shorts_state.bump_tts_call(state, date, model)
                    continue
                break
    raise TTSQuotaError("모든 TTS 모델 실패: " + " | ".join(errors)[:400])


def build_full_text(tts_texts: list[str]) -> str:
    """컷 대본을 통짜 TTS 입력으로 이어 붙인다.

    숫자는 TTS 가 읽기 좋도록 한국어 수사 띄어 읽기로 바꾼다("14%"→"십사 퍼센트",
    "12도"→"십이 도"). 이미 한글로 바뀐 tts_text(script_gen 이 저장한 것)는 그대로 둔다(멱등).
    """
    return config.TTS_SEP.join(speech.speech_text(str(t).strip()) for t in tts_texts if str(t).strip())
