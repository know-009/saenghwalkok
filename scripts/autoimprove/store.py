# [SECTOR: autoimprove/store] 상태·작업 파일·로그 저장(원자적 쓰기, 오라클 2호기 로컬 디스크).
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config

KST = timezone(timedelta(hours=config.KST_OFFSET_HOURS))
_SAFE_RE = re.compile(r"[^0-9A-Za-z._-]+")


def now_kst_iso() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


def now_kst_stamp() -> str:
    return datetime.now(KST).strftime("%Y%m%d-%H%M%S")


def safe_name(text: str) -> str:
    return _SAFE_RE.sub("_", str(text)).strip("_") or "item"


def write_json(path: Path, data) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def read_json(path: Path, default=None):
    p = Path(path)
    if not p.is_file():
        return default
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


# ---------------------------------------------------------------- 전체 상태
def state_path(state_dir) -> Path:
    return Path(state_dir) / "state.json"


def new_state() -> dict:
    now = now_kst_iso()
    return {"version": 1, "created_at": now, "updated_at": now, "last_item": None,
            "pending_push": False, "items": {}}


def load_state(state_dir) -> dict:
    data = read_json(state_path(state_dir), None)
    if not isinstance(data, dict):
        return new_state()
    data.setdefault("items", {})
    data.setdefault("last_item", None)
    data.setdefault("pending_push", False)
    return data


def save_state(state: dict, state_dir) -> Path:
    state["updated_at"] = now_kst_iso()
    p = state_path(state_dir)
    write_json(p, state)
    return p


# ---------------------------------------------------------------- 항목별 작업 파일
def item_dir(state_dir, sector: str, item_id: str) -> Path:
    return Path(state_dir) / "items" / sector / safe_name(item_id)


def save_item_file(state_dir, sector: str, item_id: str, name: str, data) -> Path:
    p = item_dir(state_dir, sector, item_id) / name
    write_json(p, data)
    return p


def load_item_file(state_dir, sector: str, item_id: str, name: str, default=None):
    return read_json(item_dir(state_dir, sector, item_id) / name, default)


# ---------------------------------------------------------------- 로그·실행 기록
def log_line(state_dir, message: str) -> None:
    p = Path(state_dir) / "logs" / "improver.log"
    p.parent.mkdir(parents=True, exist_ok=True)
    line = f"[{now_kst_iso()}] {message.rstrip()}\n"
    with p.open("a", encoding="utf-8") as f:
        f.write(line)


def append_run_record(state_dir, record: dict) -> Path:
    p = Path(state_dir) / "runs" / f"{now_kst_stamp()}-{safe_name(record.get('action', 'run'))}.json"
    write_json(p, record)
    return p
