#!/usr/bin/env python3
"""Verify SyMoNeuRaL permanent architectural rule, skill, coverage register, and reconciliations."""

from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _parse_frontmatter(path: Path) -> tuple[dict[str, str], str]:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    if len(lines) < 3 or lines[0].strip() != "---":
        return {}, text
    end = lines.index("---", 1)
    fm: dict[str, str] = {}
    cur_key: str | None = None
    buf: list[str] = []
    for line in lines[1:end]:
        if ":" in line and not line.startswith((" ", "\t")):
            if cur_key is not None:
                fm[cur_key] = " ".join(buf).strip()
            k, v = line.split(":", 1)
            cur_key = k.strip()
            val = v.strip()
            if val in (">-", "|"):
                buf = []
            else:
                buf = [val.strip('"').strip("'")]
        elif cur_key is not None:
            buf.append(line.strip())
    if cur_key is not None:
        fm[cur_key] = " ".join(buf).strip()
    return fm, "\n".join(lines[end + 1 :])


class ArchitectureGovernanceTests(unittest.TestCase):
    def test_01_always_on_workspace_rule_structure_and_budget(self) -> None:
        rule_path = REPO_ROOT / ".agents" / "rules" / "architecture.md"
        self.assertTrue(rule_path.is_file(), "Missing .agents/rules/architecture.md")
        raw_bytes = rule_path.read_bytes()
        # Antigravity rules.md enforces a 24,000-byte per-file ceiling.
        self.assertLess(len(raw_bytes), 24_000)

        fm, body = _parse_frontmatter(rule_path)
        self.assertEqual(fm.get("trigger"), "always_on")
        self.assertTrue(fm.get("description"))

        required_phrases = [
            "Top-Down Functional Decomposition",
            "Explicit Architectural Ownership",
            "Predictable Dependency Direction",
            "Human-Readable Execution Paths",
            "Pre-Code Placement Invariant",
            "Temporary Scaffolding Discipline",
            "TEMP-SCAFFOLD",
            "Architectural Acceptance Gate",
            "Root Entry Points",
            "Configuration & Dependency Management",
            "APIs, Interfaces & Contracts",
            "Engines, Runtimes & Model Execution",
            "Applications, Services & Shared Libraries",
            "Classes, Functions, Imports & Data Structures",
            "Frontend Components & Native Applications",
            "Testing, Packaging & Deployment",
            "Functional Ownership Over Feature or Initiative Grouping",
            "Root-Level Directory Responsibilities",
            "Independent Boundaries",
        ]
        for phrase in required_phrases:
            self.assertIn(phrase, body, f"Rule missing {phrase!r}")

        for root_dir in (
            ".agents/",
            "shared/",
            "engine/",
            "portal/",
            "bridges/",
            "training/",
            "platform/",
            "scripts/",
            "tests/",
            "docs/",
            "systemd/",
            "firmware/",
            ".worktrees/",
        ):
            self.assertIn(root_dir, body, f"Rule root responsibility table missing {root_dir!r}")

    def test_02_workspace_skill_structure_and_recursive_scope(self) -> None:
        skill_path = REPO_ROOT / ".agents" / "skills" / "symoneural-architecture" / "SKILL.md"
        self.assertTrue(skill_path.is_file(), "Missing .agents/skills/symoneural-architecture/SKILL.md")
        fm, body = _parse_frontmatter(skill_path)
        self.assertEqual(fm.get("name"), "symoneural-architecture")
        self.assertGreater(len(fm.get("description", "")), 40)
        self.assertIn("docs/ARCHITECTURAL-COVERAGE-REGISTER.md", body)
        self.assertIn("TEMP-SCAFFOLD", body)
        self.assertIn("not** constitute acceptance", body)

        prog_skill = REPO_ROOT / ".agents" / "skills" / "symoneural-progressive-development" / "SKILL.md"
        self.assertTrue(prog_skill.is_file(), "Missing symoneural-progressive-development/SKILL.md")
        pfm, pbody = _parse_frontmatter(prog_skill)
        self.assertEqual(pfm.get("name"), "symoneural-progressive-development")
        self.assertGreater(len(pfm.get("description", "")), 40)
        for token in (
            "Architecture must govern implementation",
            "9-Step Progressive Development",
            "Mariya's",
            "cross-language-examples.md",
            "Python",
            "C / C++",
            "JavaScript / TypeScript",
            "Swift / SwiftUI",
            "Kotlin & Java",
            "APIs & Distributed Systems",
            "AI / ML",
            "Embedded & OS",
            "Databases",
            "Shell & Automation",
        ):
            self.assertIn(token, pbody, f"Progressive skill missing {token!r}")
        self.assertTrue(
            (prog_skill.parent / "references" / "cross-language-examples.md").is_file(),
            "Missing cross-language-examples.md",
        )

        git_rule = REPO_ROOT / ".agents" / "rules" / "git-checkpoints.md"
        self.assertTrue(git_rule.is_file(), "Missing .agents/rules/git-checkpoints.md")
        self.assertLess(len(git_rule.read_bytes()), 24_000)
        gfm, gbody = _parse_frontmatter(git_rule)
        self.assertEqual(gfm.get("trigger"), "always_on")
        self.assertIn("recoverable development checkpoint", gbody)

    def test_03_coverage_register_covers_all_first_party_trees_and_classifications(self) -> None:
        reg_path = REPO_ROOT / "docs" / "ARCHITECTURAL-COVERAGE-REGISTER.md"
        self.assertTrue(reg_path.is_file(), "Missing docs/ARCHITECTURAL-COVERAGE-REGISTER.md")
        text = reg_path.read_text(encoding="utf-8")

        for cls_tag in ("`compliant`", "`requires_refinement`", "`exempt_with_justification`"):
            self.assertIn(cls_tag, text)

        required_dirs_and_components = [
            "engine/api/app.py",
            "engine/api/hooks/",
            "engine/api/data/",
            "engine/app/ravencalc/",
            "engine/app/sigils/",
            "engine/app/streamer/",
            "engine/app/live/",
            "engine/app/mining/",
            "engine/app/remix/",
            "engine/app/voice/",
            "engine/cpp/symon_stdio.cpp",
            "engine/cpp/src/",
            "engine/storage/",
            "shared/ipc/",
            "portal/flask_app.py",
            "portal/web/src/pages/SymonChatPage.jsx",
            "portal/web/src/styles/apple-dark.css",
            "portal/app/apple/SymonKit/",
            "portal/app/android/SymonTV/",
            "bridges/mcp-inputs/",
            "bridges/mcp-outputs/symon-mcp/",
            "bridges/sdks/",
            "engine/training/",
            "engine/learning/",
            "training/symon-27b/",
            "platform/skills/",
            "platform/agents/",
            "platform/factory/",
            "scripts/",
            "systemd/",
            "firmware/",
            "tests/",
            "docs/",
            ".agents/rules/architecture.md",
            ".worktrees/",
        ]
        for target in required_dirs_and_components:
            self.assertIn(target, text, f"Coverage register missing {target!r}")

    def test_04_reconciled_existing_rules_skills_and_docs_preserved(self) -> None:
        agents_md = REPO_ROOT / "AGENTS.md"
        gemini_md = REPO_ROOT / "GEMINI.md"
        claude_md = REPO_ROOT / "CLAUDE.md"
        self.assertTrue(agents_md.is_file(), "Authoritative root AGENTS.md must exist")
        self.assertFalse(gemini_md.exists() or gemini_md.is_symlink(), "Project-owned GEMINI.md must not exist")
        self.assertFalse(claude_md.exists() or claude_md.is_symlink(), "Project-owned CLAUDE.md must not exist")
        # Zero nested CLAUDE.md / GEMINI.md files anywhere outside vendored upstream/build trees
        nested_override_mds = [
            p
            for fname in ("CLAUDE.md", "GEMINI.md")
            for p in REPO_ROOT.rglob(fname)
            if ".git" not in p.parts
            and ".worktrees" not in p.parts
            and ".venv" not in p.parts
            and "node_modules" not in p.parts
            and "engine/cpp/src" not in p.as_posix()
        ]
        self.assertEqual(nested_override_mds, [], f"Found disallowed project override markdown files: {nested_override_mds}")
        self.assertFalse(
            (REPO_ROOT / "training" / "engines").exists(),
            "Legacy training/engines/ must remain consolidated into engine/training/ and engine/learning/",
        )
        agents_txt = agents_md.read_text(encoding="utf-8")
        # Original Sections 1-4 preserved AND Section 5 reconciled
        self.assertIn("## 1. Executive Business Priorities", agents_txt)
        self.assertIn("## 2. SymonCloud 30 TB Global Development Storage Policy", agents_txt)
        self.assertIn("## 5. Permanent Architectural Standard", agents_txt)
        self.assertIn("## 6. Progressive Development & Contemporaneous Git Checkpoints", agents_txt)
        self.assertIn(".agents/rules/architecture.md", agents_txt)
        self.assertIn(".agents/rules/git-checkpoints.md", agents_txt)

        arch_skill = (REPO_ROOT / "platform" / "skills" / "architecture-selection" / "SKILL.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("symoneural-architecture", arch_skill)
        self.assertIn("ARCHITECTURAL-COVERAGE-REGISTER.md", arch_skill)

        # Verify workspace still holds 20 platform skills & 23 custom agents intact
        self.assertEqual(len(list((REPO_ROOT / "platform" / "skills").glob("*/SKILL.md"))), 20)
        self.assertEqual(len(list((REPO_ROOT / "platform" / "agents").glob("*.md"))), 23)

        # Ensure .agents/rules/*.md & first-party architecture/progressive skills are NOT gitignored
        ign = subprocess.run(
            [
                "git",
                "-C",
                str(REPO_ROOT),
                "check-ignore",
                ".agents/rules/architecture.md",
                ".agents/rules/git-checkpoints.md",
                ".agents/skills/symoneural-architecture/SKILL.md",
                ".agents/skills/symoneural-progressive-development/SKILL.md",
                ".agents/skills/symoncloud-storage/SKILL.md",
            ],
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(ign.returncode, 0, f"Unexpectedly ignored by git: {ign.stdout}")

    def test_05_scheduled_daemons_and_worktree_inheritance(self) -> None:
        factory_txt = (REPO_ROOT / "scripts" / "symon_app_factory.py").read_text(encoding="utf-8")
        for token in (
            "AGENTS.md",
            ".agents/rules/architecture.md",
            ".agents/rules/git-checkpoints.md",
            ".agents/skills/symoneural-architecture/SKILL.md",
            ".agents/skills/symoneural-progressive-development/SKILL.md",
            ".agents/skills/symoncloud-storage/SKILL.md",
        ):
            self.assertIn(token, factory_txt, f"symon_app_factory.py prompt missing {token!r}")

        reg_txt = (REPO_ROOT / "docs" / "ARCHITECTURAL-COVERAGE-REGISTER.md").read_text(encoding="utf-8")
        self.assertIn("Every tracked root-level directory (`12` total)", reg_txt)
        self.assertIn("Resolved (`R12`–`R21`):**", reg_txt)
        self.assertIn("scripts/symon_model_ops.sh", reg_txt)

        tracked = subprocess.run(
            [
                "git",
                "-C",
                str(REPO_ROOT),
                "ls-files",
                "--error-unmatch",
                "AGENTS.md",
                ".agents/rules/architecture.md",
                ".agents/rules/git-checkpoints.md",
                ".agents/skills/symoneural-architecture/SKILL.md",
                ".agents/skills/symoneural-progressive-development/SKILL.md",
                ".agents/skills/symoncloud-storage/SKILL.md",
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(tracked.returncode, 0, f"Governance files not tracked for worktree inheritance:\n{tracked.stderr}")

    def test_06_canonical_entrypoint_and_clean_layer_boundaries(self) -> None:
        import os
        import sys
        from unittest.mock import patch

        # 1. Integrated engine/app modules have zero FastAPI router/HTTP files & centralized tests/apps
        app_root = REPO_ROOT / "engine" / "app"
        extra_routes = [
            p.relative_to(REPO_ROOT).as_posix()
            for p in app_root.rglob("routes.py")
            if "remix/" not in p.as_posix()
        ]
        self.assertEqual(extra_routes, [], f"HTTP routers must live in engine/api/routes/, found: {extra_routes}")

        stray_app_tests = [
            p.relative_to(REPO_ROOT).as_posix()
            for p in app_root.rglob("test_*.py")
            if "remix/" not in p.as_posix()
        ]
        self.assertEqual(stray_app_tests, [], f"App unit tests belong in tests/apps/, found: {stray_app_tests}")

        # 2. Integrated engine/app/ packages (excluding standalone remix/) contain zero FastAPI imports
        for py in app_root.rglob("*.py"):
            if "remix/" in py.as_posix():
                continue
            txt = py.read_text(encoding="utf-8")
            self.assertNotIn("from fastapi", txt, f"Domain module {py} imports FastAPI")
            self.assertNotIn("APIRouter", txt, f"Domain module {py} defines APIRouter")

        # 3. Canonical engine.api.app entrypoint has no sys.modules['app'] aliasing
        #    and uses explicit engine.api.* imports across engine/api/.
        import re

        api_root = REPO_ROOT / "engine" / "api"
        app_src = (api_root / "app.py").read_text(encoding="utf-8")
        self.assertNotIn('sys.modules.setdefault("app"', app_src)
        bare_import_re = re.compile(
            r"^\s*(?:from\s+(?:hooks|schemas|dependencies|inputs|outputs|routes|app)(?:\.|\s+import\b)|import\s+(?:hooks|schemas|dependencies)\b)",
            re.MULTILINE,
        )
        for py in api_root.rglob("*.py"):
            if "/data/" in py.as_posix():
                continue
            txt = py.read_text(encoding="utf-8")
            self.assertIsNone(
                bare_import_re.search(txt),
                f"Bare non-canonical engine/api import found in {py.relative_to(REPO_ROOT)}",
            )

        with patch.dict(os.environ, {"SYMON_AUTOLOAD": "0"}, clear=False):
            from engine.api import app as api_module

            self.assertEqual(api_module.__name__, "engine.api.app")
            self.assertNotIn("app", sys.modules, "sys.modules['app'] alias must not be populated")

        # 4. Canonical /calculate route registered alongside /ravencalc 301 redirect
        flask_src = (REPO_ROOT / "portal" / "flask_app.py").read_text(encoding="utf-8")
        self.assertIn('"/calculate"', flask_src)
        self.assertIn('"/ravencalc/": "/calculate/"', flask_src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
