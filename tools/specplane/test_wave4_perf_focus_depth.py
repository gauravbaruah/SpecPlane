"""Wave 4 follow-up tests: batched git provenance and --focus-depth export bounding."""

from __future__ import annotations

import json
import os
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

from specplane import kernel as sp_kernel
from specplane import view as sp_view
from specplane.cli import main as cli_main
from specplane.kernel import change_ledger, load_kernel


def _write_yaml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def _write_md(path: Path, fm: dict, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"---\n{yaml.safe_dump(fm, sort_keys=False).strip()}\n---\n\n{body.strip()}\n",
        encoding="utf-8",
    )


def _init_repo(repo: Path) -> Path:
    specs = repo / "specs"
    (specs / "capabilities").mkdir(parents=True, exist_ok=True)
    (specs / "containers").mkdir(parents=True, exist_ok=True)
    (specs / "components" / "api").mkdir(parents=True, exist_ok=True)
    (specs / "decisions").mkdir(parents=True, exist_ok=True)
    (repo / "specplane.config.json").write_text(
        json.dumps({"schema_version": "9.2.2"}) + "\n",
        encoding="utf-8",
    )
    return specs


def _cap(spec_id: str, realized_by: list[str] | None = None) -> dict:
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
        "flows": ["Primary flow"],
        "business_value": {"user_outcome": "Outcome", "objective": "Objective"},
        "constraints": {"legal": [], "security": [], "ux": [], "data_classification": "internal"},
        "changelog": [{"date": "2026-12-01", "author": "init", "summary": "Init", "breaking": False}],
    }
    if realized_by:
        doc["realized_by"] = {"components": realized_by}
    return doc


def _comp(spec_id: str, implements: list[str], *, internal_deps: list[str] | None = None, depended_on_by: list[str] | None = None) -> dict:
    doc: dict = {
        "meta": {
            "id": spec_id,
            "name": spec_id,
            "level": "component",
            "type": "service",
            "domain": "backend",
            "version": "1.0.0",
            "introduced_in": "1.0.0",
            "status": "active",
            "review_state": "unreviewed",
            "purpose": f"Purpose for {spec_id}",
            "last_updated": "2026-12-01",
        },
        "responsibilities": [f"Run {spec_id}"],
        "implements": implements,
        "changelog": [{"date": "2026-12-01", "author": "init", "summary": "Init", "breaking": False}],
    }
    impl: dict = {}
    if internal_deps:
        impl["dependencies"] = {"internal": internal_deps}
    if depended_on_by:
        impl["depended_on_by"] = {"components": depended_on_by}
    if impl:
        doc["implementation"] = impl
    return doc


def _git_commit(repo: Path, msg: str, iso_date: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_DATE": iso_date,
        "GIT_COMMITTER_DATE": iso_date,
    }
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", msg], cwd=repo, env=env, check=True)
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True
    ).stdout.strip()


class TestWave4PerfFocusDepth(unittest.TestCase):
    def test_batched_git_provenance_and_rename_parity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            specs = _init_repo(repo)
            _write_yaml(specs / "capabilities" / "capability.demo.yaml", _cap("capability.demo"))
            for i in range(5):
                _write_yaml(
                    specs / "changes" / "_archive" / f"static_pkt_{i}" / "proposal.yaml",
                    {
                        "id": f"static_pkt_{i}",
                        "kind": "evolve",
                        "status": "promoted",
                        "promoted_at": "2026-12-05",
                        "promise_ids": ["capability.demo"],
                        "why": f"Static packet {i}",
                    },
                )
            open_prop = specs / "changes" / "renamed_pkt" / "proposal.yaml"
            _write_yaml(
                open_prop,
                {
                    "id": "renamed_pkt",
                    "kind": "evolve",
                    "status": "open",
                    "promise_ids": ["capability.demo"],
                    "why": "Opened earlier then archived",
                },
            )

            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "Tester"], cwd=repo, check=True)
            _git_commit(repo, "open renamed_pkt on Dec 1", "2026-12-01T12:00:00Z")

            arch_dir = specs / "changes" / "_archive" / "renamed_pkt"
            arch_dir.mkdir(parents=True, exist_ok=True)
            _write_yaml(
                arch_dir / "proposal.yaml",
                {
                    "id": "renamed_pkt",
                    "kind": "evolve",
                    "status": "promoted",
                    "promoted_at": "2026-12-10",
                    "promise_ids": ["capability.demo"],
                    "why": "Opened earlier then archived",
                },
            )
            open_prop.unlink()
            open_prop.parent.rmdir()
            archive_sha = _git_commit(repo, "archive renamed_pkt on Dec 10", "2026-12-10T12:00:00Z")

            kernel = load_kernel(specs)
            git_calls: list[list[str]] = []
            orig_run = sp_kernel.subprocess.run

            def _counting_run(cmd, *args, **kwargs):
                if isinstance(cmd, (list, tuple)) and cmd and str(cmd[0]) == "git":
                    git_calls.append([str(c) for c in cmd])
                return orig_run(cmd, *args, **kwargs)

            with patch.object(sp_kernel.subprocess, "run", side_effect=_counting_run):
                ledger = change_ledger(kernel)

            # Across 6 packets, batched index uses at most 2 git subprocesses (rev-parse + log)
            self.assertLessEqual(len(git_calls), 2, git_calls)
            by_id = {r["change_id"]: r for r in ledger["rows"]}
            renamed = by_id["renamed_pkt"]
            self.assertEqual(renamed["opened"], "2026-12-01")
            self.assertEqual(renamed["opened_source"], "git_inferred")
            self.assertEqual(renamed["promoted_commit"], archive_sha)

    def test_build_payload_runs_change_ledger_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            specs = _init_repo(Path(tmp))
            _write_yaml(specs / "capabilities" / "capability.demo.yaml", _cap("capability.demo"))
            kernel = load_kernel(specs)
            calls = 0
            orig_ledger = sp_view.change_ledger

            def _wrapped(*args, **kwargs):
                nonlocal calls
                calls += 1
                return orig_ledger(*args, **kwargs)

            with patch.object(sp_view, "change_ledger", side_effect=_wrapped):
                payload = sp_view.build_payload(kernel)

            self.assertEqual(calls, 1)
            self.assertIn("timeline", payload)

    def test_focus_depth_bounding_and_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            specs = _init_repo(repo)
            _write_yaml(
                specs / "capabilities" / "capability.billing.yaml",
                _cap("capability.billing", realized_by=["component.billing_api"]),
            )
            _write_yaml(
                specs / "capabilities" / "capability.other.yaml",
                _cap("capability.other", realized_by=["component.other_api"]),
            )
            _write_yaml(
                specs / "components" / "api" / "component.billing_api.yaml",
                _comp("component.billing_api", ["capability.billing"], internal_deps=["component.shared_auth"]),
            )
            _write_yaml(
                specs / "components" / "api" / "component.other_api.yaml",
                _comp("component.other_api", ["capability.other"], internal_deps=["component.shared_auth"]),
            )
            _write_yaml(
                specs / "components" / "api" / "component.shared_auth.yaml",
                _comp("component.shared_auth", [], depended_on_by=["component.billing_api", "component.other_api"]),
            )
            _write_md(
                specs / "decisions" / "decision.other_choice.md",
                {
                    "id": "decision.other_choice",
                    "date": "2026-12-02",
                    "status": "decided",
                    "summary": "Sibling choice",
                    "affected_spec_ids": ["capability.other"],
                },
                "OTHER_SECRET_ADR",
            )

            # --focus with no --focus-depth defaults to depth 1 (scoped)
            default_focus_dir = repo / "out-default-focus"
            self.assertEqual(
                cli_main(
                    [
                        "view",
                        "--spec-root",
                        str(specs),
                        "--config-dir",
                        str(repo),
                        "--export",
                        str(default_focus_dir),
                        "--focus",
                        "capability.billing",
                    ]
                ),
                0,
            )
            default_focus_data = json.loads((default_focus_dir / "data.json").read_text(encoding="utf-8"))
            default_focus_manifest = json.loads(
                (default_focus_dir / "export_manifest.json").read_text(encoding="utf-8")
            )
            self.assertEqual(default_focus_manifest["focus_depth"], 1)
            self.assertEqual(
                set(default_focus_data["records"].keys()),
                {"capability.billing", "component.billing_api"},
            )
            self.assertNotIn("capability.other", default_focus_data["records"])

            # --focus-depth all pulls container + sibling via unbounded blast
            full_focus_dir = repo / "out-full-focus"
            self.assertEqual(
                cli_main(
                    [
                        "view",
                        "--spec-root",
                        str(specs),
                        "--config-dir",
                        str(repo),
                        "--export",
                        str(full_focus_dir),
                        "--focus",
                        "capability.billing",
                        "--focus-depth",
                        "all",
                    ]
                ),
                0,
            )
            full_focus_data = json.loads((full_focus_dir / "data.json").read_text(encoding="utf-8"))
            full_focus_manifest = json.loads(
                (full_focus_dir / "export_manifest.json").read_text(encoding="utf-8")
            )
            self.assertEqual(full_focus_manifest["focus_depth"], "all")
            self.assertIn("capability.other", full_focus_data["records"])

            # Depth 1 restricts to capability.billing (0) + component.billing_api (1)
            d1_dir = repo / "out-depth1"
            out = StringIO()
            with patch("sys.stdout", out):
                rc1 = cli_main(
                    [
                        "view",
                        "--spec-root",
                        str(specs),
                        "--config-dir",
                        str(repo),
                        "--export",
                        str(d1_dir),
                        "--focus",
                        "capability.billing",
                        "--focus-depth",
                        "1",
                        "--exclude-adr-bodies",
                    ]
                )
            self.assertEqual(rc1, 0)
            d1_data = json.loads((d1_dir / "data.json").read_text(encoding="utf-8"))
            d1_manifest = json.loads((d1_dir / "export_manifest.json").read_text(encoding="utf-8"))
            d1_payload_js = (d1_dir / "payload.js").read_text(encoding="utf-8")

            self.assertEqual(
                set(d1_data["records"].keys()),
                {"capability.billing", "component.billing_api"},
            )
            self.assertEqual(d1_manifest["focus_depth"], 1)
            self.assertNotIn("capability.other", d1_payload_js)
            self.assertNotIn("component.shared_auth", d1_payload_js)
            self.assertNotIn("OTHER_SECRET_ADR", d1_payload_js)

            # Depth 0 restricts to capability.billing only
            d0_dir = repo / "out-depth0"
            rc0 = cli_main(
                [
                    "view",
                    "--spec-root",
                    str(specs),
                    "--config-dir",
                    str(repo),
                    "--export",
                    str(d0_dir),
                    "--focus",
                    "capability.billing",
                    "--focus-depth",
                    "0",
                ]
            )
            self.assertEqual(rc0, 0)
            d0_data = json.loads((d0_dir / "data.json").read_text(encoding="utf-8"))
            self.assertEqual(set(d0_data["records"].keys()), {"capability.billing"})

            # Negative depth fails cleanly with non-zero exit code
            err = StringIO()
            with patch("sys.stderr", err):
                bad_rc = cli_main(
                    [
                        "view",
                        "--spec-root",
                        str(specs),
                        "--config-dir",
                        str(repo),
                        "--export",
                        str(repo / "out-bad"),
                        "--focus",
                        "capability.billing",
                        "--focus-depth",
                        "-1",
                    ]
                )
            self.assertNotEqual(bad_rc, 0)
            self.assertIn("--focus-depth must be >= 0", err.getvalue())


if __name__ == "__main__":
    unittest.main()
