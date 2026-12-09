"""URL tracker: discovery, storage, and diff logic."""

import json
import logging
import os
from dataclasses import dataclass, field, asdict
from datetime import datetime, date
from pathlib import Path
from typing import Iterator

from .normalize import normalize_url, should_include_url, matches_path_prefix, DEFAULT_PATH_PREFIXES
from .sitemap import crawl_sitemaps, get_page_title, SitemapURL
from .dataforseo import DataForSEOClient, CrawledPage, DataForSEOError

logger = logging.getLogger(__name__)


@dataclass
class TrackedURL:
    """A URL being tracked."""
    url: str
    first_seen: str
    title: str | None = None
    source: str = "sitemap"
    lastmod: str | None = None
    status_code: int | None = None
    canonical: str | None = None


@dataclass
class DayResult:
    """Results for a single day."""
    date: str
    is_baseline: bool = False
    new_url_count: int = 0
    urls: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@dataclass
class RunSummary:
    """Machine-readable summary of a run."""
    date: str
    is_baseline: bool
    new_url_count: int
    new_urls: list[str]
    total_seen: int
    errors: list[str]
    
    def to_json_line(self) -> str:
        return json.dumps(asdict(self), separators=(',', ':'))


class URLTracker:
    """Main tracker class for discovering and tracking URLs."""
    
    def __init__(
        self,
        domain: str,
        data_dir: Path,
        max_crawl_pages: int = 3000,
        crawl_timeout_minutes: int = 45,
        path_prefixes: list[str] = None,
        start_url: str = None,
    ):
        self.domain = domain
        self.data_dir = Path(data_dir)
        self.days_dir = self.data_dir / "days"
        self.seen_file = self.data_dir / "seen_urls.json"
        self.manifest_file = self.data_dir / "manifest.json"
        self.max_crawl_pages = max_crawl_pages
        self.crawl_timeout_minutes = crawl_timeout_minutes
        self.path_prefixes = path_prefixes if path_prefixes is not None else DEFAULT_PATH_PREFIXES
        self.start_url = start_url or f"https://www.{domain}/blog/"
        
        self.seen_urls: dict[str, TrackedURL] = {}
        self.errors: list[str] = []
    
    def load_seen_urls(self) -> None:
        """Load previously seen URLs from storage."""
        if self.seen_file.exists():
            try:
                with open(self.seen_file) as f:
                    data = json.load(f)
                for normalized, entry in data.items():
                    self.seen_urls[normalized] = TrackedURL(**entry)
                logger.info(f"Loaded {len(self.seen_urls)} previously seen URLs")
            except (json.JSONDecodeError, KeyError) as e:
                logger.warning(f"Error loading seen URLs: {e}")
                self.seen_urls = {}
        else:
            logger.info("No previous seen URLs file found")
    
    def save_seen_urls(self) -> None:
        """Save seen URLs to storage."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        
        data = {
            normalized: asdict(tracked)
            for normalized, tracked in self.seen_urls.items()
        }
        
        with open(self.seen_file, 'w') as f:
            json.dump(data, f, indent=2, sort_keys=True)
        
        logger.info(f"Saved {len(self.seen_urls)} seen URLs")
    
    def save_day_result(self, result: DayResult) -> None:
        """Save a day's results to storage."""
        self.days_dir.mkdir(parents=True, exist_ok=True)
        
        day_file = self.days_dir / f"{result.date}.json"
        with open(day_file, 'w') as f:
            json.dump(asdict(result), f, indent=2)
        
        logger.info(f"Saved day result to {day_file}")
    
    def update_manifest(self) -> None:
        """Update the manifest file for the frontend."""
        days = []
        
        if self.days_dir.exists():
            for day_file in sorted(self.days_dir.glob("*.json"), reverse=True):
                try:
                    with open(day_file) as f:
                        data = json.load(f)
                    days.append({
                        "date": data["date"],
                        "is_baseline": data.get("is_baseline", False),
                        "new_url_count": data.get("new_url_count", 0),
                        "has_errors": bool(data.get("errors", [])),
                    })
                except (json.JSONDecodeError, KeyError) as e:
                    logger.warning(f"Error reading {day_file}: {e}")
        
        manifest = {
            "domain": self.domain,
            "path_prefixes": self.path_prefixes,
            "total_urls": len(self.seen_urls),
            "last_updated": datetime.utcnow().isoformat() + "Z",
            "days": days,
        }
        
        with open(self.manifest_file, 'w') as f:
            json.dump(manifest, f, indent=2)
        
        logger.info(f"Updated manifest with {len(days)} days")
    
    def day_exists(self, run_date: date) -> bool:
        """Check if a day's data already exists."""
        day_file = self.days_dir / f"{run_date.isoformat()}.json"
        return day_file.exists()
    
    def discover_sitemap_urls(self) -> dict[str, TrackedURL]:
        """Discover URLs from sitemaps, filtered by path prefixes."""
        discovered = {}
        total_seen = 0
        
        logger.info(f"Crawling sitemaps for {self.domain}")
        if self.path_prefixes:
            logger.info(f"Filtering to path prefixes: {self.path_prefixes}")
        
        for sitemap_entry in crawl_sitemaps(self.domain):
            total_seen += 1
            normalized = normalize_url(sitemap_entry.url)
            if not normalized:
                continue
            
            if self.path_prefixes and not matches_path_prefix(normalized, self.path_prefixes):
                continue
            
            if normalized not in discovered:
                discovered[normalized] = TrackedURL(
                    url=sitemap_entry.url,
                    first_seen="",
                    source="sitemap",
                    lastmod=sitemap_entry.lastmod,
                )
        
        logger.info(f"Discovered {len(discovered)} URLs from sitemaps (filtered from {total_seen} total)")
        return discovered
    
    def discover_crawl_urls(self) -> dict[str, TrackedURL]:
        """Discover URLs from DataForSEO crawl, filtered by path prefixes."""
        discovered = {}
        total_crawled = 0
        
        try:
            client = DataForSEOClient()
            
            logger.info(f"Starting DataForSEO crawl from {self.start_url}")
            if self.path_prefixes:
                logger.info(f"Filtering results to path prefixes: {self.path_prefixes}")
            
            for page in client.crawl_domain(
                domain=self.domain,
                start_url=self.start_url,
                max_crawl_pages=self.max_crawl_pages,
                timeout_minutes=self.crawl_timeout_minutes,
            ):
                total_crawled += 1
                
                if not should_include_url(
                    page.url,
                    status_code=page.status_code,
                    content_type=page.content_type,
                    path_prefixes=self.path_prefixes,
                ):
                    continue
                
                normalized = normalize_url(page.url, canonical=page.canonical)
                if not normalized:
                    continue
                
                if self.path_prefixes and not matches_path_prefix(normalized, self.path_prefixes):
                    continue
                
                if normalized not in discovered:
                    discovered[normalized] = TrackedURL(
                        url=page.url,
                        first_seen="",
                        title=page.title,
                        source="crawl",
                        status_code=page.status_code,
                        canonical=page.canonical,
                    )
            
            logger.info(f"Discovered {len(discovered)} URLs from crawl (filtered from {total_crawled} crawled)")
            
        except DataForSEOError as e:
            error_msg = f"DataForSEO error: {e}"
            logger.error(error_msg)
            self.errors.append(error_msg)
        
        return discovered
    
    def merge_discoveries(
        self,
        sitemap_urls: dict[str, TrackedURL],
        crawl_urls: dict[str, TrackedURL],
    ) -> dict[str, TrackedURL]:
        """Merge sitemap and crawl discoveries."""
        merged = {}
        
        for normalized, tracked in sitemap_urls.items():
            merged[normalized] = tracked
        
        for normalized, tracked in crawl_urls.items():
            if normalized in merged:
                existing = merged[normalized]
                existing.source = "both"
                if tracked.title and not existing.title:
                    existing.title = tracked.title
                if tracked.status_code:
                    existing.status_code = tracked.status_code
                if tracked.canonical:
                    existing.canonical = tracked.canonical
            else:
                merged[normalized] = tracked
        
        return merged
    
    def find_new_urls(
        self,
        discovered: dict[str, TrackedURL],
        run_date: date,
    ) -> list[TrackedURL]:
        """Find URLs that are new (not previously seen)."""
        new_urls = []
        date_str = run_date.isoformat()
        
        for normalized, tracked in discovered.items():
            if normalized not in self.seen_urls:
                tracked.first_seen = date_str
                new_urls.append(tracked)
        
        return new_urls
    
    def fetch_missing_titles(self, urls: list[TrackedURL], max_fetch: int = 50) -> None:
        """Fetch titles for URLs that don't have them."""
        missing_title = [u for u in urls if not u.title]
        
        if not missing_title:
            return
        
        logger.info(f"Fetching titles for {min(len(missing_title), max_fetch)} URLs")
        
        for tracked in missing_title[:max_fetch]:
            title = get_page_title(tracked.url)
            if title:
                tracked.title = title
    
    def run(
        self,
        run_date: date = None,
        force: bool = False,
        dry_run: bool = False,
    ) -> RunSummary:
        """
        Run the discovery process for a given date.
        
        Args:
            run_date: The date to run for (defaults to today)
            force: Overwrite existing day data if present
            dry_run: Don't write any files
        
        Returns:
            RunSummary with results
        """
        if run_date is None:
            run_date = date.today()
        
        date_str = run_date.isoformat()
        logger.info(f"Running URL discovery for {date_str}")
        
        self.load_seen_urls()
        is_baseline = len(self.seen_urls) == 0
        
        if self.day_exists(run_date) and not force:
            logger.info(f"Day {date_str} already exists, skipping (use --force to overwrite)")
            return RunSummary(
                date=date_str,
                is_baseline=False,
                new_url_count=0,
                new_urls=[],
                total_seen=len(self.seen_urls),
                errors=["Day already processed"],
            )
        
        sitemap_urls = self.discover_sitemap_urls()
        crawl_urls = self.discover_crawl_urls()
        
        all_discovered = self.merge_discoveries(sitemap_urls, crawl_urls)
        logger.info(f"Total discovered: {len(all_discovered)} unique URLs")
        
        new_urls = self.find_new_urls(all_discovered, run_date)
        logger.info(f"New URLs: {len(new_urls)}")
        
        if new_urls and not is_baseline:
            self.fetch_missing_titles(new_urls)
        
        for tracked in new_urls:
            normalized = normalize_url(tracked.url)
            if normalized:
                self.seen_urls[normalized] = tracked
        
        day_result = DayResult(
            date=date_str,
            is_baseline=is_baseline,
            new_url_count=len(new_urls) if not is_baseline else 0,
            urls=[asdict(u) for u in new_urls] if not is_baseline else [],
            errors=self.errors,
        )
        
        if not dry_run:
            self.save_seen_urls()
            self.save_day_result(day_result)
            self.update_manifest()
            logger.info("Data files written successfully")
        else:
            logger.info("Dry run: no files written")
        
        summary = RunSummary(
            date=date_str,
            is_baseline=is_baseline,
            new_url_count=len(new_urls) if not is_baseline else 0,
            new_urls=[u.url for u in new_urls][:100] if not is_baseline else [],
            total_seen=len(self.seen_urls),
            errors=self.errors,
        )
        
        return summary
