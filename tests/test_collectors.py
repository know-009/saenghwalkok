# -*- coding: utf-8 -*-
"""수집기 파서·비밀값 마스킹 오프라인 테스트."""
import sys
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
