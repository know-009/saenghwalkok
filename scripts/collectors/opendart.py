#!/usr/bin/env python3
"""OpenDART(금융감독원 전자공시) 최근 주요 공시·공모 관련 수집기.

환경변수: DART_API_KEY (필수)
엔드포인트: https://opendart.fss.or.kr/api/list.json
- 최근 7일 주요 공시(주요사항보고 B·발행공시 C)와 공모 관련(증권신고서 등) 항목을 기록한다.
"""
from __future__ import annotations

from datetime import timedelta

from .common import clip, fetch, get_env_key, now_kst, parse_json

URL = "https://opendart.fss.or.kr/api/list.json"
IPO_HINTS = ("증권신고서", "공모", "수요예측", "의무보유", "상장")


def _fetch_list(key: str, *, bgn: str, end: str, pblntf_ty: str = "", page_count: int = 100) -> dict:
    params = {
        "crtfc_key": key,
        "bgn_de": bgn,
        "end_de": end,
        "page_no": 1,
        "page_count": page_count,
    }
    if pblntf_ty:
        params["pblntf_ty"] = pblntf_ty
    res = fetch(URL, params=params, timeout=25)
    out = {"ok": False, "status": res.get("status"), "error": "", "items": [], "total_count": 0}
    data = parse_json(res) if res.get("ok") else None
    if data is None:
        out["error"] = res.get("error") or "응답 파싱 실패"
        if res.get("text"):
            out["error_detail"] = clip(res.get("text"), 200)
        return out
    st = str(data.get("status") or "")
    if st != "000":
        out["error"] = f"status={st} {clip(data.get('message'), 160)}"
        return out
    out["total_count"] = int(data.get("total_count") or 0)
    out["total_page"] = int(data.get("total_page") or 1)
    out["ok"] = True
    out["items"] = [{
        "corp_name": clip(x.get("corp_name"), 60),
        "stock_code": str(x.get("stock_code") or "").strip(),
        "corp_cls": str(x.get("corp_cls") or "").strip(),
        "report_nm": clip(x.get("report_nm"), 120),
        "rcept_no": str(x.get("rcept_no") or "").strip(),
        "rcept_dt": str(x.get("rcept_dt") or "").strip(),
        "flr_nm": clip(x.get("flr_nm"), 60),
    } for x in (data.get("list") or [])]
    return out


def collect(days: int = 7) -> dict:
    key = get_env_key("DART_API_KEY")
    today = now_kst().date()
    bgn = (today - timedelta(days=days)).strftime("%Y%m%d")
    end = today.strftime("%Y%m%d")
    out = {
        "source": "opendart_list", "status": "error", "bgn_de": bgn, "end_de": end,
        "http": None, "error": "",
        "major": {"total_count": 0, "items": []},
        "offering": {"total_count": 0, "items": []},
    }
    if not key:
        out["error"] = "DART_API_KEY missing"
        return out

    major = _fetch_list(key, bgn=bgn, end=end, pblntf_ty="B", page_count=100)
    out["http"] = major.get("status")
    if not major.get("ok"):
        out["error"] = major.get("error", "DART 조회 실패")
        if major.get("error_detail"):
            out["error_detail"] = major["error_detail"]
        return out
    out["major"] = {"total_count": major["total_count"], "items": major["items"][:20]}

    offering = _fetch_list(key, bgn=bgn, end=end, pblntf_ty="C", page_count=100)
    items_c = offering.get("items") or []
    ipo = [x for x in items_c if any(h in x["report_nm"] for h in IPO_HINTS)]
    out["offering"] = {
        "total_count": offering.get("total_count", 0),
        "items": (ipo[:20] if ipo else items_c[:20]),
        "matched_ipo_count": len(ipo),
    }
    out["status"] = "ok"
    return out


if __name__ == "__main__":
    import json
    print(json.dumps(collect(), ensure_ascii=False, indent=1)[:2500])
