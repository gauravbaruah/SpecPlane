"""Regression tests for Slice 2.5 zero-ops export distribution."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cli  # noqa: E402
import view  # noqa: E402

TINY_SAAS = REPO_ROOT / "examples" / "tiny-saas" / "specs"


def _extract_embedded_payload(html_text: str) -> dict[str, object]:
    m = re.search(
        r"window\.SPECPLANE_VIEW\s*=\s*(\{.*\});\s*</script>",
        html_text,
        flags=re.DOTALL,
    )
    if not m:
        raise AssertionError("window.SPECPLANE_VIEW JSON block not found in single-file HTML")
    return json.loads(m.group(1))


class TestSlice25ExportDistribution(unittest.TestCase):
    def test_single_file_html_self_contained_and_folder_compat(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            html_out = tmp / "review.html"
            rc = cli.main([
                "view",
                "--spec-root",
                str(TINY_SAAS),
                "--export",
                str(html_out),
            ])
            self.assertEqual(rc, 0)
            self.assertTrue(html_out.is_file())
            html_text = html_out.read_text(encoding="utf-8")
            self.assertIn("<!doctype html>", html_text.lower())
            self.assertIn("<style>", html_text)
            self.assertIn("window.SPECPLANE_VIEW = ", html_text)
            self.assertNotIn('<link rel="stylesheet"', html_text)
            self.assertNotIn("<script src=", html_text)
            self.assertNotIn("@font-face", html_text)
            self.assertIn("mermaid", html_text.lower())
            self.assertIn("Copy embed", html_text)

            payload = _extract_embedded_payload(html_text)
            manifest = payload.get("export_manifest")
            self.assertIsInstance(manifest, dict)
            self.assertEqual(manifest["scope"], "full")  # type: ignore[index]
            self.assertGreater(len(payload.get("records", {})), 0)  # type: ignore[arg-type]

            # Directory export stays backward-compatible
            folder_out = tmp / "site"
            index_path = view.export_site(TINY_SAAS, folder_out, project_id="tiny-saas")
            self.assertEqual(index_path, (folder_out / "index.html").resolve())
            for expected in (
                "index.html",
                "app.js",
                "app.css",
                "payload.js",
                "data.json",
                "export_manifest.json",
            ):
                self.assertTrue((folder_out / expected).is_file(), expected)
            self.assertTrue((folder_out / "vendor" / "mermaid.min.js").is_file())

    def test_single_file_html_focus_and_exclude_adr_bodies(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            specs = tmp / "specs"
            shutil.copytree(TINY_SAAS, specs)
            # Ensure at least one ADR exists so --exclude-adr-bodies is exercised
            adr_dir = specs / "decisions"
            adr_dir.mkdir(parents=True, exist_ok=True)
            (adr_dir / "adr_0001_reset_ttl.md").write_text(
                "---\n"
                "id: adr.reset_ttl\n"
                "date: 2026-12-01\n"
                "status: accepted\n"
                "summary: Reset link TTL policy\n"
                "affected_spec_ids:\n"
                "  - capability.authentication\n"
                "---\n"
                "SECRET_ADR_BODY_SENTINEL\n",
                encoding="utf-8",
            )

            full_html = tmp / "full.html"
            view.export_site(specs, full_html, project_id="tiny-saas")
            full_payload = _extract_embedded_payload(full_html.read_text(encoding="utf-8"))
            full_count = len(full_payload["records"])  # type: ignore[arg-type]

            # Default focus depth is 1
            focused_html = tmp / "focused.html"
            view.export_site(
                specs,
                focused_html,
                project_id="tiny-saas",
                focus_ids=["capability.authentication"],
                exclude_adr_bodies=True,
            )
            focused_text = focused_html.read_text(encoding="utf-8")
            self.assertNotIn("SECRET_ADR_BODY_SENTINEL", focused_text)
            focused_payload = _extract_embedded_payload(focused_text)
            focused_manifest = focused_payload["export_manifest"]
            self.assertEqual(focused_manifest["scope"], "scoped")  # type: ignore[index]
            self.assertEqual(focused_manifest["focus_depth"], 1)  # type: ignore[index]
            self.assertTrue(focused_manifest["exclude_adr_bodies"])  # type: ignore[index]
            self.assertLess(len(focused_payload["records"]), full_count)  # type: ignore[arg-type]
            for dec in focused_payload.get("decisions", []):  # type: ignore[union-attr]
                self.assertTrue(dec.get("body_omitted"))
                self.assertEqual(dec.get("body"), "")

            # Explicit focus-depth 0 returns only the focused spec
            depth0_html = tmp / "depth0.html"
            view.export_site(
                specs,
                depth0_html,
                project_id="tiny-saas",
                focus_ids=["capability.authentication"],
                focus_depth=0,
            )
            d0_payload = _extract_embedded_payload(depth0_html.read_text(encoding="utf-8"))
            self.assertEqual(list(d0_payload["records"].keys()), ["capability.authentication"])  # type: ignore[union-attr]

    def test_single_file_html_privacy_and_script_escaping(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            specs = repo / "specs"
            shutil.copytree(TINY_SAAS, specs)

            # Inject XSS/script-breakout probe into a spec purpose
            auth_spec = specs / "capabilities" / "capability.authentication.yaml"
            auth_text = auth_spec.read_text(encoding="utf-8")
            breakout = "</script><script>alert(1)</script>"
            auth_spec.write_text(
                auth_text.replace(
                    "Prove identity, establish a session, and recover access",
                    f"Prove identity {breakout}",
                ),
                encoding="utf-8",
            )

            # Inject local provenance log containing a sentinel
            dot_sp = repo / ".specplane"
            dot_sp.mkdir(parents=True, exist_ok=True)
            (dot_sp / "events.jsonl").write_text(
                json.dumps({
                    "schema_version": 1,
                    "scope": "local",
                    "verb": "blast",
                    "ok": True,
                    "exit_code": 0,
                    "worktree": "SECRET_WORKTREE_SENTINEL",
                    "branch": "secret/branch-sentinel",
                    "change_id": "secret_change_sentinel",
                })
                + "\n",
                encoding="utf-8",
            )

            # Inject a sibling worktree overlap sentinel inside export payload
            payload, _errs = view.build_payload_safe(specs, "tiny-saas", watch=False)
            if payload.get("changes"):
                idiff = payload["changes"][0].setdefault("intent_diff", {})
                risks = idiff.setdefault("risks", {})
                risks["blast_overlaps"] = [
                    {
                        "source": "worktree",
                        "worktree": "SIBLING_WT_SENTINEL",
                        "branch": "feat/sibling-secret",
                        "change_id": "sibling_secret_change",
                        "overlap_kind": "direct",
                        "direct_ids": ["capability.billing"],
                        "indirect_ids": [],
                    }
                ]
            filtered, _manifest = view._filter_payload_for_export(payload)
            out_file = repo / "share.html"
            view.write_single_html(filtered, out_file)

            html_text = out_file.read_text(encoding="utf-8")
            self.assertNotIn("SECRET_WORKTREE_SENTINEL", html_text)
            self.assertNotIn("secret/branch-sentinel", html_text)
            self.assertNotIn("SIBLING_WT_SENTINEL", html_text)
            self.assertNotIn("feat/sibling-secret", html_text)
            self.assertNotIn("sibling_secret_change", html_text)
            self.assertNotIn(breakout, html_text)
            self.assertIn("\\u003c/script>", html_text)

            parsed = _extract_embedded_payload(html_text)
            purpose = parsed["records"]["capability.authentication"]["purpose"]  # type: ignore[index]
            self.assertIn(breakout, purpose)
            self.assertTrue(parsed["provenance"]["omitted_in_export"])  # type: ignore[index]
            self.assertEqual(parsed["provenance"]["events"], [])  # type: ignore[index]

    def test_public_export_deny_by_default_and_fail_closed(self) -> None:
        import io
        from contextlib import redirect_stderr
        import yaml

        def _set_meta_visibility(path: Path, level: str) -> None:
            doc = yaml.safe_load(path.read_text(encoding="utf-8"))
            doc["meta"]["visibility"] = level
            path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")

        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            specs = repo / "specs"
            shutil.copytree(TINY_SAAS, specs)
            # Mark ONLY capability.authentication as explicitly public
            _set_meta_visibility(specs / "capabilities" / "capability.authentication.yaml", "public")

            # CI warning when exporting without --public
            old_ci = os.environ.get("CI")
            os.environ["CI"] = "true"
            ci_err = io.StringIO()
            try:
                with redirect_stderr(ci_err):
                    rc_ci = cli.main([
                        "view",
                        "--spec-root",
                        str(specs),
                        "--config-dir",
                        str(repo),
                        "--export",
                        str(repo / "ci_local.html"),
                    ])
            finally:
                if old_ci is None:
                    os.environ.pop("CI", None)
                else:
                    os.environ["CI"] = old_ci
            self.assertEqual(rc_ci, 0)
            self.assertIn("without --public", ci_err.getvalue())

            # --public without export.public: true fails closed
            out_dir = repo / "site"
            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                rc = cli.main([
                    "view",
                    "--spec-root",
                    str(specs),
                    "--config-dir",
                    str(repo),
                    "--export",
                    str(out_dir),
                    "--public",
                ])
            self.assertEqual(rc, 2)
            self.assertIn('{"export": {"public": true}}', err_buf.getvalue())
            self.assertFalse(out_dir.exists())

            # With export.public: true, --public is DENY-BY-DEFAULT (Option A)
            (repo / "specplane.config.json").write_text(
                json.dumps({"specRoot": "specs", "export": {"public": True}}),
                encoding="utf-8",
            )
            rc_ok = cli.main([
                "view",
                "--spec-root",
                str(specs),
                "--config-dir",
                str(repo),
                "--export",
                str(out_dir),
                "--public",
            ])
            self.assertEqual(rc_ok, 0)
            manifest = json.loads((out_dir / "export_manifest.json").read_text(encoding="utf-8"))
            data = json.loads((out_dir / "data.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["export_policy"], "public")
            self.assertEqual(manifest["export_policy_version"], 1)
            self.assertEqual(manifest["visibility_default"], "deny")
            self.assertEqual(list(data["records"].keys()), ["capability.authentication"])
            self.assertGreater(manifest["excluded_visibility_count"], 0)
            self.assertNotIn("includes all specifications", manifest["disclosure_warning"])

            # --public combined with --include-internal fails closed
            err_buf2 = io.StringIO()
            with redirect_stderr(err_buf2):
                rc_bad = cli.main([
                    "view",
                    "--spec-root",
                    str(specs),
                    "--config-dir",
                    str(repo),
                    "--export",
                    str(repo / "bad.html"),
                    "--public",
                    "--include-internal",
                ])
            self.assertEqual(rc_bad, 2)
            self.assertIn("--include-internal", err_buf2.getvalue())

            # --public fails closed on invalid meta.visibility typo
            _set_meta_visibility(specs / "capabilities" / "capability.billing.yaml", "pirvate")
            err_buf3 = io.StringIO()
            with redirect_stderr(err_buf3):
                rc_typo = cli.main([
                    "view",
                    "--spec-root",
                    str(specs),
                    "--config-dir",
                    str(repo),
                    "--export",
                    str(repo / "typo.html"),
                    "--public",
                ])
            self.assertEqual(rc_typo, 2)
            self.assertIn("invalid meta.visibility", err_buf3.getvalue())
            _set_meta_visibility(specs / "capabilities" / "capability.billing.yaml", "public")

            # --public fails closed on YAML parse error
            (specs / "capabilities" / "broken.yaml").write_text(":\n  - [unclosed", encoding="utf-8")
            err_buf4 = io.StringIO()
            with redirect_stderr(err_buf4):
                rc_parse = cli.main([
                    "view",
                    "--spec-root",
                    str(specs),
                    "--config-dir",
                    str(repo),
                    "--export",
                    str(repo / "parse_err.html"),
                    "--public",
                ])
            self.assertEqual(rc_parse, 2)
            self.assertIn("YAML parse errors", err_buf4.getvalue())

    def test_whole_artifact_zero_leak_and_excluded_focus_rejected(self) -> None:
        import io
        from contextlib import redirect_stderr
        import yaml
        from kernel import structural_validate
        from validate import VISIBILITY_VALUES

        def _set_spec_visibility(path: Path, level: str) -> None:
            doc = yaml.safe_load(path.read_text(encoding="utf-8"))
            doc["meta"]["visibility"] = level
            path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")

        restricted_level = sorted(VISIBILITY_VALUES - {"internal", "public"})[0]

        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            specs = repo / "specs"
            shutil.copytree(TINY_SAAS, specs)

            # Mark capability.authentication internal (its sole child component.password_reset must cascade!)
            auth_path = specs / "capabilities" / "capability.authentication.yaml"
            _set_spec_visibility(auth_path, "internal")
            notif_path = specs / "capabilities" / "capability.notifications.yaml"
            _set_spec_visibility(notif_path, restricted_level)
            billing_path = specs / "capabilities" / "capability.billing.yaml"
            _set_spec_visibility(billing_path, "public")

            # Inject a mixed-visibility open change touching BOTH billing (public) and authentication (internal)
            mixed_chg = specs / "changes" / "mixed_auth_billing"
            mixed_chg.mkdir(parents=True, exist_ok=True)
            (mixed_chg / "proposal.yaml").write_text(
                "id: mixed_auth_billing\n"
                "kind: evolve\n"
                "status: in-flight\n"
                'opened: "2026-12-23"\n'
                "promise_ids:\n"
                "  - capability.billing\n"
                "  - capability.authentication\n"
                'why: "MIXED_CHANGE_SENTINEL_99"\n',
                encoding="utf-8",
            )
            (mixed_chg / "delta.yaml").write_text(
                "change_id: mixed_auth_billing\n"
                "kind: evolve\n"
                "ADDED: []\n"
                "MODIFIED:\n"
                "  - id: capability.billing\n"
                '    summary: "MIXED_DELTA_SENTINEL_99"\n'
                "REMOVED: []\n",
                encoding="utf-8",
            )

            # Inject a mixed-visibility ADR
            adr_dir = specs / "decisions"
            adr_dir.mkdir(parents=True, exist_ok=True)
            (adr_dir / "decision.mixed_session.md").write_text(
                "---\n"
                "id: decision.mixed_session\n"
                "date: 2026-12-20\n"
                "status: decided\n"
                'summary: "MIXED_ADR_SUMMARY_SENTINEL_99"\n'
                "affected_spec_ids:\n"
                "  - capability.billing\n"
                "  - capability.authentication\n"
                "---\n"
                "MIXED_ADR_BODY_SENTINEL_99\n",
                encoding="utf-8",
            )

            # Inject an authored diagram on billing that mentions capability.authentication
            bdoc = yaml.safe_load(billing_path.read_text(encoding="utf-8"))
            bdoc.setdefault("diagrams", []).append({
                "type": "flowchart",
                "title": "Hidden Link Diagram",
                "mermaid": "flowchart LR\n  capability.billing --> capability.authentication\n",
            })
            billing_path.write_text(yaml.safe_dump(bdoc, sort_keys=False), encoding="utf-8")

            report_ok = structural_validate(specs)
            self.assertEqual([f for f in report_ok.errors if f.rule == "meta-visibility"], [])

            # T01: Explicitly focusing an excluded spec MUST fail closed without echoing the ID
            err_focus = io.StringIO()
            with redirect_stderr(err_focus):
                rc_focus = cli.main([
                    "view",
                    "--spec-root",
                    str(specs),
                    "--config-dir",
                    str(repo),
                    "--export",
                    str(repo / "focus_excluded.html"),
                    "--focus",
                    "capability.authentication",
                ])
            self.assertEqual(rc_focus, 2)
            self.assertNotIn("capability.authentication", err_focus.getvalue())
            self.assertFalse((repo / "focus_excluded.html").exists())

            # T09 + T10: Scan COMPLETE serialized folder AND single-file HTML artifacts
            forbidden_needles = (
                "capability.authentication",
                "capability.notifications",
                "component.password_reset",
                "account_session",
                "mixed_auth_billing",
                "MIXED_CHANGE_SENTINEL_99",
                "MIXED_DELTA_SENTINEL_99",
                "MIXED_ADR_SUMMARY_SENTINEL_99",
                "MIXED_ADR_BODY_SENTINEL_99",
                "Hidden Link Diagram",
            )

            out_dir = repo / "local_dir"
            view.export_site(specs, out_dir, project_id="tiny-saas")
            manifest = json.loads((out_dir / "export_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["export_policy"], "local")
            self.assertEqual(manifest["export_policy_version"], 1)
            self.assertEqual(manifest["visibility_default"], "allow_unmarked")
            self.assertGreaterEqual(manifest["excluded_visibility_count"], 3)
            self.assertNotIn("includes all specifications", manifest["disclosure_warning"])
            for fname in ("data.json", "payload.js", "export_manifest.json"):
                blob = (out_dir / fname).read_text(encoding="utf-8")
                for needle in forbidden_needles:
                    self.assertNotIn(needle, blob, f"leaked {needle!r} in {fname}")

            out_html = repo / "local.html"
            view.export_site(specs, out_html, project_id="tiny-saas")
            html_blob = out_html.read_text(encoding="utf-8")
            for needle in forbidden_needles:
                self.assertNotIn(needle, html_blob, f"leaked {needle!r} in local.html")

            # --include-internal brings them back for authorized internal exports
            internal_html = repo / "internal.html"
            view.export_site(specs, internal_html, project_id="tiny-saas", include_internal=True)
            internal_payload = _extract_embedded_payload(internal_html.read_text(encoding="utf-8"))
            self.assertIn("capability.authentication", internal_payload["records"])  # type: ignore[operator]
            self.assertIn("capability.notifications", internal_payload["records"])  # type: ignore[operator]
            self.assertEqual(internal_payload["export_manifest"]["export_policy"], "internal")  # type: ignore[index]
            self.assertEqual(internal_payload["export_manifest"]["excluded_visibility_count"], 0)  # type: ignore[index]

    def test_meta_visibility_documented_in_kit_schema(self) -> None:
        canonical = (
            REPO_ROOT / "specplane" / "core_prompt" / "specplane_schema_prompt_v9.2.2.md"
        ).read_text(encoding="utf-8")
        shared_meta = (
            REPO_ROOT / "specplane" / "core_prompt" / "applicable" / "03-shared-meta.md"
        ).read_text(encoding="utf-8")
        for doc_text in (canonical, shared_meta):
            self.assertIn("visibility:", doc_text)
            self.assertIn("public | internal | private", doc_text)
            self.assertIn("data_classification", doc_text)

    def test_viewer_export_and_embed_wiring(self) -> None:
        js = (ROOT / "viewer" / "app.js").read_text(encoding="utf-8")
        css = (ROOT / "viewer" / "app.css").read_text(encoding="utf-8")
        py = (ROOT / "view.py").read_text(encoding="utf-8")

        for needle in (
            "downloadDiagramSvg",
            "downloadDiagramPng",
            "downloadGraphSvg",
            "downloadGraphPng",
            "serializeGraphToSvg",
            "appendSpecPlaneLogoSvg",
            "createSpecPlaneLogoEl",
            "Built with SpecPlane",
            "stripForeignObjectsToSvgText",
            "extractForeignObjectVisualLines",
            "Helvetica, Arial, sans-serif",
            "prepareExportSvg",
            "16000 / maxDim",
            "PNG 2×",
            "Copy embed",
            "buildEmbedSnippet",
            "isPublicWebOrigin",
            "omittedExport",
            "embed ? null : honesty(route)",
            "embed ? null : starAsk()",
            "embed-attribution",
            "https://specplane.dev",
        ):
            self.assertIn(needle, js, needle)

        self.assertNotIn("Caption: on", js)
        self.assertNotIn("Caption: off", js)
        self.assertNotIn("https://YOUR_HOST/index.html?embed=1", js)
        svg_fn = js.split("function exportSvgAsSvgFile", 1)[1].split("function exportSvgAsPngFile", 1)[0]
        self.assertIn("stripForeignObjectsToSvgText(prepared.svgNode, prepared.ink1, liveSvgEl)", svg_fn)

        for cls in (".diagram-action-btn", ".embed-copy-btn", ".embed-attribution"):
            self.assertIn(cls, css, cls)

        for forbidden in (
            "allowlisted",
            "caught",
            "corrected",
            "fetch(",
            "XMLHttpRequest",
            "sendBeacon",
            "WebSocket",
            "urllib",
        ):
            self.assertNotIn(forbidden, js, f"forbidden in app.js: {forbidden}")
            self.assertNotIn(forbidden, py, f"forbidden in view.py: {forbidden}")

    def test_docs_ci_github_pages_snippet(self) -> None:
        docs_ci = (REPO_ROOT / "docs" / "ci.md").read_text(encoding="utf-8")
        self.assertIn("actions/upload-pages-artifact@v3", docs_ci)
        self.assertIn("actions/deploy-pages@v4", docs_ci)
        self.assertIn("specplane view --spec-root specs --export site --public --exclude-adr-bodies", docs_ci)
        self.assertIn("pip install specplane==", docs_ci)
        self.assertIn('{"export": {"public": true}}', docs_ci)
        self.assertIn("deny-by-default", docs_ci)
        self.assertIn("GitHub Enterprise Cloud", docs_ci)
        self.assertIn("meta.visibility", docs_ci)
        self.assertIn("review.html", docs_ci)
        self.assertNotIn("pip install -e .", docs_ci)
        self.assertNotIn("CI checks at the intent level", docs_ci)


if __name__ == "__main__":
    unittest.main()
