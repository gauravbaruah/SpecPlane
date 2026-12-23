#!/usr/bin/env python3
"""Validate SpecPlane YAML against v9.2.2 (and backward-compatible v9.2.1 / v9.2.0 / v9.1.0) structural rules (applicable section 08)."""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError:  # pragma: no cover
    sys.stderr.write("PyYAML is required: pip install pyyaml\n")
    sys.exit(2)

SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")
REF_INTERPOLATION_RE = re.compile(r"\{\{refs\.([a-zA-Z0-9_]+)\.")
CAMEL_RE = re.compile(r"[a-z][A-Z]")

AI_NATIVE_TYPES = {
    "agent",
    "tool",
    "workflow",
    "tool_registry",
    "state_store",
    "evaluator",
    "guardrail",
    "harness",
    "loop",
}
COMPONENT_TYPES = {
    "component",
    "widget",
    "service",
    *AI_NATIVE_TYPES,
}
CLASSIFICATION_RANK = {
    "public": 0,
    "internal": 1,
    "confidential": 2,
    "regulated": 3,
}
ACCEPTANCE_VALUES = {"pending", "accepted", "rejected", "deferred"}
ACTIVATION_VALUES = {"off", "pilot", "on"}
VISIBILITY_VALUES = {"public", "internal", "private"}
TEST_TYPES = {
    "unit",
    "module",
    "api",
    "integration",
    "ux",
    "smoke",
    "regression",
    "manual",
}
EXECUTION_MODES = {"programmatic", "browser_agent", "mcp", "manual"}

CONTAINER_TYPES = {
    "web_app",
    "api_service",
    "worker",
    "cli",
    "mobile_app",
    "data_model",
    "agentic_backend",
    "evaluations",
}
EXTERNAL_FAILURE_MODES = {"fail_open", "fail_closed", "degraded"}
RUNTIME_ASSUMPTION_FAIL_MODES = frozenset({"fail_fast", "fail_closed", "degraded", "advisory"})
RESOURCE_INIT_VALUES = {"lazy", "eager"}
DIAGRAM_ROLES = {"user_interaction", "info_trust_boundary", "data_persistence"}
EVALUATOR_MODES = {"offline", "online", "both"}
GUARDRAIL_SCOPES = {"input", "output", "tool", "runtime"}
GUARDRAIL_ENFORCEMENTS = {"block", "redact", "confirm", "fallback", "log"}
GUARDRAIL_FAIL_MODES = {"fail_closed", "fail_open"}
DECISION_STATUSES = frozenset({"proposed", "decided", "superseded", "deferred"})
SPEC_STATUSES = frozenset(
    {"draft", "planned", "in_progress", "active", "launched", "deprecated", "archived", "inferred"}
)
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SPEC_ID_LIKE_RE = re.compile(r"^(capability|foundation|system|container|component)\.\S+$")


@dataclass
class Finding:
    severity: str  # error | warning
    rule: str
    path: Path | None
    message: str

    def format(self) -> str:
        loc = str(self.path) if self.path else "."
        return f"{self.severity.upper()} [{self.rule}] {loc}: {self.message}"


@dataclass
class SpecDoc:
    path: Path
    data: dict[str, Any]
    meta: dict[str, Any]
    spec_id: str
    level: str
    spec_type: str | None


@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list)
    file_count: int = 0

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "error"]

    @property
    def warnings(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "warning"]


def load_config(start: Path) -> dict[str, Any]:
    for candidate in (start, *start.parents):
        path = candidate / "specplane.config.json"
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            data["_config_dir"] = str(path.parent)
            return data
    return {"specRoot": "specs", "_config_dir": str(start)}


def parse_semver(raw: Any, default: tuple[int, int, int] = (9, 1, 0)) -> tuple[int, int, int]:
    if not isinstance(raw, str):
        return default
    text = raw.strip()
    if not SEMVER_RE.match(text):
        return default
    major, minor, patch = text.split(".")
    return (int(major), int(minor), int(patch))


def load_schema_version(spec_root: Path) -> tuple[int, int, int]:
    cfg = load_config(spec_root.resolve())
    return parse_semver(cfg.get("schemaVersion"), default=(9, 1, 0))


def as_str_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value else []
    if isinstance(value, list):
        out: list[str] = []
        for item in value:
            if isinstance(item, str) and item:
                out.append(item)
            elif isinstance(item, dict):
                ident = item.get("id") or item.get("name")
                if isinstance(ident, str) and ident:
                    out.append(ident)
        return out
    return []


def dig(data: dict[str, Any], *keys: str) -> Any:
    cur: Any = data
    for key in keys:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(key)
    return cur


def expected_parent(spec_root: Path, level: str) -> Path | None:
    if level == "capability":
        return spec_root / "capabilities"
    if level == "foundation":
        return spec_root / "foundations"
    if level == "container":
        return spec_root / "containers"
    if level == "component":
        return spec_root / "components"
    if level == "system":
        return spec_root
    return None


def load_specs(spec_root: Path) -> tuple[list[SpecDoc], list[Finding]]:
    findings: list[Finding] = []
    docs: list[SpecDoc] = []
    if not spec_root.is_dir():
        findings.append(
            Finding("error", "layout", spec_root, "spec root does not exist")
        )
        return docs, findings

    for path in sorted(spec_root.rglob("*.yaml")):
        if path.name.startswith("."):
            continue
        try:
            rel = path.resolve().relative_to(spec_root.resolve())
        except ValueError:
            rel = path
        if "changes" in rel.parts:
            # Change-folder YAML is convention, not a 5C spec (capability.specplane_change_folders).
            continue
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            findings.append(Finding("error", "yaml", path, f"parse error: {exc}"))
            continue
        if not isinstance(data, dict):
            findings.append(Finding("error", "yaml", path, "document must be a mapping"))
            continue
        meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
        spec_id = str(meta.get("id") or "")
        level = str(meta.get("level") or "")
        spec_type = meta.get("type")
        spec_type = str(spec_type) if spec_type is not None else None
        docs.append(
            SpecDoc(
                path=path,
                data=data,
                meta=meta,
                spec_id=spec_id,
                level=level,
                spec_type=spec_type,
            )
        )
    return docs, findings


def index_by_id(docs: list[SpecDoc]) -> dict[str, SpecDoc]:
    return {doc.spec_id: doc for doc in docs if doc.spec_id}


def check_duplicate_ids_and_roots(
    docs: list[SpecDoc], spec_root: Path, report: Report
) -> None:
    seen: dict[str, Path] = {}
    for doc in docs:
        if not doc.spec_id:
            continue
        prev = seen.get(doc.spec_id)
        if prev is not None:
            report.findings.append(
                Finding(
                    "error",
                    "duplicate-id",
                    doc.path,
                    f"duplicate spec id '{doc.spec_id}' (already defined at {prev})",
                )
            )
        else:
            seen[doc.spec_id] = doc.path

    # Detect nested/duplicate spec roots inside spec_root (excluding changes/).
    spec_subdirs = {"capabilities", "foundations", "containers", "components"}
    resolved_root = spec_root.resolve()
    for candidate in sorted(spec_root.rglob("*")):
        if not candidate.is_dir() or candidate.name.startswith("."):
            continue
        try:
            rel = candidate.resolve().relative_to(resolved_root)
        except ValueError:
            continue
        if "changes" in rel.parts:
            continue
        if candidate.name == "specs":
            has_specs = any(candidate.glob("*.yaml")) or any(
                (candidate / sub).is_dir() for sub in spec_subdirs
            )
            if has_specs:
                report.findings.append(
                    Finding(
                        "error",
                        "duplicate-root",
                        candidate,
                        f"nested duplicate spec root found inside {spec_root}",
                    )
                )
        elif (candidate / "specplane.config.json").is_file():
            report.findings.append(
                Finding(
                    "error",
                    "duplicate-root",
                    candidate / "specplane.config.json",
                    f"nested specplane.config.json indicates a duplicate spec root inside {spec_root}",
                )
            )


def _extract_delta_ids(items: Any) -> list[str]:
    out: list[str] = []
    if not isinstance(items, list):
        return out
    for item in items:
        if isinstance(item, str) and item.strip():
            out.append(item.strip())
        elif isinstance(item, dict):
            raw = str(item.get("id") or "").strip()
            if raw:
                out.append(raw)
    return out


def _is_sensor_bound(row: dict[str, Any]) -> bool:
    if isinstance(row.get("test"), str) and row["test"].strip():
        return True
    run = row.get("run")
    if isinstance(run, dict):
        argv = run.get("argv")
        if isinstance(argv, list) and len(argv) > 0 and all(isinstance(p, str) for p in argv):
            return True
        for key in ("unittest", "test"):
            val = run.get(key)
            if isinstance(val, str) and val.strip():
                return True
    return False


def validate_open_changes(
    spec_root: Path, by_id: dict[str, SpecDoc], report: Report
) -> None:
    changes_root = spec_root / "changes"
    if not changes_root.is_dir():
        return

    for folder in sorted(
        p for p in changes_root.iterdir() if p.is_dir() and not p.name.startswith(".")
    ):
        if folder.name == "_archive":
            continue

        proposal_path = folder / "proposal.yaml"
        delta_path = folder / "delta.yaml"
        success_path = folder / "success.yaml"

        proposal: dict[str, Any] = {}
        delta: dict[str, Any] = {}
        success: dict[str, Any] = {}
        added_ids: set[str] = set()

        # 1. proposal.yaml
        if not proposal_path.is_file():
            report.findings.append(
                Finding(
                    "error",
                    "change-schema",
                    folder,
                    "open change packet is missing required proposal.yaml",
                )
            )
        else:
            parse_ok = True
            try:
                loaded = yaml.safe_load(proposal_path.read_text(encoding="utf-8"))
            except yaml.YAMLError as exc:
                report.findings.append(
                    Finding("error", "change-yaml", proposal_path, f"parse error: {exc}")
                )
                loaded = None
                parse_ok = False
            if parse_ok and not isinstance(loaded, dict):
                report.findings.append(
                    Finding(
                        "error",
                        "change-schema",
                        proposal_path,
                        "proposal.yaml must be a mapping",
                    )
                )
            elif isinstance(loaded, dict):
                proposal = loaded
                if "id" in proposal and not isinstance(proposal["id"], str):
                    report.findings.append(
                        Finding(
                            "error",
                            "change-schema",
                            proposal_path,
                            "proposal.yaml 'id' must be a string",
                        )
                    )
                if "promise_ids" in proposal and proposal["promise_ids"] is not None:
                    if not isinstance(proposal["promise_ids"], list) or not all(
                        isinstance(p, str) for p in proposal["promise_ids"]
                    ):
                        report.findings.append(
                            Finding(
                                "error",
                                "change-schema",
                                proposal_path,
                                "proposal.yaml 'promise_ids' must be a list of strings",
                            )
                        )
                raw_policy = str(proposal.get("merge_policy") or "").strip().lower()
                if not raw_policy and isinstance(proposal.get("governance"), dict):
                    raw_policy = str(proposal["governance"].get("policy") or "").strip().lower()
                if raw_policy and raw_policy not in {"promote", "deferred", "no_spec_impact"}:
                    report.findings.append(
                        Finding(
                            "error",
                            "change-schema",
                            proposal_path,
                            f"proposal.yaml invalid merge_policy '{raw_policy}' (expected promote, deferred, or no_spec_impact)",
                        )
                    )
                kind_lower = str(proposal.get("kind") or "").strip().lower()
                status_lower = str(proposal.get("status") or "").strip().lower()
                is_deferred = raw_policy == "deferred" or (
                    status_lower == "deferred" and isinstance(proposal.get("deferred"), dict)
                )
                is_no_spec_impact = raw_policy == "no_spec_impact" or kind_lower == "no_spec_impact"
                if is_deferred:
                    deferred_block = (
                        proposal.get("deferred")
                        if isinstance(proposal.get("deferred"), dict)
                        else {}
                    )
                    d_reason = str(deferred_block.get("reason") or proposal.get("reason") or "").strip()
                    d_owner = str(deferred_block.get("owner") or proposal.get("owner") or "").strip()
                    d_due = str(deferred_block.get("due") or proposal.get("due") or "").strip()
                    d_trigger = str(deferred_block.get("trigger") or proposal.get("trigger") or "").strip()
                    if not d_reason:
                        report.findings.append(
                            Finding(
                                "error",
                                "change-schema",
                                proposal_path,
                                "deferred merge_policy requires non-empty 'reason'",
                            )
                        )
                    if not d_owner:
                        report.findings.append(
                            Finding(
                                "error",
                                "change-schema",
                                proposal_path,
                                "deferred merge_policy requires non-empty 'owner'",
                            )
                        )
                    if not (d_due or d_trigger):
                        report.findings.append(
                            Finding(
                                "error",
                                "change-schema",
                                proposal_path,
                                "deferred merge_policy requires non-empty 'due' or 'trigger'",
                            )
                        )
                if is_no_spec_impact:
                    nsi_block = (
                        proposal.get("no_spec_impact")
                        if isinstance(proposal.get("no_spec_impact"), dict)
                        else {}
                    )
                    nsi_reason = str(
                        nsi_block.get("reason")
                        or proposal.get("reason")
                        or proposal.get("why")
                        or ""
                    ).strip()
                    if not nsi_reason:
                        report.findings.append(
                            Finding(
                                "error",
                                "change-schema",
                                proposal_path,
                                "no_spec_impact merge_policy requires non-empty 'reason'",
                            )
                        )
                if not is_no_spec_impact:
                    if not str(proposal.get("why") or "").strip():
                        report.findings.append(
                            Finding(
                                "warning",
                                "change-draft",
                                proposal_path,
                                "open change proposal.yaml is missing 'why'",
                            )
                        )
                    if not str(proposal.get("opened") or "").strip():
                        report.findings.append(
                            Finding(
                                "warning",
                                "change-draft",
                                proposal_path,
                                "open change proposal.yaml is missing 'opened' date",
                            )
                        )
                    if not as_str_list(proposal.get("promise_ids")):
                        report.findings.append(
                            Finding(
                                "warning",
                                "change-draft",
                                proposal_path,
                                "open change proposal.yaml has no promise_ids",
                            )
                        )

        # 2. delta.yaml
        proposal_no_spec_impact = (
            str(proposal.get("merge_policy") or "").strip().lower() == "no_spec_impact"
            or (
                isinstance(proposal.get("governance"), dict)
                and str(proposal["governance"].get("policy") or "").strip().lower() == "no_spec_impact"
            )
            or str(proposal.get("kind") or "").strip().lower() == "no_spec_impact"
        )
        if not delta_path.is_file():
            if not proposal_no_spec_impact:
                report.findings.append(
                    Finding(
                        "warning",
                        "change-draft",
                        folder,
                        "open change packet is missing delta.yaml",
                    )
                )
        else:
            parse_ok = True
            try:
                loaded = yaml.safe_load(delta_path.read_text(encoding="utf-8"))
            except yaml.YAMLError as exc:
                report.findings.append(
                    Finding("error", "change-yaml", delta_path, f"parse error: {exc}")
                )
                loaded = None
                parse_ok = False
            if parse_ok and not isinstance(loaded, dict):
                report.findings.append(
                    Finding(
                        "error",
                        "change-schema",
                        delta_path,
                        "delta.yaml must be a mapping",
                    )
                )
            elif isinstance(loaded, dict):
                delta = loaded
                for key in ("ADDED", "MODIFIED", "REMOVED", "RENAMED", "REPLACED", "RETIRED"):
                    val = delta.get(key)
                    if val is not None and not isinstance(val, list):
                        report.findings.append(
                            Finding(
                                "error",
                                "change-schema",
                                delta_path,
                                f"delta.yaml '{key}' must be a list",
                            )
                        )
                added_ids.update(_extract_delta_ids(delta.get("ADDED")))
                renamed_targets = delta.get("RENAMED")
                if isinstance(renamed_targets, list):
                    for item in renamed_targets:
                        if isinstance(item, dict):
                            to_id = str(item.get("to") or "").strip()
                            if to_id:
                                added_ids.add(to_id)
                            from_id = str(item.get("from") or "").strip()
                            if from_id and from_id not in by_id:
                                report.findings.append(
                                    Finding(
                                        "error",
                                        "change-ref",
                                        delta_path,
                                        f"delta.yaml RENAMED 'from' references unknown live spec '{from_id}'",
                                    )
                                )
                for section in ("MODIFIED", "REMOVED", "REPLACED", "RETIRED"):
                    raw_items = delta.get(section)
                    if not isinstance(raw_items, list):
                        continue
                    for idx, item in enumerate(raw_items):
                        if isinstance(item, dict):
                            ref_id = str(item.get("id") or "").strip()
                            if not ref_id:
                                report.findings.append(
                                    Finding(
                                        "error",
                                        "change-schema",
                                        delta_path,
                                        f"delta.yaml {section}[{idx}] requires a non-empty 'id'",
                                    )
                                )
                                continue
                            op = str(item.get("op") or "").strip().lower()
                            if section == "REPLACED":
                                op = op or "replace"
                            elif section == "RETIRED":
                                op = op or "retire"
                            if op and op not in {"modify", "replace", "retire"}:
                                report.findings.append(
                                    Finding(
                                        "error",
                                        "change-schema",
                                        delta_path,
                                        f"delta.yaml {section}[{idx}] invalid op '{op}' (expected modify, replace, or retire)",
                                    )
                                )
                            if op == "replace":
                                match_val = str(
                                    item.get("match") or item.get("old") or item.get("target") or ""
                                ).strip()
                                new_val = str(
                                    item.get("summary") or item.get("new") or item.get("with") or ""
                                ).strip()
                                if not match_val:
                                    report.findings.append(
                                        Finding(
                                            "error",
                                            "change-schema",
                                            delta_path,
                                            f"delta.yaml {section}[{idx}] replace op requires 'match' (or 'old'/'target')",
                                        )
                                    )
                                if not new_val:
                                    report.findings.append(
                                        Finding(
                                            "error",
                                            "change-schema",
                                            delta_path,
                                            f"delta.yaml {section}[{idx}] replace op requires 'summary' (or 'new'/'with')",
                                        )
                                    )
                            if op == "retire":
                                succ = str(
                                    item.get("successor") or item.get("replaced_by") or ""
                                ).strip()
                                if succ and succ not in by_id and succ not in added_ids:
                                    report.findings.append(
                                        Finding(
                                            "error",
                                            "change-ref",
                                            delta_path,
                                            f"delta.yaml {section}[{idx}] retire successor references unknown spec '{succ}'",
                                        )
                                    )
                        elif isinstance(item, str):
                            ref_id = item.strip()
                        else:
                            report.findings.append(
                                Finding(
                                    "error",
                                    "change-schema",
                                    delta_path,
                                    f"delta.yaml {section}[{idx}] must be a string or mapping",
                                )
                            )
                            continue
                        if ref_id and ref_id not in by_id:
                            report.findings.append(
                                Finding(
                                    "error",
                                    "change-ref",
                                    delta_path,
                                    f"delta.yaml {section} references unknown live spec '{ref_id}'",
                                )
                            )

        # Validate proposal.promise_ids now that delta ADDED ids are known
        if isinstance(proposal.get("promise_ids"), list):
            for pid in proposal["promise_ids"]:
                if isinstance(pid, str) and pid.strip():
                    clean_pid = pid.strip()
                    if clean_pid not in by_id and clean_pid not in added_ids:
                        report.findings.append(
                            Finding(
                                "error",
                                "change-ref",
                                proposal_path,
                                f"proposal.yaml promise_ids references unknown spec '{clean_pid}'",
                            )
                        )

        # 3. success.yaml
        if not success_path.is_file():
            if not proposal_no_spec_impact:
                report.findings.append(
                    Finding(
                        "warning",
                        "change-draft",
                        folder,
                        "open change packet is missing success.yaml",
                    )
                )
        else:
            parse_ok = True
            try:
                loaded = yaml.safe_load(success_path.read_text(encoding="utf-8"))
            except yaml.YAMLError as exc:
                report.findings.append(
                    Finding("error", "change-yaml", success_path, f"parse error: {exc}")
                )
                loaded = None
                parse_ok = False
            if parse_ok and not isinstance(loaded, dict):
                report.findings.append(
                    Finding(
                        "error",
                        "change-schema",
                        success_path,
                        "success.yaml must be a mapping",
                    )
                )
            elif isinstance(loaded, dict):
                success = loaded
                criteria_ids: set[str] = set()
                criteria_checks: list[tuple[str, str]] = []
                raw_criteria = success.get("criteria")
                if raw_criteria is not None:
                    if not isinstance(raw_criteria, list):
                        report.findings.append(
                            Finding(
                                "error",
                                "change-schema",
                                success_path,
                                "success.yaml 'criteria' must be a list",
                            )
                        )
                    else:
                        for idx, crit in enumerate(raw_criteria):
                            if not isinstance(crit, dict):
                                report.findings.append(
                                    Finding(
                                        "error",
                                        "change-schema",
                                        success_path,
                                        f"success.yaml criteria[{idx}] must be a mapping",
                                    )
                                )
                                continue
                            cid = str(crit.get("id") or "").strip()
                            if not cid:
                                report.findings.append(
                                    Finding(
                                        "error",
                                        "change-schema",
                                        success_path,
                                        f"success.yaml criteria[{idx}] requires a non-empty 'id'",
                                    )
                                )
                            elif cid in criteria_ids:
                                report.findings.append(
                                    Finding(
                                        "error",
                                        "change-schema",
                                        success_path,
                                        f"duplicate criterion id '{cid}' in success.yaml",
                                    )
                                )
                            else:
                                criteria_ids.add(cid)
                            promise = str(crit.get("promise") or "").strip()
                            if promise and promise not in by_id and promise not in added_ids:
                                report.findings.append(
                                    Finding(
                                        "error",
                                        "change-ref",
                                        success_path,
                                        f"criterion '{cid or idx}' references unknown promise '{promise}'",
                                    )
                                )
                            for chk in as_str_list(crit.get("checks")):
                                criteria_checks.append((cid or f"criteria[{idx}]", chk))
                            if "test_type" in crit and crit["test_type"] is not None:
                                raw_tt = crit["test_type"]
                                if not isinstance(raw_tt, str) or raw_tt.strip() not in TEST_TYPES:
                                    report.findings.append(
                                        Finding(
                                            "error",
                                            "change-schema",
                                            success_path,
                                            f"criterion '{cid or idx}' invalid test_type '{raw_tt}' (expected one of: {', '.join(sorted(TEST_TYPES))})",
                                        )
                                    )
                            if "execution_mode" in crit and crit["execution_mode"] is not None:
                                raw_em = crit["execution_mode"]
                                if not isinstance(raw_em, str) or raw_em.strip() not in EXECUTION_MODES:
                                    report.findings.append(
                                        Finding(
                                            "error",
                                            "change-schema",
                                            success_path,
                                            f"criterion '{cid or idx}' invalid execution_mode '{raw_em}' (expected one of: {', '.join(sorted(EXECUTION_MODES))})",
                                        )
                                    )

                sensor_ids: set[str] = set()
                raw_sensors = success.get("sensors")
                if raw_sensors is None:
                    report.findings.append(
                        Finding(
                            "warning",
                            "change-draft",
                            success_path,
                            "success.yaml has no 'sensors' list",
                        )
                    )
                elif not isinstance(raw_sensors, list):
                    report.findings.append(
                        Finding(
                            "error",
                            "change-schema",
                            success_path,
                            "success.yaml 'sensors' must be a list",
                        )
                    )
                else:
                    if not raw_sensors:
                        report.findings.append(
                            Finding(
                                "warning",
                                "change-draft",
                                success_path,
                                "success.yaml 'sensors' list is empty",
                            )
                        )
                    for idx, sensor in enumerate(raw_sensors):
                        if not isinstance(sensor, dict):
                            report.findings.append(
                                Finding(
                                    "error",
                                    "change-schema",
                                    success_path,
                                    f"success.yaml sensors[{idx}] must be a mapping",
                                )
                            )
                            continue
                        sid = str(sensor.get("id") or "").strip()
                        if sid:
                            if sid in sensor_ids:
                                report.findings.append(
                                    Finding(
                                        "error",
                                        "change-schema",
                                        success_path,
                                        f"duplicate sensor id '{sid}' in success.yaml",
                                    )
                                )
                            sensor_ids.add(sid)
                        raw_must = sensor.get("must")
                        raw_must_not = sensor.get("must_not")
                        has_must = False
                        has_must_not = False
                        if "must" in sensor and raw_must is not None:
                            if not isinstance(raw_must, str) or not raw_must.strip():
                                report.findings.append(
                                    Finding(
                                        "error",
                                        "change-schema",
                                        success_path,
                                        f"sensor '{sid or idx}' must be a non-empty string",
                                    )
                                )
                            else:
                                has_must = True
                        if "must_not" in sensor and raw_must_not is not None:
                            if not isinstance(raw_must_not, str) or not raw_must_not.strip():
                                report.findings.append(
                                    Finding(
                                        "error",
                                        "change-schema",
                                        success_path,
                                        f"sensor '{sid or idx}' must_not must be a non-empty string",
                                    )
                                )
                            else:
                                has_must_not = True
                        if has_must and has_must_not:
                            report.findings.append(
                                Finding(
                                    "error",
                                    "change-schema",
                                    success_path,
                                    f"sensor '{sid or idx}' cannot declare both 'must' and 'must_not'",
                                )
                            )
                        promise = str(sensor.get("promise") or "").strip()
                        if promise and promise not in by_id and promise not in added_ids:
                            report.findings.append(
                                Finding(
                                    "error",
                                    "change-ref",
                                    success_path,
                                    f"sensor '{sid or idx}' references unknown promise '{promise}'",
                                )
                            )
                        if "run" in sensor and sensor["run"] is not None:
                            run_cfg = sensor["run"]
                            if not isinstance(run_cfg, dict):
                                report.findings.append(
                                    Finding(
                                        "error",
                                        "change-schema",
                                        success_path,
                                        f"sensor '{sid or idx}' run must be a mapping",
                                    )
                                )
                            else:
                                if "argv" in run_cfg:
                                    argv = run_cfg["argv"]
                                    if not (
                                        isinstance(argv, list)
                                        and len(argv) > 0
                                        and all(isinstance(p, str) for p in argv)
                                    ):
                                        report.findings.append(
                                            Finding(
                                                "error",
                                                "change-schema",
                                                success_path,
                                                f"sensor '{sid or idx}' run.argv must be a non-empty list of strings",
                                            )
                                        )
                                for ukey in ("unittest", "test"):
                                    if ukey in run_cfg and run_cfg[ukey] is not None:
                                        if not isinstance(run_cfg[ukey], str) or not run_cfg[ukey].strip():
                                            report.findings.append(
                                                Finding(
                                                    "error",
                                                    "change-schema",
                                                    success_path,
                                                    f"sensor '{sid or idx}' run.{ukey} must be a non-empty string",
                                                )
                                            )
                        for linked_cid in as_str_list(sensor.get("criteria")):
                            if linked_cid not in criteria_ids:
                                report.findings.append(
                                    Finding(
                                        "error",
                                        "change-ref",
                                        success_path,
                                        f"sensor '{sid or idx}' references unknown criterion '{linked_cid}'",
                                    )
                                )
                        if "test_type" in sensor and sensor["test_type"] is not None:
                            raw_tt = sensor["test_type"]
                            if not isinstance(raw_tt, str) or raw_tt.strip() not in TEST_TYPES:
                                report.findings.append(
                                    Finding(
                                        "error",
                                        "change-schema",
                                        success_path,
                                        f"sensor '{sid or idx}' invalid test_type '{raw_tt}' (expected one of: {', '.join(sorted(TEST_TYPES))})",
                                    )
                                )
                        if "execution_mode" in sensor and sensor["execution_mode"] is not None:
                            raw_em = sensor["execution_mode"]
                            if not isinstance(raw_em, str) or raw_em.strip() not in EXECUTION_MODES:
                                report.findings.append(
                                    Finding(
                                        "error",
                                        "change-schema",
                                        success_path,
                                        f"sensor '{sid or idx}' invalid execution_mode '{raw_em}' (expected one of: {', '.join(sorted(EXECUTION_MODES))})",
                                    )
                                )
                        method = str(sensor.get("method") or "").strip().lower()
                        s_tt = (
                            sensor["test_type"].strip().lower()
                            if isinstance(sensor.get("test_type"), str)
                            else ""
                        )
                        s_em = (
                            sensor["execution_mode"].strip().lower()
                            if isinstance(sensor.get("execution_mode"), str)
                            else ""
                        )
                        is_manual = (
                            method.startswith("manual")
                            or s_tt == "manual"
                            or s_em == "manual"
                        )
                        if not is_manual and not _is_sensor_bound(sensor):
                            report.findings.append(
                                Finding(
                                    "warning",
                                    "change-draft",
                                    success_path,
                                    f"sensor '{sid or idx}' is unbound (no run.unittest or run.argv)",
                                )
                            )

                for crit_id, chk_id in criteria_checks:
                    if chk_id not in sensor_ids:
                        report.findings.append(
                            Finding(
                                "error",
                                "change-ref",
                                success_path,
                                f"criterion '{crit_id}' references unknown sensor '{chk_id}'",
                            )
                        )


def check_meta_and_layout(doc: SpecDoc, spec_root: Path, report: Report) -> None:
    if not doc.spec_id:
        report.findings.append(Finding("error", "1", doc.path, "meta.id is required"))
        return
    if doc.spec_id != doc.path.stem:
        report.findings.append(
            Finding(
                "error",
                "1",
                doc.path,
                f"meta.id '{doc.spec_id}' does not match filename '{doc.path.stem}'",
            )
        )
    if doc.level not in {"capability", "foundation", "system", "container", "component"}:
        report.findings.append(
            Finding("error", "7", doc.path, f"invalid meta.level '{doc.level}'")
        )
        return

    parent = expected_parent(spec_root, doc.level)
    if parent is not None:
        try:
            doc.path.resolve().relative_to(parent.resolve())
        except ValueError:
            report.findings.append(
                Finding(
                    "error",
                    "2",
                    doc.path,
                    f"{doc.level} spec must live under {parent}",
                )
            )

    version = str(doc.meta.get("version") or "")
    if not SEMVER_RE.match(version):
        report.findings.append(
            Finding("error", "9", doc.path, f"meta.version must be semver, got '{version}'")
        )

    changelog = doc.data.get("changelog")
    if not isinstance(changelog, list) or len(changelog) == 0:
        report.findings.append(
            Finding("error", "10", doc.path, "changelog must be a non-empty list")
        )

    introduced = str(doc.meta.get("introduced_in") or "")
    if not SEMVER_RE.match(introduced):
        report.findings.append(
            Finding("error", "12", doc.path, "meta.introduced_in is required semver")
        )

    status = str(doc.meta.get("status") or "").strip()
    if status and status not in SPEC_STATUSES:
        report.findings.append(
            Finding(
                "error",
                "meta-status",
                doc.path,
                f"invalid meta.status {status!r} (expected one of: {', '.join(sorted(SPEC_STATUSES))})",
            )
        )
    if status == "deprecated":
        if not SEMVER_RE.match(str(doc.meta.get("deprecated_in") or "")):
            report.findings.append(
                Finding(
                    "error",
                    "12",
                    doc.path,
                    "deprecated specs require meta.deprecated_in semver",
                )
            )
        replaced = str(doc.meta.get("replaced_by") or "")
        if not replaced:
            report.findings.append(
                Finding("error", "13", doc.path, "deprecated specs require meta.replaced_by")
            )

    if "acceptance" in doc.meta and doc.meta["acceptance"] is not None:
        raw_acc = doc.meta["acceptance"]
        if not isinstance(raw_acc, str) or raw_acc.strip() not in ACCEPTANCE_VALUES:
            report.findings.append(
                Finding(
                    "error",
                    "meta-lifecycle",
                    doc.path,
                    f"meta.acceptance must be one of {sorted(ACCEPTANCE_VALUES)}, got {raw_acc!r}",
                )
            )
    if "activation" in doc.meta and doc.meta["activation"] is not None:
        raw_act = doc.meta["activation"]
        if not isinstance(raw_act, str) or raw_act.strip() not in ACTIVATION_VALUES:
            report.findings.append(
                Finding(
                    "error",
                    "meta-lifecycle",
                    doc.path,
                    f"meta.activation must be one of {sorted(ACTIVATION_VALUES)}, got {raw_act!r}",
                )
            )
    if "visibility" in doc.meta and doc.meta["visibility"] is not None:
        raw_vis = doc.meta["visibility"]
        if not isinstance(raw_vis, str) or raw_vis.strip() not in VISIBILITY_VALUES:
            report.findings.append(
                Finding(
                    "error",
                    "meta-visibility",
                    doc.path,
                    f"meta.visibility must be one of {sorted(VISIBILITY_VALUES)}, got {raw_vis!r}",
                )
            )

    if doc.level in {"capability", "foundation"} and doc.spec_type:
        report.findings.append(
            Finding("error", "7", doc.path, f"{doc.level} specs must not set meta.type")
        )
    if doc.level == "system" and doc.spec_type not in (None, "system"):
        report.findings.append(
            Finding("error", "7", doc.path, "system specs must use type: system or omit type")
        )
    if doc.level == "container" and doc.spec_type not in (None, "container"):
        report.findings.append(
            Finding("error", "7", doc.path, "container specs must use type: container")
        )
    if doc.level == "component" and doc.spec_type and doc.spec_type not in COMPONENT_TYPES:
        report.findings.append(
            Finding("error", "7", doc.path, f"invalid component type '{doc.spec_type}'")
        )

    if "ai_config" in doc.data:
        if doc.spec_type not in AI_NATIVE_TYPES:
            report.findings.append(
                Finding(
                    "error",
                    "6",
                    doc.path,
                    "ai_config is only allowed on AI-native component types",
                )
            )

    if "realized_by" in doc.data and doc.level != "capability":
        report.findings.append(
            Finding("error", "8", doc.path, "realized_by is only valid on capability specs")
        )
    if "used_by" in doc.data and doc.level != "foundation":
        report.findings.append(
            Finding("error", "8", doc.path, "used_by is only valid on foundation specs")
        )


def check_references(doc: SpecDoc, by_id: dict[str, SpecDoc], report: Report) -> None:
    def require_id(spec_id: str, rule: str, hint: str) -> None:
        if spec_id not in by_id:
            report.findings.append(
                Finding("error", rule, doc.path, f"{hint} '{spec_id}' does not exist")
            )

    for cap_id in as_str_list(doc.data.get("implements")):
        if not cap_id.startswith("capability."):
            report.findings.append(
                Finding("error", "3", doc.path, f"implements id missing capability. prefix: {cap_id}")
            )
        require_id(cap_id, "3", "implements")

    realized = doc.data.get("realized_by") if isinstance(doc.data.get("realized_by"), dict) else {}
    for container_id in as_str_list(realized.get("containers")):
        require_id(container_id, "4", "realized_by.containers")
    for component_id in as_str_list(realized.get("components")):
        require_id(component_id, "4", "realized_by.components")

    capabilities = dig(doc.data, "system_context", "capabilities")
    for cap_id in as_str_list(capabilities):
        if not cap_id.startswith("capability."):
            report.findings.append(
                Finding(
                    "error",
                    "5",
                    doc.path,
                    f"system_context.capabilities missing capability. prefix: {cap_id}",
                )
            )
        require_id(cap_id, "5", "system_context.capabilities")

    replaced = str(doc.meta.get("replaced_by") or "")
    if replaced:
        require_id(replaced, "14", "replaced_by")

    for foundation_id in as_str_list(doc.data.get("uses")):
        require_id(foundation_id, "uses", "uses")


def check_bidirectional(docs: list[SpecDoc], by_id: dict[str, SpecDoc], report: Report) -> None:
    for doc in docs:
        for cap_id in as_str_list(doc.data.get("implements")):
            cap = by_id.get(cap_id)
            if not cap:
                continue
            realized = cap.data.get("realized_by") if isinstance(cap.data.get("realized_by"), dict) else {}
            bucket = "containers" if doc.level == "container" else "components"
            if doc.spec_id not in as_str_list(realized.get(bucket)):
                report.findings.append(
                    Finding(
                        "error",
                        "18",
                        doc.path,
                        f"implements {cap_id} but that spec does not list this id in realized_by.{bucket}",
                    )
                )

        for foundation_id in as_str_list(doc.data.get("uses")):
            foundation = by_id.get(foundation_id)
            if not foundation:
                continue
            used_by = (
                foundation.data.get("used_by")
                if isinstance(foundation.data.get("used_by"), dict)
                else {}
            )
            bucket = "containers" if doc.level == "container" else "components"
            if doc.spec_id not in as_str_list(used_by.get(bucket)):
                report.findings.append(
                    Finding(
                        "error",
                        "18",
                        doc.path,
                        f"uses {foundation_id} but that spec does not list this id in used_by.{bucket}",
                    )
                )

        deps = dig(doc.data, "implementation", "dependencies", "internal")
        if deps is None:
            deps = dig(doc.data, "dependencies", "internal")
        for dep_id in as_str_list(deps):
            dep = by_id.get(dep_id)
            if not dep:
                report.findings.append(
                    Finding("error", "18", doc.path, f"dependencies.internal '{dep_id}' does not exist")
                )
                continue
            reverse = dig(dep.data, "implementation", "depended_on_by", "components")
            if reverse is None:
                reverse = dig(dep.data, "depended_on_by", "components")
            if doc.spec_id not in as_str_list(reverse):
                report.findings.append(
                    Finding(
                        "error",
                        "18",
                        doc.path,
                        f"depends on {dep_id} but that spec does not list this id in depended_on_by.components",
                    )
                )

        depends_on = dig(doc.data, "relationships", "depends_on")
        for other_id in as_str_list(depends_on):
            other = by_id.get(other_id)
            if not other:
                report.findings.append(
                    Finding(
                        "error",
                        "18",
                        doc.path,
                        f"relationships.depends_on '{other_id}' does not exist",
                    )
                )
                continue
            reverse = dig(other.data, "depended_on_by", "containers")
            if reverse is None:
                reverse = dig(other.data, "implementation", "depended_on_by", "containers")
            if doc.spec_id not in as_str_list(reverse):
                report.findings.append(
                    Finding(
                        "error",
                        "18",
                        doc.path,
                        f"depends on {other_id} but that spec does not list this id in depended_on_by.containers",
                    )
                )


def check_classification(docs: list[SpecDoc], by_id: dict[str, SpecDoc], report: Report) -> None:
    def classification_of(doc: SpecDoc) -> str | None:
        value = dig(doc.data, "constraints", "data_classification")
        if not value:
            value = dig(
                doc.data,
                "implementation",
                "technical_constraints",
                "security",
                "data_classification",
            )
        return str(value) if value else None

    for doc in docs:
        if doc.level != "component":
            continue
        child = classification_of(doc)
        if child is None:
            continue
        child_rank = CLASSIFICATION_RANK.get(child)
        if child_rank is None:
            report.findings.append(
                Finding("error", "15", doc.path, f"unknown data_classification '{child}'")
            )
            continue
        for cap_id in as_str_list(doc.data.get("implements")):
            cap = by_id.get(cap_id)
            if not cap:
                continue
            parent = classification_of(cap)
            if parent is None:
                continue
            parent_rank = CLASSIFICATION_RANK.get(parent)
            if parent_rank is None:
                continue
            if child_rank < parent_rank:
                report.findings.append(
                    Finding(
                        "error",
                        "15",
                        doc.path,
                        f"data_classification '{child}' is weaker than {cap_id} '{parent}'",
                    )
                )


def check_rollout_and_tests(doc: SpecDoc, report: Report) -> None:
    rollout = dig(doc.data, "implementation", "rollout")
    if rollout is None:
        rollout = doc.data.get("rollout")
    if isinstance(rollout, dict):
        strategy = str(rollout.get("strategy") or "")
        flag = str(rollout.get("feature_flag") or "")
        if strategy in {"feature_flag", "dark_launch"} and not flag:
            report.findings.append(
                Finding(
                    "error",
                    "17",
                    doc.path,
                    f"rollout.strategy '{strategy}' requires rollout.feature_flag",
                )
            )

    classification = dig(doc.data, "constraints", "data_classification") or dig(
        doc.data,
        "implementation",
        "technical_constraints",
        "security",
        "data_classification",
    )
    test_strategy = dig(doc.data, "implementation", "validation", "test_strategy")
    if classification in {"confidential", "regulated"} and isinstance(test_strategy, dict):
        security = test_strategy.get("security")
        if security in (None, "", False):
            report.findings.append(
                Finding(
                    "warning",
                    "16",
                    doc.path,
                    "confidential/regulated data_classification implies a security test gate",
                )
            )


def check_analytics(docs: list[SpecDoc], by_id: dict[str, SpecDoc], report: Report) -> None:
    emitters: dict[str, list[str]] = {}
    for doc in docs:
        if doc.level != "capability":
            continue
        events = doc.data.get("analytics_events")
        uses = as_str_list(doc.data.get("uses"))
        if not events and "foundation.analytics_conventions" not in uses:
            continue
        realized = doc.data.get("realized_by") if isinstance(doc.data.get("realized_by"), dict) else {}
        realized_components = set(as_str_list(realized.get("components")))
        event_names: list[str] = []
        if isinstance(events, list):
            for event in events:
                if not isinstance(event, dict):
                    continue
                name = str(event.get("name") or "")
                emitted_by = str(event.get("emitted_by") or "")
                if name:
                    event_names.append(name)
                    emitters.setdefault(name, []).append(emitted_by or doc.spec_id)
                if emitted_by and emitted_by not in realized_components:
                    report.findings.append(
                        Finding(
                            "error",
                            "19",
                            doc.path,
                            f"analytics_events {name} emitted_by '{emitted_by}' is not in realized_by.components",
                        )
                    )
                owner = by_id.get(emitted_by)
                if owner:
                    planning_events = dig(owner.data, "planning", "analytics", "events")
                    names = []
                    if isinstance(planning_events, list):
                        for item in planning_events:
                            if isinstance(item, dict) and item.get("name"):
                                names.append(str(item["name"]))
                    if name and name not in names:
                        report.findings.append(
                            Finding(
                                "error",
                                "19",
                                owner.path,
                                f"must list analytics event '{name}' in planning.analytics.events",
                            )
                        )
        derived = dig(doc.data, "success_metrics", "derived_from")
        if isinstance(derived, dict):
            for metric, sources in derived.items():
                for source in as_str_list(sources):
                    if source not in event_names:
                        report.findings.append(
                            Finding(
                                "error",
                                "19",
                                doc.path,
                                f"success_metrics.derived_from {metric} references unknown event '{source}'",
                            )
                        )

    for name, owners in emitters.items():
        unique = [owner for owner in owners if owner]
        if len(set(unique)) > 1:
            report.findings.append(
                Finding(
                    "error",
                    "19",
                    None,
                    f"analytics event '{name}' is emitted by more than one component: {unique}",
                )
            )


def _check_unique_list_ids(
    doc: SpecDoc,
    items: Any,
    field_label: str,
    rule: str,
    report: Report,
    sev: str = "error",
) -> None:
    """Reject duplicate non-empty 'id' values within a keyed list of mappings."""
    if not isinstance(items, list):
        return
    seen: set[str] = set()
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        raw_id = item.get("id")
        if not isinstance(raw_id, str) or not raw_id.strip():
            continue
        eid = raw_id.strip()
        if eid in seen:
            report.findings.append(
                Finding(
                    sev,
                    rule,
                    doc.path,
                    f"duplicate id '{eid}' in {field_label} (at {field_label}[{idx}])",
                )
            )
        else:
            seen.add(eid)


def check_capability_flows(doc: SpecDoc, report: Report) -> None:
    """Rule 22: a flow mapping needs a non-empty unique id. Strings stay valid. goal is optional."""
    if doc.level != "capability":
        return
    flows = doc.data.get("flows")
    if not isinstance(flows, list):
        return
    for index, item in enumerate(flows):
        if isinstance(item, str):
            if not item.strip():
                report.findings.append(
                    Finding("error", "22", doc.path, f"flows[{index}] string must be non-empty")
                )
            continue
        if isinstance(item, dict):
            ident = item.get("id")
            if not isinstance(ident, str) or not ident.strip():
                report.findings.append(
                    Finding(
                        "error",
                        "22",
                        doc.path,
                        f"flows[{index}] mapping requires a non-empty id",
                    )
                )
            continue
        report.findings.append(
            Finding(
                "error",
                "22",
                doc.path,
                f"flows[{index}] must be a string or a mapping",
            )
        )
    _check_unique_list_ids(doc, flows, "flows", "22", report, "error")


def check_refs_and_names(doc: SpecDoc, report: Report) -> None:
    refs = doc.data.get("refs")
    refs_by_id: dict[str, dict[str, Any]] = {}
    if isinstance(refs, list):
        for ref in refs:
            if isinstance(ref, dict) and ref.get("id"):
                refs_by_id[str(ref["id"])] = ref

    blobs: list[str] = []
    diagrams = doc.data.get("diagrams")
    if isinstance(diagrams, list):
        for diagram in diagrams:
            if isinstance(diagram, dict):
                mermaid = diagram.get("mermaid") or ""
                blobs.append(str(mermaid))
                blobs.append(str(diagram.get("description") or ""))

    used_ids = set()
    for blob in blobs:
        used_ids.update(REF_INTERPOLATION_RE.findall(blob))

    for ref_id in used_ids:
        ref = refs_by_id.get(ref_id)
        if not ref:
            report.findings.append(
                Finding("error", "20", doc.path, f"diagram interpolates unknown ref '{ref_id}'")
            )
            continue
        if not (ref.get("url") or ref.get("path")):
            report.findings.append(
                Finding(
                    "error",
                    "20",
                    doc.path,
                    f"ref '{ref_id}' used in a diagram must have url or path",
                )
            )

    names: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key in {"name", "id"} and isinstance(value, str):
                    names.append(value)
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(dig(doc.data, "planning", "analytics") or {})
    walk(dig(doc.data, "implementation", "observability") or {})
    walk(dig(doc.data, "implementation", "contracts") or {})
    walk(doc.data.get("analytics_events") or [])

    normalized: dict[str, str] = {}
    for name in names:
        key = re.sub(r"[^a-z0-9]", "", name.lower())
        if not key:
            continue
        previous = normalized.get(key)
        if previous and previous != name and (
            CAMEL_RE.search(name) or CAMEL_RE.search(previous) or "_" in name or "_" in previous
        ):
            report.findings.append(
                Finding(
                    "warning",
                    "21",
                    doc.path,
                    f"conflicting identifiers '{previous}' and '{name}'",
                )
            )
        normalized.setdefault(key, name)


def check_container_architecture(doc: SpecDoc, report: Report, sev: str) -> None:
    """Rule 23: container_architecture.type must be in the expanded 8-value enum when non-empty."""
    if doc.level != "container":
        return
    ctype = dig(doc.data, "container_architecture", "type")
    if ctype is None or ctype == "":
        return
    if not isinstance(ctype, str) or ctype.strip() not in CONTAINER_TYPES:
        report.findings.append(
            Finding(
                sev,
                "23",
                doc.path,
                f"invalid container_architecture.type {ctype!r} (expected one of: {', '.join(sorted(CONTAINER_TYPES))})",
            )
        )


def check_foundations_v92(
    docs: list[SpecDoc], by_id: dict[str, SpecDoc], report: Report, sev: str
) -> None:
    """Rules 24 & 25: foundation.extends targets/cycles, invariants, and waivers."""
    foundations = [doc for doc in docs if doc.level == "foundation"]
    extends_map: dict[str, list[str]] = {}

    for doc in foundations:
        raw_extends = doc.data.get("extends")
        targets: list[str] = []
        if raw_extends is not None:
            if not isinstance(raw_extends, list):
                report.findings.append(
                    Finding(sev, "24", doc.path, "foundation.extends must be a list of foundation spec IDs")
                )
            else:
                for idx, item in enumerate(raw_extends):
                    if not isinstance(item, str) or not item.strip():
                        report.findings.append(
                            Finding(sev, "24", doc.path, f"foundation.extends[{idx}] must be a non-empty string")
                        )
                        continue
                    target_id = item.strip()
                    target_doc = by_id.get(target_id)
                    if target_doc is None or target_doc.level != "foundation":
                        report.findings.append(
                            Finding(
                                sev,
                                "24",
                                doc.path,
                                f"foundation.extends target '{target_id}' does not exist as a foundation spec",
                            )
                        )
                    else:
                        targets.append(target_id)
        if doc.spec_id:
            extends_map[doc.spec_id] = targets

    # Cycle detection across foundation.extends
    reported_cycles: set[tuple[str, ...]] = set()
    for doc in foundations:
        if not doc.spec_id:
            continue
        path: list[str] = []
        on_stack: set[str] = set()
        visited_local: set[str] = set()

        def dfs(node: str) -> None:
            on_stack.add(node)
            path.append(node)
            for nxt in extends_map.get(node, []):
                if nxt in on_stack:
                    cycle_start = path.index(nxt)
                    cycle = path[cycle_start:] + [nxt]
                    canonical = tuple(sorted(set(cycle)))
                    if canonical not in reported_cycles:
                        reported_cycles.add(canonical)
                        report.findings.append(
                            Finding(
                                sev,
                                "24",
                                doc.path,
                                f"foundation.extends cycle detected: {' -> '.join(cycle)}",
                            )
                        )
                elif nxt not in visited_local:
                    dfs(nxt)
            path.pop()
            on_stack.remove(node)
            visited_local.add(node)

        dfs(doc.spec_id)

    # Collect own invariant IDs and validate invariants shape
    own_invariants: dict[str, set[str]] = {}
    for doc in foundations:
        inv_ids: set[str] = set()
        raw_invariants = doc.data.get("invariants")
        if raw_invariants is not None:
            if not isinstance(raw_invariants, list):
                report.findings.append(
                    Finding(sev, "25", doc.path, "foundation.invariants must be a list")
                )
            else:
                for idx, inv in enumerate(raw_invariants):
                    if not isinstance(inv, dict):
                        report.findings.append(
                            Finding(sev, "25", doc.path, f"foundation.invariants[{idx}] must be a mapping")
                        )
                        continue
                    iid = inv.get("id")
                    rule = inv.get("rule")
                    if not isinstance(iid, str) or not iid.strip():
                        report.findings.append(
                            Finding(
                                sev,
                                "25",
                                doc.path,
                                f"foundation.invariants[{idx}] requires a non-empty 'id'",
                            )
                        )
                    else:
                        inv_ids.add(iid.strip())
                    if not isinstance(rule, str) or not rule.strip():
                        report.findings.append(
                            Finding(
                                sev,
                                "25",
                                doc.path,
                                f"foundation.invariants[{idx}] requires a non-empty 'rule'",
                            )
                        )
                _check_unique_list_ids(doc, raw_invariants, "invariants", "25", report, "error")
        if doc.spec_id:
            own_invariants[doc.spec_id] = inv_ids

    def inherited_invariants(start_id: str) -> set[str]:
        collected: set[str] = set()
        seen: set[str] = set()
        stack = [start_id]
        while stack:
            curr = stack.pop()
            if curr in seen:
                continue
            seen.add(curr)
            collected.update(own_invariants.get(curr, set()))
            for nxt in extends_map.get(curr, []):
                if nxt not in seen:
                    stack.append(nxt)
        return collected

    for doc in foundations:
        raw_waivers = doc.data.get("waivers")
        if raw_waivers is None:
            continue
        if not isinstance(raw_waivers, list):
            report.findings.append(
                Finding(sev, "25", doc.path, "foundation.waivers must be a list")
            )
            continue
        available = inherited_invariants(doc.spec_id) if doc.spec_id else set()
        for idx, waiver in enumerate(raw_waivers):
            if not isinstance(waiver, dict):
                report.findings.append(
                    Finding(sev, "25", doc.path, f"foundation.waivers[{idx}] must be a mapping")
                )
                continue
            inv_id = waiver.get("invariant_id")
            reason = waiver.get("reason")
            owner = waiver.get("owner")
            if not isinstance(inv_id, str) or not inv_id.strip():
                report.findings.append(
                    Finding(
                        sev,
                        "25",
                        doc.path,
                        f"foundation.waivers[{idx}] requires a non-empty 'invariant_id'",
                    )
                )
            elif inv_id.strip() not in available:
                report.findings.append(
                    Finding(
                        sev,
                        "25",
                        doc.path,
                        f"foundation.waivers[{idx}] references unknown invariant_id '{inv_id.strip()}' (not in this foundation or its extends chain)",
                    )
                )
            if not isinstance(reason, str) or not reason.strip():
                report.findings.append(
                    Finding(
                        sev,
                        "25",
                        doc.path,
                        f"foundation.waivers[{idx}] requires a non-empty 'reason'",
                    )
                )
            if not isinstance(owner, str) or not owner.strip():
                report.findings.append(
                    Finding(
                        sev,
                        "25",
                        doc.path,
                        f"foundation.waivers[{idx}] requires a non-empty 'owner'",
                    )
                )


def check_external_systems(
    doc: SpecDoc, by_id: dict[str, SpecDoc], report: Report, sev: str
) -> None:
    """Rule 26: system_context.external_systems[] boundary contracts (plain strings remain valid)."""
    ext_list = dig(doc.data, "system_context", "external_systems")
    if ext_list is None:
        return
    if not isinstance(ext_list, list):
        report.findings.append(
            Finding(sev, "26", doc.path, "system_context.external_systems must be a list")
        )
        return
    for idx, item in enumerate(ext_list):
        if isinstance(item, str):
            continue
        if not isinstance(item, dict):
            report.findings.append(
                Finding(
                    sev,
                    "26",
                    doc.path,
                    f"system_context.external_systems[{idx}] must be a string or mapping",
                )
            )
            continue
        eid = item.get("id")
        if not isinstance(eid, str) or not eid.strip():
            report.findings.append(
                Finding(
                    sev,
                    "26",
                    doc.path,
                    f"system_context.external_systems[{idx}] mapping requires a non-empty 'id'",
                )
            )
        if "failure_mode" in item and item["failure_mode"] is not None and item["failure_mode"] != "":
            fm = item["failure_mode"]
            if not isinstance(fm, str) or fm.strip() not in EXTERNAL_FAILURE_MODES:
                report.findings.append(
                    Finding(
                        sev,
                        "26",
                        doc.path,
                        f"system_context.external_systems[{idx}] invalid failure_mode {fm!r} (expected one of: {', '.join(sorted(EXTERNAL_FAILURE_MODES))})",
                    )
                )
        if "owner_component" in item and item["owner_component"] is not None and item["owner_component"] != "":
            owner_comp = item["owner_component"]
            if not isinstance(owner_comp, str) or not owner_comp.strip():
                report.findings.append(
                    Finding(
                        sev,
                        "26",
                        doc.path,
                        f"system_context.external_systems[{idx}] owner_component must be a component spec ID",
                    )
                )
            else:
                target = by_id.get(owner_comp.strip())
                if target is None or target.level != "component":
                    report.findings.append(
                        Finding(
                            sev,
                            "26",
                            doc.path,
                            f"system_context.external_systems[{idx}] owner_component '{owner_comp.strip()}' does not reference an existing component",
                        )
                    )


def check_entities_v92(docs: list[SpecDoc], report: Report, sev: str) -> None:
    """Rule 27: capability.entities[] and capability.uses_entities[]."""
    declared_entities: set[str] = set()
    cap_docs = [doc for doc in docs if doc.level == "capability"]

    for doc in cap_docs:
        raw_entities = doc.data.get("entities")
        if raw_entities is None:
            continue
        if not isinstance(raw_entities, list):
            report.findings.append(
                Finding(sev, "27", doc.path, "capability.entities must be a list")
            )
            continue
        _check_unique_list_ids(doc, raw_entities, "entities", "27", report, "error")
        for idx, ent in enumerate(raw_entities):
            if not isinstance(ent, dict):
                report.findings.append(
                    Finding(sev, "27", doc.path, f"entities[{idx}] must be a mapping")
                )
                continue
            eid = ent.get("id")
            if not isinstance(eid, str) or not eid.strip():
                report.findings.append(
                    Finding(sev, "27", doc.path, f"entities[{idx}] requires a non-empty 'id'")
                )
                label = f"entities[{idx}]"
            else:
                declared_entities.add(eid.strip())
                label = f"entities[{idx}] ('{eid.strip()}')"

            states = ent.get("states")
            state_set: set[str] = set()
            if not isinstance(states, list):
                report.findings.append(
                    Finding(sev, "27", doc.path, f"{label} requires 'states' as a list")
                )
            else:
                state_set = {s for s in states if isinstance(s, str) and s.strip()}

            terminal_states = ent.get("terminal_states")
            if terminal_states is not None:
                if not isinstance(terminal_states, list):
                    report.findings.append(
                        Finding(sev, "27", doc.path, f"{label} 'terminal_states' must be a list")
                    )
                elif state_set:
                    for ts in terminal_states:
                        if not isinstance(ts, str) or ts not in state_set:
                            report.findings.append(
                                Finding(
                                    sev,
                                    "27",
                                    doc.path,
                                    f"{label} terminal_state {ts!r} is not in states {sorted(state_set)}",
                                )
                            )

            transitions = ent.get("transitions")
            if transitions is not None:
                if not isinstance(transitions, list):
                    report.findings.append(
                        Finding(sev, "27", doc.path, f"{label} 'transitions' must be a list")
                    )
                else:
                    for tidx, tr in enumerate(transitions):
                        if not isinstance(tr, dict):
                            report.findings.append(
                                Finding(
                                    sev,
                                    "27",
                                    doc.path,
                                    f"{label} transitions[{tidx}] must be a mapping",
                                )
                            )
                            continue
                        if state_set:
                            src = tr.get("from")
                            dst = tr.get("to")
                            if src not in state_set:
                                report.findings.append(
                                    Finding(
                                        sev,
                                        "27",
                                        doc.path,
                                        f"{label} transitions[{tidx}].from {src!r} is not in states {sorted(state_set)}",
                                    )
                                )
                            if dst not in state_set:
                                report.findings.append(
                                    Finding(
                                        sev,
                                        "27",
                                        doc.path,
                                        f"{label} transitions[{tidx}].to {dst!r} is not in states {sorted(state_set)}",
                                    )
                                )

            disposal = ent.get("disposal")
            if disposal is not None:
                if not isinstance(disposal, dict):
                    report.findings.append(
                        Finding(sev, "27", doc.path, f"{label} 'disposal' must be a mapping")
                    )
                elif "delete_cascade" in disposal and disposal["delete_cascade"] is not None:
                    if not isinstance(disposal["delete_cascade"], list):
                        report.findings.append(
                            Finding(
                                sev,
                                "27",
                                doc.path,
                                f"{label} disposal.delete_cascade must be a list",
                            )
                        )

    for doc in cap_docs:
        raw_uses = doc.data.get("uses_entities")
        if raw_uses is None:
            continue
        if not isinstance(raw_uses, list):
            report.findings.append(
                Finding(sev, "27", doc.path, "capability.uses_entities must be a list")
            )
            continue
        for idx, ref_id in enumerate(raw_uses):
            if not isinstance(ref_id, str) or not ref_id.strip():
                report.findings.append(
                    Finding(sev, "27", doc.path, f"uses_entities[{idx}] must be a non-empty string")
                )
            elif ref_id.strip() not in declared_entities:
                report.findings.append(
                    Finding(
                        sev,
                        "27",
                        doc.path,
                        f"uses_entities references undeclared entity '{ref_id.strip()}'",
                    )
                )


def check_resources_v92(doc: SpecDoc, report: Report, sev: str) -> None:
    """Rule 28: implementation.resources[] and container_architecture.resources[]."""
    buckets: list[tuple[Any, str]] = [
        (dig(doc.data, "implementation", "resources"), "implementation.resources"),
        (dig(doc.data, "container_architecture", "resources"), "container_architecture.resources"),
    ]
    for raw_resources, label in buckets:
        if raw_resources is None:
            continue
        if not isinstance(raw_resources, list):
            report.findings.append(
                Finding(sev, "28", doc.path, f"{label} must be a list")
            )
            continue
        for idx, res in enumerate(raw_resources):
            if not isinstance(res, dict):
                report.findings.append(
                    Finding(sev, "28", doc.path, f"{label}[{idx}] must be a mapping")
                )
                continue
            name = res.get("name")
            if not isinstance(name, str) or not name.strip():
                report.findings.append(
                    Finding(sev, "28", doc.path, f"{label}[{idx}] requires a non-empty 'name'")
                )
            if "init" in res and res["init"] is not None and res["init"] != "":
                init_val = res["init"]
                if not isinstance(init_val, str) or init_val.strip() not in RESOURCE_INIT_VALUES:
                    report.findings.append(
                        Finding(
                            sev,
                            "28",
                            doc.path,
                            f"{label}[{idx}] invalid init {init_val!r} (expected 'lazy' or 'eager')",
                        )
                    )


def check_diagram_roles(doc: SpecDoc, report: Report, sev: str) -> None:
    """Rule 29: diagrams[].diagram_role must be in the 3-value taxonomy when present, and ids unique."""
    diagrams = doc.data.get("diagrams")
    if isinstance(diagrams, list):
        _check_unique_list_ids(doc, diagrams, "diagrams", "29", report, "error")
        for idx, diagram in enumerate(diagrams):
            if not isinstance(diagram, dict):
                continue
            if "diagram_role" not in diagram or diagram["diagram_role"] is None or diagram["diagram_role"] == "":
                continue
            role = diagram["diagram_role"]
            if not isinstance(role, str) or role.strip() not in DIAGRAM_ROLES:
                report.findings.append(
                    Finding(
                        sev,
                        "29",
                        doc.path,
                        f"diagrams[{idx}].diagram_role invalid value {role!r} (expected one of: {', '.join(sorted(DIAGRAM_ROLES))})",
                    )
                )
    for key in ("guardrails", "evaluators"):
        if isinstance(doc.data.get(key), list):
            _check_unique_list_ids(doc, doc.data.get(key), key, "33", report, "error")


def _extract_cap_event_names(raw_events: Any) -> list[str]:
    names: list[str] = []
    if not isinstance(raw_events, list):
        return names
    for item in raw_events:
        if isinstance(item, str) and item.strip():
            names.append(item.strip())
        elif isinstance(item, dict):
            name = item.get("name")
            if isinstance(name, str) and name.strip():
                names.append(name.strip())
    return names


def _has_observability_signal(obs: dict[str, Any]) -> bool:
    for key in ("slos", "slis", "metrics"):
        val = obs.get(key)
        if isinstance(val, (list, dict)) and len(val) > 0:
            return True
        if isinstance(val, str) and val.strip():
            return True
    alerting = obs.get("alerting")
    if isinstance(alerting, dict):
        for aval in alerting.values():
            if isinstance(aval, (list, dict)) and len(aval) > 0:
                return True
            if isinstance(aval, str) and aval.strip():
                return True
    elif isinstance(alerting, list) and len(alerting) > 0:
        return True
    elif isinstance(alerting, str) and alerting.strip():
        return True
    return False


def check_analytics_and_privacy_v921(
    docs: list[SpecDoc], by_id: dict[str, SpecDoc], report: Report, sev: str
) -> None:
    """Rules 30 & 31 (v9.2.1): analytics event alignment/shape and PII/PHI safety."""
    for doc in docs:
        # Capability-level analytics_events shape & pii_safe/pii_fields contradiction
        if doc.level == "capability":
            cap_events = doc.data.get("analytics_events")
            if isinstance(cap_events, list):
                for idx, ev in enumerate(cap_events):
                    if not isinstance(ev, dict):
                        continue
                    ev_name = str(ev.get("name") or f"analytics_events[{idx}]")
                    if "pii_safe" in ev and ev["pii_safe"] is not None and not isinstance(ev["pii_safe"], bool):
                        report.findings.append(
                            Finding(
                                sev,
                                "30",
                                doc.path,
                                f"analytics_events[{idx}] ('{ev_name}') pii_safe must be a boolean",
                            )
                        )
                    if "pii_fields" in ev and ev["pii_fields"] is not None and not isinstance(ev["pii_fields"], list):
                        report.findings.append(
                            Finding(
                                sev,
                                "30",
                                doc.path,
                                f"analytics_events[{idx}] ('{ev_name}') pii_fields must be a list",
                            )
                        )
                    if ev.get("pii_safe") is True and isinstance(ev.get("pii_fields"), list) and len(ev["pii_fields"]) > 0:
                        report.findings.append(
                            Finding(
                                sev,
                                "31",
                                doc.path,
                                f"analytics event '{ev_name}' declares pii_safe: true alongside non-empty pii_fields {ev['pii_fields']!r}",
                            )
                        )
            continue

        if doc.level != "component":
            continue

        planning_events = dig(doc.data, "planning", "analytics", "events")
        if planning_events is None:
            continue
        if not isinstance(planning_events, list):
            report.findings.append(
                Finding(sev, "30", doc.path, "planning.analytics.events must be a list")
            )
            continue

        # Collect parent capability analytics_events if any implemented capability declares them
        cap_declared_events: set[str] = set()
        has_cap_analytics = False
        for cap_id in as_str_list(doc.data.get("implements")):
            cap = by_id.get(cap_id)
            if not cap or cap.level != "capability":
                continue
            names = _extract_cap_event_names(cap.data.get("analytics_events"))
            if names:
                has_cap_analytics = True
                cap_declared_events.update(names)

        all_events_declare_pii_safe = len(planning_events) > 0
        for idx, ev in enumerate(planning_events):
            if not isinstance(ev, dict):
                report.findings.append(
                    Finding(
                        sev,
                        "30",
                        doc.path,
                        f"planning.analytics.events[{idx}] must be a mapping",
                    )
                )
                all_events_declare_pii_safe = False
                continue

            raw_name = ev.get("name")
            if not isinstance(raw_name, str) or not raw_name.strip():
                report.findings.append(
                    Finding(
                        sev,
                        "30",
                        doc.path,
                        f"planning.analytics.events[{idx}] requires a non-empty 'name'",
                    )
                )
                ev_name = f"planning.analytics.events[{idx}]"
            else:
                ev_name = raw_name.strip()
                if has_cap_analytics and ev_name not in cap_declared_events:
                    report.findings.append(
                        Finding(
                            sev,
                            "30",
                            doc.path,
                            f"planning.analytics.events '{ev_name}' does not match any event declared in implemented capability analytics_events",
                        )
                    )

            if "pii_safe" in ev and ev["pii_safe"] is not None:
                if not isinstance(ev["pii_safe"], bool):
                    report.findings.append(
                        Finding(
                            sev,
                            "30",
                            doc.path,
                            f"planning.analytics.events[{idx}] ('{ev_name}') pii_safe must be a boolean",
                        )
                    )
                    all_events_declare_pii_safe = False
            else:
                all_events_declare_pii_safe = False

            if "pii_fields" in ev and ev["pii_fields"] is not None:
                if not isinstance(ev["pii_fields"], list):
                    report.findings.append(
                        Finding(
                            sev,
                            "30",
                            doc.path,
                            f"planning.analytics.events[{idx}] ('{ev_name}') pii_fields must be a list",
                        )
                    )

            if ev.get("pii_safe") is True and isinstance(ev.get("pii_fields"), list) and len(ev["pii_fields"]) > 0:
                report.findings.append(
                    Finding(
                        sev,
                        "31",
                        doc.path,
                        f"analytics event '{ev_name}' declares pii_safe: true alongside non-empty pii_fields {ev['pii_fields']!r}",
                    )
                )

        # Confidential/regulated component privacy guard on analytics events
        classification = dig(
            doc.data,
            "implementation",
            "technical_constraints",
            "security",
            "data_classification",
        ) or dig(
            doc.data,
            "technical_constraints",
            "security",
            "data_classification",
        )
        if (
            isinstance(classification, str)
            and classification.strip() in {"confidential", "regulated"}
            and len(planning_events) > 0
        ):
            uses_list = as_str_list(doc.data.get("uses"))
            if "foundation.privacy_consent" not in uses_list and not all_events_declare_pii_safe:
                report.findings.append(
                    Finding(
                        sev,
                        "31",
                        doc.path,
                        f"component with data_classification '{classification.strip()}' declares planning.analytics.events without explicit pii_safe on events or 'foundation.privacy_consent' in uses",
                    )
                )


def check_observability_v921(doc: SpecDoc, report: Report, sev: str) -> None:
    """Rule 32 (v9.2.1): observability.correlation.join_key type & rollback_trigger signal alignment."""
    if doc.level not in {"component", "container"}:
        return

    observability = dig(doc.data, "implementation", "observability")
    if observability is None:
        observability = doc.data.get("observability")

    rollout = dig(doc.data, "implementation", "rollout")
    if rollout is None:
        rollout = doc.data.get("rollout")

    if isinstance(observability, dict):
        corr = observability.get("correlation")
        if isinstance(corr, dict) and "join_key" in corr and corr["join_key"] is not None:
            if not isinstance(corr["join_key"], str):
                report.findings.append(
                    Finding(
                        sev,
                        "32",
                        doc.path,
                        f"observability.correlation.join_key must be a string (got {type(corr['join_key']).__name__})",
                    )
                )

        if isinstance(rollout, dict):
            trigger = rollout.get("rollback_trigger")
            if isinstance(trigger, str) and trigger.strip():
                if not _has_observability_signal(observability):
                    report.findings.append(
                        Finding(
                            sev,
                            "32",
                            doc.path,
                            "rollout.rollback_trigger is non-empty alongside an observability block, but observability defines no slos, slis, metrics, or alerting entry",
                        )
                    )


def check_ai_native_v921(
    doc: SpecDoc,
    by_id: dict[str, SpecDoc],
    report: Report,
    sev: str,
) -> None:
    """Rules 6, 33-36 (v9.2.1): require ai_config on AI-native components and validate evaluator/guardrail/harness/loop contracts."""
    if doc.level != "component" or doc.spec_type not in AI_NATIVE_TYPES:
        return

    if "ai_config" not in doc.data or doc.data.get("ai_config") is None:
        report.findings.append(
            Finding(
                sev,
                "6",
                doc.path,
                f"AI-native component type '{doc.spec_type}' requires an 'ai_config' mapping",
            )
        )
        return

    ai_cfg = doc.data.get("ai_config")
    if not isinstance(ai_cfg, dict):
        report.findings.append(
            Finding(
                sev,
                "6",
                doc.path,
                f"ai_config on '{doc.spec_type}' must be a mapping (got {type(ai_cfg).__name__})",
            )
        )
        return

    if doc.spec_type == "evaluator":
        if "mode" in ai_cfg and ai_cfg["mode"] is not None:
            mode = ai_cfg["mode"]
            if not isinstance(mode, str) or mode.strip() not in EVALUATOR_MODES:
                report.findings.append(
                    Finding(
                        sev,
                        "33",
                        doc.path,
                        f"evaluator ai_config.mode must be one of {sorted(EVALUATOR_MODES)} (got {mode!r})",
                    )
                )

        if "sample_rate" in ai_cfg and ai_cfg["sample_rate"] is not None:
            sr = ai_cfg["sample_rate"]
            if (
                isinstance(sr, bool)
                or not isinstance(sr, (int, float))
                or not (0.0 <= float(sr) <= 1.0)
            ):
                report.findings.append(
                    Finding(
                        sev,
                        "33",
                        doc.path,
                        f"evaluator ai_config.sample_rate must be a number in [0.0, 1.0] (got {sr!r})",
                    )
                )

        if "metrics" in ai_cfg and ai_cfg["metrics"] is not None:
            metrics = ai_cfg["metrics"]
            if not isinstance(metrics, list):
                report.findings.append(
                    Finding(
                        sev,
                        "33",
                        doc.path,
                        f"evaluator ai_config.metrics must be a list (got {type(metrics).__name__})",
                    )
                )
            else:
                for idx, item in enumerate(metrics):
                    if not isinstance(item, dict):
                        report.findings.append(
                            Finding(
                                sev,
                                "33",
                                doc.path,
                                f"evaluator ai_config.metrics[{idx}] must be a mapping (got {type(item).__name__})",
                            )
                        )
                        continue
                    mname = item.get("name")
                    if not isinstance(mname, str) or not mname.strip():
                        report.findings.append(
                            Finding(
                                sev,
                                "33",
                                doc.path,
                                f"evaluator ai_config.metrics[{idx}].name must be a non-empty string",
                            )
                        )
                    mthresh = item.get("threshold")
                    if (
                        mthresh is None
                        or isinstance(mthresh, bool)
                        or not isinstance(mthresh, (str, int, float))
                        or (isinstance(mthresh, float) and not math.isfinite(mthresh))
                        or (isinstance(mthresh, str) and not mthresh.strip())
                    ):
                        report.findings.append(
                            Finding(
                                sev,
                                "33",
                                doc.path,
                                f"evaluator ai_config.metrics[{idx}].threshold must be a non-empty string or finite number",
                            )
                        )

        if "target" in ai_cfg and ai_cfg["target"] is not None:
            target = ai_cfg["target"]
            if not isinstance(target, str):
                report.findings.append(
                    Finding(
                        sev,
                        "33",
                        doc.path,
                        f"evaluator ai_config.target must be a string (got {type(target).__name__})",
                    )
                )
            else:
                t = target.strip()
                if SPEC_ID_LIKE_RE.match(t) and t not in by_id:
                    report.findings.append(
                        Finding(
                            sev,
                            "33",
                            doc.path,
                            f"evaluator ai_config.target '{t}' does not match any existing spec ID",
                        )
                    )

    elif doc.spec_type == "guardrail":
        if "scope" in ai_cfg and ai_cfg["scope"] is not None:
            scope = ai_cfg["scope"]
            if not isinstance(scope, str) or scope.strip() not in GUARDRAIL_SCOPES:
                report.findings.append(
                    Finding(
                        sev,
                        "34",
                        doc.path,
                        f"guardrail ai_config.scope must be one of {sorted(GUARDRAIL_SCOPES)} (got {scope!r})",
                    )
                )

        if "enforcement" in ai_cfg and ai_cfg["enforcement"] is not None:
            enf = ai_cfg["enforcement"]
            if not isinstance(enf, str) or enf.strip() not in GUARDRAIL_ENFORCEMENTS:
                report.findings.append(
                    Finding(
                        sev,
                        "34",
                        doc.path,
                        f"guardrail ai_config.enforcement must be one of {sorted(GUARDRAIL_ENFORCEMENTS)} (got {enf!r})",
                    )
                )

        if "fail_mode" in ai_cfg and ai_cfg["fail_mode"] is not None:
            fm = ai_cfg["fail_mode"]
            if not isinstance(fm, str) or fm.strip() not in GUARDRAIL_FAIL_MODES:
                report.findings.append(
                    Finding(
                        sev,
                        "34",
                        doc.path,
                        f"guardrail ai_config.fail_mode must be one of {sorted(GUARDRAIL_FAIL_MODES)} (got {fm!r})",
                    )
                )

        if "targets" in ai_cfg and ai_cfg["targets"] is not None:
            targets = ai_cfg["targets"]
            if not isinstance(targets, list):
                report.findings.append(
                    Finding(
                        sev,
                        "34",
                        doc.path,
                        f"guardrail ai_config.targets must be a list (got {type(targets).__name__})",
                    )
                )
            else:
                for idx, target_id in enumerate(targets):
                    if not isinstance(target_id, str) or not target_id.strip():
                        report.findings.append(
                            Finding(
                                sev,
                                "34",
                                doc.path,
                                f"guardrail ai_config.targets[{idx}] must be a non-empty spec ID string",
                            )
                        )
                    elif target_id.strip() not in by_id:
                        report.findings.append(
                            Finding(
                                sev,
                                "34",
                                doc.path,
                                f"guardrail ai_config.targets[{idx}] '{target_id.strip()}' does not match any existing spec ID",
                            )
                        )

    elif doc.spec_type == "harness":
        if "permissions" in ai_cfg and ai_cfg["permissions"] is not None:
            perms = ai_cfg["permissions"]
            if not isinstance(perms, list):
                report.findings.append(
                    Finding(
                        sev,
                        "35",
                        doc.path,
                        f"harness ai_config.permissions must be a list (got {type(perms).__name__})",
                    )
                )

        if "hooks" in ai_cfg and ai_cfg["hooks"] is not None:
            hooks = ai_cfg["hooks"]
            if not isinstance(hooks, list):
                report.findings.append(
                    Finding(
                        sev,
                        "35",
                        doc.path,
                        f"harness ai_config.hooks must be a list (got {type(hooks).__name__})",
                    )
                )

    elif doc.spec_type == "loop":
        if "max_turns" in ai_cfg and ai_cfg["max_turns"] is not None:
            mt = ai_cfg["max_turns"]
            if isinstance(mt, bool) or not isinstance(mt, int) or mt <= 0:
                report.findings.append(
                    Finding(
                        sev,
                        "36",
                        doc.path,
                        f"loop ai_config.max_turns must be a positive integer (got {mt!r})",
                    )
                )

        if "termination_criteria" in ai_cfg and ai_cfg["termination_criteria"] is not None:
            tc = ai_cfg["termination_criteria"]
            if not isinstance(tc, list) or len(tc) == 0:
                report.findings.append(
                    Finding(
                        sev,
                        "36",
                        doc.path,
                        "loop ai_config.termination_criteria must be a non-empty list",
                    )
                )

        if "feedback_flywheel" in ai_cfg and ai_cfg["feedback_flywheel"] is not None:
            ff = ai_cfg["feedback_flywheel"]
            if not isinstance(ff, dict):
                report.findings.append(
                    Finding(
                        sev,
                        "36",
                        doc.path,
                        f"loop ai_config.feedback_flywheel must be a mapping (got {type(ff).__name__})",
                    )
                )
            elif "pii_scrubbed" in ff and ff["pii_scrubbed"] is not None:
                if not isinstance(ff["pii_scrubbed"], bool):
                    report.findings.append(
                        Finding(
                            sev,
                            "36",
                            doc.path,
                            f"loop ai_config.feedback_flywheel.pii_scrubbed must be a boolean (got {type(ff['pii_scrubbed']).__name__})",
                        )
                    )


def check_runtime_assumptions_v921(
    doc: SpecDoc, by_id: dict[str, SpecDoc], report: Report, sev: str
) -> None:
    """Rule 37 (v9.2.2): container_architecture.runtime_assumptions[] shape and component refs."""
    if doc.level != "container":
        return
    raw = dig(doc.data, "container_architecture", "runtime_assumptions")
    if raw is None:
        return
    if not isinstance(raw, list):
        report.findings.append(
            Finding(
                sev,
                "37",
                doc.path,
                "container_architecture.runtime_assumptions must be a list",
            )
        )
        return
    for idx, item in enumerate(raw):
        label = f"container_architecture.runtime_assumptions[{idx}]"
        if isinstance(item, str):
            if not item.strip():
                report.findings.append(
                    Finding(sev, "37", doc.path, f"{label} string cannot be empty")
                )
            continue
        if not isinstance(item, dict):
            report.findings.append(
                Finding(
                    sev,
                    "37",
                    doc.path,
                    f"{label} must be a non-empty string or mapping",
                )
            )
            continue
        assumption = item.get("assumption")
        if not isinstance(assumption, str) or not assumption.strip():
            report.findings.append(
                Finding(
                    sev,
                    "37",
                    doc.path,
                    f"{label} mapping requires a non-empty 'assumption' string",
                )
            )
        if "name" in item and item["name"] is not None:
            if not isinstance(item["name"], str) or not item["name"].strip():
                report.findings.append(
                    Finding(sev, "37", doc.path, f"{label}.name must be a non-empty string")
                )
        if "fail_mode" in item and item["fail_mode"] is not None and item["fail_mode"] != "":
            fm = item["fail_mode"]
            if not isinstance(fm, str) or fm.strip() not in RUNTIME_ASSUMPTION_FAIL_MODES:
                report.findings.append(
                    Finding(
                        sev,
                        "37",
                        doc.path,
                        f"{label}.fail_mode invalid value {fm!r} (expected one of: {', '.join(sorted(RUNTIME_ASSUMPTION_FAIL_MODES))})",
                    )
                )
        if "affects_components" in item and item["affects_components"] is not None:
            comps = item["affects_components"]
            if not isinstance(comps, list):
                report.findings.append(
                    Finding(
                        sev,
                        "37",
                        doc.path,
                        f"{label}.affects_components must be a list",
                    )
                )
            else:
                for cidx, cid in enumerate(comps):
                    if not isinstance(cid, str) or not cid.strip():
                        report.findings.append(
                            Finding(
                                sev,
                                "37",
                                doc.path,
                                f"{label}.affects_components[{cidx}] must be a non-empty string",
                            )
                        )
                        continue
                    target = by_id.get(cid.strip())
                    if target is None or target.level != "component":
                        report.findings.append(
                            Finding(
                                sev,
                                "37",
                                doc.path,
                                f"{label}.affects_components[{cidx}] references unknown component '{cid.strip()}'",
                            )
                        )


def _parse_md_front_matter(path: Path) -> tuple[dict[str, Any] | None, str, str]:
    """Parse YAML front matter from a Markdown file, returning (front_matter, body, error)."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return None, "", f"cannot read markdown file: {exc}"
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None, text, "decision file is missing YAML front matter"
    end = -1
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end = idx
            break
    if end < 0:
        return None, text, "decision YAML front matter is not closed"
    raw = "\n".join(lines[1:end]).strip()
    if not raw:
        return None, "\n".join(lines[end + 1 :]), "decision YAML front matter is empty"
    try:
        loaded = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        return None, "\n".join(lines[end + 1 :]), f"decision YAML front matter parse error: {exc}"
    if not isinstance(loaded, dict):
        return None, "\n".join(lines[end + 1 :]), "decision YAML front matter must be a mapping"
    return loaded, "\n".join(lines[end + 1 :]), ""


def _norm_realization_path(raw: str) -> str:
    text = raw.strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text.rstrip("/")


def check_shared_paths_v922(doc: SpecDoc, report: Report, sev: str) -> None:
    """Rule 39 (v9.2.2): implementation.realization.shared_paths must be a list of non-empty strings on components and not duplicate paths."""
    raw = dig(doc.data, "implementation", "realization", "shared_paths")
    if raw is None:
        return
    if doc.level != "component":
        report.findings.append(
            Finding(
                sev,
                "39",
                doc.path,
                f"implementation.realization.shared_paths is only valid on components (found on {doc.level})",
            )
        )
        return
    if not isinstance(raw, list):
        report.findings.append(
            Finding(
                sev,
                "39",
                doc.path,
                "implementation.realization.shared_paths must be a list of non-empty path strings",
            )
        )
        return
    shared_norm: set[str] = set()
    for idx, item in enumerate(raw):
        if not isinstance(item, str) or not item.strip():
            report.findings.append(
                Finding(
                    sev,
                    "39",
                    doc.path,
                    f"implementation.realization.shared_paths[{idx}] must be a non-empty string",
                )
            )
        else:
            norm = _norm_realization_path(item)
            if norm:
                shared_norm.add(norm)
    raw_paths = dig(doc.data, "implementation", "realization", "paths")
    if isinstance(raw_paths, list) and shared_norm:
        for p in raw_paths:
            if isinstance(p, str) and p.strip():
                norm_p = _norm_realization_path(p)
                if norm_p and norm_p in shared_norm:
                    report.findings.append(
                        Finding(
                            sev,
                            "39",
                            doc.path,
                            f"path '{p.strip()}' appears in both implementation.realization.paths and shared_paths",
                        )
                    )


def _is_valid_iso_date(value: str) -> bool:
    if not ISO_DATE_RE.match(value):
        return False
    try:
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


def _historical_spec_ids(spec_root: Path, by_id: dict[str, SpecDoc]) -> set[str]:
    """Collect live, replaced/retired, and change-ledger historical spec IDs."""
    known = set(by_id.keys())
    for doc in by_id.values():
        meta = doc.data.get("meta")
        if not isinstance(meta, dict):
            continue
        for key in ("replaces", "replaced_by"):
            raw = meta.get(key)
            if isinstance(raw, str) and raw.strip():
                known.add(raw.strip())
            elif isinstance(raw, list):
                for item in raw:
                    if isinstance(item, str) and item.strip():
                        known.add(item.strip())

    changes_dir = spec_root / "changes"
    if not changes_dir.is_dir():
        return known
    folders: list[Path] = []
    for entry in sorted(changes_dir.iterdir()):
        if not entry.is_dir():
            continue
        if entry.name == "_archive":
            folders.extend(p for p in sorted(entry.iterdir()) if p.is_dir())
        else:
            folders.append(entry)

    def _collect_id_list(raw: Any) -> None:
        if isinstance(raw, list):
            for item in raw:
                if isinstance(item, str) and item.strip():
                    known.add(item.strip())
                elif isinstance(item, dict):
                    for field_name in ("id", "from", "to", "successor"):
                        val = item.get(field_name)
                        if isinstance(val, str) and val.strip():
                            known.add(val.strip())

    for folder in folders:
        prop_path = folder / "proposal.yaml"
        if prop_path.is_file():
            try:
                prop = yaml.safe_load(prop_path.read_text(encoding="utf-8"))
            except (OSError, yaml.YAMLError):
                prop = None
            if isinstance(prop, dict):
                _collect_id_list(prop.get("promise_ids"))
                _collect_id_list(prop.get("affected_spec_ids"))
        delta_path = folder / "delta.yaml"
        if delta_path.is_file():
            try:
                delta = yaml.safe_load(delta_path.read_text(encoding="utf-8"))
            except (OSError, yaml.YAMLError):
                delta = None
            if isinstance(delta, dict):
                for sec in ("ADDED", "MODIFIED", "REMOVED", "RENAMED", "REPLACED", "RETIRED"):
                    _collect_id_list(delta.get(sec))
        for yml in sorted(folder.glob("*.yaml")):
            if yml.name in {"proposal.yaml", "delta.yaml", "success.yaml"}:
                continue
            try:
                doc = yaml.safe_load(yml.read_text(encoding="utf-8"))
            except (OSError, yaml.YAMLError):
                doc = None
            if isinstance(doc, dict) and isinstance(doc.get("meta"), dict):
                sid = doc["meta"].get("id")
                if isinstance(sid, str) and sid.strip():
                    known.add(sid.strip())
    return known


def validate_decisions(
    spec_root: Path, by_id: dict[str, SpecDoc], report: Report, sev: str
) -> None:
    """Rule 38 (v9.2.2): specs/decisions/decision.<id>.md front matter and bidirectional supersession."""
    decisions_dir = spec_root / "decisions"
    if not decisions_dir.is_dir():
        return
    decision_files = sorted(
        p for p in decisions_dir.glob("*.md") if p.name.lower() != "readme.md"
    )
    historical_ids = _historical_spec_ids(spec_root, by_id)
    records: dict[str, dict[str, Any]] = {}
    for path in decision_files:
        fm, _body, err = _parse_md_front_matter(path)
        if err or fm is None:
            report.findings.append(Finding(sev, "38", path, err or "invalid decision front matter"))
            continue
        raw_id = fm.get("id")
        did = raw_id.strip() if isinstance(raw_id, str) else ""
        if not did or not did.startswith("decision."):
            report.findings.append(
                Finding(
                    sev,
                    "38",
                    path,
                    "decision front matter requires an 'id' starting with 'decision.'",
                )
            )
            did = ""
        elif did != path.stem:
            report.findings.append(
                Finding(
                    sev,
                    "38",
                    path,
                    f"decision id '{did}' must match filename stem '{path.stem}'",
                )
            )
        elif did in records:
            report.findings.append(
                Finding(sev, "38", path, f"duplicate decision id '{did}'")
            )
            did = ""

        raw_status = fm.get("status")
        status = raw_status.strip().lower() if isinstance(raw_status, str) else ""
        if status not in DECISION_STATUSES:
            report.findings.append(
                Finding(
                    sev,
                    "38",
                    path,
                    f"invalid decision status {raw_status!r} (expected one of: {', '.join(sorted(DECISION_STATUSES))})",
                )
            )

        summary = fm.get("summary")
        if not isinstance(summary, str) or not summary.strip():
            report.findings.append(
                Finding(sev, "38", path, "decision requires a non-empty 'summary' string")
            )

        valid_date_str = ""
        if "date" in fm and fm["date"] is not None and fm["date"] != "":
            raw_date = fm["date"]
            date_str = raw_date.isoformat()[:10] if hasattr(raw_date, "isoformat") else str(raw_date).strip()
            if not _is_valid_iso_date(date_str):
                report.findings.append(
                    Finding(sev, "38", path, f"decision date must be a valid calendar date YYYY-MM-DD (got {raw_date!r})")
                )
            else:
                valid_date_str = date_str

        if "affected_spec_ids" in fm and fm["affected_spec_ids"] is not None:
            affected = fm["affected_spec_ids"]
            if not isinstance(affected, list):
                report.findings.append(
                    Finding(sev, "38", path, "decision.affected_spec_ids must be a list")
                )
            else:
                for idx, sid in enumerate(affected):
                    if not isinstance(sid, str) or not sid.strip():
                        report.findings.append(
                            Finding(
                                sev,
                                "38",
                                path,
                                f"decision.affected_spec_ids[{idx}] must be a non-empty string",
                            )
                        )
                    elif sid.strip() not in historical_ids:
                        report.findings.append(
                            Finding(
                                sev,
                                "38",
                                path,
                                f"decision.affected_spec_ids references unknown spec '{sid.strip()}'",
                            )
                        )

        supersedes_list: list[str] = []
        if "supersedes" in fm and fm["supersedes"] is not None:
            raw_sup = fm["supersedes"]
            if not isinstance(raw_sup, list):
                report.findings.append(
                    Finding(sev, "38", path, "decision.supersedes must be a list")
                )
            else:
                for idx, ref in enumerate(raw_sup):
                    if not isinstance(ref, str) or not ref.strip():
                        report.findings.append(
                            Finding(
                                sev,
                                "38",
                                path,
                                f"decision.supersedes[{idx}] must be a non-empty string",
                            )
                        )
                    else:
                        supersedes_list.append(ref.strip())

        superseded_by_list: list[str] = []
        if "superseded_by" in fm and fm["superseded_by"] is not None and fm["superseded_by"] != "":
            raw_sb = fm["superseded_by"]
            if isinstance(raw_sb, str):
                if raw_sb.strip():
                    superseded_by_list.append(raw_sb.strip())
            elif isinstance(raw_sb, list):
                for idx, ref in enumerate(raw_sb):
                    if not isinstance(ref, str) or not ref.strip():
                        report.findings.append(
                            Finding(
                                sev,
                                "38",
                                path,
                                f"decision.superseded_by[{idx}] must be a non-empty string",
                            )
                        )
                    else:
                        superseded_by_list.append(ref.strip())
            else:
                report.findings.append(
                    Finding(
                        sev,
                        "38",
                        path,
                        "decision.superseded_by must be a string or list of strings",
                    )
                )

        if did:
            records[did] = {
                "path": path,
                "status": status,
                "date": valid_date_str,
                "supersedes": supersedes_list,
                "superseded_by": superseded_by_list,
            }

    for did, rec in records.items():
        path = rec["path"]
        if rec["status"] == "superseded" and not rec["superseded_by"]:
            report.findings.append(
                Finding(
                    sev,
                    "38",
                    path,
                    f"decision '{did}' has status 'superseded' without superseded_by",
                )
            )
        if rec["status"] in {"proposed", "deferred"} and rec["supersedes"]:
            report.findings.append(
                Finding(
                    sev,
                    "38",
                    path,
                    f"decision '{did}' with status '{rec['status']}' cannot supersede another decision",
                )
            )
        for target_id in rec["supersedes"]:
            if target_id == did:
                report.findings.append(
                    Finding(sev, "38", path, f"decision '{did}' cannot supersede itself")
                )
            elif target_id not in records:
                report.findings.append(
                    Finding(
                        sev,
                        "38",
                        path,
                        f"decision '{did}' supersedes unknown decision '{target_id}'",
                    )
                )
            else:
                target = records[target_id]
                if did not in target["superseded_by"]:
                    report.findings.append(
                        Finding(
                            sev,
                            "38",
                            target["path"],
                            f"decision '{target_id}' is superseded by '{did}' but lacks reciprocal superseded_by",
                        )
                    )
                if target["status"] != "superseded":
                    report.findings.append(
                        Finding(
                            sev,
                            "38",
                            target["path"],
                            f"decision '{target_id}' is superseded by '{did}' so status must be 'superseded' (got '{target['status']}')",
                        )
                    )
                if rec["date"] and target["date"] and rec["date"] < target["date"]:
                    report.findings.append(
                        Finding(
                            sev,
                            "38",
                            path,
                            f"decision '{did}' (date {rec['date']}) supersedes newer decision '{target_id}' (date {target['date']})",
                        )
                    )
        for newer_id in rec["superseded_by"]:
            if newer_id == did:
                report.findings.append(
                    Finding(sev, "38", path, f"decision '{did}' cannot be superseded_by itself")
                )
            elif newer_id not in records:
                report.findings.append(
                    Finding(
                        sev,
                        "38",
                        path,
                        f"decision '{did}' superseded_by references unknown decision '{newer_id}'",
                    )
                )
            else:
                newer = records[newer_id]
                if did not in newer["supersedes"]:
                    report.findings.append(
                        Finding(
                            sev,
                            "38",
                            newer["path"],
                            f"decision '{newer_id}' is listed in '{did}' superseded_by but lacks reciprocal supersedes",
                        )
                    )
                if newer["status"] in {"proposed", "deferred"}:
                    report.findings.append(
                        Finding(
                            sev,
                            "38",
                            newer["path"],
                            f"decision '{newer_id}' with status '{newer['status']}' cannot supersede '{did}'",
                        )
                    )

    # Enforce an acyclic supersession graph (multi-node cycle detection).
    adj: dict[str, list[str]] = {did: [] for did in records}
    for did, rec in records.items():
        for target_id in rec["supersedes"]:
            if target_id in records and target_id != did and target_id not in adj[did]:
                adj[did].append(target_id)
        for newer_id in rec["superseded_by"]:
            if newer_id in records and newer_id != did and did not in adj[newer_id]:
                adj[newer_id].append(did)

    state: dict[str, int] = {}
    stack: list[str] = []
    seen_cycles: set[tuple[str, ...]] = set()

    def _visit(node: str) -> None:
        state[node] = 1
        stack.append(node)
        for nxt in sorted(adj.get(node, [])):
            nxt_state = state.get(nxt, 0)
            if nxt_state == 0:
                _visit(nxt)
            elif nxt_state == 1 and nxt in stack:
                idx = stack.index(nxt)
                raw_cycle = stack[idx:]
                if len(raw_cycle) >= 2:
                    min_i = min(range(len(raw_cycle)), key=lambda i: raw_cycle[i])
                    norm = tuple(raw_cycle[min_i:] + raw_cycle[:min_i])
                    if norm not in seen_cycles:
                        seen_cycles.add(norm)
                        cycle_display = " -> ".join(list(norm) + [norm[0]])
                        report.findings.append(
                            Finding(
                                sev,
                                "38",
                                records[norm[0]]["path"],
                                f"decision supersession cycle detected: {cycle_display}",
                            )
                        )
        stack.pop()
        state[node] = 2

    for did in sorted(records):
        if state.get(did, 0) == 0:
            _visit(did)


def validate(spec_root: Path, *, strict: bool = False) -> Report:
    report = Report()
    schema_version = load_schema_version(spec_root)
    v92_sev = "error" if (strict or schema_version >= (9, 2, 0)) else "warning"
    v921_sev = "error" if (strict or schema_version >= (9, 2, 1)) else "warning"
    v922_sev = "error" if (strict or schema_version >= (9, 2, 2)) else "warning"

    docs, load_findings = load_specs(spec_root)
    report.findings.extend(load_findings)
    report.file_count = len(docs)
    check_duplicate_ids_and_roots(docs, spec_root, report)
    by_id = index_by_id(docs)

    for doc in docs:
        check_meta_and_layout(doc, spec_root, report)
        check_capability_flows(doc, report)
        check_references(doc, by_id, report)
        check_rollout_and_tests(doc, report)
        check_refs_and_names(doc, report)
        check_container_architecture(doc, report, v92_sev)
        check_external_systems(doc, by_id, report, v92_sev)
        check_resources_v92(doc, report, v92_sev)
        check_diagram_roles(doc, report, v92_sev)
        check_observability_v921(doc, report, v921_sev)
        check_ai_native_v921(doc, by_id, report, v921_sev)
        check_runtime_assumptions_v921(doc, by_id, report, v922_sev)
        check_shared_paths_v922(doc, report, v922_sev)

    check_foundations_v92(docs, by_id, report, v92_sev)
    check_entities_v92(docs, report, v92_sev)
    check_analytics_and_privacy_v921(docs, by_id, report, v921_sev)
    check_bidirectional(docs, by_id, report)
    check_classification(docs, by_id, report)
    check_analytics(docs, by_id, report)
    validate_open_changes(spec_root, by_id, report)
    validate_decisions(spec_root, by_id, report, v922_sev)
    return report


def resolve_spec_root(spec_root: Path | None, config_dir: Path) -> Path:
    if spec_root is not None:
        return spec_root.resolve()
    cfg = load_config(config_dir.resolve())
    return (Path(cfg["_config_dir"]) / cfg.get("specRoot", "specs")).resolve()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate SpecPlane specs")
    parser.add_argument(
        "--spec-root",
        type=Path,
        help="Path to specs/ (default: specplane.config.json specRoot, else ./specs)",
    )
    parser.add_argument(
        "--config-dir",
        type=Path,
        default=Path.cwd(),
        help="Directory to search for specplane.config.json",
    )
    parser.add_argument(
        "--strict",
        "--strict-warnings",
        dest="strict_warnings",
        action="store_true",
        help="Treat warnings as errors",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    spec_root = resolve_spec_root(args.spec_root, args.config_dir)

    report = validate(spec_root, strict=bool(args.strict_warnings))
    for finding in report.findings:
        print(finding.format())

    error_count = len(report.errors)
    warn_count = len(report.warnings)
    print(
        f"Checked {report.file_count} spec(s): {error_count} error(s), {warn_count} warning(s)."
    )
    if error_count:
        return 1
    if args.strict_warnings and warn_count:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
