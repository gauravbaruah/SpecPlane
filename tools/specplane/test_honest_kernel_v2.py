#!/usr/bin/env python3
"""Wave 1A ('Honest Kernel v2') regression tests against synthetic fixture field_audit_v2."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent.parent
FIXTURE = ROOT / "testdata" / "field_audit_v2"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cli import main as cli_main  # noqa: E402
from kernel import (  # noqa: E402
    change_ledger,
    check_evidence_staleness,
    format_history,
    format_list_gaps,
    format_reconcile,
    list_gaps,
    load_kernel,
    reconcile,
    run_sensors,
)
from telemetry import usage_report  # noqa: E402
from validate import validate  # noqa: E402


def _copy_fixture(tmp: Path) -> Path:
    dest = tmp / "field_audit_v2"
    shutil.copytree(FIXTURE, dest)
    return dest


def _git_init_and_commit(repo: Path, message: str = "initial") -> None:
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo, check=True)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", message], cwd=repo, check=True)


class TestHonestKernelV2(unittest.TestCase):
    def test_validate_live_and_open_changes_tiered_honesty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _copy_fixture(Path(tmp))
            specs = repo / "specs"

            # Baseline: 25 live specs, 0 errors, 1 draft warning (unbound sensor in proposed packet).
            report = validate(specs)
            self.assertEqual(report.file_count, 25)
            self.assertEqual([f.format() for f in report.errors], [])
            self.assertGreaterEqual(len(report.warnings), 1)
            self.assertTrue(any(f.rule == "change-draft" for f in report.warnings))

            # CLI exit 0 without --strict, exit 1 with --strict and --strict-warnings.
            with patch("sys.stdout", StringIO()), patch("sys.stderr", StringIO()):
                self.assertEqual(cli_main(["validate", "--spec-root", str(specs)]), 0)
                self.assertEqual(cli_main(["validate", "--spec-root", str(specs), "--strict"]), 1)
                self.assertEqual(
                    cli_main(["validate", "--spec-root", str(specs), "--strict-warnings"]), 1
                )

            # Broken ref in open change -> exit 1
            prop_path = specs / "changes" / "change_active_sync" / "proposal.yaml"
            prop = yaml.safe_load(prop_path.read_text(encoding="utf-8"))
            prop["promise_ids"].append("capability.does_not_exist")
            prop_path.write_text(yaml.safe_dump(prop, sort_keys=False), encoding="utf-8")
            bad_ref_report = validate(specs)
            self.assertTrue(any(f.rule == "change-ref" for f in bad_ref_report.errors))
            with patch("sys.stdout", StringIO()), patch("sys.stderr", StringIO()):
                self.assertEqual(cli_main(["validate", "--spec-root", str(specs)]), 1)

            # Restore proposal, test broken criterion <-> sensor link -> exit 1
            prop["promise_ids"].pop()
            prop_path.write_text(yaml.safe_dump(prop, sort_keys=False), encoding="utf-8")
            succ_path = specs / "changes" / "change_active_sync" / "success.yaml"
            succ = yaml.safe_load(succ_path.read_text(encoding="utf-8"))
            succ["sensors"][0]["criteria"] = ["criterion.nonexistent"]
            succ_path.write_text(yaml.safe_dump(succ, sort_keys=False), encoding="utf-8")
            bad_link_report = validate(specs)
            self.assertTrue(any(f.rule == "change-ref" for f in bad_link_report.errors))

            # Duplicate spec ID & nested duplicate spec root -> exit 1
            nested = specs / "nested" / "specs" / "capabilities"
            nested.mkdir(parents=True)
            shutil.copy2(
                specs / "capabilities" / "capability.user_auth.yaml",
                nested / "capability.user_auth.yaml",
            )
            dup_report = validate(specs)
            dup_rules = {f.rule for f in dup_report.errors}
            self.assertIn("duplicate-id", dup_rules)
            self.assertIn("duplicate-root", dup_rules)

    def test_reconcile_mapping_coverage_and_transition(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _copy_fixture(Path(tmp))
            specs = repo / "specs"
            _git_init_and_commit(repo)

            # Baseline: 0/8 mapped components -> loud advisory warning; exit 0 normally, exit 1 on --strict.
            payload0 = reconcile(load_kernel(specs), [], repo=repo)
            self.assertEqual(payload0["mapped_components"], 0)
            self.assertEqual(payload0["total_components"], 8)
            self.assertTrue(payload0["mapping_warning"])
            text0 = format_reconcile(payload0)
            self.assertIn("mapped_components: 0/8", text0)
            self.assertIn("warning:", text0)

            buf = StringIO()
            with patch("sys.stdout", buf):
                code_normal = cli_main(["reconcile", "--spec-root", str(specs), "--repo", str(repo)])
            self.assertEqual(code_normal, 0)
            self.assertIn("mapped_components: 0/8", buf.getvalue())

            with patch("sys.stdout", StringIO()):
                code_strict = cli_main(
                    ["reconcile", "--spec-root", str(specs), "--repo", str(repo), "--strict"]
                )
            self.assertEqual(code_strict, 1)

            # Transition 0 -> 5 mapped components pointing to existing src/*.py files
            mappings = {
                "component.auth_handler": ["src/auth_handler.py"],
                "component.token_issuer": ["src/token_issuer.py"],
                "component.job_scheduler": ["src/job_scheduler.py"],
                "component.queue_consumer": ["src/queue_consumer.py"],
                "component.invoice_builder": ["src/invoice_builder.py"],
            }
            for comp_id, paths in mappings.items():
                cpath = specs / "components" / f"{comp_id}.yaml"
                doc = yaml.safe_load(cpath.read_text(encoding="utf-8"))
                doc.setdefault("implementation", {})["realization"] = {"paths": paths}
                cpath.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")

            payload5 = reconcile(load_kernel(specs), [], repo=repo)
            self.assertEqual(payload5["mapped_components"], 5)
            self.assertEqual(payload5["total_components"], 8)
            self.assertEqual(payload5["mapping_warning"], "")
            self.assertEqual(payload5["missing"], [])
            text5 = format_reconcile(payload5)
            self.assertIn("mapped_components: 5/8", text5)
            self.assertNotIn("warning:", text5)

            with patch("sys.stdout", StringIO()):
                code_5 = cli_main(
                    ["reconcile", "--spec-root", str(specs), "--repo", str(repo), "--strict"]
                )
            self.assertEqual(code_5, 0)

            # Missing declared path -> exit 1 even without --strict
            cpath = specs / "components" / "component.auth_handler.yaml"
            doc = yaml.safe_load(cpath.read_text(encoding="utf-8"))
            doc["implementation"]["realization"]["paths"].append("src/missing_module.py")
            cpath.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
            with patch("sys.stdout", StringIO()):
                code_missing = cli_main(
                    ["reconcile", "--spec-root", str(specs), "--repo", str(repo)]
                )
            self.assertEqual(code_missing, 1)

    def test_list_gaps_includes_proposed_and_sensor_breakdown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _copy_fixture(Path(tmp))
            specs = repo / "specs"

            # Add an extra non-terminal ('draft') packet and a terminal ('rejected') packet in changes/
            draft_dir = specs / "changes" / "change_draft_notes"
            draft_dir.mkdir(parents=True)
            (draft_dir / "proposal.yaml").write_text(
                yaml.safe_dump(
                    {
                        "id": "change_draft_notes",
                        "kind": "evolve",
                        "status": "draft",
                        "opened": "2026-11-22",
                        "promise_ids": ["capability.user_auth"],
                        "why": "Draft exploration",
                    },
                    sort_keys=False,
                ),
                encoding="utf-8",
            )
            rej_dir = specs / "changes" / "change_rejected_idea"
            rej_dir.mkdir(parents=True)
            (rej_dir / "proposal.yaml").write_text(
                yaml.safe_dump(
                    {
                        "id": "change_rejected_idea",
                        "kind": "evolve",
                        "status": "rejected",
                        "opened": "2026-11-23",
                        "promise_ids": ["capability.user_auth"],
                        "why": "Rejected approach",
                    },
                    sort_keys=False,
                ),
                encoding="utf-8",
            )

            gaps = list_gaps(load_kernel(specs))
            self.assertIn("change_active_sync", gaps["open_changes"])
            self.assertIn("change_proposed_alerts", gaps["open_changes"])
            self.assertIn("change_draft_notes", gaps["open_changes"])
            self.assertNotIn("change_rejected_idea", gaps["open_changes"])

            # Initial sensor breakdown (zero stored evidence):
            # change_active_sync: 1 bound (unexecuted), 1 manual (unexecuted)
            # change_proposed_alerts: 1 unbound (unexecuted)
            sb = gaps["sensor_breakdown"]
            self.assertEqual(sb["bound"], 1)
            self.assertEqual(sb["manual"], 1)
            self.assertEqual(sb["unexecuted"], 3)
            self.assertEqual(sb["failed"], 0)

            formatted = format_list_gaps(gaps)
            self.assertIn("sensor_breakdown:", formatted)
            self.assertIn("bound: 1", formatted)
            self.assertIn("manual: 1", formatted)
            self.assertIn("unexecuted: 3", formatted)
            self.assertIn("failed: 0", formatted)

            # After executing change_active_sync with a passing run, unexecuted drops by 1
            run_sensors(load_kernel(specs), "change_active_sync", repo=repo)
            gaps_after = list_gaps(load_kernel(specs))
            self.assertEqual(gaps_after["sensor_breakdown"]["unexecuted"], 2)
            self.assertEqual(gaps_after["sensor_breakdown"]["failed"], 0)

    def test_history_preserves_terminal_outcomes_and_mtime_inferred(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _copy_fixture(Path(tmp))
            specs = repo / "specs"

            # Add additional archived packets for rejected, deferred, superseded, promoted, and legacy
            for slug, status in (
                ("change_rejected_arch", "rejected"),
                ("change_deferred_arch", "deferred"),
                ("change_superseded_arch", "superseded"),
                ("change_promoted_arch", "promoted"),
                ("change_legacy_arch", "in-flight"),
            ):
                folder = specs / "changes" / "_archive" / slug
                folder.mkdir(parents=True)
                (folder / "proposal.yaml").write_text(
                    yaml.safe_dump(
                        {
                            "id": slug,
                            "kind": "evolve",
                            "status": status,
                            "opened": "2026-11-10",
                            "promise_ids": ["capability.user_auth"],
                            "why": f"Test {status} outcome",
                        },
                        sort_keys=False,
                    ),
                    encoding="utf-8",
                )

            ledger = change_ledger(load_kernel(specs))
            by_id = {row["change_id"]: row for row in ledger["rows"]}

            # Failed archived packet must NOT be labeled 'applied' and must mark mtime-inferred opened!
            failed_row = by_id["change_failed_migration"]
            self.assertEqual(failed_row["lifecycle"], "failed")
            self.assertTrue(failed_row["opened_inferred"])
            self.assertEqual(failed_row["opened_source"], "mtime_inferred")

            # Explicit terminal outcomes preserved
            self.assertEqual(by_id["change_rejected_arch"]["lifecycle"], "rejected")
            self.assertEqual(by_id["change_deferred_arch"]["lifecycle"], "deferred")
            self.assertEqual(by_id["change_superseded_arch"]["lifecycle"], "superseded")
            self.assertEqual(by_id["change_promoted_arch"]["lifecycle"], "promoted")
            self.assertEqual(by_id["change_legacy_arch"]["lifecycle"], "applied")
            self.assertEqual(by_id["change_active_sync"]["lifecycle"], "in-flight")
            self.assertEqual(by_id["change_proposed_alerts"]["lifecycle"], "proposed")
            self.assertFalse(by_id["change_promoted_arch"]["opened_inferred"])
            self.assertEqual(by_id["change_promoted_arch"]["opened_source"], "explicit")

            rendered = format_history(ledger)
            self.assertIn("lifecycle: failed", rendered)
            self.assertIn("(inferred from mtime)", rendered)
            self.assertIn("opened_source: mtime_inferred", rendered)

    def test_run_timeouts_error_distinction_and_hybrid_evidence(self) -> None:
        # Repo .gitignore must ignore .specplane/evidence/
        gitignore = (REPO / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("**/.specplane/evidence/", gitignore)

        with tempfile.TemporaryDirectory() as tmp:
            repo = _copy_fixture(Path(tmp))
            specs = repo / "specs"
            _git_init_and_commit(repo)

            # 1. Run baseline change_active_sync with --record -> creates both local record and committed manifest
            with patch("sys.stdout", StringIO()):
                code = cli_main(
                    [
                        "run",
                        "--spec-root",
                        str(specs),
                        "--repo",
                        str(repo),
                        "--change",
                        "change_active_sync",
                        "--timeout",
                        "15",
                        "--record",
                    ]
                )
            self.assertEqual(code, 0)

            local_dir = repo / ".specplane" / "evidence" / "change_active_sync"
            self.assertTrue(local_dir.is_dir())
            run_files = list(local_dir.glob("*.json"))
            self.assertEqual(len(run_files), 1)
            rec = json.loads(run_files[0].read_text(encoding="utf-8"))
            for key in ("run_id", "timestamp", "spec_revision", "commit_sha", "sensors"):
                self.assertIn(key, rec)
            self.assertTrue(rec["commit_sha"])
            self.assertTrue(rec["spec_revision"].startswith("sha256:"))
            s0 = rec["sensors"][0]
            for key in (
                "criterion_id",
                "sensor_id",
                "outcome",
                "test_names",
                "skips",
                "duration_ms",
                "failure_detail",
            ):
                self.assertIn(key, s0)
            self.assertEqual(s0["sensor_id"], "sensor_billing_sync_ok")
            self.assertEqual(s0["criterion_id"], "criterion.billing_idempotent")
            self.assertEqual(s0["outcome"], "pass")

            # Committed manifest exists and is fresh initially
            manifest_path = specs / "changes" / "change_active_sync" / "evidence.json"
            self.assertTrue(manifest_path.is_file())
            kernel = load_kernel(specs)
            change = next(c for c in kernel.changes if c.change_id == "change_active_sync")
            fresh = check_evidence_staleness(kernel, change, repo=repo)
            self.assertTrue(fresh["exists"])
            self.assertFalse(fresh["stale"])
            self.assertEqual(fresh["stale_reasons"], [])

            # Mutating a touched live spec makes evidence.json stale (spec_revision_changed)
            cap_path = specs / "capabilities" / "capability.billing_sync.yaml"
            cap_path.write_text(
                cap_path.read_text(encoding="utf-8") + "# touched for staleness test\n",
                encoding="utf-8",
            )
            stale_spec = check_evidence_staleness(load_kernel(specs), change, repo=repo)
            self.assertTrue(stale_spec["stale"])
            self.assertIn("spec_revision_changed", stale_spec["stale_reasons"])

            # Committing the change also triggers commit_sha_changed
            subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "mutate spec"], cwd=repo, check=True)
            stale_both = check_evidence_staleness(load_kernel(specs), change, repo=repo)
            self.assertTrue(stale_both["stale"])
            self.assertIn("spec_revision_changed", stale_both["stale_reasons"])
            self.assertIn("commit_sha_changed", stale_both["stale_reasons"])

            # 2. Per-sensor timeout + distinction between timeout, infra_error, and assertion failure
            diag_dir = specs / "changes" / "change_diag_outcomes"
            diag_dir.mkdir(parents=True)
            (diag_dir / "proposal.yaml").write_text(
                yaml.safe_dump(
                    {
                        "id": "change_diag_outcomes",
                        "kind": "fix",
                        "status": "in-flight",
                        "opened": "2026-12-01",
                        "promise_ids": ["capability.user_auth"],
                        "why": "Verify outcome taxonomy",
                    },
                    sort_keys=False,
                ),
                encoding="utf-8",
            )
            (diag_dir / "success.yaml").write_text(
                yaml.safe_dump(
                    {
                        "sensors": [
                            {
                                "id": "s_timeout",
                                "must": "times out under per-sensor timeout_s",
                                "timeout_s": 0.3,
                                "run": {
                                    "argv": [sys.executable, "-c", "import time; time.sleep(10)"]
                                },
                            },
                            {
                                "id": "s_infra",
                                "must": "missing executable is infra_error",
                                "run": {"argv": ["definitely_nonexistent_binary_xyz_12345"]},
                            },
                            {
                                "id": "s_assert_fail",
                                "must": "nonzero exit is assertion failure",
                                "run": {
                                    "argv": [
                                        sys.executable,
                                        "-c",
                                        "import sys; sys.stderr.write('AssertionError: boom\\n'); sys.exit(1)",
                                    ]
                                },
                            },
                        ]
                    },
                    sort_keys=False,
                ),
                encoding="utf-8",
            )
            diag_payload = run_sensors(
                load_kernel(specs), "change_diag_outcomes", repo=repo, timeout=30
            )
            self.assertFalse(diag_payload["ok"])
            by_sid = {s["id"]: s for s in diag_payload["sensors"]}
            self.assertEqual(by_sid["s_timeout"]["outcome"], "timeout")
            self.assertEqual(by_sid["s_timeout"]["error_kind"], "timeout")
            self.assertEqual(by_sid["s_timeout"]["result"], "error")

            self.assertEqual(by_sid["s_infra"]["outcome"], "infra_error")
            self.assertEqual(by_sid["s_infra"]["error_kind"], "infra_error")
            self.assertEqual(by_sid["s_infra"]["result"], "error")

            self.assertEqual(by_sid["s_assert_fail"]["outcome"], "fail")
            self.assertEqual(by_sid["s_assert_fail"]["error_kind"], "assertion_failure")
            self.assertEqual(by_sid["s_assert_fail"]["result"], "fail")
            self.assertIn("AssertionError: boom", by_sid["s_assert_fail"]["failure_detail"])

    def test_usage_report_local_loop_friction_signals(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            home = tmp_path / "home"
            proj = tmp_path / "proj"
            home.mkdir()
            proj.mkdir()
            repo = _copy_fixture(tmp_path)
            specs = repo / "specs"

            saved = {k: os.environ.get(k) for k in ("SPECPLANE_HOME", "SPECPLANE_PROJECT_DIR", "SPECPLANE_TELEMETRY")}
            try:
                os.environ["SPECPLANE_HOME"] = str(home)
                os.environ["SPECPLANE_PROJECT_DIR"] = str(proj)
                os.environ["SPECPLANE_TELEMETRY"] = "1"

                # Trigger local blast events via CLI (records target_id locally for blast ONLY)
                with patch("sys.stdout", StringIO()), patch("sys.stderr", StringIO()):
                    self.assertEqual(
                        cli_main(["blast", "capability.user_auth", "--spec-root", str(specs)]), 0
                    )
                    self.assertEqual(
                        cli_main(["blast", "capability.user_auth", "--spec-root", str(specs)]), 0
                    )
                    self.assertEqual(
                        cli_main(["blast", "capability.billing_sync", "--spec-root", str(specs)]), 0
                    )
                    # Retrieve must NOT store target_id
                    self.assertEqual(
                        cli_main(["retrieve", "capability.rate_limiting", "--spec-root", str(specs)]),
                        0,
                    )

                raw_lines = (home / "events" / "events.jsonl").read_text(encoding="utf-8")
                self.assertNotIn("capability.rate_limiting", raw_lines)

                # Append synthetic timed retrieve/promote/check_sync events for deterministic ratio/lag
                now = time.time()
                extra = [
                    {
                        "event": "specplane.command.completed",
                        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 600)),
                        "command": "retrieve",
                        "invoked_via": "human_cli",
                        "result": "ok",
                    },
                    {
                        "event": "specplane.command.completed",
                        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 300)),
                        "command": "check_sync",
                        "invoked_via": "human_cli",
                        "result": "nonzero",
                    },
                    {
                        "event": "specplane.command.completed",
                        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 240)),
                        "command": "check_sync",
                        "invoked_via": "human_cli",
                        "result": "nonzero",
                    },
                    {
                        "event": "specplane.command.completed",
                        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 120)),
                        "command": "promote",
                        "invoked_via": "human_cli",
                        "result": "ok",
                    },
                ]
                with (home / "events" / "events.jsonl").open("a", encoding="utf-8") as fh:
                    for item in extra:
                        fh.write(json.dumps(item) + "\n")

                report = usage_report(now=now)
                friction = report["friction"]
                self.assertEqual(friction["retrieve_count"], 2)
                self.assertEqual(friction["promote_count"], 1)
                self.assertEqual(friction["retrieve_to_promote_ratio"], 2.0)
                self.assertEqual(friction["retrieve_to_promote_lag_s"], 480.0)
                self.assertEqual(friction["check_sync_failures"], 2)
                self.assertEqual(
                    friction["top_blasted_ids"],
                    [
                        {"id": "capability.user_auth", "count": 2},
                        {"id": "capability.billing_sync", "count": 1},
                    ],
                )
            finally:
                for key, val in saved.items():
                    if val is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = val

    def test_empty_change_yaml_and_py311_test_name_extraction(self) -> None:
        from kernel import _extract_test_names

        # 1. Python 3.11+ verbose unittest lines must not duplicate .method suffix
        out = (
            "test_ok (test_mod.Suite.test_ok) ... ok\n"
            "test_legacy (test_mod.Suite) ... ok\n"
        )
        names = _extract_test_names({}, out)
        self.assertEqual(names, ["test_mod.Suite.test_ok", "test_mod.Suite.test_legacy"])

        # 2. Empty 0-byte change YAML files must fail with change-schema errors
        with tempfile.TemporaryDirectory() as tmp:
            repo = _copy_fixture(Path(tmp))
            specs = repo / "specs"
            empty_dir = specs / "changes" / "change_empty_yaml"
            empty_dir.mkdir(parents=True)
            (empty_dir / "proposal.yaml").write_text("", encoding="utf-8")
            (empty_dir / "delta.yaml").write_text("", encoding="utf-8")
            (empty_dir / "success.yaml").write_text("", encoding="utf-8")
            report = validate(specs)
            schema_errors = [
                f for f in report.findings
                if f.severity == "error" and f.rule == "change-schema" and "change_empty_yaml" in str(f.path)
            ]
            self.assertEqual(len(schema_errors), 3)


if __name__ == "__main__":
    unittest.main()
