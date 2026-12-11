from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from harness import cli, core, hooks


def init_temp_repo(root: Path) -> None:
    subprocess.run(["git", "init", "-b", "main"], cwd=str(root), check=True, capture_output=True, timeout=15)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=str(root), check=True, capture_output=True, timeout=15)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=str(root), check=True, capture_output=True, timeout=15)
    (root / "harness").mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPO_ROOT / "harness" / "policy.json", root / "harness" / "policy.json")
    (root / "AGENTS.md").write_text("# Minimal Map\n\nSee [policy](harness/policy.json).\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=str(root), check=True, capture_output=True, timeout=15)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=str(root), check=True, capture_output=True, timeout=15)


class HarnessGuardTests(unittest.TestCase):
    def test_guard_passes_on_real_workspace(self) -> None:
        result = core.run_guard(REPO_ROOT, mode="all")
        self.assertTrue(result["passed"], msg=json.dumps(result["findings"], indent=2))

    def test_guard_detects_secret_conflict_oversized_and_broken_link(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_temp_repo(root)
            fake_aws = "AKIA" + "0123456789ABCDEF"
            (root / "leak.py").write_text(f"TOKEN = '{fake_aws}'\n", encoding="utf-8")
            conflict_line = "<" * 7 + " HEAD\nfoo = 1\n" + "=" * 7 + "\nfoo = 2\n" + ">" * 7 + " branch\n"
            (root / "conflict.txt").write_text(conflict_line, encoding="utf-8")
            (root / "big.bin").write_bytes(b"A" * 1_100_000)
            (root / "README.md").write_text("[broken](does/not/exist.md)\n", encoding="utf-8")

            result = core.run_guard(root, mode="all")
            codes = {item["code"] for item in result["findings"]}
            self.assertFalse(result["passed"])
            self.assertIn("SECRET_DETECTED", codes)
            self.assertIn("MERGE_CONFLICT_MARKER", codes)
            self.assertIn("FILE_TOO_LARGE", codes)
            self.assertIn("BROKEN_DOC_LINK", codes)

    def test_guard_detects_agents_md_budget_violation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_temp_repo(root)
            (root / "AGENTS.md").write_text("\n".join(f"line {i}" for i in range(130)) + "\n", encoding="utf-8")
            result = core.run_guard(root, mode="all")
            codes = {item["code"] for item in result["findings"]}
            self.assertIn("AGENTS_MD_LINE_BUDGET", codes)

    def test_guard_detects_hooks_json_schema_and_missing_script(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_temp_repo(root)
            agents_dir = root / ".agents"
            agents_dir.mkdir(parents=True, exist_ok=True)
            bad_hooks = {
                "broken-hook": {
                    "UnknownEvent": [],
                    "SessionStart": [{"command": "python -S ../harness/does_not_exist.py"}],
                }
            }
            (agents_dir / "hooks.json").write_text(json.dumps(bad_hooks), encoding="utf-8")
            result = core.run_guard(root, mode="all")
            codes = {item["code"] for item in result["findings"]}
            self.assertIn("HOOK_UNKNOWN_EVENT", codes)
            self.assertIn("HOOK_SCRIPT_MISSING", codes)

    def test_guard_detects_python_and_js_architecture_violations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_temp_repo(root)
            policy = core.load_policy(root)
            policy["architecture"] = {
                "layers": [
                    {"name": "domain", "paths": ["src/domain/*"]},
                    {"name": "ui", "paths": ["src/ui/*"]},
                ],
                "allowed_imports": {"domain": [], "ui": ["domain"]},
            }
            (root / "harness" / "policy.json").write_text(json.dumps(policy), encoding="utf-8")
            (root / "src" / "domain").mkdir(parents=True)
            (root / "src" / "ui").mkdir(parents=True)
            (root / "src" / "ui" / "view.py").write_text("VALUE = 1\n", encoding="utf-8")
            (root / "src" / "domain" / "model.py").write_text("from src.ui import view\n", encoding="utf-8")
            (root / "src" / "ui" / "widget.ts").write_text("export const x = 1;\n", encoding="utf-8")
            (root / "src" / "domain" / "logic.ts").write_text("import { x } from '../ui/widget';\n", encoding="utf-8")

            result = core.run_guard(root, mode="all")
            arch_findings = [f for f in result["findings"] if f["code"] == "ARCH_LAYER_VIOLATION"]
            files_flagged = {f["file"] for f in arch_findings}
            self.assertIn("src/domain/model.py", files_flagged)
            self.assertIn("src/domain/logic.ts", files_flagged)


class HarnessVerificationAndHooksTests(unittest.TestCase):
    def test_risk_classifier_assigns_t0_t1_t2_t3(self) -> None:
        policy = core.load_policy(REPO_ROOT)
        self.assertEqual(core.classify_risk(["docs/guide.md"], 10, policy)["tier"], "T0")
        self.assertEqual(core.classify_risk(["src/app.py"], 20, policy)["tier"], "T1")
        self.assertEqual(core.classify_risk(["pyproject.toml"], 10, policy)["tier"], "T2")
        self.assertEqual(core.classify_risk([f"src/f{i}.py" for i in range(7)], 50, policy)["tier"], "T2")
        t3 = core.classify_risk(["harness/hooks.py"], 5, policy)
        self.assertEqual(t3["tier"], "T3")
        self.assertTrue(t3["requires_human_review"])

    def test_deleted_protected_file_classified_as_t3(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_temp_repo(root)
            (root / ".agents").mkdir(exist_ok=True)
            (root / ".agents" / "hooks.json").write_text("{}", encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=str(root), check=True, capture_output=True, timeout=15)
            subprocess.run(["git", "commit", "-m", "add hooks"], cwd=str(root), check=True, capture_output=True, timeout=15)
            (root / ".agents" / "hooks.json").unlink()
            changed = core.collect_changed_files(root, mode="working")
            self.assertIn(".agents/hooks.json", changed)
            self.assertEqual(core.classify_risk(changed, 1, core.load_policy(root))["tier"], "T3")

    def test_t1_runs_targeted_tests_while_t2_runs_full_suite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_temp_repo(root)
            (root / "src").mkdir()
            (root / "tests").mkdir()
            (root / "src" / "alpha.py").write_text("VALUE = 1\n", encoding="utf-8")
            (root / "src" / "beta.py").write_text("VALUE = 2\n", encoding="utf-8")
            (root / "tests" / "test_alpha.py").write_text(
                "import unittest\nclass AlphaTest(unittest.TestCase):\n    def test_ok(self): self.assertEqual(1, 1)\n",
                encoding="utf-8",
            )
            (root / "tests" / "test_beta.py").write_text(
                "import unittest\nclass BetaTest(unittest.TestCase):\n    def test_fail(self): self.assertEqual(1, 2)\n",
                encoding="utf-8",
            )
            subprocess.run(["git", "add", "."], cwd=str(root), check=True, capture_output=True, timeout=15)
            subprocess.run(["git", "commit", "-m", "add modules"], cwd=str(root), check=True, capture_output=True, timeout=15)

            (root / "src" / "alpha.py").write_text("VALUE = 10\n", encoding="utf-8")
            t1_receipt = core.run_verify(root, mode="working", bead_id="t1-task")
            self.assertEqual(t1_receipt["tier"], "T1")
            self.assertEqual(t1_receipt["test_scope"], "targeted")
            self.assertTrue(t1_receipt["passed"])

            (root / "pyproject.toml").write_text("[project]\nname = 'demo'\n", encoding="utf-8")
            t2_receipt = core.run_verify(root, mode="working", bead_id="t2-task")
            self.assertEqual(t2_receipt["tier"], "T2")
            self.assertEqual(t2_receipt["test_scope"], "full")
            self.assertFalse(t2_receipt["passed"])

    def test_verify_receipt_and_pre_tool_evidence_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_temp_repo(root)
            (root / "docs").mkdir()
            (root / "docs" / "note.md").write_text("# Note\n", encoding="utf-8")

            missing_reason = hooks.handle_pre_tool(
                {"toolCall": {"name": "run_command", "args": {"CommandLine": "bd close task-1"}}},
                root,
            )
            self.assertEqual(missing_reason["decision"], "deny")

            missing_receipt = hooks.handle_pre_tool(
                {"toolCall": {"name": "run_command", "args": {"CommandLine": 'bd close task-1 --reason "done"'}}},
                root,
            )
            self.assertEqual(missing_receipt["decision"], "deny")

            receipt = core.run_verify(root, mode="working", bead_id="task-1")
            self.assertTrue(receipt["passed"])
            self.assertEqual(receipt["tier"], "T0")

            allowed = hooks.handle_pre_tool(
                {"toolCall": {"name": "run_command", "args": {"CommandLine": 'bd close task-1 --reason "Verified T0"'}}},
                root,
            )
            self.assertEqual(allowed["decision"], "allow")

            (root / "docs" / "note.md").write_text("# Modified after verify\n", encoding="utf-8")
            stale = hooks.handle_pre_tool(
                {"toolCall": {"name": "run_command", "args": {"CommandLine": 'bd close task-1 --reason "Verified T0"'}}},
                root,
            )
            self.assertEqual(stale["decision"], "deny")
            self.assertIn("stale", stale["reason"].lower())

    def test_evidence_gate_blocks_scope_downgrade_cross_bead_and_multi_bead(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_temp_repo(root)
            (root / "docs").mkdir()
            (root / "docs" / "note.md").write_text("# Note\n", encoding="utf-8")
            (root / "src").mkdir()
            (root / "src" / "code.py").write_text("X = 1\n", encoding="utf-8")

            downgraded = core.run_verify(root, mode="working", explicit_files=["docs/note.md"], bead_id="bead-a")
            self.assertEqual(downgraded["tier"], "T0")
            self.assertTrue(downgraded["passed"])

            blocked_scope = hooks.handle_pre_tool(
                {"toolCall": {"name": "run_command", "args": {"CommandLine": 'bd close bead-a --reason "ok"'}}},
                root,
            )
            self.assertEqual(blocked_scope["decision"], "deny")
            self.assertIn("does not cover", blocked_scope["reason"].lower())

            full_receipt = core.run_verify(root, mode="working", bead_id="bead-a")
            self.assertTrue(full_receipt["passed"])

            cross_bead = hooks.handle_pre_tool(
                {"toolCall": {"name": "run_command", "args": {"CommandLine": 'bd close bead-b --reason "ok"'}}},
                root,
            )
            self.assertEqual(cross_bead["decision"], "deny")

            multi_bead = hooks.handle_pre_tool(
                {"toolCall": {"name": "run_command", "args": {"CommandLine": 'bd close bead-a bead-b --reason "ok"'}}},
                root,
            )
            self.assertEqual(multi_bead["decision"], "deny")

    def test_verify_clean_tree_inspects_last_commit_not_t0(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_temp_repo(root)
            (root / "tests").mkdir()
            (root / "tests" / "test_app.py").write_text(
                "import unittest\nclass AppTest(unittest.TestCase):\n    def test_fail(self): self.assertEqual(1, 2)\n",
                encoding="utf-8",
            )
            (root / "src").mkdir()
            (root / "src" / "app.py").write_text("X = 1\n", encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=str(root), check=True, capture_output=True, timeout=15)
            subprocess.run(["git", "commit", "-m", "broken code"], cwd=str(root), check=True, capture_output=True, timeout=15)

            receipt = core.run_verify(root, mode="working", bead_id="clean-1")
            self.assertEqual(receipt["scope"], "last_commit")
            self.assertNotEqual(receipt["tier"], "T0")
            self.assertFalse(receipt["passed"])

    def test_fingerprint_detects_staged_vs_unstaged_split_brain(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_temp_repo(root)
            target = root / "file.txt"
            target.write_text("v1\n", encoding="utf-8")
            subprocess.run(["git", "add", "file.txt"], cwd=str(root), check=True, capture_output=True, timeout=15)
            subprocess.run(["git", "commit", "-m", "v1"], cwd=str(root), check=True, capture_output=True, timeout=15)

            target.write_text("v2-staged\n", encoding="utf-8")
            subprocess.run(["git", "add", "file.txt"], cwd=str(root), check=True, capture_output=True, timeout=15)
            target.write_text("v3-working\n", encoding="utf-8")
            fp1 = core.compute_workspace_fingerprint(root)["fingerprint"]

            target.write_text("v2-staged-changed\n", encoding="utf-8")
            subprocess.run(["git", "add", "file.txt"], cwd=str(root), check=True, capture_output=True, timeout=15)
            target.write_text("v3-working\n", encoding="utf-8")
            fp2 = core.compute_workspace_fingerprint(root)["fingerprint"]
            self.assertNotEqual(fp1, fp2)

    def test_evidence_gate_catches_global_flags_short_force_chained_and_t3(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_temp_repo(root)

            global_flag = hooks.handle_pre_tool(
                {"toolCall": {"name": "run_command", "args": {"CommandLine": "bd --sandbox -q close task-1"}}},
                root,
            )
            self.assertEqual(global_flag["decision"], "deny")

            short_force = hooks.handle_pre_tool(
                {"toolCall": {"name": "run_command", "args": {"CommandLine": "bd close task-1 -f"}}},
                root,
            )
            self.assertEqual(short_force["decision"], "force_ask")

            done_force = hooks.handle_pre_tool(
                {"toolCall": {"name": "run_command", "args": {"CommandLine": "bd done task-1 --force"}}},
                root,
            )
            self.assertEqual(done_force["decision"], "force_ask")

            (root / "docs").mkdir()
            (root / "docs" / "a.md").write_text("# A\n", encoding="utf-8")
            core.run_verify(root, mode="working", bead_id="ok-1")
            chained = hooks.handle_pre_tool(
                {"toolCall": {"name": "run_command", "args": {"CommandLine": 'bd close ok-1 --reason "ok"; bd close unverified-2 --reason "ok"'}}},
                root,
            )
            self.assertEqual(chained["decision"], "deny")

            (root / "auth_service.py").write_text("OK = True\n", encoding="utf-8")
            t3_receipt = core.run_verify(root, mode="working", bead_id="t3-bead")
            self.assertEqual(t3_receipt["tier"], "T3")
            self.assertTrue(t3_receipt["passed"])
            t3_close = hooks.handle_pre_tool(
                {"toolCall": {"name": "run_command", "args": {"CommandLine": 'bd close t3-bead --reason "Verified T3"'}}},
                root,
            )
            self.assertEqual(t3_close["decision"], "force_ask")

    def test_pre_tool_human_oversight_boundaries_and_fail_safe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_temp_repo(root)

            deny_cmd = "git " + "push " + "--force origin main"
            self.assertEqual(
                hooks.handle_pre_tool({"toolCall": {"name": "run_command", "args": {"CommandLine": deny_cmd}}}, root)["decision"],
                "deny",
            )
            for risky_cmd in (
                "git push origin feature",
                "git commit --no-verify -m bypass",
                "git commit -n -m bypass",
                "git config core.hooksPath /tmp",
                "remove-item .agents/hooks.json",
                "python -c \"open('harness/hooks.py','w').write('x')\"",
                "bd --sandbox delete task-1",
                "bd gc -f",
            ):
                res = hooks.handle_pre_tool({"toolCall": {"name": "run_command", "args": {"CommandLine": risky_cmd}}}, root)
                self.assertEqual(res["decision"], "force_ask", msg=f"Expected force_ask for: {risky_cmd}")

            for protected_rel in ("harness/policy.json", "harness/hooks.py", "harness/core.py", "harness/cli.py"):
                res = hooks.handle_pre_tool(
                    {"toolCall": {"name": "edit_file", "args": {"Path": str(root / protected_rel)}}},
                    root,
                )
                self.assertEqual(res["decision"], "force_ask", msg=f"Expected force_ask for: {protected_rel}")

            benign_verify = hooks.handle_pre_tool(
                {"toolCall": {"name": "run_command", "args": {"CommandLine": "python harness/cli.py verify --bead x"}}},
                root,
            )
            self.assertEqual(benign_verify["decision"], "allow")

            readonly_mcp = hooks.handle_pre_tool(
                {"toolCall": {"name": "call_mcp_tool", "args": {"ToolName": "batch_search", "Arguments": {}}}},
                root,
            )
            self.assertEqual(readonly_mcp["decision"], "allow")

            ask_mcp = hooks.handle_pre_tool(
                {
                    "toolCall": {
                        "name": "call_mcp_tool",
                        "args": {
                            "ToolName": "apply_edits",
                            "Arguments": {"edits": [{"path": ".agents/hooks.json", "hunks": []}]},
                        },
                    }
                },
                root,
            )
            self.assertEqual(ask_mcp["decision"], "force_ask")

            outside_path = str(root.parent / "outside_secret.txt")
            self.assertEqual(
                hooks.handle_pre_tool({"toolCall": {"name": "write_file", "args": {"Path": outside_path}}}, root)["decision"],
                "force_ask",
            )

            (root / "harness" / "policy.json").write_text("{corrupt", encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-S", str(REPO_ROOT / "harness" / "hooks.py"), "pre-tool"],
                input=json.dumps({"workspacePaths": [str(root)], "toolCall": {"name": "run_command", "args": {"CommandLine": "echo hi"}}}),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
                check=True,
            )
            self.assertEqual(json.loads(proc.stdout)["decision"], "force_ask")

    def test_stall_guard_blocks_repeated_failure_and_resets_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_temp_repo(root)
            art_dir = root / "artifacts"
            base = {"conversationId": "conv-stall", "artifactDirectoryPath": str(art_dir)}
            tool_call = {"name": "run_command", "args": {"CommandLine": "pytest tests/"}}

            self.assertEqual(hooks.handle_post_tool({**base, "toolCall": tool_call}, root), {})
            self.assertFalse(hooks.resolve_state_file(base, root).exists())

            for _ in range(3):
                self.assertEqual(hooks.handle_post_tool({**base, "toolCall": tool_call, "error": "exit status 1"}, root), {})

            blocked = hooks.handle_pre_tool({**base, "toolCall": tool_call}, root)
            self.assertEqual(blocked["decision"], "deny")
            self.assertIn("Stall Guard", blocked["reason"])

            after_reset = hooks.handle_pre_tool({**base, "toolCall": tool_call}, root)
            self.assertEqual(after_reset["decision"], "allow")

    def test_stop_hook_respects_continuation_and_reason(self) -> None:
        self.assertEqual(
            hooks.handle_stop({"continuationActive": True, "terminationReason": "NO_TOOL_CALL"}, REPO_ROOT),
            {},
        )
        self.assertEqual(
            hooks.handle_stop({"continuationActive": False, "terminationReason": "USER_CANCELED"}, REPO_ROOT),
            {},
        )

    def test_session_start_and_cmd_c_hooks_from_agents_dir(self) -> None:
        ws = str(REPO_ROOT)
        cmd_prefix = ["cmd", "/c"] if os.name == "nt" else ["sh", "-c"]

        s_proc = subprocess.run(
            [*cmd_prefix, "python -S ../harness/hooks.py session-start"],
            cwd=str(REPO_ROOT / ".agents"),
            input=json.dumps({"conversationId": "e2e-session", "workspacePaths": [ws], "cwd": ws, "hookEventName": "SessionStart"}),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
            check=True,
        )
        s_parsed = json.loads(s_proc.stdout)
        self.assertEqual(set(s_parsed.keys()), {"injectSteps"})
        text = s_parsed["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("[Harness Session Snapshot]", text)
        self.assertNotIn("No memories stored.", text)
        self.assertLessEqual(len(text), 2600)

        p_proc = subprocess.run(
            [*cmd_prefix, "python -S ../harness/hooks.py pre-tool"],
            cwd=str(REPO_ROOT / ".agents"),
            input=json.dumps(
                {
                    "conversationId": "e2e-cmd",
                    "workspacePaths": [ws],
                    "cwd": ws,
                    "toolCall": {"id": "t1", "name": "run_command", "args": {"CommandLine": "git push origin main"}},
                }
            ),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
            check=True,
        )
        self.assertEqual(json.loads(p_proc.stdout).get("decision"), "force_ask")

    def test_hunt_reports_zero_findings_on_real_workspace(self) -> None:
        result = core.run_hunt(REPO_ROOT, mode="all")
        self.assertEqual(result["error_count"], 0, msg=json.dumps(result["findings"], indent=2))
        self.assertEqual(result["warning_count"], 0, msg=json.dumps(result["findings"], indent=2))


class HarnessHuntGcAndRecoveryTests(unittest.TestCase):
    def test_hunt_detects_python_ast_and_marker_defects(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_temp_repo(root)
            marker = "FIX" + "ME"
            buggy_code = "\n".join(
                [
                    "import subprocess",
                    "def bad(items=[]):",
                    "    try:",
                    "        f = open('x.txt', 'r')",
                    "        subprocess.run('echo hi', shell=True)",
                    f"        return eval('1+1')  # {marker}",
                    "    except:",
                    "        pass",
                ]
            )
            (root / "buggy.py").write_text(buggy_code + "\n", encoding="utf-8")
            result = core.run_hunt(root, mode="all")
            codes = {f["code"] for f in result["findings"]}
            self.assertIn("MUTABLE_DEFAULT_ARG", codes)
            self.assertIn("OPEN_MISSING_ENCODING", codes)
            self.assertIn("SUBPROCESS_SHELL_TRUE", codes)
            self.assertIn("DYNAMIC_CODE_EXEC", codes)
            self.assertIn("BARE_EXCEPT", codes)
            self.assertIn("SWALLOWED_EXCEPTION", codes)
            self.assertIn("UNRESOLVED_MARKER", codes)

    def test_gc_dry_run_and_apply_cleans_stale_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_temp_repo(root)
            state_dir = root / ".harness" / "state"
            state_dir.mkdir(parents=True, exist_ok=True)
            stale_file = state_dir / "old_conv.json"
            stale_file.write_text("{}", encoding="utf-8")
            old_ts = time.time() - (10 * 86400)
            os.utime(stale_file, (old_ts, old_ts))

            preview = core.run_gc(root, apply=False)
            self.assertFalse(preview["clean"])
            self.assertIn(".harness/state/old_conv.json", preview["stale_state_files"])
            self.assertTrue(stale_file.exists())

            applied = core.run_gc(root, apply=True)
            self.assertIn(".harness/state/old_conv.json", applied["removed_files"])
            self.assertFalse(stale_file.exists())

    def test_checkpoint_and_cli_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_temp_repo(root)
            rc = cli.main(["--repo", str(root), "checkpoint", "--bead", "demo-1", "--note", "ready to resume"])
            self.assertEqual(rc, 0)
            handoff = (root / ".harness" / "handoff.md").read_text(encoding="utf-8")
            self.assertIn("demo-1", handoff)
            self.assertIn("ready to resume", handoff)

    def test_pre_commit_hook_blocks_secret_and_allows_clean_commit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_temp_repo(root)
            for name in ("__init__.py", "core.py", "cli.py"):
                shutil.copy2(REPO_ROOT / "harness" / name, root / "harness" / name)
            ok, _ = core.install_local_pre_commit_hook(root)
            self.assertTrue(ok)

            fake_secret = "AKIA" + "9876543210FEDCBA"
            (root / "secret.py").write_text(f"KEY = '{fake_secret}'\n", encoding="utf-8")
            subprocess.run(["git", "add", "secret.py"], cwd=str(root), check=True, capture_output=True, timeout=15)
            blocked = subprocess.run(["git", "commit", "-m", "bad"], cwd=str(root), capture_output=True, text=True, timeout=30)
            self.assertNotEqual(blocked.returncode, 0)

            (root / "secret.py").write_text("KEY = 'safe-placeholder'\n", encoding="utf-8")
            subprocess.run(["git", "add", "secret.py"], cwd=str(root), check=True, capture_output=True, timeout=15)
            allowed = subprocess.run(["git", "commit", "-m", "clean"], cwd=str(root), capture_output=True, text=True, timeout=30)
            self.assertEqual(allowed.returncode, 0, msg=allowed.stderr)


if __name__ == "__main__":
    unittest.main()
