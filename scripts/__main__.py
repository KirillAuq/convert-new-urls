"""CLI entry point for the URL tracker."""

import argparse
import logging
import os
import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .tracker import URLTracker
from .normalize import DEFAULT_PATH_PREFIXES


def parse_date(date_str: str) -> date:
    """Parse a date string in YYYY-MM-DD format."""
    try:
        return datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        raise argparse.ArgumentTypeError(f"Invalid date format: {date_str} (use YYYY-MM-DD)")


def main():
    parser = argparse.ArgumentParser(
        description="Discover and track new URLs on convert.com",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python -m scripts run                    # Run for today (blog only by default)
  python -m scripts run --date 2024-01-15  # Run for a specific date
  python -m scripts run --dry-run          # Preview without writing files
  python -m scripts run --force            # Overwrite existing day data
  python -m scripts run --full-crawl       # Also run a DataForSEO crawl limited to /blog
  python -m scripts run --task-id ID       # Resume polling an existing crawl task
  python -m scripts backfill-titles        # Fill missing titles/descriptions/word counts
  python -m scripts run --whole-site       # Track the entire site, not just blog

Environment variables:
  DATAFORSEO_LOGIN       DataForSEO API login
  DATAFORSEO_PASSWORD    DataForSEO API password
  INCLUDE_PATH_PREFIXES  Comma-separated path prefixes (overrides default /blog/)
        """
    )
    
    subparsers = parser.add_subparsers(dest="command", help="Command to run")
    
    run_parser = subparsers.add_parser("run", help="Run URL discovery")
    run_parser.add_argument(
        "--date",
        type=parse_date,
        default=None,
        help="Date to run for (YYYY-MM-DD, defaults to today in America/New_York)"
    )
    run_parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing day data if present"
    )
    run_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Don't write any files, just show what would be done"
    )
    run_parser.add_argument(
        "--sitemap-only",
        action="store_true",
        help="(default behavior, kept for compatibility) Sitemap diff only, no DataForSEO crawl"
    )
    run_parser.add_argument(
        "--full-crawl",
        action="store_true",
        help="Also run a DataForSEO On-Page crawl restricted to the tracked path prefixes (slow)"
    )
    run_parser.add_argument(
        "--task-id",
        type=str,
        default=None,
        help="Resume polling an existing DataForSEO crawl task instead of creating one (implies --full-crawl)"
    )
    run_parser.add_argument(
        "--metadata-source",
        choices=["auto", "dataforseo", "http"],
        default="auto",
        help="Where to fetch title/description/word count for new URLs "
             "(auto = DataForSEO instant_pages with HTTP fallback; default: auto)"
    )
    run_parser.add_argument(
        "--workers",
        type=int,
        default=6,
        help="Concurrent metadata fetches (default: 6)"
    )
    run_parser.add_argument(
        "--max-crawl-pages",
        type=int,
        default=3000,
        help="Maximum pages for DataForSEO to crawl (default: 3000)"
    )
    run_parser.add_argument(
        "--crawl-timeout",
        type=int,
        default=45,
        help="Timeout in minutes for DataForSEO crawl (default: 45)"
    )
    run_parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("data"),
        help="Directory for data files (default: data)"
    )
    run_parser.add_argument(
        "--path-prefixes",
        type=str,
        default=None,
        help="Comma-separated path prefixes to filter URLs (default: /blog/,/blog). Set to empty string to track all paths."
    )
    run_parser.add_argument(
        "--start-url",
        type=str,
        default=None,
        help="Starting URL for crawl (default: https://www.convert.com/blog/)"
    )
    run_parser.add_argument(
        "--whole-site",
        action="store_true",
        help="Track the whole site (no path prefix filtering, start from homepage)"
    )
    run_parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Enable verbose logging"
    )
    run_parser.add_argument(
        "-q", "--quiet",
        action="store_true",
        help="Suppress all output except the final JSON summary"
    )
    
    bf = subparsers.add_parser(
        "backfill-titles",
        help="Fill title / meta description / word count for tracked URLs missing them",
    )
    bf.add_argument("--data-dir", type=Path, default=Path("data"), help="Directory for data files (default: data)")
    bf.add_argument("--workers", type=int, default=6, help="Concurrent fetches (default: 6)")
    bf.add_argument(
        "--source", choices=["http", "dataforseo", "auto"], default="http",
        help="Metadata source (default: http, which is free)",
    )
    bf.add_argument("--all", action="store_true", dest="refetch_all", help="Refetch every URL, not only those missing metadata")
    bf.add_argument("--dry-run", action="store_true", help="Fetch but don't write any files")
    bf.add_argument("-v", "--verbose", action="store_true", help="Enable verbose logging")
    bf.add_argument("-q", "--quiet", action="store_true", help="Suppress all output except the final JSON summary")
    
    args = parser.parse_args()
    
    if args.command is None:
        parser.print_help()
        sys.exit(1)
    
    if args.command == "backfill-titles":
        log_level = logging.WARNING if args.quiet else (logging.DEBUG if args.verbose else logging.INFO)
        logging.basicConfig(
            level=log_level,
            format="%(asctime)s [%(levelname)s] %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        import json
        tracker = URLTracker(domain="convert.com", data_dir=args.data_dir)
        try:
            result = tracker.backfill_metadata(
                source=args.source,
                workers=args.workers,
                refetch_all=args.refetch_all,
                dry_run=args.dry_run,
            )
        except Exception as e:
            logging.exception("Fatal error during backfill")
            print(json.dumps({"command": "backfill-titles", "errors": [str(e)]}, separators=(',', ':')))
            sys.exit(1)
        print(json.dumps(result, separators=(',', ':')))
        sys.exit(1 if result["errors"] else 0)
    
    if args.command == "run":
        log_level = logging.WARNING if args.quiet else (logging.DEBUG if args.verbose else logging.INFO)
        logging.basicConfig(
            level=log_level,
            format="%(asctime)s [%(levelname)s] %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        
        run_date = args.date
        if run_date is None:
            ny_tz = ZoneInfo("America/New_York")
            run_date = datetime.now(ny_tz).date()
        
        path_prefixes = DEFAULT_PATH_PREFIXES
        start_url = "https://www.convert.com/blog/"
        
        if args.whole_site:
            path_prefixes = None
            start_url = None
        elif args.path_prefixes is not None:
            if args.path_prefixes.strip() == "":
                path_prefixes = None
            else:
                path_prefixes = [p.strip() for p in args.path_prefixes.split(",")]
        
        if args.start_url:
            start_url = args.start_url
        
        env_prefixes = os.environ.get("INCLUDE_PATH_PREFIXES")
        if env_prefixes is not None:
            if env_prefixes.strip() == "":
                path_prefixes = None
            else:
                path_prefixes = [p.strip() for p in env_prefixes.split(",")]
        
        tracker = URLTracker(
            domain="convert.com",
            data_dir=args.data_dir,
            max_crawl_pages=args.max_crawl_pages,
            crawl_timeout_minutes=args.crawl_timeout,
            path_prefixes=path_prefixes,
            start_url=start_url,
            full_crawl=args.full_crawl and not args.sitemap_only,
            task_id=args.task_id,
            metadata_source=args.metadata_source,
            metadata_workers=args.workers,
        )
        
        try:
            summary = tracker.run(
                run_date=run_date,
                force=args.force,
                dry_run=args.dry_run,
            )
            
            print(summary.to_json_line())
            
            if summary.errors:
                sys.exit(1)
            sys.exit(0)
            
        except Exception as e:
            logging.exception("Fatal error during run")
            error_summary = {
                "date": run_date.isoformat(),
                "is_baseline": False,
                "new_url_count": 0,
                "new_urls": [],
                "total_seen": 0,
                "errors": [str(e)],
            }
            import json
            print(json.dumps(error_summary, separators=(',', ':')))
            sys.exit(1)


if __name__ == "__main__":
    main()
