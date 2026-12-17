#!/usr/bin/env python3
"""Tests for Wave 3: non-open changes, decision/timeline viewer tabs, lifecycle/ER auto-diagrams, and --export static bundle."""

from __future__ import annotations

import json
import os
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
from kernel import load_kernel  # noqa: E402
from view import build_payload, export_site  # noqa: E402

ASSETS = ROOT / "viewer"


def _write_yaml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def _write_md(path: Path, fm: dict, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    front = yaml.safe_dump(fm, sort_keys=False).strip()
    path.write_text(f"---\n{front}\n---\n\n{body.strip()}\n", encoding="utf-8")


def _write_config(repo_dir: Path, schema_version: str = "v9.2.2") -> None:
    (repo_dir / "specplane.config.json").write_text(
        json.dumps({"version": 1, "schemaVersion": schema_version, "specRoot": "specs"}) + "\n",
        encoding="utf-8",
    )


class TestWave3ViewerV2(unittest.TestCase):
    def test_payload_includes_non_open_changes_decisions_and_timeline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            specs = repo / "specs"
            _write_config(repo)
            _write_yaml(
                specs / "capabilities" / "capability.share.yaml",
                {
                    "meta": {
                        "id": "capability.share",
                        "name": "External Sharing",
                        "level": "capability",
                        "version": "1.0.0",
                        "introduced_in": "1.0.0",
                        "status": "active",
                        "review_state": "unreviewed",
                        "purpose": "Share read-only tokens safely",
                        "last_updated": "2026-12-01",
                    },
                    "responsibilities": ["Issue revocable guest tokens"],
                    "changelog": [
                        {
                            "date": "2026-12-01",
                            "author": "init",
                            "summary": "Initial sharing promise",
                            "breaking": False,
                        }
                    ],
                },
            )
            _write_md(
                specs / "decisions" / "decision.adr_hosted_share.md",
                {
                    "id": "adr_hosted_share",
                    "title": "Use scoped share tokens",
                    "status": "accepted",
                    "date": "2026-12-10",
                    "domain": "security",
                    "summary": "Keep share links scoped and revocable.",
                    "affected_spec_ids": ["capability.share"],
                    "supersedes": [],
                    "superseded_by": [],
                },
                "Rationale body for hosted share.",
            )

            # Open change with decision.md
            open_dir = specs / "changes" / "share_revoke"
            _write_yaml(
                open_dir / "proposal.yaml",
                {
                    "id": "share_revoke",
                    "kind": "evolve",
                    "status": "draft",
                    "opened": "2026-12-12",
                    "promise_ids": ["capability.share"],
                    "why": "Allow instant token revocation.",
                },
            )
            _write_md(
                open_dir / "decision.md",
                {
                    "status": "decided",
                    "summary": "Revoke deletes hash immediately.",
                    "decision_ids": ["adr_hosted_share"],
                    "affected_spec_ids": ["capability.share"],
                },
                "Revocation detail.",
            )

            # Non-open deferred change inside specs/changes/
            def_dir = specs / "changes" / "guest_comments"
            _write_yaml(
                def_dir / "proposal.yaml",
                {
                    "id": "guest_comments",
                    "kind": "learn",
                    "status": "deferred",
                    "opened": "2026-12-08",
                    "closed_at": "2026-12-09",
                    "promise_ids": ["capability.share"],
                    "why": "Defer guest comments until v2.",
                    "deferred": {
                        "reason": "Out of scope for v1",
                        "owner": "pm",
                        "trigger": "v2 kickoff",
                    },
                },
            )

            payload = build_payload(load_kernel(specs))
            changes = {c["id"]: c for c in payload["changes"]}
            self.assertIn("share_revoke", changes)
            self.assertIn("guest_comments", changes)
            self.assertEqual(changes["share_revoke"]["state"], "in-flight")
            self.assertEqual(changes["guest_comments"]["state"], "deferred")
            self.assertEqual(changes["guest_comments"]["folder"], "specs/changes/guest_comments/")
            self.assertEqual(changes["guest_comments"]["deferred"]["owner"], "pm")

            self.assertTrue(changes["share_revoke"]["decision"]["exists"])
            self.assertEqual(changes["share_revoke"]["decision"]["status"], "decided")
            self.assertEqual(
                changes["share_revoke"]["decision"]["summary"],
                "Revoke deletes hash immediately.",
            )
            self.assertEqual(
                changes["share_revoke"]["decision"]["decision_ids"],
                ["adr_hosted_share"],
            )

            decisions = {d["id"]: d for d in payload["decisions"]}
            self.assertIn("adr_hosted_share", decisions)
            self.assertEqual(decisions["adr_hosted_share"]["summary"], "Keep share links scoped and revocable.")
            self.assertEqual(decisions["adr_hosted_share"]["body"], "Rationale body for hosted share.")

            tl_ids = {e["id"] for e in payload["timeline"]["entries"]}
            self.assertIn("share_revoke", tl_ids)
            self.assertIn("guest_comments", tl_ids)

    def test_auto_projected_lifecycle_flow_and_er_diagram(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            specs = repo / "specs"
            _write_config(repo)
            _write_yaml(
                specs / "capabilities" / "capability.upload_lifecycle.yaml",
                {
                    "meta": {
                        "id": "capability.upload_lifecycle",
                        "name": "Upload Lifecycle",
                        "level": "capability",
                        "version": "1.0.0",
                        "introduced_in": "1.0.0",
                        "status": "active",
                        "review_state": "unreviewed",
                        "purpose": "Track media upload memory and cleanup",
                        "last_updated": "2026-12-01",
                    },
                    "responsibilities": ["Upload and shred temporary photos"],
                    "flows": [
                        {
                            "id": "media_lifecycle",
                            "goal": "Create, scan, and shred uploaded media",
                            "lifecycle": {
                                "malloc": "Create UploadJob and GCS signed slot",
                                "use": "Worker reads media and writes Finding",
                                "free": "Shred object in finally block",
                            },
                            "information": {
                                "inputs": ["jpeg", "household_id"],
                                "outputs": ["observation_id"],
                            },
                        }
                    ],
                    "entities": [
                        {
                            "id": "UploadJob",
                            "fields": [
                                {"name": "id", "type": "uuid"},
                                {"name": "household_id", "type": "uuid"},
                            ],
                            "relationships": [
                                {"target": "Household", "label": "belongs_to"},
                            ],
                            "disposal": {"delete_cascade": ["Finding"]},
                        },
                        {
                            "id": "Household",
                            "fields": ["id", "name"],
                        },
                    ],
                    "changelog": [
                        {
                            "date": "2026-12-01",
                            "author": "init",
                            "summary": "Initial",
                            "breaking": False,
                        }
                    ],
                },
            )
            payload = build_payload(load_kernel(specs))
            rec = payload["records"]["capability.upload_lifecycle"]
            self.assertIn("diagrams", rec["projections"])
            diags = rec["diagrams"]
            flow_diag = next(d for d in diags if d["source"] == "flows")
            self.assertIn("flowchart LR", flow_diag["mermaid"])
            self.assertIn("malloc: Create UploadJob", flow_diag["mermaid"])
            self.assertIn("free: Shred object", flow_diag["mermaid"])

            er_diag = next(d for d in diags if d["type"] == "erDiagram")
            self.assertTrue(er_diag["auto_projected"])
            self.assertEqual(er_diag["diagram_role"], "data_persistence")
            self.assertIn("erDiagram", er_diag["mermaid"])
            self.assertIn("UploadJob {", er_diag["mermaid"])
            self.assertIn("uuid household_id", er_diag["mermaid"])
            self.assertNotIn("||--o{", er_diag["mermaid"])
            rel_diag = next(
                d for d in diags if d["source"] == "entities" and d["type"] == "flowchart"
            )
            self.assertIn("flowchart LR", rel_diag["mermaid"])
            self.assertIn("belongs_to (cardinality unknown)", rel_diag["mermaid"])
            self.assertIn("cascade_delete", rel_diag["mermaid"])

    def test_static_export_and_ui_deep_link_embed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            specs = repo / "specs"
            _write_config(repo)
            _write_yaml(
                specs / "capabilities" / "capability.demo.yaml",
                {
                    "meta": {
                        "id": "capability.demo",
                        "name": "Demo",
                        "level": "capability",
                        "version": "1.0.0",
                        "introduced_in": "1.0.0",
                        "status": "active",
                        "review_state": "unreviewed",
                        "purpose": "Demo promise",
                        "last_updated": "2026-12-01",
                    },
                    "responsibilities": ["Demo responsibility"],
                    "changelog": [
                        {
                            "date": "2026-12-01",
                            "author": "init",
                            "summary": "Init",
                            "breaking": False,
                        }
                    ],
                },
            )
            export_dir = repo / "docs-export"
            out = StringIO()
            with patch("sys.stdout", out):
                code = cli_main(
                    [
                        "view",
                        "--spec-root",
                        str(specs),
                        "--config-dir",
                        str(repo),
                        "--export",
                        str(export_dir),
                    ]
                )
            self.assertEqual(code, 0)
            self.assertIn("index.html", out.getvalue())

            for required in (
                export_dir / "index.html",
                export_dir / "app.js",
                export_dir / "app.css",
                export_dir / "payload.js",
                export_dir / "data.json",
                export_dir / "vendor" / "mermaid.min.js",
            ):
                self.assertTrue(required.is_file(), f"missing exported file: {required}")

            data_json = json.loads((export_dir / "data.json").read_text(encoding="utf-8"))
            self.assertIn("capability.demo", data_json["records"])
            self.assertIn("decisions", data_json)
            self.assertIn("timeline", data_json)
            self.assertFalse(data_json["context"]["watch"])

            # Verify direct export_site helper too
            idx = export_site(specs, repo / "docs-export-2")
            self.assertTrue(idx.is_file())

            js = (ASSETS / "app.js").read_text(encoding="utf-8")
            css = (ASSETS / "app.css").read_text(encoding="utf-8")
            self.assertIn('["timeline", "Timeline"]', js)
            self.assertIn('["decisions", "Decisions"]', js)
            self.assertIn("timelineIndex", js)
            self.assertIn("decisionsIndex", js)
            self.assertIn("decisionMetaBlock", js)
            self.assertIn("applyInitialSearchRoute", js)
            self.assertIn('sp.get("focus")', js)
            self.assertIn('sp.get("tab")', js)
            self.assertIn('sp.get("embed") === "1"', js)
            self.assertIn(".embed-mode .top", css)


if __name__ == "__main__":
    unittest.main()
