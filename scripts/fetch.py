"""Download the user's starred repositories into data/stars.json.

Uses the public REST API, so no token is needed; GITHUB_TOKEN or GH_TOKEN raises the
rate limit. Prints how many stars were added or removed since the last snapshot and,
inside GitHub Actions, writes `changed=true|false` to $GITHUB_OUTPUT.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "stars.json"
USER = "Surge77"
NEXT_RE = re.compile(r'<([^>]+)>;\s*rel="next"')


def next_url(link_header: str | None) -> str | None:
    match = NEXT_RE.search(link_header or "")
    return match.group(1) if match else None


def record(item: dict) -> dict:
    """Keep only the fields the catalogue renders, from one `star+json` API item."""
    repo = item["repo"]
    return {
        "repo": repo["full_name"],
        "url": repo["html_url"],
        "description": " ".join((repo.get("description") or "").split()),
        "stars": repo["stargazers_count"],
        "language": repo.get("language") or "",
        "archived": bool(repo.get("archived")),
        "pushed": repo.get("pushed_at") or "",
        "starred": item["starred_at"],
    }


def get(url: str) -> tuple[list[dict], str | None]:
    headers = {
        "Accept": "application/vnd.github.star+json",
        "User-Agent": "stars-catalogue",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response), next_url(response.headers.get("Link"))


def fetch(user: str) -> list[dict]:
    url: str | None = f"https://api.github.com/users/{user}/starred?per_page=100"
    stars: list[dict] = []
    while url:
        page, url = get(url)
        # A token can see the user's private stars; the catalogue is public, so never list them.
        stars.extend(record(item) for item in page if not item["repo"].get("private"))
    return sorted(stars, key=lambda star: star["starred"], reverse=True)


def diff(old: list[dict], new: list[dict]) -> tuple[list[str], list[str]]:
    before = {star["repo"] for star in old}
    after = {star["repo"] for star in new}
    return sorted(after - before), sorted(before - after)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user", default=USER)
    args = parser.parse_args()
    old = json.loads(DATA.read_text(encoding="utf-8"))["stars"] if DATA.exists() else []
    stars = fetch(args.user)
    if not stars:
        sys.exit("GitHub returned no stars; refusing to overwrite the snapshot")
    snapshot = {
        "user": args.user,
        "fetched": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "stars": stars,
    }
    DATA.parent.mkdir(exist_ok=True)
    DATA.write_text(json.dumps(snapshot, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    added, removed = diff(old, stars)
    print(f"{len(stars)} stars: {len(added)} new, {len(removed)} unstarred")
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            out.write(f"changed={'true' if added or removed else 'false'}\n")


if __name__ == "__main__":
    main()
