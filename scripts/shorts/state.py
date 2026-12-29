#!/usr/bin/env python3
"""쇼츠 파이프라인 상태 — 업로드 이력(중복 방지)·TTS 일일 호출 수·당일 실패 기록.

`data/shorts/state.json` 한 파일에 모든 상태를 둔다(커밋 대상).
"""
from __future__ import annotations

import json
from pathlib import Path

try:
    from . import config
except ImportError:  # 스크립트로 직접 실행할 때
    import config  # type: ignore[no-redef]


def default_state() -> dict:
    return {"version": 1, "uploads": {}, "tts_calls": {}, "tts_exhausted": {}, "failures": {}}


def upload_key(date: str, slug: str) -> str:
    return f"{date}:{slug}"


def load_state(path: str | Path | None = None) -> dict:
    p = Path(path) if path else config.SHORTS_STATE
    state = default_state()
    if p.is_file():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for k, v in data.items():
                    if isinstance(v, dict) and isinstance(state.get(k), dict):
                        state[k].update(v)
                    elif k in data:
                        state[k] = v
        except Exception:  # noqa: BLE001
            pass
    return state


def save_state(state: dict, path: str | Path | None = None) -> Path:
    p = Path(path) if path else config.SHORTS_STATE
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(p)
    return p


def is_uploaded(state: dict, date: str, slug: str) -> bool:
    return upload_key(date, slug) in (state.get("uploads") or {})


def is_failed(state: dict, date: str, slug: str) -> bool:
    return upload_key(date, slug) in (state.get("failures") or {})


def failure_reason(state: dict, date: str, slug: str) -> str:
    entry = (state.get("failures") or {}).get(upload_key(date, slug)) or {}
    return str(entry.get("reason") or "")


def is_quota_failure(state: dict, date: str, slug: str) -> bool:
    """무료 한도(일일 TTS·YouTube 쿼터) 소진으로 멈춘 기록인지 — 품질/검수 실패와 구분한다.

    quota 는 글이 잘못된 것이 아니라 그 한도 창을 다 쓴 것뿐이므로 17:00 KST 리셋 뒤 새 창에서
    자동으로 한 번 더 시도한다. 그 밖의 실패(script_failed·audio_verify_failed·render_failed·
    upload_failed·post_load_failed)는 사용자 피드백 없이 자동 재시도하지 않는다.
    """
    return failure_reason(state, date, slug) in getattr(config, "QUOTA_FAILURE_REASONS", ("tts_quota", "youtube_quota"))


def record_upload(state: dict, date: str, slug: str, info: dict) -> None:
    entry = dict(info)
    entry["date"] = date
    entry["slug"] = slug
    state.setdefault("uploads", {})[upload_key(date, slug)] = entry
    state.get("failures", {}).pop(upload_key(date, slug), None)


def record_failure(state: dict, date: str, slug: str, reason: str, detail: dict | None = None) -> None:
    entry = {"reason": reason, "at": (detail or {}).get("at")}
    if detail:
        entry.update({k: v for k, v in detail.items() if k != "at"})
    state.setdefault("failures", {})[upload_key(date, slug)] = entry


def tts_count(state: dict, date: str, model: str) -> int:
    return int(((state.get("tts_calls") or {}).get(date) or {}).get(model, 0))


def tts_total(state: dict, date: str) -> int:
    return sum(int(v) for v in ((state.get("tts_calls") or {}).get(date) or {}).values())


def bump_tts_call(state: dict, date: str, model: str) -> int:
    day = state.setdefault("tts_calls", {}).setdefault(date, {})
    day[model] = int(day.get(model, 0)) + 1
    return day[model]


def is_model_exhausted(state: dict, date: str, model: str) -> bool:
    """그 날 그 모델이 429·일일 한도로 소진됐다고 표시됐는지."""
    return model in (((state.get("tts_exhausted") or {}).get(date)) or {})


def mark_model_exhausted(state: dict, date: str, model: str, reason: str = "") -> None:
    day = state.setdefault("tts_exhausted", {}).setdefault(date, {})
    day[model] = {"reason": str(reason)[:200]}


def prune_tts_calls(state: dict, keep_days: int = 14) -> None:
    """오래된 TTS 호출 기록은 정리한다(날짜 키 YYYY-MM-DD 정렬 기준)."""
    for field in ("tts_calls", "tts_exhausted"):
        calls = state.get(field) or {}
        if len(calls) <= keep_days:
            continue
        for k in sorted(calls)[: len(calls) - keep_days]:
            calls.pop(k, None)
