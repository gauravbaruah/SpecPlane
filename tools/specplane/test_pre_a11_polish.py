#!/usr/bin/env python3
"""Regression tests for pre-0.1.0a11 polish (Advisor C final pass)."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
PACKAGING = REPO / "packaging"
if str(PACKAGING) not in sys.path:
    sys.path.insert(0, str(PACKAGING))

import build_backend  # noqa: E402
import kernel as K  # noqa: E402
import validate as V  # noqa: E402


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _copy_tiny_saas(dest: Path) -> Path:
    specs = dest / "specs"
    shutil.copytree(REPO / "examples" / "tiny-saas" / "specs", specs)
    # Remove unrelated open sample change so promote conflict checks don't block billing tests
    dunning = specs / "changes" / "add_dunning"
    if dunning.exists():
        shutil.rmtree(dunning)
    return specs


class TestPreA11Polish(unittest.TestCase):
    def test_clean_stale_build_kit_removes_leftover_files(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sp-a11-build-") as td:
            fake_root = Path(td)
            stale_dir = fake_root / "build" / "lib" / "specplane" / "_specplane_kit" / "specplane" / "core_prompt"
            stale_file = stale_dir / "specplane_schema_prompt_v9.2.1.md"
            _write(stale_file, "stale legacy prompt")
            self.assertTrue(stale_file.is_file())
            build_backend._clean_stale_build_kit(fake_root)
            self.assertFalse((fake_root / "build" / "lib" / "specplane" / "_specplane_kit").exists())
            # Calling again when already absent is a safe no-op
            build_backend._clean_stale_build_kit(fake_root)

    def test_validate_rejects_duplicate_ids_in_keyed_lists(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sp-a11-dupid-") as td:
            specs = Path(td) / "specs"
            _write(
                specs / "capabilities" / "capability.dup_cap.yaml",
                """schemaVersion: 9.2.2
meta:
  id: capability.dup_cap
  level: capability
  version: 1.0.0
  status: active
  introduced_in: "1.0.0"
  last_updated: "2026-12-22"
purpose: Capability with duplicate flow, entity, and diagram IDs
flows:
  - id: renewal
    name: First renewal
  - id: renewal
    name: Duplicate renewal
entities:
  - id: invoice
    states: [open, paid]
  - id: invoice
    states: [open, void]
diagrams:
  - id: diag_1
    mermaid: "graph TD; A-->B"
  - id: diag_1
    mermaid: "graph TD; B-->C"
changelog:
  - version: 1.0.0
    date: "2026-12-22"
    summary: Initial
""",
            )
            _write(
                specs / "foundations" / "foundation.dup_fnd.yaml",
                """schemaVersion: 9.2.2
meta:
  id: foundation.dup_fnd
  level: foundation
  version: 1.0.0
  status: active
  introduced_in: "1.0.0"
  last_updated: "2026-12-22"
purpose: Foundation with duplicate invariant IDs
invariants:
  - id: inv_one
    rule: First rule
  - id: inv_one
    rule: Duplicate rule
changelog:
  - version: 1.0.0
    date: "2026-12-22"
    summary: Initial
""",
            )
            report = V.validate(specs)
            error_msgs = [f.message for f in report.errors]
            self.assertTrue(any("duplicate id 'renewal' in flows" in m for m in error_msgs), error_msgs)
            self.assertTrue(any("duplicate id 'invoice' in entities" in m for m in error_msgs), error_msgs)
            self.assertTrue(any("duplicate id 'diag_1' in diagrams" in m for m in error_msgs), error_msgs)
            self.assertTrue(any("duplicate id 'inv_one' in invariants" in m for m in error_msgs), error_msgs)

    def test_keyed_patch_rejects_id_mutation_and_duplicate_ids(self) -> None:
        # 1. Direct id mutation via keyed path
        p1 = {"set": {"flows[checkout].id": "renewal_charge"}}
        probs1 = K._validate_delta_patch(p1, "capability.billing")
        self.assertTrue(any("cannot mutate keyed item 'id'" in p for p in probs1), probs1)

        # 2. Wholesale replacement changing id
        p2 = {"set": {"flows[checkout]": {"id": "renewal_charge", "name": "Renamed"}}}
        probs2 = K._validate_delta_patch(p2, "capability.billing")
        self.assertTrue(any("cannot rename keyed item id" in p for p in probs2), probs2)

        # 3. Duplicate ids inside patch.set list
        p3 = {"set": {"flows": [{"id": "dup", "name": "A"}, {"id": "dup", "name": "B"}]}}
        probs3 = K._validate_delta_patch(p3, "capability.billing")
        self.assertTrue(any("duplicate item id(s): dup" in p for p in probs3), probs3)

        # 4. Duplicate ids inside patch.append list
        p4 = {"append": {"flows": [{"id": "dup", "name": "A"}, {"id": "dup", "name": "B"}]}}
        probs4 = K._validate_delta_patch(p4, "capability.billing")
        self.assertTrue(any("duplicate item id(s): dup" in p for p in probs4), probs4)

        # 5. Direct apply also enforces protection
        data = {"flows": [{"id": "checkout", "name": "Checkout"}, {"id": "renewal_charge", "name": "Renewal"}]}
        ap1 = K._apply_delta_patch(data, p1, "capability.billing")
        self.assertTrue(any("cannot mutate keyed item 'id'" in p for p in ap1), ap1)
        self.assertEqual(data["flows"][0]["id"], "checkout")

    def test_patch_set_drop_fails_closed_and_remove_or_allow_drop_succeeds(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sp-a11-drop-") as td:
            repo = Path(td)
            specs = _copy_tiny_saas(repo)

            # 1. Implicit drop via patch.set fails promote
            chg_implicit = specs / "changes" / "implicit_drop"
            _write(
                chg_implicit / "proposal.yaml",
                """id: implicit_drop
kind: evolve
status: open
opened: "2026-12-22"
promise_ids: [capability.billing]
why: Implicitly drop checkout flow
""",
            )
            _write(
                chg_implicit / "delta.yaml",
                """MODIFIED:
  - id: capability.billing
    summary: Replace flows without checkout
    patch:
      set:
        flows:
          - id: renewal_charge
            name: "Renewal charge"
""",
            )
            k1 = K.load_kernel(specs)
            res_fail = K.promote_change(k1, "implicit_drop", today="2026-12-22", repo=repo)
            self.assertFalse(res_fail["ok"])
            self.assertTrue(
                any("would drop existing item(s): checkout" in p for p in res_fail["problems"]),
                res_fail["problems"],
            )
            shutil.rmtree(chg_implicit)

            # 2. Explicit patch.remove removes checkout cleanly and shows '- checkout' in pr-summary
            chg_rem = specs / "changes" / "explicit_remove"
            _write(
                chg_rem / "proposal.yaml",
                """id: explicit_remove
kind: evolve
status: open
opened: "2026-12-22"
promise_ids: [capability.billing]
why: Remove checkout flow explicitly
""",
            )
            _write(
                chg_rem / "delta.yaml",
                """MODIFIED:
  - id: capability.billing
    summary: Remove checkout flow
    patch:
      remove:
        flows:
          - checkout
""",
            )
            k2 = K.load_kernel(specs)
            proj_rem = K.build_change_projection(k2, "explicit_remove", config_dir=repo)
            assert proj_rem is not None
            md = K.format_pr_summary(proj_rem, fmt="md")
            self.assertIn("`remove` `flows`", md)
            self.assertIn("- checkout", md)

            res_rem = K.promote_change(k2, "explicit_remove", today="2026-12-22", repo=repo)
            self.assertTrue(res_rem["ok"], res_rem)
            k3 = K.load_kernel(specs)
            billing = k3.by_id["capability.billing"]
            flow_ids = [f.get("id") for f in (billing.data.get("flows") or []) if isinstance(f, dict)]
            self.assertNotIn("checkout", flow_ids)
            self.assertIn("renewal_charge", flow_ids)

            # 3. Missing key in patch.remove fails closed
            ap_miss = K._apply_delta_patch(
                {"flows": [{"id": "renewal_charge"}]},
                {"remove": {"flows": ["nonexistent"]}},
                "capability.billing",
            )
            self.assertTrue(any("item 'nonexistent' not found" in p for p in ap_miss), ap_miss)

            # 4. allow_drop: true allows explicit whole-list replacement drop
            data_ok = {"flows": [{"id": "checkout"}, {"id": "renewal_charge"}]}
            ap_allow = K._apply_delta_patch(
                data_ok,
                {"allow_drop": True, "set": {"flows": [{"id": "renewal_charge"}]}},
                "capability.billing",
            )
            self.assertEqual(ap_allow, [])
            self.assertEqual([f["id"] for f in data_ok["flows"]], ["renewal_charge"])

    def test_specplane_gate_workflow_and_docs_wire_pr_summary(self) -> None:
        wf = (REPO / ".github" / "workflows" / "specplane-gate.yml").read_text(encoding="utf-8")
        self.assertIn("pull-requests: write", wf)
        self.assertIn("pr-summary", wf)
        self.assertIn("<!-- specplane-pr-summary -->", wf)
        self.assertIn("actions/github-script@v7", wf)
        self.assertIn('fs.readFileSync("/tmp/specplane-pr-summary.md", "utf8")', wf)

        docs = (REPO / "docs" / "ci.md").read_text(encoding="utf-8")
        self.assertIn("pr-summary", docs)
        self.assertIn("SpecPlane-No-Spec-Impact", docs)
        self.assertIn("Windows", docs)
        self.assertIn("best-effort", docs)


if __name__ == "__main__":
    unittest.main()
