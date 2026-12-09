"""URL normalization for consistent comparison."""

import re
from urllib.parse import urlparse, urlunparse, parse_qs, urlencode


DEFAULT_PATH_PREFIXES = ['/blog/', '/blog']

TRACKING_PARAMS = {
    'utm_source', 'utm_medium', 'utm_campaign', 'utm_term', 'utm_content',
    'utm_id', 'utm_source_platform', 'utm_creative_format', 'utm_marketing_tactic',
    'gclid', 'gclsrc', 'dclid', 'fbclid', 'msclkid', 'twclid', 'li_fat_id',
    'mc_cid', 'mc_eid', 'oly_enc_id', 'oly_anon_id', '_hsenc', '_hsmi',
    'hsa_acc', 'hsa_cam', 'hsa_grp', 'hsa_ad', 'hsa_src', 'hsa_tgt',
    'hsa_kw', 'hsa_mt', 'hsa_net', 'hsa_ver', 'hsa_la', 'hsa_ol',
    'ref', 'source', 'spm', 'cid', 'sid',
}

CONTENT_BEARING_PARAMS = {
    'page', 'p', 'id', 'slug', 'category', 'tag', 'type', 'q', 'query',
    'search', 'product', 'article', 'post', 'section', 'lang', 'language',
    'v', 'version', 'tab', 'view',
}

ASSET_EXTENSIONS = {
    '.jpg', '.jpeg', '.png', '.gif', '.svg', '.webp', '.ico', '.bmp', '.tiff',
    '.pdf', '.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx',
    '.zip', '.rar', '.tar', '.gz', '.7z',
    '.mp3', '.mp4', '.avi', '.mov', '.wmv', '.flv', '.webm', '.ogg', '.wav',
    '.css', '.js', '.json', '.xml', '.woff', '.woff2', '.ttf', '.eot',
    '.exe', '.dmg', '.apk', '.ipa',
}


def normalize_url(url: str, canonical: str = None) -> str | None:
    """
    Normalize a URL for consistent comparison.
    
    Returns None if the URL should be excluded (asset, non-HTML, etc.)
    """
    if canonical:
        url = canonical
    
    if not url:
        return None
    
    try:
        parsed = urlparse(url)
    except Exception:
        return None
    
    scheme = parsed.scheme.lower()
    if scheme not in ('http', 'https'):
        return None
    
    host = parsed.hostname
    if not host:
        return None
    host = host.lower()
    
    if host.startswith('www.'):
        host = host[4:]
    
    path = parsed.path or '/'
    
    if not is_allowed_domain(host, 'convert.com'):
        return None
    
    path_lower = path.lower()
    for ext in ASSET_EXTENSIONS:
        if path_lower.endswith(ext):
            return None
    
    path = re.sub(r'/+', '/', path)
    if path != '/' and path.endswith('/'):
        path = path[:-1]
    
    query_params = parse_qs(parsed.query, keep_blank_values=False)
    
    filtered_params = {}
    for key, values in query_params.items():
        key_lower = key.lower()
        if key_lower not in TRACKING_PARAMS:
            if key_lower in CONTENT_BEARING_PARAMS or len(query_params) <= 2:
                filtered_params[key] = values
    
    if filtered_params:
        sorted_params = sorted(filtered_params.items())
        query_string = urlencode(sorted_params, doseq=True)
    else:
        query_string = ''
    
    normalized = urlunparse((
        'https',
        host,
        path,
        '',
        query_string,
        ''
    ))
    
    return normalized


def is_allowed_domain(host: str, target_domain: str) -> bool:
    """Check if host is the target domain (not a subdomain)."""
    host = host.lower()
    if host.startswith('www.'):
        host = host[4:]
    target = target_domain.lower()
    if target.startswith('www.'):
        target = target[4:]
    
    return host == target


def is_html_content_type(content_type: str) -> bool:
    """Check if content type indicates HTML."""
    if not content_type:
        return True
    content_type = content_type.lower()
    return 'text/html' in content_type or 'application/xhtml' in content_type


def matches_path_prefix(url: str, path_prefixes: list[str]) -> bool:
    """
    Check if a URL path matches any of the allowed path prefixes.
    
    Args:
        url: The URL to check (can be normalized or raw)
        path_prefixes: List of path prefixes to match (e.g., ['/blog/', '/blog'])
    
    Returns:
        True if the URL path starts with any of the prefixes
    """
    if not path_prefixes:
        return True
    
    try:
        parsed = urlparse(url)
        path = parsed.path or '/'
        
        for prefix in path_prefixes:
            if path == prefix or path.startswith(prefix.rstrip('/') + '/'):
                return True
            if prefix == path.rstrip('/'):
                return True
        
        return False
    except Exception:
        return False


PAGINATION_RE = re.compile(r"/page/\d+$")


def should_include_url(
    url: str,
    status_code: int = None,
    content_type: str = None,
    path_prefixes: list[str] = None,
) -> bool:
    """
    Determine if a URL should be included in tracking.
    
    - From sitemap: include if normalizable and matches path prefix
    - From crawl: include if 200 status, HTML content type, and matches path prefix
    """
    if status_code is not None and status_code != 200:
        return False
    
    if content_type is not None and not is_html_content_type(content_type):
        return False
    
    normalized = normalize_url(url)
    if normalized is None:
        return False
    
    if path_prefixes and not matches_path_prefix(normalized, path_prefixes):
        return False
    
    # Archive pagination (/blog/page/2) is not content; it would show up as a
    # "new URL" every time the archive grows.
    if PAGINATION_RE.search(normalized):
        return False
    
    return True
