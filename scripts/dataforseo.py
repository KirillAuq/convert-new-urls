"""DataForSEO On-Page API client for crawl-based URL discovery."""

import logging
import os
import time
from dataclasses import dataclass
from typing import Iterator

import requests

logger = logging.getLogger(__name__)

API_BASE = "https://api.dataforseo.com/v3"
REQUEST_TIMEOUT = 60
MAX_POLL_ATTEMPTS = 120
POLL_INTERVAL_BASE = 10
POLL_INTERVAL_MAX = 60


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
    
    def _request(self, method: str, endpoint: str, **kwargs) -> dict:
        """Make an API request with error handling."""
        url = f"{API_BASE}{endpoint}"
        kwargs.setdefault('timeout', REQUEST_TIMEOUT)
        
        try:
            response = self.session.request(method, url, **kwargs)
            response.raise_for_status()
            data = response.json()
            
            if data.get('status_code') != 20000:
                error_msg = data.get('status_message', 'Unknown error')
                raise DataForSEOError(f"API error: {error_msg}")
            
            return data
            
        except requests.RequestException as e:
            raise DataForSEOError(f"Request failed: {e}")
    
    def create_crawl_task(
        self,
        target: str,
        max_crawl_pages: int = 3000,
        load_resources: bool = False,
        enable_javascript: bool = False,
        start_url: str = None,
    ) -> str:
        """
        Create an On-Page crawl task.
        
        Args:
            target: The domain to crawl
            max_crawl_pages: Maximum pages to crawl
            load_resources: Whether to load page resources (slower, more expensive)
            enable_javascript: Whether to render JavaScript (slower, more expensive)
            start_url: Custom starting URL for the crawl (useful for section-specific crawls)
        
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
        
        Returns the final summary.
        """
        start_time = time.time()
        timeout_seconds = timeout_minutes * 60
        poll_interval = POLL_INTERVAL_BASE
        
        for attempt in range(MAX_POLL_ATTEMPTS):
            elapsed = time.time() - start_time
            if elapsed > timeout_seconds:
                raise DataForSEOError(f"Crawl timeout after {timeout_minutes} minutes")
            
            summary = self.get_task_summary(task_id)
            crawl_progress = summary.get('crawl_progress', 'unknown')
            pages_crawled = summary.get('pages_crawled', 0)
            
            logger.info(f"Crawl progress: {crawl_progress}, pages: {pages_crawled}")
            
            if crawl_progress == 'finished':
                return summary
            
            if crawl_progress in ('failed', 'stopped'):
                raise DataForSEOError(f"Crawl {crawl_progress}")
            
            time.sleep(poll_interval)
            poll_interval = min(poll_interval * 1.2, POLL_INTERVAL_MAX)
        
        raise DataForSEOError("Max poll attempts exceeded")
    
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
                    content_type=item.get('content_encoding'),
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
    ) -> Iterator[CrawledPage]:
        """
        Full crawl workflow: create task, wait, get pages.
        
        Args:
            domain: The domain to crawl
            max_crawl_pages: Maximum pages to crawl
            timeout_minutes: Timeout for the crawl operation
            start_url: Custom starting URL (useful for section-specific crawls)
        """
        task_id = self.create_crawl_task(
            target=domain,
            max_crawl_pages=max_crawl_pages,
            start_url=start_url,
        )
        
        summary = self.wait_for_crawl(task_id, timeout_minutes=timeout_minutes)
        pages_crawled = summary.get('pages_crawled', 0)
        logger.info(f"Crawl finished: {pages_crawled} pages")
        
        yield from self.get_pages(task_id)
