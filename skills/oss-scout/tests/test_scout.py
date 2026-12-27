#!/usr/bin/env python3
"""Regression checks for oss-scout (zero-dependency, stdlib unittest).

Run:  python3 -m unittest discover -s tests -v

The acceptance case is ithtelab/workbuddy-manager: a repo whose NAME carries the
query head word but whose description does not carry the tail words. The plain
AND query ('workbuddy account pool') cannot see it; the L0 broad-name fallback
('workbuddy in:name') must.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import scout  # noqa: E402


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
        found, ok = scout.github_search(scout.broad_name_query("workbuddy account pool"), warnings)
        if not ok:
            self.skipTest(f"github unavailable: {warnings[-1] if warnings else 'unknown'}")
        names = [i["name"] for i in found]
        self.assertIn("ithtelab/workbuddy-manager", names)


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
