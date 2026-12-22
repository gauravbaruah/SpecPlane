#!/usr/bin/env python3
"""Compose validate, check_sync, and run for one pull-request diff.

Not a CLI verb. specplane init does not install this or write a workflow.
--apply-diff soft-resets the checkout to the merge base so check_sync's
default changed-set (staged spec YAML and declared paths) sees the PR diff.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if __package__:
    from .kernel import (
        CHANGE_MIXED,
        CHANGE_PROMOTED,
        load_kernel,
        merge_governance_policy,
        packet_inconsistencies,
        packet_slugs_in_files,
        resolve_change,
        resolve_change_state,
    )
else:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    from kernel import (  # type: ignore[no-redef]  # noqa: E402
        CHANGE_MIXED,
        CHANGE_PROMOTED,
        load_kernel,
        merge_governance_policy,
        packet_inconsistencies,
        packet_slugs_in_files,
        resolve_change,
        resolve_change_state,
    )

CLI = Path(__file__).resolve().parent / "cli.py"


def change_slugs(files: list[str]) -> list[str]:
    """Open or archived change slugs in the diff."""
    return packet_slugs_in_files(files)


def open_change_slugs(repo: Path, files: list[str], spec_root: Path | None = None) -> list[str]:
    """Slugs to check_sync/run: OPEN or PROMOTED. MIXED is reported by the gate."""
    roots = [spec_root] if spec_root is not None else [repo / "specs"]
    found: list[str] = []
    for slug in change_slugs(files):
        for root in roots:
            state = resolve_change_state(root, slug)
            if state == CHANGE_MIXED:
                found.append(slug)
                break
            if state in {"OPEN", "PROMOTED"}:
                found.append(slug)
                break
    return found


def partial_slugs(spec_root: Path, slugs: list[str]) -> list[str]:
    """PROMOTED packets in this diff whose live specs do not match the archive."""
    if not slugs:
        return []
    kernel = load_kernel(spec_root)
    found: list[str] = []
    for slug in slugs:
        state, change = resolve_change(kernel, slug)
        if state != CHANGE_PROMOTED or change is None:
            continue
        if packet_inconsistencies(kernel, change, slug):
            found.append(slug)
    return found


def product_root(spec_root: Path) -> Path:
    """Directory that holds specplane.config.json, else the parent of the spec root."""
    current = spec_root.resolve()
    while True:
        if (current / "specplane.config.json").is_file():
            return current
        if current.parent == current:
            return spec_root.resolve().parent
        current = current.parent


def _git(repo: Path, args: list[str]) -> str:
    return subprocess.check_output(["git", *args], cwd=repo, text=True, stderr=subprocess.DEVNULL)


def diff_files(repo: Path, base: str) -> tuple[str, list[str]]:
    merge_base = _git(repo, ["merge-base", base, "HEAD"]).strip()
    if not merge_base:
        raise RuntimeError(f"no merge base for {base}")
    out = _git(repo, ["diff", "--name-only", "--diff-filter=ACDMRTUXB", merge_base, "HEAD"])
    files = [line.strip() for line in out.splitlines() if line.strip()]
    return merge_base, files


def _invoke(repo: Path, args: list[str]) -> int:
    completed = subprocess.run([sys.executable, str(CLI), *args], cwd=repo)
    return int(completed.returncode)


def _inspect_no_spec_impact_trailers(repo: Path, merge_base: str) -> dict[str, object]:
    """Inspect SpecPlane-No-Spec-Impact trailers per commit in merge_base..HEAD."""
    result: dict[str, object] = {
        "total_commits": 0,
        "trailer_commits": 0,
        "empty_trailer": False,
        "all_have_trailer": False,
        "any_have_trailer": False,
        "reason": "",
    }
    try:
        revs_raw = _git(repo, ["rev-list", f"{merge_base}..HEAD"])
    except subprocess.CalledProcessError:
        return result
    revs = [line.strip() for line in revs_raw.splitlines() if line.strip()]
    if not revs:
        return result
    trailer_count = 0
    empty_found = False
    first_reason = ""
    for sha in revs:
        try:
            msg = _git(repo, ["log", "-1", "--format=%B", sha])
        except subprocess.CalledProcessError:
            continue
        has_trailer = False
        for line in msg.splitlines():
            stripped = line.strip()
            if stripped.lower().startswith("specplane-no-spec-impact:"):
                has_trailer = True
                reason = stripped.split(":", 1)[1].strip()
                if not reason:
                    empty_found = True
                elif not first_reason:
                    first_reason = reason
                break
        if has_trailer:
            trailer_count += 1
    result["total_commits"] = len(revs)
    result["trailer_commits"] = trailer_count
    result["empty_trailer"] = empty_found
    result["any_have_trailer"] = trailer_count > 0
    result["all_have_trailer"] = trailer_count == len(revs) and len(revs) > 0
    result["reason"] = first_reason
    return result


def _diff_touches_spec_files(repo: Path, spec_root: Path, files: list[str]) -> bool:
    """Return True if any changed file is a spec YAML under spec_root outside changes/."""
    try:
        spec_root_res = spec_root.resolve()
    except OSError:
        return False
    for rel in files:
        p = Path(rel)
        if p.suffix.lower() not in {".yaml", ".yml"}:
            continue
        candidate = (repo / p).resolve()
        try:
            inner = candidate.relative_to(spec_root_res)
        except ValueError:
            continue
        if inner.parts and inner.parts[0] != "changes":
            return True
    return False


def gate(
    repo: Path,
    spec_root: Path,
    base: str,
    *,
    apply_diff: bool,
    no_spec_impact: str | None = None,
) -> int:
    repo = repo.resolve()
    spec_root = spec_root.resolve()
    if not apply_diff:
        sys.stderr.write(
            "refusing: pass --apply-diff (soft-resets this checkout to the merge base)\n"
        )
        return 2
    try:
        merge_base, files = diff_files(repo, base)
    except (subprocess.CalledProcessError, RuntimeError) as exc:
        sys.stderr.write(f"ci_gate: {exc}\n")
        return 2
    slugs = open_change_slugs(repo, files, spec_root)
    touches_specs = _diff_touches_spec_files(repo, spec_root, files)
    trailer_info = _inspect_no_spec_impact_trailers(repo, merge_base)
    if no_spec_impact is not None:
        reason = no_spec_impact.strip()
        if not reason:
            sys.stderr.write("ci_gate no_spec_impact invalid: non-empty reason is required\n")
            return 1
        if touches_specs or slugs:
            sys.stderr.write(
                "ci_gate no_spec_impact invalid: PR modifies specifications or change packets\n"
            )
            return 1
        print(f"ci_gate no_spec_impact: {reason}", flush=True)
        subprocess.check_call(["git", "reset", "--soft", merge_base], cwd=repo)
        config_dir = product_root(spec_root)
        root = ["--spec-root", str(spec_root), "--config-dir", str(config_dir)]
        return 0 if _invoke(repo, ["validate", *root]) == 0 else 1
    if trailer_info["any_have_trailer"]:
        if trailer_info["empty_trailer"]:
            sys.stderr.write("ci_gate no_spec_impact invalid: non-empty reason is required\n")
            return 1
        if not trailer_info["all_have_trailer"]:
            print(
                f"ci_gate no_spec_impact ignored: mixed-impact PR "
                f"({trailer_info['trailer_commits']}/{trailer_info['total_commits']} "
                "commits carry trailer); running full verification",
                flush=True,
            )
        else:
            if touches_specs or slugs:
                sys.stderr.write(
                    "ci_gate no_spec_impact invalid: PR modifies specifications or change packets\n"
                )
                return 1
            reason = str(trailer_info["reason"] or "").strip()
            print(f"ci_gate no_spec_impact: {reason}", flush=True)
            subprocess.check_call(["git", "reset", "--soft", merge_base], cwd=repo)
            config_dir = product_root(spec_root)
            root = ["--spec-root", str(spec_root), "--config-dir", str(config_dir)]
            return 0 if _invoke(repo, ["validate", *root]) == 0 else 1

    mixed = [
        slug for slug in slugs if resolve_change_state(spec_root, slug) == CHANGE_MIXED
    ]
    partial = [slug for slug in partial_slugs(spec_root, slugs) if slug not in mixed]

    deferred_valid: set[str] = set()
    deferred_invalid: set[str] = set()
    nsi_valid: set[str] = set()
    nsi_invalid: set[str] = set()
    kernel = None
    if slugs:
        kernel = load_kernel(spec_root)
        for slug in slugs:
            if slug in mixed or slug in partial:
                continue
            _, change = resolve_change(kernel, slug)
            if change is None:
                continue
            gov = merge_governance_policy(change)
            if gov["policy"] == "deferred":
                if gov["valid"]:
                    deferred_valid.add(slug)
                    when = gov["due"] or gov["trigger"]
                    print(
                        f"ci_gate deferred: {slug} (owner={gov['owner']}, due/trigger={when}, reason={gov['reason']})",
                        flush=True,
                    )
                else:
                    deferred_invalid.add(slug)
                    print(
                        f"ci_gate deferred invalid: {slug} (missing {', '.join(gov['missing'])})",
                        flush=True,
                    )
            elif gov["policy"] == "no_spec_impact":
                if gov["valid"]:
                    nsi_valid.add(slug)
                    print(f"ci_gate no_spec_impact: {gov['reason']}", flush=True)
                else:
                    nsi_invalid.add(slug)
                    print(
                        f"ci_gate no_spec_impact invalid: {slug} (missing {', '.join(gov['missing'])})",
                        flush=True,
                    )

    if mixed:
        print("ci_gate mixed: " + ", ".join(mixed), flush=True)
    if partial:
        print("ci_gate partial: " + ", ".join(partial), flush=True)
    print(
        "ci_gate slugs: " + (", ".join(slugs) if slugs else "(none)"),
        flush=True,
    )
    subprocess.check_call(["git", "reset", "--soft", merge_base], cwd=repo)
    config_dir = product_root(spec_root)
    root = ["--spec-root", str(spec_root), "--config-dir", str(config_dir)]
    repo_args = ["--repo", str(repo)]
    failed = bool(mixed) or bool(partial) or bool(deferred_invalid) or bool(nsi_invalid)
    if _invoke(repo, ["validate", *root]) != 0:
        failed = True
    normal_slugs = [
        slug
        for slug in slugs
        if slug not in mixed
        and slug not in partial
        and slug not in deferred_valid
        and slug not in deferred_invalid
        and slug not in nsi_valid
        and slug not in nsi_invalid
    ]
    exempt_pr = bool(slugs) and not normal_slugs and not mixed and not partial and not deferred_invalid and not nsi_invalid
    if not exempt_pr:
        if _invoke(repo, ["check_sync", *root, *repo_args]) != 0:
            failed = True
    for slug in normal_slugs:
        scoped_args = ["check_sync", *root, *repo_args, "--change", slug]
        if len(normal_slugs) > 1 and kernel is not None:
            _, ch = resolve_change(kernel, slug)
            if ch is not None and ch.promise_ids:
                scoped_args.extend(["--changed-ids", ",".join(ch.promise_ids)])
        if _invoke(repo, scoped_args) != 0:
            failed = True
        if _invoke(repo, ["run", *root, *repo_args, "--change", slug]) != 0:
            failed = True
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pull-request compose of validate, check_sync, and run")
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--spec-root", type=Path, default=Path("specs"))
    parser.add_argument("--base", required=True, help="PR base ref, for example origin/main")
    parser.add_argument(
        "--apply-diff",
        action="store_true",
        help="Soft-reset this checkout so the default changed-set is the PR diff",
    )
    parser.add_argument(
        "--no-spec-impact",
        default=None,
        help="Declare no_spec_impact with a non-empty audit reason (skips uncovered-code failure, still runs validate)",
    )
    args = parser.parse_args(argv)
    spec_root = args.spec_root if args.spec_root.is_absolute() else args.repo / args.spec_root
    return gate(
        args.repo,
        spec_root,
        args.base,
        apply_diff=args.apply_diff,
        no_spec_impact=args.no_spec_impact,
    )


if __name__ == "__main__":
    sys.exit(main())
