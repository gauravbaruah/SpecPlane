"""Regression tests for Advisor C pre-0.1.0a11 hardening slice."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cli  # noqa: E402
import kernel as K  # noqa: E402
import telemetry  # noqa: E402
import view  # noqa: E402


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _copy_tiny_saas(dest: Path) -> Path:
    src = REPO_ROOT / "examples" / "tiny-saas"
    shutil.copytree(src / "specs", dest / "specs")
    return dest / "specs"


class TestAdvisorCHardening(unittest.TestCase):
    def test_tiny_saas_footer_typo_lands_in_review_not_governed(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            specs = _copy_tiny_saas(repo)

            # 1) Footer typo fix on component.notifier (indirectly blasts password_reset -> security_baseline & auth entity_seams)
            chg = specs / "changes" / "notifier_footer_typo"
            _write(
                chg / "proposal.yaml",
                """id: notifier_footer_typo
kind: fix
status: open
opened: "2026-12-22"
evidence_contract: required
promise_ids:
  - component.notifier
why: Fix typo in notification email footer
""",
            )
            _write(
                chg / "delta.yaml",
                """change_id: notifier_footer_typo
kind: fix
ADDED: []
MODIFIED:
  - id: component.notifier
    summary: Fix footer typo
REMOVED: []
""",
            )
            # Settled decision.md MUST NOT escalate to governed
            _write(
                chg / "decision.md",
                """---
id: decision.notifier_footer_typo
change_id: notifier_footer_typo
date: 2026-12-22
status: decided
summary: Keep footer text in template
---
Already decided.
""",
            )

            kernel = K.load_kernel(specs)
            proj = K.build_change_projection(kernel, "notifier_footer_typo", config_dir=repo)
            assert proj is not None
            self.assertEqual(proj["risk_tier"], "review")
            self.assertEqual(proj["review_prompt"]["tier"], "invite")
            # Nearby invariants/seams stay visible in risks for context
            self.assertTrue(proj["risks"]["foundation_invariants"])

            # 2) Open/proposed decision.md DOES escalate to governed
            _write(
                chg / "decision.md",
                """---
id: decision.notifier_footer_typo
change_id: notifier_footer_typo
date: 2026-12-22
status: proposed
summary: Open question on footer localization
---
Needs review.
""",
            )
            kernel = K.load_kernel(specs)
            proj_open = K.build_change_projection(kernel, "notifier_footer_typo", config_dir=repo)
            assert proj_open is not None
            self.assertEqual(proj_open["risk_tier"], "governed")
            self.assertIn("decision_checkpoint", proj_open["review_prompt"]["triggers"])

            # 3) Direct foundation touch / direct entity patch DOES escalate to governed
            direct_chg = specs / "changes" / "billing_entity_edit"
            _write(
                direct_chg / "proposal.yaml",
                """id: billing_entity_edit
kind: evolve
status: open
opened: "2026-12-22"
evidence_contract: required
promise_ids:
  - capability.billing
why: Add retention field to invoice entity
""",
            )
            _write(
                direct_chg / "delta.yaml",
                """change_id: billing_entity_edit
kind: evolve
ADDED: []
MODIFIED:
  - id: capability.billing
    summary: Update subscription_invoice entity
    patch:
      set:
        entities[subscription_invoice].retention: "7_years"
REMOVED: []
""",
            )
            kernel = K.load_kernel(specs)
            proj_ent = K.build_change_projection(kernel, "billing_entity_edit", config_dir=repo)
            assert proj_ent is not None
            self.assertEqual(proj_ent["risk_tier"], "governed")
            self.assertIn("entity_seams", proj_ent["review_prompt"]["triggers"])

    def test_keyed_list_item_diffs_drop_warnings_and_keyed_patch_paths(self) -> None:
        # 1) tiny-saas add_dunning uses flows[renewal_charge].stages / .information cleanly
        tiny_specs = REPO_ROOT / "examples" / "tiny-saas" / "specs"
        kernel = K.load_kernel(tiny_specs)
        proj = K.build_change_projection(kernel, "add_dunning", config_dir=tiny_specs.parent)
        assert proj is not None
        md = K.format_pr_summary(proj, fmt="md")
        self.assertIn("Send dunning email", md)
        self.assertIn("Retry deadline and dunning notice ID", md)
        self.assertIn("flows[renewal_charge].stages", md)

        # 2) Keyed patch path applies on promote and fails closed on missing key / overlap
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            specs = _copy_tiny_saas(repo)
            cap_path = specs / "capabilities" / "capability.billing.yaml"
            raw_doc = yaml.safe_load(cap_path.read_text(encoding="utf-8"))
            applied = K._apply_delta_patch(
                raw_doc,
                {
                    "append": {
                        "flows[renewal_charge].stages": [{"name": "Send dunning email"}],
                        "flows[renewal_charge].information": ["Retry deadline and dunning notice ID"],
                    }
                },
                "capability.billing",
            )
            self.assertEqual(applied, [])
            rc = next(f for f in raw_doc["flows"] if f["id"] == "renewal_charge")
            self.assertIn({"name": "Send dunning email"}, rc["stages"])
            self.assertIn("Retry deadline and dunning notice ID", rc["information"])

            # Missing keyed item fails closed
            bad_doc = yaml.safe_load(cap_path.read_text(encoding="utf-8"))
            missing_probs = K._apply_delta_patch(
                bad_doc,
                {"append": {"flows[nonexistent].stages": [{"name": "Nope"}]}},
                "capability.billing",
            )
            self.assertTrue(any("nonexistent" in p for p in missing_probs))

            # Overlapping set: flows + append: flows[renewal_charge].stages rejected
            overlap_probs = K._validate_delta_patch(
                {
                    "set": {"flows": []},
                    "append": {"flows[renewal_charge].stages": [{"name": "X"}]},
                },
                "capability.billing",
            )
            self.assertTrue(any("conflicting patch operations" in p for p in overlap_probs))

            # patch.set dropping existing keyed flow emits drop warning + readable item_diffs
            drop_chg = specs / "changes" / "drop_checkout_flow"
            _write(
                drop_chg / "proposal.yaml",
                """id: drop_checkout_flow
kind: evolve
status: open
opened: "2026-12-22"
evidence_contract: required
promise_ids:
  - capability.billing
why: Accidental flow omission
""",
            )
            _write(
                drop_chg / "delta.yaml",
                """change_id: drop_checkout_flow
kind: evolve
ADDED: []
MODIFIED:
  - id: capability.billing
    summary: Update renewal flow
    patch:
      set:
        flows:
          - id: renewal_charge
            name: "Renewal charge"
            stages:
              - name: "Invoice opens"
              - name: "Attempt charge"
              - name: "Record payment result"
              - name: "Send dunning email"
REMOVED: []
""",
            )
            k2 = K.load_kernel(specs)
            drop_proj = K.build_change_projection(k2, "drop_checkout_flow", config_dir=repo)
            assert drop_proj is not None
            all_drifts = drop_proj["risks"]["structural_drift_warnings"]
            self.assertTrue(any("drops existing item(s): checkout" in w for w in all_drifts))
            fdiffs = drop_proj["diffs"][0]["field_diffs"]
            self.assertIn("- checkout", fdiffs[0]["item_diffs"])
            self.assertIn('renewal_charge.stages: + "Send dunning email"', fdiffs[0]["item_diffs"])
            drop_res = K.promote_change(k2, "drop_checkout_flow", today="2026-12-22", repo=repo)
            self.assertFalse(drop_res["ok"])
            self.assertTrue(
                any("would drop existing item(s): checkout" in p for p in drop_res["problems"]),
                drop_res["problems"],
            )

    def test_dot_specplane_self_gitignore_on_upgrade_without_init(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            specs = _copy_tiny_saas(repo)
            # No root .gitignore — simulate an upgraded repo that didn't re-run init
            subprocess.run(["git", "-C", str(repo), "init", "-b", "main"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@specplane.dev"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True)

            # Write local artifacts across all entry points
            env_prev = os.environ.get("SPECPLANE_PROVENANCE")
            try:
                os.environ["SPECPLANE_PROVENANCE"] = "1"
                K.append_provenance_event(repo, verb="retrieve", exit_code=0, spec_root=specs)
                K.write_viewer_hint(repo, url="http://127.0.0.1:9999/", port=9999, pid=os.getpid(), spec_root=specs)
                telemetry.project_token(repo)
                k = K.load_kernel(specs)
                K.run_sensors(k, "add_dunning", repo=repo)
                view.write_site({"records": {}}, repo / ".specplane" / "view")
            finally:
                if env_prev is None:
                    os.environ.pop("SPECPLANE_PROVENANCE", None)
                else:
                    os.environ["SPECPLANE_PROVENANCE"] = env_prev

            gi = repo / ".specplane" / ".gitignore"
            self.assertTrue(gi.is_file())
            self.assertIn("*", gi.read_text(encoding="utf-8").splitlines())
            status = subprocess.run(
                ["git", "-C", str(repo), "status", "--porcelain"],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()
            self.assertEqual(status, "")

    def test_focus_default_depth_1_and_all_and_decoupled_provenance_and_help(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            specs = _copy_tiny_saas(repo)

            # 1) --export --focus without --focus-depth defaults to depth 1 (not 9/9)
            d_def = repo / "export_default"
            rc = cli.main(
                [
                    "view",
                    "--spec-root",
                    str(specs),
                    "--config-dir",
                    str(repo),
                    "--export",
                    str(d_def),
                    "--focus",
                    "capability.billing",
                ]
            )
            self.assertEqual(rc, 0)
            def_manifest = json.loads((d_def / "export_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(def_manifest["focus_depth"], 1)
            self.assertLess(def_manifest["counts"]["records"], 9)

            # --focus-depth all exports unbounded blast closure
            d_all = repo / "export_all"
            rc_all = cli.main(
                [
                    "view",
                    "--spec-root",
                    str(specs),
                    "--config-dir",
                    str(repo),
                    "--export",
                    str(d_all),
                    "--focus",
                    "capability.billing",
                    "--focus-depth",
                    "all",
                ]
            )
            self.assertEqual(rc_all, 0)
            all_manifest = json.loads((d_all / "export_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(all_manifest["focus_depth"], "all")
            self.assertGreaterEqual(all_manifest["counts"]["records"], def_manifest["counts"]["records"])

            # 2) usage disable (SPECPLANE_TELEMETRY=0) does NOT disable local provenance
            env_prev_tel = os.environ.get("SPECPLANE_TELEMETRY")
            env_prev_prov = os.environ.get("SPECPLANE_PROVENANCE")
            try:
                os.environ["SPECPLANE_TELEMETRY"] = "0"
                os.environ.pop("SPECPLANE_PROVENANCE", None)
                self.assertTrue(K.provenance_enabled())
                self.assertTrue(K.append_provenance_event(repo, verb="retrieve", exit_code=0, spec_root=specs))
                os.environ["SPECPLANE_PROVENANCE"] = "0"
                self.assertFalse(K.provenance_enabled())
            finally:
                if env_prev_tel is None:
                    os.environ.pop("SPECPLANE_TELEMETRY", None)
                else:
                    os.environ["SPECPLANE_TELEMETRY"] = env_prev_tel
                if env_prev_prov is None:
                    os.environ.pop("SPECPLANE_PROVENANCE", None)
                else:
                    os.environ["SPECPLANE_PROVENANCE"] = env_prev_prov

            # 3) --help lists pr-summary
            help_buf = io.StringIO()
            with contextlib.redirect_stdout(help_buf):
                with self.assertRaises(SystemExit) as ctx:
                    cli.main(["--help"])
            self.assertEqual(ctx.exception.code, 0)
            self.assertIn("pr-summary", help_buf.getvalue())

            # 4) CI workflow runs the 4 previously skipped suites + this hardening suite
            wf = (REPO_ROOT / ".github" / "workflows" / "specplane-toolkit.yml").read_text(encoding="utf-8")
            for suite in (
                "test_telemetry.py",
                "test_activity.py",
                "test_receipts.py",
                "test_effective_context.py",
                "test_advisor_c_hardening.py",
            ):
                self.assertIn(suite, wf)

    def test_skills_adr_and_provenance_guidance_parity(self) -> None:
        for skill in ("specplane-explain", "specplane-implement", "specplane-review"):
            a = (REPO_ROOT / ".agents" / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
            c = (REPO_ROOT / ".cursor" / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
            self.assertEqual(a, c, f"skill drift detected for {skill}")
            self.assertIn(".specplane/events.jsonl", a)
            if skill in ("specplane-explain", "specplane-review"):
                self.assertIn("timeline --decisions-only", a)
            else:
                self.assertIn("decisions:", a)
                self.assertIn("supersedes:", a)
                self.assertIn("open`/`proposed", a)


if __name__ == "__main__":
    unittest.main()
