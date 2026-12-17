"""Wave 4B tests: historical integrity (SP-10..SP-13)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

TOOLS_DIR = Path(__file__).resolve().parents[1]
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from specplane.kernel import change_ledger, load_kernel
from specplane.validate import validate


def _write_yaml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def _write_md(path: Path, fm: dict, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"---\n{yaml.safe_dump(fm, sort_keys=False).strip()}\n---\n\n{body.strip()}\n",
        encoding="utf-8",
    )


def _init_v922_specs(specs: Path) -> None:
    (specs / "capabilities").mkdir(parents=True, exist_ok=True)
    (specs / "decisions").mkdir(parents=True, exist_ok=True)
    (specs.parent / "specplane.config.json").write_text(
        json.dumps({"schema_version": "9.2.2"}) + "\n",
        encoding="utf-8",
    )
    _write_yaml(
        specs / "capabilities" / "capability.billing.yaml",
        {
            "meta": {
                "id": "capability.billing",
                "name": "Billing",
                "level": "capability",
                "version": "1.0.0",
                "introduced_in": "1.0.0",
                "status": "active",
                "review_state": "unreviewed",
                "purpose": "Billing flows",
                "last_updated": "2026-12-01",
                "owner": "platform",
            },
            "responsibilities": ["Charge subscriptions cleanly"],
            "flows": ["Checkout"],
            "business_value": {"user_outcome": "Subscribe", "objective": "Revenue"},
            "constraints": {
                "legal": [],
                "security": [],
                "ux": [],
                "data_classification": "confidential",
            },
            "changelog": [
                {
                    "date": "2026-12-01",
                    "author": "init",
                    "summary": "Initial capability",
                    "breaking": False,
                }
            ],
        },
    )


class TestWave4bHistoricalIntegrity(unittest.TestCase):
    def test_sp10_supersession_cycles_and_lifecycle_consistency(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            specs = Path(tmp) / "specs"
            _init_v922_specs(specs)

            # 3-node supersession cycle: A -> B -> C -> A (all marked superseded with reciprocal links)
            _write_md(
                specs / "decisions" / "decision.alpha.md",
                {
                    "id": "decision.alpha",
                    "date": "2026-12-01",
                    "status": "superseded",
                    "summary": "Alpha option",
                    "affected_spec_ids": ["capability.billing"],
                    "supersedes": ["decision.beta"],
                    "superseded_by": ["decision.gamma"],
                },
                "Alpha.",
            )
            _write_md(
                specs / "decisions" / "decision.beta.md",
                {
                    "id": "decision.beta",
                    "date": "2026-12-02",
                    "status": "superseded",
                    "summary": "Beta option",
                    "affected_spec_ids": ["capability.billing"],
                    "supersedes": ["decision.gamma"],
                    "superseded_by": ["decision.alpha"],
                },
                "Beta.",
            )
            _write_md(
                specs / "decisions" / "decision.gamma.md",
                {
                    "id": "decision.gamma",
                    "date": "2026-12-03",
                    "status": "superseded",
                    "summary": "Gamma option",
                    "affected_spec_ids": ["capability.billing"],
                    "supersedes": ["decision.alpha"],
                    "superseded_by": ["decision.beta"],
                },
                "Gamma.",
            )

            report = validate(specs, strict=True)
            msgs = [f.message for f in report.findings if f.severity == "error"]
            self.assertTrue(
                any("decision supersession cycle detected:" in m for m in msgs),
                msgs,
            )

        with tempfile.TemporaryDirectory() as tmp2:
            specs2 = Path(tmp2) / "specs"
            _init_v922_specs(specs2)

            # Proposed decision cannot invalidate an effective decision
            _write_md(
                specs2 / "decisions" / "decision.old_choice.md",
                {
                    "id": "decision.old_choice",
                    "date": "2026-12-01",
                    "status": "superseded",
                    "summary": "Old choice",
                    "affected_spec_ids": ["capability.billing"],
                    "superseded_by": ["decision.draft_choice"],
                },
                "Old.",
            )
            _write_md(
                specs2 / "decisions" / "decision.draft_choice.md",
                {
                    "id": "decision.draft_choice",
                    "date": "2026-12-05",
                    "status": "proposed",
                    "summary": "Draft replacement not yet accepted",
                    "affected_spec_ids": ["capability.billing"],
                    "supersedes": ["decision.old_choice"],
                },
                "Draft.",
            )
            report2 = validate(specs2, strict=True)
            msgs2 = [f.message for f in report2.findings if f.severity == "error"]
            self.assertTrue(
                any("status 'proposed' cannot supersede" in m for m in msgs2),
                msgs2,
            )

    def test_sp11_git_opened_precedes_changelog_date(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            specs = repo / "specs"
            _init_v922_specs(specs)

            # Add changelog entry claiming change shipped 2026-12-10
            cap_path = specs / "capabilities" / "capability.billing.yaml"
            cap_doc = yaml.safe_load(cap_path.read_text(encoding="utf-8"))
            cap_doc["changelog"].insert(
                0,
                {
                    "date": "2026-12-10",
                    "author": "early_packet",
                    "summary": "Promoted change on Dec 10",
                    "breaking": False,
                },
            )
            _write_yaml(cap_path, cap_doc)

            # Undated archived change whose proposal.yaml was committed in git on 2026-12-01
            _write_yaml(
                specs / "changes" / "_archive" / "early_packet" / "proposal.yaml",
                {
                    "id": "early_packet",
                    "kind": "evolve",
                    "status": "promoted",
                    "promoted_at": "2026-12-10",
                    "promise_ids": ["capability.billing"],
                    "why": "Opened Dec 1, promoted Dec 10",
                },
            )

            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "Tester"], cwd=repo, check=True)
            subprocess.run(["git", "add", "."], cwd=repo, check=True)
            git_env = {
                **os.environ,
                "GIT_AUTHOR_DATE": "2026-12-01T12:00:00Z",
                "GIT_COMMITTER_DATE": "2026-12-01T12:00:00Z",
            }
            subprocess.run(["git", "commit", "-q", "-m", "open dec 1"], cwd=repo, env=git_env, check=True)

            ledger = change_ledger(load_kernel(specs))
            row = {r["change_id"]: r for r in ledger["rows"]}["early_packet"]
            self.assertEqual(row["opened"], "2026-12-01")
            self.assertEqual(row["opened_source"], "git_inferred")

    def test_sp12_historical_spec_refs_in_decisions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            specs = Path(tmp) / "specs"
            _init_v922_specs(specs)

            # Archived change records a spec ID that is no longer in live specs/
            _write_yaml(
                specs / "changes" / "_archive" / "retire_legacy_checkout" / "proposal.yaml",
                {
                    "id": "retire_legacy_checkout",
                    "kind": "evolve",
                    "status": "promoted",
                    "opened": "2026-11-01",
                    "promise_ids": ["capability.legacy_checkout"],
                    "why": "Replaced legacy checkout",
                },
            )
            _write_yaml(
                specs / "changes" / "_archive" / "retire_legacy_checkout" / "delta.yaml",
                {
                    "change_id": "retire_legacy_checkout",
                    "kind": "evolve",
                    "ADDED": [],
                    "MODIFIED": [],
                    "REMOVED": [{"id": "capability.legacy_checkout", "summary": "Retired"}],
                },
            )

            _write_md(
                specs / "decisions" / "decision.retire_checkout.md",
                {
                    "id": "decision.retire_checkout",
                    "date": "2026-11-01",
                    "status": "decided",
                    "summary": "Retire legacy checkout in favor of billing capability",
                    "affected_spec_ids": ["capability.legacy_checkout", "capability.billing"],
                },
                "Historical decision still references legacy_checkout.",
            )
            clean = validate(specs, strict=True)
            self.assertEqual([f for f in clean.findings if f.severity == "error"], [])

            # Unknown ID never seen in live or archived history still fails
            _write_md(
                specs / "decisions" / "decision.typo.md",
                {
                    "id": "decision.typo",
                    "date": "2026-11-02",
                    "status": "decided",
                    "summary": "Typo ref check",
                    "affected_spec_ids": ["capability.never_existed"],
                },
                "Should fail.",
            )
            bad = validate(specs, strict=True)
            msgs = [f.message for f in bad.findings if f.severity == "error"]
            self.assertTrue(any("capability.never_existed" in m for m in msgs), msgs)

    def test_sp13_calendar_date_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            specs = Path(tmp) / "specs"
            _init_v922_specs(specs)

            for bad_date in ("2026-99-99", "2026-02-29"):
                _write_md(
                    specs / "decisions" / "decision.bad_date.md",
                    {
                        "id": "decision.bad_date",
                        "date": bad_date,
                        "status": "decided",
                        "summary": "Invalid calendar date check",
                        "affected_spec_ids": ["capability.billing"],
                    },
                    "Bad date.",
                )
                report = validate(specs, strict=True)
                msgs = [f.message for f in report.findings if f.severity == "error"]
                self.assertTrue(
                    any("valid calendar date YYYY-MM-DD" in m for m in msgs),
                    (bad_date, msgs),
                )


if __name__ == "__main__":
    unittest.main()
