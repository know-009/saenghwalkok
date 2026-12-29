# [SECTOR: autoimprove/golden] 황금 포맷(Golden Template) 저장·색인·프롬프트 블록 로더.
"""졸업한 최고점 버전의 패턴/구조를 golden_templates/<sector>.json(+.md)에 승격하고,
새 글·쇼츠·스토리 프롬프트가 prompt_block()으로 자동 참조하게 한다.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config

KST = timezone(timedelta(hours=config.KST_OFFSET_HOURS))


def now_kst_iso() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


def template_path(root, sector: str) -> Path:
    return Path(root) / config.GOLDEN_DIR / f"{sector}.json"


def index_path(root) -> Path:
    return Path(root) / config.GOLDEN_DIR / "index.json"


def load_template(root, sector: str):
    p = template_path(root, sector)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:  # noqa: BLE001
        return None


def load_index(root) -> dict:
    p = index_path(root)
    if p.is_file():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("sectors", {})
                return data
        except Exception:  # noqa: BLE001
            pass
    return {"version": 1, "updated_at": None, "sectors": {}}


def prompt_block(sector: str, root=None) -> str:
    """새 글·쇼츠·스토리 프롬프트에 넣을 황금 포맷 블록. 템플릿이 없으면 빈 문자열."""
    tpl = load_template(root or config.repo_root(), sector)
    if not tpl:
        return ""
    block = str(tpl.get("prompt_block") or "").strip()
    if not block:
        return ""
    label = tpl.get("sector_label") or config.SECTOR_LABELS.get(sector, sector)
    score = tpl.get("best_score")
    score_txt = f"{float(score):.1f}점" if isinstance(score, (int, float)) else "-"
    header = f"[황금 포맷 기준 — {label} · 자가 개선 루프 졸업 {score_txt}]"
    return f"{header}\n{block}\n(이 황금 포맷의 장점은 그대로 살리고, 숫자·날짜·조건 같은 팩트는 원본 자료 그대로 지킨다.)"


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def template_markdown(tpl: dict) -> str:
    """사람이 읽는 황금 포맷 문서."""
    lines = [
        f"# 황금 포맷 · {tpl.get('sector_label') or tpl.get('sector')}",
        "",
        f"- 종류: `{tpl.get('sector')}`",
        f"- 버전: v{tpl.get('version', 1)}",
        f"- 졸업: {tpl.get('graduated_at')}",
        f"- 점수: 기준선 {tpl.get('baseline_score')}점 → 최고 {tpl.get('best_score')}점 ({tpl.get('turns')}회전)",
        f"- 원본 항목: `{tpl.get('source_item')}`",
        f"- 목표(92점) 달성: {'예' if tpl.get('target_met') else '아니오(최대 회전 수 도달)'}",
        "",
        "## 패턴",
    ]

    def _emit(prefix: str, value) -> None:
        if isinstance(value, dict):
            for k, v in value.items():
                _emit(f"{prefix}{k}", v)
        elif isinstance(value, list):
            for v in value:
                if isinstance(v, (dict, list)):
                    lines.append(f"- {prefix}:")
                    _emit(prefix + "  ", v)
                else:
                    lines.append(f"- {prefix}: {v}")
        else:
            lines.append(f"- {prefix}: {value}")

    pattern = tpl.get("pattern") or {}
    for k, v in pattern.items():
        if isinstance(v, list):
            lines.append(f"### {k}")
            for item in v:
                lines.append(f"- {item}")
            lines.append("")
        elif isinstance(v, dict):
            lines.append(f"### {k}")
            _emit("", v)
            lines.append("")
        else:
            lines.append(f"- **{k}**: {v}")
    lines.append("")
    block = str(tpl.get("prompt_block") or "").strip()
    if block:
        lines += ["## 프롬프트 블록 (작성 AI 자동 참조)", "", "```text", block, "```", ""]
    example = str(tpl.get("example") or "").strip()
    if example:
        lines += ["## 최고점 예시(발췌)", "", "```text", example, "```", ""]
    return "\n".join(lines) + "\n"


def save_template(root, sector: str, payload: dict) -> Path:
    """템플릿을 저장하고 index.json을 갱신한다. 이전 버전이 있으면 version을 올린다."""
    root = Path(root)
    old = load_template(root, sector)
    version = int((old or {}).get("version") or 0) + 1
    tpl = dict(payload)
    tpl["sector"] = sector
    tpl["sector_label"] = config.SECTOR_LABELS.get(sector, sector)
    tpl["version"] = version
    tpl.setdefault("graduated_at", now_kst_iso())
    _atomic_write(template_path(root, sector), json.dumps(tpl, ensure_ascii=False, indent=1))
    _atomic_write(Path(root) / config.GOLDEN_DIR / f"{sector}.md", template_markdown(tpl))

    idx = load_index(root)
    idx["version"] = int(idx.get("version") or 1)
    idx["updated_at"] = now_kst_iso()
    idx["sectors"][sector] = {
        "template": f"{config.GOLDEN_DIR}/{sector}.json",
        "markdown": f"{config.GOLDEN_DIR}/{sector}.md",
        "version": version,
        "graduated_at": tpl.get("graduated_at"),
        "source_item": tpl.get("source_item"),
        "baseline_score": tpl.get("baseline_score"),
        "best_score": tpl.get("best_score"),
        "turns": tpl.get("turns"),
        "target_met": tpl.get("target_met"),
    }
    _atomic_write(index_path(root), json.dumps(idx, ensure_ascii=False, indent=1))
    return template_path(root, sector)
