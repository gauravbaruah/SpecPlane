#!/usr/bin/env python3
"""Thin MCP catalog + dispatch uses the same kernel as the CLI."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

os.environ.setdefault("SPECPLANE_TELEMETRY", "0")

import yaml

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from kernel import (  # noqa: E402
    build_context,
    check_sync,
    format_check_sync,
    format_context,
    format_retrieve,
    format_run,
    load_kernel,
    retrieve,
    run_sensors,
)
from mcp_stdio import (  # noqa: E402
    MCP_TOOLS,
    dispatch,
    handle_message,
    set_default_spec_root,
    tool_descriptors,
)
import telemetry  # noqa: E402

GOLDEN = ROOT / "testdata" / "golden" / "messy_auth" / "specs"
SCOPED = ROOT / "testdata" / "golden" / "scoped_coverage" / "specs"
CLI_PATH = ROOT / "cli.py"

EXPECTED_ANNOTATIONS: dict[str, dict[str, bool]] = {
    "retrieve": {
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
    "context": {
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
    "blast": {
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
    "impact": {
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
    "check_sync": {
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
    "validate": {
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
    "list_gaps": {
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
    "history": {
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
    "timeline": {
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
    "get_acceptance_criteria": {
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
    "run": {
        "readOnlyHint": False,
        "destructiveHint": True,
        "idempotentHint": False,
        "openWorldHint": True,
    },
    "record_evidence": {
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": False,
    },
}


def _encode_lsp(payload: dict[str, Any] | bytes) -> bytes:
    raw = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii") + raw


def _read_lsp_frame(stream: Any) -> tuple[int, bytes, dict[str, Any]]:
    headers: dict[str, str] = {}
    while True:
        line = stream.readline()
        if not line:
            raise EOFError("Unexpected EOF while reading LSP headers")
        if line in (b"\r\n", b"\n"):
            if headers:
                break
            continue
        key, _, value = line.decode("ascii").partition(":")
        headers[key.strip().lower()] = value.strip()
    length = int(headers["content-length"])
    buf = bytearray()
    while len(buf) < length:
        chunk = stream.read(length - len(buf))
        if not chunk:
            raise EOFError("Unexpected EOF while reading LSP body")
        buf.extend(chunk)
    raw = bytes(buf)
    return length, raw, json.loads(raw.decode("utf-8"))


def _read_ndjson_line(stream: Any) -> dict[str, Any]:
    line = stream.readline()
    if not line:
        raise EOFError("Unexpected EOF while reading NDJSON line")
    return json.loads(line.decode("utf-8"))


def _spawn_mcp(
    spec_root: Path,
    *,
    env_overrides: dict[str, str] | None = None,
    cwd: Path | None = None,
) -> subprocess.Popen[bytes]:
    env = os.environ.copy()
    env.setdefault("SPECPLANE_TELEMETRY", "0")
    if env_overrides:
        env.update(env_overrides)
    return subprocess.Popen(
        [sys.executable, str(CLI_PATH), "mcp", "--spec-root", str(spec_root)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=str(cwd) if cwd is not None else None,
        env=env,
    )


def _close_proc(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is None:
        proc.kill()
        proc.wait(timeout=5)
    for stream in (proc.stdin, proc.stdout, proc.stderr):
        if stream is not None and not stream.closed:
            stream.close()


class McpCatalogTests(unittest.TestCase):
    def test_catalog_lists_kernel_tools(self) -> None:
        self.assertEqual(
            MCP_TOOLS,
            (
                "retrieve",
                "context",
                "blast",
                "impact",
                "check_sync",
                "validate",
                "list_gaps",
                "history",
                "timeline",
                "run",
                "get_acceptance_criteria",
                "record_evidence",
            ),
        )
        names = [row["name"] for row in tool_descriptors()]
        self.assertEqual(names, list(MCP_TOOLS))
        self.assertIn("validate", names)
        self.assertIn("timeline", names)
        self.assertNotIn("promote", names)
        self.assertNotIn("accept", names)
        self.assertNotIn("infer", names)
        self.assertNotIn("specify", names)
        self.assertNotIn("implement", names)
        self.assertNotIn("reconcile", names)

    def test_tools_list_rpc(self) -> None:
        reply = handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert reply is not None
        names = [row["name"] for row in reply["result"]["tools"]]
        self.assertEqual(
            names,
            [
                "retrieve",
                "context",
                "blast",
                "impact",
                "check_sync",
                "validate",
                "list_gaps",
                "history",
                "timeline",
                "run",
                "get_acceptance_criteria",
                "record_evidence",
            ],
        )

    def test_tool_descriptions_schemas_and_annotations(self) -> None:
        descriptors = tool_descriptors()
        self.assertEqual(len(descriptors), 12)
        by_name = {row["name"]: row for row in descriptors}
        self.assertEqual(set(by_name), set(EXPECTED_ANNOTATIONS))

        for name, desc in by_name.items():
            text = desc.get("description", "")
            self.assertIsInstance(text, str, name)
            self.assertGreaterEqual(len(text.strip()), 20, f"{name} description too short: {text!r}")
            self.assertNotIn("SpecPlane kernel ", text, name)
            self.assertNotIn("(same function as the CLI)", text, name)

            schema = desc.get("inputSchema", {})
            props = schema.get("properties", {})
            self.assertIsInstance(props, dict, name)
            for prop_name, prop_schema in props.items():
                prop_desc = prop_schema.get("description", "")
                self.assertIsInstance(prop_desc, str, f"{name}.{prop_name}")
                self.assertTrue(
                    prop_desc.strip(),
                    f"{name}.{prop_name} missing non-empty description",
                )

            self.assertEqual(
                desc.get("annotations"),
                EXPECTED_ANNOTATIONS[name],
                f"{name} annotations mismatch",
            )

        self.assertIn("use context instead", by_name["retrieve"]["description"].lower())
        self.assertIn("use context instead of retrieve", by_name["context"]["description"].lower())
        self.assertIn("use impact instead", by_name["blast"]["description"].lower())
        self.assertIn("use blast instead", by_name["impact"]["description"].lower())

        run_props = by_name["run"]["inputSchema"]["properties"]
        self.assertIn("record", run_props)
        self.assertEqual(run_props["record"].get("type"), "boolean")
        self.assertIn("timeout_s", run_props)
        self.assertEqual(run_props["timeout_s"].get("type"), "number")

        check_sync_props = by_name["check_sync"]["inputSchema"]["properties"]
        self.assertIn("repo", check_sync_props)
        self.assertEqual(check_sync_props["repo"].get("type"), "string")

    def test_initialize_protocol_negotiation_and_version(self) -> None:
        for version in ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"):
            reply = handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": version},
                }
            )
            assert reply is not None
            result = reply["result"]
            self.assertEqual(result["protocolVersion"], version)
            self.assertEqual(result["serverInfo"]["name"], "specplane")
            self.assertEqual(result["serverInfo"]["version"], telemetry.VERSION)

        fallback = handle_message(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "initialize",
                "params": {"protocolVersion": "1999-01-01"},
            }
        )
        assert fallback is not None
        self.assertEqual(fallback["result"]["protocolVersion"], "2024-11-05")
        self.assertEqual(fallback["result"]["serverInfo"]["version"], telemetry.VERSION)

    def test_protocol_errors_and_tool_error_semantics(self) -> None:
        unknown = handle_message({"jsonrpc": "2.0", "id": 10, "method": "no/such_method"})
        assert unknown is not None
        self.assertEqual(unknown["error"]["code"], -32601)

        bad_params = handle_message(
            {"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": ["not-a-dict"]}
        )
        assert bad_params is not None
        self.assertEqual(bad_params["error"]["code"], -32602)

        bad_args = handle_message(
            {
                "jsonrpc": "2.0",
                "id": 12,
                "method": "tools/call",
                "params": {"name": "retrieve", "arguments": "not-a-dict"},
            }
        )
        assert bad_args is not None
        self.assertEqual(bad_args["error"]["code"], -32602)

        unknown_blast = handle_message(
            {
                "jsonrpc": "2.0",
                "id": 13,
                "method": "tools/call",
                "params": {
                    "name": "blast",
                    "arguments": {"spec_root": str(GOLDEN), "id": "capability.does_not_exist"},
                },
            }
        )
        assert unknown_blast is not None
        self.assertNotIn("error", unknown_blast)
        self.assertTrue(unknown_blast["result"].get("isError"))
        self.assertTrue(unknown_blast["result"]["content"][0]["text"])

        for bad_timeout in (True, False, -1, 0, float("nan"), float("inf"), "10"):
            bad_run = handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 14,
                    "method": "tools/call",
                    "params": {
                        "name": "run",
                        "arguments": {
                            "spec_root": str(GOLDEN),
                            "change": "does_not_exist",
                            "timeout_s": bad_timeout,
                        },
                    },
                }
            )
            assert bad_run is not None
            self.assertNotIn("error", bad_run, f"timeout_s={bad_timeout!r}")
            self.assertTrue(bad_run["result"].get("isError"), f"timeout_s={bad_timeout!r}")
            self.assertIn(
                "timeout_s",
                bad_run["result"]["content"][0]["text"],
                f"timeout_s={bad_timeout!r}",
            )

        bad_evidence = handle_message(
            {
                "jsonrpc": "2.0",
                "id": 15,
                "method": "tools/call",
                "params": {
                    "name": "record_evidence",
                    "arguments": {
                        "spec_root": str(GOLDEN),
                        "change": "does_not_exist",
                        "criterion_id": "c1",
                        "outcome": "pass",
                        "runner": "qa-bot",
                        "test_type": "invalid_type",
                    },
                },
            }
        )
        assert bad_evidence is not None
        self.assertNotIn("error", bad_evidence)
        self.assertTrue(bad_evidence["result"].get("isError"))
        self.assertIn("test_type", bad_evidence["result"]["content"][0]["text"])

    def test_list_gaps_dispatch_matches_kernel(self) -> None:
        text = dispatch("list_gaps", {"spec_root": str(GOLDEN)})
        self.assertIn("no_sensor", text)
        self.assertIn("capability.orphan", text)
        self.assertIn("advisory: true", text)

    def test_retrieve_dispatch_matches_kernel(self) -> None:
        kernel = load_kernel(GOLDEN)
        expected = format_retrieve(retrieve(kernel, "capability.authentication"))
        text = dispatch("retrieve", {"id": "capability.authentication", "spec_root": str(GOLDEN)})
        self.assertEqual(text, expected)
        no_hist = dispatch(
            "retrieve",
            {"id": "capability.authentication", "spec_root": str(GOLDEN), "history": "none"},
        )
        self.assertNotIn("\nhistory:", no_hist)
        with self.assertRaises(ValueError):
            dispatch(
                "retrieve",
                {"id": "capability.authentication", "spec_root": str(GOLDEN), "history": "bogus"},
            )

    def test_context_dispatch_matches_kernel(self) -> None:
        kernel = load_kernel(SCOPED)
        expected = format_context(kernel, build_context(kernel, "capability.alpha"))
        text = dispatch("context", {"target": "capability.alpha", "spec_root": str(SCOPED)})
        self.assertEqual(text, expected)
        unmapped = dispatch("context", {"target": "src/unmapped.py", "spec_root": str(SCOPED)})
        self.assertIn("unmapped: true", unmapped)
        no_hist = dispatch(
            "context",
            {"target": "capability.alpha", "spec_root": str(SCOPED), "history": "none"},
        )
        self.assertNotIn("\nhistory:", no_hist)
        with self.assertRaises(KeyError):
            dispatch("context", {"target": "capability.missing", "spec_root": str(SCOPED)})
        with self.assertRaises(ValueError):
            dispatch("context", {"target": "", "spec_root": str(SCOPED)})

    def test_check_sync_schema_exposes_change(self) -> None:
        schema = next(row["inputSchema"] for row in tool_descriptors() if row["name"] == "check_sync")
        self.assertIn("change", schema["properties"])
        self.assertIn("changed_ids", schema["properties"])
        self.assertIn("repo", schema["properties"])

    def test_check_sync_change_scopes_like_cli(self) -> None:
        text = dispatch(
            "check_sync",
            {
                "spec_root": str(SCOPED),
                "changed_ids": "capability.alpha,component.widget",
                "change": "select_output_folder",
            },
        )
        kernel = load_kernel(SCOPED)
        expected = format_check_sync(
            check_sync(
                kernel,
                ["capability.alpha", "component.widget"],
                change_slug="select_output_folder",
            )
        )
        self.assertEqual(text, expected)
        self.assertIn("coverage: fail", text)
        self.assertIn("change: select_output_folder", text)
        self.assertIn("behavior: unverified", text)

    def test_omitted_spec_root_uses_cli_default_and_per_call_wins(self) -> None:
        try:
            set_default_spec_root(SCOPED)
            scoped = dispatch("retrieve", {"id": "capability.alpha"})
            self.assertIn("capability.alpha", scoped)
            golden = dispatch(
                "retrieve",
                {"id": "capability.authentication", "spec_root": str(GOLDEN)},
            )
            self.assertIn("capability.authentication", golden)
        finally:
            set_default_spec_root(None)

    def test_run_requires_change(self) -> None:
        with self.assertRaises(ValueError):
            dispatch("run", {"spec_root": str(GOLDEN)})

    def test_run_dispatch_matches_kernel(self) -> None:
        self.assertEqual(
            MCP_TOOLS,
            (
                "retrieve",
                "context",
                "blast",
                "impact",
                "check_sync",
                "validate",
                "list_gaps",
                "history",
                "timeline",
                "run",
                "get_acceptance_criteria",
                "record_evidence",
            ),
        )
        names = [row["name"] for row in tool_descriptors()]
        self.assertIn("validate", names)
        self.assertIn("timeline", names)
        self.assertNotIn("promote", names)
        self.assertNotIn("accept", names)
        self.assertNotIn("infer", names)
        self.assertNotIn("specify", names)
        self.assertNotIn("implement", names)
        self.assertNotIn("reconcile", names)
        repo = Path.cwd()
        text = dispatch(
            "run",
            {"spec_root": str(GOLDEN), "change": "does_not_exist", "repo": str(repo)},
        )
        expected = format_run(
            run_sensors(load_kernel(GOLDEN), "does_not_exist", repo=repo)
        )
        self.assertEqual(text, expected)
        self.assertIn("unknown_change: does_not_exist", text)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            root = tmp_path / "specs"
            folder = root / "changes" / "argv_ok"
            folder.mkdir(parents=True)
            (folder / "proposal.yaml").write_text(
                'change_id: "argv_ok"\nkind: "evolve"\nstatus: "in-flight"\npromise_ids: []\n',
                encoding="utf-8",
            )
            (folder / "success.yaml").write_text(
                yaml.safe_dump(
                    {
                        "sensors": [
                            {
                                "id": "argv_ok",
                                "must": "bound argv exits 0",
                                "run": {"argv": [sys.executable, "-c", "raise SystemExit(0)"]},
                            }
                        ]
                    },
                    sort_keys=False,
                ),
                encoding="utf-8",
            )
            text = dispatch(
                "run",
                {
                    "spec_root": str(root),
                    "change": "argv_ok",
                    "repo": str(tmp_path),
                    "record": True,
                    "timeout_s": 30,
                },
            )
            expected = format_run(run_sensors(load_kernel(root), "argv_ok", repo=tmp_path))
            self.assertTrue((folder / "evidence.json").is_file())
        self.assertEqual(text, expected)
        self.assertIn("result: pass", text)
        self.assertIn("behavior: evidence", text)
        self.assertNotIn("verified satisfies the spec", text)

    def test_history_dispatch(self) -> None:
        text = dispatch(
            "history",
            {"spec_root": str(GOLDEN), "spec_id": "capability.authentication"},
        )
        self.assertIn("history", text)
        self.assertIn("spec_id: capability.authentication", text)
        self.assertIn("changes:", text)


class McpSubprocessTests(unittest.TestCase):
    def test_ndjson_framing_round_trip(self) -> None:
        proc = _spawn_mcp(GOLDEN)
        assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
        try:
            messages = [
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": "2025-03-26"},
                },
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "ping"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "retrieve",
                        "arguments": {"id": "capability.authentication"},
                    },
                },
            ]
            for msg in messages:
                proc.stdin.write((json.dumps(msg) + "\n").encode("utf-8"))
            proc.stdin.flush()
            proc.stdin.close()

            init_reply = _read_ndjson_line(proc.stdout)
            self.assertEqual(init_reply["id"], 1)
            self.assertEqual(init_reply["result"]["protocolVersion"], "2025-03-26")
            self.assertEqual(init_reply["result"]["serverInfo"]["name"], "specplane")
            self.assertEqual(init_reply["result"]["serverInfo"]["version"], telemetry.VERSION)

            ping_reply = _read_ndjson_line(proc.stdout)
            self.assertEqual(ping_reply, {"jsonrpc": "2.0", "id": 2, "result": {}})

            list_reply = _read_ndjson_line(proc.stdout)
            self.assertEqual(list_reply["id"], 3)
            tools = list_reply["result"]["tools"]
            self.assertEqual([t["name"] for t in tools], list(MCP_TOOLS))
            for tool in tools:
                self.assertEqual(tool["annotations"], EXPECTED_ANNOTATIONS[tool["name"]])
                self.assertNotIn("SpecPlane kernel ", tool["description"])
                for prop_name, prop in tool["inputSchema"]["properties"].items():
                    self.assertTrue(
                        prop.get("description", "").strip(),
                        f"{tool['name']}.{prop_name} missing description",
                    )

            call_reply = _read_ndjson_line(proc.stdout)
            self.assertEqual(call_reply["id"], 4)
            self.assertNotIn("error", call_reply)
            self.assertFalse(call_reply["result"].get("isError", False))
            expected_text = format_retrieve(retrieve(load_kernel(GOLDEN), "capability.authentication"))
            self.assertEqual(call_reply["result"]["content"][0]["text"], expected_text)

            exit_code = proc.wait(timeout=10)
            stderr_text = proc.stderr.read().decode("utf-8", errors="replace")
            self.assertEqual(exit_code, 0, stderr_text)
        finally:
            _close_proc(proc)

    def test_lsp_content_length_framing_and_multibyte_utf8_round_trip(self) -> None:
        utf8_marker = "café — 日本語"
        with tempfile.TemporaryDirectory() as tmp:
            spec_root = Path(tmp) / "specs"
            change_dir = spec_root / "changes" / "utf8_demo"
            (spec_root / "capabilities").mkdir(parents=True)
            change_dir.mkdir(parents=True)
            (spec_root / "capabilities" / "capability.utf8_demo.yaml").write_text(
                "\n".join(
                    [
                        "meta:",
                        "  id: capability.utf8_demo",
                        "  level: capability",
                        "  version: '1.0.0'",
                        f"description: 'Multi-byte UTF-8 check: {utf8_marker}'",
                        "flows:",
                        f"  - 'Round-trip {utf8_marker} over LSP framing'",
                        "",
                    ]
                ),
                encoding="utf-8",
            )
            (change_dir / "proposal.yaml").write_text(
                "\n".join(
                    [
                        'id: "utf8_demo"',
                        'kind: "evolve"',
                        'status: "in-flight"',
                        "promise_ids:",
                        "  - capability.utf8_demo",
                        "",
                    ]
                ),
                encoding="utf-8",
            )
            (change_dir / "success.yaml").write_text(
                yaml.safe_dump(
                    {
                        "change_id": "utf8_demo",
                        "kind": "evolve",
                        "criteria": [
                            {
                                "id": "criterion.utf8_round_trip",
                                "promise": "capability.utf8_demo",
                                "outcome": f"Round-trip {utf8_marker} over Content-Length framing",
                            }
                        ],
                        "sensors": [
                            {
                                "id": "sensor_utf8",
                                "must": f"Preserve {utf8_marker} byte length",
                                "criteria": ["criterion.utf8_round_trip"],
                            }
                        ],
                    },
                    sort_keys=False,
                    allow_unicode=True,
                ),
                encoding="utf-8",
            )

            proc = _spawn_mcp(spec_root)
            assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
            try:
                frames = [
                    _encode_lsp(
                        {
                            "jsonrpc": "2.0",
                            "id": 1,
                            "method": "initialize",
                            "params": {"protocolVersion": "2024-11-05"},
                        }
                    ),
                    _encode_lsp({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                    _encode_lsp(
                        {
                            "jsonrpc": "2.0",
                            "id": 2,
                            "method": "tools/call",
                            "params": {
                                "name": "get_acceptance_criteria",
                                "arguments": {"change": "utf8_demo"},
                            },
                        }
                    ),
                    # Request payload itself also contains multi-byte UTF-8 characters.
                    _encode_lsp(
                        {
                            "jsonrpc": "2.0",
                            "id": 3,
                            "method": "tools/call",
                            "params": {
                                "name": "blast",
                                "arguments": {"id": f"capability.missing_{utf8_marker}"},
                            },
                        }
                    ),
                ]
                for frame in frames:
                    proc.stdin.write(frame)
                proc.stdin.flush()
                proc.stdin.close()

                length1, raw1, init_reply = _read_lsp_frame(proc.stdout)
                self.assertEqual(length1, len(raw1))
                self.assertEqual(init_reply["id"], 1)
                self.assertEqual(init_reply["result"]["serverInfo"]["version"], telemetry.VERSION)

                length2, raw2, criteria_reply = _read_lsp_frame(proc.stdout)
                self.assertEqual(length2, len(raw2))
                self.assertEqual(criteria_reply["id"], 2)
                self.assertNotIn("error", criteria_reply)
                self.assertFalse(criteria_reply["result"].get("isError", False))
                criteria_payload = json.loads(criteria_reply["result"]["content"][0]["text"])
                self.assertIn(utf8_marker, criteria_payload["criteria"][0]["outcome"])

                length3, raw3, blast_err_reply = _read_lsp_frame(proc.stdout)
                self.assertEqual(length3, len(raw3))
                self.assertEqual(blast_err_reply["id"], 3)
                self.assertNotIn("error", blast_err_reply)
                self.assertTrue(blast_err_reply["result"].get("isError"))
                self.assertIn(utf8_marker, blast_err_reply["result"]["content"][0]["text"])

                exit_code = proc.wait(timeout=10)
                stderr_text = proc.stderr.read().decode("utf-8", errors="replace")
                self.assertEqual(exit_code, 0, stderr_text)
            finally:
                _close_proc(proc)

    def test_malformed_json_recovery_without_crash(self) -> None:
        # 1. NDJSON recovery
        proc = _spawn_mcp(GOLDEN)
        assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
        try:
            proc.stdin.write(b"{not valid json\n")
            proc.stdin.write((json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}) + "\n").encode("utf-8"))
            proc.stdin.flush()
            proc.stdin.close()

            err_reply = _read_ndjson_line(proc.stdout)
            self.assertIsNone(err_reply["id"])
            self.assertEqual(err_reply["error"]["code"], -32700)

            ping_reply = _read_ndjson_line(proc.stdout)
            self.assertEqual(ping_reply, {"jsonrpc": "2.0", "id": 2, "result": {}})

            exit_code = proc.wait(timeout=10)
            stderr_text = proc.stderr.read().decode("utf-8", errors="replace")
            self.assertEqual(exit_code, 0, stderr_text)
        finally:
            _close_proc(proc)

        # 2. LSP Content-Length recovery
        proc2 = _spawn_mcp(GOLDEN)
        assert proc2.stdin is not None and proc2.stdout is not None and proc2.stderr is not None
        try:
            proc2.stdin.write(_encode_lsp(b"{bad!"))
            proc2.stdin.write(_encode_lsp({"jsonrpc": "2.0", "id": 9, "method": "ping"}))
            proc2.stdin.flush()
            proc2.stdin.close()

            length1, raw1, err_reply2 = _read_lsp_frame(proc2.stdout)
            self.assertEqual(length1, len(raw1))
            self.assertIsNone(err_reply2["id"])
            self.assertEqual(err_reply2["error"]["code"], -32700)

            length2, raw2, ping_reply2 = _read_lsp_frame(proc2.stdout)
            self.assertEqual(length2, len(raw2))
            self.assertEqual(ping_reply2, {"jsonrpc": "2.0", "id": 9, "result": {}})

            exit_code2 = proc2.wait(timeout=10)
            stderr_text2 = proc2.stderr.read().decode("utf-8", errors="replace")
            self.assertEqual(exit_code2, 0, stderr_text2)
        finally:
            _close_proc(proc2)

    def test_subprocess_protocol_errors_and_tool_is_error(self) -> None:
        proc = _spawn_mcp(GOLDEN)
        assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
        try:
            requests = [
                {"jsonrpc": "2.0", "id": 1, "method": "unknown/method"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": ["bad"]},
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "blast", "arguments": ["bad"]},
                },
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {"name": "blast", "arguments": {"id": "capability.nope"}},
                },
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {
                        "name": "run",
                        "arguments": {"change": "does_not_exist", "timeout_s": True},
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 6,
                    "method": "tools/call",
                    "params": {
                        "name": "run",
                        "arguments": {"change": "does_not_exist", "timeout_s": -5},
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 7,
                    "method": "tools/call",
                    "params": {
                        "name": "record_evidence",
                        "arguments": {
                            "change": "does_not_exist",
                            "criterion_id": "c1",
                            "outcome": "pass",
                            "runner": "qa-bot",
                            "test_type": "bogus",
                        },
                    },
                },
            ]
            for req in requests:
                proc.stdin.write((json.dumps(req) + "\n").encode("utf-8"))
            proc.stdin.flush()
            proc.stdin.close()

            r1 = _read_ndjson_line(proc.stdout)
            self.assertEqual(r1["error"]["code"], -32601)

            r2 = _read_ndjson_line(proc.stdout)
            self.assertEqual(r2["error"]["code"], -32602)

            r3 = _read_ndjson_line(proc.stdout)
            self.assertEqual(r3["error"]["code"], -32602)

            for idx, expected_substr in ((4, "capability.nope"), (5, "timeout_s"), (6, "timeout_s"), (7, "test_type")):
                reply = _read_ndjson_line(proc.stdout)
                self.assertEqual(reply["id"], idx)
                self.assertNotIn("error", reply)
                self.assertTrue(reply["result"].get("isError"))
                self.assertIn(expected_substr, reply["result"]["content"][0]["text"])

            exit_code = proc.wait(timeout=10)
            stderr_text = proc.stderr.read().decode("utf-8", errors="replace")
            self.assertEqual(exit_code, 0, stderr_text)
        finally:
            _close_proc(proc)

    def test_check_sync_git_parity_with_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            spec_root = repo / "specs"
            (spec_root / "capabilities").mkdir(parents=True)
            (spec_root / "components").mkdir(parents=True)
            (spec_root / "changes").mkdir(parents=True)
            (repo / "src").mkdir(parents=True)

            (spec_root / "capabilities" / "capability.alpha.yaml").write_text(
                "\n".join(
                    [
                        "meta:",
                        "  id: capability.alpha",
                        "  level: capability",
                        "  version: '1.0.0'",
                        "realized_by:",
                        "  - component.widget",
                        "flows:",
                        "  - 'Widget executes alpha'",
                        "",
                    ]
                ),
                encoding="utf-8",
            )
            (spec_root / "components" / "component.widget.yaml").write_text(
                "\n".join(
                    [
                        "meta:",
                        "  id: component.widget",
                        "  level: component",
                        "  version: '1.0.0'",
                        "implements:",
                        "  - capability.alpha",
                        "implementation:",
                        "  realization:",
                        "    paths:",
                        "      - src/widget.py",
                        "",
                    ]
                ),
                encoding="utf-8",
            )
            (repo / "src" / "widget.py").write_text("VALUE = 1\n", encoding="utf-8")
            (repo / "src" / "unmapped.py").write_text("OTHER = 1\n", encoding="utf-8")

            git_env = os.environ.copy()
            git_env.update(
                {
                    "GIT_AUTHOR_NAME": "specplane-test",
                    "GIT_AUTHOR_EMAIL": "specplane-test@example.com",
                    "GIT_COMMITTER_NAME": "specplane-test",
                    "GIT_COMMITTER_EMAIL": "specplane-test@example.com",
                }
            )
            subprocess.check_call(["git", "init"], cwd=repo, env=git_env, stdout=subprocess.DEVNULL)
            subprocess.check_call(["git", "add", "."], cwd=repo, env=git_env)
            subprocess.check_call(
                ["git", "commit", "-m", "initial"],
                cwd=repo,
                env=git_env,
                stdout=subprocess.DEVNULL,
            )

            # Modify both the mapped component file and the unmapped app file.
            (repo / "src" / "widget.py").write_text("VALUE = 2\n", encoding="utf-8")
            (repo / "src" / "unmapped.py").write_text("OTHER = 2\n", encoding="utf-8")

            cli_env = os.environ.copy()
            cli_env["SPECPLANE_TELEMETRY"] = "0"
            cli_proc = subprocess.run(
                [
                    sys.executable,
                    str(CLI_PATH),
                    "check_sync",
                    "--spec-root",
                    str(spec_root),
                    "--repo",
                    str(repo),
                ],
                cwd=repo,
                env=cli_env,
                capture_output=True,
                text=True,
                check=False,
            )
            cli_text = cli_proc.stdout.strip()
            self.assertIn("component.widget", cli_text)
            self.assertIn("unmapped_changed:", cli_text)
            self.assertIn("src/unmapped.py", cli_text)
            self.assertIn("coverage: fail", cli_text)

            # Spawn MCP server from an unrelated cwd to prove spec_root.parent fallback works.
            proc = _spawn_mcp(spec_root, cwd=Path(tmp))
            assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
            try:
                proc.stdin.write(
                    (
                        json.dumps(
                            {
                                "jsonrpc": "2.0",
                                "id": 1,
                                "method": "tools/call",
                                "params": {"name": "check_sync", "arguments": {}},
                            }
                        )
                        + "\n"
                    ).encode("utf-8")
                )
                proc.stdin.flush()
                proc.stdin.close()

                reply = _read_ndjson_line(proc.stdout)
                self.assertNotIn("error", reply)
                self.assertFalse(reply["result"].get("isError", False))
                mcp_text = reply["result"]["content"][0]["text"].strip()
                self.assertEqual(mcp_text, cli_text)
                self.assertIn("component.widget", mcp_text)
                self.assertIn("unmapped_changed:", mcp_text)
                self.assertIn("src/unmapped.py", mcp_text)
                self.assertIn("coverage: fail", mcp_text)

                exit_code = proc.wait(timeout=10)
                stderr_text = proc.stderr.read().decode("utf-8", errors="replace")
                self.assertEqual(exit_code, 0, stderr_text)
            finally:
                _close_proc(proc)

    def test_telemetry_invoked_via_mcp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home_dir = Path(tmp) / "specplane_home"
            proj_dir = Path(tmp) / "project"
            proj_dir.mkdir(parents=True)

            proc = _spawn_mcp(
                GOLDEN,
                env_overrides={
                    "SPECPLANE_HOME": str(home_dir),
                    "SPECPLANE_PROJECT_DIR": str(proj_dir),
                    "SPECPLANE_TELEMETRY": "1",
                    "SPECPLANE_CALLER": "",
                },
            )
            assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
            try:
                proc.stdin.write(
                    (
                        json.dumps(
                            {
                                "jsonrpc": "2.0",
                                "id": 1,
                                "method": "tools/call",
                                "params": {
                                    "name": "retrieve",
                                    "arguments": {"id": "capability.authentication"},
                                },
                            }
                        )
                        + "\n"
                    ).encode("utf-8")
                )
                proc.stdin.flush()
                proc.stdin.close()

                reply = _read_ndjson_line(proc.stdout)
                self.assertEqual(reply["id"], 1)
                self.assertNotIn("error", reply)
                self.assertFalse(reply["result"].get("isError", False))

                exit_code = proc.wait(timeout=10)
                stderr_text = proc.stderr.read().decode("utf-8", errors="replace")
                self.assertEqual(exit_code, 0, stderr_text)
            finally:
                _close_proc(proc)

            events_file = home_dir / "events" / "events.jsonl"
            self.assertTrue(events_file.is_file(), f"Missing telemetry file at {events_file}")
            events = [
                json.loads(line)
                for line in events_file.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            retrieve_events = [e for e in events if e.get("command") == "retrieve"]
            self.assertTrue(retrieve_events, f"No retrieve event found in {events}")
            self.assertEqual(retrieve_events[-1].get("invoked_via"), "mcp")
            self.assertEqual(retrieve_events[-1].get("exit_code"), 0)

    def test_run_defaults_repo_to_spec_root_parent_and_check_sync_desc(self) -> None:
        tools = {t["name"]: t for t in tool_descriptors()}
        self.assertIn("declared coverage, not behavioral verification", tools["check_sync"]["description"])
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as other_cwd:
            repo = Path(tmp) / "proj"
            spec_root = repo / "specs"
            change_dir = spec_root / "changes" / "check_cwd"
            change_dir.mkdir(parents=True)
            (repo / "marker.txt").write_text("ok\n", encoding="utf-8")
            (change_dir / "proposal.yaml").write_text(
                'id: "check_cwd"\nkind: "evolve"\nstatus: "open"\nopened: "2026-12-04"\npromise_ids: []\n',
                encoding="utf-8",
            )
            (change_dir / "delta.yaml").write_text(
                'change_id: "check_cwd"\nkind: "evolve"\nADDED: []\nMODIFIED: []\nREMOVED: []\nRENAMED: []\n',
                encoding="utf-8",
            )
            (change_dir / "success.yaml").write_text(
                'change_id: "check_cwd"\nkind: "evolve"\nsensors:\n'
                '  - id: s_marker\n    must: "marker exists in project root"\n'
                '    run:\n      argv: ["python3", "-c", "import os; assert os.path.isfile(\'marker.txt\')"]\n',
                encoding="utf-8",
            )
            old_cwd = os.getcwd()
            try:
                os.chdir(other_cwd)
                out = dispatch("run", {"change": "check_cwd", "spec_root": str(spec_root)})
            finally:
                os.chdir(old_cwd)
            self.assertIn("status: VERIFIED", out)


if __name__ == "__main__":
    unittest.main()
