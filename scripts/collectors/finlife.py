#!/usr/bin/env python3
"""금융감독원 금융상품한눈에(FINLIFE) 수집기 — 정기예금·적금 금리 상위 목록.

환경변수: FINLIFE_API_KEY (필수, 값은 출력·저장하지 않음)
엔드포인트:
  https://finlife.fss.or.kr/finlifeapi/depositProductsSearch.json?auth=..&topFinGrpNo=020000
  https://finlife.fss.or.kr/finlifeapi/savingProductsSearch.json?auth=..&topFinGrpNo=020000
"""
from __future__ import annotations

from .common import clip, fetch, get_env_key, parse_json

BASE = "https://finlife.fss.or.kr/finlifeapi"
TOP_GRP = "020000"  # 은행권


def _num(v):
    try:
        f = float(str(v).strip())
        return f
    except Exception:
        return None


def _collect(kind: str, key: str, max_pages: int = 1) -> dict:
    endpoint = "depositProductsSearch.json" if kind == "deposit" else "savingProductsSearch.json"
    url = f"{BASE}/{endpoint}"
    out = {"source": f"finlife_{kind}", "status": "error", "http": None, "count": 0, "items": [], "error": ""}
    bases: dict[tuple, dict] = {}
    options: list[dict] = []
    last = None
    total_count = 0
    max_page = 1
    for page in range(1, max_pages + 1):
        res = fetch(url, params={"auth": key, "topFinGrpNo": TOP_GRP, "pageNo": page}, timeout=20)
        last = res
        out["http"] = res.get("status")
        data = parse_json(res) if res.get("ok") else None
        if not data:
            out["error"] = res.get("error") or "응답 파싱 실패"
            # 인증 실패 등 응답 본문에 사유가 있으면 남긴다(키는 sanitize 완료).
            if res.get("text"):
                out["error_detail"] = clip(res.get("text"), 160)
            return out
        result = data.get("result") or {}
        err_cd = str(result.get("err_cd") or "")
        if err_cd not in ("", "000"):
            out["error"] = f"err_cd={err_cd} {clip(result.get('err_msg'), 120)}"
            return out
        try:
            total_count = int(str(result.get("total_count") or 0))
            max_page = int(str(result.get("max_page_no") or 1))
        except Exception:
            pass
        for b in result.get("baseList") or []:
            k = (b.get("fin_co_no"), b.get("fin_prdt_cd"))
            bases[k] = b
        for o in result.get("optionList") or []:
            options.append(o)
        if page >= max_page:
            break

    products = []
    for o in options:
        k = (o.get("fin_co_no"), o.get("fin_prdt_cd"))
        b = bases.get(k) or {}
        r2 = _num(o.get("intr_rate2"))
        r1 = _num(o.get("intr_rate"))
        if r2 is None and r1 is None:
            continue
        products.append({
            "bank": clip(b.get("kor_co_nm"), 40),
            "product": clip(b.get("fin_prdt_nm"), 80),
            "term_months": str(o.get("save_trm") or "").strip(),
            "base_rate": r1 if r1 is not None else 0.0,
            "max_rate": r2 if r2 is not None else (r1 or 0.0),
            "rate_type": clip(o.get("intr_rate_type_nm"), 20),
            "reserve_type": clip(o.get("rsrv_type_nm"), 20),
            "join_way": clip(b.get("join_way"), 60),
            "special_condition": clip(b.get("spcl_cnd"), 120),
        })
    products.sort(key=lambda x: (x["max_rate"], x["base_rate"]), reverse=True)
    out.update({
        "status": "ok" if products else "empty",
        "count": len(products),
        "total_count": total_count,
        "max_page": max_page,
        "items": products[:15],
    })
    return out


def browser_fallback() -> dict | None:
    """빌드 호스트에서 FSS 도메인 연결이 차단될 때 브라우저 경로로 받아 둔 결과(있다면)."""
    import json
    from pathlib import Path
    d = Path(__file__).resolve().parents[2] / "data" / "collected"
    files = sorted(d.glob("finlife_browser_*.json")) if d.is_dir() else []
    if not files:
        return None
    try:
        return json.loads(files[-1].read_text(encoding="utf-8"))
    except Exception:
        return None


def collect() -> dict:
    key = get_env_key("FINLIFE_API_KEY")
    if not key:
        return {
            "status": "error",
            "error": "FINLIFE_API_KEY missing",
            "deposit": {"status": "error", "error": "FINLIFE_API_KEY missing", "items": []},
            "saving": {"status": "error", "error": "FINLIFE_API_KEY missing", "items": []},
        }
    dep = _collect("deposit", key)
    sav = _collect("saving", key)
    if dep.get("status") == "ok" or sav.get("status") == "ok":
        return {
            "status": "ok",
            "route": "direct",
            "deposit": dep,
            "saving": sav,
            "note": "금리·우대조건은 수시로 변경되므로 가입 전 금융회사 공시 확인 필요",
        }
    fb = browser_fallback()
    if fb and (fb.get("deposit") or {}).get("items"):
        return {
            "status": "ok_fallback",
            "route": "browser_helper_fallback",
            "direct_error": dep.get("error") or sav.get("error") or "direct request failed",
            "collected_at": fb.get("collected_at"),
            "deposit": {"status": "ok", "count": fb["deposit"].get("total_count", 0), "total_count": fb["deposit"].get("total_count", 0), "items": fb["deposit"].get("items", [])},
            "saving": {"status": "ok", "count": fb["saving"].get("total_count", 0), "total_count": fb["saving"].get("total_count", 0), "items": fb["saving"].get("items", [])},
            "note": "직접 연결 차단으로 브라우저 도우미 경로 결과 사용. 금리·우대조건은 수시 변경",
        }
    return {
        "status": "error",
        "route": "direct",
        "error": dep.get("error") or sav.get("error") or "finlife 요청 실패",
        "deposit": dep,
        "saving": sav,
    }


if __name__ == "__main__":
    import json
    print(json.dumps(collect(), ensure_ascii=False, indent=1)[:2000])
