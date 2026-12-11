# Project Agent Instructions (Harness Map)

This repository uses a lightweight, deterministic **Harness Engineering** setup for Google Antigravity IDE. Keep this file minimal; read linked docs and skills only on demand.

## Workspace Map
- `.beads/` — Source of truth for tasks, dependencies, leases, and persistent memories (`bd`).
- `.agents/hooks.json` — Antigravity lifecycle hooks (context snapshot, guardrails, stall detection, stop check).
- `.agents/skills/` — On-demand runbooks: [harness-workflow](.agents/skills/harness-workflow/SKILL.md), [bug-hunt](.agents/skills/bug-hunt/SKILL.md).
- `harness/` — Deterministic Python 3.12 stdlib engine (`cli.py`, `core.py`, `hooks.py`) and declarative [policy.json](harness/policy.json).
- `.githooks/pre-commit` — Staged guardrails + Beads hook chain.
- `docs/` — Deep design & adoption reference: [harness-architecture.md](docs/harness-architecture.md).

## Beads Workflow (Mandatory)
- Track all work in Beads, never ad-hoc markdown TODO lists.
- Loop: `bd ready --json` -> `bd update <id> --claim` -> implement -> `python harness/cli.py verify --bead <id>` -> `bd close <id> --reason "Verified: <summary>"`.
- Refresh long claims with `bd heartbeat <id>`; save durable facts with `bd remember "<fact>"`.
- Before stopping or `/compact` with an open claim, run `python harness/cli.py checkpoint --bead <id>`.
- In sandboxed terminals where `$HOME/.dolt` is read-only, set `DOLT_ROOT_PATH=.harness/dolt-home` when calling `bd` directly.

## Risk-Based Adaptive Verification
Run `python harness/cli.py verify [--bead <id>]` (never redundant manual suites):
- **T0 (Docs/metadata)**: doc budget & local link guard only.
- **T1 (Scoped code <=5 files, <=300 LOC)**: guardrails + syntax/architecture + tests.
- **T2 (Cross-cutting/config/harness)**: guardrails + full tests + static `hunt`.
- **T3 (Governance/security/auth/migrations)**: full T2 + explicit human review required.

## Evidence-Based Completion
- Closing a bead (`bd close`) is mechanically gated by `PreToolUse`: requires `--reason` and a passing verification receipt in `.harness/evidence/` matching the current workspace diff fingerprint.

## Single-Agent Default & Dynamic Delegation
- Default to **single-agent execution**.
- Delegate to native `research` subagent only when exploring `>=4` unfamiliar modules or `>30 KB` noisy logs.
- Delegate to native `self` subagent only for `>=2` independent beads with disjoint file ownership.
- Every delegation prompt must specify Bead ID, file scope, acceptance criteria, and concise text-only output. Never start `/swarm` unless explicitly requested by the user.

## Human Oversight & Approval Boundaries
- Never bypass `PreToolUse` gates or weaken [policy.json](harness/policy.json) / [.agents/hooks.json](.agents/hooks.json).
- Always obtain explicit human approval before: modifying harness governance files, pushing/force-pushing Git, resetting/cleaning working trees, deleting beads/data, publishing artifacts, or touching files outside the workspace.

## Maintenance & Recovery
- Proactive defect scan: `python harness/cli.py hunt --all [--file-beads]`
- Context & knowledge GC: `python harness/cli.py gc [--apply]`
- Recover stale/abandoned beads: `python harness/cli.py recover --dry-run`
