#!/usr/bin/env python3
"""Tests for SpecPlane v9.2.1 AI-native component types (evaluator, guardrail, harness, loop) and foundation boilerplates."""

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
        "owner": "ai-platform",
        "status": "active",
        "version": "1.0.0",
        "introduced_in": "1.0.0",
    }
    if spec_type is not None:
        meta["type"] = spec_type
    return meta


def _changelog() -> list[dict]:
    return [{"date": "2026-12-03", "author": "test", "summary": "init", "breaking": False}]


class TestClusterB2AINativeV921(unittest.TestCase):
    def test_ai_native_types_recognized_and_require_ai_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_config(repo, "9.2.1")
            specs = repo / "specs"

            # Minimal empty ai_config on guardrail, harness, loop -> valid (optional fields omitted)
            for ctype in ("guardrail", "harness", "loop"):
                _write_yaml(
                    specs / "components" / "ai" / f"component.sample_{ctype}.yaml",
                    {
                        "meta": _base_meta(f"component.sample_{ctype}", "component", ctype),
                        "changelog": _changelog(),
                        "ai_config": {},
                    },
                )

            report = validate(specs)
            self.assertEqual([f.format() for f in report.errors], [])

            # Missing ai_config on guardrail and non-mapping ai_config on harness -> Rule 6 errors
            _write_yaml(
                specs / "components" / "ai" / "component.sample_guardrail.yaml",
                {
                    "meta": _base_meta("component.sample_guardrail", "component", "guardrail"),
                    "changelog": _changelog(),
                },
            )
            _write_yaml(
                specs / "components" / "ai" / "component.sample_harness.yaml",
                {
                    "meta": _base_meta("component.sample_harness", "component", "harness"),
                    "changelog": _changelog(),
                    "ai_config": "not-a-dict",
                },
            )
            bad = validate(specs)
            r6 = [f for f in bad.errors if f.rule == "6"]
            self.assertEqual(len(r6), 2, [f.format() for f in bad.errors])
            msgs = "\n".join(f.message for f in r6)
            self.assertIn("requires an 'ai_config' mapping", msgs)
            self.assertIn("must be a mapping", msgs)

    def test_evaluator_v921_contract_and_open_metrics(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_config(repo, "9.2.1")
            specs = repo / "specs"

            # Target agent component
            _write_yaml(
                specs / "components" / "ai" / "component.rag_agent.yaml",
                {
                    "meta": _base_meta("component.rag_agent", "component", "agent"),
                    "changelog": _changelog(),
                    "ai_config": {"role": "Answer user questions with citations"},
                },
            )

            # Valid upgraded evaluator with open-ended metrics, numeric & string thresholds, existing target
            _write_yaml(
                specs / "components" / "ai" / "component.rag_evaluator.yaml",
                {
                    "meta": _base_meta("component.rag_evaluator", "component", "evaluator"),
                    "changelog": _changelog(),
                    "ai_config": {
                        "eval_type": "scorer",
                        "target": "component.rag_agent",
                        "scoring_method": "llm_judge",
                        "threshold": ">= 0.85",
                        "mode": "both",
                        "dataset_ref": "s3://evals/rag_golden_v2.jsonl",
                        "seed_sources": ["capability_flows", "golden_human", "prod_failures"],
                        "metrics": [
                            {"name": "grounding", "threshold": ">= 0.90", "scoring_method": "nli_checker"},
                            {"name": "ndcg@10", "threshold": 0.82, "weight": 0.5},
                            {"name": "custom_domain_citation_accuracy", "threshold": 0},
                        ],
                        "regression_gate": "block_pr_on_drop > 2%",
                        "sample_rate": 0.1,
                    },
                },
            )

            # Valid evaluator with freeform (non-spec-ID) target and legacy fields only
            _write_yaml(
                specs / "components" / "ai" / "component.legacy_evaluator.yaml",
                {
                    "meta": _base_meta("component.legacy_evaluator", "component", "evaluator"),
                    "changelog": _changelog(),
                    "ai_config": {
                        "eval_type": "dataset",
                        "target": "RAG search pipeline",
                        "scoring_method": "exact_match",
                        "threshold": "> 0.90",
                    },
                },
            )

            clean = validate(specs)
            self.assertEqual([f.format() for f in clean.errors], [])

            # Invalid evaluator fields: mode, bool sample_rate, out-of-range sample_rate, bad metrics, missing spec target
            _write_yaml(
                specs / "components" / "ai" / "component.rag_evaluator.yaml",
                {
                    "meta": _base_meta("component.rag_evaluator", "component", "evaluator"),
                    "changelog": _changelog(),
                    "ai_config": {
                        "mode": "batch_only",
                        "sample_rate": True,
                        "target": "component.does_not_exist",
                        "metrics": [
                            "not-a-mapping",
                            {"name": "", "threshold": ">= 0.8"},
                            {"name": "faithfulness", "threshold": ""},
                            {"name": "safety", "threshold": True},
                        ],
                    },
                },
            )
            _write_yaml(
                specs / "components" / "ai" / "component.legacy_evaluator.yaml",
                {
                    "meta": _base_meta("component.legacy_evaluator", "component", "evaluator"),
                    "changelog": _changelog(),
                    "ai_config": {
                        "sample_rate": 1.5,
                    },
                },
            )
            bad = validate(specs)
            r33 = [f for f in bad.errors if f.rule == "33"]
            self.assertEqual(len(r33), 8, [f.format() for f in r33])

            # Non-string evaluator.ai_config.target must emit Rule 33 ERROR on 9.2.1
            for bad_target in (["component.missing"], 123, True, {"id": "component.missing"}):
                _write_yaml(
                    specs / "components" / "ai" / "component.rag_evaluator.yaml",
                    {
                        "meta": _base_meta("component.rag_evaluator", "component", "evaluator"),
                        "changelog": _changelog(),
                        "ai_config": {"target": bad_target},
                    },
                )
                _write_yaml(
                    specs / "components" / "ai" / "component.legacy_evaluator.yaml",
                    {
                        "meta": _base_meta("component.legacy_evaluator", "component", "evaluator"),
                        "changelog": _changelog(),
                        "ai_config": {"target": "RAG search pipeline"},
                    },
                )
                res = validate(specs)
                target_r33 = [f for f in res.errors if f.rule == "33"]
                self.assertEqual(len(target_r33), 1, f"target={bad_target!r}: {[f.format() for f in target_r33]}")
                self.assertIn("ai_config.target must be a string", target_r33[0].message)

            # Non-finite floats (.nan, .inf, -.inf) in metrics[].threshold must emit Rule 33 ERROR on 9.2.1
            _write_yaml(
                specs / "components" / "ai" / "component.rag_evaluator.yaml",
                {
                    "meta": _base_meta("component.rag_evaluator", "component", "evaluator"),
                    "changelog": _changelog(),
                    "ai_config": {
                        "metrics": [
                            {"name": "nan_metric", "threshold": float("nan")},
                            {"name": "pos_inf_metric", "threshold": float("inf")},
                            {"name": "neg_inf_metric", "threshold": float("-inf")},
                        ],
                    },
                },
            )
            nonfinite_res = validate(specs)
            nonfinite_r33 = [f for f in nonfinite_res.errors if f.rule == "33"]
            self.assertEqual(len(nonfinite_r33), 3, [f.format() for f in nonfinite_r33])

    def test_guardrail_v921_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_config(repo, "9.2.1")
            specs = repo / "specs"

            _write_yaml(
                specs / "components" / "ai" / "component.support_agent.yaml",
                {
                    "meta": _base_meta("component.support_agent", "component", "agent"),
                    "changelog": _changelog(),
                    "ai_config": {"role": "Customer support agent"},
                },
            )
            _write_yaml(
                specs / "components" / "ai" / "component.pii_guardrail.yaml",
                {
                    "meta": _base_meta("component.pii_guardrail", "component", "guardrail"),
                    "changelog": _changelog(),
                    "ai_config": {
                        "scope": "output",
                        "policy": ["Redact PII/PHI before returning response"],
                        "enforcement": "redact",
                        "fail_mode": "fail_closed",
                        "targets": ["component.support_agent"],
                        "circuit_breaker": {"max_cost_usd": 0.5, "max_latency_ms": 4000},
                        "privacy_foundation": "foundation.privacy_consent",
                    },
                },
            )
            clean = validate(specs)
            self.assertEqual([f.format() for f in clean.errors], [])

            # Invalid scope, enforcement, fail_mode, empty target, missing target
            _write_yaml(
                specs / "components" / "ai" / "component.pii_guardrail.yaml",
                {
                    "meta": _base_meta("component.pii_guardrail", "component", "guardrail"),
                    "changelog": _changelog(),
                    "ai_config": {
                        "scope": "network",
                        "enforcement": "quarantine",
                        "fail_mode": "fail_fast",
                        "targets": ["", "component.missing_target"],
                    },
                },
            )
            bad = validate(specs)
            r34 = [f for f in bad.errors if f.rule == "34"]
            self.assertEqual(len(r34), 5, [f.format() for f in r34])

    def test_harness_v921_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_config(repo, "9.2.1")
            specs = repo / "specs"

            _write_yaml(
                specs / "components" / "ai" / "component.code_harness.yaml",
                {
                    "meta": _base_meta("component.code_harness", "component", "harness"),
                    "changelog": _changelog(),
                    "ai_config": {
                        "sandbox": "container",
                        "permissions": ["fs:read_workspace", "net:none"],
                        "context_budget": {"max_tokens": 64000, "compaction_trigger": "80%"},
                        "hooks": ["pre_tool_audit", "post_tool_secret_scan"],
                        "tool_policy": "allowlist_only",
                        "mcp_servers": ["docs_search"],
                    },
                },
            )
            clean = validate(specs)
            self.assertEqual([f.format() for f in clean.errors], [])

            # Invalid permissions and hooks types (non-list)
            _write_yaml(
                specs / "components" / "ai" / "component.code_harness.yaml",
                {
                    "meta": _base_meta("component.code_harness", "component", "harness"),
                    "changelog": _changelog(),
                    "ai_config": {
                        "permissions": "fs:read_workspace",
                        "hooks": {"pre": "audit"},
                    },
                },
            )
            bad = validate(specs)
            r35 = [f for f in bad.errors if f.rule == "35"]
            self.assertEqual(len(r35), 2, [f.format() for f in r35])

    def test_loop_v921_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_config(repo, "9.2.1")
            specs = repo / "specs"

            _write_yaml(
                specs / "components" / "ai" / "component.research_loop.yaml",
                {
                    "meta": _base_meta("component.research_loop", "component", "loop"),
                    "changelog": _changelog(),
                    "ai_config": {
                        "termination_criteria": ["answer_verified", "confidence >= 0.9"],
                        "max_turns": 8,
                        "budget": {"max_tokens": 50000, "max_cost_usd": 0.25, "timeout_s": 60},
                        "compaction": "summarize_after_turn_4",
                        "escalation": "handoff_to_human_queue",
                        "feedback_flywheel": {
                            "signals": ["thumbs_down", "human_override"],
                            "target_dataset_ref": "s3://evals/prod_failures.jsonl",
                            "pii_scrubbed": True,
                        },
                    },
                },
            )
            clean = validate(specs)
            self.assertEqual([f.format() for f in clean.errors], [])

            # Invalid max_turns (bool True, 0, negative), empty termination_criteria, non-bool pii_scrubbed
            _write_yaml(
                specs / "components" / "ai" / "component.research_loop.yaml",
                {
                    "meta": _base_meta("component.research_loop", "component", "loop"),
                    "changelog": _changelog(),
                    "ai_config": {
                        "max_turns": True,
                        "termination_criteria": [],
                        "feedback_flywheel": {
                            "signals": ["thumbs_down"],
                            "pii_scrubbed": "yes",
                        },
                    },
                },
            )
            _write_yaml(
                specs / "components" / "ai" / "component.zero_turn_loop.yaml",
                {
                    "meta": _base_meta("component.zero_turn_loop", "component", "loop"),
                    "changelog": _changelog(),
                    "ai_config": {
                        "max_turns": 0,
                        "feedback_flywheel": "not-a-dict",
                    },
                },
            )
            bad = validate(specs)
            r36 = [f for f in bad.errors if f.rule == "36"]
            self.assertEqual(len(r36), 5, [f.format() for f in r36])

    def test_v921_severity_matrix_and_ai_foundation_boilerplates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            specs = repo / "specs"

            # Copy the 3 upgraded v9.2.1 AI foundation boilerplates and validate them cleanly under 9.2.1
            boilerplates = (
                "foundation.eval_standards.yaml",
                "foundation.ai_guidelines.yaml",
                "foundation.model_governance.yaml",
            )
            (specs / "foundations").mkdir(parents=True, exist_ok=True)
            for fname in boilerplates:
                src = KIT / "specplane" / "foundations" / fname
                self.assertTrue(src.is_file(), f"Missing boilerplate: {src}")
                dst = specs / "foundations" / fname
                shutil.copy2(src, dst)
                loaded = yaml.safe_load(dst.read_text(encoding="utf-8"))
                self.assertTrue(
                    isinstance(loaded.get("invariants"), list) and len(loaded["invariants"]) >= 3,
                    fname,
                )
                self.assertIn("waivers", loaded, fname)

            _write_config(repo, "9.2.1")
            clean_rep = validate(specs)
            self.assertEqual([f.format() for f in clean_rep.errors], [])

            # Add a v9.2.1 AI-native violation (invalid loop max_turns) to test version-aware severity
            _write_yaml(
                specs / "components" / "ai" / "component.bad_loop.yaml",
                {
                    "meta": _base_meta("component.bad_loop", "component", "loop"),
                    "changelog": _changelog(),
                    "ai_config": {"max_turns": -1},
                },
            )

            # 1) schemaVersion 9.2.1 -> ERROR
            _write_config(repo, "9.2.1")
            rep_921 = validate(specs)
            self.assertTrue(any(f.rule == "36" for f in rep_921.errors), [f.format() for f in rep_921.findings])
            self.assertEqual([f for f in rep_921.warnings if f.rule == "36"], [])

            # 2) schemaVersion 9.2.0 without strict -> WARNING (no errors)
            _write_config(repo, "9.2.0")
            rep_920 = validate(specs)
            self.assertEqual([f for f in rep_920.errors if f.rule == "36"], [])
            self.assertTrue(any(f.rule == "36" for f in rep_920.warnings), [f.format() for f in rep_920.findings])

            # 3) schemaVersion 9.2.0 with strict=True -> ERROR
            rep_920_strict = validate(specs, strict=True)
            self.assertTrue(
                any(f.rule == "36" for f in rep_920_strict.errors),
                [f.format() for f in rep_920_strict.findings],
            )

            # 4) schemaVersion 9.1.0 without strict -> WARNING (no errors)
            _write_config(repo, "9.1.0")
            rep_910 = validate(specs)
            self.assertEqual([f for f in rep_910.errors if f.rule == "36"], [])
            self.assertTrue(any(f.rule == "36" for f in rep_910.warnings), [f.format() for f in rep_910.findings])


if __name__ == "__main__":
    unittest.main()
