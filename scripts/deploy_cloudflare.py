#!/usr/bin/env python3
"""생활콕 빌드 결과(public/)를 Cloudflare Pages로 Direct Upload 배포한다.

환경변수:
    CLOUDFLARE_WORKERS_TOKEN  : Pages 편집 권한 토큰 (값은 절대 출력·로그·파일에 쓰지 않음)
    CLOUDFLARE_ACCOUNT_ID     : 없으면 site.json의 계정 기본값 사용

사용법:
    python3 scripts/deploy_cloudflare.py [--dir public] [--project saenghwalkok] [--message "..."]
"""
from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import blake3

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ACCOUNT = "13e6a06d21c2b69cc87cfce58b8529a3"  # pragma: allowlist secret (Cloudflare 계정 ID, 공개 식별자)
API = "https://api.cloudflare.com/client/v4"

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".webmanifest": "application/manifest+json; charset=utf-8",
    ".xml": "application/xml; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
}


class CFError(RuntimeError):
    pass


def _request(method: str, url: str, headers: dict, data: bytes | None = None, timeout: int = 90) -> dict:
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:600]
        raise CFError(f"HTTP {e.code} {method} {url.split('/client/v4')[-1]}: {body}") from None


def _api(token: str, method: str, path: str, body: bytes | None = None, content_type: str = "application/json") -> dict:
    headers = {"Authorization": f"Bearer {token}"}
    if body is not None:
        headers["Content-Type"] = content_type
    return _request(method, API + path, headers, body)


def ensure_project(token: str, account: str, project: str) -> dict:
    try:
        res = _api(token, "GET", f"/accounts/{account}/pages/projects/{project}")
        return res["result"]
    except CFError as e:
        if "HTTP 404" not in str(e):
            raise
    payload = json.dumps({"name": project, "production_branch": "main"}).encode("utf-8")
    res = _api(token, "POST", f"/accounts/{account}/pages/projects", payload)
    if not res.get("success"):
        raise CFError("Pages 프로젝트 생성 실패: " + json.dumps(res.get("errors"), ensure_ascii=False)[:400])
    return res["result"]


def collect_files(site_dir: Path) -> dict[str, tuple[Path, str]]:
    files: dict[str, tuple[Path, str]] = {}
    for f in sorted(site_dir.rglob("*")):
        if not f.is_file() or f.name.startswith("."):
            continue
        rel = "/" + f.relative_to(site_dir).as_posix()
        ctype = CONTENT_TYPES.get(f.suffix.lower()) or mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if f.name == "_headers":  # Cloudflare Pages가 파싱하는 헤더 설정 파일
            ctype = "text/plain; charset=utf-8"
        files[rel] = (f, ctype)
    if "/index.html" not in files:
        raise CFError("빌드 결과에 index.html이 없습니다. 먼저 scripts/build.py를 실행하세요.")
    return files


def deploy(site_dir: Path, project: str, account: str, token: str, message: str) -> dict:
    site_dir = Path(site_dir)
    ensure_project(token, account, project)

    # 1) 업로드용 단기 JWT
    ut = _api(token, "GET", f"/accounts/{account}/pages/projects/{project}/upload-token")
    jwt = ut["result"]["jwt"]

    # 2) 자산 해시·매니페스트
    files = collect_files(site_dir)
    assets = []
    manifest: dict[str, str] = {}
    for rel, (path, ctype) in files.items():
        raw = path.read_bytes()
        b64 = base64.b64encode(raw).decode("ascii")
        ext = path.suffix.lower().lstrip(".")
        key = blake3.blake3((b64 + ext).encode()).hexdigest()[:32]
        manifest[rel] = key
        assets.append({"base64": True, "key": key, "metadata": {"contentType": ctype}, "value": b64})
    manifest["/"] = manifest["/index.html"]

    # 3) 자산 업로드 (100개 단위 분할)
    uploaded = 0
    for i in range(0, len(assets), 100):
        chunk = assets[i:i + 100]
        res = _request(
            "POST", f"{API}/pages/assets/upload",
            {"Authorization": f"Bearer {jwt}", "Content-Type": "application/json"},
            json.dumps(chunk).encode("utf-8"),
        )
        if not res.get("success", True):
            raise CFError("자산 업로드 실패: " + json.dumps(res.get("errors"), ensure_ascii=False)[:400])
        uploaded += len(chunk)

    # 4) 배포 생성 (multipart/form-data)
    boundary = "----saenghwalkok" + uuid.uuid4().hex
    fields = {
        "branch": "main",
        "commit_message": message,
        "manifest": json.dumps(manifest),
    }
    body = b""
    for k, v in fields.items():
        body += f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n'.encode("utf-8")
        body += v.encode("utf-8") + b"\r\n"
    body += f"--{boundary}--\r\n".encode("utf-8")
    dep = _request(
        "POST", f"{API}/accounts/{account}/pages/projects/{project}/deployments",
        {"Authorization": f"Bearer {token}", "Content-Type": f"multipart/form-data; boundary={boundary}"},
        body, timeout=120,
    )
    if not dep.get("success"):
        raise CFError("배포 생성 실패: " + json.dumps(dep.get("errors"), ensure_ascii=False)[:400])

    res = dep["result"]
    return {
        "project": project,
        "deployment_id": res.get("id"),
        "short_id": res.get("short_id"),
        "url": res.get("url"),
        "aliases": res.get("aliases") or [],
        "files": len(files),
        "assets_uploaded": uploaded,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="생활콕 Cloudflare Pages 배포 (Direct Upload)")
    ap.add_argument("--dir", default=str(ROOT / "public"))
    ap.add_argument("--project", default=None)
    ap.add_argument("--message", default="생활콕 M1 정적 사이트 배포")
    args = ap.parse_args(argv)

    # 로컬 금고 전달은 CLOUDFLARE_WORKERS_TOKEN, GitHub Actions 시크릿은 CLOUDFLARE_API_TOKEN 이름을 쓸 수 있다.
    token = (os.environ.get("CLOUDFLARE_WORKERS_TOKEN") or os.environ.get("CLOUDFLARE_API_TOKEN") or "").strip()
    if not token:
        print("[deploy] CLOUDFLARE_WORKERS_TOKEN(또는 CLOUDFLARE_API_TOKEN) 환경변수가 없습니다.", file=sys.stderr)
        return 1
    site = json.loads((ROOT / "data" / "site.json").read_text(encoding="utf-8"))
    project = args.project or site.get("pages_project") or "saenghwalkok"
    account = os.environ.get("CLOUDFLARE_ACCOUNT_ID", DEFAULT_ACCOUNT).strip() or DEFAULT_ACCOUNT

    try:
        out = deploy(Path(args.dir), project, account, token, args.message)
    except CFError as e:
        print(f"[deploy] 실패: {e}", file=sys.stderr)
        return 1
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
