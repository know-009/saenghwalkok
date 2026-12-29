#!/usr/bin/env python3
"""생활콕 글쓰기용 LLM 호출 추상화 — 표준 라이브러리만 사용, 키는 환경변수로만 읽는다.

지원 프로바이더(모두 선택, 없으면 폴백 순서로 넘어감):
  exaone : LG K-EXAONE 2.5  — LG_EXAONE_API_KEY, EXAONE_API_URL(선택), EXAONE_MODEL(기본 k-exaone)
  gemini : Google Gemini     — GEMINI_API_KEY, GEMINI_MODEL(선택, 콤마 구분 가능)
  local  : OpenAI 호환 로컬 AI — LOCAL_LLM_URL(예: http://localhost:11434/v1/chat/completions), LOCAL_LLM_MODEL

어느 실행 환경(GitHub Actions·집 PC·별도 서버)에서도 같은 코드로 동작하도록
피클 전용 경로나 사설 모듈을 import하지 않는다.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request

UA = "Mozilla/5.0 (compatible; saenghwalkok-writer/1.0)"
DEFAULT_EXAONE_URL = "https://api.exaone.ai/v1/chat/completions"
DEFAULT_GEMINI_MODELS = ["gemini-3-flash-preview", "gemini-3.5-flash-lite", "gemini-flash-latest"]
# 2026-12-27 실사고: maxOutputTokens=8000이 thinking 토큰과 겹쳐 3,000~3,600자 기사 JSON이
# 본문 중간에 잘렸다(닫는 괄호 없음). JSON 응답 자체를 강제(responseMimeType)하고 한도를 넉넉히 잡는다.
GEMINI_MIN_OUTPUT_TOKENS = 24576
GEMINI_MAX_OUTPUT_TOKENS_CAP = 49152


def _json_mode_unsupported(err: str) -> bool:
    """responseMimeType(JSON 모드)를 지원하지 않는 모델·게이트웨이의 400 오류인지 판별한다."""
    low = str(err or "").lower()
    return ("responsemimetype" in low or "response_mime_type" in low
            or ("http 400" in low and "unknown name" in low))


def _budget_too_large(err: str) -> bool:
    low = str(err or "").lower()
    return "http 400" in low and ("maxoutputtokens" in low or "max_output_tokens" in low) and (
        "exceed" in low or "greater" in low or "more than" in low or "invalid" in low)


class LLMError(RuntimeError):
    pass


def _timeout(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name) or default)
    except Exception:
        return float(default)


def _post_json(url: str, payload: dict, headers: dict | None = None, timeout: float = 90) -> dict:
    h = {"Content-Type": "application/json", "User-Agent": UA}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers=h, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", "replace")[:300]
        except Exception:
            pass
        raise LLMError(f"HTTP {e.code}: {body}") from None
    except Exception as e:
        raise LLMError(f"{type(e).__name__}: {str(e)[:200]}") from None


def _strip_think(text: str) -> str:
    return re.sub(r"<think(?:ing)?>.*?</think(?:ing)?>", "", text or "", flags=re.S | re.I).strip()


def call_exaone(prompt: str, max_tokens: int = 8000, timeout: float | None = None) -> dict:
    key = (os.environ.get("LG_EXAONE_API_KEY") or "").strip()
    if not key:
        raise LLMError("LG_EXAONE_API_KEY missing")
    url = (os.environ.get("EXAONE_API_URL") or DEFAULT_EXAONE_URL).strip()
    model = (os.environ.get("EXAONE_MODEL") or "k-exaone").strip()
    tmo = timeout or _timeout("EXAONE_TIMEOUT", 200)
    mt = max(int(max_tokens), 4000)
    last = ""
    for _ in range(2):
        t0 = time.time()
        try:
            data = _post_json(url, {
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": mt,
                "reasoning_effort": (os.environ.get("EXAONE_REASONING_EFFORT") or "low"),
            }, {"Authorization": "Bearer " + key}, timeout=tmo)
        except LLMError as e:
            last = str(e)
            break
        ch = (data.get("choices") or [{}])[0] or {}
        msg = ch.get("message") or {}
        txt = _strip_think(msg.get("content") if isinstance(msg.get("content"), str) else "")
        if txt:
            return {"provider": "exaone", "model": model, "text": txt, "sec": round(time.time() - t0, 2)}
        last = f"빈 응답 (finish_reason={ch.get('finish_reason')})"
        if ch.get("finish_reason") == "length" and mt < 14000:
            mt *= 2
            continue
        break
    raise LLMError(last or "exaone 실패")


def call_gemini(prompt: str, max_tokens: int = 8000, timeout: float | None = None) -> dict:
    key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not key:
        raise LLMError("GEMINI_API_KEY missing")
    models_env = (os.environ.get("GEMINI_MODEL") or "").strip()
    models = [m.strip() for m in models_env.split(",") if m.strip()] if models_env else DEFAULT_GEMINI_MODELS
    base = (os.environ.get("GEMINI_API_BASE") or "https://generativelanguage.googleapis.com/v1beta").strip()
    tmo = timeout or _timeout("GEMINI_TIMEOUT", 120)
    try:
        floor = int(os.environ.get("GEMINI_MIN_OUTPUT_TOKENS") or GEMINI_MIN_OUTPUT_TOKENS)
        cap = int(os.environ.get("GEMINI_MAX_OUTPUT_TOKENS_CAP") or GEMINI_MAX_OUTPUT_TOKENS_CAP)
    except Exception:
        floor, cap = GEMINI_MIN_OUTPUT_TOKENS, GEMINI_MAX_OUTPUT_TOKENS_CAP
    cap = max(cap, floor)
    base_budget = min(max(int(max_tokens), floor), cap)
    json_mode_env = (os.environ.get("GEMINI_JSON_MODE") or "1").strip().lower()
    last = ""
    for m in models:
        budget = base_budget
        json_mode = json_mode_env not in ("0", "false", "off", "no")
        for budget_try in range(2):
            transient = 0
            data = None
            t0 = time.time()
            while True:
                gen_cfg: dict = {"maxOutputTokens": int(budget)}
                # 구조화 JSON 응답을 강제해 코드 펜스·여분 텍스트·중간 잘림을 원천 차단한다.
                if json_mode:
                    gen_cfg["responseMimeType"] = "application/json"
                try:
                    data = _post_json(
                        f"{base}/models/{m}:generateContent?key={key}",
                        {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": gen_cfg},
                        {}, timeout=tmo,
                    )
                    break
                except LLMError as e:
                    last = str(e)
                    # JSON 모드를 모르는 모델이면 같은 모델을 JSON 모드 없이 다시 호출한다.
                    if json_mode and _json_mode_unsupported(last):
                        json_mode = False
                        continue
                    # 출력 한도 상한이 작은 모델이면 한도를 낮춰 한 번 더 시도한다.
                    if budget > 8192 and _budget_too_large(last):
                        budget = 8192
                        continue
                    # 2026-12-29: 429(무료 한도·과부하)는 같은 모델을 다시 부르지 않고 즉시 멈춘다(무료 한도 보호·연속 재시도 금지).
                    # 503·500 일시적 서버 오류만 1회 짧게 쉬었다가 같은 모델을 다시 시도한다.
                    if "HTTP 429" in last:
                        data = None
                        break
                    if transient < 1 and ("HTTP 503" in last or "HTTP 500" in last):
                        transient += 1
                        time.sleep(2.0 * transient)
                        continue
                    data = None
                    break
            if not data:
                break
            cands = data.get("candidates") or []
            c0 = cands[0] if cands else {}
            finish = str(c0.get("finishReason") or c0.get("finish_reason") or "").upper()
            parts = (c0.get("content") or {}).get("parts") or []
            txt = "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict)).strip()
            if finish == "MAX_TOKENS" and budget < cap and budget_try == 0:
                # thinking 토큰까지 쓰다 출력 한도에 걸려 JSON이 잘렸다 → 한도를 2배로 올려 같은 모델 재시도
                last = f"출력 한도(MAX_TOKENS) 도달 — maxOutputTokens={budget}"
                budget = min(budget * 2, cap)
                continue
            if txt:
                return {"provider": "gemini", "model": m, "text": txt, "sec": round(time.time() - t0, 2),
                        "finish_reason": finish, "truncated": finish == "MAX_TOKENS", "json_mode": json_mode}
            last = "빈 응답" + (f" (finish_reason={finish})" if finish else "")
            break
    raise LLMError(last or "gemini 실패")


def call_local(prompt: str, max_tokens: int = 6000, timeout: float | None = None) -> dict:
    url = (os.environ.get("LOCAL_LLM_URL") or "").strip()
    if not url:
        raise LLMError("LOCAL_LLM_URL missing")
    model = (os.environ.get("LOCAL_LLM_MODEL") or "qwen2.5:14b").strip()
    tmo = timeout or _timeout("LOCAL_LLM_TIMEOUT", 180)
    headers = {}
    k = (os.environ.get("LOCAL_LLM_API_KEY") or "").strip()
    if k:
        headers["Authorization"] = "Bearer " + k
    t0 = time.time()
    data = _post_json(url, {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": int(max_tokens),
    }, headers, timeout=tmo)
    ch = (data.get("choices") or [{}])[0] or {}
    txt = _strip_think((ch.get("message") or {}).get("content") or "")
    if not txt:
        raise LLMError("local 빈 응답")
    return {"provider": "local", "model": model, "text": txt, "sec": round(time.time() - t0, 2)}


CALLERS = {"exaone": call_exaone, "gemini": call_gemini, "local": call_local}


def _chain(which: str) -> list[str]:
    default = "exaone,local,gemini" if which == "draft" else "gemini,exaone,local"
    env = os.environ.get("WRITER_DRAFT_ORDER" if which == "draft" else "WRITER_REVIEW_ORDER") or default
    return [p.strip().lower() for p in env.split(",") if p.strip().lower() in CALLERS]


def call(which: str, prompt: str, max_tokens: int = 8000) -> dict:
    """폴백 체인으로 호출. 성공 시 {ok:True, provider, model, text, sec, attempts}."""
    attempts = []
    for name in _chain(which):
        try:
            res = CALLERS[name](prompt, max_tokens=max_tokens)
            res["ok"] = True
            res["attempts"] = attempts
            return res
        except LLMError as e:
            attempts.append({"provider": name, "error": str(e)[:240]})
        except Exception as e:  # noqa: BLE001
            attempts.append({"provider": name, "error": f"{type(e).__name__}: {str(e)[:200]}"})
    return {"ok": False, "text": "", "attempts": attempts, "error": "모든 프로바이더 실패"}


def configured_providers() -> dict:
    return {
        "exaone": bool((os.environ.get("LG_EXAONE_API_KEY") or "").strip()),
        "gemini": bool((os.environ.get("GEMINI_API_KEY") or "").strip()),
        "local": bool((os.environ.get("LOCAL_LLM_URL") or "").strip()),
    }
