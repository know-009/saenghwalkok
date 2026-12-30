#!/usr/bin/env python3
"""무료 Gemini TTS 발성 — Zephyr 보이스, 1.0배속 정속, 컷을 공식 쉼 태그로 이은 발화문 1개를 1회 호출.

- 우선 `gemini-3.8-flash-tts`, 429·일일 한도면 `gemini-3.8-flash-lite-tts` 로 폴백(둘 다 Zephyr).
- 모델별 무료 한도 10회/일. 파이프라인 전체 TTS 호출은 하루 8회(소프트 상한)로 스스로 제한한다.
- 피클 유료 `tts` CLI 는 사용하지 않는다(크레딧 0원).

공식 스펙(Gemini 3.8 TTS)에 맞춘 2026-12-29 수정:
- `contents[0].parts[]` 는 발화문 1개(part 1개)다. 예전처럼 컷을 `\n...\n` 점줄로 이어 붙이지 않고
  문서에 정의된 인라인 쉼 태그(`<long pause>`)로 잇는다(비영어 대본도 태그는 영어 유지).
- 컷을 여러 part 로 나눠 보내는 방식은 공식 문서상 화자 말투 전환용이고, 단일 화자 낭독에서는
  앞 컷 누락·마지막 컷 반복으로 오히려 깨졌다(flash-lite-tts 실측) → part 1개로 보낸다.
- `text` 는 그대로 읽을 발화문이다. 2026-12-29 최종 합의: `style`(speechMetadata)은 아예 보내지 않는다.
- `systemInstruction` 등은 아예 보내지 않는다(TTS 미지원).
- 응답 `finishReason != STOP`이면 해당 호출을 폐기하고 재시도 후보로 기록한다.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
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


class TTSLintError(TTSError):
    """TTS 직전 하드 린트 실패(0원) — 발화문에 영문자·금지 기호·숫자 잔존·길이·숫자 토큰 위반."""


def _urlopen(req: urllib.request.Request, timeout: float = 280):
    return urllib.request.urlopen(req, timeout=timeout)


def _is_quota_error(code: int, body: str) -> bool:
    low = (body or "").lower()
    return code in (429, 403) or "per day" in low or "quota" in low or "rate limit" in low or "resource_exhausted" in low


def build_tts_payload(text: str, *, voice: str = config.TTS_VOICE) -> dict:
    """Gemini 3.8 TTS generateContent 요청 본문 — 단일 part 1회 호출, style 없음, systemInstruction 없음.

    2026-12-29 최종 합의: `style`(speechMetadata)을 아예 보내지 않는다.
    컷은 ` <long pause> ` 로 이어 붙인 발화문 1개(str)를 part 1개로 보낸다.
    """
    if not isinstance(text, str) or not text.strip():
        raise TTSError("TTS 입력은 비어 있지 않은 발화문 1개(str)여야 합니다")
    return {
        "contents": [{"role": "user", "parts": [{"text": text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"voice": voice}},
        },
    }


def _generate(payload: dict, *, model: str, key: str | None = None, timeout: float = config.TTS_TIMEOUT) -> dict:
    """Gemini TTS generateContent 호출 1회(본문 payload 그대로) — 429·한도는 TTSQuotaError."""
    api_key = (key or os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        raise TTSError("GEMINI_API_KEY 환경변수가 없습니다")
    url = config.TTS_ENDPOINT.format(model=model) + "?key=" + api_key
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


def call_tts(text: str, *, model: str, key: str | None = None, voice: str = config.TTS_VOICE,
             timeout: float = config.TTS_TIMEOUT) -> dict:
    payload = build_tts_payload(text, voice=voice)
    return _generate(payload, model=model, key=key, timeout=timeout)


def build_multispeaker_payload(parts: list[tuple[str, str]], *, voices: dict[str, str]) -> dict:
    """2인 다중화자 TTS 요청(샘플 2탄 검증판) — 턴마다 text part 1개 + speechMetadata.speaker.

    턴 사이에는 공식 인라인 쉼 태그 `<long pause>`. `speechConfig.multiSpeakerVoiceConfig.speakerVoiceConfigs`
    로 화자별 목소리(상대=Zephyr, 나=Puck)를 한 호출에 지정한다.
    (단일 part 로 speaker 라벨 글자만 넣으면 HTTP 400 — 반드시 part 별 speechMetadata.speaker 가 필요하다)
    """
    if not parts:
        raise TTSError("다중화자 TTS 입력이 비어 있습니다")
    payload_parts: list[dict] = []
    labels: list[str] = []
    for i, (label, text) in enumerate(parts):
        t = str(text or "").strip()
        if not t:
            raise TTSError("빈 발화문이 있습니다")
        if label not in voices:
            raise TTSError(f"화자 라벨 '{label}' 의 목소리가 없습니다")
        if i < len(parts) - 1:
            t = t + " " + config.TTS_PART_PAUSE
        payload_parts.append({"text": t, "speechMetadata": {"speaker": label}})
        if label not in labels:
            labels.append(label)
    return {
        "contents": [{"role": "user", "parts": payload_parts}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"multiSpeakerVoiceConfig": {"speakerVoiceConfigs": [
                {"speaker": lb, "voiceConfig": {"voice": voices[lb]}} for lb in labels]}},
        },
    }


def call_tts_multi(parts: list[tuple[str, str]], *, model: str, voices: dict[str, str], key: str | None = None,
                   timeout: float = config.TTS_TIMEOUT) -> dict:
    payload = build_multispeaker_payload(parts, voices=voices)
    return _generate(payload, model=model, key=key, timeout=timeout)


def synthesize_dialogue(parts: list[tuple[str, str]], *, work_dir: str | Path, out_wav: str | Path,
                        state: dict | None = None, date: str | None = None,
                        model: str = config.TTS_MODELS[0], soft_cap: int = config.TTS_DAILY_SOFT_CAP,
                        voices: dict[str, str] | None = None, key: str | None = None, log=print) -> dict:
    """카톡 대화형 2인 TTS — 영상당 정확히 1회 호출(자동 재시도 없음: 무료 한도 10회 보호).

    429·한도 소진은 TTSQuotaError(모델 exhausted 표시), 그 밖의 실패는 TTSError 로 그대로 올린다.
    호출 수는 호출 직전에 상태에 기록한다(실패해도 한도 창 카운트에 반영).
    """
    vmap = dict(voices or {config.KAKAO_SPEAKER_LABELS["other"]: config.KAKAO_SPEAKER_VOICES["other"],
                           config.KAKAO_SPEAKER_LABELS["me"]: config.KAKAO_SPEAKER_VOICES["me"]})
    payload = build_multispeaker_payload(parts, voices=vmap)
    if state is not None and date is not None:
        if (shorts_state.is_model_exhausted(state, date, model)
                or shorts_state.tts_count(state, date, model) >= config.TTS_DAILY_LIMIT):
            raise TTSQuotaError(f"{model}: 오늘 한도({config.TTS_DAILY_LIMIT}) 사용")
        if shorts_state.tts_total(state, date) >= soft_cap:
            raise TTSQuotaError(f"오늘 TTS 호출 소프트 상한({soft_cap}회) 도달 — 다음 날 다시 시도")
        shorts_state.bump_tts_call(state, date, model)
    t0 = time.time()
    try:
        resp = _generate(payload, model=model, key=key)
    except TTSQuotaError as e:
        if state is not None and date is not None:
            shorts_state.mark_model_exhausted(state, date, model, str(e))
        raise
    info = save_response_wav(resp, out_wav, work_dir)
    if info.get("finish") not in (None, "STOP"):
        raise TTSError(f"finishReason={info.get('finish')} — 응답 폐기")
    info.update({"model": model, "voices": vmap, "mode": "multiSpeakerVoiceConfig",
                 "elapsed": round(time.time() - t0, 1)})
    log(f"[tts] ok multi-speaker {model} ({info['duration']}s, {info['elapsed']}s)")
    return info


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


def synthesize(text: str | list[str], *, work_dir: str | Path, out_wav: str | Path, state: dict | None = None,
               date: str | None = None, models: tuple[str, ...] = config.TTS_MODELS,
               soft_cap: int = config.TTS_DAILY_SOFT_CAP, key: str | None = None,
               voice: str = config.TTS_VOICE, log=print) -> dict:
    """모델 우선순위대로 1회 호출(발화문 1개). 한도 소진 모델은 건너뛰고 다음 모델로 폴백한다.

    단일 컷 재합성은 `models=(에피소드 모델,)` 로 불러 편 내 모델 혼용을 막는다.
    재합성도 한도 차감(모델별 카운트 증가)을 그대로 적용한다.
    """
    errors: list[str] = []
    if not isinstance(text, str) or not text.strip():
        raise TTSError("TTS 입력은 비어 있지 않은 발화문 1개(str)여야 합니다")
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
                resp = call_tts(text, model=model, key=key, voice=voice)
                info = save_response_wav(resp, out_wav, work_dir)
                if info.get("finish") not in (None, "STOP"):
                    raise TTSError(f"finishReason={info.get('finish')} — 응답 폐기")
                info.update({"model": model, "voice": voice, "elapsed": round(time.time() - t0, 1),
                             "fallbacks": errors})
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
                if tr == 0 and ("HTTP 5" in str(e) or "finishReason" in str(e)):
                    time.sleep(2 if "finishReason" in str(e) else 6)
                    if state is not None and date is not None:
                        shorts_state.bump_tts_call(state, date, model)
                    continue
                break
    raise TTSQuotaError("모든 TTS 모델 실패: " + " | ".join(errors)[:400])


def build_tts_text(tts_texts: list[str]) -> str:
    """컷 대본을 Gemini TTS 발화문 1개로 잇는다.

    숫자는 TTS 가 읽기 좋도록 한국어 수사 띄어 읽기로 바꾼다("14%"→"십사 퍼센트",
    "12도"→"십이 도"). 이미 한글로 바뀐 tts_text(script_gen 이 저장한 것)는 그대로 둔다(멱등).
    컷 사이는 공식 인라인 쉼 태그 `<long pause>` 로 잇는다 — Whisper·컷 분할이 쓸 무음 경계를 만들고
    (실측 쉼 0.58~0.72초), 예전 `\n...\n` 점줄처럼 모델이 점줄을 읽다 흘리지 않는다.
    """
    cleaned = [speech.speech_text(str(t).strip()) for t in tts_texts if str(t).strip()]
    sep = f" {config.TTS_PART_PAUSE} " if config.TTS_PART_PAUSE else " "
    return sep.join(cleaned)


def cache_key(speech_text_full: str, model: str, voice: str = config.TTS_VOICE,
              pause_mode: str = config.TTS_PAUSE_MODE) -> str:
    """TTS 캐시 키 — sha256(speech_text + speech_ver + model + voice + pause_mode) (결합 문자열 전체)."""
    joined = f"{speech_text_full}{speech.SPEECH_VER}{model}{voice}{pause_mode}"
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


_NUM_TOKEN_RE = re.compile(r"\d+(?:\.\d+)?")


def preflight_lint(cuts: list[dict]) -> list[str]:
    """TTS 직전 하드 린트(0원, `<long pause>` 결합 전 실행).

    - 발화형(speech_text 결과): 영문자·금지 기호·숫자 잔존·이모지·마크다운·<태그> 0
    - 원문(tts_hint, 디지트 원문): 컷 길이 25~50자(아웃트로 제외), 숫자 토큰 ≤3/컷, 쉼표 ≤1/컷,
      아웃트로 포함 총 길이 ≤300자, 한글 수사 잔존 0.
    """
    issues: list[str] = []
    total_raw = 0
    for i, c in enumerate(cuts or []):
        if not isinstance(c, dict):
            continue
        role = c.get("role")
        spoken = str(c.get("tts_text") or "")
        raw = str(c.get("tts_hint") or spoken)
        for e in speech.speech_lint_issues(spoken):
            issues.append(f"cuts[{i}] 발화형 {e}")
        if role != "outro":
            if len(raw) < config.MIN_TTS_TEXT_CHARS or len(raw) > config.MAX_TTS_TEXT_CHARS:
                issues.append(f"cuts[{i}] 길이 {len(raw)}자 — 컷당 {config.TTS_TARGET_CHARS[0]}~{config.TTS_TARGET_CHARS[1]}자"
                              f"(하드 {config.MAX_TTS_TEXT_CHARS}자)여야 합니다")
            nums = _NUM_TOKEN_RE.findall(raw)
            if len(nums) > config.MAX_NUMBER_TOKENS_PER_CUT:
                issues.append(f"cuts[{i}] 숫자 토큰 {len(nums)}개 > {config.MAX_NUMBER_TOKENS_PER_CUT}개")
            if raw.count(",") > config.MAX_COMMAS_PER_CUT:
                issues.append(f"cuts[{i}] 쉼표 {raw.count(',')}개 > {config.MAX_COMMAS_PER_CUT}개")
            for e in speech.hangul_numeral_issues(raw):
                issues.append(f"cuts[{i}] {e}")
        total_raw += len(raw)
    if total_raw > config.MAX_SCRIPT_TTS_CHARS:
        issues.append(f"전체 발화 길이 {total_raw}자 > {config.MAX_SCRIPT_TTS_CHARS}자(아웃트로 포함)")
    return issues
