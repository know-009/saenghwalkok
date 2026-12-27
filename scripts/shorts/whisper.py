#!/usr/bin/env python3
"""무료 Groq Whisper 전사 — 1.0배속 원본 WAV 의 단어 타임스탬프를 받아 검수·분할 앵커로 쓴다."""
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


def trim_prompt(prompt: str, max_bytes: int = config.WHISPER_PROMPT_MAX) -> str:
    """Groq Whisper prompt 를 UTF-8 바이트 기준으로 max_bytes 이하가 되게 글자 경계에서 자른다."""
    s = str(prompt or "")
    if len(s.encode("utf-8")) <= max_bytes:
        return s
    out: list[str] = []
    used = 0
    for ch in s:
        n = len(ch.encode("utf-8"))
        if used + n > max_bytes:
            break
        out.append(ch)
        used += n
    return "".join(out).rstrip()


def transcribe(wav_path: str | Path, *, model: str = config.WHISPER_MODELS[0], prompt: str = "",
               lang: str = "ko", key: str | None = None, timeout: float = config.WHISPER_TIMEOUT,
               retries: int = 3, log=print) -> dict:
    api_key = (key or os.environ.get("GROQ_API_KEY") or "").strip()
    if not api_key:
        raise WhisperError("GROQ_API_KEY 환경변수가 없습니다")
    wav = Path(wav_path)
    # 파일 바이트는 latin-1 로 안전하게 넣기 위해 별도 조립한다.
    boundary = "----koktip" + uuid.uuid4().hex

    def text_part(name: str, val: str) -> bytes:
        return (f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{val}\r\n').encode("utf-8")

    base_fields = [("model", model), ("language", lang), ("response_format", "verbose_json"),
                   ("timestamp_granularities[]", "word"), ("temperature", "0")]
    if prompt:
        base_fields.append(("prompt", trim_prompt(prompt)))
    head = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{wav.name}"\r\n'
            f"Content-Type: audio/wav\r\n\r\n").encode()
    wav_bytes = wav.read_bytes()

    def build_body(flds: list[tuple[str, str]]) -> bytes:
        return head + wav_bytes + b"\r\n" + b"".join(text_part(k, v) for k, v in flds) + f"--{boundary}--\r\n".encode()

    fields = base_fields
    body = build_body(fields)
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
            # prompt 길이 문제(400 invalid_prompt)면 prompt 없이 한 번 더 시도한다.
            if e.code == 400 and "prompt" in detail.lower() and any(k == "prompt" for k, _ in fields):
                fields = [(k, v) for k, v in fields if k != "prompt"]
                body = build_body(fields)
                continue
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


def transcribe_best(wav_path: str | Path, prompt: str = "", models: tuple[str, ...] = config.WHISPER_MODELS,
                    key: str | None = None, log=print) -> dict:
    errors = []
    for model in models:
        try:
            res = transcribe(wav_path, model=model, prompt=prompt, key=key, log=log)
            log(f"[whisper] ok {model}: {len(res['words'])} words")
            return res
        except WhisperError as e:
            errors.append(f"{model}: {str(e)[:120]}")
    raise WhisperError("Whisper 전사 실패: " + " | ".join(errors)[:400])
