#!/usr/bin/env python3
"""
Helper script to commit and push data changes.

Usage:
    python scripts/git_push.py [--message "Custom commit message"]

Requires GITHUB_TOKEN environment variable for authentication.
The token is never printed to stdout/stderr.
"""

import argparse
import os
import subprocess
import sys
from datetime import datetime
from zoneinfo import ZoneInfo


def run_cmd(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess:
    """Run a command, suppressing token from output."""
    env = os.environ.copy()
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        env=env,
    )
    if check and result.returncode != 0:
        stderr = result.stderr
        if 'GITHUB_TOKEN' in stderr or 'x-access-token' in stderr:
            stderr = "[credentials redacted from error output]"
        print(f"Command failed: {' '.join(cmd)}", file=sys.stderr)
        print(stderr, file=sys.stderr)
        sys.exit(result.returncode)
    return result


def main():
    parser = argparse.ArgumentParser(description="Commit and push data changes")
    parser.add_argument(
        "--message", "-m",
        default=None,
        help="Custom commit message"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be done without doing it"
    )
    args = parser.parse_args()
    
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        print("Error: GITHUB_TOKEN environment variable not set", file=sys.stderr)
        sys.exit(1)
    
    result = run_cmd(["git", "status", "--porcelain"], check=False)
    if not result.stdout.strip():
        print("No changes to commit")
        sys.exit(0)
    
    ny_tz = ZoneInfo("America/New_York")
    now = datetime.now(ny_tz)
    date_str = now.strftime("%Y-%m-%d")
    
    if args.message:
        commit_msg = args.message
    else:
        commit_msg = f"Update URL data for {date_str}"
    
    if args.dry_run:
        print(f"Would commit with message: {commit_msg}")
        print("Changed files:")
        print(result.stdout)
        sys.exit(0)
    
    run_cmd(["git", "add", "data/"])
    
    run_cmd(["git", "commit", "-m", commit_msg])
    
    result = run_cmd(["git", "remote", "get-url", "origin"], check=False)
    remote_url = result.stdout.strip()
    
    if "github.com" in remote_url and "x-access-token" not in remote_url:
        if remote_url.startswith("https://github.com"):
            repo_path = remote_url.replace("https://github.com/", "")
            auth_url = f"https://x-access-token:{token}@github.com/{repo_path}"
            run_cmd(["git", "remote", "set-url", "origin", auth_url])
    
    run_cmd(["git", "push", "origin", "HEAD"])
    
    print(f"Successfully pushed: {commit_msg}")


if __name__ == "__main__":
    main()
