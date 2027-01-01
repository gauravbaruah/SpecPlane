"""Tests for Slice 2: repo-local provenance (.specplane/events.jsonl), multi-worktree merge,
cross-change/cross-worktree blast overlap, observe/review/governed risk tiers,
10K-event milestone notice, Quiet Companion viewer watch/export hygiene, and init disclosure."""

from __future__ import annotations

import contextlib
import errno
import io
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
import initkit  # noqa: E402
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
used_by:
  components:
    - component.auth_svc
    - component.billing_svc
""",
    )
    _write(
        spec_root / "capabilities" / "capability.auth.yaml",
        """schemaVersion: 9.2.2
meta:
  id: capability.auth
  level: capability
  version: 1.0.0
  status: active
purpose: User login and sessions
realized_by:
  components:
    - component.auth_svc
uses:
  - foundation.security
""",
    )
    _write(
        spec_root / "capabilities" / "capability.billing.yaml",
        """schemaVersion: 9.2.2
meta:
  id: capability.billing
  level: capability
  version: 1.0.0
  status: active
purpose: Customer billing
realized_by:
  components:
    - component.billing_svc
uses:
  - foundation.security
""",
    )
    _write(
        spec_root / "capabilities" / "capability.shared_core.yaml",
        """schemaVersion: 9.2.2
meta:
  id: capability.shared_core
  level: capability
  version: 1.0.0
  status: active
purpose: Shared notification and webhook core
realized_by:
  components:
    - component.shared_svc
""",
    )
    _write(
        spec_root / "components" / "component.auth_svc.yaml",
        """schemaVersion: 9.2.2
meta:
  id: component.auth_svc
  level: component
  version: 1.0.0
  status: active
purpose: Auth service
implements:
  - capability.auth
uses:
  - foundation.security
implementation:
  dependencies:
    internal:
      - component.shared_svc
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
purpose: Billing service
implements:
  - capability.billing
uses:
  - foundation.security
implementation:
  dependencies:
    internal:
      - component.shared_svc
""",
    )
    _write(
        spec_root / "components" / "component.shared_svc.yaml",
        """schemaVersion: 9.2.2
meta:
  id: component.shared_svc
  level: component
  version: 1.0.0
  status: active
purpose: Shared helper service
implements:
  - capability.shared_core
implementation:
  depended_on_by:
    components:
      - component.auth_svc
      - component.billing_svc
""",
    )
    _write(
        spec_root / "capabilities" / "capability.isolated_a.yaml",
        """schemaVersion: 9.2.2
meta:
  id: capability.isolated_a
  level: capability
  version: 1.0.0
  status: active
purpose: Isolated capability A using only shared terminal foundation
uses:
  - foundation.security
""",
    )
    _write(
        spec_root / "capabilities" / "capability.isolated_b.yaml",
        """schemaVersion: 9.2.2
meta:
  id: capability.isolated_b
  level: capability
  version: 1.0.0
  status: active
purpose: Isolated capability B using only shared terminal foundation
uses:
  - foundation.security
""",
    )
    return tmp, spec_root


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
    )


def _read_jsonl(path: Path) -> list[dict[str, object]]:
    if not path.is_file():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


class TestSlice2ProvenanceCompanion(unittest.TestCase):
    def test_cli_and_mcp_emit_repo_local_provenance_without_polluting_global_telemetry(self) -> None:
        with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as tel_home:
            repo, spec_root = _build_fixture(Path(td))
            ch_dir = spec_root / "changes" / "chg_run_prov"
            _write(
                ch_dir / "proposal.yaml",
                """id: chg_run_prov
kind: evolve
status: open
opened: "2026-12-22"
evidence_contract:
  mode: exempt
  reason: "provenance recording fixture"
promise_ids:
  - capability.auth
why: Test provenance recording
""",
            )
            _write(
                ch_dir / "success.yaml",
                """change_id: chg_run_prov
criteria:
  - id: criterion.unbound_demo
    promise: capability.auth
    outcome: "Unbound claim prints not_run"
sensors:
  - id: s_unbound
    criteria: [criterion.unbound_demo]
    promise: capability.auth
    must: "Unbound claim prints not_run"
    method: manual
    expected: "manual review"
""",
            )

            env_backup = {
                k: os.environ.get(k)
                for k in ("SPECPLANE_HOME", "SPECPLANE_TELEMETRY", "SPECPLANE_PROVENANCE", "SPECPLANE_CALLER", "CI")
            }
            try:
                os.environ["SPECPLANE_HOME"] = tel_home
                os.environ["SPECPLANE_TELEMETRY"] = "1"
                os.environ.pop("SPECPLANE_PROVENANCE", None)
                os.environ["SPECPLANE_CALLER"] = "agent_skill"
                os.environ.pop("CI", None)

                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    rc1 = cli.main(["retrieve", "capability.auth", "--spec-root", str(spec_root)])
                    rc2 = cli.main(["blast", "capability.auth", "--spec-root", str(spec_root)])
                    rc3 = cli.main(
                        [
                            "check_sync",
                            "--spec-root",
                            str(spec_root),
                            "--change",
                            "chg_run_prov",
                            "--changed-ids",
                            "capability.auth",
                        ]
                    )
                    rc4 = cli.main(
                        [
                            "run",
                            "--spec-root",
                            str(spec_root),
                            "--change",
                            "chg_run_prov",
                            "--repo",
                            str(repo),
                        ]
                    )
                self.assertEqual((rc1, rc2, rc3, rc4), (0, 0, 0, 0))

                # MCP tool call emits caller="mcp"
                resp = mcp_stdio.handle_message(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {
                            "name": "retrieve",
                            "arguments": {
                                "id": "capability.billing",
                                "spec_root": str(spec_root),
                            },
                        },
                    }
                )
                self.assertIsNotNone(resp)
                self.assertNotIn("error", resp or {})

                local_log = repo / ".specplane" / "events.jsonl"
                rows = _read_jsonl(local_log)
                self.assertGreaterEqual(len(rows), 5)
                verbs = [r["verb"] for r in rows]
                self.assertEqual(verbs, ["retrieve", "blast", "check_sync", "run", "retrieve"])
                self.assertEqual(rows[0]["caller"], "agent_skill")
                self.assertEqual(rows[0]["schema_version"], 1)
                self.assertEqual(rows[0]["scope"], "local")
                self.assertIn("capability.auth", rows[0]["targets"])
                self.assertEqual(rows[3]["change_id"], "chg_run_prov")
                self.assertEqual(rows[3]["summary"]["not_run"], 1)
                self.assertEqual(rows[4]["caller"], "mcp")
                self.assertIn("capability.billing", rows[4]["targets"])

                # Slice 2 repo-local provenance MUST NOT leak retrieve/MCP IDs, change slugs,
                # or repo paths into global ~/.specplane/events/events.jsonl
                # (pre-existing telemetry already records target_id for local blast usage reports).
                global_log = Path(tel_home) / "events" / "events.jsonl"
                global_text = global_log.read_text(encoding="utf-8") if global_log.is_file() else ""
                for secret in ("capability.billing", "chg_run_prov", str(repo)):
                    self.assertNotIn(secret, global_text)

                # SPECPLANE_PROVENANCE=0 suppresses new writes
                before_count = len(rows)
                os.environ["SPECPLANE_PROVENANCE"] = "0"
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    rc5 = cli.main(["list_gaps", "--spec-root", str(spec_root)])
                self.assertEqual(rc5, 0)
                self.assertEqual(len(_read_jsonl(local_log)), before_count)

                # Unwritable provenance log path must not alter exit code or stdout
                os.environ["SPECPLANE_PROVENANCE"] = "1"
                local_log.unlink()
                local_log.mkdir()  # directory blocks open("ab")
                out_buf = io.StringIO()
                with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(io.StringIO()):
                    rc6 = cli.main(["retrieve", "capability.auth", "--spec-root", str(spec_root)])
                self.assertEqual(rc6, 0)
                self.assertIn("retrieve capability.auth", out_buf.getvalue())
            finally:
                for k, v in env_backup.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v

    def test_provenance_scope_and_milestone_notice(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo, spec_root = _build_fixture(Path(td))
            env_backup = {
                k: os.environ.get(k)
                for k in ("SPECPLANE_PROVENANCE", "SPECPLANE_CALLER", "CI")
            }
            try:
                os.environ["SPECPLANE_PROVENANCE"] = "1"
                os.environ.pop("CI", None)
                os.environ["SPECPLANE_CALLER"] = "github_action"

                out_buf = io.StringIO()
                err_buf = io.StringIO()
                with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                    for i in range(11):
                        ok = K.append_provenance_event(
                            repo,
                            verb="retrieve",
                            exit_code=0,
                            targets=[f"capability.item_{i}"],
                            spec_root=spec_root,
                            milestone_step=5,
                        )
                        self.assertTrue(ok)
                # Stdout must stay completely clean
                self.assertEqual(out_buf.getvalue(), "")
                err_lines = [ln for ln in err_buf.getvalue().splitlines() if ln.strip()]
                self.assertEqual(len(err_lines), 2)
                self.assertIn("reached 5 events", err_lines[0])
                self.assertIn("reached 10 events", err_lines[1])

                rows = _read_jsonl(repo / ".specplane" / "events.jsonl")
                self.assertEqual(len(rows), 11)
                self.assertEqual(rows[0]["schema_version"], 1)
                self.assertEqual(rows[0]["scope"], "ci")

                # antigravity_skill is also accepted as a tool-specific label
                os.environ["SPECPLANE_CALLER"] = "antigravity_skill"
                K.append_provenance_event(repo, verb="impact", exit_code=0, spec_root=spec_root)
                rows = _read_jsonl(repo / ".specplane" / "events.jsonl")
                self.assertEqual(rows[-1]["caller"], "antigravity_skill")

                # CI=true also marks scope as ci even with agent_skill caller
                os.environ["CI"] = "true"
                os.environ["SPECPLANE_CALLER"] = "agent_skill"
                K.append_provenance_event(repo, verb="blast", exit_code=0, spec_root=spec_root)
                rows = _read_jsonl(repo / ".specplane" / "events.jsonl")
                self.assertEqual(rows[-1]["scope"], "ci")

                summary = K.read_provenance_events(repo, limit=5, include_worktrees=False)
                self.assertEqual(summary["total_events"], 13)
                self.assertGreater(summary["total_bytes"], 0)
                self.assertEqual(len(summary["events"]), 5)
            finally:
                for k, v in env_backup.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v

    def test_multi_worktree_provenance_merge_and_overlap_detection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            main_repo = base / "repo-main"
            wt_repo = base / "repo-wt"
            main_repo.mkdir()
            _build_fixture(main_repo)

            # Initialize git repo & commit baseline
            _git(main_repo, "init", "-b", "main")
            _git(main_repo, "config", "user.email", "test@specplane.dev")
            _git(main_repo, "config", "user.name", "SpecPlane Test")
            _git(main_repo, "add", "-A")
            _git(main_repo, "commit", "-m", "baseline")

            # Add sibling worktree on a separate branch
            _git(main_repo, "worktree", "add", "-b", "feat/wt-billing", str(wt_repo))

            # Main has open change on capability.auth (blasts component.shared_svc)
            _write(
                main_repo / "specs" / "changes" / "chg_main_auth" / "proposal.yaml",
                """id: chg_main_auth
kind: evolve
status: open
opened: "2026-12-22"
promise_ids:
  - capability.auth
why: Evolve auth flow
""",
            )
            # Local peer with ONLY a shared terminal foundation (MUST NOT false-positive overlap)
            _write(
                main_repo / "specs" / "changes" / "chg_iso_a" / "proposal.yaml",
                """id: chg_iso_a
kind: evolve
status: open
opened: "2026-12-22"
promise_ids:
  - capability.isolated_a
why: Isolated A
""",
            )
            _write(
                main_repo / "specs" / "changes" / "chg_iso_b" / "proposal.yaml",
                """id: chg_iso_b
kind: evolve
status: open
opened: "2026-12-22"
promise_ids:
  - capability.isolated_b
why: Isolated B
""",
            )
            # Sibling worktree has open change on capability.billing (indirect overlap via component.shared_svc)
            _write(
                wt_repo / "specs" / "changes" / "chg_wt_billing" / "proposal.yaml",
                """id: chg_wt_billing
kind: evolve
status: open
opened: "2026-12-22"
promise_ids:
  - capability.billing
why: Evolve billing flow
""",
            )
            # Commit sibling worktree's change so we can verify git status stays completely clean
            _git(wt_repo, "add", "-A")
            _git(wt_repo, "commit", "-m", "add wt billing change")

            # Also add a local direct overlap on capability.auth
            _write(
                main_repo / "specs" / "changes" / "chg_local_direct" / "proposal.yaml",
                """id: chg_local_direct
kind: fix
status: open
opened: "2026-12-22"
promise_ids:
  - capability.auth
why: Fix auth token edge case
""",
            )

            kernel = K.load_kernel(main_repo / "specs")
            ch_auth = K.resolve_open_change(kernel, "chg_main_auth")
            assert ch_auth is not None
            overlaps = K.detect_blast_overlaps(kernel, ch_auth, config_dir=main_repo)
            by_id = {o["change_id"]: o for o in overlaps}
            self.assertIn("chg_local_direct", by_id)
            self.assertEqual(by_id["chg_local_direct"]["overlap_kind"], "direct")
            self.assertIn("capability.auth", by_id["chg_local_direct"]["direct_ids"])

            self.assertIn("chg_wt_billing", by_id)
            self.assertEqual(by_id["chg_wt_billing"]["source"], "worktree")
            self.assertEqual(by_id["chg_wt_billing"]["overlap_kind"], "indirect")
            self.assertIn("component.shared_svc", by_id["chg_wt_billing"]["indirect_ids"])

            # Shared terminal foundation alone MUST NOT create an indirect overlap
            ch_iso_a = K.resolve_open_change(kernel, "chg_iso_a")
            assert ch_iso_a is not None
            iso_overlaps = K.detect_blast_overlaps(kernel, ch_iso_a, config_dir=main_repo)
            self.assertEqual(iso_overlaps, [])

            # Projection & PR summary escalate to governed and include overlaps
            proj = K.build_change_projection(kernel, "chg_main_auth", config_dir=main_repo)
            assert proj is not None
            self.assertEqual(proj["risk_tier"], "governed")
            self.assertIn("blast_overlap", proj["review_prompt"]["triggers"])
            md = K.format_pr_summary(proj, fmt="md")
            self.assertIn("**Risk tier:** `governed`", md)
            self.assertIn("Direct overlap", md)
            self.assertIn("Indirect blast overlap", md)

            # blast CLI output includes blast_overlaps and exits 0 (non-blocking)
            b_payload = K.blast(kernel, "capability.auth", config_dir=main_repo)
            assert b_payload is not None
            b_text = K.format_blast(b_payload)
            self.assertIn("blast_overlaps:", b_text)
            self.assertIn("chg_wt_billing", b_text)

            # Sibling worktree must remain untouched
            wt_status = _git(wt_repo, "status", "--porcelain").stdout.strip()
            self.assertEqual(wt_status, "")

            # Multi-worktree provenance merge
            env_prev = os.environ.get("SPECPLANE_PROVENANCE")
            try:
                os.environ["SPECPLANE_PROVENANCE"] = "1"
                K.append_provenance_event(
                    main_repo, verb="retrieve", exit_code=0, targets=["capability.auth"], spec_root=main_repo / "specs"
                )
                K.append_provenance_event(
                    wt_repo, verb="blast", exit_code=0, targets=["capability.billing"], spec_root=wt_repo / "specs"
                )
                merged = K.read_provenance_events(main_repo, limit=50, include_worktrees=True)
                self.assertEqual(merged["total_events"], 2)
                wt_names = {e["worktree"] for e in merged["events"]}
                self.assertEqual(wt_names, {main_repo.name, wt_repo.name})
                wt_branches = {e["branch"] for e in merged["events"]}
                self.assertIn("feat/wt-billing", wt_branches)
            finally:
                if env_prev is None:
                    os.environ.pop("SPECPLANE_PROVENANCE", None)
                else:
                    os.environ["SPECPLANE_PROVENANCE"] = env_prev

    def test_risk_tier_classification_boundaries(self) -> None:
        # observe: exempt + no triggers/adds/retires/patches
        rt, tr = K.classify_change_risk_tier(
            evidence_contract="exempt",
            triggers=[],
            added_ids=set(),
            retired_ids=set(),
            has_patch=False,
            overlaps=[],
        )
        self.assertEqual((rt, tr), ("observe", []))

        # review: standard required change with no elevated triggers
        rt, tr = K.classify_change_risk_tier(
            evidence_contract="required",
            triggers=[],
            added_ids=set(),
            retired_ids=set(),
            has_patch=False,
            overlaps=[],
        )
        self.assertEqual((rt, tr), ("review", []))

        # exempt with patch escalates out of observe into review
        rt, _ = K.classify_change_risk_tier(
            evidence_contract="exempt",
            triggers=[],
            added_ids=set(),
            retired_ids=set(),
            has_patch=True,
            overlaps=[],
        )
        self.assertEqual(rt, "review")

        # governed: every elevated trigger
        for trig in ("new_capability", "foundation_invariants", "entity_seams", "runtime_assumptions", "decision_checkpoint"):
            rt, tr = K.classify_change_risk_tier(
                evidence_contract="required",
                triggers=[trig],
                added_ids=set(),
                retired_ids=set(),
                has_patch=False,
                overlaps=[],
            )
            self.assertEqual(rt, "governed")
            self.assertIn(trig, tr)

        rt, tr = K.classify_change_risk_tier(
            evidence_contract="exempt",
            triggers=[],
            added_ids=set(),
            retired_ids={"capability.old"},
            has_patch=False,
            overlaps=[],
        )
        self.assertEqual(rt, "governed")
        self.assertIn("retired_spec", tr)

        # Indirect overlap alone stays advisory (review), direct overlap escalates to governed
        rt, tr = K.classify_change_risk_tier(
            evidence_contract="required",
            triggers=[],
            added_ids=set(),
            retired_ids=set(),
            has_patch=False,
            overlaps=[{"change_id": "other", "overlap_kind": "indirect"}],
        )
        self.assertEqual(rt, "review")
        self.assertNotIn("blast_overlap", tr)

        rt, tr = K.classify_change_risk_tier(
            evidence_contract="required",
            triggers=[],
            added_ids=set(),
            retired_ids=set(),
            has_patch=False,
            overlaps=[{"change_id": "other", "overlap_kind": "direct"}],
        )
        self.assertEqual(rt, "governed")
        self.assertIn("blast_overlap", tr)

    def test_viewer_watch_snapshot_companion_payload_and_export_omission(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo, spec_root = _build_fixture(Path(td))
            snap_before = view._watch_snapshot(spec_root)

            env_prev = os.environ.get("SPECPLANE_PROVENANCE")
            try:
                os.environ["SPECPLANE_PROVENANCE"] = "1"
                K.append_provenance_event(
                    repo,
                    verb="retrieve",
                    exit_code=0,
                    targets=["capability.auth"],
                    spec_root=spec_root,
                )
            finally:
                if env_prev is None:
                    os.environ.pop("SPECPLANE_PROVENANCE", None)
                else:
                    os.environ["SPECPLANE_PROVENANCE"] = env_prev

            snap_after = view._watch_snapshot(spec_root)
            self.assertNotEqual(snap_before, snap_after)

            payload, _errors = view.build_payload_safe(spec_root, watch=True)
            self.assertEqual(payload["provenance"]["total_events"], 1)
            self.assertEqual(payload["provenance"]["events"][0]["verb"], "retrieve")

            # Static export (full & scoped) MUST omit provenance completely
            for label, focus_ids in (("full", None), ("scoped", ["capability.auth"])):
                out_dir = repo / f"export_{label}"
                view.export_site(spec_root, out_dir, focus_ids=focus_ids)
                data = json.loads((out_dir / "data.json").read_text(encoding="utf-8"))
                self.assertTrue(data["provenance"]["omitted_in_export"])
                self.assertFalse(data["provenance"]["enabled"])
                self.assertEqual(data["provenance"]["events"], [])
                self.assertEqual(data["provenance"]["worktrees"], [])
                payload_js = (out_dir / "payload.js").read_text(encoding="utf-8")
                self.assertIn('"omitted_in_export": true', payload_js)

    def test_initkit_and_gitignore_ignore_provenance_log(self) -> None:
        repo_gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("**/.specplane/events.jsonl", repo_gitignore)
        self.assertIn("**/.specplane/events.meta.json", repo_gitignore)

        with tempfile.TemporaryDirectory() as td:
            dest = Path(td)
            rc, notes = initkit.init_kit(dest, initkit.default_kit_root())
            self.assertEqual(rc, 0)
            gi = (dest / ".gitignore").read_text(encoding="utf-8")
            self.assertIn("**/.specplane/events.jsonl", gi)
            self.assertIn("**/.specplane/events.meta.json", gi)
            joined = "\n".join(notes)
            self.assertIn("local provenance log: .specplane/events.jsonl", joined)
            self.assertIn("SPECPLANE_PROVENANCE=0", joined)

    def test_unreadable_sibling_worktree_is_skipped_on_oserror(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            main_repo = base / "repo-main"
            blocked_wt = base / "repo-wt-blocked"
            main_repo.mkdir()
            _build_fixture(main_repo)

            _write(
                main_repo / "specs" / "changes" / "chg_main_auth" / "proposal.yaml",
                """id: chg_main_auth
kind: evolve
status: open
opened: "2026-12-26"
promise_ids:
  - capability.auth
why: Evolve auth flow
""",
            )
            _write(
                main_repo / "specs" / "changes" / "chg_local_direct" / "proposal.yaml",
                """id: chg_local_direct
kind: fix
status: open
opened: "2026-12-26"
promise_ids:
  - capability.auth
why: Fix auth token edge case
""",
            )

            blocked_prefix = str(blocked_wt.resolve())
            orig_is_dir = Path.is_dir
            orig_is_file = Path.is_file

            def _is_blocked(p: Path) -> bool:
                s = str(p)
                raw_prefix = str(blocked_wt)
                return s == raw_prefix or s.startswith(raw_prefix + os.sep) or s == blocked_prefix or s.startswith(blocked_prefix + os.sep)

            def _guarded_is_dir(self: Path) -> bool:
                if _is_blocked(self):
                    raise PermissionError(errno.EPERM, "Operation not permitted", str(self))
                return orig_is_dir(self)

            def _guarded_is_file(self: Path) -> bool:
                if _is_blocked(self):
                    raise PermissionError(errno.EPERM, "Operation not permitted", str(self))
                return orig_is_file(self)

            fake_worktrees = [
                {"path": str(main_repo.resolve()), "name": main_repo.name, "branch": "main"},
                {"path": str(blocked_wt), "name": blocked_wt.name, "branch": "feat/blocked"},
            ]

            env_prev = os.environ.get("SPECPLANE_PROVENANCE")
            try:
                os.environ["SPECPLANE_PROVENANCE"] = "1"
                K.append_provenance_event(
                    main_repo,
                    verb="retrieve",
                    exit_code=0,
                    targets=["capability.auth"],
                    spec_root=main_repo / "specs",
                )
                with (
                    mock.patch.object(K, "list_git_worktrees", return_value=fake_worktrees),
                    mock.patch.object(view, "list_git_worktrees", return_value=fake_worktrees),
                    mock.patch.object(Path, "is_dir", _guarded_is_dir),
                    mock.patch.object(Path, "is_file", _guarded_is_file),
                ):
                    kernel = K.load_kernel(main_repo / "specs")
                    ch_auth = K.resolve_open_change(kernel, "chg_main_auth")
                    assert ch_auth is not None
                    overlaps = K.detect_blast_overlaps(kernel, ch_auth, config_dir=main_repo)
                    by_id = {o["change_id"]: o for o in overlaps}
                    self.assertIn("chg_local_direct", by_id)

                    merged = K.read_provenance_events(main_repo, limit=50, include_worktrees=True)
                    self.assertEqual(merged["total_events"], 1)
                    self.assertEqual(merged["events"][0]["worktree"], main_repo.name)

                    self.assertIsNone(K._read_provenance_meta(blocked_wt / ".specplane" / "events.meta.json"))
                    self.assertEqual(K._count_nonempty_lines(blocked_wt / ".specplane" / "events.jsonl"), 0)
                    self.assertEqual(K._tail_nonempty_lines(blocked_wt / ".specplane" / "events.jsonl", 10), [])

                    payload, parse_errors = view.build_payload_safe(main_repo / "specs")
                    self.assertEqual(parse_errors, [])
                    self.assertEqual(payload["parse_errors"], [])
            finally:
                if env_prev is None:
                    os.environ.pop("SPECPLANE_PROVENANCE", None)
                else:
                    os.environ["SPECPLANE_PROVENANCE"] = env_prev

    def test_skills_parity_and_mcp_12_tools(self) -> None:
        a = (REPO_ROOT / ".agents" / "skills" / "specplane-implement" / "SKILL.md").read_text(encoding="utf-8")
        c = (REPO_ROOT / ".cursor" / "skills" / "specplane-implement" / "SKILL.md").read_text(encoding="utf-8")
        self.assertEqual(a, c)
        self.assertIn("Risk-tiered operating modes", a)
        self.assertIn("blast_overlaps:", a)
        self.assertIn("SPECPLANE_CALLER=agent_skill", a)
        self.assertNotIn("SPECPLANE_CALLER=cursor_skill", a)
        self.assertEqual(len(mcp_stdio.MCP_TOOLS), 12)


if __name__ == "__main__":
    unittest.main()
