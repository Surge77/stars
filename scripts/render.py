"""Turn the catalogue plus the stars snapshot into Markdown pages."""
from __future__ import annotations

import re
from datetime import datetime

from catalog import Group

STALE_DAYS = 365
DESCRIPTION_LIMIT = 180


def compact(count: int) -> str:
    if count >= 1_000_000:
        return f"{count / 1_000_000:.1f}".rstrip("0").rstrip(".") + "M"
    if count >= 1_000:
        return f"{count / 1_000:.1f}".rstrip("0").rstrip(".") + "k"
    return str(count)


def anchor(title: str) -> str:
    """GitHub's heading anchor: lowercase, drop punctuation, spaces become hyphens."""
    return re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-")


def clean(text: str, limit: int = DESCRIPTION_LIMIT) -> str:
    text = " ".join(text.split()).replace("<", "&lt;").replace(">", "&gt;")
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def parse_time(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def flags(star: dict, now: datetime) -> str:
    marks = []
    if star["archived"]:
        marks.append("🗄️ archived")
    elif star["pushed"] and (now - parse_time(star["pushed"])).days > STALE_DAYS:
        marks.append("💤 quiet for a year")
    return " · ".join(marks)


def entry(repo: str, note: str, star: dict | None, now: datetime) -> str:
    if star is None:
        return f"- **{repo}** · not starred any more: remove it from the catalogue"
    meta = [f"**[{star['repo']}]({star['url']})**", f"★ {compact(star['stars'])}"]
    if star["language"]:
        meta.append(star["language"])
    mark = flags(star, now)
    if mark:
        meta.append(mark)
    lines = [" · ".join(meta)]
    description = clean(star["description"])
    if note:
        lines.append(clean(note, limit=400))
        if description:
            lines.append(f"<sub>{description}</sub>")
    elif description:
        lines.append(description)
    return "- " + "<br>\n  ".join(lines)


def group_page(group: Group, stars: dict[str, dict], now: datetime) -> str:
    toc = " · ".join(f"[{s.title}](#{anchor(s.title)})" for s in group.sections)
    out = [
        f"# {group.emoji} {group.title}",
        "",
        f"**For:** {group.audience}",
        "",
        f"[← All groups](../README.md) · {len(group.repos())} repos",
        "",
        toc,
    ]
    for section in group.sections:
        out += ["", f"## {section.title}", ""]
        out += [entry(repo, note, stars.get(repo.lower()), now) for repo, note in section.repos.items()]
    return "\n".join(out) + "\n"


def readme(groups: list[Group], snapshot: dict, inbox: list[dict], gone: list[str]) -> str:
    total = len(snapshot["stars"])
    out = [
        "# Stars",
        "",
        f"Every repository [@{snapshot['user']}](https://github.com/{snapshot['user']}?tab=stars) has starred, "
        "sorted by how each one helps: client work, own products, content and learning. "
        "Each entry says what to use it for.",
        "",
        f"**{total} stars** · synced {snapshot['fetched'][:10]} · {len(inbox)} waiting in the inbox",
        "",
        "| | Group | For | Repos |",
        "|---|---|---|---:|",
    ]
    for group in groups:
        link = f"[{group.title}](groups/{group.slug}.md)"
        out.append(f"| {group.emoji} | {link} | {group.audience} | {len(group.repos())} |")
    out += ["", "## Inbox", ""]
    if inbox:
        out.append("New stars that aren't sorted yet. Add each one to a section in `catalog/`.")
        out.append("")
        now = parse_time(snapshot["fetched"])
        out += [entry(star["repo"], "", star, now) for star in inbox]
    else:
        out.append("Empty: every star is sorted.")
    if gone:
        out += ["", "## No longer starred", "", "Remove these from `catalog/`:", ""]
        out += [f"- {repo}" for repo in gone]
    out += [
        "",
        "## How it works",
        "",
        "- `data/stars.json` is a snapshot of the stars. Every Monday the `sync` workflow refreshes it "
        "and opens a pull request when stars were added or removed.",
        "- `catalog/*.toml` says where each repo belongs and why. To sort a new star, add a line "
        "under the right section: `\"owner/name\" = \"what it does for you\"`.",
        "- `python scripts/build.py` regenerates this README and `groups/`. "
        "`python scripts/sync_lists.py --apply` puts each repo in the GitHub star list its section names (one list per repo).",
        "- 🗄️ archived · 💤 no commits for over a year.",
    ]
    return "\n".join(out) + "\n"
