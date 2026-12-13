"""Regenerate README.md and groups/*.md from catalog/*.toml and data/stars.json.

    python scripts/build.py           write the pages
    python scripts/build.py --check   fail if the catalogue is invalid or the pages are stale
    python scripts/build.py --summary print the inbox as Markdown (for the sync pull request)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from catalog import CatalogError, Group, load_catalog
from render import group_page, parse_time, readme

ROOT = Path(__file__).resolve().parent.parent


def split(groups: list[Group], snapshot: dict) -> tuple[dict[str, dict], list[dict], list[str]]:
    """Index stars by lower-case name; find unsorted stars and sorted repos no longer starred."""
    stars = {star["repo"].lower(): star for star in snapshot["stars"]}
    sorted_repos = {repo.lower(): repo for group in groups for repo in group.repos()}
    inbox = [star for key, star in stars.items() if key not in sorted_repos]
    gone = [repo for key, repo in sorted_repos.items() if key not in stars]
    return stars, inbox, gone


def pages(root: Path) -> dict[Path, str]:
    groups = load_catalog(root / "catalog")
    snapshot = json.loads((root / "data" / "stars.json").read_text(encoding="utf-8"))
    stars, inbox, gone = split(groups, snapshot)
    now = parse_time(snapshot["fetched"])
    out = {root / "README.md": readme(groups, snapshot, inbox, gone)}
    for group in groups:
        out[root / "groups" / f"{group.slug}.md"] = group_page(group, stars, now)
    return out


def stale(root: Path, wanted: dict[Path, str]) -> list[str]:
    """Generated files whose content differs, plus group pages with no catalogue file."""
    problems = [
        path.relative_to(root).as_posix()
        for path, text in wanted.items()
        if not path.exists() or path.read_text(encoding="utf-8") != text
    ]
    for path in sorted((root / "groups").glob("*.md")):
        if path not in wanted:
            problems.append(f"{path.relative_to(root).as_posix()} (no catalogue file)")
    return problems


def summary(root: Path) -> str:
    groups = load_catalog(root / "catalog")
    snapshot = json.loads((root / "data" / "stars.json").read_text(encoding="utf-8"))
    _, inbox, gone = split(groups, snapshot)
    lines = [f"{len(inbox)} unsorted stars, {len(gone)} sorted repos no longer starred."]
    lines += [f"- [ ] [{star['repo']}]({star['url']}): {star['description'][:100]}" for star in inbox]
    lines += [f"- [ ] remove {repo} from catalog/" for repo in gone]
    return "\n".join(lines)


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--summary", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.summary:
            print(summary(root))
            return 0
        wanted = pages(root)
    except CatalogError as exc:
        print(f"catalogue error:\n{exc}", file=sys.stderr)
        return 1
    if args.check:
        problems = stale(root, wanted)
        for problem in problems:
            print(f"out of date: {problem}", file=sys.stderr)
        if problems:
            print("run: python scripts/build.py", file=sys.stderr)
            return 1
        print(f"catalogue valid; {len(wanted)} pages up to date")
        return 0
    (root / "groups").mkdir(exist_ok=True)
    for path in sorted((root / "groups").glob("*.md")):
        if path not in wanted:
            path.unlink()
    for path, text in wanted.items():
        path.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {len(wanted)} pages")
    return 0


if __name__ == "__main__":
    sys.exit(main())
