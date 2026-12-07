"""Change-aware retrieval, readiness, evidence states, and task context."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("SPECPLANE_TELEMETRY", "0")

from cli import main as cli_main  # noqa: E402


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _tree(root: Path) -> None:
    _write(
        root / "capabilities" / "capability.capture.yaml",
        """meta:
  id: capability.capture
  level: capability
  purpose: "Live promise stays on the live slice."
  status: active
  version: "0.1.0"
responsibilities:
  - "Record a moment."
diagrams:
  - type: flow
    title: ignore
    mermaid: "flowchart TD\\n  SECRET_DIAGRAM-->B"
""",
    )
    _write(
        root / "capabilities" / "capability.widget_cap.yaml",
        """meta:
  id: capability.widget_cap
  level: capability
  purpose: "Show a widget."
  status: active
  version: "0.1.0"
realized_by:
  components:
    - component.widget
""",
    )
    _write(
        root / "components" / "component.widget.yaml",
        """meta:
  id: component.widget
  level: component
  purpose: "Draws the widget."
  status: active
  version: "0.1.0"
implements:
  - capability.widget_cap
implementation:
  realization:
    paths:
      - src/widget.py
      - src/pkg/
""",
    )
    _write(
        root / "changes" / "phone_follow" / "proposal.yaml",
        """id: phone_follow
kind: learn
status: in-flight
promise_ids:
  - capability.capture
""",
    )
    _write(
        root / "changes" / "phone_follow" / "delta.yaml",
        """MODIFIED:
  - id: capability.capture
    summary: "The phone keeps the household label."
ADDED: []
REMOVED: []
""",
    )
    _write(
        root / "changes" / "phone_follow" / "success.yaml",
        """sensors:
  - id: english-only
    promise: capability.capture
    must: "The household label is kept."
""",
    )
    _write(
        root / "changes" / "widget_follow" / "proposal.yaml",
        """id: widget_follow
kind: learn
status: in-flight
promise_ids:
  - capability.widget_cap
""",
    )
    _write(
        root / "changes" / "widget_follow" / "delta.yaml",
        """MODIFIED:
  - id: capability.widget_cap
    summary: "The widget keeps its declared component."
ADDED: []
REMOVED: []
""",
    )


def _cli(argv: list[str]) -> tuple[int, str, str]:
    out = StringIO()
    err = StringIO()
    with patch("sys.stdout", out), patch("sys.stderr", err):
        code = cli_main(argv)
    return code, out.getvalue(), err.getvalue()


class EffectiveContextTests(unittest.TestCase):
    def test_retrieve_labels_live_and_change(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "specs"
            _tree(root)
            code, text, err = _cli(["retrieve", "capability.capture", "--spec-root", str(root)])
        self.assertEqual(code, 0, text + err)
        brief, _, after = text.partition("\nlive:")
        self.assertIn("brief:", brief)
        self.assertIn("label: in-flight", brief)
        self.assertIn("accepted: false", brief)
        self.assertIn("MODIFIED capability.capture: The phone keeps the household label.", brief)
        self.assertLess(text.index("brief:"), text.index("\nlive:"))
        self.assertIn("purpose: Live promise stays on the live slice.", after)
        self.assertIn("implementation context: phone_follow", text)
        self.assertIn("canonical synchronization: pending", text)
        self.assertIn("readiness: warning", text)
        self.assertIn(
            "SpecPlane · retrieve — implementation context is phone_follow. "
            "The brief is the open change applied to the live slice. It is not accepted. "
            "Readiness warning: no implementation relationships are declared.",
            text,
        )

    def test_related_capability_has_no_readiness_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "specs"
            _tree(root)
            code, text, err = _cli(
                ["retrieve", "capability.widget_cap", "--spec-root", str(root)]
            )
        self.assertEqual(code, 0, text + err)
        self.assertIn("implementation context: widget_follow", text)
        self.assertNotIn("readiness: warning", text)
        self.assertNotIn("Readiness warning", text)

    def test_retrieve_without_a_change_is_silent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "specs"
            _tree(root)
            shutil.rmtree(root / "changes" / "phone_follow")
            code, text, err = _cli(["retrieve", "capability.capture", "--spec-root", str(root)])
        self.assertEqual(code, 0, text + err)
        self.assertIn("in-flight: (none)", text)
        self.assertNotIn("SpecPlane · retrieve", text)
        self.assertNotIn("implementation context:", text)

    def test_two_changes_are_not_blended(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "specs"
            _tree(root)
            _write(
                root / "changes" / "second_follow" / "proposal.yaml",
                """id: second_follow
kind: learn
status: in-flight
promise_ids:
  - capability.capture
""",
            )
            _write(
                root / "changes" / "second_follow" / "delta.yaml",
                """MODIFIED:
  - id: capability.capture
    summary: "A second keep rule."
ADDED: []
REMOVED: []
""",
            )
            code, text, err = _cli(["retrieve", "capability.capture", "--spec-root", str(root)])
        self.assertEqual(code, 0, text + err)
        self.assertNotIn("brief:", text)
        self.assertIn("phone_follow", text)
        self.assertIn("second_follow", text)
        self.assertIn("Those changes are still open.", text)

    def test_english_sensor_is_unverified(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "specs"
            _tree(root)
            code, text, err = _cli(
                [
                    "check_sync",
                    "--spec-root",
                    str(root),
                    "--change",
                    "phone_follow",
                    "--changed-ids",
                    "capability.capture",
                ]
            )
        self.assertEqual(code, 1, text + err)
        self.assertIn("evidence: none", text)
        self.assertIn("status: UNVERIFIED", text)
        self.assertNotIn("status: VERIFIED", text)
        self.assertIn("unbound:", text)
        self.assertIn("english-only", text)
        self.assertIn(
            "SpecPlane · sync check — english-only has no bind. "
            "Add run.unittest or run.argv. The English line was not executed.",
            text,
        )

    def test_default_sync_does_not_fail_unbound(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "specs"
            _tree(root)
            code, text, err = _cli(
                [
                    "check_sync",
                    "--spec-root",
                    str(root),
                    "--changed-ids",
                    "capability.capture",
                ]
            )
        self.assertEqual(code, 0, text + err)
        self.assertNotIn("has no bind", text)
        self.assertIn("Phase 1 is valid.", text)

    def test_empty_blast_names_other_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "specs"
            _tree(root)
            _write(
                root / "changes" / "phone_follow" / "proposal.yaml",
                """id: phone_follow
kind: learn
status: in-flight
promise_ids:
  - capability.capture
  - capability.places
""",
            )
            _write(
                root / "changes" / "phone_follow" / "success.yaml",
                f"""sensors:
  - id: english-only
    promise: capability.capture
    must: "The household label is kept."
    run:
      argv: [{sys.executable!r}, "-c", "raise SystemExit(0)"]
""",
            )
            code, text, err = _cli(
                [
                    "check_sync",
                    "--spec-root",
                    str(root),
                    "--change",
                    "phone_follow",
                    "--changed-ids",
                    "capability.capture",
                ]
            )
        self.assertEqual(code, 1, text + err)
        self.assertIn("unreached:", text)
        self.assertIn("capability.places", text)
        self.assertIn(
            "SpecPlane · sync check — the live graph does not reach: capability.places.",
            text,
        )
        self.assertNotIn("Phase 1 is valid.", text)

    def test_unbound_run_stays_unverified(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "specs"
            _tree(root)
            code, text, err = _cli(
                ["run", "--spec-root", str(root), "--change", "phone_follow", "--repo", tmp]
            )
        self.assertEqual(code, 0, text + err)
        self.assertIn("evidence: none", text)
        self.assertIn("status: UNVERIFIED", text)
        self.assertIn("result: not_run", text)
        self.assertIn(
            "SpecPlane · run — no bound check was executed. "
            "Add run.unittest or run.argv on sensor english-only.",
            text,
        )

    def test_bound_run_is_verified(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "specs"
            _tree(root)
            _write(
                root / "changes" / "phone_follow" / "success.yaml",
                f"""sensors:
  - id: bound
    promise: capability.capture
    must: "A bound command exits 0."
    run:
      argv: [{sys.executable!r}, "-c", "raise SystemExit(0)"]
""",
            )
            code, text, err = _cli(
                ["run", "--spec-root", str(root), "--change", "phone_follow", "--repo", tmp]
            )
        self.assertEqual(code, 0, text + err)
        self.assertIn("status: VERIFIED", text)
        self.assertIn("result: pass", text)
        self.assertIn(sys.executable, text)
        self.assertIn(
            "SpecPlane · run — bound checks passed. "
            "This does not certify the implementation satisfies the spec. "
            "The next human step is to say ship it, or keep editing.",
            text,
        )

    def test_unmapped_file_stays_unmapped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "specs"
            _tree(root)
            secret = Path(tmp) / "src" / "nobody.py"
            _write(secret, "SECRET_BODY = 'do not invent a component'\n")
            code, text, err = _cli(["context", "src/nobody.py", "--spec-root", str(root)])
        self.assertEqual(code, 0, text + err)
        self.assertIn("unmapped: true", text)
        self.assertIn(
            "SpecPlane · context — this file is unmapped. No component declares it.",
            text,
        )
        self.assertNotIn("component.widget", text)
        self.assertNotIn("SECRET_BODY", text)
        self.assertNotIn("capability.capture", text)
        self.assertNotIn("open change:", text)

    def test_unmapped_with_one_open_change(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "specs"
            _tree(root)
            shutil.rmtree(root / "changes" / "widget_follow")
            secret = Path(tmp) / "src" / "nobody.py"
            _write(secret, "SECRET_BODY = 'do not invent a component'\n")
            code, text, err = _cli(["context", "src/nobody.py", "--spec-root", str(root)])
        self.assertEqual(code, 0, text + err)
        self.assertIn("unmapped: true", text)
        self.assertIn("open change: phone_follow", text)
        self.assertIn("This path is not declared.", text)
        self.assertIn(
            "SpecPlane · context — this file is unmapped. No component declares it. "
            "Open change phone_follow is not accepted. This path is not declared.",
            text,
        )
        self.assertNotIn("SECRET_BODY", text)
        self.assertNotIn("component.widget", text)

    def test_mapped_file_names_the_component(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "specs"
            _tree(root)
            _write(Path(tmp) / "src" / "widget.py", "SECRET_BODY = 'widget source'\n")
            _write(Path(tmp) / "src" / "pkg" / "a.py", "SECRET_BODY = 'pkg source'\n")
            code, text, err = _cli(["context", "src/pkg/a.py", "--spec-root", str(root)])
        self.assertEqual(code, 0, text + err)
        self.assertIn("mapped:", text)
        self.assertIn("component.widget", text)
        self.assertNotIn("unmapped: true", text)
        self.assertNotIn("SECRET_BODY", text)
        self.assertIn("specification:", text)
        self.assertIn("implementation:", text)
        self.assertIn("src/pkg/", text)

    def test_context_keeps_spec_change_and_evidence_apart(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "specs"
            _tree(root)
            code, text, err = _cli(
                ["context", "capability.capture", "--spec-root", str(root), "--change", "phone_follow"]
            )
        self.assertEqual(code, 0, text + err)
        self.assertIn("specification:", text)
        self.assertIn("purpose: Live promise stays on the live slice.", text)
        self.assertIn("change:", text)
        self.assertIn("The phone keeps the household label.", text)
        self.assertIn("implementation:", text)
        self.assertIn("(none declared)", text)
        self.assertIn("evidence:", text)
        self.assertIn("evidence: none", text)
        self.assertIn("status: UNVERIFIED", text)
        self.assertIn("readiness: warning", text)
        self.assertLess(text.index("implementation:"), text.index("history:"))
        self.assertLess(text.index("evidence:"), text.index("history:"))
        self.assertNotIn("SECRET_DIAGRAM", text)

    def test_retrieve_and_context_bound_recent_history_and_deduplicate(self) -> None:
        long_summary = "Archive summary " + ("detail " * 40) + "END_TAIL"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "specs"
            _tree(root)
            _write(
                root / "components" / "component.alpha.yaml",
                """meta:
  id: component.alpha
  level: component
  purpose: "Alpha uses shared module."
  status: active
  version: "0.1.0"
implements:
  - capability.capture
implementation:
  realization:
    paths:
      - src/shared.py
""",
            )
            _write(
                root / "components" / "component.beta.yaml",
                """meta:
  id: component.beta
  level: component
  purpose: "Beta uses shared module."
  status: active
  version: "0.1.0"
implements:
  - capability.widget_cap
implementation:
  realization:
    paths:
      - src/shared.py
""",
            )
            for idx in range(1, 6):
                slug = f"arch_{idx}"
                summary = long_summary if idx == 5 else f"Change {idx} summary."
                _write(
                    root / "changes" / "_archive" / slug / "proposal.yaml",
                    f"""id: {slug}
kind: evolve
status: promoted
opened: "2026-12-0{idx}"
promise_ids:
  - component.alpha
  - component.beta
  - capability.capture
why: "{summary}"
""",
                )
            _write(Path(tmp) / "src" / "shared.py", "X = 1\n")

            code, ctx_recent, err = _cli(["context", "src/shared.py", "--spec-root", str(root)])
            self.assertEqual(code, 0, ctx_recent + err)
            self.assertEqual(ctx_recent.count("\nhistory:\n"), 1)
            self.assertLess(ctx_recent.rfind("evidence:"), ctx_recent.index("\nhistory:\n"))
            for cid in ("arch_5", "arch_4", "arch_3"):
                self.assertIn(f"- change: {cid}", ctx_recent)
            for cid in ("arch_2", "arch_1"):
                self.assertNotIn(f"- change: {cid}", ctx_recent)
            self.assertNotIn("END_TAIL", ctx_recent)
            self.assertNotIn("touched_ids:", ctx_recent)
            self.assertIn(
                "(+2 older change(s) omitted — pass --history all or run specplane history)",
                ctx_recent,
            )

            code, ctx_all, err = _cli(
                ["context", "src/shared.py", "--spec-root", str(root), "--history", "all"]
            )
            self.assertEqual(code, 0, ctx_all + err)
            for idx in range(1, 6):
                self.assertIn(f"- change: arch_{idx}", ctx_all)
            self.assertIn("END_TAIL", ctx_all)
            self.assertNotIn("omitted — pass --history all", ctx_all)

            code, ctx_none, err = _cli(
                ["context", "src/shared.py", "--spec-root", str(root), "--history", "none"]
            )
            self.assertEqual(code, 0, ctx_none + err)
            self.assertNotIn("\nhistory:", ctx_none)

            code, ret_recent, err = _cli(["retrieve", "capability.capture", "--spec-root", str(root)])
            self.assertEqual(code, 0, ret_recent + err)
            self.assertIn("- change: arch_5", ret_recent)
            self.assertNotIn("- change: arch_1", ret_recent)
            self.assertNotIn("touched_ids:", ret_recent)
            self.assertIn(
                "(+3 older change(s) omitted — pass --history all or run specplane history --spec-id capability.capture)",
                ret_recent,
            )

            code, ret_all, err = _cli(
                ["retrieve", "capability.capture", "--spec-root", str(root), "--history", "all"]
            )
            self.assertEqual(code, 0, ret_all + err)
            self.assertIn("- change: arch_1", ret_all)
            self.assertIn("touched_ids:", ret_all)

            code, ret_none, err = _cli(
                ["retrieve", "capability.capture", "--spec-root", str(root), "--history", "none"]
            )
            self.assertEqual(code, 0, ret_none + err)
            self.assertNotIn("\nhistory:", ret_none)

    def test_repo_kernel_context_stays_compact(self) -> None:
        repo_specs = ROOT.parent.parent / "specs"
        code, text, err = _cli(["context", "tools/specplane/kernel.py", "--spec-root", str(repo_specs)])
        self.assertEqual(code, 0, text + err)
        self.assertLess(len(text.encode("utf-8")), 8000)
        self.assertEqual(text.count("\nhistory:\n"), 1)
        self.assertLess(text.rfind("\nevidence:\n"), text.index("\nhistory:\n"))

    def test_unknown_id_is_not_unmapped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "specs"
            _tree(root)
            code, text, err = _cli(["context", "capability.missing", "--spec-root", str(root)])
        self.assertEqual(code, 1, text + err)
        self.assertIn("unknown: true", text)
        self.assertNotIn("unmapped: true", text)
        self.assertIn("not found: capability.missing", err)


if __name__ == "__main__":
    unittest.main()
