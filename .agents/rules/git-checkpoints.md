---
trigger: always_on
description: SyMoNeuRaL mandatory Git checkpoint methodology — always-active workspace rule establishing contemporaneous local commits as recoverable development milestones without bypassing hooks or mutating history.
---

# SyMoNeuRaL Mandatory Git Checkpoint Standard

A Git commit is a **recoverable development checkpoint**, **not** a production release. Follow this standard on every assignment across all models and harnesses in `/home/google/SymonStack`.

## Core Checkpoint Rules

1. **Record Starting Baseline First:** Before starting work, capture the current branch, `HEAD` SHA, `git status --short`, and any existing unrelated working-tree changes (for example background scheduler docs/queues).
2. **Contemporaneous Per-Task Commits:** Commit **each coherent development task immediately upon completion**.
   - **Never** accumulate multiple completed tasks as staged or uncommitted edits.
   - **Never** defer committing until full test suites or project completion.
3. **Explicit Incomplete Checkpoints Allowed (Honest State):** When a cohesive increment must be recorded while partial or failing checks remain, create an explicit local checkpoint commit (e.g., `wip(<scope>): ...` or `checkpoint(<scope>): ...`) and state known failures and outstanding checks honestly in the commit body/handoff.
4. **Strict Staging & Unrelated-Work Isolation:**
   - Stage **only** files belonging to the current task (`git add <explicit paths>`).
   - Preserve unrelated modified/untracked files and other agents' or cron jobs' work (`docs/APP-FACTORY-*`, `docs/mining/*`, `platform/factory/ios-install-queue.json`).
   - A completed task left merely staged (`git diff --cached`) is **not** an acceptable engineering handoff.
5. **Isolated Branches & Worktrees:** When concurrent agents or background automation touch the same checkout, work in an isolated local branch or Git worktree so development checkpoints stay conflict-free.
6. **Immutability & Safety Guards:**
   - **Never** `--amend`, `squash`, `reset --hard`, or rewrite existing checkpoints without explicit owner authorization.
   - **Never** bypass commit hooks (`--no-verify`) or secret/size checks (`.git/hooks/pre-commit`).
   - **Separate Implementation from Release:** Keep checkpoint commits local on your working branch; do **not** `git push`, merge into shared `main`, or deploy until explicitly requested/validated.
