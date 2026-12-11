# Harness Engineering Architecture & Adoption Guide

This document explains the design, trade-offs, and reuse instructions for the workspace Harness Engineering environment. It is **not** auto-loaded into agent context; read only when modifying or adopting the harness.

## Design Principles
1. **Native Antigravity First**: Reuses `AGENTS.md`, `.agents/hooks.json`, progressive `.agents/skills/`, terminal sandbox, and native `invoke_subagent` instead of building a custom agent runtime.
2. **Deterministic Sensors Over LLM Calls**: Guardrails, risk classification, static bug discovery, evidence verification, stall telemetry, and GC run as stdlib-only Python 3.12 scripts with zero external dependencies and zero extra model calls.
3. **Externalized State**: Tasks and dependencies live in `.beads/` (embedded Dolt), verification receipts in `.harness/evidence/`, session handoffs in `.harness/handoff.md`, and per-conversation stall counters in `<artifactDirectoryPath>/scratch/` (fallback `.harness/state/`).

## Component Responsibilities
- [AGENTS.md](../AGENTS.md): Compact project map (`<=100` lines / `<=8 KB`), enforced by `guard` and `gc`.
- [policy.json](../harness/policy.json): Single declarative source for budgets, protected governance paths, command approval/deny patterns, secret regexes, risk tier rules (`T0`–`T3`), architectural layer boundaries, verification runners, and stall thresholds.
- `harness/core.py`: Pure deterministic checks, Git/Beads wrappers (with workspace-local `DOLT_ROOT_PATH=.harness/dolt-home` for sandbox compatibility), workspace diff fingerprinting (excluding `.harness/`, `.beads/`, `.git/`), adaptive verification, AST/text bug hunter, GC, and checkpoint/recovery.
- `harness/cli.py`: Unified CLI (`guard`, `verify`, `hunt`, `gc`, `checkpoint`, `recover`, `setup`).
- `harness/hooks.py` + [.agents/hooks.json](../.agents/hooks.json): Strict protojson camelCase lifecycle handlers (`SessionStart`, `PreToolUse`, `PostToolUse`, `PreInvocation`, `Stop`). All unexpected exceptions fail open cleanly to match Antigravity's hook contract.
- [.githooks/pre-commit](../.githooks/pre-commit): Repo-local Git pre-commit hook enforcing `guard --staged` and chaining `.beads/hooks/pre-commit` with sandbox-safe `DOLT_ROOT_PATH`.

## Adopting in Any Product Repository
1. Copy `harness/`, `.agents/`, `.githooks/`, `.gitattributes`, and adapt `.gitignore` and `AGENTS.md`.
2. Initialize Beads if not yet present: `bd init --prefix <proj> --non-interactive --agents-profile minimal`.
3. Run `python harness/cli.py setup` to activate repo-local `core.hooksPath = .githooks` and verify health.
4. Customize **only** `harness/policy.json` for your product domain:
   - Add domain architectural layers in `architecture.layers` and `architecture.allowed_imports` (supports Python `ast` and JS/TS imports).
   - Adjust `risk_tiers` globs (e.g., `migrations/*`, `src/auth/*`, `infra/*`) and `verification.test_commands` (leave `["auto"]` for auto-detection or list explicit commands).
   - Extend `protected_paths` and `approval_command_patterns` for production/deployment boundaries.

## Key Trade-Offs & Known Limitations
- **Workspace-local Hooks Fail Open**: Per Antigravity IDE's hook contract, workspace `PreToolUse` hooks fail open on runtime crash or timeout; strict schema validation (`guard`) and unit tests mitigate this.
- **Static Import Resolution**: Architectural checks cover standard Python `import`/`from ... import` and relative JS/TS `import`/`require`; dynamic `importlib.import_module` or aliased bundler paths (e.g., `@/foo`) require explicit mapping if used.
- **No Remote Sync Configured**: Embedded Dolt operates locally until a Git/Dolt remote is added (`bd dolt remote add origin <url>`).
- **Windows Sandbox `bd` & Git Hooks**: Antigravity's Windows sandbox restricts writes to `$HOME/.dolt` and blocks MSYS2 `sh.exe`/`env.exe` (`0xC0000022`). Therefore `harness/core.py` automatically sets `DOLT_ROOT_PATH=.harness/dolt-home`, and `python harness/cli.py setup` generates a gitignored native-Python wrapper at `.harness/hooks/pre-commit` on Windows (while Unix/macOS uses `.githooks/pre-commit` directly). Direct manual `bd` commands inside a sandboxed shell should set `DOLT_ROOT_PATH=.harness/dolt-home`.
