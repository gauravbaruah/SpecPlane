"""Wave 4 pre-0.1.0a10 polish tests covering review findings 1-6."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from unittest.mock import patch

import yaml

TOOLS_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from specplane import view as sp_view
from specplane.kernel import load_kernel, promote_change
from specplane.validate import load_schema_version, validate
from specplane.view import export_site


def _write_yaml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def _write_md(path: Path, fm: dict, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"---\n{yaml.safe_dump(fm, sort_keys=False).strip()}\n---\n\n{body.strip()}\n",
        encoding="utf-8",
    )


def _cap(spec_id: str, *, status: str = "planned") -> dict:
    return {
        "meta": {
            "id": spec_id,
            "name": spec_id,
            "level": "capability",
            "version": "1.0.0",
            "introduced_in": "1.0.0",
            "status": status,
            "review_state": "unreviewed",
            "purpose": f"Purpose for {spec_id}",
            "last_updated": "2026-12-01",
            "owner": "platform",
        },
        "responsibilities": [f"Deliver {spec_id}"],
        "flows": ["Primary flow"],
        "business_value": {"user_outcome": "Outcome", "objective": "Objective"},
        "constraints": {"legal": [], "security": [], "ux": [], "data_classification": "internal"},
        "changelog": [
            {"date": "2026-12-01", "author": "init", "summary": "Init", "breaking": False}
        ],
    }


def _init_v922(repo: Path) -> Path:
    specs = repo / "specs"
    (specs / "capabilities").mkdir(parents=True, exist_ok=True)
    (specs / "decisions").mkdir(parents=True, exist_ok=True)
    (repo / "specplane.config.json").write_text(
        json.dumps({"version": 1, "schemaVersion": "9.2.2", "specRoot": "specs", "strictMode": False})
        + "\n",
        encoding="utf-8",
    )
    return specs


class TestWave4Polish(unittest.TestCase):
    def test_patch_scope_duplicate_entries_and_reserved_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            specs = _init_v922(repo)
            alpha_path = specs / "capabilities" / "capability.alpha.yaml"
            other_path = specs / "capabilities" / "capability.other.yaml"
            _write_yaml(alpha_path, _cap("capability.alpha", status="planned"))
            _write_yaml(other_path, _cap("capability.other", status="planned"))

            # 1) Patch target outside proposal.promise_ids must be rejected
            _write_yaml(
                specs / "changes" / "undeclared_patch" / "proposal.yaml",
                {
                    "id": "undeclared_patch",
                    "kind": "evolve",
                    "status": "open",
                    "opened": "2026-12-17",
                    "promise_ids": ["capability.alpha"],
                    "why": "Undeclared patch target check",
                },
            )
            _write_yaml(
                specs / "changes" / "undeclared_patch" / "delta.yaml",
                {
                    "change_id": "undeclared_patch",
                    "kind": "evolve",
                    "MODIFIED": [
                        {
                            "id": "capability.other",
                            "summary": "Sneak edit onto capability.other",
                            "patch": {"set_status": "active"},
                        }
                    ],
                },
            )
            before_other = other_path.read_text(encoding="utf-8")
            bad_scope = promote_change(load_kernel(specs), "undeclared_patch", today="2026-12-17", repo=repo)
            self.assertFalse(bad_scope["ok"], bad_scope)
            self.assertTrue(
                any("not declared in proposal.promise_ids" in p for p in bad_scope["problems"]),
                bad_scope,
            )
            self.assertEqual(other_path.read_text(encoding="utf-8"), before_other)

            # 2) Duplicate MODIFIED entries with overlapping writes must fail in preflight
            _write_yaml(
                specs / "changes" / "dup_conflict" / "proposal.yaml",
                {
                    "id": "dup_conflict",
                    "kind": "evolve",
                    "status": "open",
                    "opened": "2026-12-17",
                    "promise_ids": ["capability.alpha"],
                    "why": "Cross-entry conflict check",
                },
            )
            _write_yaml(
                specs / "changes" / "dup_conflict" / "delta.yaml",
                {
                    "change_id": "dup_conflict",
                    "kind": "evolve",
                    "MODIFIED": [
                        {
                            "id": "capability.alpha",
                            "summary": "First entry sets owner=a",
                            "patch": {"set": {"meta.owner": "team-a"}},
                        },
                        {
                            "id": "capability.alpha",
                            "summary": "Second entry overwrites owner=b",
                            "patch": {"set": {"meta.owner": "team-b"}},
                        },
                    ],
                },
            )
            dup_fail = promote_change(load_kernel(specs), "dup_conflict", today="2026-12-17", repo=repo)
            self.assertFalse(dup_fail["ok"], dup_fail)
            self.assertTrue(
                any("conflicting patch operations" in p for p in dup_fail["problems"]),
                dup_fail,
            )

            # 3) Reserved promote-managed fields in patch.set / patch.append must fail
            reserved_cases = [
                ("meta.version", {"set": {"meta.version": "9.9.9"}}),
                ("meta.id", {"set": {"meta.id": "capability.hijack"}}),
                ("meta.level", {"set": {"meta.level": "system"}}),
                ("meta.introduced_in", {"set": {"meta.introduced_in": "2.0.0"}}),
                ("meta.last_updated", {"set": {"meta.last_updated": "2099-01-01"}}),
                ("meta", {"set": {"meta": {"id": "x"}}}),
                ("changelog", {"append": {"changelog": [{"date": "2026-12-17", "summary": "fake"}]}}),
            ]
            for idx, (label, patch_doc) in enumerate(reserved_cases):
                slug = f"reserved_{idx}"
                _write_yaml(
                    specs / "changes" / slug / "proposal.yaml",
                    {
                        "id": slug,
                        "kind": "evolve",
                        "status": "open",
                        "opened": "2026-12-17",
                        "promise_ids": ["capability.alpha"],
                        "why": f"Reserved check for {label}",
                    },
                )
                _write_yaml(
                    specs / "changes" / slug / "delta.yaml",
                    {
                        "change_id": slug,
                        "kind": "evolve",
                        "MODIFIED": [
                            {"id": "capability.alpha", "summary": f"Try setting {label}", "patch": patch_doc}
                        ],
                    },
                )
                res = promote_change(load_kernel(specs), slug, today="2026-12-17", repo=repo)
                self.assertFalse(res["ok"], (label, res))
                self.assertTrue(
                    any("cannot modify reserved field" in p for p in res["problems"]),
                    (label, res),
                )

            # 4) Duplicate non-conflicting MODIFIED entries produce ONE changelog row and ONE version bump
            _write_yaml(
                specs / "changes" / "dup_clean" / "proposal.yaml",
                {
                    "id": "dup_clean",
                    "kind": "evolve",
                    "status": "open",
                    "opened": "2026-12-17",
                    "promise_ids": ["capability.alpha"],
                    "why": "Merge duplicate non-conflicting MODIFIED entries",
                },
            )
            _write_yaml(
                specs / "changes" / "dup_clean" / "delta.yaml",
                {
                    "change_id": "dup_clean",
                    "kind": "evolve",
                    "MODIFIED": [
                        {
                            "id": "capability.alpha",
                            "summary": "Activate alpha status",
                            "patch": {"set_status": "active"},
                        },
                        {
                            "id": "capability.alpha",
                            "summary": "Set alpha owner",
                            "patch": {"set": {"meta.owner": "growth"}},
                        },
                    ],
                },
            )
            before_alpha = alpha_path.read_text(encoding="utf-8")
            # Ensure earlier open changes don't interfere
            for cdir in list((specs / "changes").iterdir()):
                if cdir.name not in {"dup_clean", "_archive"}:
                    for p in cdir.glob("*"):
                        p.unlink()
                    cdir.rmdir()
            clean_res = promote_change(load_kernel(specs), "dup_clean", today="2026-12-17", repo=repo)
            self.assertTrue(clean_res["ok"], clean_res)
            alpha_after = yaml.safe_load(alpha_path.read_text(encoding="utf-8"))
            self.assertEqual(alpha_after["meta"]["version"], "1.0.1")
            self.assertEqual(alpha_after["meta"]["status"], "active")
            self.assertEqual(alpha_after["meta"]["owner"], "growth")
            dup_rows = [row for row in alpha_after["changelog"] if row.get("author") == "dup_clean"]
            self.assertEqual(len(dup_rows), 1, alpha_after["changelog"])
            self.assertIn("Activate alpha status", dup_rows[0]["summary"])
            self.assertIn("Set alpha owner", dup_rows[0]["summary"])
            self.assertNotEqual(alpha_path.read_text(encoding="utf-8"), before_alpha)

    def test_meta_status_enum_and_v922_configs(self) -> None:
        # Repo root and tiny-saas resolve cleanly at 9.2.2
        self.assertEqual(load_schema_version(REPO_ROOT / "specs"), (9, 2, 2))
        self.assertEqual(load_schema_version(REPO_ROOT / "examples" / "tiny-saas" / "specs"), (9, 2, 2))
        self.assertEqual(validate(REPO_ROOT / "specs").errors, [])
        self.assertEqual(validate(REPO_ROOT / "examples" / "tiny-saas" / "specs").errors, [])

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            specs = _init_v922(repo)
            _write_yaml(specs / "capabilities" / "capability.typo.yaml", _cap("capability.typo", status="acitve"))
            rep = validate(specs)
            self.assertTrue(any(f.rule == "meta-status" and "acitve" in f.message for f in rep.errors), rep.errors)

            # Fix status -> valid, then test patch.set_status / patch.set meta.status typo
            _write_yaml(specs / "capabilities" / "capability.typo.yaml", _cap("capability.typo", status="planned"))
            for slug, pdoc in [
                ("bad_set_status", {"set_status": "acitve"}),
                ("bad_set_nested", {"set": {"meta.status": "acitve"}}),
            ]:
                _write_yaml(
                    specs / "changes" / slug / "proposal.yaml",
                    {
                        "id": slug,
                        "kind": "evolve",
                        "status": "open",
                        "opened": "2026-12-17",
                        "promise_ids": ["capability.typo"],
                        "why": "Invalid status check",
                    },
                )
                _write_yaml(
                    specs / "changes" / slug / "delta.yaml",
                    {
                        "change_id": slug,
                        "kind": "evolve",
                        "MODIFIED": [{"id": "capability.typo", "summary": "Typo status", "patch": pdoc}],
                    },
                )
                res = promote_change(load_kernel(specs), slug, today="2026-12-17", repo=repo)
                self.assertFalse(res["ok"], res)
                self.assertTrue(any("acitve" in p for p in res["problems"]), res)

    def test_export_omits_local_activity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            specs = _init_v922(repo)
            _write_yaml(specs / "capabilities" / "capability.demo.yaml", _cap("capability.demo", status="active"))
            fake_activity = {
                "enabled": True,
                "lines": ["blast 2 · 2 ok", "Started as agent_cli"],
                "text": "blast 2 · 2 ok",
                "star": True,
                "remind": True,
                "star_url": "https://github.com/gauravbaruah/SpecPlane",
                "issue_url": "https://github.com/gauravbaruah/SpecPlane/issues/new",
            }
            out_dir = repo / "export-out"
            with patch.object(sp_view, "activity_summary", return_value=fake_activity):
                export_site(specs, out_dir)
            data = json.loads((out_dir / "data.json").read_text(encoding="utf-8"))
            payload_js = (out_dir / "payload.js").read_text(encoding="utf-8")
            self.assertFalse(data["activity"]["enabled"])
            self.assertFalse(data["activity"]["star"])
            self.assertFalse(data["activity"]["remind"])
            self.assertEqual(
                data["activity"]["lines"], ["Local command events are omitted from static exports."]
            )
            self.assertNotIn("blast 2 · 2 ok", payload_js)
            self.assertNotIn("agent_cli", payload_js)

    def test_rule38_superseded_by_and_chronology(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            specs = _init_v922(repo)
            _write_yaml(specs / "capabilities" / "capability.demo.yaml", _cap("capability.demo", status="active"))

            # 1) status: superseded without superseded_by must fail
            _write_md(
                specs / "decisions" / "decision.dangling.md",
                {
                    "id": "decision.dangling",
                    "date": "2026-12-01",
                    "status": "superseded",
                    "summary": "Missing replacement link",
                    "affected_spec_ids": ["capability.demo"],
                },
                "Dangling.",
            )
            rep1 = validate(specs)
            self.assertTrue(
                any("status 'superseded' without superseded_by" in f.message for f in rep1.errors),
                rep1.errors,
            )
            (specs / "decisions" / "decision.dangling.md").unlink()

            # 2) Same-day supersession passes cleanly
            _write_md(
                specs / "decisions" / "decision.old_same_day.md",
                {
                    "id": "decision.old_same_day",
                    "date": "2026-12-05",
                    "status": "superseded",
                    "summary": "Initial approach",
                    "affected_spec_ids": ["capability.demo"],
                    "superseded_by": ["decision.new_same_day"],
                },
                "Old.",
            )
            _write_md(
                specs / "decisions" / "decision.new_same_day.md",
                {
                    "id": "decision.new_same_day",
                    "date": "2026-12-05",
                    "status": "decided",
                    "summary": "Revised same-day approach",
                    "affected_spec_ids": ["capability.demo"],
                    "supersedes": ["decision.old_same_day"],
                },
                "New.",
            )
            self.assertEqual(validate(specs).errors, [])

            # 3) Chronological inversion (newer date superseded by older date) must fail
            _write_md(
                specs / "decisions" / "decision.new_same_day.md",
                {
                    "id": "decision.new_same_day",
                    "date": "2026-12-04",
                    "status": "decided",
                    "summary": "Backdated replacement",
                    "affected_spec_ids": ["capability.demo"],
                    "supersedes": ["decision.old_same_day"],
                },
                "Inverted date.",
            )
            rep3 = validate(specs)
            self.assertTrue(
                any("supersedes newer decision" in f.message for f in rep3.errors),
                rep3.errors,
            )


if __name__ == "__main__":
    unittest.main()
