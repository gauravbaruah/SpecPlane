#!/usr/bin/env python3
"""Local viewer: a read of retrieve, impact, list_gaps, and check_sync.

Generates a static site and serves it on 127.0.0.1. Does not walk the spec
tree itself, reimplement impact, or call a model.
"""

from __future__ import annotations

import argparse
import atexit
import copy
import dataclasses
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import webbrowser
import yaml
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
if __package__:
    from .impact import impact
    from .kernel import (
        PROVENANCE_LOG_REL,
        Change,
        Kernel,
        _apply_delta_patch,
        _date_str,
        _iter_delta_ops,
        _patch_touches,
        _read_decision_meta,
        _rename_target,
        build_change_projection,
        build_timeline,
        change_ledger,
        check_sync,
        ensure_dot_specplane_gitignore,
        format_viewer_change_url,
        lifecycle_summary,
        list_gaps,
        list_git_worktrees,
        load_changes,
        load_kernel,
        read_provenance_events,
        remove_viewer_hint,
        retrieve,
        success_sensors,
        write_viewer_hint,
    )
    from .telemetry import activity_mtime, activity_summary, project_root, project_token
    from .validate import VISIBILITY_VALUES, SpecDoc, as_str_list, dig, index_by_id, load_config, load_specs, resolve_spec_root
else:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    from impact import impact  # type: ignore[no-redef]  # noqa: E402
    from kernel import (  # type: ignore[no-redef]  # noqa: E402
        PROVENANCE_LOG_REL,
        Change,
        Kernel,
        _apply_delta_patch,
        _date_str,
        _iter_delta_ops,
        _patch_touches,
        _read_decision_meta,
        _rename_target,
        build_change_projection,
        build_timeline,
        change_ledger,
        check_sync,
        ensure_dot_specplane_gitignore,
        format_viewer_change_url,
        lifecycle_summary,
        list_gaps,
        list_git_worktrees,
        load_changes,
        load_kernel,
        read_provenance_events,
        remove_viewer_hint,
        retrieve,
        success_sensors,
        write_viewer_hint,
    )
    from telemetry import activity_mtime, activity_summary, project_root, project_token  # type: ignore[no-redef]  # noqa: E402
    from validate import VISIBILITY_VALUES, SpecDoc, as_str_list, dig, index_by_id, load_config, load_specs, resolve_spec_root  # type: ignore[no-redef]  # noqa: E402

def assets_dir() -> Path:
    """Checkout keeps viewer/ beside this file. A wheel keeps it inside the bundled kit."""
    local = ROOT / "viewer"
    if (local / "app.js").is_file():
        return local
    bundled = ROOT / "_specplane_kit" / "tools" / "specplane" / "viewer"
    if (bundled / "app.js").is_file():
        return bundled
    raise FileNotFoundError("viewer assets not found next to view.py")
MERMAID_VERSION = "10.9.3"
DEFAULT_PORT = 8765
WATCH_POLL_INTERVAL = 0.25
WATCH_DEBOUNCE_S = 0.15
LEVELS = ("system", "capability", "container", "component", "foundation", "change")
DELTA_KEYS = ("ADDED", "MODIFIED", "REMOVED")

PAYLOAD_GAPS: list[dict[str, str]] = []


def _branch(spec_root: Path) -> str:
    try:
        out = subprocess.run(
            ["git", "-C", str(spec_root), "rev-parse", "--abbrev-ref", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""
    return "" if out in ("", "HEAD") else out


def _read_change_folder(folder: Path) -> Change:
    data: dict[str, Any] = {}
    proposal = folder / "proposal.yaml"
    if proposal.is_file():
        try:
            loaded = yaml.safe_load(proposal.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except (yaml.YAMLError, OSError, UnicodeDecodeError):
            pass
    delta_path = folder / "delta.yaml"
    if delta_path.is_file():
        try:
            delta = yaml.safe_load(delta_path.read_text(encoding="utf-8"))
            if isinstance(delta, dict):
                data = {**delta, **data}
        except (yaml.YAMLError, OSError, UnicodeDecodeError):
            pass
    return Change(
        change_id=str(data.get("id") or data.get("change_id") or folder.name),
        kind=str(data.get("kind") or ""),
        status=str(data.get("status") or "archived"),
        promise_ids=as_str_list(data.get("promise_ids")),
        path=folder,
        data=data,
    )


def _archived_changes(spec_root: Path) -> list[Change]:
    """Folders under changes/_archive. They are not open changes."""
    root = spec_root / "changes" / "_archive"
    if not root.is_dir():
        return []
    return [
        _read_change_folder(folder)
        for folder in sorted(path for path in root.iterdir() if path.is_dir() and not path.name.startswith("."))
    ]


def _public_change(
    kernel: Any,
    change: Change,
    state: str,
    ledger_row: dict[str, Any] | None = None,
) -> dict[str, Any]:
    slug = change.path.name
    sensors = _viewer_sensors(change)
    is_archived = state == "archived"
    if state == "in-flight":
        sync = check_sync(kernel, list(change.promise_ids), slug)
        checked = {
            "coverage": sync.get("coverage"),
            "sensors": sync.get("sensors"),
            "behavior": sync.get("behavior"),
            "sensor_rows": sensors,
            "ok": bool(sync.get("ok")),
        }
        folder = "specs/changes/" + slug + "/"
    else:
        checked = {
            "coverage": "",
            "sensors": "declared" if sensors else "missing",
            "behavior": "unverified",
            "sensor_rows": sensors,
            "ok": False,
        }
        folder = ("specs/changes/_archive/" if is_archived else "specs/changes/") + slug + "/"

    decision_meta = _read_decision_meta(change)
    row = ledger_row or {}
    opened = str(row.get("opened") or _opened(change.data.get("opened")))
    opened_inferred = bool(row.get("opened_inferred", False))
    opened_source = str(row.get("opened_source") or ("explicit" if opened else "unknown"))
    promoted_at = str(row.get("promoted_at") or _date_str(change.data.get("promoted_at")))
    closed_at = str(row.get("closed_at") or _date_str(change.data.get("closed_at")))
    shipped_at = str(row.get("shipped_at") or promoted_at or closed_at)
    decision_summary = str(row.get("decision_summary") or decision_meta.get("summary") or "")
    decision_ids = list(row.get("decision_ids") or decision_meta.get("decision_ids") or [])
    payload: dict[str, Any] = {
        "id": slug,
        "kind": change.kind,
        "state": state,
        "status": str(change.status or state),
        "why": str(change.data.get("why") or "").strip(),
        "promise_ids": list(change.promise_ids),
        "opened": opened,
        "opened_inferred": opened_inferred,
        "opened_source": opened_source,
        "promoted_at": promoted_at,
        "closed_at": closed_at,
        "shipped_at": shipped_at,
        "promoted_commit": str(row.get("promoted_commit") or ""),
        "pr": str(row.get("pr") or ""),
        "delta": _delta(change.data),
        "folder": folder,
        "check_sync": checked,
        "decision": {
            "exists": bool(decision_meta.get("exists")),
            "status": str(row.get("decision_status") or decision_meta.get("status") or ""),
            "summary": decision_summary,
            "decision_ids": decision_ids,
            "supersedes": list(decision_meta.get("supersedes") or []),
            "superseded_by": str(decision_meta.get("superseded_by") or ""),
        },
    }
    raw_deferred = change.data.get("deferred")
    if isinstance(raw_deferred, dict):
        def_meta = {
            k: str(raw_deferred.get(k) or "").strip()
            for k in ("reason", "owner", "trigger", "due")
            if str(raw_deferred.get(k) or "").strip()
        }
        if def_meta:
            payload["deferred"] = def_meta
    raw_recovery = change.data.get("recovery")
    if isinstance(raw_recovery, dict):
        rec_meta = {
            k: raw_recovery.get(k) if isinstance(raw_recovery.get(k), int) else str(raw_recovery.get(k) or "").strip()
            for k in ("label", "source_pull_request", "source_commit")
            if raw_recovery.get(k) is not None and str(raw_recovery.get(k) or "").strip()
        }
        if rec_meta:
            payload["recovery"] = rec_meta
    raw_attempted = change.data.get("attempted")
    if isinstance(raw_attempted, (list, dict)) and len(raw_attempted) > 0:
        payload["has_attempted"] = True
    try:
        proj = build_change_projection(
            kernel,
            slug,
            promoted_commit=str(row.get("promoted_commit") or ""),
        )
        if proj is not None:
            proj["subgraph_mermaid"] = _subgraph_mermaid(proj)
            proj["subject_diagrams"] = _subject_diagrams_for_change(kernel, change, proj)
            payload["intent_diff"] = proj
    except Exception:
        pass
    return payload


_DIAGRAM_PATCH_ROOTS = (
    "flows",
    "entities",
    "uses_entities",
    "system_context.external_systems",
    "contracts",
    "implementation.contracts",
    "diagrams",
)


def _patch_touches_diagram(patch: dict[str, Any]) -> bool:
    if not isinstance(patch, dict) or not patch:
        return False
    return any(_patch_touches(patch, root) for root in _DIAGRAM_PATCH_ROOTS)


def _serialize_subject_diagram(
    spec_id: str,
    spec_level: str,
    diag: dict[str, Any],
    *,
    preview_mode: str = "live",
    live_mermaid: str = "",
    proposed_mermaid: str = "",
) -> dict[str, Any]:
    mermaid_src = str(proposed_mermaid or diag.get("mermaid") or "")
    item: dict[str, Any] = {
        "spec_id": spec_id,
        "spec_level": spec_level,
        "title": str(diag.get("title") or spec_id),
        "type": str(diag.get("type") or ""),
        "diagram_role": str(diag.get("diagram_role") or ""),
        "auto_projected": bool(diag.get("auto_projected")),
        "source": str(diag.get("source") or ""),
        "description": str(diag.get("description") or ""),
        "preview_mode": preview_mode,
        "mermaid": mermaid_src,
    }
    if preview_mode == "live_vs_proposed":
        item["live_mermaid"] = live_mermaid
        item["proposed_mermaid"] = proposed_mermaid
    elif preview_mode == "proposed_only":
        item["live_mermaid"] = ""
        item["proposed_mermaid"] = proposed_mermaid
    return item


def _subject_diagrams_for_change(
    kernel: Any,
    change: Change,
    projection: dict[str, Any],
) -> list[dict[str, Any]]:
    """Project live (and optional patched proposed) architecture/flow diagrams for subject specs."""
    subject_ids: list[str] = []
    seen_ids: set[str] = set()

    def _add_id(raw: Any) -> None:
        sid = str(raw or "").strip()
        if sid and sid not in seen_ids and sid in kernel.by_id:
            seen_ids.add(sid)
            subject_ids.append(sid)

    for pid in change.promise_ids:
        _add_id(pid)
    patches_by_id: dict[str, list[dict[str, Any]]] = {}
    for entry in _iter_delta_ops(change):
        row = entry.get("row") or {}
        raw_id = str(row.get("id") or "").strip()
        target_id = _rename_target(change, raw_id) if raw_id else ""
        if target_id:
            _add_id(target_id)
            patch = row.get("patch")
            if isinstance(patch, dict) and patch:
                patches_by_id.setdefault(target_id, []).append(patch)
    for key in ("ADDED", "REMOVED"):
        raw_list = change.data.get(key)
        if isinstance(raw_list, list):
            for row in raw_list:
                if isinstance(row, dict):
                    _add_id(row.get("id"))
    for d in projection.get("diffs") or []:
        if isinstance(d, dict):
            _add_id(d.get("id"))

    out: list[dict[str, Any]] = []
    for spec_id in subject_ids:
        doc = kernel.by_id.get(spec_id)
        if doc is None:
            continue
        live_diags = _diagrams_for_doc(doc)
        patches = [p for p in patches_by_id.get(spec_id, []) if _patch_touches_diagram(p)]
        if patches:
            patched_data = copy.deepcopy(doc.data)
            for patch in patches:
                _apply_delta_patch(patched_data, patch, spec_id)
            patched_doc = dataclasses.replace(doc, data=patched_data)
            prop_diags = _diagrams_for_doc(patched_doc)

            live_by_key: dict[tuple[str, str, str], dict[str, Any]] = {}
            for ld in live_diags:
                k = (
                    str(ld.get("title") or ""),
                    str(ld.get("diagram_role") or ""),
                    str(ld.get("type") or ""),
                )
                live_by_key.setdefault(k, ld)
            matched_keys: set[tuple[str, str, str]] = set()
            for idx, pd in enumerate(prop_diags):
                k = (
                    str(pd.get("title") or ""),
                    str(pd.get("diagram_role") or ""),
                    str(pd.get("type") or ""),
                )
                ld = live_by_key.get(k)
                if ld is not None:
                    matched_keys.add(k)
                elif idx < len(live_diags):
                    # Fallback match by same (diagram_role, type) when title changed
                    cand = live_diags[idx]
                    cand_k = (
                        str(cand.get("title") or ""),
                        str(cand.get("diagram_role") or ""),
                        str(cand.get("type") or ""),
                    )
                    if (
                        cand_k not in matched_keys
                        and str(cand.get("diagram_role") or "") == str(pd.get("diagram_role") or "")
                        and str(cand.get("type") or "") == str(pd.get("type") or "")
                    ):
                        ld = cand
                        matched_keys.add(cand_k)
                pm = str(pd.get("mermaid") or "")
                if ld is None:
                    out.append(
                        _serialize_subject_diagram(
                            spec_id,
                            doc.level,
                            pd,
                            preview_mode="proposed_only",
                            proposed_mermaid=pm,
                        )
                    )
                else:
                    lm = str(ld.get("mermaid") or "")
                    if lm != pm:
                        out.append(
                            _serialize_subject_diagram(
                                spec_id,
                                doc.level,
                                pd,
                                preview_mode="live_vs_proposed",
                                live_mermaid=lm,
                                proposed_mermaid=pm,
                            )
                        )
                    else:
                        out.append(
                            _serialize_subject_diagram(
                                spec_id, doc.level, pd, preview_mode="live"
                            )
                        )
        else:
            for ld in live_diags:
                out.append(
                    _serialize_subject_diagram(spec_id, doc.level, ld, preview_mode="live")
                )
    return out


def _subgraph_mermaid(projection: dict[str, Any]) -> str:
    """Build a color-coded flowchart LR for the Change Intent-Diff affected subgraph."""
    sg = projection.get("subgraph") or {}
    nodes = sg.get("nodes") or []
    edges = sg.get("edges") or []
    if not nodes:
        return ""
    ids = _SafeNodeIds()
    lines = [
        "flowchart LR",
        "  classDef added fill:#ccefd9,stroke:#15803d,color:#052e16,stroke-width:3px;",
        "  classDef modified fill:#fde3a7,stroke:#b45309,color:#451a03,stroke-width:3px;",
        "  classDef retired fill:#fccfcf,stroke:#b91c1c,color:#450a0a,stroke-width:3px;",
        "  classDef context fill:#e4e6eb,stroke:#64748b,color:#1e293b,stroke-width:2.5px;",
        "  classDef foundation fill:#e4e6eb,stroke:#475569,color:#1e293b,stroke-width:2.5px,stroke-dasharray:6 4;",
    ]
    node_keys: dict[str, str] = {}
    for node in nodes:
        raw_id = str(node.get("id") or "").strip()
        if not raw_id:
            continue
        key = ids.node_id(raw_id)
        node_keys[raw_id] = key
        role = str(node.get("role") or "context")
        is_terminal = bool(node.get("terminal"))
        label = _mermaid_label(raw_id + (" (terminal)" if is_terminal else ""))
        if is_terminal:
            lines.append(f'  {key}[["{label}"]]')
            cls = "foundation" if role == "context" else role
        else:
            lines.append(f'  {key}["{label}"]')
            cls = role if role in {"added", "modified", "retired", "context"} else "context"
        lines.append(f"  class {key} {cls};")
    for edge in edges:
        src = str(edge.get("from") or "").strip()
        dst = str(edge.get("to") or "").strip()
        kind = _mermaid_label(edge.get("kind") or "")
        if src in node_keys and dst in node_keys:
            if kind:
                lines.append(f'  {node_keys[src]} -->|"{kind}"| {node_keys[dst]}')
            else:
                lines.append(f"  {node_keys[src]} --> {node_keys[dst]}")
    return "\n".join(lines)


def _opened(value: Any) -> str:
    text = value.isoformat() if hasattr(value, "isoformat") else str(value or "").strip()
    if len(text) >= 10 and text[4:5] == "-" and text[7:8] == "-":
        return text[:10]
    return ""


def _serialize_decisions(kernel: Any) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for d in getattr(kernel, "decisions", []) or []:
        rows.append(
            {
                "id": d.decision_id,
                "title": str((d.data or {}).get("title") or d.summary or d.decision_id).strip(),
                "status": d.status,
                "date": d.date,
                "domain": d.domain,
                "summary": d.summary,
                "change_id": d.change_id,
                "affected_spec_ids": list(d.affected_spec_ids),
                "supersedes": list(d.supersedes),
                "superseded_by": list(d.superseded_by),
                "ref": _rel_display(d.path, kernel.spec_root),
                "body": d.body,
            }
        )
    return rows


def build_payload(
    kernel: Any,
    project_id: str | None = None,
    *,
    watch: bool = False,
    parse_errors: list[dict[str, str]] | None = None,
    use_kernel_archived: bool = False,
    branch_override: str | None = None,
) -> dict[str, Any]:
    records: dict[str, Any] = {}
    for doc in sorted(kernel.docs, key=lambda item: item.spec_id):
        row = retrieve(kernel, doc.spec_id)
        if row is None:
            continue
        records[doc.spec_id] = _record(row, doc, kernel)

    ledger = change_ledger(kernel)
    ledger_by_id: dict[str, dict[str, Any]] = {}
    for row in ledger.get("rows") or []:
        cid = str(row.get("change_id") or "").strip()
        if cid:
            ledger_by_id[cid] = row

    changes: list[dict[str, Any]] = []
    for change in kernel.changes:
        state = "in-flight" if change.open else (str(change.status or "closed").strip().lower() or "closed")
        lrow = ledger_by_id.get(change.change_id) or ledger_by_id.get(change.path.name)
        changes.append(_public_change(kernel, change, state, ledger_row=lrow))
    archived_list = list(kernel.archived) if use_kernel_archived else _archived_changes(kernel.spec_root)
    for change in archived_list:
        lrow = ledger_by_id.get(change.change_id) or ledger_by_id.get(change.path.name)
        changes.append(_public_change(kernel, change, "archived", ledger_row=lrow))

    impacts: dict[str, Any] = {}
    for spec_id in records:
        payload = impact(kernel, spec_id)
        if payload is not None:
            impacts[spec_id] = payload
    for change in changes:
        payload = impact(kernel, change["id"])
        if payload is not None:
            impacts["change:" + change["id"]] = payload

    for spec_id, record in records.items():
        record["projections"] = projections_for(record, impacts.get(spec_id))
    for change in changes:
        change["projections"] = change_projections(impacts.get("change:" + change["id"]))

    return {
        "records": records,
        "changes": changes,
        "decisions": _serialize_decisions(kernel),
        "timeline": build_timeline(kernel, ledger=ledger),
        "gaps": list_gaps(kernel),
        "impacts": impacts,
        "payload_gaps": PAYLOAD_GAPS,
        "parse_errors": list(parse_errors or []),
        "mermaid": MERMAID_VERSION,
        "context": {
            "spec_root": kernel.spec_root.name,
            "branch": branch_override if branch_override is not None else _branch(kernel.spec_root),
            "watch": bool(watch),
        },
        "activity": activity_summary(project_id=project_id) if project_id is not None else activity_summary(),
        "provenance": read_provenance_events(
            kernel.spec_root.resolve().parent,
            limit=200,
            include_worktrees=True,
        ),
    }


def projections_for(record: dict[str, Any], graph: dict[str, Any] | None) -> list[str]:
    """One slot. Empty projections are omitted. Sequence is not its own tab."""
    names = ["map"]
    if _others(graph, record["id"]):
        names.append("blast")
    if record.get("links"):
        names.append("layers")
    if _journey(graph, record["id"]):
        names.append("journey")
    if record.get("diagrams"):
        names.append("diagrams")
    if _data(graph, record["id"]):
        names.append("data")
    return names


def change_projections(graph: dict[str, Any] | None) -> list[str]:
    if graph and graph.get("affected"):
        return ["blast"]
    return []


def _filled(value: Any) -> str:
    return str(value or "").strip()


def _history(doc: Any) -> dict[str, Any]:
    meta = doc.meta or {}
    history: dict[str, Any] = {}
    for key in ("version", "introduced_in", "last_updated", "owner"):
        text = _filled(meta.get(key))
        if text:
            history[key] = text
    changelog: list[dict[str, Any]] = []
    raw_log = doc.data.get("changelog")
    if isinstance(raw_log, list):
        for entry in raw_log:
            if not isinstance(entry, dict):
                continue
            date = _filled(entry.get("date"))
            summary = _filled(entry.get("summary"))
            if not date and not summary:
                continue
            item: dict[str, Any] = {"date": date, "summary": summary}
            author = _filled(entry.get("author"))
            if author:
                item["author"] = author
            if entry.get("breaking") is True:
                item["breaking"] = True
            changelog.append(item)
    if changelog:
        history["changelog"] = changelog
    refs: list[dict[str, str]] = []
    raw_refs = doc.data.get("refs")
    if isinstance(raw_refs, list):
        for ref in raw_refs:
            if not isinstance(ref, dict):
                continue
            item = {
                key: _filled(ref.get(key))
                for key in ("id", "title", "type", "path", "url")
                if _filled(ref.get(key))
            }
            if item:
                refs.append(item)
    if refs:
        history["refs"] = refs
    realization = dig(doc.data, "implementation", "realization")
    paths = realization.get("paths") if isinstance(realization, dict) else None
    if isinstance(paths, list):
        cleaned = [_filled(path) for path in paths if _filled(path)]
        if cleaned:
            history["realization_paths"] = cleaned
    return history


def _validation_checks(doc: Any) -> dict[str, Any]:
    validation = dig(doc.data, "implementation", "validation") if doc is not None else None
    if not isinstance(validation, dict):
        return {"declared": False}
    criteria = validation.get("acceptance_criteria")
    count = len([item for item in criteria if _filled(item)]) if isinstance(criteria, list) else 0
    strategy = validation.get("test_strategy")
    names = [str(name) for name, value in strategy.items() if _filled(value)] if isinstance(strategy, dict) else []
    checks: dict[str, Any] = {"declared": bool(count or names)}
    if count:
        checks["acceptance"] = count
    if names:
        checks["strategies"] = names
    return checks


def _trace(kernel: Any, doc: Any) -> dict[str, Any]:
    metrics = doc.data.get("success_metrics")
    targets = metrics.get("targets") if isinstance(metrics, dict) and isinstance(metrics.get("targets"), dict) else {}
    derived = metrics.get("derived_from") if isinstance(metrics, dict) and isinstance(metrics.get("derived_from"), dict) else {}
    emitters: dict[str, str] = {}
    raw_events = doc.data.get("analytics_events")
    if isinstance(raw_events, list):
        for event in raw_events:
            if not isinstance(event, dict):
                continue
            name = _filled(event.get("name"))
            if name:
                emitters[name] = _filled(event.get("emitted_by"))
    rows: list[dict[str, Any]] = []
    for name, value in targets.items():
        label = _filled(name)
        text = _filled(value)
        if not label or not text:
            continue
        sources = derived.get(name)
        if isinstance(sources, str):
            sources = [sources]
        measured: list[dict[str, Any]] = []
        if isinstance(sources, list):
            for source in sources:
                event = _filled(source)
                if not event:
                    continue
                emitted = emitters.get(event, "")
                item: dict[str, Any] = {"name": event}
                if emitted:
                    item["emitted_by"] = emitted
                    target = kernel.by_id.get(emitted)
                    item["checks"] = _validation_checks(target) if target is not None else {"missing": True}
                measured.append(item)
        row: dict[str, Any] = {"name": label, "value": text}
        if measured:
            row["measured_by"] = measured
        rows.append(row)
    sensors: list[dict[str, str]] = []
    for change in kernel.changes:
        if not change.open:
            continue
        for sensor in success_sensors(change):
            if sensor.get("promise") == doc.spec_id:
                sensors.append({"change": change.path.name, "must": sensor["must"]})
    trace: dict[str, Any] = {}
    if rows:
        trace["targets"] = rows
    if sensors:
        trace["sensors"] = sensors
    return trace


def _bit_meaning(value: str) -> str:
    return {
        "live": "Promoted canonical spec in the live model",
        "inferred": "Recovered from code; not part of the live model until accepted",
        "replaced": "Retired or superseded; kept so history resolves",
    }.get(value, "Canonical spec state")


def _acceptance_meaning(value: str) -> str:
    return {
        "accepted": "Accepted as current promised behavior",
        "pending": "Awaiting human or QA acceptance sign-off",
        "rejected": "Rejected during review or acceptance verification",
        "deferred": "Acceptance intentionally deferred",
    }.get(value, "Acceptance state")


def _activation_meaning(value: str) -> str:
    return {
        "on": "Enabled in runtime",
        "pilot": "Enabled for pilot or partial rollout only",
        "off": "Merged dark — disabled in runtime",
    }.get(value, "Runtime activation state")


class _SafeNodeIds:
    """Collision-safe deterministic Mermaid node ID registry."""

    def __init__(self, prefix: str = "") -> None:
        self._prefix = prefix
        self._raw_to_id: dict[str, str] = {}
        self._id_to_raw: dict[str, str] = {}

    def node_id(self, raw: Any, *, prefix: str | None = None) -> str:
        raw_text = str(raw or "").strip()
        pfx = prefix if prefix is not None else self._prefix
        cache_key = f"{pfx}:{raw_text}"
        if cache_key in self._raw_to_id:
            return self._raw_to_id[cache_key]
        cleaned = re.sub(r"[^A-Za-z0-9_]", "_", raw_text)
        cleaned = re.sub(r"_+", "_", cleaned).strip("_")
        if not cleaned:
            cleaned = "node"
        if cleaned[0].isdigit():
            cleaned = f"n_{cleaned}"
        base = f"{pfx}_{cleaned}" if pfx else cleaned
        candidate = base
        if candidate in self._id_to_raw and self._id_to_raw[candidate] != raw_text:
            digest = hashlib.sha1(raw_text.encode("utf-8")).hexdigest()[:6]
            candidate = f"{base}_{digest}"
            n = 2
            while candidate in self._id_to_raw and self._id_to_raw[candidate] != raw_text:
                candidate = f"{base}_{digest}_{n}"
                n += 1
        self._raw_to_id[cache_key] = candidate
        self._id_to_raw[candidate] = raw_text
        return candidate


def _mermaid_id(prefix: str, text: str, index: int) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", str(text or "").strip())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    if not cleaned:
        cleaned = f"n{index}"
    return f"{prefix}_{cleaned}_{index}"


def _mermaid_label(text: Any) -> str:
    cleaned = re.sub(r"\s+", " ", str(text or "").strip())
    return cleaned.replace('"', "'")


def _state_id(text: Any, fallback: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", str(text or "").strip())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return cleaned or fallback


def _authored_diagrams(doc: Any) -> list[dict[str, Any]]:
    raw = doc.data.get("diagrams")
    if not isinstance(raw, list):
        return []
    diagrams: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        row: dict[str, Any] = {}
        for key in ("type", "title", "description", "mermaid", "diagram_role"):
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                row[key] = value.strip()
        if row.get("type") or row.get("mermaid"):
            diagrams.append(row)
    return diagrams


def _auto_project_flow_diagrams(doc: Any) -> list[dict[str, Any]]:
    raw_flows = doc.data.get("flows")
    if not isinstance(raw_flows, list):
        return []
    out: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_flows):
        if not isinstance(item, dict):
            continue
        raw_stages = item.get("stages") or item.get("steps")
        stages = [
            _filled(s if isinstance(s, str) else (s.get("name") or s.get("id") if isinstance(s, dict) else ""))
            for s in (raw_stages if isinstance(raw_stages, list) else [])
        ]
        stages = [s for s in stages if s]
        outcomes = item.get("outcomes") if isinstance(item.get("outcomes"), dict) else {}
        outcome_items = [
            (_filled(k), _filled(", ".join(as_str_list(v)) if isinstance(v, list) else v))
            for k, v in outcomes.items()
            if _filled(k) and _filled(", ".join(as_str_list(v)) if isinstance(v, list) else v)
        ]

        # Support flows declaring lifecycle (malloc/use/free, create/use/delete) or information without stages
        lc_steps: list[str] = []
        raw_lc = item.get("lifecycle")
        if isinstance(raw_lc, dict):
            ordered_keys = ["malloc", "create", "acquire", "use", "update", "free", "delete", "cleanup"]
            seen_keys: set[str] = set()
            for key in [*ordered_keys, *raw_lc.keys()]:
                if key in seen_keys or key not in raw_lc:
                    continue
                seen_keys.add(key)
                val = _filled(", ".join(as_str_list(raw_lc[key])) if isinstance(raw_lc[key], list) else raw_lc[key])
                if val:
                    lc_steps.append(f"{key}: {val}")
        elif isinstance(raw_lc, list):
            lc_steps = [_filled(x) for x in raw_lc if _filled(x)]
        elif isinstance(raw_lc, str) and _filled(raw_lc):
            lc_steps = [_filled(raw_lc)]

        info_steps: list[str] = []
        raw_info = item.get("information")
        if isinstance(raw_info, dict):
            for k, v in raw_info.items():
                ks = _filled(k)
                vs = _filled(", ".join(as_str_list(v)) if isinstance(v, list) else v)
                if ks and vs:
                    info_steps.append(f"{ks}: {vs}")
        elif isinstance(raw_info, list):
            info_steps = [_filled(x) for x in raw_info if _filled(x)]
        elif isinstance(raw_info, str) and _filled(raw_info):
            info_steps = [_filled(raw_info)]

        if not stages and not outcome_items and not lc_steps and not info_steps:
            continue
        flow_id = _filled(item.get("id") or item.get("name") or f"flow_{idx + 1}")
        goal = _filled(item.get("goal") or item.get("description"))
        ids = _SafeNodeIds()
        lines = ["flowchart LR"]
        prev_node = ""
        anchor_node = ""
        if stages:
            for s_idx, stage in enumerate(stages):
                node_id = ids.node_id(f"{s_idx}:{stage}", prefix="S")
                lines.append(f'  {node_id}["{_mermaid_label(stage)}"]')
                if prev_node:
                    lines.append(f"  {prev_node} --> {node_id}")
                else:
                    anchor_node = node_id
                prev_node = node_id
            if lc_steps:
                lines.append("  subgraph Lifecycle")
                lc_prev = ""
                lc_first = ""
                for l_idx, lc in enumerate(lc_steps):
                    lc_id = ids.node_id(f"{l_idx}:{lc}", prefix="L")
                    lines.append(f'    {lc_id}["{_mermaid_label(lc)}"]')
                    if lc_prev:
                        lines.append(f"    {lc_prev} --> {lc_id}")
                    else:
                        lc_first = lc_id
                    lc_prev = lc_id
                lines.append("  end")
                if anchor_node and lc_first:
                    lines.append(f"  {anchor_node} -.-> {lc_first}")
        elif lc_steps:
            for l_idx, lc in enumerate(lc_steps):
                node_id = ids.node_id(f"{l_idx}:{lc}", prefix="S")
                lines.append(f'  {node_id}["{_mermaid_label(lc)}"]')
                if prev_node:
                    lines.append(f"  {prev_node} --> {node_id}")
                else:
                    anchor_node = node_id
                prev_node = node_id
        else:
            start_id = ids.node_id(flow_id, prefix="F")
            lines.append(f'  {start_id}["{_mermaid_label(flow_id)}"]')
            anchor_node = start_id
            prev_node = start_id

        if info_steps:
            # Render information items non-sequentially (never fabricate linear ordering)
            link_src = anchor_node or prev_node
            lines.append("  subgraph Information")
            info_nodes: list[str] = []
            for i_idx, info in enumerate(info_steps):
                i_id = ids.node_id(f"{i_idx}:{info}", prefix="I")
                lines.append(f'    {i_id}["{_mermaid_label(info)}"]')
                info_nodes.append(i_id)
            lines.append("  end")
            if link_src:
                for i_id in info_nodes:
                    lines.append(f"  {link_src} -.-> {i_id}")

        for o_idx, (ok_key, ok_val) in enumerate(outcome_items):
            out_id = ids.node_id(f"{o_idx}:{ok_key}", prefix="O")
            lines.append(f'  {out_id}(["{_mermaid_label(ok_key + ": " + ok_val)}"])')
            lines.append(f"  {prev_node} --> {out_id}")
        row: dict[str, Any] = {
            "type": "flowchart",
            "title": f"Flow: {flow_id}",
            "mermaid": "\n".join(lines),
            "auto_projected": True,
            "diagram_role": "flow_projection",
            "source": "flows",
        }
        if goal:
            row["description"] = goal
        out.append(row)
    return out


def _auto_project_external_systems_diagram(doc: Any) -> list[dict[str, Any]]:
    ctx = doc.data.get("system_context")
    if not isinstance(ctx, dict):
        return []
    raw_ext = ctx.get("external_systems")
    if not isinstance(raw_ext, list) or not raw_ext:
        return []
    actors = as_str_list(ctx.get("actors"))
    lines = ["flowchart LR"]
    sys_node = _mermaid_id("SYS", doc.spec_id, 0)
    lines.append(f'  {sys_node}["{_mermaid_label(doc.spec_id)}"]')
    for a_idx, actor in enumerate(actors):
        a_node = _mermaid_id("ACT", actor, a_idx)
        lines.append(f'  {a_node}(["{_mermaid_label(actor)}"])')
        lines.append(f"  {a_node} --> {sys_node}")
    added = 0
    for e_idx, ext in enumerate(raw_ext):
        if isinstance(ext, str):
            label = _filled(ext)
            if not label:
                continue
            e_node = _mermaid_id("EXT", label, e_idx)
            lines.append(f'  {e_node}["{_mermaid_label(label)}"]')
            lines.append(f"  {sys_node} --> {e_node}")
            added += 1
        elif isinstance(ext, dict):
            ext_name = _filled(ext.get("name") or ext.get("id"))
            if not ext_name:
                continue
            e_node = _mermaid_id("EXT", ext.get("id") or ext_name, e_idx)
            lines.append(f'  {e_node}["{_mermaid_label(ext_name)}"]')
            edge_bits = [bit for bit in (_filled(ext.get("owner_component")), _filled(ext.get("failure_mode"))) if bit]
            if edge_bits:
                lines.append(f'  {sys_node} -->|"{_mermaid_label(" · ".join(edge_bits))}"| {e_node}')
            else:
                lines.append(f"  {sys_node} --> {e_node}")
            added += 1
    if not added:
        return []
    return [{
        "type": "flowchart",
        "title": "System Context & External Systems",
        "description": "Auto-projected from system_context.external_systems.",
        "mermaid": "\n".join(lines),
        "auto_projected": True,
        "diagram_role": "system_context",
        "source": "system_context.external_systems",
    }]


def _auto_project_entity_diagrams(doc: Any) -> list[dict[str, Any]]:
    raw_entities = doc.data.get("entities")
    if not isinstance(raw_entities, list) or not raw_entities:
        return []
    out: list[dict[str, Any]] = []
    for idx, entity in enumerate(raw_entities):
        if not isinstance(entity, dict):
            continue
        ent_id = _filled(entity.get("id") or entity.get("name") or f"entity_{idx + 1}")
        ent_name = _filled(entity.get("name") or ent_id)
        states = as_str_list(entity.get("states"))
        terminals = set(as_str_list(entity.get("terminal_states")))
        raw_trans = entity.get("transitions") if isinstance(entity.get("transitions"), list) else []
        if not states and not raw_trans:
            continue
        state_ids = _SafeNodeIds()
        lines = ["stateDiagram-v2"]
        all_states: list[str] = []
        seen_state_names: set[str] = set()
        for s in states:
            if s not in seen_state_names:
                seen_state_names.add(s)
                all_states.append(s)
        for tr in raw_trans:
            if isinstance(tr, dict):
                for key in ("from", "to"):
                    val = _filled(tr.get(key))
                    if val and val not in seen_state_names:
                        seen_state_names.add(val)
                        all_states.append(val)
        for term in sorted(terminals):
            if term and term not in seen_state_names:
                seen_state_names.add(term)
                all_states.append(term)
        for raw_state in all_states:
            sid = state_ids.node_id(raw_state)
            if sid != raw_state:
                lines.append(f'  state "{_mermaid_label(raw_state)}" as {sid}')
        if states:
            first_id = state_ids.node_id(states[0])
            lines.append(f"  [*] --> {first_id}")
        seen_edges: set[tuple[str, str, str]] = set()
        for t_idx, tr in enumerate(raw_trans):
            if not isinstance(tr, dict):
                continue
            src = _filled(tr.get("from"))
            dst = _filled(tr.get("to"))
            if not src or not dst:
                continue
            src_id = state_ids.node_id(src)
            dst_id = state_ids.node_id(dst)
            trigger = _filled(tr.get("trigger") or tr.get("actor"))
            key = (src_id, dst_id, trigger)
            if key in seen_edges:
                continue
            seen_edges.add(key)
            if trigger:
                lines.append(f"  {src_id} --> {dst_id} : {_mermaid_label(trigger)}")
            else:
                lines.append(f"  {src_id} --> {dst_id}")
        if not raw_trans and len(states) > 1:
            for s_idx in range(len(states) - 1):
                a_id = state_ids.node_id(states[s_idx])
                b_id = state_ids.node_id(states[s_idx + 1])
                lines.append(f"  {a_id} --> {b_id}")
        for term in sorted(terminals):
            lines.append(f"  {state_ids.node_id(term)} --> [*]")
        out.append({
            "type": "state",
            "title": f"Entity Lifecycle: {ent_name}",
            "description": f"Auto-projected state lifecycle for {ent_id}.",
            "mermaid": "\n".join(lines),
            "auto_projected": True,
            "diagram_role": "entity_lifecycle",
            "source": "entities",
        })
    return out


def _er_entity_id(raw: Any) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", str(raw or "").strip())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return cleaned or "ENTITY"


_CARDINALITY_OP_MAP: dict[str, str] = {
    "1:1": "||--||",
    "one_to_one": "||--||",
    "one-to-one": "||--||",
    "1:0..1": "||--o|",
    "1:0..1?": "||--o|",
    "one_to_zero_or_one": "||--o|",
    "one-to-zero-or-one": "||--o|",
    "1:n": "||--o{",
    "1:0..*": "||--o{",
    "1:*": "||--o{",
    "one_to_many": "||--o{",
    "one-to-many": "||--o{",
    "one_to_zero_or_more": "||--o{",
    "1:1..*": "||--|{",
    "1:+": "||--|{",
    "one_to_one_or_more": "||--|{",
    "one-to-one-or-more": "||--|{",
    "n:1": "}o--||",
    "*:1": "}o--||",
    "many_to_one": "}o--||",
    "many-to-one": "}o--||",
    "n:m": "}o--o{",
    "m:n": "}o--o{",
    "*:*": "}o--o{",
    "many_to_many": "}o--o{",
    "many-to-many": "}o--o{",
}


def _mermaid_cardinality_op(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    norm = re.sub(r"\s+", "", raw.strip().lower())
    return _CARDINALITY_OP_MAP.get(norm)


def _auto_project_er_diagram(doc: Any) -> list[dict[str, Any]]:
    """Auto-project truthful entity schemas (erDiagram for fields/declared cardinality, neutral flowchart otherwise)."""
    entities_map: dict[str, list[tuple[str, str]]] = {}
    er_edges: list[tuple[str, str, str, str]] = []
    neutral_edges: list[tuple[str, str, str, str]] = []  # (src, dst, kind, label)
    has_fields = False

    def _add_rel(src: str, dst: str, label: str, cardinality_raw: Any) -> None:
        op = _mermaid_cardinality_op(cardinality_raw)
        if op is not None:
            er_edges.append((src, op, dst, label))
        else:
            neutral_edges.append((src, dst, "rel", f"{label} (cardinality unknown)"))

    raw_entities = doc.data.get("entities")
    if isinstance(raw_entities, list):
        for ent in raw_entities:
            if not isinstance(ent, dict):
                continue
            eid = _filled(ent.get("id") or ent.get("name"))
            if not eid:
                continue
            fields: list[tuple[str, str]] = []
            raw_fields = ent.get("fields") or ent.get("attributes")
            if isinstance(raw_fields, list) and raw_fields:
                has_fields = True
                for f in raw_fields:
                    if isinstance(f, str) and _filled(f):
                        fields.append(("string", _er_entity_id(f)))
                    elif isinstance(f, dict):
                        fname = _er_entity_id(f.get("name") or f.get("id"))
                        ftype = _er_entity_id(f.get("type") or "string").lower()
                        if fname:
                            fields.append((ftype, fname))
            elif isinstance(raw_fields, dict) and raw_fields:
                has_fields = True
                for fname, fmeta in raw_fields.items():
                    ftype = _er_entity_id(fmeta.get("type") if isinstance(fmeta, dict) else (fmeta or "string")).lower()
                    fields.append((ftype, _er_entity_id(fname)))
            entities_map[eid] = fields
            raw_rels = ent.get("relationships")
            if isinstance(raw_rels, list) and raw_rels:
                for rel in raw_rels:
                    if isinstance(rel, dict):
                        target = _filled(rel.get("target") or rel.get("to") or rel.get("entity"))
                        label = _filled(rel.get("label") or rel.get("type") or "rel")
                        if target:
                            entities_map.setdefault(target, [])
                            _add_rel(eid, target, label, rel.get("cardinality"))
                    elif isinstance(rel, str) and _filled(rel):
                        target = _filled(rel)
                        entities_map.setdefault(target, [])
                        _add_rel(eid, target, "rel", None)
            disposal = ent.get("disposal")
            if isinstance(disposal, dict):
                for target in as_str_list(disposal.get("delete_cascade")):
                    entities_map.setdefault(target, [])
                    neutral_edges.append((eid, target, "cascade_delete", "cascade_delete"))

    raw_uses = as_str_list(doc.data.get("uses_entities"))
    if raw_uses and entities_map:
        first_owned = next(iter(entities_map))
        for u in raw_uses:
            entities_map.setdefault(u, [])
            if u != first_owned:
                neutral_edges.append((first_owned, u, "uses", "uses"))

    contracts = doc.data.get("contracts")
    if not isinstance(contracts, dict):
        contracts = dig(doc.data, "implementation", "contracts")
    if isinstance(contracts, dict):
        models = contracts.get("data_models")
        top_rels = contracts.get("relationships")
        if isinstance(top_rels, list) and top_rels and isinstance(models, dict) and models:
            for rel in top_rels:
                if isinstance(rel, dict):
                    src = _filled(rel.get("from") or rel.get("source"))
                    dst = _filled(rel.get("to") or rel.get("target"))
                    lbl = _filled(rel.get("label") or rel.get("type") or "rel")
                    if src and dst:
                        entities_map.setdefault(src, [])
                        entities_map.setdefault(dst, [])
                        _add_rel(src, dst, lbl, rel.get("cardinality"))
        if isinstance(models, dict):
            for mname, mdef in models.items():
                if not isinstance(mdef, dict):
                    continue
                mrels = mdef.get("relationships")
                if isinstance(mrels, list) and mrels:
                    entities_map.setdefault(str(mname), [])
                    for rel in mrels:
                        if isinstance(rel, dict):
                            dst = _filled(rel.get("target") or rel.get("to"))
                            lbl = _filled(rel.get("label") or rel.get("type") or "rel")
                            if dst:
                                entities_map.setdefault(dst, [])
                                _add_rel(str(mname), dst, lbl, rel.get("cardinality"))

    out: list[dict[str, Any]] = []
    if (has_fields or er_edges) and entities_map:
        er_ids = _SafeNodeIds()
        er_entities_to_emit = set(
            eid for eid, flds in entities_map.items() if flds
        )
        for src, _op, dst, _lbl in er_edges:
            er_entities_to_emit.add(src)
            er_entities_to_emit.add(dst)
        if not er_entities_to_emit:
            er_entities_to_emit = set(entities_map.keys())
        lines = ["erDiagram"]
        for eid, fields in entities_map.items():
            if eid not in er_entities_to_emit:
                continue
            node = er_ids.node_id(eid)
            lines.append(f"  {node} {{")
            for ftype, fname in fields:
                lines.append(f"    {ftype} {fname}")
            lines.append("  }")
        seen_er: set[tuple[str, str, str, str]] = set()
        for src, op, dst, lbl in er_edges:
            key = (er_ids.node_id(src), op, er_ids.node_id(dst), lbl)
            if key in seen_er:
                continue
            seen_er.add(key)
            lines.append(f'  {key[0]} {key[1]} {key[2]} : "{_mermaid_label(lbl)}"')
        out.append({
            "type": "erDiagram",
            "title": f"Data Model & Declared Cardinalities ({doc.spec_id})",
            "description": "Auto-projected from declared entity schemas and explicit cardinalities.",
            "mermaid": "\n".join(lines),
            "auto_projected": True,
            "diagram_role": "data_persistence",
            "source": "entities",
        })

    if neutral_edges:
        flow_ids = _SafeNodeIds()
        lines = ["flowchart LR"]
        referenced: list[str] = []
        seen_nodes: set[str] = set()
        for src, dst, _kind, _lbl in neutral_edges:
            for endpoint in (src, dst):
                if endpoint not in seen_nodes:
                    seen_nodes.add(endpoint)
                    referenced.append(endpoint)
        for raw_name in referenced:
            nid = flow_ids.node_id(raw_name)
            lines.append(f'  {nid}["{_mermaid_label(raw_name)}"]')
        seen_neutral: set[tuple[str, str, str, str]] = set()
        for src, dst, kind, lbl in neutral_edges:
            s_id = flow_ids.node_id(src)
            d_id = flow_ids.node_id(dst)
            key = (s_id, d_id, kind, lbl)
            if key in seen_neutral:
                continue
            seen_neutral.add(key)
            arrow = "==>" if kind == "cascade_delete" else "-.->"
            lines.append(f'  {s_id} {arrow}|"{_mermaid_label(lbl)}"| {d_id}')
        out.append({
            "type": "flowchart",
            "title": f"Entity Relationships & Dependencies ({doc.spec_id})",
            "description": "Neutral relationship, dependency, and deletion-cascade map without invented cardinality.",
            "mermaid": "\n".join(lines),
            "auto_projected": True,
            "diagram_role": "data_persistence",
            "source": "entities",
        })

    return out


def _auto_project_diagrams(doc: Any) -> list[dict[str, Any]]:
    diagrams: list[dict[str, Any]] = []
    diagrams.extend(_auto_project_external_systems_diagram(doc))
    diagrams.extend(_auto_project_flow_diagrams(doc))
    diagrams.extend(_auto_project_entity_diagrams(doc))
    diagrams.extend(_auto_project_er_diagram(doc))
    return diagrams


def _diagrams_for_doc(doc: Any) -> list[dict[str, Any]]:
    authored = _authored_diagrams(doc)
    return authored if authored else _auto_project_diagrams(doc)


def _record(row: dict[str, Any], doc: Any, kernel: Any) -> dict[str, Any]:
    live = row.get("live") if isinstance(row.get("live"), dict) else None
    declared = row.get("declared") if isinstance(row.get("declared"), dict) else None
    shown = live if live is not None else declared
    lc = lifecycle_summary(doc)
    meta = doc.meta or {}
    links: list[dict[str, str]] = []
    if shown:
        for spec_id in shown.get("realized_by_components") or []:
            links.append({"rel": "realized_by", "id": spec_id})
        for spec_id in shown.get("realized_by_containers") or []:
            links.append({"rel": "realized_by", "id": spec_id})
        for spec_id in shown.get("implements") or []:
            links.append({"rel": "implements", "id": spec_id})
        for spec_id in shown.get("uses") or []:
            links.append({"rel": "uses", "id": spec_id})
        for spec_id in shown.get("depends_on") or []:
            links.append({"rel": "depends_on", "id": spec_id})
        for spec_id in shown.get("depended_on_by") or []:
            links.append({"rel": "depended_on_by", "id": spec_id})
    diagrams = _diagrams_for_doc(doc)
    public: dict[str, Any] = {
        "id": row["id"],
        "name": _filled(meta.get("name")),
        "type": _filled(meta.get("type")),
        "tags": as_str_list(meta.get("tags")),
        "bit": row.get("bit") or lc["bit"],
        "acceptance": lc["acceptance"],
        "activation": lc["activation"],
        "merged_dark": lc["merged_dark"],
        "lifecycle_rows": [
            {"dimension": "bit", "value": lc["bit"], "meaning": _bit_meaning(lc["bit"])},
            {
                "dimension": "acceptance",
                "value": lc["acceptance"],
                "meaning": _acceptance_meaning(lc["acceptance"]),
            },
            {
                "dimension": "activation",
                "value": lc["activation"],
                "meaning": _activation_meaning(lc["activation"]),
            },
        ],
        "review_state": row.get("review_state") or "",
        "status": row.get("status") or "",
        "visibility": str((doc.meta or {}).get("visibility") or "").strip().lower(),
        "purpose": (shown or {}).get("purpose") or "",
        "level": (shown or {}).get("level") or _level_name(row["id"]),
        "responsibilities": list((shown or {}).get("responsibilities") or []),
        "links": links,
        "diagrams": diagrams,
        "path": (shown or {}).get("path") or "",
        "in_flight": [
            {"id": item.get("id"), "kind": item.get("kind") or ""}
            for item in (row.get("in_flight") or [])
        ],
        "live_slice": live is not None,
        "inferred_as_live": bool(row.get("inferred_as_live")),
    }
    replaced_by = _filled((doc.meta or {}).get("replaced_by"))
    if replaced_by:
        public["replaced_by"] = replaced_by
    context = doc.data.get("system_context")
    if isinstance(context, dict):
        listed = [_filled(item) for item in (context.get("capabilities") or []) if _filled(item)]
        if listed:
            public["system_context"] = listed
    relationships = doc.data.get("relationships")
    if isinstance(relationships, dict):
        contained = [_filled(item) for item in (relationships.get("contains") or []) if _filled(item)]
        if contained:
            public["contains"] = contained
    history = _history(doc)
    if history:
        public["history"] = history
    trace = _trace(kernel, doc)
    if trace:
        public["trace"] = trace
    return public


def _bound_check(row: dict[str, Any]) -> str:
    """The declared harness, plus not_run. This page does not invoke it."""
    names: list[str] = []
    run = row.get("run")
    if isinstance(run, dict):
        for key in ("unittest", "test"):
            text = str(run.get(key) or "").strip()
            if text:
                names.append(text)
        argv = run.get("argv")
        if (
            isinstance(argv, list)
            and argv
            and all(isinstance(part, str) and part.strip() for part in argv)
        ):
            names.append(" ".join(part.strip() for part in argv))
    test = row.get("test")
    if isinstance(test, str) and test.strip():
        names.append(test.strip())
    binding = ", ".join(names) if names else "none"
    return binding + " · not_run"


def _viewer_sensors(change: Any) -> list[dict[str, str]]:
    path = change.path / "success.yaml"
    if not path.is_file():
        return []
    try:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (yaml.YAMLError, OSError, UnicodeDecodeError):
        return []
    if not isinstance(loaded, dict):
        return []
    sensors = loaded.get("sensors") or []
    if not isinstance(sensors, list):
        return []
    rows: list[dict[str, str]] = []
    for row in sensors:
        if not isinstance(row, dict):
            continue
        must = str(row.get("must") or "").strip()
        if not must:
            continue
        item = {
            "must": must,
            "promise": str(row.get("promise") or "").strip(),
            "bound_check": _bound_check(row),
            "change": change.path.name,
        }
        sensor_id = str(row.get("id") or "").strip()
        if sensor_id:
            item["id"] = sensor_id
        rows.append(item)
    return rows


def _delta_line(item: Any) -> dict[str, str] | None:
    if isinstance(item, str):
        text = item.strip()
        return {"text": text} if text else None
    if not isinstance(item, dict):
        return None
    spec_id = str(item.get("id") or "").strip()
    text = str(item.get("summary") or item.get("text") or "").strip()
    line: dict[str, str] = {}
    if spec_id:
        line["id"] = spec_id
    if text:
        line["text"] = text
    return line or None


def _delta(data: dict[str, Any]) -> dict[str, list[dict[str, str]]]:
    out: dict[str, list[dict[str, str]]] = {}
    for key in DELTA_KEYS:
        value = data.get(key)
        lines: list[dict[str, str]] = []
        if isinstance(value, str):
            line = _delta_line(value)
            if line:
                lines.append(line)
        elif isinstance(value, list):
            for item in value:
                line = _delta_line(item)
                if line:
                    lines.append(line)
        elif isinstance(value, dict):
            for group, items in value.items():
                group_name = str(group).strip()
                seq = items if isinstance(items, list) else [items]
                for item in seq:
                    line = _delta_line(item)
                    if not line:
                        continue
                    if group_name:
                        line = {**line, "group": group_name}
                    lines.append(line)
        if lines:
            out[key] = lines
    return out


def _others(graph: dict[str, Any] | None, spec_id: str) -> bool:
    if not graph:
        return False
    return any(str(node.get("id")) != spec_id for node in graph.get("affected") or [])


def _data(graph: dict[str, Any] | None, spec_id: str) -> bool:
    if not graph:
        return False
    contracts = ((graph.get("perspectives") or {}).get("quality") or {}).get("contracts") or []
    return any(
        item.get("subject") == spec_id and item.get("kind") == "data_models" and item.get("models")
        for item in contracts
    )


def _journey(graph: dict[str, Any] | None, spec_id: str) -> bool:
    if not graph:
        return False
    perspectives = graph.get("perspectives") or {}
    product = (perspectives.get("product") or {}).get("items") or []
    if any(item.get("subject") == spec_id and item.get("kind") == "flow" for item in product):
        return True
    journeys = (perspectives.get("quality") or {}).get("journeys") or []
    return any(item.get("subject") == spec_id for item in journeys)


def _level_name(spec_id: str) -> str:
    for name in LEVELS:
        if spec_id.startswith(name + "."):
            return name
    return ""


def write_payload(payload: dict[str, Any], out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "payload.js").write_text(
        "window.SPECPLANE_VIEW = " + json.dumps(payload, ensure_ascii=False) + ";\n",
        encoding="utf-8",
    )


def write_site(payload: dict[str, Any], out: Path) -> None:
    if out.name == ".specplane":
        ensure_dot_specplane_gitignore(out)
    elif out.parent.name == ".specplane":
        ensure_dot_specplane_gitignore(out.parent)
    out.mkdir(parents=True, exist_ok=True)
    for name in ("index.html", "app.js", "app.css"):
        shutil.copy2(assets_dir() / name, out / name)
    for folder in ("vendor", "fonts"):
        src = assets_dir() / folder
        if not src.is_dir():
            continue
        dest = out / folder
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(src, dest)
    write_payload(payload, out)


def _evidence_root(spec_root: Path) -> Path:
    return spec_root.resolve().parent / ".specplane" / "evidence"


def _dir_mtime(root: Path) -> float:
    latest = root.stat().st_mtime if root.exists() else 0.0
    if not root.is_dir():
        return latest
    for path in root.rglob("*"):
        try:
            latest = max(latest, path.stat().st_mtime)
        except OSError:
            continue
    return latest


def _spec_mtime(spec_root: Path) -> float:
    return _dir_mtime(spec_root)


_refresh_lock = threading.Lock()


def _provenance_paths(spec_root: Path) -> list[Path]:
    cfg_root = spec_root.resolve().parent
    seen: set[Path] = set()
    paths: list[Path] = []
    cur = (cfg_root / PROVENANCE_LOG_REL).resolve()
    seen.add(cur)
    paths.append(cur)
    for wt in list_git_worktrees(cfg_root):
        try:
            cand = (Path(wt["path"]) / PROVENANCE_LOG_REL).resolve()
        except OSError:
            continue
        if cand not in seen:
            seen.add(cand)
            paths.append(cand)
    return paths


def _payload_sources_mtime(spec_root: Path) -> float:
    ev_root = _evidence_root(spec_root)
    prov_mtime = 0.0
    for p in _provenance_paths(spec_root):
        try:
            if p.is_file():
                prov_mtime = max(prov_mtime, p.stat().st_mtime)
        except OSError:
            continue
    return max(_spec_mtime(spec_root), _dir_mtime(ev_root), activity_mtime(), prov_mtime)


def _watch_snapshot(spec_root: Path, evidence_root: Path | None = None) -> dict[str, tuple[int, int]]:
    """Snapshot files under specs/, .specplane/evidence/, and provenance logs to detect adds, edits, and deletions."""
    snap: dict[str, tuple[int, int]] = {}
    roots = [spec_root]
    ev_root = evidence_root if evidence_root is not None else _evidence_root(spec_root)
    if ev_root.is_dir():
        roots.append(ev_root)
    for base in roots:
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            if path.name.startswith("."):
                continue
            try:
                st = path.stat()
            except OSError:
                continue
            if path.is_file():
                snap[str(path)] = (st.st_mtime_ns, st.st_size)
    for prov_path in _provenance_paths(spec_root):
        try:
            st = prov_path.stat()
            if prov_path.is_file():
                snap[f"__prov__:{prov_path}"] = (st.st_mtime_ns, st.st_size)
        except OSError:
            continue
    snap["__activity__"] = (int(activity_mtime() * 1_000_000_000), 0)
    return snap


def _rel_display(path: Path, spec_root: Path) -> str:
    try:
        return path.resolve().relative_to(spec_root.resolve()).as_posix()
    except ValueError:
        return str(path)


def _collect_yaml_parse_errors(spec_root: Path) -> list[dict[str, str]]:
    """Collect YAML syntax errors across live 5C specs and specs/changes/."""
    errors: list[dict[str, str]] = []
    seen: set[str] = set()

    _, findings = load_specs(spec_root)
    for finding in findings:
        if finding.rule == "yaml":
            rel = _rel_display(finding.path, spec_root)
            if rel not in seen:
                seen.add(rel)
                errors.append({"file": rel, "message": finding.message})

    changes_dir = spec_root / "changes"
    if changes_dir.is_dir():
        for path in sorted(changes_dir.rglob("*.yaml")):
            if path.name.startswith("."):
                continue
            try:
                yaml.safe_load(path.read_text(encoding="utf-8"))
            except (yaml.YAMLError, OSError, UnicodeDecodeError) as exc:
                rel = _rel_display(path, spec_root)
                if rel not in seen:
                    seen.add(rel)
                    errors.append({"file": rel, "message": f"parse error: {exc}"})
    return errors


def _normalize_focus_ids(raw: list[str] | str | None) -> list[str]:
    items = [raw] if isinstance(raw, str) else list(raw or [])
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        for part in str(item or "").split(","):
            pid = part.strip()
            if pid and pid not in seen:
                seen.add(pid)
                out.append(pid)
    return out


def _change_spec_ids(change: dict[str, Any]) -> set[str]:
    ids: set[str] = {str(x).strip() for x in (change.get("promise_ids") or []) if str(x).strip()}
    delta = change.get("delta")
    if isinstance(delta, dict):
        for key in ("added", "modified", "removed", "renamed", "replaced", "retired", "attempted"):
            for item in delta.get(key) or []:
                if isinstance(item, str) and item.strip():
                    ids.add(item.strip())
                elif isinstance(item, dict):
                    for fld in ("id", "from", "to", "successor"):
                        val = item.get(fld)
                        if isinstance(val, str) and val.strip():
                            ids.add(val.strip())
    return ids


def _filter_gaps(gaps: dict[str, Any], keep_ids: set[str], kept_change_ids: set[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    all_kept = keep_ids | kept_change_ids
    for key, val in (gaps or {}).items():
        if key in (
            "phase1_no_join",
            "replaced",
            "pending_acceptance",
            "inactive_live",
            "planned_after_promotion",
            "unmapped_realization",
        ) and isinstance(val, list):
            out[key] = [item for item in val if item in keep_ids]
        elif key in ("open_changes", "missing_success_sensor", "inferred_unpromoted", "stale_evidence") and isinstance(val, list):
            kept_items = []
            for item in val:
                if isinstance(item, str):
                    head = item.split("/", 1)[0].strip()
                    if item in all_kept or head in all_kept:
                        kept_items.append(item)
                elif isinstance(item, dict):
                    cid = str(item.get("change_id") or item.get("id") or "").strip()
                    if cid in all_kept:
                        kept_items.append(item)
            out[key] = kept_items
        elif key == "capability_hotspots" and isinstance(val, list):
            out[key] = [
                item for item in val
                if isinstance(item, dict) and str(item.get("id") or "").strip() in keep_ids
            ]
        elif key == "sensor_breakdown" and isinstance(val, dict):
            out[key] = {k: v for k, v in val.items() if k in kept_change_ids}
        else:
            out[key] = val
    return out


def _trim_impact_to_keep(
    imp: dict[str, Any],
    keep_ids: set[str],
    kept_change_ids: set[str],
    kept_decision_ids: set[str],
) -> dict[str, Any]:
    """Prune nested impact nodes and perspective items to kept spec/change/decision IDs."""
    all_ids = keep_ids | kept_change_ids

    def _keep_item(item: Any) -> bool:
        if isinstance(item, str):
            return item in all_ids
        if isinstance(item, dict):
            for key in ("subject", "id", "spec_id", "change_id", "promise", "component"):
                val = item.get(key)
                if isinstance(val, str) and val.strip():
                    return val.strip() in all_ids
            return True
        return True

    trimmed = dict(imp)
    if isinstance(imp.get("affected"), list):
        trimmed["affected"] = [
            node for node in imp["affected"]
            if isinstance(node, dict) and str(node.get("id") or "").strip() in keep_ids
        ]
    if isinstance(imp.get("open_changes"), list):
        trimmed["open_changes"] = [c for c in imp["open_changes"] if _keep_item(c)]
    if isinstance(imp.get("unresolved"), list):
        trimmed["unresolved"] = [u for u in imp["unresolved"] if _keep_item(u)]

    raw_persp = imp.get("perspectives")
    if isinstance(raw_persp, dict):
        new_persp: dict[str, Any] = {}
        for pname, pdata in raw_persp.items():
            if not isinstance(pdata, dict):
                new_persp[pname] = pdata
                continue
            p_copy = dict(pdata)
            if pname == "system" and isinstance(pdata.get("by_level"), dict):
                new_by_level: dict[str, list[str]] = {}
                for lvl, sids in pdata["by_level"].items():
                    if isinstance(sids, list):
                        kept_sids = [s for s in sids if s in keep_ids]
                        if kept_sids:
                            new_by_level[lvl] = kept_sids
                p_copy["by_level"] = new_by_level
            for lkey, lval in pdata.items():
                if not isinstance(lval, list):
                    continue
                if lkey == "decisions":
                    p_copy[lkey] = [
                        d for d in lval
                        if isinstance(d, dict) and str(d.get("id") or "").strip() in kept_decision_ids
                    ]
                else:
                    p_copy[lkey] = [x for x in lval if _keep_item(x)]
            new_persp[pname] = p_copy
        trimmed["perspectives"] = new_persp
    return trimmed


def parse_focus_depth(raw: Any) -> tuple[int | None, bool]:
    """Parse --focus-depth: integer >= 0, 'all', or None (defaulting to depth 1 when --focus is set)."""
    if raw is None:
        return None, False
    if isinstance(raw, bool):
        raise ValueError("--focus-depth must be >= 0 or 'all'")
    if isinstance(raw, int):
        if raw < 0:
            raise ValueError("--focus-depth must be >= 0 or 'all'")
        return raw, False
    text = str(raw).strip().lower()
    if not text:
        return None, False
    if text == "all":
        return None, True
    try:
        val = int(text)
    except ValueError as exc:
        raise ValueError("--focus-depth must be >= 0 or 'all'") from exc
    if val < 0:
        raise ValueError("--focus-depth must be >= 0 or 'all'")
    return val, False


_EXCLUDED_VISIBILITIES = frozenset({"internal", "private"})


def is_public_export_enabled(spec_root: Path, config_dir: Path | None = None) -> bool:
    """Return True only when specplane.config.json explicitly sets export.public: true."""
    cfg = load_config((config_dir or spec_root).resolve())
    exp = cfg.get("export")
    return isinstance(exp, dict) and exp.get("public") is True


def _prune_delta_for_excluded(delta: Any, excluded_ids: set[str]) -> Any:
    if not excluded_ids or not isinstance(delta, dict):
        return delta
    cleaned: dict[str, Any] = {}
    for key, items in delta.items():
        if not isinstance(items, list):
            cleaned[key] = items
            continue
        kept_items: list[Any] = []
        for item in items:
            if isinstance(item, str) and item.strip() in excluded_ids:
                continue
            if isinstance(item, dict):
                item_ids = {
                    str(item.get(fld) or "").strip()
                    for fld in ("id", "from", "to", "successor")
                    if str(item.get(fld) or "").strip()
                }
                if item_ids & excluded_ids:
                    continue
            kept_items.append(item)
        cleaned[key] = kept_items
    return cleaned


def _compile_id_regex(ids: set[str]) -> re.Pattern[str] | None:
    cleaned = sorted({i.strip() for i in ids if i and i.strip()}, key=len, reverse=True)
    if not cleaned:
        return None
    alt = "|".join(re.escape(item) for item in cleaned)
    return re.compile(rf"(?<![A-Za-z0-9_.\-]){alt}(?![A-Za-z0-9_.\-])")


def _extract_doc_entities(doc: Any) -> set[str]:
    out: set[str] = set()
    raw_ents = doc.data.get("entities")
    if isinstance(raw_ents, list):
        for ent in raw_ents:
            if isinstance(ent, dict):
                eid = _filled(ent.get("id") or ent.get("name"))
                if eid:
                    out.add(eid)
            elif isinstance(ent, str) and ent.strip():
                out.add(ent.strip())
    elif isinstance(raw_ents, dict):
        for k in raw_ents:
            if str(k).strip():
                out.add(str(k).strip())
    contracts = doc.data.get("contracts")
    if not isinstance(contracts, dict):
        contracts = dig(doc.data, "implementation", "contracts")
    if isinstance(contracts, dict) and isinstance(contracts.get("data_models"), dict):
        for mname in contracts["data_models"]:
            if str(mname).strip():
                out.add(str(mname).strip())
    return out


def _change_touches_excluded(
    change: Any,
    excluded_ids: set[str],
    id_re: re.Pattern[str] | None,
) -> bool:
    if not excluded_ids:
        return False
    for pid in (change.promise_ids or []):
        if str(pid).strip() in excluded_ids:
            return True
    delta = (change.data or {}).get("delta") if isinstance(change.data, dict) else None
    if isinstance(delta, dict):
        for key in ("added", "modified", "removed", "renamed", "replaced", "retired", "attempted", "ADDED", "MODIFIED", "REMOVED", "RENAMED"):
            for item in delta.get(key) or []:
                if isinstance(item, str) and item.strip() in excluded_ids:
                    return True
                if isinstance(item, dict):
                    for fld in ("id", "from", "to", "successor"):
                        val = str(item.get(fld) or "").strip()
                        if val in excluded_ids:
                            return True
    if id_re is not None and isinstance(change.data, dict):
        try:
            blob = json.dumps(change.data, ensure_ascii=False, default=str)
        except Exception:
            blob = str(change.data)
        if id_re.search(blob):
            return True
    return False


def _decision_touches_excluded(
    dec: Any,
    excluded_ids: set[str],
    excluded_change_ids: set[str],
    id_re: re.Pattern[str] | None,
) -> bool:
    if not excluded_ids and not excluded_change_ids:
        return False
    if dec.change_id and dec.change_id.strip() in excluded_change_ids:
        return True
    if set(dec.affected_spec_ids or []) & excluded_ids:
        return True
    if id_re is not None:
        if id_re.search(dec.summary or "") or id_re.search(dec.body or ""):
            return True
    return False


def _filter_str_list(raw: Any, drop: set[str]) -> Any:
    if not isinstance(raw, list):
        return raw
    out = []
    for item in raw:
        if isinstance(item, str) and item.strip() in drop:
            continue
        if isinstance(item, dict):
            ident = _filled(item.get("id") or item.get("name"))
            if ident and ident in drop:
                continue
        out.append(item)
    return out


def _sanitize_doc_for_export(
    doc: Any,
    excluded_ids: set[str],
    excluded_entities: set[str],
    excluded_change_ids: set[str],
    excluded_decision_ids: set[str],
    spec_re: re.Pattern[str] | None,
    ent_re: re.Pattern[str] | None,
) -> Any:
    data = copy.deepcopy(doc.data)
    meta = copy.deepcopy(doc.meta)

    if _filled(meta.get("replaced_by")) in excluded_ids:
        meta.pop("replaced_by", None)
    data["meta"] = meta

    # Direct reference lists and mappings
    for key in ("implements", "uses", "used_by", "depended_on_by"):
        if key in data:
            data[key] = _filter_str_list(data[key], excluded_ids)

    rb = data.get("realized_by")
    if isinstance(rb, dict):
        for k in ("components", "containers"):
            if k in rb:
                rb[k] = _filter_str_list(rb[k], excluded_ids)

    deps = data.get("dependencies")
    if isinstance(deps, dict):
        for k in ("internal", "external"):
            if k in deps:
                deps[k] = _filter_str_list(deps[k], excluded_ids)

    sc = data.get("system_context")
    if isinstance(sc, dict):
        for k in ("capabilities", "components", "containers"):
            if k in sc:
                sc[k] = _filter_str_list(sc[k], excluded_ids)

    rels = data.get("relationships")
    if isinstance(rels, dict):
        for k, v in list(rels.items()):
            rels[k] = _filter_str_list(v, excluded_ids)

    rm = data.get("roadmap")
    if isinstance(rm, dict):
        for k in ("depends_on", "enables"):
            if k in rm:
                rm[k] = _filter_str_list(rm[k], excluded_ids)

    if "uses_entities" in data and excluded_entities:
        data["uses_entities"] = _filter_str_list(data["uses_entities"], excluded_entities)

    if isinstance(data.get("entities"), list) and excluded_entities:
        for ent in data["entities"]:
            if not isinstance(ent, dict):
                continue
            if isinstance(ent.get("relationships"), list):
                kept_rels = []
                for rel in ent["relationships"]:
                    if isinstance(rel, str) and rel.strip() in excluded_entities:
                        continue
                    if isinstance(rel, dict):
                        target = _filled(rel.get("target") or rel.get("to"))
                        if target and target in excluded_entities:
                            continue
                    kept_rels.append(rel)
                ent["relationships"] = kept_rels
            disposal = ent.get("disposal")
            if isinstance(disposal, dict) and "delete_cascade" in disposal:
                disposal["delete_cascade"] = _filter_str_list(disposal["delete_cascade"], excluded_entities)

    planning = data.get("planning")
    if isinstance(planning, dict) and isinstance(planning.get("analytics"), dict):
        events = planning["analytics"].get("events")
        if isinstance(events, list):
            for ev in events:
                if isinstance(ev, dict) and _filled(ev.get("emitted_by")) in excluded_ids:
                    ev.pop("emitted_by", None)

    sm = data.get("success_metrics")
    if isinstance(sm, dict) and isinstance(sm.get("derived_from"), dict):
        # Leave derived_from intact unless an entry literally equals an excluded spec id
        for mk, mv in list(sm["derived_from"].items()):
            if isinstance(mv, list):
                sm["derived_from"][mk] = [x for x in mv if str(x).strip() not in excluded_ids]
            elif isinstance(mv, str) and mv.strip() in excluded_ids:
                sm["derived_from"].pop(mk, None)

    # Filter authored diagrams mentioning excluded spec IDs or excluded entities
    if isinstance(data.get("diagrams"), list):
        kept_diags = []
        for diag in data["diagrams"]:
            if not isinstance(diag, dict):
                kept_diags.append(diag)
                continue
            hay = "\n".join([
                str(diag.get("title") or ""),
                str(diag.get("description") or ""),
                str(diag.get("mermaid") or ""),
            ])
            if spec_re is not None and spec_re.search(hay):
                continue
            if ent_re is not None and ent_re.search(hay):
                continue
            kept_diags.append(diag)
        data["diagrams"] = kept_diags

    # Filter changelog entries tied to excluded changes/decisions or mentioning excluded specs
    if isinstance(data.get("changelog"), list):
        kept_log = []
        for entry in data["changelog"]:
            if not isinstance(entry, dict):
                kept_log.append(entry)
                continue
            author = _filled(entry.get("author"))
            if author and author in excluded_change_ids:
                continue
            dids = set(as_str_list(entry.get("decision_ids")))
            if dids & excluded_decision_ids:
                continue
            if spec_re is not None and spec_re.search(str(entry.get("summary") or "")):
                continue
            kept_log.append(entry)
        data["changelog"] = kept_log

    return SpecDoc(
        path=doc.path,
        data=data,
        meta=meta,
        spec_id=doc.spec_id,
        level=doc.level,
        spec_type=doc.spec_type,
    )


def _build_authorized_kernel(
    kernel: Any,
    *,
    public: bool = False,
    include_internal: bool = False,
) -> tuple[Any, set[str], dict[str, Any]]:
    """Apply visibility disclosure policy BEFORE deriving projections."""
    if public:
        for doc in kernel.docs:
            raw_vis = (doc.meta or {}).get("visibility")
            if raw_vis is not None:
                if not isinstance(raw_vis, str) or raw_vis.strip().lower() not in VISIBILITY_VALUES:
                    raise ValueError(
                        "Refusing --public export: invalid meta.visibility value found; run specplane validate."
                    )

    if include_internal:
        export_policy = "internal"
        visibility_default = "allow_all"
        excluded_ids: set[str] = set()
    elif public:
        export_policy = "public"
        visibility_default = "deny"
        excluded_ids = {
            doc.spec_id
            for doc in kernel.docs
            if str((doc.meta or {}).get("visibility") or "").strip().lower() != "public"
        }
    else:
        export_policy = "local"
        visibility_default = "allow_unmarked"
        excluded_ids = {
            doc.spec_id
            for doc in kernel.docs
            if str((doc.meta or {}).get("visibility") or "").strip().lower() not in {"", "public"}
        }

    # Cascade to orphan child components whose ONLY implemented capabilities are excluded
    changed = True
    while changed and excluded_ids:
        changed = False
        for doc in kernel.docs:
            if doc.spec_id in excluded_ids:
                continue
            impl = as_str_list(doc.data.get("implements"))
            if impl and all(cid in excluded_ids for cid in impl):
                excluded_ids.add(doc.spec_id)
                changed = True

    policy_meta = {
        "export_policy": export_policy,
        "visibility_default": visibility_default,
        "excluded_visibility_count": len(excluded_ids),
    }

    if not excluded_ids:
        return kernel, set(), policy_meta

    excluded_entities: set[str] = set()
    for doc in kernel.docs:
        if doc.spec_id in excluded_ids:
            excluded_entities.update(_extract_doc_entities(doc))

    spec_re = _compile_id_regex(excluded_ids)
    ent_re = _compile_id_regex(excluded_entities)

    kept_open_changes = []
    excluded_change_ids: set[str] = set()
    for ch in kernel.changes:
        if _change_touches_excluded(ch, excluded_ids, spec_re):
            excluded_change_ids.add(ch.change_id)
            excluded_change_ids.add(ch.path.name)
        else:
            kept_open_changes.append(ch)

    kept_archived_changes = []
    for ch in getattr(kernel, "archived", []) or []:
        if _change_touches_excluded(ch, excluded_ids, spec_re):
            excluded_change_ids.add(ch.change_id)
            excluded_change_ids.add(ch.path.name)
        else:
            kept_archived_changes.append(ch)

    kept_decisions = []
    excluded_decision_ids: set[str] = set()
    for dec in getattr(kernel, "decisions", []) or []:
        if _decision_touches_excluded(dec, excluded_ids, excluded_change_ids, spec_re):
            excluded_decision_ids.add(dec.decision_id)
        else:
            kept_decisions.append(dec)

    kept_docs = [
        _sanitize_doc_for_export(
            doc,
            excluded_ids,
            excluded_entities,
            excluded_change_ids,
            excluded_decision_ids,
            spec_re,
            ent_re,
        )
        for doc in kernel.docs
        if doc.spec_id not in excluded_ids
    ]

    auth_kernel = Kernel(
        spec_root=kernel.spec_root,
        docs=kept_docs,
        by_id=index_by_id(kept_docs),
        changes=kept_open_changes,
        archived=kept_archived_changes,
        decisions=kept_decisions,
        decisions_by_id={d.decision_id: d for d in kept_decisions},
    )
    return auth_kernel, excluded_ids, policy_meta


def _redact_excluded_strings(obj: Any, spec_re: re.Pattern[str], excluded_ids: set[str]) -> Any:
    """Defense-in-depth redaction replacing any surviving excluded spec ID strings with [withheld]."""
    if isinstance(obj, str):
        return spec_re.sub("[withheld]", obj)
    if isinstance(obj, list):
        return [_redact_excluded_strings(item, spec_re, excluded_ids) for item in obj]
    if isinstance(obj, dict):
        return {
            k: _redact_excluded_strings(v, spec_re, excluded_ids)
            for k, v in obj.items()
            if k not in excluded_ids
        }
    return obj


def _filter_payload_for_export(
    payload: dict[str, Any],
    *,
    focus_ids: list[str] | str | None = None,
    focus_depth: int | str | None = None,
    exclude_adr_bodies: bool = False,
    include_internal: bool = False,
    policy_meta: dict[str, Any] | None = None,
    excluded_ids: set[str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Filter exported payload at the data layer so scoped bundles cannot disclose unrelated records."""
    parsed_depth, explicit_all = parse_focus_depth(focus_depth)
    focus_list = _normalize_focus_ids(focus_ids)
    effective_depth: int | None
    manifest_depth: int | str | None
    if focus_list:
        if explicit_all:
            effective_depth = None
            manifest_depth = "all"
        elif parsed_depth is None:
            effective_depth = 1
            manifest_depth = 1
        else:
            effective_depth = parsed_depth
            manifest_depth = parsed_depth
    else:
        effective_depth = parsed_depth
        manifest_depth = "all" if explicit_all else parsed_depth

    records = dict(payload.get("records") or {})
    impacts = dict(payload.get("impacts") or {})
    changes = list(payload.get("changes") or [])
    decisions = [dict(d) for d in (payload.get("decisions") or [])]
    timeline = dict(payload.get("timeline") or {})
    gaps = dict(payload.get("gaps") or {})

    excluded_vis: set[str] = (
        set(excluded_ids)
        if excluded_ids is not None
        else (
            set()
            if include_internal
            else {
                k
                for k, v in records.items()
                if isinstance(v, dict)
                and str(v.get("visibility") or "").strip().lower() in _EXCLUDED_VISIBILITIES
            }
        )
    )
    if focus_list and (set(focus_list) & excluded_vis):
        raise ValueError(
            "Refusing export: one or more requested --focus spec IDs are excluded by the active visibility policy."
        )

    if focus_list or excluded_vis:
        if focus_list:
            keep_ids: set[str] = set(focus_list)
            for fid in focus_list:
                imp = impacts.get(fid)
                if isinstance(imp, dict):
                    for node in imp.get("affected") or []:
                        if not isinstance(node, dict) or not str(node.get("id") or "").strip():
                            continue
                        if effective_depth is not None:
                            try:
                                dist = int(node.get("distance", 0))
                            except (TypeError, ValueError):
                                dist = 0
                            if dist > effective_depth:
                                continue
                        keep_ids.add(str(node["id"]).strip())
            keep_ids -= excluded_vis
        else:
            keep_ids = set(records.keys()) - excluded_vis
        filtered_records: dict[str, Any] = {}
        for k, v in records.items():
            if k not in keep_ids:
                continue
            if isinstance(v, dict) and isinstance(v.get("links"), list):
                v_copy = dict(v)
                v_copy["links"] = [
                    lnk for lnk in v["links"]
                    if isinstance(lnk, dict) and str(lnk.get("id") or "").strip() in keep_ids
                ]
                filtered_records[k] = v_copy
            else:
                filtered_records[k] = v
        records = filtered_records
        filtered_changes: list[dict[str, Any]] = []
        for c in changes:
            if _change_spec_ids(c) & keep_ids:
                c_copy = dict(c)
                c_copy["promise_ids"] = [s for s in (c.get("promise_ids") or []) if s in keep_ids]
                if excluded_vis and "delta" in c_copy:
                    c_copy["delta"] = _prune_delta_for_excluded(c_copy.get("delta"), excluded_vis)
                raw_idiff = c_copy.get("intent_diff")
                if isinstance(raw_idiff, dict):
                    c_copy["intent_diff"] = _trim_intent_diff_to_keep(raw_idiff, keep_ids)
                filtered_changes.append(c_copy)
        changes = filtered_changes
        kept_change_ids = {str(c.get("id") or "").strip() for c in changes if str(c.get("id") or "").strip()}
        filtered_decisions: list[dict[str, Any]] = []
        for d in decisions:
            if (set(d.get("affected_spec_ids") or []) & keep_ids) or (
                str(d.get("change_id") or "").strip() in kept_change_ids
            ):
                d_copy = dict(d)
                d_copy["affected_spec_ids"] = [
                    s for s in (d.get("affected_spec_ids") or []) if s in keep_ids
                ]
                filtered_decisions.append(d_copy)
        decisions = filtered_decisions
        kept_decision_ids = {str(d.get("id") or "").strip() for d in decisions if str(d.get("id") or "").strip()}
        raw_impacts = impacts
        impacts = {}
        for k, v in raw_impacts.items():
            if k in keep_ids or (k.startswith("change:") and k[7:] in kept_change_ids):
                impacts[k] = (
                    _trim_impact_to_keep(v, keep_ids, kept_change_ids, kept_decision_ids)
                    if isinstance(v, dict)
                    else v
                )
        raw_entries = list(timeline.get("entries") or [])
        kept_entries: list[dict[str, Any]] = []
        for e in raw_entries:
            if (
                (set(e.get("touched_ids") or []) & keep_ids)
                or (set(e.get("spec_ids") or []) & keep_ids)
                or (str(e.get("spec_id") or "").strip() in keep_ids)
                or (str(e.get("change_id") or "").strip() in kept_change_ids)
                or (str(e.get("id") or "").strip() in kept_decision_ids)
                or (set(e.get("decision_ids") or []) & kept_decision_ids)
            ):
                e_copy = dict(e)
                if "touched_ids" in e_copy:
                    e_copy["touched_ids"] = [s for s in (e.get("touched_ids") or []) if s in keep_ids]
                if "spec_ids" in e_copy:
                    e_copy["spec_ids"] = [s for s in (e.get("spec_ids") or []) if s in keep_ids]
                kept_entries.append(e_copy)
        timeline = {
            **timeline,
            "spec_id": focus_list[0] if len(focus_list) == 1 and focus_list[0] in keep_ids else ("" if focus_list else str(timeline.get("spec_id") or "")),
            "count": len(kept_entries),
            "entries": kept_entries,
        }
        gaps = _filter_gaps(gaps, keep_ids, kept_change_ids)

    if exclude_adr_bodies:
        for d in decisions:
            d["body"] = ""
            d["body_omitted"] = True
        sanitized_changes: list[dict[str, Any]] = []
        for c in changes:
            raw_idiff = c.get("intent_diff")
            if isinstance(raw_idiff, dict):
                c_copy = dict(c)
                idiff_copy = dict(raw_idiff)
                dec_obj = dict(idiff_copy.get("decision") or {})
                dec_obj["body_preview"] = ""
                dec_obj["body_omitted"] = True
                idiff_copy["decision"] = dec_obj
                c_copy["intent_diff"] = idiff_copy
                sanitized_changes.append(c_copy)
            else:
                sanitized_changes.append(c)
        changes = sanitized_changes

    filtered = dict(payload)
    filtered["records"] = records
    filtered["impacts"] = impacts
    filtered["changes"] = changes
    filtered["decisions"] = decisions
    filtered["timeline"] = timeline
    filtered["gaps"] = gaps
    filtered["activity"] = {
        "enabled": False,
        "lines": ["Local command events are omitted from static exports."],
        "text": "Local command events are omitted from static exports.",
        "star": False,
        "remind": False,
        "star_url": "https://github.com/gauravbaruah/SpecPlane",
        "issue_url": "https://github.com/gauravbaruah/SpecPlane/issues/new",
    }
    filtered["provenance"] = {
        "enabled": False,
        "events": [],
        "total_seen": 0,
        "total_events": 0,
        "total_bytes": 0,
        "size_label": "0 B",
        "milestone_step": 10000,
        "over_milestone": False,
        "worktrees": [],
        "omitted_in_export": True,
    }

    pm = policy_meta or {
        "export_policy": "internal" if include_internal else "local",
        "visibility_default": "allow_all" if include_internal else "allow_unmarked",
        "excluded_visibility_count": len(excluded_vis),
    }
    excl_count = int(pm.get("excluded_visibility_count") or len(excluded_vis))
    scope = "scoped" if focus_list else "full"
    included_adr_bodies = bool(not exclude_adr_bodies and len(decisions) > 0)
    authorized_focus_ids = [fid for fid in focus_list if fid in records]
    if excl_count > 0:
        adr_note = "ADR bodies included" if included_adr_bodies else "ADR bodies omitted"
        if scope == "scoped":
            disclosure_warning = (
                f"Scoped export includes {len(records)} authorized specification(s) "
                f"({excl_count} spec(s) excluded by visibility policy; {adr_note})."
            )
        else:
            disclosure_warning = (
                f"Export includes {len(records)} authorized specification(s) "
                f"({excl_count} spec(s) excluded by visibility policy; {adr_note})."
            )
    elif scope == "full" and included_adr_bodies:
        disclosure_warning = "Full export includes all specifications, change history, and full ADR bodies."
    elif scope == "full":
        disclosure_warning = "Full export includes all specifications and change history (ADR bodies omitted)."
    elif included_adr_bodies:
        disclosure_warning = (
            f"Scoped export restricted to {len(records)} spec(s) from focus={authorized_focus_ids}; "
            "matching ADR bodies are included."
        )
    else:
        disclosure_warning = ""

    manifest = {
        "scope": scope,
        "export_policy": str(pm.get("export_policy") or "local"),
        "export_policy_version": 1,
        "visibility_default": str(pm.get("visibility_default") or "allow_unmarked"),
        "adr_bodies_included": included_adr_bodies,
        "focus_ids": authorized_focus_ids,
        "focus_depth": manifest_depth,
        "exclude_adr_bodies": bool(exclude_adr_bodies),
        "include_internal": bool(include_internal),
        "excluded_visibility_count": excl_count,
        "included_spec_ids": sorted(records.keys()),
        "counts": {
            "records": len(records),
            "changes": len(changes),
            "decisions": len(decisions),
            "timeline_entries": len((timeline or {}).get("entries") or []),
        },
        "disclosure_warning": disclosure_warning,
    }
    filtered["export_manifest"] = manifest
    _sanitize_export_payload(filtered)
    spec_re = _compile_id_regex(excluded_vis)
    if spec_re is not None:
        for section in ("records", "changes", "impacts", "decisions", "timeline", "gaps"):
            if section in filtered:
                filtered[section] = _redact_excluded_strings(filtered[section], spec_re, excluded_vis)
    return filtered, manifest


_EXPORT_STRIP_KEYS = frozenset({"worktree"})


def _strip_export_private_keys(obj: Any) -> Any:
    """Recursively drop private keys (e.g. sibling worktree names) from exported payloads."""
    if isinstance(obj, dict):
        return {
            k: _strip_export_private_keys(v)
            for k, v in obj.items()
            if k not in _EXPORT_STRIP_KEYS
        }
    if isinstance(obj, list):
        return [_strip_export_private_keys(item) for item in obj]
    return obj


def _sanitize_export_payload(payload: dict[str, Any]) -> None:
    """Enforce static-export privacy policy across full and scoped exports."""
    sanitized_changes: list[dict[str, Any]] = []
    for raw_c in payload.get("changes") or []:
        if not isinstance(raw_c, dict):
            continue
        c_copy = dict(raw_c)
        raw_idiff = c_copy.get("intent_diff")
        if isinstance(raw_idiff, dict):
            idiff_copy = dict(raw_idiff)
            risks = dict(idiff_copy.get("risks") or {})
            raw_overlaps = risks.get("blast_overlaps")
            if isinstance(raw_overlaps, list):
                kept_overlaps: list[dict[str, Any]] = []
                for ov in raw_overlaps:
                    if not isinstance(ov, dict):
                        continue
                    if str(ov.get("source") or "").strip().lower() == "worktree":
                        continue
                    ov_clean = {
                        k: v
                        for k, v in ov.items()
                        if k not in {"worktree", "branch"}
                    }
                    kept_overlaps.append(ov_clean)
                risks["blast_overlaps"] = kept_overlaps
            idiff_copy["risks"] = risks
            rp = idiff_copy.get("review_prompt")
            if isinstance(rp, dict):
                rp_copy = dict(rp)
                rp_copy["running"] = False
                rp_copy["url"] = ""
                has_local_direct = any(
                    str(ov.get("overlap_kind") or "") == "direct"
                    for ov in (risks.get("blast_overlaps") or [])
                    if isinstance(ov, dict)
                )
                if not has_local_direct and isinstance(rp_copy.get("triggers"), list):
                    rp_copy["triggers"] = [
                        t for t in rp_copy["triggers"] if t != "blast_overlap"
                    ]
                idiff_copy["review_prompt"] = rp_copy
            c_copy["intent_diff"] = idiff_copy
        sanitized_changes.append(c_copy)
    payload["changes"] = sanitized_changes

    for section in ("records", "changes", "impacts", "decisions", "timeline", "gaps"):
        if section in payload:
            payload[section] = _strip_export_private_keys(payload[section])

    payload["activity"] = {
        "enabled": False,
        "lines": ["Local command events are omitted from static exports."],
        "text": "Local command events are omitted from static exports.",
        "star": False,
        "remind": False,
        "star_url": "https://github.com/gauravbaruah/SpecPlane",
        "issue_url": "https://github.com/gauravbaruah/SpecPlane/issues/new",
    }
    payload["provenance"] = {
        "enabled": False,
        "events": [],
        "total_seen": 0,
        "total_events": 0,
        "total_bytes": 0,
        "size_label": "0 B",
        "milestone_step": 10000,
        "over_milestone": False,
        "worktrees": [],
        "omitted_in_export": True,
    }
    raw_ctx = payload.get("context") if isinstance(payload.get("context"), dict) else {}
    payload["context"] = {
        "spec_root": str(raw_ctx.get("spec_root") or "specs"),
        "branch": str(raw_ctx.get("branch") or ""),
        "watch": False,
    }


def _inline_css_without_fonts(css_text: str) -> str:
    """Strip external @font-face rules and escape closing style tags for single-file HTML."""
    stripped = re.sub(r"@font-face\s*\{[^}]*\}\s*", "", css_text, flags=re.IGNORECASE)
    return re.sub(r"</(style)", r"<\/\1", stripped, flags=re.IGNORECASE)


def _safe_inline_script(js_text: str) -> str:
    """Escape closing script tags inside inlined JavaScript."""
    return re.sub(r"</(script)", r"<\/\1", js_text, flags=re.IGNORECASE)


def _safe_inline_json(payload: dict[str, Any]) -> str:
    """Serialize JSON safely for direct inclusion inside an HTML script tag."""
    return (
        json.dumps(payload, ensure_ascii=False)
        .replace("<", "\\u003c")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def write_single_html(payload: dict[str, Any], out_file: Path) -> Path:
    """Write a self-contained single-file offline HTML viewer with zero external assets."""
    out = out_file.resolve()
    if out.parent.name == ".specplane":
        ensure_dot_specplane_gitignore(out.parent)
    elif out.parent.parent.name == ".specplane":
        ensure_dot_specplane_gitignore(out.parent.parent)
    out.parent.mkdir(parents=True, exist_ok=True)
    assets = assets_dir()
    css_text = _inline_css_without_fonts((assets / "app.css").read_text(encoding="utf-8"))
    app_js = _safe_inline_script((assets / "app.js").read_text(encoding="utf-8"))
    mermaid_path = assets / "vendor" / "mermaid.min.js"
    mermaid_js = (
        _safe_inline_script(mermaid_path.read_text(encoding="utf-8"))
        if mermaid_path.is_file()
        else ""
    )
    data_js = _safe_inline_json(payload)
    html_parts = [
        "<!doctype html>\n",
        '<html lang="en">\n',
        "<head>\n",
        '<meta charset="utf-8">\n',
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n',
        "<title>SpecPlane</title>\n",
        "<style>\n",
        css_text,
        "\n</style>\n",
        "</head>\n",
        "<body>\n",
        '<div id="app"></div>\n',
        "<script>\nwindow.SPECPLANE_VIEW = ",
        data_js,
        ";\n</script>\n",
    ]
    if mermaid_js:
        html_parts.extend(["<script>\n", mermaid_js, "\n</script>\n"])
    html_parts.extend([
        "<script>\n",
        app_js,
        "\n</script>\n",
        "</body>\n",
        "</html>\n",
    ])
    out.write_text("".join(html_parts), encoding="utf-8")
    return out


def export_site(
    spec_root: Path,
    export_dir: Path,
    project_id: str | None = None,
    *,
    focus_ids: list[str] | str | None = None,
    focus_depth: int | str | None = None,
    exclude_adr_bodies: bool = False,
    public: bool = False,
    include_internal: bool = False,
    config_dir: Path | None = None,
) -> Path:
    """Write a self-contained static viewer bundle (folder or single .html file) without starting a server."""
    if public and include_internal:
        raise ValueError("--public cannot be combined with --include-internal")
    if public and not is_public_export_enabled(spec_root, config_dir=config_dir):
        raise ValueError(
            'Refusing --public export: set {"export": {"public": true}} in '
            "specplane.config.json to confirm this spec graph is safe for public hosting."
        )
    if not public and (os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS")):
        sys.stderr.write(
            "warning: specplane view --export running in CI without --public; "
            'pass --public (with {"export": {"public": true}} in specplane.config.json) '
            "when publishing to public hosting.\n"
        )
    parse_focus_depth(focus_depth)
    focus_list = _normalize_focus_ids(focus_ids)
    parse_errors = _collect_yaml_parse_errors(spec_root)
    if public and parse_errors:
        raise ValueError("Refusing --public export: YAML parse errors found; fix them before publishing.")
    try:
        kernel = load_kernel(spec_root)
    except Exception as exc:
        if public:
            raise ValueError(f"Refusing --public export: failed to load spec graph ({exc}).") from exc
        payload = _empty_payload(
            spec_root,
            project_id,
            watch=False,
            parse_errors=parse_errors or [{"file": spec_root.name, "message": str(exc)}],
        )
        excluded_ids: set[str] = set()
        policy_meta = {
            "export_policy": "internal" if include_internal else "local",
            "visibility_default": "allow_all" if include_internal else "allow_unmarked",
            "excluded_visibility_count": 0,
        }
    else:
        auth_kernel, excluded_ids, policy_meta = _build_authorized_kernel(
            kernel,
            public=public,
            include_internal=include_internal,
        )
        if focus_list and (set(focus_list) & excluded_ids):
            raise ValueError(
                "Refusing export: one or more requested --focus spec IDs are excluded by the active visibility policy."
            )
        payload = build_payload(
            auth_kernel,
            project_id,
            watch=False,
            parse_errors=parse_errors,
            use_kernel_archived=True,
        )
    filtered, manifest = _filter_payload_for_export(
        payload,
        focus_ids=focus_ids,
        focus_depth=focus_depth,
        exclude_adr_bodies=exclude_adr_bodies,
        include_internal=include_internal,
        policy_meta=policy_meta,
        excluded_ids=excluded_ids,
    )
    if export_dir.suffix.lower() in {".html", ".htm"}:
        return write_single_html(filtered, export_dir)
    out = export_dir.resolve()
    write_site(filtered, out)
    (out / "data.json").write_text(
        json.dumps(filtered, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (out / "export_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return (out / "index.html").resolve()


def _empty_payload(
    spec_root: Path,
    project_id: str | None,
    *,
    watch: bool,
    parse_errors: list[dict[str, str]],
    branch_override: str | None = None,
) -> dict[str, Any]:
    return {
        "records": {},
        "changes": [],
        "decisions": [],
        "timeline": {"spec_id": "", "decision_id": "", "count": 0, "entries": []},
        "gaps": {},
        "impacts": {},
        "payload_gaps": PAYLOAD_GAPS,
        "parse_errors": list(parse_errors),
        "mermaid": MERMAID_VERSION,
        "context": {
            "spec_root": spec_root.name,
            "branch": branch_override if branch_override is not None else _branch(spec_root),
            "watch": bool(watch),
        },
        "activity": activity_summary(project_id=project_id) if project_id is not None else activity_summary(),
        "provenance": read_provenance_events(
            spec_root.resolve().parent,
            limit=200,
            include_worktrees=True,
        ),
    }


def build_payload_safe(
    spec_root: Path,
    project_id: str | None = None,
    *,
    last_good: dict[str, Any] | None = None,
    watch: bool = False,
    branch_override: str | None = None,
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Build payload without crashing on mid-save YAML syntax errors.

    Returns (payload, parse_errors). When parse errors occur and last_good is
    available, preserves last_good data while attaching parse_errors.
    """
    parse_errors = _collect_yaml_parse_errors(spec_root)
    if parse_errors:
        if last_good is not None:
            fallback = dict(last_good)
            fallback["parse_errors"] = parse_errors
            ctx = dict(fallback.get("context") or {})
            ctx["watch"] = bool(watch)
            if branch_override is not None:
                ctx["branch"] = branch_override
            fallback["context"] = ctx
            return fallback, parse_errors
        try:
            kernel = load_kernel(spec_root)
            payload = build_payload(
                kernel,
                project_id,
                watch=watch,
                parse_errors=parse_errors,
                branch_override=branch_override,
            )
            return payload, parse_errors
        except Exception:
            return (
                _empty_payload(
                    spec_root,
                    project_id,
                    watch=watch,
                    parse_errors=parse_errors,
                    branch_override=branch_override,
                ),
                parse_errors,
            )

    try:
        kernel = load_kernel(spec_root)
        payload = build_payload(
            kernel,
            project_id,
            watch=watch,
            parse_errors=[],
            branch_override=branch_override,
        )
        return payload, []
    except Exception as exc:
        err = [{"file": spec_root.name, "message": f"reload error: {exc}"}]
        if last_good is not None:
            fallback = dict(last_good)
            fallback["parse_errors"] = err
            ctx = dict(fallback.get("context") or {})
            ctx["watch"] = bool(watch)
            if branch_override is not None:
                ctx["branch"] = branch_override
            fallback["context"] = ctx
            return fallback, err
        return (
            _empty_payload(
                spec_root,
                project_id,
                watch=watch,
                parse_errors=err,
                branch_override=branch_override,
            ),
            err,
        )


def _count_open_changes_safe(spec_root: Path) -> int:
    try:
        return sum(1 for c in load_changes(spec_root) if c.open)
    except (OSError, ValueError, yaml.YAMLError):
        return 0


def _list_git_branches(
    repo_dir: Path,
    exclude_branches: set[str],
    rel_spec: Path,
    *,
    limit: int = 50,
) -> list[dict[str, str]]:
    """List unchecked-out local git branches that contain rel_spec, newest first."""
    try:
        proc = subprocess.run(
            [
                "git",
                "-C",
                str(repo_dir.resolve()),
                "for-each-ref",
                "--sort=-committerdate",
                "--format=%(refname:short)\t%(objectname)",
                "refs/heads",
            ],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if proc.returncode != 0 or not proc.stdout.strip():
        return []
    rel_posix = rel_spec.as_posix()
    branches: list[dict[str, str]] = []
    for raw_line in proc.stdout.splitlines():
        if len(branches) >= limit:
            break
        parts = raw_line.split("\t", 1)
        if len(parts) != 2:
            continue
        bname = parts[0].strip()
        sha = parts[1].strip()
        if not bname or not sha or bname in exclude_branches:
            continue
        try:
            chk = subprocess.run(
                ["git", "-C", str(repo_dir.resolve()), "rev-parse", "--verify", "-q", f"{sha}:{rel_posix}"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if chk.returncode != 0:
            continue
        branches.append({"name": bname, "sha": sha, "short_sha": sha[:7]})
    return branches


def _discover_viewer_targets(
    primary_spec_root: Path,
) -> tuple[list[dict[str, Any]], list[dict[str, str]], dict[str, Path], dict[str, str], str]:
    """Discover known active worktrees and unchecked-out local branches (no filesystem paths exposed)."""
    primary_spec = primary_spec_root.resolve()
    primary_repo = primary_spec.parent
    try:
        rel_spec = primary_spec.relative_to(primary_repo)
    except ValueError:
        rel_spec = Path("specs")

    worktrees: list[dict[str, Any]] = []
    wt_spec_roots: dict[str, Path] = {}
    used_ids: set[str] = set()
    checked_out_branches: set[str] = set()
    primary_wt_id = ""

    for wt in list_git_worktrees(primary_repo):
        try:
            wt_path = Path(wt["path"]).resolve()
        except OSError:
            continue
        wt_spec = wt_path / rel_spec
        try:
            if not wt_spec.is_dir():
                continue
        except OSError:
            continue
        base_id = str(wt.get("name") or wt_path.name).strip() or "worktree"
        wt_id = base_id
        suffix = 2
        while wt_id in used_ids:
            wt_id = f"{base_id}-{suffix}"
            suffix += 1
        used_ids.add(wt_id)
        is_primary = wt_path == primary_repo
        if is_primary:
            primary_wt_id = wt_id
        br = str(wt.get("branch") or "").strip()
        if br and br != "detached":
            checked_out_branches.add(br)
        worktrees.append(
            {
                "id": wt_id,
                "name": str(wt.get("name") or wt_path.name),
                "branch": br or "detached",
                "is_primary": is_primary,
                "open_changes": _count_open_changes_safe(wt_spec),
            }
        )
        wt_spec_roots[wt_id] = wt_spec

    if not primary_wt_id:
        fallback_id = primary_repo.name or "worktree"
        primary_wt_id = fallback_id
        br = _branch(primary_spec) or "detached"
        if br and br != "detached":
            checked_out_branches.add(br)
        worktrees.insert(
            0,
            {
                "id": fallback_id,
                "name": fallback_id,
                "branch": br,
                "is_primary": True,
                "open_changes": _count_open_changes_safe(primary_spec),
            },
        )
        wt_spec_roots[fallback_id] = primary_spec

    raw_branches = _list_git_branches(primary_repo, checked_out_branches, rel_spec)
    branches = [{"name": b["name"], "short_sha": b["short_sha"]} for b in raw_branches]
    branch_shas = {b["name"]: b["sha"] for b in raw_branches}
    return worktrees, branches, wt_spec_roots, branch_shas, primary_wt_id


def _materialize_ref_spec_root(
    repo_dir: Path,
    sha: str,
    rel_spec: Path,
    cache_root: Path,
) -> Path:
    """Safely extract rel_spec from a git commit SHA into a read-only cache via git archive."""
    dest = cache_root / sha
    target = dest / rel_spec
    if target.is_dir():
        return target
    proc = subprocess.run(
        ["git", "-C", str(repo_dir.resolve()), "archive", "--format=tar", sha, "--", rel_spec.as_posix()],
        capture_output=True,
        timeout=10,
        check=True,
    )
    staging = Path(tempfile.mkdtemp(prefix=f"ref-{sha[:7]}-", dir=str(cache_root)))
    try:
        with tarfile.open(fileobj=io.BytesIO(proc.stdout), mode="r:") as tf:
            members = tf.getmembers()
            for member in members:
                if member.issym() or member.islnk() or member.isdev() or member.isfifo() or member.ischr() or member.isblk():
                    raise ValueError(f"ref archive contains unsupported entry: {member.name}")
                if not (member.isfile() or member.isdir()):
                    raise ValueError(f"ref archive contains non-regular entry: {member.name}")
                mpath = Path(member.name)
                if mpath.is_absolute() or ".." in mpath.parts:
                    raise ValueError(f"ref archive contains unsafe path: {member.name}")
            if hasattr(tarfile, "data_filter"):
                tf.extractall(path=staging, members=members, filter="data")
            else:
                tf.extractall(path=staging, members=members)
        if not (staging / rel_spec).is_dir():
            raise FileNotFoundError(f"{rel_spec.as_posix()} not found in archive for {sha[:7]}")
        try:
            staging.rename(dest)
        except OSError:
            if not target.is_dir():
                raise
            shutil.rmtree(staging, ignore_errors=True)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return target


def current_project_id(start: Path) -> str:
    token = project_token(project_root(start))
    return token or ""


def refresh_payload(
    spec_root: Path,
    out: Path,
    project_id: str | None = None,
    *,
    watch: bool = False,
    last_good: dict[str, Any] | None = None,
) -> bool:
    """Rewrite payload.js when the spec root, evidence, or local event log is newer."""
    payload_path = out / "payload.js"
    if payload_path.is_file() and _payload_sources_mtime(spec_root) <= payload_path.stat().st_mtime:
        return False
    with _refresh_lock:
        if payload_path.is_file() and _payload_sources_mtime(spec_root) <= payload_path.stat().st_mtime:
            return False
        payload, _errors = build_payload_safe(spec_root, project_id, last_good=last_good, watch=watch)
        write_payload(payload, out)
        return True


class SpecWatcher:
    """Pure-stdlib polling watcher for specs/, sibling worktrees, and .specplane/evidence/ with debounced SSE signaling."""

    def __init__(
        self,
        spec_root: Path,
        out: Path,
        project_id: str | None = None,
        *,
        initial_payload: dict[str, Any] | None = None,
        watch: bool = True,
        poll_interval: float = WATCH_POLL_INTERVAL,
        debounce_s: float = WATCH_DEBOUNCE_S,
    ) -> None:
        self.spec_root = spec_root.resolve()
        try:
            self.rel_spec = self.spec_root.relative_to(self.spec_root.parent)
        except ValueError:
            self.rel_spec = Path("specs")
        self.evidence_root = _evidence_root(self.spec_root)
        self.out = out.resolve()
        self.project_id = project_id
        self.watch = bool(watch)
        self.poll_interval = max(0.05, float(poll_interval))
        self.debounce_s = max(0.02, float(debounce_s))
        self._stop = threading.Event()
        self._cond = threading.Condition()
        self._version = 1
        self._thread: threading.Thread | None = None
        self._ref_cache_tmp = tempfile.TemporaryDirectory(prefix="specplane-ref-cache-")
        self._ref_cache_root = Path(self._ref_cache_tmp.name)
        self._wt_cache: dict[str, tuple[dict[str, tuple[int, int]], dict[str, Any], dict[str, Any] | None]] = {}
        self._ref_payload_cache: dict[tuple[str, str], dict[str, Any]] = {}
        if initial_payload is not None:
            payload = initial_payload
            has_errors = bool(initial_payload.get("parse_errors"))
        else:
            payload, errors = build_payload_safe(self.spec_root, self.project_id, watch=self.watch)
            has_errors = bool(errors)
        worktrees, branches, _wt_roots, _br_shas, primary_wt_id = _discover_viewer_targets(self.spec_root)
        enriched = self._attach_live_context(
            payload,
            worktree_id=primary_wt_id,
            ref_name="",
            short_sha="",
            worktrees=worktrees,
            branches=branches,
        )
        self._current = enriched
        self._last_good = payload if not has_errors else None
        if self.out.is_dir():
            try:
                write_payload(enriched, self.out)
            except OSError:
                pass
        self._snapshot = _watch_snapshot(self.spec_root, self.evidence_root)
        self._multi_snapshot = self._compute_multi_snapshot()

    @staticmethod
    def _attach_live_context(
        payload: dict[str, Any],
        *,
        worktree_id: str,
        ref_name: str,
        short_sha: str,
        worktrees: list[dict[str, Any]],
        branches: list[dict[str, str]],
    ) -> dict[str, Any]:
        out = dict(payload)
        ctx = dict(out.get("context") or {})
        ctx["live_server"] = True
        ctx["mode"] = "snapshot" if ref_name else "worktree"
        ctx["worktree"] = worktree_id if not ref_name else ""
        ctx["ref"] = ref_name
        ctx["short_sha"] = short_sha
        ctx["worktrees"] = worktrees
        ctx["branches"] = branches
        out["context"] = ctx
        return out

    def _compute_multi_snapshot(
        self,
    ) -> tuple[
        dict[str, tuple[int, int]],
        dict[str, dict[str, tuple[int, int]]],
        tuple[tuple[str, str, int], ...],
        tuple[tuple[str, str], ...],
    ]:
        primary_snap = _watch_snapshot(self.spec_root, self.evidence_root)
        worktrees, branches, wt_roots, branch_shas, primary_wt_id = _discover_viewer_targets(self.spec_root)
        wt_snaps: dict[str, dict[str, tuple[int, int]]] = {}
        for wt_id, wt_spec in wt_roots.items():
            if wt_id == primary_wt_id:
                continue
            try:
                wt_snaps[wt_id] = _watch_snapshot(wt_spec)
            except OSError:
                continue
        wt_sig = tuple((w["id"], w["branch"], int(w["open_changes"])) for w in worktrees)
        br_sig = tuple((b["name"], branch_shas.get(b["name"], "")) for b in branches)
        return primary_snap, wt_snaps, wt_sig, br_sig

    def targets_summary(self) -> dict[str, Any]:
        worktrees, branches, _wt_roots, _br_shas, _primary_wt_id = _discover_viewer_targets(self.spec_root)
        return {"worktrees": worktrees, "branches": branches}

    def payload_for_target(
        self,
        wt: str | None = None,
        ref: str | None = None,
    ) -> tuple[dict[str, Any] | None, int, str | None]:
        wt_clean = str(wt or "").strip()
        ref_clean = str(ref or "").strip()
        if wt_clean and ref_clean:
            return None, 400, "cannot specify both wt and ref"
        worktrees, branches, wt_roots, branch_shas, primary_wt_id = _discover_viewer_targets(self.spec_root)
        if not wt_clean and not ref_clean or wt_clean == primary_wt_id:
            if not self.watch:
                self.rebuild()
            enriched = self._attach_live_context(
                self.current_payload,
                worktree_id=primary_wt_id,
                ref_name="",
                short_sha="",
                worktrees=worktrees,
                branches=branches,
            )
            return enriched, 200, None
        if wt_clean:
            wt_spec = wt_roots.get(wt_clean)
            if wt_spec is None:
                return None, 404, f"unknown worktree: {wt_clean}"
            try:
                snap = _watch_snapshot(wt_spec)
            except OSError as exc:
                return None, 404, f"unreadable worktree: {exc}"
            with _refresh_lock:
                cached = self._wt_cache.get(wt_clean)
                if cached is not None and cached[0] == snap:
                    payload = cached[1]
                else:
                    last_good = cached[2] if cached is not None else None
                    payload, errors = build_payload_safe(
                        wt_spec,
                        self.project_id,
                        last_good=last_good,
                        watch=self.watch,
                    )
                    new_last_good = payload if not errors else last_good
                    self._wt_cache[wt_clean] = (snap, payload, new_last_good)
            enriched = self._attach_live_context(
                payload,
                worktree_id=wt_clean,
                ref_name="",
                short_sha="",
                worktrees=worktrees,
                branches=branches,
            )
            return enriched, 200, None

        sha = branch_shas.get(ref_clean)
        if not sha:
            return None, 404, f"unknown branch: {ref_clean}"
        cache_key = (ref_clean, sha)
        with _refresh_lock:
            payload = self._ref_payload_cache.get(cache_key)
            if payload is None:
                try:
                    snap_spec_root = _materialize_ref_spec_root(
                        self.spec_root.parent,
                        sha,
                        self.rel_spec,
                        self._ref_cache_root,
                    )
                except (OSError, subprocess.SubprocessError, tarfile.TarError, ValueError) as exc:
                    return None, 500, f"failed to read branch snapshot: {exc}"
                payload, _errors = build_payload_safe(
                    snap_spec_root,
                    self.project_id,
                    watch=False,
                    branch_override=ref_clean,
                )
                self._ref_payload_cache[cache_key] = payload
        enriched = self._attach_live_context(
            payload,
            worktree_id="",
            ref_name=ref_clean,
            short_sha=sha[:7],
            worktrees=worktrees,
            branches=branches,
        )
        return enriched, 200, None

    @property
    def version(self) -> int:
        with self._cond:
            return self._version

    @property
    def current_payload(self) -> dict[str, Any]:
        with self._cond:
            return self._current

    def rebuild(self) -> int:
        with _refresh_lock:
            payload, errors = build_payload_safe(
                self.spec_root,
                self.project_id,
                last_good=self._last_good,
                watch=self.watch,
            )
            worktrees, branches, _wt_roots, _br_shas, primary_wt_id = _discover_viewer_targets(self.spec_root)
            enriched = self._attach_live_context(
                payload,
                worktree_id=primary_wt_id,
                ref_name="",
                short_sha="",
                worktrees=worktrees,
                branches=branches,
            )
            write_payload(enriched, self.out)
            with self._cond:
                self._current = enriched
                if not errors:
                    self._last_good = payload
                self._version += 1
                ver = self._version
                self._cond.notify_all()
            return ver

    def wait_for_change(self, last_version: int, timeout: float = 15.0) -> tuple[int, bool]:
        """Block until version > last_version, watcher stops, or timeout elapses."""
        with self._cond:
            if self._version > last_version or self._stop.is_set():
                return self._version, bool(self._current.get("parse_errors"))
            self._cond.wait(timeout=timeout)
            return self._version, bool(self._current.get("parse_errors"))

    def _run(self) -> None:
        while not self._stop.wait(self.poll_interval):
            multi = self._compute_multi_snapshot()
            if multi == self._multi_snapshot:
                continue
            # Short debounce: wait for burst of writes to settle before rebuilding.
            while not self._stop.wait(self.debounce_s):
                next_multi = self._compute_multi_snapshot()
                if next_multi == multi:
                    break
                multi = next_multi
            if self._stop.is_set():
                break
            prev_primary, prev_wts, _prev_wt_sig, _prev_br_sig = self._multi_snapshot
            new_primary, new_wts, _new_wt_sig, _new_br_sig = multi
            self._multi_snapshot = multi
            self._snapshot = new_primary
            if new_primary != prev_primary:
                self.rebuild()
            else:
                with _refresh_lock:
                    for wt_id in list(self._wt_cache.keys()):
                        if wt_id not in new_wts or new_wts[wt_id] != prev_wts.get(wt_id):
                            self._wt_cache.pop(wt_id, None)
                    worktrees, branches, _wt_roots, _br_shas, primary_wt_id = _discover_viewer_targets(self.spec_root)
                    enriched = self._attach_live_context(
                        self._current,
                        worktree_id=primary_wt_id,
                        ref_name="",
                        short_sha="",
                        worktrees=worktrees,
                        branches=branches,
                    )
                    try:
                        write_payload(enriched, self.out)
                    except OSError:
                        pass
                with self._cond:
                    self._current = enriched
                    self._version += 1
                    self._cond.notify_all()

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="specplane-view-watcher", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        with self._cond:
            self._cond.notify_all()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        try:
            self._ref_cache_tmp.cleanup()
        except OSError:
            pass


_BENIGN_DISCONNECT_ERRORS = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)


class _ViewerHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        exc = sys.exc_info()[1]
        if isinstance(exc, _BENIGN_DISCONNECT_ERRORS):
            return
        super().handle_error(request, client_address)


def _bind_server(port: int, handler_cls: type[SimpleHTTPRequestHandler]) -> ThreadingHTTPServer:
    """Bind 127.0.0.1 only. Auto-fallback to an ephemeral port if the requested port is busy."""
    if port == 0:
        return _ViewerHTTPServer(("127.0.0.1", 0), handler_cls)
    try:
        return _ViewerHTTPServer(("127.0.0.1", port), handler_cls)
    except OSError:
        return _ViewerHTTPServer(("127.0.0.1", 0), handler_cls)


def _pct_decode(raw: str) -> str:
    data = raw.replace("+", " ").encode("utf-8")
    decoded = re.sub(rb"%([0-9A-Fa-f]{2})", lambda m: bytes([int(m.group(1), 16)]), data)
    return decoded.decode("utf-8", errors="replace")


def _split_path_query(raw_path: str) -> tuple[str, dict[str, str]]:
    path, _, query = raw_path.partition("?")
    params: dict[str, str] = {}
    if query:
        for part in query.split("&"):
            if not part:
                continue
            key, sep, val = part.partition("=")
            k = _pct_decode(key).strip()
            if k and k not in params:
                params[k] = _pct_decode(val) if sep else ""
    return path, params


def create_server(
    out: Path,
    spec_root: Path | None = None,
    project_id: str | None = None,
    *,
    port: int = DEFAULT_PORT,
    watch: bool = True,
    initial_payload: dict[str, Any] | None = None,
    poll_interval: float = WATCH_POLL_INTERVAL,
    debounce_s: float = WATCH_DEBOUNCE_S,
) -> tuple[ThreadingHTTPServer, SpecWatcher | None]:
    out = out.resolve()
    watcher: SpecWatcher | None = None
    if spec_root is not None:
        watcher = SpecWatcher(
            spec_root,
            out,
            project_id,
            initial_payload=initial_payload,
            watch=watch,
            poll_interval=poll_interval,
            debounce_s=debounce_s,
        )
        if watch:
            watcher.start()

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, directory=str(out), **kwargs)

        def handle(self) -> None:
            try:
                super().handle()
            except _BENIGN_DISCONNECT_ERRORS:
                return

        def _send_json_bytes(self, data: Any, status: int = 200) -> None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_json_payload(self, wt: str | None = None, ref: str | None = None) -> None:
            if watcher is not None:
                data, status, err = watcher.payload_for_target(wt=wt, ref=ref)
                if err is not None or data is None:
                    self._send_json_bytes({"error": err or "not found"}, status=status)
                    return
                self._send_json_bytes(data, status=200)
                return
            if wt or ref:
                self._send_json_bytes({"error": "target switching unavailable"}, status=404)
                return
            self._send_json_bytes(initial_payload or {}, status=200)

        def _send_targets_json(self) -> None:
            if watcher is not None:
                self._send_json_bytes(watcher.targets_summary(), status=200)
            else:
                self._send_json_bytes({"worktrees": [], "branches": []}, status=200)

        def _send_sse(self) -> None:
            if not watch or watcher is None:
                self.send_response(204)
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            try:
                last_ver = watcher.version
                hello = json.dumps({"version": last_ver, "watch": True})
                self.wfile.write(f"event: connected\ndata: {hello}\n\n".encode("utf-8"))
                self.wfile.flush()
                while not watcher._stop.is_set():
                    new_ver, has_errors = watcher.wait_for_change(last_ver, timeout=15.0)
                    if watcher._stop.is_set():
                        break
                    if new_ver != last_ver:
                        last_ver = new_ver
                        msg = json.dumps({"version": last_ver, "has_errors": has_errors})
                        self.wfile.write(f"event: update\ndata: {msg}\n\n".encode("utf-8"))
                        self.wfile.flush()
                    else:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                return

        def _send_js_payload(self, wt: str | None = None, ref: str | None = None) -> None:
            if watcher is not None:
                data, status, err = watcher.payload_for_target(wt=wt, ref=ref)
                if err is not None or data is None:
                    msg = (err or "not found").encode("utf-8")
                    self.send_response(status)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(msg)))
                    self.end_headers()
                    self.wfile.write(msg)
                    return
                body = (
                    "window.SPECPLANE_VIEW = "
                    + json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
                    + ";\n"
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/javascript; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self._send_json_bytes({"error": "target switching unavailable"}, status=404)

        def do_GET(self) -> None:
            req_path, qs = _split_path_query(self.path)
            if req_path == "/events":
                self._send_sse()
                return
            if req_path == "/targets.json":
                self._send_targets_json()
                return
            if req_path == "/payload.json":
                wt = qs.get("wt", "").strip() or None
                ref = qs.get("ref", "").strip() or None
                self._send_json_payload(wt=wt, ref=ref)
                return
            if req_path == "/payload.js" and watcher is not None:
                wt = qs.get("wt", "").strip() or None
                ref = qs.get("ref", "").strip() or None
                self._send_js_payload(wt=wt, ref=ref)
                return
            if spec_root is not None and not watch and req_path in ("/", "/index.html", "/payload.js"):
                if watcher is not None:
                    watcher.rebuild()
                else:
                    refresh_payload(spec_root, out, project_id, watch=False, last_good=None)
            super().do_GET()

        def end_headers(self) -> None:
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html", "/payload.js", "/payload.json", "/targets.json"):
                self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def log_message(self, fmt: str, *args: Any) -> None:
            return

    httpd = _bind_server(port, Handler)
    return httpd, watcher


def _trim_intent_diff_to_keep(idiff: dict[str, Any], keep_ids: set[str]) -> dict[str, Any]:
    out = dict(idiff)
    sg = dict(out.get("subgraph") or {})
    kept_nodes = [
        n for n in (sg.get("nodes") or [])
        if isinstance(n, dict) and str(n.get("id") or "").strip() in keep_ids
    ]
    kept_edges = [
        e for e in (sg.get("edges") or [])
        if isinstance(e, dict)
        and str(e.get("from") or "").strip() in keep_ids
        and str(e.get("to") or "").strip() in keep_ids
    ]
    sg["nodes"] = kept_nodes
    sg["edges"] = kept_edges
    counts = {"added": 0, "modified": 0, "retired": 0, "context": 0}
    for n in kept_nodes:
        role = str(n.get("role") or "context")
        if role in counts:
            counts[role] += 1
    sg["counts"] = counts
    out["subgraph"] = sg
    out["subgraph_mermaid"] = _subgraph_mermaid(out)
    out["promise_ids"] = [s for s in (out.get("promise_ids") or []) if s in keep_ids]
    out["diffs"] = [
        d for d in (out.get("diffs") or [])
        if isinstance(d, dict) and str(d.get("id") or "").strip() in keep_ids
    ]
    risks = dict(out.get("risks") or {})
    risks["new_capabilities"] = [s for s in (risks.get("new_capabilities") or []) if s in keep_ids]
    risks["foundation_invariants"] = [
        inv for inv in (risks.get("foundation_invariants") or [])
        if isinstance(inv, dict) and str(inv.get("foundation") or "").strip() in keep_ids
    ]
    risks["entity_seams"] = [
        seam for seam in (risks.get("entity_seams") or [])
        if isinstance(seam, dict)
        and (
            str(seam.get("owner") or "").strip() in keep_ids
            or str(seam.get("consumer") or "").strip() in keep_ids
        )
    ]
    risks["runtime_assumptions"] = [
        item for item in (risks.get("runtime_assumptions") or [])
        if isinstance(item, dict) and str(item.get("container") or "").strip() in keep_ids
    ]
    raw_overlaps = risks.get("blast_overlaps")
    if isinstance(raw_overlaps, list):
        kept_overlaps: list[dict[str, Any]] = []
        for ov in raw_overlaps:
            if not isinstance(ov, dict):
                continue
            d_ids = [s for s in (ov.get("direct_ids") or []) if s in keep_ids]
            i_ids = [s for s in (ov.get("indirect_ids") or []) if s in keep_ids]
            if d_ids or i_ids:
                ov_copy = dict(ov)
                ov_copy["direct_ids"] = d_ids
                ov_copy["indirect_ids"] = i_ids
                kept_overlaps.append(ov_copy)
        risks["blast_overlaps"] = kept_overlaps
    out["risks"] = risks
    if "subject_diagrams" in out:
        out["subject_diagrams"] = [
            d for d in (out.get("subject_diagrams") or [])
            if isinstance(d, dict) and str(d.get("spec_id") or "").strip() in keep_ids
        ]
    return out


def serve(
    out: Path,
    open_browser: bool,
    spec_root: Path | None = None,
    project_id: str | None = None,
    port: int = DEFAULT_PORT,
    watch: bool = True,
    config_dir: Path | None = None,
    initial_change: str | None = None,
) -> int:
    httpd, watcher = create_server(
        out,
        spec_root=spec_root,
        project_id=project_id,
        port=port,
        watch=watch,
    )
    host, bound_port = httpd.server_address
    base_url = f"http://{host}:{bound_port}/"
    slug = str(initial_change or "").strip()
    url = format_viewer_change_url(base_url, slug) if slug else base_url
    hint_root = (
        config_dir.resolve()
        if config_dir is not None
        else (spec_root.parent.resolve() if spec_root is not None else out.parent.resolve())
    )
    my_pid = os.getpid()
    if spec_root is not None:
        try:
            write_viewer_hint(
                hint_root,
                url=base_url,
                port=bound_port,
                pid=my_pid,
                spec_root=spec_root,
            )
            atexit.register(remove_viewer_hint, hint_root, pid=my_pid)
        except OSError:
            pass
    sys.stdout.write(url + "\n")
    sys.stdout.flush()
    if open_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        return 0
    finally:
        if spec_root is not None:
            remove_viewer_hint(hint_root, pid=my_pid)
        if watcher is not None:
            watcher.stop()
        httpd.server_close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Human readout of retrieve. Local and read-only.")
    parser.add_argument("--spec-root", type=Path, default=None)
    parser.add_argument("--config-dir", type=Path, default=Path.cwd())
    parser.add_argument("--out", type=Path, default=None, help="Output directory (default: .specplane/view)")
    parser.add_argument("--open", action="store_true", dest="open_browser", help="Also launch the browser")
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help="Port on 127.0.0.1 (default: 8765; falls back if busy; 0 for ephemeral)",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        dest="watch",
        default=True,
        help="Watch specs/ and .specplane/evidence/ for live updates (default: on)",
    )
    parser.add_argument(
        "--export",
        type=Path,
        default=None,
        help="Export a self-contained offline static viewer folder (with data.json) or single .html file and exit",
    )
    parser.add_argument(
        "--focus",
        action="append",
        default=[],
        help="Restrict --export payload to focused spec ID(s) and their blast neighborhood (repeatable or comma-separated)",
    )
    parser.add_argument(
        "--focus-depth",
        type=str,
        default=None,
        help="Maximum blast hop distance for --export --focus (>= 0, default: 1; use 'all' for full blast)",
    )
    parser.add_argument(
        "--exclude-adr-bodies",
        action="store_true",
        default=False,
        help="Omit full Markdown ADR bodies from --export data.json and payload.js",
    )
    parser.add_argument(
        "--public",
        action="store_true",
        default=False,
        help="Assert public-hosting export; requires export.public: true in specplane.config.json",
    )
    parser.add_argument(
        "--include-internal",
        action="store_true",
        default=False,
        help="Include specs marked meta.visibility: internal or private (cannot combine with --public)",
    )
    parser.add_argument(
        "--change",
        default="",
        help="Open/print deep link focused on a specific change slug (?focus=<slug>&tab=change)",
    )
    parser.add_argument(
        "--no-watch",
        action="store_false",
        dest="watch",
        help="Disable live file watcher and SSE auto-reload",
    )
    args = parser.parse_args(argv)

    spec_root = resolve_spec_root(args.spec_root, args.config_dir)
    if not spec_root.is_dir():
        sys.stderr.write(f"spec root does not exist: {spec_root} (pass --spec-root)\n")
        return 1
    project_id = current_project_id(args.config_dir.resolve())
    if args.export is not None:
        raw_depth = getattr(args, "focus_depth", None)
        try:
            parse_focus_depth(raw_depth)
            index_path = export_site(
                spec_root,
                args.export,
                project_id,
                focus_ids=getattr(args, "focus", None),
                focus_depth=raw_depth,
                exclude_adr_bodies=bool(getattr(args, "exclude_adr_bodies", False)),
                public=bool(getattr(args, "public", False)),
                include_internal=bool(getattr(args, "include_internal", False)),
                config_dir=args.config_dir.resolve(),
            )
        except ValueError as exc:
            sys.stderr.write(f"{exc}\n")
            return 2
        sys.stdout.write(str(index_path) + "\n")
        return 0
    out = args.out if args.out is not None else args.config_dir / ".specplane" / "view"
    payload, _errors = build_payload_safe(spec_root, project_id, watch=bool(args.watch))
    write_site(payload, out)
    initial_change = str(getattr(args, "change", "") or "").strip() or None
    serve_kwargs: dict[str, Any] = {"port": args.port, "watch": bool(args.watch)}
    if args.config_dir.resolve() != spec_root.parent.resolve():
        serve_kwargs["config_dir"] = args.config_dir
    if initial_change is not None:
        serve_kwargs["initial_change"] = initial_change
    return serve(out, args.open_browser, spec_root, project_id, **serve_kwargs)


if __name__ == "__main__":
    sys.exit(main())
