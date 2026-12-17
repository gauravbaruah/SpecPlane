#!/usr/bin/env python3
"""Tests for SpecPlane v9.2.2 hardening, shared_paths (Rule 39), schema freeze, and MCP tools."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("SPECPLANE_TELEMETRY", "0")

from cli import main as cli_main  # noqa: E402
from kernel import (  # noqa: E402
    build_context,
    build_timeline,
    change_ledger,
    check_sync,
    default_changed_ids,
    format_context,
    format_history,
    format_list_gaps,
    format_retrieve,
    format_timeline,
    list_gaps,
    load_kernel,
    promote_change,
    reconcile,
    retrieve,
)
from mcp_stdio import MCP_TOOLS, dispatch  # noqa: E402
from validate import validate  # noqa: E402


def _write_yaml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def _write_md(path: Path, fm: dict, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    front = yaml.safe_dump(fm, sort_keys=False).strip()
    path.write_text(f"---\n{front}\n---\n\n{body.strip()}\n", encoding="utf-8")


def _write_config(repo_dir: Path, schema_version: str = "9.2.2") -> None:
    (repo_dir / "specplane.config.json").write_text(
        json.dumps({"version": 1, "schemaVersion": schema_version, "specRoot": "specs"}) + "\n",
        encoding="utf-8",
    )


def _base_meta(spec_id: str, level: str, spec_type: str | None = None, status: str = "active") -> dict:
    meta: dict = {
        "id": spec_id,
        "purpose": f"Purpose of {spec_id}",
        "level": level,
        "owner": "platform",
        "status": status,
        "version": "1.0.0",
        "introduced_in": "1.0.0",
    }
    if spec_type is not None:
        meta["type"] = spec_type
    return meta


def _changelog() -> list[dict]:
    return [{"date": "2026-12-16", "author": "init", "summary": "init", "breaking": False}]


def _seed_cap(specs: Path, cap_id: str, *, status: str = "active", realized_by_components: list[str] | None = None) -> None:
    doc: dict = {
        "meta": _base_meta(cap_id, "capability", status=status),
        "changelog": _changelog(),
        "responsibilities": [f"Provide {cap_id}"],
        "flows": [f"Run {cap_id}"],
        "business_value": {"user_outcome": "User outcome", "objective": "Product objective"},
        "constraints": {"legal": [], "security": [], "ux": [], "data_classification": "internal"},
    }
    if realized_by_components is not None:
        doc["realized_by"] = {"containers": [], "components": list(realized_by_components)}
    _write_yaml(specs / "capabilities" / f"{cap_id}.yaml", doc)


def _seed_comp(
    specs: Path,
    comp_id: str,
    implements: list[str],
    *,
    paths: list[str] | None = None,
    shared_paths: list[str] | None = None,
) -> None:
    realization: dict = {}
    if paths is not None:
        realization["paths"] = list(paths)
    if shared_paths is not None:
        realization["shared_paths"] = list(shared_paths)
    _write_yaml(
        specs / "components" / "cli" / f"{comp_id}.yaml",
        {
            "meta": _base_meta(comp_id, "component", "service"),
            "changelog": _changelog(),
            "implements": list(implements),
            "uses": [],
            "planning": {"user_flows": {"actions": [], "success": [], "errors": []}},
            "implementation": {
                "interface": {"capabilities": ["Run"], "inputs": [], "outputs": [], "side_effects": []},
                "realization": realization,
            },
        },
    )


def _git_init_and_commit(repo: Path, msg: str = "init") -> str:
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=repo, check=True)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", msg], cwd=repo, check=True)
    return subprocess.check_output(["git", "rev-parse", "--short=8", "HEAD"], cwd=repo, text=True).strip()


class TestV922HardeningAndMcp(unittest.TestCase):
    def test_read_time_promoted_commit_and_shallow_clone_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "origin"
            repo.mkdir()
            _write_config(repo, "9.2.2")
            specs = repo / "specs"
            _seed_cap(specs, "capability.billing")
            # Omit opened: intentionally to verify promote backfills opened and stamps --pr
            _write_yaml(
                specs / "changes" / "add_billing" / "proposal.yaml",
                {
                    "id": "add_billing",
                    "kind": "evolve",
                    "status": "draft",
                    "promise_ids": ["capability.billing"],
                    "why": "Add billing capability",
                },
            )
            _write_yaml(
                specs / "changes" / "add_billing" / "delta.yaml",
                {
                    "change_id": "add_billing",
                    "kind": "evolve",
                    "ADDED": [],
                    "MODIFIED": [{"id": "capability.billing", "summary": "Extend billing"}],
                    "REMOVED": [],
                    "RENAMED": [],
                },
            )
            _git_init_and_commit(repo, "initial")

            kernel = load_kernel(specs)
            res = promote_change(kernel, "add_billing", today="2026-12-16", repo=repo, pr="#95")
            self.assertTrue(res["ok"], res)
            archived_prop = yaml.safe_load(
                (specs / "changes" / "_archive" / "add_billing" / "proposal.yaml").read_text(encoding="utf-8")
            )
            self.assertEqual(str(archived_prop["promoted_at"])[:10], "2026-12-16")
            self.assertTrue(str(archived_prop.get("opened") or ""))
            self.assertEqual(archived_prop["pr"], "#95")
            self.assertNotIn("promoted_commit", archived_prop)

            # Before the archive commit lands on git history, no bogus HEAD commit is returned
            pre_ledger = change_ledger(load_kernel(specs))
            self.assertEqual(pre_ledger["rows"][0]["promoted_commit"], "")
            self.assertEqual(pre_ledger["rows"][0]["pr"], "#95")
            self.assertIn("pr: #95", format_history(pre_ledger))
            pre_tl = build_timeline(load_kernel(specs))
            tl_by_id = {e["id"]: e for e in pre_tl["entries"]}
            self.assertEqual(tl_by_id["add_billing"]["pr"], "#95")
            self.assertIn("pr=#95", format_timeline(pre_tl))

            # Commit the archive and verify read-time resolution returns the archive commit
            subprocess.run(["git", "add", "."], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "promote add_billing"], cwd=repo, check=True)
            archive_sha = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=repo, text=True
            ).strip()

            ledger = change_ledger(load_kernel(specs))
            row = ledger["rows"][0]
            self.assertEqual(row["promoted_commit"], archive_sha)

            # Add an unreachable/orphaned promoted_commit + undated legacy archive, then test shallow clone
            orphan_prop = specs / "changes" / "_archive" / "add_billing" / "proposal.yaml"
            prop_data = yaml.safe_load(orphan_prop.read_text(encoding="utf-8"))
            prop_data["promoted_commit"] = "deadbeef"
            orphan_prop.write_text(yaml.safe_dump(prop_data, sort_keys=False), encoding="utf-8")
            _write_yaml(
                specs / "changes" / "_archive" / "legacy_undated" / "proposal.yaml",
                {
                    "id": "legacy_undated",
                    "kind": "evolve",
                    "status": "promoted",
                    "promise_ids": ["capability.billing"],
                    "why": "Legacy undated change",
                },
            )
            subprocess.run(["git", "add", "."], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "second commit"], cwd=repo, check=True)
            # Full repo ignores deadbeef and preserves archive-creation commit from --diff-filter=A
            full_rows = {r["change_id"]: r for r in change_ledger(load_kernel(specs))["rows"]}
            self.assertEqual(full_rows["add_billing"]["promoted_commit"], archive_sha)

            # Shallow clone (depth=1): suppresses git date/commit fabrication & flags warning on timeline
            shallow = root / "shallow"
            subprocess.run(
                ["git", "clone", "-q", "--depth=1", f"file://{repo}", str(shallow)],
                check=True,
            )
            shallow_kernel = load_kernel(shallow / "specs")
            shallow_ledger = change_ledger(shallow_kernel)
            shallow_rows = {r["change_id"]: r for r in shallow_ledger["rows"]}
            self.assertEqual(shallow_rows["legacy_undated"]["opened_source"], "mtime_inferred")
            self.assertEqual(shallow_rows["add_billing"]["promoted_commit"], "")

            tl = build_timeline(shallow_kernel)
            self.assertTrue(tl.get("shallow_clone_warning"))
            self.assertIn("fetch-depth: 0", format_timeline(tl))

    def test_honest_list_gaps_split(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_config(repo, "9.2.2")
            specs = repo / "specs"

            # 1) Planned capability with 0 promoted changes + mapped component -> neither gap fires
            _seed_cap(specs, "capability.future", status="planned", realized_by_components=["component.mapped"])
            _seed_comp(specs, "component.mapped", ["capability.future"], paths=["src/mapped.py"])
            clean = list_gaps(load_kernel(specs))
            self.assertNotIn("planned_after_promotion", clean)
            self.assertNotIn("unmapped_realization", clean)

            # 2) Promoted change WITHOUT passing bound evidence -> NOT flagged in planned_after_promotion
            _write_yaml(
                specs / "changes" / "_archive" / "ship_future_unverified" / "proposal.yaml",
                {
                    "id": "ship_future_unverified",
                    "kind": "evolve",
                    "status": "promoted",
                    "opened": "2026-12-11",
                    "promise_ids": ["capability.future"],
                    "why": "Unverified promotion",
                },
            )
            unverified_gaps = list_gaps(load_kernel(specs))
            self.assertNotIn("planned_after_promotion", unverified_gaps)

            # 3) Planned capability touched by a promoted change WITH passing bound evidence -> planned_after_promotion ONLY
            _write_yaml(
                specs / "changes" / "_archive" / "ship_future" / "proposal.yaml",
                {
                    "id": "ship_future",
                    "kind": "evolve",
                    "status": "promoted",
                    "opened": "2026-12-12",
                    "promise_ids": ["capability.future"],
                    "why": "Shipped without graduating status",
                },
            )
            (specs / "changes" / "_archive" / "ship_future" / "evidence.json").write_text(
                json.dumps(
                    {
                        "schema": "specplane-evidence/v1",
                        "ok": True,
                        "sensors": [{"sensor_id": "s1", "outcome": "pass", "result": "pass"}],
                    }
                ),
                encoding="utf-8",
            )
            # 4) Active capability realized by component with no paths/shared_paths -> unmapped_realization ONLY
            _seed_cap(specs, "capability.active_unmapped", status="active", realized_by_components=["component.bare"])
            _seed_comp(specs, "component.bare", ["capability.active_unmapped"], paths=[])

            gaps = list_gaps(load_kernel(specs))
            self.assertEqual(gaps.get("planned_after_promotion"), ["capability.future"])
            self.assertEqual(gaps.get("unmapped_realization"), ["component.bare"])
            rendered = format_list_gaps(gaps)
            self.assertIn("planned_after_promotion:", rendered)
            self.assertIn("unmapped_realization:", rendered)
            self.assertNotIn("planned_with_unmapped_realization", rendered)

            # 5) Proactive graduation advisory on promote when bound checks pass for a planned capability
            _write_yaml(
                specs / "changes" / "open_verified" / "proposal.yaml",
                {
                    "id": "open_verified",
                    "kind": "evolve",
                    "status": "draft",
                    "opened": "2026-12-16",
                    "promise_ids": ["capability.future"],
                    "why": "Verify feature without patch.set_status",
                },
            )
            _write_yaml(
                specs / "changes" / "open_verified" / "delta.yaml",
                {
                    "change_id": "open_verified",
                    "kind": "evolve",
                    "ADDED": [],
                    "MODIFIED": [{"id": "capability.future", "summary": "Add feature flow"}],
                    "REMOVED": [],
                    "RENAMED": [],
                },
            )
            (specs / "changes" / "open_verified" / "evidence.json").write_text(
                json.dumps(
                    {
                        "schema": "specplane-evidence/v1",
                        "ok": True,
                        "sensors": [{"sensor_id": "s1", "outcome": "pass", "result": "pass"}],
                    }
                ),
                encoding="utf-8",
            )
            dry_res = promote_change(load_kernel(specs), "open_verified", dry_run=True, repo=repo)
            self.assertTrue(
                any("set_status: active" in w and "capability.future" in w for w in dry_res.get("warnings") or []),
                dry_res,
            )

    def test_shared_paths_reconcile_check_sync_and_context(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_config(repo, "9.2.2")
            specs = repo / "specs"
            (repo / "src").mkdir(parents=True, exist_ok=True)
            (repo / "src" / "shared_kernel.py").write_text("# kernel\n", encoding="utf-8")
            (repo / "src" / "init_only.py").write_text("# init\n", encoding="utf-8")

            _seed_cap(
                specs,
                "capability.cli_suite",
                realized_by_components=["component.cli_init", "component.cli_validate", "component.cli_blast"],
            )
            _seed_comp(
                specs,
                "component.cli_init",
                ["capability.cli_suite"],
                paths=["src/init_only.py"],
                shared_paths=["src/shared_kernel.py"],
            )
            _seed_comp(
                specs,
                "component.cli_validate",
                ["capability.cli_suite"],
                shared_paths=["src/shared_kernel.py"],
            )
            _seed_comp(
                specs,
                "component.cli_blast",
                ["capability.cli_suite"],
                shared_paths=["src/shared_kernel.py"],
            )

            _write_yaml(
                specs / "changes" / "fix_init" / "proposal.yaml",
                {
                    "id": "fix_init",
                    "kind": "fix",
                    "status": "draft",
                    "opened": "2026-12-16",
                    "promise_ids": ["component.cli_init"],
                    "why": "Touch only component.cli_init on shared file",
                },
            )
            _seed_cap(specs, "capability.unrelated")
            _write_yaml(
                specs / "changes" / "unrelated_change" / "proposal.yaml",
                {
                    "id": "unrelated_change",
                    "kind": "fix",
                    "status": "draft",
                    "opened": "2026-12-16",
                    "promise_ids": ["capability.unrelated"],
                    "why": "Does not cover any sibling component",
                },
            )

            kernel = load_kernel(specs)
            rec = reconcile(kernel, ["src/shared_kernel.py"], repo=repo)
            self.assertTrue(rec["ok"])
            self.assertEqual(rec["mapped_components"], 3)
            self.assertEqual({r["id"] for r in rec["mapped_changed"]}, {"component.cli_init", "component.cli_validate", "component.cli_blast"})
            self.assertTrue(all(r.get("shared") for r in rec["mapped_changed"]))

            ctx = build_context(kernel, "src/shared_kernel.py")
            self.assertEqual(len(ctx["components"]), 3)
            self.assertIn("(shared)", format_context(kernel, ctx))

            changed_ids, _ = default_changed_ids(kernel, ["src/shared_kernel.py"], repo=repo)
            # Group-satisfied: component.cli_init is covered -> cli_validate & cli_blast are satisfied
            ok_sync = check_sync(
                kernel,
                changed_ids,
                change_slug="fix_init",
                changed_files=["src/shared_kernel.py"],
                repo=repo,
            )
            self.assertTrue(ok_sync["ok"], ok_sync)
            self.assertEqual(ok_sync["uncovered"], [])

            # Zero siblings covered -> all shared siblings flagged uncovered
            bad_sync = check_sync(
                kernel,
                changed_ids,
                change_slug="unrelated_change",
                changed_files=["src/shared_kernel.py"],
                repo=repo,
            )
            self.assertFalse(bad_sync["ok"])
            self.assertEqual(sorted(bad_sync["uncovered"]), ["component.cli_blast", "component.cli_init", "component.cli_validate"])

    def test_v922_schema_freeze_vs_v921(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            specs = repo / "specs"
            _seed_cap(specs, "capability.core")
            # Overlap the same normalized path in both paths and shared_paths (Rule 39 violation)
            _write_yaml(
                specs / "components" / "cli" / "component.dup.yaml",
                {
                    "meta": _base_meta("component.dup", "component", "service"),
                    "changelog": _changelog(),
                    "implements": ["capability.core"],
                    "uses": [],
                    "planning": {"user_flows": {"actions": [], "success": [], "errors": []}},
                    "implementation": {
                        "interface": {"capabilities": ["Run"], "inputs": [], "outputs": [], "side_effects": []},
                        "realization": {
                            "paths": ["./src/shared.py"],
                            "shared_paths": ["src/shared.py"],
                        },
                    },
                },
            )
            _write_yaml(
                specs / "capabilities" / "capability.core.yaml",
                {
                    "meta": _base_meta("capability.core", "capability"),
                    "changelog": _changelog(),
                    "responsibilities": ["Provide core"],
                    "flows": ["Run"],
                    "business_value": {"user_outcome": "Outcome", "objective": "Objective"},
                    "constraints": {"legal": [], "security": [], "ux": [], "data_classification": "internal"},
                    "realized_by": {"containers": [], "components": ["component.dup"]},
                },
            )
            # Also add a Rule 37 bad runtime_assumptions and Rule 38 broken ADR
            _write_yaml(
                specs / "containers" / "container.api.yaml",
                {
                    "meta": _base_meta("container.api", "container", "container"),
                    "changelog": _changelog(),
                    "implements": [],
                    "uses": [],
                    "container_architecture": {
                        "type": "api_service",
                        "runtime_assumptions": [
                            {"name": "bad", "assumption": "x", "fail_mode": "invalid_mode"}
                        ],
                    },
                },
            )
            _write_md(
                specs / "decisions" / "decision.bad.md",
                {"id": "decision.bad", "status": "bogus", "summary": "Broken"},
                "Body",
            )

            # Under frozen 9.2.1 without --strict: Rules 37, 38, 39 emit warnings, 0 errors
            _write_config(repo, "9.2.1")
            v921 = validate(specs, strict=False)
            self.assertEqual(v921.errors, [], [f.format() for f in v921.errors])
            self.assertEqual({f.rule for f in v921.warnings if f.rule in {"37", "38", "39"}}, {"37", "38", "39"})

            # Under 9.2.2: Rules 37, 38, 39 emit errors
            _write_config(repo, "9.2.2")
            v922 = validate(specs, strict=False)
            self.assertEqual({f.rule for f in v922.errors if f.rule in {"37", "38", "39"}}, {"37", "38", "39"})

    def test_mcp_12_tools_retrieve_context_adrs_and_cli_help(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_config(repo, "9.2.2")
            specs = repo / "specs"
            _seed_cap(specs, "capability.session")
            _write_md(
                specs / "decisions" / "decision.session_tokens.md",
                {
                    "id": "decision.session_tokens",
                    "date": "2026-12-10",
                    "status": "decided",
                    "domain": "security",
                    "summary": "Use bearer tokens for PWA Capacitor builds",
                    "affected_spec_ids": ["capability.session"],
                },
                "Cookies are stripped by WKWebView.",
            )
            _git_init_and_commit(repo, "seed")

            kernel = load_kernel(specs)
            ret = retrieve(kernel, "capability.session")
            assert ret is not None
            self.assertEqual([d["id"] for d in ret["decisions"]], ["decision.session_tokens"])
            self.assertIn("decisions:", format_retrieve(ret))

            ctx = build_context(kernel, "capability.session")
            self.assertEqual([d["id"] for d in ctx["bodies"][0]["decisions"]], ["decision.session_tokens"])
            self.assertIn("decisions:", format_context(kernel, ctx))

            # Verify 12 MCP tools including read-only timeline & validate
            self.assertEqual(len(MCP_TOOLS), 12)
            self.assertIn("timeline", MCP_TOOLS)
            self.assertIn("validate", MCP_TOOLS)

            val_res = dispatch("validate", {"spec_root": str(specs), "strict": True})
            self.assertIn("0 error(s)", val_res)
            self.assertIn("Checked ", val_res)

            tl_res = dispatch("timeline", {"spec_root": str(specs), "decisions_only": True})
            self.assertIn("decision.session_tokens", tl_res)

            # Verify specplane --help includes timeline in the usage block
            buf = StringIO()
            with self.assertRaises(SystemExit) as cm, patch("sys.stdout", buf):
                cli_main(["--help"])
            self.assertEqual(cm.exception.code, 0)
            usage_block = buf.getvalue().split("\n\n", 1)[0]
            self.assertIn("timeline", usage_block)


if __name__ == "__main__":
    unittest.main()
