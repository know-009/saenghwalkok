# [SECTOR: autoimprove/dispatch] 졸업 산출물을 workflow_dispatch 번들로 GitHub에 반영한다(오라클 2호기 무RAM 동기화).
"""오라클 2호기에는 저장소 쓰기 토큰(deploy key)이 없어도, 기존 KOKTIP_GH_PAT(Actions R/W)으로
`auto-improve-sync.yml` 워크플로를 dispatch해 GitHub 러너가 파일을 쓰고 커밋·푸시하게 한다.

- 번들 = {"version":1,"message":"...","files":{상대경로: 텍스트}} → gzip → base64url
  (workflow_dispatch 입력 65,535자 제한 안에 넉넉히 들어간다)
- 쓸 수 있는 경로는 golden_templates/ · drafts/improved/ 만 허용한다.
"""
from __future__ import annotations

import argparse
import base64
import gzip
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

ALLOWED_PREFIXES = ("golden_templates/", "drafts/improved/")
DEFAULT_REPO = "know-009/saenghwalkok"
DEFAULT_WORKFLOW = "auto-improve-sync.yml"
UA = "Mozilla/5.0 (compatible; saenghwalkok-autoimprover/1.0)"


def encode_bundle(files: dict, message: str) -> str:
    norm = {}
    for k, v in (files or {}).items():
        key = str(k).replace("\\", "/").lstrip("./")
        norm[key] = v.decode("utf-8") if isinstance(v, (bytes, bytearray)) else str(v)
    bundle = {"version": 1, "message": str(message or "auto-improve sync"), "files": norm}
    raw = json.dumps(bundle, ensure_ascii=False).encode("utf-8")
    return base64.urlsafe_b64encode(gzip.compress(raw, 6)).decode("ascii")


def decode_bundle(b64: str) -> dict:
    raw = gzip.decompress(base64.urlsafe_b64decode(str(b64 or "").encode("ascii")))
    bundle = json.loads(raw.decode("utf-8"))
    if not isinstance(bundle, dict) or not isinstance(bundle.get("files"), dict):
        raise ValueError("번들 형식이 올바르지 않습니다")
    return bundle


def validate_path(path: str) -> str:
    p = str(path).replace("\\", "/")
    if p.startswith("/") or ".." in p.split("/"):
        raise ValueError(f"허용되지 않은 경로: {path}")
    if not p.startswith(ALLOWED_PREFIXES):
        raise ValueError(f"허용되지 않은 경로 접두사: {path}")
    return p


def apply_bundle(b64: str, repo_root) -> list:
    """번들에 담긴 파일들을 저장소에 쓴다(허용 경로만). 쓴 상대경로 목록 반환."""
    bundle = decode_bundle(b64)
    root = Path(repo_root)
    written = []
    for path, text in bundle["files"].items():
        rel = validate_path(path)
        dest = root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(str(text), encoding="utf-8")
        written.append(rel)
    return written


def bundle_message(b64: str) -> str:
    return str(decode_bundle(b64).get("message") or "auto-improve sync")


def dispatch_bundle(payload_b64: str, token: str, repo: str = DEFAULT_REPO,
                    workflow: str = DEFAULT_WORKFLOW, ref: str = "main", timeout: float = 40.0) -> dict:
    """workflow_dispatch 호출 — 성공(HTTP 204)이면 {"ok": True}. 토큰은 출력하지 않는다."""
    if not (token or "").strip():
        return {"ok": False, "error": "GH token missing"}
    if len(payload_b64) > 60000:
        return {"ok": False, "error": f"payload too large: {len(payload_b64)} chars"}
    url = f"https://api.github.com/repos/{repo}/actions/workflows/{workflow}/dispatches"
    body = json.dumps({"ref": ref, "inputs": {"payload": payload_b64}}).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": f"Bearer {token.strip()}",
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
        "User-Agent": UA,
        "X-GitHub-Api-Version": "2022-11-28",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            code = r.status
            return {"ok": code == 204, "status": code, "chars": len(payload_b64)}
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", "replace")[:200]
        except Exception:  # noqa: BLE001
            pass
        return {"ok": False, "status": e.code, "error": f"HTTP {e.code}: {detail}"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:200]}"}


# ---------------------------------------------------------------- GitHub Actions 러너에서 실행
def _event_payload() -> str:
    """GITHUB_EVENT_PATH JSON에서 workflow_dispatch 입력 payload를 꺼낸다(워크플로 표현식 불필요)."""
    path = os.environ.get("GITHUB_EVENT_PATH") or ""
    if not path or not Path(path).is_file():
        raise SystemExit("GITHUB_EVENT_PATH 없음")
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    inputs = data.get("inputs") if isinstance(data, dict) else None
    payload = (inputs or {}).get("payload") if isinstance(inputs, dict) else None
    if not payload:
        raise SystemExit("workflow_dispatch input 'payload' 가 비어 있습니다")
    return str(payload)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="auto-improve sync bundle 적용")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("apply")
    a.add_argument("--b64-env", default="SYNC_PAYLOAD")
    a.add_argument("--b64", default="")
    a.add_argument("--repo", default=".")
    m = sub.add_parser("message")
    m.add_argument("--b64-env", default="SYNC_PAYLOAD")
    m.add_argument("--b64", default="")
    ae = sub.add_parser("apply-event")
    ae.add_argument("--repo", default=".")
    me = sub.add_parser("message-event")
    args = ap.parse_args(argv)
    if args.cmd == "apply-event":
        written = apply_bundle(_event_payload(), args.repo)
        print("APPLIED " + json.dumps(written, ensure_ascii=False))
        return 0
    if args.cmd == "message-event":
        print(bundle_message(_event_payload()))
        return 0
    b64 = args.b64 or os.environ.get(args.b64_env, "")
    if args.cmd == "apply":
        written = apply_bundle(b64, args.repo)
        print("APPLIED " + json.dumps(written, ensure_ascii=False))
        return 0
    print(bundle_message(b64))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
