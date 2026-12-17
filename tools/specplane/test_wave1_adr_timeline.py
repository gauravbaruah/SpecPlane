#!/usr/bin/env python3
"""Tests for Wave 1: ADR index (Rule 38), git-aware dates, promoted_at, decision_ids, and timeline."""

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
from impact import impact  # noqa: E402
from kernel import (  # noqa: E402
    blast,
    build_timeline,
    change_ledger,
    format_blast,
    format_promote,
    format_timeline,
    load_kernel,
    promote_change,
)
from validate import validate  # noqa: E402


def _write_yaml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def _write_md(path: Path, fm: dict, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    front = yaml.safe_dump(fm, sort_keys=False).strip()
    path.write_text(f"---\n{front}\n---\n\n{body.strip()}\n", encoding="utf-8")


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


def _changelog(author: str = "init", date_str: str = "2026-11-01", breaking: bool = False) -> list[dict]:
    return [{"date": date_str, "author": author, "summary": "init", "breaking": breaking}]


def _seed_cap(specs: Path, cap_id: str = "capability.session") -> None:
    _write_yaml(
        specs / "capabilities" / f"{cap_id}.yaml",
        {
            "meta": _base_meta(cap_id, "capability"),
            "changelog": _changelog(),
            "responsibilities": ["Manage pairing sessions"],
            "flows": ["Pair device"],
            "business_value": {"user_outcome": "Pair reliably", "objective": "Activation"},
            "constraints": {"legal": [], "security": [], "ux": [], "data_classification": "internal"},
        },
    )


class TestWave1AdrTimeline(unittest.TestCase):
    def test_adr_validation_rule_38_and_bidirectional_supersession(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_config(repo, "9.2.2")
            specs = repo / "specs"
            _seed_cap(specs, "capability.session")

            _write_md(
                specs / "decisions" / "decision.local_pairing.md",
                {
                    "id": "decision.local_pairing",
                    "date": "2026-11-08",
                    "status": "superseded",
                    "domain": "architecture",
                    "summary": "Pair phone and laptop over local-network HTTPS",
                    "affected_spec_ids": ["capability.session"],
                    "superseded_by": "decision.hosted_pairing",
                },
                "Tried local Wi-Fi HTTPS.",
            )
            _write_md(
                specs / "decisions" / "decision.hosted_pairing.md",
                {
                    "id": "decision.hosted_pairing",
                    "date": "2026-11-12",
                    "status": "decided",
                    "domain": "architecture",
                    "summary": "Pivot pairing to hosted WebSocket relay",
                    "affected_spec_ids": ["capability.session"],
                    "supersedes": ["decision.local_pairing"],
                    "change_id": "hosted-pairing",
                },
                "Conference Wi-Fi blocks local discovery.",
            )

            clean = validate(specs, strict=True)
            self.assertEqual(clean.errors, [], [f.format() for f in clean.errors])

            # Break reciprocal superseded_by + status + unknown spec ref + filename mismatch
            _write_md(
                specs / "decisions" / "decision.local_pairing.md",
                {
                    "id": "decision.wrong_name",
                    "date": "2026-11-08",
                    "status": "decided",
                    "summary": "Local pairing",
                    "affected_spec_ids": ["capability.does_not_exist"],
                },
                "Broken ADR.",
            )
            bad = validate(specs, strict=False)
            r38_errors = [f for f in bad.errors if f.rule == "38"]
            self.assertGreaterEqual(len(r38_errors), 3, [f.format() for f in bad.findings])

            # Under 9.2.1 (and 9.1.0) without --strict, Rule 38 emits warnings instead of errors
            _write_config(repo, "9.2.1")
            warn_only = validate(specs, strict=False)
            self.assertEqual([f for f in warn_only.errors if f.rule == "38"], [])
            self.assertGreaterEqual(len([f for f in warn_only.warnings if f.rule == "38"]), 3)

    def test_blast_and_impact_surface_linked_decisions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_config(repo, "9.2.1")
            specs = repo / "specs"
            _seed_cap(specs, "capability.session")
            _seed_cap(specs, "capability.billing")

            _write_md(
                specs / "decisions" / "decision.hosted_pairing.md",
                {
                    "id": "decision.hosted_pairing",
                    "date": "2026-11-12",
                    "status": "decided",
                    "domain": "architecture",
                    "summary": "Use hosted WebSocket pairing relay",
                    "affected_spec_ids": ["capability.session"],
                },
                "Decision details.",
            )

            kernel = load_kernel(specs)
            b = blast(kernel, "capability.session")
            assert b is not None
            self.assertTrue(b["empty"])  # ADRs are advisory; affects emptiness unchanged
            self.assertEqual([d["id"] for d in b["decisions"]], ["decision.hosted_pairing"])
            rendered = format_blast(b)
            self.assertIn("decisions:", rendered)
            self.assertIn("decision.hosted_pairing", rendered)

            imp = impact(kernel, "capability.session")
            assert imp is not None
            gov_decisions = imp["perspectives"]["governance"]["decisions"]
            self.assertEqual([d["id"] for d in gov_decisions], ["decision.hosted_pairing"])

            other_b = blast(kernel, "capability.billing")
            assert other_b is not None
            self.assertEqual(other_b["decisions"], [])

    def test_git_aware_opened_date_and_promote_stamps_promoted_at_and_decision_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_config(repo, "9.2.1")
            specs = repo / "specs"
            _seed_cap(specs, "capability.session")

            # Legacy undated packet committed with an explicit historical git author/committer date
            legacy_dir = specs / "changes" / "_archive" / "legacy_undated"
            _write_yaml(
                legacy_dir / "proposal.yaml",
                {
                    "id": "legacy_undated",
                    "kind": "evolve",
                    "status": "promoted",
                    "promise_ids": ["capability.session"],
                    "why": "Historical change without opened:",
                },
            )

            # Open change with decision.md still 'open' + decision_ids
            open_dir = specs / "changes" / "add_short_code"
            _write_yaml(
                open_dir / "proposal.yaml",
                {
                    "id": "add_short_code",
                    "kind": "evolve",
                    "status": "open",
                    "opened": "2026-12-10",
                    "promise_ids": ["capability.session"],
                    "why": "Add 6-digit pairing code",
                },
            )
            _write_yaml(
                open_dir / "delta.yaml",
                {
                    "change_id": "add_short_code",
                    "kind": "evolve",
                    "ADDED": [],
                    "MODIFIED": [{"id": "capability.session", "summary": "Support 6-digit pairing code"}],
                    "REMOVED": [],
                },
            )
            _write_yaml(
                open_dir / "success.yaml",
                {
                    "change_id": "add_short_code",
                    "kind": "evolve",
                    "sensors": [
                        {
                            "id": "sensor_short_code",
                            "promise": "capability.session",
                            "must": "6-digit pairing code resolves session",
                        }
                    ],
                },
            )
            _write_md(
                open_dir / "decision.md",
                {
                    "change_id": "add_short_code",
                    "status": "open",
                    "decision_ids": ["decision.hosted_pairing"],
                    "affected_spec_ids": ["capability.session"],
                },
                "# Use 6-digit single-use codes\n\nChosen over QR-only pairing.",
            )

            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "Tester"], cwd=repo, check=True)
            subprocess.run(["git", "add", "."], cwd=repo, check=True)
            git_env = {
                **os.environ,
                "GIT_AUTHOR_DATE": "2026-09-29T12:00:00Z",
                "GIT_COMMITTER_DATE": "2026-09-29T12:00:00Z",
            }
            subprocess.run(
                ["git", "commit", "-q", "-m", "initial"],
                cwd=repo,
                env=git_env,
                check=True,
            )

            kernel = load_kernel(specs)
            ledger = change_ledger(kernel)
            by_id = {r["change_id"]: r for r in ledger["rows"]}
            legacy_row = by_id["legacy_undated"]
            self.assertEqual(legacy_row["opened"], "2026-09-29")
            self.assertEqual(legacy_row["opened_source"], "git_inferred")

            open_row = by_id["add_short_code"]
            self.assertEqual(open_row["decision_summary"], "Use 6-digit single-use codes")
            self.assertEqual(open_row["decision_ids"], ["decision.hosted_pairing"])

            res = promote_change(kernel, "add_short_code", today="2026-12-16", repo=repo)
            self.assertTrue(res["ok"], res)
            self.assertTrue(
                any("decision.md status is 'open'" in w for w in res.get("warnings") or []),
                res,
            )
            self.assertIn("warnings:", format_promote(res))

            archived_prop = yaml.safe_load(
                (specs / "changes" / "_archive" / "add_short_code" / "proposal.yaml").read_text(encoding="utf-8")
            )
            self.assertEqual(archived_prop["status"], "promoted")
            self.assertEqual(str(archived_prop["promoted_at"])[:10], "2026-12-16")
            self.assertNotIn("promoted_commit", archived_prop)

            # Commit the archived promotion; read-time ledger resolves promoted_commit from git
            subprocess.run(["git", "add", "."], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "promote add_short_code"], cwd=repo, check=True)
            head_sha = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=repo, text=True
            ).strip()
            post_ledger = change_ledger(load_kernel(specs))
            promoted_row = {r["change_id"]: r for r in post_ledger["rows"]}["add_short_code"]
            self.assertEqual(promoted_row["promoted_commit"], head_sha)

            live_cap = yaml.safe_load(
                (specs / "capabilities" / "capability.session.yaml").read_text(encoding="utf-8")
            )
            top_cl = live_cap["changelog"][0]
            self.assertEqual(top_cl["author"], "add_short_code")
            self.assertEqual(top_cl["decision_ids"], ["decision.hosted_pairing"])

    def test_timeline_aggregates_packets_direct_changelogs_and_adrs_with_filters(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_config(repo, "9.2.1")
            specs = repo / "specs"

            # Live spec with BOTH a promoted packet author AND a direct live changelog edit
            _write_yaml(
                specs / "capabilities" / "capability.billing.yaml",
                {
                    "meta": _base_meta("capability.billing", "capability"),
                    "changelog": [
                        {
                            "date": "2026-12-12",
                            "author": "sprint_direct_fix",
                            "summary": "Add Founding 2-Year Pass direct adjustment",
                            "breaking": True,
                            "decision_ids": ["decision.founding_pass"],
                            "pr": "#9",
                        },
                        {
                            "date": "2026-12-10",
                            "author": "billing_packet",
                            "summary": "Initial Stripe checkout",
                            "breaking": False,
                        },
                    ],
                    "responsibilities": ["Initial Stripe checkout"],
                    "flows": ["Checkout"],
                    "business_value": {"user_outcome": "Subscribe", "objective": "Revenue"},
                    "constraints": {"legal": [], "security": [], "ux": [], "data_classification": "confidential"},
                },
            )
            _write_yaml(
                specs / "changes" / "_archive" / "billing_packet" / "proposal.yaml",
                {
                    "id": "billing_packet",
                    "kind": "evolve",
                    "status": "promoted",
                    "opened": "2026-12-08",
                    "promoted_at": "2026-12-10",
                    "promise_ids": ["capability.billing"],
                    "why": "Initial Stripe checkout",
                },
            )
            _write_md(
                specs / "decisions" / "decision.founding_pass.md",
                {
                    "id": "decision.founding_pass",
                    "date": "2026-12-11",
                    "status": "decided",
                    "domain": "product",
                    "summary": "Offer 2-year non-recurring Founding Pass",
                    "affected_spec_ids": ["capability.billing"],
                },
                "Rationale.",
            )

            kernel = load_kernel(specs)
            tl = build_timeline(kernel)
            ids = [e["id"] for e in tl["entries"]]
            # Promoted packet deduplicated against its generated changelog; direct edit & ADR included
            self.assertEqual(ids.count("billing_packet"), 1)
            self.assertIn("changelog:2026-12-12:sprint_direct_fix", ids)
            self.assertIn("decision.founding_pass", ids)
            self.assertEqual(ids[0], "changelog:2026-12-12:sprint_direct_fix")

            breaking = build_timeline(kernel, breaking_only=True)
            self.assertEqual([e["id"] for e in breaking["entries"]], ["changelog:2026-12-12:sprint_direct_fix"])

            by_dec = build_timeline(kernel, decision_id="decision.founding_pass")
            self.assertEqual(
                {e["id"] for e in by_dec["entries"]},
                {"changelog:2026-12-12:sprint_direct_fix", "decision.founding_pass"},
            )

            md_text = format_timeline(tl, fmt="md")
            self.assertIn("### 2026-12-12", md_text)
            self.assertIn("BREAKING", md_text)
            self.assertIn("decision.founding_pass", md_text)
            mmd_text = format_timeline(tl, fmt="mermaid")
            self.assertTrue(mmd_text.startswith("flowchart TD"))
            parsed_json = json.loads(format_timeline(tl, fmt="json"))
            self.assertEqual(parsed_json["count"], 3)

            # CLI verification for both `history --timeline` and `timeline`
            out_hist = StringIO()
            with patch("sys.stdout", out_hist):
                rc = cli_main(["history", "--timeline", "--spec-root", str(specs), "--format", "json"])
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(out_hist.getvalue())["count"], 3)

            out_tl = StringIO()
            with patch("sys.stdout", out_tl):
                rc2 = cli_main(["timeline", "--spec-root", str(specs), "--breaking-only", "--format", "md"])
            self.assertEqual(rc2, 0)
            self.assertIn("sprint_direct_fix", out_tl.getvalue())


if __name__ == "__main__":
    unittest.main()
