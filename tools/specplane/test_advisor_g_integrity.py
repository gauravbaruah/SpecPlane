#!/usr/bin/env python3
"""Regression tests for Advisor G P1/P2 integrity fixes."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import kernel as K  # noqa: E402
import mcp_stdio  # noqa: E402
import view  # noqa: E402

GATE = ROOT / "ci_gate.py"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "user.email=test@example.com", "-c", "user.name=test", *args],
        cwd=cwd,
        text=True,
        capture_output=True,
        check=check,
    )


def _make_base_spec_repo(repo: Path) -> Path:
    specs = repo / "specs"
    _write(
        specs / "capabilities" / "capability.auth.yaml",
        """schemaVersion: 9.2.2
meta:
  id: capability.auth
  level: capability
  version: 1.0.0
  status: active
  introduced_in: "1.0.0"
  last_updated: "2026-01-01"
purpose: Authentication and password reset links
realized_by:
  components:
    - component.auth_service
changelog:
  - version: 1.0.0
    date: "2026-01-01"
    summary: Initial auth capability
""",
    )
    _write(
        specs / "components" / "api" / "component.auth_service.yaml",
        """schemaVersion: 9.2.2
meta:
  id: component.auth_service
  level: component
  version: 1.0.0
  status: active
  introduced_in: "1.0.0"
  last_updated: "2026-01-01"
purpose: Issues password reset tokens with TTL 60m
implements:
  - capability.auth
reset_ttl_minutes: 60
changelog:
  - version: 1.0.0
    date: "2026-01-01"
    summary: Initial auth service component
""",
    )
    return specs


def _make_change_ttl(
    specs: Path, slug: str, new_ttl: int, *, opened: str = "2026-12-22"
) -> None:
    folder = specs / "changes" / slug
    _write(
        folder / "proposal.yaml",
        f"""id: {slug}
kind: evolve
status: open
opened: "{opened}"
why: Adjust password reset link TTL to {new_ttl}m
promise_ids:
  - component.auth_service
""",
    )
    _write(
        folder / "delta.yaml",
        f"""MODIFIED:
  - id: component.auth_service
    summary: Set reset_ttl_minutes to {new_ttl}
    patch:
      set:
        reset_ttl_minutes: {new_ttl}
""",
    )
    _write(
        folder / "success.yaml",
        f"""change_id: {slug}
kind: evolve
sensors:
  - id: ttl_{new_ttl}
    must: reset ttl updated to {new_ttl}
    run:
      argv:
        - "{sys.executable}"
        - "-c"
        - "raise SystemExit(0)"
""",
    )


class TestAdvisorGIntegrity(unittest.TestCase):
    def test_historical_intent_diff_preserves_original_before_after_across_promotions(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory(prefix="sp-advg-hist-") as td:
            repo = Path(td)
            specs = _make_base_spec_repo(repo)
            _git(repo, "init")
            _git(repo, "add", "specs")
            _git(repo, "commit", "-m", "base ttl 60")

            # Promote A: 60 -> 15 (writes promotion_snapshot.json)
            _make_change_ttl(specs, "chg_ttl_15", 15)
            k1 = K.load_kernel(specs)
            res_a = K.promote_change(k1, "chg_ttl_15", today="2026-12-22", repo=repo)
            self.assertTrue(res_a["ok"], res_a)
            snap_a = specs / "changes" / "_archive" / "chg_ttl_15" / K.PROMOTION_SNAPSHOT_FILENAME
            self.assertTrue(snap_a.is_file())
            _git(repo, "add", "specs")
            _git(repo, "commit", "-m", "promote chg_ttl_15")
            commit_a = _git(repo, "rev-parse", "HEAD").stdout.strip()

            # Promote B: 15 -> 10
            _make_change_ttl(specs, "chg_ttl_10", 10)
            k2 = K.load_kernel(specs)
            res_b = K.promote_change(k2, "chg_ttl_10", today="2026-12-22", repo=repo)
            self.assertTrue(res_b["ok"], res_b)
            _git(repo, "add", "specs")
            _git(repo, "commit", "-m", "promote chg_ttl_10")

            # 1. Reopening A via snapshot MUST show 60 -> 15 (never 10 -> 15)
            k3 = K.load_kernel(specs)
            proj_snap = K.build_change_projection(k3, "chg_ttl_15", config_dir=repo)
            assert proj_snap is not None
            self.assertEqual(proj_snap["projection_mode"], "archived_snapshot")
            self.assertEqual(proj_snap["historical_fidelity"], "snapshot")
            fd_snap = proj_snap["diffs"][0]["field_diffs"][0]
            self.assertEqual(fd_snap["before"], 60)
            self.assertEqual(fd_snap["after"], 15)

            # 2. Removing snapshot falls back to git parent commit <commit_a>^ (still 60 -> 15)
            snap_a.unlink()
            k4 = K.load_kernel(specs)
            proj_git = K.build_change_projection(
                k4, "chg_ttl_15", config_dir=repo, promoted_commit=commit_a
            )
            assert proj_git is not None
            self.assertEqual(proj_git["projection_mode"], "archived_git")
            self.assertEqual(proj_git["historical_fidelity"], "git")
            fd_git = proj_git["diffs"][0]["field_diffs"][0]
            self.assertEqual(fd_git["before"], 60)
            self.assertEqual(fd_git["after"], 15)

            # 3. Without snapshot AND without git repo -> explicitly unavailable, NOT live spec (10)
            with tempfile.TemporaryDirectory(prefix="sp-advg-nogit-") as td2:
                nogit_repo = Path(td2)
                shutil.copytree(specs, nogit_repo / "specs")
                k_nogit = K.load_kernel(nogit_repo / "specs")
                proj_unavail = K.build_change_projection(
                    k_nogit, "chg_ttl_15", config_dir=nogit_repo
                )
                assert proj_unavail is not None
                self.assertEqual(proj_unavail["projection_mode"], "archived_unavailable")
                self.assertEqual(proj_unavail["historical_fidelity"], "unavailable")
                d0 = proj_unavail["diffs"][0]
                self.assertIsNone(d0["before"])
                self.assertTrue(d0["before_unavailable"])
                fd_u = d0["field_diffs"][0]
                self.assertIsNone(fd_u["before"])
                self.assertTrue(fd_u["before_unavailable"])
                self.assertEqual(fd_u["after"], 15)
                md = K.format_pr_summary(proj_unavail, fmt="md")
                self.assertIn("historical before unavailable", md)

    def test_mcp_provenance_records_failed_verification_outcomes(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sp-advg-mcp-") as td:
            repo = Path(td)
            specs = _make_base_spec_repo(repo)
            env_prev = os.environ.get("SPECPLANE_PROVENANCE")
            os.environ["SPECPLANE_PROVENANCE"] = "1"
            try:
                # 1. check_sync before any open change covers component.auth_service
                mcp_stdio.handle_message(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {
                            "name": "check_sync",
                            "arguments": {
                                "spec_root": str(specs),
                                "changed_ids": "component.auth_service",
                            },
                        },
                    }
                )
                _write(
                    specs / "changes" / "bad_run" / "proposal.yaml",
                    """id: bad_run
kind: fix
status: open
opened: "2026-12-22"
why: Failing sensor verification test
promise_ids:
  - component.auth_service
""",
                )
                _write(
                    specs / "changes" / "bad_run" / "success.yaml",
                    f"""change_id: bad_run
kind: fix
sensors:
  - id: fail_sensor
    must: exits non-zero
    run:
      argv:
        - "{sys.executable}"
        - "-c"
        - "raise SystemExit(1)"
""",
                )
                # Also add an invalid spec so validate fails
                _write(
                    specs / "capabilities" / "capability.broken.yaml",
                    """schemaVersion: 9.2.2
meta:
  id: capability.wrong_id
  level: capability
  version: 1.0.0
  status: active
purpose: Broken id mismatch
""",
                )
                mcp_stdio.handle_message(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {
                            "name": "run",
                            "arguments": {
                                "spec_root": str(specs),
                                "repo": str(repo),
                                "change": "bad_run",
                            },
                        },
                    }
                )
                mcp_stdio.handle_message(
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {
                            "name": "validate",
                            "arguments": {
                                "spec_root": str(specs),
                                "strict": True,
                            },
                        },
                    }
                )
            finally:
                if env_prev is None:
                    os.environ.pop("SPECPLANE_PROVENANCE", None)
                else:
                    os.environ["SPECPLANE_PROVENANCE"] = env_prev

            log_path = repo / K.PROVENANCE_LOG_REL
            rows = [
                json.loads(line)
                for line in log_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            by_verb = {r["verb"]: r for r in rows}

            # check_sync with an uncovered component returns domain failure
            self.assertFalse(by_verb["check_sync"]["ok"])
            self.assertEqual(by_verb["check_sync"]["execution_status"], "completed")
            self.assertEqual(by_verb["check_sync"]["domain_outcome"], "fail")
            self.assertEqual(by_verb["check_sync"]["summary"]["coverage"], "fail")

            # run with failing sensor records fail=1 and ok=False
            self.assertFalse(by_verb["run"]["ok"])
            self.assertEqual(by_verb["run"]["domain_outcome"], "fail")
            self.assertEqual(by_verb["run"]["summary"]["fail"], 1)

            # validate with broken spec records errors>0 and ok=False
            self.assertFalse(by_verb["validate"]["ok"])
            self.assertEqual(by_verb["validate"]["domain_outcome"], "fail")
            self.assertGreater(by_verb["validate"]["summary"]["errors"], 0)

            # MCP tool catalog remains exact 12 tools
            self.assertEqual(len(mcp_stdio.MCP_TOOLS), 12)

    def test_cross_worktree_overlap_uses_peer_worktree_graph_and_proposed_edges(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory(prefix="sp-advg-wt-") as td:
            root = Path(td)
            main_repo = root / "wt_main"
            wt_peer = root / "wt_peer"
            main_repo.mkdir()
            specs = main_repo / "specs"
            _write(
                specs / "capabilities" / "capability.auth.yaml",
                """schemaVersion: 9.2.2
meta:
  id: capability.auth
  level: capability
  version: 1.0.0
  status: active
purpose: Auth capability
realized_by:
  components: [component.auth_svc]
""",
            )
            _write(
                specs / "components" / "api" / "component.auth_svc.yaml",
                """schemaVersion: 9.2.2
meta:
  id: component.auth_svc
  level: component
  version: 1.0.0
  status: active
purpose: Auth service
implements: [capability.auth]
""",
            )
            _write(
                specs / "capabilities" / "capability.billing.yaml",
                """schemaVersion: 9.2.2
meta:
  id: capability.billing
  level: capability
  version: 1.0.0
  status: active
purpose: Billing capability
realized_by:
  components: [component.billing_svc]
""",
            )
            _write(
                specs / "components" / "api" / "component.billing_svc.yaml",
                """schemaVersion: 9.2.2
meta:
  id: component.billing_svc
  level: component
  version: 1.0.0
  status: active
purpose: Billing service
implements: [capability.billing]
""",
            )
            _git(main_repo, "init")
            _git(main_repo, "add", "specs")
            _git(main_repo, "commit", "-m", "disjoint base")
            _git(main_repo, "worktree", "add", "-b", "feat/divergent", str(wt_peer))

            # Main worktree open change touches auth only (no edge to billing on main!)
            _write(
                main_repo / "specs" / "changes" / "chg_auth" / "proposal.yaml",
                """id: chg_auth
kind: fix
status: open
opened: "2026-12-22"
promise_ids: [component.auth_svc]
why: Update auth logic
""",
            )

            # Peer worktree has a GENUINELY DIVERGENT LIVE GRAPH adding auth_svc -> billing_svc
            _write(
                wt_peer / "specs" / "components" / "api" / "component.billing_svc.yaml",
                """schemaVersion: 9.2.2
meta:
  id: component.billing_svc
  level: component
  version: 1.0.0
  status: active
purpose: Billing service now depends on auth
implements: [capability.billing]
implementation:
  dependencies:
    internal: [component.auth_svc]
""",
            )
            _write(
                wt_peer / "specs" / "changes" / "chg_billing_wt" / "proposal.yaml",
                """id: chg_billing_wt
kind: evolve
status: open
opened: "2026-12-22"
promise_ids: [component.billing_svc]
why: Billing relies on auth in peer worktree
""",
            )

            kernel = K.load_kernel(specs)
            ch_auth = K.resolve_open_change(kernel, "chg_auth")
            assert ch_auth is not None
            overlaps = K.detect_blast_overlaps(kernel, ch_auth, config_dir=main_repo)
            by_id = {o["change_id"]: o for o in overlaps}
            self.assertIn("chg_billing_wt", by_id)
            self.assertEqual(by_id["chg_billing_wt"]["source"], "worktree")
            self.assertEqual(by_id["chg_billing_wt"]["overlap_kind"], "indirect")
            self.assertIn("component.auth_svc", by_id["chg_billing_wt"]["indirect_ids"])

            # Also verify proposed edge inside a local delta.yaml triggers indirect overlap
            _write(
                main_repo / "specs" / "changes" / "chg_local_proposed" / "proposal.yaml",
                """id: chg_local_proposed
kind: evolve
status: open
opened: "2026-12-22"
promise_ids: [component.billing_svc]
why: Propose dependency on auth_svc
""",
            )
            _write(
                main_repo / "specs" / "changes" / "chg_local_proposed" / "delta.yaml",
                """MODIFIED:
  - id: component.billing_svc
    summary: Add dependency on component.auth_svc
    patch:
      append:
        implementation.dependencies.internal:
          - component.auth_svc
""",
            )
            k2 = K.load_kernel(specs)
            ch_auth2 = K.resolve_open_change(k2, "chg_auth")
            assert ch_auth2 is not None
            overlaps2 = K.detect_blast_overlaps(k2, ch_auth2, config_dir=main_repo)
            by_id2 = {o["change_id"]: o for o in overlaps2}
            self.assertIn("chg_local_proposed", by_id2)
            self.assertEqual(by_id2["chg_local_proposed"]["overlap_kind"], "indirect")
            self.assertIn("component.auth_svc", by_id2["chg_local_proposed"]["indirect_ids"])

    def test_static_export_strips_worktree_metadata_and_sentinel_strings(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sp-advg-exp-") as td:
            root = Path(td)
            main_repo = root / "wt_main_SENTINEL_WT"
            wt_peer = root / "wt_peer_SECRET_WORKTREE_99"
            main_repo.mkdir()
            specs = _make_base_spec_repo(main_repo)
            _git(main_repo, "init")
            _git(main_repo, "add", "specs")
            _git(main_repo, "commit", "-m", "base")
            _git(main_repo, "worktree", "add", "-b", "feat/SECRET_BRANCH_99", str(wt_peer))

            _write(
                specs / "changes" / "chg_main" / "proposal.yaml",
                """id: chg_main
kind: fix
status: open
opened: "2026-12-22"
promise_ids: [component.auth_service]
why: Local change
""",
            )
            _write(
                wt_peer / "specs" / "changes" / "chg_peer_SECRET_CHANGE_99" / "proposal.yaml",
                """id: chg_peer_SECRET_CHANGE_99
kind: fix
status: open
opened: "2026-12-22"
promise_ids: [component.auth_service]
why: Peer worktree change
""",
            )

            # Confirm live payload DOES see the sibling worktree overlap
            live_payload, _ = view.build_payload_safe(specs, watch=False)
            live_ch = next(c for c in live_payload["changes"] if c["id"] == "chg_main")
            live_ov = live_ch["intent_diff"]["risks"]["blast_overlaps"]
            self.assertTrue(any(o.get("change_id") == "chg_peer_SECRET_CHANGE_99" for o in live_ov))

            sentinels = (
                "wt_peer_SECRET_WORKTREE_99",
                "SECRET_BRANCH_99",
                "chg_peer_SECRET_CHANGE_99",
                "wt_main_SENTINEL_WT",
            )
            for label, focus_ids in (("full", None), ("scoped", ["component.auth_service"])):
                out_dir = root / f"export_{label}"
                view.export_site(specs, out_dir, focus_ids=focus_ids)
                data_txt = (out_dir / "data.json").read_text(encoding="utf-8")
                payload_txt = (out_dir / "payload.js").read_text(encoding="utf-8")
                for token in sentinels:
                    self.assertNotIn(token, data_txt, f"sentinel {token} leaked in {label} data.json")
                    self.assertNotIn(token, payload_txt, f"sentinel {token} leaked in {label} payload.js")

    def test_ci_gate_rejects_mixed_impact_pr_with_no_spec_impact_trailer(self) -> None:
        tiny = REPO / "examples" / "tiny-saas"
        # 1. Mixed-impact 2-commit PR: commit 1 has trailer, commit 2 edits mapped source
        with tempfile.TemporaryDirectory(prefix="sp-advg-ci1-") as td:
            repo = Path(td)
            shutil.copytree(tiny / "specs", repo / "specs")
            shutil.copytree(tiny / "src", repo / "src")
            shutil.copy(tiny / "specplane.config.json", repo / "specplane.config.json")
            _git(repo, "init")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "base")
            base_sha = _git(repo, "rev-parse", "HEAD").stdout.strip()

            _write(repo / "README.md", "docs tweak\n")
            _git(repo, "add", "README.md")
            _git(repo, "commit", "-m", "docs\n\nSpecPlane-No-Spec-Impact: readme typo")

            auth_py = repo / "src" / "auth.py"
            auth_py.write_text(auth_py.read_text(encoding="utf-8").replace("60", "15", 1), encoding="utf-8")
            _git(repo, "add", "src/auth.py")
            _git(repo, "commit", "-m", "change auth ttl without spec")

            proc = subprocess.run(
                [
                    sys.executable,
                    str(GATE),
                    "--repo",
                    str(repo),
                    "--base",
                    base_sha,
                    "--spec-root",
                    str(repo / "specs"),
                    "--apply-diff",
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("mixed-impact PR", proc.stdout)
            self.assertIn("coverage: fail", proc.stdout)

        # 2. Single commit with trailer modifying live spec YAML MUST fail closed
        with tempfile.TemporaryDirectory(prefix="sp-advg-ci2-") as td:
            repo = Path(td)
            shutil.copytree(tiny / "specs", repo / "specs")
            shutil.copytree(tiny / "src", repo / "src")
            shutil.copy(tiny / "specplane.config.json", repo / "specplane.config.json")
            _git(repo, "init")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "base")
            base_sha = _git(repo, "rev-parse", "HEAD").stdout.strip()

            spec_file = next((repo / "specs").rglob("component.password_reset.yaml"))
            spec_file.write_text(spec_file.read_text(encoding="utf-8") + "\n", encoding="utf-8")
            _git(repo, "add", str(spec_file))
            _git(repo, "commit", "-m", "spec edit\n\nSpecPlane-No-Spec-Impact: oops")

            proc = subprocess.run(
                [
                    sys.executable,
                    str(GATE),
                    "--repo",
                    str(repo),
                    "--base",
                    base_sha,
                    "--spec-root",
                    str(repo / "specs"),
                    "--apply-diff",
                ],
                cwd=repo,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("PR modifies specifications or change packets", proc.stderr)

    def test_concurrent_provenance_writers_maintain_exact_count_and_valid_jsonl(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sp-advg-conc-") as td:
            repo = Path(td)
            specs = _make_base_spec_repo(repo)
            worker_code = (
                "import sys; from pathlib import Path; "
                f"sys.path.insert(0, {str(ROOT)!r}); "
                "import kernel as K; "
                "repo = Path(sys.argv[1]); sr = Path(sys.argv[2]); "
                "ok = K.append_provenance_event(repo, verb='retrieve', exit_code=0, targets=['capability.auth'], spec_root=sr); "
                "raise SystemExit(0 if ok else 1)"
            )
            env = {**os.environ, "SPECPLANE_PROVENANCE": "1"}
            procs = [
                subprocess.Popen(
                    [sys.executable, "-c", worker_code, str(repo), str(specs)],
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                for _ in range(20)
            ]
            for p in procs:
                _out, _err = p.communicate(timeout=15)
                self.assertEqual(p.returncode, 0)

            log_path = repo / K.PROVENANCE_LOG_REL
            meta_path = repo / K.PROVENANCE_META_REL
            lines = [ln for ln in log_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
            self.assertEqual(len(lines), 20)
            for ln in lines:
                parsed = json.loads(ln)
                self.assertEqual(parsed["verb"], "retrieve")
                self.assertTrue(parsed["ok"])
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            self.assertEqual(meta["count"], 20)
            self.assertEqual(meta["size"], log_path.stat().st_size)

    def test_tail_nonempty_lines_reverse_seek_handles_large_log_fast(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sp-advg-tail-") as td:
            log_path = Path(td) / "events.jsonl"
            total = 50_000
            with log_path.open("w", encoding="utf-8") as fh:
                for i in range(total):
                    fh.write(f'{{"seq":{i},"verb":"retrieve"}}\n')
            t0 = time.perf_counter()
            tail = K._tail_nonempty_lines(log_path, 200)
            elapsed = time.perf_counter() - t0
            self.assertEqual(len(tail), 200)
            self.assertEqual(json.loads(tail[0])["seq"], total - 200)
            self.assertEqual(json.loads(tail[-1])["seq"], total - 1)
            self.assertLess(elapsed, 1.0)


if __name__ == "__main__":
    unittest.main()
