# Harness Engineering Architecture & Adoption Guide

This document explains the design, enforcement boundaries, trade-offs, and reuse instructions for the workspace Harness Engineering environment. It is **not** auto-loaded into agent context; read only when modifying or adopting the harness.

## Design Principles
1. **Native Antigravity First**: Reuses `AGENTS.md`, `.agents/hooks.json`, terminal sandbox, and native `invoke_subagent` instead of building a custom agent runtime or redundant workspace skills.
2. **Deterministic Sensors Over LLM Calls**: Guardrails, risk classification, static bug discovery, evidence verification, stall blocking, and GC run as stdlib-only Python 3.12 scripts with zero external dependencies and zero extra model calls.
3. **Externalized State**: Tasks and dependencies live in `.beads/` (embedded Dolt), per-bead verification receipts in `.harness/evidence/`, session handoffs in `.harness/handoff.md`, and error-only stall counters in `<artifactDirectoryPath>/scratch/` (fallback `.harness/state/`).

## Component Responsibilities
- [AGENTS.md](../AGENTS.md): Minimal project map (`<=100` lines / `<=8 KB`), enforced by `guard` and `gc`.
- [policy.json](../harness/policy.json): Single declarative source for budgets, protected governance paths, command approval/deny rules, secret regexes, risk tiers (`T0`–`T3`), architectural layer boundaries, targeted/full verification commands, and stall thresholds.
- `harness/core.py`: Deterministic guardrails, staged+working-tree diff fingerprinting (excluding `.harness/`, `.beads/`, `.git/`), deleted-file and clean-tree last-commit risk classification, T1 targeted vs T2/T3 full verification, per-bead receipt binding, AST/text `hunt`, `gc`, `checkpoint`, `recover`, and `setup`.
- `harness/cli.py`: Unified CLI (`guard`, `verify`, `hunt`, `gc`, `checkpoint`, `recover`, `setup`).
- `harness/hooks.py` + [.agents/hooks.json](../.agents/hooks.json): Strict protojson camelCase handlers invoked via `python -S` with lazy `core` loading for `SessionStart`, `PreToolUse`, `PostToolUse`, and `Stop`.
- [.githooks/pre-commit](../.githooks/pre-commit): Repo-local Git pre-commit hook enforcing `guard --staged` and chaining `.beads/hooks/pre-commit`. On Windows, `setup` generates a gitignored native-Python wrapper at `.harness/hooks/pre-commit` to avoid MSYS2 sandbox crashes (`0xC0000022`).

## Enforcement Boundary Matrix

| Control | Mechanism | Fail Behavior | Notes |
| :--- | :--- | :--- | :--- |
| Protected harness files & outside-workspace writes | `PreToolUse` (`force_ask`) | Internal Python/policy error -> `force_ask` (fail-safe); OS crash/timeout -> fail-open | Covers `edit_file`, `write_file`, `apply_edits`, and shell write commands |
| Prohibited destructive commands | `PreToolUse` (`deny`) | Same as above | Regex-based shell inspection; not a full shell AST |
| High-risk commands (`git push`, `--no-verify`, `bd delete`, `--force`/`-f`) | `PreToolUse` (`force_ask`) | Same as above | Parses multi-segment commands and global `bd` flags |
| Evidence-bound `bd close` (per-bead, scope coverage, staged+working hash, T3 approval) | `PreToolUse` (`deny` / `force_ask`) | Same as above | Prevents scope downgrade, cross-bead hijack, and clean-tree `T0` bypass |
| Repeat-failure & edit-thrash Stall Guard | `PostToolUse` + `PreToolUse` (`deny`) | Fail-open on error | Zero writes on clean calls; blocks on threshold then resets counter |
| Staged secrets, syntax, schema, layer imports | Git `pre-commit` (`guard --staged`) | Fail-closed (blocks commit) | Bypassable only with `--no-verify`, which is gated by `PreToolUse` (`force_ask`) |
| Single-agent delegation, `bd heartbeat`, `bd remember` | Procedural (`AGENTS.md`) | Advisory | Relies on agent adherence rather than hard hooks |

## Adopting in Any Product Repository
1. Copy `harness/`, `.agents/hooks.json`, `.githooks/`, `.gitattributes`, and adapt `.gitignore` and `AGENTS.md`.
2. Initialize Beads if not yet present: `bd init --prefix <proj> --non-interactive --agents-profile minimal`.
3. Run `python harness/cli.py setup` to configure local Git hooks and validate repository health.
4. Customize **only** `harness/policy.json` for your product domain:
   - Declare domain architectural layers in `architecture.layers` and `architecture.allowed_imports` (supports Python `ast` and relative JS/TS imports).
   - Adjust `risk_tiers` globs and `verification.targeted_test_commands` / `verification.test_commands` (or keep `["auto"]`).
   - Extend `protected_paths` and `approval_command_patterns` for production/deployment boundaries.

## Key Trade-Offs & Remaining Limitations
- **Workspace Hook Runtime Fail-Open**: Per Antigravity IDE's hook specification, if the `python` process crashes, times out, or is missing, workspace `PreToolUse` hooks fail open. Internal exceptions inside `hooks.py` are caught and escalated to `force_ask`, and `guard` validates `.agents/hooks.json` syntax and script paths, but OS-level fail-closed enforcement requires organization-level hooks.
- **Static Import & Shell Inspection Limits**: Layer checks cover Python `import`/`from` and relative JS/TS `import`/`require` (not dynamic `importlib` or aliased bundler paths). Shell command protection uses tokenized `bd` parsing plus regex mutator detection rather than a full shell parser.
- **Local Embedded Dolt**: Beads operates locally until a Git/Dolt remote is configured (`bd dolt remote add origin <url>`). Direct manual `bd` invocations inside Windows sandboxes require `DOLT_ROOT_PATH=.harness/dolt-home`.
