#!/usr/bin/env python3
"""생콕(@saengkok) 유튜브 업로드 — OAuth 리프레시 토큰 + Resumable Upload(videos.insert).

- 비밀값은 환경변수 `YT_SAENGBAEK_CLIENT_ID` · `YT_SAENGBAEK_CLIENT_SECRET` ·
  `YT_SAENGBAEK_REFRESH_TOKEN` 으로만 읽는다. 값은 stdout·파일·로그 어디에도 남기지 않는다.
- 무료 쿼터: 10,000 units/일, videos.insert 1건 = 1,600 units → 하루 약 6편.
- 리다이렉트·재시도는 짧게, 실패는 YouTubeError 로 명확히 던진다.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

try:
    from . import config
except ImportError:  # 스크립트로 직접 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import config  # type: ignore[no-redef]

UA = "Mozilla/5.0 (compatible; koktip-shorts-uploader/1.0)"


class YouTubeError(RuntimeError):
    pass


def _urlopen(req: urllib.request.Request, timeout: float = 60):
    return urllib.request.urlopen(req, timeout=timeout)


def _http_detail(e: urllib.error.HTTPError) -> str:
    try:
        return e.read().decode("utf-8", "replace")[:400]
    except Exception:  # noqa: BLE001
        return ""


# ---------------------------------------------------------------- OAuth
def get_access_token(
    client_id: str | None = None,
    client_secret: str | None = None,
    refresh_token: str | None = None,
    timeout: float = 30,
) -> dict:
    cid = (client_id or os.environ.get("YT_SAENGBAEK_CLIENT_ID") or "").strip()
    csec = (client_secret or os.environ.get("YT_SAENGBAEK_CLIENT_SECRET") or "").strip()
    rtok = (refresh_token or os.environ.get("YT_SAENGBAEK_REFRESH_TOKEN") or "").strip()
    missing = [n for n, v in (("YT_SAENGBAEK_CLIENT_ID", cid), ("YT_SAENGBAEK_CLIENT_SECRET", csec),
                              ("YT_SAENGBAEK_REFRESH_TOKEN", rtok)) if not v]
    if missing:
        raise YouTubeError("YouTube OAuth 환경변수 누락: " + ", ".join(missing))
    body = urllib.parse.urlencode({
        "client_id": cid, "client_secret": csec, "refresh_token": rtok, "grant_type": "refresh_token",
    }).encode()
    req = urllib.request.Request(
        config.YT_TOKEN_URL, data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": UA},
    )
    try:
        with _urlopen(req, timeout=timeout) as resp:
            tok = json.load(resp)
    except urllib.error.HTTPError as e:
        raise YouTubeError(f"토큰 갱신 실패 HTTP {e.code}: {_http_detail(e)}") from None
    except Exception as e:  # noqa: BLE001
        raise YouTubeError(f"토큰 갱신 실패: {type(e).__name__}: {str(e)[:200]}") from None
    if not tok.get("access_token"):
        raise YouTubeError("토큰 응답에 access_token 이 없습니다")
    return tok


# ---------------------------------------------------------------- 업로드
def build_metadata(title: str, description: str, tags: list[str] | None = None,
                   category_id: str = config.YT_CATEGORY_ID, privacy: str = config.YT_PRIVACY,
                   made_for_kids: bool = False) -> dict:
    return {
        "snippet": {
            "title": title,
            "description": description,
            "tags": list(tags or []),
            "categoryId": str(category_id),
            "defaultLanguage": "ko",
            "defaultAudioLanguage": "ko",
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": bool(made_for_kids),
            "embeddable": True,
        },
    }


def initiate_upload(access_token: str, *, content_length: int, title: str, description: str,
                    tags: list[str] | None = None, category_id: str = config.YT_CATEGORY_ID,
                    privacy: str = config.YT_PRIVACY, made_for_kids: bool = False,
                    content_type: str = "video/mp4", timeout: float = 60) -> str:
    meta = build_metadata(title, description, tags, category_id, privacy, made_for_kids)
    url = config.YT_UPLOAD_URL + "?uploadType=resumable&part=snippet,status"
    req = urllib.request.Request(
        url, data=json.dumps(meta, ensure_ascii=False).encode("utf-8"), method="POST",
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Length": str(int(content_length)),
            "X-Upload-Content-Type": content_type,
            "User-Agent": UA,
        },
    )
    try:
        with _urlopen(req, timeout=timeout) as resp:
            location = resp.headers.get("Location") or ""
            if not location:
                raise YouTubeError("업로드 세션 Location 헤더가 없습니다")
            return location
    except urllib.error.HTTPError as e:
        raise YouTubeError(f"업로드 세션 시작 실패 HTTP {e.code}: {_http_detail(e)}") from None


def upload_content(location: str, data: bytes, *, chunk_size: int = 8 * 1024 * 1024,
                   content_type: str = "video/mp4", timeout: float = 600) -> dict:
    """Resumable 세션에 영상을 PUT 한다. 8MB 이하는 한 번에, 초과분은 Content-Range 로 나눠 보낸다."""
    total = len(data)
    if total <= chunk_size:
        req = urllib.request.Request(location, data=data, method="PUT", headers={
            "Content-Type": content_type, "Content-Length": str(total), "User-Agent": UA,
        })
        try:
            with _urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", "replace") or "{}")
        except urllib.error.HTTPError as e:
            raise YouTubeError(f"영상 업로드 실패 HTTP {e.code}: {_http_detail(e)}") from None

    start = 0
    last = None
    while start < total:
        end = min(start + chunk_size, total) - 1
        chunk = data[start:end + 1]
        req = urllib.request.Request(location, data=chunk, method="PUT", headers={
            "Content-Type": content_type, "Content-Length": str(len(chunk)),
            "Content-Range": f"bytes {start}-{end}/{total}", "User-Agent": UA,
        })
        try:
            with _urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8", "replace")
                last = json.loads(body or "{}")
                if last.get("id"):
                    return last
                break
        except urllib.error.HTTPError as e:
            if e.code == 308:  # Resume Incomplete
                rng = e.headers.get("Range") or ""
                if "bytes=" in rng and "-" in rng:
                    start = int(rng.split("=")[1].split("-")[1]) + 1
                else:
                    start = end + 1
                continue
            raise YouTubeError(f"영상 업로드 실패 HTTP {e.code}: {_http_detail(e)}") from None
    return last or {}


def upload_video(mp4_path: str | Path, *, title: str, description: str, tags: list[str] | None = None,
                 category_id: str = config.YT_CATEGORY_ID, privacy: str = config.YT_PRIVACY,
                 made_for_kids: bool = False, access_token: str | None = None,
                 chunk_size: int = 8 * 1024 * 1024) -> dict:
    path = Path(mp4_path)
    if not path.is_file():
        raise YouTubeError(f"업로드할 영상이 없습니다: {path}")
    data = path.read_bytes()
    token = access_token or get_access_token()["access_token"]
    location = initiate_upload(
        token, content_length=len(data), title=title, description=description, tags=tags,
        category_id=category_id, privacy=privacy, made_for_kids=made_for_kids,
    )
    res = upload_content(location, data, chunk_size=chunk_size)
    vid = res.get("id")
    if not vid:
        raise YouTubeError("업로드 응답에 video id 가 없습니다: " + json.dumps(res, ensure_ascii=False)[:300])
    sn = res.get("snippet") or {}
    st = res.get("status") or {}
    return {
        "video_id": vid,
        "url": shorts_url(vid),
        "watch_url": f"https://www.youtube.com/watch?v={vid}",
        "title": sn.get("title"),
        "privacy": st.get("privacyStatus"),
        "upload_status": st.get("uploadStatus"),
        "bytes": len(data),
    }


def shorts_url(video_id: str) -> str:
    return f"https://youtube.com/shorts/{video_id}"


# ---------------------------------------------------------------- 상태 확인
def get_video(video_id: str, access_token: str, timeout: float = 30) -> dict:
    url = config.YT_API + "/videos?" + urllib.parse.urlencode(
        {"part": "snippet,status,contentDetails", "id": video_id})
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {access_token}", "User-Agent": UA})
    try:
        with _urlopen(req, timeout=timeout) as resp:
            data = json.load(resp)
    except urllib.error.HTTPError as e:
        raise YouTubeError(f"영상 조회 실패 HTTP {e.code}: {_http_detail(e)}") from None
    items = data.get("items") or []
    if not items:
        raise YouTubeError(f"영상을 찾지 못했습니다: {video_id}")
    return items[0]


def wait_processed(video_id: str, access_token: str, *, timeout: float = 120, interval: float = 5) -> dict:
    """업로드 후 YouTube 처리 상태가 processed 가 될 때까지 짧게 기다린다."""
    deadline = time.time() + timeout
    last = {}
    while True:
        item = get_video(video_id, access_token)
        status = item.get("status") or {}
        last = item
        ups = status.get("uploadStatus")
        if ups in ("processed", "failed", "rejected", "deleted"):
            return item
        if time.time() >= deadline:
            return last
        time.sleep(interval)


# ---------------------------------------------------------------- 첫 고정 댓글 · 설명 수정
def post_comment(video_id: str, text: str, access_token: str, timeout: float = 30) -> dict:
    """영상에 최상위 댓글(첫 고정 댓글)을 단다.

    `commentThreads.insert` 는 `youtube.force-ssl` (또는 youtube 스코프)가 필요하다.
    현재 OAuth 토큰은 `youtube.upload` + `youtube.readonly` 만 가지고 있어 403 이 올 수 있다.
    스코프를 추가하면 같은 코드로 그대로 자동 게시된다.
    """
    url = config.YT_API + "/commentThreads?part=snippet"
    payload = {"snippet": {"videoId": video_id,
                            "topLevelComment": {"snippet": {"textOriginal": text}}}}
    req = urllib.request.Request(
        url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), method="POST",
        headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json; charset=UTF-8",
                 "User-Agent": UA},
    )
    try:
        with _urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        raise YouTubeError(f"댓글 등록 실패 HTTP {e.code}: {_http_detail(e)}") from None


def update_video_description(video_id: str, description: str, access_token: str, *,
                             title: str | None = None, tags: list[str] | None = None,
                             category_id: str | None = None, timeout: float = 30) -> dict:
    """기존 영상의 설명(과 필요시 제목·태그)을 수정한다(videos.update, upload 스코프로 가능)."""
    cur = get_video(video_id, access_token)
    sn = cur.get("snippet") or {}
    new_snippet = {
        "title": title or sn.get("title") or "",
        "description": description,
        "categoryId": str(category_id or sn.get("categoryId") or config.YT_CATEGORY_ID),
    }
    use_tags = tags if tags is not None else sn.get("tags")
    if use_tags:
        new_snippet["tags"] = list(use_tags)
    req = urllib.request.Request(
        config.YT_API + "/videos?part=snippet",
        data=json.dumps({"id": video_id, "snippet": new_snippet}, ensure_ascii=False).encode("utf-8"),
        method="PUT",
        headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json; charset=UTF-8",
                 "User-Agent": UA},
    )
    try:
        with _urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        raise YouTubeError(f"영상 수정 실패 HTTP {e.code}: {_http_detail(e)}") from None


def summarize_video(item: dict) -> dict:
    sn = item.get("snippet") or {}
    st = item.get("status") or {}
    cd = item.get("contentDetails") or {}
    return {
        "video_id": item.get("id"),
        "url": shorts_url(item.get("id") or ""),
        "title": sn.get("title"),
        "channel_id": sn.get("channelId"),
        "channel_title": sn.get("channelTitle"),
        "published_at": sn.get("publishedAt"),
        "privacy": st.get("privacyStatus"),
        "upload_status": st.get("uploadStatus"),
        "made_for_kids": st.get("madeForKids"),
        "duration": cd.get("duration"),
    }


# ---------------------------------------------------------------- CLI
def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="생콕(@saengkok) 유튜브 업로드 / 상태 확인")
    ap.add_argument("--file", help="업로드할 mp4 경로")
    ap.add_argument("--title", help="영상 제목")
    ap.add_argument("--description-file", help="설명 텍스트 파일 경로(UTF-8)")
    ap.add_argument("--description", default="", help="설명 텍스트(짧을 때)")
    ap.add_argument("--tags", default="", help="쉼표 구분 태그")
    ap.add_argument("--category", default=config.YT_CATEGORY_ID)
    ap.add_argument("--privacy", default=config.YT_PRIVACY, choices=("public", "unlisted", "private"))
    ap.add_argument("--status", metavar="VIDEO_ID", help="업로드된 영상 상태만 확인")
    ap.add_argument("--out-json", help="결과 JSON 저장 경로")
    ap.add_argument("--no-wait", action="store_true", help="처리 완료 대기를 생략")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        tok = get_access_token()
        at = tok["access_token"]
        if args.status:
            item = get_video(args.status, at)
            out = summarize_video(item)
        else:
            if not args.file or not args.title:
                print("--file 과 --title 이 필요합니다.", file=sys.stderr)
                return 2
            desc = args.description
            if args.description_file:
                desc = Path(args.description_file).read_text(encoding="utf-8")
            tags = [t.strip() for t in args.tags.split(",") if t.strip()]
            out = upload_video(args.file, title=args.title, description=desc, tags=tags,
                               category_id=args.category, privacy=args.privacy, access_token=at)
            print(f"uploaded: {out['video_id']} -> {out['url']} (privacy={out['privacy']})", flush=True)
            if not args.no_wait:
                item = wait_processed(out["video_id"], at)
                summary = summarize_video(item)
                out["video"] = summary
                print("status:", json.dumps(summary, ensure_ascii=False))
    except YouTubeError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    if args.out_json:
        p = Path(args.out_json)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
