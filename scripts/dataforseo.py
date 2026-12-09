"""DataForSEO On-Page API client for crawl-based URL discovery."""

import logging
import os
import time
from dataclasses import dataclass
from typing import Iterator

import requests

logger = logging.getLogger(__name__)

API_BASE = "https://api.dataforseo.com/v3"
# (connect, read) timeouts in seconds. The read timeout is generous because
# summary/pages calls on a busy crawl can take well over a minute to respond.
REQUEST_TIMEOUT = (15, 180)
MAX_RETRIES = 5
BACKOFF_BASE = 2.0
BACKOFF_MAX = 60.0
POLL_INTERVAL_BASE = 10
POLL_INTERVAL_MAX = 60
# Max consecutive poll failures tolerated before giving up on a crawl.
MAX_POLL_ERRORS = 8


@dataclass
class CrawledPage:
    """A page discovered via DataForSEO crawl."""
    url: str
    status_code: int
    content_type: str | None = None
    title: str | None = None
    canonical: str | None = None
    meta_description: str | None = None


class DataForSEOError(Exception):
    """Error from DataForSEO API."""
    pass


class DataForSEOClient:
    """Client for DataForSEO On-Page API."""
    
    def __init__(self, login: str = None, password: str = None):
        self.login = login or os.environ.get('DATAFORSEO_LOGIN')
        self.password = password or os.environ.get('DATAFORSEO_PASSWORD')
        
        if not self.login or not self.password:
            raise DataForSEOError(
                "DataForSEO credentials not provided. "
                "Set DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD environment variables."
            )
        
        self.session = requests.Session()
        self.session.auth = (self.login, self.password)
        self.session.headers.update({
            'Content-Type': 'application/json',
        })
    
    def _request(self, method: str, endpoint: str, retries: int = MAX_RETRIES, **kwargs) -> dict:
        """Make an API request, retrying transient failures with exponential backoff.

        Retried: connection errors, timeouts, HTTP 429/5xx, and DataForSEO
        5xxxx status codes. Not retried: 4xx auth/validation errors.
        """
        url = f"{API_BASE}{endpoint}"
        kwargs.setdefault('timeout', REQUEST_TIMEOUT)

        last_error: Exception | None = None
        for attempt in range(retries):
            retryable = True
            try:
                response = self.session.request(method, url, **kwargs)
                if response.status_code == 429 or response.status_code >= 500:
                    last_error = DataForSEOError(f"HTTP {response.status_code}")
                else:
                    response.raise_for_status()
                    data = response.json()
                    status = data.get('status_code')
                    if status == 20000:
                        return data
                    msg = data.get('status_message', 'Unknown error')
                    last_error = DataForSEOError(f"API error {status}: {msg}")
                    retryable = isinstance(status, int) and 50000 <= status < 60000
            except requests.RequestException as e:
                last_error = DataForSEOError(f"Request failed: {e}")
                status_code = getattr(getattr(e, 'response', None), 'status_code', None)
                retryable = status_code is None
            except ValueError as e:  # invalid JSON
                last_error = DataForSEOError(f"Invalid JSON response: {e}")

            if not retryable or attempt == retries - 1:
                break
            delay = min(BACKOFF_BASE ** (attempt + 1), BACKOFF_MAX)
            logger.warning(
                f"DataForSEO {endpoint} failed ({last_error}); retry {attempt + 1}/{retries - 1} in {delay:.0f}s"
            )
            time.sleep(delay)

        raise last_error if isinstance(last_error, DataForSEOError) else DataForSEOError(str(last_error))

    def instant_page(self, url: str):
        """Fetch live metadata for a single URL via On-Page instant_pages."""
        from .metadata import PageMetadata

        payload = [{"url": url, "enable_javascript": False, "load_resources": False}]
        response = self._request('POST', '/on_page/instant_pages', json=payload)
        tasks = response.get('tasks') or []
        result = (tasks[0].get('result') or [None])[0] if tasks else None
        items = (result or {}).get('items') or []
        if not items:
            raise DataForSEOError(f"instant_pages returned no items for {url}")
        item = items[0]
        meta = item.get('meta') or {}
        content = meta.get('content') or {}
        return PageMetadata(
            url=url,
            title=(meta.get('title') or None),
            meta_description=(meta.get('description') or None),
            word_count=content.get('plain_text_word_count'),
            status_code=item.get('status_code'),
            source="dataforseo",
        )

    def create_crawl_task(
        self,
        target: str,
        max_crawl_pages: int = 3000,
        load_resources: bool = False,
        enable_javascript: bool = False,
        start_url: str = None,
        path_prefixes: list[str] = None,
    ) -> str:
        """
        Create an On-Page crawl task.
        
        Args:
            target: The domain to crawl
            max_crawl_pages: Maximum pages to crawl
            load_resources: Whether to load page resources (slower, more expensive)
            enable_javascript: Whether to render JavaScript (slower, more expensive)
            start_url: Custom starting URL for the crawl (useful for section-specific crawls)
            path_prefixes: Restrict the crawl to these path prefixes (via a custom
                robots.txt in override mode), e.g. ["/blog/", "/blog"].
        
        Returns the task ID.
        """
        payload_item = {
            "target": target,
            "max_crawl_pages": max_crawl_pages,
            "load_resources": load_resources,
            "enable_javascript": enable_javascript,
            "store_raw_html": False,
            "enable_www_redirect_check": True,
            "allow_subdomains": False,
        }
        
        if start_url:
            payload_item["start_url"] = start_url
        
        robots = build_robots_txt(path_prefixes)
        if robots:
            payload_item["custom_robots_txt"] = robots
            payload_item["robots_txt_merge_mode"] = "override"
        
        payload = [payload_item]
        
        start_info = f" starting from {start_url}" if start_url else ""
        logger.info(f"Creating crawl task for {target}{start_info} (max {max_crawl_pages} pages)")
        
        response = self._request('POST', '/on_page/task_post', json=payload)
        
        tasks = response.get('tasks', [])
        if not tasks or not tasks[0].get('id'):
            raise DataForSEOError("No task ID returned from task_post")
        
        task_id = tasks[0]['id']
        logger.info(f"Created task {task_id}")
        return task_id
    
    def get_task_summary(self, task_id: str) -> dict:
        """Get the summary/status of a crawl task."""
        payload = [{"id": task_id}]
        response = self._request('POST', '/on_page/summary', json=payload)
        
        tasks = response.get('tasks', [])
        if not tasks:
            raise DataForSEOError(f"No summary found for task {task_id}")
        
        result = tasks[0].get('result', [{}])[0] if tasks[0].get('result') else {}
        return result
    
    def wait_for_crawl(self, task_id: str, timeout_minutes: int = 45) -> dict:
        """
        Poll until crawl is finished or timeout.
        
        Tolerates transient polling errors (up to MAX_POLL_ERRORS in a row).
        Returns the final summary.
        """
        start_time = time.time()
        timeout_seconds = timeout_minutes * 60
        poll_interval = POLL_INTERVAL_BASE
        consecutive_errors = 0
        
        while True:
            elapsed = time.time() - start_time
            if elapsed > timeout_seconds:
                raise DataForSEOError(
                    f"Crawl timeout after {timeout_minutes} minutes (task {task_id}; "
                    f"resume with --task-id {task_id})"
                )
            
            try:
                summary = self.get_task_summary(task_id)
                consecutive_errors = 0
            except DataForSEOError as e:
                consecutive_errors += 1
                logger.warning(f"Poll error {consecutive_errors}/{MAX_POLL_ERRORS}: {e}")
                if consecutive_errors >= MAX_POLL_ERRORS:
                    raise DataForSEOError(f"Polling failed repeatedly for task {task_id}: {e}")
                time.sleep(poll_interval)
                continue
            
            logger.info(format_progress(summary))
            
            progress = summary.get('crawl_progress', 'unknown')
            if progress == 'finished':
                return summary
            
            if progress in ('failed', 'stopped'):
                raise DataForSEOError(f"Crawl {progress}")
            
            time.sleep(poll_interval)
            poll_interval = min(poll_interval * 1.2, POLL_INTERVAL_MAX)
    
    def get_pages(self, task_id: str, limit: int = 1000) -> Iterator[CrawledPage]:
        """
        Get all crawled pages from a task.
        
        Paginates through results.
        """
        offset = 0
        
        while True:
            payload = [{
                "id": task_id,
                "limit": limit,
                "offset": offset,
                "filters": [
                    ["resource_type", "=", "html"],
                ],
                "order_by": ["url,asc"],
            }]
            
            response = self._request('POST', '/on_page/pages', json=payload)
            
            tasks = response.get('tasks', [])
            if not tasks:
                break
            
            result = tasks[0].get('result', [{}])[0] if tasks[0].get('result') else {}
            items = result.get('items', [])
            
            if not items:
                break
            
            for item in items:
                yield CrawledPage(
                    url=item.get('url', ''),
                    status_code=item.get('status_code', 0),
                    # Results are already filtered to resource_type=html. (content_encoding is
                    # gzip/br, not a MIME type, so it must not be used here.)
                    content_type='text/html',
                    title=item.get('meta', {}).get('title'),
                    canonical=item.get('meta', {}).get('canonical'),
                    meta_description=item.get('meta', {}).get('description'),
                )
            
            total_count = result.get('total_count', 0)
            offset += len(items)
            
            logger.debug(f"Retrieved {offset}/{total_count} pages")
            
            if offset >= total_count:
                break
    
    def crawl_domain(
        self,
        domain: str,
        max_crawl_pages: int = 3000,
        timeout_minutes: int = 45,
        start_url: str = None,
        path_prefixes: list[str] = None,
        task_id: str = None,
    ) -> Iterator[CrawledPage]:
        """
        Full crawl workflow: create task (or resume ``task_id``), wait, get pages.
        
        Args:
            domain: The domain to crawl
            max_crawl_pages: Maximum pages to crawl
            timeout_minutes: Timeout for the crawl operation
            start_url: Custom starting URL (useful for section-specific crawls)
            path_prefixes: Restrict crawling to these path prefixes
            task_id: Existing task to resume polling instead of creating a new one
        """
        if task_id:
            logger.info(f"Resuming existing crawl task {task_id}")
        else:
            task_id = self.create_crawl_task(
                target=domain,
                max_crawl_pages=max_crawl_pages,
                start_url=start_url,
                path_prefixes=path_prefixes,
            )
        
        summary = self.wait_for_crawl(task_id, timeout_minutes=timeout_minutes)
        pages_crawled = (summary.get('crawl_status') or {}).get('pages_crawled', 0)
        logger.info(f"Crawl finished: {pages_crawled} pages")
        
        yield from self.get_pages(task_id)


def format_progress(summary: dict) -> str:
    """Human-readable crawl progress line from a summary result."""
    status = summary.get('crawl_status') or {}
    return (
        f"Crawl progress: {summary.get('crawl_progress', 'unknown')}, "
        f"pages crawled: {status.get('pages_crawled', 0)}, "
        f"in queue: {status.get('pages_in_queue', 0)}"
    )


def build_robots_txt(path_prefixes: list[str] | None) -> str | None:
    """Build an override robots.txt that only allows the given path prefixes."""
    prefixes = [p for p in (path_prefixes or []) if p and p != "/"]
    if not prefixes:
        return None
    lines = ["User-agent: *", "Disallow: /"]
    # Longest-match wins in robots.txt, so Allow rules beat "Disallow: /".
    for prefix in prefixes:
        if not prefix.startswith("/"):
            prefix = "/" + prefix
        lines.append(f"Allow: {prefix}")
    return "\n".join(lines)
