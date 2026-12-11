from __future__ import annotations

import ast
import fnmatch
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

GROUPED_HOOK_EVENTS = {"PreToolUse", "PostToolUse"}
ALL_HOOK_EVENTS = GROUPED_HOOK_EVENTS | {"SessionStart", "PreInvocation", "PostInvocation", "Stop"}
EXCLUDED_PREFIXES = (".harness/", ".beads/", ".git/")
SKIPPED_DIRS = {".git", ".beads", ".harness", "__pycache__", "node_modules", ".venv", "venv"}
JS_IMPORT_RE = re.compile(r"""(?:import\s+(?:[^'"]+\s+from\s+)?|require\s*\(\s*)['"]([^'"]+)['"]""")
MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
MARKER_RE = re.compile(r"\b(FIXME|BUG|XXX|HACK)\b")
CONFLICT_RE = re.compile(r"^(<{7}|={7}|>{7})(\s|$)", re.MULTILINE)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def find_repo_root(start_dir: Path | None = None) -> Path:
    current = (start_dir or Path.cwd()).resolve()
    for candidate in (current, *current.parents):
        if (candidate / ".git").exists() or (candidate / "harness" / "policy.json").exists():
            return candidate
    return current


def to_posix_rel(path: Path, repo_root: Path) -> str:
    try:
        return path.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        return path.as_posix().replace("\\", "/")


def strip_dot_slash(rel_path: str) -> str:
    normalized = rel_path.replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized


def is_excluded_path(rel_path: str) -> bool:
    normalized = strip_dot_slash(rel_path)
    return any(normalized.startswith(prefix) for prefix in EXCLUDED_PREFIXES)


def matches_any_glob(rel_path: str, patterns: list[str]) -> bool:
    normalized = strip_dot_slash(rel_path)
    name = Path(normalized).name
    for pattern in patterns:
        pat = strip_dot_slash(pattern)
        if fnmatch.fnmatch(normalized, pat):
            return True
        if pat.endswith("/*") and normalized.startswith(pat[:-1]):
            return True
        if "/" not in pat and fnmatch.fnmatch(name, pat):
            return True
    return False


def load_policy(repo_root: Path) -> dict[str, Any]:
    with (repo_root / "harness" / "policy.json").open("r", encoding="utf-8") as handle:
        return json.load(handle)


def build_bd_env(repo_root: Path) -> dict[str, str]:
    env = os.environ.copy()
    dolt_home = repo_root / ".harness" / "dolt-home"
    dolt_home.mkdir(parents=True, exist_ok=True)
    env.setdefault("DOLT_ROOT_PATH", str(dolt_home))
    env["PYTHONUTF8"] = "1"
    env["NO_COLOR"] = "1"
    return env


def run_subprocess(
    args: list[str],
    cwd: Path,
    timeout_sec: int = 30,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    started = time.monotonic()
    try:
        done = subprocess.run(
            args,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec,
            env=env,
        )
        return {
            "ok": done.returncode == 0,
            "returncode": done.returncode,
            "stdout": done.stdout,
            "stderr": done.stderr,
            "duration_sec": round(time.monotonic() - started, 3),
            "command": args,
        }
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout if isinstance(exc.stdout, str) else ""
        return {
            "ok": False,
            "returncode": 124,
            "stdout": out,
            "stderr": f"command timed out after {timeout_sec}s",
            "duration_sec": round(time.monotonic() - started, 3),
            "command": args,
        }
    except FileNotFoundError:
        return {
            "ok": False,
            "returncode": 127,
            "stdout": "",
            "stderr": f"executable not found: {args[0]}",
            "duration_sec": round(time.monotonic() - started, 3),
            "command": args,
        }


def run_git(repo_root: Path, git_args: list[str], timeout_sec: int = 20) -> dict[str, Any]:
    return run_subprocess(["git", *git_args], cwd=repo_root, timeout_sec=timeout_sec)


def run_bd(repo_root: Path, bd_args: list[str], timeout_sec: int = 30) -> dict[str, Any]:
    return run_subprocess(["bd", *bd_args], cwd=repo_root, timeout_sec=timeout_sec, env=build_bd_env(repo_root))


def parse_json_output(raw_stdout: str) -> Any:
    stripped = raw_stdout.strip()
    if not stripped:
        return None
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        indices = [i for i in (stripped.find("{"), stripped.find("[")) if i != -1]
        if not indices:
            return None
        try:
            return json.loads(stripped[min(indices):])
        except json.JSONDecodeError:
            return None


def make_finding(code: str, severity: str, message: str, file: str = "", line: int | None = None) -> dict[str, Any]:
    item: dict[str, Any] = {"code": code, "severity": severity, "message": message}
    if file:
        item["file"] = file
    if line is not None:
        item["line"] = line
    return item


def list_all_repo_files(repo_root: Path) -> list[str]:
    res = run_git(repo_root, ["ls-files", "--cached", "--others", "--exclude-standard"])
    if res["ok"]:
        return sorted(
            {
                rel
                for raw in res["stdout"].splitlines()
                if (rel := raw.strip().replace("\\", "/"))
                and not is_excluded_path(rel)
                and (repo_root / rel).is_file()
            }
        )
    collected: list[str] = []
    for root, dirnames, filenames in os.walk(repo_root):
        dirnames[:] = [d for d in dirnames if d not in SKIPPED_DIRS]
        for filename in filenames:
            collected.append(to_posix_rel(Path(root) / filename, repo_root))
    return sorted(collected)


def parse_git_name_lines(stdout: str) -> list[str]:
    return [
        rel
        for raw in stdout.splitlines()
        if (rel := raw.strip().replace("\\", "/")) and not is_excluded_path(rel)
    ]


def collect_changed_files(
    repo_root: Path,
    mode: str = "working",
    diff_ref: str | None = None,
    explicit_files: list[str] | None = None,
) -> list[str]:
    if explicit_files:
        return sorted({strip_dot_slash(f) for f in explicit_files if f.strip()})
    if mode == "all":
        return list_all_repo_files(repo_root)
    if mode == "staged":
        return sorted(set(parse_git_name_lines(run_git(repo_root, ["diff", "--cached", "--name-only", "--diff-filter=ACMRD"])["stdout"])))
    if mode == "diff" and diff_ref:
        return sorted(set(parse_git_name_lines(run_git(repo_root, ["diff", "--name-only", "--diff-filter=ACMRD", diff_ref])["stdout"])))

    changed: set[str] = set()
    for git_args in (
        ["diff", "--name-only", "--diff-filter=ACMRD"],
        ["diff", "--cached", "--name-only", "--diff-filter=ACMRD"],
        ["ls-files", "--others", "--exclude-standard"],
    ):
        res = run_git(repo_root, git_args)
        if res["ok"]:
            changed.update(parse_git_name_lines(res["stdout"]))
    return sorted(changed)


def parse_numstat_total(stdout: str) -> int:
    total = 0
    for line in stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 3 or is_excluded_path(parts[2]):
            continue
        for num in parts[:2]:
            if num.isdigit():
                total += int(num)
    return total


def count_diff_lines(repo_root: Path, mode: str = "working", diff_ref: str | None = None) -> int:
    if mode == "staged":
        commands = [["diff", "--cached", "--numstat"]]
    elif mode == "diff" and diff_ref:
        commands = [["diff", "--numstat", diff_ref]]
    else:
        commands = [["diff", "--numstat"], ["diff", "--cached", "--numstat"]]
    return sum(parse_numstat_total(run_git(repo_root, cmd)["stdout"]) for cmd in commands)


def collect_last_commit_scope(repo_root: Path) -> tuple[list[str], int]:
    names_res = run_git(repo_root, ["diff-tree", "--no-commit-id", "--name-only", "-r", "--root", "HEAD"])
    if not names_res["ok"]:
        return [], 0
    files = sorted(set(parse_git_name_lines(names_res["stdout"])))
    stat_res = run_git(repo_root, ["show", "--numstat", "--format=", "HEAD"])
    lines = parse_numstat_total(stat_res["stdout"]) if stat_res["ok"] else 0
    return files, lines


def compute_workspace_fingerprint(repo_root: Path) -> dict[str, Any]:
    head_res = run_git(repo_root, ["rev-parse", "HEAD"])
    head_sha = head_res["stdout"].strip() if head_res["ok"] else "NO_HEAD"
    branch_res = run_git(repo_root, ["rev-parse", "--abbrev-ref", "HEAD"])
    branch = branch_res["stdout"].strip() if branch_res["ok"] else "UNKNOWN"

    hasher = hashlib.sha256()
    hasher.update(f"HEAD:{head_sha}\n".encode("utf-8"))

    staged_files = parse_git_name_lines(run_git(repo_root, ["diff", "--cached", "--name-only", "--diff-filter=ACMRD"])["stdout"])
    if staged_files:
        staged_diff = run_git(repo_root, ["diff", "--cached", "--", *staged_files])
        hasher.update(b"STAGED:\n")
        hasher.update(staged_diff["stdout"].encode("utf-8", errors="replace"))

    status_res = run_git(repo_root, ["status", "--porcelain", "--untracked-files=all"])
    dirty_files: list[str] = []
    for raw_line in sorted(status_res["stdout"].splitlines()):
        if len(raw_line) < 4:
            continue
        rel = raw_line[3:].strip().strip('"').replace("\\", "/")
        if " -> " in rel:
            rel = rel.split(" -> ", 1)[1]
        if is_excluded_path(rel):
            continue
        dirty_files.append(rel)
        hasher.update(f"STATUS:{raw_line[:2]}:{rel}\n".encode("utf-8"))
        full_path = repo_root / rel
        if full_path.is_file():
            try:
                hasher.update(full_path.read_bytes())
            except OSError:
                hasher.update(b"<unreadable>")
        else:
            hasher.update(b"<deleted>")

    return {
        "head": head_sha,
        "branch": branch,
        "dirty_count": len(dirty_files),
        "dirty_files": sorted(set(dirty_files)),
        "fingerprint": hasher.hexdigest()[:16],
    }


def validate_policy_json(repo_root: Path) -> list[dict[str, Any]]:
    policy_path = repo_root / "harness" / "policy.json"
    if not policy_path.is_file():
        return [make_finding("POLICY_MISSING", "error", "harness/policy.json is missing", "harness/policy.json")]
    try:
        data = load_policy(repo_root)
    except (OSError, json.JSONDecodeError) as exc:
        return [make_finding("POLICY_INVALID_JSON", "error", str(exc), "harness/policy.json")]
    required = {"version", "budgets", "protected_paths", "risk_tiers", "architecture", "verification", "stall"}
    missing = sorted(required - set(data.keys()))
    if missing:
        return [make_finding("POLICY_MISSING_KEYS", "error", f"Missing required policy keys: {', '.join(missing)}", "harness/policy.json")]
    return []


def validate_hook_handler(handler: Any, hook_name: str, event_name: str, hooks_dir: Path) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    if not isinstance(handler, dict):
        return [make_finding("HOOK_HANDLER_TYPE", "error", f"{hook_name}.{event_name} handler must be an object", ".agents/hooks.json")]
    command = handler.get("command")
    if not isinstance(command, str) or not command.strip():
        return [make_finding("HOOK_COMMAND_MISSING", "error", f"{hook_name}.{event_name} handler missing command", ".agents/hooks.json")]
    timeout_val = handler.get("timeout")
    if timeout_val is not None and (not isinstance(timeout_val, int) or timeout_val <= 0):
        issues.append(make_finding("HOOK_TIMEOUT_INVALID", "error", f"{hook_name}.{event_name} timeout must be positive int", ".agents/hooks.json"))
    try:
        tokens = shlex.split(command, posix=True)
    except ValueError:
        tokens = command.split()
    for token in tokens[1:]:
        if token.startswith("-"):
            continue
        if "/" in token or token.endswith((".py", ".sh", ".ps1", ".js", ".mjs")):
            if not (hooks_dir / token).resolve().is_file():
                issues.append(make_finding("HOOK_SCRIPT_MISSING", "error", f"{hook_name}.{event_name} missing script: {token}", ".agents/hooks.json"))
            break
    return issues


def validate_hooks_json(repo_root: Path) -> list[dict[str, Any]]:
    hooks_path = repo_root / ".agents" / "hooks.json"
    if not hooks_path.is_file():
        return []
    try:
        with hooks_path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        return [make_finding("HOOKS_INVALID_JSON", "error", str(exc), ".agents/hooks.json")]
    if not isinstance(data, dict):
        return [make_finding("HOOKS_ROOT_TYPE", "error", "hooks.json root must be an object", ".agents/hooks.json")]

    issues: list[dict[str, Any]] = []
    for hook_name, spec in data.items():
        if not isinstance(spec, dict):
            issues.append(make_finding("HOOK_SPEC_TYPE", "error", f"{hook_name} must be an object", ".agents/hooks.json"))
            continue
        for key, value in spec.items():
            if key == "enabled":
                if not isinstance(value, bool):
                    issues.append(make_finding("HOOK_ENABLED_TYPE", "error", f"{hook_name}.enabled must be boolean", ".agents/hooks.json"))
                continue
            if key not in ALL_HOOK_EVENTS:
                issues.append(make_finding("HOOK_UNKNOWN_EVENT", "error", f"{hook_name} has unknown event {key}", ".agents/hooks.json"))
                continue
            if not isinstance(value, list):
                issues.append(make_finding("HOOK_EVENT_LIST", "error", f"{hook_name}.{key} must be an array", ".agents/hooks.json"))
                continue
            if key in GROUPED_HOOK_EVENTS:
                for group in value:
                    if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                        issues.append(make_finding("HOOK_GROUP_SHAPE", "error", f"{hook_name}.{key} requires matcher and hooks", ".agents/hooks.json"))
                        continue
                    for handler in group["hooks"]:
                        issues.extend(validate_hook_handler(handler, hook_name, key, hooks_path.parent))
            else:
                for handler in value:
                    issues.extend(validate_hook_handler(handler, hook_name, key, hooks_path.parent))
    return issues


def check_agents_md_budget(repo_root: Path, policy: dict[str, Any]) -> list[dict[str, Any]]:
    agents_path = repo_root / "AGENTS.md"
    if not agents_path.is_file():
        return [make_finding("AGENTS_MD_MISSING", "error", "Root AGENTS.md is missing", "AGENTS.md")]
    content = agents_path.read_text(encoding="utf-8", errors="replace")
    budgets = policy.get("budgets", {})
    max_lines = int(budgets.get("agents_md_max_lines", 100))
    max_bytes = int(budgets.get("agents_md_max_bytes", 8192))
    issues: list[dict[str, Any]] = []
    if len(content.splitlines()) > max_lines:
        issues.append(make_finding("AGENTS_MD_LINE_BUDGET", "error", f"AGENTS.md exceeds {max_lines} lines", "AGENTS.md"))
    if len(content.encode("utf-8")) > max_bytes:
        issues.append(make_finding("AGENTS_MD_BYTE_BUDGET", "error", f"AGENTS.md exceeds {max_bytes} bytes", "AGENTS.md"))
    return issues


def check_markdown_links(repo_root: Path, target_files: list[str]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for rel in target_files:
        if not rel.lower().endswith(".md"):
            continue
        full_path = repo_root / rel
        if not full_path.is_file():
            continue
        in_fence = False
        for line_no, line in enumerate(full_path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
            stripped = line.lstrip()
            if stripped.startswith("```") or stripped.startswith("~~~"):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            for match in MD_LINK_RE.finditer(line):
                raw_target = match.group(1).strip().strip("<>")
                if not raw_target or raw_target.startswith(("#", "http://", "https://", "mailto:", "file://")):
                    continue
                clean = raw_target.split("#", 1)[0].split("?", 1)[0]
                if clean and not (full_path.parent / clean).resolve().exists():
                    issues.append(make_finding("BROKEN_DOC_LINK", "error", f"Broken local link: {raw_target}", rel, line_no))
    return issues


def check_secrets_conflicts_and_size(repo_root: Path, policy: dict[str, Any], target_files: list[str]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    max_bytes = int(policy.get("budgets", {}).get("max_file_bytes", 1048576))
    secret_res = [re.compile(pat) for pat in policy.get("secret_patterns", [])]
    for rel in target_files:
        full_path = repo_root / rel
        if not full_path.is_file():
            continue
        size = full_path.stat().st_size
        if size > max_bytes:
            issues.append(make_finding("FILE_TOO_LARGE", "error", f"File size {size} exceeds {max_bytes}", rel))
            continue
        raw = full_path.read_bytes()
        if b"\x00" in raw[:4096]:
            continue
        text = raw.decode("utf-8", errors="replace")
        if CONFLICT_RE.search(text) and not rel.startswith("tests/"):
            issues.append(make_finding("MERGE_CONFLICT_MARKER", "error", "Unresolved merge conflict marker", rel))
        if rel == "harness/policy.json":
            continue
        for regex in secret_res:
            for line_no, line in enumerate(text.splitlines(), start=1):
                if regex.search(line):
                    issues.append(make_finding("SECRET_DETECTED", "error", f"Potential secret matched {regex.pattern}", rel, line_no))
                    break
    return issues


def check_syntax(repo_root: Path, target_files: list[str]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for rel in target_files:
        full_path = repo_root / rel
        if not full_path.is_file():
            continue
        if rel.endswith(".py"):
            try:
                ast.parse(full_path.read_text(encoding="utf-8", errors="replace"), filename=rel)
            except SyntaxError as exc:
                issues.append(make_finding("PYTHON_SYNTAX_ERROR", "error", exc.msg, rel, exc.lineno))
        elif rel.endswith(".json"):
            try:
                with full_path.open("r", encoding="utf-8") as handle:
                    json.load(handle)
            except json.JSONDecodeError as exc:
                issues.append(make_finding("JSON_SYNTAX_ERROR", "error", exc.msg, rel, exc.lineno))
    return issues


def resolve_layer(rel_path: str, layers: list[dict[str, Any]]) -> str | None:
    for layer in layers:
        if matches_any_glob(rel_path, layer.get("paths", [])):
            return str(layer["name"])
    return None


def resolve_python_import(repo_root: Path, source_rel: str, module_name: str | None, level: int) -> str | None:
    pkg_parts = list(Path(source_rel).with_suffix("").parts[:-1])
    if level > 0:
        base = pkg_parts[: max(0, len(pkg_parts) - (level - 1))]
        parts = base + (module_name.split(".") if module_name else [])
    elif module_name:
        parts = module_name.split(".")
    else:
        return None
    if not parts:
        return None
    py_file = Path(*parts).with_suffix(".py")
    if (repo_root / py_file).is_file():
        return py_file.as_posix()
    init_file = Path(*parts) / "__init__.py"
    return init_file.as_posix() if (repo_root / init_file).is_file() else None


def resolve_js_import(repo_root: Path, source_rel: str, specifier: str) -> str | None:
    if not specifier.startswith("."):
        return None
    base = (repo_root / source_rel).parent / specifier
    for suffix in ("", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"):
        candidate = Path(f"{base}{suffix}")
        if candidate.is_file():
            return to_posix_rel(candidate, repo_root)
    for idx in ("index.ts", "index.tsx", "index.js", "index.jsx"):
        candidate = base / idx
        if candidate.is_file():
            return to_posix_rel(candidate, repo_root)
    return None


def check_architecture(repo_root: Path, policy: dict[str, Any], target_files: list[str]) -> list[dict[str, Any]]:
    arch = policy.get("architecture", {})
    layers = arch.get("layers", [])
    allowed_map = arch.get("allowed_imports", {})
    if not layers:
        return []
    issues: list[dict[str, Any]] = []
    for rel in target_files:
        src_layer = resolve_layer(rel, layers)
        full_path = repo_root / rel
        if not src_layer or not full_path.is_file():
            continue
        allowed = set(allowed_map.get(src_layer, []))
        targets: list[tuple[str | None, int]] = []
        if rel.endswith(".py"):
            try:
                tree = ast.parse(full_path.read_text(encoding="utf-8", errors="replace"), filename=rel)
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    targets.extend((resolve_python_import(repo_root, rel, a.name, 0), node.lineno) for a in node.names)
                elif isinstance(node, ast.ImportFrom):
                    resolved = resolve_python_import(repo_root, rel, node.module, node.level)
                    targets.append((resolved, node.lineno))
                    if resolved is None and node.module:
                        for alias in node.names:
                            targets.append((resolve_python_import(repo_root, rel, f"{node.module}.{alias.name}", node.level), node.lineno))
        elif rel.endswith((".js", ".ts", ".jsx", ".tsx", ".mjs", ".cjs")):
            for line_no, line in enumerate(full_path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
                for match in JS_IMPORT_RE.finditer(line):
                    targets.append((resolve_js_import(repo_root, rel, match.group(1)), line_no))
        for target_rel, line_no in targets:
            if not target_rel:
                continue
            target_layer = resolve_layer(target_rel, layers)
            if target_layer and target_layer != src_layer and target_layer not in allowed:
                issues.append(make_finding("ARCH_LAYER_VIOLATION", "error", f"Layer '{src_layer}' cannot import '{target_layer}' ({target_rel})", rel, line_no))
    return issues


def run_guard(
    repo_root: Path,
    mode: str = "all",
    diff_ref: str | None = None,
    explicit_files: list[str] | None = None,
) -> dict[str, Any]:
    findings = validate_policy_json(repo_root)
    if findings:
        return {"passed": False, "mode": mode, "checked_files": 0, "findings": findings}
    policy = load_policy(repo_root)
    files = collect_changed_files(repo_root, mode=mode, diff_ref=diff_ref, explicit_files=explicit_files)
    findings.extend(validate_hooks_json(repo_root))
    findings.extend(check_agents_md_budget(repo_root, policy))
    findings.extend(check_markdown_links(repo_root, files))
    findings.extend(check_secrets_conflicts_and_size(repo_root, policy, files))
    findings.extend(check_syntax(repo_root, files))
    findings.extend(check_architecture(repo_root, policy, files))
    return {
        "passed": not any(item["severity"] == "error" for item in findings),
        "mode": mode,
        "checked_files": len(files),
        "findings": findings,
    }


def classify_risk(changed_files: list[str], diff_lines: int, policy: dict[str, Any]) -> dict[str, Any]:
    tiers = policy.get("risk_tiers", {})
    if not changed_files:
        return {"tier": "T0", "reasons": ["no changed files"], "requires_human_review": False}
    t3_hits = [f for f in changed_files if matches_any_glob(f, tiers.get("T3_globs", []))]
    if t3_hits:
        return {"tier": "T3", "reasons": [f"high-risk paths touched: {', '.join(t3_hits[:5])}"], "requires_human_review": True}
    if all(matches_any_glob(f, tiers.get("T0_globs", [])) for f in changed_files):
        return {"tier": "T0", "reasons": ["documentation or metadata changes only"], "requires_human_review": False}
    t2_reasons: list[str] = []
    t2_hits = [f for f in changed_files if matches_any_glob(f, tiers.get("T2_globs", []))]
    if t2_hits:
        t2_reasons.append(f"structural/config paths touched: {', '.join(t2_hits[:5])}")
    max_files = int(tiers.get("T1_max_files", 5))
    max_lines = int(tiers.get("T1_max_lines", 300))
    if len(changed_files) > max_files:
        t2_reasons.append(f"{len(changed_files)} files exceed T1 limit ({max_files})")
    if diff_lines > max_lines:
        t2_reasons.append(f"{diff_lines} diff lines exceed T1 limit ({max_lines})")
    if t2_reasons:
        return {"tier": "T2", "reasons": t2_reasons, "requires_human_review": False}
    return {"tier": "T1", "reasons": [f"scoped change ({len(changed_files)} files, {diff_lines} lines)"], "requires_human_review": False}


def find_targeted_python_test_commands(repo_root: Path, changed_files: list[str]) -> list[list[str]]:
    tests_dir = repo_root / "tests"
    if not tests_dir.is_dir():
        return []
    direct_files: list[str] = []
    stems: list[str] = []
    for rel in changed_files:
        if not rel.endswith(".py"):
            continue
        p = Path(rel)
        if rel.startswith("tests/") and p.name.startswith("test_") and (repo_root / rel).is_file():
            direct_files.append(rel)
            continue
        stem = p.stem
        if stem and stem != "__init__":
            stems.append(stem)
            candidate = tests_dir / f"test_{stem}.py"
            if candidate.is_file():
                direct_files.append(f"tests/test_{stem}.py")

    if direct_files:
        unique = sorted(set(direct_files))
        return [[sys.executable, "-m", "unittest", "-v", *unique]]

    if stems:
        test_files = sorted(tests_dir.glob("test_*.py"))
        matched_keywords: list[str] = []
        for stem in sorted(set(stems)):
            needle = stem.lower()
            for tf in test_files:
                content = tf.read_text(encoding="utf-8", errors="replace").lower()
                if f"def test_" in content and needle in content:
                    matched_keywords.append(stem)
                    break
        if matched_keywords:
            return [[sys.executable, "-m", "unittest", "discover", "-s", "tests", "-k", matched_keywords[0], "-v"]]
    return []


def detect_test_commands(
    repo_root: Path,
    policy: dict[str, Any],
    tier: str,
    changed_files: list[str] | None = None,
) -> tuple[list[list[str]], str]:
    if tier == "T0":
        return [], "none"
    ver_cfg = policy.get("verification", {})
    if tier == "T1":
        targeted_cfg = ver_cfg.get("targeted_test_commands")
        if isinstance(targeted_cfg, list) and targeted_cfg and targeted_cfg != ["auto"]:
            return [shlex.split(c, posix=True) if isinstance(c, str) else list(c) for c in targeted_cfg], "targeted"
        targeted_py = find_targeted_python_test_commands(repo_root, changed_files or [])
        if targeted_py:
            return targeted_py, "targeted"

    configured = ver_cfg.get("test_commands", ["auto"])
    if configured != ["auto"]:
        return [shlex.split(c, posix=True) if isinstance(c, str) else list(c) for c in configured], "full"

    commands: list[list[str]] = []
    tests_dir = repo_root / "tests"
    if tests_dir.is_dir() and any(tests_dir.glob("test_*.py")):
        commands.append([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"])
    pkg_path = repo_root / "package.json"
    if pkg_path.is_file():
        try:
            pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pkg = {}
        if isinstance(pkg.get("scripts"), dict) and "test" in pkg["scripts"]:
            commands.append(["npm", "test"])
    if any(repo_root.glob("*.sln")) or any(repo_root.glob("*.csproj")):
        commands.append(["dotnet", "test", "--nologo"])
    return commands, ("full" if commands else "none")


def save_evidence_receipt(repo_root: Path, receipt: dict[str, Any], bead_id: str | None = None) -> Path:
    evidence_dir = repo_root / ".harness" / "evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(receipt, indent=2, ensure_ascii=False)
    latest_path = evidence_dir / "latest.json"
    latest_path.write_text(serialized, encoding="utf-8")
    if bead_id:
        safe_id = re.sub(r"[^A-Za-z0-9._-]", "_", bead_id)
        bead_path = evidence_dir / f"{safe_id}.json"
        bead_path.write_text(serialized, encoding="utf-8")
        return bead_path
    return latest_path


def load_evidence_receipt(repo_root: Path, bead_id: str | None = None) -> dict[str, Any] | None:
    evidence_dir = repo_root / ".harness" / "evidence"
    if bead_id:
        safe_id = re.sub(r"[^A-Za-z0-9._-]", "_", bead_id)
        for path in (evidence_dir / f"{safe_id}.json", evidence_dir / "latest.json"):
            if not path.is_file():
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(data, dict) and data.get("bead_id") == bead_id:
                return data
        return None
    latest = evidence_dir / "latest.json"
    if latest.is_file():
        try:
            data = json.loads(latest.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, json.JSONDecodeError):
            return None
    return None


def run_verify(
    repo_root: Path,
    mode: str = "working",
    diff_ref: str | None = None,
    explicit_files: list[str] | None = None,
    bead_id: str | None = None,
) -> dict[str, Any]:
    policy = load_policy(repo_root)
    changed_files = collect_changed_files(repo_root, mode=mode, diff_ref=diff_ref, explicit_files=explicit_files)
    diff_lines = count_diff_lines(repo_root, mode=mode, diff_ref=diff_ref)
    scope = "explicit" if explicit_files else mode
    if not explicit_files and mode == "working" and not changed_files:
        last_files, last_lines = collect_last_commit_scope(repo_root)
        if last_files:
            changed_files = last_files
            diff_lines = last_lines
            scope = "last_commit"

    risk = classify_risk(changed_files, diff_lines, policy)
    tier = risk["tier"]

    guard_files = changed_files if scope in {"explicit", "last_commit"} else None
    guard_result = run_guard(repo_root, mode=mode, diff_ref=diff_ref, explicit_files=guard_files)
    checks: list[dict[str, Any]] = [
        {
            "name": "guard",
            "passed": guard_result["passed"],
            "findings_count": len(guard_result["findings"]),
            "findings": guard_result["findings"],
        }
    ]

    ver_cfg = policy.get("verification", {})
    timeout_sec = int(ver_cfg.get("targeted_test_timeout_sec", 45) if tier == "T1" else ver_cfg.get("full_test_timeout_sec", 120))
    test_commands, test_scope = detect_test_commands(repo_root, policy, tier, changed_files)
    for cmd in test_commands:
        res = run_subprocess(cmd, cwd=repo_root, timeout_sec=timeout_sec, env=build_bd_env(repo_root))
        checks.append(
            {
                "name": " ".join(cmd),
                "passed": res["ok"],
                "returncode": res["returncode"],
                "duration_sec": res["duration_sec"],
                "stdout_tail": res["stdout"][-1200:],
                "stderr_tail": res["stderr"][-1200:],
            }
        )

    if tier in {"T2", "T3"}:
        hunt_res = run_hunt(
            repo_root,
            mode=mode,
            diff_ref=diff_ref,
            explicit_files=guard_files,
            file_beads=False,
            include_beads=False,
            include_hooks=False,
        )
        high_findings = [f for f in hunt_res["findings"] if f["severity"] == "error"]
        checks.append(
            {
                "name": "hunt",
                "passed": len(high_findings) == 0,
                "findings_count": len(hunt_res["findings"]),
                "high_severity_count": len(high_findings),
                "findings": hunt_res["findings"][:20],
            }
        )

    workspace_state = compute_workspace_fingerprint(repo_root)
    receipt: dict[str, Any] = {
        "timestamp": utc_now_iso(),
        "bead_id": bead_id,
        "mode": mode,
        "scope": scope,
        "test_scope": test_scope,
        "tier": tier,
        "risk_reasons": risk["reasons"],
        "requires_human_review": risk["requires_human_review"],
        "passed": all(c["passed"] for c in checks),
        "head": workspace_state["head"],
        "branch": workspace_state["branch"],
        "diff_fingerprint": workspace_state["fingerprint"],
        "verified_files": changed_files,
        "dirty_files_at_verify": workspace_state["dirty_files"],
        "checks": checks,
    }
    receipt_path = save_evidence_receipt(repo_root, receipt, bead_id=bead_id)
    receipt["receipt_path"] = to_posix_rel(receipt_path, repo_root)
    return receipt


def hunt_python_ast(file_path: Path, rel_path: str) -> list[dict[str, Any]]:
    try:
        tree = ast.parse(file_path.read_text(encoding="utf-8", errors="replace"), filename=rel_path)
    except SyntaxError as exc:
        return [make_finding("SYNTAX_ERROR", "error", exc.msg, rel_path, exc.lineno)]

    findings: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            if node.type is None:
                findings.append(make_finding("BARE_EXCEPT", "error", "Bare except catches SystemExit/KeyboardInterrupt", rel_path, node.lineno))
            if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                findings.append(make_finding("SWALLOWED_EXCEPTION", "warning", "Exception handler only contains pass", rel_path, node.lineno))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defaults = list(node.args.defaults) + [d for d in node.args.kw_defaults if d is not None]
            for default in defaults:
                if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                    findings.append(make_finding("MUTABLE_DEFAULT_ARG", "error", f"Mutable default argument in {node.name}", rel_path, node.lineno))
        elif isinstance(node, ast.Call):
            func_name = node.func.id if isinstance(node.func, ast.Name) else (node.func.attr if isinstance(node.func, ast.Attribute) else "")
            if func_name in {"eval", "exec"} and isinstance(node.func, ast.Name):
                findings.append(make_finding("DYNAMIC_CODE_EXEC", "error", f"Unsafe call to {func_name}()", rel_path, node.lineno))
            if func_name in {"run", "Popen", "call", "check_call", "check_output"}:
                kw = {k.arg: k.value for k in node.keywords}
                if isinstance(kw.get("shell"), ast.Constant) and kw["shell"].value is True:
                    findings.append(make_finding("SUBPROCESS_SHELL_TRUE", "error", f"{func_name}() called with shell=True", rel_path, node.lineno))
                if func_name == "run" and "timeout" not in kw and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id == "subprocess":
                    findings.append(make_finding("SUBPROCESS_NO_TIMEOUT", "warning", "subprocess.run() missing timeout argument", rel_path, node.lineno))
            if func_name == "open":
                kw = {k.arg: k.value for k in node.keywords}
                mode_arg: str | None = None
                if isinstance(node.func, ast.Name) and len(node.args) >= 2 and isinstance(node.args[1], ast.Constant):
                    mode_arg = str(node.args[1].value)
                elif isinstance(node.func, ast.Attribute) and len(node.args) >= 1 and isinstance(node.args[0], ast.Constant):
                    mode_arg = str(node.args[0].value)
                elif isinstance(kw.get("mode"), ast.Constant):
                    mode_arg = str(kw["mode"].value)
                if not (mode_arg is not None and "b" in mode_arg) and "encoding" not in kw:
                    findings.append(make_finding("OPEN_MISSING_ENCODING", "warning", "Text open() missing explicit encoding='utf-8'", rel_path, node.lineno))
    return findings


def hunt_text_markers(file_path: Path, rel_path: str) -> list[dict[str, Any]]:
    if rel_path.startswith("tests/") or rel_path.endswith(".md") or rel_path == "harness/core.py":
        return []
    raw = file_path.read_bytes()
    if b"\x00" in raw[:4096]:
        return []
    return [
        make_finding("UNRESOLVED_MARKER", "warning", f"Unresolved {match.group(1)} marker", rel_path, line_no)
        for line_no, line in enumerate(raw.decode("utf-8", errors="replace").splitlines(), start=1)
        if (match := MARKER_RE.search(line))
    ]


def hunt_beads_health(repo_root: Path) -> list[dict[str, Any]]:
    if not (repo_root / ".beads").is_dir():
        return []
    findings: list[dict[str, Any]] = []
    orphan_data = parse_json_output(run_bd(repo_root, ["orphans", "--json"])["stdout"])
    if isinstance(orphan_data, list) and orphan_data:
        findings.append(make_finding("BEADS_ORPHANS", "warning", f"{len(orphan_data)} orphaned bead(s) referenced in commits"))
    stale_data = parse_json_output(run_bd(repo_root, ["stale", "--json"])["stdout"])
    if isinstance(stale_data, list) and stale_data:
        findings.append(make_finding("BEADS_STALE", "warning", f"{len(stale_data)} stale bead(s) detected"))
    return findings


def file_discovered_beads(repo_root: Path, findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not (repo_root / ".beads").is_dir():
        return []
    existing_data = parse_json_output(run_bd(repo_root, ["list", "--status", "open", "--json"])["stdout"]) or []
    existing_titles = {str(item.get("title", "")).strip() for item in existing_data if isinstance(item, dict)}
    created: list[dict[str, Any]] = []
    for item in findings:
        loc = f"{item.get('file', 'workspace')}:{item.get('line', 0)}" if item.get("file") else "workspace"
        title = f"[hunt:{item['code']}] {loc} - {item['message']}"[:180]
        if title in existing_titles:
            continue
        priority = "1" if item["severity"] == "error" else "2"
        res = run_bd(repo_root, ["q", title, "--type", "bug", "--priority", priority, "--labels", "discovered"])
        if res["ok"]:
            bead_id = res["stdout"].strip().splitlines()[-1].strip()
            existing_titles.add(title)
            created.append({"id": bead_id, "title": title})
    return created


def run_hunt(
    repo_root: Path,
    mode: str = "all",
    diff_ref: str | None = None,
    explicit_files: list[str] | None = None,
    file_beads: bool = False,
    include_beads: bool = True,
    include_hooks: bool = True,
) -> dict[str, Any]:
    files = collect_changed_files(repo_root, mode=mode, diff_ref=diff_ref, explicit_files=explicit_files)
    findings: list[dict[str, Any]] = validate_hooks_json(repo_root) if include_hooks else []
    for rel in files:
        full_path = repo_root / rel
        if not full_path.is_file():
            continue
        if rel.endswith(".py"):
            findings.extend(hunt_python_ast(full_path, rel))
        findings.extend(hunt_text_markers(full_path, rel))
    if include_beads:
        findings.extend(hunt_beads_health(repo_root))
    created = file_discovered_beads(repo_root, findings) if file_beads and findings else []
    return {
        "scanned_files": len(files),
        "findings": findings,
        "error_count": sum(1 for f in findings if f["severity"] == "error"),
        "warning_count": sum(1 for f in findings if f["severity"] == "warning"),
        "created_beads": created,
    }


def run_gc(repo_root: Path, apply: bool = False) -> dict[str, Any]:
    policy = load_policy(repo_root)
    ttl_days = int(policy.get("stall", {}).get("state_ttl_days", 7))
    cutoff = time.time() - ttl_days * 86400
    doc_files = [f for f in list_all_repo_files(repo_root) if f == "AGENTS.md" or f.startswith("docs/") or f.startswith(".agents/skills/")]
    doc_issues = check_agents_md_budget(repo_root, policy) + check_markdown_links(repo_root, doc_files)

    stale_state_files: list[str] = []
    removed_files: list[str] = []
    state_dir = repo_root / ".harness" / "state"
    if state_dir.is_dir():
        for item in state_dir.glob("*.json"):
            if item.stat().st_mtime < cutoff:
                rel = to_posix_rel(item, repo_root)
                stale_state_files.append(rel)
                if apply:
                    item.unlink(missing_ok=True)
                    removed_files.append(rel)

    handoff_path = repo_root / ".harness" / "handoff.md"
    stale_handoff = False
    if handoff_path.is_file() and (repo_root / ".beads").is_dir():
        match = re.search(r"^- Active bead:\s*([A-Za-z0-9._-]+)", handoff_path.read_text(encoding="utf-8", errors="replace"), re.MULTILINE)
        if match:
            show_data = parse_json_output(run_bd(repo_root, ["show", match.group(1), "--json"])["stdout"])
            if isinstance(show_data, list) and show_data:
                show_data = show_data[0]
            if isinstance(show_data, dict) and show_data.get("status") == "closed":
                stale_handoff = True
                if apply:
                    handoff_path.unlink(missing_ok=True)
                    removed_files.append(".harness/handoff.md")

    beads_summary: dict[str, Any] = {"available": (repo_root / ".beads").is_dir()}
    if beads_summary["available"]:
        gc_res = run_bd(repo_root, ["gc", "--force"] if apply else ["gc", "--dry-run"])
        beads_summary["gc_ok"] = gc_res["ok"]
        beads_summary["gc_output"] = (gc_res["stdout"] or gc_res["stderr"]).strip()[:800]
        mem_res = run_bd(repo_root, ["memories"])
        beads_summary["memories_ok"] = mem_res["ok"]
        beads_summary["memory_lines"] = len([ln for ln in mem_res["stdout"].splitlines() if ln.strip()])

    return {
        "apply": apply,
        "doc_issues": doc_issues,
        "stale_state_files": stale_state_files,
        "stale_handoff": stale_handoff,
        "removed_files": removed_files,
        "beads": beads_summary,
        "clean": not doc_issues and not stale_state_files and not stale_handoff,
    }


def write_checkpoint(repo_root: Path, bead_id: str | None = None, note: str = "") -> dict[str, Any]:
    state = compute_workspace_fingerprint(repo_root)
    receipt = load_evidence_receipt(repo_root, bead_id=bead_id)
    handoff_dir = repo_root / ".harness"
    handoff_dir.mkdir(parents=True, exist_ok=True)
    evidence_line = (
        f"tier={receipt.get('tier')} passed={receipt.get('passed')} fingerprint={receipt.get('diff_fingerprint')} at={receipt.get('timestamp')}"
        if receipt
        else "none"
    )
    lines = [
        "# Session Handoff Checkpoint",
        "",
        f"- Updated (UTC): {utc_now_iso()}",
        f"- Branch: {state['branch']}",
        f"- HEAD: {state['head']}",
        f"- Dirty files: {state['dirty_count']}",
        f"- Active bead: {bead_id or 'none'}",
        f"- Latest verification: {evidence_line}",
        f"- Note: {note or 'none'}",
        "",
        "## Recovery Steps",
        "1. Run `bd ready --json` or `bd show <active-bead>` to verify task state.",
        "2. Run `python harness/cli.py verify --bead <active-bead>` after resuming edits.",
    ]
    (handoff_dir / "handoff.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"path": ".harness/handoff.md", "bead_id": bead_id, "head": state["head"], "fingerprint": state["fingerprint"]}


def run_recover(repo_root: Path, older_than: str | None = None, dry_run: bool = False) -> dict[str, Any]:
    grace = older_than or str(load_policy(repo_root).get("stall", {}).get("lease_reclaim_grace", "15m"))
    if not (repo_root / ".beads").is_dir():
        return {"beads_initialized": False, "in_progress": [], "reclaimed": None}
    in_progress = parse_json_output(run_bd(repo_root, ["list", "--status", "in_progress", "--json"])["stdout"]) or []
    stale_issues = parse_json_output(run_bd(repo_root, ["stale", "--json"])["stdout"]) or []
    reclaim_out: dict[str, Any] | None = None
    if not dry_run:
        rec_res = run_bd(repo_root, ["reclaim", "--older-than", grace, "--json"])
        reclaim_out = {
            "ok": rec_res["ok"],
            "output": parse_json_output(rec_res["stdout"]) or rec_res["stdout"].strip(),
            "stderr": rec_res["stderr"].strip(),
        }
    return {
        "beads_initialized": True,
        "dry_run": dry_run,
        "grace": grace,
        "in_progress_count": len(in_progress) if isinstance(in_progress, list) else 0,
        "stale_count": len(stale_issues) if isinstance(stale_issues, list) else 0,
        "in_progress": in_progress,
        "reclaimed": reclaim_out,
    }


def install_local_pre_commit_hook(repo_root: Path) -> tuple[bool, str]:
    if os.name != "nt":
        return run_git(repo_root, ["config", "--local", "core.hooksPath", ".githooks"])["ok"], ".githooks"
    hooks_dir = repo_root / ".harness" / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    py_exe = sys.executable.replace("\\", "/")
    hook_script = "\n".join(
        [
            f"#!{py_exe}",
            "import os, subprocess, sys",
            "from pathlib import Path",
            "root = Path(subprocess.check_output(['git', 'rev-parse', '--show-toplevel'], text=True).strip())",
            "dolt_home = root / '.harness' / 'dolt-home'",
            "dolt_home.mkdir(parents=True, exist_ok=True)",
            "env = os.environ.copy()",
            "env.setdefault('DOLT_ROOT_PATH', str(dolt_home))",
            "env['PYTHONUTF8'] = '1'",
            "guard = subprocess.run([sys.executable, str(root / 'harness' / 'cli.py'), 'guard', '--staged'], cwd=str(root), env=env, timeout=30)",
            "if guard.returncode != 0:",
            "    sys.exit(guard.returncode)",
            "if (root / '.beads').is_dir():",
            "    bd = subprocess.run(['bd', 'hooks', 'run', 'pre-commit', *sys.argv[1:]], cwd=str(root), env=env, timeout=60)",
            "    if bd.returncode not in (0, 3):",
            "        sys.exit(bd.returncode)",
            "sys.exit(0)",
            "",
        ]
    )
    (hooks_dir / "pre-commit").write_text(hook_script, encoding="utf-8", newline="\n")
    return run_git(repo_root, ["config", "--local", "core.hooksPath", ".harness/hooks"])["ok"], ".harness/hooks"


def run_setup(repo_root: Path) -> dict[str, Any]:
    hook_ok, hooks_path = install_local_pre_commit_hook(repo_root)
    guard_res = run_guard(repo_root, mode="all")
    beads_ok = (repo_root / ".beads").is_dir()
    bd_version = run_bd(repo_root, ["--version"]) if beads_ok else {"ok": False, "stdout": ""}
    return {
        "ok": hook_ok and guard_res["passed"] and beads_ok and bd_version["ok"],
        "core_hooks_path_configured": hook_ok,
        "hooks_path": hooks_path,
        "beads_initialized": beads_ok,
        "bd_version": bd_version["stdout"].strip(),
        "guard_passed": guard_res["passed"],
        "guard_findings": guard_res["findings"],
    }
