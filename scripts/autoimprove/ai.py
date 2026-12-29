# [SECTOR: autoimprove/ai] 무료 AI 팀 호출 — Gemini·LG EXAONE·OpenRouter(무료)만 쓴다.
"""작성 AI ≠ 비평 AI 교차를 위한 무료 프로바이더 클라이언트.

- exaone : LG K-EXAONE 2.5 (LG_EXAONE_API_KEY) — writers/llm.call_exaone 재사용
- gemini : Google Gemini  (GEMINI_API_KEY)      — writers/llm.call_gemini 재사용
- openrouter : OpenRouter 무료 모델 (OPENROUTER_API_KEY) — OpenAI 호환 /chat/completions
유료 API·비밀값 출력·네트워크 호출은 이 모듈 밖으로 새지 않는다(키는 환경변수에서만 읽는다).
"""
from __future__ import annotations

import json
import os
import re
import signal
import threading
import time
import urllib.error
import urllib.request

from . import config
from .models import TransientError

UA = "Mozilla/5.0 (compatible; saenghwalkok-autoimprover/1.0)"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_DEFAULT_MODEL = "openrouter/free"


class AIError(RuntimeError):
    pass


def configured_providers() -> list:
    """키가 있는 프로바이더를 우선순위대로 돌려준다."""
    out = []
    if (os.environ.get("LG_EXAONE_API_KEY") or "").strip():
        out.append("exaone")
    if (os.environ.get("GEMINI_API_KEY") or "").strip():
        out.append("gemini")
    if (os.environ.get("OPENROUTER_API_KEY") or "").strip():
        out.append("openrouter")
    ordered = [p for p in config.PROVIDER_ORDER if p in out]
    return ordered or out


def _strip_think(text: str) -> str:
    return re.sub(r"<think(?:ing)?>.*?</think(?:ing)?>", "", text or "", flags=re.S | re.I).strip()


def _call_openrouter(prompt: str, max_tokens: int, timeout: float) -> dict:
    key = (os.environ.get("OPENROUTER_API_KEY") or "").strip()
    if not key:
        raise AIError("OPENROUTER_API_KEY missing")
    model = (os.environ.get("AUTOIMPROVE_OPENROUTER_MODEL") or OPENROUTER_DEFAULT_MODEL).strip()
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": int(max_tokens),
    }
    req = urllib.request.Request(
        OPENROUTER_URL, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + key,
                 "User-Agent": UA, "HTTP-Referer": "https://koktip.com", "X-Title": "saenghwalkok-autoimprover"},
        method="POST",
    )
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", "replace")[:200]
        except Exception:
            pass
        raise AIError(f"HTTP {e.code}: {body}") from None
    except Exception as e:  # noqa: BLE001
        raise AIError(f"{type(e).__name__}: {str(e)[:200]}") from None
    ch = (data.get("choices") or [{}])[0] or {}
    txt = _strip_think(((ch.get("message") or {}).get("content")) or "")
    if not txt:
        raise AIError("openrouter 빈 응답")
    return {"provider": "openrouter", "model": model, "text": txt, "sec": round(time.time() - t0, 2)}


def _with_deadline(seconds: float, fn):
    """프로바이더 호출에 하드 마감(SIGALRM)을 건다 — 느린 응답이 타이머 틱을 막지 않게."""
    if not hasattr(signal, "SIGALRM") or threading.current_thread() is not threading.main_thread():
        return fn()

    def _on_alarm(signum, frame):  # noqa: ARG001
        raise AIError(f"timeout after {seconds:.0f}s (hard deadline)")

    old = signal.signal(signal.SIGALRM, _on_alarm)
    signal.setitimer(signal.ITIMER_REAL, max(5.0, float(seconds)))
    try:
        return fn()
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)


def call_provider(provider: str, prompt: str, max_tokens: int | None = None) -> dict:
    """프로바이더 하나를 호출한다. 실패 시 AIError."""
    import sys
    from pathlib import Path
    scripts_dir = str(Path(__file__).resolve().parents[1])
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    from writers import llm as writers_llm  # noqa: E402

    mt = int(max_tokens or config.WRITER_MAX_TOKENS)
    timeout = float(config.PROVIDER_TIMEOUTS.get(provider, config.LLM_TIMEOUT))

    def _invoke():
        if provider == "exaone":
            return writers_llm.call_exaone(prompt, max_tokens=mt, timeout=timeout)
        if provider == "gemini":
            return writers_llm.call_gemini(prompt, max_tokens=mt, timeout=timeout)
        if provider == "openrouter":
            return _call_openrouter(prompt, mt, timeout)
        raise AIError(f"알 수 없는 프로바이더: {provider}")

    try:
        return _with_deadline(timeout + 15.0, _invoke)
    except writers_llm.LLMError as e:
        raise AIError(str(e)[:300]) from None
    except AIError:
        raise
    except Exception as e:  # noqa: BLE001
        raise AIError(f"{type(e).__name__}: {str(e)[:200]}") from None


def role_assignment(turn: int, available: list) -> tuple:
    """턴별 (작성 AI, 비평 AI) 배정 — 항상 서로 다른 프로바이더가 된다.

    - 기본(고정 교차): 작성=rot[0](차장 Gemini), 비평=rot[1](과장 LG EXAONE)로 턴과 무관하게 고정.
      같은 비평 AI·같은 채점표로 비교하니 점수 갱신 판단이 일관된다.
    - AUTOIMPROVE_ROLE_FIXED=0 이면 두 곳을 턴마다 번갈아 쓴다.
    - 처음 두 곳은 config.ROLE_ROTATION(기본 gemini·exaone)이고, OpenRouter는 폴백 전용이다.
    """
    have = set(available)
    rot = [p for p in config.role_rotation() if p in have]
    if len(rot) < 2:
        rot = [p for p in config.PROVIDER_ORDER if p in have]
        rot += [p for p in available if p not in rot]
    if len(rot) < 2:
        raise TransientError("작성 AI ≠ 비평 AI 교차에 무료 프로바이더가 2곳 이상 필요합니다")
    if config.role_fixed():
        return rot[0], rot[1]
    n = len(rot)
    t = max(1, int(turn))
    writer = rot[(t - 1) % n]
    critic = rot[t % n]
    if writer == critic:  # 방어
        critic = rot[(t + 1) % n]
    return writer, critic


def call_with_fallback(provider: str, avoid: str, prompt: str, max_tokens: int | None = None,
                       available: list | None = None) -> tuple:
    """provider 우선 호출, 실패하면 avoid(반대 역할 AI)를 제외한 다른 프로바이더로 폴백.

    returns (used_provider, result_dict). 모두 실패하면 TransientError.
    """
    avail = list(available or configured_providers())
    order = [provider] + [p for p in avail if p != provider and p != avoid]
    errors = []
    for p in order:
        try:
            res = call_provider(p, prompt, max_tokens=max_tokens)
            if str(res.get("text") or "").strip():
                return p, res
            errors.append(f"{p}: 빈 응답")
        except Exception as e:  # noqa: BLE001
            errors.append(f"{p}: {str(e)[:160]}")
    raise TransientError("무료 AI 호출 실패 — " + " | ".join(errors)[:500])
