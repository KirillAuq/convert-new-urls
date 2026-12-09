"""Tests for metadata fetching."""

from unittest.mock import MagicMock, patch

import requests

from scripts.metadata import (
    PageMetadata,
    count_words,
    fetch_metadata_bulk,
    fetch_metadata_http,
    parse_html_metadata,
)

HTML = """<html><head><title>  Hello &amp; welcome
 to A/B testing </title>
<meta name="description" content="A &quot;great&quot; post about tests">
</head><body><header>Menu one two</header>
<article><h1>Heading here</h1><p>Five words in this paragraph.</p>
<script>var ignored = "many many words";</script></article>
<footer>footer words</footer></body></html>"""


def make_response(status=200, text=HTML, ctype="text/html; charset=UTF-8"):
    r = MagicMock()
    r.status_code = status
    r.text = text
    r.headers = {"Content-Type": ctype}
    return r


class TestParse:
    def test_parse_title_description_words(self):
        title, desc, words = parse_html_metadata(HTML)
        assert title == "Hello & welcome to A/B testing"
        assert desc == 'A "great" post about tests'
        assert words == 7  # "Heading here" + "Five words in this paragraph"

    def test_og_description_fallback(self):
        _, desc, _ = parse_html_metadata(
            '<head><meta property="og:description" content="OG text"></head><body>x</body>')
        assert desc == "OG text"

    def test_no_title(self):
        title, desc, words = parse_html_metadata("<html><body><p>one two</p></body></html>")
        assert title is None and desc is None and words == 2

    def test_count_words_without_body(self):
        assert count_words("just text") is None


class TestFetchHttp:
    def test_success(self):
        session = MagicMock()
        session.get.return_value = make_response()
        meta = fetch_metadata_http("https://x/blog/a", session=session)
        assert meta.title == "Hello & welcome to A/B testing"
        assert meta.status_code == 200
        assert meta.ok

    def test_retries_then_succeeds(self):
        session = MagicMock()
        session.get.side_effect = [
            requests.ConnectionError("boom"),
            make_response(status=503),
            make_response(),
        ]
        sleeps = []
        meta = fetch_metadata_http("https://x/blog/a", session=session, sleep=sleeps.append)
        assert meta.title is not None
        assert session.get.call_count == 3
        assert len(sleeps) == 2 and sleeps[1] > sleeps[0]

    def test_gives_up(self):
        session = MagicMock()
        session.get.side_effect = requests.Timeout("slow")
        meta = fetch_metadata_http("https://x/blog/a", session=session, retries=2, sleep=lambda s: None)
        assert not meta.ok
        assert session.get.call_count == 2

    def test_404_not_retried(self):
        session = MagicMock()
        session.get.return_value = make_response(status=404, text="nope")
        meta = fetch_metadata_http("https://x/blog/a", session=session, sleep=lambda s: None)
        assert meta.status_code == 404 and meta.title is None
        assert session.get.call_count == 1


class TestBulk:
    def test_http_bulk(self):
        urls = [f"https://x/blog/{i}" for i in range(5)]
        with patch("scripts.metadata.fetch_metadata_http",
                   side_effect=lambda u, session=None: PageMetadata(url=u, title=f"T {u}")):
            results = fetch_metadata_bulk(urls, source="http", workers=3)
        assert set(results) == set(urls)
        assert results[urls[2]].title == "T https://x/blog/2"

    def test_dataforseo_falls_back_to_http(self):
        from scripts.dataforseo import DataForSEOError
        client = MagicMock()
        client.instant_page.side_effect = DataForSEOError("down")
        with patch("scripts.metadata.fetch_metadata_http",
                   return_value=PageMetadata(url="u", title="via http")):
            results = fetch_metadata_bulk(["u"], source="dataforseo", client=client)
        assert results["u"].title == "via http"

    def test_dataforseo_used_when_ok(self):
        client = MagicMock()
        client.instant_page.return_value = PageMetadata(url="u", title="via dfs", source="dataforseo")
        results = fetch_metadata_bulk(["u"], source="auto", client=client)
        assert results["u"].source == "dataforseo"

    def test_auto_without_creds_uses_http(self, monkeypatch):
        monkeypatch.delenv("DATAFORSEO_LOGIN", raising=False)
        monkeypatch.delenv("DATAFORSEO_PASSWORD", raising=False)
        with patch("scripts.metadata.fetch_metadata_http",
                   return_value=PageMetadata(url="u", title="x")) as m:
            fetch_metadata_bulk(["u"], source="auto")
        assert m.called
