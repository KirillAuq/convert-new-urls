"""URL tracker: discovery, storage, and diff logic."""

import json
import logging
import os
from dataclasses import dataclass, field, asdict
from datetime import datetime, date, timezone
from pathlib import Path
from typing import Iterator

from .normalize import normalize_url, should_include_url, matches_path_prefix, DEFAULT_PATH_PREFIXES
from .sitemap import crawl_sitemaps, get_page_title, SitemapURL
from .dataforseo import DataForSEOClient, CrawledPage, DataForSEOError
from .metadata import fetch_metadata_bulk, PageMetadata, DEFAULT_WORKERS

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
    meta_description: str | None = None
    word_count: int | None = None

    @classmethod
    def from_dict(cls, data: dict) -> "TrackedURL":
        """Build from a stored dict, ignoring unknown keys."""
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})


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
        full_crawl: bool = False,
        task_id: str = None,
        metadata_source: str = "auto",
        metadata_workers: int = DEFAULT_WORKERS,
    ):
        self.domain = domain
        self.full_crawl = full_crawl or bool(task_id)
        self.task_id = task_id
        self.metadata_source = metadata_source
        self.metadata_workers = metadata_workers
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
                    self.seen_urls[normalized] = TrackedURL.from_dict(entry)
                logger.info(f"Loaded {len(self.seen_urls)} previously seen URLs")
            except (json.JSONDecodeError, KeyError, TypeError) as e:
                logger.warning(f"Error loading seen URLs: {e}")
                self.seen_urls = {}
        else:
            logger.info("No previous seen URLs file found")
    
    def save_seen_urls(self) -> None:
        """Save seen URLs to storage."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        
        # Null fields are omitted to keep the file small (it is pushed daily);
        # TrackedURL.from_dict restores the defaults on load.
        data = {
            normalized: {k: v for k, v in asdict(tracked).items() if v is not None}
            for normalized, tracked in self.seen_urls.items()
        }
        
        with open(self.seen_file, 'w') as f:
            json.dump(data, f, indent=1, sort_keys=True)
        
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
            "last_updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z",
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
                path_prefixes=self.path_prefixes,
                task_id=self.task_id,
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
    
    def fetch_new_url_metadata(self, urls: list[TrackedURL]) -> None:
        """Fetch title / description / word count for new URLs only.

        Only fields that are still empty are filled in. Failures are logged
        and never abort the run.
        """
        todo = [u for u in urls if not u.title or u.word_count is None]
        if not todo:
            return
        
        logger.info(f"Fetching metadata for {len(todo)} new URLs (source={self.metadata_source})")
        try:
            results = fetch_metadata_bulk(
                [u.url for u in todo],
                source=self.metadata_source,
                workers=self.metadata_workers,
            )
        except Exception as e:  # metadata is best-effort
            logger.warning(f"Metadata fetch failed: {e}")
            return
        
        for tracked in todo:
            apply_metadata(tracked, results.get(tracked.url))
    
    def discover_crawl_urls_if_enabled(self) -> dict[str, TrackedURL]:
        """Run the DataForSEO crawl only when --full-crawl / --task-id was given."""
        if not self.full_crawl:
            return {}
        return self.discover_crawl_urls()
    
    def load_day(self, run_date: date) -> dict | None:
        """Load an existing day file, if any."""
        day_file = self.days_dir / f"{run_date.isoformat()}.json"
        if not day_file.exists():
            return None
        try:
            with open(day_file) as f:
                return json.load(f)
        except json.JSONDecodeError:
            return None
    
    def backfill_metadata(
        self,
        source: str = "http",
        workers: int = DEFAULT_WORKERS,
        refetch_all: bool = False,
        dry_run: bool = False,
    ) -> dict:
        """Fill title/description/word count for URLs in seen_urls and day files.

        By default only URLs missing a title (or word count) are fetched;
        ``refetch_all`` refreshes everything. Returns a summary dict.
        """
        self.load_seen_urls()
        targets = {
            n: t for n, t in self.seen_urls.items()
            if refetch_all or not t.title or t.word_count is None
        }
        logger.info(f"Backfilling metadata for {len(targets)} of {len(self.seen_urls)} URLs")
        
        results = fetch_metadata_bulk(
            [t.url for t in targets.values()], source=source, workers=workers,
        ) if targets else {}
        
        updated = failed = 0
        for normalized, tracked in targets.items():
            meta = results.get(tracked.url)
            if meta is None or not meta.ok:
                failed += 1
                continue
            if apply_metadata(tracked, meta, overwrite=refetch_all):
                updated += 1
        
        titles = sum(1 for t in self.seen_urls.values() if t.title)
        day_files_updated = 0
        if not dry_run:
            self.save_seen_urls()
            day_files_updated = self._sync_day_files()
            self.update_manifest()
        
        return {
            "command": "backfill-titles",
            "attempted": len(targets),
            "updated": updated,
            "failed": failed,
            "total_seen": len(self.seen_urls),
            "with_title": titles,
            "day_files_updated": day_files_updated,
            "errors": [] if not failed else [f"{failed} URLs could not be fetched"],
        }
    
    def _sync_day_files(self) -> int:
        """Copy metadata from seen_urls into URL entries listed in day files."""
        changed_files = 0
        if not self.days_dir.exists():
            return 0
        for day_file in sorted(self.days_dir.glob("*.json")):
            try:
                with open(day_file) as f:
                    data = json.load(f)
            except json.JSONDecodeError:
                continue
            changed = False
            for entry in data.get("urls", []):
                normalized = normalize_url(entry.get("url", ""))
                tracked = self.seen_urls.get(normalized) if normalized else None
                if not tracked:
                    continue
                for attr in ("title", "meta_description", "word_count", "status_code"):
                    value = getattr(tracked, attr)
                    if value is not None and entry.get(attr) != value:
                        entry[attr] = value
                        changed = True
            if changed:
                with open(day_file, "w") as f:
                    json.dump(data, f, indent=2)
                changed_files += 1
        return changed_files
    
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
        existing_day = self.load_day(run_date)
        # The baseline day stays a baseline when re-run with --force: new URLs
        # are merged into it rather than turning the day into a "new URLs" day.
        is_baseline = len(self.seen_urls) == 0 or bool(
            existing_day and existing_day.get("is_baseline")
        )
        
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
        crawl_urls = self.discover_crawl_urls_if_enabled()
        
        all_discovered = self.merge_discoveries(sitemap_urls, crawl_urls)
        logger.info(f"Total discovered: {len(all_discovered)} unique URLs")
        
        new_urls = self.find_new_urls(all_discovered, run_date)
        logger.info(f"New URLs: {len(new_urls)}")
        
        if new_urls and not dry_run:
            self.fetch_new_url_metadata(new_urls)
        
        for tracked in new_urls:
            normalized = normalize_url(tracked.url)
            if normalized:
                self.seen_urls[normalized] = tracked
        
        day_urls: list[dict] = []
        if not is_baseline:
            day_urls = [asdict(u) for u in new_urls]
            # A forced re-run on the same day must not lose URLs found earlier that day.
            if existing_day:
                found_now = {u["url"] for u in day_urls}
                earlier = [u for u in existing_day.get("urls", []) if u.get("url") not in found_now]
                day_urls = earlier + day_urls
        
        day_result = DayResult(
            date=date_str,
            is_baseline=is_baseline,
            new_url_count=len(day_urls),
            urls=day_urls,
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
            new_url_count=day_result.new_url_count,
            new_urls=[u["url"] for u in day_urls][:100],
            total_seen=len(self.seen_urls),
            errors=self.errors,
        )
        
        return summary


def apply_metadata(tracked: TrackedURL, meta: PageMetadata | None, overwrite: bool = False) -> bool:
    """Copy fetched metadata onto a TrackedURL. Returns True if anything changed."""
    if meta is None or not meta.ok:
        return False
    changed = False
    for attr in ("title", "meta_description", "word_count"):
        value = getattr(meta, attr)
        if value is None:
            continue
        if overwrite or getattr(tracked, attr) in (None, ""):
            if getattr(tracked, attr) != value:
                setattr(tracked, attr, value)
                changed = True
    if meta.status_code and tracked.status_code != meta.status_code:
        tracked.status_code = meta.status_code
        changed = True
    return changed
