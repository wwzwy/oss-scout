#!/usr/bin/env python3
"""Regression checks for oss-scout (zero-dependency, stdlib unittest).

Run:  python3 -m unittest discover -s tests -v

The acceptance case is ithtelab/workbuddy-manager: a repo whose NAME carries the
query head word but whose description does not carry the tail words. The plain
AND query ('workbuddy account pool') cannot see it; the L0 broad-name fallback
('workbuddy in:name') must.

P0 cases: --repos verification shape (four fields, independent cache
namespace, 404 hints never replacing direct lookups).
"""
import contextlib
import io
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import scout  # noqa: E402


REPO_PAYLOAD = {
    "full_name": "zotero/zotero",
    "html_url": "https://github.com/zotero/zotero",
    "stargazers_count": 12345,
    "pushed_at": "2026-12-20T00:00:00Z",
    "language": "JavaScript",
    "description": "Zotero is a free research tool.",
    "archived": False,
    "license": {"spdx_id": "AGPL-3.0"},
}


class NormalizeQueryTest(unittest.TestCase):
    def test_noise_words_removed(self):
        terms, gh_q, notes = scout.normalize_query("a simple library for svg animation")
        self.assertEqual(terms, "svg animation")
        self.assertIn("in:name,description", gh_q)

    def test_long_query_keeps_keywords(self):
        # regression: >5 terms used to be truncated, dropping "repos"/"tiktok"
        _, gh_q, _ = scout.normalize_query("github short video feed swipe repos TikTok")
        self.assertIn("repos", gh_q)
        self.assertIn("tiktok", gh_q)

    def test_very_long_query_truncated(self):
        terms, _, notes = scout.normalize_query(" ".join(f"term{i}" for i in range(20)))
        self.assertEqual(len(terms.split()), 10)
        self.assertTrue(any("shortened" in n for n in notes))


class BroadBootstrapTest(unittest.TestCase):
    """L0: thin full-AND query -> head word in:name fallback."""

    def test_broad_query_uses_head_only(self):
        # 'workbuddy account in:name' still misses workbuddy-manager; head only.
        self.assertEqual(scout.broad_name_query("workbuddy account pool"), "workbuddy in:name")

    def test_thin_when_small(self):
        self.assertTrue(scout.looks_thin([], "workbuddy account pool"))

    def test_thin_when_name_matches_are_tiny(self):
        # measured shape of 'workbuddy account pool': 38 rows, best name match 57 stars
        items = [{"name": "AITabby/dockyard-dsh", "stars": 80}] + [
            {"name": f"x/y{i}", "stars": i} for i in range(30)
        ]
        self.assertTrue(scout.looks_thin(items, "workbuddy account pool"))

    def test_not_thin_when_strong_name_match_at_top(self):
        items = [{"name": "ithtelab/workbuddy-manager", "stars": 3845}] + [
            {"name": f"x/y{i}", "stars": i} for i in range(30)
        ]
        self.assertFalse(scout.looks_thin(items, "workbuddy account pool"))

    def test_acceptance_case_workbuddy_manager(self):
        """The repo the plain query cannot see must be reachable via L0."""
        # If the network/quota is unavailable, skip rather than fail.
        warnings = []
        found, ok, _total = scout.github_search(scout.broad_name_query("workbuddy account pool"), warnings)
        if not ok:
            self.skipTest(f"github unavailable: {warnings[-1] if warnings else 'unknown'}")
        names = [i["name"] for i in found]
        self.assertIn("ithtelab/workbuddy-manager", names)

    def test_github_search_reports_total_count(self):
        # P3: total_count is free in the same response; must be captured.
        warnings = []
        _, ok, total = scout.github_search("nothing-xyzzy-qqq", warnings)
        if not ok:
            self.skipTest(f"github unavailable: {warnings[-1] if warnings else 'unknown'}")
        self.assertIsInstance(total, int)


class VerifyRepoTest(unittest.TestCase):
    """P0: --repos verification shape (core pool, four fields, hint-only 404)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        patcher = mock.patch.object(scout, "CACHE_DIR", Path(self._tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_item_has_verification_fields(self):
        with mock.patch.object(scout, "fetch_json", return_value=REPO_PAYLOAD):
            item, ok, hint = scout.verify_repo("zotero", "zotero", [])
        self.assertTrue(ok)
        # the four verification fields the agent actually needs
        self.assertEqual(item["stars"], 12345)
        self.assertEqual(item["pushed_at"], "2026-12-20T00:00:00Z")
        self.assertEqual(item["license"], "AGPL-3.0")
        self.assertFalse(item["archived"])
        # README URL so verification can continue into reading docs
        self.assertIn("raw.githubusercontent.com/zotero/zotero", item["readme_url"])
        self.assertEqual(hint, [])

    def test_success_is_cached_in_repos_namespace(self):
        calls = {"n": 0}

        def fake(url, headers=None):
            calls["n"] += 1
            return REPO_PAYLOAD

        with mock.patch.object(scout, "fetch_json", side_effect=fake):
            _, ok1, _ = scout.verify_repo("logseq", "logseq", [])
            _, ok2, _ = scout.verify_repo("logseq", "logseq", [])
        self.assertTrue(ok1 and ok2)
        self.assertEqual(calls["n"], 1)  # second read came from cache
        self.assertTrue(scout.cache_path("repos", "logseq/logseq").is_file())

    def test_repos_cache_key_independent_of_search(self):
        # repos: keys must never collide with github:/npm: search caches
        self.assertNotEqual(
            scout.cache_path("repos", "zotero/zotero").name,
            scout.cache_path("github", "zotero in:name,description").name)

    def test_404_hints_are_never_the_result(self):
        err = urllib.error.HTTPError("https://api.github.com/repos/x", 404, "Not Found", {}, None)
        search_payload = {"total_count": 1, "items": [dict(REPO_PAYLOAD)]}
        with mock.patch.object(scout, "fetch_json", side_effect=[err, search_payload]):
            item, ok, hint = scout.verify_repo("zotero-mozilla", "zotero", [])
        self.assertFalse(ok)
        self.assertIsNone(item)                                # direct lookup failed -> no candidate
        self.assertEqual([h["name"] for h in hint], ["zotero/zotero"])  # hint only, not a replacement
        # a 404 is never cached
        self.assertFalse(scout.cache_path("repos", "zotero-mozilla/zotero").is_file())


class ReposCliTest(unittest.TestCase):
    """End-to-end --repos CLI: JSON contract (status/candidates/warnings)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        patcher = mock.patch.object(scout, "CACHE_DIR", Path(self._tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_repos_cli_404_reports_hints_not_candidates(self):
        err = urllib.error.HTTPError("https://api.github.com/repos/x", 404, "Not Found", {}, None)
        search_payload = {"total_count": 1, "items": [dict(REPO_PAYLOAD)]}
        argv = ["scout.py", "--repos", "zotero-mozilla/zotero"]
        with mock.patch.object(scout, "fetch_json", side_effect=[err, search_payload]), \
             mock.patch.object(sys, "argv", argv), \
             contextlib.redirect_stdout(io.StringIO()) as out:
            rc = scout.main()
        self.assertEqual(rc, 1)  # nothing verified -> nonzero, like a failed search
        result = json.loads(out.getvalue())
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["candidates"], [])
        self.assertEqual([h["name"] for h in result["hint_candidates"]], ["zotero/zotero"])

    def test_repos_cli_requires_type_and_query_only_in_query_mode(self):
        # --repos mode must not demand --type/--query; query mode still does
        with mock.patch.object(sys, "argv", ["scout.py"]), \
             contextlib.redirect_stdout(io.StringIO()), \
             contextlib.redirect_stderr(io.StringIO()) as errout:
            rc = scout.main()
        self.assertEqual(rc, 2)
        self.assertIn("required", errout.getvalue())


class QueryModeCacheTest(unittest.TestCase):
    """Regression: a cache hit must go through the same code path as a fresh call."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        patcher = mock.patch.object(scout, "CACHE_DIR", Path(self._tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_second_run_from_cache_keeps_contract(self):
        payload = {"total_count": 2, "items": [
            {"full_name": "a/b", "html_url": "https://github.com/a/b",
             "stargazers_count": 5, "pushed_at": None, "license": {}, "archived": False,
             "description": ""}]}
        argv = ["scout.py", "--type", "engineering", "--query", "a b"]
        with mock.patch.object(scout, "fetch_json", return_value=payload), \
             mock.patch.object(sys, "argv", argv), \
             contextlib.redirect_stdout(io.StringIO()):
            rc1 = scout.main()
        with mock.patch.object(scout, "fetch_json", return_value=payload), \
             mock.patch.object(sys, "argv", argv), \
             contextlib.redirect_stdout(io.StringIO()) as out:
            rc2 = scout.main()  # served from cache; must not unpack a 2-tuple
        self.assertEqual(rc1, 0)
        self.assertEqual(rc2, 0)
        result = json.loads(out.getvalue())
        self.assertEqual(result["status"], "ok")
        self.assertEqual([c["name"] for c in result["candidates"]], ["a/b"])


class RankingAndDedupeTest(unittest.TestCase):
    def test_npm_rank_prefers_relevant_popular(self):
        # score gate: weak score must not ride on huge downloads
        weak = {"score": 72.7, "downloads_monthly": 696_194_762, "dependents": 0}
        relevant = {"score": 102.0, "downloads_monthly": 36_210_842, "dependents": 0}
        self.assertGreater(scout._npm_rank_key(relevant), scout._npm_rank_key(weak))

    def test_dedupe_across_sources(self):
        items = [
            {"source": "github", "name": "a/b", "url": "https://github.com/a/b"},
            {"source": "npm", "name": "pkg", "url": "https://npmjs.com/x",
             "repository": "git+https://github.com/a/b.git"},
        ]
        out = scout.dedupe(items)
        self.assertEqual([i["name"] for i in out], ["a/b"])

    def test_repo_key_normalizes_ssh(self):
        self.assertEqual(scout._repo_key("ssh://git@github.com/a/b.git"), "github.com/a/b")
        self.assertEqual(scout._repo_key("git@github.com:a/b.git"), "github.com/a/b")


if __name__ == "__main__":
    unittest.main()
