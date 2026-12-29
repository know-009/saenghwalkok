# [SECTOR: autoimprove/jsonutil] LLM 응답에서 JSON 객체를 안전하게 뽑아낸다(코드 펜스·think·앞뒤 잡문 제거).
from __future__ import annotations

import json
import re

_THINK_RE = re.compile(r"<think(?:ing)?>.*?</think(?:ing)?>", re.S | re.I)
_FENCE_RE = re.compile(r"```[A-Za-z0-9_+-]*")


def clean_llm_text(text: str) -> str:
    """BOM·think 블록·제어문자를 걷어낸다."""
    t = (text or "").lstrip("\ufeff")
    t = _THINK_RE.sub("", t)
    t = "".join(ch for ch in t if ch in "\n\r\t" or ord(ch) >= 0x20)
    return t.strip()


def _strip_fences(t: str) -> str:
    return _FENCE_RE.sub("", t).strip()


def _try_loads(s: str):
    try:
        return json.loads(s)
    except Exception:
        pass
    fixed = re.sub(r",(\s*[}\]])", r"\1", s)   # 끝 쉼표 제거 후 재시도
    try:
        return json.loads(fixed)
    except Exception:
        return None


def extract_json_object(text: str):
    """응답 문자열에서 첫 번째 유효한 JSON 객체(dict)를 돌려준다. 없으면 None."""
    t = _strip_fences(clean_llm_text(text))
    first = t.find("{")
    if first < 0:
        return None
    decoder = json.JSONDecoder()
    idx = first
    while 0 <= idx < len(t):
        try:
            obj, _end = decoder.raw_decode(t[idx:])
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
        idx = t.find("{", idx + 1)
    last = t.rfind("}")
    if last > first:
        obj = _try_loads(t[first:last + 1])
        if isinstance(obj, dict):
            return obj
    return None
