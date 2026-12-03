#!/usr/bin/env python3
"""Tests for SpecPlane v9.2.1 analytics, privacy/PHI, observability correlation, and foundation boilerplates."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
KIT = ROOT.parent.parent
sys.path.insert(0, str(ROOT))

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
    meta = {
        "id": spec_id,
        "purpose": f"Purpose of {spec_id}",
        "level": level,
        "owner": "team",
        "status": "active",
        "version": "1.0.0",
        "introduced_in": "1.0.0",
    }
    if spec_type is not None:
        meta["type"] = spec_type
    return meta


def _changelog() -> list[dict]:
    return [{"date": "2026-12-03", "author": "test", "summary": "init", "breaking": False}]


class TestClusterB1AnalyticsPrivacyQA(unittest.TestCase):
    def test_analytics_event_alignment_and_shape(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_config(repo, "9.2.1")
            specs = repo / "specs"

            # Valid capability with both string and mapping analytics_events
            _write_yaml(
                specs / "capabilities" / "capability.checkout.yaml",
                {
                    "meta": _base_meta("capability.checkout", "capability"),
                    "changelog": _changelog(),
                    "responsibilities": ["Handle checkout flow"],
                    "flows": ["Checkout"],
                    "analytics_events": [
                        "checkout_started",
                        {
                            "name": "checkout_completed",
                            "when": "order confirmed",
                            "properties": ["order_id", "currency"],
                            "emitted_by": "component.checkout_service",
                            "pii_safe": True,
                            "pii_fields": [],
                        },
                    ],
                    "realized_by": {"components": ["component.checkout_service"]},
                },
            )
            _write_yaml(
                specs / "components" / "api" / "component.checkout_service.yaml",
                {
                    "meta": _base_meta("component.checkout_service", "component", "service"),
                    "changelog": _changelog(),
                    "implements": ["capability.checkout"],
                    "planning": {
                        "analytics": {
                            "events": [
                                {"name": "checkout_started", "pii_safe": True},
                                {"name": "checkout_completed", "pii_safe": True, "pii_fields": []},
                            ]
                        }
                    },
                },
            )

            report = validate(specs)
            self.assertEqual([f.format() for f in report.errors], [])

            # Introduce mismatched event name, empty name, bad pii_safe type, bad pii_fields type -> rule 30 errors
            _write_yaml(
                specs / "components" / "api" / "component.checkout_service.yaml",
                {
                    "meta": _base_meta("component.checkout_service", "component", "service"),
                    "changelog": _changelog(),
                    "implements": ["capability.checkout"],
                    "planning": {
                        "analytics": {
                            "events": [
                                {"name": "checkout_completed", "pii_safe": "yes", "pii_fields": "email"},
                                {"name": "undeclared_event", "pii_safe": True},
                                {"name": ""},
                            ]
                        }
                    },
                },
            )
            bad = validate(specs)
            r30 = [f for f in bad.errors if f.rule == "30"]
            self.assertGreaterEqual(len(r30), 4, [f.format() for f in bad.errors])
            msgs = "\n".join(f.message for f in r30)
            self.assertIn("undeclared_event", msgs)
            self.assertIn("pii_safe must be a boolean", msgs)
            self.assertIn("pii_fields must be a list", msgs)
            self.assertIn("requires a non-empty 'name'", msgs)

    def test_pii_phi_analytics_safety_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_config(repo, "9.2.1")
            specs = repo / "specs"

            _write_yaml(
                specs / "foundations" / "foundation.privacy_consent.yaml",
                {
                    "meta": _base_meta("foundation.privacy_consent", "foundation"),
                    "changelog": _changelog(),
                    "provides": ["Privacy rules"],
                    "used_by": {"containers": [], "components": ["component.patient_intake"]},
                },
            )

            # Valid: regulated component uses foundation.privacy_consent
            _write_yaml(
                specs / "components" / "api" / "component.patient_intake.yaml",
                {
                    "meta": _base_meta("component.patient_intake", "component", "service"),
                    "changelog": _changelog(),
                    "uses": ["foundation.privacy_consent"],
                    "planning": {
                        "analytics": {
                            "events": [{"name": "intake_submitted"}]
                        }
                    },
                    "implementation": {
                        "technical_constraints": {
                            "security": {"data_classification": "regulated"}
                        }
                    },
                },
            )
            # Valid: confidential component declares explicit pii_safe on every event
            _write_yaml(
                specs / "components" / "api" / "component.billing_portal.yaml",
                {
                    "meta": _base_meta("component.billing_portal", "component", "service"),
                    "changelog": _changelog(),
                    "planning": {
                        "analytics": {
                            "events": [{"name": "invoice_viewed", "pii_safe": True, "pii_fields": []}]
                        }
                    },
                    "implementation": {
                        "technical_constraints": {
                            "security": {"data_classification": "confidential"}
                        }
                    },
                },
            )
            self.assertEqual([f.format() for f in validate(specs).errors], [])

            # Violation 1: pii_safe: true AND non-empty pii_fields -> contradiction (rule 31)
            # Violation 2: confidential/regulated component with analytics events without pii_safe or foundation.privacy_consent (rule 31)
            _write_yaml(
                specs / "components" / "api" / "component.billing_portal.yaml",
                {
                    "meta": _base_meta("component.billing_portal", "component", "service"),
                    "changelog": _changelog(),
                    "planning": {
                        "analytics": {
                            "events": [
                                {"name": "invoice_viewed", "pii_safe": True, "pii_fields": ["email"]},
                                {"name": "card_updated"},
                            ]
                        }
                    },
                    "implementation": {
                        "technical_constraints": {
                            "security": {"data_classification": "confidential"}
                        }
                    },
                },
            )
            bad = validate(specs)
            r31 = [f for f in bad.errors if f.rule == "31"]
            self.assertEqual(len(r31), 2, [f.format() for f in bad.errors])
            msgs = "\n".join(f.message for f in r31)
            self.assertIn("pii_safe: true alongside non-empty pii_fields", msgs)
            self.assertIn("foundation.privacy_consent", msgs)

    def test_observability_rollback_trigger_correlation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_config(repo, "9.2.1")
            specs = repo / "specs"

            # Valid component: rollback_trigger + observability with slos and string join_key
            _write_yaml(
                specs / "components" / "api" / "component.auth_gateway.yaml",
                {
                    "meta": _base_meta("component.auth_gateway", "component", "service"),
                    "changelog": _changelog(),
                    "implementation": {
                        "observability": {
                            "slos": ["error_rate < 1% over 5m"],
                            "correlation": {"join_key": "request_id"},
                        },
                        "rollout": {
                            "strategy": "canary",
                            "rollback_trigger": "error_rate > 1% for 5m",
                        },
                    },
                },
            )
            # Valid container: rollback_trigger + observability with alerting.critical
            _write_yaml(
                specs / "containers" / "container.api.yaml",
                {
                    "meta": _base_meta("container.api", "container", "container"),
                    "changelog": _changelog(),
                    "container_architecture": {"type": "api_service"},
                    "observability": {
                        "alerting": {"critical": ["5xx_burn_rate_high"]},
                        "correlation": {"join_key": "trace_id"},
                    },
                    "rollout": {
                        "strategy": "blue_green",
                        "rollback_trigger": "5xx_burn_rate_high",
                    },
                },
            )
            self.assertEqual([f.format() for f in validate(specs).errors], [])

            # Violation 1: rollback_trigger with observability block lacking slos/slis/metrics/alerting
            # Violation 2: non-string observability.correlation.join_key
            _write_yaml(
                specs / "components" / "api" / "component.auth_gateway.yaml",
                {
                    "meta": _base_meta("component.auth_gateway", "component", "service"),
                    "changelog": _changelog(),
                    "implementation": {
                        "observability": {
                            "logs": ["auth_debug"],
                            "correlation": {"join_key": 12345},
                        },
                        "rollout": {
                            "strategy": "canary",
                            "rollback_trigger": "error_rate > 1% for 5m",
                        },
                    },
                },
            )
            bad = validate(specs)
            r32 = [f for f in bad.errors if f.rule == "32"]
            self.assertEqual(len(r32), 2, [f.format() for f in bad.errors])
            msgs = "\n".join(f.message for f in r32)
            self.assertIn("join_key must be a string", msgs)
            self.assertIn("no slos, slis, metrics, or alerting", msgs)

    def test_v921_version_aware_severity_and_foundation_boilerplates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            specs = repo / "specs"

            # Copy the 3 upgraded v9.2.1 foundation boilerplates and validate them cleanly under 9.2.1
            boilerplates = (
                "foundation.analytics_conventions.yaml",
                "foundation.observability_standards.yaml",
                "foundation.privacy_consent.yaml",
            )
            (specs / "foundations").mkdir(parents=True, exist_ok=True)
            for fname in boilerplates:
                src = KIT / "specplane" / "foundations" / fname
                self.assertTrue(src.is_file(), f"Missing boilerplate: {src}")
                dst = specs / "foundations" / fname
                shutil.copy2(src, dst)
                loaded = yaml.safe_load(dst.read_text(encoding="utf-8"))
                self.assertTrue(isinstance(loaded.get("invariants"), list) and len(loaded["invariants"]) >= 3, fname)
                self.assertIn("waivers", loaded, fname)

            _write_config(repo, "9.2.1")
            clean_rep = validate(specs)
            self.assertEqual([f.format() for f in clean_rep.errors], [])

            # Add a v9.2.1 violation (pii_safe contradiction) to test version-aware severity
            _write_yaml(
                specs / "components" / "api" / "component.events_worker.yaml",
                {
                    "meta": _base_meta("component.events_worker", "component", "service"),
                    "changelog": _changelog(),
                    "planning": {
                        "analytics": {
                            "events": [{"name": "user_signed_up", "pii_safe": True, "pii_fields": ["email"]}]
                        }
                    },
                },
            )

            # 1) schemaVersion 9.2.1 -> ERROR
            _write_config(repo, "9.2.1")
            rep_921 = validate(specs)
            self.assertTrue(any(f.rule == "31" for f in rep_921.errors), [f.format() for f in rep_921.findings])
            self.assertEqual([f for f in rep_921.warnings if f.rule == "31"], [])

            # 2) schemaVersion 9.2.0 without strict -> WARNING (no errors)
            _write_config(repo, "9.2.0")
            rep_920 = validate(specs)
            self.assertEqual([f for f in rep_920.errors if f.rule == "31"], [])
            self.assertTrue(any(f.rule == "31" for f in rep_920.warnings), [f.format() for f in rep_920.findings])

            # 3) schemaVersion 9.2.0 with strict=True -> ERROR
            rep_920_strict = validate(specs, strict=True)
            self.assertTrue(any(f.rule == "31" for f in rep_920_strict.errors), [f.format() for f in rep_920_strict.findings])

            # 4) schemaVersion 9.1.0 without strict -> WARNING (no errors)
            _write_config(repo, "9.1.0")
            rep_910 = validate(specs)
            self.assertEqual([f for f in rep_910.errors if f.rule == "31"], [])
            self.assertTrue(any(f.rule == "31" for f in rep_910.warnings), [f.format() for f in rep_910.findings])


if __name__ == "__main__":
    unittest.main()
