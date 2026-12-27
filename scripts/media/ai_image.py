#!/usr/bin/env python3
"""생활콕 AI 이미지 생성·검수 — 완전 무료 경로만 사용한다(유료 API·카드 등록 없음).

생성 우선순위(앞이 실패하면 다음으로 폴백):
  1) Cloudflare Workers AI FLUX — CLOUDFLARE_AI_TOKEN(또는 Workers AI 권한이 있는
     CLOUDFLARE_WORKERS_TOKEN/CLOUDFLARE_API_TOKEN) + CLOUDFLARE_ACCOUNT_ID(없으면 기본 계정).
     무료 티어 하루 뉴런 한도(10,000)가 다 차면 429 → 다음 경로로 넘어간다.
  2) Hugging Face Space `black-forest-labs/FLUX.1-schnell` 공개 Gradio API — 토큰 없음.
  3) Pollinations 이미지 API — 토큰 없음, 네트워크당 45초에 1장 무료 한도 → 한도 메시지의
     대기 시간만큼 쉬었다 재시도한다.

검수:
  - 품질 검사(quality_check): 해상도·픽셀 엔트로피·표준편차 → 단색·깨진 이미지 차단.
  - 주제 검사(review_image): Gemini 비전(무료 티어, GEMINI_API_KEY)으로 글 주제 관련성·
    글자 깨짐·기괴함을 JSON으로 판정. 관련성 점수가 낮거나 글자가 깨졌으면 부적합.

키 값은 환경변수에서만 읽고 로그·파일·매니페스트에 절대 쓰지 않는다.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image, ImageOps, ImageStat

KST = timezone(timedelta(hours=9))
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
DEFAULT_ACCOUNT_ID = "13e6a06d21c2b69cc87cfce58b8529a3"
CF_MODEL_KLEIN = "@cf/black-forest-labs/flux-2-klein-4b"
CF_MODEL_SCHNELL = "@cf/black-forest-labs/flux-1-schnell"
HF_SPACE = "https://black-forest-labs-flux-1-schnell.hf.space"
POLLINATIONS = "https://image.pollinations.ai/prompt/"

DEFAULT_REVIEW_MODELS = ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-2.5-flash-lite", "gemini-flash-latest")
DEFAULT_PLAN_MODELS = ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-flash-latest")

# 품질 기준(픽셀 엔트로피 bit, 밝기 표준편차) — 단색·거의 빈 이미지 차단
MIN_ENTROPY = 5.0
MIN_STDDEV = 15.0
MIN_MEAN, MAX_MEAN = 12.0, 246.0
MIN_FILE_BYTES = 12_000

# 프롬프트에 항상 덧붙이는 스타일·금지 문구(글자 깨짐 방지)
STYLE_SUFFIX = ("clean editorial photograph, natural soft daylight, shallow depth of field, minimal composition, "
                "muted blue and warm wood palette, high detail")
NO_TEXT_SUFFIX = ("no text, no letters, no words, no numbers, no signage, no logos, no watermarks, "
                  "no captions, no screens with writing")

# ── AI 다중 화풍 풀(2026-12-25) — 글 한 편 안에서 화풍이 겹치지 않게 돌려 쓴다 ──
#  * editorial_photo : 자연광 한국 생활 에디토리얼 실사(클로즈업·탑뷰·창가 실내 구도 회전)
#  * watercolor       : 따뜻한 수채화 생활 일러스트
#  * flat_illustration: 깔끔한 플랫 벡터 생활 일러스트
#  * isometric_3d     : 깔끔한 3D 아이소메트릭 오브젝트 씬
#  * studio_object    : 미니멀 스튜디오 오브젝트 사진
DEFAULT_AI_STYLE = "editorial_photo"
AI_STYLES = {
    "editorial_photo": {
        "label": "자연광 생활 실사",
        "suffix": "candid editorial lifestyle photograph, natural soft daylight, realistic textures, 35mm film look, "
                  "shallow depth of field, muted warm palette, high detail",
        "guide": "자연광이 드는 한국 생활 실사 사진(에디토리얼 포토). 클로즈업·탑뷰·창가 실내 중 한 구도",
        "compositions": ("close-up crop on the main subject", "top-down flat lay composition",
                         "indoor scene by a sunlit window", "three-quarter angle on a wooden table"),
    },
    "watercolor": {
        "label": "따뜻한 수채화 일러스트",
        "suffix": "warm watercolor illustration, soft hand-painted brush textures, paper grain, gentle pastel palette, "
                  "storybook editorial illustration",
        "guide": "따뜻한 수채화 생활 일러스트(손그림 느낌, 파스텔 톤)",
        "compositions": ("centered vignette composition", "loose diagonal composition",
                         "framed rectangular composition", "soft close-up vignette"),
    },
    "flat_illustration": {
        "label": "플랫 생활 일러스트",
        "suffix": "clean flat vector illustration, warm muted colors, rounded shapes, subtle grain, minimal editorial style",
        "guide": "깔끔한 플랫 벡터 생활 일러스트(둥근 도형, 따뜻한 색감)",
        "compositions": ("centered icon-like layout", "small grid of related objects",
                         "wide horizontal layout", "stacked vertical composition"),
    },
    "isometric_3d": {
        "label": "3D 아이소메트릭",
        "suffix": "clean 3D isometric render, soft clay and matte plastic materials, gentle studio lighting, "
                  "pastel warm palette, octane render, minimal scene",
        "guide": "깔끔한 3D 아이소메트릭 오브젝트/아이콘 씬(클레이·무광 재질, 미니어처 느낌)",
        "compositions": ("rounded isometric diorama block", "floating platform scene",
                         "cutaway corner scene", "stacked objects on a small platform"),
    },
    "studio_object": {
        "label": "미니멀 스튜디오 오브젝트",
        "suffix": "minimal studio product photograph, single subject on a plain soft-colored backdrop, soft diffused light, "
                  "subtle shadow, high detail, centered composition",
        "guide": "미니멀 스튜디오 오브젝트 사진(단순 배경, 부드러운 그림자, 단일 주제)",
        "compositions": ("centered on a plain backdrop", "slightly off-center with a long soft shadow",
                         "on a soft pedestal", "with one small prop beside it"),
    },
}
STYLIZED_AI_STYLES = ("watercolor", "isometric_3d", "flat_illustration", "studio_object")


def style_label(style: str | None) -> str:
    return AI_STYLES.get(str(style or DEFAULT_AI_STYLE), AI_STYLES[DEFAULT_AI_STYLE])["label"]


def style_suffix(style: str | None, variant: int = 0) -> str:
    """화풍별 스타일 문구 + 구도 변형(시드·슬롯에 따라 회전)."""
    key = style if style in AI_STYLES else DEFAULT_AI_STYLE
    spec = AI_STYLES[key]
    comps = spec["compositions"]
    return f"{spec['suffix']}, {comps[int(variant) % len(comps)]}"
# 재생성 시 시도 순서대로 덧붙이는 보정 문구(글자·어수선함 제거)
RETRY_SUFFIXES = (
    "",
    ", absolutely no writing or symbols anywhere, plain blank surfaces, avoid books newspapers signs screens",
    ", simple still life with a few objects on an empty plain background, clean uncluttered scene, no typography",
    ", soft-focus close-up of natural objects, empty plain background, studio lighting, minimal",
)


class ImageGenError(RuntimeError):
    """모든 무료 이미지 생성 경로가 실패했을 때."""


def _now_kst() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def slug_seed(slug: str, index: int) -> int:
    """글 slug·순번으로 결정적인 시드(0~2^31-1)를 만든다."""
    h = hashlib.sha256(f"{slug}:{index}".encode("utf-8")).hexdigest()
    return int(h[:8], 16) % (2 ** 31 - 1)


# ---------------------------------------------------------------------------
# 품질 검사
# ---------------------------------------------------------------------------

def quality_check(img: Image.Image) -> dict:
    """단색·깨진 이미지를 거른다. 픽셀 엔트로피·밝기 표준편차·평균을 잰다."""
    g = img.convert("L")
    g.thumbnail((256, 256))
    hist = g.histogram()
    total = sum(hist) or 1
    entropy = -sum((c / total) * math.log2(c / total) for c in hist if c)
    st = ImageStat.Stat(g)
    stddev = float(st.stddev[0])
    mean = float(st.mean[0])
    ok = (entropy >= MIN_ENTROPY and stddev >= MIN_STDDEV and MIN_MEAN <= mean <= MAX_MEAN)
    return {"ok": bool(ok), "entropy": round(entropy, 2), "stddev": round(stddev, 1), "mean": round(mean, 1),
            "width": int(img.width), "height": int(img.height)}


def fit_image(img: Image.Image, width: int, height: int) -> Image.Image:
    img = ImageOps.exif_transpose(img).convert("RGB")
    return ImageOps.fit(img, (width, height), method=Image.LANCZOS, centering=(0.5, 0.5))


def strip_bottom_watermark(img: Image.Image, ratio: float = 0.075) -> Image.Image:
    """Pollinations 무료 결과물의 우하단 워터마크 띠를 잘라내고 원래 크기로 되돌린다.

    nologo=true여도 익명 무료 호출에는 우하단에 작은 pollinations.ai 로고가 들어간다.
    아래 7.5%를 잘라내고 다시 늘려 목표 크기를 유지한다(구도 손실 적음).
    """
    w, h = img.size
    cut = int(round(h * ratio))
    out = img.crop((0, 0, w, max(1, h - cut)))
    return out.resize((w, h), Image.LANCZOS)


def _decode_image(raw: bytes | None) -> Image.Image:
    if not raw:
        raise ImageGenError("빈 이미지 응답")
    try:
        im = Image.open(io.BytesIO(raw))
        im.load()
        return im.convert("RGB")
    except Exception as e:  # noqa: BLE001
        raise ImageGenError(f"이미지 디코딩 실패: {type(e).__name__}") from None


# ---------------------------------------------------------------------------
# 생성 경로 1) Cloudflare Workers AI FLUX
# ---------------------------------------------------------------------------

def _cf_tokens() -> list[str]:
    out: list[str] = []
    for name in ("CLOUDFLARE_AI_TOKEN", "CLOUDFLARE_WORKERS_TOKEN", "CLOUDFLARE_API_TOKEN"):
        v = _env(name)
        if v and v not in out:
            out.append(v)
    return out


def _multipart(fields: dict[str, str]) -> tuple[bytes, str]:
    boundary = "----saenghwalkok" + hashlib.sha256(repr(sorted(fields.items())).encode()).hexdigest()[:16]
    parts: list[bytes] = []
    for k, v in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode("utf-8"))
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def _parse_cf_image(raw: bytes, content_type: str) -> bytes:
    if content_type.startswith("image/"):
        return raw
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        raise ImageGenError("Cloudflare 응답 파싱 실패") from None
    if not data.get("success", False):
        errs = data.get("errors") or []
        msg = json.dumps(errs, ensure_ascii=False)[:200]
        raise ImageGenError("Cloudflare 오류: " + msg)
    res = data.get("result") or {}
    b64 = res.get("image") if isinstance(res, dict) else None
    if not b64 and isinstance(res, dict) and isinstance(res.get("images"), list) and res["images"]:
        b64 = res["images"][0]
    if not b64:
        raise ImageGenError("Cloudflare 응답에 이미지 없음")
    if isinstance(b64, str) and b64.startswith("data:"):
        b64 = b64.split(",", 1)[1]
    return base64.b64decode(b64)


def _cf_generate(prompt: str, width: int, height: int, seed: int, timeout: int = 120) -> tuple[bytes, str]:
    tokens = _cf_tokens()
    if not tokens:
        raise ImageGenError("Cloudflare 토큰 없음")
    account = _env("CLOUDFLARE_ACCOUNT_ID") or DEFAULT_ACCOUNT_ID
    last = "Cloudflare 실패"
    for tok in tokens:
        # 1) flux-2-klein-4b — multipart(prompt, width, height, seed)
        body, ctype = _multipart({"prompt": prompt, "width": str(width), "height": str(height), "seed": str(seed)})
        url = f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{CF_MODEL_KLEIN}"
        try:
            req = urllib.request.Request(url, data=body, headers={
                "Authorization": "Bearer " + tok, "Content-Type": ctype, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return _parse_cf_image(r.read(), r.headers.get("content-type", "")), CF_MODEL_KLEIN
        except urllib.error.HTTPError as e:
            raw = e.read()[:400].decode("utf-8", "replace")
            last = f"Cloudflare HTTP {e.code}: {raw[:160]}"
            if e.code in (401, 403):
                break  # 이 토큰은 Workers AI 권한이 없다 — 다음 토큰으로
            if e.code == 429:
                raise ImageGenError("Cloudflare 무료 일일 한도 소진(429)") from None
            if e.code in (500, 502, 503, 504):
                time.sleep(2)
        except Exception as e:  # noqa: BLE001
            last = f"Cloudflare {type(e).__name__}: {str(e)[:120]}"
        # 2) flux-1-schnell — JSON(prompt, steps, seed), 1024×1024 고정
        url = f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{CF_MODEL_SCHNELL}"
        body = json.dumps({"prompt": prompt, "steps": 4, "seed": seed}).encode("utf-8")
        try:
            req = urllib.request.Request(url, data=body, headers={
                "Authorization": "Bearer " + tok, "Content-Type": "application/json", "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return _parse_cf_image(r.read(), r.headers.get("content-type", "")), CF_MODEL_SCHNELL
        except urllib.error.HTTPError as e:
            raw = e.read()[:400].decode("utf-8", "replace")
            last = f"Cloudflare HTTP {e.code}: {raw[:160]}"
            if e.code in (401, 403):
                break
            if e.code == 429:
                raise ImageGenError("Cloudflare 무료 일일 한도 소진(429)") from None
        except Exception as e:  # noqa: BLE001
            last = f"Cloudflare {type(e).__name__}: {str(e)[:120]}"
    raise ImageGenError(last)


# ---------------------------------------------------------------------------
# 생성 경로 2) Hugging Face Space FLUX.1 [schnell] 공개 Gradio API(토큰 없음)
# ---------------------------------------------------------------------------

def _hf_generate(prompt: str, width: int, height: int, seed: int, timeout: int = 180) -> tuple[bytes, str]:
    base = f"{HF_SPACE}/gradio_api/call/infer"
    payload = {"data": [prompt, int(seed) % (2 ** 31 - 1), False, int(width), int(height), 4]}
    last = "HF 실패"
    for attempt in range(2):
        try:
            req = urllib.request.Request(base, data=json.dumps(payload).encode("utf-8"),
                                         headers={"Content-Type": "application/json", "User-Agent": UA})
            with urllib.request.urlopen(req, timeout=45) as r:
                ev = json.loads(r.read().decode("utf-8", "replace"))
            eid = ev.get("event_id")
            if not eid:
                raise ImageGenError("HF event_id 없음")
            url = None
            err_text = ""
            req2 = urllib.request.Request(f"{base}/{eid}", headers={"User-Agent": UA, "Accept": "text/event-stream"})
            with urllib.request.urlopen(req2, timeout=timeout) as r:
                event = ""
                for raw in r:
                    line = raw.decode("utf-8", "replace").strip()
                    if line.startswith("event:"):
                        event = line[6:].strip()
                    elif line.startswith("data:"):
                        data = line[5:].strip()
                        if event == "error":
                            err_text = data[:200]
                            break
                        try:
                            arr = json.loads(data)
                        except ValueError:
                            continue
                        if isinstance(arr, list) and arr and isinstance(arr[0], dict) and arr[0].get("url"):
                            url = arr[0]["url"]
            if err_text:
                last = f"HF 오류: {err_text}"
                if "quota" in err_text.lower() or "busy" in err_text.lower() or "limit" in err_text.lower():
                    time.sleep(3)
                    continue
                break
            if not url:
                last = "HF 이미지 URL 없음"
                continue
            req3 = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req3, timeout=60) as r:
                return r.read(), "FLUX.1-schnell (HF Space)"
        except urllib.error.HTTPError as e:
            last = f"HF HTTP {e.code}"
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(3 * (attempt + 1))
                continue
            break
        except Exception as e:  # noqa: BLE001
            last = f"HF {type(e).__name__}: {str(e)[:120]}"
            time.sleep(2)
    raise ImageGenError(last)


# ---------------------------------------------------------------------------
# 생성 경로 3) Pollinations(토큰 없음, 무료 한도 45초/1장)
# ---------------------------------------------------------------------------

def _pollinations_generate(prompt: str, width: int, height: int, seed: int, timeout: int = 180) -> tuple[bytes, str]:
    url = (POLLINATIONS + urllib.parse.quote(prompt, safe="")
           + f"?width={int(width)}&height={int(height)}&model=flux&nologo=true&seed={int(seed) % (2 ** 31 - 1)}")
    last = "Pollinations 실패"
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "https://koktip.com/"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read(), "flux (Pollinations)"
        except urllib.error.HTTPError as e:
            body = e.read()[:400].decode("utf-8", "replace")
            last = f"Pollinations HTTP {e.code}: {body[:120]}"
            wait = None
            m = re.search(r"Retry after\s+(\d+)", body)
            if m:
                wait = min(int(m.group(1)) + 2, 60)
            if e.code in (402, 429) and wait and attempt < 3:
                time.sleep(wait)
                continue
            if e.code in (500, 502, 503, 504) and attempt < 3:
                time.sleep(min(8 * (attempt + 1), 30))
                continue
            break
        except Exception as e:  # noqa: BLE001
            last = f"Pollinations {type(e).__name__}: {str(e)[:120]}"
            time.sleep(2)
    raise ImageGenError(last)


# ---------------------------------------------------------------------------
# 생성 진입점(공급자 체인)
# ---------------------------------------------------------------------------

PROVIDERS = {
    "cloudflare": ("cloudflare-workers-ai", _cf_generate),
    "huggingface": ("huggingface-space", _hf_generate),
    "pollinations": ("pollinations", _pollinations_generate),
}


def provider_order() -> list[str]:
    env = _env("AI_IMAGE_PROVIDERS")
    names = [n.strip().lower() for n in env.split(",") if n.strip().lower() in PROVIDERS] if env else []
    return names or ["cloudflare", "huggingface", "pollinations"]


def generate_image(prompt: str, width: int, height: int, seed: int, *, providers: list[str] | None = None,
                   log: list | None = None) -> dict:
    """프롬프트로 이미지를 생성한다. 성공 시 {bytes, provider, model, seed}. 실패 시 ImageGenError."""
    names = providers if providers is not None else provider_order()
    errors: list[str] = []
    for name in names:
        if name not in PROVIDERS:
            continue
        label, fn = PROVIDERS[name]
        try:
            raw, model = fn(prompt, width, height, seed)
            _decode_image(raw)  # 디코딩 가능한지 먼저 확인
            return {"bytes": raw, "provider": label, "model": model, "seed": int(seed)}
        except ImageGenError as e:
            errors.append(f"{label}: {str(e)[:140]}")
        except Exception as e:  # noqa: BLE001
            errors.append(f"{label}: {type(e).__name__}: {str(e)[:120]}")
        if log is not None:
            log.append(errors[-1])
    raise ImageGenError("모든 이미지 생성 경로 실패 — " + " / ".join(errors))


# ---------------------------------------------------------------------------
# Gemini(무료 티어) — 주제 검수(비전) · 이미지 기획(프롬프트/alt/캡션)
# ---------------------------------------------------------------------------

def _gemini_call(model: str, payload: dict, timeout: int = 90, retries: int = 2) -> dict:
    key = _env("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY missing")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
    data = json.dumps(payload).encode("utf-8")
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data,
                                     headers={"Content-Type": "application/json", "User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < retries:
                # 무료 티어 분당 요청 한도 — 잠시 쉬었다 다시 보낸다
                time.sleep(8 * (attempt + 1))
                continue
            raise


def _gemini_text(data: dict) -> str:
    cands = data.get("candidates") or []
    parts = ((cands[0] if cands else {}).get("content") or {}).get("parts") or []
    return "".join(p.get("text", "") for p in parts).strip()


def _parse_json_loose(text: str) -> dict | None:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S)
    try:
        out = json.loads(text)
        return out if isinstance(out, dict) else None
    except ValueError:
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            try:
                out = json.loads(m.group(0))
                return out if isinstance(out, dict) else None
            except ValueError:
                return None
    return None


def review_image(image_bytes: bytes, title: str, description: str = "", *, alt: str = "",
                 models: tuple[str, ...] | None = None, timeout: int = 90,
                 mode: str = "ai", expected_style: str = "") -> dict | None:
    """Gemini 비전으로 이미지가 글 주제와 어울리는지 판정. 모든 모델 실패 시 None.

    mode="ai": AI 생성 이미지 — expected_style 화풍(일러스트·3D 등)은 의도된 것이라 부적합 사유가 아니다.
    mode="stock": 무료 스톡 실사 후보 — 워터마크·합성 글자·스크린샷·무관한 장면을 더 엄격하게 거른다.
    """
    key = _env("GEMINI_API_KEY")
    if not key:
        return None
    b64 = base64.b64encode(image_bytes).decode("ascii")
    style_note = ""
    mode_text = ""
    if mode == "stock":
        mode_text = (
            "이 이미지는 무료 스톡(CC0/PD) 실사 사진 후보다. 아래 중 하나라도 해당하면 relevant=false·garbled_text=true로 판정하라: "
            "(1) 글 주제와 무관한 장면, (2) 워터마크·로고·브랜드명·간판·합성 글자·깨진 글자, "
            "(3) 웹사이트 캡처·도표·스크린샷·콜라주, (4) 기형적 얼굴·손이나 불쾌한 요소, (5) 흐릿하거나 노이즈가 심한 저화질.\n"
        )
    elif expected_style and expected_style != DEFAULT_AI_STYLE:
        style_note = (f"이 이미지는 AI가 '{AI_STYLES.get(expected_style, AI_STYLES[DEFAULT_AI_STYLE])['label']}' 화풍으로 "
                      "의도해 만든 그림이다. 일러스트·3D·스튜디오 연출 자체는 부적합 사유가 아니다.\n")
    prompt = (
        "너는 블로그 이미지 검수자다. 아래 글에 쓸 이미지가 정말 어울리는지 냉정하게 판정하라.\n"
        f"글 제목: {title}\n글 설명: {description}\n"
        + (f"이미지 용도: {alt}\n" if alt else "")
        + style_note + mode_text
        + "판정 기준(하나라도 어기면 relevant=false):\n"
          "1) 이미지가 글 제목의 핵심 주제를 직접 다루거나, 주제를 바로 알아볼 수 있는 구체적 사물·장소로 표현한다"
          "(예: 연말정산 글 → 영수증·세금 서류·계산기·체크리스트, 한파 글 → 눈 내리는 거리·실외 온도계·수도관 보온재, "
          "고향사랑기부 글 → 지역 농산물 바구니·시골 마을·특산품 선물 상자). "
          "일반 독자가 글 제목과 사진을 함께 봤을 때 어색하지 않으면 관련 있음으로 본다. "
          "전혀 다른 분야의 장면(연말정산 글에 소파, 한파 글에 봄꽃 풍경)만 관련 없음으로 본다.\n"
          "2) 이미지 안에 읽기 어려운 글자·깨진 문자·로고·워터마크·간판이 보이지 않는다(작은 모서리 워터마크 포함).\n"
          "3) 기괴하거나 부적절한 요소(기형 손, 왜곡된 얼굴, 불쾌한 장면)가 없다.\n"
          "4) 블로그 대표·본문 사진으로 자연스럽다.\n"
          "함께, 이미지에 실제로 보이는 것을 근거로 한국어 alt(15~45자, 한 줄)와 caption(40자 이내 문장, \"다.\"로 끝냄)을 적어라.\n"
          '반드시 JSON만: {"relevant": true|false, "score": 0~10, "garbled_text": true|false, '
          '"weird": true|false, "reason": "짧은 한국어 사유", "alt": "...", "caption": "..."}'
    )
    payload = {
        "contents": [{"role": "user", "parts": [
            {"inline_data": {"mime_type": "image/jpeg", "data": b64}}, {"text": prompt}]}],
        "generationConfig": {"temperature": 0, "maxOutputTokens": 300, "responseMimeType": "application/json"},
    }
    for model in models or tuple(m for m in _env("GEMINI_REVIEW_MODELS").split(",") if m) or DEFAULT_REVIEW_MODELS:
        for attempt in range(2):
            try:
                data = _gemini_call(model, payload, timeout=timeout)
                obj = _parse_json_loose(_gemini_text(data))
                if not obj:
                    break
                score = int(obj.get("score", 0) or 0)
                relevant = bool(obj.get("relevant"))
                garbled = bool(obj.get("garbled_text"))
                weird = bool(obj.get("weird"))
                ok = bool(relevant and score >= 6 and not garbled and not weird)
                out = {"ok": ok, "relevant": relevant, "score": score, "garbled_text": garbled, "weird": weird,
                       "reason": str(obj.get("reason", ""))[:200], "model": model, "checked_at": _now_kst()}
                alt_txt = _clean_korean(obj.get("alt"), "", 70)
                cap_txt = _clean_korean(obj.get("caption"), "", 70)
                if alt_txt:
                    out["alt"] = alt_txt
                if cap_txt:
                    out["caption"] = cap_txt
                return out
            except urllib.error.HTTPError as e:
                if e.code in (500, 502, 503) and attempt == 0:
                    time.sleep(2)
                    continue
                break
            except Exception:  # noqa: BLE001
                break
    return None


def _clean_korean(text: str, fallback: str, limit: int = 90) -> str:
    s = " ".join(str(text or "").replace("\n", " ").split())
    for ch in '[]()"':
        s = s.replace(ch, " ")
    s = " ".join(s.split()).strip()
    if len(s) > limit:
        s = s[:limit - 1].rstrip() + "…"
    return s or fallback


def _clean_stock_query(text: str) -> str:
    """스톡 검색용 영문 키워드 정리(영문·숫자·공백만, 60자 이내)."""
    s = re.sub(r"[^A-Za-z0-9 ,\-]", " ", str(text or ""))
    s = " ".join(s.split())[:60].strip(" ,-")
    return s if len(s) >= 3 else ""


def default_slots(n_photos: int) -> list[dict]:
    """슬롯 스펙을 넘기지 않았을 때의 기본 화풍 배정(대표 실사 + 본문 화풍 순환)."""
    slots = [{"role": "cover", "style": DEFAULT_AI_STYLE, "kind": "ai"}]
    for i in range(n_photos):
        style = STYLIZED_AI_STYLES[i % len(STYLIZED_AI_STYLES)]
        slots.append({"role": "photo", "style": style, "kind": "ai"})
    return slots


def plan_media(title: str, description: str, summary: list, section_label: str, h2s: list[str],
               n_photos: int, *, slots: list[dict] | None = None, avoid_scenes: list[str] | None = None,
               timeout: int = 90) -> dict | None:
    """Gemini로 글에 맞는 영문 이미지 프롬프트(대표 1 + 본문 n)와 한국어 alt·캡션, 스톡 검색어를 만든다.

    slots: [{"role": "cover"|"photo", "style": 화풍 키}] — 슬롯마다 다른 화풍을 배정하면 Gemini가 그 화풍에 맞춰 기획한다.
    avoid_scenes: 최근 발행 글에서 이미 쓴 대표 장면 설명 — 반복되지 않게 피하도록 프롬프트에 넣는다.
    """
    key = _env("GEMINI_API_KEY")
    if not key:
        return None
    slots = list(slots or default_slots(n_photos))
    cover_style = next((s.get("style") for s in slots if s.get("role") == "cover"), DEFAULT_AI_STYLE)
    photo_styles = [s.get("style") for s in slots if s.get("role") == "photo"][:n_photos]
    while len(photo_styles) < n_photos:
        photo_styles.append(STYLIZED_AI_STYLES[len(photo_styles) % len(STYLIZED_AI_STYLES)])
    sum_text = " / ".join(str(s) for s in (summary or [])[:3])
    h2_text = "\n".join(f"- {h}" for h in h2s[:10])
    style_lines = [f"- 대표(cover): style={cover_style} ({style_label(cover_style)}) — "
                   f"{AI_STYLES.get(cover_style, AI_STYLES[DEFAULT_AI_STYLE])['guide']}"]
    for i, st in enumerate(photo_styles, 1):
        style_lines.append(f"- 본문{ i }(photos[{i - 1}]): style={st} ({style_label(st)}) — "
                           f"{AI_STYLES.get(st, AI_STYLES[DEFAULT_AI_STYLE])['guide']}")
    slot_text = "\n".join(style_lines)
    avoid_text = ""
    if avoid_scenes:
        avoid_text = ("최근 발행 글에서 이미 쓴 장면(소재·구도를 겹치지 않게 피할 것):\n"
                      + "\n".join(f"- {s[:140]}" for s in avoid_scenes[:3]) + "\n\n")
    prompt = (
        "너는 한국 생활정보 블로그 '생활콕'의 이미지 기획자다. 아래 글에 넣을 이미지의 "
        "영문 프롬프트와 무료 스톡 검색어를 기획하라.\n"
        f"분야: {section_label}\n글 제목: {title}\n글 설명: {description}\n핵심 요약: {sum_text}\n"
        f"본문 소제목:\n{h2_text}\n\n"
        f"슬롯별 배정 화풍(반드시 지킬 것):\n{slot_text}\n\n"
        + avoid_text +
        "규칙:\n"
        "1) prompt는 반드시 영어. 각 슬롯의 화풍(실사 사진·수채화·플랫 일러스트·3D 아이소메트릭·스튜디오 오브젝트)에 맞는 "
        "장면 설명만 쓰고, 화풍 이름은 넣지 않아도 된다. "
        "대표(cover)·본문1·본문2는 소재(사물)와 장소·구도가 서로 완전히 달라야 하고, 같은 소품이 두 슬롯 이상에 나오면 안 된다.\n"
        "2) 이미지 안에 글자·숫자·간판·화면·책·신문·로고가 나오지 않는 장면만 고른다. "
        "글자 없는 사물(빈 종이 영수증·서류철·계산기·집 열쇠·농산물 바구니·화분·처마·산·해돋이 등) 중심.\n"
        "3) 한국 생활 정서가 은은하게 느껴지는 소재를 자연스럽게. 실제 기업 로고·브랜드·실제 인물 얼굴 금지.\n"
        "3-1) 가장 중요 — 각 슬롯은 '글 제목'의 핵심 주제나 핵심 명사를 먼저 뽑아, 그 주제에 실제로 나오는 구체적 사물·장소로 장면을 만들어라. "
        "예: 연말정산 → 영수증 더미·세금 서류철·계산기·체크리스트·노트북, 고향사랑기부제·답례품 → 지역 농산물 바구니·시골 마을 풍경·특산품 선물 상자, "
        "한파·폭설 → 눈 내리는 겨울 거리·실외 온도계·눈 쌓인 골목·수도관 보온재, 최저임금 → 공장 조립 라인·출근 기록계·급여 계산서. "
        "글과 무관한 상투적 소품(이전 글에서 반복되던 소품)을 습관처럼 넣지 말 것 — 제목 주제가 그 소품일 때만 쓴다. "
        "막연한 거실·소파·풍경만 있는 장면은 탈락한다.\n"
        "4) 각 프롬프트 끝에 'no text, no letters, no words, no numbers, no signage, no logos, no watermarks' 포함.\n"
        "5) alt는 한국어 15~45자(이미지 내용 설명), caption은 한국어 40자 이내 문장(마침표).\n"
        "6) stock_query는 무료 스톡 사진(CC0/PD) 검색에 쓸 영어 키워드 2~4개. 제목 주제의 구체 사물 위주로 슬롯마다 다르게 "
        "(예: 연말정산 → 'paper receipts desk', 고향사랑기부 → 'local farm produce basket', 한파 → 'snowy winter street').\n"
        "반드시 JSON만:\n"
        '{"cover": {"prompt": "...", "alt": "...", "caption": "...", "stock_query": "..."}, '
        '"photos": [{"prompt": "...", "alt": "...", "caption": "...", "stock_query": "..."}]}'
    )
    payload = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
               "generationConfig": {"temperature": 0.5, "maxOutputTokens": 1400, "responseMimeType": "application/json"}}
    for model in tuple(m for m in _env("GEMINI_PLAN_MODELS").split(",") if m) or DEFAULT_PLAN_MODELS:
        for attempt in range(2):
            try:
                data = _gemini_call(model, payload, timeout=timeout)
                obj = _parse_json_loose(_gemini_text(data))
                if not obj or not isinstance(obj.get("cover"), dict):
                    break
                cover = _norm_plan_item(obj["cover"], title, "대표 이미지", style=cover_style)
                photos = [_norm_plan_item(p, title, f"본문 사진 {i}", style=photo_styles[i - 1])
                          for i, p in enumerate((obj.get("photos") or [])[:n_photos], 1)
                          if isinstance(p, dict)]
                if cover and photos:
                    return {"cover": cover, "photos": photos, "model": model, "planned_at": _now_kst(),
                            "slots": slots}
                break
            except urllib.error.HTTPError as e:
                if e.code in (500, 502, 503) and attempt == 0:
                    time.sleep(2)
                    continue
                break
            except Exception:  # noqa: BLE001
                break
    return None


def _norm_plan_item(item: dict, title: str, fallback_alt: str, style: str | None = None) -> dict | None:
    p = " ".join(str(item.get("prompt") or "").split())
    if len(p) < 20:
        return None
    low = p.lower()
    if "no text" not in low:
        p = p.rstrip(".") + ", no text, no letters, no words, no numbers, no signage, no logos, no watermarks"
    alt = _clean_korean(item.get("alt"), f"{title} {fallback_alt}", 70)
    caption = _clean_korean(item.get("caption"), "", 70)
    out = {"prompt": p, "alt": alt, "caption": caption,
           "stock_query": _clean_stock_query(item.get("stock_query") or "")}
    if style:
        out["style"] = style
    return out


def revise_prompt(prompt: str, title: str, description: str, alt: str, reason: str, *,
                  style: str | None = None, timeout: int = 70) -> str | None:
    """비전 검수에서 부적합 판정을 받은 뒤, 사유를 반영해 영문 프롬프트를 다시 쓴다."""
    key = _env("GEMINI_API_KEY")
    if not key or not reason:
        return None
    st = style if style in AI_STYLES else DEFAULT_AI_STYLE
    keep_style = (f"(4) 화풍은 반드시 '{AI_STYLES[st]['label']}' 그대로 유지하라 — "
                  f"{AI_STYLES[st]['suffix']}. ")
    ask = (
        "너는 한국 생활정보 블로그 '생활콕'의 이미지 기획자다. 아래 AI 생성 이미지가 글 주제와 어울리지 않는다는 "
        "검수 의견을 받았다. 그 사유를 정면으로 해결하는 새 장면을 완전히 다르게 기획하라.\n"
        f"글 제목: {title}\n글 설명: {description}\n이미지 용도: {alt}\n"
        f"이전 프롬프트: {prompt[:500]}\n검수 의견: {reason[:300]}\n\n"
        "조건: (1) 프롬프트는 반드시 영어. (2) 글 제목의 핵심 주제를 직접적·구체적으로 드러내는 사물·장면을 골라라 "
        "(막연한 실내 풍경·소파·풍경화는 부족하다). (3) 글자·숫자·간판·화면·책·신문·로고·워터마크가 나오지 않게. "
        + keep_style +
        "(5) 'no text, no letters, no words, no numbers, no signage, no logos, no watermarks' 포함.\n"
        '반드시 JSON만: {"prompt": "..."}'
    )
    payload = {"contents": [{"role": "user", "parts": [{"text": ask}]}],
               "generationConfig": {"temperature": 0.6, "maxOutputTokens": 400, "responseMimeType": "application/json"}}
    for model in tuple(m for m in _env("GEMINI_PLAN_MODELS").split(",") if m) or DEFAULT_PLAN_MODELS:
        try:
            obj = _parse_json_loose(_gemini_text(_gemini_call(model, payload, timeout=timeout)))
        except Exception:  # noqa: BLE001
            continue
        item = _norm_plan_item(obj or {}, title, alt, style=st)
        if item:
            return item["prompt"]
    return None


def final_prompt(base_prompt: str, attempt: int, style: str | None = None, variant: int = 0) -> str:
    """기본 프롬프트 + 화풍별 스타일 문구(구도 변형 포함) + 금지 문구 + 재시도 보정."""
    p = (base_prompt or "").strip()
    suffix = RETRY_SUFFIXES[min(attempt, len(RETRY_SUFFIXES) - 1)]
    st = style_suffix(style, variant)
    if attempt == 0:
        return f"{p}, {st}, {NO_TEXT_SUFFIX}"
    return f"{p}{suffix}, {st}, {NO_TEXT_SUFFIX}"
