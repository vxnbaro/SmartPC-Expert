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
FLAT_HOOK_EVENTS = {"SessionStart", "PreInvocation", "PostInvocation", "Stop"}
ALL_HOOK_EVENTS = GROUPED_HOOK_EVENTS | FLAT_HOOK_EVENTS
FINGERPRINT_EXCLUDED_PREFIXES = (".harness/", ".beads/", ".git/")
SKIPPED_SCAN_DIRS = {".git", ".beads", ".harness", "__pycache__", "node_modules", ".venv", "venv"}
JS_IMPORT_PATTERN = re.compile(
    r"""(?:import\s+(?:[^'"]+\s+from\s+)?|require\s*\(\s*)['"]([^'"]+)['"]"""
)
MARKDOWN_LINK_PATTERN = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
TEXT_MARKER_PATTERN = re.compile(r"\b(FIXME|BUG|XXX|HACK)\b")
CONFLICT_MARKER_PATTERN = re.compile(r"^(<{7}|={7}|>{7})(\s|$)", re.MULTILINE)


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


def matches_any_glob(rel_path: str, patterns: list[str]) -> bool:
    normalized = rel_path.replace("\\", "/").lstrip("./")
    for pattern in patterns:
        pat = pattern.replace("\\", "/").lstrip("./")
        if fnmatch.fnmatch(normalized, pat):
            return True
        if pat.endswith("/*") and normalized.startswith(pat[:-1]):
            return True
        if "/" not in pat and fnmatch.fnmatch(Path(normalized).name, pat):
            return True
    return False


def load_policy(repo_root: Path) -> dict[str, Any]:
    policy_path = repo_root / "harness" / "policy.json"
    with policy_path.open("r", encoding="utf-8") as handle:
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
        completed = subprocess.run(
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
            "ok": completed.returncode == 0,
            "returncode": completed.returncode,
            "stdout": completed.stdout,
            "stderr": completed.stderr,
            "duration_sec": round(time.monotonic() - started, 3),
            "command": args,
        }
    except subprocess.TimeoutExpired as exc:
        return {
            "ok": False,
            "returncode": 124,
            "stdout": exc.stdout or "" if isinstance(exc.stdout, str) else "",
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
    return run_subprocess(
        ["bd", *bd_args],
        cwd=repo_root,
        timeout_sec=timeout_sec,
        env=build_bd_env(repo_root),
    )


def parse_json_output(raw_stdout: str) -> Any:
    stripped = raw_stdout.strip()
    if not stripped:
        return None
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        start_obj = stripped.find("{")
        start_arr = stripped.find("[")
        candidates = [idx for idx in (start_obj, start_arr) if idx != -1]
        if not candidates:
            return None
        try:
            return json.loads(stripped[min(candidates):])
        except json.JSONDecodeError:
            return None


def list_all_repo_files(repo_root: Path) -> list[str]:
    result = run_git(repo_root, ["ls-files", "--cached", "--others", "--exclude-standard"])
    if result["ok"]:
        files = []
        for line in result["stdout"].splitlines():
            rel = line.strip().replace("\\", "/")
            if not rel:
                continue
            if any(rel.startswith(prefix) for prefix in FINGERPRINT_EXCLUDED_PREFIXES):
                continue
            if (repo_root / rel).is_file():
                files.append(rel)
        return sorted(set(files))

    collected: list[str] = []
    for root, dirnames, filenames in os.walk(repo_root):
        dirnames[:] = [d for d in dirnames if d not in SKIPPED_SCAN_DIRS]
        for filename in filenames:
            full = Path(root) / filename
            collected.append(to_posix_rel(full, repo_root))
    return sorted(collected)


def collect_changed_files(
    repo_root: Path,
    mode: str = "working",
    diff_ref: str | None = None,
    explicit_files: list[str] | None = None,
) -> list[str]:
    if explicit_files:
        normalized = [f.replace("\\", "/").lstrip("./") for f in explicit_files if f.strip()]
        return sorted(set(normalized))

    if mode == "all":
        return list_all_repo_files(repo_root)

    if mode == "staged":
        res = run_git(repo_root, ["diff", "--cached", "--name-only", "--diff-filter=ACMR"])
        return sorted({line.strip().replace("\\", "/") for line in res["stdout"].splitlines() if line.strip()})

    if mode == "diff" and diff_ref:
        res = run_git(repo_root, ["diff", "--name-only", "--diff-filter=ACMR", diff_ref])
        return sorted({line.strip().replace("\\", "/") for line in res["stdout"].splitlines() if line.strip()})

    changed: set[str] = set()
    for git_args in (
        ["diff", "--name-only", "--diff-filter=ACMR"],
        ["diff", "--cached", "--name-only", "--diff-filter=ACMR"],
        ["ls-files", "--others", "--exclude-standard"],
    ):
        res = run_git(repo_root, git_args)
        if res["ok"]:
            for line in res["stdout"].splitlines():
                rel = line.strip().replace("\\", "/")
                if rel and not any(rel.startswith(p) for p in FINGERPRINT_EXCLUDED_PREFIXES):
                    changed.add(rel)
    return sorted(changed)


def count_diff_lines(repo_root: Path, mode: str = "working", diff_ref: str | None = None) -> int:
    if mode == "staged":
        commands = [["diff", "--cached", "--numstat"]]
    elif mode == "diff" and diff_ref:
        commands = [["diff", "--numstat", diff_ref]]
    else:
        commands = [["diff", "--numstat"], ["diff", "--cached", "--numstat"]]

    total = 0
    for cmd in commands:
        res = run_git(repo_root, cmd)
        if not res["ok"]:
            continue
        for line in res["stdout"].splitlines():
            parts = line.split("\t")
            if len(parts) < 3:
                continue
            rel = parts[2].replace("\\", "/")
            if any(rel.startswith(prefix) for prefix in FINGERPRINT_EXCLUDED_PREFIXES):
                continue
            for num in parts[:2]:
                if num.isdigit():
                    total += int(num)
    return total


def compute_workspace_fingerprint(repo_root: Path) -> dict[str, Any]:
    head_res = run_git(repo_root, ["rev-parse", "HEAD"])
    head_sha = head_res["stdout"].strip() if head_res["ok"] else "NO_HEAD"
    branch_res = run_git(repo_root, ["rev-parse", "--abbrev-ref", "HEAD"])
    branch = branch_res["stdout"].strip() if branch_res["ok"] else "UNKNOWN"

    hasher = hashlib.sha256()
    hasher.update(f"HEAD:{head_sha}\n".encode("utf-8"))

    status_res = run_git(repo_root, ["status", "--porcelain", "--untracked-files=all"])
    dirty_files: list[str] = []
    for raw_line in sorted(status_res["stdout"].splitlines()):
        if len(raw_line) < 4:
            continue
        rel = raw_line[3:].strip().strip('"').replace("\\", "/")
        if " -> " in rel:
            rel = rel.split(" -> ", 1)[1]
        if any(rel.startswith(prefix) for prefix in FINGERPRINT_EXCLUDED_PREFIXES):
            continue
        dirty_files.append(rel)
        hasher.update(f"STATUS:{raw_line[:2]}:{rel}\n".encode("utf-8"))
        full_path = repo_root / rel
        if full_path.is_file():
            try:
                hasher.update(full_path.read_bytes())
            except OSError:
                hasher.update(b"<unreadable>")

    return {
        "head": head_sha,
        "branch": branch,
        "dirty_count": len(dirty_files),
        "dirty_files": dirty_files,
        "fingerprint": hasher.hexdigest()[:16],
    }


def make_finding(
    code: str,
    severity: str,
    message: str,
    file: str = "",
    line: int | None = None,
) -> dict[str, Any]:
    finding: dict[str, Any] = {
        "code": code,
        "severity": severity,
        "message": message,
    }
    if file:
        finding["file"] = file
    if line is not None:
        finding["line"] = line
    return finding


def validate_policy_json(repo_root: Path) -> list[dict[str, Any]]:
    policy_path = repo_root / "harness" / "policy.json"
    if not policy_path.is_file():
        return [make_finding("POLICY_MISSING", "error", "harness/policy.json is missing", "harness/policy.json")]
    try:
        data = load_policy(repo_root)
    except (OSError, json.JSONDecodeError) as exc:
        return [make_finding("POLICY_INVALID_JSON", "error", str(exc), "harness/policy.json")]

    required_keys = {"version", "budgets", "protected_paths", "risk_tiers", "architecture", "verification", "stall"}
    missing = sorted(required_keys - set(data.keys()))
    if missing:
        return [
            make_finding(
                "POLICY_MISSING_KEYS",
                "error",
                f"Missing required policy keys: {', '.join(missing)}",
                "harness/policy.json",
            )
        ]
    return []


def validate_hook_handler(
    handler: Any,
    hook_name: str,
    event_name: str,
    hooks_dir: Path,
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    if not isinstance(handler, dict):
        return [
            make_finding(
                "HOOK_HANDLER_TYPE",
                "error",
                f"{hook_name}.{event_name} handler must be an object",
                ".agents/hooks.json",
            )
        ]
    command = handler.get("command")
    if not isinstance(command, str) or not command.strip():
        issues.append(
            make_finding(
                "HOOK_COMMAND_MISSING",
                "error",
                f"{hook_name}.{event_name} handler missing non-empty command",
                ".agents/hooks.json",
            )
        )
        return issues

    timeout_val = handler.get("timeout")
    if timeout_val is not None and (not isinstance(timeout_val, int) or timeout_val <= 0):
        issues.append(
            make_finding(
                "HOOK_TIMEOUT_INVALID",
                "error",
                f"{hook_name}.{event_name} timeout must be a positive integer",
                ".agents/hooks.json",
            )
        )

    try:
        tokens = shlex.split(command, posix=True)
    except ValueError:
        tokens = command.split()

    for token in tokens[1:]:
        if token.startswith("-"):
            continue
        if "/" in token or token.endswith((".py", ".sh", ".ps1", ".js", ".mjs")):
            candidate = (hooks_dir / token).resolve()
            if not candidate.is_file():
                issues.append(
                    make_finding(
                        "HOOK_SCRIPT_MISSING",
                        "error",
                        f"{hook_name}.{event_name} references missing script: {token}",
                        ".agents/hooks.json",
                    )
                )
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
    hooks_dir = hooks_path.parent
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
                    if not isinstance(group, dict) or "hooks" not in group or not isinstance(group["hooks"], list):
                        issues.append(
                            make_finding(
                                "HOOK_GROUP_SHAPE",
                                "error",
                                f"{hook_name}.{key} entries must have matcher and hooks array",
                                ".agents/hooks.json",
                            )
                        )
                        continue
                    for handler in group["hooks"]:
                        issues.extend(validate_hook_handler(handler, hook_name, key, hooks_dir))
            else:
                for handler in value:
                    issues.extend(validate_hook_handler(handler, hook_name, key, hooks_dir))
    return issues


def check_agents_md_budget(repo_root: Path, policy: dict[str, Any]) -> list[dict[str, Any]]:
    agents_path = repo_root / "AGENTS.md"
    if not agents_path.is_file():
        return [make_finding("AGENTS_MD_MISSING", "error", "Root AGENTS.md is missing", "AGENTS.md")]
    content = agents_path.read_text(encoding="utf-8", errors="replace")
    line_count = len(content.splitlines())
    byte_count = len(content.encode("utf-8"))
    budgets = policy.get("budgets", {})
    max_lines = int(budgets.get("agents_md_max_lines", 100))
    max_bytes = int(budgets.get("agents_md_max_bytes", 8192))
    issues: list[dict[str, Any]] = []
    if line_count > max_lines:
        issues.append(
            make_finding(
                "AGENTS_MD_LINE_BUDGET",
                "error",
                f"AGENTS.md has {line_count} lines (budget: {max_lines})",
                "AGENTS.md",
            )
        )
    if byte_count > max_bytes:
        issues.append(
            make_finding(
                "AGENTS_MD_BYTE_BUDGET",
                "error",
                f"AGENTS.md is {byte_count} bytes (budget: {max_bytes})",
                "AGENTS.md",
            )
        )
    return issues


def strip_fenced_code_blocks(markdown_text: str) -> list[tuple[int, str]]:
    in_fence = False
    visible_lines: list[tuple[int, str]] = []
    for idx, line in enumerate(markdown_text.splitlines(), start=1):
        stripped = line.lstrip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            continue
        if not in_fence:
            visible_lines.append((idx, line))
    return visible_lines


def check_markdown_links(repo_root: Path, target_files: list[str]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for rel in target_files:
        if not rel.lower().endswith(".md"):
            continue
        full_path = repo_root / rel
        if not full_path.is_file():
            continue
        text = full_path.read_text(encoding="utf-8", errors="replace")
        for line_no, line in strip_fenced_code_blocks(text):
            for match in MARKDOWN_LINK_PATTERN.finditer(line):
                raw_target = match.group(1).strip().strip("<>")
                if not raw_target or raw_target.startswith(("#", "http://", "https://", "mailto:", "file://")):
                    continue
                target_without_anchor = raw_target.split("#", 1)[0].split("?", 1)[0]
                if not target_without_anchor:
                    continue
                resolved = (full_path.parent / target_without_anchor).resolve()
                if not resolved.exists():
                    issues.append(
                        make_finding(
                            "BROKEN_DOC_LINK",
                            "error",
                            f"Broken local link: {raw_target}",
                            rel,
                            line_no,
                        )
                    )
    return issues


def is_binary_bytes(sample: bytes) -> bool:
    return b"\x00" in sample


def check_secrets_conflicts_and_size(
    repo_root: Path,
    policy: dict[str, Any],
    target_files: list[str],
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    max_file_bytes = int(policy.get("budgets", {}).get("max_file_bytes", 1048576))
    secret_regexes = [re.compile(pat) for pat in policy.get("secret_patterns", [])]

    for rel in target_files:
        full_path = repo_root / rel
        if not full_path.is_file():
            continue
        size = full_path.stat().st_size
        if size > max_file_bytes:
            issues.append(
                make_finding(
                    "FILE_TOO_LARGE",
                    "error",
                    f"File size {size} bytes exceeds budget {max_file_bytes}",
                    rel,
                )
            )
            continue

        raw_bytes = full_path.read_bytes()
        if is_binary_bytes(raw_bytes[:4096]):
            continue
        text = raw_bytes.decode("utf-8", errors="replace")

        if CONFLICT_MARKER_PATTERN.search(text) and not rel.startswith("tests/"):
            issues.append(
                make_finding(
                    "MERGE_CONFLICT_MARKER",
                    "error",
                    "Unresolved git merge conflict marker detected",
                    rel,
                )
            )

        if rel == "harness/policy.json":
            continue
        for regex in secret_regexes:
            for line_no, line in enumerate(text.splitlines(), start=1):
                if regex.search(line):
                    issues.append(
                        make_finding(
                            "SECRET_DETECTED",
                            "error",
                            f"Potential hardcoded secret matched pattern {regex.pattern}",
                            rel,
                            line_no,
                        )
                    )
                    break
    return issues


def check_syntax(repo_root: Path, target_files: list[str]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for rel in target_files:
        full_path = repo_root / rel
        if not full_path.is_file():
            continue
        if rel.endswith(".py"):
            source = full_path.read_text(encoding="utf-8", errors="replace")
            try:
                ast.parse(source, filename=rel)
            except SyntaxError as exc:
                issues.append(
                    make_finding("PYTHON_SYNTAX_ERROR", "error", exc.msg, rel, exc.lineno)
                )
        elif rel.endswith(".json"):
            try:
                with full_path.open("r", encoding="utf-8") as handle:
                    json.load(handle)
            except json.JSONDecodeError as exc:
                issues.append(
                    make_finding("JSON_SYNTAX_ERROR", "error", exc.msg, rel, exc.lineno)
                )
    return issues


def resolve_layer(rel_path: str, layers: list[dict[str, Any]]) -> str | None:
    for layer in layers:
        if matches_any_glob(rel_path, layer.get("paths", [])):
            return str(layer["name"])
    return None


def resolve_python_import_target(
    repo_root: Path,
    source_rel: str,
    module_name: str | None,
    level: int,
) -> str | None:
    source_parts = Path(source_rel).with_suffix("").parts
    package_parts = list(source_parts[:-1])
    if level > 0:
        trim = level - 1
        base_parts = package_parts[: max(0, len(package_parts) - trim)]
        mod_parts = module_name.split(".") if module_name else []
        candidate_parts = base_parts + mod_parts
    else:
        if not module_name:
            return None
        candidate_parts = module_name.split(".")

    if not candidate_parts:
        return None
    py_file = Path(*candidate_parts).with_suffix(".py")
    if (repo_root / py_file).is_file():
        return py_file.as_posix()
    init_file = Path(*candidate_parts) / "__init__.py"
    if (repo_root / init_file).is_file():
        return init_file.as_posix()
    return None


def resolve_js_import_target(repo_root: Path, source_rel: str, specifier: str) -> str | None:
    if not specifier.startswith("."):
        return None
    base = (repo_root / source_rel).parent / specifier
    for suffix in ("", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"):
        candidate = Path(f"{base}{suffix}")
        if candidate.is_file():
            return to_posix_rel(candidate, repo_root)
    for index_name in ("index.ts", "index.tsx", "index.js", "index.jsx"):
        candidate = base / index_name
        if candidate.is_file():
            return to_posix_rel(candidate, repo_root)
    return None


def check_architecture(
    repo_root: Path,
    policy: dict[str, Any],
    target_files: list[str],
) -> list[dict[str, Any]]:
    arch = policy.get("architecture", {})
    layers = arch.get("layers", [])
    allowed_map = arch.get("allowed_imports", {})
    if not layers:
        return []

    issues: list[dict[str, Any]] = []
    for rel in target_files:
        source_layer = resolve_layer(rel, layers)
        if not source_layer:
            continue
        allowed_targets = set(allowed_map.get(source_layer, []))
        full_path = repo_root / rel
        if not full_path.is_file():
            continue

        if rel.endswith(".py"):
            source_text = full_path.read_text(encoding="utf-8", errors="replace")
            try:
                tree = ast.parse(source_text, filename=rel)
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                imported_targets: list[tuple[str | None, int]] = []
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        imported_targets.append((resolve_python_import_target(repo_root, rel, alias.name, 0), node.lineno))
                elif isinstance(node, ast.ImportFrom):
                    resolved = resolve_python_import_target(repo_root, rel, node.module, node.level)
                    imported_targets.append((resolved, node.lineno))
                    if resolved is None and node.module:
                        for alias in node.names:
                            nested = f"{node.module}.{alias.name}"
                            imported_targets.append((resolve_python_import_target(repo_root, rel, nested, node.level), node.lineno))
                for target_rel, line_no in imported_targets:
                    if not target_rel:
                        continue
                    target_layer = resolve_layer(target_rel, layers)
                    if target_layer and target_layer != source_layer and target_layer not in allowed_targets:
                        issues.append(
                            make_finding(
                                "ARCH_LAYER_VIOLATION",
                                "error",
                                f"Layer '{source_layer}' cannot import '{target_layer}' ({target_rel})",
                                rel,
                                line_no,
                            )
                        )
        elif rel.endswith((".js", ".ts", ".jsx", ".tsx", ".mjs", ".cjs")):
            text = full_path.read_text(encoding="utf-8", errors="replace")
            for line_no, line in enumerate(text.splitlines(), start=1):
                for match in JS_IMPORT_PATTERN.finditer(line):
                    target_rel = resolve_js_import_target(repo_root, rel, match.group(1))
                    if not target_rel:
                        continue
                    target_layer = resolve_layer(target_rel, layers)
                    if target_layer and target_layer != source_layer and target_layer not in allowed_targets:
                        issues.append(
                            make_finding(
                                "ARCH_LAYER_VIOLATION",
                                "error",
                                f"Layer '{source_layer}' cannot import '{target_layer}' ({target_rel})",
                                rel,
                                line_no,
                            )
                        )
    return issues


def run_guard(
    repo_root: Path,
    mode: str = "all",
    diff_ref: str | None = None,
    explicit_files: list[str] | None = None,
) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []
    findings.extend(validate_policy_json(repo_root))
    if findings:
        return {
            "passed": False,
            "mode": mode,
            "checked_files": 0,
            "findings": findings,
        }

    policy = load_policy(repo_root)
    files = collect_changed_files(repo_root, mode=mode, diff_ref=diff_ref, explicit_files=explicit_files)
    findings.extend(validate_hooks_json(repo_root))
    findings.extend(check_agents_md_budget(repo_root, policy))
    findings.extend(check_markdown_links(repo_root, files))
    findings.extend(check_secrets_conflicts_and_size(repo_root, policy, files))
    findings.extend(check_syntax(repo_root, files))
    findings.extend(check_architecture(repo_root, policy, files))

    has_error = any(item["severity"] == "error" for item in findings)
    return {
        "passed": not has_error,
        "mode": mode,
        "checked_files": len(files),
        "findings": findings,
    }


def classify_risk(changed_files: list[str], diff_lines: int, policy: dict[str, Any]) -> dict[str, Any]:
    tiers = policy.get("risk_tiers", {})
    t0_globs = tiers.get("T0_globs", [])
    t2_globs = tiers.get("T2_globs", [])
    t3_globs = tiers.get("T3_globs", [])
    t1_max_files = int(tiers.get("T1_max_files", 5))
    t1_max_lines = int(tiers.get("T1_max_lines", 300))

    if not changed_files:
        return {"tier": "T0", "reasons": ["no changed files"], "requires_human_review": False}

    t3_hits = [f for f in changed_files if matches_any_glob(f, t3_globs)]
    if t3_hits:
        return {
            "tier": "T3",
            "reasons": [f"high-risk paths touched: {', '.join(t3_hits[:5])}"],
            "requires_human_review": True,
        }

    if all(matches_any_glob(f, t0_globs) for f in changed_files):
        return {
            "tier": "T0",
            "reasons": ["documentation or metadata changes only"],
            "requires_human_review": False,
        }

    t2_reasons: list[str] = []
    t2_hits = [f for f in changed_files if matches_any_glob(f, t2_globs)]
    if t2_hits:
        t2_reasons.append(f"structural/config paths touched: {', '.join(t2_hits[:5])}")
    if len(changed_files) > t1_max_files:
        t2_reasons.append(f"{len(changed_files)} files exceed T1 limit ({t1_max_files})")
    if diff_lines > t1_max_lines:
        t2_reasons.append(f"{diff_lines} diff lines exceed T1 limit ({t1_max_lines})")

    if t2_reasons:
        return {"tier": "T2", "reasons": t2_reasons, "requires_human_review": False}

    return {
        "tier": "T1",
        "reasons": [f"scoped change ({len(changed_files)} files, {diff_lines} lines)"],
        "requires_human_review": False,
    }


def detect_test_commands(
    repo_root: Path,
    policy: dict[str, Any],
    tier: str,
) -> list[list[str]]:
    if tier == "T0":
        return []
    configured = policy.get("verification", {}).get("test_commands", ["auto"])
    if configured != ["auto"]:
        return [shlex.split(cmd, posix=True) if isinstance(cmd, str) else list(cmd) for cmd in configured]

    commands: list[list[str]] = []
    tests_dir = repo_root / "tests"
    if tests_dir.is_dir() and any(tests_dir.glob("test_*.py")):
        commands.append([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"])

    package_json = repo_root / "package.json"
    if package_json.is_file():
        try:
            pkg = json.loads(package_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pkg = {}
        if isinstance(pkg.get("scripts"), dict) and "test" in pkg["scripts"]:
            commands.append(["npm", "test"])

    if any(repo_root.glob("*.sln")) or any(repo_root.glob("*.csproj")):
        commands.append(["dotnet", "test", "--nologo"])

    return commands


def save_evidence_receipt(
    repo_root: Path,
    receipt: dict[str, Any],
    bead_id: str | None = None,
) -> Path:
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
    candidates: list[Path] = []
    if bead_id:
        safe_id = re.sub(r"[^A-Za-z0-9._-]", "_", bead_id)
        candidates.append(evidence_dir / f"{safe_id}.json")
    candidates.append(evidence_dir / "latest.json")
    for path in candidates:
        if path.is_file():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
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
    risk = classify_risk(changed_files, diff_lines, policy)
    tier = risk["tier"]

    guard_result = run_guard(repo_root, mode=mode, diff_ref=diff_ref, explicit_files=explicit_files)
    checks: list[dict[str, Any]] = [
        {
            "name": "guard",
            "passed": guard_result["passed"],
            "findings_count": len(guard_result["findings"]),
            "findings": guard_result["findings"],
        }
    ]

    ver_cfg = policy.get("verification", {})
    timeout_sec = int(
        ver_cfg.get("targeted_test_timeout_sec", 45)
        if tier == "T1"
        else ver_cfg.get("full_test_timeout_sec", 120)
    )
    for cmd in detect_test_commands(repo_root, policy, tier):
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
        hunt_res = run_hunt(repo_root, mode=mode, diff_ref=diff_ref, file_beads=False)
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

    overall_passed = all(c["passed"] for c in checks)
    workspace_state = compute_workspace_fingerprint(repo_root)
    receipt: dict[str, Any] = {
        "timestamp": utc_now_iso(),
        "bead_id": bead_id,
        "mode": mode,
        "tier": tier,
        "risk_reasons": risk["reasons"],
        "requires_human_review": risk["requires_human_review"],
        "passed": overall_passed,
        "head": workspace_state["head"],
        "branch": workspace_state["branch"],
        "diff_fingerprint": workspace_state["fingerprint"],
        "changed_files": changed_files,
        "checks": checks,
    }
    receipt_path = save_evidence_receipt(repo_root, receipt, bead_id=bead_id)
    receipt["receipt_path"] = to_posix_rel(receipt_path, repo_root)
    return receipt


def hunt_python_ast(file_path: Path, rel_path: str) -> list[dict[str, Any]]:
    source = file_path.read_text(encoding="utf-8", errors="replace")
    try:
        tree = ast.parse(source, filename=rel_path)
    except SyntaxError as exc:
        return [make_finding("SYNTAX_ERROR", "error", exc.msg, rel_path, exc.lineno)]

    findings: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            if node.type is None:
                findings.append(
                    make_finding("BARE_EXCEPT", "error", "Bare except catches SystemExit/KeyboardInterrupt", rel_path, node.lineno)
                )
            if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                findings.append(
                    make_finding("SWALLOWED_EXCEPTION", "warning", "Exception handler only contains pass", rel_path, node.lineno)
                )
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            all_defaults = list(node.args.defaults) + [d for d in node.args.kw_defaults if d is not None]
            for default in all_defaults:
                if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                    findings.append(
                        make_finding("MUTABLE_DEFAULT_ARG", "error", f"Mutable default argument in {node.name}", rel_path, node.lineno)
                    )
        elif isinstance(node, ast.Call):
            func_name = ""
            if isinstance(node.func, ast.Name):
                func_name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                func_name = node.func.attr

            if func_name in {"eval", "exec"} and isinstance(node.func, ast.Name):
                findings.append(
                    make_finding("DYNAMIC_CODE_EXEC", "error", f"Unsafe call to {func_name}()", rel_path, node.lineno)
                )

            if func_name in {"run", "Popen", "call", "check_call", "check_output"}:
                kw_names = {kw.arg: kw.value for kw in node.keywords}
                shell_val = kw_names.get("shell")
                if isinstance(shell_val, ast.Constant) and shell_val.value is True:
                    findings.append(
                        make_finding("SUBPROCESS_SHELL_TRUE", "error", f"{func_name}() called with shell=True", rel_path, node.lineno)
                    )
                if func_name == "run" and "timeout" not in kw_names:
                    if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id == "subprocess":
                        findings.append(
                            make_finding("SUBPROCESS_NO_TIMEOUT", "warning", "subprocess.run() missing timeout argument", rel_path, node.lineno)
                        )

            if func_name == "open":
                kw_map = {kw.arg: kw.value for kw in node.keywords}
                mode_arg: str | None = None
                if isinstance(node.func, ast.Name) and len(node.args) >= 2 and isinstance(node.args[1], ast.Constant):
                    mode_arg = str(node.args[1].value)
                elif isinstance(node.func, ast.Attribute) and len(node.args) >= 1 and isinstance(node.args[0], ast.Constant):
                    mode_arg = str(node.args[0].value)
                elif isinstance(kw_map.get("mode"), ast.Constant):
                    mode_arg = str(kw_map["mode"].value)
                is_binary = mode_arg is not None and "b" in mode_arg
                if not is_binary and "encoding" not in kw_map:
                    findings.append(
                        make_finding("OPEN_MISSING_ENCODING", "warning", "Text open() missing explicit encoding='utf-8'", rel_path, node.lineno)
                    )
    return findings


def hunt_text_markers(file_path: Path, rel_path: str) -> list[dict[str, Any]]:
    if rel_path.startswith("tests/") or rel_path.endswith(".md") or rel_path == "harness/core.py":
        return []
    raw_bytes = file_path.read_bytes()
    if is_binary_bytes(raw_bytes[:4096]):
        return []
    findings: list[dict[str, Any]] = []
    for line_no, line in enumerate(raw_bytes.decode("utf-8", errors="replace").splitlines(), start=1):
        match = TEXT_MARKER_PATTERN.search(line)
        if match:
            findings.append(
                make_finding("UNRESOLVED_MARKER", "warning", f"Unresolved {match.group(1)} marker", rel_path, line_no)
            )
    return findings


def hunt_beads_health(repo_root: Path) -> list[dict[str, Any]]:
    if not (repo_root / ".beads").is_dir():
        return []
    findings: list[dict[str, Any]] = []
    orphans = run_bd(repo_root, ["orphans", "--json"])
    orphan_data = parse_json_output(orphans["stdout"])
    if isinstance(orphan_data, list) and orphan_data:
        findings.append(
            make_finding("BEADS_ORPHANS", "warning", f"{len(orphan_data)} orphaned bead(s) referenced in commits but still open")
        )
    stale = run_bd(repo_root, ["stale", "--json"])
    stale_data = parse_json_output(stale["stdout"])
    if isinstance(stale_data, list) and stale_data:
        findings.append(
            make_finding("BEADS_STALE", "warning", f"{len(stale_data)} stale bead(s) detected")
        )
    return findings


def file_discovered_beads(repo_root: Path, findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not (repo_root / ".beads").is_dir():
        return []
    existing_res = run_bd(repo_root, ["list", "--status", "open", "--json"])
    existing_data = parse_json_output(existing_res["stdout"]) or []
    existing_titles = {str(item.get("title", "")).strip() for item in existing_data if isinstance(item, dict)}

    created: list[dict[str, Any]] = []
    for item in findings:
        location = f"{item.get('file', 'workspace')}:{item.get('line', 0)}" if item.get("file") else "workspace"
        title = f"[hunt:{item['code']}] {location} - {item['message']}"[:180]
        if title in existing_titles:
            continue
        priority = "1" if item["severity"] == "error" else "2"
        res = run_bd(
            repo_root,
            ["q", title, "--type", "bug", "--priority", priority, "--labels", "discovered"],
        )
        if res["ok"]:
            bead_id = res["stdout"].strip().splitlines()[-1].strip()
            existing_titles.add(title)
            created.append({"id": bead_id, "title": title})
    return created


def run_hunt(
    repo_root: Path,
    mode: str = "all",
    diff_ref: str | None = None,
    file_beads: bool = False,
) -> dict[str, Any]:
    files = collect_changed_files(repo_root, mode=mode, diff_ref=diff_ref)
    findings: list[dict[str, Any]] = []
    findings.extend(validate_hooks_json(repo_root))
    for rel in files:
        full_path = repo_root / rel
        if not full_path.is_file():
            continue
        if rel.endswith(".py"):
            findings.extend(hunt_python_ast(full_path, rel))
        findings.extend(hunt_text_markers(full_path, rel))
    findings.extend(hunt_beads_health(repo_root))

    created_beads = file_discovered_beads(repo_root, findings) if file_beads and findings else []
    return {
        "scanned_files": len(files),
        "findings": findings,
        "error_count": sum(1 for f in findings if f["severity"] == "error"),
        "warning_count": sum(1 for f in findings if f["severity"] == "warning"),
        "created_beads": created_beads,
    }


def run_gc(repo_root: Path, apply: bool = False) -> dict[str, Any]:
    policy = load_policy(repo_root)
    ttl_days = int(policy.get("stall", {}).get("state_ttl_days", 7))
    cutoff_epoch = time.time() - ttl_days * 86400

    doc_files = [
        f for f in list_all_repo_files(repo_root)
        if f == "AGENTS.md" or f.startswith("docs/") or f.startswith(".agents/skills/")
    ]
    doc_issues = check_agents_md_budget(repo_root, policy) + check_markdown_links(repo_root, doc_files)

    stale_state_files: list[str] = []
    removed_files: list[str] = []
    state_dir = repo_root / ".harness" / "state"
    if state_dir.is_dir():
        for item in state_dir.glob("*.json"):
            if item.stat().st_mtime < cutoff_epoch:
                rel = to_posix_rel(item, repo_root)
                stale_state_files.append(rel)
                if apply:
                    item.unlink(missing_ok=True)
                    removed_files.append(rel)

    handoff_path = repo_root / ".harness" / "handoff.md"
    stale_handoff = False
    if handoff_path.is_file() and (repo_root / ".beads").is_dir():
        handoff_text = handoff_path.read_text(encoding="utf-8", errors="replace")
        bead_match = re.search(r"^- Active bead:\s*([A-Za-z0-9._-]+)", handoff_text, re.MULTILINE)
        if bead_match:
            bead_id = bead_match.group(1)
            show_res = run_bd(repo_root, ["show", bead_id, "--json"])
            show_data = parse_json_output(show_res["stdout"])
            if isinstance(show_data, list) and show_data:
                show_data = show_data[0]
            if isinstance(show_data, dict) and show_data.get("status") == "closed":
                stale_handoff = True
                if apply:
                    handoff_path.unlink(missing_ok=True)
                    removed_files.append(".harness/handoff.md")

    beads_summary: dict[str, Any] = {"available": (repo_root / ".beads").is_dir()}
    if beads_summary["available"]:
        gc_args = ["gc", "--force"] if apply else ["gc", "--dry-run"]
        gc_res = run_bd(repo_root, gc_args)
        beads_summary["gc_ok"] = gc_res["ok"]
        beads_summary["gc_output"] = (gc_res["stdout"] or gc_res["stderr"]).strip()[:800]
        mem_res = run_bd(repo_root, ["memories"])
        beads_summary["memories_ok"] = mem_res["ok"]
        mem_lines = [ln for ln in mem_res["stdout"].splitlines() if ln.strip()]
        beads_summary["memory_lines"] = len(mem_lines)

    return {
        "apply": apply,
        "doc_issues": doc_issues,
        "stale_state_files": stale_state_files,
        "stale_handoff": stale_handoff,
        "removed_files": removed_files,
        "beads": beads_summary,
        "clean": len(doc_issues) == 0 and not stale_state_files and not stale_handoff,
    }


def write_checkpoint(
    repo_root: Path,
    bead_id: str | None = None,
    note: str = "",
) -> dict[str, Any]:
    state = compute_workspace_fingerprint(repo_root)
    receipt = load_evidence_receipt(repo_root, bead_id=bead_id)
    handoff_dir = repo_root / ".harness"
    handoff_dir.mkdir(parents=True, exist_ok=True)
    handoff_path = handoff_dir / "handoff.md"

    evidence_line = "none"
    if receipt:
        evidence_line = (
            f"tier={receipt.get('tier')} passed={receipt.get('passed')} "
            f"fingerprint={receipt.get('diff_fingerprint')} at={receipt.get('timestamp')}"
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
        "2. Run `python harness/cli.py verify` after resuming edits.",
    ]
    handoff_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {
        "path": ".harness/handoff.md",
        "bead_id": bead_id,
        "head": state["head"],
        "fingerprint": state["fingerprint"],
    }


def run_recover(
    repo_root: Path,
    older_than: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    policy = load_policy(repo_root)
    grace = older_than or str(policy.get("stall", {}).get("lease_reclaim_grace", "15m"))
    if not (repo_root / ".beads").is_dir():
        return {"beads_initialized": False, "in_progress": [], "reclaimed": None}

    in_prog_res = run_bd(repo_root, ["list", "--status", "in_progress", "--json"])
    in_progress = parse_json_output(in_prog_res["stdout"]) or []
    stale_res = run_bd(repo_root, ["stale", "--json"])
    stale_issues = parse_json_output(stale_res["stdout"]) or []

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
        res = run_git(repo_root, ["config", "--local", "core.hooksPath", ".githooks"])
        return res["ok"], ".githooks"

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
    hook_path = hooks_dir / "pre-commit"
    hook_path.write_text(hook_script, encoding="utf-8", newline="\n")
    res = run_git(repo_root, ["config", "--local", "core.hooksPath", ".harness/hooks"])
    return res["ok"], ".harness/hooks"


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
