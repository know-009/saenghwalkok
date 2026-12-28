#!/usr/bin/env python3
"""TTS 1.0x 오디오의 문장 사이 긴 무음만 정밀하게 다듬는다(auto-editor, Unlicense·무료).

적용 위치는 **TTS 합성 직후 ~ Whisper 타이밍 추출·verify.split_cuts 이전**이다.
Whisper 전사와 컷 분할(자막 싱크)이 모두 '다듬어진 wav' 를 기준으로 시각을 뽑으므로 싱크가 어긋나지 않는다.

옵션(실측 검증값):
  --margin 0.12sec            말 앞뒤로 0.12초 여유를 남겨 말머리를 자르지 않는다
                              → 문장 사이 무음은 최소 0.12+0.12=0.24초 남아 verify.find_cut_boundaries 가
                                요구하는 '컷 사이 무음 간격 0.08초 이상'을 그대로 만족한다
  --edit audio:threshold=-38dB  이 레벨 이하를 무음으로 본다
긴 문장 사이 쉼(약 1초 안팎)만 약 0.3초로 줄고, 말 안의 짧은 쉼(0.4초 미만)은 그대로 둔다.

안전 폴백: auto-editor 미설치·실행 실패·결과 검증 실패·줄어든 양이 없음 → 경고만 남기고 원본 오디오를 그대로 쓴다.
(파이프라인은 절대 여기서 중단되지 않는다)
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

try:
    from . import config
except ImportError:  # 스크립트로 직접 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import config  # type: ignore[no-redef]


def find_auto_editor() -> str | None:
    """auto-editor 실행 파일 경로 — 환경변수 → PATH → 현재 파이썬 bin → 사용자 ~/.local/bin 순."""
    env = (os.environ.get("AUTO_EDITOR_BIN") or "").strip()
    cands: list[Path] = []
    if env:
        cands.append(Path(env))
    w = shutil.which("auto-editor")
    if w:
        cands.append(Path(w))
    cands.append(Path(sys.executable).resolve().parent / "auto-editor")
    cands.append(Path.home() / ".local" / "bin" / "auto-editor")
    cands.append(Path("/workspace/.local/bin/auto-editor"))
    for c in cands:
        try:
            if c.is_file() and os.access(c, os.X_OK):
                return str(c)
        except OSError:
            continue
    return None


def probe_duration(path: str | Path) -> float | None:
    """ffprobe 길이(초). ffprobe 가 없거나 읽을 수 없으면 None."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                           capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            return None
        return float(r.stdout.strip())
    except Exception:  # noqa: BLE001 — ffprobe 없음·타임아웃·파싱 실패
        return None


def trim_silence(wav_path: str | Path, out_path: str | Path, *, margin: str | None = None,
                 edit: str | None = None, timeout: float | None = None, log=print) -> dict:
    """auto-editor 로 문장 사이 긴 무음을 잘라 `out_path` 에 저장한다(원본은 그대로).

    반환: {"applied": bool, "input", "output", "before_sec", "after_sec", "removed_sec", "reason"}
    applied 가 False 면 호출자는 원본 wav_path 를 그대로 써야 한다.
    """
    margin = margin or config.SILENCE_TRIM_MARGIN
    edit = edit or config.SILENCE_TRIM_EDIT
    timeout = float(timeout or config.SILENCE_TRIM_TIMEOUT)
    info: dict = {"applied": False, "input": str(wav_path), "output": None, "before_sec": None,
                  "after_sec": None, "removed_sec": None, "reason": ""}
    wav = Path(wav_path)
    if not wav.is_file():
        info["reason"] = "input_missing"
        log(f"[trim] 입력 오디오가 없습니다 — 원본 유지: {wav}")
        return info
    before = probe_duration(wav)
    if not before or before <= 0:
        info["reason"] = "input_unreadable"
        log("[trim] 원본 오디오 길이를 읽지 못해 무음 컷을 건너뜁니다(원본 유지)")
        return info
    info["before_sec"] = round(before, 3)

    binary = find_auto_editor()
    if not binary:
        info["reason"] = "auto_editor_missing"
        log("[trim] auto-editor 미설치 — 원본 TTS 오디오 유지")
        return info

    out = Path(out_path)
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        if out.exists():
            out.unlink()
    except OSError as e:
        info["reason"] = f"output_prepare_failed: {type(e).__name__}"
        log(f"[trim] 출력 경로 준비 실패 — 원본 유지: {e}")
        return info

    cmd = [binary, str(wav), "--margin", margin, "--edit", edit, "-o", str(out), "--no-open", "--quiet"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except Exception as e:  # noqa: BLE001 — 타임아웃·실행 오류
        info["reason"] = f"auto_editor_error: {type(e).__name__}"
        log(f"[trim] auto-editor 실행 오류 — 원본 유지: {type(e).__name__}: {str(e)[:160]}")
        return info
    if r.returncode != 0 or not out.is_file() or out.stat().st_size < 1024:
        tail = (r.stderr or r.stdout or "").strip()[-200:]
        info["reason"] = f"auto_editor_failed(rc={r.returncode})"
        log(f"[trim] auto-editor 실패 — 원본 유지: {tail}")
        return info

    after = probe_duration(out)
    if not after or after <= 0.2:
        info["reason"] = "output_invalid"
        log("[trim] 결과 오디오를 읽지 못해 원본 유지")
        return info
    if after >= before - 0.02:
        info["reason"] = "no_saving"
        log(f"[trim] 줄일 무음이 없어 원본 유지 ({before:.2f}s)")
        return info
    if after < before * config.SILENCE_TRIM_MIN_RATIO:
        info["reason"] = "output_too_short"
        log(f"[trim] 결과가 너무 짧아({before:.2f}s→{after:.2f}s) 말이 잘렸을 수 있어 원본 유지")
        return info

    info.update(applied=True, output=str(out), after_sec=round(after, 3),
                removed_sec=round(before - after, 3), reason="ok")
    log(f"[trim] 문장 사이 무음 컷 {before:.2f}s → {after:.2f}s (-{before - after:.2f}s, margin={margin}, {edit})")
    return info


def _main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="TTS wav 문장 사이 무음 컷 미리보기(auto-editor 래퍼)")
    ap.add_argument("wav")
    ap.add_argument("--out", default="")
    ap.add_argument("--margin", default=config.SILENCE_TRIM_MARGIN)
    ap.add_argument("--edit", default=config.SILENCE_TRIM_EDIT)
    args = ap.parse_args(argv)
    out = args.out or str(Path(args.wav).with_name(Path(args.wav).stem + ".trim.wav"))
    res = trim_silence(args.wav, out, margin=args.margin, edit=args.edit)
    print(res)
    return 0 if res["applied"] else 1


if __name__ == "__main__":
    raise SystemExit(_main())
