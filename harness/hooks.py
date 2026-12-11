from __future__ import annotations

import json
import re
import shlex
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT_FALLBACK = Path(__file__).resolve().parent.parent
if str(REPO_ROOT_FALLBACK) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT_FALLBACK))

from harness import core

BD_CLOSE_PATTERN = re.compile(r"\bbd\s+(?:close|done)\b(?P<rest>.*)", re.IGNORECASE)
SHELL_WRITE_PATTERN = re.compile(r"(?:>|>>|\brm\b|\bRemove-Item\b|\bSet-Content\b|\bmv\b|\bMove-Item\b|\bcp\b)")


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


def resolve_repo_root(payload: dict[str, Any]) -> Path:
    workspace_paths = payload.get("workspacePaths")
    if isinstance(workspace_paths, list) and workspace_paths:
        candidate = Path(str(workspace_paths[0]))
        if candidate.exists():
            return core.find_repo_root(candidate)
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd:
        candidate = Path(cwd)
        if candidate.exists():
            return core.find_repo_root(candidate)
    return core.find_repo_root(REPO_ROOT_FALLBACK)


def default_hook_state() -> dict[str, Any]:
    return {
        "repeat_signature": "",
        "repeat_count": 0,
        "file_thrash": {},
        "recent_errors": 0,
        "last_alert_bucket": "",
        "updated_at": 0,
    }


def resolve_state_file(payload: dict[str, Any], repo_root: Path) -> Path:
    conv_id = re.sub(r"[^A-Za-z0-9._-]", "_", str(payload.get("conversationId") or "default"))
    artifact_dir = payload.get("artifactDirectoryPath")
    if isinstance(artifact_dir, str) and artifact_dir.strip():
        scratch = Path(artifact_dir) / "scratch"
        try:
            scratch.mkdir(parents=True, exist_ok=True)
            return scratch / f".harness_state_{conv_id}.json"
        except OSError:
            scratch = repo_root / ".harness" / "state"
    fallback_dir = repo_root / ".harness" / "state"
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
    state["updated_at"] = int(time.time())
    state_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = state_path.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp_path.replace(state_path)


def handle_session_start(payload: dict[str, Any], repo_root: Path) -> dict[str, Any]:
    policy = core.load_policy(repo_root)
    budgets = policy.get("budgets", {})
    max_chars = int(budgets.get("session_start_max_chars", 2600))
    max_memories = int(budgets.get("max_memories", 10))
    max_memory_chars = int(budgets.get("max_memory_chars", 1800))

    ws = core.compute_workspace_fingerprint(repo_root)
    sections: list[str] = [
        f"[Harness Session Snapshot] branch={ws['branch']} head={ws['head'][:8]} dirty={ws['dirty_count']} fp={ws['fingerprint']}"
    ]

    if (repo_root / ".beads").is_dir():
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
            [
                "prime",
                "--memories-only",
                "--max-memories",
                str(max_memories),
                "--max-memory-chars",
                str(max_memory_chars),
            ],
            timeout_sec=6,
        )
        mem_lines = [
            line
            for line in mem_res["stdout"].splitlines()
            if not line.startswith("[bd prime]")
        ]
        mem_text = "\n".join(mem_lines).strip()
        if mem_text and "No memories stored." not in mem_text:
            sections.append(mem_text)

    handoff_path = repo_root / ".harness" / "handoff.md"
    if handoff_path.is_file():
        handoff_preview = handoff_path.read_text(encoding="utf-8", errors="replace").strip()[:500]
        sections.append(f"Handoff (.harness/handoff.md):\n{handoff_preview}")

    summary = "\n\n".join(sections)
    if len(summary) > max_chars:
        summary = summary[: max_chars - 24] + "\n...[truncated by budget]"

    return {
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": summary,
                }
            }
        ]
    }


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


def check_bd_close_evidence(command_line: str, repo_root: Path) -> dict[str, str] | None:
    match = BD_CLOSE_PATTERN.search(command_line)
    if not match:
        return None
    rest = match.group("rest")
    try:
        tokens = shlex.split(rest, posix=True)
    except ValueError:
        tokens = rest.split()

    has_reason = False
    bead_id: str | None = None
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        if tok in {"--force", "-f"}:
            return None
        if tok in {"--reason", "-r"}:
            if idx + 1 < len(tokens) and tokens[idx + 1].strip():
                has_reason = True
            idx += 2
            continue
        if tok.startswith("--reason="):
            if tok.split("=", 1)[1].strip():
                has_reason = True
            idx += 1
            continue
        if tok.startswith("-"):
            idx += 1
            continue
        if bead_id is None and not tok.startswith(";"):
            bead_id = tok
        idx += 1

    if not has_reason:
        return {
            "decision": "deny",
            "reason": "Evidence gate: pass --reason with concrete verification summary when closing a bead.",
        }

    receipt = core.load_evidence_receipt(repo_root, bead_id=bead_id)
    if not receipt:
        hint = f"python harness/cli.py verify --bead {bead_id}" if bead_id else "python harness/cli.py verify"
        return {
            "decision": "deny",
            "reason": f"Evidence gate: missing verification receipt. Run '{hint}' before closing.",
        }

    if not receipt.get("passed"):
        return {
            "decision": "deny",
            "reason": "Evidence gate: latest verification receipt did not pass. Fix failures and re-run verify.",
        }

    current_fp = core.compute_workspace_fingerprint(repo_root)["fingerprint"]
    if receipt.get("diff_fingerprint") != current_fp:
        hint = f"python harness/cli.py verify --bead {bead_id}" if bead_id else "python harness/cli.py verify"
        return {
            "decision": "deny",
            "reason": f"Evidence gate: verification receipt is stale (workspace changed since last verify). Re-run '{hint}'.",
        }

    return None


def handle_pre_tool(payload: dict[str, Any], repo_root: Path) -> dict[str, Any]:
    policy = core.load_policy(repo_root)
    tool_call = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
    tool_name = str(tool_call.get("name") or "")
    args = tool_call.get("args") if isinstance(tool_call.get("args"), dict) else {}
    protected_paths = policy.get("protected_paths", [])
    artifact_dir = payload.get("artifactDirectoryPath")
    artifact_dir_str = str(artifact_dir) if isinstance(artifact_dir, str) else None

    for raw_path in extract_target_paths(tool_name, args):
        if is_outside_workspace(raw_path, repo_root, artifact_dir_str):
            return {
                "decision": "force_ask",
                "reason": f"Human oversight boundary: target path '{raw_path}' is outside the workspace.",
            }
        rel_path = core.to_posix_rel(
            Path(raw_path) if Path(raw_path).is_absolute() else (repo_root / raw_path),
            repo_root,
        )
        if core.matches_any_glob(rel_path, protected_paths):
            return {
                "decision": "force_ask",
                "reason": f"Human oversight boundary: '{rel_path}' is a protected harness governance file.",
            }

    deny_patterns = [re.compile(pat, re.IGNORECASE) for pat in policy.get("deny_command_patterns", [])]
    approval_patterns = [re.compile(pat, re.IGNORECASE) for pat in policy.get("approval_command_patterns", [])]

    for cmd in extract_command_strings(tool_name, args):
        for pattern in deny_patterns:
            if pattern.search(cmd):
                return {
                    "decision": "deny",
                    "reason": f"Blocked prohibited command matching policy rule: {pattern.pattern}",
                }

        if SHELL_WRITE_PATTERN.search(cmd):
            normalized_cmd = cmd.replace("\\", "/")
            for prot in protected_paths:
                bare = prot.rstrip("/*")
                if bare and bare in normalized_cmd:
                    return {
                        "decision": "force_ask",
                        "reason": f"Human oversight boundary: shell command modifies protected path '{bare}'.",
                    }

        for pattern in approval_patterns:
            if pattern.search(cmd):
                return {
                    "decision": "force_ask",
                    "reason": f"Human oversight boundary: command requires explicit approval ({pattern.pattern}).",
                }

        gate_result = check_bd_close_evidence(cmd, repo_root)
        if gate_result is not None:
            return gate_result

    return {"decision": "allow"}


def build_tool_signature(tool_name: str, args: dict[str, Any]) -> tuple[str, str]:
    if tool_name == "run_command":
        cmd = str(args.get("CommandLine") or "").strip()[:160]
        return f"run_command:{cmd}", ""
    if tool_name in {"edit_file", "write_file"}:
        target = str(args.get("Path") or "").replace("\\", "/")
        return f"{tool_name}:{target}", target
    return f"{tool_name}:other", ""


def handle_post_tool(payload: dict[str, Any], repo_root: Path) -> dict[str, Any]:
    tool_call = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
    tool_name = str(tool_call.get("name") or "")
    args = tool_call.get("args") if isinstance(tool_call.get("args"), dict) else {}
    error_text = str(payload.get("error") or "").strip()

    state_path = resolve_state_file(payload, repo_root)
    state = load_hook_state(state_path)
    signature, target_file = build_tool_signature(tool_name, args)

    if error_text:
        state["recent_errors"] = int(state.get("recent_errors", 0)) + 1
        if state.get("repeat_signature") == signature:
            state["repeat_count"] = int(state.get("repeat_count", 0)) + 1
        else:
            state["repeat_signature"] = signature
            state["repeat_count"] = 1
        if target_file:
            thrash = state.get("file_thrash", {})
            if not isinstance(thrash, dict):
                thrash = {}
            thrash[target_file] = int(thrash.get(target_file, 0)) + 1
            state["file_thrash"] = thrash
    else:
        if state.get("repeat_signature") == signature:
            state["repeat_count"] = 0
            state["repeat_signature"] = ""
        cmd_line = str(args.get("CommandLine") or "")
        if tool_name == "run_command" and any(
            token in cmd_line for token in ("harness/cli.py verify", "unittest", "git commit", "bd close")
        ):
            state["recent_errors"] = 0
            state["repeat_count"] = 0
            state["file_thrash"] = {}
            state["last_alert_bucket"] = ""
        elif target_file and isinstance(state.get("file_thrash"), dict):
            state["file_thrash"].pop(target_file, None)

    save_hook_state(state_path, state)
    return {}


def handle_pre_invocation(payload: dict[str, Any], repo_root: Path) -> dict[str, Any]:
    policy = core.load_policy(repo_root)
    stall_cfg = policy.get("stall", {})
    max_repeat = int(stall_cfg.get("max_repeat_failures", 3))
    max_thrash = int(stall_cfg.get("max_file_thrash", 4))
    max_inv = int(stall_cfg.get("max_invocations_without_progress", 12))

    state_path = resolve_state_file(payload, repo_root)
    state = load_hook_state(state_path)
    invocation_num = int(payload.get("invocationNum") or 0)

    repeat_count = int(state.get("repeat_count", 0))
    thrash_map = state.get("file_thrash") if isinstance(state.get("file_thrash"), dict) else {}
    worst_file = ""
    worst_thrash = 0
    for path_key, count in thrash_map.items():
        if int(count) > worst_thrash:
            worst_thrash = int(count)
            worst_file = str(path_key)

    alert_bucket = ""
    reason = ""
    if repeat_count >= max_repeat:
        alert_bucket = f"repeat:{state.get('repeat_signature')}:{repeat_count // max_repeat}"
        reason = f"Repeated tool failure ({repeat_count}x) on '{state.get('repeat_signature')}'."
    elif worst_thrash >= max_thrash:
        alert_bucket = f"thrash:{worst_file}:{worst_thrash // max_thrash}"
        reason = f"Edit thrashing detected ({worst_thrash}x failures) on '{worst_file}'."
    elif invocation_num >= max_inv and int(state.get("recent_errors", 0)) >= max_repeat:
        alert_bucket = f"inv:{invocation_num // max_inv}"
        reason = f"High invocation count ({invocation_num}) with {state.get('recent_errors')} unresolved errors."

    if not alert_bucket or state.get("last_alert_bucket") == alert_bucket:
        return {}

    state["last_alert_bucket"] = alert_bucket
    save_hook_state(state_path, state)
    directive = (
        f"[Harness Stall Detector] {reason} "
        "Stop repeating the same action. Diagnose the root cause from fresh evidence, "
        "run `python harness/cli.py recover --dry-run` or split/block the bead, or ask the user for guidance."
    )
    return {
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": directive,
                }
            }
        ]
    }


def handle_stop(payload: dict[str, Any], repo_root: Path) -> dict[str, Any]:
    if payload.get("continuationActive"):
        return {}
    if payload.get("terminationReason") != "NO_TOOL_CALL":
        return {}
    if payload.get("fullyIdle") is False:
        return {}
    if not (repo_root / ".beads").is_dir():
        return {}

    in_prog_res = core.run_bd(repo_root, ["list", "--status", "in_progress", "--json"], timeout_sec=6)
    in_prog = core.parse_json_output(in_prog_res["stdout"])
    if not isinstance(in_prog, list) or not in_prog:
        return {}

    active_id = str(in_prog[0].get("id") or "")
    ws = core.compute_workspace_fingerprint(repo_root)
    handoff_path = repo_root / ".harness" / "handoff.md"
    if handoff_path.is_file():
        handoff_text = handoff_path.read_text(encoding="utf-8", errors="replace")
        if active_id and active_id in handoff_text and ws["head"] in handoff_text:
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
        elif event == "pre-invocation":
            output = handle_pre_invocation(payload, repo_root)
        elif event == "stop":
            output = handle_stop(payload, repo_root)
        else:
            output = {}
    except Exception:
        output = {"decision": "allow"} if event == "pre-tool" else {}

    print(json.dumps(output, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
