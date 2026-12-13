"""Add catalogued repos to the GitHub star list named by their group's `star_list`.

Additive only: a repo keeps every list it is already in, and nothing is ever removed.
Uses the GitHub CLI (`gh auth login` first). Shows the plan unless --apply is given.

    python scripts/sync_lists.py           show what would change
    python scripts/sync_lists.py --apply   create missing lists and add the repos
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from catalog import load_catalog

ROOT = Path(__file__).resolve().parent.parent
BATCH = 50

LISTS_Q = """
query($after: String) {
  viewer { lists(first: 50, after: $after) {
    pageInfo { hasNextPage endCursor }
    nodes { id name } } }
}"""
ITEMS_Q = """
query($id: ID!, $after: String) {
  node(id: $id) { ... on UserList { items(first: 100, after: $after) {
    pageInfo { hasNextPage endCursor }
    nodes { ... on Repository { nameWithOwner } } } } }
}"""
CREATE_M = """
mutation($name: String!) {
  createUserList(input: {name: $name, isPrivate: false}) { list { id name } }
}"""
UPDATE_M = """
mutation($item: ID!, $lists: [ID!]!) {
  updateUserListsForItem(input: {itemId: $item, listIds: $lists}) { clientMutationId }
}"""


def gql(query: str, **variables: object) -> dict:
    args = ["gh", "api", "graphql", "-f", f"query={query}"]
    for key, value in variables.items():
        if isinstance(value, list):
            args += [arg for item in value for arg in ("-f", f"{key}[]={item}")]
        elif value is not None:
            args += ["-f", f"{key}={value}"]
    result = subprocess.run(args, capture_output=True, text=True, encoding="utf-8")
    if result.returncode != 0:
        sys.exit(f"gh api graphql failed:\n{result.stderr}")
    return json.loads(result.stdout)["data"]


def pages(query: str, path: list[str], **variables: object) -> list[dict]:
    """All nodes of a paginated connection; `path` leads from `data` to the connection."""
    nodes: list[dict] = []
    after = None
    while True:
        conn = gql(query, after=after, **variables)
        for key in path:
            conn = conn[key]
        nodes += [node for node in conn["nodes"] if node]
        if not conn["pageInfo"]["hasNextPage"]:
            return nodes
        after = conn["pageInfo"]["endCursor"]


def membership() -> tuple[dict[str, str], dict[str, set[str]]]:
    """List name -> id, and lower-case repo name -> ids of the lists it is in."""
    lists = {node["name"]: node["id"] for node in pages(LISTS_Q, ["viewer", "lists"])}
    member: dict[str, set[str]] = {}
    for list_id in lists.values():
        for item in pages(ITEMS_Q, ["node", "items"], id=list_id):
            member.setdefault(item["nameWithOwner"].lower(), set()).add(list_id)
    return lists, member


def plan(wanted: dict[str, str], lists: dict[str, str], member: dict[str, set[str]]) -> dict[str, list[str]]:
    """Repo -> full list of list ids it should belong to, for repos that need a change.

    `wanted` maps repo -> target list name. Existing memberships are always kept, because
    updateUserListsForItem replaces an item's lists rather than adding to them.
    """
    changes = {}
    for repo, list_name in wanted.items():
        current = member.get(repo.lower(), set())
        target = lists[list_name]
        if target not in current:
            changes[repo] = sorted(current | {target})
    return changes


def node_ids(repos: list[str]) -> dict[str, str]:
    ids = {}
    for start in range(0, len(repos), BATCH):
        chunk = repos[start : start + BATCH]
        fields = []
        for number, repo in enumerate(chunk):
            owner, name = repo.split("/")
            fields.append(f'r{number}: repository(owner: {json.dumps(owner)}, name: {json.dumps(name)}) {{ id }}')
        data = gql("{ " + " ".join(fields) + " }")
        for number, repo in enumerate(chunk):
            if data.get(f"r{number}"):
                ids[repo] = data[f"r{number}"]["id"]
    return ids


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="make the changes")
    args = parser.parse_args()
    groups = [group for group in load_catalog(ROOT / "catalog") if group.star_list]
    wanted = {repo: group.star_list for group in groups for repo in group.repos()}
    lists, member = membership()
    missing = sorted({group.star_list for group in groups} - set(lists))
    for name in missing:
        print(f"create list: {name}")
        if args.apply:
            lists[name] = gql(CREATE_M, name=name)["createUserList"]["list"]["id"]
        else:
            lists[name] = f"<new:{name}>"
    changes = plan(wanted, lists, member)
    for repo in changes:
        print(f"add {repo} -> {wanted[repo]}")
    if not args.apply:
        print(f"{len(changes)} repos to add; run with --apply to make the changes")
        return
    ids = node_ids(list(changes))
    for repo, list_ids in changes.items():
        if repo not in ids:
            print(f"skip {repo}: not found on GitHub")
            continue
        gql(UPDATE_M, item=ids[repo], lists=list_ids)
    print(f"added {len(ids)} repos")


if __name__ == "__main__":
    main()
