"""Fetch page metadata (title, meta description, word count) for URLs.

Two sources are supported:

* ``http``        - plain HTTP GET of the page, parsed locally. Free and fast.
* ``dataforseo``  - DataForSEO On-Page ``instant_pages`` (one live call per URL).

``fetch_metadata_bulk`` runs lookups with a small thread pool, retries, and
falls back from DataForSEO to plain HTTP per URL.
"""

import html as html_lib
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable

import requests

logger = logging.getLogger(__name__)

USER_AGENT = "ConvertURLTracker/1.0 (+https://github.com/KirillAuq/convert-new-urls)"
HTTP_TIMEOUT = (10, 45)  # (connect, read) seconds
HTTP_RETRIES = 3
HTTP_BACKOFF_BASE = 1.5
DEFAULT_WORKERS = 6


@dataclass
class PageMetadata:
    """Metadata extracted for a single URL."""
    url: str
    title: str | None = None
    meta_description: str | None = None
    word_count: int | None = None
    status_code: int | None = None
    source: str = "http"

    @property
    def ok(self) -> bool:
        return self.title is not None or self.word_count is not None


_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_META_TAG_RE = re.compile(r"<meta\b[^>]*>", re.IGNORECASE | re.DOTALL)
_ATTR_RE = re.compile(r"""([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))""")
_STRIP_BLOCK_RE = re.compile(
    r"<(script|style|noscript|template|svg|nav|header|footer|aside|form)\b.*?</\1\s*>",
    re.IGNORECASE | re.DOTALL,
)
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")
_WORD_RE = re.compile(r"[^\W_]+(?:['’\-][^\W_]+)*", re.UNICODE)
_CONTAINER_RES = [
    re.compile(r"<article\b[^>]*>(.*)</article\s*>", re.IGNORECASE | re.DOTALL),
    re.compile(r"<main\b[^>]*>(.*)</main\s*>", re.IGNORECASE | re.DOTALL),
    re.compile(r"<body\b[^>]*>(.*)</body\s*>", re.IGNORECASE | re.DOTALL),
]


def _clean(text: str, limit: int) -> str:
    text = html_lib.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def parse_html_metadata(html_text: str) -> tuple[str | None, str | None, int | None]:
    """Extract (title, meta_description, word_count) from raw HTML."""
    title = None
    match = _TITLE_RE.search(html_text)
    if match:
        title = _clean(match.group(1), 500) or None

    description = None
    og_description = None
    for tag in _META_TAG_RE.findall(html_text):
        attrs = {}
        for name, v1, v2, v3 in _ATTR_RE.findall(tag):
            attrs[name.lower()] = v1 or v2 or v3
        content = attrs.get("content")
        if not content:
            continue
        if attrs.get("name", "").lower() == "description" and description is None:
            description = _clean(content, 1000) or None
        elif attrs.get("property", "").lower() == "og:description" and og_description is None:
            og_description = _clean(content, 1000) or None
    description = description or og_description

    word_count = count_words(html_text)
    return title, description, word_count


def count_words(html_text: str) -> int | None:
    """Rough visible word count of the main content of an HTML page."""
    body = _COMMENT_RE.sub(" ", html_text)
    for pattern in _CONTAINER_RES:
        m = pattern.search(body)
        if m:
            body = m.group(1)
            break
    else:
        return None
    body = _STRIP_BLOCK_RE.sub(" ", body)
    text = html_lib.unescape(_TAG_RE.sub(" ", body))
    return len(_WORD_RE.findall(text))


def fetch_metadata_http(
    url: str,
    session: requests.Session | None = None,
    retries: int = HTTP_RETRIES,
    sleep: Callable[[float], None] = time.sleep,
) -> PageMetadata:
    """Fetch metadata via a plain HTTP GET with retries and backoff."""
    getter = session or requests
    last_error = None
    for attempt in range(retries):
        try:
            resp = getter.get(
                url,
                timeout=HTTP_TIMEOUT,
                headers={"User-Agent": USER_AGENT, "Accept": "text/html,*/*;q=0.5"},
            )
            if resp.status_code == 429 or resp.status_code >= 500:
                last_error = f"HTTP {resp.status_code}"
            else:
                meta = PageMetadata(url=url, status_code=resp.status_code, source="http")
                if resp.status_code == 200 and "html" in resp.headers.get("Content-Type", "").lower():
                    meta.title, meta.meta_description, meta.word_count = parse_html_metadata(resp.text)
                return meta
        except requests.RequestException as e:
            last_error = str(e)
        if attempt < retries - 1:
            sleep(HTTP_BACKOFF_BASE ** (attempt + 1))
    logger.warning(f"Metadata fetch failed for {url}: {last_error}")
    return PageMetadata(url=url, source="http")


def fetch_metadata_dataforseo(url: str, client) -> PageMetadata:
    """Fetch metadata via DataForSEO instant_pages (raises DataForSEOError)."""
    return client.instant_page(url)


def fetch_metadata_bulk(
    urls: list[str],
    source: str = "http",
    workers: int = DEFAULT_WORKERS,
    client=None,
    progress_every: int = 100,
) -> dict[str, PageMetadata]:
    """Fetch metadata for many URLs. Returns {url: PageMetadata}.

    source: "http", "dataforseo", or "auto" (DataForSEO if credentials exist,
    otherwise HTTP). DataForSEO failures fall back to HTTP per URL.
    """
    from .dataforseo import DataForSEOClient, DataForSEOError

    if source not in ("http", "dataforseo", "auto"):
        raise ValueError(f"Unknown metadata source: {source}")

    if source in ("dataforseo", "auto") and client is None:
        try:
            client = DataForSEOClient()
        except DataForSEOError as e:
            if source == "dataforseo":
                raise
            logger.info(f"DataForSEO unavailable ({e}); using HTTP for metadata")
            client = None

    session = requests.Session()
    results: dict[str, PageMetadata] = {}
    done = 0

    def work(url: str) -> PageMetadata:
        if client is not None:
            try:
                meta = fetch_metadata_dataforseo(url, client)
                if meta.ok:
                    return meta
            except DataForSEOError as e:
                logger.warning(f"instant_pages failed for {url}: {e}; falling back to HTTP")
        return fetch_metadata_http(url, session=session)

    if not urls:
        return results

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for url, meta in zip(urls, pool.map(work, urls)):
            results[url] = meta
            done += 1
            if progress_every and done % progress_every == 0:
                logger.info(f"Metadata progress: {done}/{len(urls)}")
    return results
