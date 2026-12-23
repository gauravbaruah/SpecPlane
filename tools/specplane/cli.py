#!/usr/bin/env python3
"""SpecPlane kernel CLI: validate, retrieve, blast, impact, check_sync, reconcile, list_gaps, history, run, promote, accept, init, context.

Simple commands. Agents call them. No LLM in the loop.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if __package__:
    from .impact import format_impact, impact
    from .kernel import (
        EMPTY_SPECS_HINT,
        PROVENANCE_VERBS,
        SENSOR_TIMEOUT_S,
        accept_ids,
        append_provenance_event,
        blast,
        build_acceptance_criteria,
        build_change_projection,
        build_context,
        build_timeline,
        change_ledger,
        check_sync,
        default_changed_ids,
        format_accept,
        format_acceptance_criteria,
        format_blast,
        format_check_sync,
        format_checklist,
        format_context,
        format_history,
        format_list_gaps,
        format_not_found_id,
        format_pr_summary,
        format_promote,
        format_reconcile,
        format_retrieve,
        format_run,
        format_timeline,
        git_changed_files,
        list_gaps,
        load_kernel,
        paths_for_config_dir,
        promote_change,
        receipt_validate,
        reconcile,
        record_external_evidence,
        retrieve,
        run_sensors,
        sign_off_criterion,
        structural_validate,
    )
    from .initkit import default_kit_root, init_kit, uninstall_kit
    from .telemetry import VERSION, record_command
    from .validate import resolve_spec_root
else:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    from impact import format_impact, impact  # type: ignore[no-redef]  # noqa: E402
    from kernel import (  # type: ignore[no-redef]  # noqa: E402
        EMPTY_SPECS_HINT,
        PROVENANCE_VERBS,
        SENSOR_TIMEOUT_S,
        accept_ids,
        append_provenance_event,
        blast,
        build_acceptance_criteria,
        build_change_projection,
        build_context,
        build_timeline,
        change_ledger,
        check_sync,
        default_changed_ids,
        format_accept,
        format_acceptance_criteria,
        format_blast,
        format_check_sync,
        format_checklist,
        format_context,
        format_history,
        format_list_gaps,
        format_not_found_id,
        format_pr_summary,
        format_promote,
        format_reconcile,
        format_retrieve,
        format_run,
        format_timeline,
        git_changed_files,
        list_gaps,
        load_kernel,
        paths_for_config_dir,
        promote_change,
        receipt_validate,
        reconcile,
        record_external_evidence,
        retrieve,
        run_sensors,
        sign_off_criterion,
        structural_validate,
    )
    from initkit import default_kit_root, init_kit, uninstall_kit  # type: ignore[no-redef]  # noqa: E402
    from telemetry import VERSION, record_command  # type: ignore[no-redef]  # noqa: E402
    from validate import resolve_spec_root  # type: ignore[no-redef]  # noqa: E402


def add_root_args(parser: argparse.ArgumentParser) -> None:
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


def cmd_validate(args: argparse.Namespace) -> int:
    spec_root = resolve_spec_root(args.spec_root, args.config_dir)
    if not spec_root.is_dir():
        sys.stderr.write(f"spec root does not exist: {spec_root} (pass --spec-root)\n")
        return 1
    report = structural_validate(spec_root, strict=bool(args.strict_warnings))
    for finding in report.findings:
        sys.stderr.write(finding.format() + "\n")
    error_count = len(report.errors)
    warn_count = len(report.warnings)
    _set_prov_meta(summary={"errors": error_count, "warnings": warn_count, "specs": report.file_count})
    print(
        f"Checked {report.file_count} spec(s): {error_count} error(s), {warn_count} warning(s)."
    )
    if report.file_count == 0 and error_count == 0 and warn_count == 0:
        print(EMPTY_SPECS_HINT)
    receipt = receipt_validate(error_count)
    if receipt:
        print(receipt)
    if error_count:
        return 1
    if args.strict_warnings and warn_count:
        return 1
    return 0


def cmd_retrieve(args: argparse.Namespace) -> int:
    spec_root = resolve_spec_root(args.spec_root, args.config_dir)
    if not spec_root.is_dir():
        sys.stderr.write(f"spec root does not exist: {spec_root} (pass --spec-root)\n")
        return 1
    kernel = load_kernel(spec_root)
    payload = retrieve(kernel, args.spec_id)
    if payload is None:
        sys.stderr.write(format_not_found_id(kernel, args.spec_id) + "\n")
        return 1
    if payload["bit"] == "inferred":
        sys.stderr.write(f"inferred (not live): {args.spec_id}\n")
    print(format_retrieve(payload, history_mode=args.history), end="")
    return 0


def cmd_context(args: argparse.Namespace) -> int:
    spec_root = resolve_spec_root(args.spec_root, args.config_dir)
    if not spec_root.is_dir():
        sys.stderr.write(f"spec root does not exist: {spec_root} (pass --spec-root)\n")
        return 1
    kernel = load_kernel(spec_root)
    payload = build_context(
        kernel, args.target, args.change or None, config_dir=args.config_dir
    )
    print(format_context(kernel, payload, history_mode=args.history), end="")
    if payload.get("unknown"):
        sys.stderr.write(format_not_found_id(kernel, args.target) + "\n")
        return 1
    return 0


def cmd_blast(args: argparse.Namespace) -> int:
    spec_root = resolve_spec_root(args.spec_root, args.config_dir)
    if not spec_root.is_dir():
        sys.stderr.write(f"spec root does not exist: {spec_root} (pass --spec-root)\n")
        return 1
    kernel = load_kernel(spec_root)
    payload = blast(kernel, args.spec_id, config_dir=args.config_dir)
    if payload is None:
        sys.stderr.write(format_not_found_id(kernel, args.spec_id) + "\n")
        return 1
    print(format_blast(payload), end="")
    prompts = payload.get("review_prompts") or []
    best_rt = ""
    for p in prompts:
        rt = str(p.get("risk_tier") or "")
        if rt == "governed":
            best_rt = "governed"
            break
        if rt == "review" and best_rt != "governed":
            best_rt = "review"
        if rt == "observe" and not best_rt:
            best_rt = "observe"
    _set_prov_meta(
        risk_tier=best_rt or None,
        summary={
            "empty": bool(payload.get("empty")),
            "overlap_count": len(payload.get("blast_overlaps") or []),
            "open_changes": len(payload.get("open_changes") or []),
        },
    )
    return 0


def cmd_impact(args: argparse.Namespace) -> int:
    spec_root = resolve_spec_root(args.spec_root, args.config_dir)
    if not spec_root.is_dir():
        sys.stderr.write(f"spec root does not exist: {spec_root} (pass --spec-root)\n")
        return 1
    kernel = load_kernel(spec_root)
    payload = impact(kernel, args.spec_id)
    if payload is None:
        sys.stderr.write(
            format_not_found_id(kernel, args.spec_id, include_open_changes=True) + "\n"
        )
        return 1
    print(format_impact(payload), end="")
    return 0


def cmd_check_sync(args: argparse.Namespace) -> int:
    spec_root = resolve_spec_root(args.spec_root, args.config_dir)
    if not spec_root.is_dir():
        sys.stderr.write(f"spec root does not exist: {spec_root} (pass --spec-root)\n")
        return 1
    kernel = load_kernel(spec_root)
    changed_ids = [part.strip() for part in (args.changed_ids or "").split(",") if part.strip()]
    unmapped: list[str] = []
    files: list[str] | None = None
    if not changed_ids:
        repo = (args.repo or Path.cwd()).resolve()
        files = paths_for_config_dir(repo, args.config_dir.resolve(), git_changed_files(repo))
        changed_ids, unmapped = default_changed_ids(kernel, files, repo)
    payload = check_sync(
        kernel,
        changed_ids,
        change_slug=args.change or None,
        changed_files=files,
        repo=args.repo.resolve() if args.repo else None,
    )
    if unmapped:
        payload["unmapped_changed"] = unmapped
    _set_prov_meta(
        summary={
            "coverage": str(payload.get("coverage") or ""),
            "decision_required": bool(payload.get("decision_required")),
            "unmapped_count": len(unmapped),
        }
    )
    print(format_check_sync(payload), end="")
    if payload.get("unknown_change"):
        sys.stderr.write(f"unknown change: {payload['unknown_change']}\n")
    if payload["ok"]:
        return 0
    return 1


def cmd_reconcile(args: argparse.Namespace) -> int:
    spec_root = resolve_spec_root(args.spec_root, args.config_dir)
    if not spec_root.is_dir():
        sys.stderr.write(f"spec root does not exist: {spec_root} (pass --spec-root)\n")
        return 1
    kernel = load_kernel(spec_root)
    repo = (args.repo or Path.cwd()).resolve()
    files = paths_for_config_dir(repo, args.config_dir.resolve(), git_changed_files(repo))
    payload = reconcile(kernel, files, repo=repo)
    print(format_reconcile(payload), end="")
    if payload.get("missing"):
        return 1
    if getattr(args, "strict", False) and (
        not payload.get("ok") or bool(payload.get("mapping_warning"))
    ):
        return 1
    return 0


def cmd_list_gaps(args: argparse.Namespace) -> int:
    spec_root = resolve_spec_root(args.spec_root, args.config_dir)
    if not spec_root.is_dir():
        sys.stderr.write(f"spec root does not exist: {spec_root} (pass --spec-root)\n")
        return 1
    kernel = load_kernel(spec_root)
    repo = args.repo.resolve() if getattr(args, "repo", None) else None
    print(format_list_gaps(list_gaps(kernel, repo=repo)), end="")
    return 0


def _split_csv(raw: str) -> set[str]:
    return {item.strip().lower() for item in (raw or "").split(",") if item.strip()}


def _run_timeline_payload(kernel: object, args: argparse.Namespace) -> dict:
    return build_timeline(
        kernel,  # type: ignore[arg-type]
        spec_id=getattr(args, "spec_id", "") or "",
        kinds=_split_csv(getattr(args, "kind", "") or ""),
        lifecycles=_split_csv(getattr(args, "lifecycle", "") or ""),
        since=getattr(args, "since", "") or "",
        until=getattr(args, "until", "") or "",
        decisions_only=bool(getattr(args, "decisions_only", False)),
        breaking_only=bool(getattr(args, "breaking_only", False)),
        decision_id=getattr(args, "decision", "") or "",
    )


def cmd_history(args: argparse.Namespace) -> int:
    spec_root = resolve_spec_root(args.spec_root, args.config_dir)
    if not spec_root.is_dir():
        sys.stderr.write(f"spec root does not exist: {spec_root} (pass --spec-root)\n")
        return 1
    kernel = load_kernel(spec_root)
    if getattr(args, "timeline", False):
        payload = _run_timeline_payload(kernel, args)
        fmt = getattr(args, "format", "") or "md"
        print(format_timeline(payload, fmt=fmt), end="")
        return 0
    payload = change_ledger(kernel, args.spec_id or None)
    if getattr(args, "format", "") == "json":
        print(json.dumps(payload, indent=2) + "\n", end="")
    else:
        print(format_history(payload), end="")
    return 0


def cmd_timeline(args: argparse.Namespace) -> int:
    spec_root = resolve_spec_root(args.spec_root, args.config_dir)
    if not spec_root.is_dir():
        sys.stderr.write(f"spec root does not exist: {spec_root} (pass --spec-root)\n")
        return 1
    kernel = load_kernel(spec_root)
    payload = _run_timeline_payload(kernel, args)
    fmt = getattr(args, "format", "") or "md"
    print(format_timeline(payload, fmt=fmt), end="")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    spec_root = resolve_spec_root(args.spec_root, args.config_dir)
    if not spec_root.is_dir():
        sys.stderr.write(f"spec root does not exist: {spec_root} (pass --spec-root)\n")
        return 1
    kernel = load_kernel(spec_root)
    repo = (args.repo or Path.cwd()).resolve()
    timeout = args.timeout if getattr(args, "timeout", None) is not None else SENSOR_TIMEOUT_S
    payload = run_sensors(
        kernel,
        args.change,
        repo=repo,
        timeout=timeout,
        record=bool(getattr(args, "record", False)),
    )
    print(format_run(payload), end="")
    rows = payload.get("sensors") or payload.get("rows") or payload.get("results") or []
    passed = sum(
        1
        for r in rows
        if str(r.get("result") or r.get("status") or "").lower() in {"pass", "passed", "verified"}
    )
    failed = sum(
        1
        for r in rows
        if str(r.get("result") or r.get("status") or "").lower()
        in {"fail", "failed", "error", "timeout", "infra_error"}
    )
    not_run = sum(
        1
        for r in rows
        if str(r.get("result") or r.get("status") or "").lower() in {"not_run", "unverified"}
    )
    _set_prov_meta(summary={"passed": passed, "failed": failed, "not_run": not_run})
    if payload.get("unknown_change"):
        sys.stderr.write(f"unknown change: {payload['unknown_change']}\n")
    if payload["ok"]:
        return 0
    return 1


def cmd_checklist(args: argparse.Namespace) -> int:
    spec_root = resolve_spec_root(args.spec_root, args.config_dir)
    if not spec_root.is_dir():
        sys.stderr.write(f"spec root does not exist: {spec_root} (pass --spec-root)\n")
        return 1
    kernel = load_kernel(spec_root)
    repo = (args.repo or spec_root.parent).resolve()
    sign_off_id = str(getattr(args, "sign_off", "") or "").strip()
    if sign_off_id:
        reviewer = str(getattr(args, "reviewer", "") or "").strip()
        if not reviewer:
            sys.stderr.write("--reviewer is required when using --sign-off\n")
            return 1
        try:
            payload = sign_off_criterion(
                kernel,
                args.change,
                repo=repo,
                criterion_id=sign_off_id,
                reviewer=reviewer,
                outcome=str(getattr(args, "outcome", "passed") or "passed"),
                notes=str(getattr(args, "notes", "") or ""),
            )
        except ValueError as exc:
            sys.stderr.write(f"{exc}\n")
            return 1
        if not payload.get("ok"):
            sys.stderr.write(f"{payload.get('error') or 'sign-off failed'}\n")
            return 1
        if getattr(args, "json", False):
            print(json.dumps(payload, indent=2))
        else:
            print(
                f"Signed off {sign_off_id} ({payload['signoff']['outcome']}) by {reviewer}\n"
                f"acceptance: {payload['acceptance']}\n"
                f"source: {payload['source']}\n"
                f"evidence_manifest: {payload['evidence_manifest_path']}"
            )
        return 0
    payload = build_acceptance_criteria(kernel, args.change, repo=repo)
    if not payload.get("ok"):
        sys.stderr.write(f"unknown change: {payload.get('unknown_change') or args.change}\n")
        return 1
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2))
    else:
        print(format_checklist(payload), end="")
    return 0


def cmd_criteria(args: argparse.Namespace) -> int:
    spec_root = resolve_spec_root(args.spec_root, args.config_dir)
    if not spec_root.is_dir():
        sys.stderr.write(f"spec root does not exist: {spec_root} (pass --spec-root)\n")
        return 1
    kernel = load_kernel(spec_root)
    repo = (args.repo or spec_root.parent).resolve()
    payload = build_acceptance_criteria(kernel, args.change, repo=repo)
    if not payload.get("ok"):
        sys.stderr.write(f"unknown change: {payload.get('unknown_change') or args.change}\n")
        return 1
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2))
    else:
        print(format_acceptance_criteria(payload), end="")
    return 0


def cmd_record_evidence(args: argparse.Namespace) -> int:
    spec_root = resolve_spec_root(args.spec_root, args.config_dir)
    if not spec_root.is_dir():
        sys.stderr.write(f"spec root does not exist: {spec_root} (pass --spec-root)\n")
        return 1
    kernel = load_kernel(spec_root)
    repo = (args.repo or spec_root.parent).resolve()
    try:
        payload = record_external_evidence(
            kernel,
            args.change,
            repo=repo,
            criterion_id=args.criterion_id,
            outcome=args.outcome,
            test_type=args.test_type,
            runner=args.runner,
            commit_sha=str(getattr(args, "commit_sha", "") or ""),
            artifact_refs=list(getattr(args, "artifact_ref", None) or []),
            notes=str(getattr(args, "notes", "") or ""),
            sensor_id=str(getattr(args, "sensor_id", "") or ""),
        )
    except ValueError as exc:
        sys.stderr.write(f"{exc}\n")
        return 1
    if not payload.get("ok"):
        sys.stderr.write(f"{payload.get('error') or 'record-evidence failed'}\n")
        return 1
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2))
    else:
        entry = payload["entry"]
        print(
            f"record-evidence\n"
            f"change: {payload['change']}\n"
            f"criterion_id: {entry['criterion_id']}\n"
            f"outcome: {entry['outcome']}\n"
            f"test_type: {entry['test_type']}\n"
            f"runner: {entry['runner']}\n"
            f"source: {payload['source']}\n"
            f"run_id: {payload['run_id']}\n"
            f"evidence_manifest: {payload['evidence_manifest_path']}"
        )
    return 0


def cmd_promote(args: argparse.Namespace) -> int:
    spec_root = resolve_spec_root(args.spec_root, args.config_dir)
    if not spec_root.is_dir():
        sys.stderr.write(f"spec root does not exist: {spec_root} (pass --spec-root)\n")
        return 1
    if getattr(args, "ids", ""):
        sys.stderr.write("promote --ids is now accept --ids\n")
        return 1
    slug = str(getattr(args, "slug", "") or "").strip()
    if not slug:
        sys.stderr.write("promote requires a change slug\n")
        return 1
    kernel = load_kernel(spec_root)
    payload = promote_change(
        kernel,
        slug,
        dry_run=bool(getattr(args, "dry_run", False)),
        repo=getattr(args, "repo", None),
        record=bool(getattr(args, "record", False)),
        pr=str(getattr(args, "pr", "") or "").strip(),
    )
    if not payload["ok"]:
        for problem in payload["problems"]:
            sys.stderr.write(problem + "\n")
        for conflict in payload.get("conflicts") or []:
            sys.stderr.write(f"conflict: {conflict.get('reason')}\n")
        print(format_promote(payload), end="")
        return 1
    print(format_promote(payload), end="")
    return 0


def cmd_accept(args: argparse.Namespace) -> int:
    spec_root = resolve_spec_root(args.spec_root, args.config_dir)
    if not spec_root.is_dir():
        sys.stderr.write(f"spec root does not exist: {spec_root} (pass --spec-root)\n")
        return 1
    kernel = load_kernel(spec_root)
    spec_ids = [part.strip() for part in (args.ids or "").split(",")]
    payload = accept_ids(kernel, spec_ids)
    if not payload["ok"]:
        for problem in payload["problems"]:
            sys.stderr.write(problem + "\n")
        return 1
    print(format_accept(payload), end="")
    return 0


def cmd_mcp(args: argparse.Namespace) -> int:
    if __package__:
        from .mcp_stdio import serve, set_default_spec_root
    else:
        from mcp_stdio import serve, set_default_spec_root  # type: ignore[no-redef]

    if args.spec_root is not None:
        spec_root = resolve_spec_root(args.spec_root, args.config_dir)
        if not spec_root.is_dir():
            sys.stderr.write(f"spec root does not exist: {spec_root} (pass --spec-root)\n")
            return 1
        set_default_spec_root(spec_root)
    else:
        set_default_spec_root(None)
    serve()
    return 0


def cmd_pr_summary(args: argparse.Namespace) -> int:
    spec_root = resolve_spec_root(args.spec_root, args.config_dir)
    if not spec_root.is_dir():
        sys.stderr.write(f"spec root does not exist: {spec_root} (pass --spec-root)\n")
        return 1
    slug = str(getattr(args, "change", "") or getattr(args, "slug", "") or "").strip()
    if not slug:
        sys.stderr.write("pr-summary requires a change slug (positional or --change <slug>)\n")
        return 2
    kernel = load_kernel(spec_root)
    proj = build_change_projection(kernel, slug, config_dir=args.config_dir)
    if proj is None:
        sys.stderr.write(f"change not found: {slug}\n")
        return 1
    _set_prov_meta(change_id=slug, risk_tier=str(proj.get("risk_tier") or "") or None)
    print(format_pr_summary(proj, fmt=str(getattr(args, "format", "md") or "md")), end="")
    return 0


def cmd_view(args: argparse.Namespace) -> int:
    if __package__:
        from .view import (
            build_payload_safe,
            current_project_id,
            export_site,
            parse_focus_depth,
            serve,
            write_site,
        )
    else:
        from view import (  # type: ignore[no-redef]
            build_payload_safe,
            current_project_id,
            export_site,
            parse_focus_depth,
            serve,
            write_site,
        )

    spec_root = resolve_spec_root(args.spec_root, args.config_dir)
    if not spec_root.is_dir():
        sys.stderr.write(f"spec root does not exist: {spec_root} (pass --spec-root)\n")
        return 1
    project_id = current_project_id(args.config_dir.resolve())
    export_dir = getattr(args, "export", None)
    if export_dir is not None:
        raw_depth = getattr(args, "focus_depth", None)
        try:
            parse_focus_depth(raw_depth)
            index_path = export_site(
                spec_root,
                export_dir,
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
        print(str(index_path))
        return 0
    out = args.out if args.out is not None else args.config_dir / ".specplane" / "view"
    watch = bool(getattr(args, "watch", True))
    port = int(getattr(args, "port", 8765))
    payload, _errors = build_payload_safe(spec_root, project_id, watch=watch)
    write_site(payload, out)
    initial_change = str(getattr(args, "change", "") or "").strip() or None
    serve_kwargs: dict[str, object] = {"port": port, "watch": watch}
    if args.config_dir.resolve() != spec_root.parent.resolve():
        serve_kwargs["config_dir"] = args.config_dir
    if initial_change is not None:
        serve_kwargs["initial_change"] = initial_change
    return serve(out, args.open_browser, spec_root, project_id, **serve_kwargs)


def cmd_usage(args: argparse.Namespace) -> int:
    if __package__:
        from .telemetry import read_events, set_enabled, status_lines, usage_report_text
    else:
        from telemetry import read_events, set_enabled, status_lines, usage_report_text  # type: ignore[no-redef]

    action = str(getattr(args, "usage_command", "") or "status")
    if action == "report":
        sys.stdout.write(usage_report_text())
        return 0
    if action == "enable":
        set_enabled(True)
        sys.stdout.write("Local command events are on. Nothing is uploaded.\n")
        sys.stdout.write("Turn off with: usage disable\n")
        return 0
    if action == "disable":
        set_enabled(False)
        sys.stdout.write("Local command events are off.\n")
        return 0
    if action == "show":
        body = read_events()
        if not body.strip():
            sys.stdout.write("No local events.\n")
            return 0
        sys.stdout.write(body if body.endswith("\n") else body + "\n")
        return 0
    for line in status_lines():
        sys.stdout.write(line + "\n")
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    if getattr(args, "vendor_cli", False) and getattr(args, "kit_only", False):
        sys.stderr.write("cannot combine --vendor-cli and --kit-only\n")
        return 1
    dest = (args.dest or Path.cwd()).resolve()
    kit_root = (args.kit_root or default_kit_root()).resolve()
    code, notes = init_kit(
        dest,
        kit_root,
        with_cli=bool(getattr(args, "vendor_cli", False)) and not getattr(args, "kit_only", False),
        force=args.force,
        example=getattr(args, "example", None),
    )
    stream = sys.stderr if code else sys.stdout
    for note in notes:
        stream.write(note + "\n")
    return code


def cmd_uninstall(args: argparse.Namespace) -> int:
    dest = (args.dest or Path.cwd()).resolve()
    code, notes = uninstall_kit(dest)
    stream = sys.stderr if code else sys.stdout
    for note in notes:
        stream.write(note + "\n")
    return code


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="specplane",
        description="SpecPlane kernel CLI (validate / retrieve / context / blast / impact / check_sync / reconcile / list_gaps / history / timeline / run / promote / accept / pr-summary / init / uninstall / view / usage)",
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"%(prog)s {VERSION}",
    )
    sub = parser.add_subparsers(
        dest="command",
        required=True,
        metavar="{validate,retrieve,context,blast,impact,check_sync,reconcile,list_gaps,history,timeline,run,checklist,criteria,record-evidence,promote,accept,init,uninstall,mcp,view,usage}",
    )

    p_val = sub.add_parser("validate", help="Structural YAML / links / changelog")
    add_root_args(p_val)
    p_val.add_argument(
        "--strict",
        "--strict-warnings",
        dest="strict_warnings",
        action="store_true",
        help="Treat warnings as errors",
    )
    p_val.set_defaults(func=cmd_validate)

    p_ret = sub.add_parser("retrieve", help="One live graph, leftovers, open delta")
    add_root_args(p_ret)
    p_ret.add_argument("spec_id", help="SpecPlane id (e.g. capability.authentication)")
    p_ret.add_argument(
        "--history",
        choices=("recent", "all", "none"),
        default="recent",
        help="Archived history detail: recent (top 3 compact rows, default), all, or none",
    )
    p_ret.set_defaults(func=cmd_retrieve)

    p_ctx = sub.add_parser(
        "context",
        help="Task slice for one spec id or one file; an unmatched file stays unmapped",
    )
    add_root_args(p_ctx)
    p_ctx.add_argument("target", help="SpecPlane id or a repo-relative file path")
    p_ctx.add_argument(
        "--change",
        default="",
        help="Name one open specs/changes/<slug> folder as the implementation context",
    )
    p_ctx.add_argument(
        "--history",
        choices=("recent", "all", "none"),
        default="recent",
        help="Archived history detail: recent (top 3 compact rows, default), all, or none",
    )
    p_ctx.set_defaults(func=cmd_context)

    p_blast = sub.add_parser("blast", help="Computed affects tree; foundations are terminal")
    add_root_args(p_blast)
    p_blast.add_argument("spec_id", help="SpecPlane id or start node")
    p_blast.set_defaults(func=cmd_blast)

    p_impact = sub.add_parser(
        "impact",
        help="Explain one affected subgraph and project system, product, quality, governance, ownership",
    )
    add_root_args(p_impact)
    p_impact.add_argument("spec_id", help="SpecPlane id or open change folder")
    p_impact.set_defaults(func=cmd_impact)

    p_sync = sub.add_parser(
        "check_sync",
        help="Declared coverage vs an open change; not behavioral agreement",
    )
    add_root_args(p_sync)
    p_sync.add_argument(
        "--changed-ids",
        default="",
        help="Comma-separated SpecPlane ids (default: spec YAML plus declared path matches)",
    )
    p_sync.add_argument(
        "--change",
        default="",
        help="Scope coverage to this change slug (OPEN or PROMOTED)",
    )
    p_sync.add_argument("--repo", type=Path, default=None, help="Git repo for default changed set")
    p_sync.set_defaults(func=cmd_check_sync)

    p_rec = sub.add_parser(
        "reconcile",
        help="Declared realization.paths vs the tree and changed files",
    )
    add_root_args(p_rec)
    p_rec.add_argument(
        "--repo",
        type=Path,
        default=None,
        help="Git repo whose changed files are compared to declared paths",
    )
    p_rec.add_argument(
        "--strict",
        action="store_true",
        help="Exit 1 on unmapped changed files or 0/Y mapped-component warning",
    )
    p_rec.set_defaults(func=cmd_reconcile)

    p_gaps = sub.add_parser(
        "list_gaps",
        help="Kernel-generic gap queue (advisory; exit 0)",
    )
    add_root_args(p_gaps)
    p_gaps.add_argument(
        "--repo",
        type=Path,
        default=None,
        help="Git repo root for evidence.json staleness checks",
    )
    p_gaps.set_defaults(func=cmd_list_gaps)

    def _add_timeline_filter_args(parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "--spec-id",
            default="",
            help="Filter rows/entries that touched this spec id",
        )
        parser.add_argument("--kind", default="", help="Comma-separated kinds (evolve,fix,learn,direct,decision)")
        parser.add_argument("--lifecycle", default="", help="Comma-separated lifecycle states")
        parser.add_argument("--since", default="", help="Include entries on/after YYYY-MM-DD")
        parser.add_argument("--until", default="", help="Include entries on/before YYYY-MM-DD")
        parser.add_argument("--decisions-only", action="store_true", help="Only entries with decisions")
        parser.add_argument("--breaking-only", action="store_true", help="Only breaking changelog entries")
        parser.add_argument("--decision", default="", help="Filter by decision id (e.g. decision.hosted_pairing)")

    p_history = sub.add_parser(
        "history",
        help="Generated change ledger from open and archived packets",
    )
    add_root_args(p_history)
    _add_timeline_filter_args(p_history)
    p_history.add_argument(
        "--timeline",
        action="store_true",
        help="Render unified chronological timeline (changes + direct changelogs + specs/decisions)",
    )
    p_history.add_argument(
        "--format",
        choices=("yaml", "md", "json", "mermaid"),
        default="",
        help="Output format (default: yaml for ledger, md for --timeline)",
    )
    p_history.set_defaults(func=cmd_history)

    p_timeline = sub.add_parser(
        "timeline",
        help="Read-time chronological timeline across changes, direct changelogs, and ADRs",
    )
    add_root_args(p_timeline)
    _add_timeline_filter_args(p_timeline)
    p_timeline.add_argument(
        "--format",
        choices=("md", "json", "mermaid"),
        default="md",
        help="Output format (default: md)",
    )
    p_timeline.set_defaults(func=cmd_timeline)

    p_run = sub.add_parser(
        "run",
        help="Invoke checks already bound on one change; not a test runner",
    )
    add_root_args(p_run)
    p_run.add_argument(
        "--change",
        required=True,
        help="Change slug whose success.yaml binds the checks (OPEN or PROMOTED)",
    )
    p_run.add_argument(
        "--repo",
        type=Path,
        default=None,
        help="Working directory for bound checks (default: cwd). Env is inherited.",
    )
    p_run.add_argument(
        "--timeout",
        type=float,
        default=None,
        help="Default per-sensor timeout in seconds (overrides 120s default; per-sensor timeout_s takes precedence)",
    )
    p_run.add_argument(
        "--record",
        action="store_true",
        help="Update committed specs/changes/<slug>/evidence.json summary manifest",
    )
    p_run.set_defaults(func=cmd_run)

    p_checklist = sub.add_parser(
        "checklist",
        help="Render a human QA checklist or record a human sign-off for a change",
    )
    add_root_args(p_checklist)
    p_checklist.add_argument(
        "--change",
        required=True,
        help="Change slug (OPEN or PROMOTED)",
    )
    p_checklist.add_argument(
        "--repo",
        type=Path,
        default=None,
        help="Git repo root for evidence records (default: parent of spec root)",
    )
    p_checklist.add_argument(
        "--sign-off",
        default="",
        help="Criterion id to sign off",
    )
    p_checklist.add_argument(
        "--reviewer",
        default="",
        help="Reviewer name (required with --sign-off)",
    )
    p_checklist.add_argument(
        "--outcome",
        default="passed",
        help="Sign-off outcome: passed, failed, rejected, or deferred (default: passed)",
    )
    p_checklist.add_argument(
        "--notes",
        default="",
        help="Optional sign-off notes",
    )
    p_checklist.add_argument(
        "--json",
        action="store_true",
        help="Emit JSON output",
    )
    p_checklist.set_defaults(func=cmd_checklist)

    p_criteria = sub.add_parser(
        "criteria",
        help="Show merged acceptance criteria (live spec + open change + realization paths + evidence)",
    )
    add_root_args(p_criteria)
    p_criteria.add_argument(
        "--change",
        required=True,
        help="Change slug (OPEN or PROMOTED)",
    )
    p_criteria.add_argument(
        "--repo",
        type=Path,
        default=None,
        help="Git repo root for evidence staleness checks (default: parent of spec root)",
    )
    p_criteria.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON",
    )
    p_criteria.set_defaults(func=cmd_criteria)

    p_rec_ev = sub.add_parser(
        "record-evidence",
        help="Record structured external QA agent evidence (source=external_agent)",
    )
    add_root_args(p_rec_ev)
    p_rec_ev.add_argument("--change", required=True, help="Change slug (OPEN or PROMOTED)")
    p_rec_ev.add_argument("--criterion-id", required=True, help="Criterion id verified")
    p_rec_ev.add_argument(
        "--outcome",
        required=True,
        help="Outcome: pass, fail, error, skipped, or blocked",
    )
    p_rec_ev.add_argument(
        "--test-type",
        required=True,
        help="Test type: unit, module, api, integration, ux, smoke, regression, or manual",
    )
    p_rec_ev.add_argument("--runner", required=True, help="External test runner or agent name")
    p_rec_ev.add_argument("--commit-sha", default="", help="Commit SHA tested (defaults to HEAD)")
    p_rec_ev.add_argument(
        "--artifact-ref",
        action="append",
        default=None,
        help="Artifact path or reference (repeatable)",
    )
    p_rec_ev.add_argument("--notes", default="", help="Optional notes")
    p_rec_ev.add_argument("--sensor-id", default="", help="Optional linked sensor id")
    p_rec_ev.add_argument(
        "--repo",
        type=Path,
        default=None,
        help="Git repo root for evidence records (default: parent of spec root)",
    )
    p_rec_ev.add_argument("--json", action="store_true", help="Emit JSON output")
    p_rec_ev.set_defaults(func=cmd_record_evidence)

    p_promote = sub.add_parser(
        "promote",
        help="Apply an open change into live YAML and archive it. CLI only.",
    )
    add_root_args(p_promote)
    p_promote.add_argument("slug", nargs="?", default="", help="Open specs/changes/<slug> to promote")
    p_promote.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview exact live-YAML diffs and check open-change overlap/evidence staleness without writing",
    )
    p_promote.add_argument(
        "--repo",
        type=Path,
        default=None,
        help="Git repo root for evidence.json staleness checks",
    )
    p_promote.add_argument(
        "--record",
        action="store_true",
        help="Mirror lifecycle state into evidence.json on promote",
    )
    p_promote.add_argument(
        "--pr",
        default="",
        help="Optional PR reference to stamp on archived proposal.yaml (e.g. #95); survives squash merges",
    )
    p_promote.add_argument(
        "--ids",
        default="",
        help=argparse.SUPPRESS,
    )
    p_promote.set_defaults(func=cmd_promote)

    p_accept = sub.add_parser(
        "accept",
        help="Drop inferred on named ids and append a changelog row. CLI only.",
    )
    add_root_args(p_accept)
    p_accept.add_argument(
        "--ids",
        default="",
        help="Comma-separated inferred ids to accept. Required. Never accepts the whole inventory.",
    )
    p_accept.set_defaults(func=cmd_accept)

    p_init = sub.add_parser(
        "init",
        help="Copy the kit into a product repo; create empty specs/ folders",
    )
    p_init.add_argument(
        "--dest",
        type=Path,
        default=None,
        help="Product repo (default: cwd). Must not be the SpecPlane kit root.",
    )
    p_init.add_argument(
        "--kit-root",
        type=Path,
        default=None,
        help="SpecPlane clone to copy from (default: parent of tools/specplane)",
    )
    p_init.add_argument(
        "--vendor-cli",
        action="store_true",
        help="Vendor tools/specplane CLI and viewer into the repo (optional; for CI without pip/uv)",
    )
    p_init.add_argument(
        "--example",
        choices=("tiny-saas",),
        default=None,
        help="Seed a runnable example project (tiny-saas) so you can explore a populated graph immediately",
    )
    p_init.add_argument(
        "--kit-only",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    p_init.add_argument(
        "--force",
        action="store_true",
        help="Replace dest/specplane if it already exists",
    )
    p_init.set_defaults(func=cmd_init)

    p_uninstall = sub.add_parser(
        "uninstall",
        help="Remove the kit copy from a product repo. Leave specs/ in place.",
    )
    p_uninstall.add_argument(
        "--dest",
        type=Path,
        default=None,
        help="Product repo (default: cwd). Must not be this SpecPlane checkout.",
    )
    p_uninstall.set_defaults(func=cmd_uninstall)

    p_mcp = sub.add_parser(
        "mcp",
        help="Start the stdio MCP server (retrieve, context, blast, impact, check_sync, validate, list_gaps, history, timeline, run, get_acceptance_criteria, record_evidence)",
        description=(
            "Start the existing stdio MCP server. "
            "Tools: retrieve, context, blast, impact, check_sync, validate, list_gaps, history, timeline, run, get_acceptance_criteria, record_evidence."
        ),
    )
    add_root_args(p_mcp)
    p_mcp.set_defaults(func=cmd_mcp)

    p_pr = sub.add_parser(
        "pr-summary",
        help="Render a deterministic Markdown or JSON PR summary for a change packet",
    )
    add_root_args(p_pr)
    p_pr.add_argument(
        "slug",
        nargs="?",
        default="",
        help="Change folder slug (optional if --change is passed)",
    )
    p_pr.add_argument(
        "--change",
        default="",
        help="Change folder slug (specs/changes/<slug>/)",
    )
    p_pr.add_argument(
        "--format",
        choices=("md", "json"),
        default="md",
        help="Output format (default: md)",
    )
    p_pr.set_defaults(func=cmd_pr_summary)

    p_view = sub.add_parser(
        "view",
        help="Human readout of retrieve. Generate .specplane/view and serve 127.0.0.1",
    )
    add_root_args(p_view)
    p_view.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Output directory (default: .specplane/view). Still serves.",
    )
    p_view.add_argument(
        "--open",
        action="store_true",
        dest="open_browser",
        help="Also launch the browser",
    )
    p_view.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Port on 127.0.0.1 (default: 8765; falls back if busy; 0 for ephemeral)",
    )
    p_view.add_argument(
        "--watch",
        action="store_true",
        dest="watch",
        default=True,
        help="Watch specs/ and .specplane/evidence/ for live updates (default: on)",
    )
    p_view.add_argument(
        "--export",
        type=Path,
        default=None,
        help="Export a self-contained offline static viewer folder (with data.json) or single .html file and exit",
    )
    p_view.add_argument(
        "--focus",
        action="append",
        default=[],
        help="Restrict --export payload to focused spec ID(s) and their blast neighborhood (repeatable or comma-separated)",
    )
    p_view.add_argument(
        "--focus-depth",
        type=str,
        default=None,
        help="Maximum blast hop distance for --export --focus (>= 0, default: 1; use 'all' for full blast)",
    )
    p_view.add_argument(
        "--exclude-adr-bodies",
        action="store_true",
        default=False,
        help="Omit full Markdown ADR bodies from --export data.json and payload.js",
    )
    p_view.add_argument(
        "--public",
        action="store_true",
        default=False,
        help="Assert public-hosting export; requires export.public: true in specplane.config.json",
    )
    p_view.add_argument(
        "--include-internal",
        action="store_true",
        default=False,
        help="Include specs marked meta.visibility: internal or private (cannot combine with --public)",
    )
    p_view.add_argument(
        "--change",
        default="",
        help="Open/print deep link focused on a specific change slug (?focus=<slug>&tab=change)",
    )
    p_view.add_argument(
        "--no-watch",
        action="store_false",
        dest="watch",
        help="Disable live file watcher and SSE auto-reload",
    )
    p_view.set_defaults(func=cmd_view)

    def add_usage_command(name: str, help_text: str | None) -> None:
        kwargs: dict[str, object] = {}
        if help_text is not None:
            kwargs["help"] = help_text
        parser = sub.add_parser(name, **kwargs)
        parser.set_defaults(func=cmd_usage, usage_command="status")
        actions = parser.add_subparsers(dest="usage_command", required=False)
        for action, action_help in (
            ("status", "Whether the local log is on (default)"),
            ("show", "Print the local events. They stay on this machine."),
            ("enable", "Turn the local log on"),
            ("disable", "Turn the local log off"),
            ("report", "Print counts for the last 30 days. Nothing is sent."),
        ):
            actions.add_parser(action, help=action_help).set_defaults(
                func=cmd_usage, usage_command=action
            )

    add_usage_command(
        "usage",
        "Local command events. On by default. Nothing is uploaded.",
    )
    add_usage_command("telemetry", None)

    return parser


_LAST_PROV: dict[str, object] = {}


def _set_prov_meta(
    *,
    change_id: str | None = None,
    risk_tier: str | None = None,
    summary: dict[str, object] | None = None,
) -> None:
    if change_id:
        _LAST_PROV["change_id"] = change_id
    if risk_tier:
        _LAST_PROV["risk_tier"] = risk_tier
    if summary:
        _LAST_PROV["summary"] = dict(summary)


def _extract_cli_provenance(
    command: str, args: argparse.Namespace
) -> tuple[Path, Path | None, str | None, list[str], dict[str, object] | None]:
    cfg = Path(getattr(args, "config_dir", None) or Path.cwd()).resolve()
    raw_sr = getattr(args, "spec_root", None)
    sr: Path | None = None
    try:
        sr = resolve_spec_root(raw_sr, cfg)
    except Exception:
        sr = None
    if raw_sr is not None and sr is not None and sr.is_dir() and cfg == Path.cwd().resolve():
        cfg = sr.parent.resolve()

    change_id: str | None = None
    raw_ch = getattr(args, "change", None) or (
        getattr(args, "slug", None) if command in {"promote", "pr-summary", "checklist", "record_evidence"} else None
    )
    if isinstance(raw_ch, str) and raw_ch.strip():
        change_id = raw_ch.strip()
    if _LAST_PROV.get("change_id"):
        change_id = str(_LAST_PROV["change_id"])

    targets: list[str] = []
    for attr in ("spec_id", "target"):
        val = getattr(args, attr, None)
        if isinstance(val, str) and val.strip():
            targets.append(val.strip())
    for attr in ("changed_ids", "ids"):
        raw = getattr(args, attr, None)
        if isinstance(raw, str) and raw.strip():
            targets.extend(p.strip() for p in raw.split(",") if p.strip())

    summary: dict[str, object] | None = None
    if isinstance(_LAST_PROV.get("summary"), dict):
        summary = dict(_LAST_PROV["summary"])  # type: ignore[arg-type]
    elif command == "promote":
        summary = {"dry_run": bool(getattr(args, "dry_run", False))}
    return cfg, sr, change_id, targets, summary


def main(argv: list[str] | None = None) -> int:
    global _LAST_PROV
    _LAST_PROV = {}
    started = time.perf_counter()
    command: str | None = None
    parsed_args: argparse.Namespace | None = None
    blast_target: str | None = None
    code = 1
    try:
        parser = build_parser()
        args = parser.parse_args(argv)
        parsed_args = args
        command = str(args.command)
        if command == "blast":
            raw_target = str(getattr(args, "spec_id", "") or "").strip()
            if raw_target:
                blast_target = raw_target
        if command in {"usage", "telemetry"}:
            subcommand = str(getattr(args, "usage_command", "") or "status")
            command = f"usage_{subcommand}"
        code = int(args.func(args))
        return code
    except SystemExit as exc:
        raw = exc.code
        if isinstance(raw, int):
            code = raw
        elif raw is None:
            code = 0
        else:
            code = 1
        raise
    except Exception:
        code = 1
        raise
    finally:
        if command is not None:
            invoked_via = (
                "mcp"
                if command == "mcp" and os.environ.get("SPECPLANE_CALLER", "").strip() == ""
                else None
            )
            record_command(command, code, started, target_id=blast_target, invoked_via=invoked_via)
            if command in PROVENANCE_VERBS and parsed_args is not None:
                try:
                    cfg, sr, ch_id, targets, summary = _extract_cli_provenance(command, parsed_args)
                    rt = str(_LAST_PROV.get("risk_tier") or "") or None
                    append_provenance_event(
                        cfg,
                        verb=command,
                        exit_code=code,
                        change_id=ch_id,
                        targets=targets,
                        risk_tier=rt,
                        summary=summary,
                        spec_root=sr,
                    )
                except Exception:
                    pass


if __name__ == "__main__":
    sys.exit(main())
