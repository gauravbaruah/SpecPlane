"""Wave 4C tests: projection and export integrity (SP-05..SP-09)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import yaml

TOOLS_DIR = Path(__file__).resolve().parents[1]
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from specplane.cli import main as cli_main
from specplane.kernel import change_ledger, load_kernel
from specplane.view import build_payload, export_site


def _write_yaml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def _write_md(path: Path, fm: dict, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"---\n{yaml.safe_dump(fm, sort_keys=False).strip()}\n---\n\n{body.strip()}\n",
        encoding="utf-8",
    )


def _cap(
    spec_id: str,
    *,
    realized_by: list[str] | None = None,
    entities: list[dict] | None = None,
    flows: list | None = None,
    uses_entities: list[str] | None = None,
) -> dict:
    doc: dict = {
        "meta": {
            "id": spec_id,
            "name": spec_id,
            "level": "capability",
            "version": "1.0.0",
            "introduced_in": "1.0.0",
            "status": "active",
            "review_state": "unreviewed",
            "purpose": f"Purpose for {spec_id}",
            "last_updated": "2026-12-01",
        },
        "responsibilities": [f"Deliver {spec_id}"],
        "flows": flows if flows is not None else ["Primary flow"],
        "business_value": {"user_outcome": "Outcome", "objective": "Objective"},
        "constraints": {
            "legal": [],
            "security": [],
            "ux": [],
            "data_classification": "internal",
        },
        "changelog": [
            {
                "date": "2026-12-01",
                "author": "init",
                "summary": "Initial",
                "breaking": False,
            }
        ],
    }
    if realized_by:
        doc["realized_by"] = {"components": realized_by}
    if entities is not None:
        doc["entities"] = entities
    if uses_entities is not None:
        doc["uses_entities"] = uses_entities
    return doc


def _init_repo(repo: Path) -> Path:
    specs = repo / "specs"
    (specs / "capabilities").mkdir(parents=True, exist_ok=True)
    (specs / "components").mkdir(parents=True, exist_ok=True)
    (specs / "decisions").mkdir(parents=True, exist_ok=True)
    (repo / "specplane.config.json").write_text(
        json.dumps({"schema_version": "9.2.2"}) + "\n",
        encoding="utf-8",
    )
    return specs


class TestWave4cProjectionExportIntegrity(unittest.TestCase):
    def test_sp05_truthful_cardinality_and_neutral_relationships(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            specs = _init_repo(Path(tmp))
            _write_yaml(
                specs / "capabilities" / "capability.billing.yaml",
                _cap(
                    "capability.billing",
                    entities=[
                        {
                            "id": "Account",
                            "fields": [{"name": "id", "type": "uuid"}],
                            "relationships": [
                                {"target": "Invoice", "label": "issues", "cardinality": "1:N"},
                                {"target": "Profile", "label": "linked_to"},
                            ],
                            "disposal": {"delete_cascade": ["SessionToken"]},
                        },
                        {"id": "Invoice", "fields": [{"name": "id", "type": "uuid"}]},
                        {"id": "Profile", "fields": [{"name": "id", "type": "uuid"}]},
                    ],
                    uses_entities=["Tenant"],
                ),
            )
            payload = build_payload(load_kernel(specs))
            diags = payload["records"]["capability.billing"]["diagrams"]
            er_diag = next(d for d in diags if d["type"] == "erDiagram")
            self.assertIn('Account ||--o{ Invoice : "issues"', er_diag["mermaid"])
            self.assertNotIn("Profile", er_diag["mermaid"].split('Account ||--o{ Invoice')[1] if "Profile" in er_diag["mermaid"] else "")
            self.assertNotIn("SessionToken", er_diag["mermaid"])
            self.assertNotIn("Tenant", er_diag["mermaid"])

            rel_diag = next(d for d in diags if d["source"] == "entities" and d["type"] == "flowchart")
            self.assertEqual(rel_diag["diagram_role"], "data_persistence")
            self.assertIn('Account -.->|"linked_to (cardinality unknown)"| Profile', rel_diag["mermaid"])
            self.assertIn('Account ==>|"cascade_delete"| SessionToken', rel_diag["mermaid"])
            self.assertIn('Account -.->|"uses"| Tenant', rel_diag["mermaid"])

    def test_sp06_collision_safe_diagram_node_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            specs = _init_repo(Path(tmp))
            _write_yaml(
                specs / "capabilities" / "capability.accounts.yaml",
                _cap(
                    "capability.accounts",
                    entities=[
                        {
                            "id": "billing.account",
                            "fields": [{"name": "id", "type": "uuid"}],
                            "relationships": [
                                {"target": "billing-account", "label": "mirrors"},
                                {"target": "billing_account", "label": "supersedes"},
                            ],
                        },
                        {"id": "billing-account", "fields": [{"name": "id", "type": "uuid"}]},
                        {"id": "billing_account", "fields": [{"name": "id", "type": "uuid"}]},
                    ],
                ),
            )
            payload = build_payload(load_kernel(specs))
            diags = payload["records"]["capability.accounts"]["diagrams"]
            er_diag = next(d for d in diags if d["type"] == "erDiagram")
            # Three distinct entity blocks must exist (not collapsed into one node)
            self.assertEqual(er_diag["mermaid"].count("{"), 3, er_diag["mermaid"])

            rel_diag = next(d for d in diags if d["source"] == "entities" and d["type"] == "flowchart")
            self.assertIn('["billing.account"]', rel_diag["mermaid"])
            self.assertIn('["billing-account"]', rel_diag["mermaid"])
            self.assertIn('["billing_account"]', rel_diag["mermaid"])
            declared_ids = re.findall(r'^\s+([A-Za-z0-9_]+)\["billing', rel_diag["mermaid"], re.MULTILINE)
            self.assertEqual(len(set(declared_ids)), 3, rel_diag["mermaid"])

    def test_sp07_complete_flow_lifecycle_and_non_sequential_info(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            specs = _init_repo(Path(tmp))
            _write_yaml(
                specs / "capabilities" / "capability.ingest.yaml",
                _cap(
                    "capability.ingest",
                    flows=[
                        {
                            "id": "upload_and_scan",
                            "goal": "Capture, scan, and persist findings",
                            "stages": ["Request slot", "Direct upload", "Persist finding"],
                            "lifecycle": {
                                "malloc": "Create pending upload row",
                                "use": "Scan media blob",
                                "free": "Shred raw media",
                            },
                            "information": {
                                "inputs": "signed_url, mime_type",
                                "outputs": "finding_id",
                            },
                            "outcomes": {"success": "Indexed finding"},
                        },
                        {
                            "id": "info_only_flow",
                            "information": ["first_payload", "second_payload", "third_payload"],
                        },
                    ],
                ),
            )
            payload = build_payload(load_kernel(specs))
            flow_diags = [
                d for d in payload["records"]["capability.ingest"]["diagrams"] if d["source"] == "flows"
            ]
            combined = next(d for d in flow_diags if "upload_and_scan" in d["title"])
            self.assertIn("Request slot", combined["mermaid"])
            self.assertIn("subgraph Lifecycle", combined["mermaid"])
            self.assertIn("malloc: Create pending upload row", combined["mermaid"])
            self.assertIn("subgraph Information", combined["mermaid"])
            self.assertIn("inputs: signed_url, mime_type", combined["mermaid"])
            self.assertIn("outputs: finding_id", combined["mermaid"])
            self.assertIn("-.->", combined["mermaid"])

            info_only = next(d for d in flow_diags if "info_only_flow" in d["title"])
            self.assertIn("subgraph Information", info_only["mermaid"])
            # Information items must NOT be chained sequentially with -->
            self.assertNotIn("first_payload", info_only["mermaid"].split("-->")[0] if "-->" in info_only["mermaid"] else "")
            self.assertEqual(info_only["mermaid"].count("-->"), 0, info_only["mermaid"])
            self.assertGreaterEqual(info_only["mermaid"].count("-.->"), 3, info_only["mermaid"])

    def test_sp08_scoped_export_filters_payload_and_writes_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            specs = _init_repo(repo)
            _write_yaml(
                specs / "capabilities" / "capability.alpha.yaml",
                _cap("capability.alpha", realized_by=["component.alpha_svc"]),
            )
            _write_yaml(
                specs / "components" / "api" / "component.alpha_svc.yaml",
                {
                    "meta": {
                        "id": "component.alpha_svc",
                        "name": "Alpha Svc",
                        "level": "component",
                        "type": "service",
                        "domain": "backend",
                        "version": "1.0.0",
                        "introduced_in": "1.0.0",
                        "status": "active",
                        "review_state": "unreviewed",
                        "purpose": "Realizes alpha",
                        "last_updated": "2026-12-01",
                    },
                    "responsibilities": ["Alpha worker"],
                    "implements": ["capability.alpha"],
                    "changelog": [
                        {"date": "2026-12-01", "author": "init", "summary": "Init", "breaking": False}
                    ],
                },
            )
            _write_yaml(
                specs / "capabilities" / "capability.secret_beta.yaml",
                _cap("capability.secret_beta"),
            )
            _write_md(
                specs / "decisions" / "decision.alpha_choice.md",
                {
                    "id": "decision.alpha_choice",
                    "date": "2026-12-02",
                    "status": "decided",
                    "summary": "Alpha architecture choice",
                    "affected_spec_ids": ["capability.alpha"],
                },
                "SENSITIVE_ALPHA_RATIONALE",
            )
            _write_md(
                specs / "decisions" / "decision.beta_secret.md",
                {
                    "id": "decision.beta_secret",
                    "date": "2026-12-03",
                    "status": "decided",
                    "summary": "Unrelated confidential decision",
                    "affected_spec_ids": ["capability.secret_beta"],
                },
                "TOP_SECRET_BETA_RATIONALE",
            )
            _write_yaml(
                specs / "changes" / "_archive" / "beta_change" / "proposal.yaml",
                {
                    "id": "beta_change",
                    "kind": "evolve",
                    "status": "promoted",
                    "opened": "2026-12-03",
                    "promise_ids": ["capability.secret_beta"],
                    "why": "Confidential beta work",
                },
            )

            scoped_dir = repo / "scoped-out"
            out = StringIO()
            with patch("sys.stdout", out):
                rc = cli_main(
                    [
                        "view",
                        "--spec-root",
                        str(specs),
                        "--config-dir",
                        str(repo),
                        "--export",
                        str(scoped_dir),
                        "--focus",
                        "capability.alpha",
                        "--exclude-adr-bodies",
                    ]
                )
            self.assertEqual(rc, 0)
            data = json.loads((scoped_dir / "data.json").read_text(encoding="utf-8"))
            payload_js = (scoped_dir / "payload.js").read_text(encoding="utf-8")
            manifest = json.loads((scoped_dir / "export_manifest.json").read_text(encoding="utf-8"))

            self.assertEqual(set(data["records"].keys()), {"capability.alpha", "component.alpha_svc"})
            self.assertNotIn("capability.secret_beta", data["records"])
            self.assertNotIn("capability.secret_beta", payload_js)
            self.assertNotIn("TOP_SECRET_BETA_RATIONALE", payload_js)
            self.assertNotIn("SENSITIVE_ALPHA_RATIONALE", payload_js)
            self.assertEqual([d["id"] for d in data["decisions"]], ["decision.alpha_choice"])
            self.assertEqual(data["decisions"][0]["body"], "")
            self.assertTrue(data["decisions"][0]["body_omitted"])
            self.assertEqual(data["changes"], [])
            self.assertEqual(manifest["scope"], "scoped")
            self.assertTrue(manifest["exclude_adr_bodies"])
            self.assertEqual(manifest["focus_ids"], ["capability.alpha"])

            full_dir = repo / "full-out"
            export_site(specs, full_dir)
            full_manifest = json.loads((full_dir / "export_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(full_manifest["scope"], "full")
            self.assertIn("Full export", full_manifest["disclosure_warning"])

    def test_sp09_viewer_changes_match_canonical_change_ledger(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            specs = _init_repo(repo)
            _write_yaml(specs / "capabilities" / "capability.demo.yaml", _cap("capability.demo"))
            _write_yaml(
                specs / "changes" / "_archive" / "undated_hist" / "proposal.yaml",
                {
                    "id": "undated_hist",
                    "kind": "evolve",
                    "status": "promoted",
                    "promoted_at": "2026-12-08",
                    "promise_ids": ["capability.demo"],
                    "why": "Historical undated packet",
                },
            )
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "Tester"], cwd=repo, check=True)
            subprocess.run(["git", "add", "."], cwd=repo, check=True)
            git_env = {
                **os.environ,
                "GIT_AUTHOR_DATE": "2026-11-15T12:00:00Z",
                "GIT_COMMITTER_DATE": "2026-11-15T12:00:00Z",
            }
            subprocess.run(["git", "commit", "-q", "-m", "initial"], cwd=repo, env=git_env, check=True)

            kernel = load_kernel(specs)
            ledger_row = {r["change_id"]: r for r in change_ledger(kernel)["rows"]}["undated_hist"]
            viewer_row = {c["id"]: c for c in build_payload(kernel)["changes"]}["undated_hist"]
            self.assertEqual(viewer_row["opened"], ledger_row["opened"])
            self.assertEqual(viewer_row["opened_source"], ledger_row["opened_source"])
            self.assertEqual(viewer_row["opened"], "2026-11-15")
            self.assertEqual(viewer_row["opened_source"], "git_inferred")
            self.assertEqual(viewer_row["promoted_at"], ledger_row["promoted_at"])
            self.assertEqual(viewer_row["promoted_commit"], ledger_row["promoted_commit"])


if __name__ == "__main__":
    unittest.main()
