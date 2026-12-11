from __future__ import annotations

import fnmatch
import json
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT_FALLBACK = Path(__file__).resolve().parent.parent
if str(REPO_ROOT_FALLBACK) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT_FALLBACK))

SHELL_WRITE_RE = re.compile(
    r"(?:>|>>|\b(?:rm|del|erase|mv|cp|tee|remove-item|set-content|out-file|add-content|new-item|copy-item|rename-item|move-item)\b|\bsed\s+-i\b|\b(?:python|python3|py|node|pwsh|powershell)\b[^\n]*\s(?:-c|-e|-command|-encodedcommand|-enc)\b)",
    re.IGNORECASE,
)
BD_VALUE_FLAGS = {"--actor", "--database", "--db", "-C", "--directory", "--dolt-auto-commit", "--mem-profile"}
BD_BOOL_FLAGS = {
    "--cpu-profile",
    "--global",
    "--ignore-schema-skew",
    "--json",
    "--no-color",
    "-q",
    "--quiet",
    "--readonly",
    "--sandbox",
    "-v",
    "--verbose",
    "-V",
    "--version",
}
MCP_MUTATING_TOOLS = {"apply_edits", "run_checks"}


def configure_stdio() -> None:
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def read_stdin_payload() -> dict[str, Any]:
    raw = sys.stdin.read().lstrip("\ufeff").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


def find_repo_root_fast(start_dir: Path) -> Path:
    current = start_dir.resolve()
    for candidate in (current, *current.parents):
        if (candidate / ".git").exists() or (candidate / "harness" / "policy.json").exists():
            return candidate
    return current


def resolve_repo_root(payload: dict[str, Any]) -> Path:
    workspace_paths = payload.get("workspacePaths")
    if isinstance(workspace_paths, list) and workspace_paths:
        candidate = Path(str(workspace_paths[0]))
        if candidate.exists():
            return find_repo_root_fast(candidate)
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd:
        candidate = Path(cwd)
        if candidate.exists():
            return find_repo_root_fast(candidate)
    return find_repo_root_fast(REPO_ROOT_FALLBACK)


def load_policy_fast(repo_root: Path) -> dict[str, Any]:
    with (repo_root / "harness" / "policy.json").open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("policy.json root must be an object")
    return data


def strip_dot_slash(rel_path: str) -> str:
    normalized = rel_path.replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized


def matches_any_glob_fast(rel_path: str, patterns: list[str]) -> bool:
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


def to_posix_rel_fast(path: Path, repo_root: Path) -> str:
    try:
        return path.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        return path.as_posix().replace("\\", "/")


def default_hook_state() -> dict[str, Any]:
    return {"repeat_signature": "", "repeat_count": 0, "file_thrash": {}, "updated_at": 0}


def resolve_state_file(payload: dict[str, Any], repo_root: Path, create_dir: bool = False) -> Path:
    conv_id = re.sub(r"[^A-Za-z0-9._-]", "_", str(payload.get("conversationId") or "default"))
    artifact_dir = payload.get("artifactDirectoryPath")
    if isinstance(artifact_dir, str) and artifact_dir.strip():
        scratch = Path(artifact_dir) / "scratch"
        if not create_dir:
            return scratch / f".harness_state_{conv_id}.json"
        try:
            scratch.mkdir(parents=True, exist_ok=True)
            return scratch / f".harness_state_{conv_id}.json"
        except OSError:
            scratch = repo_root / ".harness" / "state"
    fallback_dir = repo_root / ".harness" / "state"
    if create_dir:
        fallback_dir.mkdir(parents=True, exist_ok=True)
    return fallback_dir / f"{conv_id}.json"


def load_hook_state(state_path: Path) -> dict[str, Any]:
    if not state_path.is_file():
        return default_hook_state()
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, json.JSONDecodeError):
        return default_hook_state()
    return default_hook_state()


def save_hook_state(state_path: Path, state: dict[str, Any]) -> None:
    if int(state.get("repeat_count", 0)) == 0 and not state.get("file_thrash"):
        state_path.unlink(missing_ok=True)
        return
    state["updated_at"] = int(time.time())
    state_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = state_path.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp_path.replace(state_path)


def split_shell_segments(command_line: str) -> list[str]:
    segments: list[str] = []
    current: list[str] = []
    quote: str | None = None
    idx = 0
    length = len(command_line)
    while idx < length:
        ch = command_line[idx]
        if quote:
            current.append(ch)
            if ch == quote and (idx == 0 or command_line[idx - 1] != "\\"):
                quote = None
            idx += 1
            continue
        if ch in {"'", '"'}:
            quote = ch
            current.append(ch)
            idx += 1
            continue
        if ch in {";", "\n", "\r"}:
            part = "".join(current).strip()
            if part:
                segments.append(part)
            current = []
            idx += 1
            continue
        if ch in {"&", "|"} and idx + 1 < length and command_line[idx + 1] == ch:
            part = "".join(current).strip()
            if part:
                segments.append(part)
            current = []
            idx += 2
            continue
        current.append(ch)
        idx += 1
    tail = "".join(current).strip()
    if tail:
        segments.append(tail)
    return segments


def parse_bd_segment(segment: str) -> tuple[str, list[str]] | None:
    try:
        tokens = shlex.split(segment, posix=True)
    except ValueError:
        tokens = segment.split()
    if not tokens:
        return None
    idx = 0
    while idx < len(tokens) and ("=" in tokens[idx] or tokens[idx].startswith("$env:")):
        idx += 1
    if idx >= len(tokens):
        return None
    exe = Path(tokens[idx]).name.lower()
    if exe not in {"bd", "bd.exe"}:
        return None
    idx += 1
    while idx < len(tokens):
        tok = tokens[idx]
        if tok in BD_VALUE_FLAGS:
            idx += 2
            continue
        if any(tok.startswith(f"{flag}=") for flag in BD_VALUE_FLAGS):
            idx += 1
            continue
        if tok in BD_BOOL_FLAGS:
            idx += 1
            continue
        if tok.startswith("-"):
            idx += 1
            continue
        return tok.lower(), tokens[idx + 1 :]
    return None


def parse_bd_close_args(args: list[str]) -> dict[str, Any]:
    has_force = False
    has_reason = False
    bead_ids: list[str] = []
    idx = 0
    while idx < len(args):
        tok = args[idx]
        if tok in {"--force", "-f"}:
            has_force = True
            idx += 1
            continue
        if tok in {"--reason", "-r"}:
            if idx + 1 < len(args) and args[idx + 1].strip():
                has_reason = True
            idx += 2
            continue
        if tok.startswith("--reason=") or tok.startswith("-r="):
            if tok.split("=", 1)[1].strip():
                has_reason = True
            idx += 1
            continue
        if tok in {"--if-revision"}:
            idx += 2
            continue
        if tok.startswith("-"):
            idx += 1
            continue
        bead_ids.append(tok)
        idx += 1
    return {"has_force": has_force, "has_reason": has_reason, "bead_ids": bead_ids}


def check_bd_commands(command_line: str, repo_root: Path) -> dict[str, str] | None:
    t3_approval_bead: str | None = None
    current_state: dict[str, Any] | None = None

    for segment in split_shell_segments(command_line):
        parsed = parse_bd_segment(segment)
        if not parsed:
            continue
        subcmd, sub_args = parsed
        if subcmd == "delete":
            return {"decision": "force_ask", "reason": "Human oversight boundary: 'bd delete' requires explicit human approval."}
        if subcmd == "gc" and any(tok in {"--force", "-f"} for tok in sub_args):
            return {"decision": "force_ask", "reason": "Human oversight boundary: 'bd gc --force' requires explicit human approval."}
        if subcmd not in {"close", "done"}:
            continue

        info = parse_bd_close_args(sub_args)
        if info["has_force"]:
            return {"decision": "force_ask", "reason": "Human oversight boundary: force-closing a bead requires explicit human approval."}
        if not info["has_reason"]:
            return {"decision": "deny", "reason": "Evidence gate: pass --reason with concrete verification summary when closing a bead."}
        if not info["bead_ids"]:
            return {"decision": "deny", "reason": "Evidence gate: pass an explicit bead ID when closing a bead."}

        from harness import core

        if current_state is None:
            current_state = core.compute_workspace_fingerprint(repo_root)
        current_dirty = set(current_state["dirty_files"])

        for bead_id in info["bead_ids"]:
            receipt = core.load_evidence_receipt(repo_root, bead_id=bead_id)
            if not receipt:
                return {
                    "decision": "deny",
                    "reason": f"Evidence gate: missing verification receipt bound to '{bead_id}'. Run 'python harness/cli.py verify --bead {bead_id}' before closing.",
                }
            if not receipt.get("passed"):
                return {
                    "decision": "deny",
                    "reason": f"Evidence gate: verification receipt for '{bead_id}' did not pass. Fix failures and re-run verify.",
                }
            if receipt.get("diff_fingerprint") != current_state["fingerprint"]:
                return {
                    "decision": "deny",
                    "reason": f"Evidence gate: verification receipt for '{bead_id}' is stale (workspace changed). Re-run 'python harness/cli.py verify --bead {bead_id}'.",
                }
            verified_files = set(receipt.get("verified_files", receipt.get("changed_files", [])))
            uncovered = sorted(current_dirty - verified_files)
            if uncovered:
                return {
                    "decision": "deny",
                    "reason": f"Evidence gate: receipt for '{bead_id}' does not cover dirty file(s): {', '.join(uncovered[:5])}. Re-run 'python harness/cli.py verify --bead {bead_id}'.",
                }
            if receipt.get("tier") == "T3" or receipt.get("requires_human_review"):
                t3_approval_bead = bead_id

    if t3_approval_bead:
        return {
            "decision": "force_ask",
            "reason": f"Human oversight boundary: closing T3 high-risk bead '{t3_approval_bead}' requires explicit human approval.",
        }
    return None


def extract_target_paths(tool_name: str, args: dict[str, Any]) -> list[str]:
    paths: list[str] = []
    if tool_name in {"edit_file", "write_file"}:
        val = args.get("Path") or args.get("path")
        if isinstance(val, str) and val.strip():
            paths.append(val)
    elif tool_name == "call_mcp_tool" or tool_name.endswith("apply_edits"):
        nested_tool = str(args.get("ToolName") or "")
        mcp_args = args.get("Arguments") if isinstance(args.get("Arguments"), dict) else args
        if tool_name.endswith("apply_edits") or nested_tool == "apply_edits":
            edits = mcp_args.get("edits") if isinstance(mcp_args, dict) else None
            if isinstance(edits, str):
                try:
                    edits = json.loads(edits)
                except json.JSONDecodeError:
                    edits = []
            if isinstance(edits, list):
                for entry in edits:
                    if isinstance(entry, dict) and isinstance(entry.get("path"), str):
                        paths.append(entry["path"])
    return paths


def extract_command_strings(tool_name: str, args: dict[str, Any]) -> list[str]:
    commands: list[str] = []
    if tool_name == "run_command":
        cmd = args.get("CommandLine") or args.get("command")
        if isinstance(cmd, str) and cmd.strip():
            commands.append(cmd)
    elif tool_name == "call_mcp_tool" or tool_name.endswith("run_checks"):
        nested_tool = str(args.get("ToolName") or "")
        mcp_args = args.get("Arguments") if isinstance(args.get("Arguments"), dict) else args
        if tool_name.endswith("run_checks") or nested_tool == "run_checks":
            raw_cmds = mcp_args.get("commands") if isinstance(mcp_args, dict) else None
            if isinstance(raw_cmds, list):
                for item in raw_cmds:
                    if isinstance(item, dict) and isinstance(item.get("command"), str):
                        commands.append(item["command"])
                    elif isinstance(item, str):
                        commands.append(item)
    return commands


def is_outside_workspace(raw_path: str, repo_root: Path, artifact_dir: str | None) -> bool:
    candidate = Path(raw_path)
    resolved = candidate.resolve() if candidate.is_absolute() else (repo_root / candidate).resolve()
    root_resolved = repo_root.resolve()
    if resolved == root_resolved or root_resolved in resolved.parents:
        return False
    if artifact_dir:
        art_resolved = Path(artifact_dir).resolve()
        if resolved == art_resolved or art_resolved in resolved.parents:
            return False
    return True


def build_tool_signature(tool_name: str, args: dict[str, Any]) -> tuple[str, str]:
    if tool_name == "run_command":
        return f"run_command:{str(args.get('CommandLine') or '').strip()[:160]}", ""
    if tool_name in {"edit_file", "write_file"}:
        target = str(args.get("Path") or "").replace("\\", "/")
        return f"{tool_name}:{target}", target
    return f"{tool_name}:other", ""


def check_stall_guard(payload: dict[str, Any], repo_root: Path, policy: dict[str, Any], tool_name: str, args: dict[str, Any]) -> dict[str, str] | None:
    state_path = resolve_state_file(payload, repo_root, create_dir=False)
    if not state_path.is_file():
        return None
    state = load_hook_state(state_path)
    stall_cfg = policy.get("stall", {})
    max_repeat = int(stall_cfg.get("max_repeat_failures", 3))
    max_thrash = int(stall_cfg.get("max_file_thrash", 4))
    signature, target_file = build_tool_signature(tool_name, args)

    repeat_count = int(state.get("repeat_count", 0))
    if state.get("repeat_signature") == signature and repeat_count >= max_repeat:
        state["repeat_count"] = 0
        state["repeat_signature"] = ""
        save_hook_state(state_path, state)
        return {
            "decision": "deny",
            "reason": f"[Harness Stall Guard] Blocked repeated failure ({repeat_count}x) on '{signature}'. Diagnose root cause or change approach before retrying.",
        }

    thrash_map = state.get("file_thrash") if isinstance(state.get("file_thrash"), dict) else {}
    if target_file and int(thrash_map.get(target_file, 0)) >= max_thrash:
        count = int(thrash_map.pop(target_file, 0))
        state["file_thrash"] = thrash_map
        save_hook_state(state_path, state)
        return {
            "decision": "deny",
            "reason": f"[Harness Stall Guard] Blocked edit thrashing ({count}x failures) on '{target_file}'. Inspect the file and root cause before editing again.",
        }
    return None


def handle_pre_tool(payload: dict[str, Any], repo_root: Path) -> dict[str, Any]:
    tool_call = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
    tool_name = str(tool_call.get("name") or "")
    args = tool_call.get("args") if isinstance(tool_call.get("args"), dict) else {}

    if tool_name == "call_mcp_tool" and str(args.get("ToolName") or "") not in MCP_MUTATING_TOOLS:
        return {"decision": "allow"}

    policy = load_policy_fast(repo_root)
    protected_paths = policy.get("protected_paths", [])
    artifact_dir = payload.get("artifactDirectoryPath")
    artifact_dir_str = str(artifact_dir) if isinstance(artifact_dir, str) else None

    for raw_path in extract_target_paths(tool_name, args):
        if is_outside_workspace(raw_path, repo_root, artifact_dir_str):
            return {"decision": "force_ask", "reason": f"Human oversight boundary: target path '{raw_path}' is outside the workspace."}
        rel_path = to_posix_rel_fast(Path(raw_path) if Path(raw_path).is_absolute() else (repo_root / raw_path), repo_root)
        if matches_any_glob_fast(rel_path, protected_paths):
            return {"decision": "force_ask", "reason": f"Human oversight boundary: '{rel_path}' is a protected harness governance file."}

    deny_patterns = [re.compile(pat, re.IGNORECASE) for pat in policy.get("deny_command_patterns", [])]
    approval_patterns = [re.compile(pat, re.IGNORECASE) for pat in policy.get("approval_command_patterns", [])]

    for cmd in extract_command_strings(tool_name, args):
        for pattern in deny_patterns:
            if pattern.search(cmd):
                return {"decision": "deny", "reason": f"Blocked prohibited command matching policy rule: {pattern.pattern}"}

        if SHELL_WRITE_RE.search(cmd):
            normalized_cmd = cmd.replace("\\", "/").lower()
            for prot in protected_paths:
                bare = prot.rstrip("/*").lower()
                if bare and bare in normalized_cmd:
                    return {"decision": "force_ask", "reason": f"Human oversight boundary: shell command mutates protected path '{bare}'."}

        for pattern in approval_patterns:
            if pattern.search(cmd):
                return {"decision": "force_ask", "reason": f"Human oversight boundary: command requires explicit approval ({pattern.pattern})."}

        bd_gate = check_bd_commands(cmd, repo_root)
        if bd_gate is not None:
            return bd_gate

    stall_gate = check_stall_guard(payload, repo_root, policy, tool_name, args)
    if stall_gate is not None:
        return stall_gate

    return {"decision": "allow"}


def handle_post_tool(payload: dict[str, Any], repo_root: Path) -> dict[str, Any]:
    tool_call = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
    tool_name = str(tool_call.get("name") or "")
    args = tool_call.get("args") if isinstance(tool_call.get("args"), dict) else {}
    error_text = str(payload.get("error") or "").strip()

    state_path = resolve_state_file(payload, repo_root, create_dir=bool(error_text))
    if not error_text and not state_path.is_file():
        return {}

    state = load_hook_state(state_path)
    signature, target_file = build_tool_signature(tool_name, args)

    if error_text:
        if state.get("repeat_signature") == signature:
            state["repeat_count"] = int(state.get("repeat_count", 0)) + 1
        else:
            state["repeat_signature"] = signature
            state["repeat_count"] = 1
        if target_file:
            thrash = state.get("file_thrash") if isinstance(state.get("file_thrash"), dict) else {}
            thrash[target_file] = int(thrash.get(target_file, 0)) + 1
            state["file_thrash"] = thrash
    else:
        if state.get("repeat_signature") == signature:
            state["repeat_count"] = 0
            state["repeat_signature"] = ""
        cmd_line = str(args.get("CommandLine") or "")
        if tool_name == "run_command" and any(tok in cmd_line for tok in ("harness/cli.py verify", "unittest", "git commit", "bd close")):
            state["repeat_count"] = 0
            state["repeat_signature"] = ""
            state["file_thrash"] = {}
        elif target_file and isinstance(state.get("file_thrash"), dict):
            state["file_thrash"].pop(target_file, None)

    save_hook_state(state_path, state)
    return {}


def quick_git_summary(repo_root: Path) -> tuple[str, int]:
    try:
        res = subprocess.run(
            ["git", "status", "--porcelain", "--branch"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "UNKNOWN", 0
    if res.returncode != 0:
        return "UNKNOWN", 0
    lines = res.stdout.splitlines()
    branch = "UNKNOWN"
    dirty = 0
    for idx, line in enumerate(lines):
        if idx == 0 and line.startswith("## "):
            branch = line[3:].split("...", 1)[0].strip()
            continue
        if len(line) >= 4:
            rel = line[3:].strip().strip('"').replace("\\", "/")
            if not rel.startswith((".harness/", ".beads/", ".git/")):
                dirty += 1
    return branch, dirty


def handle_session_start(payload: dict[str, Any], repo_root: Path) -> dict[str, Any]:
    policy = load_policy_fast(repo_root)
    budgets = policy.get("budgets", {})
    max_chars = int(budgets.get("session_start_max_chars", 2600))
    max_memories = int(budgets.get("max_memories", 10))
    max_memory_chars = int(budgets.get("max_memory_chars", 1800))

    branch, dirty = quick_git_summary(repo_root)
    sections: list[str] = [f"[Harness Session Snapshot] branch={branch} dirty={dirty}"]

    if (repo_root / ".beads").is_dir():
        from harness import core

        in_prog = core.parse_json_output(core.run_bd(repo_root, ["list", "--status", "in_progress", "--json"], timeout_sec=6)["stdout"])
        if isinstance(in_prog, list) and in_prog:
            items = [f"{b.get('id')}: {b.get('title')}" for b in in_prog[:5] if isinstance(b, dict)]
            sections.append("In-progress beads:\n- " + "\n- ".join(items))

        ready = core.parse_json_output(core.run_bd(repo_root, ["ready", "--json"], timeout_sec=6)["stdout"])
        if isinstance(ready, list) and ready:
            items = [f"{b.get('id')} [P{b.get('priority', '?')}]: {b.get('title')}" for b in ready[:5] if isinstance(b, dict)]
            sections.append("Ready beads:\n- " + "\n- ".join(items))

        mem_res = core.run_bd(
            repo_root,
            ["prime", "--memories-only", "--max-memories", str(max_memories), "--max-memory-chars", str(max_memory_chars)],
            timeout_sec=6,
        )
        mem_lines = [line for line in mem_res["stdout"].splitlines() if not line.startswith("[bd prime]")]
        mem_text = "\n".join(mem_lines).strip()
        if mem_text and "No memories stored." not in mem_text:
            sections.append(mem_text)

    handoff_path = repo_root / ".harness" / "handoff.md"
    if handoff_path.is_file():
        sections.append(f"Handoff (.harness/handoff.md):\n{handoff_path.read_text(encoding='utf-8', errors='replace').strip()[:500]}")

    summary = "\n\n".join(sections)
    if len(summary) > max_chars:
        summary = summary[: max_chars - 24] + "\n...[truncated by budget]"

    return {"injectSteps": [{"systemMessage": {"systemMessage": summary}}]}


def handle_stop(payload: dict[str, Any], repo_root: Path) -> dict[str, Any]:
    if payload.get("continuationActive") or payload.get("terminationReason") != "NO_TOOL_CALL" or payload.get("fullyIdle") is False:
        return {}
    if not (repo_root / ".beads").is_dir():
        return {}

    from harness import core

    in_prog = core.parse_json_output(core.run_bd(repo_root, ["list", "--status", "in_progress", "--json"], timeout_sec=6)["stdout"])
    if not isinstance(in_prog, list) or not in_prog:
        return {}

    active_id = str(in_prog[0].get("id") or "")
    head_sha = core.run_git(repo_root, ["rev-parse", "HEAD"], timeout_sec=5)["stdout"].strip()
    handoff_path = repo_root / ".harness" / "handoff.md"
    if handoff_path.is_file():
        handoff_text = handoff_path.read_text(encoding="utf-8", errors="replace")
        if active_id and active_id in handoff_text and head_sha and head_sha in handoff_text:
            return {}

    return {
        "decision": "continue",
        "reason": (
            f"Bead '{active_id}' is still in_progress without an up-to-date handoff checkpoint. "
            f"Either verify & close it, or run `python harness/cli.py checkpoint --bead {active_id}` before ending the turn."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    configure_stdio()
    args = argv if argv is not None else sys.argv[1:]
    event = args[0] if args else ""
    payload = read_stdin_payload()
    try:
        repo_root = resolve_repo_root(payload)
        if event == "session-start":
            output = handle_session_start(payload, repo_root)
        elif event == "pre-tool":
            output = handle_pre_tool(payload, repo_root)
        elif event == "post-tool":
            output = handle_post_tool(payload, repo_root)
        elif event == "stop":
            output = handle_stop(payload, repo_root)
        else:
            output = {}
    except Exception as exc:
        if event == "pre-tool":
            output = {"decision": "force_ask", "reason": f"Harness pre-tool error ({type(exc).__name__}): escalating to human approval."}
        else:
            output = {}

    print(json.dumps(output, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
