import json
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from catalog import CatalogError, load_catalog, load_group  # noqa: E402
from sync_lists import gql, plan  # noqa: E402

GROUP = """order = {order}
emoji = "🤖"
title = "Group {order}"
audience = "Someone"
star_list = "💼 Client Work"

[[sections]]
title = "First"
[sections.repos]
{repos}
"""


def write(directory: Path, name: str, order: int, repos: str) -> Path:
    path = directory / f"{name}.toml"
    path.write_text(GROUP.format(order=order, repos=repos), encoding="utf-8")
    return path


class CatalogTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_loads_sections_in_file_order(self) -> None:
        group = load_group(write(self.dir, "ai", 1, '"b/two" = "note"\n"a/one" = ""'))
        self.assertEqual(group.slug, "ai")
        self.assertEqual(group.repos(), ["b/two", "a/one"])
        self.assertEqual(group.sections[0].repos["b/two"], "note")
        self.assertEqual(group.star_list, "💼 Client Work")

    def test_groups_sorted_by_order(self) -> None:
        write(self.dir, "a", 2, '"x/a" = ""')
        write(self.dir, "b", 1, '"x/b" = ""')
        self.assertEqual([g.slug for g in load_catalog(self.dir)], ["b", "a"])

    def test_repo_in_two_groups_is_an_error(self) -> None:
        write(self.dir, "a", 1, '"Owner/Repo" = ""')
        write(self.dir, "b", 2, '"owner/repo" = ""')
        with self.assertRaisesRegex(CatalogError, "is in both"):
            load_catalog(self.dir)

    def test_bad_repo_name_and_duplicate_order(self) -> None:
        write(self.dir, "a", 1, '"not-a-repo" = ""')
        write(self.dir, "b", 1, '"x/y" = ""')
        with self.assertRaises(CatalogError) as caught:
            load_catalog(self.dir)
        self.assertIn("not owner/name", str(caught.exception))
        self.assertIn("order 1 also used", str(caught.exception))

    def test_missing_field_unknown_key_and_empty_section(self) -> None:
        (self.dir / "a.toml").write_text('order = 1\nemoji = "x"\ntitle = "t"\n', encoding="utf-8")
        with self.assertRaisesRegex(CatalogError, "missing 'audience'"):
            load_group(self.dir / "a.toml")
        (self.dir / "b.toml").write_text(
            'order = 1\nemoji = "x"\ntitle = "t"\naudience = "a"\ncolour = "red"\n', encoding="utf-8"
        )
        with self.assertRaisesRegex(CatalogError, "unknown keys"):
            load_group(self.dir / "b.toml")
        (self.dir / "c.toml").write_text(
            'order = 1\nemoji = "x"\ntitle = "t"\naudience = "a"\n[[sections]]\ntitle = "s"\n',
            encoding="utf-8",
        )
        with self.assertRaisesRegex(CatalogError, "has no repos"):
            load_group(self.dir / "c.toml")

    def test_broken_toml_names_the_file(self) -> None:
        (self.dir / "bad.toml").write_text("order = = 1", encoding="utf-8")
        with self.assertRaisesRegex(CatalogError, "bad.toml"):
            load_group(self.dir / "bad.toml")

    def test_real_catalogue_is_valid(self) -> None:
        groups = load_catalog(ROOT / "catalog")
        self.assertGreater(sum(len(g.repos()) for g in groups), 0)


class ListPlanTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_moves_into_one_managed_list_and_keeps_unmanaged(self) -> None:
        lists = {"🤖 AI Services": "L1", "🎓 Old topic": "L2", "🖼️ Forks folder": "L3"}
        managed = {"L1", "L2"}
        member = {"R1": {"L2", "L3"}, "R2": {"L1"}}
        wanted = {"R1": "🤖 AI Services", "R2": "🤖 AI Services", "R3": "🤖 AI Services"}
        self.assertEqual(plan(wanted, lists, member, managed), {"R1": ["L1", "L3"], "R3": ["L1"]})

    def test_section_list_overrides_group_list(self) -> None:
        (Path(self.tmp.name) / "g.toml").write_text(
            'order = 1\nemoji = "x"\ntitle = "t"\naudience = "a"\nstar_list = "Group"\n'
            '[[sections]]\ntitle = "s1"\n[sections.repos]\n"a/one" = ""\n'
            '[[sections]]\ntitle = "s2"\nstar_list = "Own"\n[sections.repos]\n"b/two" = ""\n',
            encoding="utf-8",
        )
        group = load_group(Path(self.tmp.name) / "g.toml")
        self.assertEqual(group.star_lists(), {"a/one": "Group", "b/two": "Own"})
        self.assertEqual(group.declared_lists(), {"Group", "Own"})

    def test_overridden_group_list_is_still_declared(self) -> None:
        (Path(self.tmp.name) / "h.toml").write_text(
            'order = 1\nemoji = "x"\ntitle = "t"\naudience = "a"\nstar_list = "Old"\n'
            '[[sections]]\ntitle = "s"\nstar_list = "New"\n[sections.repos]\n"a/one" = ""\n',
            encoding="utf-8",
        )
        group = load_group(Path(self.tmp.name) / "h.toml")
        self.assertEqual(group.star_lists(), {"a/one": "New"})
        self.assertEqual(group.declared_lists(), {"Old", "New"})
        lists = {"Old": "L1", "New": "L2"}
        managed = {lists[name] for name in group.declared_lists()}
        self.assertEqual(plan({"R1": "New"}, lists, {"R1": {"L1"}}, managed), {"R1": ["L2"]})

    def run_gh(self, returncode: int, stdout: str, partial: bool) -> dict:
        done = subprocess.CompletedProcess([], returncode, stdout=stdout, stderr="NOT_FOUND")
        with mock.patch("sync_lists.subprocess.run", return_value=done):
            return gql("{ x }", partial=partial)

    def test_partial_data_survives_a_missing_repo(self) -> None:
        body = json.dumps({"data": {"r0": {"id": "R0"}, "r1": None}, "errors": [{"type": "NOT_FOUND"}]})
        self.assertEqual(self.run_gh(1, body, partial=True), {"r0": {"id": "R0"}, "r1": None})
        with self.assertRaises(SystemExit):
            self.run_gh(1, body, partial=False)
        with self.assertRaises(SystemExit):
            self.run_gh(1, "not json", partial=True)


if __name__ == "__main__":
    unittest.main()
