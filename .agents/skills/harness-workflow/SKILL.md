---
name: harness-workflow
description: >-
  Use when executing multi-step tasks in this workspace that require Beads
  dependency management, adaptive verification, cross-session checkpointing,
  stall recovery, or deciding whether to delegate work to subagents.
---

# Harness Execution & Recovery Runbook

## 1. Start or Resume a Task
1. Inspect ready work: `bd ready --json` (or `bd list --status in_progress --json` when resuming).
2. If `.harness/handoff.md` exists, read it first to recover prior state without re-scanning the repository.
3. Claim a single unblocked bead: `bd update <id> --claim`.
4. For long-running tasks, periodically run `bd heartbeat <id>` so the lease stays fresh.

## 2. Adaptive Verification & Evidence Gate
1. After edits, run `python harness/cli.py verify --bead <id>`.
2. `verify` inspects the Git diff, classifies risk (`T0`–`T3` per [policy.json](../../../harness/policy.json)), runs only the checks required for that tier, and writes `.harness/evidence/<id>.json`.
3. Close the bead only after a passing receipt matching the latest workspace fingerprint:
   `bd close <id> --reason "Verified (<tier>): <concise evidence>"`
4. If you edit any file after `verify`, re-run `verify` before calling `bd close`.

## 3. Stall Detection & Recovery
- If the stall detector warns of repeated tool failures or edit thrashing:
  1. Stop repeating the failing command or edit immediately.
  2. Inspect the root cause (logs, schema, environment constraints) rather than guessing.
  3. Split blockers into child beads (`bd create` + `bd dep add`) or escalate to the user.
- To recover abandoned leases from prior sessions: `python harness/cli.py recover --dry-run`, then run without `--dry-run` if stale leases should return to `ready`.

## 4. Cross-Session Handoff & Context GC
- Before ending a session with an open `in_progress` bead or running `/compact`:
  `python harness/cli.py checkpoint --bead <id> --note "<next concrete step>"`
- Periodically check context & doc drift: `python harness/cli.py gc` (add `--apply` only to execute safe cleanup).

## 5. Dynamic Delegation Policy
- Default to single-agent execution.
- Use `research` subagent only for broad exploration (`>=4` unfamiliar modules or `>30 KB` log noise).
- Use `self` subagent only for `>=2` independent beads with zero overlapping file paths.
- Include Bead ID, exact file ownership, verification command, and text-only concise return format in the subagent brief.
- See [harness-architecture.md](../../../docs/harness-architecture.md) for policy customization details.
