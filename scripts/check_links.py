#!/usr/bin/env python3
"""생활콕 빌드 산출물(public/) 내부 링크·이미지·앵커 검사 — wjdp/htmltest 래퍼.

- `build.py`가 만든 HTML을 전처리 없이 그대로 검사한다(외부 요청 0).
- htmltest 바이너리 탐색 순서: `$HTMLTEST` → `/workspace/.local/bin/htmltest` → `PATH`.
- 미설치 환경(예: GitHub Actions 기본 러너)에서는 명확한 설치 안내와 함께 건너뛴다(종료 코드 2).

종료 코드:
  0  통과 (깨진 내부 링크·이미지·앵커 0건)
  1  오류 발견
  2  실행 불가 (htmltest 미설치 · public/ 없음 · 설정 파일 없음)

사용법:
    python3 scripts/check_links.py                  # public/ + .htmltest.yml
    python3 scripts/check_links.py --dir public     # 다른 빌드 폴더
    python3 scripts/check_links.py --quiet          # 통과 시 한 줄 요약만
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BIN_CANDIDATES = (
    "/workspace/.local/bin/htmltest",
    str(Path.home() / ".local" / "bin" / "htmltest"),
)
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
DOCS_RE = re.compile(r"tested (\d+) documents")

INSTALL_HINT = (
    "[check_links] htmltest 바이너리를 찾지 못했습니다.\n"
    "  - 설치: wjdp/htmltest v0.17.0 (MIT) → /workspace/.local/bin/htmltest (chmod 755)\n"
    "  - 또는 HTMLTEST=/path/to/htmltest 환경변수나 PATH에 등록하세요.\n"
    "  - 미설치 환경에서는 내부 링크 검사를 건너뜁니다."
)


def find_htmltest() -> str | None:
    """$HTMLTEST → /workspace/.local/bin/htmltest → PATH 순으로 실행 파일을 찾는다."""
    env = os.environ.get("HTMLTEST", "").strip()
    candidates: list[str] = [env] if env else []
    candidates.extend(DEFAULT_BIN_CANDIDATES)
    for cand in candidates:
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return shutil.which("htmltest")


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text or "")


def run_check_links(target_dir: Path | str | None = None, config: Path | str | None = None,
                    *, log_level: int = 3, timeout: int = 120,
                    htmltest: str | None = None) -> tuple[int, str]:
    """htmltest를 실행해 (종료 코드, 사람이 읽을 출력)을 돌려준다.

    종료 코드: 0 통과 · 1 링크 오류 · 2 실행 불가(미설치/빌드 없음/설정 없음).
    """
    target = Path(target_dir or ROOT / "public")
    cfg = Path(config or ROOT / ".htmltest.yml")
    lines: list[str] = []
    binary = htmltest or find_htmltest()
    if not binary:
        return 2, INSTALL_HINT
    if not target.is_dir() or not any(target.rglob("*.html")):
        return 2, (f"[check_links] 빌드 산출물이 없습니다: {target}\n"
                   "  - 먼저 `python3 scripts/build.py --full --clean`을 실행하세요.")
    if not cfg.is_file():
        return 2, f"[check_links] htmltest 설정 파일이 없습니다: {cfg}"

    # DirectoryPath는 cwd 기준 상대경로이므로 프로젝트 루트에서 실행하고, 대상 폴더는 인자로 넘긴다.
    cmd = [binary, "-c", str(cfg), "-l", str(log_level), str(target)]
    t0 = time.perf_counter()
    env = dict(os.environ)
    env.setdefault("NO_COLOR", "1")  # 출력에서 ANSI 색상 코드 제거
    try:
        r = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=timeout, env=env)
        rc, out, err = r.returncode, r.stdout, r.stderr
    except subprocess.TimeoutExpired:
        return 1, f"[check_links] htmltest 시간 초과({timeout}s): {target}"
    except OSError as e:
        return 2, f"[check_links] htmltest 실행 실패: {type(e).__name__}: {e}"
    dt_ms = (time.perf_counter() - t0) * 1000
    clean = strip_ansi("\n".join(x for x in (out, err) if x)).strip()
    if rc == 0:
        m = DOCS_RE.search(clean)
        docs = m.group(1) if m else "?"
        lines.append(f"[check_links] PASS — 내부 링크·이미지·앵커 오류 0건 "
                     f"({docs} documents, {dt_ms:.0f}ms)")
        return 0, "\n".join(lines)
    lines.append(f"[check_links] FAIL — 깨진 내부 링크·이미지·앵커가 있습니다 (rc={rc}, {dt_ms:.0f}ms)")
    lines.append(clean[-3000:])
    return 1, "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="생활콕 내부 링크·이미지·앵커 검사 (wjdp/htmltest)")
    ap.add_argument("--dir", default=None, help="검사할 빌드 산출물 폴더(기본: public/)")
    ap.add_argument("--config", default=None, help="htmltest 설정 파일(기본: .htmltest.yml)")
    ap.add_argument("--log-level", type=int, default=3, help="htmltest 로그 레벨 0~3 (기본 3=error)")
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--quiet", action="store_true", help="실패 시 출력만 자세히")
    ap.add_argument("--version", action="store_true", help="htmltest 버전 출력 후 종료")
    args = ap.parse_args(argv)

    if args.version:
        binary = find_htmltest()
        if not binary:
            print(INSTALL_HINT, file=sys.stderr)
            return 2
        r = subprocess.run([binary, "-v"], capture_output=True, text=True)
        print(strip_ansi((r.stdout or r.stderr).strip()))
        return r.returncode

    rc, message = run_check_links(args.dir, args.config, log_level=args.log_level, timeout=args.timeout)
    if message:
        stream = sys.stdout if rc == 0 else sys.stderr
        print(message, file=stream)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
