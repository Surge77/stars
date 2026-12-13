"""Put every catalogued repo in the GitHub star list its catalogue section names.

Lists named anywhere in the catalogue are managed: each catalogued repo ends up in exactly
one of them, so moving a repo to another section moves it to the matching list. Lists the
catalogue never names (such as a folder of your own forks) are never touched, and repos
keep their memberships there. Uses the GitHub CLI (`gh auth login` first). Shows the plan
unless --apply is given.

    python scripts/sync_lists.py           show what would change
    python scripts/sync_lists.py --apply   create missing lists and move the repos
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
    nodes { ... on Repository { id } } } } }
}"""
CREATE_M = """
mutation($name: String!) {
  createUserList(input: {name: $name, isPrivate: false}) { list { id name } }
}"""
UPDATE_M = """
mutation($item: ID!, $lists: [ID!]!) {
  updateUserListsForItem(input: {itemId: $item, listIds: $lists}) { clientMutationId }
}"""


def gql(query: str, variables: dict[str, object] | None = None, partial: bool = False) -> dict:
    """Run a GraphQL query through gh. With `partial`, return whatever data came back even if
    some fields failed (a NOT_FOUND repo in a batch); otherwise any error stops the script."""
    args = ["gh", "api", "graphql", "-f", f"query={query}"]
    for key, value in (variables or {}).items():
        if isinstance(value, list):
            args += [arg for item in value for arg in ("-f", f"{key}[]={item}")]
        elif value is not None:
            args += ["-f", f"{key}={value}"]
    result = subprocess.run(args, capture_output=True, text=True, encoding="utf-8")
    if result.returncode != 0:
        try:
            data = json.loads(result.stdout).get("data") if partial else None
        except json.JSONDecodeError:
            data = None
        if data is None:
            sys.exit(f"gh api graphql failed:\n{result.stderr}")
        return data
    return json.loads(result.stdout)["data"]


def pages(query: str, path: list[str], **variables: str) -> list[dict]:
    """All nodes of a paginated connection; `path` leads from `data` to the connection."""
    nodes: list[dict] = []
    after = None
    while True:
        conn = gql(query, {**variables, "after": after})
        for key in path:
            conn = conn[key]
        nodes += [node for node in conn["nodes"] if node]
        if not conn["pageInfo"]["hasNextPage"]:
            return nodes
        after = conn["pageInfo"]["endCursor"]


def membership() -> tuple[dict[str, str], dict[str, set[str]]]:
    """List name -> id, and repository node id -> ids of the lists it is in.

    Keyed by node id, not name, so a renamed repository still matches its memberships.
    """
    lists = {node["name"]: node["id"] for node in pages(LISTS_Q, ["viewer", "lists"])}
    member: dict[str, set[str]] = {}
    for list_id in lists.values():
        for item in pages(ITEMS_Q, ["node", "items"], id=list_id):
            member.setdefault(item["id"], set()).add(list_id)
    return lists, member


def plan(
    wanted: dict[str, str], lists: dict[str, str], member: dict[str, set[str]], managed: set[str]
) -> dict[str, list[str]]:
    """Repo node id -> the full list of list ids it should belong to, for repos that change.

    `wanted` maps repo node id -> target list name; `managed` holds the ids of lists the
    catalogue controls. Memberships in unmanaged lists are always kept, because
    updateUserListsForItem replaces an item's lists rather than adding to them.
    """
    changes = {}
    for repo_id, list_name in wanted.items():
        current = member.get(repo_id, set())
        desired = (current - managed) | {lists[list_name]}
        if desired != current:
            changes[repo_id] = sorted(desired)
    return changes


def node_ids(repos: list[str]) -> dict[str, str]:
    """Repo name -> node id; repos GitHub can't find (deleted, private) are left out."""
    ids = {}
    for start in range(0, len(repos), BATCH):
        chunk = repos[start : start + BATCH]
        fields = []
        for number, repo in enumerate(chunk):
            owner, name = repo.split("/")
            fields.append(f'r{number}: repository(owner: {json.dumps(owner)}, name: {json.dumps(name)}) {{ id }}')
        data = gql("{ " + " ".join(fields) + " }", partial=True)
        for number, repo in enumerate(chunk):
            if data.get(f"r{number}"):
                ids[repo] = data[f"r{number}"]["id"]
    return ids


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="make the changes")
    args = parser.parse_args()
    by_name: dict[str, str] = {}
    declared: set[str] = set()
    for group in load_catalog(ROOT / "catalog"):
        by_name.update(group.star_lists())
        declared |= group.declared_lists()
    ids = node_ids(list(by_name))
    for repo in sorted(set(by_name) - set(ids)):
        print(f"skip {repo}: not found on GitHub")
    names = {repo_id: repo for repo, repo_id in ids.items()}
    wanted = {repo_id: by_name[repo] for repo, repo_id in ids.items()}
    lists, member = membership()
    for name in sorted(set(by_name.values()) - set(lists)):
        print(f"create list: {name}")
        if args.apply:
            lists[name] = gql(CREATE_M, {"name": name})["createUserList"]["list"]["id"]
        else:
            lists[name] = f"<new:{name}>"
    # Every list the catalogue names is managed, even one no repo targets any more, so a repo
    # left in it is moved out; lists the catalogue never names are left alone.
    managed = {lists[name] for name in declared if name in lists}
    changes = plan(wanted, lists, member, managed)
    for repo_id in changes:
        print(f"move {names[repo_id]} -> {wanted[repo_id]}")
    if not args.apply:
        print(f"{len(changes)} repos to move; run with --apply to make the changes")
        return
    for repo_id, list_ids in changes.items():
        gql(UPDATE_M, {"item": repo_id, "lists": list_ids})
    print(f"moved {len(changes)} repos")


if __name__ == "__main__":
    main()
