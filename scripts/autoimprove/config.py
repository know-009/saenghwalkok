# [SECTOR: autoimprove/config] 공통 설정 — 경로·목표 점수·회전 수·채점표·프로바이더 순서.
from __future__ import annotations

import os
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]      # work/saenghwalkok/scripts
ROOT = SCRIPTS_DIR.parent                               # work/saenghwalkok

# ---------------------------------------------------------------- 저장 위치 (저장소 기준 상대경로)
GOLDEN_DIR = "golden_templates"
IMPROVED_DIR = "drafts/improved"
SEEDS_DIR = "data/autoimprove/seeds"
STORY_SEEDS_SUBDIR = "story"
REJECTED_DIR = "drafts/rejected"

# ---------------------------------------------------------------- 개선 루프 기준
TARGET_SCORE = float(os.environ.get("AUTOIMPROVE_TARGET", "92"))
MAX_TURNS = int(os.environ.get("AUTOIMPROVE_MAX_TURNS", "6"))
BASELINE_TURNS = 0          # 0회전 = 원본(또는 기본) 기준선 채점

# 채점 5축 — 각 0~20점, 합계 100점
RUBRIC_AXES = (
    ("tone", "사람 말투"),
    ("naturalness", "자연스러움"),
    ("readability", "가독성"),
    ("interest", "흥미도"),
    ("click", "클릭 유도"),
)
AXIS_MAX = 20.0

# 작성 AI ≠ 비평 AI 교차 (기본: 고정 교차 — 작성=차장 Gemini, 비평=과장 LG EXAONE).
# 두 AI가 한 쌍으로 교차 채점하므로 회전 간 점수 잣대가 일관된다(같은 비평 AI와 같은 채점표).
# OpenRouter는 폴백 전용(2026-12-29 실측: 빈 응답·429가 잦음).
# AUTOIMPROVE_ROLE_FIXED=0 이면 아래 ROLE_ROTATION 두 곳을 회전으로 번갈아 쓴다.
PROVIDER_ORDER = ("gemini", "exaone", "openrouter")
ROLE_ROTATION = ("gemini", "exaone")


def role_rotation() -> tuple:
    """작성/비평 교대 쌍 — AUTOIMPROVE_ROLE_ROTATION=gemini,openrouter 처럼 일시 변경 가능(장애 대응)."""
    raw = (os.environ.get("AUTOIMPROVE_ROLE_ROTATION") or "").strip()
    if raw:
        items = tuple(x.strip() for x in raw.split(",") if x.strip())
        if len(items) >= 2:
            return items
    return ROLE_ROTATION


def role_fixed() -> bool:
    return (os.environ.get("AUTOIMPROVE_ROLE_FIXED", "1") or "1").strip().lower() not in ("0", "false", "no", "off")
PROVIDER_LABELS = {
    "exaone": "과장 LG EXAONE 2.5",
    "gemini": "차장 Gemini",
    "openrouter": "사원 OpenRouter",
}

# 종류별 표시 이름
SECTOR_LABELS = {
    "blog_post": "생활콕 게시글",
    "shorts": "생콕 쇼츠",
    "shorts_story": "쇼츠 스토리 구상",
}
SECTORS = ("blog_post", "shorts", "shorts_story")

# ---------------------------------------------------------------- 타임아웃 (가벼운 상한)
WRITER_MAX_TOKENS = int(os.environ.get("AUTOIMPROVE_WRITER_TOKENS", "8000"))
CRITIC_MAX_TOKENS = int(os.environ.get("AUTOIMPROVE_CRITIC_TOKENS", "1500"))
# 프로바이더별 타임아웃(초) — EXAONE은 긴 한국어 초안을 200초 안팎에 쓴다(2026-12-29 실측 47.5s/871자)
LLM_TIMEOUT = float(os.environ.get("AUTOIMPROVE_LLM_TIMEOUT", "260"))
PROVIDER_TIMEOUTS = {
    "exaone": float(os.environ.get("AUTOIMPROVE_EXAONE_TIMEOUT", "260")),
    "gemini": float(os.environ.get("AUTOIMPROVE_GEMINI_TIMEOUT", "150")),
    "openrouter": float(os.environ.get("AUTOIMPROVE_OPENROUTER_TIMEOUT", "45")),
}

# 시스템 시각 표기
KST_OFFSET_HOURS = 9


def repo_root() -> Path:
    """대상 저장소 루트. 환경변수 AUTOIMPROVER_REPO가 있으면 그쪽을 쓴다."""
    env = (os.environ.get("AUTOIMPROVER_REPO") or "").strip()
    return Path(env).resolve() if env else ROOT


def state_dir() -> Path:
    """루프 상태 폴더(저장소 밖 — 오라클 2호기는 /home/opc/auto-improver/state)."""
    env = (os.environ.get("AUTOIMPROVER_STATE_DIR") or "").strip()
    return Path(env).resolve() if env else (ROOT / ".autoimprove_state")


def golden_root(root: Path | None = None) -> Path:
    return (root or repo_root()) / GOLDEN_DIR


def push_enabled() -> bool:
    """기본은 푸시 시도. AUTOIMPROVER_NO_PUSH=1 이면 커밋·푸시를 건너뛴다(로컬 시험용)."""
    return (os.environ.get("AUTOIMPROVER_NO_PUSH") or "").strip().lower() not in ("1", "true", "yes", "on")


def transport() -> str:
    """동기화 방식 — 'git'(로컬 직접 커밋·푸시) 또는 'dispatch'(오라클 2호기: workflow_dispatch 번들)."""
    return (os.environ.get("AUTOIMPROVER_TRANSPORT") or "git").strip().lower()


def gh_pat() -> str:
    """dispatch 방식에서만 쓰는 GitHub 토큰(오라클 2호기의 KOKTIP_GH_PAT, Actions R/W)."""
    return (os.environ.get("AUTOIMPROVER_GH_PAT") or "").strip()
