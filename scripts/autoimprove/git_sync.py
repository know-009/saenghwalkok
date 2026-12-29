# [SECTOR: autoimprove/git] 저장소 동기화 — ff-only pull, 졸업 산출물 커밋·rebase·push.
from __future__ import annotations

import os
import subprocess
from pathlib import Path

BRANCH = "main"
GIT_USER_NAME = "auto-improver (oracle2)"
GIT_USER_EMAIL = "auto-improver@users.noreply.github.com"


def _env() -> dict:
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    key = (env.get("AUTOIMPROVER_SSH_KEY") or "").strip()
    if key:
        env["GIT_SSH_COMMAND"] = (
            f"ssh -i {key} -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new -o BatchMode=yes"
        )
    return env


def _git(repo, args: list, timeout: int = 120) -> tuple:
    base = ["-c", f"user.name={GIT_USER_NAME}", "-c", f"user.email={GIT_USER_EMAIL}"]
    proc = subprocess.run(
        ["git", "-C", str(repo)] + base + list(args), capture_output=True, text=True,
        timeout=timeout, env=_env(), check=False,
    )
    return proc.returncode, (proc.stdout or "").strip(), (proc.stderr or "").strip()


def repo_pull(repo) -> dict:
    """원격 main을 ff-only로 당긴다(로컬 커밋이 앞서 있으면 그대로 둔다)."""
    rc, out, err = _git(repo, ["pull", "--ff-only", "--quiet", "origin", BRANCH], timeout=90)
    return {"ok": rc == 0, "rc": rc, "output": (out or err)[-300:]}


def _fetch_rebase_push(repo, retries: int = 3) -> dict:
    last = ""
    for attempt in range(1, int(retries) + 1):
        rc, out, err = _git(repo, ["fetch", "--quiet", "origin", BRANCH], timeout=90)
        if rc != 0:
            last = f"fetch: {(err or out)[-200:]}"
            continue
        rc, out, err = _git(repo, ["rebase", "origin/" + BRANCH], timeout=90)
        if rc != 0:
            _git(repo, ["rebase", "--abort"])
            last = f"rebase: {(err or out)[-200:]}"
            continue
        rc, out, err = _git(repo, ["push", "--quiet", "origin", f"HEAD:{BRANCH}"], timeout=90)
        if rc == 0:
            return {"ok": True, "attempt": attempt}
        last = f"push: {(err or out)[-200:]}"
    return {"ok": False, "error": last or "git push 실패"}


def push_pending(repo, retries: int = 3) -> dict:
    """앞서 실패한 커밋을 다시 밀어 올린다."""
    rc, out, err = _git(repo, ["rev-list", "--count", f"origin/{BRANCH}..HEAD"])
    ahead = int(out) if rc == 0 and out.isdigit() else None
    if ahead == 0:
        return {"ok": True, "note": "ahead 0"}
    if ahead is None:
        _git(repo, ["fetch", "--quiet", "origin", BRANCH], timeout=90)
    return _fetch_rebase_push(repo, retries=retries)


def reset_paths(repo, prefixes=("golden_templates", "drafts/improved")) -> dict:
    """dispatch 방식에서 임시로 쓴 저장소 파일을 원래대로 되돌린다(다음 pull이 깨끗하게 맞도록)."""
    if not (Path(repo) / ".git").exists():
        return {"ok": False, "note": "not a git repo"}
    _git(repo, ["checkout", "--"] + list(prefixes))
    _git(repo, ["clean", "-fdq", "--"] + list(prefixes))
    return {"ok": True}


def commit_and_push(repo, message: str, paths=None, retries: int = 3, timeout: int = 90) -> dict:
    """지정 경로를 add → commit(로컬 신분 고정) → fetch/rebase/push."""
    repo = str(repo)
    paths = [str(p) for p in (paths or [])]
    if paths:
        rc, out, err = _git(repo, ["add", "--"] + paths)
        if rc != 0:
            return {"ok": False, "error": f"git add 실패: {(err or out)[-200:]}"}
        rc, out, err = _git(repo, ["diff", "--cached", "--quiet"])
        if rc != 0:  # 스테이징된 변경 있음 → 커밋
            rc, out, err = _git(repo, ["commit", "--quiet", "-m", message])
            if rc != 0:
                return {"ok": False, "error": f"git commit 실패: {(err or out)[-200:]}"}
    return _fetch_rebase_push(repo, retries=retries)
