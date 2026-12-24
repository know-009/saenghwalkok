#!/usr/bin/env python3
"""공공데이터포털 보조금24(행안부 공공서비스) 수집기.

환경변수: DATA_GO_KR_API_KEY (필수)
엔드포인트: https://api.odcloud.kr/api/gov24/v3/serviceList
- 신규 승인 직후에는 전파 대기로 인증 오류가 날 수 있으므로 상태를 정확히 기록하고
  폴백(무키 정책브리핑/복지부 RSS는 별도 수집기)으로 이어 가게 한다.
"""
from __future__ import annotations

import urllib.parse

from .common import clip, fetch, get_env_key, parse_json

URL = "https://api.odcloud.kr/api/gov24/v3/serviceList"

FIELDS = [
    "서비스명", "서비스목적요약", "지원대상", "선정기준", "지원내용", "지원유형",
    "신청방법", "신청기한", "접수기관", "전화문의", "조회수", "상세조회URL",
    "소관기관명", "지원구분", "서비스ID", "등록일시", "수정일시",
]


def _pick(item: dict) -> dict:
    return {
        "id": str(item.get("서비스ID") or ""),
        "name": clip(item.get("서비스명"), 90),
        "summary": clip(item.get("서비스목적요약"), 180),
        "target": clip(item.get("지원대상"), 140),
        "criteria": clip(item.get("선정기준"), 140),
        "benefit": clip(item.get("지원내용"), 200),
        "type": clip(item.get("지원유형"), 40),
        "apply_method": clip(item.get("신청방법"), 140),
        "deadline": clip(item.get("신청기한"), 90),
        "org": clip(item.get("소관기관명") or item.get("접수기관"), 60),
        "dept": clip(item.get("부서명"), 60),
        "user_type": clip(item.get("사용자구분"), 30),
        "phone": clip(item.get("전화문의"), 40),
        "views": item.get("조회수"),
        "url": str(item.get("상세조회URL") or ""),
        "updated": str(item.get("수정일시") or item.get("등록일시") or ""),
    }


LIFE_KEYWORDS = [
    "청년", "주거", "월세", "전세", "에너지", "난방", "전기", "가스", "의료", "건강",
    "출산", "육아", "아동", "노인", "장애", "소상공인", "창업", "일자리", "취업", "교육",
    "장학", "국민연금", "건강보험", "세금", "감면", "환급", "통신", "교통", "농어", "수산",
    "복지", "지원금", "수당", "바우처", "대출", "보조",
]


def _req_page(key: str, page: int, per_page: int) -> tuple[dict, dict | None, str]:
    """인증키 인코딩 차이를 흡수해 한 페이지를 요청한다."""
    encoded = urllib.parse.quote(key, safe="")
    attempts = [("encoded", f"{URL}?page={page}&perPage={per_page}&serviceKey={encoded}")]
    if encoded != key:
        attempts.append(("raw", f"{URL}?page={page}&perPage={per_page}&serviceKey={key}"))
    res = None
    for label, url in attempts:
        res = fetch(url, timeout=25)
        data = parse_json(res) if res.get("ok") else None
        if res.get("ok") and data is not None:
            return res, data, label
        if res.get("status") not in (401, 403):
            break
    return res or {}, None, ""


def _is_local(org: str) -> bool:
    import re
    o = (org or "").strip()
    if not o:
        return False
    if re.search(r"(특별시|광역시|특별자치|시청|군청|구청|교육청|교육지원청|주민센터)", o):
        return True
    return bool(re.search(r"(시|군|구|도)$", o))


def collect(page: int = 1, per_page: int = 100, pages: int = 120) -> dict:
    key = get_env_key("DATA_GO_KR_API_KEY")
    out = {
        "source": "gov24_serviceList", "status": "error", "http": None,
        "count": 0, "total_count": 0, "items": [], "error": "",
        "endpoint": "data.go.kr 15113968 (행안부 대한민국 공공서비스)",
        "pages_fetched": 0,
    }
    if not key:
        out["error"] = "DATA_GO_KR_API_KEY missing"
        return out

    all_items: list[dict] = []
    total_count = 0
    for p in range(page, page + max(1, pages)):
        res, data, label = _req_page(key, p, per_page)
        out["http"] = res.get("status")
        if data is None:
            if p == page:
                out["error"] = res.get("error") or "응답 파싱 실패"
                if res.get("text"):
                    out["error_detail"] = clip(res.get("text"), 200)
                return out
            break  # 이후 페이지는 중단하고 확보분 유지
        if isinstance(data, dict) and "code" in data and "data" not in data:
            if p == page:
                out["error"] = f"code={data.get('code')} msg={clip(data.get('msg') or data.get('message'), 160)}"
                out["error_detail"] = clip(res.get("text"), 200)
                return out
            break
        out["attempt"] = label
        raw_items = data.get("data") if isinstance(data, dict) else data
        if not isinstance(raw_items, list) or not raw_items:
            break
        if isinstance(data, dict):
            total_count = int(data.get("totalCount") or total_count)
        all_items.extend(_pick(x) for x in raw_items if isinstance(x, dict))
        out["pages_fetched"] += 1
        if total_count and len(all_items) >= total_count:
            break

    if not all_items:
        out["error"] = "수집된 항목 0건"
        return out

    matched = [x for x in all_items if any(kw in (x["name"] + " " + x["summary"] + " " + x["type"]) for kw in LIFE_KEYWORDS)]
    national = [x for x in all_items if not _is_local(x.get("org", ""))]
    national_matched = [x for x in matched if not _is_local(x.get("org", ""))]
    out["total_count"] = total_count or len(all_items)
    out["fetched_count"] = len(all_items)
    out["matched_count"] = len(matched)
    out["national_count"] = len(national)
    out["national_matched_count"] = len(national_matched)
    out["count"] = len(national_matched)
    # 중앙부처·공공기관 혜택 중 생활 밀착 키워드가 많은 항목을 앞에 둔다.
    priority = ["청년", "월세", "전세", "주거", "에너지", "난방", "전기요금", "출산", "육아",
                "건강보험", "국민연금", "장려금", "소상공인", "통신", "교통", "환급", "감면",
                "장학", "교육급여", "생계급여", "의료급여", "바우처", "일자리", "취업", "창업"]

    def _score(x: dict) -> int:
        text = x["name"] + " " + x["summary"] + " " + x["target"]
        return sum(2 for kw in priority if kw in text)

    rest = [x for x in matched if _is_local(x.get("org", ""))]
    national_sorted = sorted(national_matched, key=_score, reverse=True)
    local_sorted = sorted(rest, key=_score, reverse=True)
    out["items"] = (national_sorted[:60] + local_sorted[:20])[:80]
    out["status"] = "ok" if out["items"] else "empty"
    deadlines = [x["deadline"] for x in all_items if x["deadline"]]
    out["deadline_stats"] = {
        "total": len(all_items),
        "with_deadline_text": len(deadlines),
        "always": sum(1 for d in deadlines if "상시" in d),
        "until_budget": sum(1 for d in deadlines if "예산" in d or "소진" in d),
    }
    return out


if __name__ == "__main__":
    import json
    print(json.dumps(collect(per_page=10), ensure_ascii=False, indent=1)[:2500])
