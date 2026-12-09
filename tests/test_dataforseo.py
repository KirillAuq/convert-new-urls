"""Tests for the DataForSEO client (no network)."""

from unittest.mock import MagicMock, patch

import pytest
import requests

from scripts.dataforseo import (
    DataForSEOClient,
    DataForSEOError,
    build_robots_txt,
    format_progress,
)


@pytest.fixture
def client():
    return DataForSEOClient(login="l", password="p")


def resp(json_data=None, status=200):
    r = MagicMock()
    r.status_code = status
    r.json.return_value = json_data
    if status >= 400:
        r.raise_for_status.side_effect = requests.HTTPError(f"{status}", response=r)
    return r


OK = {"status_code": 20000, "tasks": []}


class TestRetries:
    def test_retries_timeout_then_ok(self, client):
        client.session.request = MagicMock(side_effect=[requests.ReadTimeout("t"), resp(OK)])
        with patch("scripts.dataforseo.time.sleep") as sl:
            data = client._request("POST", "/x")
        assert data == OK
        assert client.session.request.call_count == 2
        sl.assert_called_once()

    def test_exponential_backoff(self, client):
        client.session.request = MagicMock(side_effect=[resp(status=503)] * 3 + [resp(OK)])
        with patch("scripts.dataforseo.time.sleep") as sl:
            client._request("POST", "/x")
        delays = [c.args[0] for c in sl.call_args_list]
        assert delays == sorted(delays) and len(set(delays)) == 3

    def test_gives_up_after_max(self, client):
        client.session.request = MagicMock(side_effect=requests.ConnectionError("x"))
        with patch("scripts.dataforseo.time.sleep"):
            with pytest.raises(DataForSEOError):
                client._request("POST", "/x", retries=3)
        assert client.session.request.call_count == 3

    def test_auth_error_not_retried(self, client):
        client.session.request = MagicMock(return_value=resp(status=401))
        with patch("scripts.dataforseo.time.sleep"):
            with pytest.raises(DataForSEOError):
                client._request("POST", "/x")
        assert client.session.request.call_count == 1

    def test_api_error_4xxxx_not_retried(self, client):
        client.session.request = MagicMock(
            return_value=resp({"status_code": 40501, "status_message": "bad"})
        )
        with pytest.raises(DataForSEOError, match="bad"):
            client._request("POST", "/x")
        assert client.session.request.call_count == 1

    def test_default_timeout_is_long(self, client):
        client.session.request = MagicMock(return_value=resp(OK))
        client._request("POST", "/x")
        connect, read = client.session.request.call_args.kwargs["timeout"]
        assert read >= 120


class TestProgress:
    def test_format_progress_reads_crawl_status(self):
        line = format_progress({
            "crawl_progress": "in_progress",
            "crawl_status": {"pages_crawled": 42, "pages_in_queue": 7},
        })
        assert "pages crawled: 42" in line and "in queue: 7" in line

    def test_format_progress_missing(self):
        assert "pages crawled: 0" in format_progress({})

    def test_wait_for_crawl_logs_and_finishes(self, client, caplog):
        summaries = [
            {"crawl_progress": "in_progress", "crawl_status": {"pages_crawled": 5, "pages_in_queue": 9}},
            {"crawl_progress": "finished", "crawl_status": {"pages_crawled": 14, "pages_in_queue": 0}},
        ]
        client.get_task_summary = MagicMock(side_effect=summaries)
        with patch("scripts.dataforseo.time.sleep"), caplog.at_level("INFO"):
            result = client.wait_for_crawl("tid")
        assert result["crawl_progress"] == "finished"
        assert "pages crawled: 5" in caplog.text

    def test_wait_tolerates_transient_poll_errors(self, client):
        client.get_task_summary = MagicMock(side_effect=[
            DataForSEOError("blip"),
            {"crawl_progress": "finished", "crawl_status": {}},
        ])
        with patch("scripts.dataforseo.time.sleep"):
            assert client.wait_for_crawl("tid")["crawl_progress"] == "finished"


class TestCrawlTask:
    def test_robots_restricts_paths(self):
        robots = build_robots_txt(["/blog/", "/blog"])
        lines = robots.splitlines()
        assert "Disallow: /" in lines
        assert "Allow: /blog/" in lines and "Allow: /blog" in lines
        assert build_robots_txt(None) is None
        assert build_robots_txt([]) is None

    def test_task_post_includes_path_restriction(self, client):
        client._request = MagicMock(return_value={"tasks": [{"id": "abc"}]})
        task_id = client.create_crawl_task(
            "convert.com", max_crawl_pages=100,
            start_url="https://www.convert.com/blog/", path_prefixes=["/blog/"],
        )
        assert task_id == "abc"
        item = client._request.call_args.kwargs["json"][0]
        assert item["robots_txt_merge_mode"] == "override"
        assert "Allow: /blog/" in item["custom_robots_txt"]
        assert item["start_url"] == "https://www.convert.com/blog/"

    def test_resume_task_id_skips_creation(self, client):
        client.create_crawl_task = MagicMock()
        client.wait_for_crawl = MagicMock(return_value={"crawl_status": {"pages_crawled": 3}})
        client.get_pages = MagicMock(return_value=iter([]))
        list(client.crawl_domain("convert.com", task_id="existing"))
        client.create_crawl_task.assert_not_called()
        client.wait_for_crawl.assert_called_once_with("existing", timeout_minutes=45)


class TestInstantPage:
    def test_parses_item(self, client):
        client._request = MagicMock(return_value={"tasks": [{"result": [{"items": [{
            "status_code": 200,
            "meta": {"title": "T", "description": "D", "content": {"plain_text_word_count": 321}},
        }]}]}]})
        meta = client.instant_page("https://www.convert.com/blog/x/")
        assert (meta.title, meta.meta_description, meta.word_count, meta.source) == ("T", "D", 321, "dataforseo")

    def test_no_items_raises(self, client):
        client._request = MagicMock(return_value={"tasks": [{"result": [{"items": []}]}]})
        with pytest.raises(DataForSEOError):
            client.instant_page("https://x/")


def test_get_pages_reports_html_content_type(client=None):
    c = DataForSEOClient(login="l", password="p")
    c._request = MagicMock(return_value={"tasks": [{"result": [{"total_count": 1, "items": [{
        "url": "https://www.convert.com/blog/x/", "status_code": 200, "content_encoding": "gzip",
        "meta": {"title": "T", "canonical": None},
    }]}]}]})
    pages = list(c.get_pages("tid"))
    assert pages[0].content_type == "text/html"
    from scripts.normalize import should_include_url
    assert should_include_url(pages[0].url, status_code=200, content_type=pages[0].content_type, path_prefixes=["/blog/"])
