#!/usr/bin/env python3
"""Discovery-based routing: healthy public MCP tools that the hand-written catalog doesn't list are still
picked when their own name/description match the message, under the same privacy and policy filters."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engine.api.hooks.open_mcp_gateway import OpenMcpGateway  # noqa: E402
from engine.api.hooks.open_mcp_selection import select_candidate_tools  # noqa: E402

WIKI_TOOLS = [
    {"name": "wikipedia_search_articles", "description": "Search Wikipedia articles by full-text query.", "params": ["query"], "required": ["query"]},
    {"name": "wikipedia_get_summary", "description": "Get the lead summary of a Wikipedia article.", "params": ["title"], "required": ["title"]},
]
PKG_TOOLS = [
    {"name": "package_versions", "description": "List published versions of a package on PyPI, npm or crates.io.", "params": ["name", "ecosystem"], "required": ["name"]},
]


class DiscoveryRoutingTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="symon-discovery-routing-")
        tmp = Path(self._tmp.name)
        self.gw = OpenMcpGateway(registry_path=tmp / "reg.json", cache_db_path=tmp / "cache.sqlite3")
        self.gw._tools_cache["wikipedia_public_mcp"] = WIKI_TOOLS
        self.gw._tools_cache["package_registry_mcp"] = PKG_TOOLS
        for sid in ("wikipedia_public_mcp", "package_registry_mcp"):
            self.gw._servers[sid]["enabled"] = True

    def tearDown(self) -> None:
        self.gw.close()
        self._tmp.cleanup()

    def pairs(self, msg: str, **kw) -> set[tuple[str, str]]:
        return {(c["server_id"], c["tool_name"]) for c in select_candidate_tools(self.gw, msg, **kw)}

    def test_uncatalogued_tools_are_routed_by_their_own_description(self) -> None:
        got = self.pairs("search wikipedia for ada lovelace")
        self.assertIn(("wikipedia_public_mcp", "wikipedia_search_articles"), got)
        self.assertIn(("package_registry_mcp", "package_versions"), self.pairs("latest versions of the requests package on pypi"))
        cand = next(c for c in select_candidate_tools(self.gw, "search wikipedia for ada lovelace") if c["tool_name"] == "wikipedia_search_articles")
        self.assertEqual(cand["args_hint"], {"query": "required"})
        self.assertTrue(cand["discovered"])

    def test_casual_messages_and_generic_words_do_not_trigger(self) -> None:
        self.assertEqual(self.pairs("hello how are you"), set())
        self.assertNotIn(("wikipedia_public_mcp", "wikipedia_search_articles"), self.pairs("read this page https://example.com/article"))

    def test_privacy_modes_and_policy_filters_still_apply(self) -> None:
        msg = "search wikipedia for ada lovelace"
        for mode in ("direct_web", "zero_egress"):
            self.assertNotIn(("wikipedia_public_mcp", "wikipedia_search_articles"), self.pairs(msg, privacy_mode=mode))
        self.assertEqual(self.pairs(msg, privacy_mode="offline"), set())
        self.gw._servers["wikipedia_public_mcp"]["read_only"] = False
        self.assertNotIn(("wikipedia_public_mcp", "wikipedia_search_articles"), self.pairs(msg))
        self.gw._servers["wikipedia_public_mcp"]["read_only"] = True
        self.gw._servers["wikipedia_public_mcp"]["enabled"] = False
        self.assertNotIn(("wikipedia_public_mcp", "wikipedia_search_articles"), self.pairs(msg))


if __name__ == "__main__":
    unittest.main()
