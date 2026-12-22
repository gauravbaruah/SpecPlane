"""Tests for Slice 1: ChangeProjection, PR summary, Moment #1 prompts, viewer hint & Intent-Diff."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cli  # noqa: E402
import kernel as K  # noqa: E402
import mcp_stdio  # noqa: E402
import view  # noqa: E402


def _write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _build_fixture(tmp: Path) -> tuple[Path, Path]:
    spec_root = tmp / "specs"
    _write(
        spec_root / "foundations" / "foundation.security.yaml",
        """schemaVersion: 9.2.2
meta:
  id: foundation.security
  level: foundation
  version: 1.0.0
  status: active
purpose: Security baseline
invariants:
  - id: inv.no_secret_leak
    rule: Never leak API keys or raw tokens in logs or responses
used_by:
  components:
    - component.billing_svc
""",
    )
    _write(
        spec_root / "capabilities" / "capability.billing.yaml",
        """schemaVersion: 9.2.2
meta:
  id: capability.billing
  level: capability
  version: 1.0.0
  status: planned
purpose: Manage customer invoices and billing plans
realized_by:
  components:
    - component.billing_svc
uses:
  - foundation.security
entities:
  - id: Invoice
    states: [draft, issued]
    disposal:
      delete_cascade: [InvoiceLine]
""",
    )
    _write(
        spec_root / "capabilities" / "capability.reporting.yaml",
        """schemaVersion: 9.2.2
meta:
  id: capability.reporting
  level: capability
  version: 1.0.0
  status: active
purpose: Export billing reports
uses_entities:
  - Invoice
""",
    )
    _write(
        spec_root / "components" / "component.billing_svc.yaml",
        """schemaVersion: 9.2.2
meta:
  id: component.billing_svc
  level: component
  version: 1.0.0
  status: active
purpose: Execute billing workflows
implements:
  - capability.billing
uses:
  - foundation.security
implementation:
  realization:
    paths:
      - src/billing.py
""",
    )
    _write(
        spec_root / "capabilities" / "capability.legacy_sync.yaml",
        """schemaVersion: 9.2.2
meta:
  id: capability.legacy_sync
  level: capability
  version: 1.0.0
  status: active
purpose: Old sync job
""",
    )
    _write(
        spec_root / "decisions" / "decision.adr_secret_guard.md",
        """---
id: decision.adr_secret_guard
date: 2026-12-01
status: decided
summary: Enforce secret redaction across billing logs
affected_spec_ids:
  - capability.billing
---
SUPER_SECRET_ADR_BODY_SENTINEL_12345
""",
    )
    return tmp, spec_root


class TestSlice1ChangeProjection(unittest.TestCase):
    def test_change_projection_subgraph_and_hybrid_diffs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo, spec_root = _build_fixture(Path(td))
            ch_dir = spec_root / "changes" / "evolve_billing"
            _write(
                ch_dir / "proposal.yaml",
                """id: evolve_billing
kind: evolve
status: open
opened: "2026-12-22"
promise_ids:
  - capability.billing
  - capability.legacy_sync
why: Graduate billing to active and add webhooks
""",
            )
            _write(
                ch_dir / "delta.yaml",
                """change_id: evolve_billing
kind: evolve
ADDED:
  - id: capability.billing_webhooks
    summary: Emit billing webhook events
MODIFIED:
  - id: capability.billing
    summary: Graduate billing and declare external_systems contract
    patch:
      set_status: active
  - id: capability.legacy_sync
    op: retire
    summary: Retire old sync job
REMOVED: []
""",
            )
            _write(
                ch_dir / "success.yaml",
                """change_id: evolve_billing
kind: evolve
criteria:
  - id: criterion.no_secret
    promise: capability.billing
    outcome: Logs remain redacted
sensors:
  - id: sensor_no_secret
    criteria: [criterion.no_secret]
    promise: capability.billing
    must_not: "logs expose raw tokens"
    method: automated
    expected: "pass"
""",
            )
            _write(
                ch_dir / "decision.md",
                """---
status: decided
summary: Use webhook outbox pattern
decision_ids: [D-001]
---
DECISION_BODY_PREVIEW_SENTINEL_999
""",
            )

            kernel = K.load_kernel(spec_root)
            orig_status = kernel.by_id["capability.billing"].data["meta"]["status"]
            proj = K.build_change_projection(kernel, "evolve_billing", config_dir=repo)
            self.assertIsNotNone(proj)
            assert proj is not None

            # Must not mutate live doc in memory
            self.assertEqual(
                kernel.by_id["capability.billing"].data["meta"]["status"], orig_status
            )

            nodes_by_id = {n["id"]: n for n in proj["subgraph"]["nodes"]}
            self.assertEqual(nodes_by_id["capability.billing_webhooks"]["role"], "added")
            self.assertEqual(nodes_by_id["capability.billing"]["role"], "modified")
            self.assertEqual(nodes_by_id["capability.legacy_sync"]["role"], "retired")
            self.assertEqual(nodes_by_id["component.billing_svc"]["role"], "context")
            self.assertEqual(nodes_by_id["foundation.security"]["role"], "context")
            self.assertTrue(nodes_by_id["foundation.security"]["terminal"])

            billing_diff = next(d for d in proj["diffs"] if d["id"] == "capability.billing")
            self.assertEqual(billing_diff["mode"], "patch+prose")
            self.assertEqual(billing_diff["field_diffs"][0]["path"], "meta.status")
            self.assertEqual(billing_diff["field_diffs"][0]["before"], "planned")
            self.assertEqual(billing_diff["field_diffs"][0]["after"], "active")
            self.assertTrue(
                any("external_systems" in w for w in billing_diff["drift_warnings"]),
                f"expected drift warning, got {billing_diff['drift_warnings']}",
            )
            self.assertEqual(proj["evidence"]["must_not_count"], 1)
            self.assertEqual(proj["review_prompt"]["tier"], "warning")
            self.assertIn("new_capability", proj["review_prompt"]["triggers"])
            self.assertIn("foundation_invariants", proj["review_prompt"]["triggers"])
            self.assertIn("entity_seams", proj["review_prompt"]["triggers"])
            # Settled decision.md (status: decided) no longer triggers decision_checkpoint
            self.assertNotIn("decision_checkpoint", proj["review_prompt"]["triggers"])

    def test_pr_summary_cli_markdown_and_json(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo, spec_root = _build_fixture(Path(td))
            ch_dir = spec_root / "changes" / "evolve_billing"
            _write(
                ch_dir / "proposal.yaml",
                """id: evolve_billing
kind: evolve
status: open
opened: "2026-12-22"
promise_ids: [capability.billing]
why: Graduate billing to active
""",
            )
            _write(
                ch_dir / "delta.yaml",
                """change_id: evolve_billing
kind: evolve
ADDED: []
MODIFIED:
  - id: capability.billing
    summary: Graduate status
    patch:
      set_status: active
REMOVED: []
""",
            )
            _write(ch_dir / "success.yaml", "change_id: evolve_billing\nkind: evolve\nsensors: []\n")

            proc_md = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "cli.py"),
                    "pr-summary",
                    "--change",
                    "evolve_billing",
                    "--spec-root",
                    str(spec_root),
                    "--config-dir",
                    str(repo),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_md.returncode, 0, proc_md.stderr)
            self.assertIn("## SpecPlane Change Summary: `evolve_billing`", proc_md.stdout)
            self.assertIn("### Affected Subgraph", proc_md.stdout)
            self.assertIn("`meta.status`: `planned` → `active`", proc_md.stdout)
            self.assertIn("foundation.security", proc_md.stdout)
            self.assertIn("not behavioral certification", proc_md.stdout)

            proc_json = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "cli.py"),
                    "pr-summary",
                    "evolve_billing",
                    "--format",
                    "json",
                    "--spec-root",
                    str(spec_root),
                    "--config-dir",
                    str(repo),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_json.returncode, 0, proc_json.stderr)
            parsed = json.loads(proc_json.stdout)
            self.assertEqual(parsed["change_id"], "evolve_billing")
            self.assertIn("subgraph", parsed)
            self.assertIn("review_prompt", parsed)

    def test_viewer_runtime_hint_stale_pid_and_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo, spec_root = _build_fixture(Path(td))
            # Live PID emits clickable localhost deep link
            hint_path = K.write_viewer_hint(
                repo,
                url="http://127.0.0.1:8765/",
                port=8765,
                pid=os.getpid(),
                spec_root=spec_root,
            )
            self.assertTrue(hint_path.is_file())
            live_link = K.resolve_viewer_review_link(repo, "my_change", spec_root=spec_root)
            self.assertTrue(live_link["running"])
            self.assertEqual(
                live_link["url"],
                "http://127.0.0.1:8765/?focus=my_change&tab=change",
            )

            # Wrong PID does not delete active hint
            K.remove_viewer_hint(repo, pid=99999999)
            self.assertTrue(hint_path.is_file())

            # Dead PID must NEVER emit a clickable localhost URL
            with mock.patch.object(K, "_is_pid_alive", return_value=False):
                stale_link = K.resolve_viewer_review_link(repo, "my_change", spec_root=spec_root)
            self.assertFalse(stale_link["running"])
            self.assertIsNone(stale_link["url"])
            self.assertEqual(stale_link["command"], "specplane view --open --change my_change")

            # Matching PID removes hint cleanly
            K.remove_viewer_hint(repo, pid=os.getpid())
            self.assertFalse(hint_path.exists())

            # .gitignore covers **/.specplane/viewer.json
            gi = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
            self.assertIn("**/.specplane/viewer.json", gi)

    def test_moment1_risk_tiered_prompts_cli_and_mcp(self) -> None:
        # MCP must stay at exactly 12 tools
        self.assertEqual(len(mcp_stdio.MCP_TOOLS), 12)

        with tempfile.TemporaryDirectory() as td:
            repo, spec_root = _build_fixture(Path(td))
            # 1) Silent trivial exempt change on a standalone capability
            _write(
                spec_root / "capabilities" / "capability.plain.yaml",
                """schemaVersion: 9.2.2
meta:
  id: capability.plain
  level: capability
  version: 1.0.0
  status: active
purpose: Plain capability without seams
""",
            )
            _write(
                spec_root / "capabilities" / "capability.plain_docs.yaml",
                """schemaVersion: 9.2.2
meta:
  id: capability.plain_docs
  level: capability
  version: 1.0.0
  status: active
purpose: Separate plain capability for non-overlapping typo check
""",
            )
            _write(
                spec_root / "changes" / "typo_fix" / "proposal.yaml",
                """id: typo_fix
kind: fix
status: open
opened: "2026-12-22"
evidence_contract: exempt
promise_ids: [capability.plain_docs]
why: Typo fix
""",
            )
            _write(
                spec_root / "changes" / "typo_fix" / "delta.yaml",
                """change_id: typo_fix
kind: fix
ADDED: []
MODIFIED:
  - id: capability.plain_docs
    summary: Fix typo in prose
REMOVED: []
""",
            )
            # 2) Non-exempt invite change
            _write(
                spec_root / "changes" / "plain_evolve" / "proposal.yaml",
                """id: plain_evolve
kind: evolve
status: open
opened: "2026-12-22"
evidence_contract: required
promise_ids: [capability.plain]
why: Adjust wording promise
""",
            )
            _write(
                spec_root / "changes" / "plain_evolve" / "delta.yaml",
                """change_id: plain_evolve
kind: evolve
ADDED: []
MODIFIED:
  - id: capability.plain
    summary: Adjust behavior promise
REMOVED: []
""",
            )
            # 3) Warning change hitting foundation invariants + entity seams
            _write(
                spec_root / "changes" / "billing_change" / "proposal.yaml",
                """id: billing_change
kind: evolve
status: open
opened: "2026-12-22"
evidence_contract: required
promise_ids: [capability.billing]
why: Touch billing invariant seam
""",
            )
            _write(
                spec_root / "changes" / "billing_change" / "delta.yaml",
                """change_id: billing_change
kind: evolve
ADDED: []
MODIFIED:
  - id: capability.billing
    summary: Update billing contract
REMOVED: []
""",
            )

            kernel = K.load_kernel(spec_root)
            silent_proj = K.build_change_projection(kernel, "typo_fix", config_dir=repo)
            invite_proj = K.build_change_projection(kernel, "plain_evolve", config_dir=repo)
            warn_proj = K.build_change_projection(kernel, "billing_change", config_dir=repo)
            assert silent_proj and invite_proj and warn_proj
            self.assertEqual(silent_proj["review_prompt"]["tier"], "silent")
            self.assertEqual(invite_proj["review_prompt"]["tier"], "invite")
            self.assertEqual(warn_proj["review_prompt"]["tier"], "warning")

            # Live viewer PID surfaces localhost URL in blast & context (CLI + MCP)
            K.write_viewer_hint(
                repo,
                url="http://127.0.0.1:8799/",
                port=8799,
                pid=os.getpid(),
                spec_root=spec_root,
            )
            try:
                b_out = mcp_stdio.dispatch(
                    "blast", {"id": "capability.billing", "spec_root": str(spec_root)}
                )
                self.assertIn("visual_review:", b_out)
                self.assertIn("⚠ Visual review recommended for change 'billing_change'", b_out)
                self.assertIn("http://127.0.0.1:8799/?focus=billing_change&tab=change", b_out)

                c_out = mcp_stdio.dispatch(
                    "context",
                    {
                        "target": "capability.plain",
                        "change": "plain_evolve",
                        "spec_root": str(spec_root),
                    },
                )
                self.assertIn("visual_review:", c_out)
                self.assertIn("Visual review for change 'plain_evolve'", c_out)
                self.assertIn("http://127.0.0.1:8799/?focus=plain_evolve&tab=change", c_out)

                c_silent = mcp_stdio.dispatch(
                    "context",
                    {
                        "target": "capability.plain",
                        "change": "typo_fix",
                        "spec_root": str(spec_root),
                    },
                )
                self.assertNotIn("visual_review:", c_silent)
            finally:
                K.remove_viewer_hint(repo, pid=os.getpid())

            # Without viewer running, fallback command is emitted
            b_fallback = K.format_blast(K.blast(kernel, "capability.billing", config_dir=repo))
            self.assertIn("specplane view --open --change billing_change", b_fallback)

    def test_viewer_intent_diff_and_export_adr_sanitization(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo, spec_root = _build_fixture(Path(td))
            ch_dir = spec_root / "changes" / "evolve_billing"
            _write(
                ch_dir / "proposal.yaml",
                """id: evolve_billing
kind: evolve
status: open
opened: "2026-12-22"
promise_ids: [capability.billing]
why: Test intent diff and export hygiene
""",
            )
            _write(
                ch_dir / "delta.yaml",
                """change_id: evolve_billing
kind: evolve
ADDED: []
MODIFIED:
  - id: capability.billing
    summary: Update billing status
    patch:
      set_status: active
REMOVED: []
""",
            )
            _write(
                ch_dir / "decision.md",
                """---
status: decided
summary: Decision summary visible
---
EXCLUDED_DECISION_BODY_SECRET_TOKEN_XYZ
""",
            )

            kernel = K.load_kernel(spec_root)
            payload = view.build_payload(kernel, project_id="proj-1", watch=False)
            ch_entry = next(c for c in payload["changes"] if c["id"] == "evolve_billing")
            self.assertIn("intent_diff", ch_entry)
            self.assertIn("flowchart LR", ch_entry["intent_diff"]["subgraph_mermaid"])
            self.assertIn("classDef modified", ch_entry["intent_diff"]["subgraph_mermaid"])

            # Verify app.js routes ?focus=<slug>&tab=change into Intent-Diff screen
            app_js = (ROOT / "viewer" / "app.js").read_text(encoding="utf-8")
            self.assertIn("function intentDiffChangePage(", app_js)
            self.assertIn('tab === "change"', app_js)

            # Export with --exclude-adr-bodies must strip decision body preview from intent_diff too
            export_dir = repo / "exported"
            view.export_site(
                spec_root,
                export_dir,
                project_id="proj-1",
                focus_ids=["capability.billing"],
                exclude_adr_bodies=True,
            )
            data_json = (export_dir / "data.json").read_text(encoding="utf-8")
            payload_js = (export_dir / "payload.js").read_text(encoding="utf-8")
            for blob in (data_json, payload_js):
                self.assertNotIn("SUPER_SECRET_ADR_BODY_SENTINEL_12345", blob)
                self.assertNotIn("EXCLUDED_DECISION_BODY_SECRET_TOKEN_XYZ", blob)
            exported_obj = json.loads(data_json)
            exported_ch = next(c for c in exported_obj["changes"] if c["id"] == "evolve_billing")
            self.assertTrue(exported_ch["intent_diff"]["decision"]["body_omitted"])
            self.assertEqual(exported_ch["intent_diff"]["decision"]["body_preview"], "")

    def test_skill_implement_moment1_parity(self) -> None:
        agents_skill = REPO_ROOT / ".agents" / "skills" / "specplane-implement" / "SKILL.md"
        cursor_skill = REPO_ROOT / ".cursor" / "skills" / "specplane-implement" / "SKILL.md"
        a_bytes = agents_skill.read_bytes()
        c_bytes = cursor_skill.read_bytes()
        self.assertEqual(a_bytes, c_bytes)
        text = a_bytes.decode("utf-8")
        self.assertIn("visual_review:", text)
        self.assertIn("specplane view --open --change <slug>", text)


if __name__ == "__main__":
    unittest.main()
