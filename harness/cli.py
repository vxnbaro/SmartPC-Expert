from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT_FALLBACK = Path(__file__).resolve().parent.parent
if str(REPO_ROOT_FALLBACK) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT_FALLBACK))

from harness import core


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def emit(data: dict[str, Any], as_json: bool) -> None:
    if as_json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return
    print(format_human_summary(data))


def format_human_summary(data: dict[str, Any]) -> str:
    lines: list[str] = []
    if "tier" in data and "checks" in data:
        status = "PASS" if data["passed"] else "FAIL"
        lines.append(
            f"[verify] {status} | tier={data['tier']} | scope={data.get('scope', data.get('mode', ''))} | tests={data.get('test_scope', '')} | fingerprint={data['diff_fingerprint']} | receipt={data.get('receipt_path', '')}"
        )
        for reason in data.get("risk_reasons", []):
            lines.append(f"  risk: {reason}")
        if data.get("requires_human_review"):
            lines.append("  human-review: REQUIRED (T3 high-risk boundary touched)")
        for check in data.get("checks", []):
            mark = "OK" if check["passed"] else "FAIL"
            lines.append(f"  - [{mark}] {check['name']}")
            for finding in check.get("findings", [])[:10]:
                loc = f"{finding.get('file', '')}:{finding.get('line', '')}".strip(":")
                lines.append(f"      * {finding['code']} ({loc}): {finding['message']}")
        return "\n".join(lines)

    if "findings" in data and "checked_files" in data:
        status = "PASS" if data["passed"] else "FAIL"
        lines.append(
            f"[guard] {status} | mode={data['mode']} | files={data['checked_files']} | findings={len(data['findings'])}"
        )
        for finding in data["findings"]:
            loc = f"{finding.get('file', '')}:{finding.get('line', '')}".strip(":")
            lines.append(f"  - [{finding['severity']}] {finding['code']} ({loc}): {finding['message']}")
        return "\n".join(lines)

    if "scanned_files" in data and "findings" in data:
        lines.append(
            f"[hunt] files={data['scanned_files']} | errors={data['error_count']} | warnings={data['warning_count']} | created_beads={len(data['created_beads'])}"
        )
        for finding in data["findings"]:
            loc = f"{finding.get('file', '')}:{finding.get('line', '')}".strip(":")
            lines.append(f"  - [{finding['severity']}] {finding['code']} ({loc}): {finding['message']}")
        for bead in data["created_beads"]:
            lines.append(f"  + bead {bead['id']}: {bead['title']}")
        return "\n".join(lines)

    if "doc_issues" in data and "beads" in data:
        status = "CLEAN" if data["clean"] else "NEEDS_ATTENTION"
        lines.append(
            f"[gc] {status} | apply={data['apply']} | doc_issues={len(data['doc_issues'])} | stale_state={len(data['stale_state_files'])} | stale_handoff={data['stale_handoff']}"
        )
        for issue in data["doc_issues"]:
            lines.append(f"  - {issue['code']} ({issue.get('file', '')}): {issue['message']}")
        for removed in data.get("removed_files", []):
            lines.append(f"  - removed: {removed}")
        return "\n".join(lines)

    return json.dumps(data, indent=2, ensure_ascii=False)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="harness")
    parser.add_argument("--repo", default=None)
    sub = parser.add_subparsers(dest="command", required=True)

    guard_p = sub.add_parser("guard")
    guard_p.add_argument("--staged", action="store_true")
    guard_p.add_argument("--all", action="store_true")
    guard_p.add_argument("--diff", default=None)
    guard_p.add_argument("--files", nargs="*", default=None)
    guard_p.add_argument("--json", action="store_true")

    verify_p = sub.add_parser("verify")
    verify_p.add_argument("--staged", action="store_true")
    verify_p.add_argument("--all", action="store_true")
    verify_p.add_argument("--diff", default=None)
    verify_p.add_argument("--files", nargs="*", default=None)
    verify_p.add_argument("--bead", default=None)
    verify_p.add_argument("--json", action="store_true")

    hunt_p = sub.add_parser("hunt")
    hunt_p.add_argument("--all", action="store_true")
    hunt_p.add_argument("--diff", default=None)
    hunt_p.add_argument("--file-beads", action="store_true")
    hunt_p.add_argument("--json", action="store_true")

    gc_p = sub.add_parser("gc")
    gc_p.add_argument("--apply", action="store_true")
    gc_p.add_argument("--json", action="store_true")

    ckpt_p = sub.add_parser("checkpoint")
    ckpt_p.add_argument("--bead", default=None)
    ckpt_p.add_argument("--note", default="")
    ckpt_p.add_argument("--json", action="store_true")

    rec_p = sub.add_parser("recover")
    rec_p.add_argument("--older-than", default=None)
    rec_p.add_argument("--dry-run", action="store_true")
    rec_p.add_argument("--json", action="store_true")

    setup_p = sub.add_parser("setup")
    setup_p.add_argument("--json", action="store_true")

    return parser


def resolve_mode(args: argparse.Namespace, default_mode: str) -> str:
    if getattr(args, "all", False):
        return "all"
    if getattr(args, "staged", False):
        return "staged"
    if getattr(args, "diff", None):
        return "diff"
    return default_mode


def main(argv: list[str] | None = None) -> int:
    configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    repo_root = Path(args.repo).resolve() if args.repo else core.find_repo_root()

    if args.command == "guard":
        mode = resolve_mode(args, "working")
        result = core.run_guard(repo_root, mode=mode, diff_ref=args.diff, explicit_files=args.files)
        emit(result, args.json)
        return 0 if result["passed"] else 1

    if args.command == "verify":
        mode = resolve_mode(args, "working")
        result = core.run_verify(
            repo_root,
            mode=mode,
            diff_ref=args.diff,
            explicit_files=args.files,
            bead_id=args.bead,
        )
        emit(result, args.json)
        return 0 if result["passed"] else 1

    if args.command == "hunt":
        mode = resolve_mode(args, "all")
        result = core.run_hunt(repo_root, mode=mode, diff_ref=args.diff, file_beads=args.file_beads)
        emit(result, args.json)
        return 0 if result["error_count"] == 0 else 1

    if args.command == "gc":
        result = core.run_gc(repo_root, apply=args.apply)
        emit(result, args.json)
        return 0 if result["clean"] else 1

    if args.command == "checkpoint":
        result = core.write_checkpoint(repo_root, bead_id=args.bead, note=args.note)
        emit(result, args.json)
        return 0

    if args.command == "recover":
        result = core.run_recover(repo_root, older_than=args.older_than, dry_run=args.dry_run)
        emit(result, args.json)
        return 0

    if args.command == "setup":
        result = core.run_setup(repo_root)
        emit(result, args.json)
        return 0 if result["ok"] else 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
