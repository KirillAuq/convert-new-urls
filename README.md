# Convert.com Blog URL Tracker

Automated daily tracker for new blog posts and pages on [convert.com/blog](https://www.convert.com/blog/).

**Live site:** [https://kirillauq.github.io/convert-new-urls/](https://kirillauq.github.io/convert-new-urls/)

## Overview

This tracker discovers all URLs in the Convert.com blog section daily and reports any new pages.

- **Daily flow (fast, default):** diff the blog sitemaps against `data/seen_urls.json`, then fetch metadata (title, meta description, word count) **only for the new URLs** via DataForSEO On-Page `instant_pages`, with a plain-HTTP fallback.
- **Optional deep crawl (`--full-crawl`):** a DataForSEO On-Page crawl restricted to `/blog` (via a custom robots.txt override), to catch pages that are not in any sitemap. Slow (minutes), so run it weekly rather than daily.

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
# Daily flow: sitemap diff + metadata for new URLs only (fast, ~10s)
python3 -m scripts run

# Same, but re-run today's date (safe: a baseline day stays a baseline,
# earlier finds from the same day are kept)
python3 -m scripts run --force

# Preview without writing files
python3 -m scripts run --dry-run

# Run for a specific date
python3 -m scripts run --date 2024-01-15

# Optional deep crawl restricted to /blog (DataForSEO On-Page, slow)
python3 -m scripts run --full-crawl

# Resume polling an existing DataForSEO crawl task (e.g. after a timeout)
python3 -m scripts run --task-id 12091920-1226-0216-0000-2b3359837de6

# Choose where metadata comes from: auto (default) | dataforseo | http
python3 -m scripts run --metadata-source http

# Fill title / meta description / word count for tracked URLs that lack them
python3 -m scripts backfill-titles                 # HTTP, 6 workers (free)
python3 -m scripts backfill-titles --workers 8 --source dataforseo
python3 -m scripts backfill-titles --all           # refetch everything

# Track entire site instead of just blog / custom prefixes
python3 -m scripts run --whole-site
python3 -m scripts run --path-prefixes "/blog/,/news/"

# Verbose logging
python3 -m scripts run -v
```

`bash run_daily.sh` wraps the daily flow for automation (see [Daily Automation](#daily-automation)).

### Robustness

- DataForSEO calls retry with exponential backoff (connection errors, timeouts, HTTP 429/5xx, DataForSEO 5xxxx codes) and use a 15s connect / 180s read timeout.
- Crawl polling tolerates transient errors and logs `pages crawled` / `in queue` from `crawl_status`.
- If a crawl times out, the error message includes the task id; resume with `--task-id`.
- Metadata failures never abort a run; URLs just keep empty fields and are picked up by `backfill-titles`.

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
| `DATAFORSEO_LOGIN` | DataForSEO API login | (needed for `--full-crawl`; optional for metadata, falls back to HTTP) |
| `DATAFORSEO_PASSWORD` | DataForSEO API password | (same) |
| `INCLUDE_PATH_PREFIXES` | Comma-separated path prefixes | `/blog/,/blog` |

| CLI Flag | Description | Default |
|----------|-------------|---------|
| `--date YYYY-MM-DD` | Run for specific date | Today (America/New_York) |
| `--force` | Re-run an existing day (keeps baseline flag and earlier finds) | Skip if exists |
| `--dry-run` | Don't write files | Write files |
| `--full-crawl` | Also run a DataForSEO crawl limited to the path prefixes | Off (sitemap diff only) |
| `--task-id ID` | Resume polling an existing crawl task (implies `--full-crawl`) | Create new task |
| `--metadata-source S` | `auto`, `dataforseo` or `http` for new-URL metadata | `auto` |
| `--workers N` | Concurrent metadata fetches | 6 |
| `--sitemap-only` | (compat) same as default | – |
| `--max-crawl-pages N` | Max pages for crawl | 3000 |
| `--crawl-timeout M` | Crawl timeout (minutes) | 45 |
| `--path-prefixes P` | Filter to paths | `/blog/,/blog` |
| `--whole-site` | Track entire site | Blog only |
| `--start-url URL` | Crawl start URL | `.../blog/` |
| `--data-dir DIR` | Data directory | `data` |
| `-v, --verbose` | Debug logging | Info level |
| `-q, --quiet` | Only JSON output | Normal logging |

## Daily Automation

The tracker runs from an external machine (not GitHub Actions) at 9 AM ET daily. Credentials stay on that machine.

### `run_daily.sh`

```bash
bash run_daily.sh            # daily flow
bash run_daily.sh --full-crawl   # weekly deep crawl
```

It (1) discards stale local `data/` edits and fast-forwards to `origin/main`, (2) runs `python3 -m scripts run --force`, and (3) prints, as its **last stdout line**, JSON like:

```json
{"ok":true,"summary":{"date":"2026-12-10","is_baseline":false,"new_url_count":2,"new_urls":["..."],"total_seen":799,"errors":[]},"changed_files":["/path/data/days/2026-12-10.json","/path/data/manifest.json","/path/data/seen_urls.json"],"repo_paths":["data/days/2026-12-10.json","data/manifest.json","data/seen_urls.json"],"commit_message":"Daily update 2026-12-10: 2 new URL(s)"}
```

It does **not** push. Push `changed_files` to `main` with whatever credentials you have:

- **Plain git** (token with contents:write): `git add data && git commit -m "<commit_message>" && git push origin main`
- **Composio GitHub connector** (used when the local token is read-only): call `GITHUB_COMMIT_MULTIPLE_FILES` with `owner=KirillAuq`, `repo=convert-new-urls`, `branch=main`, `message=<commit_message>`, and one `upserts` entry per `repo_paths` item (`{"path": <repo path>, "content": "$file:<abs path from changed_files>"}`).

Pushing to `main` triggers the Pages workflow, which publishes the new data.

### Example cron setup (plain git)

```bash
# 14:00 UTC = 9 AM ET (EST), 13:00 UTC = 9 AM ET (EDT); run_daily.sh is idempotent
0 13,14 * * * cd /path/to/convert-new-urls && bash run_daily.sh 2>>daily.log | tail -1
```

### Optional: `scripts/git_push.py`

```bash
export GITHUB_TOKEN="ghp_..."
python3 scripts/git_push.py
```

Only commits files in `data/`; never echoes credentials.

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
      "meta_description": "Short description of the post",
      "word_count": 1492,
      "source": "sitemap",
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

Only HTML pages with 200 status are tracked. Assets (images, PDFs, CSS, JS) and archive pagination (`/blog/page/N`) are excluded from crawl results.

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
   python3 -m scripts run          # baseline (also fetches titles)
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
│   ├── dataforseo.py       # DataForSEO API client (retries, instant_pages, crawl)
│   ├── metadata.py         # Title / description / word count fetching
│   ├── tracker.py          # Main tracking logic
│   ├── git_push.py         # Optional commit/push helper
│   └── requirements.txt    # Python dependencies
├── tests/
│   ├── test_normalize.py
│   ├── test_sitemap.py
│   ├── test_metadata.py
│   ├── test_dataforseo.py
│   ├── conftest.py
│   └── test_tracker.py
├── run_daily.sh             # Daily runner (pull, run, report changed files)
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

- `instant_pages` for per-URL metadata of **new** URLs (daily flow)
- `task_post` / `summary` / `pages` for the optional `--full-crawl`

Crawl settings:
- `start_url`: `https://www.convert.com/blog/`
- Path restriction: `custom_robots_txt` with `robots_txt_merge_mode: override` (`Disallow: /` plus `Allow: /blog/` and `Allow: /blog`), so only the blog is crawled. A 25-page test crawl stayed 100% inside `/blog`.
- `max_crawl_pages`: 3000 (configurable)
- `load_resources` / `enable_javascript`: false (faster, cheaper)
- `allow_subdomains`: false

If DataForSEO fails, the tracker still completes with sitemap data and records the error.

## Credits

Prepared by [AUQ.io](https://auq.io)
