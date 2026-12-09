"""Tests for sitemap parsing."""

import pytest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from scripts.sitemap import (
    parse_robots_txt,
    parse_sitemap_index,
    parse_sitemap_urlset,
    is_sitemap_index,
)


SAMPLE_ROBOTS_TXT = """
User-agent: *
Disallow: /admin/

Sitemap: https://www.example.com/sitemap_index.xml
Sitemap: https://www.example.com/sitemap2.xml
"""

SAMPLE_SITEMAP_INDEX = """<?xml version="1.0" encoding="UTF-8"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
    <sitemap>
        <loc>https://www.example.com/page-sitemap.xml</loc>
        <lastmod>2024-01-01T00:00:00+00:00</lastmod>
    </sitemap>
    <sitemap>
        <loc>https://www.example.com/blog-sitemap.xml</loc>
    </sitemap>
</sitemapindex>
"""

SAMPLE_URLSET = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
    <url>
        <loc>https://www.example.com/</loc>
        <lastmod>2024-01-15T12:00:00+00:00</lastmod>
    </url>
    <url>
        <loc>https://www.example.com/about/</loc>
    </url>
    <url>
        <loc>https://www.example.com/contact/</loc>
        <lastmod>2024-01-10T08:30:00+00:00</lastmod>
    </url>
</urlset>
"""


class TestParseRobotsTxt:
    """Tests for parse_robots_txt function."""
    
    def test_extracts_sitemaps(self):
        """Sitemap URLs are extracted."""
        result = parse_robots_txt(SAMPLE_ROBOTS_TXT, "https://www.example.com")
        assert len(result) == 2
        assert "https://www.example.com/sitemap_index.xml" in result
        assert "https://www.example.com/sitemap2.xml" in result
    
    def test_empty_robots(self):
        """Empty robots.txt returns empty list."""
        result = parse_robots_txt("", "https://example.com")
        assert result == []
    
    def test_no_sitemaps(self):
        """Robots.txt without sitemaps returns empty list."""
        result = parse_robots_txt("User-agent: *\nDisallow: /", "https://example.com")
        assert result == []
    
    def test_case_insensitive(self):
        """Sitemap directive is case-insensitive."""
        result = parse_robots_txt("SITEMAP: https://example.com/sitemap.xml", "https://example.com")
        assert len(result) == 1


class TestParseSitemapIndex:
    """Tests for parse_sitemap_index function."""
    
    def test_extracts_child_sitemaps(self):
        """Child sitemap URLs are extracted."""
        result = parse_sitemap_index(SAMPLE_SITEMAP_INDEX, "https://example.com/sitemap_index.xml")
        assert len(result) == 2
        assert "https://www.example.com/page-sitemap.xml" in result
        assert "https://www.example.com/blog-sitemap.xml" in result
    
    def test_invalid_xml(self):
        """Invalid XML returns empty list."""
        result = parse_sitemap_index("not xml", "https://example.com/sitemap.xml")
        assert result == []


class TestParseSitemapUrlset:
    """Tests for parse_sitemap_urlset function."""
    
    def test_extracts_urls(self):
        """URLs are extracted from urlset."""
        result = list(parse_sitemap_urlset(SAMPLE_URLSET, "https://example.com/sitemap.xml"))
        assert len(result) == 3
        
        urls = [r.url for r in result]
        assert "https://www.example.com/" in urls
        assert "https://www.example.com/about/" in urls
        assert "https://www.example.com/contact/" in urls
    
    def test_extracts_lastmod(self):
        """lastmod is extracted when present."""
        result = list(parse_sitemap_urlset(SAMPLE_URLSET, "https://example.com/sitemap.xml"))
        
        url_map = {r.url: r for r in result}
        assert url_map["https://www.example.com/"].lastmod == "2024-01-15T12:00:00+00:00"
        assert url_map["https://www.example.com/about/"].lastmod is None
        assert url_map["https://www.example.com/contact/"].lastmod == "2024-01-10T08:30:00+00:00"
    
    def test_source_sitemap_recorded(self):
        """Source sitemap URL is recorded."""
        result = list(parse_sitemap_urlset(SAMPLE_URLSET, "https://example.com/sitemap.xml"))
        for entry in result:
            assert entry.source_sitemap == "https://example.com/sitemap.xml"
    
    def test_invalid_xml(self):
        """Invalid XML yields no results."""
        result = list(parse_sitemap_urlset("not xml", "https://example.com/sitemap.xml"))
        assert result == []


class TestIsSitemapIndex:
    """Tests for is_sitemap_index function."""
    
    def test_identifies_index(self):
        """Sitemap index is identified."""
        assert is_sitemap_index(SAMPLE_SITEMAP_INDEX) is True
    
    def test_identifies_urlset(self):
        """Urlset is not identified as index."""
        assert is_sitemap_index(SAMPLE_URLSET) is False
    
    def test_case_insensitive(self):
        """Check is case-insensitive."""
        assert is_sitemap_index("<SITEMAPINDEX>") is True
