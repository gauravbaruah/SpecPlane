"""Thin stdio MCP wrapping the same kernel as the CLI.

Catalog: retrieve, context, blast, impact, check_sync, validate, list_gaps, history, timeline, run,
get_acceptance_criteria, record_evidence.
Promote, accept, and reconcile are CLI-only.
No infer, specify, or implement tools.
"""

from __future__ import annotations

import io
import json
import math
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
if __package__:
    from .impact import format_impact, impact
    from .kernel import (
        SENSOR_TIMEOUT_S,
        append_provenance_event,
        blast,
        build_acceptance_criteria,
        build_context,
        build_timeline,
        change_ledger,
        check_sync,
        default_changed_ids,
        format_blast,
        format_check_sync,
        format_context,
        format_history,
        format_list_gaps,
        format_not_found_id,
        format_retrieve,
        format_run,
        format_timeline,
        git_changed_files,
        list_gaps,
        load_kernel,
        paths_for_config_dir,
        receipt_validate,
        record_external_evidence,
        retrieve,
        run_sensors,
        structural_validate,
        summarize_operation_outcome,
    )
    from .telemetry import VERSION, record_command
    from .validate import resolve_spec_root
else:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    from impact import format_impact, impact  # type: ignore[no-redef]  # noqa: E402
    from kernel import (  # type: ignore[no-redef]  # noqa: E402
        SENSOR_TIMEOUT_S,
        append_provenance_event,
        blast,
        build_acceptance_criteria,
        build_context,
        build_timeline,
        change_ledger,
        check_sync,
        default_changed_ids,
        format_blast,
        format_check_sync,
        format_context,
        format_history,
        format_list_gaps,
        format_not_found_id,
        format_retrieve,
        format_run,
        format_timeline,
        git_changed_files,
        list_gaps,
        load_kernel,
        paths_for_config_dir,
        receipt_validate,
        record_external_evidence,
        retrieve,
        run_sensors,
        structural_validate,
        summarize_operation_outcome,
    )
    from telemetry import VERSION, record_command  # type: ignore[no-redef]  # noqa: E402
    from validate import resolve_spec_root  # type: ignore[no-redef]  # noqa: E402

MCP_TOOLS = (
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
)

_SUPPORTED_PROTOCOL_VERSIONS = frozenset(
    {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}
)

_DESCRIPTIONS: dict[str, str] = {
    "retrieve": (
        "Fetch the canonical specification record for a known SpecPlane ID (lifecycle "
        "state, full responsibilities and constraints, diagrams, implements/realized_by "
        "links, open-change brief, and replaced leftovers). Use retrieve before authoring "
        "or modifying specs or opening a change packet; use context instead when starting "
        "from a source file path or doing quick bug triage."
    ),
    "context": (
        "Orient on a repo-relative file path or SpecPlane ID during bug triage, code "
        "edits, or open-change follow-ups: maps files to owning components and returns a "
        "compact task slice (specification summary, active change, declared realization.paths, "
        "sensor status, and recent history), plus risk-tiered visual_review prompts when "
        "an open change is active. Use context instead of retrieve when starting "
        "from a file path or editing code; use retrieve when you need full constraints, "
        "diagrams, graph links, or replaced leftovers."
    ),
    "blast": (
        "Compute the deterministic affected-ID checklist (capabilities, components, "
        "foundations, and open_changes; foundations are terminal) for a SpecPlane ID, "
        "plus risk-tiered visual_review prompts when an open change overlaps. "
        "Use blast to get the exact ID set enforced by check_sync coverage; use impact "
        "instead when you need multi-dimensional architectural, product, quality, "
        "governance, or ownership explanations."
    ),
    "impact": (
        "Project an explainable subgraph for a SpecPlane ID or open change slug across "
        "five stakeholder dimensions (system, product, quality, governance, and ownership), "
        "surfacing flows, data models, owners, and governance gaps. Use impact for human "
        "review and architecture checkpoints; use blast instead when you only need the "
        "compact affected-ID list for check_sync."
    ),
    "check_sync": (
        "Verify declared spec coverage against an open or promoted change. When "
        "changed_ids is omitted, discovers changed files via Git and reports unmapped "
        "files alongside mapped SpecPlane IDs. A coverage pass establishes declared "
        "coverage, not behavioral verification."
    ),
    "validate": (
        "Validate SpecPlane YAML structure, bidirectional references, changelogs, "
        "decision ADRs, and schema rules across the spec tree in read-only mode."
    ),
    "list_gaps": (
        "List advisory specification and verification gaps across the spec tree "
        "(missing sensors, unverified criteria, orphan nodes)."
    ),
    "history": (
        "Show the generated change ledger from open and archived change packets, "
        "optionally filtered to one SpecPlane ID."
    ),
    "timeline": (
        "Build a chronological timeline joining change packets, direct live changelog "
        "edits, and canonical specs/decisions/ ADRs with kind, lifecycle, date, and decision filters."
    ),
    "run": (
        "Execute automated checks already bound in a change's success.yaml and return "
        "the structured sensor evidence report."
    ),
    "get_acceptance_criteria": (
        "Return merged acceptance criteria for an open or promoted change, combining "
        "live specs, open deltas, realization paths, and current QA evidence."
    ),
    "record_evidence": (
        "Record structured external QA verification evidence (source=external_agent) "
        "against a specific acceptance criterion for a change."
    ),
}

_ANNOTATIONS: dict[str, dict[str, bool]] = {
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
    "run": {
        "readOnlyHint": False,
        "destructiveHint": True,
        "idempotentHint": False,
        "openWorldHint": True,
    },
    "get_acceptance_criteria": {
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
    "record_evidence": {
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": False,
    },
}

_SPEC_ROOT_PROP = {
    "type": "string",
    "description": "Path to the specs/ directory (defaults to server --spec-root or specplane.config.json).",
}

_SCHEMAS: dict[str, dict[str, Any]] = {
    "retrieve": {
        "type": "object",
        "properties": {
            "id": {
                "type": "string",
                "description": "SpecPlane specification ID to retrieve (e.g., capability.authentication).",
            },
            "history": {
                "type": "string",
                "enum": ["recent", "all", "none"],
                "description": "Archived history detail: recent (top 3 compact rows, default), all, or none.",
            },
            "spec_root": _SPEC_ROOT_PROP,
        },
        "required": ["id"],
    },
    "context": {
        "type": "object",
        "properties": {
            "target": {
                "type": "string",
                "description": "SpecPlane specification ID or repo-relative file path to orient on.",
            },
            "change": {
                "type": "string",
                "description": "Optional open specs/changes/<slug> folder to scope the implementation context.",
            },
            "history": {
                "type": "string",
                "enum": ["recent", "all", "none"],
                "description": "Archived history detail: recent (top 3 compact rows, default), all, or none.",
            },
            "spec_root": _SPEC_ROOT_PROP,
        },
        "required": ["target"],
    },
    "blast": {
        "type": "object",
        "properties": {
            "id": {
                "type": "string",
                "description": "SpecPlane specification ID to compute downstream blast radius from.",
            },
            "spec_root": _SPEC_ROOT_PROP,
        },
        "required": ["id"],
    },
    "impact": {
        "type": "object",
        "properties": {
            "id": {
                "type": "string",
                "description": "SpecPlane ID or open change folder slug. No git diff required.",
            },
            "spec_root": _SPEC_ROOT_PROP,
        },
        "required": ["id"],
    },
    "check_sync": {
        "type": "object",
        "properties": {
            "spec_root": _SPEC_ROOT_PROP,
            "changed_ids": {
                "type": "string",
                "description": "Comma-separated SpecPlane IDs. When omitted, discovered automatically via Git.",
            },
            "change": {
                "type": "string",
                "description": "Scope coverage to specs/changes/<slug> (same as CLI --change).",
            },
            "repo": {
                "type": "string",
                "description": "Git repository root for default changed-file discovery when changed_ids is omitted (defaults to spec_root parent).",
            },
        },
        "required": [],
    },
    "validate": {
        "type": "object",
        "properties": {
            "spec_root": _SPEC_ROOT_PROP,
            "strict": {
                "type": "boolean",
                "description": "When true, treat validation warnings as errors (default: false).",
            },
        },
        "required": [],
    },
    "list_gaps": {
        "type": "object",
        "properties": {"spec_root": _SPEC_ROOT_PROP},
        "required": [],
    },
    "history": {
        "type": "object",
        "properties": {
            "spec_root": _SPEC_ROOT_PROP,
            "spec_id": {
                "type": "string",
                "description": "Optional SpecPlane ID to filter change ledger entries.",
            },
        },
        "required": [],
    },
    "timeline": {
        "type": "object",
        "properties": {
            "spec_root": _SPEC_ROOT_PROP,
            "spec_id": {
                "type": "string",
                "description": "Optional SpecPlane ID to filter timeline entries.",
            },
            "decision": {
                "type": "string",
                "description": "Optional ADR or decision ID to filter timeline entries.",
            },
            "kind": {
                "type": "string",
                "description": "Optional comma-separated kind filter (evolve, fix, learn, direct, decision).",
            },
            "lifecycle": {
                "type": "string",
                "description": "Optional comma-separated lifecycle filter (promoted, applied, deferred, etc.).",
            },
            "since": {
                "type": "string",
                "description": "Optional inclusive start date (YYYY-MM-DD).",
            },
            "until": {
                "type": "string",
                "description": "Optional inclusive end date (YYYY-MM-DD).",
            },
            "decisions_only": {
                "type": "boolean",
                "description": "When true, include only entries linked to decisions or ADRs.",
            },
            "breaking_only": {
                "type": "boolean",
                "description": "When true, include only breaking changes.",
            },
            "format": {
                "type": "string",
                "enum": ["md", "json", "mermaid"],
                "description": "Timeline output format: md (default), json, or mermaid.",
            },
        },
        "required": [],
    },
    "run": {
        "type": "object",
        "properties": {
            "change": {
                "type": "string",
                "description": "Open or promoted specs/changes/<slug> (same as CLI --change). Required.",
            },
            "spec_root": _SPEC_ROOT_PROP,
            "repo": {
                "type": "string",
                "description": "Working directory for bound checks (default: cwd).",
            },
            "record": {
                "type": "boolean",
                "description": "When true, update specs/changes/<slug>/evidence.json with sensor results (default: false).",
            },
            "timeout_s": {
                "type": "number",
                "description": "Positive per-sensor timeout in seconds (overrides the 120s default).",
            },
        },
        "required": ["change"],
    },
    "get_acceptance_criteria": {
        "type": "object",
        "properties": {
            "change": {
                "type": "string",
                "description": "Open or promoted specs/changes/<slug>. Required.",
            },
            "spec_root": _SPEC_ROOT_PROP,
            "repo": {
                "type": "string",
                "description": "Repository root for evidence and staleness lookup (defaults to spec_root parent).",
            },
        },
        "required": ["change"],
    },
    "record_evidence": {
        "type": "object",
        "properties": {
            "change": {
                "type": "string",
                "description": "Open or promoted specs/changes/<slug>. Required.",
            },
            "criterion_id": {
                "type": "string",
                "description": "Acceptance criterion ID being verified.",
            },
            "outcome": {
                "type": "string",
                "description": "Verification outcome: pass, fail, error, skipped, or blocked.",
            },
            "test_type": {
                "type": "string",
                "description": "Test category: unit, module, api, integration, ux, smoke, regression, or manual.",
            },
            "runner": {
                "type": "string",
                "description": "Name of the external QA agent or test runner recording this evidence.",
            },
            "commit_sha": {
                "type": "string",
                "description": "Optional Git commit SHA tested (defaults to repository HEAD).",
            },
            "artifact_refs": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Optional list of artifact paths or references supporting the result.",
            },
            "notes": {
                "type": "string",
                "description": "Optional human-readable notes describing the verification run.",
            },
            "sensor_id": {
                "type": "string",
                "description": "Optional sensor ID linked to this criterion.",
            },
            "spec_root": _SPEC_ROOT_PROP,
            "repo": {
                "type": "string",
                "description": "Repository root for writing evidence records (defaults to spec_root parent).",
            },
        },
        "required": ["change", "criterion_id", "outcome", "test_type", "runner"],
    },
}


def tool_descriptors() -> list[dict[str, Any]]:
    return [
        {
            "name": name,
            "description": _DESCRIPTIONS[name],
            "inputSchema": _SCHEMAS[name],
            "annotations": dict(_ANNOTATIONS[name]),
        }
        for name in MCP_TOOLS
    ]


_default_spec_root: Path | None = None


def set_default_spec_root(spec_root: Path | None) -> None:
    """Default for tool calls that omit spec_root. A per-call spec_root still wins."""
    global _default_spec_root
    _default_spec_root = spec_root.resolve() if spec_root is not None else None


def _kernel_from_args(arguments: dict[str, Any] | None):
    arguments = arguments or {}
    raw = arguments.get("spec_root")
    if raw:
        spec_root = resolve_spec_root(Path(str(raw)), Path.cwd())
    elif _default_spec_root is not None:
        spec_root = _default_spec_root
    else:
        spec_root = resolve_spec_root(None, Path.cwd())
    if not spec_root.is_dir():
        raise FileNotFoundError(f"spec root does not exist: {spec_root}")
    return load_kernel(spec_root)


def _parse_history_arg(arguments: dict[str, Any]) -> str:
    raw = arguments.get("history")
    if raw is None:
        return "recent"
    if not isinstance(raw, str):
        raise ValueError("history must be one of: recent, all, none")
    value = raw.strip().lower() or "recent"
    if value not in ("recent", "all", "none"):
        raise ValueError("history must be one of: recent, all, none")
    return value


def _dispatch_with_outcome(
    name: str, arguments: dict[str, Any] | None
) -> tuple[str, bool, dict[str, Any] | None, str | None]:
    arguments = arguments or {}
    if name not in MCP_TOOLS:
        raise ValueError(f"unknown tool: {name}")
    kernel = _kernel_from_args(arguments)
    if name == "retrieve":
        history_mode = _parse_history_arg(arguments)
        raw_id = str(arguments.get("id") or "")
        payload = retrieve(kernel, raw_id)
        if payload is None:
            raise KeyError(format_not_found_id(kernel, raw_id))
        return format_retrieve(payload, history_mode=history_mode), True, None, None
    if name == "context":
        target = str(arguments.get("target") or "").strip()
        if not target:
            raise ValueError("target is required")
        change_slug = str(arguments.get("change") or "").strip() or None
        history_mode = _parse_history_arg(arguments)
        payload = build_context(
            kernel, target, change_slug, config_dir=kernel.spec_root.parent.resolve()
        )
        if payload.get("unknown"):
            raise KeyError(format_not_found_id(kernel, target))
        return format_context(kernel, payload, history_mode=history_mode), True, None, None
    if name == "blast":
        raw_id = str(arguments.get("id") or "")
        payload = blast(kernel, raw_id, config_dir=kernel.spec_root.parent.resolve())
        if payload is None:
            raise KeyError(format_not_found_id(kernel, raw_id))
        dom_ok, summary, rt = summarize_operation_outcome("blast", payload)
        return format_blast(payload), dom_ok, summary or None, rt
    if name == "impact":
        raw_id = str(arguments.get("id") or "")
        payload = impact(kernel, raw_id)
        if payload is None:
            raise KeyError(format_not_found_id(kernel, raw_id, include_open_changes=True))
        return format_impact(payload), True, None, None
    if name == "check_sync":
        raw_ids = str(arguments.get("changed_ids") or "")
        changed_ids = [part.strip() for part in raw_ids.split(",") if part.strip()]
        change_slug = str(arguments.get("change") or "").strip() or None
        raw_repo = str(arguments.get("repo") or "").strip()
        unmapped: list[str] = []
        files: list[str] | None = None
        repo: Path | None = Path(raw_repo).resolve() if raw_repo else None
        if not changed_ids:
            config_dir = kernel.spec_root.parent.resolve()
            repo = repo or config_dir
            files = paths_for_config_dir(repo, config_dir, git_changed_files(repo))
            changed_ids, unmapped = default_changed_ids(kernel, files, repo)
        payload = check_sync(
            kernel,
            changed_ids,
            change_slug=change_slug,
            changed_files=files,
            repo=repo,
        )
        if unmapped:
            payload["unmapped_changed"] = unmapped
        dom_ok, summary, rt = summarize_operation_outcome("check_sync", payload)
        return format_check_sync(payload), dom_ok, summary or None, rt
    if name == "run":
        change = str(arguments.get("change") or "").strip()
        if not change:
            raise ValueError("change is required")
        raw_repo = str(arguments.get("repo") or "").strip()
        repo = Path(raw_repo).resolve() if raw_repo else kernel.spec_root.parent.resolve()
        raw_timeout = arguments.get("timeout_s")
        if raw_timeout is None:
            timeout = SENSOR_TIMEOUT_S
        else:
            if isinstance(raw_timeout, bool) or not isinstance(raw_timeout, (int, float)):
                raise ValueError("timeout_s must be a positive number")
            timeout = float(raw_timeout)
            if not math.isfinite(timeout) or timeout <= 0:
                raise ValueError("timeout_s must be a positive number")
        record = bool(arguments.get("record", False))
        run_payload = run_sensors(kernel, change, repo=repo, timeout=timeout, record=record)
        dom_ok, summary, rt = summarize_operation_outcome("run", run_payload)
        return format_run(run_payload), dom_ok, summary or None, rt
    if name == "validate":
        strict = bool(arguments.get("strict", False))
        report = structural_validate(kernel.spec_root, strict=strict)
        lines = [finding.format() for finding in report.findings]
        error_count = len(report.errors)
        warn_count = len(report.warnings)
        lines.append(
            f"Checked {report.file_count} spec(s): {error_count} error(s), {warn_count} warning(s)."
        )
        dom_ok, summary, rt = summarize_operation_outcome("validate", report, strict=strict)
        lines.append(f"ok: {'true' if dom_ok else 'false'}")
        receipt = receipt_validate(error_count)
        if receipt:
            lines.append(receipt)
        return "\n".join(lines) + "\n", dom_ok, summary or None, rt
    if name == "history":
        spec_id = str(arguments.get("spec_id") or "").strip() or None
        return format_history(change_ledger(kernel, spec_id)), True, None, None
    if name == "timeline":
        kinds = {
            part.strip().lower()
            for part in str(arguments.get("kind") or "").split(",")
            if part.strip()
        }
        lifecycles = {
            part.strip().lower()
            for part in str(arguments.get("lifecycle") or "").split(",")
            if part.strip()
        }
        fmt = str(arguments.get("format") or "md").strip().lower() or "md"
        if fmt not in ("md", "json", "mermaid"):
            raise ValueError("format must be one of: md, json, mermaid")
        payload = build_timeline(
            kernel,
            spec_id=str(arguments.get("spec_id") or "").strip(),
            kinds=kinds or None,
            lifecycles=lifecycles or None,
            since=str(arguments.get("since") or "").strip(),
            until=str(arguments.get("until") or "").strip(),
            decisions_only=bool(arguments.get("decisions_only", False)),
            breaking_only=bool(arguments.get("breaking_only", False)),
            decision_id=str(arguments.get("decision") or "").strip(),
        )
        return format_timeline(payload, fmt=fmt), True, None, None
    if name == "get_acceptance_criteria":
        change = str(arguments.get("change") or "").strip()
        if not change:
            raise ValueError("change is required")
        raw_repo = str(arguments.get("repo") or "").strip()
        repo = Path(raw_repo).resolve() if raw_repo else kernel.spec_root.parent.resolve()
        payload = build_acceptance_criteria(kernel, change, repo=repo)
        if not payload.get("ok"):
            raise KeyError(f"unknown change: {change}")
        dom_ok, summary, rt = summarize_operation_outcome("get_acceptance_criteria", payload)
        return json.dumps(payload, indent=2), dom_ok, summary or None, rt
    if name == "record_evidence":
        change = str(arguments.get("change") or "").strip()
        if not change:
            raise ValueError("change is required")
        raw_repo = str(arguments.get("repo") or "").strip()
        repo = Path(raw_repo).resolve() if raw_repo else kernel.spec_root.parent.resolve()
        raw_refs = arguments.get("artifact_refs")
        if raw_refs is None:
            artifact_refs = None
        else:
            if not isinstance(raw_refs, list):
                raise ValueError("artifact_refs must be a list of non-empty strings")
            artifact_refs = []
            for item in raw_refs:
                if not isinstance(item, str) or not item.strip():
                    raise ValueError("artifact_refs must be a list of non-empty strings")
                artifact_refs.append(item.strip())
        payload = record_external_evidence(
            kernel,
            change,
            repo=repo,
            criterion_id=str(arguments.get("criterion_id") or ""),
            outcome=str(arguments.get("outcome") or ""),
            test_type=str(arguments.get("test_type") or ""),
            runner=str(arguments.get("runner") or ""),
            commit_sha=str(arguments.get("commit_sha") or ""),
            artifact_refs=artifact_refs,
            notes=str(arguments.get("notes") or ""),
            sensor_id=str(arguments.get("sensor_id") or ""),
        )
        if not payload.get("ok"):
            raise KeyError(f"unknown change: {change}")
        dom_ok, summary, rt = summarize_operation_outcome("record_evidence", payload)
        return json.dumps(payload, indent=2), dom_ok, summary or None, rt
    gaps_payload = list_gaps(kernel)
    dom_ok, summary, rt = summarize_operation_outcome("list_gaps", gaps_payload)
    return format_list_gaps(gaps_payload), dom_ok, summary or None, rt


def dispatch(name: str, arguments: dict[str, Any] | None) -> str:
    text, _domain_ok, _summary, _risk_tier = _dispatch_with_outcome(name, arguments)
    return text


def handle_message(message: dict[str, Any]) -> dict[str, Any] | None:
    method = message.get("method")
    msg_id = message.get("id")
    if method == "initialize":
        raw_params = message.get("params")
        params = raw_params if isinstance(raw_params, dict) else {}
        requested = str(params.get("protocolVersion") or "").strip()
        negotiated = (
            requested if requested in _SUPPORTED_PROTOCOL_VERSIONS else "2024-11-05"
        )
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": negotiated,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "specplane", "version": VERSION},
            },
        }
    if method == "notifications/initialized":
        return None
    if method == "ping":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {},
        }
    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {"tools": tool_descriptors()},
        }
    if method == "tools/call":
        raw_params = message.get("params")
        if raw_params is not None and not isinstance(raw_params, dict):
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {
                    "code": -32602,
                    "message": "Invalid params: expected object",
                },
            }
        params = raw_params or {}
        raw_args = params.get("arguments")
        if raw_args is not None and not isinstance(raw_args, dict):
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {
                    "code": -32602,
                    "message": "Invalid params: arguments must be an object",
                },
            }
        name = str(params.get("name") or "")
        arguments = raw_args or {}
        started = time.perf_counter()
        blast_target = (
            (str(arguments.get("id") or "").strip() or None) if name == "blast" else None
        )
        try:
            text, domain_ok, summary, risk_tier = _dispatch_with_outcome(name, arguments)
            record_command(name, 0 if domain_ok else 1, started, target_id=blast_target, invoked_via="mcp")
            _record_mcp_provenance(
                name,
                arguments,
                exit_code=0,
                domain_ok=domain_ok,
                summary=summary,
                risk_tier=risk_tier,
            )
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {"content": [{"type": "text", "text": text}]},
            }
        except Exception as exc:
            record_command(name, 1, started, target_id=blast_target, invoked_via="mcp")
            _record_mcp_provenance(name, arguments, exit_code=1, domain_ok=False)
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": str(exc)}],
                    "isError": True,
                },
            }
    if msg_id is None:
        return None
    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {"code": -32601, "message": f"method not found: {method}"},
    }


def _record_mcp_provenance(
    name: str,
    arguments: dict[str, Any],
    *,
    exit_code: int,
    domain_ok: bool | None = None,
    summary: dict[str, Any] | None = None,
    risk_tier: str | None = None,
) -> None:
    try:
        raw_sr = arguments.get("spec_root")
        spec_root: Path | None = None
        if raw_sr:
            spec_root = resolve_spec_root(Path(str(raw_sr)), Path.cwd())
        elif _default_spec_root is not None:
            spec_root = _default_spec_root
        else:
            spec_root = resolve_spec_root(None, Path.cwd())
        if spec_root is None:
            return
        raw_repo = str(arguments.get("repo") or "").strip()
        config_dir = Path(raw_repo).expanduser().resolve() if raw_repo else spec_root.parent.resolve()
        change_id = str(arguments.get("change") or "").strip() or None
        targets: list[str] = []
        for key in ("id", "target", "spec_id"):
            val = str(arguments.get(key) or "").strip()
            if val:
                targets.append(val)
        raw_cids = str(arguments.get("changed_ids") or "").strip()
        if raw_cids:
            targets.extend(p.strip() for p in raw_cids.split(",") if p.strip())
        append_provenance_event(
            config_dir,
            verb=name,
            exit_code=exit_code,
            domain_ok=domain_ok,
            caller="mcp",
            change_id=change_id,
            targets=targets,
            risk_tier=risk_tier,
            summary=summary,
            spec_root=spec_root,
        )
    except Exception:
        pass


def _is_binary_stream(stream: Any) -> bool:
    if isinstance(stream, (io.BufferedIOBase, io.RawIOBase)):
        return True
    mode = getattr(stream, "mode", "")
    return isinstance(mode, str) and "b" in mode


def _read_framed_bytes(
    stream: Any,
) -> tuple[str, dict[str, Any] | None, str | None] | None:
    while True:
        line = stream.readline()
        if line == b"":
            return None
        stripped = line.strip()
        if stripped == b"":
            continue
        first_line = stripped
        break

    if first_line.lower().startswith(b"content-length:"):
        header: dict[str, str] = {}
        current = first_line
        while True:
            if b":" in current:
                key_b, value_b = current.split(b":", 1)
                header[key_b.decode("latin-1").strip().lower()] = value_b.decode(
                    "latin-1"
                ).strip()
            next_line = stream.readline()
            if next_line == b"" or next_line.strip() == b"":
                break
            current = next_line.strip()
        raw_len = header.get("content-length", "")
        try:
            length = int(raw_len)
        except ValueError:
            return ("lsp", None, "Invalid Content-Length header")
        if length <= 0:
            return ("lsp", None, "Invalid Content-Length header")
        buf = bytearray()
        while len(buf) < length:
            chunk = stream.read(length - len(buf))
            if not chunk:
                return None
            buf.extend(chunk)
        try:
            text = bytes(buf).decode("utf-8")
        except UnicodeDecodeError as exc:
            return ("lsp", None, f"Parse error: {exc}")
        try:
            loaded = json.loads(text)
        except json.JSONDecodeError as exc:
            return ("lsp", None, f"Parse error: {exc}")
        if not isinstance(loaded, dict):
            return ("lsp", None, "Invalid JSON-RPC request: expected JSON object")
        return ("lsp", loaded, None)

    try:
        text = first_line.decode("utf-8")
    except UnicodeDecodeError as exc:
        return ("ndjson", None, f"Parse error: {exc}")
    try:
        loaded = json.loads(text)
    except json.JSONDecodeError as exc:
        return ("ndjson", None, f"Parse error: {exc}")
    if not isinstance(loaded, dict):
        return ("ndjson", None, "Invalid JSON-RPC request: expected JSON object")
    return ("ndjson", loaded, None)


def _read_framed_text(
    stream: Any,
) -> tuple[str, dict[str, Any] | None, str | None] | None:
    while True:
        line = stream.readline()
        if line == "":
            return None
        stripped = line.strip()
        if stripped == "":
            continue
        first_line = stripped
        break

    if first_line.lower().startswith("content-length:"):
        header: dict[str, str] = {}
        current = first_line
        while True:
            if ":" in current:
                key, value = current.split(":", 1)
                header[key.strip().lower()] = value.strip()
            next_line = stream.readline()
            if next_line == "" or next_line.strip() == "":
                break
            current = next_line.strip()
        raw_len = header.get("content-length", "")
        try:
            length = int(raw_len)
        except ValueError:
            return ("lsp", None, "Invalid Content-Length header")
        if length <= 0:
            return ("lsp", None, "Invalid Content-Length header")
        chars: list[str] = []
        read_bytes = 0
        while read_bytes < length:
            ch = stream.read(1)
            if ch == "":
                return None
            chars.append(ch)
            read_bytes += len(ch.encode("utf-8"))
        body = "".join(chars)
        try:
            loaded = json.loads(body)
        except json.JSONDecodeError as exc:
            return ("lsp", None, f"Parse error: {exc}")
        if not isinstance(loaded, dict):
            return ("lsp", None, "Invalid JSON-RPC request: expected JSON object")
        return ("lsp", loaded, None)

    try:
        loaded = json.loads(first_line)
    except json.JSONDecodeError as exc:
        return ("ndjson", None, f"Parse error: {exc}")
    if not isinstance(loaded, dict):
        return ("ndjson", None, "Invalid JSON-RPC request: expected JSON object")
    return ("ndjson", loaded, None)


def _read_framed(
    stdin: Any,
) -> tuple[str, dict[str, Any] | None, str | None] | None:
    if hasattr(stdin, "buffer") and stdin.buffer is not None:
        return _read_framed_bytes(stdin.buffer)
    if _is_binary_stream(stdin):
        return _read_framed_bytes(stdin)
    return _read_framed_text(stdin)


def _write_message(stdout: Any, reply: dict[str, Any], framing: str) -> None:
    payload_str = json.dumps(reply)
    payload_bytes = payload_str.encode("utf-8")
    target = None
    if hasattr(stdout, "buffer") and stdout.buffer is not None:
        target = stdout.buffer
    elif _is_binary_stream(stdout):
        target = stdout
    if target is not None:
        if framing == "lsp":
            target.write(
                b"Content-Length: "
                + str(len(payload_bytes)).encode("ascii")
                + b"\r\n\r\n"
                + payload_bytes
            )
        else:
            target.write(payload_bytes + b"\n")
        target.flush()
        return
    if framing == "lsp":
        stdout.write(f"Content-Length: {len(payload_bytes)}\r\n\r\n{payload_str}")
    else:
        stdout.write(payload_str + "\n")
    stdout.flush()


def serve(stdin=None, stdout=None) -> None:
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    while True:
        framed = _read_framed(stdin)
        if framed is None:
            return
        framing, message, parse_error = framed
        if parse_error is not None:
            _write_message(
                stdout,
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": parse_error},
                },
                framing,
            )
            continue
        assert message is not None
        reply = handle_message(message)
        if reply is None:
            continue
        _write_message(stdout, reply, framing)


if __name__ == "__main__":
    serve()
