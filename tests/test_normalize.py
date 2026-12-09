"""Tests for URL normalization."""

import pytest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from scripts.normalize import (
    normalize_url,
    is_allowed_domain,
    is_html_content_type,
    should_include_url,
    matches_path_prefix,
)


class TestNormalizeUrl:
    """Tests for normalize_url function."""
    
    def test_basic_normalization(self):
        """Basic URL is normalized correctly."""
        result = normalize_url("https://www.convert.com/blog/")
        assert result == "https://convert.com/blog"
    
    def test_strips_www(self):
        """www prefix is stripped."""
        assert normalize_url("https://www.convert.com/page") == "https://convert.com/page"
        assert normalize_url("https://convert.com/page") == "https://convert.com/page"
    
    def test_lowercase_host(self):
        """Host is lowercased."""
        assert normalize_url("https://WWW.CONVERT.COM/Page") == "https://convert.com/Page"
    
    def test_strips_fragments(self):
        """URL fragments are stripped."""
        assert normalize_url("https://convert.com/page#section") == "https://convert.com/page"
    
    def test_strips_tracking_params(self):
        """Tracking parameters are stripped."""
        result = normalize_url("https://convert.com/page?utm_source=google&utm_medium=cpc")
        assert result == "https://convert.com/page"
        
        result = normalize_url("https://convert.com/page?gclid=abc123")
        assert result == "https://convert.com/page"
        
        result = normalize_url("https://convert.com/page?fbclid=xyz")
        assert result == "https://convert.com/page"
    
    def test_preserves_content_params(self):
        """Content-bearing parameters are preserved."""
        result = normalize_url("https://convert.com/search?q=test")
        assert "q=test" in result
        
        result = normalize_url("https://convert.com/page?page=2")
        assert "page=2" in result
    
    def test_strips_trailing_slash(self):
        """Trailing slashes are stripped (except root)."""
        assert normalize_url("https://convert.com/blog/") == "https://convert.com/blog"
        assert normalize_url("https://convert.com/") == "https://convert.com/"
    
    def test_normalizes_multiple_slashes(self):
        """Multiple slashes are normalized."""
        assert normalize_url("https://convert.com//blog///post") == "https://convert.com/blog/post"
    
    def test_excludes_assets(self):
        """Asset URLs return None."""
        assert normalize_url("https://convert.com/image.jpg") is None
        assert normalize_url("https://convert.com/file.pdf") is None
        assert normalize_url("https://convert.com/style.css") is None
        assert normalize_url("https://convert.com/script.js") is None
        assert normalize_url("https://convert.com/font.woff2") is None
    
    def test_excludes_other_domains(self):
        """URLs from other domains return None."""
        assert normalize_url("https://google.com/page") is None
        assert normalize_url("https://subdomain.convert.com/page") is None
        assert normalize_url("https://app.convert.com/dashboard") is None
    
    def test_excludes_non_http(self):
        """Non-HTTP URLs return None."""
        assert normalize_url("ftp://convert.com/file") is None
        assert normalize_url("mailto:test@convert.com") is None
        assert normalize_url("javascript:void(0)") is None
    
    def test_uses_canonical_when_provided(self):
        """Canonical URL is used when provided."""
        result = normalize_url(
            "https://convert.com/old-url",
            canonical="https://convert.com/canonical-url"
        )
        assert result == "https://convert.com/canonical-url"
    
    def test_empty_and_invalid_urls(self):
        """Empty and invalid URLs return None."""
        assert normalize_url("") is None
        assert normalize_url(None) is None
        assert normalize_url("not a url") is None
    
    def test_converts_http_to_https(self):
        """HTTP is normalized to HTTPS."""
        result = normalize_url("http://convert.com/page")
        assert result == "https://convert.com/page"


class TestIsAllowedDomain:
    """Tests for is_allowed_domain function."""
    
    def test_exact_match(self):
        """Exact domain match."""
        assert is_allowed_domain("convert.com", "convert.com") is True
    
    def test_www_prefix(self):
        """www prefix is handled."""
        assert is_allowed_domain("www.convert.com", "convert.com") is True
        assert is_allowed_domain("convert.com", "www.convert.com") is True
    
    def test_subdomain_rejected(self):
        """Subdomains are rejected."""
        assert is_allowed_domain("app.convert.com", "convert.com") is False
        assert is_allowed_domain("blog.convert.com", "convert.com") is False
    
    def test_different_domain_rejected(self):
        """Different domains are rejected."""
        assert is_allowed_domain("convert.io", "convert.com") is False
        assert is_allowed_domain("convertcom.com", "convert.com") is False


class TestIsHtmlContentType:
    """Tests for is_html_content_type function."""
    
    def test_text_html(self):
        """text/html is recognized."""
        assert is_html_content_type("text/html") is True
        assert is_html_content_type("text/html; charset=utf-8") is True
    
    def test_xhtml(self):
        """XHTML is recognized."""
        assert is_html_content_type("application/xhtml+xml") is True
    
    def test_non_html(self):
        """Non-HTML types are rejected."""
        assert is_html_content_type("application/json") is False
        assert is_html_content_type("text/plain") is False
        assert is_html_content_type("image/png") is False
    
    def test_empty_allowed(self):
        """Empty/None content type is allowed (assume HTML)."""
        assert is_html_content_type("") is True
        assert is_html_content_type(None) is True


class TestMatchesPathPrefix:
    """Tests for matches_path_prefix function."""
    
    def test_exact_match(self):
        """Exact path matches."""
        assert matches_path_prefix("https://convert.com/blog", ["/blog"]) is True
        assert matches_path_prefix("https://convert.com/blog/", ["/blog/"]) is True
    
    def test_prefix_match(self):
        """Path prefix matches."""
        assert matches_path_prefix("https://convert.com/blog/post-1", ["/blog/"]) is True
        assert matches_path_prefix("https://convert.com/blog/category/seo", ["/blog/"]) is True
    
    def test_no_match(self):
        """Non-matching paths are rejected."""
        assert matches_path_prefix("https://convert.com/about", ["/blog/"]) is False
        assert matches_path_prefix("https://convert.com/blogger", ["/blog/"]) is False
    
    def test_multiple_prefixes(self):
        """Multiple prefixes can be checked."""
        prefixes = ["/blog/", "/news/"]
        assert matches_path_prefix("https://convert.com/blog/post", prefixes) is True
        assert matches_path_prefix("https://convert.com/news/item", prefixes) is True
        assert matches_path_prefix("https://convert.com/about", prefixes) is False
    
    def test_empty_prefixes_allows_all(self):
        """Empty prefix list allows all paths."""
        assert matches_path_prefix("https://convert.com/anything", []) is True
        assert matches_path_prefix("https://convert.com/anything", None) is True
    
    def test_blog_index(self):
        """Blog index path is matched."""
        prefixes = ["/blog/", "/blog"]
        assert matches_path_prefix("https://convert.com/blog", prefixes) is True
        assert matches_path_prefix("https://convert.com/blog/", prefixes) is True


class TestShouldIncludeUrl:
    """Tests for should_include_url function."""
    
    def test_valid_url_no_status(self):
        """Valid URL without status info is included."""
        assert should_include_url("https://convert.com/page") is True
    
    def test_200_status_included(self):
        """200 status is included."""
        assert should_include_url("https://convert.com/page", status_code=200) is True
    
    def test_non_200_excluded(self):
        """Non-200 statuses are excluded."""
        assert should_include_url("https://convert.com/page", status_code=404) is False
        assert should_include_url("https://convert.com/page", status_code=301) is False
        assert should_include_url("https://convert.com/page", status_code=500) is False
    
    def test_non_html_excluded(self):
        """Non-HTML content types are excluded."""
        assert should_include_url(
            "https://convert.com/data",
            content_type="application/json"
        ) is False
    
    def test_asset_excluded(self):
        """Asset URLs are excluded."""
        assert should_include_url("https://convert.com/image.png") is False
    
    def test_path_prefix_filtering(self):
        """Path prefix filtering works."""
        prefixes = ["/blog/", "/blog"]
        assert should_include_url("https://convert.com/blog/post", path_prefixes=prefixes) is True
        assert should_include_url("https://convert.com/about", path_prefixes=prefixes) is False
    
    def test_no_prefix_allows_all(self):
        """No path prefix allows all URLs."""
        assert should_include_url("https://convert.com/about", path_prefixes=None) is True
        assert should_include_url("https://convert.com/anything", path_prefixes=[]) is True


def test_crawl_excludes_archive_pagination():
    from scripts.normalize import should_include_url
    assert not should_include_url("https://www.convert.com/blog/page/117/", status_code=200, path_prefixes=["/blog/"])
    assert should_include_url("https://www.convert.com/blog/a-b-testing/post/", status_code=200, path_prefixes=["/blog/"])
