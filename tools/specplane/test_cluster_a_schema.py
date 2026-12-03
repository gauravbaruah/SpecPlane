#!/usr/bin/env python3
"""Tests for SpecPlane v9.2.0 schema validation and version-aware severity."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from validate import CONTAINER_TYPES, DIAGRAM_ROLES, validate  # noqa: E402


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


class TestClusterASchemaV92(unittest.TestCase):
    def test_container_types_and_foundation_extends_invariants(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_config(repo, "9.2.0")
            specs = repo / "specs"

            # Valid container with expanded type + optional container depth fields
            for ctype in sorted(CONTAINER_TYPES):
                cid = f"container.sample_{ctype}"
                _write_yaml(
                    specs / "containers" / f"{cid}.yaml",
                    {
                        "meta": _base_meta(cid, "container", "container"),
                        "changelog": _changelog(),
                        "container_architecture": {
                            "type": ctype,
                            "technology_stack": ["Python"],
                            "deployment_unit": "docker",
                        },
                        "technical_constraints": {"performance": {"response_time": "<200ms"}},
                        "observability": {"metrics": ["request_latency_ms"]},
                        "rollout": {"strategy": "canary"},
                        "diagrams": [
                            {
                                "type": "container",
                                "diagram_role": "info_trust_boundary",
                                "title": f"{ctype} boundary",
                                "mermaid": "flowchart LR\n  A-->B",
                            }
                        ],
                    },
                )

            # Valid foundations with extends chain, invariants, and valid inherited waiver
            _write_yaml(
                specs / "foundations" / "foundation.security_base.yaml",
                {
                    "meta": _base_meta("foundation.security_base", "foundation"),
                    "changelog": _changelog(),
                    "provides": ["TLS baseline"],
                    "used_by": {"containers": [], "components": []},
                    "invariants": [
                        {"id": "inv_tls_13", "rule": "TLS 1.3+ required", "enforcement": "ci"}
                    ],
                },
            )
            _write_yaml(
                specs / "foundations" / "foundation.api_security.yaml",
                {
                    "meta": _base_meta("foundation.api_security", "foundation"),
                    "changelog": _changelog(),
                    "provides": ["API auth"],
                    "used_by": {"containers": [], "components": []},
                    "extends": ["foundation.security_base"],
                    "invariants": [
                        {"id": "inv_jwt", "rule": "JWT required", "enforcement": "runtime"}
                    ],
                    "waivers": [
                        {
                            "invariant_id": "inv_tls_13",
                            "component": "component.dev_proxy",
                            "reason": "Local loopback proxy only",
                            "owner": "platform",
                            "expires": "2027-01-01",
                        }
                    ],
                },
            )

            report = validate(specs)
            self.assertEqual([f.format() for f in report.errors], [])

            # Invalid container type -> error (rule 23)
            _write_yaml(
                specs / "containers" / "container.bad_type.yaml",
                {
                    "meta": _base_meta("container.bad_type", "container", "container"),
                    "changelog": _changelog(),
                    "container_architecture": {"type": "mainframe_blob"},
                },
            )
            # Dangling extends + cyclic extends + malformed invariant + dangling waiver -> errors (rules 24 & 25)
            _write_yaml(
                specs / "foundations" / "foundation.cycle_a.yaml",
                {
                    "meta": _base_meta("foundation.cycle_a", "foundation"),
                    "changelog": _changelog(),
                    "provides": ["A"],
                    "used_by": {"containers": [], "components": []},
                    "extends": ["foundation.cycle_b", "foundation.does_not_exist"],
                    "invariants": [{"id": "", "rule": ""}],
                    "waivers": [{"invariant_id": "inv_unknown", "reason": "", "owner": ""}],
                },
            )
            _write_yaml(
                specs / "foundations" / "foundation.cycle_b.yaml",
                {
                    "meta": _base_meta("foundation.cycle_b", "foundation"),
                    "changelog": _changelog(),
                    "provides": ["B"],
                    "used_by": {"containers": [], "components": []},
                    "extends": ["foundation.cycle_a"],
                },
            )

            bad = validate(specs)
            err_rules = {f.rule for f in bad.errors}
            self.assertIn("23", err_rules)
            self.assertIn("24", err_rules)
            self.assertIn("25", err_rules)
            msgs = "\n".join(f.message for f in bad.errors)
            self.assertIn("mainframe_blob", msgs)
            self.assertIn("foundation.does_not_exist", msgs)
            self.assertIn("cycle detected", msgs)
            self.assertIn("inv_unknown", msgs)

    def test_external_systems_boundary_contracts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_config(repo, "9.2.0")
            specs = repo / "specs"

            _write_yaml(
                specs / "components" / "api" / "component.billing_adapter.yaml",
                {
                    "meta": _base_meta("component.billing_adapter", "component", "service"),
                    "changelog": _changelog(),
                    "implementation": {
                        "contracts": {
                            "apis": [
                                {
                                    "name": "create_charge",
                                    "method": "POST",
                                    "path": "/v1/charges",
                                    "auth": "bearer_jwt",
                                },
                                "GET /v1/health",
                            ],
                            "events": [
                                {
                                    "name": "charge_settled",
                                    "payload_schema": "ChargeSettledV1",
                                    "producer": "component.billing_adapter",
                                    "consumers": ["component.ledger"],
                                }
                            ],
                            "states": ["idle", {"name": "settling"}],
                        },
                        "dependencies": {"external": ["stripe_billing"]},
                    },
                },
            )
            _write_yaml(
                specs / "system.acme.yaml",
                {
                    "meta": _base_meta("system.acme", "system", "system"),
                    "changelog": _changelog(),
                    "system_context": {
                        "actors": ["customer"],
                        "external_systems": [
                            "Legacy Email Relay",
                            {
                                "id": "stripe_billing",
                                "name": "Stripe Billing",
                                "auth": "api_key_secret_manager",
                                "scopes": ["charges:write"],
                                "test_vs_live": "separate keys",
                                "rate_limit": "100 req/s",
                                "timeout_s": 10,
                                "retry": "exponential backoff max 3",
                                "failure_mode": "fail_closed",
                                "webhook_verification": "HMAC-SHA256",
                                "idempotency": "Idempotency-Key",
                                "pii_egress": ["email"],
                                "owner_component": "component.billing_adapter",
                            },
                        ],
                    },
                },
            )

            report = validate(specs)
            self.assertEqual([f.format() for f in report.errors], [])

            # Invalid failure_mode, missing id, and unknown owner_component -> rule 26 errors
            _write_yaml(
                specs / "system.acme.yaml",
                {
                    "meta": _base_meta("system.acme", "system", "system"),
                    "changelog": _changelog(),
                    "system_context": {
                        "external_systems": [
                            {
                                "id": "",
                                "failure_mode": "explode",
                                "owner_component": "component.missing",
                            }
                        ]
                    },
                },
            )
            bad = validate(specs)
            r26 = [f for f in bad.errors if f.rule == "26"]
            self.assertGreaterEqual(len(r26), 3, [f.format() for f in bad.errors])

    def test_entities_and_runtime_resources(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_config(repo, "9.2.0")
            specs = repo / "specs"

            _write_yaml(
                specs / "capabilities" / "capability.invitations.yaml",
                {
                    "meta": _base_meta("capability.invitations", "capability"),
                    "changelog": _changelog(),
                    "responsibilities": ["Manage workspace invitations"],
                    "flows": [{"id": "send_invite", "entity_ref": "invitation"}],
                    "entities": [
                        {
                            "id": "invitation",
                            "name": "Workspace Invitation",
                            "states": ["pending", "accepted", "revoked"],
                            "terminal_states": ["accepted", "revoked"],
                            "transitions": [
                                {
                                    "from": "pending",
                                    "to": "accepted",
                                    "trigger": "accept",
                                    "actor": "invitee",
                                    "guard": "not expired",
                                }
                            ],
                            "stores": ["postgres.invitations"],
                            "disposal": {
                                "policy": "purge",
                                "retention": "90d",
                                "delete_cascade": ["invitation_tokens"],
                            },
                        }
                    ],
                },
            )
            _write_yaml(
                specs / "capabilities" / "capability.onboarding.yaml",
                {
                    "meta": _base_meta("capability.onboarding", "capability"),
                    "changelog": _changelog(),
                    "responsibilities": ["Onboard invited users"],
                    "flows": ["Accept invite"],
                    "uses_entities": ["invitation"],
                },
            )
            _write_yaml(
                specs / "containers" / "container.api.yaml",
                {
                    "meta": _base_meta("container.api", "container", "container"),
                    "changelog": _changelog(),
                    "container_architecture": {
                        "type": "api_service",
                        "resources": [
                            {
                                "name": "pg_pool",
                                "kind": "connection_pool",
                                "init": "eager",
                                "bounds": "max 20",
                                "failure_mode": "fail_closed",
                                "teardown": "drain 10s",
                            }
                        ],
                    },
                },
            )
            _write_yaml(
                specs / "components" / "api" / "component.invite_svc.yaml",
                {
                    "meta": _base_meta("component.invite_svc", "component", "service"),
                    "changelog": _changelog(),
                    "implementation": {
                        "resources": [
                            {
                                "name": "jwks_cache",
                                "kind": "cache",
                                "init": "lazy",
                                "bounds": "64 keys",
                                "failure_mode": "degraded",
                                "teardown": "clear",
                            }
                        ]
                    },
                },
            )

            report = validate(specs)
            self.assertEqual([f.format() for f in report.errors], [])

            # Introduce invalid entity terminal_state, transition, disposal.delete_cascade, uses_entities, and resources
            _write_yaml(
                specs / "capabilities" / "capability.invitations.yaml",
                {
                    "meta": _base_meta("capability.invitations", "capability"),
                    "changelog": _changelog(),
                    "entities": [
                        {
                            "id": "invitation",
                            "states": ["pending", "accepted"],
                            "terminal_states": ["ghost_state"],
                            "transitions": [{"from": "pending", "to": "phantom"}],
                            "disposal": {"delete_cascade": "not_a_list"},
                        }
                    ],
                },
            )
            _write_yaml(
                specs / "capabilities" / "capability.onboarding.yaml",
                {
                    "meta": _base_meta("capability.onboarding", "capability"),
                    "changelog": _changelog(),
                    "uses_entities": ["nonexistent_entity"],
                },
            )
            _write_yaml(
                specs / "components" / "api" / "component.invite_svc.yaml",
                {
                    "meta": _base_meta("component.invite_svc", "component", "service"),
                    "changelog": _changelog(),
                    "implementation": {
                        "resources": [{"name": "", "init": "instant"}]
                    },
                },
            )

            bad = validate(specs)
            r27 = [f for f in bad.errors if f.rule == "27"]
            r28 = [f for f in bad.errors if f.rule == "28"]
            self.assertGreaterEqual(len(r27), 4, [f.format() for f in bad.errors])
            self.assertGreaterEqual(len(r28), 2, [f.format() for f in bad.errors])

    def test_diagram_role_and_version_aware_severity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            specs = repo / "specs"

            # Valid diagram roles
            _write_yaml(
                specs / "capabilities" / "capability.checkout.yaml",
                {
                    "meta": _base_meta("capability.checkout", "capability"),
                    "changelog": _changelog(),
                    "diagrams": [
                        {"type": "sequence", "diagram_role": role, "title": role, "mermaid": "sequenceDiagram\n  A->>B: hi"}
                        for role in sorted(DIAGRAM_ROLES)
                    ],
                },
            )
            _write_config(repo, "9.2.0")
            self.assertEqual([f.format() for f in validate(specs).errors], [])

            # Malformed diagram_role -> check version-aware severity
            _write_yaml(
                specs / "capabilities" / "capability.checkout.yaml",
                {
                    "meta": _base_meta("capability.checkout", "capability"),
                    "changelog": _changelog(),
                    "diagrams": [
                        {
                            "type": "flowchart",
                            "diagram_role": "marketing_slide",
                            "title": "Bad role",
                            "mermaid": "flowchart LR\n  A-->B",
                        }
                    ],
                },
            )

            # 1) schemaVersion 9.2.0 -> ERROR
            _write_config(repo, "9.2.0")
            rep_92 = validate(specs)
            self.assertTrue(any(f.rule == "29" for f in rep_92.errors), [f.format() for f in rep_92.findings])
            self.assertEqual([f for f in rep_92.warnings if f.rule == "29"], [])

            # 2) schemaVersion 9.1.0 without strict -> WARNING (no errors)
            _write_config(repo, "9.1.0")
            rep_91 = validate(specs)
            self.assertEqual([f for f in rep_91.errors if f.rule == "29"], [])
            self.assertTrue(any(f.rule == "29" for f in rep_91.warnings), [f.format() for f in rep_91.findings])

            # 3) schemaVersion 9.1.0 with strict=True -> ERROR
            rep_91_strict = validate(specs, strict=True)
            self.assertTrue(any(f.rule == "29" for f in rep_91_strict.errors), [f.format() for f in rep_91_strict.findings])

            # 4) Missing specplane.config.json -> defaults to 9.1.0 -> WARNING
            (repo / "specplane.config.json").unlink()
            rep_default = validate(specs)
            self.assertEqual([f for f in rep_default.errors if f.rule == "29"], [])
            self.assertTrue(any(f.rule == "29" for f in rep_default.warnings), [f.format() for f in rep_default.findings])


if __name__ == "__main__":
    unittest.main()
