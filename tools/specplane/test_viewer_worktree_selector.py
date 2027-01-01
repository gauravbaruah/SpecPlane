"""Tests for single-server Worktree & Branch Selector in specplane view."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import kernel as K  # noqa: E402
import view  # noqa: E402


def _write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
    )


def _init_spec_repo(repo: Path) -> None:
    _write(
        repo / "specs" / "system" / "system.demo.yaml",
        """schemaVersion: 9.2.2
meta:
  id: system.demo
  level: system
  version: 1.0.0
  status: active
purpose: Demo system
""",
    )
    _write(
        repo / "specs" / "capabilities" / "capability.auth.yaml",
        """schemaVersion: 9.2.2
meta:
  id: capability.auth
  level: capability
  version: 1.0.0
  status: active
purpose: Authentication capability
""",
    )
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@specplane.dev")
    _git(repo, "config", "user.name", "SpecPlane Test")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "baseline")


def _dispatch_get(handler_cls: type, req_path: str) -> tuple[int, str]:
    wbuf = io.BytesIO()
    inst = handler_cls.__new__(handler_cls)
    inst.path = req_path
    inst.request_version = "HTTP/1.1"
    inst.requestline = f"GET {req_path} HTTP/1.1"
    inst.command = "GET"
    inst.headers = {}
    inst.wfile = wbuf
    inst.rfile = io.BytesIO()
    inst._headers_buffer = []
    inst.do_GET()
    raw = wbuf.getvalue().decode("utf-8")
    head, _, body = raw.partition("\r\n\r\n")
    status_line = head.splitlines()[0] if head else ""
    parts = status_line.split()
    status = int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else 0
    return status, body


def _dispatch_get_json(handler_cls: type, req_path: str) -> tuple[int, dict]:
    status, body = _dispatch_get(handler_cls, req_path)
    return status, json.loads(body) if body else {}


class TestViewerWorktreeSelector(unittest.TestCase):
    def test_server_worktree_and_branch_endpoints_and_allowlist(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            main_repo = base / "repo-main"
            wt_decisions = base / "repo-wt-decisions"
            out = base / "out"
            main_repo.mkdir()
            _init_spec_repo(main_repo)

            # Create an unchecked-out local branch with an extra capability
            _git(main_repo, "checkout", "-b", "feat/snapshot-only")
            _write(
                main_repo / "specs" / "capabilities" / "capability.billing.yaml",
                """schemaVersion: 9.2.2
meta:
  id: capability.billing
  level: capability
  version: 1.0.0
  status: active
purpose: Billing snapshot capability
""",
            )
            _git(main_repo, "add", "-A")
            _git(main_repo, "commit", "-m", "add billing on snapshot branch")
            _git(main_repo, "checkout", "main")

            # Add sibling worktree with an open change
            _git(main_repo, "worktree", "add", "-b", "feat/decisions", str(wt_decisions))
            _write(
                wt_decisions / "specs" / "changes" / "chg_wt_decisions" / "proposal.yaml",
                """id: chg_wt_decisions
kind: evolve
status: open
opened: "2027-01-01"
promise_ids:
  - capability.auth
why: Update decision flow in sibling worktree
""",
            )
            _git(wt_decisions, "add", "-A")
            _git(wt_decisions, "commit", "-m", "open change in wt-decisions")

            httpd, watcher = view.create_server(
                out,
                spec_root=main_repo / "specs",
                port=0,
                watch=False,
            )
            handler_cls = httpd.RequestHandlerClass
            try:
                status, targets = _dispatch_get_json(handler_cls, "/targets.json")
                self.assertEqual(status, 200)
                wt_by_id = {w["id"]: w for w in targets["worktrees"]}
                self.assertIn(main_repo.name, wt_by_id)
                self.assertIn(wt_decisions.name, wt_by_id)
                self.assertEqual(wt_by_id[main_repo.name]["open_changes"], 0)
                self.assertEqual(wt_by_id[wt_decisions.name]["open_changes"], 1)
                for wt in targets["worktrees"]:
                    self.assertNotIn("path", wt)
                br_names = [b["name"] for b in targets["branches"]]
                self.assertIn("feat/snapshot-only", br_names)
                self.assertNotIn("main", br_names)
                self.assertNotIn("feat/decisions", br_names)

                status, main_payload = _dispatch_get_json(handler_cls, "/payload.json")
                self.assertEqual(status, 200)
                self.assertTrue(main_payload["context"]["live_server"])
                self.assertEqual(main_payload["context"]["mode"], "worktree")
                self.assertEqual(main_payload["context"]["worktree"], main_repo.name)
                self.assertNotIn("capability.billing", main_payload["records"])

                status, wt_payload = _dispatch_get_json(handler_cls, f"/payload.json?wt={wt_decisions.name}")
                self.assertEqual(status, 200)
                self.assertEqual(wt_payload["context"]["branch"], "feat/decisions")
                self.assertEqual(wt_payload["context"]["worktree"], wt_decisions.name)
                self.assertIn("chg_wt_decisions", [c["id"] for c in wt_payload["changes"]])

                status, ref_payload = _dispatch_get_json(handler_cls, "/payload.json?ref=feat/snapshot-only")
                self.assertEqual(status, 200)
                self.assertEqual(ref_payload["context"]["mode"], "snapshot")
                self.assertEqual(ref_payload["context"]["branch"], "feat/snapshot-only")
                self.assertEqual(ref_payload["context"]["ref"], "feat/snapshot-only")
                self.assertEqual(len(ref_payload["context"]["short_sha"]), 7)
                self.assertIn("capability.billing", ref_payload["records"])

                # JS payload endpoint (used by app.js without fetch)
                js_status, js_wt = _dispatch_get(handler_cls, f"/payload.js?wt={wt_decisions.name}")
                self.assertEqual(js_status, 200)
                self.assertTrue(js_wt.startswith("window.SPECPLANE_VIEW = "))
                self.assertIn("chg_wt_decisions", js_wt)

                js_ref_status, js_ref = _dispatch_get(handler_cls, "/payload.js?ref=feat%2Fsnapshot-only")
                self.assertEqual(js_ref_status, 200)
                self.assertTrue(js_ref.startswith("window.SPECPLANE_VIEW = "))
                self.assertIn("capability.billing", js_ref)

                js_bad_status, _ = _dispatch_get(handler_cls, "/payload.js?wt=../etc")
                self.assertEqual(js_bad_status, 404)

                # Read-only guarantee: no worktree mutated, main still on main
                self.assertEqual(_git(main_repo, "branch", "--show-current").stdout.strip(), "main")
                self.assertEqual(_git(main_repo, "status", "--porcelain").stdout.strip(), "")
                self.assertEqual(_git(wt_decisions, "status", "--porcelain").stdout.strip(), "")

                # Allowlist enforcement
                for bad_query in ("wt=../etc", "ref=--upload-pack=x", "wt=nonexistent"):
                    bad_status, _ = _dispatch_get_json(handler_cls, f"/payload.json?{bad_query}")
                    self.assertEqual(bad_status, 404, bad_query)
                combo_status, _ = _dispatch_get_json(handler_cls, "/payload.json?wt=a&ref=b")
                self.assertEqual(combo_status, 400)
            finally:
                if watcher is not None:
                    watcher.stop()
                httpd.server_close()

    def test_shared_viewer_hint_across_sibling_worktrees(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            main_repo = base / "repo-main"
            wt2 = base / "repo-wt-2"
            main_repo.mkdir()
            _init_spec_repo(main_repo)
            _git(main_repo, "worktree", "add", "-b", "feat/wt2", str(wt2))

            my_pid = os.getpid()
            K.write_viewer_hint(
                main_repo,
                url="http://127.0.0.1:10000/",
                port=10000,
                pid=my_pid,
                spec_root=main_repo / "specs",
            )
            link_main = K.resolve_viewer_review_link(
                main_repo,
                "chg_a",
                spec_root=main_repo / "specs",
            )
            self.assertTrue(link_main["running"])
            self.assertEqual(link_main["url"], "http://127.0.0.1:10000/?focus=chg_a&tab=change")

            link_wt2 = K.resolve_viewer_review_link(
                wt2,
                "chg_b",
                spec_root=wt2 / "specs",
            )
            self.assertTrue(link_wt2["running"])
            self.assertEqual(
                link_wt2["url"],
                f"http://127.0.0.1:10000/?wt={wt2.name}&focus=chg_b&tab=change",
            )

            K.remove_viewer_hint(main_repo, pid=my_pid)
            self.assertIsNone(K.read_active_viewer_hint(wt2, spec_root=wt2 / "specs"))

    def test_static_export_strips_worktree_and_branch_selector_context(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            main_repo = base / "repo-main"
            wt_secret = base / "SECRET_WT_SENTINEL"
            main_repo.mkdir()
            _init_spec_repo(main_repo)
            _git(main_repo, "checkout", "-b", "feat/SECRET_BRANCH_SENTINEL")
            _git(main_repo, "checkout", "main")
            _git(main_repo, "worktree", "add", "-b", "feat/wt-hidden", str(wt_secret))

            export_dir = base / "export_dir"
            view.export_site(main_repo / "specs", export_dir)
            data_text = (export_dir / "data.json").read_text(encoding="utf-8")
            payload_text = (export_dir / "payload.js").read_text(encoding="utf-8")
            data = json.loads(data_text)
            self.assertEqual(set(data["context"].keys()), {"spec_root", "branch", "watch"})
            self.assertFalse(data["context"]["watch"])
            for sentinel in ("SECRET_WT_SENTINEL", "SECRET_BRANCH_SENTINEL", "live_server"):
                self.assertNotIn(sentinel, data_text)
                self.assertNotIn(sentinel, payload_text)

            export_html = base / "export.html"
            view.export_site(main_repo / "specs", export_html)
            html_text = export_html.read_text(encoding="utf-8")
            for sentinel in ("SECRET_WT_SENTINEL", "SECRET_BRANCH_SENTINEL", '"live_server": true'):
                self.assertNotIn(sentinel, html_text)

    def test_viewer_ui_switcher_and_overlap_jump_wiring(self) -> None:
        app_js = (REPO_ROOT / "tools" / "specplane" / "viewer" / "app.js").read_text(encoding="utf-8")
        app_css = (REPO_ROOT / "tools" / "specplane" / "viewer" / "app.css").read_text(encoding="utf-8")
        for needle in ("wt-select", "switchTarget", "payload.js?", "overlap-jump", "has-switcher"):
            self.assertIn(needle, app_js)
        for needle in (".wt-select", ".snap-badge", ".overlap-jump", ".has-switcher"):
            self.assertIn(needle, app_css)


if __name__ == "__main__":
    unittest.main()
