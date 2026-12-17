#!/usr/bin/env python3
"""Viewer projects kernel payloads. It does not restyle inferred as live."""

from __future__ import annotations

import io
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("SPECPLANE_TELEMETRY", "0")

from cli import main as cli_main  # noqa: E402
from kernel import Change, change_ledger, list_gaps, load_kernel  # noqa: E402
from view import (  # noqa: E402
    DEFAULT_PORT,
    _delta,
    _opened,
    _viewer_sensors,
    build_payload,
    build_payload_safe,
    create_server,
    refresh_payload,
    write_site,
)
import view as view_mod  # noqa: E402

BILLING = ROOT / "testdata" / "impact_billing" / "specs"
INFERRED = ROOT / "testdata" / "inferred" / "specs"
ASSETS = ROOT / "viewer"
FORBIDDEN = (
    "no security impact",
    "no QA required",
    "No compliance impact",
    "No owner required",
)


class ViewerModelTests(unittest.TestCase):
    def setUp(self) -> None:
        self.kernel = load_kernel(BILLING)
        self.payload = build_payload(self.kernel)

    def test_inferred_is_not_live(self) -> None:
        payload = build_payload(load_kernel(INFERRED))
        rec = payload["records"]["capability.billing_checkout"]
        self.assertEqual(rec["bit"], "inferred")
        self.assertFalse(rec["live_slice"])
        self.assertFalse(rec["inferred_as_live"])
        self.assertEqual(rec["purpose"], "Customer completes paid checkout")
        self.assertIn("Accept payment and record the order", rec["responsibilities"])
        self.assertEqual(rec["path"], "capabilities/capability.billing_checkout.yaml")
        self.assertNotIn("sequence", rec["projections"])

    def test_affected_hops_are_distances(self) -> None:
        graph = self.payload["impacts"]["capability.billing"]
        root = [node for node in graph["affected"] if node["id"] == "capability.billing"][0]
        self.assertEqual(root["distance"], 0)
        self.assertTrue(root["direct"])
        worker = [node for node in graph["affected"] if node["id"] == "component.invoice_worker"][0]
        self.assertGreaterEqual(worker["distance"], 2)
        self.assertFalse(worker["direct"])
        self.assertTrue(worker["path"])

    def test_affected_path_comes_from_impact(self) -> None:
        graph = self.payload["impacts"]["capability.billing"]
        others = [node for node in graph["affected"] if node["id"] != "capability.billing"]
        self.assertTrue(others)
        for node in others:
            self.assertTrue(node["path"], node["id"])
            for step in node["path"]:
                self.assertIn("from", step)
                self.assertIn("relationship", step)
                self.assertIn("to", step)
                self.assertTrue(step["to"])

    def test_gaps_match_list_gaps(self) -> None:
        self.assertEqual(self.payload["gaps"], list_gaps(self.kernel))

    def test_diagrams_scroll_in_the_column(self) -> None:
        src = (ASSETS / "app.js").read_text(encoding="utf-8")
        css = (ASSETS / "app.css").read_text(encoding="utf-8")
        self.assertIn("diagram-frame", src)
        self.assertIn("mermaid.render", src)
        self.assertIn("View Mermaid source", src)
        self.assertIn("record(label)", src)
        self.assertNotIn("function parseFlow", src)
        self.assertNotIn("function parseSequence", src)
        self.assertNotIn("viewportCanvas", src)
        wheel = src.split("function releaseWheel", 1)[1].split("function sizeDiagram", 1)[0]
        self.assertIn("stopPropagation", wheel)
        self.assertIn("passive: true", wheel)
        self.assertNotIn("preventDefault", wheel)
        frame = css.split(".diagram-frame {", 1)[1].split("}", 1)[0]
        self.assertIn("overflow-x: auto", frame)
        self.assertIn("max-width: 100%", frame)
        self.assertIn("touch-action: auto", frame)
        self.assertNotIn("max-height", frame)
        self.assertIn("Expand", src)
        self.assertIn("inset: 5%", css)
        self.assertNotIn("requestFullscreen", src)
        self.assertNotIn("preventDefault", src.split("function toggleExpand", 1)[1].split("function expandable", 1)[0])
        scroll = css.split(".graph-frame {", 1)[1].split("}", 1)[0]
        self.assertIn("overflow-x: auto", scroll)
        self.assertIn("max-width: 100%", scroll)
        self.assertNotIn("max-height", scroll)
        self.assertIn("--card-min: 275px", css)
        self.assertIn("grid-auto-columns: var(--card-min)", css)
        self.assertNotIn("minmax(var(--card-min), 1fr)", css)
        self.assertNotIn("touch-action: none", css)

    def test_blast_hop_copy_is_in_the_viewer(self) -> None:
        src = (ASSETS / "app.js").read_text(encoding="utf-8")
        css = (ASSETS / "app.css").read_text(encoding="utf-8")
        self.assertIn("1 hop · direct", src)
        self.assertIn("Further", src)
        self.assertIn("select to expand", src)
        self.assertIn("+ hops", src)
        self.assertIn("terminal · not expanding", src)
        self.assertIn("A dotted curve is the hop the kernel recorded.", src)
        self.assertIn('rel === "promises"', src)
        self.assertIn(".graph.linked .edges path.promised", css)

    def test_no_negative_security_claim(self) -> None:
        blob = "\n".join(
            path.read_text(encoding="utf-8")
            for path in (
                ASSETS / "app.js",
                ASSETS / "app.css",
                ASSETS / "index.html",
                ROOT / "view.py",
            )
        )
        for phrase in FORBIDDEN:
            self.assertNotIn(phrase, blob)

    def test_projection_switcher(self) -> None:
        rec = self.payload["records"]["capability.billing"]
        self.assertIn("map", rec["projections"])
        self.assertIn("blast", rec["projections"])
        self.assertIn("layers", rec["projections"])
        self.assertIn("journey", rec["projections"])
        self.assertIn("diagrams", rec["projections"])
        self.assertNotIn("sequence", rec["projections"])
        self.assertNotIn("data", rec["projections"])
        self.assertEqual(rec["diagrams"][0]["type"], "sequence")
        self.assertEqual(rec["path"], "capabilities/capability.billing.yaml")
        graph = self.payload["impacts"]["capability.billing"]
        flow = next(
            item
            for item in graph["perspectives"]["product"]["items"]
            if item.get("flow_id") == "patient_payment"
        )
        self.assertEqual(flow["stages"], ["charge", "decline", "retry", "completed"])
        api = self.payload["records"]["component.billing_api"]
        self.assertIn("data", api["projections"])
        self.assertNotIn("diagrams", api["projections"])
        identity = self.payload["records"]["capability.identity"]
        self.assertNotIn("diagrams", identity["projections"])
        self.assertNotIn("data", identity["projections"])
        self.assertNotIn("sequence", identity["projections"])

    def test_design_time_change(self) -> None:
        change = next(item for item in self.payload["changes"] if item["id"] == "billing_retry")
        ledger_row = next(
            row for row in change_ledger(self.kernel)["rows"] if row["change_id"] == "billing_retry"
        )
        self.assertIn("capability.billing", change["promise_ids"])
        self.assertEqual(change["opened"], ledger_row["opened"])
        self.assertEqual(change["opened_source"], ledger_row["opened_source"])
        self.assertTrue(change["opened"])
        self.assertEqual(_opened("2026-09-25"), "2026-09-25")
        self.assertEqual(_opened(date(2026, 9, 25)), "2026-09-25")
        self.assertEqual(_opened(""), "")
        self.assertTrue(change["why"])
        self.assertEqual(change["delta"], {})
        self.assertEqual(change["state"], "in-flight")
        self.assertIn("blast", change["projections"])
        graph = self.payload["impacts"]["change:billing_retry"]
        promised = next(node for node in graph["affected"] if node["id"] == "capability.billing")
        self.assertTrue(promised["path"])

    def test_archived_folder_is_not_an_open_change(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "specs"
            shutil.copytree(BILLING, root)
            archive = root / "changes" / "_archive" / "old_retry"
            archive.mkdir(parents=True)
            (archive / "proposal.yaml").write_text(
                "id: old_retry\nkind: fix\nstatus: archived\n"
                "promise_ids:\n  - capability.billing\nwhy: Kept for the decision.\n",
                encoding="utf-8",
            )
            payload = build_payload(load_kernel(root))
            states = {item["id"]: item for item in payload["changes"]}
            self.assertEqual(states["billing_retry"]["state"], "in-flight")
            self.assertEqual(states["old_retry"]["state"], "archived")
            self.assertEqual(states["old_retry"]["folder"], "specs/changes/_archive/old_retry/")
            self.assertEqual(states["old_retry"]["why"], "Kept for the decision.")
            kernel = load_kernel(root)
            self.assertNotIn("old_retry", [change.path.name for change in kernel.changes])

    def test_site_is_local(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            write_site(self.payload, out)
            html = (out / "index.html").read_text(encoding="utf-8")
            script = (out / "app.js").read_text(encoding="utf-8")
            self.assertNotIn("cdn.", html + script)
            self.assertNotIn("http://", html)
            self.assertNotIn("https://", html)
            self.assertTrue((out / "vendor" / "mermaid.min.js").is_file())
            self.assertTrue((out / "fonts" / "schibsted-grotesk-400.woff2").is_file())
            self.assertTrue((out / "fonts" / "jetbrains-mono-500.woff2").is_file())
            self.assertTrue((out / "payload.js").read_text(encoding="utf-8").startswith("window.SPECPLANE_VIEW"))
            self.assertFalse((out / "logo.png").exists())
            self.assertNotIn("logo.png", script)
        server = (ROOT / "view.py").read_text(encoding="utf-8")
        self.assertIn('("127.0.0.1", 0)', server)
        self.assertNotIn("0.0.0.0", server)

    def test_payload_refreshes_when_spec_root_changes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "specs"
            shutil.copytree(BILLING, root)
            out = Path(tmp) / "view"
            write_site(build_payload(load_kernel(root)), out)
            aged = time.time() - 5
            os.utime(out / "payload.js", (aged, aged))
            self.assertNotIn("fresh_change", (out / "payload.js").read_text(encoding="utf-8"))
            folder = root / "changes" / "fresh_change"
            folder.mkdir()
            proposal = folder / "proposal.yaml"
            proposal.write_text(
                "id: fresh_change\nkind: evolve\nstatus: in-flight\n"
                "promise_ids:\n  - capability.billing\nwhy: A folder that appeared after generation.\n",
                encoding="utf-8",
            )
            self.assertTrue(refresh_payload(root, out))
            text = (out / "payload.js").read_text(encoding="utf-8")
            self.assertIn("fresh_change", text)
            self.assertFalse(refresh_payload(root, out))
            seen: dict[str, Path] = {}

            def fake_serve(
                site: Path,
                open_browser: bool,
                spec_root: Path | None = None,
                project_id: str | None = None,
                port: int = DEFAULT_PORT,
                watch: bool = True,
            ) -> int:
                seen["spec_root"] = spec_root
                seen["project_id"] = project_id
                seen["port"] = port
                seen["watch"] = watch
                return 0

            real_serve = view_mod.serve
            view_mod.serve = fake_serve
            try:
                code = cli_main([
                    "view",
                    "--spec-root",
                    str(root),
                    "--config-dir",
                    tmp,
                    "--out",
                    str(out),
                ])
            finally:
                view_mod.serve = real_serve
            self.assertEqual(code, 0)
            self.assertEqual(seen["spec_root"].resolve(), root.resolve())

    def test_delta_lines_keep_id_and_summary(self) -> None:
        mapped = _delta({
            "MODIFIED": [{
                "id": "capability.specplane_init",
                "summary": "Docs only.",
                "flows": [{"id": "init_product_repo"}],
            }],
        })
        self.assertEqual(mapped["MODIFIED"], [{"id": "capability.specplane_init", "text": "Docs only."}])
        grouped = _delta({"ADDED": {"kit": ["Validation rule 22"], "kernel": ["validate.py reports rule 22"]}})
        self.assertEqual(grouped["ADDED"], [
            {"group": "kit", "text": "Validation rule 22"},
            {"group": "kernel", "text": "validate.py reports rule 22"},
        ])
        self.assertEqual(_delta({"ADDED": ["plain sentence"]})["ADDED"], [{"text": "plain sentence"}])
        script = (ASSETS / "app.js").read_text(encoding="utf-8")
        self.assertIn("line.id ? idLink(line.id)", script)
        self.assertNotIn("{'id'", script)
        self.assertIn("What the change declares", script)
        self.assertIn("What SpecPlane checked", script)
        self.assertIn("What SpecPlane infers", script)
        self.assertIn("the repository is the source", script)
        self.assertIn('["claim", deltaClaim(key)]', script)
        self.assertIn("the live promise changes", script)
        self.assertNotIn('["op", key]', script)
        self.assertIn('["bound check", row.bound_check || "none · not_run"]', script)

    def test_viewer_sensor_rows_keep_id_promise_and_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "sample"
            folder.mkdir()
            (folder / "success.yaml").write_text(
                "sensors:\n"
                "  - id: offer_within_5m\n"
                "    promise: capability.waitlist\n"
                "    must: A cancelled slot is offered within 5 minutes\n"
                "  - id: nested_edit\n"
                "    promise: capability.specplane_check_sync\n"
                "    must: Editing a mapped file fails coverage\n"
                "    run:\n"
                "      unittest: tools.specplane.test_ci_gate.CiGateTests.test_one\n",
                encoding="utf-8",
            )
            change = Change("sample", "fix", "in-flight", [], folder, {})
            rows = _viewer_sensors(change)
        self.assertEqual(rows[0]["id"], "offer_within_5m")
        self.assertEqual(rows[0]["promise"], "capability.waitlist")
        self.assertEqual(rows[0]["bound_check"], "none · not_run")
        self.assertEqual(
            rows[1]["bound_check"],
            "tools.specplane.test_ci_gate.CiGateTests.test_one · not_run",
        )

    def test_source_history_and_trace_when_declared(self) -> None:
        rec = self.payload["records"]["capability.billing"]
        doc = self.kernel.by_id["capability.billing"]
        entry = doc.data["changelog"][0]
        shown = rec["history"]["changelog"][0]
        self.assertEqual(shown["date"], entry["date"])
        self.assertEqual(shown["summary"], entry["summary"])
        self.assertEqual(rec["history"]["version"], doc.meta["version"])
        targets = (doc.data.get("success_metrics") or {}).get("targets") or {}
        if targets:
            self.assertEqual([row["name"] for row in rec["trace"]["targets"]], list(targets))
        else:
            self.assertNotIn("trace", rec)
        src = (ASSETS / "app.js").read_text(encoding="utf-8")
        self.assertIn("Source & history", src)
        self.assertIn("Promise → realization", src)
        self.assertIn('"Changelog"', src)
        self.assertIn("derived_from is not represented", src)

    def test_definition_blocks_are_labeled(self) -> None:
        src = (ASSETS / "app.js").read_text(encoding="utf-8")
        css = (ASSETS / "app.css").read_text(encoding="utf-8")
        for label in (
            "Responsibilities",
            "Business value",
            "Constraints",
            "Success",
            "Roadmap",
            "Realized by",
            "Acceptance criteria",
        ):
            self.assertIn('"' + label + '"', src)
        self.assertNotIn('plural(items.length, "declared line")', src)
        self.assertIn(".blk-label", css)
        self.assertIn(".kv-line", css)
        self.assertIn("(reviewed ? \"●\" : \"○\")", src)
        self.assertIn("class: \"statusline\"", src)
        self.assertIn(".statusline .bit.inflight", css)
        self.assertIn(".statusline .rev.on", css)
        for head in ("Context", "Realized by", "Uses", "Serves & contained in"):
            self.assertIn('"' + head + '"', src)
        self.assertIn("system_context", src)
        self.assertIn("roadmap.depends_on", src)
        self.assertIn("is-current", src)
        self.assertIn("is-focus", src)
        self.assertIn(".node.is-current", css)
        self.assertIn("box-shadow: 0 0 0 2px var(--accent)", css)
        self.assertNotIn(".node.is-selected", css)
        self.assertIn("The same declared links placed on the 5C axis", src)
        self.assertIn("A stage is not matched to a handler.", src)
        self.assertIn("mapCurve(a, b)", src)
        self.assertIn("function mapCurve", src)
        self.assertIn('" C"', src)
        self.assertIn("data-edges", src)
        self.assertIn("data-key", src)
        self.assertIn(".graph.linked .edges path", css)
        self.assertIn("stroke: var(--ink-4)", css)
        self.assertIn("stroke-dasharray: 5 4", css)
        self.assertNotIn("#9a9ca2", src)
        self.assertNotIn("#9a9ca2", css)
        systems = [rec for rec in self.payload["records"].values() if rec.get("system_context")]
        self.assertTrue(systems)
        self.assertTrue(any(systems[0]["system_context"]))

    def test_about_projection_intro(self) -> None:
        script = (ASSETS / "app.js").read_text(encoding="utf-8")
        self.assertIn("About this projection", script)
        self.assertIn("Each node is here because one declared field names it.", script)
        self.assertIn("Only the promised ids are a claim.", script)
        self.assertIn("Capability is the value axis", script)
        self.assertNotIn("Select an id to see why it is on this map.", script)
        self.assertNotIn("Select an id to see why it is in this blast.", script)

    def test_navbar_names_the_system_and_branch(self) -> None:
        systems = [rid for rid, rec in self.payload["records"].items() if rec.get("level") == "system"]
        self.assertEqual(systems, ["system.payments"])
        self.assertEqual(self.payload["context"]["spec_root"], "specs")
        self.assertIsInstance(self.payload["context"]["branch"], str)
        src = (ASSETS / "app.js").read_text(encoding="utf-8")
        self.assertIn(" · read-only", src)
        self.assertIn('label: next === "dark" ? "Dark" : "Light"', src)
        self.assertIn("theme-btn", (ASSETS / "app.css").read_text(encoding="utf-8"))
        self.assertIn("In flight is not a filter: an id is in flight when an open change names it.", src)
        self.assertIn("In-flight", src)
        self.assertIn("Archived", src)
        self.assertIn("They are not open work.", src)
        self.assertIn("Inferred ids were recovered from code. They are explorable and stay marked until promoted.", src)
        self.assertIn("Replaced ids stay so history resolves. They are not part of the live model.", src)

    def test_design_system_tokens_are_local(self) -> None:
        css = (ASSETS / "app.css").read_text(encoding="utf-8")
        self.assertIn("Schibsted Grotesk", css)
        self.assertIn("JetBrains Mono", css)
        self.assertIn("--bg-surface: #fbfaf7", css)
        self.assertIn("--bg-surface: #18191c", css)
        self.assertIn("--warning: #9a5b00", css)
        self.assertIn("prefers-color-scheme: dark", css)
        self.assertIn(':root[data-theme="dark"]', css)
        self.assertIn(':root:not([data-theme="light"])', css)
        script = (ASSETS / "app.js").read_text(encoding="utf-8")
        self.assertIn("specplane-view-theme", script)
        self.assertIn('"light"', script)
        self.assertIn('"dark"', script)
        self.assertNotIn("fonts.googleapis.com", css)
        self.assertNotIn("cdn.", css)
        self.assertIn("padding-inline: 28px", css)
        self.assertIn("padding-inline: 16px", css)
        self.assertIn("minmax(420px, 5fr) minmax(0, 7fr)", css)
        self.assertIn("72ch", css)
        self.assertIn("overflow-wrap: anywhere", css)
        self.assertIn("minmax(0, 1fr)", css)
        self.assertIn("1100px", css)
        id_rule = css.split(".node .id {", 1)[1].split("}", 1)[0]
        self.assertNotIn("ellipsis", id_rule)
        self.assertIn(".node .line", css)
        self.assertNotIn("break-all", css)
        self.assertIn("[._/]", script)
        self.assertIn("Open ↓", script)
        self.assertIn("Close ↑", script)
        self.assertIn("← Live", script)
        self.assertIn("Why this is here", script)
        self.assertIn("declared here", script)
        self.assertIn("mermaid.render", script)
        self.assertIn("View Mermaid source", script)
        self.assertNotIn("function parseFlow", script)
        self.assertIn("not represented", script)
        self.assertIn("background: var(--bg-canvas)", css)
        self.assertIn("720px", css)
        self.assertIn("--bg-hover", css)
        self.assertTrue((ASSETS / "fonts" / "schibsted-grotesk-600.woff2").is_file())
        self.assertTrue((ASSETS / "fonts" / "jetbrains-mono-500.woff2").is_file())

    def test_cli_view_flags_port_and_watch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "specs"
            shutil.copytree(BILLING, root)
            out = Path(tmp) / "view"
            calls: list[dict] = []

            def fake_serve(
                site: Path,
                open_browser: bool,
                spec_root: Path | None = None,
                project_id: str | None = None,
                port: int = DEFAULT_PORT,
                watch: bool = True,
            ) -> int:
                calls.append({"port": port, "watch": watch, "open_browser": open_browser})
                return 0

            real_serve = view_mod.serve
            view_mod.serve = fake_serve
            try:
                self.assertEqual(cli_main(["view", "--spec-root", str(root), "--config-dir", tmp, "--out", str(out)]), 0)
                self.assertEqual(
                    cli_main(["view", "--spec-root", str(root), "--config-dir", tmp, "--out", str(out), "--port", "9123", "--no-watch"]),
                    0,
                )
                self.assertEqual(
                    cli_main(["view", "--spec-root", str(root), "--config-dir", tmp, "--out", str(out), "--port", "0", "--watch"]),
                    0,
                )
            finally:
                view_mod.serve = real_serve

            self.assertEqual(calls[0]["port"], 8765)
            self.assertTrue(calls[0]["watch"])
            self.assertEqual(calls[1]["port"], 9123)
            self.assertFalse(calls[1]["watch"])
            self.assertEqual(calls[2]["port"], 0)
            self.assertTrue(calls[2]["watch"])

    def test_server_port_fallback_and_ephemeral(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "specs"
            shutil.copytree(BILLING, root)
            out = Path(tmp) / "view"
            payload, _ = build_payload_safe(root, watch=False)
            write_site(payload, out)

            # Occupy a loopback port, then verify create_server falls back gracefully.
            blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            blocker.bind(("127.0.0.1", 0))
            blocker.listen(1)
            busy_port = blocker.getsockname()[1]
            try:
                httpd, watcher = create_server(out, spec_root=root, port=busy_port, watch=False, initial_payload=payload)
                try:
                    host, bound_port = httpd.server_address
                    self.assertEqual(host, "127.0.0.1")
                    self.assertNotEqual(bound_port, busy_port)
                    self.assertGreater(bound_port, 0)
                finally:
                    if watcher is not None:
                        watcher.stop()
                    httpd.server_close()
            finally:
                blocker.close()

            # Ephemeral --port 0 binds an available loopback port.
            httpd0, watcher0 = create_server(out, spec_root=root, port=0, watch=False, initial_payload=payload)
            try:
                host0, port0 = httpd0.server_address
                self.assertEqual(host0, "127.0.0.1")
                self.assertGreater(port0, 0)
            finally:
                if watcher0 is not None:
                    watcher0.stop()
                httpd0.server_close()

    def test_watch_sse_and_file_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "specs"
            shutil.copytree(BILLING, root)
            out = Path(tmp) / "view"
            payload, _ = build_payload_safe(root, watch=True)
            write_site(payload, out)

            httpd, watcher = create_server(
                out,
                spec_root=root,
                port=0,
                watch=True,
                initial_payload=payload,
                poll_interval=0.05,
                debounce_s=0.05,
            )
            assert watcher is not None
            try:
                v0 = watcher.version

                # 1) Add a new spec file -> background watcher detects & rebuilds.
                added = root / "capabilities" / "capability.live_watch_demo.yaml"
                added.write_text(
                    "meta:\n"
                    "  id: capability.live_watch_demo\n"
                    "  purpose: Live watch test capability\n"
                    "  level: capability\n"
                    "  version: '1.0.0'\n"
                    "  introduced_in: '1.0.0'\n"
                    "changelog:\n"
                    "  - date: '2026-12-03'\n"
                    "    author: test\n"
                    "    summary: init\n",
                    encoding="utf-8",
                )
                v1, has_err1 = watcher.wait_for_change(v0, timeout=3.0)
                self.assertGreater(v1, v0)
                self.assertFalse(has_err1)
                self.assertIn("capability.live_watch_demo", watcher.current_payload["records"])

                # 2) Touch .specplane/evidence/ -> watcher detects change.
                ev_dir = Path(tmp) / ".specplane" / "evidence"
                ev_dir.mkdir(parents=True, exist_ok=True)
                (ev_dir / "run_1.json").write_text('{"ok": true}\n', encoding="utf-8")
                v2, _ = watcher.wait_for_change(v1, timeout=3.0)
                self.assertGreater(v2, v1)

                # 3) Delete the added spec file -> watcher detects deletion.
                added.unlink()
                v3, _ = watcher.wait_for_change(v2, timeout=3.0)
                self.assertGreater(v3, v2)
                self.assertNotIn("capability.live_watch_demo", watcher.current_payload["records"])

                # 4) Verify HTTP handler /payload.json and /events SSE framing.
                def _make_handler(handler_cls: type, req_path: str) -> tuple[object, io.BytesIO]:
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
                    return inst, wbuf

                json_inst, json_buf = _make_handler(httpd.RequestHandlerClass, "/payload.json")
                json_inst.do_GET()
                json_raw = json_buf.getvalue().decode("utf-8")
                self.assertIn("200 OK", json_raw)
                self.assertIn("application/json", json_raw)
                body_str = json_raw.split("\r\n\r\n", 1)[1]
                parsed = json.loads(body_str)
                self.assertIn("capability.billing", parsed["records"])
                self.assertEqual(parsed["parse_errors"], [])

                # Stream /events in a worker thread, trigger a rebuild, then stop watcher.
                sse_inst, sse_buf = _make_handler(httpd.RequestHandlerClass, "/events")
                sse_thread = threading.Thread(target=sse_inst.do_GET, daemon=True)
                sse_thread.start()
                time.sleep(0.08)
                watcher.rebuild()
                time.sleep(0.08)
                watcher.stop()
                sse_thread.join(timeout=2.0)

                sse_text = sse_buf.getvalue().decode("utf-8")
                self.assertIn("200 OK", sse_text)
                self.assertIn("text/event-stream", sse_text)
                self.assertIn("event: connected", sse_text)
                self.assertIn("event: update", sse_text)
            finally:
                watcher.stop()
                httpd.server_close()

            # 5) Verify --no-watch disables /events (204) and sets context.watch = False.
            payload_nw, _ = build_payload_safe(root, watch=False)
            self.assertFalse(payload_nw["context"]["watch"])
            httpd_nw, watcher_nw = create_server(out, spec_root=root, port=0, watch=False, initial_payload=payload_nw)
            try:
                inst_nw, wbuf_nw = _make_handler(httpd_nw.RequestHandlerClass, "/events")
                inst_nw.do_GET()
                self.assertIn("204", wbuf_nw.getvalue().decode("utf-8"))
            finally:
                if watcher_nw is not None:
                    watcher_nw.stop()
                httpd_nw.server_close()

    def test_parse_error_resilience_mid_save_and_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "specs"
            shutil.copytree(BILLING, root)
            good_payload, good_errors = build_payload_safe(root, watch=True)
            self.assertEqual(good_errors, [])
            self.assertIn("capability.billing", good_payload["records"])

            # Introduce mid-save YAML syntax errors in both a live spec and a change folder.
            live_file = root / "capabilities" / "capability.billing.yaml"
            original_live = live_file.read_text(encoding="utf-8")
            live_file.write_text("meta:\n  id: [broken\n", encoding="utf-8")

            change_file = root / "changes" / "billing_retry" / "proposal.yaml"
            original_change = change_file.read_text(encoding="utf-8")
            change_file.write_text("id: [unclosed\n", encoding="utf-8")

            # With last_good: never crashes, preserves last good records, attaches parse_errors.
            fallback, errs = build_payload_safe(root, last_good=good_payload, watch=True)
            self.assertGreaterEqual(len(errs), 2)
            self.assertEqual(fallback["parse_errors"], errs)
            self.assertIn("capability.billing", fallback["records"])

            # Initial load failure (last_good=None): never crashes, returns partial payload + parse_errors.
            partial, errs_init = build_payload_safe(root, last_good=None, watch=True)
            self.assertGreaterEqual(len(errs_init), 2)
            self.assertEqual(partial["parse_errors"], errs_init)
            self.assertIsInstance(partial["records"], dict)

            # Fix both YAML files -> parse_errors clears automatically.
            live_file.write_text(original_live, encoding="utf-8")
            change_file.write_text(original_change, encoding="utf-8")
            recovered, errs_after = build_payload_safe(root, last_good=good_payload, watch=True)
            self.assertEqual(errs_after, [])
            self.assertEqual(recovered["parse_errors"], [])
            self.assertIn("capability.billing", recovered["records"])

            src = (ASSETS / "app.js").read_text(encoding="utf-8")
            css = (ASSETS / "app.css").read_text(encoding="utf-8")
            self.assertIn("parse-error-banner", src)
            self.assertIn("DATA.parse_errors", src)
            self.assertIn("new EventSource(\"/events\")", src)
            self.assertIn(".parse-error-banner", css)

    def test_global_search_5c_tabs_and_sortable_tables(self) -> None:
        rec = self.payload["records"]["component.billing_api"]
        self.assertEqual(rec["level"], "component")
        self.assertEqual(rec["type"], "service")
        self.assertIsInstance(rec["tags"], list)

        change = next(item for item in self.payload["changes"] if item["id"] == "billing_retry")
        self.assertIn("status", change)

        src = (ASSETS / "app.js").read_text(encoding="utf-8")
        css = (ASSETS / "app.css").read_text(encoding="utf-8")
        # 5C level tabs & global search with / shortcut
        for label in ('"All"', '"System"', '"Capabilities"', '"Containers"', '"Components"', '"Foundations"'):
            self.assertIn(label, src)
        self.assertIn("matchesRecordQuery", src)
        self.assertIn('ev.key === "/"', src)
        self.assertIn("focusSearch()", src)
        self.assertIn("level-tabs", src)
        self.assertIn("global-search", css)
        # Sortable & filterable Changes and History tables (newest-first default)
        self.assertIn('let changeSortKey = "date"', src)
        self.assertIn('let changeSortDir = "desc"', src)
        self.assertIn('let historySortKey = "date"', src)
        self.assertIn('let historySortDir = "desc"', src)
        self.assertIn("toggleChangeSort", src)
        self.assertIn("filter-select", src)
        self.assertIn("changelogTable", src)

    def test_authored_diagram_role_and_auto_projected_diagrams(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            specs = Path(tmp) / "specs"
            (specs / "capabilities").mkdir(parents=True)
            (specs / "containers").mkdir(parents=True)

            # 1) Authored diagram with diagram_role preserved, no auto-projected fallback added
            (specs / "containers" / "container.edge_api.yaml").write_text(
                "meta:\n"
                "  id: container.edge_api\n"
                "  name: Edge API\n"
                "  purpose: Serve external HTTP traffic\n"
                "  level: container\n"
                "  type: container\n"
                "  tags: [edge, http]\n"
                "  version: '1.0.0'\n"
                "  introduced_in: '1.0.0'\n"
                "changelog:\n"
                "  - date: '2026-12-03'\n"
                "    author: test\n"
                "    summary: init\n"
                "diagrams:\n"
                "  - type: flowchart\n"
                "    diagram_role: info_trust_boundary\n"
                "    title: Edge Trust Boundary\n"
                "    mermaid: |\n"
                "      flowchart LR\n"
                "        Client --> EdgeAPI\n",
                encoding="utf-8",
            )
            # 2) System with system_context.external_systems (no authored diagrams) -> auto-projected flowchart
            (specs / "system.acme.yaml").write_text(
                "meta:\n"
                "  id: system.acme\n"
                "  purpose: Acme platform\n"
                "  level: system\n"
                "  version: '1.0.0'\n"
                "  introduced_in: '1.0.0'\n"
                "changelog:\n"
                "  - date: '2026-12-03'\n"
                "    author: test\n"
                "    summary: init\n"
                "system_context:\n"
                "  actors: [customer]\n"
                "  external_systems:\n"
                "    - id: stripe_billing\n"
                "      name: Stripe Billing\n"
                "      failure_mode: fail_closed\n",
                encoding="utf-8",
            )
            # 3) Capability with structured flows + entities (no authored diagrams) -> auto-projected flowchart + stateDiagram-v2
            (specs / "capabilities" / "capability.invitations.yaml").write_text(
                "meta:\n"
                "  id: capability.invitations\n"
                "  name: Workspace Invitations\n"
                "  purpose: Invite members to a workspace\n"
                "  level: capability\n"
                "  tags: [onboarding, team]\n"
                "  version: '1.0.0'\n"
                "  introduced_in: '1.0.0'\n"
                "changelog:\n"
                "  - date: '2026-12-03'\n"
                "    author: test\n"
                "    summary: init\n"
                "flows:\n"
                "  - id: send_invite\n"
                "    goal: Send and accept workspace invitation\n"
                "    stages: [draft, send, accept]\n"
                "    outcomes:\n"
                "      success: member added\n"
                "entities:\n"
                "  - id: invitation\n"
                "    name: Workspace Invitation\n"
                "    states: [pending, accepted, revoked]\n"
                "    terminal_states: [accepted, revoked]\n"
                "    transitions:\n"
                "      - from: pending\n"
                "        to: accepted\n"
                "        trigger: accept\n"
                "      - from: pending\n"
                "        to: revoked\n"
                "        trigger: revoke\n",
                encoding="utf-8",
            )

            payload = build_payload(load_kernel(specs))

            # Authored diagram keeps diagram_role and is not auto_projected
            edge = payload["records"]["container.edge_api"]
            self.assertEqual(edge["name"], "Edge API")
            self.assertEqual(edge["tags"], ["edge", "http"])
            self.assertEqual(len(edge["diagrams"]), 1)
            self.assertEqual(edge["diagrams"][0]["diagram_role"], "info_trust_boundary")
            self.assertFalse(edge["diagrams"][0].get("auto_projected", False))

            # System auto-projected from external_systems
            acme = payload["records"]["system.acme"]
            self.assertIn("diagrams", acme["projections"])
            self.assertEqual(len(acme["diagrams"]), 1)
            self.assertTrue(acme["diagrams"][0]["auto_projected"])
            self.assertEqual(acme["diagrams"][0]["diagram_role"], "system_context")
            self.assertIn("flowchart LR", acme["diagrams"][0]["mermaid"])
            self.assertIn("Stripe Billing", acme["diagrams"][0]["mermaid"])

            # Capability auto-projected from structured flows + entities
            inv = payload["records"]["capability.invitations"]
            self.assertIn("diagrams", inv["projections"])
            self.assertEqual(len(inv["diagrams"]), 2)
            flow_diag = next(d for d in inv["diagrams"] if d["source"] == "flows")
            ent_diag = next(d for d in inv["diagrams"] if d["source"] == "entities")
            self.assertTrue(flow_diag["auto_projected"])
            self.assertIn("flowchart LR", flow_diag["mermaid"])
            self.assertIn("draft", flow_diag["mermaid"])
            self.assertTrue(ent_diag["auto_projected"])
            self.assertIn("stateDiagram-v2", ent_diag["mermaid"])
            self.assertIn("pending --> accepted : accept", ent_diag["mermaid"])
            self.assertIn("accepted --> [*]", ent_diag["mermaid"])

            src = (ASSETS / "app.js").read_text(encoding="utf-8")
            css = (ASSETS / "app.css").read_text(encoding="utf-8")
            self.assertIn("Auto-projected", src)
            self.assertIn("diagram.diagram_role", src)
            self.assertIn(".diag-badge.auto", css)
            self.assertIn(".diag-badge.role", css)


if __name__ == "__main__":
    unittest.main()
