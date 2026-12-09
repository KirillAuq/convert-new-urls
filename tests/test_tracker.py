"""Tests for the URL tracker."""

import json
import pytest
import sys
import tempfile
from datetime import date
from pathlib import Path
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).parent.parent))

from scripts.tracker import URLTracker, TrackedURL, DayResult, RunSummary
from scripts.sitemap import SitemapURL
from scripts.metadata import PageMetadata


class TestTrackedURL:
    """Tests for TrackedURL dataclass."""
    
    def test_creation(self):
        """TrackedURL can be created with required fields."""
        url = TrackedURL(
            url="https://convert.com/page",
            first_seen="2024-01-15",
        )
        assert url.url == "https://convert.com/page"
        assert url.first_seen == "2024-01-15"
        assert url.source == "sitemap"
        assert url.title is None


class TestDayResult:
    """Tests for DayResult dataclass."""
    
    def test_creation(self):
        """DayResult can be created."""
        result = DayResult(
            date="2024-01-15",
            is_baseline=False,
            new_url_count=5,
        )
        assert result.date == "2024-01-15"
        assert result.new_url_count == 5


class TestRunSummary:
    """Tests for RunSummary dataclass."""
    
    def test_to_json_line(self):
        """Summary can be serialized to JSON."""
        summary = RunSummary(
            date="2024-01-15",
            is_baseline=False,
            new_url_count=3,
            new_urls=["https://convert.com/a", "https://convert.com/b"],
            total_seen=100,
            errors=[],
        )
        
        json_line = summary.to_json_line()
        parsed = json.loads(json_line)
        
        assert parsed["date"] == "2024-01-15"
        assert parsed["new_url_count"] == 3
        assert parsed["total_seen"] == 100
        assert len(parsed["new_urls"]) == 2


class TestURLTracker:
    """Tests for URLTracker class."""
    
    @pytest.fixture
    def temp_data_dir(self):
        """Create a temporary data directory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)
    
    @pytest.fixture
    def tracker(self, temp_data_dir):
        """Create a tracker instance with temp directory."""
        return URLTracker(
            domain="convert.com",
            data_dir=temp_data_dir,
        )
    
    def test_load_nonexistent_seen_urls(self, tracker):
        """Loading from nonexistent file results in empty dict."""
        tracker.load_seen_urls()
        assert tracker.seen_urls == {}
    
    def test_save_and_load_seen_urls(self, tracker):
        """Seen URLs can be saved and loaded."""
        tracker.seen_urls["https://convert.com/test"] = TrackedURL(
            url="https://convert.com/test",
            first_seen="2024-01-15",
            title="Test Page",
        )
        
        tracker.save_seen_urls()
        
        new_tracker = URLTracker(
            domain="convert.com",
            data_dir=tracker.data_dir,
        )
        new_tracker.load_seen_urls()
        
        assert "https://convert.com/test" in new_tracker.seen_urls
        assert new_tracker.seen_urls["https://convert.com/test"].title == "Test Page"
    
    def test_save_day_result(self, tracker):
        """Day results can be saved."""
        result = DayResult(
            date="2024-01-15",
            is_baseline=False,
            new_url_count=2,
            urls=[
                {"url": "https://convert.com/a", "first_seen": "2024-01-15"},
            ],
        )
        
        tracker.save_day_result(result)
        
        day_file = tracker.days_dir / "2024-01-15.json"
        assert day_file.exists()
        
        with open(day_file) as f:
            loaded = json.load(f)
        assert loaded["new_url_count"] == 2
    
    def test_day_exists(self, tracker):
        """day_exists correctly checks for existing days."""
        assert tracker.day_exists(date(2024, 1, 15)) is False
        
        result = DayResult(date="2024-01-15")
        tracker.save_day_result(result)
        
        assert tracker.day_exists(date(2024, 1, 15)) is True
    
    def test_update_manifest(self, tracker):
        """Manifest is updated correctly."""
        tracker.seen_urls["https://convert.com/a"] = TrackedURL(
            url="https://convert.com/a",
            first_seen="2024-01-15",
        )
        
        tracker.save_day_result(DayResult(
            date="2024-01-15",
            is_baseline=True,
            new_url_count=0,
        ))
        tracker.save_day_result(DayResult(
            date="2024-01-16",
            is_baseline=False,
            new_url_count=5,
        ))
        
        tracker.update_manifest()
        
        with open(tracker.manifest_file) as f:
            manifest = json.load(f)
        
        assert manifest["domain"] == "convert.com"
        assert manifest["total_urls"] == 1
        assert len(manifest["days"]) == 2
        assert manifest["days"][0]["date"] == "2024-01-16"
    
    def test_find_new_urls(self, tracker):
        """New URLs are correctly identified."""
        tracker.seen_urls["https://convert.com/existing"] = TrackedURL(
            url="https://convert.com/existing",
            first_seen="2024-01-14",
        )
        
        discovered = {
            "https://convert.com/existing": TrackedURL(
                url="https://convert.com/existing",
                first_seen="",
            ),
            "https://convert.com/new": TrackedURL(
                url="https://convert.com/new",
                first_seen="",
            ),
        }
        
        new_urls = tracker.find_new_urls(discovered, date(2024, 1, 15))
        
        assert len(new_urls) == 1
        assert new_urls[0].url == "https://convert.com/new"
        assert new_urls[0].first_seen == "2024-01-15"
    
    def test_merge_discoveries(self, tracker):
        """Sitemap and crawl discoveries are merged correctly."""
        sitemap_urls = {
            "https://convert.com/both": TrackedURL(
                url="https://convert.com/both",
                first_seen="",
                source="sitemap",
                lastmod="2024-01-01",
            ),
            "https://convert.com/sitemap-only": TrackedURL(
                url="https://convert.com/sitemap-only",
                first_seen="",
                source="sitemap",
            ),
        }
        
        crawl_urls = {
            "https://convert.com/both": TrackedURL(
                url="https://convert.com/both",
                first_seen="",
                source="crawl",
                title="Both Page",
                status_code=200,
            ),
            "https://convert.com/crawl-only": TrackedURL(
                url="https://convert.com/crawl-only",
                first_seen="",
                source="crawl",
                title="Crawl Page",
            ),
        }
        
        merged = tracker.merge_discoveries(sitemap_urls, crawl_urls)
        
        assert len(merged) == 3
        
        both = merged["https://convert.com/both"]
        assert both.source == "both"
        assert both.title == "Both Page"
        assert both.lastmod == "2024-01-01"
        assert both.status_code == 200
    
    @patch('scripts.tracker.crawl_sitemaps')
    def test_discover_sitemap_urls(self, mock_crawl, tracker):
        """Sitemap discovery normalizes URLs and filters by path prefix."""
        mock_crawl.return_value = [
            SitemapURL(url="https://www.convert.com/blog/post1/", lastmod="2024-01-01"),
            SitemapURL(url="https://convert.com/blog/post2", lastmod=None),
            SitemapURL(url="https://convert.com/blog/image.jpg", lastmod=None),
            SitemapURL(url="https://convert.com/about", lastmod=None),
        ]
        
        discovered = tracker.discover_sitemap_urls()
        
        assert len(discovered) == 2
        assert "https://convert.com/blog/post1" in discovered
        assert "https://convert.com/blog/post2" in discovered
        assert "image.jpg" not in str(discovered)
        assert "about" not in str(discovered)
    
    @patch('scripts.tracker.crawl_sitemaps')
    def test_run_baseline(self, mock_crawl, tracker):
        """First run creates baseline."""
        mock_crawl.return_value = [
            SitemapURL(url="https://convert.com/blog/post1", lastmod=None),
            SitemapURL(url="https://convert.com/blog/post2", lastmod=None),
        ]
        
        with patch.object(tracker, 'discover_crawl_urls', return_value={}):
            summary = tracker.run(run_date=date(2024, 1, 15))
        
        assert summary.is_baseline is True
        assert summary.new_url_count == 0
        assert summary.total_seen == 2
    
    @patch('scripts.tracker.crawl_sitemaps')
    def test_run_with_new_urls(self, mock_crawl, tracker):
        """Subsequent runs find new URLs."""
        tracker.seen_urls["https://convert.com/blog/existing"] = TrackedURL(
            url="https://convert.com/blog/existing",
            first_seen="2024-01-14",
        )
        
        mock_crawl.return_value = [
            SitemapURL(url="https://convert.com/blog/existing", lastmod=None),
            SitemapURL(url="https://convert.com/blog/new-post", lastmod=None),
        ]
        
        with patch.object(tracker, 'discover_crawl_urls', return_value={}):
            with patch.object(tracker, 'fetch_new_url_metadata'):
                summary = tracker.run(run_date=date(2024, 1, 15), force=True)
        
        assert summary.is_baseline is False
        assert summary.new_url_count == 1
        assert summary.total_seen == 2
    
    @patch('scripts.tracker.crawl_sitemaps')
    def test_run_dry_run(self, mock_crawl, tracker):
        """Dry run doesn't write files."""
        mock_crawl.return_value = [
            SitemapURL(url="https://convert.com/blog/post", lastmod=None),
        ]
        
        with patch.object(tracker, 'discover_crawl_urls', return_value={}):
            summary = tracker.run(run_date=date(2024, 1, 15), dry_run=True)
        
        assert not tracker.seen_file.exists()
        assert not tracker.manifest_file.exists()
    
    @patch('scripts.tracker.crawl_sitemaps')
    def test_run_skips_existing_day(self, mock_crawl, tracker):
        """Run skips if day already exists."""
        tracker.save_day_result(DayResult(date="2024-01-15"))
        
        summary = tracker.run(run_date=date(2024, 1, 15))
        
        assert "already processed" in summary.errors[0]
        mock_crawl.assert_not_called()


class TestDailyFlow:
    """Tests for the fast daily flow, metadata, force-baseline and backfill."""

    @pytest.fixture
    def tracker(self, tmp_path):
        return URLTracker(domain="convert.com", data_dir=tmp_path)

    def _sitemap(self, *paths):
        return [SitemapURL(url=f"https://convert.com{p}", lastmod=None) for p in paths]

    @patch('scripts.tracker.crawl_sitemaps')
    def test_crawl_not_run_by_default(self, mock_crawl, tracker):
        mock_crawl.return_value = self._sitemap("/blog/a")
        with patch.object(tracker, 'discover_crawl_urls') as crawl:
            tracker.run(run_date=date(2024, 1, 15))
        crawl.assert_not_called()

    @patch('scripts.tracker.crawl_sitemaps')
    def test_crawl_runs_with_full_crawl_or_task_id(self, mock_crawl, tmp_path):
        mock_crawl.return_value = self._sitemap("/blog/a")
        for kwargs in ({"full_crawl": True}, {"task_id": "abc"}):
            t = URLTracker(domain="convert.com", data_dir=tmp_path / str(kwargs), **kwargs)
            with patch.object(t, 'discover_crawl_urls', return_value={}) as crawl:
                t.run(run_date=date(2024, 1, 15))
            crawl.assert_called_once()

    @patch('scripts.tracker.crawl_sitemaps')
    def test_new_url_metadata_fetched_only_for_new(self, mock_crawl, tracker, no_network_metadata):
        tracker.seen_urls["https://convert.com/blog/old"] = TrackedURL(
            url="https://convert.com/blog/old", first_seen="2024-01-14", title="Old", word_count=10)
        mock_crawl.return_value = self._sitemap("/blog/old", "/blog/new")
        no_network_metadata.return_value = {
            "https://convert.com/blog/new": PageMetadata(
                url="https://convert.com/blog/new", title="New Post",
                meta_description="desc", word_count=500, status_code=200),
        }
        tracker.save_seen_urls()
        summary = tracker.run(run_date=date(2024, 1, 15))
        assert summary.new_urls == ["https://convert.com/blog/new"]
        fetched = no_network_metadata.call_args.args[0]
        assert fetched == ["https://convert.com/blog/new"]
        day = json.loads((tracker.days_dir / "2024-01-15.json").read_text())
        entry = day["urls"][0]
        assert (entry["title"], entry["meta_description"], entry["word_count"]) == ("New Post", "desc", 500)
        seen = json.loads(tracker.seen_file.read_text())
        assert seen["https://convert.com/blog/new"]["title"] == "New Post"

    @patch('scripts.tracker.crawl_sitemaps')
    def test_metadata_failure_does_not_abort(self, mock_crawl, tracker, no_network_metadata):
        tracker.seen_urls["https://convert.com/blog/old"] = TrackedURL(url="https://convert.com/blog/old", first_seen="x")
        tracker.save_seen_urls()
        mock_crawl.return_value = self._sitemap("/blog/old", "/blog/new")
        no_network_metadata.side_effect = RuntimeError("boom")
        summary = tracker.run(run_date=date(2024, 1, 15))
        assert summary.new_url_count == 1 and not summary.errors

    @patch('scripts.tracker.crawl_sitemaps')
    def test_force_on_baseline_day_keeps_baseline_and_merges(self, mock_crawl, tracker):
        mock_crawl.return_value = self._sitemap("/blog/a", "/blog/b")
        first = tracker.run(run_date=date(2024, 1, 15))
        assert first.is_baseline and first.total_seen == 2

        t2 = URLTracker(domain="convert.com", data_dir=tracker.data_dir)
        mock_crawl.return_value = self._sitemap("/blog/a", "/blog/b", "/blog/c")
        second = t2.run(run_date=date(2024, 1, 15), force=True)
        assert second.is_baseline is True
        assert second.total_seen == 3
        day = json.loads((t2.days_dir / "2024-01-15.json").read_text())
        assert day["is_baseline"] is True
        manifest = json.loads(t2.manifest_file.read_text())
        assert manifest["days"][0]["is_baseline"] is True
        assert "https://convert.com/blog/c" in json.loads(t2.seen_file.read_text())

    @patch('scripts.tracker.crawl_sitemaps')
    def test_force_on_new_day_keeps_earlier_urls(self, mock_crawl, tracker):
        mock_crawl.return_value = self._sitemap("/blog/a")
        tracker.run(run_date=date(2024, 1, 14))
        mock_crawl.return_value = self._sitemap("/blog/a", "/blog/b")
        URLTracker(domain="convert.com", data_dir=tracker.data_dir).run(run_date=date(2024, 1, 15))
        mock_crawl.return_value = self._sitemap("/blog/a", "/blog/b", "/blog/c")
        s = URLTracker(domain="convert.com", data_dir=tracker.data_dir).run(run_date=date(2024, 1, 15), force=True)
        assert s.is_baseline is False
        assert sorted(s.new_urls) == ["https://convert.com/blog/b", "https://convert.com/blog/c"]
        assert s.new_url_count == 2

    def test_load_seen_ignores_unknown_keys(self, tracker):
        tracker.data_dir.mkdir(exist_ok=True)
        tracker.seen_file.write_text(json.dumps({
            "https://convert.com/blog/a": {"url": "u", "first_seen": "d", "future_field": 1}}))
        tracker.load_seen_urls()
        assert len(tracker.seen_urls) == 1

    def test_backfill_fills_missing_and_syncs_day_files(self, tracker, no_network_metadata):
        for slug in ("a", "b"):
            tracker.seen_urls[f"https://convert.com/blog/{slug}"] = TrackedURL(
                url=f"https://www.convert.com/blog/{slug}/", first_seen="2024-01-15",
                title="Have" if slug == "b" else None, word_count=1 if slug == "b" else None)
        tracker.save_seen_urls()
        tracker.save_day_result(DayResult(date="2024-01-15", urls=[
            {"url": "https://www.convert.com/blog/a/", "first_seen": "2024-01-15", "title": None}]))
        no_network_metadata.return_value = {
            "https://www.convert.com/blog/a/": PageMetadata(
                url="https://www.convert.com/blog/a/", title="A title", word_count=99, status_code=200)}
        result = tracker.backfill_metadata(source="http", workers=2)
        assert result["attempted"] == 1 and result["updated"] == 1 and result["with_title"] == 2
        assert no_network_metadata.call_args.args[0] == ["https://www.convert.com/blog/a/"]
        assert no_network_metadata.call_args.kwargs["workers"] == 2
        day = json.loads((tracker.days_dir / "2024-01-15.json").read_text())
        assert day["urls"][0]["title"] == "A title"
        assert result["day_files_updated"] == 1

    def test_backfill_reports_failures(self, tracker, no_network_metadata):
        tracker.seen_urls["https://convert.com/blog/a"] = TrackedURL(url="https://convert.com/blog/a", first_seen="d")
        tracker.save_seen_urls()
        no_network_metadata.return_value = {}
        result = tracker.backfill_metadata()
        assert result["failed"] == 1 and result["errors"]

    def test_backfill_dry_run_writes_nothing(self, tracker, no_network_metadata):
        tracker.seen_urls["https://convert.com/blog/a"] = TrackedURL(url="https://convert.com/blog/a", first_seen="d")
        tracker.save_seen_urls()
        before = tracker.seen_file.read_text()
        no_network_metadata.return_value = {
            "https://convert.com/blog/a": PageMetadata(url="https://convert.com/blog/a", title="T")}
        tracker.backfill_metadata(dry_run=True)
        assert tracker.seen_file.read_text() == before
