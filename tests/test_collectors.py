# -*- coding: utf-8 -*-
"""수집기 파서·비밀값 마스킹 오프라인 테스트."""
import json
import sys
import urllib.parse
import xml.sax.saxutils as saxutils
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO / "scripts"))

from collectors import common, gov24, keyless  # noqa: E402


def test_sanitize_masks_secret_and_query_params():
    common.register_secret("SUPER_SECRET_KEY_123")
    s = common.sanitize("url?serviceKey=SUPER_SECRET_KEY_123&x=1 and SUPER_SECRET_KEY_123")
    assert "SUPER_SECRET_KEY_123" not in s
    assert "[secret]" in s
    s2 = common.sanitize("https://example.com/api?auth=abc123&crtfc_key=zzz")
    assert "abc123" not in s2 and "zzz" not in s2


def test_clean_text_strips_tags_and_spaces():
    assert common.clean_text("<b>안녕</b>\n  세상 &amp; 모두") == "안녕 세상 & 모두"
    assert common.clip("가" * 50, 10).endswith("…")


def test_parse_gov24_fields():
    item = {
        "서비스ID": "S1", "서비스명": "테스트 지원금 " * 20, "서비스목적요약": "요약",
        "지원대상": "청년", "지원내용": "내용", "신청기한": "상시신청", "소관기관명": "고용노동부",
        "상세조회URL": "https://example.com", "수정일시": "2026-12-24",
    }
    picked = gov24._pick(item)
    assert picked["id"] == "S1" and picked["org"] == "고용노동부" and picked["deadline"] == "상시신청"
    assert len(picked["name"]) <= 91


def test_parse_ipo38_table():
    html = """
    <table><tr><td>종목명</td><td>공모주일정</td><td>확정공모가</td><td>희망공모가</td><td>청약경쟁률</td><td>주간사</td></tr>
    <tr><td>가나다</td><td>2027.01.11~01.12</td><td>-</td><td>2,000~2,000</td><td></td><td>BNK투자증권</td></tr>
    <tr><td>안내</td><td>-</td><td>-</td><td>-</td><td></td><td>-</td></tr></table>
    """
    rows = keyless.parse_ipo38(html)
    assert len(rows) == 1
    assert rows[0]["name"] == "가나다" and rows[0]["schedule"] == "2027.01.11~01.12"
    assert rows[0]["sponsor"] == "BNK투자증권"


def test_parse_korea_list_html():
    html = """
    <ul><li>
      <a href="/briefing/pressReleaseView.do?newsId=123&amp;pageIndex=1">
        <span class="text"><strong>보도자료 제목</strong>
        <span class="lead"> 핵심 요약 내용입니다. </span>
        <span class="source"><span>2026.12.24</span><span>고용노동부</span></span></span>
      </a></li>
      <li><a href="/other.do">무시</a></li></ul>
    """
    items = keyless._parse_korea_list(html, "pressReleaseView.do")
    assert len(items) == 1
    assert items[0]["title"] == "보도자료 제목"
    assert items[0]["url"] == "https://www.korea.kr/briefing/pressReleaseView.do?newsId=123"
    assert items[0]["date"] == "2026.12.24"
    assert "고용노동부" in items[0]["dept"] and "핵심 요약" in items[0]["summary"]


def test_topic_filter_matches_life_finance_it():
    assert "금리" in keyless._match_topics("한국은행 기준금리 동결")
    assert "AI" in keyless._match_topics("AI 반도체 투자 확대")
    assert keyless._match_topics("연예인 결혼 소식") == []


# ---------------------------------------------------------------------------
# 2026-12-25 확장: 공식 RSS·HTML 목록 파서 + 검색 유입 키워드 필터
# ---------------------------------------------------------------------------

from collectors import expanded, issue_trends  # noqa: E402


def test_normalize_date_handles_rss_korean_and_compact_formats():
    assert common.normalize_date("Thu, 24 Dec 2026 17:00:00 +0900") == "2026-12-24"
    assert common.normalize_date("목, 24 12월 2026 18:00:00 KST") == "2026-12-24"
    assert common.normalize_date("20261224184128") == "2026-12-24"
    assert common.normalize_date("2026.12.24.") == "2026-12-24"
    assert common.normalize_date("2026-12-24 14:38:44") == "2026-12-24"
    assert common.normalize_date("") == ""


def test_parse_rss_expanded_handles_cdata_dc_date_and_source():
    xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/"><channel>
      <item><title><![CDATA[2027년 청년일자리강소기업 선정결과 공고]]></title>
        <link>https://www.moel.go.kr/news/notice/noticeView.do?bbs_seq=1</link>
        <description><![CDATA[<p>요약 내용</p>]]></description>
        <dc:date>2026-12-24 14:38:44</dc:date></item>
      <item><title>GNews 기사 - 한거래</title>
        <link>https://news.google.com/rss/articles/abc</link>
        <pubDate>Thu, 24 Dec 2026 12:00:43 GMT</pubDate>
        <source url="https://www.hani.co.kr">한거래</source></item>
    </channel></rss>""".encode("utf-8")
    items = expanded.parse_rss(xml)
    assert len(items) == 2
    assert items[0]["title"].startswith("2027년 청년일자리강소기업")
    assert items[0]["date"] == "2026-12-24" and items[0]["summary"] == "요약 내용"
    assert items[1]["dept"] == "한거래" and items[1]["date"] == "2026-12-24"


def test_parse_fsc_list():
    html = """<ul><li><div class="inner"><div class="count">15564</div><div class="cont">
    <div class="subject"><a href="/no010101/88463?srchCtgry=&curPage=1" title="새도약기금 대부업권 참여 확대">새도약기금 대부업권 참여 확대</a></div>
    <div class="info"><span>담당부서 : 서민금융과</span></div></div><div class="day">2026-12-24</div></div></li></ul>"""
    items = expanded.parse_fsc_list(html)
    assert len(items) == 1
    assert items[0]["link"] == "https://www.fsc.go.kr/no010101/88463"
    assert items[0]["dept"] == "서민금융과" and items[0]["date"] == "2026-12-24"


def test_parse_fss_list_and_fine_alert():
    html = """<table><tbody><tr><td class="num"> 21153 </td>
    <td class="title"><a href="/fss/bbs/B0000188/view.do?nttId=250642&menuNo=200218&pageIndex=1">새도약기금 대부업권 참여를 확대하겠습니다</a></td>
    <td>서민금융보호국</td><td> 2026-12-24 </td><td>파일</td></tr></tbody></table>"""
    items = expanded.parse_fss_list(html, "https://www.fss.or.kr")
    assert len(items) == 1
    assert items[0]["link"] == "https://www.fss.or.kr/fss/bbs/B0000188/view.do?nttId=250642&menuNo=200218&pageIndex=1"
    assert items[0]["dept"] == "서민금융보호국" and items[0]["date"] == "2026-12-24"
    fine = """<tr><td class="num"> 243 </td><td class="title"><a href="/fine/bbs/B0000175/view.do?nttId=250373&menuNo=900512">(소비자경보 2026-29호) 가짜 주식거래 앱</a></td>
    <td>민생침해대응총괄국</td><td>2026-12-08</td><td></td></tr>"""
    items2 = expanded.parse_fss_list(fine, "https://fine.fss.or.kr")
    assert items2[0]["link"].startswith("https://fine.fss.or.kr/fine/bbs/B0000175/view.do")
    assert items2[0]["date"] == "2026-12-08"


def test_parse_nts_list_strips_new_badge_and_builds_detail_link():
    html = """<tr><td data-table="number">3335</td><td data-table="subject" class="bbs_tit">
    <a href="javascript:;" data-id="1356901" title="호우 피해 특별재난지역 납세자 세정지원" class="nttInfoBtn"><span class="new" title="새글">N</span> 호우 피해 특별재난지역 납세자 세정지원</a></td>
    <td data-table="write"> 징세과</td><td data-table="date">2026.12.24.</td><td></td></tr>"""
    items = expanded.parse_nts_list(html)
    assert len(items) == 1
    assert items[0]["title"] == "호우 피해 특별재난지역 납세자 세정지원"
    assert items[0]["dept"] == "징세과" and items[0]["date"] == "2026-12-24"
    assert items[0]["link"] == "https://www.nts.go.kr/nts/na/ntt/selectNttInfo.do?mi=2201&bbsId=1028&nttSn=1356901"


def test_parse_ftc_list_uses_department_and_date_columns():
    html = """<tr><td>9892</td><td>보도</td><td class="p-subject">
    <a href="./selectBbsNttView.do?pageUnit=10&key=12&bordCd=3&nttSn=48382"><span class="p-table__text">2026년 공시대상기업집단 점검 결과</span></a></td>
    <td>공시점검과</td><td>2026-12-23</td><td class="p-file">파일다운로드</td></tr>"""
    items = expanded.parse_ftc_list(html)
    assert len(items) == 1
    assert items[0]["dept"] == "공시점검과" and items[0]["date"] == "2026-12-23"
    assert items[0]["link"].startswith("https://www.ftc.go.kr/www/selectBbsNttView.do")


def test_parse_motie_nhis_nps_kostat_ulsan_bizinfo_kstartup_kca_lists():
    motie = """<tr><td> 30,387 </td><td><span class="badge-category"><i>보도자료</i></span></td>
    <td class="ta-l"><div class="board-link"><a href="/kor/article/ATCL3f49a5a8c/172583/view?mno=&pageIndex=1" onclick="article.view('172583'); return false;"><i>수출기업 기술규제 부담 해소</i></a></div></td>
    <td><i>기술규제정책과</i></td><td>2026-12-23</td><td>3,497</td></tr>"""
    it = expanded.parse_motie_list(motie)[0]
    assert it["title"] == "수출기업 기술규제 부담 해소" and it["dept"] == "기술규제정책과"
    assert it["link"].startswith("https://www.motie.go.kr/kor/article/ATCL3f49a5a8c/172583/view")

    nhis = """<tr class=""><td class="b-num-box"> 2462 </td><td class="a-l">
    <a href="?mode=view&amp;articleNo=11016135&amp;article.offset=0" class="a-link" title="자세히">건강보험료 사칭 메일 주의</a></td>
    <td>통합징수실</td><td>2026.12.23</td><td></td></tr>"""
    it = expanded.parse_nhis_list(nhis)[0]
    assert it["title"] == "건강보험료 사칭 메일 주의" and it["dept"] == "통합징수실"
    assert it["date"] == "2026-12-23" and "articleNo=11016135" in it["link"]

    nps = """<li class="list-item"><p class="title"><a href="/pnsgdnc/nscvrgdata/getOHAE0002M1.do?pstId=ZZ1">[보도자료] 노령연금 자동지급 서비스</a></p>
    <p class="summary">시범사업 요약입니다</p><ul class="info"><li class="writer"><span class="label">작성부서</span> <span class="data">연금급여실</span></li>
    <li class="date"><span class="label">작성일</span> <span class="data">2026/12/23</span></li></ul></li>"""
    it = expanded.parse_nps_list(nps)[0]
    assert it["title"] == "[보도자료] 노령연금 자동지급 서비스" and it["dept"] == "연금급여실"
    assert it["date"] == "2026-12-23" and it["link"].startswith("https://www.nps.or.kr/pnsgdnc/")

    kostat = """<a class="board_link" href="javascript:addSearchParam('/board.es?mid=a10301010000&bid=210&act=view&list_no=447820&tag=&nPage=1&ref_bid=');" onclick="goView('447820'); return false;"><span> <!-- x --> 2026년 8월 경제활동인구조사 결과 </span></a>
    <div class="board_class"><ul><li><strong>게시일</strong><span>2026-11-04</span></li></ul></div>"""
    it = expanded.parse_kostat_list(kostat)[0]
    assert it["title"] == "2026년 8월 경제활동인구조사 결과" and it["date"] == "2026-11-04"
    assert "list_no=447820" in it["link"]

    ulsan = """<tr><td class="re_blind7">52285</td><td class="ta_l">
    <a href="./view.do?mId=001004003001000000&amp;bbsId=BBS_0000000000000027&amp;dataId=185985" onclick="fn_view('185985');return false;">‘2026년 하반기 구급대원 감염관리위원회’ 개최</a></td>
    <td class="re_blind7">남부소방서</td><td> 2026.12.24</td><td class="re_blind7">137</td></tr>"""
    it = expanded.parse_ulsan_list(ulsan)[0]
    assert it["dept"] == "남부소방서" and it["date"] == "2026-12-24"
    assert it["link"].startswith("https://www.ulsan.go.kr/u/rep/bbs/view.do?")

    biz = """<tr><td>1049</td><td> 기술 </td><td class="txt_l">
    <a href= "/sii/siia/selectSIIA200Detail.do?pblancId=PBLN_1" title="페이지 이동"> 2026년 3차 AI 기반 분산에너지 지원 사업 공고 </a></td>
    <td> 2027-02-10 ~ 2027-02-22 </td><td>기후에너지환경부</td><td>한국에너지공단</td><td>2026-12-24</td><td>1223</td></tr>"""
    it = expanded.parse_bizinfo_list(biz)[0]
    assert it["title"].strip() == "2026년 3차 AI 기반 분산에너지 지원 사업 공고"
    assert it["date"] == "2026-12-24" and "한국에너지공단" in it["dept"] and "2027-02-22" in it["period"]

    kstartup = """<a href='javascript:go_view(179887);'><div class="right"><p class="txt"><i class="xi-calendar pr5"></i>마감일자 2026-12-28</p></div>
    <div class="ann_cont"><div class="tit_wrap"><p class="tit">2027년 글로벌 액셀러레이팅 지원사업 주관기관 모집 공고<span class="new">새로운게시글</span></p></div>
    <ul><li>글로벌</li><li>창업진흥원</li><li>조회 39,300</li></ul></div></a>"""
    it = expanded.parse_kstartup_list(kstartup)[0]
    assert it["title"] == "2027년 글로벌 액셀러레이팅 지원사업 주관기관 모집 공고"
    assert it["deadline"] == "2026-12-28" and it["dept"] == "창업진흥원"
    assert it["link"].endswith("schM=view&pbancSn=179887")

    kca = """<tr><td class="brd_none b_num">3760</td><td class="title">
    <a href="?menukey=4002&amp;mode=view&amp;no=1004603562" class="title">[구스 다운 점퍼 품질비교 결과] 거위털 함량 적합</a></td>
    <td class="b_write">섬유신소재팀</td><td class="b_date">2026-12-23</td><td class="b_hit">1505</td></tr>"""
    it = expanded.parse_kca_list(kca)[0]
    assert it["dept"] == "섬유신소재팀" and it["date"] == "2026-12-23"
    assert it["link"] == "https://www.kca.go.kr/home/sub.do?menukey=4002&mode=view&no=1004603562"


def test_issue_keyword_filter_excludes_gossip_politics_incidents_and_keeps_life_terms():
    assert "연말정산" in issue_trends.match_keywords("2026년 연말정산 달라지는 세법")
    assert "건강보험료" in issue_trends.match_keywords("건강보험료 납부내역 사칭 메일 주의")
    assert issue_trends.match_keywords("아이돌 열애설 확산") == []
    assert issue_trends.match_keywords("대통령 탄핵 국회 표결") == []
    assert issue_trends.match_keywords("음주운전 사고 검찰 수사") == []
    assert issue_trends.match_keywords("프로야구 개막전") == []
    assert issue_trends.is_excluded("배우 결별 스캔들")
    assert issue_trends.allowed_keyword("전기요금") and issue_trends.allowed_keyword("청약")
    assert not issue_trends.allowed_keyword("미스터트롯4")
    assert not issue_trends.allowed_keyword("서장훈")


def test_extract_issue_keywords_merges_sources_and_gnews_title_matches():
    sources = {
        "daum_trend": {"items": [
            {"rank": 1, "keyword": "연말정산", "category": "생활", "topics": []},
            {"rank": 2, "keyword": "아이돌 열애", "category": "연예", "topics": []},
        ]},
        "google_trends": {"matched": [
            {"title": "서장훈", "topics": ["출산"], "news_title": "서장훈 분노"},
            {"title": "전기요금 인상", "topics": ["전기요금"], "news_title": "전기요금"},
        ]},
        "gnews_topics": {"items": [
            {"topic": "business", "title": "연말정산 환급금 확대 발표", "keywords": ["연말정산", "환급"],
             "link": "https://news.google.com/rss/articles/1", "date": "2026-12-24", "media": "테스트일보"},
            {"topic": "business", "title": "대통령 탄핵 정국 국회 충돌", "keywords": [],
             "link": "https://news.google.com/rss/articles/2", "date": "2026-12-24", "media": "테스트일보"},
        ]},
    }
    ranked = issue_trends.extract_issue_keywords(sources)
    kws = [c["keyword"] for c in ranked]
    assert kws and kws[0] == "연말정산"
    assert "전기요금 인상" in kws or "전기요금" in kws
    assert "아이돌 열애" not in kws and "서장훈" not in kws and "출산" not in kws
    assert "탤런트" not in kws
    top = ranked[0]
    assert top["score"] > 0 and "daum" in top["origins"]


def test_collect_keyword_articles_uses_free_google_news_search_rss_and_filters(monkeypatch):
    rss = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>
      <item><title>연말정산 환급 확대 - 테스트일보</title><link>https://news.google.com/rss/articles/1</link>
        <pubDate>Thu, 24 Dec 2026 12:00:00 GMT</pubDate><source url="https://a.kr">테스트일보</source></item>
      <item><title>아이돌 열애설 - 연예매체</title><link>https://news.google.com/rss/articles/2</link>
        <pubDate>Thu, 24 Dec 2026 12:00:00 GMT</pubDate><source url="https://b.kr">연예매체</source></item>
      <item><title>직장인 연말정산 꿀팁 - 테스트뉴스</title><link>https://news.google.com/rss/articles/3</link>
        <pubDate>Wed, 23 Dec 2026 12:00:00 GMT</pubDate><source url="https://c.kr">테스트뉴스</source></item>
    </channel></rss>""".encode("utf-8")
    seen = {}

    def fake_fetch(url, timeout=25):
        seen["url"] = url
        return {"ok": True, "status": 200, "body": rss, "text": "", "content_type": "application/xml"}

    monkeypatch.setattr(issue_trends, "fetch", fake_fetch)
    out = issue_trends.collect_keyword_articles("연말정산")
    assert "news.google.com/rss/search?" in seen["url"] and "hl=ko" in seen["url"] and "ceid=KR%3Ako" in seen["url"]
    titles = [a["title"] for a in out["articles"]]
    assert "연말정산 환급 확대" in titles and "직장인 연말정산 꿀팁" in titles
    assert all("열애설" not in t for t in titles)  # 연예·가십 제외
    assert out["articles"][0]["media"] == "테스트일보" and out["articles"][0]["date"] == "2026-12-24"


def test_life_weighting_puts_life_terms_above_market_and_industry_tech():
    # 생활 밀착 카테고리(1.0)
    assert issue_trends.life_profile("연말정산") == (1.0, "세금·환급")
    assert issue_trends.life_profile("전기요금 인상") == (1.0, "공과금·요금")
    assert issue_trends.life_profile("건강보험료")[0] == 1.0
    assert issue_trends.life_profile("국민연금")[0] == 1.0
    assert issue_trends.life_profile("한파 위기경보 주의 격상") == (1.0, "생활안전·날씨")
    # 증시·금융 시장(0.2) < 산업·기술(0.12)은 후순위로 낮춰 둔다(삭제는 안 함)
    w_life, _ = issue_trends.life_profile("전기요금")
    w_market, cat_market = issue_trends.life_profile("코스피")
    w_tech, cat_tech = issue_trends.life_profile("반도체")
    assert cat_market == "증시·금융" and w_market == 0.2
    assert cat_tech == "산업·기술" and w_tech == 0.12
    assert w_life > w_market > w_tech
    for tech in ("SK하이닉스", "삼성전자", "비트코인", "AI", "로봇", "데이터", "아이폰"):
        assert issue_trends.allowed_keyword(tech)  # 완전 삭제하지는 않는다
        assert issue_trends.life_profile(tech)[1] == "산업·기술"


def test_extract_issue_keywords_ranks_life_keywords_above_tech_despite_news_volume():
    items = [
        {"topic": "technology", "title": f"AI 반도체 투자 확대 {i}차", "keywords": ["AI", "반도체"],
         "link": f"https://news.google.com/rss/articles/t{i}", "date": "2026-12-25", "media": "테크일보"}
        for i in range(8)
    ]
    items.append({"topic": "business", "title": "국민연금 내년 투자 상한 축소", "keywords": ["국민연금"],
                  "link": "https://news.google.com/rss/articles/l1", "date": "2026-12-25", "media": "테스트일보"})
    items.append({"topic": "business", "title": "내년 실손보험료 평균 9.2% 오른다", "keywords": ["실손보험"],
                  "link": "https://news.google.com/rss/articles/l2", "date": "2026-12-25", "media": "테스트일보"})
    ranked = issue_trends.extract_issue_keywords({"gnews_topics": {"items": items}})
    kws = [c["keyword"] for c in ranked]
    # 뉴스 건수는 산업·기술이 4배 많아도 생활 밀착 키워드가 먼저 온다
    assert set(kws[:2]) == {"국민연금", "실손보험"}
    assert kws.index("AI") > 1 and kws.index("반도체") > 1
    by_kw = {c["keyword"]: c for c in ranked}
    assert by_kw["국민연금"]["life_score"] == 1.0 and by_kw["반도체"]["life_score"] == 0.12
    assert by_kw["국민연금"]["score"] > by_kw["반도체"]["score"]


def test_realtime_traffic_signals_outweigh_news_frequency():
    assert issue_trends._daum_points(3) == 10.0 and issue_trends._daum_points(15) == 3.0
    assert issue_trends._trends_points("20000+") == 9.0
    assert issue_trends._trends_points("1000+") == 5.0
    assert issue_trends._trends_points("") == 4.0
    sources = {
        "daum_trend": {"items": [
            {"rank": 3, "keyword": "전기요금 인상", "category": "경제", "topics": []},
            {"rank": 40, "keyword": "가스요금", "category": "경제", "topics": []},
        ]},
        "google_trends": {"matched": [
            {"title": "국민연금", "traffic": "1000+", "topics": [], "news_title": ""},
            {"title": "연말정산", "traffic": "20000+", "topics": [], "news_title": ""},
        ]},
        "gnews_topics": {"items": [
            {"topic": "technology", "title": f"AI 반도체 로봇 확산 {i}", "keywords": ["AI", "반도체", "로봇"],
             "link": f"https://news.google.com/rss/articles/x{i}", "date": "2026-12-25", "media": "테크일보"}
            for i in range(10)
        ]},
    }
    ranked = issue_trends.extract_issue_keywords(sources)
    kws = [c["keyword"] for c in ranked]
    assert kws[:3] == ["전기요금 인상", "연말정산", "국민연금"]
    by_kw = {c["keyword"]: c for c in ranked}
    assert by_kw["전기요금 인상"]["score"] == 10.0
    assert by_kw["연말정산"]["score"] == 9.0
    # 기사 10건짜리 기술 키워드보다 순위가 낮은 실시간 순위 40위 생활 키워드
    assert kws.index("가스요금") < kws.index("AI") and kws.index("가스요금") < kws.index("반도체")
    assert by_kw["AI"]["score"] < 1.0


def test_market_noise_earnings_and_index_recaps_are_not_picked(monkeypatch):
    assert issue_trends.is_market_noise("코스피, 0.44% 오른 5,246.43에 마감…코스닥은 0.45% 하락")
    assert issue_trends.is_market_noise("뉴욕증시, 미-중 무역휴전 연장에 상승 출발")
    assert issue_trends.is_market_noise("삼성전자 4분기 영업이익 실적 발표")
    # 생활 키워드가 함께 있으면 생활 기사로 본다
    assert not issue_trends.is_market_noise("삼성전자 배당 많이 나온다고 좋아했다가 건보료 폭탄 맞은 60대")
    assert not issue_trends.is_market_noise("내년 실손보험료 평균 9.2% 오른다")
    # 제목 매칭: '현물가격' 속 '물가'는 오탐
    assert "물가" not in issue_trends.match_keywords("서버용 DDR5 메모리 현물가격, 고점 대비 40% 하락")
    assert any("물가" in kw for kw in issue_trends.match_keywords("11월 소비자물가 2.4% 상승"))

    src = {"gnews_topics": {"items": [
        {"topic": "business", "title": "코스피, 0.44% 오른 5,246.43에 마감…코스닥은 0.45% 하락",
         "keywords": ["코스피", "코스닥"], "link": "https://news.google.com/rss/articles/m1",
         "date": "2026-12-25", "media": "테스트일보"},
        {"topic": "business", "title": "내년 실손보험료 평균 9.2% 오른다", "keywords": ["실손보험"],
         "link": "https://news.google.com/rss/articles/l1", "date": "2026-12-25", "media": "테스트일보"},
    ]}}
    kws = [c["keyword"] for c in issue_trends.extract_issue_keywords(src)]
    assert "실손보험" in kws and "코스피" not in kws and "코스닥" not in kws

    rss = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>
      <item><title>코스피, 0.44% 오른 5,246.43에 마감…코스닥은 0.45% 하락 - 테스트일보</title>
        <link>https://news.google.com/rss/articles/m1</link><pubDate>Thu, 25 Dec 2026 09:00:00 GMT</pubDate>
        <source url="https://a.kr">테스트일보</source></item>
      <item><title>내년 실손보험료 평균 9.2% 오른다 - 테스트일보</title>
        <link>https://news.google.com/rss/articles/l1</link><pubDate>Thu, 25 Dec 2026 09:00:00 GMT</pubDate>
        <source url="https://a.kr">테스트일보</source></item>
    </channel></rss>""".encode("utf-8")

    def fake_fetch(url, timeout=25):
        return {"ok": True, "status": 200, "body": rss, "text": "", "content_type": "application/xml"}

    monkeypatch.setattr(issue_trends, "fetch", fake_fetch)
    out = issue_trends.collect_keyword_articles("실손보험")
    titles = [a["title"] for a in out["articles"]]
    assert "내년 실손보험료 평균 9.2% 오른다" in titles
    assert all("코스피" not in t for t in titles)


def test_run_all_registers_expanded_official_sources_and_issue_trends():
    src = (REPO / "scripts" / "collectors" / "run_all.py").read_text(encoding="utf-8")
    for needle in ("expanded.collect_all_by_key", "gnews_topics", "issue_trends.collect_issue_trends"):
        assert needle in src
    keys = set(expanded.collect_all_by_key().keys())
    for key in ("bok_press", "moel_notice", "mss_biz", "mois_press", "mofe_press", "mfds_press",
                "kca_press", "consumer24_food", "molit_press", "fsc_press", "fss_alert", "nts_press",
                "ftc_press", "motie_press", "nhis_press", "nps_press", "kostat_press", "ulsan_press",
                "bizinfo_biz", "kstartup_biz"):
        assert key in keys, key


# ---------------------------------------------------------------------------
# 2026-12-27 강화: 3단계 이슈 발굴(앵커 검색·trendspyg 관련 질의·자동완성 롱테일) + 오탐 차단
# ---------------------------------------------------------------------------

KST = timezone(timedelta(hours=9))


def _anchor_rss(items) -> bytes:
    """[(title, media, datetime)] → Google News RSS bytes."""
    chunks = []
    for i, (title, media, dt) in enumerate(items):
        chunks.append(
            f"<item><title>{saxutils.escape(title)} - {saxutils.escape(media)}</title>"
            f"<link>https://news.google.com/rss/articles/anchor{i}</link>"
            f"<pubDate>{format_datetime(dt)}</pubDate>"
            f"<source url=\"https://{media}.example\">{saxutils.escape(media)}</source></item>")
    return ("<?xml version=\"1.0\" encoding=\"UTF-8\"?><rss version=\"2.0\"><channel>"
            + "".join(chunks) + "</channel></rss>").encode("utf-8")


def test_keyword_boundary_filters_prevent_substring_false_positives():
    # 스포츠 '공격포인트' → 생활 '포인트' 오탐 차단
    assert "포인트" not in issue_trends.match_keywords("공격포인트를 기록했다")
    # '[부고] …금융정보사업본부' → '금융' 오탐 차단 + 부고 기사 자체 제외
    obit = "[부고] 김철수 한국금융정보사업본부장 별세"
    assert issue_trends.is_excluded(obit)
    assert issue_trends.match_keywords(obit) == []
    # 영문 'AIoT' 속 'AI' 오탐 차단, 독립된 'AI'는 그대로 매칭
    assert "AI" not in issue_trends.match_keywords("강원랜드 AIoT 스마트 리조트")
    assert "AI" in issue_trends.match_keywords("AI 반도체 투자 확대")
    assert "5G" in issue_trends.match_keywords("5G 요금제 개편")
    # 신문사 이름은 키워드로 채택하지 않는다
    assert issue_trends.match_keywords("한국경제") == []
    assert not issue_trends.allowed_keyword("한국경제")
    # 정상 생활 키워드 매칭은 유지
    kws = issue_trends.match_keywords("국민연금 사칭 피싱 메일 주의")
    assert "국민연금" in kws


def test_anchor_news_search_tallies_fresh_keywords_and_cuts_pr_broad_noise(monkeypatch):
    now = datetime(2026, 12, 27, 14, 0, tzinfo=KST)
    fresh = now - timedelta(hours=2)
    old = now - timedelta(hours=60)

    def make_rss(group: str) -> bytes:
        if group == "날씨·안전":
            return _anchor_rss([
                ("최강 한파·서해안 폭설 이어져", "연합뉴스TV", fresh),
                ("한파특보 해제…오후부터 폭설", "연합뉴스", fresh),
                ("한파에 폭설까지, 도로 결빙 주의", "연합뉴스", fresh),
                ("인천 옹진에 대설주의보", "연합뉴스", fresh),
                ("제주 산지에 대설주의보", "연합뉴스", fresh),
            ])
        if group == "공과금·요금":
            return _anchor_rss([
                ("삼성전자, 히트펌프 난방으로 전기요금 절감", "전자신문", fresh),
                ("삼성전자 난방 신제품 출시", "테크일보", fresh),
                ("도시가스 요금 인하 발표", "테스트일보", fresh),  # 1건뿐 → 최신 2건 미달로 컷
            ])
        if group == "보험·연금·복지":
            return _anchor_rss([
                ("지역 지원금 지급 발표", "지역신문", fresh),
                ("지원금 신청 시작", "지역신문", fresh),
                ("지원금 확대 발표", "지역신문", fresh),
                ("[부고] 김철수 한국금융정보사업본부장", "테스트일보", fresh),
                ("공격포인트 신기록", "스포츠일보", fresh),
            ])
        if group == "세금·환급":
            return _anchor_rss([
                ("연말정산 세액공제 달라진 점", "테스트일보", fresh),
                ("연말정산 환급금 1월 지급", "테스트일보", fresh),
                ("작년 연말정산 환급금 정리 기사", "테스트일보", old),
            ])
        return _anchor_rss([("상품권 할인 판매", "테스트일보", fresh),
                            ("상품권 사용처 확대", "테스트일보", fresh)])

    seen_urls: list[str] = []

    def fake_fetch(url, timeout=25):
        seen_urls.append(url)
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["q"][0]
        group = next(g for g, terms in issue_trends.ANCHOR_GROUPS.items() if terms[0] in q)
        return {"ok": True, "status": 200, "body": make_rss(group), "text": "",
                "content_type": "application/xml"}

    monkeypatch.setattr(issue_trends, "fetch", fake_fetch)
    out = issue_trends.collect_anchor_news_search(now=now)
    assert out["status"] == "ok" and len(seen_urls) == len(issue_trends.ANCHOR_GROUPS)
    for url in seen_urls:
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["q"][0]
        assert q.startswith("(") and " OR " in q and q.endswith("when:2d")
    kws = {k["keyword"]: k for k in out["keywords"]}
    # 24시간 이내 기사가 2건 이상인 생활 키워드가 잡힌다
    assert {"한파", "폭설", "주의보", "연말정산", "상품권"} <= set(kws)
    assert "세액공제" not in kws  # 최신 기사 1건뿐이라 최소 건수(2건) 미달로 컷
    assert kws["한파"]["fresh_count"] == 3 and kws["한파"]["fresh_ratio"] == 1.0
    # PR·브랜드 기사(삼성전자)로만 채워진 '난방'은 컷
    assert "난방" not in kws
    # 오래된 기사가 섞였어도 최신 24시간 비중 35% 이상이면 남는다(폭설은 날씨 그룹 최신 기사만)
    assert kws["폭설"]["fresh_ratio"] == 1.0
    assert kws["연말정산"]["fresh_count"] == 2 and kws["연말정산"]["count"] == 3
    # 최신 1건뿐인 도시가스·환급은 최소 건수 미달로 컷
    assert "도시가스" not in kws and "환급" not in kws
    # 부고·공격포인트 오탐은 없다
    assert "금융" not in kws and "포인트" not in kws
    # 광범위 우산 단어 '지원금'은 잡혀도 점수가 크게 낮다
    assert "지원금" in kws
    assert kws["지원금"]["score"] < kws["한파"]["score"]
    assert kws["지원금"]["score"] <= 0.25 * issue_trends.ANCHOR_MAX_POINTS + 1e-6


def test_anchor_news_search_continues_when_a_group_request_fails(monkeypatch):
    now = datetime(2026, 12, 27, 14, 0, tzinfo=KST)
    fresh = now - timedelta(hours=1)

    def fake_fetch(url, timeout=25):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["q"][0]
        if "한파" in q:
            return {"ok": False, "status": 503, "body": b"", "text": "", "error": "HTTP 503"}
        return {"ok": True, "status": 200,
                "body": _anchor_rss([("상품권 사용처 확대", "테스트일보", fresh),
                                     ("상품권 할인 판매", "테스트일보", fresh)]),
                "text": "", "content_type": "application/xml"}

    monkeypatch.setattr(issue_trends, "fetch", fake_fetch)
    out = issue_trends.collect_anchor_news_search(now=now)
    assert out["status"] == "ok" and out["errors"]
    assert any(k["keyword"] == "상품권" for k in out["keywords"])
    assert out["groups"]["날씨·안전"]["items"] == 0


def test_expand_related_queries_skips_429_seed_and_filters_rising_noise(monkeypatch):
    def fake_explore(seed, *, geo="KR", timeframe="now 7-d", max_retries=2, retry_wait=3.0):
        if seed == "한파":
            raise RuntimeError("429 Too Many Requests: quota exceeded")
        if seed == "폭설":
            raise TimeoutError("timed out")
        return {
            "related_queries": {
                "top": [{"query": "실손 보험 청구", "value": 100, "formatted_value": "100"},
                        {"query": "실손보험 알려줘", "value": 50, "formatted_value": "50"}],
                "rising": [{"query": "실손보험 인상", "value": 150, "formatted_value": "+150%"},
                           {"query": "실손보험 2019년 최저임금", "value": 100, "formatted_value": "100"},
                           {"query": "가" * 31, "value": 100, "formatted_value": "100"},
                           {"query": "연말정산에 대해 알려줘", "value": 100, "formatted_value": "100"},
                           {"query": "한파 언제 까지", "value": 100, "formatted_value": "Breakout"}],
            },
            "interest_over_time": [{"value": 10}] * 30 + [{"value": 30}] * 24,
        }

    monkeypatch.setattr(issue_trends, "_load_trends_explore", lambda: fake_explore)
    out = issue_trends.expand_related_queries(["한파", "폭설", "실손보험"], today="2026-12-27")
    assert out["available"] is True and out["ok"] == 1 and out["fail"] == 2
    assert out["items"]["한파"]["ok"] is False and "429" in out["items"]["한파"]["error"]
    assert out["items"]["폭설"]["ok"] is False and "timed out" in out["items"]["폭설"]["error"]
    ok = out["items"]["실손보험"]
    assert ok["ok"] is True
    assert [r["query"] for r in ok["top"]] == ["실손 보험 청구"]
    rising = [r["query"] for r in ok["rising"]]
    assert "실손보험 인상" in rising
    assert "한파 언제까지" in rising  # 구글 트렌드의 '언제 까지' 공백 보정
    assert all("알려줘" not in q and "2019" not in q and len(q) <= 30 for q in rising)
    assert ok["surge_24h"] == 3.0


def test_expand_related_queries_without_trendspyg_returns_safe_fallback(monkeypatch):
    monkeypatch.setattr(issue_trends, "_load_trends_explore", lambda: None)
    out = issue_trends.expand_related_queries(["한파", "폭설"])
    assert out["available"] is False and out["ok"] == 0 and out["fail"] == 0
    assert all(v["ok"] is False for v in out["items"].values())
    assert "trendspyg" in out["error"]


def test_longtail_noise_filter_rejects_sentence_past_years_and_long_strings():
    assert issue_trends.is_noise_longtail("연말정산 월세 세액공제 신청 방법", today="2026-12-27") is False
    assert issue_trends.is_noise_longtail("2027 최저임금", today="2026-12-27") is False
    assert issue_trends.is_noise_longtail("연말정산에 대해 알려줘", today="2026-12-27") is True
    assert issue_trends.is_noise_longtail("2019년 최저임금", today="2026-12-27") is True
    assert issue_trends.is_noise_longtail("가" * 31, today="2026-12-27") is True
    assert issue_trends.is_noise_longtail("pce cpi index", today="2026-12-27") is True  # 한글 없음
    assert issue_trends.is_noise_longtail("한파 주의보?") is True
    assert issue_trends.is_noise_longtail("창 을 던져 물리 피해 를 입 힙니다") is True  # 문장형 잡문
    assert issue_trends.has_search_intent("실손보험 4세대 5세대 차이") is True
    assert issue_trends.has_search_intent("한파") is False


def test_collect_autocomplete_parses_engines_filters_intent_and_handles_bad_utf8(monkeypatch):
    def fake_fetch(url, timeout=8):
        if "ac.search.naver.com" in url:
            body = json.dumps({"items": [[["연말정산 환급금 조회"], ["연말정산 부양가족 기준"]]]},
                              ensure_ascii=False).encode("utf-8")
        elif "duckduckgo.com" in url:
            body = (json.dumps([{"phrase": "한파 주의보 기준"}], ensure_ascii=False).encode("utf-8") + b"\xff\xfe")
        else:  # google·youtube
            body = json.dumps(["q", ["연말정산 월세 세액공제 신청 방법", "연말정산 미리보기"]],
                              ensure_ascii=False).encode("utf-8")
        return {"ok": True, "status": 200, "body": body, "text": ""}

    monkeypatch.setattr(issue_trends, "fetch", fake_fetch)
    out = issue_trends.collect_autocomplete(["연말정산"], today="2026-12-27")
    assert out["engines"]["google"]["ok"] == 1 and out["engines"]["naver"]["ok"] == 1
    assert out["engines"]["youtube"]["ok"] == 1 and out["engines"]["ddg"]["ok"] == 1
    kws = [x["keyword"] for x in out["longtails"]]
    assert "연말정산 월세 세액공제 신청 방법" in kws
    assert "연말정산 부양가족 기준" in kws and "연말정산 환급금 조회" in kws
    assert "연말정산 미리보기" not in kws  # 의도 표현이 없는 자동완성은 롱테일에서 제외
    # 깨진 UTF-8 응답이어도 예외 없이 안전하게 처리하고, 깨진 항목은 버린다
    assert out["by_seed"]["연말정산"]["ddg"]["ok"] is True
    assert all("\ufffd" not in s for s in out["by_seed"]["연말정산"]["ddg"]["suggestions"])


def test_collect_issue_trends_links_longtails_to_adopted_keywords(monkeypatch):
    anchor = {"status": "ok", "raw_count": 10, "kept_count": 1,
              "groups": {"날씨·안전": {"items": 5, "today_items": 5, "top_keywords": ["한파"]}},
              "keywords": [{"keyword": "한파", "score": 1.7, "fresh_count": 39, "count": 40,
                            "groups": ["날씨·안전"],
                            "samples": [{"title": "한파", "link": "https://news.google.com/rss/articles/x",
                                         "date": "2026-12-27", "media": "테스트일보"}]}],
              "errors": []}
    monkeypatch.setattr(issue_trends, "collect_anchor_news_search", lambda **kw: anchor)
    monkeypatch.setattr(
        issue_trends, "expand_related_queries",
        lambda seeds, **kw: {"available": True, "ok": 0, "fail": len(seeds), "skipped": 0, "sec": 0.1,
                             "error": "", "items": {s: {"ok": False, "top": [], "rising": [],
                                                       "surge_24h": 0.0, "error": "429"} for s in seeds}})
    monkeypatch.setattr(
        issue_trends, "collect_autocomplete",
        lambda seeds, **kw: {"seeds": list(seeds), "engines": {}, "longtail_count": 1, "longtails": [],
                             "by_seed": {s: {"google": {"ok": True, "suggestions": ["한파 주의보 발령 기준"],
                                                          "error": ""}} for s in seeds}})
    arts = [{"title": f"한파 기사 {i}", "media": "테스트일보", "date": "2026-12-27",
             "link": f"https://news.google.com/rss/articles/a{i}"} for i in range(1, 4)]
    monkeypatch.setattr(issue_trends, "collect_keyword_articles",
                        lambda kw, **kwargs: {"keyword": kw, "search_url": "https://news.google.com/rss/search?q=" + kw,
                                             "http": 200, "articles": arts, "count": 3, "error": ""})
    monkeypatch.setattr(issue_trends, "fetch_official_criteria", lambda *a, **k: [])
    sources = {"gnews_topics": {"items": [
        {"topic": "business", "title": "한파에 전기요금 부담 커져", "keywords": ["한파", "전기요금"],
         "link": "https://news.google.com/rss/articles/l1", "date": "2026-12-27", "media": "테스트일보"}]}}
    out = issue_trends.collect_issue_trends(sources, today="2026-12-27")
    assert out["status"] == "ok" and out["keywords"]
    first = out["keywords"][0]
    assert first["keyword"] == "한파"
    assert first["longtails"] == ["한파 주의보 발령 기준"]
    assert out["longtail_keywords"][0]["keyword"] == "한파 주의보 발령 기준"
    assert out["anchor_search"]["kept_count"] == 1
    assert out["related_queries"]["fail"] >= 1
    assert out["candidates"][0]["keyword"] == "한파"
    assert isinstance(out["candidates"][0]["search_bonus"], float)
    assert out["keywords"][0]["longtail_facts"]["status"] == "ok"  # 롱테일 질의 보강 조회
    json.dumps(out, ensure_ascii=False)  # collected JSON으로 저장 가능해야 한다


# ---------------------------------------------------------------------------
# 2026-12-27: 롱테일 검색 질문 팩트 자동 보강(질문 직답 수치·조건)
# ---------------------------------------------------------------------------

KMA_STANDARD_HTML = """<table><tbody>
<tr><th>종류</th><th>주의보</th><th>경보</th></tr>
<tr><td scope="row">한파</td><td>10월~4월 사이의 기간 중에 다음 각 호의 어느 하나에 해당하는 경우<br>
① 아침 최저기온이 전날보다 10℃ 이상 하강하여 3℃ 이하이면서 평년값보다 3℃ 이상 낮을 것으로 예상될 때<br>
② 아침 최저기온 -12℃ 이하가 2일 이상 지속될 것으로 예상될 때</td>
<td>① 아침 최저기온이 전날보다 15℃ 이상 하강하여 3℃ 이하이면서 평년값보다 3℃ 이상 낮을 것으로 예상될 때<br>
② 아침 최저기온 -15℃ 이하가 2일 이상 지속될 것으로 예상될 때</td></tr>
<tr><td scope="row">황사</td><td>-</td><td>1시간 평균 미세먼지 농도 800㎍/㎥ 이상이 2시간 이상 지속될 것으로 예상될 때</td></tr>
</tbody></table>"""


def test_parse_warning_criteria_rows_extracts_wolbo_and_gyeongbo():
    rows = issue_trends.parse_warning_criteria_rows(KMA_STANDARD_HTML)
    assert set(rows) == {"한파", "황사"}
    assert "-12℃" in rows["한파"]["주의보"] and "2일 이상" in rows["한파"]["주의보"]
    assert "-15℃" in rows["한파"]["경보"]
    assert "주의보" not in rows["황사"] and "800㎍" in rows["황사"]["경보"]
    assert issue_trends.parse_warning_criteria_rows("<html>no table</html>") == {}


def test_supplement_longtail_facts_adds_official_criteria_and_answer_news(monkeypatch):
    issue_trends._OFFICIAL_PAGE_CACHE.clear()
    queries: list[str] = []

    def fake_articles(kw, **kwargs):
        queries.append(kw)
        return {"keyword": kw, "search_url": "https://news.google.com/rss/search?q=" + kw, "http": 200,
                "count": 3, "error": "",
                "articles": [
                    {"title": "한파주의보 기준 정리", "media": "테스트일보", "date": "2026-12-26",
                     "link": "https://news.google.com/rss/articles/n1"},
                    {"title": "서울 영하권 추위", "media": "테스트뉴스", "date": "2026-12-25",
                     "link": "https://news.google.com/rss/articles/n2"}]}

    def fake_fetch(url, **kwargs):
        assert "weather.go.kr" in url
        return {"ok": True, "status": 200, "text": KMA_STANDARD_HTML, "body": KMA_STANDARD_HTML.encode("utf-8")}

    monkeypatch.setattr(issue_trends, "collect_keyword_articles", fake_articles)
    monkeypatch.setattr(issue_trends, "fetch", fake_fetch)
    out = issue_trends.supplement_longtail_facts("한파", ["한파주의보 기준", "한파 경보", "한파 세번째"],
                                                  today="2026-12-27")
    assert queries == ["한파주의보 기준", "한파 경보"]  # 대표 롱테일 최대 2개만 추가 조회
    assert out["status"] == "ok"
    assert out["official"] and out["official"][0]["kind"] == "한파"
    assert "-12℃" in out["official"][0]["criteria"]["주의보"]
    assert out["news"] and out["news"][0]["query"] == "한파주의보 기준"
    assert out["news"][0]["title"] == "한파주의보 기준 정리"  # 답 힌트 제목이 먼저 온다
    assert len([n for n in out["news"] if n["link"] == "https://news.google.com/rss/articles/n2"]) <= 1
    json.dumps(out, ensure_ascii=False)


def test_supplement_longtail_facts_is_safe_when_everything_fails(monkeypatch):
    issue_trends._OFFICIAL_PAGE_CACHE.clear()
    monkeypatch.setattr(issue_trends, "collect_keyword_articles",
                        lambda kw, **k: {"error": "HTTP 429", "articles": []})
    monkeypatch.setattr(issue_trends, "fetch", lambda url, **k: {"ok": False, "status": 500, "error": "HTTP 500"})
    out = issue_trends.supplement_longtail_facts("한파", ["한파주의보 기준"], today="2026-12-27")
    assert out["status"] == "empty" and out["official"] == [] and out["news"] == []
    assert out["errors"]  # 실패 원인은 남기되 예외 없이 진행
    issue_trends._OFFICIAL_PAGE_CACHE.clear()
