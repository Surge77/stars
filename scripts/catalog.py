"""Load and validate the hand-curated catalogue in catalog/*.toml.

Each file is one group (a business or area of work). A group has sections, and each
section maps a repository ("owner/name") to a note on how it helps. An empty note
means "show the GitHub description instead".
"""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
GROUP_KEYS = {"order", "emoji", "title", "audience", "star_list", "sections"}


@dataclass(frozen=True)
class Section:
    title: str
    repos: dict[str, str]


@dataclass(frozen=True)
class Group:
    slug: str
    order: int
    emoji: str
    title: str
    audience: str
    star_list: str
    sections: tuple[Section, ...]

    def repos(self) -> list[str]:
        return [repo for section in self.sections for repo in section.repos]


class CatalogError(ValueError):
    pass


def load_group(path: Path) -> Group:
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise CatalogError(f"{path.name}: {exc}") from exc
    unknown = set(raw) - GROUP_KEYS
    if unknown:
        raise CatalogError(f"{path.name}: unknown keys {sorted(unknown)}")
    for key in ("order", "emoji", "title", "audience"):
        if key not in raw:
            raise CatalogError(f"{path.name}: missing '{key}'")
    sections = []
    for number, section in enumerate(raw.get("sections", []), 1):
        if not section.get("title"):
            raise CatalogError(f"{path.name}: section {number} has no title")
        repos = section.get("repos", {})
        if not repos:
            raise CatalogError(f"{path.name}: section '{section['title']}' has no repos")
        sections.append(Section(section["title"], {k: str(v).strip() for k, v in repos.items()}))
    if not sections:
        raise CatalogError(f"{path.name}: no sections")
    return Group(
        slug=path.stem,
        order=int(raw["order"]),
        emoji=raw["emoji"],
        title=raw["title"],
        audience=raw["audience"],
        star_list=raw.get("star_list", ""),
        sections=tuple(sections),
    )


def validate(groups: list[Group]) -> list[str]:
    """Problems that make the catalogue ambiguous; an empty list means it is fine."""
    errors: list[str] = []
    seen: dict[str, str] = {}
    orders: dict[int, str] = {}
    for group in groups:
        if group.order in orders:
            errors.append(f"{group.slug}: order {group.order} also used by {orders[group.order]}")
        orders[group.order] = group.slug
        for section in group.sections:
            for repo in section.repos:
                where = f"{group.slug} / {section.title}"
                if not REPO_RE.match(repo):
                    errors.append(f"{where}: '{repo}' is not owner/name")
                key = repo.lower()
                if key in seen:
                    errors.append(f"{repo} is in both '{seen[key]}' and '{where}'")
                seen[key] = where
    return errors


def load_catalog(directory: Path) -> list[Group]:
    groups = [load_group(path) for path in sorted(directory.glob("*.toml"))]
    errors = validate(groups)
    if errors:
        raise CatalogError("\n".join(errors))
    return sorted(groups, key=lambda group: group.order)
