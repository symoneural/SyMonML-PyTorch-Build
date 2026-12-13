#!/usr/bin/env python3
"""Materialize 20 lifecycle skills under platform/skills/ + docs/SKILL-REGISTRY.md and register globally."""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILLS_DIR = REPO_ROOT / "platform" / "skills"
REGISTRY_MD = REPO_ROOT / "docs" / "SKILL-REGISTRY.md"

SKILLS = [
    ("spec-and-requirements",
     "Convert product ideas into scoped technical specifications, commercial assessments, and non-goals before coding.",
     "Class B (read-only repo/docs)",
     ["docs/EXECUTIVE-DASHBOARD.md", "docs/COMMERCIAL-ARCHITECTURE-AND-PRICING-REPORT.md"],
     [
         "Search `docs/EXECUTIVE-DASHBOARD.md` and `platform/factory/component-registry.json` to ensure no duplicate product exists.",
         "Define user problem, target platform archetype (`platform/factory/archetypes.json`), monetization vs token billing fit, and license boundary.",
         "Record concrete acceptance criteria, failure modes, and security/PII boundaries before assigning engineering agents.",
     ],
     "grep -E '^#|^##|BRQ-' docs/EXECUTIVE-DASHBOARD.md"),

     ("architecture-selection",
     "Select the simplest proven runtime, transport, and data architecture reusing SymonStack core services.",
     "Class A/B (read-only analysis)",
     ["docs/ARCHITECTURE.md", "docs/ARCHITECTURAL-COVERAGE-REGISTER.md", "docs/STDIO-VS-HTTP-BENCHMARK.md", "platform/factory/component-registry.json", ".agents/skills/symoneural-architecture/SKILL.md", ".agents/skills/symoneural-progressive-development/SKILL.md"],
     [
         "Prefer SymonStack's shared FastAPI/UDS core (`engine/api/app.py`) over spawning duplicate auth, billing, or inference backends.",
         "Choose transport by boundary: `stdio` or `AF_UNIX` `0600` (`symon-api.sock`) for local IPC; FastAPI HTTPS over Caddy for network clients (`bridges/sdks/README.md`).",
         "Establish permanent layer placement, acyclic zone dependencies, and decomposition boundaries using `.agents/rules/architecture.md`, `.agents/skills/symoneural-architecture/SKILL.md`, and `.agents/skills/symoneural-progressive-development/SKILL.md`.",
         "Confirm license compatibility via `~/.agents/skills/placement-triage/SKILL.md` (`SymonSayDistribute` proprietary default).",
     ],
     "/home/google/SymonStack/.venv/bin/python /home/google/SymonStack/tests/test_multi_sdk_and_transport.py"),

    ("existing-source-reuse",
     "Locate reusable SymonStack, SymonKit, Symon Studio, and SymonCloud modules before writing new code.",
     "Class A/B (GitHub MCP / local read-only)",
     ["PROJECT-MAP.md", "docs/ARCHITECTURAL-COVERAGE-REGISTER.md", "portal/app/apple/SymonKit", "bridges/sdks/", "docs/CAPABILITY-REGISTRY.json"],
     [
         "Inventory `portal/app/apple/SymonKit`, `bridges/sdks/{python,ts,rs,swift}`, `engine/app/`, and `SyMoNSaYsLLC/symon-studio` first.",
         "Establish permanent ownership in `docs/ARCHITECTURAL-COVERAGE-REGISTER.md` before adding new modules and tag any transitional bridge `TEMP-SCAFFOLD`.",
         "Check `/home/google/SymonBuilds/.symoncloud-catalog.json` or `bash scripts/symoncloud_storage.sh catalog` for existing packaged builds.",
         "Reuse existing React components (`portal/web/src/components/`) and auth/billing hooks instead of cloning utilities.",
     ],
     "bash /home/google/SymonStack/scripts/symoncloud_storage.sh catalog"),

    ("project-scaffolding",
     "Scaffold isolated application workspaces cleanly from platform/factory/archetypes.json templates.",
     "Class A/B (isolated worktree / scratch dir)",
     ["platform/factory/archetypes.json", "platform/factory/component-registry.json"],
     [
         "Run `bash /home/google/SymonStack/scripts/symoncloud_storage.sh guard --needed-gb 5` before creating a workspace.",
         "Instantiate inside an isolated worktree or `/home/google/SymonBuilds/` using the matching archetype manifest.",
         "Bind existing `SymonKit`, TypeScript, Rust, or Python SDK clients cleanly to shared SymonStack endpoints.",
     ],
     "python3 /home/google/SymonStack/scripts/engineering_preflight.py --quick"),

    ("api-creation-and-integration",
     "Design and implement idempotent FastAPI/Flask endpoints with OpenAPI schemas, auth guards, and atomic metering.",
     "Class A/B (local API code + isolated unittest DB)",
     ["engine/api/app.py", "engine/api/hooks/auth_hook.py", "engine/api/hooks/billing_hook.py", ".agents/skills/symoneural-architecture/SKILL.md"],
     [
         "Enforce `Depends(require_logged_in_user)` / `require_logged_in_admin` / `require_admin_auth` and input Pydantic `Field` limits.",
         "Use atomic `billing_hook.reserve_tokens` / `settle_reservation` / `release_reservation` and `idempotency_key` for metered actions.",
         "Mount cohesive `APIRouter` modules rather than appending unrelated endpoints inline into `engine/api/app.py`, preserving wire contracts and zone isolation.",
         "Normalize client SDK compatibility aliases cleanly in request models and verify via `TestClient` tests.",
     ],
     "/home/google/SymonStack/.venv/bin/python /home/google/SymonStack/tests/test_billing_and_metering.py"),

    ("frontend-design-and-ui",
     "Implement accessible, editorial React 19 + Vite UIs preserving SyMoNeuRaL typography, warm charcoal surfaces, and mobile fit.",
     "Class A (portal/web workspace)",
     ["portal/web/src/styles/apple-dark.css", "portal/web/src/components/RichMessageRenderer.jsx", "portal/web/src/pages/SymonChatPage.jsx", ".agents/skills/symoneural-architecture/SKILL.md"],
     [
         "Reuse shared CSS tokens (`#171715` / `#eceae4` / restrained green & amber accents), KaTeX math rendering, and responsive drawer navigation.",
         "Keep customer navigation minimal and admin routes strictly gated (`portal/web/src/nav/destinations.js`), extracting feature hooks/components instead of growing mega-pages or monolithic stylesheets.",
         "Build cleanly in isolated temp `--outDir` before promoting to live `portal/web/dist`.",
     ],
     "/usr/local/bin/node /home/google/SymonStack/portal/web/node_modules/vite/bin/vite.js build --outDir /tmp/symon-web-verify"),

    ("native-mobile-dev",
     "Develop and maintain native iOS (Swift 6.4 / xtool) and Android/TV (Kotlin / Jetpack Compose / Gradle) clients.",
     "Class A (Swift/xtool & Android SDK)",
     [".worktrees/dev-apps/portal/app/apple/SymonKit", "portal/app/android/SymonTV", "scripts/install_ios_portfolio.sh"],
     [
         "Share networking, streaming SSE, auth, and model descriptors cleanly through `SymonKit` and `SymonInference`.",
         "Ensure iOS payloads match FastAPI schema (`studio_mode`, `reasoning`, `privacy_mode`, `open_mcp_enabled`) and run `swift test`.",
         "Keep build intermediates in `/home/google/SymonBuilds/` and never alter `/home/google/SymonBuilds/SymonControl.ipa` baseline.",
     ],
     "PATH=\"/home/google/.local/share/swiftly/toolchains/6.4.0/usr/bin:$PATH\" swift test --package-path /home/google/SymonStack/.worktrees/dev-apps/portal/app/apple/SymonKit --scratch-path /home/google/SymonBuilds/symonkit-test-build"),

    ("database-and-persistence",
     "Design SQLite WAL, PostgreSQL 17, and DuckDB schemas with isolated fixtures and verified WAL hot backups.",
     "Class B/D (temp DBs safe; live DBs read-only/manual approval)",
     ["engine/api/hooks/backup_hook.py", "scripts/symon_host_backup.sh"],
     [
         "Enable WAL mode, strict foreign keys, indexed lookups, and deterministic migration scripts tested against temporary DB files.",
         "Keep customer, billing, and auth SQLite tables in Zone 0 (`engine/api/data/`) untouched during development.",
         "Verify snapshot integrity with `PRAGMA quick_check` before archiving.",
     ],
     "/home/google/SymonStack/.venv/bin/python /home/google/SymonStack/tests/test_backup_and_resilience.py"),

    ("model-training-and-eval",
     "Execute reproducible dataset curation, overlap validation, QLoRA SFT/GRPO, GGUF export, and held-out evaluations.",
     "Class A/B (training/ scripts & GPU budget guard)",
     ["training/registry.json", "training/symon-27b/finetune_symon27b.py", "scripts/verify_fresh_holdout_no_overlap.py", "docs/MODEL-ENGINEERING-ROADMAP.md"],
     [
         "Check `nvidia-smi` free VRAM and run `bash scripts/symoncloud_storage.sh guard --needed-gb 15` before launching training.",
         "Verify base model & dataset license eligibility and run train/validation decontamination (`verify_fresh_holdout_no_overlap.py`).",
         "Quantize & calibrate with `llama-imatrix` / `llama-quantize`, benchmark against `Symon 27B` baseline, and push verified weights via `make sync-push` / `symoncloud_storage.sh`.",
     ],
     "/home/google/SymonStack/.venv/bin/python /home/google/SymonStack/training/test_all.py"),

    ("local-ai-inference",
     "Run and profile CUDA sm_120a GGUF inference over native stdio (`symon-stdio`), AF_UNIX sockets, and llama-server.",
     "Class A (local GPU/CPU)",
     ["engine/cpp/build/bin/llama-server", "engine/cpp/build/bin/symon-stdio", "engine/api/hooks/cpp_openweight.py"],
     [
         "Route local API calls over hybrid `uds` + `stdio` rather than adding extra TCP proxy layers (`docs/STDIO-VS-HTTP-BENCHMARK.md`).",
         "Enforce per-tier `reasoning_budget_tokens`, `StreamingStopGuard` tag sanitization, and queue concurrency guards (`queue_guard.py`).",
         "Never saturate or evict live production `Symon 27B` without explicit commissioning approval.",
     ],
     "/home/google/SymonStack/.venv/bin/python /home/google/SymonStack/tests/test_chat_stop_and_no_guest.py"),

    ("mcp-server-dev",
     "Build, sanitize, and isolate Model Context Protocol servers across stdio and Streamable HTTP transports.",
     "Class B (dev) / Class A (Open MCP tests)",
     ["bridges/mcp-inputs/symon-public-intel/stdio_server.py", "engine/api/hooks/open_mcp_gateway.py", "platform/mcp/engineering-mcp-config.json"],
     [
         "Strictly separate internal engineering MCPs (`platform/mcp/`) from keyless public Open MCP (`open_mcp_gateway.py`).",
         "Enforce `is_safe_public_url` DNS/CIDR SSRF checks, compact structured JSON outputs, timeouts, and prompt-injection tag stripping.",
         "Validate `initialize`, `tools/list`, and real `tools/call` before enabling any endpoint.",
     ],
     "/home/google/SymonStack/.venv/bin/python /home/google/SymonStack/tests/test_open_mcp_gateway.py"),

    ("tool-security-and-auth",
     "Classify integrations across Authorization Classes A–E, isolate credentials, and prevent unauthorized privilege escalation.",
     "Class C/D governance",
     ["docs/CAPABILITY-REGISTRY.json", "docs/TOOL-AUTHORIZATION-CHECKLIST.md", "docs/SECURITY-AND-PERMISSIONS.md", "platform/mcp/engineering.env.template"],
     [
         "Never hardcode credentials, store `.env`/`.p8`/Stripe keys in Git, or upload secrets via `symoncloud_storage.sh`.",
         "Require owner approval before enabling Class C SaaS OAuth plugins or running Class D production/billing operations.",
         "Validate CSRF headers, webhook HMAC signatures, and admin RBAC separation continuously.",
     ],
     "/home/google/SymonStack/.venv/bin/python /home/google/SymonStack/tests/test_admin_route_protection.py"),

    ("automated-testing",
     "Write and run comprehensive Python unittest, Swift Test, Cargo, and Node test suites with zero relaxed assertions.",
     "Class A (local test execution)",
     ["Makefile", "tests/", "scripts/test-preflight.sh", ".agents/skills/symoneural-architecture/SKILL.md"],
     [
         "Run `.venv/bin/python -m unittest` suites for touched backend components using temporary SQLite dirs.",
         "Run native SDK suites (`cargo test --release`, `node --experimental-strip-types --test`, `swift test`, `test_python_sdk.py`).",
         "Treat functional tests as necessary but insufficient alone: confirm architectural placement, scaffolding cleanup, and `tests/test_architecture_governance.py` before acceptance.",
         "Re-run impacted checks after every final edit and report exact passing/failing counts truthfully.",
     ],
     "/home/google/SymonStack/.venv/bin/python /home/google/SymonStack/tests/test_symoncloud_storage.py"),

    ("browser-and-mobile-qa",
     "Execute multi-viewport desktop/tablet/mobile Playwright QA, accessibility checks, and mobile IPA/APK device checks.",
     "Class B (QA account / staging only)",
     ["tests/test_commercial_quality_audit.py", "tests/test_graphite_browser_checks.py", "scripts/install_ios_portfolio.sh"],
     [
         "Inspect real rendered desktop (`1280px+`), tablet (`768px`), and mobile (`390px`) layouts including console & network errors.",
         "On Apple/Android hardware, verify bundle IDs, versions, settings persistence (`SymonControl`), and real auth/chat flows.",
         "Keep synthetic tests isolated cleanly from genuine live revenue orders.",
     ],
     "PYTHONPATH=/home/google/SymonStack /home/google/SymonStack/.venv/bin/python -m unittest discover -s /home/google/SymonStack/tests -p test_commercial_quality_audit.py -v"),

    ("app-packaging",
     "Package versioned IPAs, APKs, web dist bundles, `.deb` packages, checksums, and SymonCloud-verified artifacts.",
     "Class A/B (local build + SymonCloud push)",
     ["scripts/install_ios_portfolio.sh", "scripts/symoncloud_storage.sh", "portal/app/android/SymonTV"],
     [
         "Build in Release configuration (`xtool dev build --configuration release --sign --ipa`, Gradle `assembleRelease`, Vite `build`).",
         "Verify binary architecture (`cffaedfe` arm64 / APK signatures), icons, privacy manifests, and SHA-256 digests.",
         "Push completed artifacts via `scripts/symoncloud_storage.sh push` and verify with `restore-test` before cleaning scratch caches.",
     ],
     "bash /home/google/SymonStack/scripts/symoncloud_storage.sh verify"),

    ("mobile-store-prep",
     "Prepare compliant iOS App Store / TestFlight and Google Play Internal/Closed track packages without auto-publishing.",
     "Class D (explicit founder release approval mandatory)",
     ["docs/MOBILE-DISTRIBUTION-ROADMAP.md", "platform/mobile/"],
     [
         "Verify `PrivacyInfo.xcprivacy`, account deletion flow compliance, non-empty usage descriptions, and StoreKit/Play Billing alignment.",
         "Hand off Linux-verified Swift packages cleanly to authorized macOS Xcode runners for `.xcarchive` -> TestFlight submission.",
         "Stage release candidates internally ONLY; pause cleanly for Garrett & Ben sign-off before external submission.",
     ],
     "bash /home/google/SymonStack/scripts/install_ios_portfolio.sh --check"),

    ("linux-distro-build",
     "Build and QEMU-verify Symon Linux Workstation, Lightweight Server, and Yocto/Embedded OS images in isolated containers.",
     "Class B/D (strictly isolated build dir/Podman; NEVER touch prod host)",
     ["docs/LINUX-DISTRIBUTION-ROADMAP.md", "platform/linux/", "/SymonCloud/KEEP/symoneural-os-main"],
     [
         "Check disk guard (`needed-gb 40+`) and build ONLY inside Podman/isolated chroot — never modify live `/` or reboot prod host.",
         "Generate SPDX SBOM (`syft`), track kernel/firmware GPL compliance via `placement-triage`, and sign boot artifacts safely.",
         "Boot-test resulting ISOs/images headless inside `qemu-system-x86_64` + OVMF before syncing verified images to `symoncloud:SymonDev/os/custom-linux-iso/`.",
     ],
     "qemu-system-x86_64 --version && podman --version"),

    ("docs-and-reproducibility",
     "Maintain accurate, non-duplicated documentation, runbooks, locked dependencies, and verified GitHub checkpoints.",
     "Class A (docs & repo metadata)",
     ["AGENTS.md", ".agents/rules/architecture.md", ".agents/rules/git-checkpoints.md", ".agents/skills/symoneural-progressive-development/SKILL.md", "docs/ARCHITECTURAL-COVERAGE-REGISTER.md", "docs/EXECUTIVE-DASHBOARD.md", "RELEASE-NOTES.md", "PROJECT-MAP.md"],
     [
         "Update single authoritative specs (`EXECUTIVE-DASHBOARD.md`, `ARCHITECTURAL-COVERAGE-REGISTER.md`, `CAPABILITY-REGISTRY.json`) instead of spawning redundant summaries.",
         "Record only directly observed versions, SHA-256 hashes, timings, and test outputs; clearly mark `[Estimate]` and `[Proposal]` items.",
         "Commit each coherent development task locally per `.agents/rules/git-checkpoints.md` and push fast-forward verified checkpoints to GitHub only during approved release/validation.",
     ],
     "python3 /home/google/SymonStack/platform/registry/build_platform_catalog.py"),

    ("prod-deploy-and-rollback",
     "Safely promote verified code using `deploy-react-flask.sh` trainer isolation checks, health probes, and instant rollback.",
     "Class D (explicit approval before live prod changes)",
     ["scripts/deploy-react-flask.sh", "scripts/rollback-react-flask.sh", "scripts/test-preflight.sh"],
     [
         "Verify `bash scripts/deploy-react-flask.sh --dry-run` passes preflight with zero in-cgroup trainer collisions.",
         "Confirm post-deploy `/health` 200 OK, canonical routes, 0 guest routes, and active SQLite WAL hot backups (`/MinIO/symon-db-backups/`).",
         "Retain `.deploy-backup/<ts>` snapshot and documented rollback command immediately after promotion.",
     ],
     "bash /home/google/SymonStack/scripts/deploy-react-flask.sh --dry-run && bash /home/google/SymonStack/scripts/test-preflight.sh"),

    ("security-audit-and-maintenance",
     "Continuously audit host hardening, dependencies, secret hygiene, licensing compliance, and system resource limits.",
     "Class B/D (audit read-only safe; remediation changes require approval)",
     ["docs/HOST-SECURITY-AUDIT-2026-12-12.md", "docs/SECURITY-AND-PERMISSIONS.md", "scripts/engineering_preflight.py"],
     [
         "Run `scripts/engineering_preflight.py` and verify SymonCloud secret denylist (`tests/test_symoncloud_storage.py`) regularly.",
         "Validate license provenance (`placement-triage` / `copyleft-trace`) before importing upstream repos or binaries.",
         "Escalate host SSH, sudoers, firewall, Caddy, or secret rotations exclusively for explicit manual approval.",
     ],
     "python3 /home/google/SymonStack/scripts/engineering_preflight.py --json"),
]


def main() -> None:
    SKILLS_DIR.mkdir(parents=True, exist_ok=True)
    global_skills = Path.home() / ".gemini" / "config" / "skills"
    global_skills.mkdir(parents=True, exist_ok=True)

    lines = [
        "# SyMoNeuRaL Engineering Lifecycle Skill Library",
        "",
        f"Defined **{len(SKILLS)} reusable engineering lifecycle skills** in [`platform/skills/`](../platform/skills/), registered via `.agents/skills.json` (`json_configs.md`) and symlinked into `~/.gemini/config/skills/`. Cross-cutting recursive architecture and progressive checkpoint methodology live in [`symoneural-architecture`](../.agents/skills/symoneural-architecture/SKILL.md) and [`symoneural-progressive-development`](../.agents/skills/symoneural-progressive-development/SKILL.md) paired with the always-active workspace rules [`.agents/rules/architecture.md`](../.agents/rules/architecture.md) and [`.agents/rules/git-checkpoints.md`](../.agents/rules/git-checkpoints.md).",
        "",
        "| Skill | Lifecycle Stage / Trigger | Permissions Required | Verification Command |",
        "| :--- | :--- | :--- | :--- |",
    ]

    for slug, desc, perms, refs, steps, verify_cmd in SKILLS:
        sdir = SKILLS_DIR / slug
        sdir.mkdir(parents=True, exist_ok=True)
        refs_md = "\n".join(f"- `{r}`" for r in refs)
        steps_md = "\n".join(f"{i}. {st}" for i, st in enumerate(steps, 1))
        skill_text = f"""---
name: {slug}
description: >-
  {desc}
license: SymonSaysLLC Proprietary License 1.0
---

# {slug}

## Permissions Required
- **Classification:** {perms}

## Verified SymonStack References
{refs_md}

## Procedure
{steps_md}

## Verification Step
```bash
{verify_cmd}
```
"""
        (sdir / "SKILL.md").write_text(skill_text, encoding="utf-8")

        glink = global_skills / slug
        if glink.is_symlink() or glink.exists():
            if glink.is_symlink():
                glink.unlink()
        if not glink.exists():
            glink.symlink_to(sdir)

        lines.append(
            f"| [`{slug}`](../platform/skills/{slug}/SKILL.md) | {desc} | {perms} | `{verify_cmd}` |"
        )

    lines.append("")
    REGISTRY_MD.write_text("\n".join(lines), encoding="utf-8")
    print(f"Created {len(SKILLS)} lifecycle skills -> {SKILLS_DIR}")


if __name__ == "__main__":
    main()
