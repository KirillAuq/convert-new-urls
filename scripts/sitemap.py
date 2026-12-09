"""Sitemap discovery and parsing for convert.com."""

import logging
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Iterator
from urllib.parse import urljoin, urlparse

import requests

logger = logging.getLogger(__name__)

SITEMAP_NS = {
    'sm': 'http://www.sitemaps.org/schemas/sitemap/0.9',
    'image': 'http://www.google.com/schemas/sitemap-image/1.1',
}

REQUEST_TIMEOUT = 30
USER_AGENT = 'ConvertURLTracker/1.0 (+https://github.com/KirillAuq/convert-new-urls)'


@dataclass
class SitemapURL:
    """A URL entry from a sitemap."""
    url: str
    lastmod: str | None = None
    source_sitemap: str | None = None


def fetch_url(url: str) -> str | None:
    """Fetch URL content with error handling."""
    try:
        response = requests.get(
            url,
            timeout=REQUEST_TIMEOUT,
            headers={'User-Agent': USER_AGENT}
        )
        response.raise_for_status()
        return response.text
    except requests.RequestException as e:
        logger.warning(f"Failed to fetch {url}: {e}")
        return None


def parse_robots_txt(content: str, base_url: str) -> list[str]:
    """Extract sitemap URLs from robots.txt content."""
    sitemaps = []
    for line in content.splitlines():
        line = line.strip()
        if line.lower().startswith('sitemap:'):
            sitemap_url = line.split(':', 1)[1].strip()
            if sitemap_url:
                sitemaps.append(urljoin(base_url, sitemap_url))
    return sitemaps


def parse_sitemap_index(content: str, source_url: str) -> list[str]:
    """Parse a sitemap index and return child sitemap URLs."""
    sitemaps = []
    try:
        root = ET.fromstring(content)
        for sitemap in root.findall('.//sm:sitemap/sm:loc', SITEMAP_NS):
            if sitemap.text:
                sitemaps.append(sitemap.text.strip())
        if not sitemaps:
            for sitemap in root.findall('.//{http://www.sitemaps.org/schemas/sitemap/0.9}loc'):
                if sitemap.text:
                    sitemaps.append(sitemap.text.strip())
    except ET.ParseError as e:
        logger.warning(f"Failed to parse sitemap index {source_url}: {e}")
    return sitemaps


def parse_sitemap_urlset(content: str, source_url: str) -> Iterator[SitemapURL]:
    """Parse a sitemap urlset and yield URL entries."""
    try:
        root = ET.fromstring(content)
        
        url_elements = root.findall('.//sm:url', SITEMAP_NS)
        
        if not url_elements:
            url_elements = root.findall('.//{http://www.sitemaps.org/schemas/sitemap/0.9}url')
        
        for url_elem in url_elements:
            loc = url_elem.find('sm:loc', SITEMAP_NS)
            if loc is None:
                loc = url_elem.find('{http://www.sitemaps.org/schemas/sitemap/0.9}loc')
            
            lastmod = url_elem.find('sm:lastmod', SITEMAP_NS)
            if lastmod is None:
                lastmod = url_elem.find('{http://www.sitemaps.org/schemas/sitemap/0.9}lastmod')
            
            if loc is not None and loc.text:
                yield SitemapURL(
                    url=loc.text.strip(),
                    lastmod=lastmod.text.strip() if lastmod is not None and lastmod.text else None,
                    source_sitemap=source_url
                )
                
    except ET.ParseError as e:
        logger.warning(f"Failed to parse sitemap {source_url}: {e}")


def is_sitemap_index(content: str) -> bool:
    """Check if content is a sitemap index (vs urlset)."""
    return '<sitemapindex' in content.lower()


def discover_sitemaps(domain: str) -> list[str]:
    """
    Discover all sitemaps for a domain.
    
    1. Check robots.txt for sitemap entries
    2. Try common sitemap locations
    3. Return all found sitemap URLs
    """
    base_url = f"https://www.{domain}"
    sitemaps = set()
    
    robots_url = f"{base_url}/robots.txt"
    robots_content = fetch_url(robots_url)
    if robots_content:
        for sitemap_url in parse_robots_txt(robots_content, base_url):
            sitemaps.add(sitemap_url)
    
    common_locations = [
        f"{base_url}/sitemap.xml",
        f"{base_url}/sitemap_index.xml",
        f"https://{domain}/sitemap.xml",
        f"https://{domain}/sitemap_index.xml",
    ]
    
    for loc in common_locations:
        if loc not in sitemaps:
            content = fetch_url(loc)
            if content and ('<urlset' in content.lower() or '<sitemapindex' in content.lower()):
                sitemaps.add(loc)
    
    return list(sitemaps)


def crawl_sitemaps(domain: str) -> Iterator[SitemapURL]:
    """
    Crawl all sitemaps for a domain and yield URL entries.
    
    Handles sitemap indexes recursively.
    """
    discovered = discover_sitemaps(domain)
    logger.info(f"Discovered {len(discovered)} sitemap entry points for {domain}")
    
    processed = set()
    to_process = list(discovered)
    
    while to_process:
        sitemap_url = to_process.pop(0)
        
        if sitemap_url in processed:
            continue
        processed.add(sitemap_url)
        
        logger.debug(f"Processing sitemap: {sitemap_url}")
        content = fetch_url(sitemap_url)
        if not content:
            continue
        
        if is_sitemap_index(content):
            child_sitemaps = parse_sitemap_index(content, sitemap_url)
            logger.info(f"Sitemap index {sitemap_url} contains {len(child_sitemaps)} child sitemaps")
            for child in child_sitemaps:
                if child not in processed:
                    to_process.append(child)
        else:
            url_count = 0
            for sitemap_entry in parse_sitemap_urlset(content, sitemap_url):
                url_count += 1
                yield sitemap_entry
            logger.info(f"Sitemap {sitemap_url} contains {url_count} URLs")


def get_page_title(url: str) -> str | None:
    """Fetch a page and extract its <title> tag."""
    try:
        response = requests.get(
            url,
            timeout=REQUEST_TIMEOUT,
            headers={'User-Agent': USER_AGENT}
        )
        response.raise_for_status()
        
        content_type = response.headers.get('Content-Type', '')
        if 'text/html' not in content_type.lower():
            return None
        
        content = response.text[:50000]
        
        match = re.search(r'<title[^>]*>(.*?)</title>', content, re.IGNORECASE | re.DOTALL)
        if match:
            title = match.group(1).strip()
            title = re.sub(r'\s+', ' ', title)
            title = title.replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>')
            title = title.replace('&#8211;', '–').replace('&#8212;', '—')
            title = title.replace('&nbsp;', ' ')
            return title[:500]
        
        return None
    except requests.RequestException as e:
        logger.warning(f"Failed to fetch title for {url}: {e}")
        return None
