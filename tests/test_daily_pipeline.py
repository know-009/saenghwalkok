# -*- coding: utf-8 -*-
"""3단계 일일 자동 발행 파이프라인 테스트(오프라인).

- 섹터별 plan 후보 생성·필수 필드·공식 출처
- 중복/기발행 슬러그·주제 지문 필터(멱등)
- 하루 2~3편 섹터 균형 선택
- 생성 실패·검증 실패 초안 제외 및 흔적 되돌리기, 0편 안전 종료
- GitHub Actions 워크플로우·배포 스크립트 계약
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
if str(SCRIPTS / "writers") not in sys.path:
    sys.path.insert(0, str(SCRIPTS / "writers"))

import daily_pipeline  # noqa: E402
import sectors  # noqa: E402

TODAY = "2026-12-25"


def _rss_items(prefix: str, n: int = 4, date: str = TODAY) -> list[dict]:
    return [
        {"title": f"테스트 {prefix} 공식 소식 {i + 1}",
         "link": f"https://example.go.kr/{prefix}/{i + 1}",
         "date": date, "dept": "테스트부", "summary": f"{prefix} 공식 요약 {i + 1}입니다."}
        for i in range(n)
    ]


def extended_sources() -> dict:
    """2026-12-25 확장 공식 소스 + 검색 유입 이슈 샘플."""
    out: dict = {}
    for key in ("bok_press", "bok_monetary", "bok_econ", "bok_meeting", "mofe_press", "fsc_press",
                "fss_press", "fss_alert", "nts_press", "motie_press", "moel_notice", "moel_policy",
                "moel_lawinfo", "mss_press", "mss_biz", "mois_press", "bizinfo_biz", "kstartup_biz",
                "kca_press", "consumer24_compare", "consumer24_general", "consumer24_food",
                "mfds_press", "ftc_press", "molit_press", "kostat_press", "nps_press", "nhis_press",
                "ulsan_press"):
        out[key] = {"status": "ok", "count": 2, "items": _rss_items(key, 2)}
    out["nts_press"]["items"][0]["title"] = "2026년 연말정산 세액공제 달라지는 점"
    out["gnews_topics"] = {
        "status": "ok", "count": 2, "items": [
            {"topic": "business", "title": "테스트 연말정산 환급 확대 발표", "keywords": ["연말정산", "환급"],
             "link": "https://news.google.com/rss/articles/g1", "date": TODAY, "media": "테스트일보"},
            {"topic": "health", "title": "테스트 건강보험료 사칭 메일 주의", "keywords": ["건강보험료"],
             "link": "https://news.google.com/rss/articles/g2", "date": TODAY, "media": "테스트뉴스"},
        ],
    }
    main_arts = [
        {"title": f"2026년 연말정산 달라지는 세법 {i + 1}", "media": f"테스트일보{i + 1}",
         "date": TODAY, "link": f"https://news.google.com/rss/articles/a{i + 1}"}
        for i in range(4)
    ]
    second_arts = [
        {"title": f"건강보험료 납부내역 사칭 메일 주의 {i + 1}", "media": f"테스트뉴스{i + 1}",
         "date": TODAY, "link": f"https://news.google.com/rss/articles/b{i + 1}"}
        for i in range(3)
    ]
    out["issue_trends"] = {
        "status": "ok", "count": 7, "keywords": [
            {"keyword": "연말정산", "score": 8.0, "origins": ["daum", "gnews_business"],
             "articles": main_arts},
            {"keyword": "건강보험료", "score": 3.0, "origins": ["gnews_health"],
             "articles": second_arts},
        ],
    }
    return out


def sample_collected() -> dict:
    gov_items = []
    for i in range(6):
        gov_items.append({
            "id": f"S{i}", "name": f"테스트 지원금 {i + 1}",
            "summary": f"생활에 도움이 되는 테스트 지원금 {i + 1} 요약입니다.",
            "target": "청년 및 저소득 가구", "criteria": "소득 기준 확인",
            "benefit": f"최대 {10 + i}만원 지원", "type": "현금", "apply_method": "온라인신청",
            "deadline": f"20261201~202612{28 + (i % 2):02d}", "org": "보건복지부" if i % 2 else "고용노동부",
            "dept": "담당과", "user_type": "개인", "phone": "1350", "views": 10000 - i * 500,
            "url": f"https://plus.gov.kr/portal/benefit/{i}",
            "updated": "20261220",
        })
    deposit = []
    for i in range(8):
        deposit.append({
            "bank": f"테스트은행{i + 1}", "product": f"정기예금 {i + 1}",
            "term_months": "12", "base_rate": round(3.0 + i * 0.05, 2),
            "max_rate": round(3.5 + i * 0.05, 2), "rate_type": "단리", "reserve_type": "",
            "join_way": "인터넷,스마트폰", "special_condition": "신규고객 우대 0.2%p",
        })
    saving = []
    for i in range(8):
        saving.append({
            "bank": f"테스트은행{i + 1}", "product": f"적금 {i + 1}",
            "term_months": "12", "base_rate": round(2.5 + i * 0.05, 2),
            "max_rate": round(3.0 + i * 0.05, 2), "rate_type": "단리", "reserve_type": "자유적립식",
            "join_way": "스마트폰", "special_condition": "자동이체 우대",
        })
    ipo = [
        {"name": "테스트기업A", "schedule": "2027.01.05~01.06", "fixed_price": "-",
         "hope_price": "10,000~12,000", "competition": "", "sponsor": "테스트증권"},
        {"name": "테스트기업B", "schedule": "2027.01.12~01.13", "fixed_price": "-",
         "hope_price": "5,000~6,000", "competition": "", "sponsor": "테스트투자증권"},
        {"name": "테스트기업C", "schedule": "2027.01.20~01.21", "fixed_price": "-",
         "hope_price": "20,000~25,000", "competition": "", "sponsor": "테스트증권"},
    ]
    korea_policy = [
        {"title": f"테스트 정책뉴스 {i + 1}", "url": f"https://www.korea.kr/news/policyNewsView.do?newsId={i}",
         "date": "2026.12.25", "dept": "테스트부처", "summary": f"테스트 정책뉴스 {i + 1}의 요약입니다."}
        for i in range(4)
    ]
    korea_press = [
        {"title": f"테스트 보도자료 {i + 1}", "url": f"https://www.korea.kr/briefing/pressReleaseView.do?newsId={i}",
         "date": "2026.12.25", "dept": "테스트부처", "summary": "보도자료 요약입니다."}
        for i in range(2)
    ]
    mohw_press = [
        {"title": f"테스트 복지부 보도 {i + 1}", "link": f"https://www.mohw.go.kr/board.es?list_no={i}",
         "description": "복지부 보도자료 요약입니다.", "pub_date": "Thu, 25 Dec 2026 01:00:00 GMT", "author": "담당"}
        for i in range(4)
    ]
    mohw_notice = [
        {"title": f"테스트 복지부 공고 {i + 1}", "link": f"https://www.mohw.go.kr/board.es?list_no=9{i}",
         "description": "복지부 공고 요약입니다.", "pub_date": "Thu, 25 Dec 2026 01:00:00 GMT", "author": "담당"}
        for i in range(2)
    ]
    major_items = [
        {"corp_name": f"테스트기업{i}", "stock_code": f"{100000 + i}", "corp_cls": "K",
         "report_nm": "주요사항보고서(전환사채권발행결정)" if i % 2 else "주요사항보고서(유상증자결정)",
         "rcept_no": f"20261225{i:06d}", "rcept_dt": "20261225", "flr_nm": f"테스트기업{i}"}
        for i in range(6)
    ]
    return {
        "collected_at": "2026-12-25T00:10:00+09:00", "date": TODAY,
        "sources": {
            "gov24": {"status": "ok", "count": 6, "total_count": 100, "items": gov_items},
            "finlife": {"status": "ok",
                        "deposit": {"status": "ok", "count": 10, "items": deposit},
                        "saving": {"status": "ok", "count": 10, "items": saving}},
            "ipo38": {"status": "ok", "items": ipo},
            "korea_policy": {"status": "ok", "items": korea_policy},
            "korea_press": {"status": "ok", "items": korea_press},
            "mohw_press": {"status": "ok", "items": mohw_press},
            "mohw_notice": {"status": "ok", "items": mohw_notice},
            "opendart": {"status": "ok", "bgn_de": "20261215", "end_de": "20261225",
                         "major": {"total_count": 10, "items": major_items},
                         "offering": {"total_count": 5, "matched_ipo_count": 1, "items": [
                             {"corp_name": "테스트기업0", "stock_code": "100000",
                              "report_nm": "소액공모공시서류(지분증권)", "rcept_no": "202612250000009",
                              "rcept_dt": "20261225"}]}},
            **extended_sources(),
        },
    }


def test_sector_candidates_cover_buckets_and_plan_contract():
    cands = sectors.build_candidates(sample_collected(), TODAY)
    buckets = {c["bucket"] for c in cands}
    assert {"subsidy", "schedule", "trend", "fortune"} <= buckets
    slugs = [c["plan"]["slug"] for c in cands]
    assert len(slugs) == len(set(slugs))
    keys = [c["topic_key"] for c in cands]
    assert len(keys) == len(set(keys))
    for c in cands:
        plan = c["plan"]
        for k in ("slug", "section", "title", "description", "date", "updated", "year",
                  "source_org", "source_url", "retrieved_at", "review_date", "facts"):
            assert k in plan, (plan["slug"], k)
        assert 8 <= len(plan["title"]) <= 80, plan["title"]
        assert 30 <= len(plan["description"]) <= 160, plan["description"]
        assert plan["date"] == TODAY and plan["updated"] == TODAY
        assert len(plan["facts"]) >= 3
        assert plan["section"] in ("calendar", "subsidy", "trend", "schedule", "fortune", "tools")
        if plan["section"] != "fortune":
            assert plan["source_url"].startswith("https://")
            assert any(f.startswith("https://") or "https://" in f for f in plan["facts"])
    # 지원금·금리·공모주·정책·복지부·DART·운세 후보가 모두 나와야 한다
    assert any(s.startswith("subsidy-digest-") for s in slugs)
    assert any(s.startswith("deposit-rates-top-") for s in slugs)
    assert any(s.startswith("saving-rates-top-") for s in slugs)
    assert any(s.startswith("ipo-upcoming-") for s in slugs)
    assert any(s.startswith("dart-disclosures-") for s in slugs)
    assert any(s.startswith("policy-digest-") for s in slugs)
    assert any(s.startswith("mohw-briefing-") for s in slugs)
    assert any(s.startswith("daily-fortune-") for s in slugs)
    # 2026-12-25 확장: 검색 유입 이슈 + 공식 기관 확장 소스 후보
    for prefix in ("issue-brief-", "finance-brief-", "work-biz-brief-", "consumer-brief-",
                   "housing-welfare-brief-"):
        assert any(s.startswith(prefix) for s in slugs), prefix


def test_topic_fingerprint_is_stable_across_days_for_same_data():
    a = {c["plan"]["slug"].rsplit("-", 3)[0]: c["topic_key"] for c in sectors.build_candidates(sample_collected(), "2026-12-24")}
    b = {c["plan"]["slug"].rsplit("-", 3)[0]: c["topic_key"] for c in sectors.build_candidates(sample_collected(), "2026-12-25")}
    # 운세는 날짜별 시리즈라 매일 새로 발행
    assert a["daily-fortune"] != b["daily-fortune"]
    # 예·적금은 날짜가 아니라 실제 상위 상품·금리 지문이다 — 같은 금리 판도면 다른 날도 같은 키(중복 방지)
    assert a["deposit-rates-top"] == b["deposit-rates-top"]
    assert a["saving-rates-top"] == b["saving-rates-top"]
    assert a["deposit-rates-top"].startswith("deposit-rates:")
    # 같은 수집 내용이면 지원금·공모주·정책·복지부·DART 주제는 같은 지문 → 중복 발행 차단
    for prefix in ("subsidy-digest", "ipo-upcoming", "policy-digest", "mohw-briefing", "dart-disclosures",
                   "issue-brief", "finance-brief", "work-biz-brief", "consumer-brief", "housing-welfare-brief"):
        assert a[prefix] == b[prefix], prefix


def test_rate_topic_key_changes_only_when_top_products_or_rates_change():
    base = sample_collected()
    key = {c["plan"]["slug"].rsplit("-", 3)[0]: c["topic_key"]
           for c in sectors.build_candidates(base, "2026-12-25")}
    # API 응답 순서만 바뀌어도(동률 포함) 지문은 그대로
    shuffled = sample_collected()
    shuffled["sources"]["finlife"]["deposit"]["items"].reverse()
    shuffled["sources"]["finlife"]["saving"]["items"].reverse()
    key2 = {c["plan"]["slug"].rsplit("-", 3)[0]: c["topic_key"]
            for c in sectors.build_candidates(shuffled, "2026-12-26")}
    assert key2["deposit-rates-top"] == key["deposit-rates-top"]
    assert key2["saving-rates-top"] == key["saving-rates-top"]
    # 최고금리가 바뀌면 지문이 달라져 새 글로 올라온다
    changed = sample_collected()
    dep_items = changed["sources"]["finlife"]["deposit"]["items"]
    top_item = max(dep_items, key=lambda x: x["max_rate"])
    top_item["max_rate"] = round(top_item["max_rate"] + 0.3, 2)
    key3 = {c["plan"]["slug"].rsplit("-", 3)[0]: c["topic_key"]
            for c in sectors.build_candidates(changed, "2026-12-26")}
    assert key3["deposit-rates-top"] != key["deposit-rates-top"]
    assert key3["saving-rates-top"] == key["saving-rates-top"]


def test_unchanged_rates_are_duplicate_of_previously_published_article(tmp_path, monkeypatch):
    """날짜 기반 키로 이미 발행된 이전 예·적금 글과 수집 데이터 지문이 같으면 topic_duplicate."""
    from sectors import schedule

    root = tmp_path / "site"
    (root / "content" / "schedule").mkdir(parents=True)
    (root / "data" / "collected").mkdir(parents=True)
    (root / "content" / "schedule" / "deposit-rates-top-2026-12-27.md").write_text("---\ntitle: x\n---\n", encoding="utf-8")
    (root / "data" / "collected" / "2026-12-27.json").write_text(
        json.dumps(sample_collected(), ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(schedule, "ROOT", root)

    cands = schedule.build_candidates(sample_collected(), "2026-12-28")
    dep = next(c for c in cands if c["plan"]["slug"] == "deposit-rates-top-2026-12-28")
    sav = next(c for c in cands if c["plan"]["slug"] == "saving-rates-top-2026-12-28")
    assert dep.get("duplicate_of") == "deposit-rates-top-2026-12-27"
    assert sav.get("duplicate_of") is None
    keep, skipped = daily_pipeline.filter_candidates([dep, sav], daily_pipeline.default_state(), root, "2026-12-28")
    assert [s["slug"] for s in skipped if s["reason"] == "topic_duplicate"] == ["deposit-rates-top-2026-12-28"]
    assert "saving-rates-top-2026-12-28" in {c["plan"]["slug"] for c in keep}

    # 금리 판도가 바뀌면 중복 표시가 붙지 않는다
    changed = sample_collected()
    top_item = max(changed["sources"]["finlife"]["deposit"]["items"], key=lambda x: x["max_rate"])
    top_item["max_rate"] = round(top_item["max_rate"] + 0.3, 2)
    dep2 = next(c for c in schedule.build_candidates(changed, "2026-12-28")
                if c["plan"]["slug"] == "deposit-rates-top-2026-12-28")
    assert dep2.get("duplicate_of") is None


def test_filter_candidates_blocks_existing_slug_topic_and_failed_today(tmp_path):
    cands = sectors.build_candidates(sample_collected(), TODAY)
    state = daily_pipeline.default_state()
    c0, c1, c2 = cands[0], cands[1], cands[2]
    # 이미 발행된 슬러그 파일
    (tmp_path / "content" / c0["plan"]["section"]).mkdir(parents=True)
    (tmp_path / "content" / c0["plan"]["section"] / f"{c0['plan']['slug']}.md").write_text("x", encoding="utf-8")
    # 주제 지문 중복
    state["topic_keys"][c1["topic_key"]] = "old-slug"
    # 오늘 실패 기록
    state["failures"][c2["plan"]["slug"]] = {"date": TODAY, "reason": "x"}
    keep, skipped = daily_pipeline.filter_candidates(cands, state, tmp_path, TODAY)
    reasons = {s["slug"]: s["reason"] for s in skipped}
    assert reasons[c0["plan"]["slug"]] == "slug_exists"
    assert reasons[c1["plan"]["slug"]] == "topic_duplicate"
    assert reasons[c2["plan"]["slug"]] == "failed_today"
    assert all(k["plan"]["slug"] not in reasons for k in keep)
    # force면 오늘 실패분은 다시 시도
    keep2, _ = daily_pipeline.filter_candidates(cands, state, tmp_path, TODAY, force=True)
    assert c2["plan"]["slug"] in {k["plan"]["slug"] for k in keep2}


def test_select_daily_balances_buckets_and_respects_count():
    cands = sectors.build_candidates(sample_collected(), TODAY)
    sel3 = daily_pipeline.select_daily(cands, 3, TODAY)
    assert len(sel3) == 3
    assert len({c["bucket"] for c in sel3}) == 3
    sel2 = daily_pipeline.select_daily(cands, 2, TODAY)
    assert len(sel2) == 2 and len({c["bucket"] for c in sel2}) == 2
    assert daily_pipeline.select_daily([], 3, TODAY) == []


def test_select_daily_always_pins_trend_every_day():
    """검색 유입용 trend 글(이슈 브리프)이 날짜와 관계없이 매일 1편 포함된다."""
    for day in ("2026-12-24", "2026-12-25", "2026-12-26", "2026-12-27"):
        cands = sectors.build_candidates(sample_collected(), day)
        for count in (2, 3):
            sel = daily_pipeline.select_daily(cands, count, day)
            assert len(sel) == count
            assert sel[0]["bucket"] == "trend", (day, count, [c["plan"]["slug"] for c in sel])
            assert sel[0]["plan"]["slug"].startswith("issue-brief-")
            assert len({c["bucket"] for c in sel}) == count


def test_issue_candidate_uses_cross_searched_articles_and_official_crosscheck():
    cands = sectors.build_candidates(sample_collected(), TODAY)
    issue = next(c for c in cands if c["plan"]["slug"] == f"issue-brief-{TODAY}")
    plan = issue["plan"]
    assert plan["section"] == "trend" and plan["source_url"].startswith("https://")
    joined = "\n".join(plan["facts"])
    assert "연말정산" in joined and "news.google.com/rss/articles/a1" in joined
    assert "건강보험료" not in joined  # 1편 1주제 — 2순위 키워드 기사는 본문 팩트에 섞지 않는다
    assert "공식 기관 교차 확인" in joined  # 공식 소스 제목에 '연말정산'이 들어간 샘플과 매칭
    assert "본문 하단" in joined and "참고 기사" in joined
    # 2순위 키워드는 별도 슬러그의 예비 후보로 분리된다
    extra = next(c for c in cands if c["plan"]["slug"] == f"issue-extra-{TODAY}")
    extra_plan = extra["plan"]
    extra_joined = "\n".join(extra_plan["facts"])
    assert "건강보험료" in extra_joined and "news.google.com/rss/articles/b1" in extra_joined
    assert "연말정산" not in extra_joined
    assert extra["topic_key"] != issue["topic_key"]
    assert extra["plan"]["section"] == "trend" and extra["priority"] < issue["priority"]


def test_do_collect_uses_real_collectors(monkeypatch):
    called = {}

    def fake_run():
        called["run"] = True
        return {"sources": {}, "summary": {"fake": {"status": "ok"}}}

    import collectors.run_all as run_all
    monkeypatch.setattr(run_all, "run", fake_run)
    assert daily_pipeline.do_collect()["summary"]["fake"]["status"] == "ok"
    assert called["run"]


def _prep_root(tmp_path: Path) -> Path:
    root = tmp_path / "site"
    for d in ("content", "data/collected", "data/daily_reports", "assets/images/posts",
              "scripts/writers/plans", "scripts/writers/runs"):
        (root / d).mkdir(parents=True, exist_ok=True)
    (root / "assets/images/posts/manifest.json").write_text(
        json.dumps({"images": {}, "posts": {}}), encoding="utf-8")
    (root / "data/collected" / f"{TODAY}.json").write_text(
        json.dumps(sample_collected(), ensure_ascii=False), encoding="utf-8")
    return root


def test_pipeline_zero_candidates_exits_safely(tmp_path):
    root = _prep_root(tmp_path)
    cands = sectors.build_candidates(sample_collected(), TODAY)
    st = daily_pipeline.default_state()
    for c in cands:
        st["topic_keys"][c["topic_key"]] = "seed"
    daily_pipeline.save_state(root, st)
    called = {"gen": 0}

    def gen(*a, **k):
        called["gen"] += 1
        return {"ok": False, "error": "should not run"}

    rep = daily_pipeline.run_pipeline(root, today=TODAY, count=3, skip_collect=True,
                                      generate_fn=gen, skip_build=True, skip_tests=True,
                                      skip_layout=True)
    assert rep["status"] == "no_candidates"
    assert rep["published_count"] == 0 and rep["has_changes"] is False
    assert called["gen"] == 0
    assert not rep.get("checks")
    assert (root / "data/daily_reports" / f"{TODAY}.json").is_file()


def test_pipeline_rejects_failed_draft_and_cleans_artifacts(tmp_path):
    root = _prep_root(tmp_path)
    # 후보를 하나만 남긴다(운세 1편).
    st = daily_pipeline.default_state()
    for c in sectors.build_candidates(sample_collected(), TODAY):
        if c["bucket"] != "fortune":
            st["topic_keys"][c["topic_key"]] = "seed"
    daily_pipeline.save_state(root, st)

    def bad_gen(plan_path, **kw):
        plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
        slug, section = plan["slug"], plan["section"]
        # 생성기가 이미지·매니페스트·글 파일을 남긴 상황을 흉내 낸다.
        (root / "content" / section).mkdir(parents=True, exist_ok=True)
        (root / "content" / section / f"{slug}.md").write_text("## 테스트\n\n미검증 초안", encoding="utf-8")
        img_dir = root / "assets/images/posts" / slug
        img_dir.mkdir(parents=True, exist_ok=True)
        (img_dir / "cover.png").write_bytes(b"x" * 300)
        mf = root / "assets/images/posts/manifest.json"
        data = json.loads(mf.read_text(encoding="utf-8"))
        data["images"][f"/assets/images/posts/{slug}/cover.png"] = {"width": 1200, "height": 630}
        data["posts"][slug] = {"section": section}
        mf.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return {"ok": True, "slug": slug, "section": section, "final": {"title": plan["title"], "chars": 100},
                "cover_image": f"/assets/images/posts/{slug}/cover.png"}

    rep = daily_pipeline.run_pipeline(root, today=TODAY, count=1, skip_collect=True,
                                      generate_fn=bad_gen,
                                      validate_fn=lambda p: ["검증 실패 테스트"],
                                      skip_build=True, skip_tests=True, skip_layout=True)
    assert rep["status"] == "no_published"
    assert rep["published_count"] == 0 and rep["has_changes"] is False
    assert rep["articles"][0]["errors"] == ["검증 실패 테스트"]
    slug = rep["articles"][0]["slug"]
    assert not (root / "content" / "fortune" / f"{slug}.md").exists()
    assert not (root / "assets/images/posts" / slug).exists()
    data = json.loads((root / "assets/images/posts/manifest.json").read_text(encoding="utf-8"))
    assert slug not in data["posts"]
    assert not any(slug in u for u in data["images"])
    st2 = daily_pipeline.load_state(root)
    assert slug in st2["failures"]


def test_pipeline_publishes_only_passing_articles_and_updates_state(tmp_path):
    root = _prep_root(tmp_path)
    # 지원금 + 정기예금 두 후보만 남긴다.
    st = daily_pipeline.default_state()
    for c in sectors.build_candidates(sample_collected(), TODAY):
        if c["plan"]["slug"] in ("deposit-rates-top-2026-12-25",):
            continue
        if c["plan"]["slug"] in ("subsidy-digest-2026-12-25",):
            continue
        st["topic_keys"][c["topic_key"]] = "seed"
    daily_pipeline.save_state(root, st)

    fail_slug = "deposit-rates-top-2026-12-25"

    def gen(plan_path, **kw):
        plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
        slug, section = plan["slug"], plan["section"]
        if slug == fail_slug:
            return {"ok": False, "slug": slug, "section": section, "error": "LLM 실패", "final_errors": ["실패"]}
        (root / "content" / section).mkdir(parents=True, exist_ok=True)
        (root / "content" / section / f"{slug}.md").write_text("## 1. 테스트\n\n본문", encoding="utf-8")
        return {"ok": True, "slug": slug, "section": section, "final": {"title": plan["title"], "chars": 3000},
                "cover_image": f"/assets/images/posts/{slug}/cover.png"}

    rep = daily_pipeline.run_pipeline(root, today=TODAY, count=2, skip_collect=True, generate_fn=gen,
                                      validate_fn=lambda p: [], skip_build=True, skip_tests=True,
                                      skip_layout=True,
                                      indexnow_fn=lambda root_, accepted: {
                                          "ok": True, "status": 202, "sent": len(accepted) + 2,
                                          "urls": ["https://koktip.com/"], "error": ""})
    assert rep["status"] == "published"
    assert rep["published_count"] == 1
    assert rep["published_slugs"] == ["subsidy-digest-2026-12-25"]
    assert rep["has_changes"] is True
    assert rep["indexnow"]["ok"] is True and rep["indexnow"]["status"] == 202
    st2 = daily_pipeline.load_state(root)
    assert "subsidy-digest-2026-12-25" in st2["published"]
    assert "subsidy-digest-2026-12-25" in st2["topic_keys"].values()
    assert fail_slug in st2["failures"]
    # 같은 날 다시 돌리면 이미 발행·실패한 후보는 건너뛴다(멱등).
    rep2 = daily_pipeline.run_pipeline(root, today=TODAY, count=2, skip_collect=True, generate_fn=gen,
                                       validate_fn=lambda p: [], skip_build=True, skip_tests=True,
                                       skip_layout=True,
                                       indexnow_fn=lambda root_, accepted: {"ok": True, "sent": 0})
    assert rep2["published_count"] == 0
    assert rep2["status"] in ("no_candidates", "no_published")


def test_seed_state_registers_past_topics(tmp_path):
    root = _prep_root(tmp_path)
    src = tmp_path / "collected_prev.json"
    src.write_text(json.dumps(sample_collected(), ensure_ascii=False), encoding="utf-8")
    out = daily_pipeline.seed_state_from_collected(root, src, "2026-12-24")
    st = daily_pipeline.load_state(root)
    assert out["topic_keys_added"] >= 5
    assert any(k.startswith("policy:") for k in st["topic_keys"])
    # 시드한 주제는 다음 날 같은 데이터로는 막힌다.
    avail, skipped = daily_pipeline.filter_candidates(
        sectors.build_candidates(sample_collected(), TODAY), st, root, TODAY)
    assert all(not c["plan"]["slug"].startswith("policy-digest-") for c in avail)
    assert any(s["reason"] == "topic_duplicate" for s in skipped)


def test_rejected_candidate_falls_back_to_reserve_until_count_reached(tmp_path):
    root = _prep_root(tmp_path)
    daily_pipeline.save_state(root, daily_pipeline.default_state())
    cands = sectors.build_candidates(sample_collected(), TODAY)
    available, _ = daily_pipeline.filter_candidates(cands, daily_pipeline.default_state(), root, TODAY)
    selected = daily_pipeline.select_daily(available, 2, TODAY)
    chosen = {(c["plan"]["section"], c["plan"]["slug"]) for c in selected}
    reserve_pool = [c for c in available if (c["plan"]["section"], c["plan"]["slug"]) not in chosen]
    reserve = daily_pipeline.select_daily(reserve_pool, len(reserve_pool), TODAY)
    fail_cand = selected[0]
    fail_slug, fail_section = fail_cand["plan"]["slug"], fail_cand["plan"]["section"]
    expected_slugs = [selected[1]["plan"]["slug"], reserve[0]["plan"]["slug"]]
    seen: list[str] = []

    def gen(plan_path, **kw):
        plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
        slug, section = plan["slug"], plan["section"]
        seen.append(slug)
        (root / "content" / section).mkdir(parents=True, exist_ok=True)
        marker = "반려될 예비 초안 MARKER-FALLBACK" if slug == fail_slug else "검증 통과 본문"
        (root / "content" / section / f"{slug}.md").write_text(f"## 1. 테스트\n\n{marker}", encoding="utf-8")
        return {"ok": True, "slug": slug, "section": section,
                "final": {"title": plan["title"], "chars": 3000}, "cover_image": ""}

    def validate(target):
        if "MARKER-FALLBACK" in Path(target).read_text(encoding="utf-8"):
            return ["검증 실패 테스트"]
        return []

    rep = daily_pipeline.run_pipeline(
        root, today=TODAY, count=2, skip_collect=True, generate_fn=gen, validate_fn=validate,
        skip_build=True, skip_tests=True, skip_layout=True,
        indexnow_fn=lambda root_, accepted: {"ok": True, "sent": len(accepted)})

    # 첫 후보 반려 → 두 번째(선택) 성공 → 예비 후보 첫 번째로 폴백 성공 → 목표 2편 달성
    assert rep["status"] == "published"
    assert rep["published_count"] == 2
    assert rep["published_slugs"] == expected_slugs
    assert rep["attempts"] == 3 and rep["fallback_used"] == 1
    assert seen == [fail_slug, selected[1]["plan"]["slug"], reserve[0]["plan"]["slug"]]
    # count=2~3 요청은 최소 2편 보장을 위해 예비 후보를 하루 상한(MAX_DAILY_ATTEMPTS)까지 시도한다.
    assert rep["candidates"]["max_attempts"] == min(len(available), daily_pipeline.MAX_DAILY_ATTEMPTS) == 12
    assert [c["slug"] for c in rep["candidates"]["reserve"]][0] == reserve[0]["plan"]["slug"]
    rejected = [a for a in rep["articles"] if not a["ok"]]
    assert [a["slug"] for a in rejected] == [fail_slug]
    assert rejected[0]["status"] == "rejected" and rejected[0]["errors"] == ["검증 실패 테스트"]

    # 반려 초안은 drafts/rejected/{today}/에 보존되고 라이브 content/에서는 제거된다.
    draft_md = root / "drafts" / "rejected" / TODAY / f"{fail_slug}.md"
    meta_path = root / "drafts" / "rejected" / TODAY / f"{fail_slug}.meta.json"
    assert draft_md.is_file() and "MARKER-FALLBACK" in draft_md.read_text(encoding="utf-8")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta["status"] == "rejected" and meta["slug"] == fail_slug
    assert meta["errors"] == ["검증 실패 테스트"]
    assert meta["plan"]["slug"] == fail_slug and meta["plan"]["section"] == fail_section
    assert meta["has_draft"] is True and meta["fallback"] is False and meta["attempt"] == 1
    assert not (root / "content" / fail_section / f"{fail_slug}.md").exists()
    st = daily_pipeline.load_state(root)
    assert fail_slug in st["failures"]
    assert fail_slug not in st["published"]
    assert all(s in st["published"] for s in expected_slugs)


def test_fallback_stops_at_max_attempts_and_dedupes(tmp_path):
    root = _prep_root(tmp_path)
    daily_pipeline.save_state(root, daily_pipeline.default_state())
    seen: list[str] = []

    def gen(plan_path, **kw):
        plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
        seen.append(plan["slug"])
        return {"ok": False, "slug": plan["slug"], "section": plan["section"],
                "error": "LLM 실패", "final_errors": ["실패"]}

    rep = daily_pipeline.run_pipeline(root, today=TODAY, count=1, skip_collect=True,
                                      generate_fn=gen, skip_build=True, skip_tests=True,
                                      skip_layout=True)
    # count(1) + 예비 여유 3 = 최대 4회까지만 시도하고 멈춘다(무한 루프 없음).
    assert rep["status"] == "no_published"
    assert rep["published_count"] == 0 and rep["has_changes"] is False
    assert rep["attempts"] == 1 + daily_pipeline.FALLBACK_EXTRA_ATTEMPTS == 4
    assert rep["fallback_used"] == 3
    assert len(rep["articles"]) == 4 and len(seen) == 4
    assert len(set(seen)) == 4  # 이미 시도한 후보는 다시 시도하지 않는다
    assert all(a["status"] == "rejected" for a in rep["articles"])
    assert len(rep["drafts_rejected"]) == 4
    # 초안 파일이 없어도 plan·사유 메타는 보관한다.
    for a in rep["articles"]:
        meta = json.loads((root / "drafts" / "rejected" / TODAY / f"{a['slug']}.meta.json")
                          .read_text(encoding="utf-8"))
        assert meta["status"] == "rejected" and meta["has_draft"] is False
        assert meta["errors"] == ["실패"]
    assert len(daily_pipeline.load_state(root)["failures"]) == 4


def test_fallback_stops_when_reserve_candidates_exhausted(tmp_path):
    root = _prep_root(tmp_path)
    keep = {"deposit-rates-top-2026-12-25", "saving-rates-top-2026-12-25"}
    st = daily_pipeline.default_state()
    for c in sectors.build_candidates(sample_collected(), TODAY):
        if c["plan"]["slug"] not in keep:
            st["topic_keys"][c["topic_key"]] = "seed"
    daily_pipeline.save_state(root, st)
    seen: list[str] = []

    def gen(plan_path, **kw):
        plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
        seen.append(plan["slug"])
        return {"ok": False, "slug": plan["slug"], "section": plan["section"],
                "error": "LLM 실패", "final_errors": ["실패"]}

    rep = daily_pipeline.run_pipeline(root, today=TODAY, count=1, skip_collect=True,
                                      generate_fn=gen, skip_build=True, skip_tests=True,
                                      skip_layout=True)
    assert rep["status"] == "no_published"
    assert rep["attempts"] == 2 and rep["fallback_used"] == 1
    assert set(seen) == keep
    assert len(rep["articles"]) == 2


def test_count_3_keeps_trying_reserve_past_old_cap_until_three_published(tmp_path):
    """count=3: 예전 상한(6회)에서 멈추지 않고 예비 후보를 이어서 시도해 3편을 채운다."""
    root = _prep_root(tmp_path)
    daily_pipeline.save_state(root, daily_pipeline.default_state())
    available, _ = daily_pipeline.filter_candidates(
        sectors.build_candidates(sample_collected(), TODAY), daily_pipeline.default_state(), root, TODAY)
    selected = daily_pipeline.select_daily(available, 3, TODAY)
    chosen = {(c["plan"]["section"], c["plan"]["slug"]) for c in selected}
    reserve_pool = [c for c in available if (c["plan"]["section"], c["plan"]["slug"]) not in chosen]
    reserve = daily_pipeline.select_daily(reserve_pool, len(reserve_pool), TODAY)
    queue_slugs = [c["plan"]["slug"] for c in selected + reserve]
    # 앞 5개(선택 3 + 예비 2)가 반려되면 예전 상한(3+3=6회)으로는 1편만 채우고 멈췄다.
    fail_slugs = set(queue_slugs[:5])
    seen: list[str] = []

    def gen(plan_path, **kw):
        plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
        slug, section = plan["slug"], plan["section"]
        seen.append(slug)
        if slug in fail_slugs:
            return {"ok": False, "slug": slug, "section": section, "error": "LLM 실패", "final_errors": ["실패"]}
        (root / "content" / section).mkdir(parents=True, exist_ok=True)
        (root / "content" / section / f"{slug}.md").write_text("## 1. 테스트\n\n본문", encoding="utf-8")
        return {"ok": True, "slug": slug, "section": section,
                "final": {"title": plan["title"], "chars": 3000}, "cover_image": ""}

    rep = daily_pipeline.run_pipeline(root, today=TODAY, count=3, skip_collect=True, generate_fn=gen,
                                      validate_fn=lambda p: [], skip_build=True, skip_tests=True,
                                      skip_layout=True)
    assert rep["status"] == "published"
    assert rep["published_count"] == 3
    assert rep["candidates"]["max_attempts"] == min(len(available), daily_pipeline.MAX_DAILY_ATTEMPTS)
    assert rep["candidates"]["max_attempts"] > 6
    assert rep["attempts"] == 8  # 5건 반려 + 3건 통과
    assert rep["fallback_used"] == 5
    assert seen == queue_slugs[:8]


def test_count_3_single_pass_out_of_exhausted_queue_still_publishes(tmp_path):
    """일부(대다수) 글이 반려돼도 통과한 글이 1편 이상이면 정상 발행된다."""
    root = _prep_root(tmp_path)
    keep = {"deposit-rates-top-2026-12-25", "saving-rates-top-2026-12-25", "daily-fortune-2026-12-25"}
    st = daily_pipeline.default_state()
    for c in sectors.build_candidates(sample_collected(), TODAY):
        if c["plan"]["slug"] not in keep:
            st["topic_keys"][c["topic_key"]] = "seed"
    daily_pipeline.save_state(root, st)
    available, _ = daily_pipeline.filter_candidates(
        sectors.build_candidates(sample_collected(), TODAY), st, root, TODAY)
    queue = daily_pipeline.select_daily(available, len(available), TODAY)
    pass_slug = queue[-1]["plan"]["slug"]
    seen: list[str] = []

    def gen(plan_path, **kw):
        plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
        slug, section = plan["slug"], plan["section"]
        seen.append(slug)
        if slug != pass_slug:
            return {"ok": False, "slug": slug, "section": section, "error": "LLM 실패", "final_errors": ["실패"]}
        (root / "content" / section).mkdir(parents=True, exist_ok=True)
        (root / "content" / section / f"{slug}.md").write_text("## 1. 테스트\n\n본문", encoding="utf-8")
        return {"ok": True, "slug": slug, "section": section,
                "final": {"title": plan["title"], "chars": 3000}, "cover_image": ""}

    rep = daily_pipeline.run_pipeline(root, today=TODAY, count=3, skip_collect=True, generate_fn=gen,
                                      validate_fn=lambda p: [], skip_build=True, skip_tests=True,
                                      skip_layout=True)
    assert rep["status"] == "published"
    assert rep["published_count"] == 1
    assert rep["published_slugs"] == [pass_slug]
    assert rep["has_changes"] is True
    assert rep["attempts"] == len(available) == 3
    assert seen[-1] == pass_slug


def test_pipeline_archives_generator_staging_draft(tmp_path):
    root = _prep_root(tmp_path)
    st = daily_pipeline.default_state()
    for c in sectors.build_candidates(sample_collected(), TODAY):
        if c["bucket"] != "fortune":
            st["topic_keys"][c["topic_key"]] = "seed"
    daily_pipeline.save_state(root, st)

    def gen(plan_path, **kw):
        plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
        slug = plan["slug"]
        staging = root / "scripts" / "writers" / "drafts" / TODAY / f"{slug}.rejected.md"
        staging.parent.mkdir(parents=True, exist_ok=True)
        staging.write_text("## 1. 생성기 스테이징 초안 MARKER-STAGING", encoding="utf-8")
        return {"ok": False, "slug": slug, "section": plan["section"], "error": "검증 실패로 저장하지 않음",
                "final_errors": ["검증 실패 테스트"],
                "rejected_draft": str(staging.relative_to(root))}

    rep = daily_pipeline.run_pipeline(root, today=TODAY, count=1, skip_collect=True,
                                      generate_fn=gen, skip_build=True, skip_tests=True,
                                      skip_layout=True)
    assert rep["status"] == "no_published"
    slug = rep["articles"][0]["slug"]
    section = rep["articles"][0]["section"]
    draft_md = root / "drafts" / "rejected" / TODAY / f"{slug}.md"
    assert draft_md.is_file() and "MARKER-STAGING" in draft_md.read_text(encoding="utf-8")
    assert not (root / "scripts" / "writers" / "drafts" / TODAY / f"{slug}.rejected.md").exists()
    assert not (root / "content" / section / f"{slug}.md").exists()
    meta = json.loads((root / "drafts" / "rejected" / TODAY / f"{slug}.meta.json").read_text(encoding="utf-8"))
    assert meta["has_draft"] is True and meta["errors"] == ["검증 실패 테스트"]
    assert meta["error"] == "검증 실패로 저장하지 않음"


def test_rejected_draft_archived_outside_content_and_never_built(tmp_path):
    import shutil
    import build as site_build

    # 실제 content/를 복사하면 그날 이미 발행된 daily-fortune-<날짜>.md 등과 슬러그가 부딪혀
    # 날짜에 따라 no_candidates로 실패한다. content/는 비운 격리 fixture로 두고,
    # 실제 콘텐츠와 겹치지 않는 먼 미래 날짜를 쓴다(2099년은 사주 계산 범위 밖이라 2030년 사용).
    day = "2030-12-31"
    root = tmp_path / "site"
    for name in ("data", "templates", "assets"):
        shutil.copytree(REPO / name, root / name)
    (root / "content").mkdir()
    (root / "data" / "db.json").write_text(
        json.dumps({"schema": 1, "engine_version": "", "global_hash": "", "pages": {}}), encoding="utf-8")
    (root / "data" / "collected" / f"{day}.json").write_text(
        json.dumps(sample_collected(), ensure_ascii=False), encoding="utf-8")
    st = daily_pipeline.default_state()
    for c in sectors.build_candidates(sample_collected(), day):
        if c["bucket"] != "fortune":
            st["topic_keys"][c["topic_key"]] = "seed"
    daily_pipeline.save_state(root, st)
    marker = "UNIQUE-REJECTED-DRAFT-MARKER-7f3a"

    def gen(plan_path, **kw):
        plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
        slug, section = plan["slug"], plan["section"]
        (root / "content" / section).mkdir(parents=True, exist_ok=True)
        (root / "content" / section / f"{slug}.md").write_text(f"## 1. 테스트\n\n{marker}", encoding="utf-8")
        return {"ok": True, "slug": slug, "section": section,
                "final": {"title": plan["title"], "chars": 100}, "cover_image": ""}

    rep = daily_pipeline.run_pipeline(root, today=day, count=1, skip_collect=True,
                                      generate_fn=gen, validate_fn=lambda p: ["검증 실패 테스트"],
                                      skip_build=True, skip_tests=True, skip_layout=True)
    assert rep["status"] == "no_published"
    slug = rep["articles"][0]["slug"]
    section = rep["articles"][0]["section"]
    draft_md = root / "drafts" / "rejected" / day / f"{slug}.md"
    assert draft_md.is_file() and marker in draft_md.read_text(encoding="utf-8")
    assert not (root / "content" / section / f"{slug}.md").exists()

    # 정적 빌드는 content/만 읽는다 — drafts/rejected/의 반려 초안은 public/에 나오면 안 된다.
    site_build.build(root)
    public = root / "public"
    assert not (public / section / slug).exists()
    assert not (public / "drafts").exists()
    for p in public.rglob("*"):
        if p.is_file() and p.suffix.lower() in (".html", ".xml", ".json", ".txt"):
            assert marker not in p.read_text(encoding="utf-8", errors="ignore"), p


def test_workflow_has_schedule_dispatch_concurrency_bot_commit_and_deploy():
    wf = REPO / ".github" / "workflows" / "daily-publish.yml"
    assert wf.is_file()
    text = wf.read_text(encoding="utf-8")
    # GitHub 기본 schedule은 오라클 2호기 06:30 KST 정각 트리거(workflow_dispatch)로
    # 대체 중이다. 남아 있는 동안에는 06:30 KST(=21:30 UTC) 크론 형식인지만 확인한다.
    if "schedule:" in text:
        assert "cron:" in text and "21 * * *" in text
    else:
        assert "cron:" not in text
    for needle in (
        "workflow_dispatch:",
        "concurrency:", "cancel-in-progress: false",
        "permissions:", "contents: write",
        "github-actions[bot]", "git push",
        "daily_pipeline.py",
        "deploy_cloudflare.py", "saenghwalkok",
        "secrets.DATA_GO_KR_API_KEY", "secrets.DART_API_KEY", "secrets.FINLIFE_API_KEY",
        "secrets.GEMINI_API_KEY", "secrets.LG_EXAONE_API_KEY",
        "secrets.CLOUDFLARE_API_TOKEN", "secrets.CLOUDFLARE_ACCOUNT_ID",
        "check_layout.py", "build.py --full", "pytest",
    ):
        assert needle in text, f"워크플로우 누락: {needle}"


def test_deploy_script_accepts_api_token_alias():
    src = (REPO / "scripts" / "deploy_cloudflare.py").read_text(encoding="utf-8")
    assert "CLOUDFLARE_WORKERS_TOKEN" in src and "CLOUDFLARE_API_TOKEN" in src


# ---------------------------------------------------------------------------
# 2026-12-27: 검색 유입형·클릭형 제목 규칙 + 롱테일 키워드 전달
# ---------------------------------------------------------------------------

def test_issue_candidate_title_uses_search_longtails_without_date_prefix():
    data = sample_collected()
    issue = data["sources"]["issue_trends"]
    issue["keywords"][0]["longtails"] = ["연말정산 월세 세액공제 신청 방법", "연말정산 부양가족 기준"]
    issue["longtail_keywords"] = [
        {"keyword": "연말정산 월세 세액공제 신청 방법", "seeds": ["연말정산"],
         "sources": ["ac_google"], "score": 2.0, "intent": True},
        {"keyword": "연말정산 부양가족 기준", "seeds": ["연말정산"],
         "sources": ["trends_rising"], "score": 1.8, "intent": True},
        {"keyword": "연말정산 환급금 조회", "seeds": ["연말정산"],
         "sources": ["ac_naver"], "score": 1.5, "intent": True},
    ]
    cands = sectors.build_candidates(data, TODAY)
    plan = next(c for c in cands if c["plan"]["slug"] == f"issue-brief-{TODAY}")["plan"]
    title = plan["title"]
    assert not title.startswith("2026년")  # 날짜 나열형 제목 금지
    assert "생활·경제 이슈" not in title and "핵심 정리" not in title
    assert title.startswith("연말정산 월세 세액공제 신청 방법")  # 롱테일을 제목 앞부분에
    assert 25 <= len(title) <= 42 and 8 <= len(title) <= 80, title
    assert plan["search_keywords"] == [
        "연말정산 월세 세액공제 신청 방법", "연말정산 부양가족 기준", "연말정산 환급금 조회"]
    joined = "\n".join(plan["facts"])
    assert "연말정산 월세 세액공제 신청 방법" in joined
    outline = "\n".join(plan["outline"])
    assert "연말정산 월세 세액공제 신청 방법" in outline and "검색 질의" in outline
    assert "연말정산 월세 세액공제 신청 방법" in plan["notes"]
    assert 30 <= len(plan["description"]) <= 160
    assert "연말정산 월세 세액공제 신청 방법" in plan["description"]
    assert any("제목" in c and "날짜 나열형" in c for c in plan["constraints"])
    # 프롬프트 팩트 카드(프롬프트 컨텍스트)에 실제 검색 질의가 전달된다
    import generate
    card = generate.fact_card(plan)
    assert "실제 검색 질의형 롱테일 키워드" in card
    assert "연말정산 월세 세액공제 신청 방법" in card and "연말정산 부양가족 기준" in card


def test_issue_candidate_title_fallback_without_longtails_is_safe():
    cands = sectors.build_candidates(sample_collected(), TODAY)
    plan = next(c for c in cands if c["plan"]["slug"] == f"issue-brief-{TODAY}")["plan"]
    assert not plan["title"].startswith("2026년")
    assert 8 <= len(plan["title"]) <= 80
    assert plan.get("search_keywords") == []


def test_trend_candidate_titles_avoid_mechanical_date_prefix_and_clickbait():
    cands = sectors.build_candidates(sample_collected(), TODAY)
    trend_cands = [c for c in cands if c["plan"]["section"] == "trend"]
    assert len(trend_cands) >= 3
    for c in trend_cands:
        t = c["plan"]["title"]
        assert not re.match(r"^\d{4}년\s+\d{1,2}월\s+\d{1,2}일", t), t
        assert 8 <= len(t) <= 80, t
        for w in ("충격", "무조건", "역대급"):
            assert w not in t


def test_search_title_helper_puts_longtail_first_and_strips_clickbait():
    from sectors import trend
    t = trend._search_title("연말정산", ["연말정산 월세 세액공제 신청 방법", "연말정산 부양가족 기준"])
    assert t.startswith("연말정산 월세 세액공제 신청 방법") and 25 <= len(t) <= 42
    t2 = trend._search_title("한파", ["충격 한파 주의보 발령 기준", "한파 언제까지"])
    assert "충격" not in t2 and "한파 주의보 발령 기준" in t2
    fallback = trend._search_title("한파", [])
    assert not fallback.startswith("2026년") and 8 <= len(fallback) <= 80


# ---------------------------------------------------------------------------
# 2026-12-27: 1편 1주제 집중 + 롱테일 질의 팩트(공식 기준) 보강
# ---------------------------------------------------------------------------

def test_issue_candidate_injects_longtail_official_criteria_and_singles_topic():
    data = sample_collected()
    issue = data["sources"]["issue_trends"]
    issue["keywords"][0]["longtails"] = ["연말정산 월세 세액공제 신청 방법", "연말정산 부양가족 기준"]
    issue["keywords"][0]["longtail_facts"] = {
        "keyword": "연말정산", "queries": ["연말정산 월세 세액공제 신청 방법"],
        "news": [{"query": "연말정산 월세 세액공제 신청 방법", "title": "연말정산 월세 세액공제 기준 안내",
                  "media": "테스트일보", "date": TODAY,
                  "link": "https://news.google.com/rss/articles/n1", "answer_like": True}],
        "official": [{"org": "기상청", "title": "기상특보 발표기준",
                      "url": "https://www.weather.go.kr/w/forecast/guide/standard.do", "kind": "한파",
                      "criteria": {"주의보": "아침 최저기온 -12℃ 이하가 2일 이상 지속될 것으로 예상될 때",
                                   "경보": "아침 최저기온 -15℃ 이하가 2일 이상 지속될 것으로 예상될 때"}}],
        "errors": [], "status": "ok",
    }
    cands = sectors.build_candidates(data, TODAY)
    plan = next(c for c in cands if c["plan"]["slug"] == f"issue-brief-{TODAY}")["plan"]
    joined = "\n".join(plan["facts"])
    assert "공식 기준" in joined and "-12℃" in joined and "2일 이상" in joined
    assert "기상특보 발표기준" in joined and "weather.go.kr" in joined
    assert "롱테일 질의 '연말정산 월세 세액공제 신청 방법' 추가 검색 보도" in joined
    assert any("한 이슈" in c for c in plan["constraints"])
    assert any("실질적 답" in c for c in plan["constraints"])
    assert any("질문 직답" in o for o in plan["outline"])
    assert "한 이슈" in plan["notes"] and "공식 기준" in plan["notes"]
    assert "질문에 실질적으로 답" not in plan["notes"]
    # 2순위 키워드 기사는 1순위 plan에 들어오지 않는다
    assert "건강보험료" not in joined
