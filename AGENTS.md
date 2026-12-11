# Project Agent Instructions (Harness Map)

This repository uses a lightweight, deterministic **Harness Engineering** setup for Google Antigravity IDE. Keep this file minimal; read [harness-architecture.md](docs/harness-architecture.md) only when modifying or adopting the harness.

## Workspace Map
- `.beads/` — Source of truth for tasks, dependencies, leases, and persistent memories (`bd`).
- `.agents/hooks.json` — Antigravity lifecycle hooks (`SessionStart`, `PreToolUse`, `PostToolUse`, `Stop`).
- `harness/` — Deterministic Python 3.12 stdlib engine (`cli.py`, `core.py`, `hooks.py`) and declarative [policy.json](harness/policy.json).
- `.githooks/pre-commit` — Staged guardrails + Beads hook chain (Windows uses native-Python `.harness/hooks/pre-commit` via `setup`).
- `docs/` — Design, enforcement boundaries, and adoption guide: [harness-architecture.md](docs/harness-architecture.md).

## Beads Workflow
- Track all work in Beads, never ad-hoc markdown TODO lists.
- Loop: `bd ready --json` -> `bd update <id> --claim` -> implement -> `python harness/cli.py verify --bead <id>` -> `bd close <id> --reason "Verified: <summary>"`.
- Refresh long claims with `bd heartbeat <id>`; save durable facts with `bd remember "<fact>"`.
- Before stopping or `/compact` with an open claim, run `python harness/cli.py checkpoint --bead <id>`.
- In Windows sandbox terminals where `$HOME/.dolt` is read-only, set `DOLT_ROOT_PATH=.harness/dolt-home` when calling `bd` directly.

## Risk-Based Adaptive Verification
Run `python harness/cli.py verify --bead <id>` (avoids redundant full suites on scoped changes):
- **T0 (Docs/metadata)**: doc budget & local link guard only.
- **T1 (Scoped code <=5 files, <=300 LOC)**: guardrails + targeted tests for changed modules.
- **T2 (Cross-cutting/config)**: guardrails + full test suite + static AST `hunt`.
- **T3 (Governance/security/auth/migrations/harness)**: full T2 + human approval (`force_ask`) required to close bead.

## Mechanically Enforced Gates vs. Procedural Guidelines
- **Enforced by `PreToolUse` & Git `pre-commit`**:
  - `bd close` requires `--reason`, an explicit bead ID, a passing receipt bound to that bead ID matching current staged + working-tree fingerprint and covering all dirty files, plus `force_ask` for `T3` beads.
  - Modifying protected harness files (`harness/*.py`, `harness/policy.json`, `.agents/hooks.json`, `.githooks/*`, `.harness/hooks/*`), paths outside workspace, or high-risk commands (`git push`, `git reset --hard`, `git commit --no-verify`, `bd delete`, force flags) triggers `force_ask` or `deny`.
  - Repeated identical tool failures (`>=3x`) or file edit thrashing (`>=4x`) are blocked (`deny`) by the Stall Guard until you diagnose and change approach.
- **Procedural guidelines (rely on agent discipline)**:
  - Default to **single-agent execution**. Delegate to native `research` only for `>=4` unfamiliar modules / `>30 KB` noisy logs, or `self` only for `>=2` independent beads with disjoint files. Never start `/swarm` unprompted.
  - Run `python harness/cli.py hunt --all [--file-beads]`, `gc [--apply]`, and `recover --dry-run` for proactive maintenance.
