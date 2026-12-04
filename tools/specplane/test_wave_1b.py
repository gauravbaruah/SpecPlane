#!/usr/bin/env python3
"""Unit tests for SpecPlane Wave 1B (Milestone M1: R2 Promote-Before-Merge, Delta Ops, Governance, Initkit & Skill)."""

from __future__ import annotations

import filecmp
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("SPECPLANE_TELEMETRY", "0")

import yaml

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[1]
CLI = ROOT / "cli.py"
GATE = ROOT / "ci_gate.py"
GOLDEN = ROOT / "testdata" / "golden" / "messy_auth" / "specs"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from initkit import init_kit, uninstall_kit  # noqa: E402
from kernel import (  # noqa: E402
    acceptance_of,
    activation_of,
    bit_of,
    build_acceptance_criteria,
    change_ledger,
    check_evidence_staleness,
    check_sync,
    format_checklist,
    lifecycle_summary,
    list_gaps,
    load_kernel,
    merge_governance_policy,
    packet_inconsistencies,
    promote_change,
    record_external_evidence,
    resolve_change,
    retrieve,
    run_sensors,
    sign_off_criterion,
    success_criteria,
    success_sensors,
)
from mcp_stdio import dispatch as mcp_dispatch, handle_message as mcp_handle_message  # noqa: E402
from validate import (  # noqa: E402
    ACCEPTANCE_VALUES,
    ACTIVATION_VALUES,
    EXECUTION_MODES,
    TEST_TYPES,
    validate,
)
from view import build_payload, write_site  # noqa: E402


def _git(repo: Path, *args: str) -> None:
    subprocess.check_call(
        ["git", "-c", "user.email=test@example.com", "-c", "user.name=test", *args],
        cwd=repo,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _write_capability(spec_root: Path, cap_id: str, responsibilities: list[str], *, version: str = "1.0.0") -> Path:
    cap_dir = spec_root / "capabilities"
    cap_dir.mkdir(parents=True, exist_ok=True)
    resp_lines = "\n".join(f'  - "{item}"' for item in responsibilities)
    content = (
        f"meta:\n"
        f'  id: "{cap_id}"\n'
        f'  version: "{version}"\n'
        f'  level: "capability"\n'
        f'  status: "active"\n'
        f'  introduced_in: "{version}"\n'
        f'  owner: "team-core"\n'
        f'  last_updated: "2026-01-01"\n'
        f'summary: "Test capability {cap_id}"\n'
        f"responsibilities:\n"
        f"{resp_lines}\n"
        f"changelog:\n"
        f'  - date: "2026-01-01"\n'
        f'    author: "seed"\n'
        f'    summary: "Initial version"\n'
        f"    breaking: false\n"
    )
    path = cap_dir / f"{cap_id}.yaml"
    path.write_text(content, encoding="utf-8")
    return path


def _write_change(
    spec_root: Path,
    slug: str,
    proposal_yaml: str,
    delta_yaml: str | None = None,
    success_yaml: str | None = None,
) -> Path:
    folder = spec_root / "changes" / slug
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "proposal.yaml").write_text(proposal_yaml, encoding="utf-8")
    if delta_yaml is not None:
        (folder / "delta.yaml").write_text(delta_yaml, encoding="utf-8")
    if success_yaml is not None:
        (folder / "success.yaml").write_text(success_yaml, encoding="utf-8")
    return folder


class TestWave1BR2(unittest.TestCase):
    def test_promote_dry_run_preview_and_zero_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            spec_root = repo / "specs"
            cap_path = _write_capability(
                spec_root, "capability.widget_api", ["Serve widget responses in under 50ms"]
            )
            before_cap = cap_path.read_text(encoding="utf-8")
            change_dir = _write_change(
                spec_root,
                "add_rate_limit",
                (
                    'id: "add_rate_limit"\n'
                    'kind: "evolve"\n'
                    'status: "in-flight"\n'
                    'opened: "2026-12-03"\n'
                    "promise_ids:\n"
                    "  - capability.widget_api\n"
                    'why: "Add rate limiting"\n'
                ),
                (
                    'change_id: "add_rate_limit"\n'
                    'kind: "evolve"\n'
                    "MODIFIED:\n"
                    "  - id: capability.widget_api\n"
                    '    summary: "Enforce 100 req/s rate limit"\n'
                ),
            )
            before_proposal = (change_dir / "proposal.yaml").read_text(encoding="utf-8")

            proc = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "promote",
                    "--dry-run",
                    "add_rate_limit",
                    "--spec-root",
                    str(spec_root),
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("dry_run: true", proc.stdout)
            self.assertIn("diffs:", proc.stdout)
            self.assertIn('-  version: "1.0.0"', proc.stdout)
            self.assertIn('+  version: "1.0.1"', proc.stdout)
            self.assertIn('+  - "Enforce 100 req/s rate limit"', proc.stdout)

            # Verify zero files modified and folder not moved
            self.assertEqual(cap_path.read_text(encoding="utf-8"), before_cap)
            self.assertEqual((change_dir / "proposal.yaml").read_text(encoding="utf-8"), before_proposal)
            self.assertTrue(change_dir.is_dir())
            self.assertFalse((spec_root / "changes" / "_archive" / "add_rate_limit").exists())

    def test_promote_dry_run_detects_open_change_overlap_and_stale_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            spec_root = repo / "specs"
            cap_path = _write_capability(
                spec_root, "capability.widget_api", ["Serve widget responses in under 50ms"]
            )
            before_cap = cap_path.read_text(encoding="utf-8")
            _write_change(
                spec_root,
                "change_alpha",
                (
                    'id: "change_alpha"\n'
                    'kind: "evolve"\n'
                    'status: "in-flight"\n'
                    'opened: "2026-12-03"\n'
                    "promise_ids:\n"
                    "  - capability.widget_api\n"
                    'why: "Alpha update"\n'
                ),
                (
                    'change_id: "change_alpha"\n'
                    'kind: "evolve"\n'
                    "MODIFIED:\n"
                    "  - id: capability.widget_api\n"
                    '    op: replace\n'
                    '    match: "Serve widget responses in under 50ms"\n'
                    '    summary: "Serve widget responses in under 25ms"\n'
                ),
            )
            other_dir = _write_change(
                spec_root,
                "change_beta",
                (
                    'id: "change_beta"\n'
                    'kind: "evolve"\n'
                    'status: "in-flight"\n'
                    'opened: "2026-12-03"\n'
                    "promise_ids:\n"
                    "  - capability.widget_api\n"
                    'why: "Beta conflicting update"\n'
                ),
                (
                    'change_id: "change_beta"\n'
                    'kind: "evolve"\n'
                    "MODIFIED:\n"
                    "  - id: capability.widget_api\n"
                    '    op: replace\n'
                    '    match: "Serve widget responses in under 50ms"\n'
                    '    summary: "Serve widget responses in under 10ms"\n'
                ),
            )

            # 1. Semantic overlap conflict exits non-zero
            proc = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "promote",
                    "--dry-run",
                    "change_alpha",
                    "--spec-root",
                    str(spec_root),
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("conflicts:", proc.stdout)
            self.assertIn("change_beta", proc.stdout)
            self.assertIn("capability.widget_api", proc.stdout)
            self.assertEqual(cap_path.read_text(encoding="utf-8"), before_cap)

            # 2. Remove overlapping change, add stale evidence.json -> exits non-zero
            shutil.rmtree(other_dir)
            _git(repo, "init")
            _git(repo, "add", "specs")
            _git(repo, "commit", "-m", "seed")
            evidence_path = spec_root / "changes" / "change_alpha" / "evidence.json"
            evidence_path.write_text(
                json.dumps(
                    {
                        "latest_run_id": "run-old",
                        "spec_revision": "sha256:0000000000000000",
                        "commit_sha": "deadbeef",
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            proc2 = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "promote",
                    "--dry-run",
                    "change_alpha",
                    "--spec-root",
                    str(spec_root),
                    "--repo",
                    str(repo),
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc2.returncode, 1, proc2.stdout + proc2.stderr)
            self.assertIn("stale_evidence:", proc2.stdout)
            self.assertIn("stale evidence.json", proc2.stdout)
            self.assertEqual(cap_path.read_text(encoding="utf-8"), before_cap)

    def test_delta_op_replace_in_place_and_missing_target_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            spec_root = Path(tmp) / "specs"
            cap_path = _write_capability(
                spec_root,
                "capability.widget_api",
                [
                    "Serve widget responses in under 50ms",
                    "Log structured audit events",
                ],
            )
            _write_change(
                spec_root,
                "tighten_sla",
                (
                    'id: "tighten_sla"\n'
                    'kind: "evolve"\n'
                    'status: "in-flight"\n'
                    'opened: "2026-12-03"\n'
                    "promise_ids:\n"
                    "  - capability.widget_api\n"
                    'why: "Tighten SLA"\n'
                ),
                (
                    'change_id: "tighten_sla"\n'
                    'kind: "evolve"\n'
                    "MODIFIED:\n"
                    "  - id: capability.widget_api\n"
                    '    op: replace\n'
                    '    match: "Serve widget responses in under 50ms"\n'
                    '    summary: "Serve widget responses in under 20ms"\n'
                ),
            )
            kernel = load_kernel(spec_root)
            payload = promote_change(kernel, "tighten_sla", today="2026-12-03")
            self.assertTrue(payload["ok"], payload)
            loaded = yaml.safe_load(cap_path.read_text(encoding="utf-8"))
            self.assertEqual(
                loaded["responsibilities"],
                [
                    "Serve widget responses in under 20ms",
                    "Log structured audit events",
                ],
            )
            self.assertEqual(loaded["meta"]["version"], "1.0.1")
            # Re-load kernel and verify archived packet consistency
            kernel2 = load_kernel(spec_root)
            _, archived = resolve_change(kernel2, "tighten_sla")
            self.assertIsNotNone(archived)
            assert archived is not None
            self.assertEqual(packet_inconsistencies(kernel2, archived, "tighten_sla"), [])

            # Missing target fails preflight cleanly without mutating file
            before = cap_path.read_text(encoding="utf-8")
            _write_change(
                spec_root,
                "bad_replace",
                (
                    'id: "bad_replace"\n'
                    'kind: "evolve"\n'
                    'status: "in-flight"\n'
                    'opened: "2026-12-03"\n'
                    "promise_ids:\n"
                    "  - capability.widget_api\n"
                    'why: "Non-existent match"\n'
                ),
                (
                    'change_id: "bad_replace"\n'
                    'kind: "evolve"\n'
                    "REPLACED:\n"
                    "  - id: capability.widget_api\n"
                    '    match: "Clause that does not exist"\n'
                    '    summary: "Replacement text"\n'
                ),
            )
            kernel3 = load_kernel(spec_root)
            bad = promote_change(kernel3, "bad_replace", today="2026-12-03")
            self.assertFalse(bad["ok"])
            self.assertTrue(any("replace target not found" in p for p in bad["problems"]), bad)
            self.assertEqual(cap_path.read_text(encoding="utf-8"), before)

    def test_delta_op_retire_with_and_without_successor(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            spec_root = Path(tmp) / "specs"
            old_path = _write_capability(spec_root, "capability.old_api", ["Serve v1 responses"])
            _write_capability(spec_root, "capability.new_api", ["Serve v2 responses"])
            legacy_path = _write_capability(spec_root, "capability.legacy_job", ["Run nightly batch"])

            # 1. Retire with unknown successor fails preflight
            _write_change(
                spec_root,
                "retire_bad_succ",
                (
                    'id: "retire_bad_succ"\n'
                    'kind: "evolve"\n'
                    'status: "in-flight"\n'
                    'opened: "2026-12-03"\n'
                    "promise_ids:\n"
                    "  - capability.old_api\n"
                    'why: "Retire old API"\n'
                ),
                (
                    'change_id: "retire_bad_succ"\n'
                    'kind: "evolve"\n'
                    "MODIFIED:\n"
                    "  - id: capability.old_api\n"
                    '    op: retire\n'
                    '    successor: capability.missing_api\n'
                ),
            )
            bad = promote_change(load_kernel(spec_root), "retire_bad_succ", today="2026-12-03")
            self.assertFalse(bad["ok"])
            self.assertTrue(any("retire successor not found" in p for p in bad["problems"]), bad)
            shutil.rmtree(spec_root / "changes" / "retire_bad_succ")

            # 2. Retire with valid successor -> deprecated + deprecated_in + replaced_by
            _write_change(
                spec_root,
                "retire_old_api",
                (
                    'id: "retire_old_api"\n'
                    'kind: "evolve"\n'
                    'status: "in-flight"\n'
                    'opened: "2026-12-03"\n'
                    "promise_ids:\n"
                    "  - capability.old_api\n"
                    'why: "Migrate to v2"\n'
                ),
                (
                    'change_id: "retire_old_api"\n'
                    'kind: "evolve"\n'
                    "MODIFIED:\n"
                    "  - id: capability.old_api\n"
                    '    op: retire\n'
                    '    successor: capability.new_api\n'
                    '    summary: "Superseded by capability.new_api"\n'
                ),
            )
            res1 = promote_change(load_kernel(spec_root), "retire_old_api", today="2026-12-03")
            self.assertTrue(res1["ok"], res1)
            old_loaded = yaml.safe_load(old_path.read_text(encoding="utf-8"))
            self.assertEqual(old_loaded["meta"]["status"], "deprecated")
            self.assertEqual(old_loaded["meta"]["deprecated_in"], "1.0.1")
            self.assertEqual(old_loaded["meta"]["replaced_by"], "capability.new_api")
            k1 = load_kernel(spec_root)
            self.assertEqual(bit_of(k1.by_id["capability.old_api"]), "replaced")
            self.assertEqual(validate(spec_root).errors, [])
            _, arch1 = resolve_change(k1, "retire_old_api")
            assert arch1 is not None
            self.assertEqual(packet_inconsistencies(k1, arch1, "retire_old_api"), [])

            # 3. Retire without successor via top-level RETIRED -> archived
            _write_change(
                spec_root,
                "retire_legacy_job",
                (
                    'id: "retire_legacy_job"\n'
                    'kind: "evolve"\n'
                    'status: "in-flight"\n'
                    'opened: "2026-12-03"\n'
                    "promise_ids:\n"
                    "  - capability.legacy_job\n"
                    'why: "Sunset batch job"\n'
                ),
                (
                    'change_id: "retire_legacy_job"\n'
                    'kind: "evolve"\n'
                    "RETIRED:\n"
                    "  - id: capability.legacy_job\n"
                    '    summary: "No longer needed"\n'
                ),
            )
            res2 = promote_change(load_kernel(spec_root), "retire_legacy_job", today="2026-12-03")
            self.assertTrue(res2["ok"], res2)
            legacy_loaded = yaml.safe_load(legacy_path.read_text(encoding="utf-8"))
            self.assertEqual(legacy_loaded["meta"]["status"], "archived")
            k2 = load_kernel(spec_root)
            self.assertEqual(bit_of(k2.by_id["capability.legacy_job"]), "replaced")
            self.assertEqual(validate(spec_root).errors, [])
            _, arch2 = resolve_change(k2, "retire_legacy_job")
            assert arch2 is not None
            self.assertEqual(packet_inconsistencies(k2, arch2, "retire_legacy_job"), [])

    def test_merge_governance_deferred_and_no_spec_impact(self) -> None:
        # 1. Valid deferred passes validate & ci_gate
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            shutil.copytree(GOLDEN, repo / "specs")
            _git(repo, "init")
            _git(repo, "add", "specs")
            _git(repo, "commit", "-m", "base")

            _write_change(
                repo / "specs",
                "defer_dark_launch",
                (
                    'id: "defer_dark_launch"\n'
                    'kind: "evolve"\n'
                    'status: "in-flight"\n'
                    'opened: "2026-12-03"\n'
                    'merge_policy: "deferred"\n'
                    "deferred:\n"
                    '  reason: "Behind feature flag until pilot sign-off"\n'
                    '  owner: "alice"\n'
                    '  due: "2026-12-20"\n'
                    "promise_ids:\n"
                    "  - component.banner\n"
                    'why: "Dark launch"\n'
                ),
            )
            self.assertEqual(validate(repo / "specs").errors, [])
            k = load_kernel(repo / "specs")
            _, ch = resolve_change(k, "defer_dark_launch")
            assert ch is not None
            gov = merge_governance_policy(ch)
            self.assertEqual(gov["policy"], "deferred")
            self.assertTrue(gov["valid"])

            _git(repo, "add", "specs")
            _git(repo, "commit", "-m", "deferred PR")
            proc = subprocess.run(
                [
                    sys.executable,
                    str(GATE),
                    "--repo",
                    str(repo),
                    "--base",
                    "HEAD~1",
                    "--spec-root",
                    str(repo / "specs"),
                    "--apply-diff",
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("ci_gate deferred: defer_dark_launch", proc.stdout)

        # 2. Invalid deferred (missing owner & due/trigger) fails validate & ci_gate
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            shutil.copytree(GOLDEN, repo / "specs")
            _git(repo, "init")
            _git(repo, "add", "specs")
            _git(repo, "commit", "-m", "base")

            _write_change(
                repo / "specs",
                "bad_defer",
                (
                    'id: "bad_defer"\n'
                    'kind: "evolve"\n'
                    'status: "in-flight"\n'
                    'opened: "2026-12-03"\n'
                    'merge_policy: "deferred"\n'
                    "deferred:\n"
                    '  reason: "Will do later"\n'
                    "promise_ids:\n"
                    "  - component.banner\n"
                    'why: "Missing owner and due"\n'
                ),
            )
            errors = [f.message for f in validate(repo / "specs").errors]
            self.assertTrue(any("owner" in e for e in errors), errors)
            self.assertTrue(any("due" in e or "trigger" in e for e in errors), errors)
            _git(repo, "add", "specs")
            _git(repo, "commit", "-m", "bad deferred PR")
            proc = subprocess.run(
                [
                    sys.executable,
                    str(GATE),
                    "--repo",
                    str(repo),
                    "--base",
                    "HEAD~1",
                    "--spec-root",
                    str(repo / "specs"),
                    "--apply-diff",
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("ci_gate deferred invalid: bad_defer", proc.stdout)

        # 3. no_spec_impact via proposal.yaml (no delta.yaml / promise_ids needed)
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            shutil.copytree(GOLDEN, repo / "specs")
            _git(repo, "init")
            _git(repo, "add", "specs")
            _git(repo, "commit", "-m", "base")

            _write_change(
                repo / "specs",
                "fmt_only",
                (
                    'id: "fmt_only"\n'
                    'merge_policy: "no_spec_impact"\n'
                    'reason: "Comment and formatting cleanup only"\n'
                ),
            )
            report = validate(repo / "specs")
            self.assertEqual(report.errors, [])
            fmt_warnings = [w for w in report.warnings if "fmt_only" in str(w.path)]
            self.assertEqual(fmt_warnings, [])
            _git(repo, "add", "specs")
            _git(repo, "commit", "-m", "no spec impact proposal")
            proc = subprocess.run(
                [
                    sys.executable,
                    str(GATE),
                    "--repo",
                    str(repo),
                    "--base",
                    "HEAD~1",
                    "--spec-root",
                    str(repo / "specs"),
                    "--apply-diff",
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("ci_gate no_spec_impact: Comment and formatting cleanup only", proc.stdout)

        # 4. no_spec_impact via CLI flag & commit trailer (and empty reason rejected)
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            shutil.copytree(GOLDEN, repo / "specs")
            _git(repo, "init")
            _git(repo, "add", "specs")
            _git(repo, "commit", "-m", "base")
            (repo / "README.md").write_text("typo fix\n", encoding="utf-8")
            _git(repo, "add", "README.md")
            _git(repo, "commit", "-m", "docs fix\n\nSpecPlane-No-Spec-Impact: typo fix only")

            # Empty CLI reason fails
            bad_flag = subprocess.run(
                [
                    sys.executable,
                    str(GATE),
                    "--repo",
                    str(repo),
                    "--base",
                    "HEAD~1",
                    "--spec-root",
                    str(repo / "specs"),
                    "--apply-diff",
                    "--no-spec-impact",
                    "   ",
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(bad_flag.returncode, 1)

            # Commit trailer succeeds
            trailer_ok = subprocess.run(
                [
                    sys.executable,
                    str(GATE),
                    "--repo",
                    str(repo),
                    "--base",
                    "HEAD~1",
                    "--spec-root",
                    str(repo / "specs"),
                    "--apply-diff",
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(trailer_ok.returncode, 0, trailer_ok.stdout + trailer_ok.stderr)
            self.assertIn("ci_gate no_spec_impact: typo fix only", trailer_ok.stdout)

    def test_initkit_gitignore_and_implement_skill_parity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            code, notes = init_kit(dest, REPO)
            self.assertEqual(code, 0, notes)
            ignore = (dest / ".gitignore").read_text(encoding="utf-8")
            self.assertIn("**/.specplane/view/", ignore)
            self.assertIn("**/.specplane/evidence/", ignore)
            self.assertNotIn(".specplane/\n", ignore)

            ucode, unotes = uninstall_kit(dest)
            self.assertEqual(ucode, 0, unotes)
            self.assertFalse((dest / ".gitignore").exists())

        # Verify custom lines in .gitignore are preserved on uninstall
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            (dest / ".gitignore").write_text("node_modules/\n", encoding="utf-8")
            code, _ = init_kit(dest, REPO)
            self.assertEqual(code, 0)
            ignore = (dest / ".gitignore").read_text(encoding="utf-8")
            self.assertIn("node_modules/", ignore)
            self.assertIn("**/.specplane/view/", ignore)
            self.assertIn("**/.specplane/evidence/", ignore)
            ucode, _ = uninstall_kit(dest)
            self.assertEqual(ucode, 0)
            self.assertEqual((dest / ".gitignore").read_text(encoding="utf-8"), "node_modules/\n")

        # Verify specplane-implement skill documents promote --dry-run and parity holds
        agent_skill = REPO / ".agents" / "skills" / "specplane-implement" / "SKILL.md"
        cursor_skill = REPO / ".cursor" / "skills" / "specplane-implement" / "SKILL.md"
        text = agent_skill.read_text(encoding="utf-8")
        self.assertIn("promote --dry-run", text)
        self.assertIn("right before merge", text.lower())
        self.assertEqual(text, cursor_skill.read_text(encoding="utf-8"))

        cmp = filecmp.dircmp(REPO / ".agents" / "skills", REPO / ".cursor" / "skills")
        self.assertEqual(cmp.left_only, [])
        self.assertEqual(cmp.right_only, [])
        self.assertEqual(cmp.diff_files, [])

    def test_retire_with_successor_when_meta_ends_with_block_tags_list(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            spec_root = Path(tmp) / "specs"
            (spec_root / "capabilities").mkdir(parents=True, exist_ok=True)
            old_path = spec_root / "capabilities" / "capability.old_tagged.yaml"
            old_path.write_text(
                (
                    "meta:\n"
                    '  id: "capability.old_tagged"\n'
                    '  level: "capability"\n'
                    '  name: "Old Tagged"\n'
                    '  version: "1.0.0"\n'
                    '  introduced_in: "1.0.0"\n'
                    '  status: "active"\n'
                    '  owner: "team-core"\n'
                    '  last_updated: "2026-01-01"\n'
                    "  tags:\n"
                    '    - "kernel"\n'
                    '    - "legacy"\n'
                    "\n"
                    'purpose: "Serve legacy tagged capability."\n'
                    "\n"
                    "responsibilities:\n"
                    '  - "Serve legacy tagged requests"\n'
                    "\n"
                    "changelog:\n"
                    '  - date: "2026-01-01"\n'
                    '    author: "seed"\n'
                    '    summary: "Initial version"\n'
                    "    breaking: false\n"
                ),
                encoding="utf-8",
            )
            _write_capability(
                spec_root, "capability.new_tagged", ["Serve replacement tagged requests"]
            )
            _write_change(
                spec_root,
                "retire_tagged",
                (
                    'id: "retire_tagged"\n'
                    'kind: "evolve"\n'
                    'status: "in-flight"\n'
                    'opened: "2026-12-03"\n'
                    "promise_ids:\n"
                    "  - capability.old_tagged\n"
                    'why: "Retire tagged capability in favor of replacement"\n'
                ),
                (
                    'change_id: "retire_tagged"\n'
                    'kind: "evolve"\n'
                    "RETIRED:\n"
                    "  - id: capability.old_tagged\n"
                    '    successor: capability.new_tagged\n'
                    '    summary: "Superseded by capability.new_tagged"\n'
                ),
            )
            self.assertEqual(validate(spec_root).errors, [])

            res = promote_change(load_kernel(spec_root), "retire_tagged", today="2026-12-03")
            self.assertTrue(res["ok"], res)

            raw_after = old_path.read_text(encoding="utf-8")
            loaded = yaml.safe_load(raw_after)
            self.assertIsInstance(loaded, dict)
            self.assertEqual(loaded["meta"]["status"], "deprecated")
            self.assertEqual(loaded["meta"]["deprecated_in"], "1.0.1")
            self.assertEqual(loaded["meta"]["replaced_by"], "capability.new_tagged")
            self.assertEqual(loaded["meta"]["tags"], ["kernel", "legacy"])
            self.assertIn('\n  deprecated_in: "1.0.1"\n  replaced_by: "capability.new_tagged"\n\npurpose:', raw_after)

            self.assertEqual(validate(spec_root).errors, [])
            k_after = load_kernel(spec_root)
            self.assertEqual(bit_of(k_after.by_id["capability.old_tagged"]), "replaced")
            _, archived = resolve_change(k_after, "retire_tagged")
            self.assertIsNotNone(archived)
            assert archived is not None
            self.assertEqual(packet_inconsistencies(k_after, archived, "retire_tagged"), [])

    def test_promote_rejects_unknown_delta_op_without_writing_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            spec_root = Path(tmp) / "specs"
            cap_path = _write_capability(
                spec_root, "capability.widget_api", ["Serve widget responses in under 50ms"]
            )
            before_text = cap_path.read_text(encoding="utf-8")
            change_dir = _write_change(
                spec_root,
                "typo_op_change",
                (
                    'id: "typo_op_change"\n'
                    'kind: "evolve"\n'
                    'status: "in-flight"\n'
                    'opened: "2026-12-03"\n'
                    "promise_ids:\n"
                    "  - capability.widget_api\n"
                    'why: "Accidental typo in delta op"\n'
                ),
                (
                    'change_id: "typo_op_change"\n'
                    'kind: "evolve"\n'
                    "MODIFIED:\n"
                    "  - id: capability.widget_api\n"
                    '    op: rplace\n'
                    '    summary: "Should not be applied"\n'
                ),
            )

            res = promote_change(load_kernel(spec_root), "typo_op_change", today="2026-12-03")
            self.assertFalse(res["ok"], res)
            self.assertTrue(
                any("invalid delta op 'rplace' on capability.widget_api" in p for p in res["problems"]),
                res,
            )
            self.assertEqual(cap_path.read_text(encoding="utf-8"), before_text)
            self.assertTrue(change_dir.is_dir())
            self.assertFalse((spec_root / "changes" / "_archive" / "typo_op_change").exists())


class TestWave1BR3(unittest.TestCase):
    def _write_spec_with_lifecycle(
        self,
        spec_root: Path,
        spec_id: str,
        *,
        level: str = "capability",
        status: str = "active",
        acceptance: str | int | bool | None = None,
        activation: str | int | bool | None = None,
        extra_body: str = "",
    ) -> Path:
        folder_map = {
            "capability": "capabilities",
            "component": "components",
            "foundation": "foundations",
            "system": "system",
            "container": "containers",
        }
        target_dir = spec_root / folder_map[level]
        target_dir.mkdir(parents=True, exist_ok=True)
        meta_lines = [
            "meta:",
            f'  id: "{spec_id}"',
            '  version: "1.0.0"',
            f'  level: "{level}"',
            f'  status: "{status}"',
            '  introduced_in: "1.0.0"',
            '  owner: "team-core"',
            '  last_updated: "2026-12-03"',
            f'  purpose: "Test spec {spec_id}"',
        ]
        if acceptance is not None:
            if isinstance(acceptance, str):
                meta_lines.append(f'  acceptance: "{acceptance}"')
            elif isinstance(acceptance, bool):
                meta_lines.append(f"  acceptance: {'true' if acceptance else 'false'}")
            else:
                meta_lines.append(f"  acceptance: {acceptance}")
        if activation is not None:
            if isinstance(activation, str):
                meta_lines.append(f'  activation: "{activation}"')
            elif isinstance(activation, bool):
                meta_lines.append(f"  activation: {'true' if activation else 'false'}")
            else:
                meta_lines.append(f"  activation: {activation}")
        body = (
            "\n".join(meta_lines)
            + "\nresponsibilities:\n"
            + f'  - "Deliver {spec_id} behavior"\n'
            + extra_body
            + "changelog:\n"
            + '  - date: "2026-12-03"\n'
            + '    author: "seed"\n'
            + '    summary: "Initial version"\n'
            + "    breaking: false\n"
        )
        path = target_dir / f"{spec_id}.yaml"
        path.write_text(body, encoding="utf-8")
        return path

    def test_validate_meta_acceptance_and_activation_enums(self) -> None:
        self.assertEqual(ACCEPTANCE_VALUES, {"pending", "accepted", "rejected", "deferred"})
        self.assertEqual(ACTIVATION_VALUES, {"off", "pilot", "on"})

        with tempfile.TemporaryDirectory() as tmp:
            spec_root = Path(tmp) / "specs"
            # Normal omitted defaults pass cleanly
            self._write_spec_with_lifecycle(spec_root, "capability.normal_spec")
            self.assertEqual(validate(spec_root).errors, [])

            # All valid enum combinations pass cleanly
            for idx, acc in enumerate(sorted(ACCEPTANCE_VALUES)):
                self._write_spec_with_lifecycle(
                    spec_root, f"capability.valid_acc_{idx}", acceptance=acc
                )
            for idx, act in enumerate(sorted(ACTIVATION_VALUES)):
                self._write_spec_with_lifecycle(
                    spec_root, f"capability.valid_act_{idx}", activation=act
                )
            self.assertEqual(validate(spec_root).errors, [])

            # Invalid enum string rejected
            bad_acc = self._write_spec_with_lifecycle(
                spec_root, "capability.bad_acc", acceptance="approved"
            )
            bad_act = self._write_spec_with_lifecycle(
                spec_root, "capability.bad_act", activation="enabled"
            )
            # Non-string types (int / YAML bool) rejected
            bad_acc_type = self._write_spec_with_lifecycle(
                spec_root, "capability.bad_acc_type", acceptance=123
            )
            bad_act_bool = self._write_spec_with_lifecycle(
                spec_root, "capability.bad_act_bool", activation=False
            )
            report = validate(spec_root)
            lifecycle_errors = [f for f in report.errors if f.rule == "meta-lifecycle"]
            error_paths = {f.path for f in lifecycle_errors}
            self.assertEqual(
                error_paths,
                {bad_acc, bad_act, bad_acc_type, bad_act_bool},
                [f.format() for f in report.errors],
            )

    def test_lifecycle_helpers_and_cli_surfacing_retrieve_history_list_gaps(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            spec_root = repo / "specs"
            self._write_spec_with_lifecycle(spec_root, "capability.normal_cap")
            self._write_spec_with_lifecycle(
                spec_root,
                "capability.dark_cap",
                acceptance="pending",
                activation="off",
            )
            self._write_spec_with_lifecycle(
                spec_root,
                "capability.pilot_cap",
                activation="pilot",
            )
            kernel = load_kernel(spec_root)

            # Helpers
            normal_doc = kernel.by_id["capability.normal_cap"]
            self.assertEqual(acceptance_of(normal_doc), "")
            self.assertEqual(activation_of(normal_doc), "")
            normal_lc = lifecycle_summary(normal_doc)
            self.assertEqual(normal_lc["bit"], "live")
            self.assertEqual(normal_lc["acceptance"], "accepted")
            self.assertFalse(normal_lc["acceptance_explicit"])
            self.assertEqual(normal_lc["activation"], "on")
            self.assertFalse(normal_lc["activation_explicit"])
            self.assertFalse(normal_lc["merged_dark"])

            dark_doc = kernel.by_id["capability.dark_cap"]
            self.assertEqual(acceptance_of(dark_doc), "pending")
            self.assertEqual(activation_of(dark_doc), "off")
            dark_lc = lifecycle_summary(dark_doc)
            self.assertTrue(dark_lc["merged_dark"])
            self.assertTrue(dark_lc["acceptance_explicit"])
            self.assertTrue(dark_lc["activation_explicit"])

            # retrieve payload & CLI output
            normal_ret = retrieve(kernel, "capability.normal_cap")
            assert normal_ret is not None
            self.assertEqual(normal_ret["acceptance"], "accepted")
            self.assertEqual(normal_ret["activation"], "on")
            self.assertFalse(normal_ret["merged_dark"])

            dark_ret = retrieve(kernel, "capability.dark_cap")
            assert dark_ret is not None
            self.assertEqual(dark_ret["acceptance"], "pending")
            self.assertEqual(dark_ret["activation"], "off")
            self.assertTrue(dark_ret["merged_dark"])

            proc_normal = subprocess.run(
                [sys.executable, str(CLI), "retrieve", "capability.normal_cap", "--spec-root", str(spec_root)],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc_normal.returncode, 0, proc_normal.stderr)
            self.assertIn("bit: live", proc_normal.stdout)
            self.assertNotIn("merged_dark:", proc_normal.stdout)
            self.assertNotIn("acceptance:", proc_normal.stdout)
            self.assertNotIn("activation:", proc_normal.stdout)

            proc_dark = subprocess.run(
                [sys.executable, str(CLI), "retrieve", "capability.dark_cap", "--spec-root", str(spec_root)],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc_dark.returncode, 0, proc_dark.stderr)
            self.assertIn("bit: live", proc_dark.stdout)
            self.assertIn("acceptance: pending", proc_dark.stdout)
            self.assertIn("activation: off", proc_dark.stdout)
            self.assertIn("merged_dark: true", proc_dark.stdout)

            # history CLI output surfaces spec lifecycle
            proc_hist = subprocess.run(
                [sys.executable, str(CLI), "history", "--spec-id", "capability.dark_cap", "--spec-root", str(spec_root)],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc_hist.returncode, 0, proc_hist.stderr)
            self.assertIn("bit: live", proc_hist.stdout)
            self.assertIn("acceptance: pending", proc_hist.stdout)
            self.assertIn("activation: off", proc_hist.stdout)
            self.assertIn("merged_dark: true", proc_hist.stdout)

            # list_gaps payload & CLI output
            gaps = list_gaps(kernel, repo=repo)
            self.assertEqual(gaps["pending_acceptance"], ["capability.dark_cap"])
            self.assertEqual(gaps["inactive_live"], ["capability.dark_cap", "capability.pilot_cap"])
            proc_gaps = subprocess.run(
                [sys.executable, str(CLI), "list_gaps", "--spec-root", str(spec_root), "--repo", str(repo)],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc_gaps.returncode, 0, proc_gaps.stderr)
            self.assertIn("pending_acceptance:", proc_gaps.stdout)
            self.assertIn("inactive_live:", proc_gaps.stdout)
            self.assertIn("capability.dark_cap", proc_gaps.stdout)
            self.assertIn("capability.pilot_cap", proc_gaps.stdout)

    def test_run_record_and_promote_record_mirror_lifecycle_into_evidence_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            spec_root = repo / "specs"
            self._write_spec_with_lifecycle(
                spec_root,
                "capability.dark_feature",
                acceptance="pending",
                activation="off",
            )
            change_dir = _write_change(
                spec_root,
                "dark_launch",
                (
                    'id: "dark_launch"\n'
                    'kind: "evolve"\n'
                    'status: "in-flight"\n'
                    'opened: "2026-12-03"\n'
                    "promise_ids:\n"
                    "  - capability.dark_feature\n"
                    'why: "Merge behind feature flag"\n'
                ),
                (
                    'change_id: "dark_launch"\n'
                    'kind: "evolve"\n'
                    "MODIFIED:\n"
                    "  - id: capability.dark_feature\n"
                    '    summary: "Support dark-flagged feature path"\n'
                ),
                (
                    "sensors:\n"
                    "  - id: check-ok\n"
                    "    promise: capability.dark_feature\n"
                    '    must: "Dark feature smoke check passes"\n'
                    "    run:\n"
                    f'      argv: ["{sys.executable}", "-c", "print(\'ok\')"]\n'
                ),
            )
            _git(repo, "init")
            _git(repo, "add", "specs")
            _git(repo, "commit", "-m", "seed dark launch")

            # 1. run --record mirrors lifecycle and tags source: local_run
            proc_run = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "run",
                    "--change",
                    "dark_launch",
                    "--spec-root",
                    str(spec_root),
                    "--repo",
                    str(repo),
                    "--record",
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc_run.returncode, 0, proc_run.stdout + proc_run.stderr)
            ev_path = change_dir / "evidence.json"
            self.assertTrue(ev_path.is_file())
            ev = json.loads(ev_path.read_text(encoding="utf-8"))
            self.assertEqual(ev["source"], "local_run")
            self.assertIn("local_run", ev["sources_present"])
            self.assertEqual(ev["sensors"][0]["source"], "local_run")
            self.assertEqual(ev["lifecycle"]["bit"], "live")
            self.assertEqual(ev["lifecycle"]["acceptance"], "pending")
            self.assertEqual(ev["lifecycle"]["activation"], "off")
            self.assertTrue(ev["lifecycle"]["merged_dark"])
            self.assertIn("capability.dark_feature", ev["lifecycle"]["specs"])

            # 2. promote --dry-run --record writes nothing and does not archive
            before_ev = ev_path.read_text(encoding="utf-8")
            proc_dry = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "promote",
                    "--dry-run",
                    "--record",
                    "dark_launch",
                    "--spec-root",
                    str(spec_root),
                    "--repo",
                    str(repo),
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc_dry.returncode, 0, proc_dry.stdout + proc_dry.stderr)
            self.assertIn("lifecycle: bit=live, acceptance=pending, activation=off", proc_dry.stdout)
            self.assertIn("merged_dark: true", proc_dry.stdout)
            self.assertEqual(ev_path.read_text(encoding="utf-8"), before_ev)
            self.assertFalse((spec_root / "changes" / "_archive" / "dark_launch").exists())

            # 3. promote --record archives and mirrors lifecycle into archived evidence.json
            proc_prom = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "promote",
                    "--record",
                    "dark_launch",
                    "--spec-root",
                    str(spec_root),
                    "--repo",
                    str(repo),
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc_prom.returncode, 0, proc_prom.stdout + proc_prom.stderr)
            archived_ev_path = spec_root / "changes" / "_archive" / "dark_launch" / "evidence.json"
            self.assertTrue(archived_ev_path.is_file())
            archived_ev = json.loads(archived_ev_path.read_text(encoding="utf-8"))
            self.assertEqual(archived_ev["lifecycle"]["bit"], "live")
            self.assertEqual(archived_ev["lifecycle"]["acceptance"], "pending")
            self.assertEqual(archived_ev["lifecycle"]["activation"], "off")
            self.assertTrue(archived_ev["lifecycle"]["merged_dark"])
            self.assertEqual(sorted(archived_ev["sources_present"]), ["local_run", "promote"])
            self.assertEqual(archived_ev["sensors"][0]["source"], "local_run")

            # 4. history surfaces archived evidence lifecycle + sources
            ledger = change_ledger(load_kernel(spec_root), "capability.dark_feature")
            self.assertEqual(len(ledger["rows"]), 1)
            row = ledger["rows"][0]
            self.assertEqual(row["evidence_bit"], "live")
            self.assertEqual(row["evidence_acceptance"], "pending")
            self.assertEqual(row["evidence_activation"], "off")
            self.assertTrue(row["evidence_merged_dark"])
            self.assertEqual(row["evidence_sources"], ["local_run", "promote"])

    def test_viewer_3d_lifecycle_table_merged_dark_and_local_invariants(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            spec_root = Path(tmp) / "specs"
            self._write_spec_with_lifecycle(
                spec_root,
                "capability.payments",
                extra_body="realized_by:\n  components:\n    - component.dark_worker\n",
            )
            self._write_spec_with_lifecycle(
                spec_root,
                "component.dark_worker",
                level="component",
                acceptance="pending",
                activation="off",
                extra_body="implements:\n  - capability.payments\n",
            )
            kernel = load_kernel(spec_root)
            payload = build_payload(kernel)

            # gaps invariant preserved
            self.assertEqual(payload["gaps"], list_gaps(kernel))

            # normal record
            cap_rec = payload["records"]["capability.payments"]
            self.assertEqual(cap_rec["bit"], "live")
            self.assertEqual(cap_rec["acceptance"], "accepted")
            self.assertEqual(cap_rec["activation"], "on")
            self.assertFalse(cap_rec["merged_dark"])
            self.assertEqual(
                [r["dimension"] for r in cap_rec["lifecycle_rows"]],
                ["bit", "acceptance", "activation"],
            )

            # merged-dark component record
            comp_rec = payload["records"]["component.dark_worker"]
            self.assertEqual(comp_rec["bit"], "live")
            self.assertEqual(comp_rec["acceptance"], "pending")
            self.assertEqual(comp_rec["activation"], "off")
            self.assertTrue(comp_rec["merged_dark"])
            rows_by_dim = {r["dimension"]: r for r in comp_rec["lifecycle_rows"]}
            self.assertEqual(rows_by_dim["bit"]["value"], "live")
            self.assertEqual(rows_by_dim["acceptance"]["value"], "pending")
            self.assertEqual(rows_by_dim["activation"]["value"], "off")
            self.assertTrue(rows_by_dim["activation"]["meaning"])

            # write_site & 100% local + 3D table invariants
            out = Path(tmp) / "site"
            write_site(payload, out)
            html = (out / "index.html").read_text(encoding="utf-8")
            script = (out / "app.js").read_text(encoding="utf-8")
            css = (out / "app.css").read_text(encoding="utf-8")
            payload_js = (out / "payload.js").read_text(encoding="utf-8")

            self.assertIn("lifecycle-tbl", script)
            self.assertIn("Dimension", script)
            self.assertIn("Value", script)
            self.assertIn("Meaning", script)
            self.assertIn("lc-dark-banner", script)
            self.assertIn("merged dark", script)
            self.assertIn("stale_evidence", script)
            self.assertIn(".lifecycle-tbl", css)
            self.assertIn(".lc-dark-banner", css)
            self.assertIn('"lifecycle_rows"', payload_js)
            self.assertIn('"merged_dark": true', payload_js)
            self.assertNotIn("cdn.", html + script + css)
            self.assertNotIn("http://", html + css)
            self.assertNotIn("https://", html + css)

    def test_check_sync_and_list_gaps_surface_stale_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            spec_root = repo / "specs"
            cap_path = self._write_spec_with_lifecycle(
                spec_root,
                "capability.sync_target",
                extra_body="realized_by:\n  components:\n    - component.sync_impl\n",
            )
            self._write_spec_with_lifecycle(
                spec_root,
                "component.sync_impl",
                level="component",
                extra_body="implements:\n  - capability.sync_target\n",
            )
            _write_change(
                spec_root,
                "sync_change",
                (
                    'id: "sync_change"\n'
                    'kind: "evolve"\n'
                    'status: "in-flight"\n'
                    'opened: "2026-12-03"\n'
                    "promise_ids:\n"
                    "  - capability.sync_target\n"
                    "  - component.sync_impl\n"
                    'why: "Test staleness surfacing"\n'
                ),
                (
                    'change_id: "sync_change"\n'
                    'kind: "evolve"\n'
                    "MODIFIED:\n"
                    "  - id: capability.sync_target\n"
                    '    summary: "Updated behavior"\n'
                ),
                (
                    "sensors:\n"
                    "  - id: s1\n"
                    "    promise: capability.sync_target\n"
                    '    must: "Passes check"\n'
                    "    run:\n"
                    f'      argv: ["{sys.executable}", "-c", "print(\'ok\')"]\n'
                ),
            )
            _git(repo, "init")
            _git(repo, "add", "specs")
            _git(repo, "commit", "-m", "initial commit")

            # Record fresh evidence -> not stale
            res = run_sensors(load_kernel(spec_root), "sync_change", repo=repo, record=True)
            self.assertTrue(res["ok"])
            sync_fresh = check_sync(
                load_kernel(spec_root),
                ["capability.sync_target"],
                change_slug="sync_change",
                repo=repo,
            )
            self.assertEqual(sync_fresh["stale_evidence"], [])
            gaps_fresh = list_gaps(load_kernel(spec_root), repo=repo)
            self.assertNotIn("stale_evidence", gaps_fresh)

            # 1. Modify spec file -> spec_revision_changed surfaced in check_sync & list_gaps
            cap_path.write_text(
                cap_path.read_text(encoding="utf-8") + "# touched after evidence\n",
                encoding="utf-8",
            )
            sync_rev = check_sync(
                load_kernel(spec_root),
                ["capability.sync_target"],
                change_slug="sync_change",
                repo=repo,
            )
            self.assertEqual(len(sync_rev["stale_evidence"]), 1)
            self.assertIn("spec_revision_changed", sync_rev["stale_evidence"][0]["stale_reasons"])
            gaps_rev = list_gaps(load_kernel(spec_root), repo=repo)
            self.assertEqual(len(gaps_rev["stale_evidence"]), 1)
            self.assertIn("spec_revision_changed", gaps_rev["stale_evidence"][0]["stale_reasons"])

            proc_sync = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "check_sync",
                    "--changed-ids",
                    "capability.sync_target",
                    "--change",
                    "sync_change",
                    "--spec-root",
                    str(spec_root),
                    "--repo",
                    str(repo),
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc_sync.returncode, 0, proc_sync.stdout + proc_sync.stderr)
            self.assertIn("stale_evidence:", proc_sync.stdout)
            self.assertIn("spec_revision_changed", proc_sync.stdout)

            proc_gaps = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "list_gaps",
                    "--spec-root",
                    str(spec_root),
                    "--repo",
                    str(repo),
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc_gaps.returncode, 0, proc_gaps.stdout + proc_gaps.stderr)
            self.assertIn("stale_evidence:", proc_gaps.stdout)
            self.assertIn("spec_revision_changed", proc_gaps.stdout)

            # 2. Re-record evidence then advance git HEAD -> commit_sha_changed surfaced
            run_sensors(load_kernel(spec_root), "sync_change", repo=repo, record=True)
            (repo / "README.md").write_text("new commit\n", encoding="utf-8")
            _git(repo, "add", "README.md")
            _git(repo, "commit", "-m", "advance HEAD")

            sync_sha = check_sync(
                load_kernel(spec_root),
                ["capability.sync_target"],
                change_slug="sync_change",
                repo=repo,
            )
            self.assertEqual(len(sync_sha["stale_evidence"]), 1)
            self.assertIn("commit_sha_changed", sync_sha["stale_evidence"][0]["stale_reasons"])
            gaps_sha = list_gaps(load_kernel(spec_root), repo=repo)
            self.assertEqual(len(gaps_sha["stale_evidence"]), 1)
            self.assertIn("commit_sha_changed", gaps_sha["stale_evidence"][0]["stale_reasons"])

    def test_retired_section_touched_ids_staleness_promote_lifecycle_and_history(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            spec_root = repo / "specs"
            self._write_spec_with_lifecycle(spec_root, "capability.keep_one")
            retire_path = self._write_spec_with_lifecycle(spec_root, "capability.retire_only")
            _write_change(
                spec_root,
                "retire_section_only",
                (
                    'id: "retire_section_only"\n'
                    'kind: "evolve"\n'
                    'status: "in-flight"\n'
                    'opened: "2026-12-03"\n'
                    "promise_ids:\n"
                    "  - capability.keep_one\n"
                    'why: "Retire capability.retire_only via top-level RETIRED section"\n'
                ),
                (
                    'change_id: "retire_section_only"\n'
                    'kind: "evolve"\n'
                    "MODIFIED:\n"
                    "  - id: capability.keep_one\n"
                    '    summary: "Absorb retired responsibility"\n'
                    "RETIRED:\n"
                    "  - id: capability.retire_only\n"
                    "    successor: capability.keep_one\n"
                    '    summary: "Retired into capability.keep_one"\n'
                ),
                (
                    "sensors:\n"
                    "  - id: s1\n"
                    "    promise: capability.keep_one\n"
                    '    must: "Keep capability passes check"\n'
                    "    run:\n"
                    f'      argv: ["{sys.executable}", "-c", "print(\'ok\')"]\n'
                ),
            )
            _git(repo, "init")
            _git(repo, "add", "specs")
            _git(repo, "commit", "-m", "seed retire section change")

            # 1. Record evidence, then edit the retired-target spec -> spec_revision_changed
            res = run_sensors(
                load_kernel(spec_root), "retire_section_only", repo=repo, record=True
            )
            self.assertTrue(res["ok"], res)
            k_fresh = load_kernel(spec_root)
            _, ch_fresh = resolve_change(k_fresh, "retire_section_only")
            assert ch_fresh is not None
            fresh_state = check_evidence_staleness(k_fresh, ch_fresh, repo=repo)
            self.assertTrue(fresh_state["exists"])
            self.assertFalse(fresh_state["stale"])

            retire_path.write_text(
                retire_path.read_text(encoding="utf-8") + "# edited after evidence\n",
                encoding="utf-8",
            )
            k_stale = load_kernel(spec_root)
            _, ch_stale = resolve_change(k_stale, "retire_section_only")
            assert ch_stale is not None
            stale_state = check_evidence_staleness(k_stale, ch_stale, repo=repo)
            self.assertTrue(stale_state["stale"], stale_state)
            self.assertIn("spec_revision_changed", stale_state["stale_reasons"])

            # 2. Re-record fresh evidence and promote --record
            res2 = run_sensors(
                load_kernel(spec_root), "retire_section_only", repo=repo, record=True
            )
            self.assertTrue(res2["ok"], res2)
            proc_prom = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "promote",
                    "retire_section_only",
                    "--record",
                    "--spec-root",
                    str(spec_root),
                    "--repo",
                    str(repo),
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc_prom.returncode, 0, proc_prom.stdout + proc_prom.stderr)

            archived_ev_path = (
                spec_root / "changes" / "_archive" / "retire_section_only" / "evidence.json"
            )
            self.assertTrue(archived_ev_path.is_file())
            archived_ev = json.loads(archived_ev_path.read_text(encoding="utf-8"))
            self.assertEqual(archived_ev["lifecycle"]["bit"], "replaced")
            self.assertIn("capability.retire_only", archived_ev["lifecycle"]["specs"])
            self.assertEqual(
                archived_ev["lifecycle"]["specs"]["capability.retire_only"]["bit"],
                "replaced",
            )

            # 3. change_ledger & history CLI include the archived change for capability.retire_only
            k_after = load_kernel(spec_root)
            ledger = change_ledger(k_after, "capability.retire_only")
            self.assertEqual(len(ledger["rows"]), 1, ledger)
            self.assertEqual(ledger["rows"][0]["change_id"], "retire_section_only")
            self.assertEqual(ledger["rows"][0]["evidence_bit"], "replaced")

            proc_hist = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "history",
                    "--spec-id",
                    "capability.retire_only",
                    "--spec-root",
                    str(spec_root),
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc_hist.returncode, 0, proc_hist.stdout + proc_hist.stderr)
            self.assertIn("retire_section_only", proc_hist.stdout)
            self.assertIn("evidence_bit: replaced", proc_hist.stdout)


class TestWave1BR4(unittest.TestCase):
    def _build_qa_fixture(self, repo: Path) -> Path:
        spec_root = repo / "specs"
        cap_dir = spec_root / "capabilities"
        comp_dir = spec_root / "components"
        cap_dir.mkdir(parents=True, exist_ok=True)
        comp_dir.mkdir(parents=True, exist_ok=True)
        (cap_dir / "capability.checkout.yaml").write_text(
            'meta:\n'
            '  id: "capability.checkout"\n'
            '  version: "1.0.0"\n'
            '  level: "capability"\n'
            '  status: "active"\n'
            '  introduced_in: "1.0.0"\n'
            '  owner: "team-core"\n'
            '  last_updated: "2026-01-01"\n'
            '  acceptance: "pending"\n'
            'summary: "Checkout flow"\n'
            'responsibilities:\n'
            '  - "Complete customer checkout reliably."\n'
            'realized_by:\n'
            '  components:\n'
            '    - component.checkout_ui\n'
            'implementation:\n'
            '  validation:\n'
            '    acceptance_criteria:\n'
            '      - "Customer receives a clear confirmation screen after payment."\n'
            'changelog:\n'
            '  - date: "2026-01-01"\n'
            '    author: "seed"\n'
            '    summary: "Initial"\n'
            '    breaking: false\n',
            encoding="utf-8",
        )
        (comp_dir / "component.checkout_ui.yaml").write_text(
            'meta:\n'
            '  id: "component.checkout_ui"\n'
            '  version: "1.0.0"\n'
            '  level: "component"\n'
            '  type: "component"\n'
            '  status: "active"\n'
            '  introduced_in: "1.0.0"\n'
            '  owner: "team-core"\n'
            '  last_updated: "2026-01-01"\n'
            'summary: "Checkout UI component"\n'
            'implements:\n'
            '  - capability.checkout\n'
            'implementation:\n'
            '  realization:\n'
            '    paths:\n'
            '      - "app/checkout/page.tsx"\n'
            '      - "app/checkout/api.py"\n'
            'changelog:\n'
            '  - date: "2026-01-01"\n'
            '    author: "seed"\n'
            '    summary: "Initial"\n'
            '    breaking: false\n',
            encoding="utf-8",
        )
        _write_change(
            spec_root,
            "checkout_qa",
            (
                'id: "checkout_qa"\n'
                'kind: "evolve"\n'
                'status: "in-flight"\n'
                'opened: "2026-01-01"\n'
                'why: "Verify checkout QA checklist and MCP evidence handoff."\n'
                'promise_ids:\n'
                '  - capability.checkout\n'
                '  - component.checkout_ui\n'
            ),
            (
                'change_id: "checkout_qa"\n'
                'kind: "evolve"\n'
                'MODIFIED:\n'
                '  - id: capability.checkout\n'
                '    summary: "Add receipt summary check"\n'
            ),
            yaml.safe_dump(
                {
                    "change_id": "checkout_qa",
                    "kind": "evolve",
                    "criteria": [
                        {
                            "id": "criterion.checkout_happy_path",
                            "promise": "capability.checkout",
                            "outcome": "Checkout submits order and displays receipt cleanly.",
                            "expected": "Order total and receipt number are visible.",
                            "test_type": "ux",
                            "execution_mode": "browser_agent",
                            "checks": ["sensor_auto_checkout", "sensor_manual_checkout"],
                        },
                        {
                            "id": "criterion.checkout_api",
                            "promise": "component.checkout_ui",
                            "outcome": "Checkout API returns 200 with order id.",
                            "test_type": "api",
                            "execution_mode": "programmatic",
                            "checks": ["sensor_auto_checkout"],
                        },
                    ],
                    "sensors": [
                        {
                            "id": "sensor_auto_checkout",
                            "promise": "capability.checkout",
                            "criteria": ["criterion.checkout_happy_path", "criterion.checkout_api"],
                            "must": "automated checkout smoke passes",
                            "method": "automated",
                            "test_type": "unit",
                            "execution_mode": "programmatic",
                            "run": {
                                "argv": [sys.executable, "-c", "raise SystemExit(0)"],
                            },
                        },
                        {
                            "id": "sensor_manual_checkout",
                            "promise": "capability.checkout",
                            "criteria": ["criterion.checkout_happy_path"],
                            "must": "founder reviews checkout confirmation UX",
                            "method": "manual",
                            "test_type": "manual",
                            "execution_mode": "manual",
                            "manual": {
                                "steps": [
                                    "Complete a test checkout in staging.",
                                    "Confirm receipt layout is legible on mobile.",
                                ],
                                "expected": "Receipt renders cleanly without overlap.",
                            },
                        },
                    ],
                },
                sort_keys=False,
            ),
        )
        _git(repo, "init")
        _git(repo, "add", ".")
        _git(repo, "commit", "-m", "seed qa fixture")
        return spec_root

    def test_validate_and_parse_test_type_execution_mode_automated_and_manual(self) -> None:
        self.assertEqual(
            TEST_TYPES,
            {"unit", "module", "api", "integration", "ux", "smoke", "regression", "manual"},
        )
        self.assertEqual(
            EXECUTION_MODES,
            {"programmatic", "browser_agent", "mcp", "manual"},
        )
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            spec_root = self._build_qa_fixture(repo)
            report = validate(spec_root)
            self.assertEqual(report.errors, [], [f.format() for f in report.errors])
            self.assertEqual(report.warnings, [], [f.format() for f in report.warnings])

            kernel = load_kernel(spec_root)
            _state, ch = resolve_change(kernel, "checkout_qa")
            assert ch is not None
            crits = {c["id"]: c for c in success_criteria(ch)}
            self.assertEqual(crits["criterion.checkout_happy_path"]["test_type"], "ux")
            self.assertEqual(
                crits["criterion.checkout_happy_path"]["execution_mode"], "browser_agent"
            )
            sensors = {s["id"]: s for s in success_sensors(ch)}
            self.assertEqual(sensors["sensor_auto_checkout"]["sensor_type"], "automated")
            self.assertTrue(sensors["sensor_auto_checkout"]["bound"])
            self.assertEqual(sensors["sensor_manual_checkout"]["sensor_type"], "manual")
            self.assertFalse(sensors["sensor_manual_checkout"]["bound"])

            # Invalid enum and non-string values must produce validation errors
            bad_success = spec_root / "changes" / "checkout_qa" / "success.yaml"
            bad_success.write_text(
                yaml.safe_dump(
                    {
                        "change_id": "checkout_qa",
                        "criteria": [
                            {
                                "id": "criterion.bad",
                                "promise": "capability.checkout",
                                "outcome": "bad hints",
                                "test_type": "playwright_magic",
                                "execution_mode": True,
                            }
                        ],
                        "sensors": [
                            {
                                "id": "sensor_bad",
                                "must": "bad sensor hints",
                                "test_type": 42,
                                "execution_mode": "telepathy",
                                "run": {"argv": [sys.executable, "-c", "raise SystemExit(0)"]},
                            }
                        ],
                    },
                    sort_keys=False,
                ),
                encoding="utf-8",
            )
            bad_report = validate(spec_root)
            msgs = [f.message for f in bad_report.errors]
            self.assertTrue(any("invalid test_type" in m and "criterion.bad" in m for m in msgs), msgs)
            self.assertTrue(any("invalid execution_mode" in m and "criterion.bad" in m for m in msgs), msgs)
            self.assertTrue(any("invalid test_type" in m and "sensor_bad" in m for m in msgs), msgs)
            self.assertTrue(any("invalid execution_mode" in m and "sensor_bad" in m for m in msgs), msgs)

    def test_checklist_projection_omits_diagnostics_and_sign_off_updates_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            spec_root = self._build_qa_fixture(repo)

            # First record a deterministic local_run so we verify preservation
            proc_run = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "run",
                    "--change",
                    "checkout_qa",
                    "--spec-root",
                    str(spec_root),
                    "--repo",
                    str(repo),
                    "--record",
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc_run.returncode, 0, proc_run.stdout + proc_run.stderr)

            # Render human checklist — must omit raw engineering diagnostics
            proc_chk = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "checklist",
                    "--change",
                    "checkout_qa",
                    "--spec-root",
                    str(spec_root),
                    "--repo",
                    str(repo),
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc_chk.returncode, 0, proc_chk.stdout + proc_chk.stderr)
            self.assertIn("# QA Checklist — checkout_qa", proc_chk.stdout)
            self.assertIn("criterion.checkout_happy_path", proc_chk.stdout)
            self.assertIn("Complete a test checkout in staging.", proc_chk.stdout)
            self.assertIn("Customer receives a clear confirmation screen after payment.", proc_chk.stdout)
            self.assertNotIn("SystemExit", proc_chk.stdout)
            self.assertNotIn("argv", proc_chk.stdout)
            self.assertNotIn("unittest", proc_chk.stdout)

            # Missing --reviewer fails cleanly
            proc_no_rev = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "checklist",
                    "--change",
                    "checkout_qa",
                    "--sign-off",
                    "criterion.checkout_happy_path",
                    "--spec-root",
                    str(spec_root),
                    "--repo",
                    str(repo),
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(proc_no_rev.returncode, 0)

            # Human sign-off records into .specplane/evidence and evidence.json and updates acceptance
            proc_so = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "checklist",
                    "--change",
                    "checkout_qa",
                    "--sign-off",
                    "criterion.checkout_happy_path",
                    "--reviewer",
                    "Founder",
                    "--outcome",
                    "passed",
                    "--notes",
                    "Checked on mobile and desktop",
                    "--spec-root",
                    str(spec_root),
                    "--repo",
                    str(repo),
                    "--json",
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc_so.returncode, 0, proc_so.stdout + proc_so.stderr)
            so_payload = json.loads(proc_so.stdout)
            self.assertTrue(so_payload["ok"])
            self.assertEqual(so_payload["source"], "human_signoff")
            self.assertEqual(so_payload["acceptance"], "accepted")
            self.assertEqual(so_payload["sources_present"], ["human_signoff", "local_run"])
            self.assertTrue(Path(so_payload["evidence_record_path"]).is_file())

            ev_manifest = json.loads(
                (spec_root / "changes" / "checkout_qa" / "evidence.json").read_text(encoding="utf-8")
            )
            self.assertEqual(ev_manifest["acceptance"], "accepted")
            self.assertEqual(ev_manifest["lifecycle"]["acceptance"], "accepted")
            self.assertEqual(ev_manifest["sources_present"], ["human_signoff", "local_run"])
            # Prior local_run sensors are preserved intact
            self.assertTrue(ev_manifest.get("sensors"))
            self.assertEqual(ev_manifest["sensors"][0]["source"], "local_run")
            self.assertEqual(len(ev_manifest["signoffs"]), 1)
            self.assertEqual(ev_manifest["signoffs"][0]["reviewer"], "Founder")
            self.assertEqual(ev_manifest["signoffs"][0]["source"], "human_signoff")

            # Checklist now reflects [x] and sign-off detail
            proc_chk2 = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "checklist",
                    "--change",
                    "checkout_qa",
                    "--spec-root",
                    str(spec_root),
                    "--repo",
                    str(repo),
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc_chk2.returncode, 0)
            self.assertIn("- [x] **criterion.checkout_happy_path**", proc_chk2.stdout)
            self.assertIn("Sign-off: passed by Founder", proc_chk2.stdout)

    def test_criteria_cli_and_mcp_get_acceptance_criteria_merged_view(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            spec_root = self._build_qa_fixture(repo)

            proc = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "criteria",
                    "--change",
                    "checkout_qa",
                    "--spec-root",
                    str(spec_root),
                    "--repo",
                    str(repo),
                    "--json",
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            cli_data = json.loads(proc.stdout)

            # MCP dispatch & JSON-RPC tools/call return the exact same merged view
            mcp_text = mcp_dispatch(
                "get_acceptance_criteria",
                {"change": "checkout_qa", "spec_root": str(spec_root), "repo": str(repo)},
            )
            mcp_data = json.loads(mcp_text)
            self.assertEqual(cli_data, mcp_data)

            rpc_reply = mcp_handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 7,
                    "method": "tools/call",
                    "params": {
                        "name": "get_acceptance_criteria",
                        "arguments": {
                            "change": "checkout_qa",
                            "spec_root": str(spec_root),
                            "repo": str(repo),
                        },
                    },
                }
            )
            assert rpc_reply is not None
            rpc_data = json.loads(rpc_reply["result"]["content"][0]["text"])
            self.assertEqual(rpc_data, cli_data)

            # Verify merged contents: live spec criteria + open change criteria + realization.paths + hints + bound
            self.assertEqual(
                cli_data["realization_paths"]["component.checkout_ui"],
                ["app/checkout/page.tsx", "app/checkout/api.py"],
            )
            by_id = {row["id"]: row for row in cli_data["criteria"]}
            self.assertIn("criterion.checkout_happy_path", by_id)
            self.assertEqual(by_id["criterion.checkout_happy_path"]["origin"], "change_packet")
            self.assertEqual(by_id["criterion.checkout_happy_path"]["test_type"], "ux")
            self.assertEqual(by_id["criterion.checkout_happy_path"]["execution_mode"], "browser_agent")
            self.assertEqual(by_id["criterion.checkout_happy_path"]["sensor_type"], "mixed")
            self.assertTrue(by_id["criterion.checkout_happy_path"]["bound"])
            self.assertEqual(
                by_id["criterion.checkout_happy_path"]["realization_paths"],
                ["app/checkout/page.tsx", "app/checkout/api.py"],
            )
            self.assertIn("capability.checkout.ac_1", by_id)
            self.assertEqual(by_id["capability.checkout.ac_1"]["origin"], "live_spec")
            self.assertIn("current_evidence", by_id["criterion.checkout_happy_path"])

    def test_record_evidence_cli_and_mcp_audit_distinction_from_local_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            spec_root = self._build_qa_fixture(repo)

            # 1. Deterministic local run first
            proc_run = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "run",
                    "--change",
                    "checkout_qa",
                    "--spec-root",
                    str(spec_root),
                    "--repo",
                    str(repo),
                    "--record",
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc_run.returncode, 0, proc_run.stdout + proc_run.stderr)

            # 2. CLI record-evidence write-back tagged source=external_agent
            proc_ext = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "record-evidence",
                    "--change",
                    "checkout_qa",
                    "--criterion-id",
                    "criterion.checkout_happy_path",
                    "--outcome",
                    "pass",
                    "--test-type",
                    "ux",
                    "--runner",
                    "browser-qa-agent",
                    "--artifact-ref",
                    "artifacts/checkout_pass.png",
                    "--notes",
                    "Receipt confirmed in headless browser",
                    "--spec-root",
                    str(spec_root),
                    "--repo",
                    str(repo),
                    "--json",
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc_ext.returncode, 0, proc_ext.stdout + proc_ext.stderr)
            ext_cli = json.loads(proc_ext.stdout)
            self.assertTrue(ext_cli["ok"])
            self.assertEqual(ext_cli["source"], "external_agent")
            self.assertEqual(ext_cli["entry"]["source"], "external_agent")
            self.assertEqual(ext_cli["entry"]["runner"], "browser-qa-agent")
            self.assertEqual(ext_cli["entry"]["artifact_refs"], ["artifacts/checkout_pass.png"])
            self.assertTrue(Path(ext_cli["evidence_record_path"]).is_file())

            # 3. MCP record_evidence write-back via JSON-RPC
            rpc_reply = mcp_handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 9,
                    "method": "tools/call",
                    "params": {
                        "name": "record_evidence",
                        "arguments": {
                            "change": "checkout_qa",
                            "criterion_id": "criterion.checkout_api",
                            "outcome": "fail",
                            "test_type": "api",
                            "runner": "api-qa-agent",
                            "artifact_refs": ["logs/api_500.json"],
                            "notes": "500 on empty cart",
                            "spec_root": str(spec_root),
                            "repo": str(repo),
                        },
                    },
                }
            )
            assert rpc_reply is not None
            self.assertIn("result", rpc_reply, rpc_reply)
            ext_mcp = json.loads(rpc_reply["result"]["content"][0]["text"])
            self.assertEqual(ext_mcp["source"], "external_agent")
            self.assertEqual(ext_mcp["entry"]["outcome"], "fail")

            # 4. Audit evidence.json clearly separates local_run vs external_agent
            manifest = json.loads(
                (spec_root / "changes" / "checkout_qa" / "evidence.json").read_text(encoding="utf-8")
            )
            self.assertEqual(manifest["sources_present"], ["external_agent", "local_run"])
            self.assertTrue(manifest["sensors"])
            self.assertTrue(all(s["source"] == "local_run" for s in manifest["sensors"]))
            self.assertEqual(len(manifest["external_evidence"]), 2)
            self.assertTrue(all(e["source"] == "external_agent" for e in manifest["external_evidence"]))

            # 5. get_acceptance_criteria surfaces both sources cleanly
            merged = build_acceptance_criteria(load_kernel(spec_root), "checkout_qa", repo=repo)
            self.assertEqual(merged["evidence"]["sources_present"], ["external_agent", "local_run"])
            by_id = {row["id"]: row for row in merged["criteria"]}
            self.assertIn("external_agent", by_id["criterion.checkout_happy_path"]["current_evidence"]["sources"])
            self.assertIn("local_run", by_id["criterion.checkout_happy_path"]["current_evidence"]["sources"])

            # 6. Invalid test_type fails cleanly via MCP (isError: True) and CLI (exit 1)
            bad_rpc = mcp_handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 10,
                    "method": "tools/call",
                    "params": {
                        "name": "record_evidence",
                        "arguments": {
                            "change": "checkout_qa",
                            "criterion_id": "criterion.checkout_api",
                            "outcome": "pass",
                            "test_type": "invalid_type",
                            "runner": "bot",
                            "spec_root": str(spec_root),
                            "repo": str(repo),
                        },
                    },
                }
            )
            assert bad_rpc is not None
            self.assertNotIn("error", bad_rpc)
            self.assertTrue(bad_rpc["result"].get("isError"))
            self.assertIn("test_type", bad_rpc["result"]["content"][0]["text"])

    def test_r4_qa_regressions_failure_masking_lifecycle_staleness_and_validation(self) -> None:
        # 1. Multi-sensor failure masking: [fail, pass] and [fail, manual] must report fail & render [!]
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            spec_root = self._build_qa_fixture(repo)
            (spec_root / "changes" / "checkout_qa" / "success.yaml").write_text(
                yaml.safe_dump(
                    {
                        "change_id": "checkout_qa",
                        "kind": "evolve",
                        "criteria": [
                            {
                                "id": "c_fail_then_pass",
                                "promise": "capability.checkout",
                                "outcome": "Failing check followed by passing check",
                                "test_type": "manual",
                                "checks": ["s_fail", "s_pass"],
                            },
                            {
                                "id": "c_fail_then_manual",
                                "promise": "capability.checkout",
                                "outcome": "Failing check followed by manual sensor",
                                "checks": ["s_fail2", "s_man"],
                            },
                        ],
                        "sensors": [
                            {
                                "id": "s_fail",
                                "criteria": ["c_fail_then_pass"],
                                "must": "failing automated check 1",
                                "method": "automated",
                                "run": {"argv": [sys.executable, "-c", "raise SystemExit(1)"]},
                            },
                            {
                                "id": "s_pass",
                                "criteria": ["c_fail_then_pass"],
                                "must": "passing automated check",
                                "method": "automated",
                                "run": {"argv": [sys.executable, "-c", "raise SystemExit(0)"]},
                            },
                            {
                                "id": "s_fail2",
                                "criteria": ["c_fail_then_manual"],
                                "must": "failing automated check 2",
                                "method": "automated",
                                "run": {"argv": [sys.executable, "-c", "raise SystemExit(2)"]},
                            },
                            {
                                "id": "s_man",
                                "criteria": ["c_fail_then_manual"],
                                "must": "manual review placeholder",
                                "method": "manual",
                                "test_type": "manual",
                                "execution_mode": "manual",
                            },
                        ],
                    },
                    sort_keys=False,
                ),
                encoding="utf-8",
            )
            proc_run = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "run",
                    "--change",
                    "checkout_qa",
                    "--spec-root",
                    str(spec_root),
                    "--repo",
                    str(repo),
                    "--record",
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(proc_run.returncode, 0)
            merged = build_acceptance_criteria(load_kernel(spec_root), "checkout_qa", repo=repo)
            by_id = {row["id"]: row for row in merged["criteria"]}
            self.assertEqual(by_id["c_fail_then_pass"]["current_evidence"]["status"], "fail")
            self.assertEqual(by_id["c_fail_then_manual"]["current_evidence"]["status"], "fail")
            chk = format_checklist(merged)
            self.assertIn("- [!] **c_fail_then_pass**", chk)
            self.assertIn("- [!] **c_fail_then_manual**", chk)

        # 2. sign-off -> run --record preserves lifecycle.acceptance; staleness survives record-evidence & sign-off
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            spec_root = self._build_qa_fixture(repo)
            cap_file = spec_root / "capabilities" / "capability.checkout.yaml"
            cap_text = cap_file.read_text(encoding="utf-8").replace(
                '  last_updated: "2026-01-01"\n',
                '  last_updated: "2026-01-01"\n  acceptance: "pending"\n  activation: "off"\n',
            )
            cap_file.write_text(cap_text, encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "mark pending/off")

            # Sign off first (fresh manifest without local_run sensors -> not stale)
            so_res = sign_off_criterion(
                load_kernel(spec_root),
                "checkout_qa",
                repo=repo,
                criterion_id="criterion.checkout_happy_path",
                reviewer="Founder",
                outcome="passed",
            )
            self.assertTrue(so_res["ok"])
            self.assertEqual(so_res["acceptance"], "accepted")
            self.assertEqual(so_res["lifecycle"]["acceptance"], "accepted")
            self.assertFalse(
                build_acceptance_criteria(load_kernel(spec_root), "checkout_qa", repo=repo)["evidence"]["stale"]
            )

            # Now run --record must preserve lifecycle.acceptance == "accepted"
            proc_run = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "run",
                    "--change",
                    "checkout_qa",
                    "--spec-root",
                    str(spec_root),
                    "--repo",
                    str(repo),
                    "--record",
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc_run.returncode, 0, proc_run.stdout + proc_run.stderr)
            manifest = json.loads(
                (spec_root / "changes" / "checkout_qa" / "evidence.json").read_text(encoding="utf-8")
            )
            self.assertEqual(manifest["acceptance"], "accepted")
            self.assertEqual(manifest["lifecycle"]["acceptance"], "accepted")
            merged = build_acceptance_criteria(load_kernel(spec_root), "checkout_qa", repo=repo)
            self.assertEqual(merged["lifecycle"]["acceptance"], "accepted")
            self.assertFalse(merged["evidence"]["stale"])

            # Modify spec and commit -> local_run evidence is now stale
            cap_file.write_text(
                cap_file.read_text(encoding="utf-8").replace(
                    "Complete customer checkout reliably.",
                    "Complete customer checkout reliably with receipt.",
                ),
                encoding="utf-8",
            )
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "edit spec after run")
            self.assertTrue(
                build_acceptance_criteria(load_kernel(spec_root), "checkout_qa", repo=repo)["evidence"]["stale"]
            )

            # record-evidence on new commit MUST NOT clear local_run staleness
            record_external_evidence(
                load_kernel(spec_root),
                "checkout_qa",
                repo=repo,
                criterion_id="criterion.checkout_api",
                outcome="pass",
                test_type="api",
                runner="api-agent",
            )
            after_ext = build_acceptance_criteria(load_kernel(spec_root), "checkout_qa", repo=repo)
            self.assertTrue(after_ext["evidence"]["stale"])
            self.assertIn("spec_revision_changed", after_ext["evidence"]["stale_reasons"])

            # sign-off on new commit MUST NOT clear local_run staleness either
            sign_off_criterion(
                load_kernel(spec_root),
                "checkout_qa",
                repo=repo,
                criterion_id="criterion.checkout_happy_path",
                reviewer="Founder",
                outcome="passed",
            )
            after_so = build_acceptance_criteria(load_kernel(spec_root), "checkout_qa", repo=repo)
            self.assertTrue(after_so["evidence"]["stale"])

            # Re-running run --record clears staleness and still preserves lifecycle.acceptance
            proc_run2 = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "run",
                    "--change",
                    "checkout_qa",
                    "--spec-root",
                    str(spec_root),
                    "--repo",
                    str(repo),
                    "--record",
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc_run2.returncode, 0, proc_run2.stdout + proc_run2.stderr)
            after_rerun = build_acceptance_criteria(load_kernel(spec_root), "checkout_qa", repo=repo)
            self.assertFalse(after_rerun["evidence"]["stale"])
            self.assertEqual(after_rerun["lifecycle"]["acceptance"], "accepted")

            # 3. Strict artifact_refs validation in MCP & Python API
            for bad_refs in (12345, {"a": 1}, True, "trace.zip", [123], [""]):
                with self.assertRaises(ValueError, msg=f"MCP should reject artifact_refs={bad_refs!r}"):
                    mcp_dispatch(
                        "record_evidence",
                        {
                            "change": "checkout_qa",
                            "criterion_id": "criterion.checkout_api",
                            "outcome": "pass",
                            "test_type": "api",
                            "runner": "api-agent",
                            "artifact_refs": bad_refs,
                            "spec_root": str(spec_root),
                            "repo": str(repo),
                        },
                    )
                with self.assertRaises(ValueError, msg=f"API should reject artifact_refs={bad_refs!r}"):
                    record_external_evidence(
                        load_kernel(spec_root),
                        "checkout_qa",
                        repo=repo,
                        criterion_id="criterion.checkout_api",
                        outcome="pass",
                        test_type="api",
                        runner="api-agent",
                        artifact_refs=bad_refs,  # type: ignore[arg-type]
                    )

            # 4. Unknown criterion_id rejected with ValueError (and CLI exit != 0)
            with self.assertRaises(ValueError):
                sign_off_criterion(
                    load_kernel(spec_root),
                    "checkout_qa",
                    repo=repo,
                    criterion_id="criterion.does_not_exist",
                    reviewer="Alice",
                )
            proc_bad_cid = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "checklist",
                    "--change",
                    "checkout_qa",
                    "--sign-off",
                    "criterion.does_not_exist",
                    "--reviewer",
                    "Alice",
                    "--spec-root",
                    str(spec_root),
                    "--repo",
                    str(repo),
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(proc_bad_cid.returncode, 0)

        # 5. live_spec-only change requires ALL live_spec acceptance criteria before acceptance == "accepted"
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            spec_root = self._build_qa_fixture(repo)
            cap_file = spec_root / "capabilities" / "capability.checkout.yaml"
            cap_file.write_text(
                cap_file.read_text(encoding="utf-8").replace(
                    '      - "Customer receives a clear confirmation screen after payment."\n',
                    '      - "Customer receives a clear confirmation screen after payment."\n'
                    '      - "Customer receives an email receipt within 60 seconds."\n',
                ),
                encoding="utf-8",
            )
            # Remove manual/change criteria so only live_spec acceptance criteria exist
            (spec_root / "changes" / "checkout_qa" / "success.yaml").unlink()
            _git(repo, "add", "-A")
            _git(repo, "commit", "-m", "live_spec only criteria")

            so1 = sign_off_criterion(
                load_kernel(spec_root),
                "checkout_qa",
                repo=repo,
                criterion_id="capability.checkout.ac_1",
                reviewer="Founder",
                outcome="passed",
            )
            self.assertEqual(so1["acceptance"], "pending")
            so2 = sign_off_criterion(
                load_kernel(spec_root),
                "checkout_qa",
                repo=repo,
                criterion_id="capability.checkout.ac_2",
                reviewer="Founder",
                outcome="passed",
            )
            self.assertEqual(so2["acceptance"], "accepted")


if __name__ == "__main__":
    unittest.main()
