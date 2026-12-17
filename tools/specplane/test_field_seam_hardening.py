#!/usr/bin/env python3
"""Tests for field-report seam hardening: foundation invariants, entity seams, must_not, Rule 37, and skills."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
KIT = ROOT.parent.parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("SPECPLANE_TELEMETRY", "0")

from impact import impact  # noqa: E402
from kernel import (  # noqa: E402
    blast,
    change_has_success_sensor,
    check_sync,
    format_blast,
    load_kernel,
    run_sensors,
    success_sensors,
)
from validate import validate  # noqa: E402


def _write_yaml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def _write_config(repo_dir: Path, schema_version: str) -> None:
    (repo_dir / "specplane.config.json").write_text(
        json.dumps({"version": 1, "schemaVersion": schema_version, "specRoot": "specs"}) + "\n",
        encoding="utf-8",
    )


def _base_meta(spec_id: str, level: str, spec_type: str | None = None) -> dict:
    meta: dict = {
        "id": spec_id,
        "purpose": f"Purpose of {spec_id}",
        "level": level,
        "owner": "platform",
        "status": "active",
        "version": "1.0.0",
        "introduced_in": "1.0.0",
    }
    if spec_type is not None:
        meta["type"] = spec_type
    return meta


def _changelog() -> list[dict]:
    return [{"date": "2026-12-16", "author": "test", "summary": "init", "breaking": False}]


class TestFieldSeamHardening(unittest.TestCase):
    def test_blast_surfaces_foundation_invariants_and_stays_terminal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_config(repo, "9.2.1")
            specs = repo / "specs"

            _write_yaml(
                specs / "foundations" / "foundation.base_http.yaml",
                {
                    "meta": _base_meta("foundation.base_http", "foundation"),
                    "changelog": _changelog(),
                    "provides": ["HTTP base rules"],
                    "used_by": {"containers": [], "components": []},
                    "invariants": [
                        {
                            "id": "inv_no_stack_trace",
                            "rule": "Never return raw stack traces to clients",
                            "enforcement": "ci",
                        }
                    ],
                },
            )
            _write_yaml(
                specs / "foundations" / "foundation.error_handling.yaml",
                {
                    "meta": _base_meta("foundation.error_handling", "foundation"),
                    "changelog": _changelog(),
                    "provides": ["Error code semantics"],
                    "extends": ["foundation.base_http"],
                    "used_by": {
                        "containers": [],
                        "components": ["component.billing_api", "component.sibling_api"],
                    },
                    "invariants": [
                        {
                            "id": "inv_403_revocation_only",
                            "rule": "Reserve HTTP 403 for membership revocation; business-rule denials use 409",
                            "enforcement": "review",
                        }
                    ],
                    "waivers": [
                        {
                            "invariant_id": "inv_403_revocation_only",
                            "component": "component.billing_api",
                            "reason": "Legacy checkout endpoint returns 409 in v2",
                            "owner": "billing-team",
                            "expires": "2027-01-01",
                        }
                    ],
                },
            )
            _write_yaml(
                specs / "components" / "api" / "component.billing_api.yaml",
                {
                    "meta": _base_meta("component.billing_api", "component", "service"),
                    "changelog": _changelog(),
                    "implements": [],
                    "uses": ["foundation.error_handling"],
                },
            )
            _write_yaml(
                specs / "components" / "api" / "component.sibling_api.yaml",
                {
                    "meta": _base_meta("component.sibling_api", "component", "service"),
                    "changelog": _changelog(),
                    "implements": [],
                    "uses": ["foundation.error_handling"],
                },
            )

            report = validate(specs, strict=True)
            self.assertEqual(report.errors, [], [f.format() for f in report.errors])

            kernel = load_kernel(specs)
            payload = blast(kernel, "component.billing_api")
            self.assertIsNotNone(payload)
            assert payload is not None

            # Foundations remain terminal: sibling_api is NOT in affects.components
            self.assertEqual(payload["affects"]["components"], ["component.billing_api"])
            self.assertNotIn("component.sibling_api", payload["affects"]["components"])
            self.assertEqual(payload["affects"]["foundations"], ["foundation.error_handling"])

            invs = payload["foundation_invariants"]
            inv_ids = {row["id"] for row in invs}
            self.assertEqual(inv_ids, {"inv_403_revocation_only", "inv_no_stack_trace"})
            inv_403 = next(row for row in invs if row["id"] == "inv_403_revocation_only")
            self.assertEqual(len(inv_403["waivers"]), 1)
            self.assertEqual(inv_403["waivers"][0]["component"], "component.billing_api")

            rendered = format_blast(payload)
            self.assertIn("foundation_invariants:", rendered)
            self.assertIn("inv_403_revocation_only", rendered)
            self.assertIn("inv_no_stack_trace", rendered)
            self.assertIn("waived: component.billing_api", rendered)

    def test_impact_governance_emits_foundation_invariants_and_keeps_empty_unclassified(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_config(repo, "9.2.1")
            specs = repo / "specs"

            _write_yaml(
                specs / "foundations" / "foundation.security_baseline.yaml",
                {
                    "meta": _base_meta("foundation.security_baseline", "foundation"),
                    "changelog": _changelog(),
                    "provides": ["Tenant isolation"],
                    "used_by": {"containers": [], "components": ["component.privacy_api"]},
                    "invariants": [
                        {
                            "id": "inv_tenant_scope",
                            "rule": "All tombstone reads and writes must filter by household_id",
                            "enforcement": "ci",
                        }
                    ],
                },
            )
            _write_yaml(
                specs / "foundations" / "foundation.plain.yaml",
                {
                    "meta": _base_meta("foundation.plain", "foundation"),
                    "changelog": _changelog(),
                    "provides": ["Plain conventions"],
                    "used_by": {"containers": [], "components": ["component.privacy_api"]},
                },
            )
            _write_yaml(
                specs / "components" / "api" / "component.privacy_api.yaml",
                {
                    "meta": _base_meta("component.privacy_api", "component", "service"),
                    "changelog": _changelog(),
                    "implements": [],
                    "uses": ["foundation.security_baseline", "foundation.plain"],
                },
            )

            kernel = load_kernel(specs)
            payload = impact(kernel, "component.privacy_api")
            self.assertIsNotNone(payload)
            assert payload is not None
            gov = payload["perspectives"]["governance"]

            inv_concerns = [
                c
                for c in gov["concerns"]
                if c["subject"] == "foundation.security_baseline" and c["concern"] == "invariant"
            ]
            self.assertEqual(len(inv_concerns), 1)
            self.assertIn("inv_tenant_scope", inv_concerns[0]["statements"][0])

            unclassified_ids = {u["id"] for u in gov["unclassified_foundations"]}
            self.assertIn("foundation.plain", unclassified_ids)
            self.assertNotIn("foundation.security_baseline", unclassified_ids)

    def test_blast_and_impact_surface_cross_capability_entity_seams(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_config(repo, "9.2.1")
            specs = repo / "specs"

            _write_yaml(
                specs / "capabilities" / "capability.households.yaml",
                {
                    "meta": _base_meta("capability.households", "capability"),
                    "changelog": _changelog(),
                    "responsibilities": ["Manage households and lifecycle"],
                    "flows": ["Delete household"],
                    "business_value": {
                        "user_outcome": "Clean household teardown",
                        "objective": "Privacy compliance",
                    },
                    "constraints": {"legal": [], "security": [], "ux": [], "data_classification": "confidential"},
                    "entities": [
                        {
                            "id": "household",
                            "name": "Household",
                            "states": ["active", "deleted"],
                            "terminal_states": ["deleted"],
                            "disposal": {
                                "policy": "cascade",
                                "delete_cascade": ["household_memberships", "member_aliases"],
                            },
                        }
                    ],
                },
            )
            _write_yaml(
                specs / "capabilities" / "capability.find.yaml",
                {
                    "meta": _base_meta("capability.find", "capability"),
                    "changelog": _changelog(),
                    "responsibilities": ["Search with private aliases"],
                    "flows": ["Query aliases"],
                    "business_value": {
                        "user_outcome": "Fast personalized recall",
                        "objective": "Engagement",
                    },
                    "constraints": {"legal": [], "security": [], "ux": [], "data_classification": "confidential"},
                    "uses_entities": ["household"],
                },
            )

            report = validate(specs, strict=True)
            self.assertEqual(report.errors, [], [f.format() for f in report.errors])

            kernel = load_kernel(specs)
            owner_blast = blast(kernel, "capability.households")
            assert owner_blast is not None
            self.assertEqual(owner_blast["affects"]["capabilities"], ["capability.households"])
            self.assertEqual(len(owner_blast["entity_seams"]), 1)
            seam = owner_blast["entity_seams"][0]
            self.assertEqual(seam["role"], "owner")
            self.assertEqual(seam["entity"], "household")
            self.assertEqual(seam["used_by_capabilities"], ["capability.find"])
            self.assertEqual(seam["delete_cascade"], ["household_memberships", "member_aliases"])
            self.assertIn("entity_seams:", format_blast(owner_blast))

            consumer_blast = blast(kernel, "capability.find")
            assert consumer_blast is not None
            self.assertEqual(consumer_blast["affects"]["capabilities"], ["capability.find"])
            self.assertEqual(consumer_blast["entity_seams"][0]["role"], "consumer")
            self.assertEqual(consumer_blast["entity_seams"][0]["owner"], "capability.households")

            imp = impact(kernel, "capability.households")
            assert imp is not None
            product_seams = [
                item for item in imp["perspectives"]["product"]["items"] if item.get("kind") == "entity_seam"
            ]
            self.assertEqual(len(product_seams), 1)
            self.assertEqual(product_seams[0]["entity"], "household")

    def test_success_yaml_must_not_sensors_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_config(repo, "9.2.1")
            specs = repo / "specs"

            _write_yaml(
                specs / "capabilities" / "capability.billing.yaml",
                {
                    "meta": _base_meta("capability.billing", "capability"),
                    "changelog": _changelog(),
                    "responsibilities": ["Manage subscriptions"],
                    "flows": ["Upgrade to Founding Pass"],
                    "business_value": {
                        "user_outcome": "Users can upgrade cleanly",
                        "objective": "Revenue",
                    },
                    "constraints": {"legal": [], "security": [], "ux": [], "data_classification": "confidential"},
                    "realized_by": {"containers": [], "components": ["component.billing_api"]},
                },
            )
            _write_yaml(
                specs / "components" / "billing" / "component.billing_api.yaml",
                {
                    "meta": _base_meta("component.billing_api", "component", "service"),
                    "changelog": _changelog(),
                    "implements": ["capability.billing"],
                    "uses": [],
                },
            )
            change_dir = specs / "changes" / "upgrade_pass"
            _write_yaml(
                change_dir / "proposal.yaml",
                {
                    "id": "upgrade_pass",
                    "kind": "evolve",
                    "status": "open",
                    "opened": "2026-12-16",
                    "evidence_contract": "required",
                    "promise_ids": ["capability.billing", "component.billing_api"],
                    "why": "Upgrade recurring subscription to Founding Pass",
                },
            )
            _write_yaml(
                change_dir / "delta.yaml",
                {
                    "change_id": "upgrade_pass",
                    "kind": "evolve",
                    "ADDED": [],
                    "MODIFIED": [{"id": "capability.billing", "summary": "Add Founding Pass upgrade"}],
                    "REMOVED": [],
                },
            )
            _write_yaml(
                change_dir / "success.yaml",
                {
                    "change_id": "upgrade_pass",
                    "kind": "evolve",
                    "criteria": [
                        {
                            "id": "criterion.no_stale_cancel_overwrite",
                            "promise": "capability.billing",
                            "outcome": "Older subscription cancellation does not overwrite Founding Pass",
                            "test_type": "unit",
                            "execution_mode": "programmatic",
                            "checks": ["sensor_bound_must_not"],
                        },
                        {
                            "id": "criterion.unbound_negative",
                            "promise": "capability.billing",
                            "outcome": "Pending negative claim",
                            "test_type": "unit",
                            "execution_mode": "programmatic",
                            "checks": ["sensor_unbound_must_not"],
                        },
                    ],
                    "sensors": [
                        {
                            "id": "sensor_bound_must_not",
                            "promise": "capability.billing",
                            "criteria": ["criterion.no_stale_cancel_overwrite"],
                            "must_not": "overwrite an active Founding Pass when customer.subscription.deleted fires for the canceled old subscription",
                            "method": "automated",
                            "test_type": "unit",
                            "execution_mode": "programmatic",
                            "expected": "Founding Pass remains active when prior subscription deletion webhook arrives",
                            "run": {
                                "argv": [sys.executable, "-c", "print('ok')"],
                            },
                        },
                        {
                            "id": "sensor_unbound_must_not",
                            "promise": "capability.billing",
                            "criteria": ["criterion.unbound_negative"],
                            "must_not": "commit stripe_webhook_events before processing succeeds",
                            "method": "automated",
                            "test_type": "unit",
                            "execution_mode": "programmatic",
                            "expected": "no dedup row persisted when processing fails",
                        },
                    ],
                },
            )

            report = validate(specs, strict=True)
            self.assertEqual(report.errors, [], [f.format() for f in report.errors])

            kernel = load_kernel(specs)
            change = next(c for c in kernel.changes if c.change_id == "upgrade_pass")
            self.assertTrue(change_has_success_sensor(change))
            sensors = success_sensors(change)
            self.assertEqual(len(sensors), 2)
            self.assertEqual(sensors[0]["polarity"], "negative")
            self.assertTrue(sensors[0]["must"].startswith("MUST NOT: "))

            sync = check_sync(
                kernel,
                ["capability.billing", "component.billing_api"],
                change_slug="upgrade_pass",
                repo=repo,
            )
            self.assertFalse(sync["ok"], sync)
            self.assertEqual(sync["contract_findings"], [])
            self.assertEqual([row["id"] for row in sync["unbound"]], ["sensor_unbound_must_not"])

            run_res = run_sensors(kernel, "upgrade_pass", repo=repo)
            self.assertTrue(run_res["ok"], run_res)
            self.assertEqual(run_res["sensors"][0]["result"], "pass")
            self.assertEqual(run_res["sensors"][0]["polarity"], "negative")
            self.assertEqual(run_res["sensors"][1]["result"], "not_run")

            # Bound-only must_not sensor passes strict validate and check_sync cleanly
            _write_yaml(
                change_dir / "success.yaml",
                {
                    "change_id": "upgrade_pass",
                    "kind": "evolve",
                    "criteria": [
                        {
                            "id": "criterion.no_stale_cancel_overwrite",
                            "promise": "capability.billing",
                            "outcome": "Older subscription cancellation does not overwrite Founding Pass",
                            "test_type": "unit",
                            "execution_mode": "programmatic",
                            "checks": ["sensor_bound_must_not"],
                        }
                    ],
                    "sensors": [
                        {
                            "id": "sensor_bound_must_not",
                            "promise": "capability.billing",
                            "criteria": ["criterion.no_stale_cancel_overwrite"],
                            "must_not": "overwrite an active Founding Pass when customer.subscription.deleted fires for the canceled old subscription",
                            "method": "automated",
                            "test_type": "unit",
                            "execution_mode": "programmatic",
                            "expected": "Founding Pass remains active when prior subscription deletion webhook arrives",
                            "run": {
                                "argv": [sys.executable, "-c", "print('ok')"],
                            },
                        }
                    ],
                },
            )
            clean_report = validate(specs, strict=True)
            self.assertEqual(clean_report.findings, [], [f.format() for f in clean_report.findings])
            clean_sync = check_sync(
                load_kernel(specs),
                ["capability.billing", "component.billing_api"],
                change_slug="upgrade_pass",
                repo=repo,
            )
            self.assertTrue(clean_sync["ok"], clean_sync)

            # Mutual exclusivity: must + must_not on the same sensor fails validate
            _write_yaml(
                change_dir / "success.yaml",
                {
                    "change_id": "upgrade_pass",
                    "kind": "evolve",
                    "sensors": [
                        {
                            "id": "sensor_conflict",
                            "must": "succeed",
                            "must_not": "fail",
                        }
                    ],
                },
            )
            bad_report = validate(specs, strict=True)
            self.assertTrue(
                any("cannot declare both 'must' and 'must_not'" in f.message for f in bad_report.errors),
                [f.format() for f in bad_report.findings],
            )

    def test_container_runtime_assumptions_rule_37_and_blast(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_config(repo, "9.2.2")
            specs = repo / "specs"

            _write_yaml(
                specs / "components" / "api" / "component.rate_limiter.yaml",
                {
                    "meta": _base_meta("component.rate_limiter", "component", "service"),
                    "changelog": _changelog(),
                    "implements": [],
                    "uses": [],
                },
            )
            _write_yaml(
                specs / "containers" / "container.api_service.yaml",
                {
                    "meta": _base_meta("container.api_service", "container", "container"),
                    "changelog": _changelog(),
                    "implements": [],
                    "uses": [],
                    "container_architecture": {
                        "type": "api_service",
                        "technology_stack": ["Node.js"],
                        "deployment_unit": "Cloud Run",
                        "data_stores": [],
                        "communication": [],
                        "runtime_assumptions": [
                            "Behind Global External HTTPS LB (2 proxy hops)",
                            {
                                "name": "fail_fast_env",
                                "assumption": "DATABASE_URL and GCS_MEDIA_BUCKET must be set at boot",
                                "fail_mode": "fail_fast",
                                "affects_components": ["component.rate_limiter"],
                            },
                        ],
                    },
                    "relationships": {
                        "contains": ["component.rate_limiter"],
                        "depends_on": [],
                        "used_by": [],
                        "integrates_with": [],
                    },
                },
            )

            report = validate(specs, strict=True)
            self.assertEqual(report.errors, [], [f.format() for f in report.errors])

            kernel = load_kernel(specs)
            c_blast = blast(kernel, "container.api_service")
            assert c_blast is not None
            self.assertEqual(len(c_blast["runtime_assumptions"]), 2)
            self.assertIn("runtime_assumptions:", format_blast(c_blast))

            comp_blast = blast(kernel, "component.rate_limiter")
            assert comp_blast is not None
            self.assertEqual(len(comp_blast["runtime_assumptions"]), 2)
            self.assertEqual(comp_blast["runtime_assumptions"][1]["name"], "fail_fast_env")

            # Rule 37 error cases under 9.2.2 vs warning under 9.2.1 (and 9.1.0)
            _write_yaml(
                specs / "containers" / "container.api_service.yaml",
                {
                    "meta": _base_meta("container.api_service", "container", "container"),
                    "changelog": _changelog(),
                    "implements": [],
                    "uses": [],
                    "container_architecture": {
                        "type": "api_service",
                        "runtime_assumptions": [
                            {
                                "name": "bad_assumption",
                                "assumption": "test",
                                "fail_mode": "silently_ignore",
                                "affects_components": ["component.missing_one"],
                            }
                        ],
                    },
                },
            )
            err_report = validate(specs, strict=False)
            rule37_errors = [f for f in err_report.errors if f.rule == "37"]
            self.assertEqual(len(rule37_errors), 2, [f.format() for f in err_report.findings])

            _write_config(repo, "9.2.1")
            warn_report = validate(specs, strict=False)
            self.assertEqual(
                [f for f in warn_report.errors if f.rule == "37"],
                [],
            )
            self.assertEqual(
                len([f for f in warn_report.warnings if f.rule == "37"]),
                2,
            )

    def test_boilerplates_and_skills_parity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            specs = Path(tmp) / "specs"
            _write_config(Path(tmp), "9.2.2")
            for fname in (
                "foundation.error_handling.yaml",
                "foundation.security_baseline.yaml",
                "foundation.data_model_conventions.yaml",
            ):
                src = KIT / "specplane" / "foundations" / fname
                loaded = yaml.safe_load(src.read_text(encoding="utf-8"))
                self.assertIn("invariants", loaded, fname)
                loaded["meta"]["version"] = "1.0.0"
                loaded["meta"]["introduced_in"] = "1.0.0"
                loaded["changelog"] = _changelog()
                dst = specs / "foundations" / fname
                _write_yaml(dst, loaded)

            report = validate(specs, strict=True)
            self.assertEqual(report.errors, [], [f.format() for f in report.errors])

            import importlib.util

            spec = importlib.util.spec_from_file_location(
                "specplane_bundle_kit", KIT / "packaging" / "bundle_kit.py"
            )
            assert spec is not None and spec.loader is not None
            bundle_mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(bundle_mod)
            bundle_root = bundle_mod.populate_bundle(KIT, Path(tmp) / "_specplane_kit")
            for skill in ("specplane-implement", "specplane-review"):
                agents_md = (KIT / ".agents" / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
                cursor_md = (KIT / ".cursor" / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
                bundle_agents = (
                    bundle_root / ".agents" / "skills" / skill / "SKILL.md"
                ).read_text(encoding="utf-8")
                bundle_cursor = (
                    bundle_root / ".cursor" / "skills" / skill / "SKILL.md"
                ).read_text(encoding="utf-8")
                self.assertEqual(agents_md, cursor_md)
                self.assertEqual(agents_md, bundle_agents)
                self.assertEqual(agents_md, bundle_cursor)


if __name__ == "__main__":
    unittest.main()
