#!/usr/bin/env python3
"""생활콕 발행 전 팩트체크·품질 검증 스크립트.

- data/yearly_constants.json(연도별 공식 상수)과 글 본문을 대조한다.
- 확정 상수의 이전 연도 값(예: 2026년 최저임금 10,320원)이 해당 연도 글에 들어가면 차단.
- '확인 필요'(unconfirmed) 상수 주변에 구체적 숫자를 지어내면 차단.
- 확정 상수와 다른 숫자를 쓰면 차단.
- 출처·확인일·재검토일, 필수 구조(제목·표/목록), AI 상투 문구를 점검한다.
- 우회 플래그는 없다(Muse seq 487 조건: 필수 유지).

사용법:
    python3 scripts/validate_post.py                 # content/ 아래 모든 글 검증
    python3 scripts/validate_post.py path/to/post.md  # 특정 글 검증
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from markdown_lite import parse_front_matter  # noqa: E402

CONSTANTS_PATH = ROOT / "data" / "yearly_constants.json"
CONTENT_DIR = ROOT / "content"
SECTIONS = ("calendar", "subsidy", "trend", "schedule", "fortune", "tools")
# 운세·꿈해몽은 계산 데이터(로컬 계산)로 검증하므로 공식 출처 URL 요구에서 제외한다.
SOURCE_EXEMPT_SECTIONS = {"fortune"}

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
NUM_UNIT_RE = re.compile(r"(?<![\d,])(\d[\d,]*(?:\.\d+)?)\s*(만\s*원|원|%|퍼센트)")
YEAR_RE = re.compile(r"(20\d{2})\s*년")

AI_CLICHE_PHRASES = [
    "결론적으로", "요약하자면", "살펴보겠습니다", "알아보도록 하겠습니다",
    "참고하시기 바랍니다", "도움이 되었기를 바랍니다", "현대 사회에서", "빠질 수 없는",
    "다양한 측면에서", "중요한 역할을 합니다", "가장 먼저", "마지막으로", "이처럼",
    "따라서", "물론", "뿐만 아니라", "눈길을 끈다", "소개합니다", "제공합니다", "기대됩니다",
]


def load_constants(path: Path | str | None = None) -> list[dict]:
    p = Path(path) if path else CONSTANTS_PATH
    with open(p, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError("yearly_constants.json은 항목 배열이어야 합니다.")
    return data


def _to_number(s: str) -> float:
    unit_free = s.replace(",", "").strip()
    try:
        return float(unit_free)
    except ValueError:
        return float("nan")


def _number_variants(value) -> list[str]:
    """10320 -> ['10320', '10,320']; 9.0 -> ['9', '9.0']; 10700.5 -> ['10700.5', '10,700.5']"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return []
    variants: set[str] = set()
    f = float(value)
    if f.is_integer():
        iv = int(f)
        variants.add(str(iv))
        variants.add(f"{iv:,}")
    else:
        variants.add(f"{f:g}")
        variants.add(f"{f:,.2f}".rstrip("0").rstrip("."))
    expanded = set()
    for v in variants:
        expanded.add(v)
        expanded.add(v.replace(",", ""))
    return sorted(expanded, key=len, reverse=True)


def _unit_regex(unit: str) -> str:
    return r"(?:만\s*원|원)" if unit == "원" else r"(?:%|퍼센트)"


def _target_year(front: dict, body: str) -> int | None:
    y = front.get("year")
    if y and str(y).isdigit():
        return int(str(y))
    m = YEAR_RE.search(front.get("title", "") + "\n" + body)
    return int(m.group(1)) if m else None


def validate_text(front: dict, body: str, constants: list[dict], *, section: str = "", name: str = "") -> list[str]:
    errors: list[str] = []
    title = front.get("title", "").strip()
    desc = front.get("description", "").strip()

    # --- 1. 필수 메타데이터 -------------------------------------------------
    for key in ("title", "description", "date", "updated"):
        if not front.get(key, "").strip():
            errors.append(f"필수 front matter 누락: {key}")
    if not (8 <= len(title) <= 80):
        errors.append(f"제목 길이({len(title)}자)는 8~80자여야 합니다.")
    if not (30 <= len(desc) <= 160):
        errors.append(f"설명 길이({len(desc)}자)는 30~160자여야 합니다.")
    for key in ("date", "updated", "retrieved_at", "review_date"):
        v = front.get(key, "").strip()
        if v and not DATE_RE.match(v):
            errors.append(f"{key}는 YYYY-MM-DD 형식이어야 합니다: {v}")
    if DATE_RE.match(front.get("date", "")) and DATE_RE.match(front.get("updated", "")):
        if front["updated"] < front["date"]:
            errors.append("updated가 date보다 앞섭니다.")
    if DATE_RE.match(front.get("updated", "")) and DATE_RE.match(front.get("review_date", "")):
        if front["review_date"] < front["updated"]:
            errors.append("review_date가 updated보다 앞섭니다.")
    if front.get("draft", "").lower() == "true":
        errors.append("draft: true 글은 발행할 수 없습니다.")

    if section not in SOURCE_EXEMPT_SECTIONS:
        if not front.get("source_org", "").strip():
            errors.append("source_org(공식 발표 기관)가 필요합니다.")
        src = front.get("source_url", "").strip()
        if not src:
            errors.append("source_url(공식 출처 URL)이 필요합니다.")
        elif not src.startswith("https://"):
            errors.append(f"source_url은 https://로 시작해야 합니다: {src}")
        if not front.get("retrieved_at", "").strip():
            errors.append("retrieved_at(공식 자료 확인일)이 필요합니다.")

    # --- 2. 글 구조 품질 게이트 ---------------------------------------------
    if not re.search(r"^##\s+\S", body, re.M):
        errors.append("본문에 '## ' 소제목이 하나 이상 필요합니다.")
    has_table = bool(re.search(r"^\|.+\|\s*$", body, re.M))
    has_list = bool(re.search(r"^\s*(?:-\s+|\d+\.\s+)", body, re.M))
    if not (has_table or has_list):
        errors.append("본문에 표(|) 또는 목록(- / 1.) 같은 구조화 데이터가 필요합니다.")

    # --- 3. AI 상투 문구 ----------------------------------------------------
    searchable = title + "\n" + desc + "\n" + body
    for phrase in AI_CLICHE_PHRASES:
        if phrase in searchable:
            errors.append(f"AI 상투 문구 감지: '{phrase}'")

    # --- 4. yearly_constants 대조 ------------------------------------------
    year = _target_year(front, body)
    if year is not None:
        for c in constants:
            if c.get("year") != year:
                continue
            confirmed = c.get("confirmed")
            keywords = c.get("keywords") or []
            value = c.get("value")
            unit = c.get("unit", "")

            # 4-1. 이전 연도 값 차단 (예: 2027년 글에 2026년 최저임금 10,320원)
            prev = c.get("previous")
            if confirmed == "confirmed" and prev and isinstance(prev, dict):
                pv = prev.get("value")
                pu = prev.get("unit", unit)
                for variant in _number_variants(pv):
                    pat = re.compile(r"(?<![\d,])" + re.escape(variant) + r"\s*" + _unit_regex(pu))
                    if pat.search(body):
                        errors.append(
                            f"이전 연도 값 감지: {c['key']}의 {prev.get('year')}년 값 "
                            f"'{variant}{pu}'이(가) {year}년 글 본문에 있습니다."
                        )
                        break

            for kw in keywords:
                for line in body.split("\n"):
                    if kw not in line:
                        continue
                    matches = NUM_UNIT_RE.findall(line)
                    if not matches:
                        continue
                    if confirmed == "unconfirmed":
                        if "확인 필요" not in line:
                            errors.append(
                                f"미확정 상수 '{kw}'({c['key']}) 주변에 숫자가 있습니다: "
                                f"“{line.strip()[:80]}” — '확인 필요'로 표기하거나 숫자를 빼세요."
                            )
                    elif isinstance(value, (int, float)) and not isinstance(value, bool):
                        allowed = {float(value)}
                        for rv in c.get("related_values") or []:
                            if isinstance(rv, (int, float)):
                                allowed.add(float(rv))
                        for raw_num, matched_unit in matches:
                            n = _to_number(raw_num)
                            # 단위가 다르면(예: 원 상수에 '%') 검사하지 않는다.
                            if matched_unit in ("%", "퍼센트") and unit == "원":
                                continue
                            if matched_unit != "%" and matched_unit != "퍼센트" and unit == "%":
                                continue
                            if n not in allowed:
                                errors.append(
                                    f"확정 상수 '{kw}'({c['key']})와 다른 숫자 '{raw_num}{matched_unit}' 감지: "
                                    f"공식 값은 {value:,}{unit if unit != '%' else '%'}입니다. “{line.strip()[:80]}”"
                                )
                                break
    return errors


def validate_file(path: Path | str, constants: list[dict] | None = None) -> list[str]:
    p = Path(path)
    constants = constants if constants is not None else load_constants()
    text = p.read_text(encoding="utf-8")
    front, body = parse_front_matter(text)
    section = p.parent.name if p.parent.name in SECTIONS else ""
    return validate_text(front, body, constants, section=section, name=p.name)


def iter_post_files(content_dir: Path | str = CONTENT_DIR) -> list[Path]:
    base = Path(content_dir)
    files: list[Path] = []
    for sec in SECTIONS:
        d = base / sec
        if d.is_dir():
            files.extend(sorted(p for p in d.glob("*.md") if not p.name.startswith("_")))
    return files


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    constants = load_constants()
    files = [Path(a) for a in argv] if argv else iter_post_files()
    if not files:
        print("[validate_post] 검증할 글이 없습니다.")
        return 0
    failed = 0
    for f in files:
        errs = validate_file(f, constants)
        if errs:
            failed += 1
            print(f"[FAIL] {f}")
            for e in errs:
                print(f"  - {e}")
        else:
            print(f"[OK]   {f}")
    print(f"[validate_post] {len(files) - failed}/{len(files)} 통과")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
