# Beads Workflow (Harness)

Source of truth for tasks and dependencies lives in `.beads/`. Never track tasks in ad-hoc markdown files.

## Core Loop
1. Find unblocked work: `bd ready --json`
2. Inspect and claim: `bd show <id>` then `bd update <id> --claim`
3. Refresh lease on long work: `bd heartbeat <id>`
4. Link newly discovered blockers/bugs: `bd create "<title>" --type bug --priority 2` then `bd dep add <child> <blocker>`
5. Verify before closing: `python harness/cli.py verify --bead <id>`
6. Close with evidence: `bd close <id> --reason "Verified: <summary>"`

## Memory & Recovery
- Persist durable architectural/operational facts: `bd remember "<fact>"`
- Check stale or orphaned work: `python harness/cli.py recover --dry-run`
- Save session handoff before stopping or `/compact`: `python harness/cli.py checkpoint --bead <id>`
