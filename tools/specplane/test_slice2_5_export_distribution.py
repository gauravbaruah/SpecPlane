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

    def test_viewer_export_and_embed_wiring(self) -> None:
        js = (ROOT / "viewer" / "app.js").read_text(encoding="utf-8")
        css = (ROOT / "viewer" / "app.css").read_text(encoding="utf-8")
        py = (ROOT / "view.py").read_text(encoding="utf-8")

        for needle in (
            "downloadDiagramSvg",
            "downloadDiagramPng",
            "stripForeignObjectsToSvgText",
            "prepareExportSvg",
            "16000 / maxDim",
            "Caption: on",
            "Caption: off",
            "PNG 2×",
            "Copy embed",
            "buildEmbedSnippet",
            "embed-attribution",
            "Built with ",
            "https://specplane.dev",
        ):
            self.assertIn(needle, js, needle)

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
        self.assertIn("specplane view --spec-root specs --export site", docs_ci)
        self.assertIn("review.html", docs_ci)
        self.assertNotIn("pip install -e .", docs_ci)
        self.assertNotIn("CI checks at the intent level", docs_ci)


if __name__ == "__main__":
    unittest.main()
