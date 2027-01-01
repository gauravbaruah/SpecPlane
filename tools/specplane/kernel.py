"""Kernel graph: live specs + open change folders. Deterministic; no LLM."""

from __future__ import annotations

import copy
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from collections import deque
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import quote

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback
    fcntl = None  # type: ignore[assignment]

import yaml

if __package__:
    from .validate import (
        ACCEPTANCE_VALUES,
        ACTIVATION_VALUES,
        EXECUTION_MODES,
        TEST_TYPES,
        SpecDoc,
        as_str_list,
        dig,
        index_by_id,
        load_specs,
        validate,
    )
else:
    from validate import (  # type: ignore[no-redef]
        ACCEPTANCE_VALUES,
        ACTIVATION_VALUES,
        EXECUTION_MODES,
        TEST_TYPES,
        SpecDoc,
        as_str_list,
        dig,
        index_by_id,
        load_specs,
        validate,
    )


LIVE_STATUSES = {
    "planned",
    "in_progress",
    "launched",
    "draft",
    "active",
    "",
}
REPLACED_STATUSES = {"deprecated", "archived"}
SPEC_STATUSES = frozenset(
    {"draft", "planned", "in_progress", "active", "launched", "deprecated", "archived", "inferred"}
)
RESERVED_PATCH_PATHS: tuple[tuple[str, ...], ...] = (
    ("meta", "id"),
    ("meta", "level"),
    ("meta", "version"),
    ("meta", "introduced_in"),
    ("meta", "last_updated"),
    ("changelog",),
)
INFERRED_MARKERS = {"inferred"}
TERMINAL_CHANGE_STATUSES = {
    "promoted",
    "applied",
    "failed",
    "rejected",
    "superseded",
    "deferred",
    "reverted",
    "archived",
}
EXPLICIT_TERMINAL_OUTCOMES = {
    "promoted",
    "failed",
    "rejected",
    "superseded",
    "deferred",
    "reverted",
    "applied",
}
# Capability Phase 1 lists. data_classification is a label, not a promise sentence.
CONSTRAINT_LIST_KEYS = ("legal", "security", "ux")
CHANGE_OPEN = "OPEN"
CHANGE_PROMOTED = "PROMOTED"
CHANGE_MISSING = "MISSING"
CHANGE_MIXED = "MIXED"
CHANGE_PARTIAL = "PARTIAL"


@dataclass
class Change:
    change_id: str
    kind: str
    status: str
    promise_ids: list[str]
    path: Path
    data: dict[str, Any] = field(default_factory=dict)

    @property
    def open(self) -> bool:
        return self.status.strip().lower() not in TERMINAL_CHANGE_STATUSES


@dataclass
class Decision:
    decision_id: str
    date: str
    status: str
    domain: str
    summary: str
    affected_spec_ids: list[str]
    supersedes: list[str]
    superseded_by: list[str]
    change_id: str
    revisit_when: str
    path: Path
    body: str = ""
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class Kernel:
    spec_root: Path
    docs: list[SpecDoc]
    by_id: dict[str, SpecDoc]
    changes: list[Change]
    archived: list[Change] = field(default_factory=list)
    decisions: list[Decision] = field(default_factory=list)
    decisions_by_id: dict[str, Decision] = field(default_factory=dict)


def _read_change_folder(folder: Path) -> Change:
    data: dict[str, Any] = {}
    proposal = folder / "proposal.yaml"
    if proposal.is_file():
        loaded = yaml.safe_load(proposal.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            data = loaded
    delta_path = folder / "delta.yaml"
    if delta_path.is_file():
        delta = yaml.safe_load(delta_path.read_text(encoding="utf-8"))
        if isinstance(delta, dict):
            data = {**delta, **data}
    change_id = str(data.get("id") or data.get("change_id") or folder.name)
    kind = str(data.get("kind") or "")
    status = str(data.get("status") or "in-flight")
    promise_ids = as_str_list(data.get("promise_ids"))
    return Change(
        change_id=change_id,
        kind=kind,
        status=status,
        promise_ids=promise_ids,
        path=folder,
        data=data,
    )


def load_changes(spec_root: Path) -> list[Change]:
    root = spec_root / "changes"
    if not root.is_dir():
        return []
    out: list[Change] = []
    for folder in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")):
        if folder.name == "_archive":
            continue
        out.append(_read_change_folder(folder))
    return out


def load_archived_changes(spec_root: Path) -> list[Change]:
    root = spec_root / "changes" / "_archive"
    if not root.is_dir():
        return []
    out: list[Change] = []
    for folder in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")):
        out.append(_read_change_folder(folder))
    return out


def _parse_front_matter_text(text: str) -> tuple[dict[str, Any] | None, str, str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None, text, "decision metadata missing front matter"
    end = -1
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end = idx
            break
    if end < 0:
        return None, text, "decision front matter is not closed"
    raw = "\n".join(lines[1:end]).strip()
    body = "\n".join(lines[end + 1 :])
    if not raw:
        return None, body, "decision front matter is empty"
    try:
        loaded = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        return None, body, f"decision front matter parse error: {exc}"
    if not isinstance(loaded, dict):
        return None, body, "decision front matter must be a mapping"
    return loaded, body, ""


def _date_str(value: Any) -> str:
    if value is None:
        return ""
    if hasattr(value, "isoformat"):
        return str(value.isoformat())[:10]
    text = str(value).strip()
    if len(text) >= 10 and text[4:5] == "-" and text[7:8] == "-":
        return text[:10]
    return text


def load_decisions(spec_root: Path) -> list[Decision]:
    root = spec_root / "decisions"
    if not root.is_dir():
        return []
    out: list[Decision] = []
    for path in sorted(p for p in root.glob("*.md") if p.name.lower() != "readme.md"):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        fm, body, err = _parse_front_matter_text(text)
        if err or fm is None:
            continue
        did = str(fm.get("id") or path.stem).strip()
        if not did:
            continue
        superseded_by = _as_clean_list(fm.get("superseded_by"))
        out.append(
            Decision(
                decision_id=did,
                date=_date_str(fm.get("date")),
                status=str(fm.get("status") or "").strip().lower() or "proposed",
                domain=str(fm.get("domain") or "").strip(),
                summary=str(fm.get("summary") or "").strip(),
                affected_spec_ids=_as_clean_list(fm.get("affected_spec_ids")),
                supersedes=_as_clean_list(fm.get("supersedes")),
                superseded_by=superseded_by,
                change_id=str(fm.get("change_id") or "").strip(),
                revisit_when=str(fm.get("revisit_when") or "").strip(),
                path=path,
                body=body.strip(),
                data=fm,
            )
        )
    return out


def load_kernel(spec_root: Path) -> Kernel:
    spec_root = spec_root.resolve()
    docs, _findings = load_specs(spec_root)
    decisions = load_decisions(spec_root)
    decisions_by_id = {d.decision_id: d for d in decisions}
    return Kernel(
        spec_root=spec_root,
        docs=docs,
        by_id=index_by_id(docs),
        changes=load_changes(spec_root),
        archived=load_archived_changes(spec_root),
        decisions=decisions,
        decisions_by_id=decisions_by_id,
    )


def resolve_change_state(spec_root: Path, slug: str) -> str:
    """Filesystem truth: OPEN, PROMOTED, MIXED, or MISSING."""
    name = (slug or "").strip()
    if not name or name == "_archive":
        return CHANGE_MISSING
    open_dir = spec_root / "changes" / name
    archive_dir = spec_root / "changes" / "_archive" / name
    exists_open = open_dir.is_dir()
    exists_archive = archive_dir.is_dir()
    if exists_open and exists_archive:
        return CHANGE_MIXED
    if exists_open:
        return CHANGE_OPEN
    if exists_archive:
        return CHANGE_PROMOTED
    return CHANGE_MISSING


def resolve_change(kernel: Kernel, slug: str) -> tuple[str, Change | None]:
    state = resolve_change_state(kernel.spec_root, slug)
    name = (slug or "").strip()
    if state == CHANGE_OPEN:
        for change in kernel.changes:
            if change.path.name == name:
                return state, change
        return state, _read_change_folder(kernel.spec_root / "changes" / name)
    if state == CHANGE_PROMOTED:
        for change in kernel.archived:
            if change.path.name == name:
                return state, change
        return state, _read_change_folder(kernel.spec_root / "changes" / "_archive" / name)
    return state, None


def packet_slugs_in_files(files: list[str]) -> list[str]:
    """Open or archived change slugs named in a path list."""
    slugs: list[str] = []
    for raw in files:
        parts = tuple(part for part in Path(raw).parts if part not in {".", ""})
        for index, part in enumerate(parts[:-1]):
            if part != "changes" or index == 0 or parts[index - 1] != "specs":
                continue
            nxt = parts[index + 1]
            if nxt == "_archive":
                if index + 2 >= len(parts):
                    break
                slug = parts[index + 2]
                if slug.endswith((".yaml", ".yml", ".md")):
                    break
                slugs.append(slug)
                break
            if nxt.endswith((".yaml", ".yml", ".md")):
                break
            slugs.append(nxt)
            break
    return sorted(set(slugs))


def bit_of(doc: SpecDoc) -> str:
    tags = {str(t).lower() for t in (doc.meta.get("tags") or []) if t}
    if tags & INFERRED_MARKERS:
        return "inferred"
    status = str(doc.meta.get("status") or "")
    if status in REPLACED_STATUSES or doc.meta.get("replaced_by"):
        return "replaced"
    if status in LIVE_STATUSES:
        return "live"
    return "live"


def acceptance_of(doc: SpecDoc) -> str:
    """Return explicit meta.acceptance if set as a non-empty string, else empty string."""
    raw = doc.meta.get("acceptance")
    if isinstance(raw, str):
        return raw.strip()
    return ""


def activation_of(doc: SpecDoc) -> str:
    """Return explicit meta.activation if set as a non-empty string, else empty string."""
    raw = doc.meta.get("activation")
    if isinstance(raw, str):
        return raw.strip()
    return ""


def lifecycle_summary(doc: SpecDoc) -> dict[str, Any]:
    """Return the 3-dimension lifecycle summary (bit, acceptance, activation, merged_dark)."""
    bit = bit_of(doc)
    acc_raw = acceptance_of(doc)
    act_raw = activation_of(doc)
    acc = acc_raw or "accepted"
    act = act_raw or "on"
    merged_dark = bit == "live" and (act == "off" or acc == "pending")
    return {
        "bit": bit,
        "acceptance": acc,
        "acceptance_explicit": bool(acc_raw),
        "activation": act,
        "activation_explicit": bool(act_raw),
        "merged_dark": merged_dark,
    }


def _change_lifecycle_snapshot(kernel: Kernel, change: Change) -> dict[str, Any]:
    """Aggregate 3-dimension lifecycle snapshot across all specs touched by a change."""
    per_spec: dict[str, dict[str, Any]] = {}
    for spec_id in sorted(_change_touched_ids(change)):
        doc = kernel.by_id.get(spec_id)
        if doc is None:
            continue
        per_spec[spec_id] = lifecycle_summary(doc)

    bits = [item["bit"] for item in per_spec.values()]
    accs = [item["acceptance"] for item in per_spec.values()]
    acts = [item["activation"] for item in per_spec.values()]

    if "inferred" in bits:
        agg_bit = "inferred"
    elif "replaced" in bits:
        agg_bit = "replaced"
    else:
        agg_bit = "live"

    if "rejected" in accs:
        agg_acc = "rejected"
    elif "pending" in accs:
        agg_acc = "pending"
    elif "deferred" in accs:
        agg_acc = "deferred"
    else:
        agg_acc = "accepted"

    if "off" in acts:
        agg_act = "off"
    elif "pilot" in acts:
        agg_act = "pilot"
    else:
        agg_act = "on"

    return {
        "bit": agg_bit,
        "acceptance": agg_acc,
        "activation": agg_act,
        "merged_dark": any(item["merged_dark"] for item in per_spec.values()),
        "specs": per_spec,
    }


def _read_evidence_summary(change: Change) -> dict[str, Any]:
    """Read lifecycle and source metadata from change.path / 'evidence.json' if present."""
    manifest = change.path / "evidence.json"
    if not manifest.is_file():
        return {}
    try:
        loaded = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(loaded, dict):
        return {}
    lifecycle = loaded.get("lifecycle") if isinstance(loaded.get("lifecycle"), dict) else {}
    sources: set[str] = set()
    for src in loaded.get("sources_present") or []:
        if isinstance(src, str) and src.strip():
            sources.add(src.strip())
    if isinstance(loaded.get("source"), str) and loaded["source"].strip():
        sources.add(loaded["source"].strip())
    for bucket in ("sensors", "external_evidence", "signoffs"):
        rows = loaded.get(bucket)
        if isinstance(rows, list):
            for item in rows:
                if isinstance(item, dict):
                    s = str(item.get("source") or "").strip()
                    if s:
                        sources.add(s)
    sensors_list = loaded.get("sensors")
    bound_checks_passed = (
        loaded.get("ok") is True
        and isinstance(sensors_list, list)
        and len(sensors_list) > 0
        and all(
            isinstance(item, dict)
            and str(item.get("result") or item.get("outcome") or "").strip().lower() == "pass"
            for item in sensors_list
        )
    )
    return {
        "exists": True,
        "latest_run_id": str(loaded.get("latest_run_id") or "").strip(),
        "promoted_at": _date_str(loaded.get("promoted_at")),
        "commit_sha": str(loaded.get("commit_sha") or "").strip(),
        "bound_checks_passed": bound_checks_passed,
        "bit": str(lifecycle.get("bit") or "").strip(),
        "acceptance": str(lifecycle.get("acceptance") or "").strip(),
        "activation": str(lifecycle.get("activation") or "").strip(),
        "merged_dark": bool(lifecycle.get("merged_dark")),
        "sources": sorted(sources),
    }


def leftovers_for(kernel: Kernel, spec_id: str) -> list[str]:
    found: list[str] = []
    for doc in kernel.docs:
        if str(doc.meta.get("replaced_by") or "") == spec_id:
            found.append(doc.spec_id)
        elif bit_of(doc) == "replaced" and doc.spec_id != spec_id:
            # Only attach leftovers that point at this id.
            continue
    return found


def open_changes_for(kernel: Kernel, spec_id: str) -> list[Change]:
    return [
        change
        for change in kernel.changes
        if change.open and spec_id in change.promise_ids
    ]


def change_statements_for(change: Change, spec_id: str) -> list[str]:
    """Delta sentences for this id. The live slice is not rewritten."""

    def rows_for(only_id: str | None) -> list[str]:
        found: list[str] = []
        for key in ("ADDED", "MODIFIED", "REMOVED"):
            rows = change.data.get(key) or []
            if not isinstance(rows, list):
                continue
            for item in rows:
                if not isinstance(item, dict):
                    continue
                row_id = str(item.get("id") or "").strip()
                summary = " ".join(str(item.get("summary") or "").split())
                if only_id and row_id != only_id:
                    continue
                if not row_id and not summary:
                    continue
                found.append(f"{key} {row_id}: {summary}".strip())
        return found

    matched = rows_for(spec_id)
    return matched or rows_for(None)


def _relative_spec_path(spec_root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(spec_root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _declared_diagrams(doc: SpecDoc) -> list[dict[str, str]]:
    raw = doc.data.get("diagrams")
    if not isinstance(raw, list):
        return []
    diagrams: list[dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        row: dict[str, str] = {}
        for key in ("type", "title", "description", "mermaid"):
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                row[key] = value.strip()
        if row.get("type") or row.get("mermaid"):
            diagrams.append(row)
    return diagrams


def authored_constraint_lists(doc: SpecDoc) -> dict[str, list[str]]:
    """Legal, security, and ux sentences as authored. Omits empty lists and scalars."""
    raw = doc.data.get("constraints")
    if not isinstance(raw, dict):
        return {}
    lists: dict[str, list[str]] = {}
    for key in CONSTRAINT_LIST_KEYS:
        value = raw.get(key)
        if not isinstance(value, list):
            continue
        texts = as_str_list(value)
        if texts:
            lists[key] = texts
    return lists


def slice_fields(doc: SpecDoc, spec_root: Path | None = None) -> dict[str, Any]:
    realized = doc.data.get("realized_by") if isinstance(doc.data.get("realized_by"), dict) else {}
    deps = dig(doc.data, "implementation", "dependencies", "internal")
    depended = dig(doc.data, "implementation", "depended_on_by", "components")
    lc = lifecycle_summary(doc)
    fields: dict[str, Any] = {
        "id": doc.spec_id,
        "purpose": doc.meta.get("purpose") or "",
        "level": doc.level,
        "bit": lc["bit"],
        "acceptance": lc["acceptance"],
        "activation": lc["activation"],
        "merged_dark": lc["merged_dark"],
        "responsibilities": as_str_list(doc.data.get("responsibilities")),
        "implements": as_str_list(doc.data.get("implements")),
        "uses": as_str_list(doc.data.get("uses")),
        "realized_by_components": as_str_list(realized.get("components")),
        "realized_by_containers": as_str_list(realized.get("containers")),
        "depends_on": as_str_list(deps),
        "depended_on_by": as_str_list(depended),
    }
    constraints = authored_constraint_lists(doc)
    if constraints:
        fields["constraints"] = constraints
    if spec_root is not None:
        fields["path"] = _relative_spec_path(spec_root, doc.path)
    diagrams = _declared_diagrams(doc)
    if diagrams:
        fields["diagrams"] = diagrams
    return fields


def retrieve(kernel: Kernel, spec_id: str) -> dict[str, Any] | None:
    doc = kernel.by_id.get(spec_id)
    if not doc:
        return None
    lc = lifecycle_summary(doc)
    bit = lc["bit"]
    fields = slice_fields(doc, kernel.spec_root)
    live_slice = fields if bit == "live" else None
    declared = fields if bit == "inferred" else None
    replaced_self = spec_id if bit == "replaced" else None
    payload: dict[str, Any] = {
        "id": spec_id,
        "bit": bit,
        "acceptance": lc["acceptance"],
        "acceptance_explicit": lc["acceptance_explicit"],
        "activation": lc["activation"],
        "activation_explicit": lc["activation_explicit"],
        "merged_dark": lc["merged_dark"],
        "lifecycle": lc,
        "review_state": str(doc.meta.get("review_state") or ""),
        "status": str(doc.meta.get("status") or ""),
        "live": live_slice,
        "replaced": leftovers_for(kernel, spec_id)
        + ([replaced_self] if replaced_self else []),
        "in_flight": [
            {
                "id": c.change_id,
                "kind": c.kind,
                "path": str(c.path),
                "statements": change_statements_for(c, spec_id),
            }
            for c in open_changes_for(kernel, spec_id)
        ],
        "inferred_as_live": False,
    }
    if declared is not None:
        payload["declared"] = declared
    if bit == "live" and payload["in_flight"] and is_phase1_shaped(doc):
        payload["readiness"] = (
            "Implementation is underway and no implementation relationships are declared."
        )
    payload["history"] = history_for_spec(kernel, spec_id)
    decisions = _collect_related_decisions(kernel, {spec_id})
    if decisions:
        payload["decisions"] = decisions
    return payload


def _change_touched_ids(change: Change) -> list[str]:
    touched = {item for item in change.promise_ids if looks_like_spec_id(item)}
    for key in ("ADDED", "MODIFIED", "REMOVED", "REPLACED", "RETIRED"):
        rows = change.data.get(key) or []
        if not isinstance(rows, list):
            continue
        for row in rows:
            value = ""
            if isinstance(row, dict):
                value = str(row.get("id") or "").strip()
            elif isinstance(row, str):
                value = row.strip()
            if looks_like_spec_id(value):
                touched.add(value)
    return sorted(touched)


def _change_lifecycle(change: Change) -> str:
    spec_root = next(
        (parent for parent in [change.path, *change.path.parents] if parent.name == "specs"),
        None,
    )
    if spec_root is None:
        return "unknown"
    state = resolve_change_state(spec_root, change.path.name)
    status = str(change.status or "").strip().lower()
    if state == CHANGE_OPEN:
        if status in EXPLICIT_TERMINAL_OUTCOMES:
            return status
        if status in {"in-flight", "open", "draft", "proposed"}:
            return status
        return "proposed"
    if state == CHANGE_PROMOTED:
        if status in EXPLICIT_TERMINAL_OUTCOMES:
            return status
        return "applied"
    return "unknown"


def _git_is_shallow(cwd: Path) -> bool:
    target = cwd if cwd.is_dir() else cwd.parent
    if not target.exists():
        return False
    try:
        proc = subprocess.run(
            ["git", "-C", str(target), "rev-parse", "--is-shallow-repository"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0 and proc.stdout.strip().lower() == "true"


def _git_in_repo(cwd: Path) -> bool:
    target = cwd if cwd.is_dir() else cwd.parent
    if not target.exists():
        return False
    try:
        proc = subprocess.run(
            ["git", "-C", str(target), "rev-parse", "--is-inside-work-tree"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0 and proc.stdout.strip().lower() == "true"


def _git_commit_is_ancestor(cwd: Path, sha: str) -> bool:
    clean = (sha or "").strip()
    target = cwd if cwd.is_dir() else cwd.parent
    if not clean or not target.exists():
        return False
    try:
        proc = subprocess.run(
            ["git", "-C", str(target), "merge-base", "--is-ancestor", clean, "HEAD"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0


def _git_file_added_commit(path: Path) -> str:
    target = path if path.is_file() else path.parent
    if not target.exists():
        return ""
    cwd = target.parent if target.is_file() else target
    if _git_is_shallow(cwd):
        return ""
    try:
        proc = subprocess.run(
            [
                "git",
                "-C",
                str(cwd),
                "log",
                "--diff-filter=A",
                "--format=%H",
                "-n",
                "1",
                "--",
                path.name if path.is_file() else ".",
            ],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if proc.returncode != 0:
        return ""
    out = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    return out[-1] if out else ""


def _git_file_added_date(path: Path) -> str:
    target = path if path.is_file() else path.parent
    if not target.exists():
        return ""
    cwd = target.parent if target.is_file() else target
    if _git_is_shallow(cwd):
        return ""
    try:
        proc = subprocess.run(
            [
                "git",
                "-C",
                str(cwd),
                "log",
                "--diff-filter=A",
                "--follow",
                "--format=%cs",
                "-n",
                "1",
                "--",
                path.name if path.is_file() else ".",
            ],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if proc.returncode != 0:
        return ""
    out = proc.stdout.strip().splitlines()
    if not out:
        return ""
    candidate = out[-1].strip()
    if len(candidate) == 10 and candidate[4:5] == "-" and candidate[7:8] == "-":
        return candidate
    return ""


def _changelog_dates_by_author(kernel: Kernel) -> dict[str, str]:
    dates: dict[str, str] = {}
    for doc in kernel.docs:
        entries = doc.data.get("changelog")
        if not isinstance(entries, list):
            continue
        for row in entries:
            if not isinstance(row, dict):
                continue
            author = str(row.get("author") or "").strip()
            d_str = _date_str(row.get("date"))
            if not author or not d_str:
                continue
            prev = dates.get(author)
            if not prev or d_str > prev:
                dates[author] = d_str
    return dates


def _git_changes_provenance_index(spec_root: Path) -> dict[str, Any]:
    """Batch-collect git creation dates and archive rename provenance for specs/changes."""
    empty: dict[str, Any] = {
        "in_repo": False,
        "shallow": False,
        "repo_root": None,
        "added_date": {},
        "fallback_date": {},
        "added_commit": {},
        "renamed_from": {},
    }
    changes_dir = spec_root / "changes"
    if not changes_dir.exists():
        return empty
    try:
        meta_proc = subprocess.run(
            [
                "git",
                "-C",
                str(changes_dir),
                "rev-parse",
                "--show-toplevel",
                "--is-inside-work-tree",
                "--is-shallow-repository",
            ],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return empty
    if meta_proc.returncode != 0:
        return empty
    meta_lines = [line.strip() for line in meta_proc.stdout.splitlines() if line.strip()]
    if len(meta_lines) < 3 or meta_lines[1].lower() != "true":
        return empty
    repo_root = Path(meta_lines[0]).resolve()
    is_shallow = meta_lines[2].lower() == "true"
    if is_shallow:
        return {**empty, "in_repo": True, "shallow": True, "repo_root": repo_root}
    try:
        rel_changes = changes_dir.resolve().relative_to(repo_root).as_posix()
    except ValueError:
        return empty

    try:
        log_proc = subprocess.run(
            [
                "git",
                "-C",
                str(repo_root),
                "-c",
                "core.quotePath=false",
                "log",
                "--name-status",
                "--diff-filter=ARC",
                "-M",
                "--format=__SPECPLANE_COMMIT__\t%H\t%cs",
                "--",
                rel_changes,
            ],
            capture_output=True,
            text=True,
            timeout=10.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return {**empty, "in_repo": True, "repo_root": repo_root}
    if log_proc.returncode != 0:
        return {**empty, "in_repo": True, "repo_root": repo_root}

    added_date: dict[str, str] = {}
    fallback_date: dict[str, str] = {}
    added_commit: dict[str, str] = {}
    renamed_from: dict[str, str] = {}
    curr_sha = ""
    curr_date = ""
    for line in log_proc.stdout.splitlines():
        if not line:
            continue
        if line.startswith("__SPECPLANE_COMMIT__\t"):
            parts = line.split("\t", 2)
            curr_sha = parts[1].strip() if len(parts) > 1 else ""
            raw_d = parts[2].strip() if len(parts) > 2 else ""
            curr_date = raw_d if (len(raw_d) == 10 and raw_d[4:5] == "-" and raw_d[7:8] == "-") else ""
            continue
        if not curr_sha:
            continue
        cols = line.split("\t")
        if len(cols) < 2:
            continue
        status = cols[0].strip()
        if status.startswith("A") and len(cols) >= 2:
            path_str = cols[1].strip()
            if path_str:
                added_commit.setdefault(path_str, curr_sha)
                if curr_date:
                    added_date.setdefault(path_str, curr_date)
        elif (status.startswith("R") or status.startswith("C")) and len(cols) >= 3:
            old_p = cols[1].strip()
            new_p = cols[2].strip()
            if new_p:
                added_commit.setdefault(new_p, curr_sha)
                if curr_date:
                    fallback_date.setdefault(new_p, curr_date)
                if status.startswith("R") and old_p and old_p != new_p:
                    renamed_from.setdefault(new_p, old_p)

    return {
        "in_repo": True,
        "shallow": False,
        "repo_root": repo_root,
        "added_date": added_date,
        "fallback_date": fallback_date,
        "added_commit": added_commit,
        "renamed_from": renamed_from,
    }


def _git_rel_path(index: dict[str, Any], path: Path) -> str:
    repo_root = index.get("repo_root")
    if not index.get("in_repo") or index.get("shallow") or not isinstance(repo_root, Path):
        return ""
    try:
        return path.resolve().relative_to(repo_root).as_posix()
    except (OSError, ValueError):
        return ""


def _lookup_git_added_commit(index: dict[str, Any], path: Path) -> str:
    rel = _git_rel_path(index, path)
    if not rel:
        return ""
    added_commit: dict[str, str] = index.get("added_commit") or {}
    if rel in added_commit:
        return added_commit[rel]
    if path.is_dir():
        prefix = rel.rstrip("/") + "/"
        for key, sha in added_commit.items():
            if key.startswith(prefix) and sha:
                return sha
    return ""


def _lookup_git_added_date(index: dict[str, Any], path: Path) -> str:
    rel = _git_rel_path(index, path)
    if not rel:
        return ""
    added_date: dict[str, str] = index.get("added_date") or {}
    fallback_date: dict[str, str] = index.get("fallback_date") or {}
    renamed_from: dict[str, str] = index.get("renamed_from") or {}

    def _resolve_file(file_rel: str) -> str:
        curr = file_rel
        seen: set[str] = set()
        first_fb = ""
        while curr and curr not in seen:
            seen.add(curr)
            if curr in added_date:
                return added_date[curr]
            if not first_fb and curr in fallback_date:
                first_fb = fallback_date[curr]
            curr = renamed_from.get(curr, "")
        return first_fb

    direct = _resolve_file(rel)
    if direct:
        return direct
    if path.is_dir():
        prefix = rel.rstrip("/") + "/"
        candidates = [
            _resolve_file(k)
            for k in sorted({*added_date.keys(), *fallback_date.keys()})
            if k.startswith(prefix)
        ]
        valid = [c for c in candidates if c]
        if valid:
            return min(valid)
    return ""


def _change_opened_info(
    change: Change,
    *,
    changelog_dates: dict[str, str] | None = None,
    git_index: dict[str, Any] | None = None,
) -> tuple[str, bool, str]:
    value = _date_str(change.data.get("opened"))
    if value:
        return value, False, "explicit"
    proposal = change.path / "proposal.yaml"
    target = proposal if proposal.is_file() else change.path
    if git_index is not None:
        git_date = _lookup_git_added_date(git_index, target)
    else:
        git_date = _git_file_added_date(target)
    if git_date:
        return git_date, True, "git_inferred"
    if changelog_dates:
        cl_date = changelog_dates.get(change.change_id) or changelog_dates.get(change.path.name)
        if cl_date:
            return cl_date, True, "changelog_inferred"
    try:
        return date.fromtimestamp(change.path.stat().st_mtime).isoformat(), True, "mtime_inferred"
    except OSError:
        return "", False, "unknown"


def _change_opened(change: Change) -> str:
    return _change_opened_info(change)[0]


def _change_ref(change: Change, name: str) -> str:
    target = change.path / name
    if not target.is_file():
        return ""
    spec_root = next(
        (parent for parent in [change.path, *change.path.parents] if parent.name == "specs"),
        None,
    )
    if spec_root is None:
        return target.as_posix()
    return _relative_spec_path(spec_root, target)


def _first_md_summary(body: str) -> str:
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            text = stripped.lstrip("#").strip()
            if text:
                return text[:200]
            continue
        return stripped[:200]
    return ""


def _read_decision_meta(change: Change) -> dict[str, Any]:
    path = change.path / "decision.md"
    if not path.is_file():
        return {
            "exists": False,
            "status": "",
            "change_id": "",
            "summary": "",
            "decision_ids": [],
            "affected_spec_ids": [],
            "supersedes": [],
            "superseded_by": "",
            "warnings": [],
        }
    text = path.read_text(encoding="utf-8")
    loaded, body, err = _parse_front_matter_text(text)
    if err or loaded is None:
        return {
            "exists": True,
            "status": "unknown",
            "change_id": "",
            "summary": _first_md_summary(body),
            "decision_ids": [],
            "affected_spec_ids": [],
            "supersedes": [],
            "superseded_by": "",
            "warnings": [err or "decision front matter invalid"],
        }
    status = str(loaded.get("status") or "").strip().lower() or "unknown"
    summary = str(loaded.get("summary") or "").strip() or _first_md_summary(body)
    decision_ids: list[str] = []
    seen_ids: set[str] = set()
    for raw_id in (
        *_as_clean_list(loaded.get("decision_ids")),
        *_as_clean_list(loaded.get("decisions")),
        *([str(loaded.get("id")).strip()] if isinstance(loaded.get("id"), str) and str(loaded.get("id")).strip() else []),
    ):
        if raw_id not in seen_ids:
            seen_ids.add(raw_id)
            decision_ids.append(raw_id)
    return {
        "exists": True,
        "status": status,
        "change_id": str(loaded.get("change_id") or "").strip(),
        "summary": summary,
        "decision_ids": decision_ids,
        "affected_spec_ids": _as_clean_list(loaded.get("affected_spec_ids")),
        "supersedes": _as_clean_list(loaded.get("supersedes")),
        "superseded_by": str(loaded.get("superseded_by") or "").strip(),
        "warnings": [],
    }


def change_ledger(kernel: Kernel, spec_id: str | None = None) -> dict[str, Any]:
    wanted = (spec_id or "").strip()
    changelog_dates = _changelog_dates_by_author(kernel)
    git_index = _git_changes_provenance_index(kernel.spec_root)
    in_repo = bool(git_index.get("in_repo"))
    ancestor_cache: dict[str, bool] = {}
    rows: list[dict[str, Any]] = []
    for change in [*kernel.changes, *kernel.archived]:
        touched = _change_touched_ids(change)
        if wanted and wanted not in touched:
            continue
        summary = " ".join(str(change.data.get("why") or "").split())
        decision_meta = _read_decision_meta(change)
        evidence_meta = _read_evidence_summary(change)
        opened, opened_inferred, opened_source = _change_opened_info(
            change, changelog_dates=changelog_dates, git_index=git_index
        )
        lifecycle = _change_lifecycle(change)
        promoted_at = _date_str(change.data.get("promoted_at")) or str(
            evidence_meta.get("promoted_at") or ""
        ).strip()
        if not promoted_at and lifecycle in {"promoted", "applied"}:
            promoted_at = str(
                changelog_dates.get(change.change_id)
                or changelog_dates.get(change.path.name)
                or ""
            ).strip()
        closed_at = _date_str(change.data.get("closed_at"))
        shipped_at = promoted_at or closed_at
        proposal_file = change.path / "proposal.yaml"
        is_archived = "_archive" in change.path.parts
        promoted_commit = ""
        if is_archived:
            promoted_commit = _lookup_git_added_commit(
                git_index, proposal_file if proposal_file.is_file() else change.path
            )
        if not promoted_commit:
            for cand in (
                str(change.data.get("promoted_commit") or "").strip(),
                str(evidence_meta.get("commit_sha") or "").strip(),
            ):
                if not cand:
                    continue
                if not in_repo:
                    promoted_commit = cand
                    break
                if cand not in ancestor_cache:
                    ancestor_cache[cand] = _git_commit_is_ancestor(change.path, cand)
                if ancestor_cache[cand]:
                    promoted_commit = cand
                    break
        pr_ref = str(change.data.get("pr") or "").strip()
        if not pr_ref and isinstance(change.data.get("recovery"), dict):
            raw_pr = change.data["recovery"].get("source_pull_request")
            if isinstance(raw_pr, int) and not isinstance(raw_pr, bool):
                pr_ref = f"#{raw_pr}"
            elif isinstance(raw_pr, str) and raw_pr.strip():
                s_pr = raw_pr.strip()
                pr_ref = f"#{s_pr}" if s_pr.isdigit() else s_pr
        row_payload: dict[str, Any] = {
            "change_id": change.change_id,
            "kind": change.kind,
            "lifecycle": lifecycle,
            "opened": opened,
            "opened_inferred": opened_inferred,
            "opened_source": opened_source,
            "promoted_at": promoted_at,
            "closed_at": closed_at,
            "shipped_at": shipped_at,
            "promoted_commit": promoted_commit,
            "pr": pr_ref,
            "promise_ids": sorted(set(change.promise_ids)),
            "touched_ids": touched,
            "added_ids": sorted(
                {
                    str(item.get("id") or "").strip()
                    for item in (change.data.get("ADDED") or [])
                    if isinstance(item, dict) and looks_like_spec_id(str(item.get("id") or "").strip())
                }
            ),
            "modified_ids": sorted(
                {
                    str(item.get("id") or "").strip()
                    for item in (change.data.get("MODIFIED") or [])
                    if isinstance(item, dict) and looks_like_spec_id(str(item.get("id") or "").strip())
                }
            ),
            "removed_ids": sorted(
                {
                    str(item.get("id") or "").strip()
                    for item in (change.data.get("REMOVED") or [])
                    if isinstance(item, dict) and looks_like_spec_id(str(item.get("id") or "").strip())
                }
            ),
            "summary": summary,
            "decision_ref": _change_ref(change, "decision.md"),
            "decision_status": decision_meta.get("status") or "",
            "decision_summary": decision_meta.get("summary") or "",
            "decision_ids": list(decision_meta.get("decision_ids") or []),
            "decision_change_id": decision_meta.get("change_id") or "",
            "decision_affected_ids": decision_meta.get("affected_spec_ids") or [],
            "decision_supersedes": decision_meta.get("supersedes") or [],
            "decision_superseded_by": decision_meta.get("superseded_by") or "",
            "decision_warnings": decision_meta.get("warnings") or [],
            "evidence_ref": _change_ref(change, "success.yaml"),
            "evidence_manifest_ref": _change_ref(change, "evidence.json"),
            "evidence_bit": evidence_meta.get("bit") or "",
            "evidence_acceptance": evidence_meta.get("acceptance") or "",
            "evidence_activation": evidence_meta.get("activation") or "",
            "evidence_merged_dark": bool(evidence_meta.get("merged_dark")),
            "evidence_sources": list(evidence_meta.get("sources") or []),
            "proposal_ref": _change_ref(change, "proposal.yaml"),
            "delta_ref": _change_ref(change, "delta.yaml"),
        }
        raw_deferred = change.data.get("deferred")
        if isinstance(raw_deferred, dict):
            def_meta = {
                k: str(raw_deferred.get(k) or "").strip()
                for k in ("reason", "owner", "trigger", "due")
                if str(raw_deferred.get(k) or "").strip()
            }
            if def_meta:
                row_payload["deferred"] = def_meta
        raw_recovery = change.data.get("recovery")
        if isinstance(raw_recovery, dict):
            rec_meta: dict[str, Any] = {}
            for k in ("label", "source_pull_request", "source_commit"):
                val = raw_recovery.get(k)
                if val is not None and str(val).strip():
                    rec_meta[k] = val if isinstance(val, int) else str(val).strip()
            if rec_meta:
                row_payload["recovery"] = rec_meta
        raw_attempted = change.data.get("attempted")
        if isinstance(raw_attempted, (list, dict)) and len(raw_attempted) > 0:
            row_payload["has_attempted"] = True
        rows.append(row_payload)
    rows.sort(
        key=lambda row: (
            str(row.get("opened") or ""),
            str(row.get("change_id") or ""),
        ),
        reverse=True,
    )
    result: dict[str, Any] = {"spec_id": wanted, "rows": rows}
    if wanted and wanted in kernel.by_id:
        result["spec_lifecycle"] = lifecycle_summary(kernel.by_id[wanted])
    return result


def history_for_spec(kernel: Kernel, spec_id: str) -> list[dict[str, Any]]:
    return list(change_ledger(kernel, spec_id).get("rows") or [])


def _component_edges(doc: SpecDoc) -> tuple[list[str], list[str], list[str]]:
    implements = as_str_list(doc.data.get("implements"))
    uses = as_str_list(doc.data.get("uses"))
    internal = as_str_list(dig(doc.data, "implementation", "dependencies", "internal"))
    reverse = as_str_list(dig(doc.data, "implementation", "depended_on_by", "components"))
    contains = as_str_list(dig(doc.data, "relationships", "contains"))
    return implements, uses, internal + reverse + contains


def _collect_foundation_invariants(
    kernel: Kernel,
    foundation_ids: Iterable[str],
    affected_components: set[str],
) -> list[dict[str, Any]]:
    """Collect declared invariants (and matching waivers) along each foundation's extends chain."""
    results: list[dict[str, Any]] = []
    for fid in sorted({str(item).strip() for item in foundation_ids if str(item).strip()}):
        chain_docs: list[SpecDoc] = []
        seen_chain: set[str] = set()
        queue: deque[str] = deque([fid])
        while queue:
            curr_id = queue.popleft()
            if curr_id in seen_chain:
                continue
            seen_chain.add(curr_id)
            doc = kernel.by_id.get(curr_id)
            if doc is None or doc.level != "foundation":
                continue
            chain_docs.append(doc)
            for parent in as_str_list(doc.data.get("extends")):
                if parent not in seen_chain:
                    queue.append(parent)

        waivers_by_inv: dict[str, list[dict[str, str]]] = {}
        for cdoc in chain_docs:
            raw_waivers = cdoc.data.get("waivers")
            if not isinstance(raw_waivers, list):
                continue
            for w in raw_waivers:
                if not isinstance(w, dict):
                    continue
                inv_id = str(w.get("invariant_id") or "").strip()
                if not inv_id:
                    continue
                comp = str(w.get("component") or "").strip()
                if comp and affected_components and comp not in affected_components:
                    continue
                entry: dict[str, str] = {}
                if comp:
                    entry["component"] = comp
                for key in ("reason", "owner", "expires"):
                    val = str(w.get(key) or "").strip()
                    if val:
                        entry[key] = val
                waivers_by_inv.setdefault(inv_id, []).append(entry)

        seen_inv_ids: set[str] = set()
        for cdoc in chain_docs:
            raw_invs = cdoc.data.get("invariants")
            if not isinstance(raw_invs, list):
                continue
            for inv in raw_invs:
                if not isinstance(inv, dict):
                    continue
                inv_id = str(inv.get("id") or "").strip()
                rule = str(inv.get("rule") or "").strip()
                if not inv_id or not rule or inv_id in seen_inv_ids:
                    continue
                seen_inv_ids.add(inv_id)
                results.append(
                    {
                        "foundation": fid,
                        "declared_on": cdoc.spec_id,
                        "id": inv_id,
                        "rule": rule,
                        "enforcement": str(inv.get("enforcement") or "").strip(),
                        "waivers": waivers_by_inv.get(inv_id, []),
                    }
                )
    return results


def _collect_entity_seams(
    kernel: Kernel,
    affected_capabilities: set[str],
) -> list[dict[str, Any]]:
    """Collect cross-capability entity ownership, uses_entities, and delete_cascade seams."""
    if not affected_capabilities:
        return []
    owners: dict[str, dict[str, Any]] = {}
    owned_order: dict[str, list[str]] = {}
    consumers_by_entity: dict[str, set[str]] = {}

    for doc in sorted(kernel.by_id.values(), key=lambda d: d.spec_id):
        if doc.level != "capability":
            continue
        raw_entities = doc.data.get("entities")
        if isinstance(raw_entities, list):
            for ent in raw_entities:
                if not isinstance(ent, dict):
                    continue
                eid = str(ent.get("id") or "").strip()
                if not eid:
                    continue
                disposal = ent.get("disposal") if isinstance(ent.get("disposal"), dict) else {}
                owners[eid] = {
                    "owner": doc.spec_id,
                    "terminal_states": as_str_list(ent.get("terminal_states")),
                    "delete_cascade": as_str_list(disposal.get("delete_cascade")),
                }
                owned_order.setdefault(doc.spec_id, []).append(eid)
        for eid in as_str_list(doc.data.get("uses_entities")):
            consumers_by_entity.setdefault(eid, set()).add(doc.spec_id)

    seams: list[dict[str, Any]] = []
    for cap_id in sorted(affected_capabilities):
        doc = kernel.by_id.get(cap_id)
        if doc is None:
            continue
        for eid in owned_order.get(cap_id, []):
            info = owners[eid]
            consumers = sorted(c for c in consumers_by_entity.get(eid, set()) if c != cap_id)
            cascade = list(info["delete_cascade"])
            if consumers or cascade:
                seams.append(
                    {
                        "entity": eid,
                        "owner": cap_id,
                        "role": "owner",
                        "used_by_capabilities": consumers,
                        "delete_cascade": cascade,
                        "terminal_states": list(info["terminal_states"]),
                    }
                )
        for eid in sorted(set(as_str_list(doc.data.get("uses_entities")))):
            info = owners.get(eid) or {}
            seams.append(
                {
                    "entity": eid,
                    "owner": str(info.get("owner") or ""),
                    "role": "consumer",
                    "consumer": cap_id,
                    "delete_cascade": list(info.get("delete_cascade") or []),
                    "terminal_states": list(info.get("terminal_states") or []),
                }
            )
    return seams


def _collect_runtime_assumptions(
    kernel: Kernel,
    spec_id: str,
    affected_components: set[str],
) -> list[dict[str, Any]]:
    """Collect container_architecture.runtime_assumptions[] relevant to the blasted target."""
    start = kernel.by_id.get(spec_id)
    start_is_container = start is not None and start.level == "container"
    results: list[dict[str, Any]] = []
    for doc in sorted(kernel.by_id.values(), key=lambda d: d.spec_id):
        if doc.level != "container":
            continue
        raw = dig(doc.data, "container_architecture", "runtime_assumptions")
        if not isinstance(raw, list) or not raw:
            continue
        is_start = doc.spec_id == spec_id and start_is_container
        contained = set(as_str_list(dig(doc.data, "relationships", "contains")))
        container_hits = bool(contained & affected_components)
        for item in raw:
            if isinstance(item, str):
                text = item.strip()
                if not text:
                    continue
                if not (is_start or container_hits):
                    continue
                results.append(
                    {
                        "container": doc.spec_id,
                        "name": "",
                        "assumption": text,
                        "fail_mode": "",
                        "affects_components": [],
                    }
                )
            elif isinstance(item, dict):
                assumption = str(item.get("assumption") or "").strip()
                if not assumption:
                    continue
                item_comps = as_str_list(item.get("affects_components"))
                item_hits = bool(set(item_comps) & affected_components)
                if is_start:
                    include = True
                elif container_hits:
                    include = (not item_comps) or item_hits
                else:
                    include = item_hits
                if not include:
                    continue
                results.append(
                    {
                        "container": doc.spec_id,
                        "name": str(item.get("name") or item.get("id") or "").strip(),
                        "assumption": assumption,
                        "fail_mode": str(item.get("fail_mode") or "").strip(),
                        "affects_components": item_comps,
                    }
                )
    return results


def _collect_related_decisions(
    kernel: Kernel,
    spec_ids: set[str] | list[str] | tuple[str, ...],
) -> list[dict[str, Any]]:
    """Collect specs/decisions/ ADRs whose affected_spec_ids intersect spec_ids."""
    target_ids = {s for s in spec_ids if s}
    if not kernel.decisions or not target_ids:
        return []
    out: list[dict[str, Any]] = []
    for d in kernel.decisions:
        if not (set(d.affected_spec_ids) & target_ids):
            continue
        out.append(
            {
                "id": d.decision_id,
                "date": d.date,
                "status": d.status,
                "domain": d.domain,
                "summary": d.summary,
                "affected_spec_ids": list(d.affected_spec_ids),
                "supersedes": list(d.supersedes),
                "superseded_by": list(d.superseded_by),
                "change_id": d.change_id,
                "ref": _relative_spec_path(kernel.spec_root, d.path),
            }
        )
    return out


def blast(
    kernel: Kernel,
    spec_id: str,
    *,
    config_dir: Path | None = None,
    _include_review_prompts: bool = True,
    _include_overlaps: bool = True,
) -> dict[str, Any] | None:
    start = kernel.by_id.get(spec_id)
    if not start:
        return None

    capabilities: set[str] = set()
    components: set[str] = set()
    foundations: set[str] = set()
    seen_components: set[str] = set()

    def walk_component(cid: str) -> None:
        if cid in seen_components:
            return
        seen_components.add(cid)
        components.add(cid)
        doc = kernel.by_id.get(cid)
        if not doc:
            return
        implements, uses, neighbors = _component_edges(doc)
        capabilities.update(implements)
        foundations.update(uses)  # terminal: do not follow used_by
        for other in neighbors:
            if other.startswith("foundation."):
                foundations.add(other)
            elif other.startswith("capability."):
                capabilities.add(other)
            elif other.startswith("component."):
                walk_component(other)

    if start.level == "component":
        walk_component(spec_id)
    elif start.level == "capability":
        capabilities.add(spec_id)
        realized = (
            start.data.get("realized_by")
            if isinstance(start.data.get("realized_by"), dict)
            else {}
        )
        for cid in as_str_list(realized.get("components")):
            walk_component(cid)
        foundations.update(as_str_list(start.data.get("uses")))
    elif start.level == "foundation":
        foundations.add(spec_id)
        used = start.data.get("used_by") if isinstance(start.data.get("used_by"), dict) else {}
        # Blast *of* a foundation: one hop to direct users, then stop.
        for cid in as_str_list(used.get("components")):
            components.add(cid)
            doc = kernel.by_id.get(cid)
            if doc:
                capabilities.update(as_str_list(doc.data.get("implements")))
        for cid in as_str_list(used.get("containers")):
            other = kernel.by_id.get(cid)
            if other:
                capabilities.update(as_str_list(other.data.get("implements")))
    elif start.level == "container":
        capabilities.update(as_str_list(start.data.get("implements")))
        foundations.update(as_str_list(start.data.get("uses")))
        for cid in as_str_list(dig(start.data, "relationships", "contains")):
            if cid.startswith("component."):
                walk_component(cid)
    else:
        capabilities.update(as_str_list(dig(start.data, "system_context", "capabilities")))

    others = set(components)
    if start.level == "component":
        others.discard(spec_id)
    extra_caps = set(capabilities)
    if start.level == "capability":
        extra_caps.discard(spec_id)
    extra_foundations = set(foundations)
    if start.level == "foundation":
        extra_foundations.discard(spec_id)
    empty = not others and not extra_caps and not extra_foundations

    named = {spec_id} | capabilities | components | foundations
    open_hits = [
        change.change_id
        for change in kernel.changes
        if change.open and named & set(change.promise_ids)
    ]

    shown_components = set(components)
    if start.level == "component":
        shown_components.add(spec_id)

    out: dict[str, Any] = {
        "change": spec_id,
        "affects": {
            "capabilities": sorted(capabilities),
            "components": sorted(shown_components),
            "foundations": sorted(foundations),
        },
        "foundation_invariants": _collect_foundation_invariants(
            kernel, foundations, shown_components
        ),
        "entity_seams": _collect_entity_seams(kernel, capabilities),
        "runtime_assumptions": _collect_runtime_assumptions(
            kernel, spec_id, shown_components
        ),
        "decisions": _collect_related_decisions(kernel, named),
        "open_changes": sorted(set(open_hits)),
        "empty": empty,
        "decision_required": False,
    }
    if _include_overlaps and open_hits:
        effective_config = (config_dir or kernel.spec_root.parent).resolve()
        agg_overlaps: list[dict[str, Any]] = []
        seen_overlap: set[tuple[str, str, str, str]] = set()
        for hit_slug in sorted(set(open_hits)):
            hit_ch = resolve_open_change(kernel, hit_slug)
            if hit_ch is None:
                continue
            for ov in detect_blast_overlaps(
                kernel, hit_ch, config_dir=effective_config
            ):
                key = (
                    str(ov.get("change_id") or ""),
                    str(ov.get("source") or ""),
                    str(ov.get("worktree") or ""),
                    str(ov.get("overlap_kind") or ""),
                )
                if key not in seen_overlap:
                    seen_overlap.add(key)
                    agg_overlaps.append(
                        {
                            "for_change": hit_slug,
                            **ov,
                        }
                    )
        if agg_overlaps:
            out["blast_overlaps"] = agg_overlaps
    if _include_review_prompts and open_hits:
        prompts = _review_prompts_for_slugs(
            kernel,
            sorted(set(open_hits)),
            config_dir=config_dir,
        )
        if prompts:
            out["review_prompts"] = prompts
    return out


def change_covers(kernel: Kernel, change: Change, spec_id: str) -> bool:
    if spec_id in change.promise_ids:
        return True
    doc = kernel.by_id.get(spec_id)
    if not doc:
        return False
    implements = as_str_list(doc.data.get("implements"))
    if any(cap in change.promise_ids for cap in implements):
        return True
    realized = doc.data.get("realized_by") if isinstance(doc.data.get("realized_by"), dict) else {}
    for cid in as_str_list(realized.get("components")) + as_str_list(realized.get("containers")):
        if cid in change.promise_ids:
            return True
    return False


def id_covered(
    kernel: Kernel,
    spec_id: str,
    only: Change | None = None,
    extra: list[Change] | None = None,
) -> bool:
    if only is not None:
        return change_covers(kernel, only, spec_id)
    if any(change_covers(kernel, change, spec_id) for change in kernel.changes if change.open):
        return True
    for change in extra or []:
        if change_covers(kernel, change, spec_id):
            return True
    return False


def resolve_open_change(kernel: Kernel, slug: str) -> Change | None:
    state, change = resolve_change(kernel, slug)
    if state == CHANGE_OPEN:
        return change
    return None


def _read_success_doc(change: Change) -> tuple[dict[str, Any], str]:
    path = change.path / "success.yaml"
    if not path.is_file():
        return {}, ""
    try:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        return {}, f"success.yaml: {exc}"
    if loaded is None:
        return {}, ""
    if not isinstance(loaded, dict):
        return {}, "success.yaml: document must be a mapping"
    return loaded, ""


def _as_clean_list(value: Any) -> list[str]:
    out: list[str] = []
    if isinstance(value, str):
        text = value.strip()
        if text:
            out.append(text)
        return out
    if not isinstance(value, list):
        return out
    for item in value:
        if not isinstance(item, str):
            continue
        text = item.strip()
        if text:
            out.append(text)
    return out


def success_criteria(change: Change) -> list[dict[str, Any]]:
    loaded, _error = _read_success_doc(change)
    criteria = loaded.get("criteria") or []
    if not isinstance(criteria, list):
        return []
    out: list[dict[str, Any]] = []
    for row in criteria:
        if not isinstance(row, dict):
            continue
        criterion_id = str(row.get("id") or "").strip()
        outcome = str(row.get("outcome") or "").strip()
        if not criterion_id:
            continue
        checks = _as_clean_list(row.get("checks"))
        raw_tt = row.get("test_type")
        raw_em = row.get("execution_mode")
        item: dict[str, Any] = {
            "id": criterion_id,
            "promise": str(row.get("promise") or "").strip(),
            "outcome": outcome,
            "checks": checks,
            "methods": _as_clean_list(row.get("methods")),
            "expected": str(row.get("expected") or "").strip(),
            "exemption": str(row.get("exemption") or "").strip(),
            "test_type": raw_tt.strip() if isinstance(raw_tt, str) else "",
            "execution_mode": raw_em.strip() if isinstance(raw_em, str) else "",
        }
        out.append(item)
    return out


def _sensor_claim(row: dict[str, Any]) -> tuple[str, str, str]:
    """Return (display_claim, raw_must_not, polarity) for a success.yaml sensor row."""
    must = str(row.get("must") or "").strip()
    must_not = str(row.get("must_not") or "").strip()
    if must:
        return must, must_not, "positive"
    if must_not:
        return f"MUST NOT: {must_not}", must_not, "negative"
    return "", "", "positive"


def success_sensors(change: Change) -> list[dict[str, Any]]:
    loaded, _error = _read_success_doc(change)
    sensors = loaded.get("sensors") or []
    if not isinstance(sensors, list):
        return []
    out: list[dict[str, Any]] = []
    for row in sensors:
        if not isinstance(row, dict):
            continue
        claim, must_not, polarity = _sensor_claim(row)
        if not claim:
            continue
        method = str(row.get("method") or "").strip()
        raw_tt = row.get("test_type")
        raw_em = row.get("execution_mode")
        test_type = raw_tt.strip() if isinstance(raw_tt, str) else ""
        execution_mode = raw_em.strip() if isinstance(raw_em, str) else ""
        ev_label = evidence_label(row)
        bound = ev_label != "none"
        is_manual = (
            method.lower().startswith("manual")
            or test_type.lower() == "manual"
            or execution_mode.lower() == "manual"
        )
        item: dict[str, Any] = {
            "must": claim,
            "polarity": polarity,
            "promise": str(row.get("promise") or "").strip(),
            "evidence": ev_label,
            "criteria": _as_clean_list(row.get("criteria")),
            "method": method,
            "expected": str(row.get("expected") or "").strip(),
            "actual": str(row.get("actual") or "").strip(),
            "evidence_ref": str(row.get("evidence_ref") or "").strip(),
            "revision": str(row.get("revision") or "").strip(),
            "performed_by": str(row.get("performed_by") or "").strip(),
            "limitations": _as_clean_list(row.get("limitations")),
            "test_type": test_type,
            "execution_mode": execution_mode,
            "bound": bound,
            "sensor_type": "manual" if is_manual else "automated",
        }
        if must_not:
            item["must_not"] = must_not
        sensor_id = str(row.get("id") or "").strip()
        if sensor_id:
            item["id"] = sensor_id
        environment = row.get("environment")
        if isinstance(environment, dict):
            item["environment"] = environment
        manual = row.get("manual")
        if isinstance(manual, dict):
            item["manual"] = manual
        evaluation = row.get("evaluation")
        if isinstance(evaluation, dict):
            item["evaluation"] = evaluation
        out.append(item)
    return out


def evidence_label(row: dict[str, Any]) -> str:
    """The bound command, or none. Does not run it."""
    parts: list[str] = []
    run = row.get("run")
    if isinstance(run, dict):
        for key in ("unittest", "test"):
            text = str(run.get(key) or "").strip()
            if text:
                parts.append(text)
        argv = run.get("argv")
        if isinstance(argv, list) and argv and all(isinstance(part, str) for part in argv):
            parts.append(" ".join(argv))
    test = row.get("test")
    if isinstance(test, str) and test.strip():
        parts.append(test.strip())
    return " | ".join(parts) if parts else "none"


def status_for_result(result: str) -> str:
    if result == "pass":
        return "VERIFIED"
    if result in {"fail", "error"}:
        return "FAILED"
    return "UNVERIFIED"


def success_must_lines(change: Change) -> list[str]:
    return [row["must"] for row in success_sensors(change)]


def covering_changes(
    kernel: Kernel,
    changed_ids: list[str],
    scoped: Change | None,
    extra: list[Change] | None = None,
) -> list[Change]:
    if scoped is not None:
        return [scoped]
    found: list[Change] = []
    seen: set[str] = set()
    pool = [change for change in kernel.changes if change.open] + list(extra or [])
    for cid in changed_ids:
        for change in pool:
            if change.path.name in seen:
                continue
            if change_covers(kernel, change, cid):
                seen.add(change.path.name)
                found.append(change)
    return found


def _spec_ids_from_change(change: Change) -> set[str]:
    found = {item for item in change.promise_ids if looks_like_spec_id(item)}
    for key in ("ADDED", "MODIFIED", "REMOVED"):
        rows = change.data.get(key) or []
        if not isinstance(rows, list):
            continue
        for item in rows:
            raw = ""
            if isinstance(item, dict):
                raw = str(item.get("id") or "").strip()
            elif isinstance(item, str):
                raw = item.strip()
            if looks_like_spec_id(raw):
                found.add(raw)
    return found


def _unreached_named_ids(kernel: Kernel, spec_id: str) -> list[str]:
    """Other ids named beside a Phase 1 id that the live blast does not reach."""
    named: set[str] = set()
    for change in open_changes_for(kernel, spec_id):
        named |= _spec_ids_from_change(change)
    named.discard(spec_id)
    if not named:
        return []
    result = blast(kernel, spec_id)
    reached: set[str] = set()
    if result:
        for values in (result.get("affects") or {}).values():
            reached.update(values)
    return sorted(item for item in named if item not in reached)


def _unbound_sensors(change: Change) -> list[dict[str, str]]:
    """Declared sensors with no run.unittest, run.argv, or test:. Does not execute them."""
    out: list[dict[str, str]] = []
    for row in success_sensors(change):
        if str(row.get("evidence") or "none") != "none":
            continue
        method = str(row.get("method") or "").strip().lower()
        if method.startswith("manual"):
            # Manual procedures are intentionally unbound to run argv/unittest.
            continue
        out.append(row)
    return out


def _evidence_contract_mode(change: Change) -> tuple[str, str]:
    """required | exempt | legacy, plus optional reason."""
    raw = change.data.get("evidence_contract")
    if isinstance(raw, str):
        mode = raw.strip().lower()
        if mode in {"required", "exempt"}:
            return mode, ""
    if isinstance(raw, bool):
        return ("required", "") if raw else ("legacy", "")
    if isinstance(raw, dict):
        mode = str(raw.get("mode") or "").strip().lower()
        reason = str(raw.get("reason") or "").strip()
        if mode in {"required", "exempt"}:
            return mode, reason
    fallback = str(change.data.get("evidence_exemption") or "").strip()
    if fallback:
        return "exempt", fallback
    return "legacy", ""


def _is_manual_method(method: str) -> bool:
    return method.strip().lower().startswith("manual")


def _is_ai_method(method: str) -> bool:
    text = method.strip().lower()
    return text in {"ai_evaluation", "llm_eval", "agent_eval", "evaluation"}


def _pending_manual_checks(change: Change) -> list[dict[str, str]]:
    pending: list[dict[str, str]] = []
    for row in success_sensors(change):
        method = str(row.get("method") or "").strip()
        if not _is_manual_method(method):
            continue
        manual = row.get("manual")
        state = ""
        if isinstance(manual, dict):
            state = str(manual.get("state") or "").strip().lower()
        if state in {"passed", "failed"}:
            continue
        pending.append(
            {
                "id": str(row.get("id") or "").strip(),
                "must": str(row.get("must") or "").strip(),
                "method": method or "manual",
                "state": state or "pending",
            }
        )
    return pending


def _as_number(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return float(text)
        except ValueError:
            return None
    return None


def _evidence_contract_findings(change: Change) -> list[str]:
    mode, _reason = _evidence_contract_mode(change)
    if mode == "exempt" and not _reason:
        return ["missing exemption reason: proposal evidence_contract is exempt but no reason was provided"]
    if mode != "required":
        return []
    criteria = success_criteria(change)
    sensors = success_sensors(change)
    findings: list[str] = []
    if not criteria:
        return ["missing criteria: success.yaml criteria is required for this change"]

    criteria_by_id: dict[str, dict[str, Any]] = {}
    for row in criteria:
        criterion_id = str(row.get("id") or "").strip()
        if criterion_id in criteria_by_id:
            findings.append(f"duplicate criterion id: {criterion_id}")
            continue
        criteria_by_id[criterion_id] = row
        if not str(row.get("outcome") or "").strip():
            findings.append(f"criterion {criterion_id} is missing outcome")

    sensors_by_id: dict[str, dict[str, Any]] = {}
    criterion_to_sensors: dict[str, set[str]] = {}
    for sensor in sensors:
        sensor_id = str(sensor.get("id") or "").strip()
        if sensor_id:
            sensors_by_id[sensor_id] = sensor
        method = str(sensor.get("method") or "").strip()
        if not method:
            findings.append(f"sensor {sensor_id or '(unnamed)'} is missing method")
        if not str(sensor.get("expected") or "").strip():
            findings.append(f"sensor {sensor_id or '(unnamed)'} is missing expected")
        if not _as_clean_list(sensor.get("criteria")):
            findings.append(f"sensor {sensor_id or '(unnamed)'} has no linked criteria")
        if _is_manual_method(method):
            manual = sensor.get("manual")
            if not isinstance(manual, dict):
                findings.append(f"sensor {sensor_id or '(unnamed)'} manual method is missing manual details")
            else:
                for field in ("preconditions", "steps", "expected", "observed"):
                    value = manual.get(field)
                    if isinstance(value, list):
                        ok = any(str(item).strip() for item in value)
                    else:
                        ok = bool(str(value or "").strip())
                    if not ok:
                        findings.append(
                            f"sensor {sensor_id or '(unnamed)'} manual field missing: {field}"
                        )
                performed = str(manual.get("performed_by") or sensor.get("performed_by") or "").strip()
                if not performed:
                    findings.append(
                        f"sensor {sensor_id or '(unnamed)'} manual field missing: performed_by"
                    )
        if _is_ai_method(method) or isinstance(sensor.get("evaluation"), dict):
            evaluation = sensor.get("evaluation")
            if not isinstance(evaluation, dict):
                findings.append(f"sensor {sensor_id or '(unnamed)'} is missing evaluation details")
            else:
                has_cases = bool(_as_clean_list(evaluation.get("cases"))) or bool(
                    str(evaluation.get("dataset") or "").strip()
                )
                if not has_cases:
                    findings.append(
                        f"sensor {sensor_id or '(unnamed)'} evaluation missing cases or dataset"
                    )
                has_scoring = bool(str(evaluation.get("scoring") or "").strip()) or bool(
                    str(evaluation.get("rubric") or "").strip()
                )
                if not has_scoring:
                    findings.append(
                        f"sensor {sensor_id or '(unnamed)'} evaluation missing scoring or rubric"
                    )
                if _as_number(evaluation.get("threshold")) is None:
                    findings.append(
                        f"sensor {sensor_id or '(unnamed)'} evaluation missing numeric threshold"
                    )
        for criterion_id in _as_clean_list(sensor.get("criteria")):
            criterion_to_sensors.setdefault(criterion_id, set()).add(sensor_id or "(unnamed)")
            if criterion_id not in criteria_by_id:
                findings.append(f"sensor {sensor_id or '(unnamed)'} links unknown criterion {criterion_id}")

    for criterion_id, row in criteria_by_id.items():
        linked = set(_as_clean_list(row.get("checks")))
        linked |= criterion_to_sensors.get(criterion_id, set())
        linked.discard("(unnamed)")
        if not linked:
            findings.append(f"criterion {criterion_id} has no linked checks")
            continue
        for sensor_id in sorted(linked):
            if sensor_id and sensor_id not in sensors_by_id:
                findings.append(f"criterion {criterion_id} links unknown check {sensor_id}")

    if not sensors:
        findings.append("missing checks: success.yaml sensors is empty")

    decision = _read_decision_meta(change)
    if decision.get("exists"):
        if decision.get("warnings"):
            findings.extend([str(item) for item in decision.get("warnings") if item])
        if not str(decision.get("change_id") or "").strip():
            findings.append("decision metadata missing change_id")
        if str(decision.get("change_id") or "").strip() not in {"", change.change_id}:
            findings.append(
                f"decision metadata change_id mismatch: {decision.get('change_id')} (expected {change.change_id})"
            )
        affected = set(_as_clean_list(decision.get("affected_spec_ids")))
        touched = set(_change_touched_ids(change))
        if not affected:
            findings.append("decision metadata missing affected_spec_ids")
        elif touched and not (affected & touched):
            findings.append("decision metadata affected_spec_ids does not match touched ids")

    for sensor in sensors:
        sensor_id = str(sensor.get("id") or "").strip() or "(unnamed)"
        evaluation = sensor.get("evaluation")
        if not isinstance(evaluation, dict):
            continue
        threshold = _as_number(evaluation.get("threshold"))
        observed = _as_number(evaluation.get("observed_score"))
        if threshold is not None and observed is not None and observed < threshold:
            findings.append(
                f"sensor {sensor_id} evaluation below threshold ({observed:g} < {threshold:g})"
            )
    return sorted(set(findings))


def is_phase1_shaped(doc: SpecDoc) -> bool:
    """No join edges: no realized_by, used_by, uses, or component implements (Q116)."""
    realized = doc.data.get("realized_by") if isinstance(doc.data.get("realized_by"), dict) else {}
    if as_str_list(realized.get("components")) or as_str_list(realized.get("containers")):
        return False
    used_by = doc.data.get("used_by") if isinstance(doc.data.get("used_by"), dict) else {}
    if as_str_list(used_by.get("components")) or as_str_list(used_by.get("containers")):
        return False
    if as_str_list(doc.data.get("uses")):
        return False
    if as_str_list(doc.data.get("implements")):
        return False
    return True


def map_changed_files(kernel: Kernel, files: list[str]) -> list[str]:
    ids: list[str] = []
    spec_root_name = kernel.spec_root.name
    for raw in files:
        path = Path(raw)
        if path.suffix not in {".yaml", ".yml"}:
            continue
        if "changes" in path.parts:
            continue
        if spec_root_name not in path.parts and not str(path).startswith("specs/"):
            # still allow bare filenames from the spec root
            if path.stem in kernel.by_id:
                ids.append(path.stem)
            continue
        stem = path.stem
        if stem in kernel.by_id:
            ids.append(stem)
    return sorted(set(ids))


_NON_APP_DIR_PREFIXES = (
    "specs/",
    "specplane/",
    "tools/specplane/",
    "docs/",
    "design-docs/",
    "legacy/",
    ".github/",
    ".cursor/",
    ".agents/",
)
_NON_APP_BASENAMES = frozenset({"specplane.config.json"})
_NON_APP_SUFFIXES = (".md", ".png", ".gif", ".svg", ".jpg", ".jpeg", ".webp", ".ico")

EMPTY_SPECS_HINT = (
    'No specs yet — ask your agent: "Map what\'s already in this repo" '
    'or "Add a capability for <feature>".'
)

RECONCILE_NOTE = (
    "SpecPlane compared declared paths to the tree. "
    "It did not parse source or pick spec vs code."
)


def suggest_spec_ids(
    kernel: Kernel,
    target: str,
    *,
    include_open_changes: bool = False,
    limit: int = 3,
) -> list[str]:
    candidates = set(kernel.by_id)
    if include_open_changes:
        candidates.update(c.change_id for c in kernel.changes if c.open)
    pool = sorted(candidates)
    if not pool:
        return []

    norm = target.strip().lower()
    stem = norm.split(".", 1)[1] if "." in norm else norm
    ranked: list[str] = []
    seen: set[str] = set()

    def _add(item: str) -> None:
        if item not in seen:
            seen.add(item)
            ranked.append(item)

    if len(norm) >= 2 or len(stem) >= 2:
        for cand in pool:
            c_low = cand.lower()
            c_stem = c_low.split(".", 1)[1] if "." in c_low else c_low
            if (len(norm) >= 2 and norm in c_low) or (len(stem) >= 2 and stem in c_stem):
                _add(cand)

    for cand in difflib.get_close_matches(norm, pool, n=limit, cutoff=0.45):
        _add(cand)

    if len(stem) >= 2:
        by_stem: dict[str, list[str]] = {}
        for cand in pool:
            c_stem = cand.lower().split(".", 1)[1] if "." in cand else cand.lower()
            by_stem.setdefault(c_stem, []).append(cand)
        for matched_stem in difflib.get_close_matches(
            stem, list(by_stem), n=limit, cutoff=0.45
        ):
            for cand in by_stem[matched_stem]:
                _add(cand)

    if not ranked and "." in norm:
        prefix = norm.split(".", 1)[0] + "."
        for cand in pool:
            if cand.lower().startswith(prefix):
                _add(cand)

    return ranked[:limit]


def format_not_found_id(
    kernel: Kernel,
    target: str,
    *,
    include_open_changes: bool = False,
    limit: int = 3,
) -> str:
    has_specs = bool(kernel.by_id) or (
        include_open_changes and any(c.open for c in kernel.changes)
    )
    if not has_specs:
        return (
            f"not found: {target} "
            '(no specs yet — ask your agent: "Map what\'s already in this repo" '
            'or "Add a capability for <feature>")'
        )
    matches = suggest_spec_ids(
        kernel,
        target,
        include_open_changes=include_open_changes,
        limit=limit,
    )
    if matches:
        return f"not found: {target} (closest: {', '.join(matches)})"
    return f"not found: {target}"


def _norm_rel(path: str) -> str:
    text = str(path).strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text


def _escapes_repo(path: str) -> bool:
    if not path or path.startswith("/") or path.startswith("~"):
        return True
    return any(part == ".." for part in path.split("/"))


def _is_app_file(path: str) -> bool:
    rel = _norm_rel(path)
    if not rel or rel.endswith("/"):
        return False
    if rel in _NON_APP_BASENAMES:
        return False
    first = rel.split("/", 1)[0]
    if first.startswith("."):
        return False
    if any(rel.startswith(prefix) for prefix in _NON_APP_DIR_PREFIXES):
        return False
    return not rel.endswith(_NON_APP_SUFFIXES)


def _declared_matches(declared: str, changed: str) -> bool:
    dec = _norm_rel(declared)
    ch = _norm_rel(changed)
    if not dec or not ch or _escapes_repo(dec) or _escapes_repo(ch):
        return False
    if dec.endswith("/"):
        return ch.startswith(dec)
    return ch == dec


def _declared_present(repo: Path, declared: str) -> bool:
    dec = _norm_rel(declared)
    if not dec or _escapes_repo(dec):
        return False
    rel = dec[:-1] if dec.endswith("/") else dec
    target = repo.joinpath(*[part for part in rel.split("/") if part])
    try:
        target.resolve().relative_to(repo.resolve())
    except ValueError:
        return False
    if dec.endswith("/"):
        return target.is_dir()
    return target.is_file()


def component_realization_paths(kernel: Kernel) -> list[tuple[str, str]]:
    """(component id, declared path) from implementation.realization.paths.

    Components only. Replaced specs are skipped. Paths are not rewritten.
    """
    rows: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for doc in kernel.docs:
        if doc.level != "component" or bit_of(doc) == "replaced":
            continue
        raw = dig(doc.data, "implementation", "realization", "paths")
        for path in as_str_list(raw):
            key = (doc.spec_id, path)
            if key in seen:
                continue
            seen.add(key)
            rows.append(key)
    return rows


def component_realization_shared_paths(kernel: Kernel) -> list[tuple[str, str]]:
    """(component id, declared shared path) from implementation.realization.shared_paths.

    Components only. Replaced specs are skipped.
    """
    rows: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for doc in kernel.docs:
        if doc.level != "component" or bit_of(doc) == "replaced":
            continue
        raw = dig(doc.data, "implementation", "realization", "shared_paths")
        for path in as_str_list(raw):
            key = (doc.spec_id, path)
            if key in seen:
                continue
            seen.add(key)
            rows.append(key)
    return rows


def reconcile(
    kernel: Kernel,
    changed_files: list[str],
    *,
    repo: Path,
) -> dict[str, Any]:
    """Compare declared paths (and shared_paths) to the tree and to changed paths.

    Does not read file bodies and does not write.
    """
    repo = repo.resolve()
    declared = component_realization_paths(kernel)
    declared_shared = component_realization_shared_paths(kernel)
    changed = []
    seen_changed: set[str] = set()
    for raw in changed_files:
        rel = _norm_rel(raw)
        if not rel or rel in seen_changed:
            continue
        seen_changed.add(rel)
        changed.append(rel)

    missing: list[dict[str, str]] = []
    seen_missing: set[tuple[str, str]] = set()
    for spec_id, path in [*declared, *declared_shared]:
        norm_path = _norm_rel(path) or path
        if (spec_id, norm_path) in seen_missing:
            continue
        if not _declared_present(repo, path):
            seen_missing.add((spec_id, norm_path))
            missing.append({"id": spec_id, "path": norm_path})
    missing.sort(key=lambda row: (row["id"], row["path"]))

    mapped: list[dict[str, Any]] = []
    mapped_pairs: set[tuple[str, str]] = set()
    mapped_paths: set[str] = set()
    for rel in changed:
        for spec_id, path in declared:
            if _declared_matches(path, rel):
                if (rel, spec_id) not in mapped_pairs:
                    mapped_pairs.add((rel, spec_id))
                    mapped.append({"path": rel, "id": spec_id})
                mapped_paths.add(rel)
        for spec_id, path in declared_shared:
            if _declared_matches(path, rel):
                if (rel, spec_id) not in mapped_pairs:
                    mapped_pairs.add((rel, spec_id))
                    mapped.append({"path": rel, "id": spec_id, "shared": True})
                mapped_paths.add(rel)
    mapped.sort(key=lambda row: (row["path"], row["id"]))

    unmapped = sorted(
        rel for rel in changed if rel not in mapped_paths and _is_app_file(rel)
    )
    total_components = sum(
        1 for doc in kernel.docs if doc.level == "component" and bit_of(doc) != "replaced"
    )
    mapped_components = len(
        {spec_id for spec_id, _ in [*declared, *declared_shared]}
    )
    mapping_warning = ""
    if total_components > 0 and mapped_components == 0:
        mapping_warning = (
            f"0/{total_components} components declare implementation.realization.paths; "
            "reconcile cannot imply code-to-spec completeness from an empty mapping set."
        )
    return {
        "mapped_components": mapped_components,
        "total_components": total_components,
        "mapping_warning": mapping_warning,
        "missing": missing,
        "unmapped_changed": unmapped,
        "mapped_changed": mapped,
        "ok": not missing and not unmapped,
    }


def _git_lines(repo: Path, args: list[str]) -> list[str]:
    try:
        out = subprocess.check_output(
            ["git", *args], cwd=repo, text=True, stderr=subprocess.DEVNULL
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        return []
    return [line.strip() for line in out.splitlines() if line.strip()]


def git_changed_files(repo: Path) -> list[str]:
    """Staged + unstaged + untracked (Q115). Paths are relative to repo, not the git toplevel."""
    names = set(_git_lines(repo, ["diff", "--name-only", "--relative", "--cached"]))
    names.update(_git_lines(repo, ["diff", "--name-only", "--relative", "HEAD"]))
    if not names:
        names.update(_git_lines(repo, ["diff", "--name-only", "--relative"]))
    names.update(_git_lines(repo, ["ls-files", "--others", "--exclude-standard"]))
    return sorted(names)


def paths_for_config_dir(repo: Path, config_dir: Path, files: list[str]) -> list[str]:
    """Drop the config-dir prefix when repo is the git toplevel and config lives below it."""
    try:
        prefix = config_dir.resolve().relative_to(repo.resolve()).as_posix()
    except ValueError:
        return files
    if not prefix or prefix == ".":
        return files
    prefix = prefix.rstrip("/") + "/"
    adjusted: list[str] = []
    for name in files:
        norm = name.replace("\\", "/")
        if norm.startswith(prefix):
            adjusted.append(norm[len(prefix) :])
        else:
            adjusted.append(norm)
    return adjusted


def default_changed_ids(
    kernel: Kernel, files: list[str], repo: Path
) -> tuple[list[str], list[str]]:
    """Spec-YAML ids plus component ids for declared path hits.

    The second list is unmapped changed app files (advisory).
    """
    report = reconcile(kernel, files, repo=repo)
    ids = set(map_changed_files(kernel, files))
    for row in report["mapped_changed"]:
        ids.add(row["id"])
    return sorted(ids), list(report["unmapped_changed"])


def format_reconcile(payload: dict[str, Any]) -> str:
    mapped_count = int(payload.get("mapped_components") or 0)
    total_count = int(payload.get("total_components") or 0)
    lines = ["reconcile", f"mapped_components: {mapped_count}/{total_count}"]
    warning = str(payload.get("mapping_warning") or "").strip()
    if warning:
        lines.append(f"warning: {warning}")
    lines.append("missing:")
    missing = payload.get("missing") or []
    if not missing:
        lines.append("  (none)")
    for row in missing:
        lines.append(f"  - id: {row.get('id')}")
        lines.append(f"    path: {row.get('path')}")
    lines.append("unmapped_changed:")
    unmapped = payload.get("unmapped_changed") or []
    if not unmapped:
        lines.append("  (none)")
    for item in unmapped:
        lines.append(f"  - {item}")
    lines.append("mapped_changed:")
    mapped = payload.get("mapped_changed") or []
    if not mapped:
        lines.append("  (none)")
    for row in mapped:
        lines.append(f"  - path: {row.get('path')}")
        lines.append(f"    id: {row.get('id')}")
    lines.append(f"ok: {'true' if payload.get('ok') else 'false'}")
    lines.append(f"note: {RECONCILE_NOTE}")
    return "\n".join(lines) + "\n"


def _is_spec_id(text: str) -> bool:
    return text.startswith(("capability.", "component.", "container.", "foundation.", "system.")) and " " not in text


def change_known_ids(change: Change) -> set[str]:
    """Ids this open change names, including ones not on disk yet."""
    ids = {item for item in change.promise_ids if item}
    path = change.path / "delta.yaml"
    if not path.is_file():
        return ids
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        return ids
    added = loaded.get("ADDED") or []
    if not isinstance(added, list):
        return ids
    for item in added:
        if isinstance(item, str) and _is_spec_id(item.strip()):
            ids.add(item.strip())
        elif isinstance(item, dict):
            raw = str(item.get("id") or "").strip()
            if _is_spec_id(raw):
                ids.add(raw)
    return ids


def check_sync(
    kernel: Kernel,
    changed_ids: list[str],
    change_slug: str | None = None,
    changed_files: list[str] | None = None,
    *,
    repo: Path | None = None,
) -> dict[str, Any]:
    changed_ids = sorted({cid for cid in changed_ids if cid})
    scoped: Change | None = None
    unknown_change = ""
    extra: list[Change] = []
    if change_slug:
        state, scoped = resolve_change(kernel, change_slug)
        if state in {CHANGE_MISSING, CHANGE_MIXED} or scoped is None:
            unknown_change = change_slug
            scoped = None
    elif changed_files:
        names = set(packet_slugs_in_files(changed_files))
        extra = [change for change in kernel.archived if change.path.name in names]

    phase1_advisory: list[str] = []
    linked: list[str] = []
    unreached: list[str] = []
    known = change_known_ids(scoped) if scoped is not None else set()
    unknown = [
        cid
        for cid in changed_ids
        if cid not in kernel.by_id and cid not in known
    ]
    changed_id_set = set(changed_ids)
    for cid in changed_ids:
        doc = kernel.by_id.get(cid)
        if not doc:
            continue
        if is_phase1_shaped(doc):
            missing = [
                m
                for m in _unreached_named_ids(kernel, cid)
                if not (
                    m in changed_id_set
                    and m in kernel.by_id
                    and not is_phase1_shaped(kernel.by_id[m])
                )
            ]
            if missing:
                unreached.extend(missing)
            else:
                phase1_advisory.append(cid)
        else:
            linked.append(cid)

    uncovered: list[str] = []
    empty_blasts: list[str] = []
    if not unknown_change:
        shared_satisfied_exempt: set[str] = set()
        if changed_files:
            report = reconcile(kernel, changed_files, repo=(repo or kernel.spec_root.parent))
            required_ids = set(map_changed_files(kernel, changed_files))
            groups_by_file: dict[str, set[str]] = {}
            for row in report.get("mapped_changed") or []:
                cid = str(row.get("id") or "").strip()
                fpath = str(row.get("path") or "").strip()
                if not cid:
                    continue
                if row.get("shared"):
                    groups_by_file.setdefault(fpath, set()).add(cid)
                else:
                    required_ids.add(cid)
            for grp in groups_by_file.values():
                if any(id_covered(kernel, sid, only=scoped, extra=extra) for sid in grp):
                    for sid in grp:
                        if sid not in required_ids and not id_covered(
                            kernel, sid, only=scoped, extra=extra
                        ):
                            shared_satisfied_exempt.add(sid)

        uncovered = [
            cid
            for cid in linked
            if cid not in shared_satisfied_exempt
            and not id_covered(kernel, cid, only=scoped, extra=extra)
        ]
        if scoped is not None:
            for cid in changed_ids:
                if cid in kernel.by_id or cid not in known:
                    continue
                if cid not in scoped.promise_ids and cid not in uncovered:
                    uncovered.append(cid)
        for cid in linked:
            if cid in shared_satisfied_exempt:
                continue
            result = blast(kernel, cid)
            if result and result["empty"]:
                empty_blasts.append(cid)

    fail_uncovered = bool(uncovered)
    fail_empty = bool(empty_blasts)
    fail_unreached = bool(unreached)
    unbound = _unbound_sensors(scoped) if scoped is not None else []
    pending_manual = _pending_manual_checks(scoped) if scoped is not None else []
    contract_mode, contract_reason = _evidence_contract_mode(scoped) if scoped is not None else ("none", "")
    empty_project = bool(
        not kernel.docs
        and not kernel.changes
        and not changed_ids
        and not change_slug
        and not unknown_change
    )
    contract_findings = _evidence_contract_findings(scoped) if scoped is not None else []
    fail_contract = bool(contract_findings)
    decision = fail_uncovered or fail_empty or fail_contract
    ok = (
        not fail_uncovered
        and not fail_empty
        and not fail_unreached
        and not unbound
        and not fail_contract
        and not unknown
        and not unknown_change
    )

    contributors = covering_changes(kernel, changed_ids, scoped, extra) if not unknown_change else []
    sensor_rows: list[dict[str, Any]] = []
    criteria_rows: list[dict[str, Any]] = []
    missing_slugs: list[str] = []
    for change in contributors:
        musts = success_must_lines(change)
        if not musts:
            missing_slugs.append(change.path.name)
        for row in success_criteria(change):
            criteria_rows.append(
                {
                    "change": change.path.name,
                    "id": row.get("id") or "",
                    "promise": row.get("promise") or "",
                    "outcome": row.get("outcome") or "",
                    "checks": list(row.get("checks") or []),
                    "exemption": row.get("exemption") or "",
                }
            )
        for row in success_sensors(change):
            sensor_rows.append(
                {
                    "change": change.path.name,
                    "must": row["must"],
                    "id": row.get("id") or "",
                    "evidence": row.get("evidence") or "none",
                    "status": "UNVERIFIED",
                    "criteria": list(row.get("criteria") or []),
                    "method": row.get("method") or "",
                    "expected": row.get("expected") or "",
                }
            )
    if unknown_change or not contributors or missing_slugs:
        sensors = "missing"
    else:
        sensors = "declared"

    repo_root = (repo or kernel.spec_root.parent).resolve()
    stale_evidence: list[dict[str, Any]] = []
    seen_stale_changes: set[str] = set()
    stale_candidates = list(contributors)
    if scoped is not None and all(c.path != scoped.path for c in stale_candidates):
        stale_candidates.append(scoped)
    for change in stale_candidates:
        slug_name = change.path.name
        if slug_name in seen_stale_changes:
            continue
        seen_stale_changes.add(slug_name)
        staleness = check_evidence_staleness(kernel, change, repo=repo_root)
        if staleness.get("exists") and staleness.get("stale"):
            stale_evidence.append(
                {
                    "change": slug_name,
                    "latest_run_id": str(staleness.get("latest_run_id") or ""),
                    "stale_reasons": list(staleness.get("stale_reasons") or []),
                    "recorded_spec_revision": str(staleness.get("recorded_spec_revision") or ""),
                    "current_spec_revision": str(staleness.get("current_spec_revision") or ""),
                    "recorded_commit_sha": str(staleness.get("recorded_commit_sha") or ""),
                    "current_commit_sha": str(staleness.get("current_commit_sha") or ""),
                }
            )

    lifecycle: dict[str, dict[str, Any]] = {}
    for cid in changed_ids:
        doc = kernel.by_id.get(cid)
        if doc is not None:
            lifecycle[cid] = lifecycle_summary(doc)

    payload: dict[str, Any] = {
        "changed_ids": changed_ids,
        "change": change_slug or "",
        "unknown_change": unknown_change,
        "uncovered": uncovered,
        "unknown": unknown,
        "empty_blast": empty_blasts,
        "unreached": unreached,
        "unbound": unbound,
        "pending_manual": pending_manual,
        "phase1_advisory": phase1_advisory,
        "ok": ok,
        "coverage": "pass" if ok else "fail",
        "contract_mode": contract_mode,
        "contract_reason": contract_reason,
        "contract_findings": contract_findings,
        "criteria_rows": criteria_rows,
        "sensors": sensors,
        "sensor_rows": sensor_rows,
        "missing_sensor_changes": missing_slugs,
        "stale_evidence": stale_evidence,
        "lifecycle": lifecycle,
        "behavior": "unverified",
        "decision_required": decision,
    }
    if empty_project:
        payload["empty_project"] = True
    return payload


def change_has_success_sensor(change: Change) -> bool:
    path = change.path / "success.yaml"
    if not path.is_file():
        return False
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        return False
    sensors = loaded.get("sensors") or []
    if not isinstance(sensors, list):
        return False
    return any(isinstance(row, dict) and bool(_sensor_claim(row)[0]) for row in sensors)


def _latest_recorded_sensor_outcomes(kernel: Kernel, change: Change) -> dict[str, str]:
    """Return sensor_id -> latest recorded outcome from evidence.json or local .specplane/evidence."""
    outcomes: dict[str, str] = {}
    candidates: list[Path] = []
    manifest = change.path / "evidence.json"
    if manifest.is_file():
        candidates.append(manifest)
    local_dir = kernel.spec_root.parent / ".specplane" / "evidence" / change.path.name
    if local_dir.is_dir():
        run_files = sorted(
            (p for p in local_dir.glob("*.json") if p.is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if run_files:
            candidates.insert(0, run_files[0])
    for path in candidates:
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(loaded, dict):
            continue
        sensors = loaded.get("sensors")
        if not isinstance(sensors, list):
            continue
        for item in sensors:
            if not isinstance(item, dict):
                continue
            sid = str(item.get("sensor_id") or item.get("id") or "").strip()
            outcome = str(item.get("outcome") or item.get("result") or "").strip().lower()
            if sid and outcome and sid not in outcomes:
                outcomes[sid] = outcome
        if outcomes:
            break
    return outcomes


def _sensor_breakdown_for_open_changes(kernel: Kernel) -> dict[str, int]:
    counts = {"bound": 0, "manual": 0, "unexecuted": 0, "failed": 0}
    for change in kernel.changes:
        if not change.open:
            continue
        rows, err = _read_success_sensors(change)
        if err or not rows:
            continue
        recorded = _latest_recorded_sensor_outcomes(kernel, change)
        for row in rows:
            sid = str(row.get("id") or "").strip()
            method = str(row.get("method") or "").strip()
            if _is_manual_method(method):
                counts["manual"] += 1
                manual = row.get("manual")
                state = ""
                if isinstance(manual, dict):
                    state = str(manual.get("state") or "").strip().lower()
                if state == "failed":
                    counts["failed"] += 1
                elif state != "passed":
                    counts["unexecuted"] += 1
                continue
            argvs, early, _detail = _plan_binds(row)
            if argvs and not early:
                counts["bound"] += 1
            outcome = recorded.get(sid, "") if sid else ""
            if outcome in {"fail", "error", "timeout", "infra_error"}:
                counts["failed"] += 1
            elif outcome != "pass":
                counts["unexecuted"] += 1
    return counts


def list_gaps(kernel: Kernel, *, repo: Path | None = None) -> dict[str, Any]:
    """Kernel-generic gap queue (Q108). Advisory only (Q109)."""
    phase1_no_join = sorted(
        doc.spec_id
        for doc in kernel.docs
        if doc.level == "capability" and bit_of(doc) == "live" and is_phase1_shaped(doc)
    )
    open_changes = sorted(change.change_id for change in kernel.changes if change.open)
    replaced = sorted(doc.spec_id for doc in kernel.docs if bit_of(doc) == "replaced")
    missing_success_sensor = sorted(
        change.change_id
        for change in kernel.changes
        if change.open and not change_has_success_sensor(change)
    )
    inferred_unpromoted = sorted(
        doc.spec_id for doc in kernel.docs if bit_of(doc) == "inferred"
    )
    pending_acceptance = sorted(
        doc.spec_id
        for doc in kernel.docs
        if acceptance_of(doc) in {"pending", "rejected", "deferred"}
    )
    inactive_live = sorted(
        doc.spec_id
        for doc in kernel.docs
        if bit_of(doc) == "live" and activation_of(doc) in {"off", "pilot"}
    )
    repo_root = (repo or kernel.spec_root.parent).resolve()
    stale_evidence: list[dict[str, Any]] = []
    for change in sorted(kernel.changes, key=lambda c: c.path.name):
        if not change.open:
            continue
        staleness = check_evidence_staleness(kernel, change, repo=repo_root)
        if staleness.get("exists") and staleness.get("stale"):
            stale_evidence.append(
                {
                    "change": change.path.name,
                    "latest_run_id": str(staleness.get("latest_run_id") or ""),
                    "stale_reasons": list(staleness.get("stale_reasons") or []),
                    "recorded_spec_revision": str(staleness.get("recorded_spec_revision") or ""),
                    "current_spec_revision": str(staleness.get("current_spec_revision") or ""),
                    "recorded_commit_sha": str(staleness.get("recorded_commit_sha") or ""),
                    "current_commit_sha": str(staleness.get("current_commit_sha") or ""),
                }
            )
    promoted_verified_touched: set[str] = set()
    for ch in kernel.archived:
        if _change_lifecycle(ch) in {"promoted", "applied"}:
            if _read_evidence_summary(ch).get("bound_checks_passed"):
                promoted_verified_touched.update(_change_touched_ids(ch))

    realizing_by_cap: dict[str, set[str]] = {}
    for doc in kernel.docs:
        if doc.level == "capability":
            realized = doc.data.get("realized_by") if isinstance(doc.data.get("realized_by"), dict) else {}
            for cid in as_str_list(realized.get("components")):
                realizing_by_cap.setdefault(doc.spec_id, set()).add(cid)
        elif doc.level == "component":
            for cap_id in as_str_list(doc.data.get("implements")):
                realizing_by_cap.setdefault(cap_id, set()).add(doc.spec_id)

    any_realization_declared = bool(
        component_realization_paths(kernel)
        or component_realization_shared_paths(kernel)
    )
    planned_after_promotion: list[str] = []
    unmapped_realization_set: set[str] = set()
    capability_hotspots: list[dict[str, Any]] = []
    for doc in sorted(kernel.docs, key=lambda d: d.spec_id):
        if doc.level != "capability" or bit_of(doc) != "live":
            continue
        meta_status = str(doc.meta.get("status") or "").strip().lower()
        comp_ids = sorted(realizing_by_cap.get(doc.spec_id) or set())
        if any_realization_declared:
            for cid in comp_ids:
                comp_doc = kernel.by_id.get(cid)
                if (
                    comp_doc is not None
                    and not as_str_list(dig(comp_doc.data, "implementation", "realization", "paths"))
                    and not as_str_list(dig(comp_doc.data, "implementation", "realization", "shared_paths"))
                ):
                    unmapped_realization_set.add(cid)
        if meta_status == "planned" and doc.spec_id in promoted_verified_touched:
            planned_after_promotion.append(doc.spec_id)
        raw_cl = doc.data.get("changelog")
        cl_rows = len(raw_cl) if isinstance(raw_cl, list) else 0
        if cl_rows > 30 or len(comp_ids) > 8:
            capability_hotspots.append(
                {
                    "id": doc.spec_id,
                    "changelog_rows": cl_rows,
                    "realizing_components": len(comp_ids),
                    "advisory": "consider decomposing capability",
                }
            )
    unmapped_realization = sorted(unmapped_realization_set)

    sensor_breakdown = _sensor_breakdown_for_open_changes(kernel)
    payload: dict[str, Any] = {
        "phase1_no_join": phase1_no_join,
        "open_changes": open_changes,
        "replaced": replaced,
        "missing_success_sensor": missing_success_sensor,
        "inferred_unpromoted": inferred_unpromoted,
        "sensor_breakdown": sensor_breakdown,
        "advisory": True,
    }
    if not kernel.docs and not kernel.changes:
        payload["empty_project"] = True
    if pending_acceptance:
        payload["pending_acceptance"] = pending_acceptance
    if inactive_live:
        payload["inactive_live"] = inactive_live
    if stale_evidence:
        payload["stale_evidence"] = stale_evidence
    if planned_after_promotion:
        payload["planned_after_promotion"] = planned_after_promotion
    if unmapped_realization:
        payload["unmapped_realization"] = unmapped_realization
    if capability_hotspots:
        payload["capability_hotspots"] = capability_hotspots
    return payload


def format_list_gaps(payload: dict[str, Any]) -> str:
    if payload.get("empty_project"):
        return f"list_gaps\n{EMPTY_SPECS_HINT}\nadvisory: true\n"
    lines = ["list_gaps"]
    for key in (
        "phase1_no_join",
        "open_changes",
        "replaced",
        "missing_success_sensor",
        "inferred_unpromoted",
    ):
        lines.append(f"{key}:")
        values = payload.get(key) or []
        if not values:
            lines.append("  (none)")
        for item in values:
            lines.append(f"  - {item}")
    for key in (
        "pending_acceptance",
        "inactive_live",
        "planned_after_promotion",
        "unmapped_realization",
    ):
        values = payload.get(key) or []
        if values:
            lines.append(f"{key}:")
            for item in values:
                lines.append(f"  - {item}")
    hotspots = payload.get("capability_hotspots") or []
    if hotspots:
        lines.append("capability_hotspots:")
        for row in hotspots:
            if isinstance(row, dict):
                lines.append(
                    f"  - {row.get('id') or ''}: changelog_rows={int(row.get('changelog_rows') or 0)}, "
                    f"realizing_components={int(row.get('realizing_components') or 0)} "
                    f"({row.get('advisory') or 'consider decomposing capability'})"
                )
            else:
                lines.append(f"  - {row}")
    stale_rows = payload.get("stale_evidence") or []
    if stale_rows:
        lines.append("stale_evidence:")
        for row in stale_rows:
            if isinstance(row, dict):
                reasons = ", ".join(row.get("stale_reasons") or ["stale"])
                run_id = str(row.get("latest_run_id") or "").strip()
                suffix = f" [run={run_id}]" if run_id else ""
                lines.append(f"  - {row.get('change') or ''}: {reasons}{suffix}")
            else:
                lines.append(f"  - {row}")
    breakdown = payload.get("sensor_breakdown") or {}
    lines.append("sensor_breakdown:")
    for key in ("bound", "manual", "unexecuted", "failed"):
        lines.append(f"  {key}: {int(breakdown.get(key) or 0)}")
    lines.append("advisory: true")
    return "\n".join(lines) + "\n"


def format_history(payload: dict[str, Any]) -> str:
    lines = ["history"]
    if payload.get("spec_id"):
        lines.append(f"spec_id: {payload['spec_id']}")
    spec_lc = payload.get("spec_lifecycle")
    if isinstance(spec_lc, dict) and spec_lc:
        lines.append(f"bit: {spec_lc.get('bit') or ''}")
        lines.append(f"acceptance: {spec_lc.get('acceptance') or 'accepted'}")
        lines.append(f"activation: {spec_lc.get('activation') or 'on'}")
        if spec_lc.get("merged_dark"):
            lines.append("merged_dark: true")
    lines.append("changes:")
    rows = payload.get("rows") or []
    if not rows:
        lines.append("  (none)")
        return "\n".join(lines) + "\n"
    for row in rows:
        lines.append(f"  - change: {row.get('change_id') or ''}")
        lines.append(f"    lifecycle: {row.get('lifecycle') or ''}")
        if row.get("kind"):
            lines.append(f"    kind: {row.get('kind')}")
        if row.get("opened"):
            src = str(row.get("opened_source") or "explicit")
            if row.get("opened_inferred"):
                label = "inferred from mtime" if src == "mtime_inferred" else src
                lines.append(f"    opened: {row.get('opened')} ({label})")
                lines.append(f"    opened_source: {src}")
            else:
                lines.append(f"    opened: {row.get('opened')}")
        if row.get("promoted_at"):
            lines.append(f"    promoted_at: {row.get('promoted_at')}")
        if row.get("closed_at"):
            lines.append(f"    closed_at: {row.get('closed_at')}")
        if row.get("shipped_at"):
            lines.append(f"    shipped_at: {row.get('shipped_at')}")
        if row.get("promoted_commit"):
            lines.append(f"    promoted_commit: {row.get('promoted_commit')}")
        if row.get("pr"):
            lines.append(f"    pr: {row.get('pr')}")
        summary = str(row.get("summary") or "").strip()
        if summary:
            lines.append(f"    summary: {summary}")
        for key in ("touched_ids", "added_ids", "modified_ids", "removed_ids"):
            values = row.get(key) or []
            if not values:
                continue
            lines.append(f"    {key}:")
            for item in values:
                lines.append(f"      - {item}")
        for key in ("proposal_ref", "delta_ref", "decision_ref", "evidence_ref", "evidence_manifest_ref"):
            value = str(row.get(key) or "").strip()
            if value:
                lines.append(f"    {key}: {value}")
        for key in ("evidence_bit", "evidence_acceptance", "evidence_activation"):
            value = str(row.get(key) or "").strip()
            if value:
                lines.append(f"    {key}: {value}")
        if row.get("evidence_merged_dark"):
            lines.append("    evidence_merged_dark: true")
        ev_sources = row.get("evidence_sources") or []
        if ev_sources:
            lines.append(f"    evidence_sources: {', '.join(ev_sources)}")
        decision_status = str(row.get("decision_status") or "").strip()
        if decision_status:
            lines.append(f"    decision_status: {decision_status}")
        decision_summary = str(row.get("decision_summary") or "").strip()
        if decision_summary:
            lines.append(f"    decision_summary: {decision_summary}")
        decision_ids = row.get("decision_ids") or []
        if decision_ids:
            lines.append("    decision_ids:")
            for item in decision_ids:
                lines.append(f"      - {item}")
        decision_change_id = str(row.get("decision_change_id") or "").strip()
        if decision_change_id:
            lines.append(f"    decision_change_id: {decision_change_id}")
        decision_affected = row.get("decision_affected_ids") or []
        if decision_affected:
            lines.append("    decision_affected_ids:")
            for item in decision_affected:
                lines.append(f"      - {item}")
        decision_supersedes = row.get("decision_supersedes") or []
        if decision_supersedes:
            lines.append("    decision_supersedes:")
            for item in decision_supersedes:
                lines.append(f"      - {item}")
        if row.get("decision_superseded_by"):
            lines.append(f"    decision_superseded_by: {row.get('decision_superseded_by')}")
        decision_warnings = row.get("decision_warnings") or []
        if decision_warnings:
            lines.append("    decision_warnings:")
            for item in decision_warnings:
                lines.append(f"      - {item}")
    return "\n".join(lines) + "\n"


def build_timeline(
    kernel: Kernel,
    *,
    spec_id: str = "",
    kinds: set[str] | None = None,
    lifecycles: set[str] | None = None,
    since: str = "",
    until: str = "",
    decisions_only: bool = False,
    breaking_only: bool = False,
    decision_id: str = "",
    include_direct_changelogs: bool = True,
    ledger: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Read-time timeline joining change packets, direct live changelogs, and specs/decisions/ ADRs."""
    wanted_spec = (spec_id or "").strip()
    wanted_dec = (decision_id or "").strip()
    since_s = _date_str(since)
    until_s = _date_str(until)
    norm_kinds = {k.strip().lower() for k in (kinds or set()) if k.strip()}
    norm_lifecycles = {lc.strip().lower() for lc in (lifecycles or set()) if lc.strip()}

    entries: list[dict[str, Any]] = []
    known_change_ids: set[str] = set()
    for change in [*kernel.changes, *kernel.archived]:
        known_change_ids.add(change.change_id)
        known_change_ids.add(change.path.name)

    adrs_by_change: dict[str, list[Decision]] = {}
    for d in kernel.decisions:
        if d.change_id:
            adrs_by_change.setdefault(d.change_id, []).append(d)

    breaking_by_change: dict[str, bool] = {}
    for doc in kernel.docs:
        cl = doc.data.get("changelog")
        if isinstance(cl, list):
            for item in cl:
                if isinstance(item, dict) and item.get("breaking") is True:
                    author = str(item.get("author") or "").strip()
                    if author:
                        breaking_by_change[author] = True

    # Source 1: Change packets
    if ledger is None or wanted_spec:
        ledger = change_ledger(kernel, wanted_spec or None)
    covered_adrs: set[str] = set()
    for row in ledger.get("rows") or []:
        cid = str(row.get("change_id") or "")
        linked_adrs = adrs_by_change.get(cid, [])
        for d in linked_adrs:
            covered_adrs.add(d.decision_id)
        dec_ids = list(row.get("decision_ids") or [])
        for d in linked_adrs:
            if d.decision_id not in dec_ids:
                dec_ids.append(d.decision_id)
        supersedes = list(row.get("decision_supersedes") or [])
        for d in linked_adrs:
            for s in d.supersedes:
                if s not in supersedes:
                    supersedes.append(s)
        tl_entry: dict[str, Any] = {
            "source": "change",
            "id": cid,
            "date": str(row.get("shipped_at") or row.get("opened") or ""),
            "opened": str(row.get("opened") or ""),
            "shipped_at": str(row.get("shipped_at") or ""),
            "kind": str(row.get("kind") or ""),
            "lifecycle": str(row.get("lifecycle") or ""),
            "summary": str(row.get("summary") or ""),
            "touched_ids": list(row.get("touched_ids") or []),
            "breaking": bool(breaking_by_change.get(cid)),
            "decision_ids": dec_ids,
            "decision_status": str(row.get("decision_status") or ""),
            "decision_summary": str(row.get("decision_summary") or "")
            or (linked_adrs[0].summary if linked_adrs else ""),
            "supersedes": supersedes,
            "superseded_by": str(row.get("decision_superseded_by") or ""),
            "commit": str(row.get("promoted_commit") or ""),
            "pr": str(row.get("pr") or ""),
            "ref": str(row.get("proposal_ref") or row.get("delta_ref") or ""),
        }
        if row.get("deferred"):
            tl_entry["deferred"] = dict(row["deferred"])
        if row.get("recovery"):
            tl_entry["recovery"] = dict(row["recovery"])
        if row.get("has_attempted"):
            tl_entry["has_attempted"] = True
        entries.append(tl_entry)

    # Source 2: Direct live changelog entries (deduplicated against known change packets)
    if include_direct_changelogs:
        grouped: dict[tuple[str, str, str], dict[str, Any]] = {}
        for doc in sorted(kernel.docs, key=lambda d: d.spec_id):
            if wanted_spec and doc.spec_id != wanted_spec:
                continue
            cl = doc.data.get("changelog")
            if not isinstance(cl, list):
                continue
            for item in cl:
                if not isinstance(item, dict):
                    continue
                author = str(item.get("author") or "").strip()
                if author in known_change_ids:
                    continue
                d_str = _date_str(item.get("date"))
                summ = " ".join(str(item.get("summary") or "").split())
                key = (d_str, author, summ)
                bucket = grouped.get(key)
                if bucket is None:
                    bucket = {
                        "source": "changelog",
                        "id": f"changelog:{d_str or 'undated'}:{author or doc.spec_id}",
                        "date": d_str,
                        "opened": d_str,
                        "shipped_at": d_str,
                        "kind": "direct",
                        "lifecycle": "live",
                        "summary": summ,
                        "touched_ids": [],
                        "breaking": False,
                        "decision_ids": [],
                        "decision_status": "",
                        "decision_summary": "",
                        "supersedes": [],
                        "superseded_by": "",
                        "commit": str(item.get("commit") or "").strip(),
                        "pr": str(item.get("pr") or "").strip(),
                        "author": author,
                        "ref": _relative_spec_path(kernel.spec_root, doc.path),
                    }
                    grouped[key] = bucket
                if doc.spec_id not in bucket["touched_ids"]:
                    bucket["touched_ids"].append(doc.spec_id)
                if item.get("breaking") is True:
                    bucket["breaking"] = True
                for did in _as_clean_list(item.get("decision_ids")):
                    if did not in bucket["decision_ids"]:
                        bucket["decision_ids"].append(did)
        for entry in grouped.values():
            entry["touched_ids"].sort()
            entries.append(entry)

    # Source 3: Standalone ADR records (not already folded into a change packet)
    for d in kernel.decisions:
        if d.decision_id in covered_adrs and not (decisions_only or wanted_dec):
            continue
        if wanted_spec and wanted_spec not in d.affected_spec_ids:
            continue
        entries.append(
            {
                "source": "decision",
                "id": d.decision_id,
                "date": d.date,
                "opened": d.date,
                "shipped_at": d.date,
                "kind": "decision",
                "lifecycle": d.status,
                "domain": d.domain,
                "summary": d.summary,
                "touched_ids": list(d.affected_spec_ids),
                "breaking": False,
                "decision_ids": [d.decision_id],
                "decision_status": d.status,
                "decision_summary": d.summary,
                "supersedes": list(d.supersedes),
                "superseded_by": ", ".join(d.superseded_by),
                "commit": "",
                "pr": "",
                "ref": _relative_spec_path(kernel.spec_root, d.path),
            }
        )

    filtered: list[dict[str, Any]] = []
    for entry in entries:
        e_kind = str(entry.get("kind") or "").lower()
        e_lc = str(entry.get("lifecycle") or "").lower()
        e_date = str(entry.get("date") or "")
        if norm_kinds and e_kind not in norm_kinds:
            continue
        if norm_lifecycles and e_lc not in norm_lifecycles:
            continue
        if since_s and (not e_date or e_date < since_s):
            continue
        if until_s and (not e_date or e_date > until_s):
            continue
        if breaking_only and not entry.get("breaking"):
            continue
        if decisions_only and not (
            entry.get("decision_ids")
            or entry.get("decision_status")
            or entry.get("decision_summary")
        ):
            continue
        if wanted_dec:
            hay = set(entry.get("decision_ids") or []) | {str(entry.get("id") or "")}
            if wanted_dec not in hay:
                continue
        filtered.append(entry)

    filtered.sort(
        key=lambda row: (str(row.get("date") or ""), str(row.get("id") or "")),
        reverse=True,
    )
    out: dict[str, Any] = {
        "spec_id": wanted_spec,
        "decision_id": wanted_dec,
        "count": len(filtered),
        "entries": filtered,
    }
    if _git_is_shallow(kernel.spec_root):
        out["shallow_clone_warning"] = True
    return out


def _tl_node_id(raw: str, index: int) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_]", "_", raw)
    return f"tl_{index}_{cleaned[:32]}"


def format_timeline(payload: dict[str, Any], *, fmt: str = "md") -> str:
    mode = (fmt or "md").strip().lower()
    if mode == "json":
        return json.dumps(payload, indent=2) + "\n"
    entries = payload.get("entries") or []
    if mode == "mermaid":
        lines = ["flowchart TD"]
        if not entries:
            lines.append('  empty["No timeline entries"]')
            return "\n".join(lines) + "\n"
        prev_nid = ""
        for idx, entry in enumerate(entries):
            nid = _tl_node_id(str(entry.get("id") or "entry"), idx)
            d_label = entry.get("date") or "undated"
            tag = f"{entry.get('lifecycle') or entry.get('source')}"
            summary = str(entry.get("summary") or entry.get("id") or "").replace('"', "'")[:72]
            lines.append(f'  {nid}["{d_label} | {entry.get("id")} ({tag})\\n{summary}"]')
            if prev_nid:
                lines.append(f"  {prev_nid} --> {nid}")
            prev_nid = nid
        return "\n".join(lines) + "\n"

    lines = ["# SpecPlane Timeline"]
    if payload.get("shallow_clone_warning"):
        lines.append(
            "> Note: shallow git clone detected; undated packets may lack full commit history (use fetch-depth: 0)."
        )
    if payload.get("spec_id"):
        lines.append(f"Filtered spec: `{payload['spec_id']}`")
    if payload.get("decision_id"):
        lines.append(f"Filtered decision: `{payload['decision_id']}`")
    if not entries:
        lines.append("\n_(no matching entries)_")
        return "\n".join(lines) + "\n"

    current_date = None
    for entry in entries:
        d_str = str(entry.get("date") or "") or "Undated"
        if d_str != current_date:
            current_date = d_str
            lines.append(f"\n### {current_date}")
        badge_parts = [str(entry.get("source") or "change")]
        if entry.get("kind"):
            badge_parts.append(str(entry["kind"]))
        if entry.get("lifecycle"):
            badge_parts.append(str(entry["lifecycle"]))
        if entry.get("breaking"):
            badge_parts.append("BREAKING")
        badge = " | ".join(badge_parts)
        lines.append(f"- **{entry.get('id')}** `[{badge}]` — {entry.get('summary') or '(no summary)'}")
        touched = entry.get("touched_ids") or []
        if touched:
            lines.append(f"  - touches: {', '.join(f'`{t}`' for t in touched)}")
        dec_ids = entry.get("decision_ids") or []
        dec_sum = str(entry.get("decision_summary") or "").strip()
        if dec_ids or dec_sum:
            dec_part = ", ".join(f"`{d}`" for d in dec_ids) if dec_ids else "decision"
            suffix = f": {dec_sum}" if dec_sum and dec_sum != entry.get("summary") else ""
            lines.append(f"  - decisions ({dec_part}){suffix}")
        if entry.get("supersedes"):
            lines.append(f"  - supersedes: {', '.join(f'`{s}`' for s in entry['supersedes'])}")
        if entry.get("superseded_by"):
            lines.append(f"  - superseded_by: `{entry['superseded_by']}`")
        if entry.get("commit") or entry.get("pr"):
            prov = " ".join(
                p
                for p in (
                    f"pr={entry['pr']}" if entry.get("pr") else "",
                    f"commit={entry['commit'][:10]}" if entry.get("commit") else "",
                )
                if p
            )
            lines.append(f"  - provenance: {prov}")
    return "\n".join(lines) + "\n"


def _bump_patch(version: str) -> str:
    parts = version.strip().split(".")
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        return version.strip() or "1.0.0"
    return f"{parts[0]}.{parts[1]}.{int(parts[2]) + 1}"


def _document_without_inferred(data: dict[str, Any], today: str) -> dict[str, Any]:
    meta = data.get("meta")
    if not isinstance(meta, dict):
        meta = {}
        data["meta"] = meta
    tags = meta.get("tags") or []
    if isinstance(tags, str):
        tags = [tags]
    if not isinstance(tags, list):
        tags = []
    meta["tags"] = [tag for tag in tags if str(tag).lower() != "inferred"]
    meta["last_updated"] = today
    meta["version"] = _bump_patch(str(meta.get("version") or "1.0.0"))
    changelog = data.get("changelog")
    if not isinstance(changelog, list):
        changelog = []
    data["changelog"] = [
        {
            "date": today,
            "author": "accept",
            "summary": "Accepted from inferred to live",
            "breaking": False,
        },
        *changelog,
    ]
    return data


def accept_ids(
    kernel: Kernel,
    spec_ids: list[str],
    *,
    today: str | None = None,
) -> dict[str, Any]:
    """Drop ``inferred`` on named ids only. Never scans application source."""
    named = []
    seen: set[str] = set()
    for raw in spec_ids:
        spec_id = str(raw).strip()
        if not spec_id or spec_id in seen:
            continue
        seen.add(spec_id)
        named.append(spec_id)
    if not named:
        return {
            "ok": False,
            "accepted": [],
            "problems": ["accept requires named ids"],
        }

    problems: list[str] = []
    docs: list[SpecDoc] = []
    for spec_id in named:
        doc = kernel.by_id.get(spec_id)
        if doc is None:
            problems.append(f"not found: {spec_id}")
            continue
        if bit_of(doc) != "inferred":
            problems.append(f"not inferred: {spec_id}")
            continue
        docs.append(doc)
    if problems:
        return {"ok": False, "accepted": [], "problems": problems}

    stamp = today or date.today().isoformat()
    pending: list[tuple[SpecDoc, str]] = []
    for doc in docs:
        loaded = yaml.safe_load(doc.path.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            return {
                "ok": False,
                "accepted": [],
                "problems": [f"not a mapping: {doc.spec_id}"],
            }
        text = yaml.safe_dump(
            _document_without_inferred(loaded, stamp),
            sort_keys=False,
            allow_unicode=True,
        )
        if not text.endswith("\n"):
            text += "\n"
        pending.append((doc, text))
    for doc, text in pending:
        doc.path.write_text(text, encoding="utf-8")
    return {
        "ok": True,
        "accepted": [doc.spec_id for doc, _text in pending],
        "problems": [],
    }


def format_accept(payload: dict[str, Any]) -> str:
    lines = ["accept", "accepted:"]
    accepted = payload.get("accepted") or []
    if not accepted:
        lines.append("  (none)")
    for item in accepted:
        lines.append(f"  - {item}")
    return "\n".join(lines) + "\n"


def _delta_rows(change: Change, key: str) -> list[dict[str, Any]]:
    rows = change.data.get(key) or []
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict)]


def _yaml_double(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _meta_scalar(text: str, key: str) -> str | None:
    """Value of one key inside the top-level meta block. None if that line is absent."""
    in_meta = False
    for line in text.splitlines():
        if line.startswith("meta:"):
            in_meta = True
            continue
        if in_meta and line and not line[0].isspace() and not line.startswith("#"):
            break
        if not in_meta:
            continue
        match = re.match(
            rf"^[ \t]+{re.escape(key)}:[ \t]*(['\"]?)([^'\"\n]*?)\1[ \t]*$",
            line,
        )
        if match:
            return match.group(2)
    return None


def _replace_meta_scalar(text: str, key: str, new_value: str) -> str | None:
    """Replace one meta scalar, keeping its quotes. None if the line is absent."""
    lines = text.splitlines(keepends=True)
    in_meta = False
    for index, line in enumerate(lines):
        body = line.rstrip("\r\n")
        newline = line[len(body) :]
        if body.startswith("meta:"):
            in_meta = True
            continue
        if in_meta and body and not body[0].isspace() and not body.startswith("#"):
            break
        if not in_meta:
            continue
        match = re.match(
            rf"^(?P<indent>[ \t]+){re.escape(key)}:[ \t]*(?P<quote>['\"]?)(?P<val>[^'\"\n]*?)(?P=quote)[ \t]*$",
            body,
        )
        if not match:
            continue
        quote = match.group("quote") or '"'
        lines[index] = f"{match.group('indent')}{key}: {quote}{new_value}{quote}{newline}"
        return "".join(lines)
    return None


def _set_meta_scalar(text: str, key: str, new_value: str) -> str:
    """Replace or insert one scalar inside the top-level meta block."""
    replaced = _replace_meta_scalar(text, key, new_value)
    if replaced is not None:
        return replaced
    lines = text.splitlines(keepends=True)
    in_meta = False
    insert_at = len(lines)
    indent: str | None = None
    for index, line in enumerate(lines):
        body = line.rstrip("\r\n")
        if body.startswith("meta:"):
            in_meta = True
            insert_at = index + 1
            continue
        if in_meta:
            if body and not body[0].isspace() and not body.startswith("#"):
                break
            if body.strip() and not body.lstrip().startswith("#"):
                leading = len(body) - len(body.lstrip(" \t"))
                if leading > 0 and (indent is None or leading < len(indent)):
                    indent = body[:leading]
                insert_at = index + 1
    indent_str = indent if indent is not None else "  "
    row = f"{indent_str}{key}: {_yaml_double(new_value)}\n"
    if insert_at > 0 and not lines[insert_at - 1].endswith("\n"):
        row = "\n" + row
    lines.insert(insert_at, row)
    return "".join(lines)


def _changelog_item(
    today: str,
    slug: str,
    summary: str,
    *,
    decision_ids: list[str] | None = None,
    indent: str = "  ",
) -> str:
    inner = indent + "  "
    lines = [
        f"{indent}- date: {_yaml_double(today)}\n",
        f"{inner}author: {_yaml_double(slug)}\n",
        f"{inner}summary: {_yaml_double(summary)}\n",
        f"{inner}breaking: false\n",
    ]
    clean_ids = [str(d).strip() for d in (decision_ids or []) if str(d).strip()]
    if clean_ids:
        rendered = ", ".join(_yaml_double(d) for d in clean_ids)
        lines.append(f"{inner}decision_ids: [{rendered}]\n")
    return "".join(lines)


def _prepend_changelog(
    text: str,
    today: str,
    slug: str,
    summary: str,
    *,
    decision_ids: list[str] | None = None,
) -> str:
    lines = text.splitlines(keepends=True)
    for index, line in enumerate(lines):
        body = line.strip()
        if body == "changelog: []":
            item = _changelog_item(today, slug, summary, decision_ids=decision_ids, indent="  ")
            newline = "\n" if line.endswith("\n") else ""
            lines[index] = f"changelog:{newline}{item}"
            return "".join(lines)
        if body == "changelog:":
            indent = "  "
            cursor = index + 1
            while cursor < len(lines):
                raw = lines[cursor]
                stripped = raw.strip()
                if stripped == "" or stripped.startswith("#"):
                    cursor += 1
                    continue
                if stripped.startswith("- ") or stripped == "-":
                    indent = raw[: len(raw) - len(raw.lstrip(" "))]
                break
            item = _changelog_item(today, slug, summary, decision_ids=decision_ids, indent=indent)
            lines.insert(index + 1, item)
            return "".join(lines)
    suffix = "" if text.endswith("\n") or not text else "\n"
    item = _changelog_item(today, slug, summary, decision_ids=decision_ids, indent="  ")
    return text + suffix + "changelog:\n" + item


def _append_responsibility(text: str, summary: str) -> str:
    lines = text.splitlines(keepends=True)
    for index, line in enumerate(lines):
        body = line.strip()
        if body == "responsibilities: []":
            item = f"  - {_yaml_double(summary)}\n"
            newline = "\n" if line.endswith("\n") else ""
            lines[index] = f"responsibilities:{newline}{item}"
            return "".join(lines)
        if body != "responsibilities:":
            continue
        indent = "  "
        found_first = False
        insert = index + 1
        while insert < len(lines):
            raw = lines[insert]
            stripped = raw.strip()
            if stripped == "" or raw.startswith((" ", "\t", "#")) or raw.startswith("- ") or stripped == "-":
                if not found_first and (stripped.startswith("- ") or stripped == "-"):
                    indent = raw[: len(raw) - len(raw.lstrip(" "))]
                    found_first = True
                insert += 1
                continue
            break
        while insert > index + 1 and lines[insert - 1].strip() == "":
            insert -= 1
        item = f"{indent}- {_yaml_double(summary)}\n"
        lines.insert(insert, item)
        return "".join(lines)
    return text


def _normalize_clause(value: str) -> str:
    return " ".join(value.split()).strip().lower()


def _replace_responsibility(text: str, match_text: str, replacement: str) -> tuple[str, bool]:
    """Replace one matching item inside top-level responsibilities: in-place."""
    norm_match = _normalize_clause(match_text)
    if not norm_match:
        return text, False
    lines = text.splitlines(keepends=True)
    for index, line in enumerate(lines):
        if line.strip() != "responsibilities:":
            continue
        cursor = index + 1
        while cursor < len(lines):
            raw = lines[cursor]
            stripped = raw.strip()
            if stripped == "" or raw.lstrip().startswith("#"):
                cursor += 1
                continue
            if not raw.startswith((" ", "\t")):
                break
            item_match = re.match(r"^(?P<indent>[ \t]+)-[ \t]+(?P<rest>.*)$", raw.rstrip("\r\n"))
            if not item_match:
                cursor += 1
                continue
            indent = item_match.group("indent")
            item_indent_len = len(indent)
            end_cursor = cursor + 1
            cont_lines = [item_match.group("rest")]
            while end_cursor < len(lines):
                nxt = lines[end_cursor]
                nxt_stripped = nxt.strip()
                if nxt_stripped == "":
                    break
                if not nxt.startswith((" ", "\t")):
                    break
                nxt_leading = len(nxt) - len(nxt.lstrip(" \t"))
                if nxt_leading <= item_indent_len and nxt.lstrip().startswith("-"):
                    break
                if nxt_leading <= item_indent_len:
                    break
                cont_lines.append(nxt_stripped)
                end_cursor += 1
            raw_scalar = " ".join(cont_lines).strip()
            try:
                parsed = yaml.safe_load(raw_scalar)
                item_val = str(parsed) if isinstance(parsed, str) else raw_scalar
            except yaml.YAMLError:
                item_val = raw_scalar
            norm_item = _normalize_clause(item_val)
            if norm_item == norm_match or norm_match in norm_item:
                new_line = f"{indent}- {_yaml_double(replacement)}\n"
                lines[cursor:end_cursor] = [new_line]
                return "".join(lines), True
            cursor = end_cursor
        return text, False
    return text, False


def _set_top_scalar(text: str, key: str, value: str, *, after_keys: tuple[str, ...] = ()) -> str:
    if not value:
        return text
    pattern = re.compile(rf"(?m)^{re.escape(key)}:.*$")
    replacement = f"{key}: {_yaml_double(value)}"
    if pattern.search(text):
        return pattern.sub(replacement, text, count=1)
    lines = text.splitlines(keepends=True)
    row = replacement + "\n"
    for anchor in after_keys:
        for index, line in enumerate(lines):
            if line.startswith(f"{anchor}:"):
                lines.insert(index + 1, row)
                return "".join(lines)
    return row + text


def _mark_promoted(
    text: str,
    *,
    promoted_at: str = "",
    promoted_commit: str = "",
    pr: str = "",
    opened_fallback: str = "",
) -> str:
    if re.search(r"(?m)^status:", text):
        out = re.sub(r'(?m)^status:.*$', 'status: "promoted"', text, count=1)
    else:
        lines = text.splitlines(keepends=True)
        row = 'status: "promoted"\n'
        inserted = False
        for index, line in enumerate(lines):
            if line.startswith("kind:"):
                lines.insert(index + 1, row)
                inserted = True
                break
        out = "".join(lines) if inserted else row + text
    if opened_fallback and not re.search(r"(?m)^opened:", out):
        out = _set_top_scalar(out, "opened", opened_fallback, after_keys=("status", "kind"))
    if promoted_at:
        out = _set_top_scalar(out, "promoted_at", promoted_at, after_keys=("status", "kind"))
    if pr:
        out = _set_top_scalar(
            out,
            "pr",
            pr,
            after_keys=("promoted_at", "status", "kind"),
        )
    if promoted_commit:
        out = _set_top_scalar(
            out,
            "promoted_commit",
            promoted_commit,
            after_keys=("pr", "promoted_at", "status", "kind"),
        )
    return out


def _promoted_summary(summary: str) -> str:
    return summary or "Promoted change"


def _rename_target(change: Change, spec_id: str) -> str:
    """MODIFIED on a RENAMED from-id is applied to the live to-id."""
    for row in _delta_rows(change, "RENAMED"):
        src = str(row.get("from") or "").strip()
        dest = str(row.get("to") or "").strip()
        if spec_id and spec_id == src and dest:
            return dest
    return spec_id


def _changelog_has(loaded: dict[str, Any], slug: str, summary: str) -> bool:
    changelog = loaded.get("changelog")
    if not isinstance(changelog, list):
        return False
    return any(
        isinstance(item, dict)
        and str(item.get("author") or "") == slug
        and str(item.get("summary") or "") == summary
        for item in changelog
    )


def _iter_delta_ops(change: Change) -> list[dict[str, Any]]:
    """Normalize MODIFIED, REPLACED, and RETIRED delta entries into uniform op dicts."""
    ops: list[dict[str, Any]] = []
    for row in _delta_rows(change, "MODIFIED"):
        op = str(row.get("op") or "modify").strip().lower()
        ops.append({"op": op, "row": row})
    for row in _delta_rows(change, "REPLACED"):
        ops.append({"op": "replace", "row": row})
    raw_retired = change.data.get("RETIRED") or []
    if isinstance(raw_retired, list):
        for item in raw_retired:
            if isinstance(item, dict):
                ops.append({"op": "retire", "row": item})
            elif isinstance(item, str) and item.strip():
                ops.append({"op": "retire", "row": {"id": item.strip()}})
    return ops


_KEYED_SEG_RE = re.compile(r"^([A-Za-z0-9_-]+)\[([A-Za-z0-9_.:-]+)\]$")


def _split_keyed_segment(seg: str) -> tuple[str, str | None]:
    """Parse 'field[key]' -> ('field', 'key') or plain 'field' -> ('field', None). Returns ('', None) if invalid."""
    m = _KEYED_SEG_RE.fullmatch(seg)
    if m:
        return m.group(1), m.group(2)
    if "[" in seg or "]" in seg:
        return "", None
    return seg, None


def _canonical_write_parts(parts: list[str]) -> tuple[str, ...]:
    out: list[str] = []
    for seg in parts:
        field_name, key_val = _split_keyed_segment(seg)
        if not field_name:
            out.append(seg)
        elif key_val is not None:
            out.append(field_name)
            out.append(f"[{key_val}]")
        else:
            out.append(field_name)
    return tuple(out)


def _find_duplicate_keyed_ids(items: Any) -> list[str]:
    """Return sorted duplicate non-empty 'id' values inside a list of dicts."""
    if not isinstance(items, list):
        return []
    seen: set[str] = set()
    dups: set[str] = set()
    for row in items:
        if not isinstance(row, dict):
            continue
        raw_id = row.get("id")
        if not isinstance(raw_id, str) or not raw_id.strip():
            continue
        eid = raw_id.strip()
        if eid in seen:
            dups.add(eid)
        else:
            seen.add(eid)
    return sorted(dups)


def _find_keyed_item(items: list[Any], key_val: str) -> tuple[int | None, dict[str, Any] | None]:
    for idx, row in enumerate(items):
        if not isinstance(row, dict):
            continue
        if "id" in row and row.get("id") is not None:
            if str(row.get("id")) == key_val:
                return idx, row
        elif "name" in row and row.get("name") is not None:
            if str(row.get("name")) == key_val:
                return idx, row
    return None, None


def _item_key_label(item: Any) -> str | None:
    if not isinstance(item, dict):
        return None
    if item.get("id") is not None and str(item.get("id")).strip():
        return str(item["id"]).strip()
    if item.get("name") is not None and str(item.get("name")).strip():
        return str(item["name"]).strip()
    return None


def _fmt_diff_elem(item: Any) -> str:
    if isinstance(item, dict):
        if item.get("name") is not None and len(item) == 1:
            return json.dumps(str(item["name"]), ensure_ascii=False)
        if item.get("id") is not None and str(item.get("id")).strip():
            return str(item["id"]).strip()
        if item.get("name") is not None and str(item.get("name")).strip():
            return json.dumps(str(item["name"]), ensure_ascii=False)
        return _short_val(item, limit=80)
    if isinstance(item, str):
        return json.dumps(item, ensure_ascii=False)
    return _short_val(item, limit=80)


def _diff_keyed_lists(before_list: Any, after_list: Any) -> tuple[list[str], list[str]]:
    """Return (readable item_diff lines, dropped_keys) for keyed lists of dicts."""
    if not isinstance(before_list, list) or not isinstance(after_list, list):
        return [], []
    before_keys = [_item_key_label(x) for x in before_list]
    after_keys = [_item_key_label(x) for x in after_list]
    if not before_keys and not after_keys:
        return [], []
    if any(k is None for k in before_keys) or any(k is None for k in after_keys):
        return [], []

    before_map: dict[str, dict[str, Any]] = {str(k): v for k, v in zip(before_keys, before_list)}
    after_map: dict[str, dict[str, Any]] = {str(k): v for k, v in zip(after_keys, after_list)}
    lines: list[str] = []
    dropped: list[str] = []

    for k in before_keys:
        ks = str(k)
        if ks not in after_map:
            dropped.append(ks)
            lines.append(f"- {ks}")
    for k in after_keys:
        ks = str(k)
        if ks not in before_map:
            lines.append(f"+ {ks}")
            continue
        b_item = before_map[ks]
        a_item = after_map[ks]
        if b_item == a_item:
            continue
        all_fields = list(dict.fromkeys([*b_item.keys(), *a_item.keys()]))
        for fld in all_fields:
            b_val = b_item.get(fld)
            a_val = a_item.get(fld)
            if b_val == a_val:
                continue
            if isinstance(b_val, list) and isinstance(a_val, list):
                b_fmt = [_fmt_diff_elem(x) for x in b_val]
                a_fmt = [_fmt_diff_elem(x) for x in a_val]
                removed = [x for x in b_fmt if x not in a_fmt]
                added = [x for x in a_fmt if x not in b_fmt]
                for r_el in removed:
                    lines.append(f"{ks}.{fld}: - {r_el}")
                for a_el in added:
                    lines.append(f"{ks}.{fld}: + {a_el}")
            else:
                lines.append(f"{ks}.{fld}: {_short_val(b_val, 60)} → {_short_val(a_val, 60)}")
    return lines, dropped


def _parse_dot_path(raw: Any) -> tuple[list[str], str]:
    """Parse a strict dot-delimited field path (supporting 'field[key]' segments), rejecting malformed inputs."""
    if not isinstance(raw, str):
        return [], "path must be a string"
    stripped = raw.strip()
    if not stripped:
        return [], "empty path"
    if raw != stripped or stripped.startswith(".") or stripped.endswith("."):
        return [], f"malformed dot path '{raw}'"
    segments = stripped.split(".")
    for seg in segments:
        if not seg or any(ch.isspace() for ch in seg):
            return [], f"malformed dot path '{raw}'"
        field_name, _key = _split_keyed_segment(seg)
        if not field_name:
            return [], f"malformed dot path '{raw}'"
    return segments, ""


def _get_dot_path(data: dict[str, Any], dot_path: str) -> tuple[bool, Any]:
    parts, err = _parse_dot_path(dot_path)
    if err or not parts:
        return False, None
    cur: Any = data
    for part in parts:
        field_name, key_val = _split_keyed_segment(part)
        if not isinstance(cur, dict) or field_name not in cur:
            return False, None
        cur = cur[field_name]
        if key_val is not None:
            if not isinstance(cur, list):
                return False, None
            _idx, matched = _find_keyed_item(cur, key_val)
            if matched is None:
                return False, None
            cur = matched
    return True, cur


def _classify_list_item(existing: list[Any], item: Any) -> str:
    """Return 'exact', 'conflict' (matching id/name with differing payload), or 'absent'."""
    for row in existing:
        if row == item:
            return "exact"
    if isinstance(item, dict):
        for row in existing:
            if not isinstance(row, dict):
                continue
            if "id" in item and item.get("id") is not None and row.get("id") == item.get("id"):
                return "conflict"
            if (
                "id" not in item
                and "name" in item
                and item.get("name") is not None
                and row.get("name") == item.get("name")
            ):
                return "conflict"
    return "absent"


def _collect_patch_write_targets(
    patch: Any, target_id: str
) -> tuple[list[str], list[tuple[str, tuple[str, ...], str]]]:
    if not isinstance(patch, dict):
        return [f"invalid delta patch on {target_id}: expected mapping"], []
    problems: list[str] = []
    allowed = {"set_status", "set", "append", "remove", "allow_drop"}
    for key in patch:
        if str(key) not in allowed:
            problems.append(f"unsupported patch op '{key}' on {target_id}")
    if "allow_drop" in patch and not isinstance(patch.get("allow_drop"), bool):
        problems.append(f"patch.allow_drop must be a boolean on {target_id}")
    write_targets: list[tuple[str, tuple[str, ...], str]] = []
    if "set_status" in patch:
        val = str(patch.get("set_status") or "").strip()
        if not val:
            problems.append(f"patch.set_status must be non-empty on {target_id}")
        elif val not in SPEC_STATUSES:
            problems.append(
                f"invalid patch.set_status {val!r} on {target_id} (expected one of: {', '.join(sorted(SPEC_STATUSES))})"
            )
        else:
            write_targets.append(("set_status", ("meta", "status"), "meta.status"))
    if "set" in patch:
        raw_set = patch.get("set")
        if not isinstance(raw_set, dict):
            problems.append(f"patch.set must be a mapping on {target_id}")
        else:
            for k, v in raw_set.items():
                parts, perr = _parse_dot_path(k)
                if perr:
                    problems.append(f"patch.set {perr} on {target_id}")
                    continue
                t_parts = _canonical_write_parts(parts)
                reserved_hit = False
                for reserved in RESERVED_PATCH_PATHS:
                    n = min(len(t_parts), len(reserved))
                    if t_parts[:n] == reserved[:n]:
                        problems.append(
                            f"patch.set cannot modify reserved field '{k}' on {target_id}"
                        )
                        reserved_hit = True
                        break
                if reserved_hit:
                    continue
                if len(parts) >= 2 and _split_keyed_segment(parts[-2])[1] is not None and parts[-1] == "id":
                    problems.append(
                        f"patch.set cannot mutate keyed item 'id' directly ('{k}') on {target_id}"
                    )
                    continue
                _leaf_field, leaf_key = _split_keyed_segment(parts[-1])
                if leaf_key is not None:
                    if not isinstance(v, dict):
                        problems.append(
                            f"patch.set replacing keyed item '{k}' must be a mapping on {target_id}"
                        )
                        continue
                    if "id" in v and str(v.get("id")) != leaf_key:
                        problems.append(
                            f"patch.set cannot rename keyed item id '{leaf_key}' to '{v.get('id')}' on {target_id}"
                        )
                        continue
                elif isinstance(v, list):
                    dups = _find_duplicate_keyed_ids(v)
                    if dups:
                        problems.append(
                            f"patch.set '{k}' contains duplicate item id(s): {', '.join(dups)} on {target_id}"
                        )
                        continue
                if t_parts == ("meta", "status"):
                    s_val = str(v or "").strip()
                    if s_val not in SPEC_STATUSES:
                        problems.append(
                            f"invalid meta.status {v!r} in patch.set on {target_id} (expected one of: {', '.join(sorted(SPEC_STATUSES))})"
                        )
                        continue
                write_targets.append(("set", t_parts, str(k)))
    if "append" in patch:
        raw_append = patch.get("append")
        if not isinstance(raw_append, dict):
            problems.append(f"patch.append must be a mapping on {target_id}")
        else:
            for k, items in raw_append.items():
                parts, perr = _parse_dot_path(k)
                if perr:
                    problems.append(f"patch.append {perr} on {target_id}")
                    continue
                t_parts = _canonical_write_parts(parts)
                reserved_hit = False
                for reserved in RESERVED_PATCH_PATHS:
                    n = min(len(t_parts), len(reserved))
                    if t_parts[:n] == reserved[:n]:
                        problems.append(
                            f"patch.append cannot modify reserved field '{k}' on {target_id}"
                        )
                        reserved_hit = True
                        break
                if reserved_hit:
                    continue
                if not isinstance(items, list):
                    problems.append(f"patch.append '{k}' must be a list on {target_id}")
                    continue
                dups = _find_duplicate_keyed_ids(items)
                if dups:
                    problems.append(
                        f"patch.append '{k}' contains duplicate item id(s): {', '.join(dups)} on {target_id}"
                    )
                    continue
                write_targets.append(("append", t_parts, str(k)))
    if "remove" in patch:
        raw_remove = patch.get("remove")
        if not isinstance(raw_remove, dict):
            problems.append(f"patch.remove must be a mapping on {target_id}")
        else:
            for k, items in raw_remove.items():
                parts, perr = _parse_dot_path(k)
                if perr:
                    problems.append(f"patch.remove {perr} on {target_id}")
                    continue
                _lf, leaf_key = _split_keyed_segment(parts[-1])
                if leaf_key is not None:
                    problems.append(
                        f"patch.remove '{k}' cannot target a keyed item selector on {target_id}"
                    )
                    continue
                t_parts = _canonical_write_parts(parts)
                reserved_hit = False
                for reserved in RESERVED_PATCH_PATHS:
                    n = min(len(t_parts), len(reserved))
                    if t_parts[:n] == reserved[:n]:
                        problems.append(
                            f"patch.remove cannot modify reserved field '{k}' on {target_id}"
                        )
                        reserved_hit = True
                        break
                if reserved_hit:
                    continue
                if not isinstance(items, list) or not items:
                    problems.append(
                        f"patch.remove '{k}' must be a non-empty list on {target_id}"
                    )
                    continue
                if any(not isinstance(it, (str, int, float)) or isinstance(it, bool) or not str(it).strip() for it in items):
                    problems.append(
                        f"patch.remove '{k}' entries must be non-empty scalar keys on {target_id}"
                    )
                    continue
                write_targets.append(("remove", t_parts, str(k)))
    return problems, write_targets


def _find_patch_write_overlaps(
    write_targets: list[tuple[str, tuple[str, ...], str]], target_id: str
) -> list[str]:
    problems: list[str] = []
    for i in range(len(write_targets)):
        op_a, path_a, label_a = write_targets[i]
        for j in range(i + 1, len(write_targets)):
            op_b, path_b, label_b = write_targets[j]
            n = min(len(path_a), len(path_b))
            if path_a[:n] == path_b[:n]:
                problems.append(
                    f"conflicting patch operations on {target_id}: "
                    f"{op_a} '{label_a}' overlaps {op_b} '{label_b}'"
                )
    return problems


def _validate_delta_patch(patch: Any, target_id: str) -> list[str]:
    problems, write_targets = _collect_patch_write_targets(patch, target_id)
    problems.extend(_find_patch_write_overlaps(write_targets, target_id))
    return problems


def _patch_needs_apply(loaded: dict[str, Any], patch: dict[str, Any]) -> bool:
    if "set_status" in patch:
        want = str(patch.get("set_status") or "").strip()
        cur = str(dig(loaded, "meta", "status") or "").strip()
        if want and cur != want:
            return True
    raw_set = patch.get("set")
    if isinstance(raw_set, dict):
        for dot_path, val in raw_set.items():
            found, cur = _get_dot_path(loaded, dot_path)
            if not found or cur != val:
                return True
    raw_append = patch.get("append")
    if isinstance(raw_append, dict):
        for dot_path, items in raw_append.items():
            if not isinstance(items, list):
                continue
            found, cur = _get_dot_path(loaded, dot_path)
            if not found or not isinstance(cur, list):
                if items:
                    return True
                continue
            for item in items:
                if _classify_list_item(cur, item) != "exact":
                    return True
    raw_remove = patch.get("remove")
    if isinstance(raw_remove, dict):
        for dot_path, keys in raw_remove.items():
            if not isinstance(keys, list):
                continue
            found, cur = _get_dot_path(loaded, dot_path)
            if not found or not isinstance(cur, list):
                if keys:
                    return True
                continue
            for k in keys:
                ks = str(k).strip()
                idx, _matched = _find_keyed_item(cur, ks)
                if idx is not None or any(not isinstance(it, dict) and str(it) == ks for it in cur):
                    return True
    return False


def _apply_delta_patch(data: dict[str, Any], patch: dict[str, Any], target_id: str) -> list[str]:
    problems: list[str] = []
    if "set_status" in patch:
        want = str(patch.get("set_status") or "").strip()
        meta = data.get("meta")
        if meta is None:
            meta = {}
            data["meta"] = meta
        if not isinstance(meta, dict):
            problems.append(f"patch.set_status failed on {target_id}: meta is not a mapping")
        else:
            meta["status"] = want
    raw_set = patch.get("set")
    if isinstance(raw_set, dict):
        for dot_path, val in raw_set.items():
            parts, perr = _parse_dot_path(dot_path)
            if perr:
                problems.append(f"patch.set {perr} on {target_id}")
                continue
            cur: Any = data
            for part in parts[:-1]:
                field_name, key_val = _split_keyed_segment(part)
                if key_val is not None:
                    if not isinstance(cur, dict) or not isinstance(cur.get(field_name), list):
                        problems.append(
                            f"patch.set '{dot_path}' failed on {target_id}: '{field_name}' is not a list"
                        )
                        cur = None
                        break
                    _idx, matched = _find_keyed_item(cur[field_name], key_val)
                    if matched is None:
                        problems.append(
                            f"patch.set '{dot_path}' failed on {target_id}: item '{key_val}' not found in '{field_name}'"
                        )
                        cur = None
                        break
                    cur = matched
                else:
                    if part not in cur or cur[part] is None:
                        cur[part] = {}
                    if not isinstance(cur[part], dict):
                        problems.append(
                            f"patch.set '{dot_path}' failed on {target_id}: '{part}' is not a mapping"
                        )
                        cur = None
                        break
                    cur = cur[part]
            if cur is not None:
                leaf_field, leaf_key = _split_keyed_segment(parts[-1])
                if leaf_key is not None:
                    if not isinstance(cur.get(leaf_field), list):
                        problems.append(
                            f"patch.set '{dot_path}' failed on {target_id}: '{leaf_field}' is not a list"
                        )
                    elif not isinstance(val, dict):
                        problems.append(
                            f"patch.set replacing keyed item '{dot_path}' must be a mapping on {target_id}"
                        )
                    elif "id" in val and str(val.get("id")) != leaf_key:
                        problems.append(
                            f"patch.set cannot rename keyed item id '{leaf_key}' to '{val.get('id')}' on {target_id}"
                        )
                    else:
                        idx, _matched = _find_keyed_item(cur[leaf_field], leaf_key)
                        if idx is None:
                            problems.append(
                                f"patch.set '{dot_path}' failed on {target_id}: item '{leaf_key}' not found in '{leaf_field}'"
                            )
                        else:
                            cur[leaf_field][idx] = copy.deepcopy(val)
                else:
                    if len(parts) >= 2 and _split_keyed_segment(parts[-2])[1] is not None and leaf_field == "id":
                        problems.append(
                            f"patch.set cannot mutate keyed item 'id' directly ('{dot_path}') on {target_id}"
                        )
                        continue
                    if isinstance(val, list):
                        dups = _find_duplicate_keyed_ids(val)
                        if dups:
                            problems.append(
                                f"patch.set '{dot_path}' contains duplicate item id(s): {', '.join(dups)} on {target_id}"
                            )
                            continue
                        existing_list = cur.get(leaf_field)
                        if isinstance(existing_list, list) and not bool(patch.get("allow_drop", False)):
                            _lines, dropped = _diff_keyed_lists(existing_list, val)
                            if dropped:
                                problems.append(
                                    f"patch.set '{dot_path}' on {target_id} would drop existing item(s): {', '.join(dropped)} "
                                    "(use patch.remove or set allow_drop: true)"
                                )
                                continue
                    cur[leaf_field] = copy.deepcopy(val)
    raw_append = patch.get("append")
    if isinstance(raw_append, dict):
        for dot_path, items in raw_append.items():
            if not isinstance(items, list):
                continue
            parts, perr = _parse_dot_path(dot_path)
            if perr:
                problems.append(f"patch.append {perr} on {target_id}")
                continue
            cur = data
            for part in parts[:-1]:
                field_name, key_val = _split_keyed_segment(part)
                if key_val is not None:
                    if not isinstance(cur, dict) or not isinstance(cur.get(field_name), list):
                        problems.append(
                            f"patch.append '{dot_path}' failed on {target_id}: '{field_name}' is not a list"
                        )
                        cur = None
                        break
                    _idx, matched = _find_keyed_item(cur[field_name], key_val)
                    if matched is None:
                        problems.append(
                            f"patch.append '{dot_path}' failed on {target_id}: item '{key_val}' not found in '{field_name}'"
                        )
                        cur = None
                        break
                    cur = matched
                else:
                    if part not in cur or cur[part] is None:
                        cur[part] = {}
                    if not isinstance(cur[part], dict):
                        problems.append(
                            f"patch.append '{dot_path}' failed on {target_id}: '{part}' is not a mapping"
                        )
                        cur = None
                        break
                    cur = cur[part]
            if cur is None:
                continue
            leaf_field, leaf_key_seg = _split_keyed_segment(parts[-1])
            if leaf_key_seg is not None:
                problems.append(
                    f"patch.append '{dot_path}' failed on {target_id}: cannot append directly to keyed item"
                )
                continue
            existing = cur.get(leaf_field)
            if existing is None:
                existing = []
                cur[leaf_field] = existing
            if not isinstance(existing, list):
                problems.append(
                    f"patch.append '{dot_path}' failed on {target_id}: target is not a list"
                )
                continue
            for item in items:
                status = _classify_list_item(existing, item)
                if status == "conflict":
                    problems.append(
                        f"patch.append '{dot_path}' identity conflict on {target_id}: "
                        "existing item shares id/name with differing fields"
                    )
                elif status == "absent":
                    existing.append(copy.deepcopy(item))
    raw_remove = patch.get("remove")
    if isinstance(raw_remove, dict):
        for dot_path, keys in raw_remove.items():
            if not isinstance(keys, list):
                continue
            parts, perr = _parse_dot_path(dot_path)
            if perr:
                problems.append(f"patch.remove {perr} on {target_id}")
                continue
            cur = data
            for part in parts[:-1]:
                field_name, key_val = _split_keyed_segment(part)
                if key_val is not None:
                    if not isinstance(cur, dict) or not isinstance(cur.get(field_name), list):
                        problems.append(
                            f"patch.remove '{dot_path}' failed on {target_id}: '{field_name}' is not a list"
                        )
                        cur = None
                        break
                    _idx, matched = _find_keyed_item(cur[field_name], key_val)
                    if matched is None:
                        problems.append(
                            f"patch.remove '{dot_path}' failed on {target_id}: item '{key_val}' not found in '{field_name}'"
                        )
                        cur = None
                        break
                    cur = matched
                else:
                    if not isinstance(cur, dict) or not isinstance(cur.get(part), dict):
                        problems.append(
                            f"patch.remove '{dot_path}' failed on {target_id}: '{part}' is not a mapping"
                        )
                        cur = None
                        break
                    cur = cur[part]
            if cur is None:
                continue
            leaf_field, leaf_key_seg = _split_keyed_segment(parts[-1])
            if leaf_key_seg is not None:
                problems.append(
                    f"patch.remove '{dot_path}' cannot target a keyed item selector on {target_id}"
                )
                continue
            existing = cur.get(leaf_field)
            if not isinstance(existing, list):
                problems.append(
                    f"patch.remove '{dot_path}' failed on {target_id}: target is not a list"
                )
                continue
            for raw_k in keys:
                ks = str(raw_k).strip()
                idx, _matched = _find_keyed_item(existing, ks)
                if idx is not None:
                    existing.pop(idx)
                    continue
                scalar_idx = next(
                    (i for i, it in enumerate(existing) if not isinstance(it, dict) and str(it) == ks),
                    None,
                )
                if scalar_idx is not None:
                    existing.pop(scalar_idx)
                    continue
                problems.append(
                    f"patch.remove '{dot_path}' failed on {target_id}: item '{ks}' not found"
                )
    return problems


def _verify_patch_applied(loaded: dict[str, Any], patch: dict[str, Any], target_id: str) -> list[str]:
    problems: list[str] = []
    if "set_status" in patch:
        want = str(patch.get("set_status") or "").strip()
        cur = str(dig(loaded, "meta", "status") or "").strip()
        if want and cur != want:
            problems.append(f"live meta.status '{cur}' != '{want}': {target_id}")
    raw_set = patch.get("set")
    if isinstance(raw_set, dict):
        for dot_path, val in raw_set.items():
            parts, perr = _parse_dot_path(dot_path)
            if perr:
                problems.append(f"patch.set {perr} on {target_id}")
                continue
            found, cur = _get_dot_path(loaded, ".".join(parts))
            if not found or cur != val:
                problems.append(f"live field '{dot_path}' does not match delta patch: {target_id}")
    raw_append = patch.get("append")
    if isinstance(raw_append, dict):
        for dot_path, items in raw_append.items():
            if not isinstance(items, list):
                continue
            parts, perr = _parse_dot_path(dot_path)
            if perr:
                problems.append(f"patch.append {perr} on {target_id}")
                continue
            found, cur = _get_dot_path(loaded, ".".join(parts))
            if not found or not isinstance(cur, list):
                if items:
                    problems.append(f"live list '{dot_path}' missing delta patch items: {target_id}")
                continue
            for item in items:
                status = _classify_list_item(cur, item)
                if status == "conflict":
                    problems.append(
                        f"live list '{dot_path}' has identity conflict for patched item on {target_id}"
                    )
                elif status != "exact":
                    problems.append(
                        f"live list '{dot_path}' missing patched item on {target_id}"
                    )
    raw_remove = patch.get("remove")
    if isinstance(raw_remove, dict):
        for dot_path, keys in raw_remove.items():
            if not isinstance(keys, list):
                continue
            parts, perr = _parse_dot_path(dot_path)
            if perr:
                problems.append(f"patch.remove {perr} on {target_id}")
                continue
            found, cur = _get_dot_path(loaded, ".".join(parts))
            if not found or not isinstance(cur, list):
                continue
            for raw_k in keys:
                ks = str(raw_k).strip()
                idx, _matched = _find_keyed_item(cur, ks)
                if idx is not None or any(not isinstance(it, dict) and str(it) == ks for it in cur):
                    problems.append(
                        f"live list '{dot_path}' still contains removed item '{ks}' on {target_id}"
                    )
    return problems


def _patch_touches(patch: dict[str, Any], dot_path: str) -> bool:
    if dot_path == "meta.status" and patch.get("set_status"):
        return True
    raw_t, terr = _parse_dot_path(dot_path)
    if terr:
        return False
    target_parts = _canonical_write_parts(raw_t)
    for section in ("set", "append", "remove"):
        mapping = patch.get(section)
        if not isinstance(mapping, dict):
            continue
        for k in mapping:
            raw_k, kerr = _parse_dot_path(k)
            if kerr:
                continue
            k_parts = _canonical_write_parts(raw_k)
            n = min(len(k_parts), len(target_parts))
            if k_parts[:n] == target_parts[:n]:
                return True
    return False


def _promote_structural_drift_warnings(kernel: Kernel, change: Change) -> list[str]:
    """Warn (non-blocking) when MODIFIED prose claims structural changes left empty without patch:."""
    warnings: list[str] = []
    for entry in _iter_delta_ops(change):
        if entry["op"] != "modify":
            continue
        row = entry["row"]
        spec_id = str(row.get("id") or "").strip()
        if not spec_id:
            continue
        target_id = _rename_target(change, spec_id)
        doc = kernel.by_id.get(target_id)
        if doc is None:
            continue
        summary = str(row.get("summary") or "").strip()
        patch = row.get("patch") if isinstance(row.get("patch"), dict) else {}
        raw_set_map = patch.get("set")
        if isinstance(raw_set_map, dict):
            for s_path, s_val in raw_set_map.items():
                found_b, cur_b = _get_dot_path(doc.data, s_path)
                if found_b and isinstance(cur_b, list) and isinstance(s_val, list):
                    _lines, dropped = _diff_keyed_lists(cur_b, s_val)
                    if dropped:
                        warnings.append(
                            f"{target_id}: patch.set '{s_path}' drops existing item(s): {', '.join(dropped)} "
                            f"(use '{s_path}[<id>].<field>' to edit one item safely)"
                        )
        if not summary:
            continue
        if (
            re.search(
                r"\bexternal_systems\b|\b(?:declare|populate|add|wire)\w*\s+(?:[^.;]*\b)?external\s+systems?\b",
                summary,
                re.IGNORECASE,
            )
            and not _patch_touches(patch, "system_context.external_systems")
        ):
            ext = dig(doc.data, "system_context", "external_systems")
            if not isinstance(ext, list) or not ext:
                warnings.append(
                    f"{target_id}: summary claims external_systems but system_context.external_systems is empty (consider delta patch:)"
                )
        if (
            re.search(
                r"\brealization\.paths\b|\b(?:declare|populate|add|map)\w*\s+(?:[^.;]*\b)?realization\s+paths?\b",
                summary,
                re.IGNORECASE,
            )
            and not _patch_touches(patch, "implementation.realization.paths")
        ):
            rpaths = as_str_list(dig(doc.data, "implementation", "realization", "paths"))
            if not rpaths:
                warnings.append(
                    f"{target_id}: summary claims realization.paths but implementation.realization.paths is empty (consider delta patch:)"
                )
        if (
            re.search(
                r"\bentities:|\b(?:declare|populate|add|define)\w*\s+(?:[^.;]*\b)?entities\b",
                summary,
                re.IGNORECASE,
            )
            and not _patch_touches(patch, "entities")
        ):
            ents = doc.data.get("entities")
            if not isinstance(ents, list) or not ents:
                warnings.append(
                    f"{target_id}: summary claims entities but entities is empty (consider delta patch:)"
                )
        if (
            re.search(
                r"\bstatus\s*:\s*active\b|\bgraduate(?:s|d)?\s+to\s+active\b|\b(?:mark|set)s?\s+(?:status\s+)?(?:as\s+|to\s+)?active\b",
                summary,
                re.IGNORECASE,
            )
            and not _patch_touches(patch, "meta.status")
        ):
            cur_status = str(doc.meta.get("status") or "").strip().lower()
            if cur_status in {"planned", "draft"}:
                warnings.append(
                    f"{target_id}: summary claims active graduation while meta.status is '{cur_status}' (consider delta patch.set_status)"
                )
    return warnings


def _plan_modified(
    kernel: Kernel,
    change: Change,
    slug: str,
    today: str,
    *,
    decision_ids: list[str] | None = None,
) -> tuple[list[str], list[tuple[Path, str]]]:
    """Planned live-file edits. Does not write. Leaves unrelated lines alone."""
    problems: list[str] = []
    working: dict[Path, str] = {}
    bumped_paths: dict[Path, str] = {}
    order: list[Path] = []

    def _get_text(path: Path) -> str:
        if path in working:
            return working[path]
        return path.read_text(encoding="utf-8")

    def _set_text(path: Path, text: str) -> None:
        if path not in working:
            order.append(path)
        working[path] = text

    def _ensure_bumped(path: Path, text: str, target_id: str) -> tuple[str | None, str | None]:
        if path in bumped_paths:
            return text, bumped_paths[path]
        current = _meta_scalar(text, "version")
        if current is None:
            problems.append(f"missing meta.version: {target_id}")
            return None, None
        new_ver = _bump_patch(current)
        bumped = _replace_meta_scalar(text, "version", new_ver)
        if bumped is None:
            problems.append(f"missing meta.version: {target_id}")
            return None, None
        stamped = _replace_meta_scalar(bumped, "last_updated", today)
        if stamped is not None:
            bumped = stamped
        bumped_paths[path] = new_ver
        return bumped, new_ver

    promise_set = {str(p).strip() for p in change.promise_ids if str(p).strip()}
    modify_groups: dict[str, list[dict[str, Any]]] = {}
    modify_order: list[str] = []
    other_ops: list[dict[str, Any]] = []
    for entry in _iter_delta_ops(change):
        op = entry["op"]
        row = entry["row"]
        spec_id = str(row.get("id") or "").strip()
        if op == "modify":
            if not spec_id:
                continue
            target_id = _rename_target(change, spec_id)
            if target_id not in modify_groups:
                modify_groups[target_id] = []
                modify_order.append(target_id)
            modify_groups[target_id].append({"spec_id": spec_id, "row": row})
        else:
            other_ops.append(entry)

    for entry in other_ops:
        op = entry["op"]
        row = entry["row"]
        spec_id = str(row.get("id") or "").strip()
        if not spec_id:
            continue
        target_id = _rename_target(change, spec_id)
        doc = kernel.by_id.get(target_id)
        if doc is None:
            problems.append(f"not found: {target_id}")
            continue
        text = _get_text(doc.path)
        loaded = yaml.safe_load(text)
        if not isinstance(loaded, dict):
            problems.append(f"not a mapping: {target_id}")
            continue

        if op == "replace":
            match_text = str(row.get("match") or row.get("old") or row.get("target") or "").strip()
            new_text = str(row.get("summary") or row.get("new") or row.get("with") or "").strip()
            if not match_text:
                problems.append(f"replace missing match clause: {target_id}")
                continue
            if not new_text:
                problems.append(f"replace missing replacement summary: {target_id}")
                continue
            expected = _promoted_summary(new_text)
            need_changelog = not _changelog_has(loaded, slug, expected)
            updated, replaced_ok = _replace_responsibility(text, match_text, new_text)
            if not replaced_ok:
                resp = loaded.get("responsibilities")
                already_present = isinstance(resp, list) and new_text in resp
                if not already_present:
                    problems.append(f"replace target not found on {target_id}: {match_text}")
                    continue
                if not need_changelog:
                    continue
                updated = text
            text = updated
            if need_changelog:
                bumped, _ = _ensure_bumped(doc.path, text, target_id)
                if bumped is None:
                    continue
                text = _prepend_changelog(
                    bumped, today, slug, expected, decision_ids=decision_ids
                )
            _set_text(doc.path, text)
            continue

        if op == "retire":
            successor = str(row.get("successor") or row.get("replaced_by") or "").strip()
            summary = str(row.get("summary") or "").strip()
            if successor and successor not in kernel.by_id:
                problems.append(f"retire successor not found: {successor}")
                continue
            default_summary = (
                f"Retired in favor of {successor}" if successor else f"Retired {target_id}"
            )
            expected = _promoted_summary(summary or default_summary)
            need_changelog = not _changelog_has(loaded, slug, expected)
            cur_status = str(dig(loaded, "meta", "status") or "").strip().lower()
            cur_replaced_by = str(dig(loaded, "meta", "replaced_by") or "").strip()
            desired_status = "deprecated" if successor else "archived"
            need_status = cur_status != desired_status or (
                bool(successor) and cur_replaced_by != successor
            )
            if not need_changelog and not need_status:
                continue
            bumped, new_ver = _ensure_bumped(doc.path, text, target_id)
            if bumped is None or new_ver is None:
                continue
            text = bumped
            if need_changelog:
                text = _prepend_changelog(
                    text, today, slug, expected, decision_ids=decision_ids
                )
            if successor:
                text = _set_meta_scalar(text, "status", "deprecated")
                text = _set_meta_scalar(text, "deprecated_in", new_ver)
                text = _set_meta_scalar(text, "replaced_by", successor)
            else:
                text = _set_meta_scalar(text, "status", "archived")
            _set_text(doc.path, text)
            continue

        problems.append(f"invalid delta op '{op}' on {target_id}")

    for target_id in modify_order:
        group_items = modify_groups[target_id]
        doc = kernel.by_id.get(target_id)
        if doc is None:
            problems.append(f"not found: {target_id}")
            continue
        text = _get_text(doc.path)
        loaded = yaml.safe_load(text)
        if not isinstance(loaded, dict):
            problems.append(f"not a mapping: {target_id}")
            continue

        unique_summaries: list[str] = []
        patches: list[dict[str, Any]] = []
        combined_write_targets: list[tuple[str, tuple[str, ...], str]] = []
        group_failed = False

        for item in group_items:
            raw_spec_id = item["spec_id"]
            row = item["row"]
            summary = str(row.get("summary") or "").strip()
            if summary and summary not in unique_summaries:
                unique_summaries.append(summary)
            if "patch" in row and row.get("patch") is not None:
                if raw_spec_id not in promise_set and target_id not in promise_set:
                    problems.append(
                        f"patch target '{target_id}' is not declared in proposal.promise_ids"
                    )
                    group_failed = True
                    continue
                patch_probs, write_targets = _collect_patch_write_targets(row.get("patch"), target_id)
                if patch_probs:
                    problems.extend(patch_probs)
                    group_failed = True
                    continue
                combined_write_targets.extend(write_targets)
                patches.append(dict(row["patch"]))

        overlap_probs = _find_patch_write_overlaps(combined_write_targets, target_id)
        if overlap_probs:
            problems.extend(overlap_probs)
            group_failed = True
        if group_failed:
            continue

        combined_summary = "; ".join(unique_summaries)
        expected = _promoted_summary(combined_summary)
        need_changelog = not _changelog_has(loaded, slug, expected)
        resp = loaded.get("responsibilities")
        missing_resps = [
            s for s in unique_summaries if isinstance(resp, list) and s not in resp
        ]
        need_resp = bool(missing_resps)
        patches_needed = [p for p in patches if _patch_needs_apply(loaded, p)]
        if not need_changelog and not need_resp and not patches_needed:
            continue
        if need_changelog:
            bumped, _ = _ensure_bumped(doc.path, text, target_id)
            if bumped is None:
                continue
            text = _prepend_changelog(
                bumped, today, slug, expected, decision_ids=decision_ids
            )
        for rs in missing_resps:
            text = _append_responsibility(text, rs)
        if patches_needed:
            has_nested_ops = any(
                bool(p.get("set") or p.get("append") or p.get("remove")) for p in patches_needed
            )
            if not has_nested_ops:
                for p in patches_needed:
                    if "set_status" in p:
                        text = _set_meta_scalar(text, "status", str(p["set_status"]).strip())
            else:
                parsed_doc = yaml.safe_load(text)
                if not isinstance(parsed_doc, dict):
                    problems.append(f"not a mapping after edits: {target_id}")
                    continue
                for p in patches_needed:
                    patch_err = _apply_delta_patch(parsed_doc, p, target_id)
                    if patch_err:
                        problems.extend(patch_err)
                        group_failed = True
                        break
                if group_failed:
                    continue
                text = yaml.safe_dump(parsed_doc, sort_keys=False, allow_unicode=True)
        _set_text(doc.path, text)

    pending = [(path, working[path]) for path in order]
    for path, planned_text in pending:
        try:
            parsed = yaml.safe_load(planned_text)
        except yaml.YAMLError as exc:
            problems.append(f"planned YAML invalid for {path.name}: {exc}")
            continue
        if not isinstance(parsed, dict):
            problems.append(f"planned YAML not a mapping for {path.name}")
    return problems, pending


def _promote_preflight(kernel: Kernel, change: Change) -> list[str]:
    problems: list[str] = []
    for row in _delta_rows(change, "ADDED"):
        spec_id = str(row.get("id") or "").strip()
        if spec_id and spec_id not in kernel.by_id:
            problems.append(f"missing live file: {spec_id}")
    for row in _delta_rows(change, "RENAMED"):
        src = str(row.get("from") or "").strip()
        dest = str(row.get("to") or "").strip()
        if src and src in kernel.by_id:
            problems.append(f"renamed source still live: {src}")
        if dest and dest not in kernel.by_id:
            problems.append(f"renamed target missing: {dest}")
    for row in _delta_rows(change, "REMOVED"):
        spec_id = str(row.get("id") or row.get("from") or "").strip()
        if spec_id and spec_id in kernel.by_id:
            problems.append(f"removed id still live: {spec_id}")
    return problems


def packet_inconsistencies(kernel: Kernel, change: Change, slug: str) -> list[str]:
    """Archive exists, but the live graph does not match that packet."""
    problems = _promote_preflight(kernel, change)
    for entry in _iter_delta_ops(change):
        op = entry["op"]
        row = entry["row"]
        spec_id = str(row.get("id") or "").strip()
        if not spec_id:
            continue
        target_id = _rename_target(change, spec_id)
        doc = kernel.by_id.get(target_id)
        if doc is None:
            problems.append(f"not found: {target_id}")
            continue
        loaded = yaml.safe_load(doc.path.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            problems.append(f"not a mapping: {target_id}")
            continue
        if op == "replace":
            match_text = str(row.get("match") or row.get("old") or row.get("target") or "").strip()
            new_text = str(row.get("summary") or row.get("new") or row.get("with") or "").strip()
            expected = _promoted_summary(new_text)
            if not _changelog_has(loaded, slug, expected):
                problems.append(f"live spec missing promoted summary: {target_id}")
            resp = loaded.get("responsibilities")
            if new_text and isinstance(resp, list) and new_text not in resp:
                problems.append(f"live responsibilities missing replacement: {target_id}")
            if (
                match_text
                and match_text != new_text
                and isinstance(resp, list)
                and any(_normalize_clause(str(item)) == _normalize_clause(match_text) for item in resp)
            ):
                problems.append(f"live responsibilities still contain replaced clause: {target_id}")
            continue
        if op == "retire":
            successor = str(row.get("successor") or row.get("replaced_by") or "").strip()
            if bit_of(doc) != "replaced":
                problems.append(f"retired spec is not replaced: {target_id}")
            if successor and str(dig(loaded, "meta", "replaced_by") or "").strip() != successor:
                problems.append(f"retired spec missing replaced_by {successor}: {target_id}")
            continue
        summary = str(row.get("summary") or "").strip()
        expected = _promoted_summary(summary)
        if not _changelog_has(loaded, slug, expected):
            problems.append(f"live spec missing promoted summary: {target_id}")
        resp = loaded.get("responsibilities")
        if summary and isinstance(resp, list) and summary not in resp:
            problems.append(f"live responsibilities missing summary: {target_id}")
        patch = row.get("patch")
        if patch is not None:
            patch_problems = _validate_delta_patch(patch, target_id)
            if patch_problems:
                problems.extend(patch_problems)
            elif isinstance(patch, dict):
                problems.extend(_verify_patch_applied(loaded, patch, target_id))
    return problems


def merge_governance_policy(change: Change) -> dict[str, Any]:
    """Inspect proposal.yaml merge governance policy (promote | deferred | no_spec_impact)."""
    data = change.data if isinstance(change.data, dict) else {}
    raw_policy = str(data.get("merge_policy") or "").strip().lower()
    if not raw_policy and isinstance(data.get("governance"), dict):
        raw_policy = str(data["governance"].get("policy") or "").strip().lower()
    if not raw_policy and change.kind.strip().lower() == "no_spec_impact":
        raw_policy = "no_spec_impact"
    if (
        not raw_policy
        and change.status.strip().lower() == "deferred"
        and isinstance(data.get("deferred"), dict)
    ):
        raw_policy = "deferred"
    if raw_policy == "deferred":
        deferred = data.get("deferred") if isinstance(data.get("deferred"), dict) else {}
        reason = str(deferred.get("reason") or data.get("reason") or "").strip()
        owner = str(deferred.get("owner") or data.get("owner") or "").strip()
        due = str(deferred.get("due") or data.get("due") or "").strip()
        trigger = str(deferred.get("trigger") or data.get("trigger") or "").strip()
        missing: list[str] = []
        if not reason:
            missing.append("reason")
        if not owner:
            missing.append("owner")
        if not (due or trigger):
            missing.append("due_or_trigger")
        return {
            "policy": "deferred",
            "valid": not missing,
            "reason": reason,
            "owner": owner,
            "due": due,
            "trigger": trigger,
            "missing": missing,
        }
    if raw_policy == "no_spec_impact":
        nsi = data.get("no_spec_impact") if isinstance(data.get("no_spec_impact"), dict) else {}
        reason = str(nsi.get("reason") or data.get("reason") or data.get("why") or "").strip()
        missing = [] if reason else ["reason"]
        return {
            "policy": "no_spec_impact",
            "valid": not missing,
            "reason": reason,
            "owner": "",
            "due": "",
            "trigger": "",
            "missing": missing,
        }
    return {
        "policy": raw_policy or "promote",
        "valid": True,
        "reason": "",
        "owner": "",
        "due": "",
        "trigger": "",
        "missing": [],
    }


def _change_touched_targets(change: Change) -> dict[str, set[str]]:
    """Map each spec_id touched by a change packet to normalized clause/summary hints."""
    touched: dict[str, set[str]] = {}

    def _add(spec_id: str, clause: str = "") -> None:
        sid = spec_id.strip()
        if not sid:
            return
        bucket = touched.setdefault(sid, set())
        if clause.strip():
            bucket.add(_normalize_clause(clause))

    for pid in change.promise_ids:
        _add(pid)
    for row in _delta_rows(change, "ADDED"):
        _add(str(row.get("id") or ""))
    for row in _delta_rows(change, "REMOVED"):
        _add(str(row.get("id") or row.get("from") or ""))
    for row in _delta_rows(change, "RENAMED"):
        _add(str(row.get("from") or ""))
        _add(str(row.get("to") or ""))
    for entry in _iter_delta_ops(change):
        row = entry["row"]
        sid = str(row.get("id") or "").strip()
        if not sid:
            continue
        _add(sid)
        for key in ("match", "old", "target", "summary", "new", "with"):
            val = str(row.get(key) or "").strip()
            if val:
                _add(sid, val)
    return touched


def _detect_promote_conflicts(
    kernel: Kernel, change: Change, name: str
) -> list[dict[str, Any]]:
    """Detect semantic overlap with any other open change touching the same spec/responsibility."""
    mine = _change_touched_targets(change)
    conflicts: list[dict[str, Any]] = []
    for other in kernel.changes:
        if not other.open or other.path.name == name:
            continue
        theirs = _change_touched_targets(other)
        for spec_id in sorted(set(mine) & set(theirs)):
            clause_overlap = sorted(mine[spec_id] & theirs[spec_id])
            if clause_overlap:
                reason = (
                    f"open change '{other.path.name}' also targets '{spec_id}' "
                    f"(overlapping responsibility/clause)"
                )
            else:
                reason = f"open change '{other.path.name}' also touches '{spec_id}'"
            conflicts.append(
                {
                    "other_change": other.path.name,
                    "spec_id": spec_id,
                    "reason": reason,
                }
            )
    return conflicts


def _build_unified_diffs(
    spec_root: Path,
    pending: list[tuple[Path, str]],
    proposal_path: Path | None = None,
    proposal_text: str = "",
) -> list[dict[str, str]]:
    base_dir = spec_root.parent
    items = list(pending)
    if proposal_path is not None and proposal_text:
        items.append((proposal_path, proposal_text))
    diffs: list[dict[str, str]] = []
    for path, new_text in items:
        old_text = path.read_text(encoding="utf-8") if path.is_file() else ""
        try:
            rel = str(path.relative_to(base_dir))
        except ValueError:
            rel = str(path)
        diff_lines = list(
            difflib.unified_diff(
                old_text.splitlines(keepends=True),
                new_text.splitlines(keepends=True),
                fromfile=f"a/{rel}",
                tofile=f"b/{rel}",
            )
        )
        diffs.append({"path": rel, "diff": "".join(diff_lines)})
    return diffs


def _validate_problems(spec_root: Path) -> list[str]:
    report = validate(spec_root)
    return [finding.format() for finding in report.errors]


def promote_change(
    kernel: Kernel,
    slug: str,
    *,
    today: str | None = None,
    dry_run: bool = False,
    repo: Path | None = None,
    record: bool = False,
    pr: str = "",
) -> dict[str, Any]:
    """Apply an OPEN change into live YAML, archive it, and validate.

    With dry_run=True, preview exact live-YAML diffs, check cross-change overlap
    and evidence.json staleness, and write zero files.

    MIXED, PARTIAL, and MISSING write nothing. PROMOTED is a no-op only when
    the live specs still match the archived packet and validation passes.
    """
    name = (slug or "").strip()
    state, change = resolve_change(kernel, name)
    if state == CHANGE_MISSING or not name:
        return {
            "ok": False,
            "state": CHANGE_MISSING,
            "slug": name,
            "dry_run": dry_run,
            "diffs": [],
            "conflicts": [],
            "stale_evidence": {"exists": False, "stale": False, "stale_reasons": []},
            "problems": [f"unknown change: {name}"],
        }
    if state == CHANGE_MIXED:
        return {
            "ok": False,
            "state": CHANGE_MIXED,
            "slug": name,
            "dry_run": dry_run,
            "diffs": [],
            "conflicts": [],
            "stale_evidence": {"exists": False, "stale": False, "stale_reasons": []},
            "problems": [f"mixed change: {name}"],
        }
    if state == CHANGE_PROMOTED:
        assert change is not None
        problems = packet_inconsistencies(kernel, change, name)
        if problems:
            return {
                "ok": False,
                "state": CHANGE_PARTIAL,
                "slug": name,
                "dry_run": dry_run,
                "diffs": [],
                "conflicts": [],
                "stale_evidence": {"exists": False, "stale": False, "stale_reasons": []},
                "problems": problems,
            }
        problems = _validate_problems(kernel.spec_root)
        if problems:
            return {
                "ok": False,
                "state": CHANGE_PROMOTED,
                "slug": name,
                "dry_run": dry_run,
                "diffs": [],
                "conflicts": [],
                "stale_evidence": {"exists": False, "stale": False, "stale_reasons": []},
                "problems": problems,
            }
        return {
            "ok": True,
            "state": CHANGE_PROMOTED,
            "slug": name,
            "noop": True,
            "dry_run": dry_run,
            "diffs": [],
            "conflicts": [],
            "stale_evidence": {"exists": False, "stale": False, "stale_reasons": []},
            "problems": [],
        }
    assert change is not None
    dest = kernel.spec_root / "changes" / "_archive" / name
    if dest.exists():
        return {
            "ok": False,
            "state": CHANGE_MIXED,
            "slug": name,
            "dry_run": dry_run,
            "diffs": [],
            "conflicts": [],
            "stale_evidence": {"exists": False, "stale": False, "stale_reasons": []},
            "problems": [f"mixed change: {name}"],
        }
    problems = _promote_preflight(kernel, change)
    stamp = today or date.today().isoformat()
    decision_meta = _read_decision_meta(change)
    decision_ids = list(decision_meta.get("decision_ids") or [])
    promote_warnings: list[str] = []
    if decision_meta.get("exists") and decision_meta.get("status") in {"open", "proposed"}:
        dec_st = decision_meta["status"]
        qualifier = "legacy change-decision status; " if dec_st == "open" else ""
        promote_warnings.append(
            f"decision.md status is '{dec_st}' ({qualifier}expected 'decided' before promote)"
        )
    promote_warnings.extend(_promote_structural_drift_warnings(kernel, change))
    evidence_meta = _read_evidence_summary(change)
    if evidence_meta.get("bound_checks_passed"):
        patched_status_ids: set[str] = set()
        for entry in _iter_delta_ops(change):
            if entry["op"] == "modify":
                p = entry["row"].get("patch") if isinstance(entry["row"].get("patch"), dict) else {}
                raw_eid = str(entry["row"].get("id") or "").strip()
                if raw_eid and _patch_touches(p, "meta.status"):
                    patched_status_ids.add(_rename_target(change, raw_eid))
        for tid in _change_touched_ids(change):
            doc = kernel.by_id.get(tid)
            if (
                doc is not None
                and doc.level == "capability"
                and str(doc.meta.get("status") or "").strip().lower() == "planned"
                and tid not in patched_status_ids
                and not any(w.startswith(f"{tid}: ") for w in promote_warnings)
            ):
                promote_warnings.append(
                    f"{tid}: bound checks passed while meta.status is 'planned' (add patch: {{set_status: active}} in delta.yaml to graduate)"
                )
    plan_problems, pending = _plan_modified(
        kernel, change, name, stamp, decision_ids=decision_ids
    )
    problems.extend(plan_problems)
    conflicts = _detect_promote_conflicts(kernel, change, name)
    repo_root = (repo or kernel.spec_root.parent).resolve()
    staleness = check_evidence_staleness(kernel, change, repo=repo_root)
    if staleness.get("exists") and staleness.get("stale"):
        reasons = ", ".join(staleness.get("stale_reasons") or ["stale"])
        problems.append(f"stale evidence.json: {reasons}")
    proposal = change.path / "proposal.yaml"
    proposal_text = ""
    if proposal.is_file():
        raw_proposal = proposal.read_text(encoding="utf-8")
        opened_fallback = ""
        if not re.search(r"(?m)^opened:", raw_proposal):
            opened_fallback = _git_file_added_date(proposal) or stamp
        proposal_text = _mark_promoted(
            raw_proposal,
            promoted_at=stamp,
            pr=(pr or "").strip(),
            opened_fallback=opened_fallback,
        )
    pre_lifecycle = _change_lifecycle_snapshot(kernel, change)
    pre_snapshot: dict[str, Any] | None = None
    if not dry_run:
        pre_snapshot = _build_promotion_snapshot(
            kernel, change, stamp=stamp, config_dir=repo_root
        )
    if dry_run:
        diffs = _build_unified_diffs(kernel.spec_root, pending, proposal, proposal_text)
        return {
            "ok": not problems and not conflicts,
            "state": CHANGE_OPEN,
            "slug": name,
            "dry_run": True,
            "diffs": diffs,
            "conflicts": conflicts,
            "warnings": promote_warnings,
            "stale_evidence": staleness,
            "lifecycle": pre_lifecycle,
            "problems": problems,
        }
    if problems or conflicts:
        return {
            "ok": False,
            "state": CHANGE_OPEN,
            "slug": name,
            "dry_run": False,
            "diffs": [],
            "conflicts": conflicts,
            "warnings": promote_warnings,
            "stale_evidence": staleness,
            "lifecycle": pre_lifecycle,
            "problems": problems,
        }
    snapshots: list[tuple[Path, str | None]] = [
        (path, path.read_text(encoding="utf-8") if path.exists() else None)
        for path, _ in pending
    ]
    if proposal_text:
        snapshots.append(
            (proposal, proposal.read_text(encoding="utf-8") if proposal.exists() else None)
        )
    snapshot_file = dest / PROMOTION_SNAPSHOT_FILENAME
    snapshot_written = False
    try:
        for path, text in pending:
            path.write_text(text, encoding="utf-8")
        if proposal_text:
            proposal.write_text(proposal_text, encoding="utf-8")
        archive_root = dest.parent
        archive_root.mkdir(parents=True, exist_ok=True)
        shutil.move(str(change.path), str(dest))
        if pre_snapshot is not None:
            snapshot_file.write_text(
                json.dumps(pre_snapshot, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            snapshot_written = True
    except OSError as exc:
        if snapshot_written and snapshot_file.exists():
            try:
                snapshot_file.unlink()
            except OSError:
                pass
        if dest.exists() and not change.path.exists():
            shutil.move(str(dest), str(change.path))
        for path, orig_text in snapshots:
            if orig_text is None:
                if path.exists():
                    path.unlink()
            else:
                path.write_text(orig_text, encoding="utf-8")
        return {
            "ok": False,
            "state": CHANGE_OPEN,
            "slug": name,
            "noop": False,
            "dry_run": False,
            "diffs": [],
            "conflicts": [],
            "warnings": promote_warnings,
            "stale_evidence": staleness,
            "lifecycle": pre_lifecycle,
            "problems": [f"promote write error: {exc}"],
        }
    problems = _validate_problems(kernel.spec_root)
    if problems:
        if snapshot_written and snapshot_file.exists():
            try:
                snapshot_file.unlink()
            except OSError:
                pass
        if dest.exists() and not change.path.exists():
            shutil.move(str(dest), str(change.path))
        for path, orig_text in snapshots:
            if orig_text is None:
                if path.exists():
                    path.unlink()
            else:
                path.write_text(orig_text, encoding="utf-8")
        return {
            "ok": False,
            "state": CHANGE_OPEN,
            "slug": name,
            "noop": False,
            "dry_run": False,
            "diffs": [],
            "conflicts": [],
            "warnings": promote_warnings,
            "stale_evidence": staleness,
            "lifecycle": pre_lifecycle,
            "problems": problems,
        }
    reloaded = load_kernel(kernel.spec_root)
    _, archived_change = resolve_change(reloaded, name)
    post_change = archived_change or change
    post_lifecycle = _change_lifecycle_snapshot(reloaded, post_change)
    evidence_manifest_path = ""
    if record:
        manifest_file = dest / "evidence.json"
        existing: dict[str, Any] = {}
        if manifest_file.is_file():
            try:
                loaded_ev = json.loads(manifest_file.read_text(encoding="utf-8"))
                if isinstance(loaded_ev, dict):
                    existing = loaded_ev
            except (OSError, json.JSONDecodeError):
                existing = {}
        timestamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        sources = sorted(
            {
                *(str(s).strip() for s in (existing.get("sources_present") or []) if str(s).strip()),
                "promote",
            }
        )
        manifest_payload: dict[str, Any] = {
            **existing,
            "schema": "specplane-evidence/v1",
            "change_id": name,
            "promoted_at": stamp,
            "timestamp": timestamp,
            "spec_revision": _spec_revision_fingerprint(reloaded, post_change),
            "commit_sha": _git_revision(repo_root),
            "lifecycle": post_lifecycle,
            "sources_present": sources,
            "stale": False,
            "stale_reasons": [],
        }
        try:
            manifest_file.write_text(
                json.dumps(manifest_payload, indent=2) + "\n", encoding="utf-8"
            )
            evidence_manifest_path = manifest_file.as_posix()
        except OSError:
            evidence_manifest_path = ""
    return {
        "ok": True,
        "state": CHANGE_PROMOTED,
        "slug": name,
        "noop": False,
        "dry_run": False,
        "diffs": [],
        "conflicts": [],
        "warnings": promote_warnings,
        "stale_evidence": staleness,
        "lifecycle": post_lifecycle,
        "evidence_manifest_path": evidence_manifest_path,
        "problems": [],
    }


def format_promote(payload: dict[str, Any]) -> str:
    lines = ["promote", f"state: {payload.get('state') or ''}", f"slug: {payload.get('slug') or ''}"]
    if payload.get("dry_run"):
        lines.append("dry_run: true")
    if payload.get("noop"):
        lines.append("noop: true")
    lc = payload.get("lifecycle")
    if isinstance(lc, dict) and lc:
        lines.append(
            f"lifecycle: bit={lc.get('bit') or 'live'}, "
            f"acceptance={lc.get('acceptance') or 'accepted'}, "
            f"activation={lc.get('activation') or 'on'}"
        )
        if lc.get("merged_dark"):
            lines.append("merged_dark: true")
    if payload.get("evidence_manifest_path"):
        lines.append(f"evidence_manifest: {payload['evidence_manifest_path']}")
    staleness = payload.get("stale_evidence") or {}
    if isinstance(staleness, dict) and staleness.get("exists") and staleness.get("stale"):
        reasons = ", ".join(staleness.get("stale_reasons") or ["stale"])
        lines.append(f"stale_evidence: {reasons}")
    warnings = payload.get("warnings") or []
    if warnings:
        lines.append("warnings:")
        for item in warnings:
            lines.append(f"  - {item}")
    conflicts = payload.get("conflicts") or []
    if conflicts:
        lines.append("conflicts:")
        for item in conflicts:
            lines.append(
                f"  - {item.get('spec_id')}: {item.get('reason')} (other={item.get('other_change')})"
            )
    diffs = payload.get("diffs") or []
    if diffs:
        lines.append("diffs:")
        for entry in diffs:
            lines.append(f"  - path: {entry.get('path')}")
            diff_text = str(entry.get("diff") or "").rstrip("\n")
            if diff_text:
                for diff_line in diff_text.splitlines():
                    lines.append(f"    {diff_line}")
    problems = payload.get("problems") or []
    if problems:
        lines.append("problems:")
        for item in problems:
            lines.append(f"  - {item}")
    return "\n".join(lines) + "\n"


def _format_slice(lines: list[str], label: str, fields: dict[str, Any]) -> None:
    lines.append(f"{label}:")
    lines.append(f"  id: {fields['id']}")
    if fields.get("path"):
        lines.append(f"  path: {fields['path']}")
    if fields.get("purpose"):
        lines.append(f"  purpose: {fields['purpose']}")
    for key in (
        "responsibilities",
        "implements",
        "realized_by_components",
        "realized_by_containers",
        "uses",
        "depends_on",
        "depended_on_by",
    ):
        values = fields.get(key) or []
        if values:
            lines.append(f"  {key}:")
            for item in values:
                lines.append(f"    - {item}")
    constraints = fields.get("constraints") or {}
    if constraints:
        lines.append("  constraints:")
        for key in CONSTRAINT_LIST_KEYS:
            values = constraints.get(key) or []
            if not values:
                continue
            lines.append(f"    {key}:")
            for item in values:
                lines.append(f"      - {item}")
    diagrams = fields.get("diagrams") or []
    if diagrams:
        lines.append("  diagrams:")
        for diagram in diagrams:
            dtype = str(diagram.get("type") or "").strip() or "diagram"
            title = str(diagram.get("title") or "").strip()
            head = f"{dtype} — {title}" if title else dtype
            lines.append(f"    - {head}")
            mermaid = str(diagram.get("mermaid") or "")
            if mermaid:
                lines.append("      mermaid: |")
                for line in mermaid.splitlines():
                    lines.append(f"        {line}")


def _format_brief(lines: list[str], live: dict[str, Any], item: dict[str, Any]) -> None:
    """One open change applied onto the live slice. The live file is not rewritten."""
    lines.append("brief:")
    lines.append("  label: in-flight")
    lines.append(f"  change: {item.get('id') or ''}")
    lines.append("  accepted: false")
    purpose = str(live.get("purpose") or "")
    if purpose:
        lines.append(f"  purpose: {purpose}")
    for responsibility in live.get("responsibilities") or []:
        lines.append(f"  - {responsibility}")
    constraints = live.get("constraints") or {}
    for key in CONSTRAINT_LIST_KEYS:
        for value in constraints.get(key) or []:
            lines.append(f"  constraint.{key}: {value}")
    lines.append("  applied:")
    statements = item.get("statements") or []
    if not statements:
        lines.append("    (no delta summary)")
    for statement in statements:
        lines.append(f"    {statement}")


HISTORY_MODES = ("recent", "all", "none")
DEFAULT_HISTORY_LIMIT = 3
RECENT_SUMMARY_MAX_CHARS = 180


def _validate_history_mode(mode: str | None) -> str:
    value = (mode or "").strip().lower() or "recent"
    if value not in HISTORY_MODES:
        raise ValueError(f"history must be one of: {', '.join(HISTORY_MODES)}")
    return value


def _compact_summary(text: str, limit: int = RECENT_SUMMARY_MAX_CHARS) -> str:
    clean = " ".join(str(text or "").split())
    if len(clean) <= limit:
        return clean
    return clean[: max(1, limit - 1)].rstrip() + "…"


def _format_history_section(
    lines: list[str],
    history: list[dict[str, Any]],
    *,
    mode: str = "recent",
    limit: int = DEFAULT_HISTORY_LIMIT,
    spec_id_hint: str = "",
    include_touched_in_all: bool = True,
) -> None:
    if mode == "none":
        return
    lines.append("history:")
    if not history:
        lines.append("  (none)")
        return
    rows = history if mode == "all" else history[:limit]
    omitted = 0 if mode == "all" else max(0, len(history) - len(rows))
    for row in rows:
        lines.append(f"  - change: {row.get('change_id') or ''}")
        lines.append(f"    lifecycle: {row.get('lifecycle') or ''}")
        if row.get("opened"):
            lines.append(f"    opened: {row.get('opened')}")
        if row.get("decision_status"):
            lines.append(f"    decision_status: {row.get('decision_status')}")
        summary = str(row.get("summary") or "").strip()
        if summary:
            rendered = summary if mode == "all" else _compact_summary(summary)
            lines.append(f"    summary: {rendered}")
        if mode == "all" and include_touched_in_all:
            touched = row.get("touched_ids") or []
            if touched:
                lines.append("    touched_ids:")
                for item in touched:
                    lines.append(f"      - {item}")
        if row.get("decision_ref"):
            lines.append(f"    decision: {row.get('decision_ref')}")
        if row.get("evidence_ref"):
            lines.append(f"    evidence: {row.get('evidence_ref')}")
        warnings = row.get("decision_warnings") or []
        if warnings:
            lines.append("    decision_warnings:")
            for item in warnings:
                lines.append(f"      - {item}")
    if omitted > 0:
        cmd_hint = (
            f"specplane history --spec-id {spec_id_hint}"
            if spec_id_hint
            else "specplane history"
        )
        lines.append(
            f"  (+{omitted} older change(s) omitted — pass --history all or run {cmd_hint})"
        )


def format_retrieve(payload: dict[str, Any], *, history_mode: str = "recent") -> str:
    mode = _validate_history_mode(history_mode)
    lines = [f"retrieve {payload['id']}", f"bit: {payload['bit']}"]
    acceptance = str(payload.get("acceptance") or "accepted")
    activation = str(payload.get("activation") or "on")
    if payload.get("acceptance_explicit") or acceptance != "accepted":
        lines.append(f"acceptance: {acceptance}")
    if payload.get("activation_explicit") or activation != "on":
        lines.append(f"activation: {activation}")
    if payload.get("merged_dark"):
        lines.append("merged_dark: true")
    review_state = str(payload.get("review_state") or "")
    if review_state:
        lines.append(f"review_state: {review_state}")
    status = str(payload.get("status") or "")
    if status:
        lines.append(f"status: {status}")
    live = payload.get("live")
    in_flight = payload.get("in_flight") or []
    if live and payload["bit"] != "inferred" and len(in_flight) == 1:
        _format_brief(lines, live, in_flight[0])
    if live and payload["bit"] != "inferred":
        _format_slice(lines, "live", live)
    declared = payload.get("declared")
    if declared and payload["bit"] == "inferred":
        _format_slice(lines, "declared", declared)
    replaced = payload.get("replaced") or []
    if replaced:
        lines.append("replaced:")
        for item in replaced:
            lines.append(f"  - {item}")
    in_flight = payload.get("in_flight") or []
    if in_flight:
        lines.append("in-flight:")
        for item in in_flight:
            kind = item.get("kind") or ""
            suffix = f" ({kind})" if kind else ""
            lines.append(f"  - {item['id']}{suffix}")
        names = ", ".join(str(item.get("id") or "") for item in in_flight if item.get("id"))
        lines.append(f"implementation context: {names}")
        lines.append("canonical synchronization: pending")
        lines.append("active change:")
        for item in in_flight:
            kind = item.get("kind") or ""
            lines.append(f"  - {item['id']} ({kind})".rstrip())
            statements = item.get("statements") or []
            if not statements:
                lines.append("    (no delta summary)")
            for statement in statements:
                lines.append(f"    {statement}")
        readiness = str(payload.get("readiness") or "")
        if readiness:
            lines.append("readiness: warning")
            lines.append(f"  {readiness}")
        if ", " in names:
            follow = (
                "Those changes are still open. "
                "Keep working in those folders, or promote them so retrieve shows one live graph."
            )
        else:
            follow = (
                "The brief is the open change applied to the live slice. It is not accepted."
            )
        receipt = f"SpecPlane · retrieve — implementation context is {names}. {follow}"
        if readiness:
            receipt += " Readiness warning: no implementation relationships are declared."
        lines.append(receipt)
    else:
        lines.append("in-flight: (none)")
    decisions = payload.get("decisions") or []
    if decisions:
        lines.append("decisions:")
        for dec in decisions:
            st = dec.get("status") or ""
            st_part = f" [{st}]" if st else ""
            lines.append(f"  - {dec.get('id') or ''}{st_part}: {dec.get('summary') or ''}")
    _format_history_section(
        lines,
        payload.get("history") or [],
        mode=mode,
        spec_id_hint=str(payload.get("id") or ""),
        include_touched_in_all=True,
    )
    return "\n".join(lines) + "\n"


_SPEC_ID_PREFIXES = ("capability.", "foundation.", "system.", "container.", "component.")


def looks_like_spec_id(text: str) -> bool:
    if "/" in text or "\\" in text:
        return False
    return text.startswith(_SPEC_ID_PREFIXES)


def _context_sensors(spec_id: str, changes: list[Change]) -> list[dict[str, str]]:
    rows: list[dict[str, Any]] = []
    for change in changes:
        for sensor in success_sensors(change):
            promise = str(sensor.get("promise") or "").strip()
            if promise and promise != spec_id:
                continue
            rows.append(
                {
                    "change": change.change_id,
                    "id": str(sensor.get("id") or ""),
                    "must": str(sensor.get("must") or ""),
                    "evidence": str(sensor.get("evidence") or "none"),
                    "status": "UNVERIFIED",
                    "criteria": list(sensor.get("criteria") or []),
                }
            )
    return rows


def _context_body(kernel: Kernel, spec_id: str, change_slug: str | None) -> dict[str, Any] | None:
    payload = retrieve(kernel, spec_id)
    if payload is None:
        return None
    doc = kernel.by_id[spec_id]
    in_flight = list(payload.get("in_flight") or [])
    missing = ""
    if change_slug:
        known = any(change.change_id == change_slug for change in kernel.changes)
        if not known:
            missing = change_slug
            in_flight = []
        else:
            in_flight = [item for item in in_flight if item.get("id") == change_slug]
    covering = [
        change
        for change in open_changes_for(kernel, spec_id)
        if not change_slug or change.change_id == change_slug
    ]
    live = payload.get("live") or payload.get("declared") or {}
    readiness = ""
    if payload.get("bit") == "live" and in_flight and is_phase1_shaped(doc):
        readiness = str(payload.get("readiness") or "")
    return {
        "id": spec_id,
        "bit": payload["bit"],
        "purpose": str(live.get("purpose") or ""),
        "responsibilities": list(live.get("responsibilities") or []),
        "constraints": live.get("constraints") or {},
        "implements": list(live.get("implements") or []),
        "realized_by_components": list(live.get("realized_by_components") or []),
        "in_flight": in_flight,
        "readiness": readiness,
        "sensors": _context_sensors(spec_id, covering),
        "decisions": payload.get("decisions") or [],
        "history": payload.get("history") or [],
        "named_change_missing": missing,
    }


def _implementation_lines(kernel: Kernel, body: dict[str, Any]) -> list[str]:
    if str(body.get("id") or "").startswith("component."):
        wanted = {str(body["id"])}
    else:
        wanted = set(body.get("realized_by_components") or [])
    lines: list[str] = []
    for spec_id, path in component_realization_paths(kernel):
        if spec_id in wanted:
            lines.append(f"{spec_id}: {path}")
    for spec_id, path in component_realization_shared_paths(kernel):
        if spec_id in wanted:
            lines.append(f"{spec_id}: {path} (shared)")
    return lines


def build_context(
    kernel: Kernel,
    target: str,
    change_slug: str | None = None,
    *,
    config_dir: Path | None = None,
) -> dict[str, Any]:
    """Task slice. A path with no realization.paths or shared_paths match stays unmapped."""
    text = target.strip()
    if looks_like_spec_id(text):
        body = _context_body(kernel, text, change_slug)
        if body is None:
            return {"target": text, "unknown": True, "unmapped": False, "bodies": []}
        result: dict[str, Any] = {"target": text, "unknown": False, "unmapped": False, "bodies": [body]}
        slugs = _open_slugs_for_context(kernel, [body], change_slug)
        if slugs:
            prompts = _review_prompts_for_slugs(kernel, slugs, config_dir=config_dir)
            if prompts:
                result["review_prompts"] = prompts
        return result
    rel = _norm_rel(text)
    matched = [
        spec_id
        for spec_id, declared in [
            *component_realization_paths(kernel),
            *component_realization_shared_paths(kernel),
        ]
        if _declared_matches(declared, rel)
    ]
    components = sorted(set(matched))
    if not components:
        return {"target": rel or text, "unknown": False, "unmapped": True, "bodies": []}
    bodies = [
        body
        for spec_id in components
        if (body := _context_body(kernel, spec_id, change_slug)) is not None
    ]
    result = {
        "target": rel or text,
        "unknown": False,
        "unmapped": False,
        "components": components,
        "bodies": bodies,
    }
    slugs = _open_slugs_for_context(kernel, bodies, change_slug)
    if slugs:
        prompts = _review_prompts_for_slugs(kernel, slugs, config_dir=config_dir)
        if prompts:
            result["review_prompts"] = prompts
    return result


def _format_context_body(lines: list[str], kernel: Kernel, body: dict[str, Any]) -> None:
    lines.append("specification:")
    lines.append(f"  id: {body.get('id') or ''}")
    lines.append(f"  bit: {body.get('bit') or ''}")
    purpose = str(body.get("purpose") or "")
    if purpose:
        lines.append(f"  purpose: {purpose}")
    for item in body.get("responsibilities") or []:
        lines.append(f"  - {item}")
    constraints = body.get("constraints") or {}
    for key in CONSTRAINT_LIST_KEYS:
        for item in constraints.get(key) or []:
            lines.append(f"  constraint.{key}: {item}")
    for item in body.get("implements") or []:
        lines.append(f"  implements: {item}")
    for item in body.get("realized_by_components") or []:
        lines.append(f"  realized_by: {item}")
    lines.append("change:")
    missing = str(body.get("named_change_missing") or "")
    in_flight = body.get("in_flight") or []
    if missing:
        lines.append(f"  unknown_change: {missing}")
    elif not in_flight:
        lines.append("  (none)")
    else:
        names = ", ".join(str(item.get("id") or "") for item in in_flight if item.get("id"))
        lines.append(f"  implementation context: {names}")
        lines.append("  canonical synchronization: pending")
        for item in in_flight:
            kind = item.get("kind") or ""
            lines.append(f"  - {item.get('id') or ''} ({kind})".rstrip())
            statements = item.get("statements") or []
            if not statements:
                lines.append("    (no delta summary)")
            for statement in statements:
                lines.append(f"    {statement}")
    readiness = str(body.get("readiness") or "")
    if readiness:
        lines.append("  readiness: warning")
        lines.append(f"    {readiness}")
    lines.append("implementation:")
    paths = _implementation_lines(kernel, body)
    if paths:
        for path in paths:
            lines.append(f"  - {path}")
    else:
        lines.append("  (none declared)")
    lines.append("evidence:")
    sensors = body.get("sensors") or []
    if not sensors:
        lines.append("  (none)")
    for sensor in sensors:
        label = sensor.get("id") or sensor.get("must") or ""
        lines.append(f"  - {label}")
        if sensor.get("must") and sensor.get("id"):
            lines.append(f"    must: {sensor.get('must')}")
        lines.append(f"    evidence: {sensor.get('evidence') or 'none'}")
        lines.append(f"    status: {sensor.get('status') or 'UNVERIFIED'}")
        criteria = sensor.get("criteria") or []
        if criteria:
            lines.append("    criteria:")
            for criterion_id in criteria:
                lines.append(f"      - {criterion_id}")


def format_context(
    kernel: Kernel,
    payload: dict[str, Any],
    *,
    history_mode: str = "recent",
) -> str:
    mode = _validate_history_mode(history_mode)
    lines = [f"context {payload.get('target') or ''}"]
    if payload.get("unknown"):
        lines.append("unknown: true")
        return "\n".join(lines) + "\n"
    if payload.get("unmapped"):
        lines.append("unmapped: true")
        opens = [change for change in kernel.changes if change.open]
        if len(opens) == 1:
            change = opens[0]
            lines.append(f"open change: {change.change_id}")
            lines.append("This path is not declared.")
            for statement in change_statements_for(change, ""):
                lines.append(f"  {statement}")
            lines.append(
                "SpecPlane · context — this file is unmapped. No component declares it. "
                f"Open change {change.change_id} is not accepted. This path is not declared."
            )
        else:
            lines.append("SpecPlane · context — this file is unmapped. No component declares it.")
        return "\n".join(lines) + "\n"
    components = payload.get("components") or []
    if components:
        lines.append("mapped:")
        for spec_id in components:
            lines.append(f"  - {spec_id}")
    bodies = payload.get("bodies") or []
    for body in bodies:
        _format_context_body(lines, kernel, body)
    seen_decisions: set[str] = set()
    merged_decisions: list[dict[str, Any]] = []
    for body in bodies:
        for dec in body.get("decisions") or []:
            did = str(dec.get("id") or "").strip()
            if did and did in seen_decisions:
                continue
            if did:
                seen_decisions.add(did)
            merged_decisions.append(dec)
    if merged_decisions:
        lines.append("decisions:")
        for dec in merged_decisions:
            st = dec.get("status") or ""
            st_part = f" [{st}]" if st else ""
            lines.append(f"  - {dec.get('id') or ''}{st_part}: {dec.get('summary') or ''}")
    seen_changes: set[str] = set()
    merged_history: list[dict[str, Any]] = []
    for body in bodies:
        for row in body.get("history") or []:
            cid = str(row.get("change_id") or "").strip()
            if cid:
                if cid in seen_changes:
                    continue
                seen_changes.add(cid)
            merged_history.append(row)
    merged_history.sort(
        key=lambda row: (
            str(row.get("opened") or ""),
            str(row.get("change_id") or ""),
        ),
        reverse=True,
    )
    hint_id = str(bodies[0].get("id") or "") if len(bodies) == 1 else ""
    _format_history_section(
        lines,
        merged_history,
        mode=mode,
        spec_id_hint=hint_id,
        include_touched_in_all=False,
    )
    overlaps = payload.get("blast_overlaps") or []
    if overlaps:
        lines.append("blast_overlaps:")
        for ov in overlaps:
            kind = str(ov.get("overlap_kind") or "indirect")
            peer = str(ov.get("change_id") or "")
            src = str(ov.get("source") or "local")
            wt = str(ov.get("worktree") or "")
            br = str(ov.get("branch") or "")
            where = f" [{wt} @ {br}]" if src != "local" and wt else ""
            shared = list(ov.get("direct_ids") or []) + list(ov.get("indirect_ids") or [])
            shared_str = ", ".join(shared)
            lines.append(f"  - [{kind}] {peer}{where}: {shared_str}")
    prompts = payload.get("review_prompts") or []
    if prompts:
        lines.append("visual_review:")
        for prompt in prompts:
            msg = str(prompt.get("message") or "").strip()
            if msg:
                lines.append(f"  - {msg}")
    return "\n".join(lines) + "\n"


def format_blast(payload: dict[str, Any]) -> str:
    lines = [f"blast {payload['change']}", "affects:"]
    affects = payload["affects"]
    for bucket in ("capabilities", "components", "foundations"):
        values = affects.get(bucket) or []
        lines.append(f"  {bucket}:")
        if not values:
            lines.append("    (none)")
        for item in values:
            lines.append(f"    - {item}")
    opens = payload.get("open_changes") or []
    lines.append("open_changes:")
    if opens:
        for item in opens:
            lines.append(f"  - {item}")
    else:
        lines.append("  (none)")
    invariants = payload.get("foundation_invariants") or []
    if invariants:
        lines.append("foundation_invariants:")
        for inv in invariants:
            line = f"  - [{inv.get('foundation') or ''}] {inv.get('id') or ''}: {inv.get('rule') or ''}"
            waivers = inv.get("waivers") or []
            if waivers:
                waiver_targets = ", ".join(
                    w.get("component") or w.get("owner") or "waived" for w in waivers
                )
                line += f" (waived: {waiver_targets})"
            lines.append(line)
    entity_seams = payload.get("entity_seams") or []
    if entity_seams:
        lines.append("entity_seams:")
        for seam in entity_seams:
            role = seam.get("role")
            if role == "owner":
                parts: list[str] = []
                if seam.get("used_by_capabilities"):
                    parts.append(f"used_by=[{', '.join(seam['used_by_capabilities'])}]")
                if seam.get("delete_cascade"):
                    parts.append(f"delete_cascade=[{', '.join(seam['delete_cascade'])}]")
                detail = ", ".join(parts)
                lines.append(
                    f"  - {seam.get('entity') or ''} (owned by {seam.get('owner') or ''}): {detail}"
                )
            else:
                owner = seam.get("owner") or "unknown"
                cascade = seam.get("delete_cascade") or []
                suffix = f": delete_cascade=[{', '.join(cascade)}]" if cascade else ""
                lines.append(
                    f"  - {seam.get('entity') or ''} (used by {seam.get('consumer') or ''}, owned by {owner}){suffix}"
                )
    assumptions = payload.get("runtime_assumptions") or []
    if assumptions:
        lines.append("runtime_assumptions:")
        for item in assumptions:
            name = str(item.get("name") or "").strip()
            prefix = f"{name}: " if name else ""
            fail_mode = str(item.get("fail_mode") or "").strip()
            suffix = f" [{fail_mode}]" if fail_mode else ""
            lines.append(
                f"  - [{item.get('container') or ''}] {prefix}{item.get('assumption') or ''}{suffix}"
            )
    decisions = payload.get("decisions") or []
    if decisions:
        lines.append("decisions:")
        for dec in decisions:
            lines.append(
                f"  - [{dec.get('status') or ''}] {dec.get('id') or ''}: {dec.get('summary') or ''}"
            )
    if payload.get("empty"):
        lines.append("empty: true")
    if payload.get("decision_required"):
        lines.append("DECISION REQUIRED")
        lines.append("  SpecPlane does not pick spec vs code.")
    overlaps = payload.get("blast_overlaps") or []
    if overlaps:
        lines.append("blast_overlaps:")
        for ov in overlaps:
            kind = str(ov.get("overlap_kind") or "indirect")
            peer = str(ov.get("change_id") or "")
            src = str(ov.get("source") or "local")
            wt = str(ov.get("worktree") or "")
            br = str(ov.get("branch") or "")
            where = f" [{wt} @ {br}]" if src != "local" and wt else ""
            shared = list(ov.get("direct_ids") or []) + list(ov.get("indirect_ids") or [])
            shared_str = ", ".join(shared)
            lines.append(f"  - [{kind}] {peer}{where}: {shared_str}")
    prompts = payload.get("review_prompts") or []
    if prompts:
        lines.append("visual_review:")
        for prompt in prompts:
            msg = str(prompt.get("message") or "").strip()
            if msg:
                lines.append(f"  - {msg}")
    receipt = receipt_blast(payload)
    if receipt:
        lines.append(receipt)
    return "\n".join(lines) + "\n"


def receipt_blast(payload: dict[str, Any]) -> str:
    if payload.get("empty"):
        return (
            "SpecPlane · blast — no declared impact. "
            "This does not mean the code is unaffected."
        )
    if payload.get("decision_required"):
        return (
            "SpecPlane · blast — decision required. "
            "SpecPlane does not pick spec vs code."
        )
    return ""


COVERAGE_NOTE = (
    "SpecPlane checked declared coverage. It did not verify behavior."
)


def _uncovered_recipe(payload: dict[str, Any]) -> list[str]:
    """Next steps when coverage failed on known ids. Not for unknown ids or an unknown change."""
    if payload.get("unknown_change") or payload.get("unknown"):
        return []
    uncovered = [str(item) for item in (payload.get("uncovered") or []) if item]
    if not uncovered:
        return []
    slug = str(payload.get("change") or "").strip()
    ids = ",".join(uncovered)
    lines = ["  uncovered:"]
    for item in uncovered:
        lines.append(f"    - {item}")
    lines.append("  To resolve:")
    if len(uncovered) == 1:
        lines.append(f"    1. retrieve {uncovered[0]}")
    else:
        lines.append("    1. retrieve each uncovered id:")
        for item in uncovered:
            lines.append(f"       - {item}")
    if slug:
        lines.append(
            f"    2. Open or extend specs/changes/{slug}/ "
            "(proposal.yaml, delta.yaml, success.yaml) so those ids are in promise_ids."
        )
        lines.append(f"    3. check_sync --change {slug} --changed-ids {ids}")
    else:
        lines.append(
            "    2. Open a change folder (proposal.yaml, delta.yaml, success.yaml) "
            "so those ids are in promise_ids."
        )
        lines.append(f"    3. check_sync --changed-ids {ids}")
    return lines


def format_check_sync(payload: dict[str, Any]) -> str:
    if payload.get("empty_project"):
        lines = [
            "check_sync",
            EMPTY_SPECS_HINT,
            "coverage: pass",
            "sensors: missing",
            "behavior: unverified",
        ]
        unmapped = payload.get("unmapped_changed") or []
        if unmapped:
            lines.append("unmapped_changed:")
            for item in unmapped:
                lines.append(f"  - {item}")
            lines.append("  advisory: unmapped app file; not a coverage failure")
        lines.append(f"note: {COVERAGE_NOTE}")
        lines.append(receipt_check_sync(payload))
        return "\n".join(lines) + "\n"
    lines = ["check_sync"]
    if payload.get("change"):
        lines.append(f"change: {payload['change']}")
    lines.append("changed_ids:")
    if payload["changed_ids"]:
        for item in payload["changed_ids"]:
            lines.append(f"  - {item}")
    else:
        lines.append("  (none)")
    lines.append(f"coverage: {payload.get('coverage') or ('pass' if payload.get('ok') else 'fail')}")
    if payload.get("unknown_change"):
        lines.append(f"unknown_change: {payload['unknown_change']}")
    if payload.get("uncovered"):
        slug = payload.get("change") or ""
        if slug:
            lines.append(f"uncovered (not covered by change {slug}):")
        else:
            lines.append("uncovered (no open change covers id):")
        for item in payload["uncovered"]:
            lines.append(f"  - {item}")
    if payload.get("empty_blast"):
        lines.append("empty_blast:")
        for item in payload["empty_blast"]:
            lines.append(f"  - {item}")
    if payload.get("unreached"):
        lines.append("unreached:")
        for item in payload["unreached"]:
            lines.append(f"  - {item}")
        lines.append("  The live graph does not reach these ids.")
    if payload.get("unbound"):
        lines.append("unbound:")
        for row in payload["unbound"]:
            lines.append(f"  - {row.get('id') or row.get('must') or 'sensor'}")
        lines.append("  Add run.unittest or run.argv. The English line was not executed.")
    if payload.get("pending_manual"):
        lines.append("pending_manual:")
        for row in payload["pending_manual"]:
            name = row.get("id") or row.get("must") or "manual-check"
            lines.append(f"  - {name}")
            lines.append(f"    method: {row.get('method') or 'manual'}")
            lines.append(f"    state: {row.get('state') or 'pending'}")
        lines.append("  advisory: manual verification remains unresolved")
    if payload.get("phase1_advisory"):
        lines.append("phase1_advisory:")
        for item in payload["phase1_advisory"]:
            lines.append(f"  - {item}")
        if not payload.get("unreached"):
            lines.append("  Phase 1 ids have no join edges; uncovered / empty blast do not fail.")
    mode = str(payload.get("contract_mode") or "none")
    if mode and mode != "none":
        lines.append(f"evidence_contract: {mode}")
        if mode == "exempt":
            reason = str(payload.get("contract_reason") or "").strip() or "no reason provided"
            lines.append(f"  reason: {reason}")
    if payload.get("contract_findings"):
        lines.append("evidence_findings:")
        for item in payload["contract_findings"]:
            lines.append(f"  - {item}")
    criteria_rows = payload.get("criteria_rows") or []
    lines.append("criteria:")
    if not criteria_rows:
        lines.append("  (none)")
    for row in criteria_rows:
        lines.append(f"  - change: {row.get('change')}")
        lines.append(f"    id: {row.get('id') or ''}")
        if row.get("promise"):
            lines.append(f"    promise: {row.get('promise')}")
        if row.get("outcome"):
            lines.append(f"    outcome: {row.get('outcome')}")
        checks = row.get("checks") or []
        if checks:
            lines.append("    checks:")
            for check in checks:
                lines.append(f"      - {check}")
        if row.get("exemption"):
            lines.append(f"    exemption: {row.get('exemption')}")
    if payload.get("unknown"):
        lines.append("unknown_ids:")
        for item in payload["unknown"]:
            lines.append(f"  - {item}")
    sensors = payload.get("sensors") or "missing"
    lines.append(f"sensors: {sensors}")
    if sensors == "declared":
        for row in payload.get("sensor_rows") or []:
            must = str(row.get("must") or "")
            if not must:
                continue
            lines.append(f"  - change: {row.get('change')}")
            if row.get("id"):
                lines.append(f"    id: {row.get('id')}")
            lines.append(f"    must: {must}")
            lines.append(f"    evidence: {row.get('evidence') or 'none'}")
            lines.append(f"    status: {row.get('status') or 'UNVERIFIED'}")
            criteria = row.get("criteria") or []
            if criteria:
                lines.append("    criteria:")
                for criterion_id in criteria:
                    lines.append(f"      - {criterion_id}")
            if row.get("method"):
                lines.append(f"    method: {row.get('method')}")
            if row.get("expected"):
                lines.append(f"    expected: {row.get('expected')}")
    elif payload.get("missing_sensor_changes"):
        for slug in payload["missing_sensor_changes"]:
            lines.append(f"  - change: {slug}")
    stale_rows = payload.get("stale_evidence") or []
    if stale_rows:
        lines.append("stale_evidence:")
        for row in stale_rows:
            reasons = ", ".join(row.get("stale_reasons") or ["stale"])
            run_id = str(row.get("latest_run_id") or "").strip()
            suffix = f" (run={run_id})" if run_id else ""
            lines.append(f"  - {row.get('change') or ''}: {reasons}{suffix}")
        lines.append("  advisory: committed evidence.json is stale; re-run specplane run --change <slug> --record")
    lifecycle_map = payload.get("lifecycle") or {}
    non_default_lc = {
        cid: info
        for cid, info in lifecycle_map.items()
        if isinstance(info, dict)
        and (
            info.get("merged_dark")
            or info.get("acceptance_explicit")
            or info.get("activation_explicit")
            or info.get("acceptance") != "accepted"
            or info.get("activation") != "on"
        )
    }
    if non_default_lc:
        lines.append("lifecycle:")
        for cid in sorted(non_default_lc):
            info = non_default_lc[cid]
            dark_tag = " [merged_dark]" if info.get("merged_dark") else ""
            lines.append(
                f"  - {cid}: bit={info.get('bit')}, "
                f"acceptance={info.get('acceptance')}, "
                f"activation={info.get('activation')}{dark_tag}"
            )
    lines.append("behavior: unverified")
    if payload.get("decision_required"):
        lines.append("DECISION REQUIRED")
        if payload.get("contract_findings"):
            lines.append("  Evidence contract requirements are unresolved for this change.")
            lines.append("  SpecPlane does not stamp live.")
        else:
            lines.append("  Named behavior moved and live spec / open change did not cover it.")
            lines.append("  SpecPlane does not stamp live.")
            lines.extend(_uncovered_recipe(payload))
    unmapped = payload.get("unmapped_changed") or []
    if unmapped:
        lines.append("unmapped_changed:")
        for item in unmapped:
            lines.append(f"  - {item}")
        lines.append("  advisory: unmapped app file; not a coverage failure")
    lines.append(f"note: {COVERAGE_NOTE}")
    lines.append(receipt_check_sync(payload))
    return "\n".join(lines) + "\n"


def _run_commands(payload: dict[str, Any]) -> str:
    slugs: list[str] = []
    named = str(payload.get("change") or "").strip()
    if named:
        slugs.append(named)
    for row in payload.get("sensor_rows") or []:
        if not isinstance(row, dict):
            continue
        slug = str(row.get("change") or "").strip()
        if slug and slug not in slugs:
            slugs.append(slug)
    if not slugs:
        return "specplane run --change <slug>"
    return ", ".join(f"specplane run --change {slug}" for slug in slugs)


def receipt_check_sync(payload: dict[str, Any]) -> str:
    if payload.get("empty_project"):
        return (
            "SpecPlane · sync check — no specs yet. "
            'Ask your agent: "Map what\'s already in this repo" or "Add a capability for <feature>".'
        )
    if not payload.get("ok"):
        findings = [str(item) for item in (payload.get("contract_findings") or []) if item]
        if findings:
            return (
                "SpecPlane · sync check — evidence contract failed. "
                + "; ".join(findings[:3])
                + ("." if len(findings) <= 3 else "; …")
            )
        uncovered_ids = [str(item) for item in (payload.get("uncovered") or []) if item]
        recipe = bool(uncovered_ids) and not payload.get("unknown_change") and not payload.get("unknown")
        if recipe:
            detail = f"{len(uncovered_ids)} uncovered: {', '.join(uncovered_ids)}"
            empty = len(payload.get("empty_blast") or [])
            if empty:
                detail += f", {empty} empty blast"
            return (
                f"SpecPlane · sync check — {detail}. "
                "Name them on an open change, then check_sync again."
            )
        parts: list[str] = []
        if payload.get("unknown_change"):
            parts.append("unknown change")
        empty = len(payload.get("empty_blast") or [])
        unknown = len(payload.get("unknown") or [])
        if empty:
            parts.append(f"{empty} empty blast")
        if unknown:
            parts.append(f"{unknown} unknown")
        unreached = [str(item) for item in (payload.get("unreached") or []) if item]
        if unreached:
            return (
                "SpecPlane · sync check — the live graph does not reach: "
                + ", ".join(unreached)
                + "."
            )
        unbound = payload.get("unbound") or []
        if unbound:
            names = ", ".join(
                str(row.get("id") or row.get("must") or "sensor") for row in unbound
            )
            return (
                f"SpecPlane · sync check — {names} has no bind. "
                "Add run.unittest or run.argv. The English line was not executed."
            )
        detail = ", ".join(parts) if parts else "coverage failed"
        return f"SpecPlane · sync check — {detail}. Behavior was not verified."
    advisory = payload.get("phase1_advisory") or []
    pending_manual = payload.get("pending_manual") or []
    if advisory:
        line = (
            "SpecPlane · sync check — passed as Phase 1 advisory "
            f"({len(advisory)} with no declared impact). "
            "Phase 1 is valid. No component is linked yet, so an empty impact list is a warning."
        )
        if payload.get("sensors") == "declared":
            line += (
                " Declared sensors were not executed. "
                f"Run them with: {_run_commands(payload)}."
            )
        return line
    if pending_manual:
        names = ", ".join(
            str(row.get("id") or row.get("must") or "manual-check")
            for row in pending_manual
        )
        base = (
            "SpecPlane · sync check — coverage passed with pending manual verification: "
            + names
            + "."
        )
        if payload.get("sensors") == "declared":
            base += f" Declared sensors were not executed. Run them with: {_run_commands(payload)}."
        return base
    if payload.get("sensors") == "declared":
        return (
            "SpecPlane · sync check — coverage passed. "
            "Declared sensors were not executed. "
            f"Run them with: {_run_commands(payload)}."
        )
    return (
        "SpecPlane · sync check — coverage passed. "
        "No sensors were executed. There is no declared check to run."
    )


# Per sensor, shared across that sensor's binds. Not a product timeout knob.
SENSOR_TIMEOUT_S = 120

RUN_INVOKED_NOTE = (
    "SpecPlane invoked bound checks. It did not certify the implementation satisfies the spec."
)
RUN_IDLE_NOTE = (
    "SpecPlane did not invoke a check. It did not certify the implementation satisfies the spec."
)

_RESULT_RANK = {"pass": 0, "not_run": 0, "fail": 1, "error": 2}


def _read_success_sensors(change: Change) -> tuple[list[dict[str, Any]], str]:
    loaded, error = _read_success_doc(change)
    if error:
        return [], error
    sensors = loaded.get("sensors") or []
    if not isinstance(sensors, list):
        return [], "success.yaml: sensors must be a list"
    rows: list[dict[str, Any]] = []
    for row in sensors:
        if not isinstance(row, dict):
            return [], "success.yaml: each sensor must be a mapping"
        rows.append(row)
    return rows, ""


def _git_revision(repo: Path) -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=repo,
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return ""
    return out


def _sensor_evidence_row(
    row: dict[str, Any],
    result: str,
    detail: str,
    *,
    repo: Path,
    revision: str,
) -> dict[str, Any]:
    criteria = _as_clean_list(row.get("criteria"))
    actual = str(row.get("actual") or "").strip()
    if not actual:
        if result == "pass":
            actual = "bound checks passed"
        elif result == "not_run":
            actual = "check not executed"
        elif detail:
            actual = detail
        else:
            actual = result
    expected = str(row.get("expected") or "").strip()
    evidence_ref = str(row.get("evidence_ref") or "").strip() or evidence_label(row)
    method = str(row.get("method") or "").strip() or "bound_check"
    environment = row.get("environment") if isinstance(row.get("environment"), dict) else {}
    merged_environment = {
        "runner": "specplane.run",
        "repo": repo.as_posix(),
        **environment,
    }
    limitations = _as_clean_list(row.get("limitations"))
    if result == "not_run" and not limitations:
        limitations.append("No bound check executed.")
    performed_by = str(row.get("performed_by") or "").strip() or "agent"
    out: dict[str, Any] = {
        "criteria": criteria,
        "method": method,
        "expected": expected,
        "actual": actual,
        "evidence_ref": evidence_ref,
        "environment": merged_environment,
        "revision": str(row.get("revision") or "").strip() or revision,
        "limitations": limitations,
        "performed_by": performed_by,
    }
    manual = row.get("manual")
    if isinstance(manual, dict):
        out["manual"] = manual
    evaluation = row.get("evaluation")
    if isinstance(evaluation, dict):
        out["evaluation"] = evaluation
    return out


def _apply_evaluation_threshold(row: dict[str, Any], result: str, detail: str) -> tuple[str, str]:
    if result in {"fail", "error"}:
        return result, detail
    evaluation = row.get("evaluation")
    if not isinstance(evaluation, dict):
        return result, detail
    threshold = _as_number(evaluation.get("threshold"))
    observed = _as_number(evaluation.get("observed_score"))
    if threshold is None or observed is None:
        return result, detail
    if observed >= threshold:
        return result, detail
    note = f"observed_score {observed:g} below threshold {threshold:g}"
    return "fail", note if not detail else f"{detail}; {note}"


def _unittest_id(value: Any) -> tuple[str | None, str | None]:
    if value is None:
        return None, None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None, None
        return text, None
    return None, "must be a string"


def _plan_binds(row: dict[str, Any]) -> tuple[list[list[str]], str, str]:
    """Argvs to invoke. early result is not_run or error when nothing should run.

    English ``must:`` is never turned into a command. ``evaluator:`` is not a harness.
    """
    errors: list[str] = []
    unittest_ids: list[str] = []
    argvs: list[list[str]] = []

    if "test" in row:
        uid, err = _unittest_id(row.get("test"))
        if err:
            errors.append(f"test: {err}")
        elif uid:
            unittest_ids.append(uid)

    if "run" in row:
        run = row.get("run")
        if run is None:
            pass
        elif not isinstance(run, dict):
            errors.append("run: must be a mapping with argv and/or unittest")
        else:
            if "argv" in run:
                argv = run.get("argv")
                if (
                    isinstance(argv, list)
                    and len(argv) > 0
                    and all(isinstance(part, str) for part in argv)
                ):
                    argvs.append(list(argv))
                else:
                    errors.append("run.argv must be a list of strings (no shell)")
            for key in ("unittest", "test"):
                if key not in run:
                    continue
                uid, err = _unittest_id(run.get(key))
                if err:
                    errors.append(f"run.{key} {err}")
                elif uid:
                    unittest_ids.append(uid)

    if errors:
        return [], "error", "; ".join(errors)

    seen: set[str] = set()
    for uid in unittest_ids:
        if uid in seen:
            continue
        seen.add(uid)
        argvs.append([sys.executable, "-m", "unittest", uid])
    if not argvs:
        return [], "not_run", ""
    return argvs, "", ""


def _worst_result(outcomes: list[tuple[str, str]]) -> tuple[str, str]:
    worst = max(_RESULT_RANK[status] for status, _detail in outcomes)
    details = [
        detail
        for status, detail in outcomes
        if _RESULT_RANK[status] == worst and detail
    ]
    name = next(key for key, rank in _RESULT_RANK.items() if rank == worst and key != "not_run")
    return name, "; ".join(details)


def _sensor_timeout(row: dict[str, Any], default_timeout: float) -> float:
    for candidate in (
        row.get("timeout_s"),
        dig(row, "run", "timeout_s"),
        dig(row, "run", "timeout"),
    ):
        num = _as_number(candidate)
        if num is not None and num > 0:
            return num
    return float(default_timeout)


def _extract_test_names(row: dict[str, Any], output: str) -> list[str]:
    names: list[str] = []
    seen: set[str] = set()
    for val in (row.get("test"), dig(row, "run", "unittest"), dig(row, "run", "test")):
        if isinstance(val, str) and val.strip() and val.strip() not in seen:
            seen.add(val.strip())
            names.append(val.strip())
    for line in output.splitlines():
        match = re.match(r"^(test_[A-Za-z0-9_]+)\s+\(([^)]+)\)\s+\.\.\.", line.strip())
        if match:
            method = match.group(1)
            scope = match.group(2)
            full = scope if scope.endswith(f".{method}") or scope == method else f"{scope}.{method}"
            if full not in seen:
                seen.add(full)
                names.append(full)
    return names


def _extract_skips(output: str) -> int:
    match = re.search(r"skipped=(\d+)", output)
    if match:
        try:
            return int(match.group(1))
        except ValueError:
            return 0
    return 0


def _spec_revision_fingerprint(kernel: Kernel, change: Change) -> str:
    """Deterministic SHA-256 over the change packet (excluding evidence.json) and touched live specs."""
    hasher = hashlib.sha256()
    if change.path.is_dir():
        for path in sorted(p for p in change.path.rglob("*") if p.is_file()):
            if path.name == "evidence.json":
                continue
            rel = path.relative_to(change.path).as_posix()
            hasher.update(f"change:{rel}\n".encode("utf-8"))
            try:
                hasher.update(path.read_bytes())
            except OSError:
                continue
            hasher.update(b"\n")
    for spec_id in sorted(_change_touched_ids(change)):
        doc = kernel.by_id.get(spec_id)
        if doc is None or not doc.path.is_file():
            continue
        rel = _relative_spec_path(kernel.spec_root, doc.path)
        hasher.update(f"spec:{spec_id}:{rel}\n".encode("utf-8"))
        try:
            hasher.update(doc.path.read_bytes())
        except OSError:
            continue
        hasher.update(b"\n")
    return f"sha256:{hasher.hexdigest()}"


def check_evidence_staleness(
    kernel: Kernel, change: Change, *, repo: Path
) -> dict[str, Any]:
    """Detect whether committed specs/changes/<slug>/evidence.json is stale vs current inputs or commit."""
    manifest_path = change.path / "evidence.json"
    if not manifest_path.is_file():
        return {"exists": False, "stale": False, "stale_reasons": []}
    try:
        stored = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {
            "exists": True,
            "stale": True,
            "stale_reasons": ["manifest_unreadable"],
        }
    if not isinstance(stored, dict):
        return {
            "exists": True,
            "stale": True,
            "stale_reasons": ["manifest_invalid"],
        }
    current_spec_rev = _spec_revision_fingerprint(kernel, change)
    current_commit = _git_revision(repo.resolve())
    recorded_spec_rev = str(stored.get("spec_revision") or "")
    recorded_commit = str(stored.get("commit_sha") or "")
    reasons: list[str] = []
    if recorded_spec_rev != current_spec_rev:
        reasons.append("spec_revision_changed")
    if (recorded_commit or current_commit) and recorded_commit != current_commit:
        reasons.append("commit_sha_changed")
    local_spec_rev = str(stored.get("local_run_spec_revision") or "")
    local_commit = str(stored.get("local_run_commit_sha") or "")
    if local_spec_rev and local_spec_rev != current_spec_rev and "spec_revision_changed" not in reasons:
        reasons.append("spec_revision_changed")
    if (
        (local_commit or (local_spec_rev and current_commit))
        and local_commit != current_commit
        and "commit_sha_changed" not in reasons
    ):
        reasons.append("commit_sha_changed")
    return {
        "exists": True,
        "stale": bool(reasons),
        "stale_reasons": reasons,
        "latest_run_id": str(stored.get("latest_run_id") or ""),
        "recorded_spec_revision": recorded_spec_rev,
        "current_spec_revision": current_spec_rev,
        "recorded_commit_sha": recorded_commit,
        "current_commit_sha": current_commit,
    }


def _invoke_argv(argv: list[str], repo: Path, timeout: float) -> dict[str, Any]:
    started = time.monotonic()
    if timeout <= 0:
        return {
            "result": "error",
            "outcome": "timeout",
            "error_kind": "timeout",
            "detail": f"timed out after {timeout:g}s",
            "duration_ms": 0,
            "stdout": "",
            "stderr": "",
            "returncode": None,
        }
    try:
        proc = subprocess.run(
            argv,
            cwd=repo,
            env=os.environ.copy(),
            shell=False,
            timeout=timeout,
            capture_output=True,
            text=True,
        )
    except subprocess.TimeoutExpired as exc:
        elapsed_ms = max(0, int((time.monotonic() - started) * 1000))
        out = exc.stdout if isinstance(exc.stdout, str) else ""
        err = exc.stderr if isinstance(exc.stderr, str) else ""
        return {
            "result": "error",
            "outcome": "timeout",
            "error_kind": "timeout",
            "detail": f"timed out after {timeout:g}s",
            "duration_ms": elapsed_ms,
            "stdout": out,
            "stderr": err,
            "returncode": None,
        }
    except OSError as exc:
        elapsed_ms = max(0, int((time.monotonic() - started) * 1000))
        return {
            "result": "error",
            "outcome": "infra_error",
            "error_kind": "infra_error",
            "detail": str(exc),
            "duration_ms": elapsed_ms,
            "stdout": "",
            "stderr": str(exc),
            "returncode": None,
        }
    elapsed_ms = max(0, int((time.monotonic() - started) * 1000))
    if proc.returncode == 0:
        return {
            "result": "pass",
            "outcome": "pass",
            "error_kind": "",
            "detail": "",
            "duration_ms": elapsed_ms,
            "stdout": proc.stdout or "",
            "stderr": proc.stderr or "",
            "returncode": 0,
        }
    if proc.returncode in {126, 127}:
        return {
            "result": "error",
            "outcome": "infra_error",
            "error_kind": "infra_error",
            "detail": f"infra exit {proc.returncode}",
            "duration_ms": elapsed_ms,
            "stdout": proc.stdout or "",
            "stderr": proc.stderr or "",
            "returncode": proc.returncode,
        }
    return {
        "result": "fail",
        "outcome": "fail",
        "error_kind": "assertion_failure",
        "detail": f"exit {proc.returncode}",
        "duration_ms": elapsed_ms,
        "stdout": proc.stdout or "",
        "stderr": proc.stderr or "",
        "returncode": proc.returncode,
    }


def _execute_binds(
    argvs: list[list[str]], repo: Path, timeout: float
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    runs: list[dict[str, Any]] = []
    for argv in argvs:
        remaining = deadline - time.monotonic()
        runs.append(_invoke_argv(argv, repo, remaining))
    outcomes = [(r["result"], r["detail"]) for r in runs]
    result, detail = _worst_result(outcomes)
    worst_rank = _RESULT_RANK[result]
    worst_run = next(
        (r for r in runs if _RESULT_RANK[r["result"]] == worst_rank),
        runs[0],
    )
    combined_output = "\n".join(
        part for r in runs for part in (r.get("stdout") or "", r.get("stderr") or "") if part
    )
    failure_tail = ""
    if result != "pass":
        err_parts = [
            part.strip()
            for r in runs
            if r["result"] != "pass"
            for part in (r.get("stderr") or "", r.get("stdout") or "")
            if part.strip()
        ]
        raw_tail = "\n".join(err_parts) if err_parts else detail
        failure_tail = raw_tail[-2000:]
    return {
        "result": result,
        "outcome": worst_run["outcome"],
        "error_kind": worst_run["error_kind"],
        "detail": detail,
        "duration_ms": sum(int(r.get("duration_ms") or 0) for r in runs),
        "output": combined_output,
        "failure_detail": failure_tail,
    }


def run_sensors(
    kernel: Kernel,
    change_slug: str,
    *,
    repo: Path,
    timeout: float = SENSOR_TIMEOUT_S,
    record: bool = False,
) -> dict[str, Any]:
    """Invoke bound checks on one OPEN or PROMOTED change. Does not execute ``must:`` text."""
    slug = (change_slug or "").strip()
    repo = repo.resolve()
    state, change = resolve_change(kernel, slug) if slug else (CHANGE_MISSING, None)
    if change is None or state not in {CHANGE_OPEN, CHANGE_PROMOTED}:
        return {
            "change": slug,
            "unknown_change": slug,
            "sensors": [],
            "invoked": False,
            "ok": False,
            "behavior": "evidence",
        }

    rows, parse_error = _read_success_sensors(change)
    sensor_rows: list[dict[str, Any]] = []
    evidence_rows: list[dict[str, Any]] = []
    persisted_sensors: list[dict[str, Any]] = []
    invoked = False
    worst = "pass"
    revision = _git_revision(repo)
    spec_revision = _spec_revision_fingerprint(kernel, change)
    run_id = f"{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}_{uuid.uuid4().hex[:8]}"
    timestamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    if parse_error:
        sensor_rows.append(
            {
                "id": "",
                "must": "",
                "result": "error",
                "outcome": "infra_error",
                "error_kind": "infra_error",
                "detail": parse_error,
            }
        )
        persisted_sensors.append(
            {
                "sensor_id": "",
                "criterion_id": "",
                "criteria": [],
                "source": "local_run",
                "outcome": "infra_error",
                "result": "error",
                "error_kind": "infra_error",
                "test_names": [],
                "skips": 0,
                "duration_ms": 0,
                "failure_detail": parse_error,
            }
        )
        worst = "error"
    else:
        for row in rows:
            argvs, early, detail = _plan_binds(row)
            sensor_timeout = _sensor_timeout(row, timeout)
            duration_ms = 0
            output = ""
            failure_detail = ""
            if early:
                result = early
                outcome = "not_run" if early == "not_run" else "infra_error"
                error_kind = "" if early == "not_run" else "infra_error"
                failure_detail = detail if early != "not_run" else ""
            else:
                exec_info = _execute_binds(argvs, repo, sensor_timeout)
                result = exec_info["result"]
                outcome = exec_info["outcome"]
                error_kind = exec_info["error_kind"]
                detail = exec_info["detail"]
                duration_ms = int(exec_info["duration_ms"])
                output = exec_info["output"]
                failure_detail = exec_info["failure_detail"]
                invoked = True
            prev_result = result
            result, detail = _apply_evaluation_threshold(row, result, detail)
            if result != prev_result and result == "fail":
                outcome = "fail"
                error_kind = "assertion_failure"
                failure_detail = detail
            if _RESULT_RANK[result] > _RESULT_RANK[worst]:
                worst = result
            criteria_list = _as_clean_list(row.get("criteria"))
            sensor_id = str(row.get("id") or "").strip()
            test_names = _extract_test_names(row, output)
            skips = _extract_skips(output)
            claim, must_not, polarity = _sensor_claim(row)
            sensor_row: dict[str, Any] = {
                "id": sensor_id,
                "must": claim,
                "polarity": polarity,
                "result": result,
                "outcome": outcome,
                "error_kind": error_kind,
                "detail": detail,
                "duration_ms": duration_ms,
                "timeout_s": sensor_timeout,
                "test_names": test_names,
                "skips": skips,
                "failure_detail": failure_detail,
                "evidence": evidence_label(row),
                "status": status_for_result(result),
                "criteria": criteria_list,
                "method": str(row.get("method") or "").strip(),
                "expected": str(row.get("expected") or "").strip(),
            }
            if must_not:
                sensor_row["must_not"] = must_not
            sensor_rows.append(sensor_row)
            evidence_rows.append(
                _sensor_evidence_row(row, result, detail, repo=repo, revision=revision)
            )
            persisted_sensors.append(
                {
                    "sensor_id": sensor_id,
                    "criterion_id": criteria_list[0] if criteria_list else "",
                    "criteria": criteria_list,
                    "source": "local_run",
                    "outcome": outcome,
                    "result": result,
                    "error_kind": error_kind,
                    "test_names": test_names,
                    "skips": skips,
                    "duration_ms": duration_ms,
                    "failure_detail": failure_detail,
                }
            )

    ok = _RESULT_RANK[worst] < _RESULT_RANK["fail"]
    lifecycle = _change_lifecycle_snapshot(kernel, change)

    # Always write immutable local JSON run record to <repo>/.specplane/evidence/<slug>/<run_id>.json
    record_payload = {
        "schema": "specplane-run-record/v1",
        "source": "local_run",
        "run_id": run_id,
        "timestamp": timestamp,
        "change_id": slug,
        "spec_revision": spec_revision,
        "commit_sha": revision,
        "ok": ok,
        "lifecycle": lifecycle,
        "sensors": persisted_sensors,
    }
    evidence_record_path = ""
    try:
        ev_dir = repo / ".specplane" / "evidence" / slug
        ensure_dot_specplane_gitignore(repo / ".specplane")
        ev_dir.mkdir(parents=True, exist_ok=True)
        ev_file = ev_dir / f"{run_id}.json"
        ev_file.write_text(json.dumps(record_payload, indent=2) + "\n", encoding="utf-8")
        evidence_record_path = ev_file.as_posix()
    except OSError:
        evidence_record_path = ""

    # Optionally update committed summary manifest at specs/changes/<slug>/evidence.json
    evidence_manifest_path = ""
    if record:
        manifest_file = change.path / "evidence.json"
        existing_manifest: dict[str, Any] = {}
        if manifest_file.is_file():
            try:
                loaded_ev = json.loads(manifest_file.read_text(encoding="utf-8"))
                if isinstance(loaded_ev, dict):
                    existing_manifest = loaded_ev
            except (OSError, json.JSONDecodeError):
                existing_manifest = {}
        sources_present = sorted(
            {
                *(
                    str(s).strip()
                    for s in (existing_manifest.get("sources_present") or [])
                    if str(s).strip()
                ),
                "local_run",
            }
        )
        manifest_lifecycle = dict(lifecycle)
        existing_signoffs = existing_manifest.get("signoffs")
        if isinstance(existing_signoffs, list) and existing_signoffs:
            recorded_acc = str(
                existing_manifest.get("acceptance")
                or (
                    existing_manifest["lifecycle"].get("acceptance")
                    if isinstance(existing_manifest.get("lifecycle"), dict)
                    else ""
                )
                or ""
            ).strip()
            if recorded_acc in ACCEPTANCE_VALUES:
                manifest_lifecycle["acceptance"] = recorded_acc
                manifest_lifecycle["merged_dark"] = manifest_lifecycle.get("bit") == "live" and (
                    manifest_lifecycle.get("activation") == "off"
                    or recorded_acc == "pending"
                )
        lifecycle = manifest_lifecycle
        manifest_payload: dict[str, Any] = {
            **existing_manifest,
            "schema": "specplane-evidence/v1",
            "source": "local_run",
            "sources_present": sources_present,
            "change_id": slug,
            "latest_run_id": run_id,
            "timestamp": timestamp,
            "spec_revision": spec_revision,
            "commit_sha": revision,
            "local_run_spec_revision": spec_revision,
            "local_run_commit_sha": revision,
            "ok": ok,
            "lifecycle": manifest_lifecycle,
            "stale": False,
            "stale_reasons": [],
            "sensors": persisted_sensors,
        }
        try:
            manifest_file.write_text(
                json.dumps(manifest_payload, indent=2) + "\n", encoding="utf-8"
            )
            evidence_manifest_path = manifest_file.as_posix()
        except OSError:
            evidence_manifest_path = ""

    return {
        "change": slug,
        "unknown_change": "",
        "run_id": run_id,
        "timestamp": timestamp,
        "spec_revision": spec_revision,
        "commit_sha": revision,
        "lifecycle": lifecycle,
        "evidence_record_path": evidence_record_path,
        "evidence_manifest_path": evidence_manifest_path,
        "sensors": sensor_rows,
        "evidence_rows": evidence_rows,
        "invoked": invoked,
        "ok": ok,
        "behavior": "evidence",
    }


def format_run(payload: dict[str, Any]) -> str:
    lines = ["run", f"change: {payload.get('change') or ''}"]
    if payload.get("unknown_change"):
        lines.append(f"unknown_change: {payload['unknown_change']}")
    lines.append("sensors:")
    rows = payload.get("sensors") or []
    if not rows:
        lines.append("  (none)")
    for row in rows:
        lines.append(f"  - id: {row.get('id') or ''}")
        must = str(row.get("must") or "")
        if must:
            lines.append(f"    must: {must}")
        lines.append(f"    evidence: {row.get('evidence') or 'none'}")
        lines.append(f"    status: {row.get('status') or status_for_result(str(row.get('result') or ''))}")
        criteria = row.get("criteria") or []
        if criteria:
            lines.append("    criteria:")
            for criterion_id in criteria:
                lines.append(f"      - {criterion_id}")
        method = str(row.get("method") or "").strip()
        if method:
            lines.append(f"    method: {method}")
        expected = str(row.get("expected") or "").strip()
        if expected:
            lines.append(f"    expected: {expected}")
        lines.append(f"    result: {row.get('result') or ''}")
        outcome = str(row.get("outcome") or "").strip()
        error_kind = str(row.get("error_kind") or "").strip()
        if outcome and row.get("result") in {"fail", "error"}:
            lines.append(f"    outcome: {outcome}")
        if error_kind and row.get("result") in {"fail", "error"}:
            lines.append(f"    error_kind: {error_kind}")
        detail = str(row.get("detail") or "")
        if detail and row.get("result") in {"fail", "error"}:
            lines.append(f"    detail: {detail}")
    evidence_rows = payload.get("evidence_rows") or []
    lines.append("evidence_rows:")
    if not evidence_rows:
        lines.append("  (none)")
    for row in evidence_rows:
        lines.append("  -")
        criteria = row.get("criteria") or []
        if criteria:
            lines.append("    criteria:")
            for criterion_id in criteria:
                lines.append(f"      - {criterion_id}")
        lines.append(f"    method: {row.get('method') or ''}")
        if row.get("expected"):
            lines.append(f"    expected: {row.get('expected')}")
        if row.get("actual"):
            lines.append(f"    actual: {row.get('actual')}")
        lines.append(f"    evidence_ref: {row.get('evidence_ref') or 'none'}")
        lines.append(f"    performed_by: {row.get('performed_by') or ''}")
        lines.append(f"    revision: {row.get('revision') or ''}")
        environment = row.get("environment") or {}
        if isinstance(environment, dict):
            lines.append("    environment:")
            for key in sorted(environment):
                lines.append(f"      {key}: {environment[key]}")
        limitations = row.get("limitations") or []
        if limitations:
            lines.append("    limitations:")
            for item in limitations:
                lines.append(f"      - {item}")
        manual = row.get("manual")
        if isinstance(manual, dict) and manual:
            lines.append("    manual:")
            for key in ("preconditions", "steps", "expected", "observed", "performed_by"):
                value = manual.get(key)
                if not value:
                    continue
                if isinstance(value, list):
                    lines.append(f"      {key}:")
                    for part in value:
                        lines.append(f"        - {part}")
                else:
                    lines.append(f"      {key}: {value}")
        evaluation = row.get("evaluation")
        if isinstance(evaluation, dict) and evaluation:
            lines.append("    evaluation:")
            for key in sorted(evaluation):
                lines.append(f"      {key}: {evaluation[key]}")
    lines.append("behavior: evidence")
    note = RUN_INVOKED_NOTE if payload.get("invoked") else RUN_IDLE_NOTE
    lines.append(f"note: {note}")
    lines.append(receipt_run(payload))
    return "\n".join(lines) + "\n"


def receipt_run(payload: dict[str, Any]) -> str:
    rows = payload.get("sensors") or []
    results = [str(row.get("result") or "") for row in rows]
    failed = [item for item in results if item in {"fail", "error"}]
    if failed:
        return (
            f"SpecPlane · run — {len(failed)} bound check(s) failed. "
            "This does not certify the spec. Read the failed sensor and fix that check."
        )
    if not payload.get("invoked") or not results or all(item == "not_run" for item in results):
        unbound = [
            str(row.get("id") or "").strip()
            for row in rows
            if str(row.get("evidence") or "none") == "none" and str(row.get("id") or "").strip()
        ]
        base = "SpecPlane · run — no bound check was executed."
        if unbound:
            return base + " Add run.unittest or run.argv on sensor " + ", ".join(unbound) + "."
        return base
    if any(item == "not_run" for item in results):
        return (
            "SpecPlane · run — some sensors were not executed. "
            "This does not certify the spec. "
            "Bind run.unittest or run.argv on the sensors that were not executed."
        )
    return (
        "SpecPlane · run — bound checks passed. "
        "This does not certify the implementation satisfies the spec. "
        "The next human step is to say ship it, or keep editing."
    )


def receipt_validate(error_count: int) -> str:
    if error_count:
        return (
            f"SpecPlane · validate — {error_count} error(s). "
            "Fix the errors and validate again."
        )
    return ""


def structural_validate(spec_root: Path, *, strict: bool = False):
    return validate(spec_root, strict=strict)


SIGNOFF_OUTCOMES = {"passed", "failed", "rejected", "deferred"}
EXTERNAL_OUTCOMES = {"pass", "fail", "error", "skipped", "blocked"}
_EXTERNAL_OUTCOME_ALIASES = {"passed": "pass", "failed": "fail"}


def _read_manifest_dict(change: Change) -> dict[str, Any]:
    manifest = change.path / "evidence.json"
    if not manifest.is_file():
        return {}
    try:
        loaded = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _collect_manifest_sources(manifest: dict[str, Any], *extra: str) -> list[str]:
    sources: set[str] = set()
    for src in manifest.get("sources_present") or []:
        if isinstance(src, str) and src.strip():
            sources.add(src.strip())
    raw_src = manifest.get("source")
    if isinstance(raw_src, str) and raw_src.strip():
        sources.add(raw_src.strip())
    for bucket in ("sensors", "external_evidence", "signoffs"):
        rows = manifest.get(bucket)
        if isinstance(rows, list):
            for item in rows:
                if isinstance(item, dict):
                    s = str(item.get("source") or "").strip()
                    if s:
                        sources.add(s)
    for src in extra:
        if src and src.strip():
            sources.add(src.strip())
    return sorted(sources)


def _load_change_evidence_state(
    kernel: Kernel, change: Change, *, repo: Path
) -> dict[str, Any]:
    """Load merged evidence state from committed evidence.json and local .specplane/evidence."""
    manifest = _read_manifest_dict(change)
    staleness = check_evidence_staleness(kernel, change, repo=repo)

    local_sensors_by_sid: dict[str, dict[str, Any]] = {}
    local_sensors_by_cid: dict[str, list[dict[str, Any]]] = {}
    external_by_cid: dict[str, list[dict[str, Any]]] = {}
    external_by_sid: dict[str, list[dict[str, Any]]] = {}
    signoffs_by_cid: dict[str, list[dict[str, Any]]] = {}

    def _ingest_sensor(row: dict[str, Any], ts: str, run_id: str) -> None:
        sid = str(row.get("sensor_id") or row.get("id") or "").strip()
        src = str(row.get("source") or "local_run").strip() or "local_run"
        outcome = str(row.get("outcome") or row.get("result") or "").strip().lower()
        rec = {
            "sensor_id": sid,
            "criterion_id": str(row.get("criterion_id") or "").strip(),
            "criteria": _as_clean_list(row.get("criteria")),
            "source": src,
            "outcome": outcome,
            "result": str(row.get("result") or outcome).strip().lower(),
            "timestamp": ts,
            "run_id": run_id,
        }
        if sid and sid not in local_sensors_by_sid:
            local_sensors_by_sid[sid] = rec
        cids = list(rec["criteria"])
        if rec["criterion_id"] and rec["criterion_id"] not in cids:
            cids.append(rec["criterion_id"])
        for cid in cids:
            local_sensors_by_cid.setdefault(cid, []).append(rec)

    def _ingest_external(row: dict[str, Any]) -> None:
        cid = str(row.get("criterion_id") or "").strip()
        sid = str(row.get("sensor_id") or "").strip()
        if cid:
            external_by_cid.setdefault(cid, []).append(row)
        if sid:
            external_by_sid.setdefault(sid, []).append(row)

    def _ingest_signoff(row: dict[str, Any]) -> None:
        cid = str(row.get("criterion_id") or "").strip()
        if cid:
            signoffs_by_cid.setdefault(cid, []).append(row)

    # First read committed manifest
    m_ts = str(manifest.get("timestamp") or "").strip()
    m_run = str(manifest.get("latest_run_id") or "").strip()
    for row in manifest.get("sensors") or []:
        if isinstance(row, dict):
            _ingest_sensor(row, m_ts, m_run)
    manifest_external = [
        row for row in (manifest.get("external_evidence") or []) if isinstance(row, dict)
    ]
    for row in manifest_external:
        _ingest_external(row)
    manifest_signoffs = [
        row for row in (manifest.get("signoffs") or []) if isinstance(row, dict)
    ]
    for row in manifest_signoffs:
        _ingest_signoff(row)

    # Supplement with latest local run records if manifest lacks local_run sensor data
    local_dir = repo / ".specplane" / "evidence" / change.path.name
    if local_dir.is_dir():
        run_files = sorted(
            (p for p in local_dir.glob("*.json") if p.is_file()),
            key=lambda p: (p.stat().st_mtime, p.name),
            reverse=True,
        )
        for rf in run_files:
            try:
                loaded = json.loads(rf.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(loaded, dict):
                continue
            schema = str(loaded.get("schema") or "")
            ts = str(loaded.get("timestamp") or "").strip()
            rid = str(loaded.get("run_id") or "").strip()
            if schema == "specplane-run-record/v1":
                for row in loaded.get("sensors") or []:
                    if isinstance(row, dict):
                        sid = str(row.get("sensor_id") or row.get("id") or "").strip()
                        if sid and sid not in local_sensors_by_sid:
                            _ingest_sensor(row, ts, rid)

    sources_present = _collect_manifest_sources(manifest)
    return {
        "manifest": manifest,
        "staleness": staleness,
        "local_sensors_by_sid": local_sensors_by_sid,
        "local_sensors_by_cid": local_sensors_by_cid,
        "external_by_cid": external_by_cid,
        "external_by_sid": external_by_sid,
        "signoffs_by_cid": signoffs_by_cid,
        "external_evidence": manifest_external,
        "signoffs": manifest_signoffs,
        "sources_present": sources_present,
    }


def _criterion_evidence_summary(
    criterion_id: str,
    linked_sensor_ids: list[str],
    ev_state: dict[str, Any],
) -> dict[str, Any]:
    stale = bool(ev_state["staleness"].get("stale", False))
    signoffs = ev_state["signoffs_by_cid"].get(criterion_id) or []
    externals = list(ev_state["external_by_cid"].get(criterion_id) or [])
    for sid in linked_sensor_ids:
        for ext in ev_state["external_by_sid"].get(sid) or []:
            if ext not in externals:
                externals.append(ext)
    locals_found: list[dict[str, Any]] = list(
        ev_state["local_sensors_by_cid"].get(criterion_id) or []
    )
    for sid in linked_sensor_ids:
        rec = ev_state["local_sensors_by_sid"].get(sid)
        if rec and rec not in locals_found:
            locals_found.append(rec)

    sources: set[str] = set()
    for item in locals_found:
        if item.get("source"):
            sources.add(str(item["source"]))
    for item in externals:
        sources.add(str(item.get("source") or "external_agent"))
    for item in signoffs:
        sources.add(str(item.get("source") or "human_signoff"))

    latest_outcome = "not_run"
    latest_source = ""
    latest_timestamp = ""
    runner = ""
    reviewer = ""
    artifact_refs: list[str] = []
    notes = ""

    # Aggregate local_run linked sensors by worst-case severity before comparing
    # against timestamped external_agent / human_signoff evidence so a trailing
    # pass or not_run manual placeholder never masks a failing automated sensor.
    _local_severity = {
        "error": 4,
        "infra_error": 4,
        "timeout": 4,
        "fail": 3,
        "failed": 3,
        "not_run": 2,
        "skipped": 2,
        "pass": 1,
        "passed": 1,
    }
    candidates: list[tuple[str, int, dict[str, Any]]] = []
    if locals_found:
        worst_local = max(
            locals_found,
            key=lambda item: (
                _local_severity.get(
                    str(item.get("outcome") or item.get("result") or "not_run").strip().lower(),
                    2,
                ),
                str(item.get("timestamp") or ""),
            ),
        )
        local_ts = max(str(item.get("timestamp") or "") for item in locals_found)
        candidates.append((local_ts, 1, worst_local))
    for item in externals:
        candidates.append((str(item.get("timestamp") or ""), 2, item))
    for item in signoffs:
        candidates.append((str(item.get("timestamp") or ""), 3, item))

    if candidates:
        candidates.sort(key=lambda pair: (pair[0], pair[1]))
        _ts, _prio, newest = candidates[-1]
        latest_outcome = str(newest.get("outcome") or newest.get("result") or "not_run")
        latest_source = str(newest.get("source") or "")
        latest_timestamp = str(newest.get("timestamp") or "")
        runner = str(newest.get("runner") or "")
        reviewer = str(newest.get("reviewer") or "")
        artifact_refs = _as_clean_list(newest.get("artifact_refs"))
        notes = str(newest.get("notes") or "")

    return {
        "status": latest_outcome,
        "source": latest_source,
        "sources": sorted(sources),
        "timestamp": latest_timestamp,
        "runner": runner,
        "reviewer": reviewer,
        "artifact_refs": artifact_refs,
        "notes": notes,
        "stale": stale,
        "signoff": signoffs[-1] if signoffs else None,
        "external_latest": externals[-1] if externals else None,
        "local_outcomes": [
            {
                "sensor_id": item.get("sensor_id") or "",
                "outcome": item.get("outcome") or "",
                "source": item.get("source") or "local_run",
            }
            for item in locals_found
        ],
    }


def _paths_for_spec(kernel: Kernel, spec_id: str, realization_paths: dict[str, list[str]]) -> list[str]:
    paths: list[str] = []
    if spec_id in realization_paths:
        paths.extend(realization_paths[spec_id])
    doc = kernel.by_id.get(spec_id)
    if doc and doc.level == "capability":
        realized = doc.data.get("realized_by")
        if isinstance(realized, dict):
            for cid in as_str_list(realized.get("components")):
                for p in realization_paths.get(cid, []):
                    if p not in paths:
                        paths.append(p)
    return paths


def build_acceptance_criteria(
    kernel: Kernel, change_slug: str, *, repo: Path | None = None
) -> dict[str, Any]:
    """Merged acceptance criteria view for CLI `criteria`, `checklist`, and MCP `get_acceptance_criteria`."""
    slug = (change_slug or "").strip()
    state, change = resolve_change(kernel, slug) if slug else (CHANGE_MISSING, None)
    if change is None or state not in {CHANGE_OPEN, CHANGE_PROMOTED}:
        return {
            "ok": False,
            "change": slug,
            "change_state": state,
            "unknown_change": slug,
            "lifecycle": {},
            "realization_paths": {},
            "evidence": {},
            "criteria": [],
        }

    repo_root = (repo or kernel.spec_root.parent).resolve()
    touched_ids = _change_touched_ids(change)
    change_criteria = success_criteria(change)
    change_sensors = success_sensors(change)

    spec_ids_scope = set(touched_ids)
    for row in change_criteria:
        if row.get("promise"):
            spec_ids_scope.add(row["promise"])
    for row in change_sensors:
        if row.get("promise"):
            spec_ids_scope.add(row["promise"])
    for sid in list(spec_ids_scope):
        doc = kernel.by_id.get(sid)
        if doc and doc.level == "capability":
            realized = doc.data.get("realized_by")
            if isinstance(realized, dict):
                for cid in as_str_list(realized.get("components")):
                    spec_ids_scope.add(cid)

    realization_paths: dict[str, list[str]] = {}
    for sid in sorted(spec_ids_scope):
        doc = kernel.by_id.get(sid)
        if doc is None:
            continue
        paths: list[str] = []
        for raw_paths in (
            dig(doc.data, "implementation", "realization", "paths"),
            dig(doc.data, "realization", "paths"),
        ):
            for p in as_str_list(raw_paths):
                if p not in paths:
                    paths.append(p)
        if paths:
            realization_paths[sid] = paths

    ev_state = _load_change_evidence_state(kernel, change, repo=repo_root)
    lifecycle = _change_lifecycle_snapshot(kernel, change)
    manifest_lc = ev_state["manifest"].get("lifecycle")
    if isinstance(manifest_lc, dict):
        if manifest_lc.get("acceptance"):
            lifecycle["acceptance"] = str(manifest_lc["acceptance"])
        if manifest_lc.get("activation"):
            lifecycle["activation"] = str(manifest_lc["activation"])
        lifecycle["merged_dark"] = lifecycle.get("bit") == "live" and (
            lifecycle.get("activation") == "off"
            or lifecycle.get("acceptance") == "pending"
        )

    sensors_by_id: dict[str, dict[str, Any]] = {}
    sensors_by_criterion: dict[str, list[dict[str, Any]]] = {}
    linked_sensor_indices: set[int] = set()

    for idx, sensor in enumerate(change_sensors):
        sid = str(sensor.get("id") or "").strip()
        if sid:
            sensors_by_id[sid] = sensor
        for cid in sensor.get("criteria") or []:
            sensors_by_criterion.setdefault(cid, []).append(sensor)
            linked_sensor_indices.add(idx)

    merged: list[dict[str, Any]] = []
    seen_criteria_ids: set[str] = set()

    # 1. Change packet criteria + linked sensors
    for crit in change_criteria:
        cid = crit["id"]
        seen_criteria_ids.add(cid)
        linked: list[dict[str, Any]] = []
        linked_ids: list[str] = []
        for chk_id in crit.get("checks") or []:
            sensor = sensors_by_id.get(chk_id)
            if sensor and sensor not in linked:
                linked.append(sensor)
                if chk_id not in linked_ids:
                    linked_ids.append(chk_id)
                for idx, s in enumerate(change_sensors):
                    if s is sensor:
                        linked_sensor_indices.add(idx)
        for sensor in sensors_by_criterion.get(cid) or []:
            if sensor not in linked:
                linked.append(sensor)
                sid = str(sensor.get("id") or "").strip()
                if sid and sid not in linked_ids:
                    linked_ids.append(sid)

        test_type = crit.get("test_type") or next(
            (s["test_type"] for s in linked if s.get("test_type")), ""
        )
        execution_mode = crit.get("execution_mode") or next(
            (s["execution_mode"] for s in linked if s.get("execution_mode")), ""
        )
        has_auto = any(s.get("sensor_type") == "automated" for s in linked)
        has_manual = any(s.get("sensor_type") == "manual" for s in linked)
        bound = any(bool(s.get("bound")) for s in linked)
        if has_auto and has_manual:
            sensor_type = "mixed"
        elif has_manual:
            sensor_type = "manual"
        elif has_auto:
            sensor_type = "automated"
        elif test_type == "manual" or execution_mode == "manual":
            sensor_type = "manual"
        else:
            sensor_type = "unbound"

        sensor_summaries: list[dict[str, Any]] = []
        for s in linked:
            sid = str(s.get("id") or "").strip()
            s_local = ev_state["local_sensors_by_sid"].get(sid) if sid else None
            s_ext = (ev_state["external_by_sid"].get(sid) or [None])[-1] if sid else None
            s_entry: dict[str, Any] = {
                "id": sid,
                "must": s.get("must") or "",
                "method": s.get("method") or "",
                "test_type": s.get("test_type") or "",
                "execution_mode": s.get("execution_mode") or "",
                "bound": bool(s.get("bound")),
                "sensor_type": s.get("sensor_type") or "automated",
                "expected": s.get("expected") or "",
                "evidence": s.get("evidence") or "none",
                "latest_outcome": (
                    (s_ext or {}).get("outcome")
                    or (s_local or {}).get("outcome")
                    or "not_run"
                ),
                "latest_source": (
                    (s_ext or {}).get("source")
                    or (s_local or {}).get("source")
                    or ""
                ),
            }
            if isinstance(s.get("manual"), dict):
                s_entry["manual"] = s["manual"]
            sensor_summaries.append(s_entry)

        promise = crit.get("promise") or ""
        merged.append(
            {
                "id": cid,
                "origin": "change_packet",
                "promise": promise,
                "outcome": crit.get("outcome") or "",
                "expected": crit.get("expected") or "",
                "exemption": crit.get("exemption") or "",
                "test_type": test_type,
                "execution_mode": execution_mode,
                "bound": bound,
                "sensor_type": sensor_type,
                "sensors": sensor_summaries,
                "realization_paths": _paths_for_spec(kernel, promise, realization_paths),
                "current_evidence": _criterion_evidence_summary(cid, linked_ids, ev_state),
            }
        )

    # 2. Standalone change sensors not attached to any criteria entry
    for idx, sensor in enumerate(change_sensors):
        if idx in linked_sensor_indices:
            continue
        sid = str(sensor.get("id") or f"sensor_{idx + 1}").strip()
        if sid in seen_criteria_ids:
            continue
        seen_criteria_ids.add(sid)
        promise = sensor.get("promise") or ""
        s_entry = {
            "id": sid,
            "must": sensor.get("must") or "",
            "method": sensor.get("method") or "",
            "test_type": sensor.get("test_type") or "",
            "execution_mode": sensor.get("execution_mode") or "",
            "bound": bool(sensor.get("bound")),
            "sensor_type": sensor.get("sensor_type") or "automated",
            "expected": sensor.get("expected") or "",
            "evidence": sensor.get("evidence") or "none",
        }
        if isinstance(sensor.get("manual"), dict):
            s_entry["manual"] = sensor["manual"]
        merged.append(
            {
                "id": sid,
                "origin": "change_sensor",
                "promise": promise,
                "outcome": sensor.get("must") or "",
                "expected": sensor.get("expected") or "",
                "exemption": "",
                "test_type": sensor.get("test_type") or "",
                "execution_mode": sensor.get("execution_mode") or "",
                "bound": bool(sensor.get("bound")),
                "sensor_type": sensor.get("sensor_type") or "automated",
                "sensors": [s_entry],
                "realization_paths": _paths_for_spec(kernel, promise, realization_paths),
                "current_evidence": _criterion_evidence_summary(sid, [sid], ev_state),
            }
        )

    # 3. Live spec acceptance_criteria from implementation.validation.acceptance_criteria
    for sid in sorted(spec_ids_scope):
        doc = kernel.by_id.get(sid)
        if doc is None:
            continue
        raw_ac = dig(doc.data, "implementation", "validation", "acceptance_criteria")
        if not isinstance(raw_ac, list):
            continue
        for ac_idx, item in enumerate(raw_ac):
            if isinstance(item, str) and item.strip():
                cid = f"{sid}.ac_{ac_idx + 1}"
                outcome = item.strip()
                expected = ""
                tt = ""
                em = ""
            elif isinstance(item, dict):
                cid = str(item.get("id") or f"{sid}.ac_{ac_idx + 1}").strip()
                outcome = str(
                    item.get("outcome")
                    or item.get("description")
                    or item.get("must")
                    or item.get("text")
                    or ""
                ).strip()
                expected = str(item.get("expected") or "").strip()
                tt = item["test_type"].strip() if isinstance(item.get("test_type"), str) else ""
                em = (
                    item["execution_mode"].strip()
                    if isinstance(item.get("execution_mode"), str)
                    else ""
                )
            else:
                continue
            if not outcome or cid in seen_criteria_ids:
                continue
            seen_criteria_ids.add(cid)
            is_manual = tt == "manual" or em == "manual"
            merged.append(
                {
                    "id": cid,
                    "origin": "live_spec",
                    "promise": sid,
                    "outcome": outcome,
                    "expected": expected,
                    "exemption": "",
                    "test_type": tt,
                    "execution_mode": em,
                    "bound": False,
                    "sensor_type": "manual" if is_manual else "unbound",
                    "sensors": [],
                    "realization_paths": _paths_for_spec(kernel, sid, realization_paths),
                    "current_evidence": _criterion_evidence_summary(cid, [], ev_state),
                }
            )

    return {
        "ok": True,
        "change": slug,
        "change_state": state,
        "unknown_change": "",
        "lifecycle": lifecycle,
        "realization_paths": realization_paths,
        "evidence": {
            "manifest_exists": bool(ev_state["staleness"].get("exists", False)),
            "stale": bool(ev_state["staleness"].get("stale", False)),
            "stale_reasons": list(ev_state["staleness"].get("stale_reasons") or []),
            "latest_run_id": str(ev_state["staleness"].get("latest_run_id") or ""),
            "sources_present": ev_state["sources_present"],
            "signoffs": ev_state["signoffs"],
            "external_evidence": ev_state["external_evidence"],
        },
        "criteria": merged,
    }


def format_acceptance_criteria(payload: dict[str, Any]) -> str:
    lines = ["criteria", f"change: {payload.get('change') or ''}"]
    if payload.get("unknown_change"):
        lines.append(f"unknown_change: {payload['unknown_change']}")
        return "\n".join(lines) + "\n"
    lc = payload.get("lifecycle") or {}
    if lc:
        lines.append(
            f"lifecycle: bit={lc.get('bit', 'live')}, "
            f"acceptance={lc.get('acceptance', 'accepted')}, "
            f"activation={lc.get('activation', 'on')}"
        )
    ev = payload.get("evidence") or {}
    sources = ev.get("sources_present") or []
    lines.append(f"evidence_sources: {', '.join(sources) if sources else 'none'}")
    if ev.get("stale"):
        reasons = ", ".join(ev.get("stale_reasons") or ["stale"])
        lines.append(f"evidence_stale: true ({reasons})")
    rpaths = payload.get("realization_paths") or {}
    if rpaths:
        lines.append("realization_paths:")
        for sid in sorted(rpaths):
            lines.append(f"  {sid}: {', '.join(rpaths[sid])}")
    items = payload.get("criteria") or []
    lines.append("items:")
    if not items:
        lines.append("  (none)")
    for row in items:
        lines.append(f"  - id: {row.get('id') or ''}")
        lines.append(f"    origin: {row.get('origin') or ''}")
        if row.get("promise"):
            lines.append(f"    promise: {row['promise']}")
        if row.get("outcome"):
            lines.append(f"    outcome: {row['outcome']}")
        if row.get("test_type"):
            lines.append(f"    test_type: {row['test_type']}")
        if row.get("execution_mode"):
            lines.append(f"    execution_mode: {row['execution_mode']}")
        lines.append(f"    sensor_type: {row.get('sensor_type') or 'unbound'}")
        lines.append(f"    bound: {'true' if row.get('bound') else 'false'}")
        cev = row.get("current_evidence") or {}
        lines.append(
            f"    evidence_status: {cev.get('status') or 'not_run'}"
            + (f" (source={cev['source']})" if cev.get("source") else "")
        )
    return "\n".join(lines) + "\n"


def format_checklist(payload: dict[str, Any]) -> str:
    """Clean, non-technical QA checklist omitting raw engineering diagnostics."""
    slug = str(payload.get("change") or "")
    if payload.get("unknown_change"):
        return f"Unknown change: {payload['unknown_change']}\n"

    all_criteria = payload.get("criteria") or []
    manual_or_acceptance = [
        item
        for item in all_criteria
        if item.get("sensor_type") in {"manual", "mixed"}
        or item.get("test_type") == "manual"
        or item.get("execution_mode") == "manual"
        or item.get("origin") == "live_spec"
    ]
    shown = manual_or_acceptance if manual_or_acceptance else all_criteria

    lc = payload.get("lifecycle") or {}
    acceptance = str(lc.get("acceptance") or "accepted")
    ev = payload.get("evidence") or {}

    lines = [
        f"# QA Checklist — {slug}",
        "",
        f"Acceptance: {acceptance}",
    ]
    if ev.get("stale"):
        lines.append("Note: Recorded evidence is out of date with the latest spec or commit.")
    lines.append("")

    if not shown:
        lines.append("No acceptance criteria declared for this change.")
        return "\n".join(lines) + "\n"

    for item in shown:
        cid = str(item.get("id") or "")
        outcome_text = str(item.get("outcome") or "").strip()
        expected_text = str(item.get("expected") or "").strip()
        cev = item.get("current_evidence") or {}
        status = str(cev.get("status") or "not_run").lower()
        if status in {"passed", "pass"}:
            box = "[x]"
        elif status in {"failed", "fail", "rejected", "error", "infra_error", "timeout"}:
            box = "[!]"
        elif status == "deferred":
            box = "[~]"
        else:
            box = "[ ]"
        headline = f"- {box} **{cid}**"
        if outcome_text:
            headline += f" — {outcome_text}"
        lines.append(headline)
        if expected_text:
            lines.append(f"  Expected: {expected_text}")
        # Include human-readable manual steps if declared, never argv/unittest/exit codes
        for sensor in item.get("sensors") or []:
            manual_cfg = sensor.get("manual")
            if isinstance(manual_cfg, dict):
                steps = manual_cfg.get("steps")
                if isinstance(steps, list) and steps:
                    lines.append("  Steps:")
                    for step in steps:
                        if isinstance(step, str) and step.strip():
                            lines.append(f"    - {step.strip()}")
                m_exp = str(manual_cfg.get("expected") or "").strip()
                if m_exp and m_exp != expected_text:
                    lines.append(f"  Expected: {m_exp}")
        signoff = cev.get("signoff")
        if isinstance(signoff, dict):
            rev = str(signoff.get("reviewer") or "").strip()
            so_out = str(signoff.get("outcome") or "").strip()
            so_notes = str(signoff.get("notes") or "").strip()
            detail = f"  Sign-off: {so_out} by {rev}" if rev else f"  Sign-off: {so_out}"
            if so_notes:
                detail += f" — {so_notes}"
            lines.append(detail)

    lines.append("")
    lines.append(
        f'To sign off an item: specplane checklist --change {slug} --sign-off <criterion_id> --reviewer "<name>"'
    )
    return "\n".join(lines) + "\n"


def _preserved_manifest_revision(
    existing_manifest: dict[str, Any],
    *,
    current_spec_rev: str,
    current_commit: str,
    fallback_commit: str = "",
) -> dict[str, Any]:
    """Preserve prior local_run revision & staleness when writing non-local_run evidence."""
    existing_sensors = existing_manifest.get("sensors")
    has_local_sensors = isinstance(existing_sensors, list) and len(existing_sensors) > 0
    if not has_local_sensors:
        return {
            "spec_revision": current_spec_rev,
            "commit_sha": fallback_commit or current_commit,
            "stale": False,
            "stale_reasons": [],
        }
    local_spec_rev = str(
        existing_manifest.get("local_run_spec_revision")
        or existing_manifest.get("spec_revision")
        or ""
    )
    local_commit = str(
        existing_manifest.get("local_run_commit_sha")
        or existing_manifest.get("commit_sha")
        or ""
    )
    reasons: list[str] = []
    if local_spec_rev != current_spec_rev:
        reasons.append("spec_revision_changed")
    if (local_commit or current_commit) and local_commit != current_commit:
        reasons.append("commit_sha_changed")
    return {
        "spec_revision": local_spec_rev or current_spec_rev,
        "commit_sha": local_commit or fallback_commit or current_commit,
        "local_run_spec_revision": local_spec_rev,
        "local_run_commit_sha": local_commit,
        "stale": bool(reasons),
        "stale_reasons": reasons,
    }


def sign_off_criterion(
    kernel: Kernel,
    change_slug: str,
    *,
    repo: Path,
    criterion_id: str,
    reviewer: str,
    outcome: str = "passed",
    notes: str = "",
) -> dict[str, Any]:
    """Record a human/founder QA sign-off into .specplane/evidence and evidence.json, updating acceptance."""
    slug = (change_slug or "").strip()
    clean_cid = (criterion_id or "").strip()
    clean_reviewer = (reviewer or "").strip()
    clean_outcome = (outcome or "passed").strip().lower()
    if not clean_cid:
        raise ValueError("criterion_id is required")
    if not clean_reviewer:
        raise ValueError("reviewer is required")
    if clean_outcome not in SIGNOFF_OUTCOMES:
        raise ValueError(
            f"invalid sign-off outcome '{outcome}' (expected one of: {', '.join(sorted(SIGNOFF_OUTCOMES))})"
        )

    state, change = resolve_change(kernel, slug) if slug else (CHANGE_MISSING, None)
    if change is None or state not in {CHANGE_OPEN, CHANGE_PROMOTED}:
        return {
            "ok": False,
            "change": slug,
            "unknown_change": slug,
            "error": f"unknown change: {slug}",
        }

    repo_root = repo.resolve()
    criteria_payload = build_acceptance_criteria(kernel, slug, repo=repo_root)
    declared_criteria = criteria_payload.get("criteria") or []
    declared_cids = {
        str(item.get("id") or "").strip()
        for item in declared_criteria
        if str(item.get("id") or "").strip()
    }
    if declared_cids and clean_cid not in declared_cids:
        raise ValueError(
            f"unknown criterion_id '{clean_cid}' for change '{slug}' "
            f"(declared: {', '.join(sorted(declared_cids))})"
        )

    run_id = f"{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}_{uuid.uuid4().hex[:8]}"
    timestamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    spec_revision = _spec_revision_fingerprint(kernel, change)
    commit_sha = _git_revision(repo_root)

    entry = {
        "run_id": run_id,
        "timestamp": timestamp,
        "source": "human_signoff",
        "criterion_id": clean_cid,
        "reviewer": clean_reviewer,
        "outcome": clean_outcome,
        "notes": (notes or "").strip(),
        "spec_revision": spec_revision,
        "commit_sha": commit_sha,
    }

    # Write immutable local sign-off record
    record_payload = {
        "schema": "specplane-signoff/v1",
        "source": "human_signoff",
        "run_id": run_id,
        "timestamp": timestamp,
        "change_id": slug,
        "spec_revision": spec_revision,
        "commit_sha": commit_sha,
        "signoff": entry,
    }
    evidence_record_path = ""
    try:
        ev_dir = repo_root / ".specplane" / "evidence" / slug
        ensure_dot_specplane_gitignore(repo_root / ".specplane")
        ev_dir.mkdir(parents=True, exist_ok=True)
        ev_file = ev_dir / f"{run_id}.json"
        ev_file.write_text(json.dumps(record_payload, indent=2) + "\n", encoding="utf-8")
        evidence_record_path = ev_file.as_posix()
    except OSError:
        evidence_record_path = ""

    # Merge into committed specs/changes/<slug>/evidence.json
    manifest_file = change.path / "evidence.json"
    existing_manifest = _read_manifest_dict(change)
    existing_signoffs = [
        row for row in (existing_manifest.get("signoffs") or []) if isinstance(row, dict)
    ]
    updated_signoffs = [*existing_signoffs, entry]

    # Compute updated acceptance from latest sign-off per criterion + required criteria on change
    latest_by_cid: dict[str, str] = {}
    for row in updated_signoffs:
        rcid = str(row.get("criterion_id") or "").strip()
        rout = str(row.get("outcome") or "").strip().lower()
        if rcid and rout:
            latest_by_cid[rcid] = rout

    manual_cids = [
        str(item.get("id") or "")
        for item in declared_criteria
        if item.get("sensor_type") in {"manual", "mixed"}
        or item.get("test_type") == "manual"
        or item.get("execution_mode") == "manual"
    ]
    live_spec_cids = [
        str(item.get("id") or "")
        for item in declared_criteria
        if item.get("origin") == "live_spec" and str(item.get("id") or "").strip()
    ]
    required_cids = manual_cids if manual_cids else live_spec_cids

    latest_outcomes = set(latest_by_cid.values())
    if "rejected" in latest_outcomes or "failed" in latest_outcomes:
        new_acceptance = "rejected"
    elif "deferred" in latest_outcomes:
        new_acceptance = "deferred"
    elif required_cids and not all(latest_by_cid.get(cid) == "passed" for cid in required_cids):
        new_acceptance = "pending"
    elif latest_by_cid and all(val == "passed" for val in latest_by_cid.values()):
        new_acceptance = "accepted"
    else:
        new_acceptance = "pending"

    lifecycle = _change_lifecycle_snapshot(kernel, change)
    if isinstance(existing_manifest.get("lifecycle"), dict):
        lifecycle = {**lifecycle, **existing_manifest["lifecycle"]}
    lifecycle["acceptance"] = new_acceptance
    lifecycle["merged_dark"] = lifecycle.get("bit") == "live" and (
        lifecycle.get("activation") == "off" or new_acceptance == "pending"
    )

    rev_fields = _preserved_manifest_revision(
        existing_manifest,
        current_spec_rev=spec_revision,
        current_commit=commit_sha,
    )
    sources_present = _collect_manifest_sources(existing_manifest, "human_signoff")
    manifest_payload: dict[str, Any] = {
        **existing_manifest,
        "schema": "specplane-evidence/v1",
        "source": str(existing_manifest.get("source") or "human_signoff"),
        "sources_present": sources_present,
        "change_id": slug,
        "latest_run_id": run_id,
        "timestamp": timestamp,
        **rev_fields,
        "acceptance": new_acceptance,
        "lifecycle": lifecycle,
        "signoffs": updated_signoffs,
    }
    evidence_manifest_path = ""
    try:
        manifest_file.write_text(
            json.dumps(manifest_payload, indent=2) + "\n", encoding="utf-8"
        )
        evidence_manifest_path = manifest_file.as_posix()
    except OSError:
        evidence_manifest_path = ""

    return {
        "ok": True,
        "change": slug,
        "run_id": run_id,
        "timestamp": timestamp,
        "source": "human_signoff",
        "sources_present": sources_present,
        "signoff": entry,
        "acceptance": new_acceptance,
        "lifecycle": lifecycle,
        "evidence_record_path": evidence_record_path,
        "evidence_manifest_path": evidence_manifest_path,
    }


def record_external_evidence(
    kernel: Kernel,
    change_slug: str,
    *,
    repo: Path,
    criterion_id: str,
    outcome: str,
    test_type: str,
    runner: str,
    commit_sha: str = "",
    artifact_refs: list[str] | None = None,
    notes: str = "",
    sensor_id: str = "",
) -> dict[str, Any]:
    """Persist structured external QA agent evidence tagged source='external_agent'."""
    slug = (change_slug or "").strip()
    clean_cid = (criterion_id or "").strip()
    raw_outcome = (outcome or "").strip().lower()
    clean_outcome = _EXTERNAL_OUTCOME_ALIASES.get(raw_outcome, raw_outcome)
    clean_test_type = (test_type or "").strip()
    clean_runner = (runner or "").strip()
    if not clean_cid:
        raise ValueError("criterion_id is required")
    if clean_outcome not in EXTERNAL_OUTCOMES:
        raise ValueError(
            f"invalid outcome '{outcome}' (expected one of: {', '.join(sorted(EXTERNAL_OUTCOMES))})"
        )
    if not clean_test_type or clean_test_type not in TEST_TYPES:
        raise ValueError(
            f"invalid test_type '{test_type}' (expected one of: {', '.join(sorted(TEST_TYPES))})"
        )
    if not clean_runner:
        raise ValueError("runner is required")

    clean_refs: list[str] = []
    if artifact_refs is not None:
        if not isinstance(artifact_refs, (list, tuple)):
            raise ValueError("artifact_refs must be a list of non-empty strings")
        for item in artifact_refs:
            if not isinstance(item, str) or not item.strip():
                raise ValueError("artifact_refs must be a list of non-empty strings")
            val = item.strip()
            if val not in clean_refs:
                clean_refs.append(val)

    state, change = resolve_change(kernel, slug) if slug else (CHANGE_MISSING, None)
    if change is None or state not in {CHANGE_OPEN, CHANGE_PROMOTED}:
        return {
            "ok": False,
            "change": slug,
            "unknown_change": slug,
            "error": f"unknown change: {slug}",
        }

    repo_root = repo.resolve()
    run_id = f"{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}_{uuid.uuid4().hex[:8]}"
    timestamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    spec_revision = _spec_revision_fingerprint(kernel, change)
    head_commit = _git_revision(repo_root)
    effective_commit = (commit_sha or "").strip() or head_commit

    entry = {
        "run_id": run_id,
        "timestamp": timestamp,
        "source": "external_agent",
        "criterion_id": clean_cid,
        "sensor_id": (sensor_id or "").strip(),
        "outcome": clean_outcome,
        "test_type": clean_test_type,
        "runner": clean_runner,
        "commit_sha": effective_commit,
        "artifact_refs": clean_refs,
        "notes": (notes or "").strip(),
        "spec_revision": spec_revision,
    }

    # Write immutable local record to <repo>/.specplane/evidence/<slug>/<run_id>.json
    record_payload = {
        "schema": "specplane-external-evidence/v1",
        "source": "external_agent",
        "run_id": run_id,
        "timestamp": timestamp,
        "change_id": slug,
        "spec_revision": spec_revision,
        "commit_sha": effective_commit,
        "entry": entry,
    }
    evidence_record_path = ""
    try:
        ev_dir = repo_root / ".specplane" / "evidence" / slug
        ensure_dot_specplane_gitignore(repo_root / ".specplane")
        ev_dir.mkdir(parents=True, exist_ok=True)
        ev_file = ev_dir / f"{run_id}.json"
        ev_file.write_text(json.dumps(record_payload, indent=2) + "\n", encoding="utf-8")
        evidence_record_path = ev_file.as_posix()
    except OSError:
        evidence_record_path = ""

    # Merge into committed specs/changes/<slug>/evidence.json preserving prior local_run sensors
    manifest_file = change.path / "evidence.json"
    existing_manifest = _read_manifest_dict(change)
    existing_external = [
        row
        for row in (existing_manifest.get("external_evidence") or [])
        if isinstance(row, dict)
    ]
    updated_external = [*existing_external, entry]
    lifecycle = (
        existing_manifest["lifecycle"]
        if isinstance(existing_manifest.get("lifecycle"), dict)
        else _change_lifecycle_snapshot(kernel, change)
    )
    rev_fields = _preserved_manifest_revision(
        existing_manifest,
        current_spec_rev=spec_revision,
        current_commit=head_commit,
        fallback_commit=effective_commit,
    )
    sources_present = _collect_manifest_sources(existing_manifest, "external_agent")

    manifest_payload: dict[str, Any] = {
        **existing_manifest,
        "schema": "specplane-evidence/v1",
        "source": str(existing_manifest.get("source") or "external_agent"),
        "sources_present": sources_present,
        "change_id": slug,
        "latest_run_id": run_id,
        "timestamp": timestamp,
        **rev_fields,
        "lifecycle": lifecycle,
        "external_evidence": updated_external,
    }
    evidence_manifest_path = ""
    try:
        manifest_file.write_text(
            json.dumps(manifest_payload, indent=2) + "\n", encoding="utf-8"
        )
        evidence_manifest_path = manifest_file.as_posix()
    except OSError:
        evidence_manifest_path = ""

    return {
        "ok": True,
        "change": slug,
        "run_id": run_id,
        "timestamp": timestamp,
        "source": "external_agent",
        "sources_present": sources_present,
        "entry": entry,
        "evidence_record_path": evidence_record_path,
        "evidence_manifest_path": evidence_manifest_path,
    }


# ---------------------------------------------------------------------------
# Slice 1: Viewer runtime hint, shared ChangeProjection, and PR summary
# ---------------------------------------------------------------------------

VIEWER_HINT_REL = Path(".specplane") / "viewer.json"
COMMON_VIEWER_HINT_NAME = "specplane-viewer.json"


def git_common_dir(repo_dir: Path) -> Path | None:
    """Return resolved git common dir shared across worktrees, or None outside git."""
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo_dir.resolve()), "rev-parse", "--git-common-dir"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    raw = proc.stdout.strip()
    if not raw:
        return None
    cand = Path(raw)
    if not cand.is_absolute():
        cand = repo_dir.resolve() / cand
    try:
        return cand.resolve()
    except OSError:
        return cand


def viewer_hint_path(config_dir: Path) -> Path:
    return config_dir.resolve() / VIEWER_HINT_REL


def _is_pid_alive(pid: Any) -> bool:
    if isinstance(pid, bool):
        return False
    try:
        pid_int = int(pid)
    except (TypeError, ValueError):
        return False
    if pid_int <= 0:
        return False
    try:
        os.kill(pid_int, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def ensure_dot_specplane_gitignore(dot_dir: Path) -> None:
    """Lazily write .specplane/.gitignore containing '*' so local runtime files stay untracked on upgraded repos."""
    try:
        dot_dir.mkdir(parents=True, exist_ok=True)
        gi = dot_dir / ".gitignore"
        if not gi.exists():
            gi.write_text(
                "# Auto-generated by SpecPlane; local runtime artifacts are never committed.\n*\n",
                encoding="utf-8",
            )
    except OSError:
        pass


def write_viewer_hint(
    config_dir: Path,
    *,
    url: str,
    port: int,
    pid: int,
    spec_root: Path,
) -> Path:
    cfg = config_dir.resolve()
    sroot = spec_root.resolve()
    common = git_common_dir(cfg)
    try:
        rel_spec = sroot.relative_to(cfg).as_posix()
    except ValueError:
        rel_spec = "specs"
    hint_file = viewer_hint_path(cfg)
    ensure_dot_specplane_gitignore(hint_file.parent)
    hint_file.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "url": str(url).rstrip("/") + "/",
        "port": int(port),
        "pid": int(pid),
        "spec_root": str(sroot),
        "worktree": cfg.name,
        "rel_spec": rel_spec,
    }
    if common is not None:
        payload["git_common_dir"] = str(common)
    text = json.dumps(payload, indent=2) + "\n"
    hint_file.write_text(text, encoding="utf-8")
    if common is not None:
        try:
            if common.is_dir():
                (common / COMMON_VIEWER_HINT_NAME).write_text(text, encoding="utf-8")
        except OSError:
            pass
    return hint_file


def _unlink_hint_if_pid_matches(hint_file: Path, pid: int | None) -> None:
    try:
        if not hint_file.is_file():
            return
    except OSError:
        return
    if pid is not None:
        try:
            stored = json.loads(hint_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            stored = None
        if isinstance(stored, dict):
            try:
                stored_pid = int(stored.get("pid"))
            except (TypeError, ValueError):
                stored_pid = None
            if stored_pid is not None and stored_pid != int(pid):
                return
    try:
        hint_file.unlink()
    except OSError:
        return


def remove_viewer_hint(config_dir: Path, *, pid: int | None = None) -> None:
    cfg = config_dir.resolve()
    _unlink_hint_if_pid_matches(viewer_hint_path(cfg), pid)
    common = git_common_dir(cfg)
    if common is not None:
        _unlink_hint_if_pid_matches(common / COMMON_VIEWER_HINT_NAME, pid)


def read_active_viewer_hint(
    config_dir: Path,
    *,
    spec_root: Path | None = None,
) -> dict[str, Any] | None:
    cfg = config_dir.resolve()
    hint_file = viewer_hint_path(cfg)
    if hint_file.is_file():
        try:
            stored = json.loads(hint_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            stored = None
        if isinstance(stored, dict):
            url = str(stored.get("url") or "").strip()
            stored_root = str(stored.get("spec_root") or "").strip()
            root_ok = True
            if spec_root is not None and stored_root:
                try:
                    root_ok = Path(stored_root).resolve() == spec_root.resolve()
                except OSError:
                    root_ok = False
            if url.startswith("http://127.0.0.1:") and _is_pid_alive(stored.get("pid")) and root_ok:
                return stored

    common = git_common_dir(cfg)
    if common is None:
        return None
    shared_file = common / COMMON_VIEWER_HINT_NAME
    try:
        if not shared_file.is_file():
            return None
        stored = json.loads(shared_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(stored, dict):
        return None
    url = str(stored.get("url") or "").strip()
    if not url.startswith("http://127.0.0.1:"):
        return None
    if not _is_pid_alive(stored.get("pid")):
        return None
    if str(stored.get("git_common_dir") or "") != str(common):
        return None
    if spec_root is not None:
        stored_rel = str(stored.get("rel_spec") or "specs")
        try:
            my_rel = spec_root.resolve().relative_to(cfg).as_posix()
        except ValueError:
            return None
        if my_rel != stored_rel:
            return None
    result = dict(stored)
    result["shared_common_dir"] = True
    return result


def format_viewer_change_url(
    base_url: str,
    slug: str,
    *,
    worktree: str | None = None,
) -> str:
    base = str(base_url).rstrip("/") + "/"
    wt = str(worktree or "").strip()
    if wt:
        return f"{base}?wt={quote(wt, safe='')}&focus={quote(str(slug).strip(), safe='')}&tab=change"
    return f"{base}?focus={quote(str(slug).strip(), safe='')}&tab=change"


def resolve_viewer_review_link(
    config_dir: Path,
    slug: str,
    *,
    spec_root: Path | None = None,
) -> dict[str, Any]:
    cmd = f"specplane view --open --change {slug}"
    hint = read_active_viewer_hint(config_dir, spec_root=spec_root)
    if hint is None:
        return {"running": False, "url": None, "command": cmd}
    cur_wt = config_dir.resolve().name
    wt_param: str | None = None
    if hint.get("shared_common_dir") and str(hint.get("worktree") or "") != cur_wt:
        wt_param = cur_wt
    return {
        "running": True,
        "url": format_viewer_change_url(str(hint["url"]), slug, worktree=wt_param),
        "command": cmd,
    }


def _open_slugs_for_context(
    kernel: Kernel,
    bodies: list[dict[str, Any]],
    change_slug: str | None,
) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    if change_slug:
        ch = resolve_open_change(kernel, change_slug)
        if ch is not None:
            seen.add(ch.change_id)
            ordered.append(ch.change_id)
    for body in bodies:
        for item in body.get("in_flight") or []:
            cid = str(item.get("id") or "").strip()
            if cid and cid not in seen:
                if resolve_open_change(kernel, cid) is not None:
                    seen.add(cid)
                    ordered.append(cid)
    return ordered


def _review_prompts_for_slugs(
    kernel: Kernel,
    slugs: list[str],
    *,
    config_dir: Path | None = None,
) -> list[dict[str, Any]]:
    prompts: list[dict[str, Any]] = []
    for slug in slugs:
        proj = build_change_projection(kernel, slug, config_dir=config_dir)
        if proj is None:
            continue
        prompt = proj.get("review_prompt") or {}
        if str(prompt.get("tier") or "") == "silent":
            continue
        if str(prompt.get("message") or "").strip():
            prompts.append(
                {
                    "change_id": slug,
                    "tier": prompt.get("tier"),
                    "risk_tier": prompt.get("risk_tier"),
                    "triggers": list(prompt.get("triggers") or []),
                    "running": bool(prompt.get("running")),
                    "url": prompt.get("url"),
                    "command": prompt.get("command"),
                    "message": prompt.get("message"),
                }
            )
    return prompts


def _doc_snapshot(doc: SpecDoc | None) -> dict[str, Any] | None:
    if doc is None:
        return None
    meta = doc.meta or {}
    resps = doc.data.get("responsibilities")
    resp_count = len(resps) if isinstance(resps, list) else 0
    return {
        "id": doc.spec_id,
        "level": doc.level,
        "purpose": str(doc.data.get("purpose") or "").strip(),
        "status": str(meta.get("status") or "").strip(),
        "version": str(meta.get("version") or "").strip(),
        "responsibilities_count": resp_count,
    }


def _compute_patch_field_diffs(
    doc: SpecDoc | None,
    patch: dict[str, Any],
    target_id: str,
) -> list[dict[str, Any]]:
    """Compute non-mutating before/after field diffs for a delta.yaml patch block."""
    if doc is None or not isinstance(patch, dict) or not patch:
        return []
    before_data = copy.deepcopy(doc.data)
    after_data = copy.deepcopy(doc.data)
    diffs: list[dict[str, Any]] = []

    if "set_status" in patch:
        want = str(patch.get("set_status") or "").strip()
        found_b, cur_b = _get_dot_path(before_data, "meta.status")
        diffs.append(
            {
                "op": "set_status",
                "path": "meta.status",
                "before": cur_b if found_b else None,
                "after": want,
            }
        )

    raw_set = patch.get("set")
    if isinstance(raw_set, dict):
        for dot_path, val in raw_set.items():
            found_b, cur_b = _get_dot_path(before_data, dot_path)
            before_val = copy.deepcopy(cur_b) if found_b else None
            after_val = copy.deepcopy(val)
            entry_diff: dict[str, Any] = {
                "op": "set",
                "path": str(dot_path),
                "before": before_val,
                "after": after_val,
            }
            if isinstance(before_val, list) and isinstance(after_val, list):
                item_lines, dropped = _diff_keyed_lists(before_val, after_val)
                if item_lines:
                    entry_diff["item_diffs"] = item_lines
                if dropped:
                    entry_diff["dropped_items"] = dropped
            diffs.append(entry_diff)

    raw_append = patch.get("append")
    if isinstance(raw_append, dict):
        for dot_path, items in raw_append.items():
            if not isinstance(items, list):
                continue
            found_b, cur_b = _get_dot_path(before_data, dot_path)
            before_list = copy.deepcopy(cur_b) if found_b and isinstance(cur_b, list) else []
            diffs.append(
                {
                    "op": "append",
                    "path": str(dot_path),
                    "before": before_list,
                    "after": copy.deepcopy(items),
                    "item_diffs": [f"+ {_fmt_diff_elem(it)}" for it in items],
                }
            )

    raw_remove = patch.get("remove")
    if isinstance(raw_remove, dict):
        for dot_path, keys in raw_remove.items():
            if not isinstance(keys, list):
                continue
            found_b, cur_b = _get_dot_path(before_data, dot_path)
            before_list = copy.deepcopy(cur_b) if found_b and isinstance(cur_b, list) else []
            diffs.append(
                {
                    "op": "remove",
                    "path": str(dot_path),
                    "before": before_list,
                    "after": copy.deepcopy(keys),
                    "item_diffs": [f"- {str(k).strip()}" for k in keys],
                }
            )

    problems = _apply_delta_patch(after_data, patch, target_id)
    if problems:
        for d in diffs:
            d["warnings"] = list(problems)
    return diffs


def _read_decision_body_preview(change: Change, *, max_chars: int = 800) -> str:
    path = change.path / "decision.md"
    if not path.is_file():
        return ""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return ""
    _loaded, body, _err = _parse_front_matter_text(text)
    cleaned = (body if _loaded is not None else text).strip()
    if len(cleaned) > max_chars:
        return cleaned[: max_chars - 1].rstrip() + "…"
    return cleaned


def _collect_change_evidence_summary(
    kernel: Kernel,
    change: Change,
    *,
    repo: Path | None = None,
) -> dict[str, Any]:
    criteria = success_criteria(change)
    sensors = success_sensors(change)
    recorded = _latest_recorded_sensor_outcomes(kernel, change)
    manifest_data: dict[str, Any] = {}
    manifest_path = change.path / "evidence.json"
    if manifest_path.is_file():
        try:
            loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                manifest_data = loaded
        except (OSError, json.JSONDecodeError):
            manifest_data = {}

    bound_count = 0
    must_not_count = 0
    passed_count = 0
    failed_count = 0
    not_run_count = 0
    manual_count = 0
    sensor_rows: list[dict[str, Any]] = []
    for s in sensors:
        sid = str(s.get("id") or "").strip()
        is_manual = s.get("sensor_type") == "manual"
        is_bound = bool(s.get("bound"))
        raw_pol = str(s.get("polarity") or "positive").strip().lower()
        is_must_not = bool(s.get("must_not")) or raw_pol in {"negative", "must_not"}
        polarity = "must_not" if is_must_not else "must"
        if is_bound:
            bound_count += 1
        if is_manual:
            manual_count += 1
        if is_must_not:
            must_not_count += 1
        outcome = recorded.get(sid, "") if sid else ""
        if outcome in {"pass", "passed", "ok"}:
            status = "passed"
            passed_count += 1
        elif outcome in {"fail", "failed", "error", "timeout"}:
            status = outcome
            failed_count += 1
        else:
            status = "not_run"
            not_run_count += 1
        sensor_rows.append(
            {
                "id": sid,
                "promise": str(s.get("promise") or ""),
                "polarity": polarity,
                "claim": str(s.get("must") or ""),
                "evidence": str(s.get("evidence") or "none"),
                "sensor_type": "manual" if is_manual else "automated",
                "bound": is_bound,
                "status": status,
                "criteria": list(s.get("criteria") or []),
            }
        )

    staleness = {"exists": False, "stale": False, "stale_reasons": []}
    if change.open and manifest_path.is_file():
        staleness = check_evidence_staleness(
            kernel, change, repo=(repo or kernel.spec_root.parent).resolve()
        )

    return {
        "criteria_total": len(criteria),
        "sensors_total": len(sensors),
        "bound_count": bound_count,
        "must_not_count": must_not_count,
        "passed_count": passed_count,
        "failed_count": failed_count,
        "not_run_count": not_run_count,
        "manual_count": manual_count,
        "manifest_exists": bool(manifest_path.is_file()),
        "latest_run_id": str(manifest_data.get("latest_run_id") or ""),
        "stale": bool(staleness.get("stale")),
        "stale_reasons": list(staleness.get("stale_reasons") or []),
        "criteria": criteria,
        "sensors": sensor_rows,
    }


PROMOTION_SNAPSHOT_FILENAME = "promotion_snapshot.json"


def _build_promotion_snapshot(
    kernel: Kernel,
    change: Change,
    *,
    stamp: str,
    config_dir: Path | None = None,
) -> dict[str, Any] | None:
    """Capture pre-promotion Intent-Diff snapshot before live specs are mutated."""
    try:
        proj = build_change_projection(
            kernel,
            change.path.name,
            config_dir=config_dir,
            _skip_overlaps=True,
        )
    except Exception:
        return None
    if proj is None:
        return None
    return {
        "schema": "specplane-promotion-snapshot/v1",
        "change_id": change.path.name,
        "captured_at": stamp,
        "diffs": copy.deepcopy(proj.get("diffs") or []),
        "subgraph": copy.deepcopy(proj.get("subgraph") or {}),
        "risk_tier": str(proj.get("risk_tier") or "review"),
        "triggers": list((proj.get("review_prompt") or {}).get("triggers") or []),
    }


def _load_promotion_snapshot(change: Change) -> dict[str, Any] | None:
    path = change.path / PROMOTION_SNAPSHOT_FILENAME
    if not path.is_file():
        return None
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(loaded, dict):
        return None
    if not isinstance(loaded.get("diffs"), list):
        return None
    return loaded


def _reconstruct_git_before_doc(
    spec_root: Path,
    doc_path: Path,
    promoted_commit: str,
) -> SpecDoc | None:
    """Load the spec document as it existed at <promoted_commit>^ via git show."""
    sha = str(promoted_commit or "").strip()
    if not sha or not re.fullmatch(r"[0-9a-fA-F]{7,40}", sha):
        return None
    if not _git_in_repo(spec_root):
        return None
    try:
        top_proc = subprocess.run(
            ["git", "-C", str(spec_root), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if top_proc.returncode != 0:
            return None
        repo_root = Path(top_proc.stdout.strip()).resolve()
        rel = doc_path.resolve().relative_to(repo_root).as_posix()
        parent_proc = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--verify", f"{sha}^"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if parent_proc.returncode != 0:
            return None
        show_proc = subprocess.run(
            ["git", "-C", str(repo_root), "show", f"{sha}^:{rel}"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if show_proc.returncode != 0 or not show_proc.stdout.strip():
            return None
        data = yaml.safe_load(show_proc.stdout)
        if not isinstance(data, dict):
            return None
        meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
        spec_id = str(meta.get("id") or doc_path.stem).strip()
        level = str(meta.get("level") or (spec_id.split(".", 1)[0] if "." in spec_id else "")).strip()
        spec_type = str(meta.get("type") or "").strip() or None
        return SpecDoc(
            path=doc_path,
            data=data,
            meta=meta,
            spec_id=spec_id,
            level=level,
            spec_type=spec_type,
        )
    except (OSError, ValueError, subprocess.SubprocessError, yaml.YAMLError):
        return None


def _compute_unavailable_patch_field_diffs(patch: dict[str, Any]) -> list[dict[str, Any]]:
    """Build patch field_diffs without substituting today's live spec as 'before'."""
    if not isinstance(patch, dict) or not patch:
        return []
    diffs: list[dict[str, Any]] = []
    if "set_status" in patch:
        diffs.append(
            {
                "op": "set_status",
                "path": "meta.status",
                "before": None,
                "after": str(patch.get("set_status") or "").strip(),
                "before_unavailable": True,
            }
        )
    raw_set = patch.get("set")
    if isinstance(raw_set, dict):
        for dot_path, val in raw_set.items():
            diffs.append(
                {
                    "op": "set",
                    "path": str(dot_path),
                    "before": None,
                    "after": copy.deepcopy(val),
                    "before_unavailable": True,
                }
            )
    raw_append = patch.get("append")
    if isinstance(raw_append, dict):
        for dot_path, items in raw_append.items():
            if not isinstance(items, list):
                continue
            diffs.append(
                {
                    "op": "append",
                    "path": str(dot_path),
                    "before": None,
                    "after": copy.deepcopy(items),
                    "item_diffs": [f"+ {_fmt_diff_elem(it)}" for it in items],
                    "before_unavailable": True,
                }
            )
    raw_remove = patch.get("remove")
    if isinstance(raw_remove, dict):
        for dot_path, keys in raw_remove.items():
            if not isinstance(keys, list):
                continue
            diffs.append(
                {
                    "op": "remove",
                    "path": str(dot_path),
                    "before": None,
                    "after": copy.deepcopy(keys),
                    "item_diffs": [f"- {str(k).strip()}" for k in keys],
                    "before_unavailable": True,
                }
            )
    return diffs


def build_change_projection(
    kernel: Kernel,
    slug: str,
    *,
    config_dir: Path | None = None,
    promoted_commit: str = "",
    _skip_overlaps: bool = False,
) -> dict[str, Any] | None:
    """Shared deterministic projection for Intent-Diff viewer, PR summary, and Moment #1 prompts."""
    state_label, change = resolve_change(kernel, slug)
    if change is None:
        return None
    actual_slug = change.path.name
    effective_config = (config_dir or kernel.spec_root.parent).resolve()
    is_archived = (
        not change.open
        or state_label == CHANGE_PROMOTED
        or change.path.parent.name == "_archive"
    )
    folder = (
        f"specs/changes/_archive/{actual_slug}/"
        if (state_label == CHANGE_PROMOTED or change.path.parent.name == "_archive")
        else f"specs/changes/{actual_slug}/"
    )

    added_rows = _delta_rows(change, "ADDED")
    removed_rows = _delta_rows(change, "REMOVED")
    mod_ops = _iter_delta_ops(change)
    drift_warnings = _promote_structural_drift_warnings(kernel, change)

    added_ids: set[str] = set()
    retired_ids: set[str] = set()
    modified_ids: set[str] = set()
    has_patch = False

    # Determine historical projection mode for archived/promoted changes
    projection_mode = "current_impact"
    historical_fidelity = "live"
    snapshot_data: dict[str, Any] | None = None
    git_before_docs: dict[str, SpecDoc | None] = {}
    git_reconstructed_any = False

    if is_archived:
        snapshot_data = _load_promotion_snapshot(change)
        if snapshot_data is not None:
            projection_mode = "archived_snapshot"
            historical_fidelity = "snapshot"
        else:
            needs_before = bool(removed_rows) or any(
                isinstance((e.get("row") or {}).get("patch"), dict)
                and bool((e.get("row") or {}).get("patch"))
                for e in mod_ops
            )
            if needs_before:
                commit_sha = str(promoted_commit or "").strip()
                if not commit_sha:
                    commit_sha = _git_file_added_commit(change.path / "proposal.yaml")
                if commit_sha:
                    candidate_ids: set[str] = set()
                    for row in removed_rows:
                        sid = str(row.get("id") or "").strip()
                        if sid:
                            candidate_ids.add(sid)
                    for entry in mod_ops:
                        sid = str((entry.get("row") or {}).get("id") or "").strip()
                        if sid:
                            candidate_ids.add(_rename_target(change, sid))
                    for cid in sorted(candidate_ids):
                        live_doc = kernel.by_id.get(cid)
                        if live_doc is not None:
                            rec_doc = _reconstruct_git_before_doc(
                                kernel.spec_root, live_doc.path, commit_sha
                            )
                            git_before_docs[cid] = rec_doc
                            if rec_doc is not None:
                                git_reconstructed_any = True
            if git_reconstructed_any:
                projection_mode = "archived_git"
                historical_fidelity = "git"
            else:
                projection_mode = "archived_unavailable"
                historical_fidelity = "unavailable"

    diffs: list[dict[str, Any]] = []
    for row in added_rows:
        sid = str(row.get("id") or "").strip()
        if sid:
            added_ids.add(sid)
        diffs.append(
            {
                "op": "added",
                "id": sid,
                "summary": str(row.get("summary") or row.get("text") or "").strip(),
                "mode": "added",
                "before": None,
                "after": copy.deepcopy(row),
                "field_diffs": [],
                "drift_warnings": [],
            }
        )

    for row in removed_rows:
        sid = str(row.get("id") or "").strip()
        if sid:
            retired_ids.add(sid)
        if not is_archived:
            doc = kernel.by_id.get(sid) if sid else None
            before_snap = _doc_snapshot(doc)
            before_unavail = False
        elif projection_mode == "archived_git" and git_before_docs.get(sid) is not None:
            before_snap = _doc_snapshot(git_before_docs.get(sid))
            before_unavail = False
        else:
            before_snap = None
            before_unavail = True
        rem_diff: dict[str, Any] = {
            "op": "removed",
            "id": sid,
            "summary": str(row.get("summary") or row.get("text") or "").strip(),
            "mode": "removed",
            "before": before_snap,
            "after": None,
            "field_diffs": [],
            "drift_warnings": [],
        }
        if before_unavail:
            rem_diff["before_unavailable"] = True
        diffs.append(rem_diff)

    for entry in mod_ops:
        op_name = str(entry.get("op") or "modify").strip().lower()
        row = entry.get("row") or {}
        sid = str(row.get("id") or "").strip()
        target_id = _rename_target(change, sid) if sid else ""
        patch = row.get("patch") if isinstance(row.get("patch"), dict) else {}
        if patch:
            has_patch = True
        set_status_val = str(patch.get("set_status") or "").strip().lower()
        is_retire = op_name in {"replace", "retire"} or set_status_val in {
            "deprecated",
            "retired",
            "archived",
        }
        if target_id:
            if is_retire:
                retired_ids.add(target_id)
            else:
                modified_ids.add(target_id)
        summary = str(row.get("summary") or row.get("text") or "").strip()
        before_unavail = False
        if not is_archived:
            doc = kernel.by_id.get(target_id) if target_id else None
            before_snap = _doc_snapshot(doc)
            field_diffs = _compute_patch_field_diffs(doc, patch, target_id) if patch else []
        elif projection_mode == "archived_git" and git_before_docs.get(target_id) is not None:
            doc = git_before_docs.get(target_id)
            before_snap = _doc_snapshot(doc)
            field_diffs = _compute_patch_field_diffs(doc, patch, target_id) if patch else []
        else:
            before_snap = None
            before_unavail = True
            field_diffs = _compute_unavailable_patch_field_diffs(patch) if patch else []
        if field_diffs and summary:
            mode = "patch+prose"
        elif field_diffs:
            mode = "patch"
        else:
            mode = "prose"
        spec_drift = [
            w for w in drift_warnings if target_id and w.startswith(f"{target_id}:")
        ]
        mod_diff: dict[str, Any] = {
            "op": op_name,
            "id": target_id or sid,
            "summary": summary,
            "mode": mode,
            "before": before_snap,
            "after": None,
            "field_diffs": field_diffs,
            "drift_warnings": spec_drift,
        }
        if before_unavail:
            mod_diff["before_unavailable"] = True
        diffs.append(mod_diff)

    if snapshot_data is not None:
        diffs = copy.deepcopy(snapshot_data["diffs"])

    for pid in change.promise_ids:
        if pid not in added_ids and pid not in retired_ids:
            modified_ids.add(pid)

    # Compute affected subgraph + aggregated risks/seams across known live IDs
    seed_ids = sorted((modified_ids | retired_ids) & set(kernel.by_id.keys()))
    context_ids: set[str] = set()
    inv_seen: set[tuple[str, str]] = set()
    invariants: list[dict[str, Any]] = []
    seam_seen: set[tuple[str, str, str]] = set()
    entity_seams: list[dict[str, Any]] = []
    assump_seen: set[tuple[str, str, str]] = set()
    runtime_assumptions: list[dict[str, Any]] = []
    dec_seen: set[str] = set()
    linked_decisions: list[dict[str, Any]] = []

    for seed in seed_ids:
        b = blast(kernel, seed, _include_review_prompts=False, _include_overlaps=False)
        if not b:
            continue
        affects = b.get("affects") or {}
        for bucket in ("capabilities", "components", "foundations"):
            for aid in affects.get(bucket) or []:
                if aid not in added_ids and aid not in modified_ids and aid not in retired_ids:
                    context_ids.add(aid)
        for inv in b.get("foundation_invariants") or []:
            key = (str(inv.get("foundation") or ""), str(inv.get("id") or ""))
            if key not in inv_seen:
                inv_seen.add(key)
                invariants.append(inv)
        for seam in b.get("entity_seams") or []:
            key = (
                str(seam.get("role") or ""),
                str(seam.get("entity") or ""),
                str(seam.get("owner") or seam.get("consumer") or ""),
            )
            if key not in seam_seen:
                seam_seen.add(key)
                entity_seams.append(seam)
        for item in b.get("runtime_assumptions") or []:
            key = (
                str(item.get("container") or ""),
                str(item.get("name") or ""),
                str(item.get("assumption") or ""),
            )
            if key not in assump_seen:
                assump_seen.add(key)
                runtime_assumptions.append(item)
        for dec in b.get("decisions") or []:
            did = str(dec.get("id") or "").strip()
            if did and did not in dec_seen:
                dec_seen.add(did)
                linked_decisions.append(dec)

    all_node_ids = sorted(added_ids | modified_ids | retired_ids | context_ids)
    node_set = set(all_node_ids)
    nodes: list[dict[str, Any]] = []
    for nid in all_node_ids:
        if nid in added_ids:
            role = "added"
        elif nid in retired_ids:
            role = "retired"
        elif nid in modified_ids:
            role = "modified"
        else:
            role = "context"
        doc = kernel.by_id.get(nid)
        level = doc.level if doc is not None else nid.split(".", 1)[0]
        nodes.append(
            {
                "id": nid,
                "level": level,
                "role": role,
                "terminal": level == "foundation",
                "in_live": doc is not None,
            }
        )

    edge_seen: set[tuple[str, str, str]] = set()
    edges: list[dict[str, str]] = []

    def _add_edge(src: str, dst: str, kind: str) -> None:
        if src in node_set and dst in node_set and src != dst:
            key = (src, dst, kind)
            if key not in edge_seen:
                edge_seen.add(key)
                edges.append({"from": src, "to": dst, "kind": kind})

    for nid in all_node_ids:
        doc = kernel.by_id.get(nid)
        if doc is None:
            continue
        if doc.level == "component":
            implements, uses, neighbors = _component_edges(doc)
            for cap in implements:
                _add_edge(nid, cap, "implements")
            for fnd in uses:
                _add_edge(nid, fnd, "uses")
            for other in neighbors:
                if other.startswith("foundation."):
                    _add_edge(nid, other, "uses")
                elif other.startswith("capability."):
                    _add_edge(nid, other, "implements")
                else:
                    _add_edge(nid, other, "depends_on")
        elif doc.level == "capability":
            realized = doc.data.get("realized_by")
            if isinstance(realized, dict):
                for cid in as_str_list(realized.get("components")):
                    _add_edge(doc.spec_id, cid, "realized_by")
            for fnd in as_str_list(doc.data.get("uses")):
                _add_edge(doc.spec_id, fnd, "uses")
        elif doc.level == "container":
            for cap in as_str_list(doc.data.get("implements")):
                _add_edge(doc.spec_id, cap, "implements")
            for fnd in as_str_list(doc.data.get("uses")):
                _add_edge(doc.spec_id, fnd, "uses")

    decision_meta = _read_decision_meta(change)
    decision_payload = {
        **decision_meta,
        "body_preview": _read_decision_body_preview(change),
        "linked_adrs": linked_decisions,
    }
    evidence_payload = _collect_change_evidence_summary(
        kernel, change, repo=effective_config
    )
    new_capabilities = sorted(nid for nid in added_ids if nid.startswith("capability."))
    direct_edit_ids = modified_ids | retired_ids | set(change.promise_ids)

    # Expand foundations directly promised or directly used by promised/modified specs (plus extends chain)
    direct_foundations: set[str] = {fid for fid in direct_edit_ids if fid.startswith("foundation.")}
    for did in direct_edit_ids:
        ddoc = kernel.by_id.get(did)
        if ddoc is None:
            continue
        for fref in as_str_list(ddoc.data.get("uses")):
            if fref.startswith("foundation."):
                direct_foundations.add(fref)
    f_queue = deque(direct_foundations)
    while f_queue:
        fcur = f_queue.popleft()
        fdoc = kernel.by_id.get(fcur)
        if fdoc is None:
            continue
        for parent_f in as_str_list(fdoc.data.get("extends")):
            if parent_f not in direct_foundations:
                direct_foundations.add(parent_f)
                f_queue.append(parent_f)

    touches_direct_invariant = any(
        str(inv.get("foundation") or "") in direct_foundations for inv in invariants
    )

    touches_entity_fields = False
    for entry in mod_ops:
        row = entry.get("row") or {}
        patch = row.get("patch") if isinstance(row.get("patch"), dict) else {}
        if not patch:
            continue
        if (
            _patch_touches(patch, "entities")
            or _patch_touches(patch, "uses_entities")
            or _patch_touches(patch, "contracts.data_models")
        ):
            touches_entity_fields = True
            break
        for sec in ("set", "append"):
            mapping = patch.get(sec)
            if isinstance(mapping, dict) and any("disposal" in str(k) for k in mapping):
                touches_entity_fields = True
                break
        if touches_entity_fields:
            break
    touches_owned_entity_seam = any(
        seam.get("role") == "owner"
        and str(seam.get("owner") or "") in direct_edit_ids
        and bool(seam.get("used_by_capabilities"))
        for seam in entity_seams
    )

    touches_runtime_container = False
    for item in runtime_assumptions:
        cid = str(item.get("container") or "")
        if cid in direct_edit_ids:
            touches_runtime_container = True
            break
        cdoc = kernel.by_id.get(cid)
        if cdoc is not None:
            contained = set(as_str_list(dig(cdoc.data, "relationships", "contains")))
            if contained & direct_edit_ids:
                touches_runtime_container = True
                break

    dec_status = str(decision_meta.get("status") or "").strip().lower()
    open_decision = bool(decision_meta.get("exists")) and dec_status in {
        "",
        "open",
        "proposed",
        "draft",
    }

    base_triggers: list[str] = []
    if new_capabilities:
        base_triggers.append("new_capability")
    if touches_direct_invariant:
        base_triggers.append("foundation_invariants")
    if touches_entity_fields or touches_owned_entity_seam:
        base_triggers.append("entity_seams")
    if touches_runtime_container:
        base_triggers.append("runtime_assumptions")
    if open_decision:
        base_triggers.append("decision_checkpoint")

    overlaps = (
        detect_blast_overlaps(kernel, change, config_dir=effective_config)
        if (change.open and not _skip_overlaps)
        else []
    )
    ev_contract = str(change.data.get("evidence_contract") or "").strip().lower()
    if snapshot_data is not None and isinstance(snapshot_data.get("risk_tier"), str):
        risk_tier = str(snapshot_data["risk_tier"])
        triggers = list(snapshot_data.get("triggers") or [])
    else:
        risk_tier, triggers = classify_change_risk_tier(
            evidence_contract=ev_contract,
            triggers=base_triggers,
            added_ids=added_ids,
            retired_ids=retired_ids,
            has_patch=has_patch,
            overlaps=overlaps,
        )
    tier_map = {"observe": "silent", "review": "invite", "governed": "warning"}
    tier = tier_map.get(risk_tier, "invite")

    viewer = resolve_viewer_review_link(
        effective_config,
        actual_slug,
        spec_root=kernel.spec_root,
    )
    target_str = str(viewer["url"] or viewer["command"])
    if tier == "warning":
        message = (
            f"⚠ Visual review recommended for change '{actual_slug}' "
            f"({', '.join(triggers)}): {target_str}"
        )
    elif tier == "invite":
        message = f"Visual review for change '{actual_slug}': {target_str}"
    else:
        message = ""

    raw_opened = change.data.get("opened")
    opened_str = raw_opened.isoformat() if hasattr(raw_opened, "isoformat") else str(raw_opened or "").strip()
    raw_prom = change.data.get("promoted_at")
    prom_str = raw_prom.isoformat() if hasattr(raw_prom, "isoformat") else str(raw_prom or "").strip()
    raw_closed = change.data.get("closed_at")
    closed_str = raw_closed.isoformat() if hasattr(raw_closed, "isoformat") else str(raw_closed or "").strip()

    subgraph_payload = (
        copy.deepcopy(snapshot_data["subgraph"])
        if snapshot_data is not None
        and isinstance(snapshot_data.get("subgraph"), dict)
        and snapshot_data["subgraph"].get("nodes") is not None
        else {
            "nodes": nodes,
            "edges": edges,
            "counts": {
                "added": len(added_ids),
                "modified": len(modified_ids),
                "retired": len(retired_ids),
                "context": len(context_ids),
            },
        }
    )

    return {
        "change_id": actual_slug,
        "kind": change.kind,
        "state": state_label,
        "status": str(change.status or ("open" if change.open else state_label)),
        "projection_mode": projection_mode,
        "historical_fidelity": historical_fidelity,
        "risk_tier": risk_tier,
        "why": str(change.data.get("why") or "").strip(),
        "opened": opened_str,
        "promoted_at": prom_str,
        "closed_at": closed_str,
        "promise_ids": list(change.promise_ids),
        "folder": folder,
        "subgraph": subgraph_payload,
        "diffs": diffs,
        "risks": {
            "new_capabilities": new_capabilities,
            "foundation_invariants": invariants,
            "entity_seams": entity_seams,
            "runtime_assumptions": runtime_assumptions,
            "decisions": linked_decisions,
            "structural_drift_warnings": drift_warnings,
            "blast_overlaps": overlaps,
        },
        "evidence": evidence_payload,
        "decision": decision_payload,
        "review_prompt": {
            "tier": tier,
            "risk_tier": risk_tier,
            "triggers": triggers,
            "running": bool(viewer["running"]),
            "url": viewer["url"],
            "command": viewer["command"],
            "message": message,
        },
    }


def _short_val(val: Any, limit: int = 80) -> str:
    if val is None:
        return "(none)"
    if isinstance(val, (dict, list)):
        text = json.dumps(val, ensure_ascii=False, sort_keys=True)
    else:
        text = str(val)
    text = text.replace("\n", " ")
    if len(text) > limit:
        return text[: limit - 1] + "…"
    return text


def format_pr_summary(projection: dict[str, Any], *, fmt: str = "md") -> str:
    if fmt == "json":
        return json.dumps(projection, indent=2, default=str) + "\n"

    slug = str(projection.get("change_id") or "")
    kind = str(projection.get("kind") or "")
    state = str(projection.get("state") or "")
    why = str(projection.get("why") or "").strip()
    prompt = projection.get("review_prompt") or {}
    sg = projection.get("subgraph") or {}
    nodes = sg.get("nodes") or []
    diffs = projection.get("diffs") or []
    risks = projection.get("risks") or {}
    ev = projection.get("evidence") or {}
    dec = projection.get("decision") or {}

    lines = [f"## SpecPlane Change Summary: `{slug}`"]
    meta_parts = []
    if kind:
        meta_parts.append(f"**Kind:** `{kind}`")
    if state:
        meta_parts.append(f"**State:** `{state}`")
    risk_tier_val = str(projection.get("risk_tier") or prompt.get("risk_tier") or "").strip()
    if risk_tier_val:
        meta_parts.append(f"**Risk tier:** `{risk_tier_val}`")
    if projection.get("opened"):
        meta_parts.append(f"**Opened:** `{projection['opened']}`")
    if meta_parts:
        lines.append(" · ".join(meta_parts))
    if why:
        lines.append("")
        lines.append(f"> {why}")

    if prompt.get("tier") == "warning" and prompt.get("message"):
        lines.append("")
        lines.append(f"> {prompt['message']}")

    lines.append("")
    lines.append("### Affected Subgraph")
    grouped: dict[str, list[str]] = {"added": [], "modified": [], "retired": [], "context": []}
    for node in nodes:
        role = str(node.get("role") or "context")
        label = f"`{node.get('id')}`"
        if node.get("terminal"):
            label += " (terminal)"
        grouped.setdefault(role, []).append(label)
    role_labels = [
        ("added", "Added"),
        ("modified", "Modified"),
        ("retired", "Retired"),
        ("context", "Blasted context"),
    ]
    any_nodes = False
    for role_key, title in role_labels:
        items = grouped.get(role_key) or []
        if items:
            any_nodes = True
            lines.append(f"- **{title} ({len(items)}):** {', '.join(items)}")
    if not any_nodes:
        lines.append("- (none declared)")

    if diffs:
        lines.append("")
        lines.append("### Before / After Delta")
        for d in diffs:
            op = str(d.get("op") or "modify").upper()
            sid = str(d.get("id") or "")
            mode = str(d.get("mode") or "")
            summary = str(d.get("summary") or "").strip()
            lines.append(f"- **`{op}` `{sid}`** ({mode}){(': ' + summary) if summary else ''}")
            for fd in d.get("field_diffs") or []:
                item_diffs = fd.get("item_diffs") or []
                if item_diffs:
                    lines.append(f"  - `{fd.get('op')}` `{fd.get('path')}`:")
                    for line_item in item_diffs:
                        lines.append(f"    - {line_item}")
                else:
                    before_txt = (
                        "(historical before unavailable)"
                        if fd.get("before_unavailable")
                        else _short_val(fd.get("before"))
                    )
                    lines.append(
                        f"  - `{fd.get('op')}` `{fd.get('path')}`: `{before_txt}` → `{_short_val(fd.get('after'))}`"
                    )
            for warn in d.get("drift_warnings") or []:
                lines.append(f"  - ⚠ {warn}")

    risk_lines: list[str] = []
    if risks.get("new_capabilities"):
        risk_lines.append(
            "- **New capabilities:** "
            + ", ".join(f"`{cid}`" for cid in risks["new_capabilities"])
        )
    for inv in risks.get("foundation_invariants") or []:
        risk_lines.append(
            f"- **Invariant** (`{inv.get('foundation')}` · `{inv.get('id')}`): {inv.get('rule')}"
        )
    for seam in risks.get("entity_seams") or []:
        risk_lines.append(
            f"- **Entity seam** (`{seam.get('entity')}` · {seam.get('role')}): owner `{seam.get('owner') or 'unknown'}`"
        )
    for assump in risks.get("runtime_assumptions") or []:
        risk_lines.append(
            f"- **Runtime assumption** (`{assump.get('container')}`): {assump.get('assumption')}"
        )
    for ov in risks.get("blast_overlaps") or []:
        ov_kind = str(ov.get("overlap_kind") or "indirect")
        label = "Direct overlap" if ov_kind == "direct" else "Indirect blast overlap"
        peer = str(ov.get("change_id") or "")
        src = str(ov.get("source") or "local")
        wt = str(ov.get("worktree") or "")
        br = str(ov.get("branch") or "")
        where = f" ({wt} @ {br})" if src != "local" and wt else ""
        ids_list = list(ov.get("direct_ids") or []) + list(ov.get("indirect_ids") or [])
        ids_fmt = ", ".join(f"`{x}`" for x in ids_list)
        risk_lines.append(f"- **{label}** (`{peer}`{where}): {ids_fmt}")
    if dec.get("exists"):
        risk_lines.append(
            f"- **Decision (`decision.md`):** [{dec.get('status') or 'unknown'}] {dec.get('summary') or '(no summary)'}"
        )
    for adr in dec.get("linked_adrs") or []:
        risk_lines.append(
            f"- **ADR** (`{adr.get('id')}` · `{adr.get('status')}`): {adr.get('summary')}"
        )
    if risk_lines:
        lines.append("")
        lines.append("### Risks, Seams & Decisions")
        lines.extend(risk_lines)

    lines.append("")
    lines.append("### Verification & Evidence")
    lines.append(
        f"- Criteria: `{ev.get('criteria_total', 0)}` · Sensors: `{ev.get('sensors_total', 0)}` "
        f"(bound `{ev.get('bound_count', 0)}`, `must_not` `{ev.get('must_not_count', 0)}`, manual `{ev.get('manual_count', 0)}`)"
    )
    lines.append(
        f"- Latest outcomes: passed `{ev.get('passed_count', 0)}` · failed `{ev.get('failed_count', 0)}` · not_run `{ev.get('not_run_count', 0)}`"
    )
    if ev.get("stale"):
        reasons = ", ".join(ev.get("stale_reasons") or [])
        lines.append(f"- ⚠ Committed `evidence.json` is stale ({reasons}).")
    lines.append(
        "- _Declared coverage and bound command exits are not behavioral certification._"
    )
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Slice 2: Repo-local provenance (.specplane/events.jsonl), worktree merge,
#          cross-change/cross-worktree blast overlap & risk-tiered modes
# ---------------------------------------------------------------------------

PROVENANCE_LOG_REL = Path(".specplane") / "events.jsonl"
PROVENANCE_META_REL = Path(".specplane") / "events.meta.json"
PROVENANCE_SCHEMA_VERSION = 1
PROVENANCE_MILESTONE_STEP = 10_000
PROVENANCE_VERBS = frozenset(
    {
        "validate",
        "retrieve",
        "context",
        "blast",
        "impact",
        "check_sync",
        "reconcile",
        "list_gaps",
        "history",
        "timeline",
        "run",
        "promote",
        "accept",
        "record_evidence",
        "get_acceptance_criteria",
        "pr-summary",
    }
)
_PROV_TOKEN_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
_PROV_CALLERS = frozenset(
    {
        "agent_skill",
        "antigravity_skill",
        "cursor_skill",
        "claude_skill",
        "codex_skill",
        "cursor_rule",
        "human_cli",
        "github_action",
        "pre_commit_hook",
        "mcp",
    }
)
_PROV_ON = frozenset({"1", "on", "true", "yes"})
_PROV_OFF = frozenset({"0", "off", "false", "no"})


def _telemetry_enabled_default() -> bool:
    try:
        if __package__:
            from . import telemetry as _tel
        else:
            import telemetry as _tel  # type: ignore[no-redef]
        return bool(_tel.enabled())
    except Exception:
        return True


def provenance_enabled() -> bool:
    """Local repo provenance is on by default, decoupled from anonymous usage telemetry."""
    raw = os.environ.get("SPECPLANE_PROVENANCE", "").strip().lower()
    if raw in _PROV_ON:
        return True
    if raw in _PROV_OFF:
        return False
    return True


def _format_byte_size(num_bytes: int) -> str:
    n = max(0, int(num_bytes))
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        kb = n / 1024.0
        return f"{kb:.0f} KB" if kb >= 10 else f"{kb:.1f} KB"
    mb = n / (1024.0 * 1024.0)
    return f"~{mb:.1f} MB"


def _current_branch(repo_dir: Path) -> str:
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo_dir), "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        if proc.returncode == 0:
            name = proc.stdout.strip()
            if name and name != "HEAD":
                return name
            if name == "HEAD":
                return "detached"
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


def list_git_worktrees(repo_dir: Path) -> list[dict[str, str]]:
    """Read-only git worktree discovery; always includes repo_dir itself as fallback."""
    cur_resolved = repo_dir.resolve()
    entries: list[dict[str, str]] = []
    seen: set[Path] = set()
    try:
        proc = subprocess.run(
            ["git", "-C", str(cur_resolved), "worktree", "list", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            cur_path: Path | None = None
            cur_branch = ""
            cur_detached = False
            for raw_line in proc.stdout.splitlines() + [""]:
                line = raw_line.strip()
                if not line:
                    if cur_path is not None:
                        try:
                            resolved = cur_path.resolve()
                        except OSError:
                            resolved = cur_path
                        if resolved not in seen:
                            seen.add(resolved)
                            br = cur_branch or ("detached" if cur_detached else "")
                            entries.append(
                                {
                                    "path": str(resolved),
                                    "name": resolved.name,
                                    "branch": br,
                                }
                            )
                    cur_path = None
                    cur_branch = ""
                    cur_detached = False
                    continue
                if line.startswith("worktree "):
                    cur_path = Path(line[9:].strip())
                elif line.startswith("branch "):
                    ref = line[7:].strip()
                    prefix = "refs/heads/"
                    cur_branch = ref[len(prefix) :] if ref.startswith(prefix) else ref
                elif line == "detached":
                    cur_detached = True
    except (OSError, subprocess.SubprocessError):
        pass
    if cur_resolved not in seen:
        entries.insert(
            0,
            {
                "path": str(cur_resolved),
                "name": cur_resolved.name,
                "branch": _current_branch(cur_resolved),
            },
        )
    return entries


def _provenance_scope(caller: str) -> str:
    if caller == "github_action":
        return "ci"
    if os.environ.get("CI", "").strip().lower() in {"1", "true", "yes"}:
        return "ci"
    return "local"


def _has_specplane_root(config_dir: Path, spec_root: Path | None = None) -> bool:
    if spec_root is not None and spec_root.is_dir():
        return True
    if (config_dir / "specs").is_dir():
        return True
    if (config_dir / "specplane.config.json").is_file():
        return True
    return False


def _sanitize_summary(summary: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(summary, dict) or not summary:
        return None
    out: dict[str, Any] = {}
    for k, v in summary.items():
        key = str(k or "").strip()
        if not key:
            continue
        if isinstance(v, (bool, int, float)):
            out[key] = v
        elif isinstance(v, str):
            out[key] = v[:120]
    return out or None


def _count_nonempty_lines(path: Path) -> int:
    count = 0
    try:
        if not path.is_file():
            return 0
        with path.open("rb") as fh:
            for raw in fh:
                if raw.strip():
                    count += 1
    except OSError:
        return 0
    return count


def _read_provenance_meta(meta_path: Path) -> dict[str, int] | None:
    try:
        if not meta_path.is_file():
            return None
        data = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    try:
        count = int(data.get("count", 0))
        last_m = int(data.get("last_notified_milestone", 0))
        prev_size = int(data.get("size", -1))
    except (TypeError, ValueError):
        return None
    if count < 0 or last_m < 0:
        return None
    return {"count": count, "last_notified_milestone": last_m, "size": prev_size}


@contextmanager
def _provenance_file_lock(lock_path: Path) -> Iterator[None]:
    """Best-effort interprocess exclusive lock for provenance append + meta update."""
    if fcntl is None:
        yield
        return
    fh = None
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        fh = lock_path.open("a+b")
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
    except OSError:
        if fh is not None:
            try:
                fh.close()
            except OSError:
                pass
            fh = None
    try:
        yield
    finally:
        if fh is not None:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                fh.close()
            except OSError:
                pass


def summarize_operation_outcome(
    verb: str,
    payload: Any,
    *,
    strict: bool = False,
    dry_run: bool = False,
) -> tuple[bool, dict[str, Any], str | None]:
    """Shared CLI/MCP domain outcome envelope: (domain_ok, summary, risk_tier)."""
    v = str(verb or "").strip()
    if v == "validate":
        errors = len(getattr(payload, "errors", []) or [])
        warnings = len(getattr(payload, "warnings", []) or [])
        domain_ok = errors == 0 and (not strict or warnings == 0)
        return domain_ok, {"errors": errors, "warnings": warnings}, None
    if v == "check_sync" and isinstance(payload, dict):
        domain_ok = bool(payload.get("ok"))
        summary: dict[str, Any] = {
            "coverage": str(payload.get("coverage") or ("pass" if domain_ok else "fail")),
            "uncovered": len(payload.get("uncovered") or []),
            "unreached": len(payload.get("unreached") or []),
            "unbound": len(payload.get("unbound") or []),
            "decision_required": bool(payload.get("decision_required")),
        }
        return domain_ok, summary, None
    if v == "run" and isinstance(payload, dict):
        sensors = payload.get("sensors") or []
        pass_c = 0
        fail_c = 0
        not_run_c = 0
        for row in sensors:
            if not isinstance(row, dict):
                continue
            raw_res = str(row.get("result") or row.get("status") or "").strip().lower()
            if raw_res in {"pass", "passed", "ok", "verified"}:
                pass_c += 1
            elif raw_res in {"fail", "failed", "error", "timeout"}:
                fail_c += 1
            else:
                not_run_c += 1
        domain_ok = bool(payload.get("ok")) and fail_c == 0
        return domain_ok, {"pass": pass_c, "fail": fail_c, "not_run": not_run_c}, None
    if v == "blast":
        if not isinstance(payload, dict):
            return False, {}, None
        overlaps = payload.get("blast_overlaps") or []
        summary_b: dict[str, Any] = {}
        if overlaps:
            summary_b["overlaps"] = len(overlaps)
        rt = str(payload.get("risk_tier") or "").strip() or None
        return True, summary_b, rt
    if v == "list_gaps" and isinstance(payload, dict):
        total = 0
        for val in payload.values():
            if isinstance(val, list):
                total += len(val)
        return True, {"gaps": total}, None
    if v in {"get_acceptance_criteria", "record_evidence"} and isinstance(payload, dict):
        return bool(payload.get("ok", True)), {}, None
    if v == "promote":
        if isinstance(payload, dict):
            return bool(payload.get("ok", False)), {"dry_run": bool(dry_run)}, None
        return True, {"dry_run": bool(dry_run)}, None
    return payload is not None, {}, None


def _update_provenance_meta_and_notice(
    log_path: Path,
    meta_path: Path,
    line_byte_len: int,
    *,
    milestone_step: int,
    emit_notice: bool,
) -> int:
    try:
        file_size = log_path.stat().st_size
    except OSError:
        file_size = line_byte_len

    meta = _read_provenance_meta(meta_path)
    prev_size = meta["size"] if meta is not None else -1
    if file_size == line_byte_len:
        # Freshly created or truncated log
        count = 1
        last_notified = 0
    elif meta is not None and (prev_size < 0 or file_size == prev_size + line_byte_len):
        count = meta["count"] + 1
        last_notified = meta["last_notified_milestone"]
    else:
        # Recover authoritatively from events.jsonl if meta is missing, corrupt,
        # truncated, or out of sync with disk size.
        count = _count_nonempty_lines(log_path)
        last_notified = (
            ((count - 1) // milestone_step) * milestone_step
            if (milestone_step > 0 and count > 0)
            else 0
        )

    if milestone_step > 0 and count >= milestone_step:
        current_milestone = (count // milestone_step) * milestone_step
        if current_milestone > last_notified:
            last_notified = current_milestone
            if emit_notice:
                size_label = _format_byte_size(file_size)
                try:
                    sys.stderr.write(
                        f"SpecPlane · provenance log reached {current_milestone:,} events "
                        f"({size_label}) at .specplane/events.jsonl "
                        "(gitignored; safe to archive or truncate anytime).\n"
                    )
                    sys.stderr.flush()
                except OSError:
                    pass

    tmp_path = meta_path.parent / f".events.meta.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        tmp_path.write_text(
            json.dumps(
                {
                    "count": count,
                    "last_notified_milestone": last_notified,
                    "size": file_size,
                },
                separators=(",", ":"),
            )
            + "\n",
            encoding="utf-8",
        )
        os.replace(tmp_path, meta_path)
    except OSError:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
    return count


def append_provenance_event(
    config_dir: Path,
    *,
    verb: str,
    exit_code: int,
    domain_ok: bool | None = None,
    caller: str | None = None,
    change_id: str | None = None,
    targets: list[str] | None = None,
    risk_tier: str | None = None,
    summary: dict[str, Any] | None = None,
    spec_root: Path | None = None,
    milestone_step: int = PROVENANCE_MILESTONE_STEP,
    emit_notice: bool = True,
) -> bool:
    """Append one compact NDJSON provenance row to <config_dir>/.specplane/events.jsonl.

    Never raises, never writes to stdout, never uploads, and never writes outside a SpecPlane root.
    """
    if not provenance_enabled():
        return False
    verb_norm = str(verb or "").strip()
    if verb_norm not in PROVENANCE_VERBS:
        return False
    try:
        root = config_dir.resolve()
    except OSError:
        return False
    if not _has_specplane_root(root, spec_root):
        return False

    raw_caller = str(caller or os.environ.get("SPECPLANE_CALLER", "")).strip()
    if raw_caller in _PROV_CALLERS:
        resolved_caller = raw_caller
    elif not raw_caller:
        resolved_caller = "human_cli"
    else:
        resolved_caller = "human_cli"

    resolved_ok = (int(exit_code) == 0) if domain_ok is None else bool(domain_ok)
    event: dict[str, Any] = {
        "schema_version": PROVENANCE_SCHEMA_VERSION,
        "scope": _provenance_scope(resolved_caller),
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "verb": verb_norm,
        "ok": resolved_ok,
        "execution_status": "completed" if int(exit_code) == 0 else "error",
        "domain_outcome": "pass" if resolved_ok else "fail",
        "exit_code": int(exit_code),
        "caller": resolved_caller,
        "branch": _current_branch(root),
        "worktree": root.name,
    }
    cid = str(change_id or "").strip()
    if cid:
        event["change_id"] = cid
    if targets:
        deduped: list[str] = []
        seen_t: set[str] = set()
        for t in targets:
            ts_val = str(t or "").strip()
            if ts_val and ts_val not in seen_t:
                seen_t.add(ts_val)
                deduped.append(ts_val)
                if len(deduped) >= 25:
                    break
        if deduped:
            event["targets"] = deduped
    sess = os.environ.get("SPECPLANE_SESSION_ID", "").strip()
    if sess and _PROV_TOKEN_RE.fullmatch(sess):
        event["session_id"] = sess
    run_tok = os.environ.get("SPECPLANE_RUN_ID", "").strip()
    if run_tok and _PROV_TOKEN_RE.fullmatch(run_tok):
        event["run_id"] = run_tok
    rt = str(risk_tier or "").strip()
    if rt in {"observe", "review", "governed"}:
        event["risk_tier"] = rt
    clean_summary = _sanitize_summary(summary)
    if clean_summary:
        event["summary"] = clean_summary

    line = json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n"
    line_bytes = line.encode("utf-8")
    log_path = root / PROVENANCE_LOG_REL
    meta_path = root / PROVENANCE_META_REL
    lock_path = log_path.parent / ".events.lock"
    try:
        ensure_dot_specplane_gitignore(log_path.parent)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with _provenance_file_lock(lock_path):
            with log_path.open("ab") as fh:
                fh.write(line_bytes)
                fh.flush()
            try:
                _update_provenance_meta_and_notice(
                    log_path,
                    meta_path,
                    len(line_bytes),
                    milestone_step=milestone_step,
                    emit_notice=emit_notice,
                )
            except Exception:
                pass
    except OSError:
        return False
    return True


def _tail_nonempty_lines(path: Path, limit: int, *, chunk_size: int = 8192) -> list[str]:
    """Read the last `limit` non-empty lines from `path` via reverse binary block seeks."""
    if limit <= 0:
        return []
    try:
        if not path.is_file():
            return []
        with path.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            pos = fh.tell()
            if pos == 0:
                return []
            carry = b""
            found: list[bytes] = []
            while pos > 0 and len(found) < limit:
                read_len = min(chunk_size, pos)
                pos -= read_len
                fh.seek(pos)
                buf = fh.read(read_len) + carry
                parts = buf.split(b"\n")
                if pos > 0:
                    carry = parts[0]
                    complete = parts[1:]
                else:
                    carry = b""
                    complete = parts
                for raw in reversed(complete):
                    stripped = raw.strip()
                    if stripped:
                        found.append(stripped)
                        if len(found) >= limit:
                            break
            if pos == 0 and len(found) < limit and carry.strip():
                found.append(carry.strip())
    except OSError:
        return []
    found.reverse()
    return [line.decode("utf-8", errors="replace") for line in found]


def read_provenance_events(
    config_dir: Path,
    *,
    limit: int = 200,
    include_worktrees: bool = True,
) -> dict[str, Any]:
    """Read and merge tail provenance events across active git worktrees read-only."""
    try:
        cur_root = config_dir.resolve()
    except OSError:
        cur_root = config_dir
    if include_worktrees:
        worktrees = list_git_worktrees(cur_root)
    else:
        worktrees = [
            {
                "path": str(cur_root),
                "name": cur_root.name,
                "branch": _current_branch(cur_root),
            }
        ]

    merged: list[tuple[str, int, dict[str, Any]]] = []
    wt_summary: list[dict[str, Any]] = []
    total_events = 0
    total_bytes = 0
    seq = 0
    max_items = max(1, int(limit))

    for wt in worktrees:
        wt_path = Path(wt["path"])
        try:
            is_cur = wt_path.resolve() == cur_root
        except OSError:
            is_cur = str(wt_path) == str(cur_root)
        log_path = wt_path / PROVENANCE_LOG_REL
        meta_path = wt_path / PROVENANCE_META_REL
        wt_bytes = 0
        wt_count = 0
        try:
            has_log = log_path.is_file()
        except OSError:
            has_log = False
        if has_log:
            try:
                wt_bytes = int(log_path.stat().st_size)
            except OSError:
                wt_bytes = 0
            meta = _read_provenance_meta(meta_path)
            if meta is not None and meta["count"] > 0:
                wt_count = meta["count"]
            else:
                wt_count = _count_nonempty_lines(log_path)
            for line in _tail_nonempty_lines(log_path, max_items):
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(item, dict):
                    continue
                seq += 1
                row = dict(item)
                row.setdefault("worktree", wt["name"])
                row.setdefault("branch", wt["branch"])
                row["is_current_worktree"] = is_cur
                merged.append((str(row.get("ts") or ""), seq, row))
        total_events += wt_count
        total_bytes += wt_bytes
        if is_cur or wt_count > 0:
            wt_summary.append(
                {
                    "name": wt["name"],
                    "branch": wt["branch"],
                    "current": is_cur,
                    "events": wt_count,
                    "bytes": wt_bytes,
                }
            )

    merged.sort(key=lambda tup: (tup[0], tup[1]), reverse=True)
    events = [tup[2] for tup in merged[:max_items]]
    return {
        "enabled": provenance_enabled(),
        "events": events,
        "total_seen": len(merged),
        "total_events": total_events,
        "total_bytes": total_bytes,
        "size_label": _format_byte_size(total_bytes),
        "milestone_step": PROVENANCE_MILESTONE_STEP,
        "over_milestone": total_events >= PROVENANCE_MILESTONE_STEP,
        "worktrees": wt_summary,
        "omitted_in_export": False,
    }


def _change_direct_ids(change: Change) -> set[str]:
    direct: set[str] = {str(x).strip() for x in (change.promise_ids or []) if str(x).strip()}
    for key in ("ADDED", "MODIFIED", "REMOVED", "RENAMED", "REPLACED", "RETIRED"):
        for row in _delta_rows(change, key):
            for fld in ("id", "from", "to", "successor"):
                val = row.get(fld)
                if isinstance(val, str) and val.strip():
                    direct.add(val.strip())
    return direct


_STRUCTURAL_EDGE_PATHS = (
    "implements",
    "realized_by.components",
    "uses",
    "implementation.dependencies.internal",
    "implementation.depended_on_by.components",
    "dependencies.internal",
    "depended_on_by.components",
    "extends",
    "relationships.contains",
)


def _extract_edge_ids(val: Any) -> list[str]:
    items = as_str_list(val)
    if not items and isinstance(val, str) and val.strip():
        items = [val.strip()]
    out: list[str] = []
    for item in items:
        text = str(item or "").strip()
        if text and "." in text:
            out.append(text)
    return out


def _proposed_change_edges(change: Change | None) -> list[tuple[str, str]]:
    """Extract directed spec-ID edges declared in ADDED rows or MODIFIED patches."""
    if change is None:
        return []
    edges: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()

    def _push(src: str, dst: str) -> None:
        if src and dst and src != dst:
            key = (src, dst)
            if key not in seen:
                seen.add(key)
                edges.append(key)

    for row in _delta_rows(change, "ADDED"):
        src = str(row.get("id") or "").strip()
        if not src:
            continue
        for dot_path in _STRUCTURAL_EDGE_PATHS:
            found, val = _get_dot_path(row, dot_path)
            if not found:
                continue
            for dst in _extract_edge_ids(val):
                _push(src, dst)

    for entry in _iter_delta_ops(change):
        row = entry.get("row") or {}
        src = str(row.get("id") or "").strip()
        if not src:
            continue
        src = _rename_target(change, src)
        patch = row.get("patch") if isinstance(row.get("patch"), dict) else {}
        for sec in ("set", "append"):
            mapping = patch.get(sec)
            if not isinstance(mapping, dict):
                continue
            for raw_key, val in mapping.items():
                norm_key = str(raw_key or "").strip()
                if any(
                    norm_key == p or norm_key.startswith(f"{p}.") or norm_key.startswith(f"{p}[")
                    for p in _STRUCTURAL_EDGE_PATHS
                ):
                    for dst in _extract_edge_ids(val):
                        _push(src, dst)
    return edges


def _change_blast_closure_non_foundation(
    kernel: Kernel,
    direct_ids: set[str],
    *,
    change: Change | None = None,
) -> set[str]:
    closure: set[str] = {i for i in direct_ids if not i.startswith("foundation.")}
    seed_ids: set[str] = set(direct_ids)
    for src, dst in _proposed_change_edges(change):
        if not src.startswith("foundation."):
            closure.add(src)
            seed_ids.add(src)
        if not dst.startswith("foundation."):
            closure.add(dst)
            seed_ids.add(dst)
    for seed in sorted(seed_ids & set(kernel.by_id.keys())):
        if seed.startswith("foundation."):
            continue
        b = blast(kernel, seed, _include_review_prompts=False, _include_overlaps=False)
        if not b:
            continue
        affects = b.get("affects") or {}
        for bucket in ("capabilities", "components"):
            closure.update(affects.get(bucket) or [])
    return closure


def detect_blast_overlaps(
    kernel: Kernel,
    change: Change,
    *,
    config_dir: Path | None = None,
    include_worktrees: bool = True,
) -> list[dict[str, Any]]:
    """Detect direct and indirect (non-foundation) blast overlaps across local open changes and sibling git worktrees."""
    if not change.open:
        return []
    effective_config = (config_dir or kernel.spec_root.parent).resolve()
    my_direct = _change_direct_ids(change)
    my_blast = _change_blast_closure_non_foundation(kernel, my_direct, change=change)
    if not my_direct and not my_blast:
        return []

    current_branch = _current_branch(effective_config)
    peers: list[tuple[Change, Kernel, str, str, str]] = []
    for other in kernel.changes:
        if other.open and other.change_id != change.change_id:
            peers.append((other, kernel, "local", effective_config.name, current_branch))

    if include_worktrees:
        try:
            rel_spec = kernel.spec_root.resolve().relative_to(effective_config)
        except ValueError:
            rel_spec = Path("specs")
        for wt in list_git_worktrees(effective_config):
            wt_path = Path(wt["path"])
            try:
                if wt_path.resolve() == effective_config:
                    continue
            except OSError:
                continue
            wt_spec_root = wt_path / rel_spec
            try:
                if not (wt_spec_root / "changes").is_dir():
                    continue
            except OSError:
                continue
            try:
                wt_changes = load_changes(wt_spec_root)
            except (OSError, ValueError, yaml.YAMLError):
                continue
            open_wt_peers = [
                peer
                for peer in wt_changes
                if peer.open
                and not (peer.change_id == change.change_id and wt["branch"] == current_branch)
            ]
            if not open_wt_peers:
                continue
            try:
                wt_kernel = load_kernel(wt_spec_root)
            except (OSError, ValueError, yaml.YAMLError):
                wt_kernel = kernel
            for peer in open_wt_peers:
                peers.append((peer, wt_kernel, "worktree", wt["name"], wt["branch"]))

    overlaps: list[dict[str, Any]] = []
    for peer, peer_kernel, source, wt_name, wt_branch in peers:
        peer_direct = _change_direct_ids(peer)
        peer_blast = _change_blast_closure_non_foundation(
            peer_kernel, peer_direct, change=peer
        )
        direct_shared = sorted(my_direct & peer_direct)
        indirect_shared = sorted((my_blast & peer_blast) - set(direct_shared))
        if not direct_shared and not indirect_shared:
            continue
        overlaps.append(
            {
                "change_id": peer.change_id,
                "source": source,
                "worktree": wt_name,
                "branch": wt_branch,
                "overlap_kind": "direct" if direct_shared else "indirect",
                "direct_ids": direct_shared,
                "indirect_ids": indirect_shared,
            }
        )

    overlaps.sort(
        key=lambda o: (
            o["overlap_kind"] != "direct",
            o["source"] != "local",
            o["worktree"],
            o["change_id"],
        )
    )
    return overlaps


def classify_change_risk_tier(
    *,
    evidence_contract: str,
    triggers: list[str],
    added_ids: set[str],
    retired_ids: set[str],
    has_patch: bool,
    overlaps: list[dict[str, Any]],
) -> tuple[str, list[str]]:
    """Deterministically classify a change into observe, review, or governed."""
    out_triggers = list(triggers)
    if retired_ids and "retired_spec" not in out_triggers:
        out_triggers.append("retired_spec")
    has_direct_overlap = any(str(o.get("overlap_kind") or "") == "direct" for o in overlaps)
    if has_direct_overlap and "blast_overlap" not in out_triggers:
        out_triggers.append("blast_overlap")

    ev_norm = str(evidence_contract or "").strip().lower()
    if (
        ev_norm == "exempt"
        and not out_triggers
        and not added_ids
        and not retired_ids
        and not has_patch
    ):
        return "observe", []
    if out_triggers:
        return "governed", out_triggers
    return "review", []
