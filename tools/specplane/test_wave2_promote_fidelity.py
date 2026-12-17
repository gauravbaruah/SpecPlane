#!/usr/bin/env python3
"""Tests for Wave 2: delta patch ops, structural-drift warnings, list_gaps advisories, and organic packet metadata."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("SPECPLANE_TELEMETRY", "0")

from kernel import (  # noqa: E402
    CHANGE_OPEN,
    build_timeline,
    change_ledger,
    format_list_gaps,
    format_promote,
    list_gaps,
    load_kernel,
    packet_inconsistencies,
    promote_change,
)


def _write_yaml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def _write_config(repo_dir: Path, schema_version: str = "v9.2.2") -> None:
    (repo_dir / "specplane.config.json").write_text(
        json.dumps({"version": 1, "schemaVersion": schema_version, "specRoot": "specs"}) + "\n",
        encoding="utf-8",
    )


def _cap_doc(
    spec_id: str,
    *,
    status: str = "planned",
    changelog: list[dict] | None = None,
    realized_by_components: list[str] | None = None,
) -> dict:
    doc: dict = {
        "meta": {
            "id": spec_id,
            "name": spec_id.split(".", 1)[-1].replace("_", " ").title(),
            "level": "capability",
            "version": "1.0.0",
            "introduced_in": "1.0.0",
            "status": status,
            "review_state": "unreviewed",
            "purpose": f"Promise for {spec_id}",
            "last_updated": "2026-12-01",
            "owner": "platform",
        },
        "responsibilities": [f"Core behavior for {spec_id}"],
        "changelog": changelog
        if changelog is not None
        else [
            {
                "date": "2026-12-01",
                "author": "init",
                "summary": "Initial version",
                "breaking": False,
            }
        ],
    }
    if realized_by_components is not None:
        doc["realized_by"] = {"components": realized_by_components}
    return doc


def _comp_doc(
    spec_id: str,
    implements: list[str],
    *,
    realization_paths: list[str] | None = None,
) -> dict:
    doc: dict = {
        "meta": {
            "id": spec_id,
            "name": spec_id.split(".", 1)[-1].replace("_", " ").title(),
            "level": "component",
            "type": "service",
            "domain": "backend",
            "version": "1.0.0",
            "introduced_in": "1.0.0",
            "status": "active",
            "review_state": "unreviewed",
            "purpose": f"Component {spec_id}",
            "last_updated": "2026-12-01",
            "owner": "platform",
        },
        "responsibilities": [f"Realize {', '.join(implements)}"],
        "implements": implements,
        "changelog": [
            {
                "date": "2026-12-01",
                "author": "init",
                "summary": "Initial version",
                "breaking": False,
            }
        ],
    }
    if realization_paths is not None:
        doc["implementation"] = {"realization": {"paths": realization_paths}}
    return doc


class TestWave2PromoteFidelity(unittest.TestCase):
    def test_patch_apply_dry_run_idempotent_and_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            specs = repo / "specs"
            _write_config(repo)
            sys_path = specs / "system.demo_app.yaml"
            _write_yaml(
                sys_path,
                {
                    "meta": {
                        "id": "system.demo_app",
                        "name": "Demo App",
                        "level": "system",
                        "version": "1.0.0",
                        "introduced_in": "1.0.0",
                        "status": "planned",
                        "review_state": "unreviewed",
                        "purpose": "System boundary for demo app",
                        "last_updated": "2026-12-01",
                        "owner": "platform",
                    },
                    "responsibilities": ["Operate demo platform"],
                    "system_context": {
                        "external_systems": [
                            {"id": "existing_ext", "name": "Existing Ext", "failure_mode": "Retry"}
                        ]
                    },
                    "changelog": [
                        {
                            "date": "2026-12-01",
                            "author": "init",
                            "summary": "Initial system spec",
                            "breaking": False,
                        }
                    ],
                },
            )
            cap_path = specs / "capabilities" / "capability.checkout.yaml"
            _write_yaml(
                cap_path,
                _cap_doc("capability.checkout", realized_by_components=["component.billing_api"]),
            )
            comp_path = specs / "components" / "api" / "component.billing_api.yaml"
            _write_yaml(
                comp_path,
                _comp_doc("component.billing_api", ["capability.checkout"], realization_paths=[]),
            )

            change_dir = specs / "changes" / "wire_boundaries"
            _write_yaml(
                change_dir / "proposal.yaml",
                {
                    "id": "wire_boundaries",
                    "kind": "evolve",
                    "status": "draft",
                    "opened": "2026-12-16",
                    "promise_ids": ["system.demo_app", "component.billing_api"],
                    "why": "Declare Stripe external system, graduate status, and map realization paths.",
                },
            )
            _write_yaml(
                change_dir / "delta.yaml",
                {
                    "change_id": "wire_boundaries",
                    "kind": "evolve",
                    "MODIFIED": [
                        {
                            "id": "system.demo_app",
                            "summary": "Declares external_systems entry for Stripe and graduates status to active.",
                            "patch": {
                                "set_status": "active",
                                "set": {"meta.owner": "checkout-team"},
                                "append": {
                                    "system_context.external_systems": [
                                        {"id": "existing_ext", "name": "Existing Ext", "failure_mode": "Retry"},
                                        {
                                            "id": "stripe_billing",
                                            "name": "Stripe Billing",
                                            "failure_mode": "Queue retry",
                                        },
                                    ]
                                },
                            },
                        },
                        {
                            "id": "component.billing_api",
                            "summary": "Maps realization.paths for billing API.",
                            "patch": {
                                "append": {
                                    "implementation.realization.paths": [
                                        "src/billing/checkout.ts",
                                        "src/billing/checkout.ts",
                                    ]
                                }
                            },
                        },
                    ],
                },
            )

            before_sys = sys_path.read_text(encoding="utf-8")
            dry = promote_change(
                load_kernel(specs), "wire_boundaries", today="2026-12-16", dry_run=True, repo=repo
            )
            self.assertTrue(dry["ok"], dry)
            self.assertEqual(dry.get("warnings") or [], [])
            joined_diffs = "\n".join(d.get("diff") or "" for d in dry["diffs"])
            self.assertIn("stripe_billing", joined_diffs)
            self.assertIn("src/billing/checkout.ts", joined_diffs)
            self.assertEqual(sys_path.read_text(encoding="utf-8"), before_sys)
            self.assertTrue(change_dir.is_dir())

            # Real promote applies atomically
            res = promote_change(
                load_kernel(specs), "wire_boundaries", today="2026-12-16", repo=repo
            )
            self.assertTrue(res["ok"], res)
            sys_after = yaml.safe_load(sys_path.read_text(encoding="utf-8"))
            self.assertEqual(sys_after["meta"]["status"], "active")
            self.assertEqual(sys_after["meta"]["owner"], "checkout-team")
            ext_ids = [item["id"] for item in sys_after["system_context"]["external_systems"]]
            self.assertEqual(ext_ids, ["existing_ext", "stripe_billing"])

            comp_after = yaml.safe_load(comp_path.read_text(encoding="utf-8"))
            self.assertEqual(
                comp_after["implementation"]["realization"]["paths"],
                ["src/billing/checkout.ts"],
            )

            # Idempotent re-promote returns noop=True
            again = promote_change(
                load_kernel(specs), "wire_boundaries", today="2026-12-16", repo=repo
            )
            self.assertTrue(again["ok"], again)
            self.assertTrue(again.get("noop"))

            # Drift on a patched live field is caught by packet_inconsistencies
            comp_after["implementation"]["realization"]["paths"] = []
            _write_yaml(comp_path, comp_after)
            k_drift = load_kernel(specs)
            archived = [c for c in k_drift.archived if c.path.name == "wire_boundaries"][0]
            drift_probs = packet_inconsistencies(k_drift, archived, "wire_boundaries")
            self.assertTrue(
                any("missing patched item" in p for p in drift_probs),
                drift_probs,
            )

            # Rollback test: patch creates invalid spec (status=deprecated without replaced_by)
            bad_change = specs / "changes" / "bad_retire_patch"
            _write_yaml(
                bad_change / "proposal.yaml",
                {
                    "id": "bad_retire_patch",
                    "kind": "evolve",
                    "status": "draft",
                    "opened": "2026-12-16",
                    "promise_ids": ["capability.checkout"],
                    "why": "Invalid patch without replaced_by should roll back.",
                },
            )
            _write_yaml(
                bad_change / "delta.yaml",
                {
                    "change_id": "bad_retire_patch",
                    "kind": "evolve",
                    "MODIFIED": [
                        {
                            "id": "capability.checkout",
                            "summary": "Deprecate checkout without successor.",
                            "patch": {"set_status": "deprecated"},
                        }
                    ],
                },
            )
            cap_before = cap_path.read_text(encoding="utf-8")
            prop_before = (bad_change / "proposal.yaml").read_text(encoding="utf-8")
            bad_res = promote_change(
                load_kernel(specs), "bad_retire_patch", today="2026-12-16", repo=repo
            )
            self.assertFalse(bad_res["ok"])
            self.assertEqual(bad_res["state"], CHANGE_OPEN)
            self.assertTrue(bad_change.is_dir())
            self.assertFalse((specs / "changes" / "_archive" / "bad_retire_patch").exists())
            self.assertEqual(cap_path.read_text(encoding="utf-8"), cap_before)
            self.assertEqual((bad_change / "proposal.yaml").read_text(encoding="utf-8"), prop_before)

    def test_structural_drift_warnings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            specs = repo / "specs"
            _write_config(repo)
            _write_yaml(
                specs / "system.app.yaml",
                {
                    "meta": {
                        "id": "system.app",
                        "name": "App",
                        "level": "system",
                        "version": "1.0.0",
                        "introduced_in": "1.0.0",
                        "status": "planned",
                        "review_state": "unreviewed",
                        "purpose": "App system",
                        "last_updated": "2026-12-01",
                    },
                    "responsibilities": ["Core system"],
                    "system_context": {"external_systems": []},
                    "changelog": [
                        {"date": "2026-12-01", "author": "init", "summary": "Init", "breaking": False}
                    ],
                },
            )
            _write_yaml(specs / "capabilities" / "capability.jobs.yaml", _cap_doc("capability.jobs", status="planned"))
            _write_yaml(
                specs / "components" / "api" / "component.worker.yaml",
                _comp_doc("component.worker", ["capability.jobs"], realization_paths=[]),
            )
            ch_dir = specs / "changes" / "prose_only"
            _write_yaml(
                ch_dir / "proposal.yaml",
                {
                    "id": "prose_only",
                    "kind": "evolve",
                    "status": "draft",
                    "opened": "2026-12-16",
                    "promise_ids": ["system.app", "capability.jobs", "component.worker"],
                    "why": "Claims structural additions without patch.",
                },
            )
            _write_yaml(
                ch_dir / "delta.yaml",
                {
                    "change_id": "prose_only",
                    "kind": "evolve",
                    "MODIFIED": [
                        {
                            "id": "system.app",
                            "summary": "Declares external_systems for Stripe and graduates to active.",
                        },
                        {
                            "id": "capability.jobs",
                            "summary": "Adds entities for background jobs.",
                        },
                        {
                            "id": "component.worker",
                            "summary": "Populates realization.paths for worker entrypoints.",
                        },
                    ],
                },
            )
            res = promote_change(load_kernel(specs), "prose_only", today="2026-12-16", dry_run=True, repo=repo)
            self.assertTrue(res["ok"], res)
            warnings = res.get("warnings") or []
            joined = "\n".join(warnings)
            self.assertIn("external_systems", joined)
            self.assertIn("active graduation", joined)
            self.assertIn("entities", joined)
            self.assertIn("realization.paths", joined)
            self.assertIn("warnings:", format_promote(res))

    def test_list_gaps_graduation_and_hotspots(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            specs = repo / "specs"
            _write_config(repo)
            _write_yaml(
                specs / "capabilities" / "capability.clean.yaml",
                _cap_doc("capability.clean", status="active"),
            )
            clean_gaps = list_gaps(load_kernel(specs))
            self.assertNotIn("planned_after_promotion", clean_gaps)
            self.assertNotIn("unmapped_realization", clean_gaps)
            self.assertNotIn("capability_hotspots", clean_gaps)

            # Add planned capability realized by component with 0 realization.paths
            # (unmapped_realization, NOT planned_after_promotion until a promoted change touches it)
            _write_yaml(
                specs / "capabilities" / "capability.ungraduated.yaml",
                _cap_doc("capability.ungraduated", status="planned", realized_by_components=["component.unmapped"]),
            )
            _write_yaml(
                specs / "components" / "api" / "component.unmapped.yaml",
                _comp_doc("component.unmapped", ["capability.ungraduated"], realization_paths=[]),
            )
            # Unverified promoted archive on a planned capability should NOT trigger planned_after_promotion
            _write_yaml(
                specs / "capabilities" / "capability.unverified_planned.yaml",
                _cap_doc("capability.unverified_planned", status="planned", realized_by_components=["component.mapped"]),
            )
            _write_yaml(
                specs / "components" / "api" / "component.mapped.yaml",
                _comp_doc("component.mapped", ["capability.shipped_ungraduated", "capability.unverified_planned"], realization_paths=["src/mapped.py"]),
            )
            _write_yaml(
                specs / "changes" / "_archive" / "unverified_slice" / "proposal.yaml",
                {
                    "id": "unverified_slice",
                    "kind": "evolve",
                    "status": "promoted",
                    "opened": "2026-12-09",
                    "promise_ids": ["capability.unverified_planned"],
                    "why": "Promoted without passing bound checks",
                },
            )
            # Planned capability touched by a promoted archive WITH passing bound checks -> planned_after_promotion
            _write_yaml(
                specs / "capabilities" / "capability.shipped_ungraduated.yaml",
                _cap_doc("capability.shipped_ungraduated", status="planned", realized_by_components=["component.mapped"]),
            )
            _write_yaml(
                specs / "changes" / "_archive" / "shipped_slice" / "proposal.yaml",
                {
                    "id": "shipped_slice",
                    "kind": "evolve",
                    "status": "promoted",
                    "opened": "2026-12-10",
                    "promise_ids": ["capability.shipped_ungraduated"],
                    "why": "Shipped before graduation",
                },
            )
            (specs / "changes" / "_archive" / "shipped_slice" / "evidence.json").write_text(
                json.dumps(
                    {
                        "schema": "specplane-evidence/v1",
                        "ok": True,
                        "sensors": [{"sensor_id": "s1", "outcome": "pass", "result": "pass"}],
                    }
                ),
                encoding="utf-8",
            )
            # Add hotspot capability (>30 changelog rows)
            many_rows = [
                {"date": "2026-12-01", "author": f"ch_{idx}", "summary": f"Edit {idx}", "breaking": False}
                for idx in range(32)
            ]
            _write_yaml(
                specs / "capabilities" / "capability.bloated.yaml",
                _cap_doc("capability.bloated", status="active", changelog=many_rows),
            )

            gaps = list_gaps(load_kernel(specs))
            self.assertEqual(gaps.get("unmapped_realization"), ["component.unmapped"])
            self.assertEqual(gaps.get("planned_after_promotion"), ["capability.shipped_ungraduated"])
            hotspots = gaps.get("capability_hotspots") or []
            self.assertEqual(len(hotspots), 1)
            self.assertEqual(hotspots[0]["id"], "capability.bloated")
            self.assertEqual(hotspots[0]["changelog_rows"], 32)
            formatted = format_list_gaps(gaps)
            self.assertIn("unmapped_realization:", formatted)
            self.assertIn("planned_after_promotion:", formatted)
            self.assertIn("capability_hotspots:", formatted)
            self.assertIn("consider decomposing capability", formatted)

    def test_organic_packet_metadata_in_ledger_and_timeline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            specs = repo / "specs"
            _write_config(repo)
            _write_yaml(
                specs / "capabilities" / "capability.core.yaml",
                _cap_doc("capability.core", status="active"),
            )

            # Deferred packet with attempted + deferred metadata
            def_dir = specs / "changes" / "future_pricing"
            _write_yaml(
                def_dir / "proposal.yaml",
                {
                    "id": "future_pricing",
                    "kind": "learn",
                    "status": "deferred",
                    "opened": "2026-12-10",
                    "promise_ids": ["capability.core"],
                    "why": "Hold 2027 cohort pricing until GA.",
                    "deferred": {
                        "reason": "Post-GA milestone",
                        "owner": "founder",
                        "trigger": "v1.1 launch",
                    },
                },
            )
            _write_yaml(
                def_dir / "delta.yaml",
                {
                    "change_id": "future_pricing",
                    "kind": "learn",
                    "attempted": ["Tried local tier table in beta"],
                },
            )

            # Archived retrospective recovery packet
            rec_dir = specs / "changes" / "_archive" / "retro_backfill"
            _write_yaml(
                rec_dir / "proposal.yaml",
                {
                    "id": "retro_backfill",
                    "kind": "evolve",
                    "status": "superseded",
                    "opened": "2026-12-08",
                    "closed_at": "2026-12-09",
                    "promise_ids": ["capability.core"],
                    "why": "Backfill PR #141 post hoc.",
                    "recovery": {
                        "label": "retrospectively_recovered",
                        "source_pull_request": 141,
                        "source_commit": "805645d8",
                    },
                },
            )

            kernel = load_kernel(specs)
            ledger = {r["change_id"]: r for r in change_ledger(kernel)["rows"]}
            self.assertEqual(ledger["future_pricing"]["deferred"]["owner"], "founder")
            self.assertTrue(ledger["future_pricing"].get("has_attempted"))
            self.assertEqual(ledger["retro_backfill"]["recovery"]["label"], "retrospectively_recovered")
            self.assertEqual(ledger["retro_backfill"]["recovery"]["source_pull_request"], 141)

            tl = {e["id"]: e for e in build_timeline(kernel)["entries"]}
            self.assertEqual(tl["future_pricing"]["deferred"]["trigger"], "v1.1 launch")
            self.assertTrue(tl["future_pricing"].get("has_attempted"))
            self.assertEqual(tl["retro_backfill"]["recovery"]["source_commit"], "805645d8")


if __name__ == "__main__":
    unittest.main()
