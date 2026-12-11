---
name: bug-hunt
description: >-
  Use when proactively scanning the repository for previously unknown bugs,
  static defects, broken hooks/docs, or orphaned Beads issues, and converting
  confirmed findings into tracked dependency-aware bug beads.
---

# Proactive Bug Discovery Runbook

## 1. Run Deterministic Probes First
Run the zero-LLM static and structural scanner before doing any manual inspection:
```powershell
python harness/cli.py hunt --all --json
```
This checks:
- Python AST defect patterns (bare `except`, mutable default arguments, swallowed exceptions, `eval`/`exec`, `subprocess(..., shell=True)`, missing subprocess timeouts, text `open()` missing `encoding='utf-8'` on Windows).
- Unresolved `FIXME`/`BUG`/`XXX`/`HACK` markers in non-test source files.
- `.agents/hooks.json` schema and script path integrity.
- Beads database orphans and stale claims.

## 2. Triage Real Defects vs. False Positives
1. Inspect every reported `file:line` finding directly with `read_file`.
2. Confirm whether the finding causes real incorrect behavior, data loss, portability breakage, or silent failures.
3. Ignore intentional test fixtures or policy pattern definitions (see [policy.json](../../../harness/policy.json)).

## 3. Convert Confirmed Bugs into Tracked Beads
- For deterministic auto-filing (deduplicated against existing open beads):
  ```powershell
  python harness/cli.py hunt --all --file-beads
  ```
- Or file targeted bugs with explicit dependency links:
  ```powershell
  bd create "<concise bug title>" --type bug --priority 1 --labels discovered
  bd dep add <blocked-bead> <bug-bead>
  ```

## 4. Fix & Re-Verify
1. Claim the bug bead (`bd update <id> --claim`).
2. Add or update a regression test reproducing the defect.
3. Fix the root cause, run `python harness/cli.py verify --bead <id>`, and close with evidence.
