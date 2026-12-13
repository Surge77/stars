import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build  # noqa: E402
from fetch import diff, next_url, record  # noqa: E402
from render import anchor, clean, compact, entry, flags  # noqa: E402

NOW = datetime(2026, 12, 13, tzinfo=timezone.utc)


def star(repo: str, **extra: object) -> dict:
    base = {
        "repo": repo,
        "url": f"https://github.com/{repo}",
        "description": f"About {repo}",
        "stars": 1234,
        "language": "Python",
        "archived": False,
        "pushed": "2026-12-01T00:00:00Z",
        "starred": "2026-12-10T00:00:00Z",
    }
    base.update(extra)
    return base


class RenderTest(unittest.TestCase):
    def test_compact_counts(self) -> None:
        self.assertEqual([compact(n) for n in (999, 1000, 1234, 58600, 1_250_000)], ["999", "1k", "1.2k", "58.6k", "1.2M"])

    def test_anchor_matches_github(self) -> None:
        self.assertEqual(anchor("Sales, CRM and customer support"), "sales-crm-and-customer-support")
        self.assertEqual(anchor("Models, serving and evals"), "models-serving-and-evals")

    def test_clean_escapes_html_and_truncates(self) -> None:
        self.assertEqual(clean("a <b>  c"), "a &lt;b&gt; c")
        self.assertEqual(clean("x" * 10, limit=5), "xxxx…")

    def test_flags(self) -> None:
        self.assertEqual(flags(star("a/b", archived=True), NOW), "🗄️ archived")
        self.assertEqual(flags(star("a/b", pushed="2025-06-01T00:00:00Z"), NOW), "💤 quiet for a year")
        self.assertEqual(flags(star("a/b", pushed=""), NOW), "")

    def test_entry_with_note_shows_description_small(self) -> None:
        text = entry("a/b", "Use it for X", star("a/b"), NOW)
        self.assertTrue(text.startswith("- **[a/b](https://github.com/a/b)** · ★ 1.2k · Python<br>"))
        self.assertIn("Use it for X<br>\n  <sub>About a/b</sub>", text)

    def test_entry_without_note_uses_description(self) -> None:
        text = entry("a/b", "", star("a/b", language=""), NOW)
        self.assertEqual(text, "- **[a/b](https://github.com/a/b)** · ★ 1.2k<br>\n  About a/b")

    def test_entry_for_unstarred_repo(self) -> None:
        self.assertIn("not starred any more", entry("a/b", "", None, NOW))


class FetchTest(unittest.TestCase):
    def test_next_url(self) -> None:
        header = '<https://api.github.com/x?page=2>; rel="next", <https://api.github.com/x?page=6>; rel="last"'
        self.assertEqual(next_url(header), "https://api.github.com/x?page=2")
        self.assertIsNone(next_url('<https://api.github.com/x?page=1>; rel="prev"'))
        self.assertIsNone(next_url(None))

    def test_record_keeps_rendered_fields(self) -> None:
        item = {
            "starred_at": "2026-12-13T00:00:00Z",
            "repo": {
                "full_name": "a/b", "html_url": "https://github.com/a/b", "description": " Many\n words ",
                "stargazers_count": 5, "language": None, "archived": True, "pushed_at": None,
            },
        }
        self.assertEqual(record(item), {
            "repo": "a/b", "url": "https://github.com/a/b", "description": "Many words", "stars": 5,
            "language": "", "archived": True, "pushed": "", "starred": "2026-12-13T00:00:00Z",
        })

    def test_diff(self) -> None:
        self.assertEqual(diff([star("a/a"), star("b/b")], [star("b/b"), star("c/c")]), (["c/c"], ["a/a"]))


class BuildTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "catalog").mkdir()
        (self.root / "data").mkdir()
        (self.root / "catalog" / "ai.toml").write_text(
            'order = 1\nemoji = "🤖"\ntitle = "AI"\naudience = "Clients"\n'
            '[[sections]]\ntitle = "RAG tools"\n[sections.repos]\n"a/one" = "Parse PDFs"\n"gone/repo" = ""\n',
            encoding="utf-8",
        )
        snapshot = {"user": "me", "fetched": "2026-12-13T00:00:00Z", "stars": [star("A/One"), star("new/star")]}
        (self.root / "data" / "stars.json").write_text(json.dumps(snapshot), encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_build(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = build.main(list(args), root=self.root)
        return code, out.getvalue(), err.getvalue()

    def test_writes_readme_and_group_pages(self) -> None:
        self.assertEqual(self.run_build()[0], 0)
        readme = (self.root / "README.md").read_text(encoding="utf-8")
        self.assertIn("**2 stars** · synced 2026-12-13 · 1 waiting in the inbox", readme)
        self.assertIn("| 🤖 | [AI](groups/ai.md) | Clients | 2 |", readme)
        self.assertIn("[new/star](https://github.com/new/star)", readme)
        self.assertIn("## No longer starred\n\nRemove these from `catalog/`:\n\n- gone/repo", readme)
        page = (self.root / "groups" / "ai.md").read_text(encoding="utf-8")
        self.assertIn("[RAG tools](#rag-tools)", page)
        self.assertIn("Parse PDFs<br>", page)

    def test_check_passes_when_fresh_and_fails_when_stale(self) -> None:
        self.run_build()
        self.assertEqual(self.run_build("--check")[0], 0)
        (self.root / "README.md").write_text("edited by hand", encoding="utf-8")
        (self.root / "groups" / "old.md").write_text("orphan", encoding="utf-8")
        code, _, err = self.run_build("--check")
        self.assertEqual(code, 1)
        self.assertIn("out of date: README.md", err)
        self.assertIn("groups/old.md (no catalogue file)", err)

    def test_build_removes_orphan_group_pages(self) -> None:
        (self.root / "groups").mkdir()
        (self.root / "groups" / "old.md").write_text("orphan", encoding="utf-8")
        self.run_build()
        self.assertFalse((self.root / "groups" / "old.md").exists())

    def test_summary_lists_inbox_and_gone(self) -> None:
        code, out, _ = self.run_build("--summary")
        self.assertEqual(code, 0)
        self.assertIn("1 unsorted stars, 1 sorted repos no longer starred.", out)
        self.assertIn("- [ ] [new/star](https://github.com/new/star)", out)
        self.assertIn("- [ ] remove gone/repo from catalog/", out)

    def test_invalid_catalogue_fails(self) -> None:
        shutil.copy(self.root / "catalog" / "ai.toml", self.root / "catalog" / "copy.toml")
        code, _, err = self.run_build("--check")
        self.assertEqual(code, 1)
        self.assertIn("catalogue error", err)


if __name__ == "__main__":
    unittest.main()
