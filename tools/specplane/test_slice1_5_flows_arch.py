"""Tests for Slice 1.5: conditional Flows & Architecture tab and quiet client disconnects."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import kernel as K  # noqa: E402
import view  # noqa: E402


def _write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _build_fixture(tmp: Path) -> tuple[Path, Path]:
    spec_root = tmp / "specs"
    _write(
        spec_root / "capabilities" / "capability.plain.yaml",
        """schemaVersion: 9.2.2
meta:
  id: capability.plain
  level: capability
  version: 1.0.0
  status: active
purpose: Simple capability with no flows or diagrams
""",
    )
    _write(
        spec_root / "capabilities" / "capability.checkout.yaml",
        """schemaVersion: 9.2.2
meta:
  id: capability.checkout
  level: capability
  version: 1.0.0
  status: active
purpose: Handle checkout payment flow
flows:
  - name: Pay invoice
    stages:
      - name: Submit card
      - name: Capture payment
""",
    )
    _write(
        spec_root / "capabilities" / "capability.sibling.yaml",
        """schemaVersion: 9.2.2
meta:
  id: capability.sibling
  level: capability
  version: 1.0.0
  status: active
purpose: Sibling capability with its own diagram
flows:
  - name: Refund invoice
    stages:
      - name: Request refund
      - name: Credit card
""",
    )
    return tmp, spec_root


class TestSlice15FlowsArch(unittest.TestCase):
    def test_quiet_client_disconnect_without_hiding_real_errors(self) -> None:
        server = object.__new__(view._ViewerHTTPServer)
        for exc_cls in (ConnectionResetError, BrokenPipeError, ConnectionAbortedError):
            buf = io.StringIO()
            with contextlib.redirect_stderr(buf):
                try:
                    raise exc_cls(54, "disconnect")
                except exc_cls:
                    server.handle_error(None, ("127.0.0.1", 59290))
            self.assertEqual(buf.getvalue(), "", f"expected empty stderr for {exc_cls.__name__}")

        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            try:
                raise RuntimeError("boom-real-server-bug")
            except RuntimeError:
                server.handle_error(None, ("127.0.0.1", 59290))
        self.assertIn("boom-real-server-bug", buf.getvalue())

    def test_conditional_subject_diagrams_payload_and_ui_hook(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _repo, spec_root = _build_fixture(Path(td))
            _write(
                spec_root / "changes" / "plain_change" / "proposal.yaml",
                """id: plain_change
kind: evolve
status: open
opened: "2026-12-22"
promise_ids: [capability.plain]
why: Update plain capability copy
""",
            )
            _write(
                spec_root / "changes" / "plain_change" / "delta.yaml",
                """change_id: plain_change
kind: evolve
ADDED: []
MODIFIED:
  - id: capability.plain
    summary: Update plain text
REMOVED: []
""",
            )
            _write(
                spec_root / "changes" / "checkout_change" / "proposal.yaml",
                """id: checkout_change
kind: evolve
status: open
opened: "2026-12-22"
promise_ids: [capability.checkout]
why: Evolve checkout flow
""",
            )
            _write(
                spec_root / "changes" / "checkout_change" / "delta.yaml",
                """change_id: checkout_change
kind: evolve
ADDED: []
MODIFIED:
  - id: capability.checkout
    summary: Refine checkout flow
REMOVED: []
""",
            )

            kernel = K.load_kernel(spec_root)
            payload = view.build_payload(kernel, project_id="proj-1", watch=False)
            plain_ch = next(c for c in payload["changes"] if c["id"] == "plain_change")
            checkout_ch = next(c for c in payload["changes"] if c["id"] == "checkout_change")

            self.assertEqual(plain_ch["intent_diff"]["subject_diagrams"], [])
            diags = checkout_ch["intent_diff"]["subject_diagrams"]
            self.assertGreaterEqual(len(diags), 1)
            self.assertEqual(diags[0]["spec_id"], "capability.checkout")
            self.assertEqual(diags[0]["preview_mode"], "live")
            self.assertIn("Submit card", diags[0]["mermaid"])

            app_js = (ROOT / "viewer" / "app.js").read_text(encoding="utf-8")
            self.assertIn("function intentDiffFlowsArchTab(", app_js)
            self.assertIn("if (subjDiags.length)", app_js)

    def test_live_vs_proposed_patch_preview_and_scoped_export(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo, spec_root = _build_fixture(Path(td))
            _write(
                spec_root / "changes" / "patch_flow" / "proposal.yaml",
                """id: patch_flow
kind: evolve
status: open
opened: "2026-12-22"
promise_ids:
  - capability.checkout
  - capability.sibling
why: Add fraud check stage to checkout flow
""",
            )
            _write(
                spec_root / "changes" / "patch_flow" / "delta.yaml",
                """change_id: patch_flow
kind: evolve
ADDED: []
MODIFIED:
  - id: capability.checkout
    summary: Add fraud check before capture
    patch:
      set:
        flows:
          - name: Pay invoice
            stages:
              - name: Submit card
              - name: Fraud check
              - name: Capture payment
  - id: capability.sibling
    summary: Keep sibling synced
REMOVED: []
""",
            )

            kernel = K.load_kernel(spec_root)
            before_flows = list(kernel.by_id["capability.checkout"].data["flows"])
            payload = view.build_payload(kernel, project_id="proj-1", watch=False)
            # Live doc must NOT be mutated
            self.assertEqual(kernel.by_id["capability.checkout"].data["flows"], before_flows)

            ch = next(c for c in payload["changes"] if c["id"] == "patch_flow")
            diags = ch["intent_diff"]["subject_diagrams"]
            checkout_d = next(d for d in diags if d["spec_id"] == "capability.checkout")
            self.assertEqual(checkout_d["preview_mode"], "live_vs_proposed")
            self.assertNotIn("Fraud check", checkout_d["live_mermaid"])
            self.assertIn("Fraud check", checkout_d["proposed_mermaid"])

            # Scoped export must prune sibling subject diagrams
            export_dir = repo / "exported"
            view.export_site(
                spec_root,
                export_dir,
                project_id="proj-1",
                focus_ids=["capability.checkout"],
            )
            exported = json.loads((export_dir / "data.json").read_text(encoding="utf-8"))
            exp_ch = next(c for c in exported["changes"] if c["id"] == "patch_flow")
            exp_spec_ids = {d["spec_id"] for d in exp_ch["intent_diff"]["subject_diagrams"]}
            self.assertEqual(exp_spec_ids, {"capability.checkout"})

    def test_tiny_saas_add_dunning_showcases_live_vs_proposed_and_takeaways(self) -> None:
        tiny_specs = ROOT.parent.parent / "examples" / "tiny-saas" / "specs"
        kernel = K.load_kernel(tiny_specs)
        payload = view.build_payload(kernel, project_id="tiny-saas", watch=False)
        dunning = next(c for c in payload["changes"] if c["id"] == "add_dunning")
        diags = dunning["intent_diff"]["subject_diagrams"]
        self.assertGreaterEqual(len(diags), 1)
        lvp = [d for d in diags if d.get("preview_mode") == "live_vs_proposed"]
        self.assertGreaterEqual(len(lvp), 1)
        self.assertTrue(
            any(
                "Send dunning email" in d.get("proposed_mermaid", "")
                and "Send dunning email" not in d.get("live_mermaid", "")
                for d in lvp
            )
        )
        app_js = (ROOT / "viewer" / "app.js").read_text(encoding="utf-8")
        self.assertIn("function perspectiveTakeawayBox(", app_js)
        self.assertIn("High-impact change — review invariants & seams", app_js)


if __name__ == "__main__":
    unittest.main()
