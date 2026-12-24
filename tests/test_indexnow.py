"""IndexNow 색인 핑 + 방문자 트래커 스니펫 테스트(오프라인)."""
from __future__ import annotations

import io
import json
import urllib.error
from pathlib import Path

import build as site_build
import indexnow

REPO = Path(__file__).resolve().parents[1]


class _FakeResp:
    def __init__(self, status: int, body: bytes = b""):
        self.status = status
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_indexnow_config_key_is_valid_hex():
    cfg = json.loads((REPO / "data" / "indexnow.json").read_text(encoding="utf-8"))
    key = cfg["key"]
    assert len(key) == 32 and all(c in "0123456789abcdef" for c in key)
    assert cfg["host"] == "koktip.com"
    assert cfg["key_location"] == f"https://koktip.com/{key}.txt"
    assert site_build.indexnow_key_text(REPO) == key


def test_urls_for_articles_includes_article_hub_and_home():
    arts = [
        {"ok": True, "section": "fortune", "slug": "daily-fortune-2026-12-25"},
        {"ok": True, "section": "fortune", "slug": "weekly-fortune-2026-12-25"},
        {"ok": True, "section": "schedule", "slug": "deposit-rates-top-2026-12-25"},
        {"ok": False, "section": "trend", "slug": "rejected-slug"},
    ]
    urls = indexnow.urls_for_articles(arts, "https://koktip.com/")
    assert urls[0] == "https://koktip.com/"
    assert "https://koktip.com/fortune/" in urls
    assert "https://koktip.com/schedule/" in urls
    assert "https://koktip.com/fortune/daily-fortune-2026-12-25/" in urls
    assert "https://koktip.com/trend/rejected-slug/" not in urls
    assert urls.count("https://koktip.com/fortune/") == 1


def test_submit_sends_expected_payload_and_accepts_202(monkeypatch):
    captured = {}

    def fake_urlopen(req, timeout=0):
        captured["url"] = req.full_url
        captured["body"] = json.loads(req.data.decode("utf-8"))
        captured["ctype"] = req.headers.get("Content-type")
        return _FakeResp(202, b"")

    res = indexnow.submit(
        ["https://koktip.com/", "https://koktip.com/fortune/x/", "https://evil.example.com/x/",
         "https://koktip.com/fortune/x/"],
        root=REPO, opener=fake_urlopen,
    )
    assert res["ok"] is True and res["status"] == 202 and res["sent"] == 2
    assert res["urls"] == ["https://koktip.com/", "https://koktip.com/fortune/x/"]
    assert captured["url"] == "https://api.indexnow.org/indexnow"
    body = captured["body"]
    cfg = indexnow.load_config(REPO)
    assert body["host"] == "koktip.com" and body["key"] == cfg["key"]
    assert body["keyLocation"] == cfg["key_location"]
    assert body["urlList"] == res["urls"]
    assert "application/json" in captured["ctype"].lower()


def test_submit_http_error_is_returned_not_raised():
    def fake_urlopen(req, timeout=0):
        raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {}, io.BytesIO(b"rate limited"))

    res = indexnow.submit(["https://koktip.com/"], root=REPO, opener=fake_urlopen)
    assert res["ok"] is False and res["status"] == 429 and "429" in res["error"]


def test_submit_network_error_is_returned_not_raised():
    def fake_urlopen(req, timeout=0):
        raise TimeoutError("timed out")

    res = indexnow.submit(["https://koktip.com/"], root=REPO, opener=fake_urlopen)
    assert res["ok"] is False and res["status"] is None and "TimeoutError" in res["error"]


def test_submit_without_urls_or_key_is_safe(tmp_path):
    res = indexnow.submit(["https://koktip.com/"], root=tmp_path)
    assert res["ok"] is False and res["error"] == "indexnow key missing"
    res2 = indexnow.submit(["https://other.example.com/"], root=REPO)
    assert res2["ok"] is False and res2["error"] == "no urls"
    res3 = indexnow.submit([], root=REPO)
    assert res3["ok"] is False and res3["error"] == "no urls"


def test_cli_report_skips_when_already_ok_and_records_result(monkeypatch, tmp_path, capsys):
    report = {
        "date": "2026-12-25",
        "articles": [{"ok": True, "section": "fortune", "slug": "daily-fortune-2026-12-25"}],
        "indexnow": {"ok": None, "deferred": True, "urls": []},
    }
    rp = tmp_path / "2026-12-25.json"
    rp.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    sent = {}

    def fake_submit(urls, **kw):
        sent["urls"] = urls
        return {"ok": True, "status": 200, "sent": len(urls), "urls": urls, "error": ""}

    monkeypatch.setattr(indexnow, "submit", fake_submit)
    rc = indexnow.main(["--report", str(rp)])
    assert rc == 0
    assert "https://koktip.com/fortune/daily-fortune-2026-12-25/" in sent["urls"]
    saved = json.loads(rp.read_text(encoding="utf-8"))
    assert saved["indexnow"]["ok"] is True and saved["indexnow"]["status"] == 200
    # 이미 성공 기록이 있으면 다시 보내지 않는다.
    sent.clear()
    rc2 = indexnow.main(["--report", str(rp)])
    assert rc2 == 0 and not sent
    capsys.readouterr()


def test_tracker_fragment_only_for_koktip_and_small():
    site = {"analytics": {"cloudflare_web_analytics_token": "", "tracker_url": "https://koktip-tracker.example.workers.dev/hit"}}
    html = site_build.analytics_fragment(site)
    assert 'data-koktip-tracker="1"' in html
    assert "koktip-tracker.example.workers.dev/hit" in html
    assert "koktip.com" in html and "saenghwalkok.pages.dev" not in html
    assert "sendBeacon" in html and "fetch(" in html
    assert len(html.encode("utf-8")) < 1024
    # 설정이 비어 있으면 아무것도 넣지 않는다.
    assert site_build.analytics_fragment({"analytics": {"cloudflare_web_analytics_token": ""}}) == ""


def test_ga4_fragment_uses_measurement_id_from_site_json():
    site = json.loads((REPO / "data" / "site.json").read_text(encoding="utf-8"))
    assert site["analytics"]["ga4_measurement_id"] == "G-61HXGV90TV"
    html = site_build.analytics_fragment(site)
    assert "https://www.googletagmanager.com/gtag/js?id=G-61HXGV90TV" in html
    assert "gtag('config','G-61HXGV90TV')" in html
    # 잘못된 형식은 렌더하지 않는다
    assert site_build.ga4_fragment({"analytics": {"ga4_measurement_id": "bad id"}}) == ""
    assert site_build.ga4_fragment({"analytics": {"ga4_measurement_id": "<script>"}}) == ""


def test_workflow_has_indexnow_step():
    wf = (REPO / ".github/workflows/daily-publish.yml").read_text(encoding="utf-8")
    assert "INDEXNOW_DEFER" in wf
    assert "scripts/indexnow.py" in wf
    assert "continue-on-error: true" in wf
