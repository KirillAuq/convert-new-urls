# Convert.com Blog URL Tracker

Automated daily tracker for new blog posts and pages on [convert.com/blog](https://www.convert.com/blog/).

**Live site:** [https://kirillauq.github.io/convert-new-urls/](https://kirillauq.github.io/convert-new-urls/)

## Overview

This tracker discovers all URLs in the Convert.com blog section daily and reports any new pages. It combines two data sources:

1. **Sitemaps** – Parses XML sitemaps from robots.txt and common locations
2. **DataForSEO On-Page API** – Crawls the site for pages that may not be in sitemaps

The tracker normalizes URLs to avoid false positives (strips tracking params, standardizes www/non-www, removes trailing slashes, etc.) and stores results in JSON files. A static site displays the data with search, filtering, and CSV export.

## Architecture

```
External runner (Linux box with creds)
         │
         ├── Runs: python3 -m scripts run
         ├── Commits data files
         └── Pushes to main
                   │
                   ▼
         GitHub Actions (pages.yml)
                   │
                   └── Deploys to GitHub Pages
```

**No secrets are stored in GitHub.** The DataForSEO credentials are only on the external runner machine.

## Scope

By default, the tracker monitors only the `/blog/` section of convert.com. This is controlled by:

- **Environment variable:** `INCLUDE_PATH_PREFIXES` (comma-separated, e.g., `/blog/,/blog`)
- **CLI flag:** `--path-prefixes "/blog/,/blog"` or `--whole-site` to track everything

The DataForSEO crawl starts at `https://www.convert.com/blog/` by default.

## Running the Tracker

### Prerequisites

- Python 3.10+
- `requests` library: `pip install requests`
- DataForSEO credentials (for crawl mode)

### Installation

```bash
git clone https://github.com/KirillAuq/convert-new-urls.git
cd convert-new-urls
pip install -r scripts/requirements.txt
```

### Commands

```bash
# Run daily discovery (sitemaps + DataForSEO crawl)
DATAFORSEO_LOGIN=your_login DATAFORSEO_PASSWORD=your_pass python3 -m scripts run

# Sitemap-only mode (no DataForSEO required)
python3 -m scripts run --sitemap-only

# Dry run (preview without writing files)
python3 -m scripts run --dry-run

# Run for a specific date
python3 -m scripts run --date 2024-01-15

# Force overwrite existing day data
python3 -m scripts run --force

# Track entire site instead of just blog
python3 -m scripts run --whole-site

# Custom path prefixes
python3 -m scripts run --path-prefixes "/blog/,/news/"

# Verbose logging
python3 -m scripts run -v
```

### Output

The command prints a JSON summary line to stdout:

```json
{"date":"2024-01-15","is_baseline":false,"new_url_count":3,"new_urls":["https://convert.com/blog/new-post"],"total_seen":800,"errors":[]}
```

Exit codes:
- `0` – Success
- `1` – Errors occurred (but sitemap data may still be valid)

### Configuration

| Environment Variable | Description | Default |
|---------------------|-------------|---------|
| `DATAFORSEO_LOGIN` | DataForSEO API login | (required for crawl) |
| `DATAFORSEO_PASSWORD` | DataForSEO API password | (required for crawl) |
| `INCLUDE_PATH_PREFIXES` | Comma-separated path prefixes | `/blog/,/blog` |

| CLI Flag | Description | Default |
|----------|-------------|---------|
| `--date YYYY-MM-DD` | Run for specific date | Today (America/New_York) |
| `--force` | Overwrite existing day | Skip if exists |
| `--dry-run` | Don't write files | Write files |
| `--sitemap-only` | Skip DataForSEO crawl | Use both sources |
| `--max-crawl-pages N` | Max pages for crawl | 3000 |
| `--crawl-timeout M` | Crawl timeout (minutes) | 45 |
| `--path-prefixes P` | Filter to paths | `/blog/,/blog` |
| `--whole-site` | Track entire site | Blog only |
| `--start-url URL` | Crawl start URL | `.../blog/` |
| `--data-dir DIR` | Data directory | `data` |
| `-v, --verbose` | Debug logging | Info level |
| `-q, --quiet` | Only JSON output | Normal logging |

## Daily Automation

The tracker is designed to run from an external machine (not GitHub Actions) at 9 AM ET daily.

### Example cron setup

```bash
# Run daily at 9 AM ET (adjust for DST)
# 14:00 UTC = 9 AM ET (EST), 13:00 UTC = 9 AM ET (EDT)
0 13,14 * * * /path/to/run-tracker.sh
```

### Example runner script (`run-tracker.sh`)

```bash
#!/bin/bash
set -e

# Check if it's 9 AM in New York
NY_HOUR=$(TZ="America/New_York" date +%H)
if [ "$NY_HOUR" != "09" ]; then
    echo "Not 9 AM ET, skipping"
    exit 0
fi

# Check if already ran today
TODAY=$(TZ="America/New_York" date +%Y-%m-%d)
cd /path/to/convert-new-urls
if [ -f "data/days/${TODAY}.json" ]; then
    echo "Already ran today, skipping"
    exit 0
fi

# Pull latest
git pull origin main

# Run tracker
export DATAFORSEO_LOGIN="your_login"
export DATAFORSEO_PASSWORD="your_password"
python3 -m scripts run

# Commit and push
git add data/
git commit -m "Update URL data for ${TODAY}"
git push origin main
```

### Optional: Helper push script

A helper script is included for committing and pushing:

```bash
export GITHUB_TOKEN="ghp_..."
python3 scripts/git_push.py
```

This script:
- Only commits files in `data/`
- Never echoes credentials
- Uses the token for authentication

## Data Files

| File | Description |
|------|-------------|
| `data/seen_urls.json` | Master list of all seen URLs with first_seen date |
| `data/manifest.json` | Index for the frontend (day counts, last updated) |
| `data/days/YYYY-MM-DD.json` | Per-day new URLs with metadata |

### Day file format

```json
{
  "date": "2024-01-15",
  "is_baseline": false,
  "new_url_count": 3,
  "urls": [
    {
      "url": "https://www.convert.com/blog/new-post/",
      "first_seen": "2024-01-15",
      "title": "New Blog Post Title",
      "source": "both",
      "lastmod": "2024-01-15T10:00:00+00:00",
      "status_code": 200
    }
  ],
  "errors": []
}
```

## URL Normalization

URLs are normalized to prevent false duplicates:

- Lowercase hostname
- Strip `www.` prefix
- Remove fragments (`#section`)
- Remove tracking params (`utm_*`, `gclid`, `fbclid`, etc.)
- Normalize trailing slashes
- Convert HTTP to HTTPS
- Respect canonical URLs from crawl data
- Filter to path prefixes (e.g., `/blog/`)

Only HTML pages with 200 status are tracked. Assets (images, PDFs, CSS, JS) are excluded.

## Frontend

The static site at `docs/` is deployed to GitHub Pages automatically on pushes to main.

Features:
- Today's new URLs with clickable links and titles
- History grouped by date (collapsible)
- Search/filter box
- CSV export
- Last updated timestamp (ET)
- Methodology notes

### Manual deployment

The GitHub Actions workflow (`pages.yml`) deploys automatically. To trigger manually:

1. Go to Actions > "Deploy to GitHub Pages"
2. Click "Run workflow"

## Setup Instructions

### For Kirill (repository owner)

1. **Enable GitHub Pages:**
   - Go to Settings > Pages
   - Set Source to "GitHub Actions"

2. **Set up the external runner:**
   - On your Linux box, clone this repo
   - Set environment variables:
     ```bash
     export DATAFORSEO_LOGIN="your_login"
     export DATAFORSEO_PASSWORD="your_password"
     export GITHUB_TOKEN="ghp_..."  # Fine-grained PAT with contents:write
     ```
   - Add a cron job for 9 AM ET (see above)

3. **First manual run (optional):**
   ```bash
   cd convert-new-urls
   python3 -m scripts run --sitemap-only
   git add data/
   git commit -m "Initial baseline"
   git push origin main
   ```

No GitHub secrets are needed in the repository settings.

## Development

### Running tests

```bash
pip install pytest
pytest tests/ -v
```

### Project structure

```
├── .github/workflows/
│   └── pages.yml           # GitHub Pages deployment
├── scripts/
│   ├── __init__.py
│   ├── __main__.py         # CLI entry point
│   ├── normalize.py        # URL normalization
│   ├── sitemap.py          # Sitemap crawler
│   ├── dataforseo.py       # DataForSEO API client
│   ├── tracker.py          # Main tracking logic
│   ├── git_push.py         # Optional commit/push helper
│   └── requirements.txt    # Python dependencies
├── tests/
│   ├── test_normalize.py
│   ├── test_sitemap.py
│   └── test_tracker.py
├── docs/                    # Static frontend
│   ├── index.html
│   ├── styles.css
│   └── app.js
├── data/                    # Generated data (committed)
│   ├── manifest.json
│   ├── seen_urls.json
│   └── days/
└── README.md
```

## DataForSEO Notes

The tracker uses the [DataForSEO On-Page API](https://docs.dataforseo.com/v3/on_page/):

- `task_post` to create a crawl task
- `summary` to poll for completion
- `pages` to retrieve crawled pages

Settings:
- `start_url`: `https://www.convert.com/blog/`
- `max_crawl_pages`: 3000 (configurable)
- `load_resources`: false (faster, cheaper)
- `enable_javascript`: false (faster, cheaper)
- `allow_subdomains`: false

If DataForSEO fails, the tracker still completes with sitemap data and records the error.

## Credits

Prepared by [AUQ.io](https://auq.io)
