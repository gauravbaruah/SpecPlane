#!/usr/bin/env python3
"""Tests for Wave 4A: Promotion Integrity (SP-01, SP-02, SP-03, unconditional rollback, delta freshness)."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("SPECPLANE_TELEMETRY", "0")

from kernel import (  # noqa: E402
    CHANGE_OPEN,
    CHANGE_PROMOTED,
    _verify_patch_applied,
    load_kernel,
    promote_change,
    run_sensors,
)


def _write_yaml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def _write_config(repo_dir: Path, schema_version: str = "9.2.2") -> None:
    (repo_dir / "specplane.config.json").write_text(
        json.dumps({"version": 1, "schemaVersion": schema_version, "specRoot": "specs"}) + "\n",
        encoding="utf-8",
    )


def _cap_doc(
    spec_id: str,
    *,
    status: str = "active",
    entities: list[dict] | None = None,
    flows: list | None = None,
) -> dict:
    doc: dict = {
        "meta": {
            "id": spec_id,
            "purpose": f"Purpose of {spec_id}",
            "level": "capability",
            "owner": "platform",
            "status": status,
            "version": "1.0.0",
            "introduced_in": "1.0.0",
        },
        "changelog": [
            {"date": "2026-12-16", "author": "init", "summary": "init", "breaking": False}
        ],
        "responsibilities": [f"Provide {spec_id}"],
        "flows": flows if flows is not None else [f"Use {spec_id}"],
        "business_value": {"user_outcome": "Value", "objective": "Obj"},
        "constraints": {"legal": [], "security": [], "ux": [], "data_classification": "internal"},
    }
    if entities is not None:
        doc["entities"] = entities
    return doc


class TestWave4aPromotionIntegrity(unittest.TestCase):
    def test_sp01_append_identity_conflict_id_and_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_config(repo)
            specs = repo / "specs"
            cap_path = specs / "capabilities" / "capability.billing.yaml"
            _write_yaml(
                cap_path,
                _cap_doc(
                    "capability.billing",
                    entities=[
                        {"id": "subscription", "states": ["active"], "retention": "30_days"},
                    ],
                    flows=[{"id": "checkout", "name": "Checkout", "goal": "Pay cleanly"}],
                ),
            )

            # 1) Exact id + properties match stays idempotent (no conflict, no duplicate)
            _write_yaml(
                specs / "changes" / "exact_dup" / "proposal.yaml",
                {
                    "id": "exact_dup",
                    "kind": "evolve",
                    "status": "draft",
                    "opened": "2026-12-17",
                    "promise_ids": ["capability.billing"],
                    "why": "Idempotent entity declaration",
                },
            )
            _write_yaml(
                specs / "changes" / "exact_dup" / "delta.yaml",
                {
                    "change_id": "exact_dup",
                    "kind": "evolve",
                    "ADDED": [],
                    "MODIFIED": [
                        {
                            "id": "capability.billing",
                            "summary": "Confirm exact entity",
                            "patch": {
                                "append": {
                                    "entities": [
                                        {"id": "subscription", "states": ["active"], "retention": "30_days"}
                                    ]
                                }
                            },
                        }
                    ],
                    "REMOVED": [],
                    "RENAMED": [],
                },
            )
            ok_res = promote_change(load_kernel(specs), "exact_dup", today="2026-12-17", repo=repo)
            self.assertTrue(ok_res["ok"], ok_res)
            loaded = yaml.safe_load(cap_path.read_text(encoding="utf-8"))
            self.assertEqual(len(loaded["entities"]), 1)

            # 2) id collision with differing retention -> hard error (not silent pass)
            _write_yaml(
                specs / "changes" / "id_conflict" / "proposal.yaml",
                {
                    "id": "id_conflict",
                    "kind": "evolve",
                    "status": "draft",
                    "opened": "2026-12-17",
                    "promise_ids": ["capability.billing"],
                    "why": "Change retention via append",
                },
            )
            _write_yaml(
                specs / "changes" / "id_conflict" / "delta.yaml",
                {
                    "change_id": "id_conflict",
                    "kind": "evolve",
                    "ADDED": [],
                    "MODIFIED": [
                        {
                            "id": "capability.billing",
                            "summary": "Conflicting retention",
                            "patch": {
                                "append": {
                                    "entities": [
                                        {"id": "subscription", "states": ["active"], "retention": "90_days"}
                                    ]
                                }
                            },
                        }
                    ],
                    "REMOVED": [],
                    "RENAMED": [],
                },
            )
            bad_id = promote_change(load_kernel(specs), "id_conflict", today="2026-12-17", repo=repo)
            self.assertFalse(bad_id["ok"])
            self.assertEqual(bad_id["state"], CHANGE_OPEN)
            self.assertTrue(any("identity conflict" in p for p in bad_id["problems"]), bad_id)
            loaded_after = yaml.safe_load(cap_path.read_text(encoding="utf-8"))
            self.assertEqual(loaded_after["entities"][0]["retention"], "30_days")
            shutil.rmtree(specs / "changes" / "id_conflict")

            # _verify_patch_applied must also fail on id and name conflicts
            verify_id_probs = _verify_patch_applied(
                loaded_after,
                {"append": {"entities": [{"id": "subscription", "states": ["active"], "retention": "90_days"}]}},
                "capability.billing",
            )
            self.assertTrue(verify_id_probs)
            verify_name_probs = _verify_patch_applied(
                {"items": [{"name": "webhook", "ttl": 10}]},
                {"append": {"items": [{"name": "webhook", "ttl": 99}]}},
                "capability.billing",
            )
            self.assertTrue(verify_name_probs)

            # 3) name collision (without id) during promote -> hard error
            _write_yaml(
                specs / "changes" / "name_conflict" / "proposal.yaml",
                {
                    "id": "name_conflict",
                    "kind": "evolve",
                    "status": "draft",
                    "opened": "2026-12-17",
                    "promise_ids": ["capability.billing"],
                    "why": "Conflicting webhook name",
                },
            )
            _write_yaml(
                specs / "changes" / "name_conflict" / "delta.yaml",
                {
                    "change_id": "name_conflict",
                    "kind": "evolve",
                    "ADDED": [],
                    "MODIFIED": [
                        {
                            "id": "capability.billing",
                            "summary": "Seed webhook",
                            "patch": {"set": {"hooks": [{"name": "stripe", "timeout_s": 5}]}},
                        }
                    ],
                    "REMOVED": [],
                    "RENAMED": [],
                },
            )
            self.assertTrue(promote_change(load_kernel(specs), "name_conflict", repo=repo)["ok"])
            _write_yaml(
                specs / "changes" / "name_conflict_2" / "proposal.yaml",
                {
                    "id": "name_conflict_2",
                    "kind": "evolve",
                    "status": "draft",
                    "opened": "2026-12-17",
                    "promise_ids": ["capability.billing"],
                    "why": "Conflicting hook timeout",
                },
            )
            _write_yaml(
                specs / "changes" / "name_conflict_2" / "delta.yaml",
                {
                    "change_id": "name_conflict_2",
                    "kind": "evolve",
                    "ADDED": [],
                    "MODIFIED": [
                        {
                            "id": "capability.billing",
                            "summary": "Conflict on name",
                            "patch": {"append": {"hooks": [{"name": "stripe", "timeout_s": 30}]}},
                        }
                    ],
                    "REMOVED": [],
                    "RENAMED": [],
                },
            )
            bad_name = promote_change(load_kernel(specs), "name_conflict_2", repo=repo)
            self.assertFalse(bad_name["ok"])
            self.assertTrue(any("identity conflict" in p for p in bad_name["problems"]), bad_name)

    def test_sp02_malformed_patch_paths_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_config(repo)
            specs = repo / "specs"
            cap_path = specs / "capabilities" / "capability.auth.yaml"
            _write_yaml(cap_path, _cap_doc("capability.auth"))
            orig = cap_path.read_text(encoding="utf-8")

            for idx, bad_path in enumerate([".", "...", ".meta.status", "meta..status", "meta. .status", "meta.owner."]):
                slug = f"bad_path_{idx}"
                _write_yaml(
                    specs / "changes" / slug / "proposal.yaml",
                    {
                        "id": slug,
                        "kind": "evolve",
                        "status": "draft",
                        "opened": "2026-12-17",
                        "promise_ids": ["capability.auth"],
                        "why": "Bad patch path",
                    },
                )
                _write_yaml(
                    specs / "changes" / slug / "delta.yaml",
                    {
                        "change_id": slug,
                        "kind": "evolve",
                        "ADDED": [],
                        "MODIFIED": [
                            {
                                "id": "capability.auth",
                                "summary": "Invalid path",
                                "patch": {"set": {bad_path: "broken"}},
                            }
                        ],
                        "REMOVED": [],
                        "RENAMED": [],
                    },
                )
                res = promote_change(load_kernel(specs), slug, repo=repo)
                self.assertFalse(res["ok"], f"{bad_path!r} should fail: {res}")
                self.assertEqual(res["state"], CHANGE_OPEN)
                self.assertTrue(any("malformed dot path" in p or "empty path" in p for p in res["problems"]), res)
                self.assertEqual(cap_path.read_text(encoding="utf-8"), orig)

    def test_sp03_conflicting_and_overlapping_patch_ops_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_config(repo)
            specs = repo / "specs"
            _write_yaml(specs / "capabilities" / "capability.auth.yaml", _cap_doc("capability.auth", status="planned"))

            cases = [
                ("conflict_status", {"set_status": "active", "set": {"meta.status": "deprecated"}}),
                ("overlap_ancestor", {"set": {"constraints": {"data_classification": "internal"}, "constraints.security": ["soc2"]}}),
                ("set_append_same", {"set": {"entities": []}, "append": {"entities": [{"id": "user", "states": ["ok"]}]}}),
            ]
            for slug, patch_doc in cases:
                _write_yaml(
                    specs / "changes" / slug / "proposal.yaml",
                    {
                        "id": slug,
                        "kind": "evolve",
                        "status": "draft",
                        "opened": "2026-12-17",
                        "promise_ids": ["capability.auth"],
                        "why": "Conflicting writes",
                    },
                )
                _write_yaml(
                    specs / "changes" / slug / "delta.yaml",
                    {
                        "change_id": slug,
                        "kind": "evolve",
                        "ADDED": [],
                        "MODIFIED": [
                            {
                                "id": "capability.auth",
                                "summary": "Conflicting patch",
                                "patch": patch_doc,
                            }
                        ],
                        "REMOVED": [],
                        "RENAMED": [],
                    },
                )
                res = promote_change(load_kernel(specs), slug, repo=repo)
                self.assertFalse(res["ok"], f"{slug} should fail: {res}")
                self.assertEqual(res["state"], CHANGE_OPEN)
                self.assertTrue(any("conflicting patch operations" in p for p in res["problems"]), res)

    def test_unconditional_rollback_and_delta_evidence_freshness(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_config(repo)
            specs = repo / "specs"
            cap_a = specs / "capabilities" / "capability.alpha.yaml"
            cap_b = specs / "capabilities" / "capability.beta.yaml"
            _write_yaml(cap_a, _cap_doc("capability.alpha", status="planned"))
            _write_yaml(cap_b, _cap_doc("capability.beta", status="planned"))
            orig_a = cap_a.read_text(encoding="utf-8")
            orig_b = cap_b.read_text(encoding="utf-8")

            # Non-patch multi-spec change that fails post-write validation
            change_dir = specs / "changes" / "multi_fail"
            _write_yaml(
                change_dir / "proposal.yaml",
                {
                    "id": "multi_fail",
                    "kind": "evolve",
                    "status": "draft",
                    "opened": "2026-12-17",
                    "promise_ids": ["capability.alpha", "capability.beta"],
                    "why": "Multi-spec rollback test",
                },
            )
            _write_yaml(
                change_dir / "delta.yaml",
                {
                    "change_id": "multi_fail",
                    "kind": "evolve",
                    "ADDED": [],
                    "MODIFIED": [
                        {"id": "capability.alpha", "summary": "Alpha non-patch change"},
                        {"id": "capability.beta", "summary": "Beta non-patch change"},
                    ],
                    "REMOVED": [],
                    "RENAMED": [],
                },
            )
            with patch("kernel._validate_problems", return_value=["simulated post-write failure"]):
                res = promote_change(load_kernel(specs), "multi_fail", today="2026-12-17", repo=repo)
            self.assertFalse(res["ok"])
            self.assertEqual(res["state"], CHANGE_OPEN)
            self.assertTrue(change_dir.is_dir())
            self.assertFalse((specs / "changes" / "_archive" / "multi_fail").exists())
            self.assertEqual(cap_a.read_text(encoding="utf-8"), orig_a)
            self.assertEqual(cap_b.read_text(encoding="utf-8"), orig_b)

            # Mutating delta.yaml patch: invalidates recorded evidence.json and blocks promote
            fresh_dir = specs / "changes" / "fresh_patch"
            _write_yaml(
                fresh_dir / "proposal.yaml",
                {
                    "id": "fresh_patch",
                    "kind": "evolve",
                    "status": "draft",
                    "opened": "2026-12-17",
                    "promise_ids": ["capability.alpha"],
                    "why": "Evidence freshness check",
                    "evidence_contract": "required",
                },
            )
            _write_yaml(
                fresh_dir / "delta.yaml",
                {
                    "change_id": "fresh_patch",
                    "kind": "evolve",
                    "ADDED": [],
                    "MODIFIED": [
                        {
                            "id": "capability.alpha",
                            "summary": "Graduate alpha",
                            "patch": {"set_status": "active"},
                        }
                    ],
                    "REMOVED": [],
                    "RENAMED": [],
                },
            )
            _write_yaml(
                fresh_dir / "success.yaml",
                {
                    "change_id": "fresh_patch",
                    "kind": "evolve",
                    "sensors": [
                        {
                            "id": "s1",
                            "promise": "capability.alpha",
                            "must": "always true",
                            "method": "automated",
                            "run": {"argv": [sys.executable, "-c", "print('ok')"]},
                        }
                    ],
                },
            )
            run_res = run_sensors(load_kernel(specs), "fresh_patch", repo=repo, record=True)
            self.assertTrue(run_res["ok"], run_res)

            # Edit delta.yaml patch after evidence was recorded
            _write_yaml(
                fresh_dir / "delta.yaml",
                {
                    "change_id": "fresh_patch",
                    "kind": "evolve",
                    "ADDED": [],
                    "MODIFIED": [
                        {
                            "id": "capability.alpha",
                            "summary": "Graduate alpha",
                            "patch": {"set_status": "deprecated"},
                        }
                    ],
                    "REMOVED": [],
                    "RENAMED": [],
                },
            )
            stale_res = promote_change(load_kernel(specs), "fresh_patch", today="2026-12-17", repo=repo)
            self.assertFalse(stale_res["ok"])
            self.assertTrue(stale_res["stale_evidence"]["stale"])
            self.assertTrue(any("stale evidence.json" in p for p in stale_res["problems"]), stale_res)


if __name__ == "__main__":
    unittest.main()
