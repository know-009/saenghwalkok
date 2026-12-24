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
    last = ""
    for m in models:
        for attempt in range(3):
            t0 = time.time()
            try:
                data = _post_json(
                    f"{base}/models/{m}:generateContent?key={key}",
                    {"contents": [{"parts": [{"text": prompt}]}],
                     "generationConfig": {"maxOutputTokens": int(max_tokens)}},
                    {}, timeout=tmo,
                )
                break
            except LLMError as e:
                last = str(e)
                # 무인 실행에서 일시적 503·429(과부하)는 짧게 쉬었다가 같은 모델을 다시 시도한다.
                if attempt < 2 and ("HTTP 503" in last or "HTTP 429" in last or "HTTP 500" in last):
                    time.sleep(2.0 * (attempt + 1))
                    continue
                data = None
                break
        if not data:
            continue
        cands = data.get("candidates") or []
        parts = ((cands[0] if cands else {}).get("content") or {}).get("parts") or []
        txt = "".join(p.get("text", "") for p in parts).strip()
        if txt:
            return {"provider": "gemini", "model": m, "text": txt, "sec": round(time.time() - t0, 2)}
        last = "빈 응답"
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
