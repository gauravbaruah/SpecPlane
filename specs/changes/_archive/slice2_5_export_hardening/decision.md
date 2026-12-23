---
id: decision.slice2_5_export_hardening
change_id: slice2_5_export_hardening
date: 2026-12-23
status: decided
summary: "Apply meta.visibility before projection (Option A: --public is deny-by-default), cascade orphan components, exclude mixed-visibility changes and ADRs, fail closed on excluded --focus or malformed metadata under --public, and preserve browser-wrapped native SVG labels with Helvetica/Arial fallback."
affected_spec_ids:
  - capability.specplane_viewer
  - component.cli_view
  - component.cli_validate
---

# Slice 2.5 Export Hardening Decisions

1. **Separate `meta.visibility` from `constraints.data_classification`:** `data_classification` describes runtime data sensitivity, whereas `meta.visibility` (`public | internal | private`) governs static export disclosure. Documented in both `specplane_schema_prompt_v9.2.2.md` and `applicable/03-shared-meta.md`.
2. **Option A — Three distinct export policies:**
   - `--public`: requires `{"export": {"public": true}}` in `specplane.config.json`, rejects `--include-internal`, fails closed on invalid `meta.visibility` or YAML parse errors, and is **deny-by-default** (`visibility_default: "deny"` — only specs explicitly marked `meta.visibility: public` are exported).
   - Ordinary local `--export`: backward-compatible (`visibility_default: "allow_unmarked"` — excludes `internal` and `private`, retains unmarked specs). Emits a `stderr` warning when `CI` or `GITHUB_ACTIONS` is set without `--public`.
   - `--include-internal`: authorized internal snapshot (`visibility_default: "allow_all"`).
3. **Visibility-before-projection & conservative mixed-artifact rule:** Build `_build_authorized_kernel()` before deriving records, links, impacts, diagrams, changes, ADRs, timeline, and gaps. Cascade exclusion to orphan child components whose only implemented capabilities are excluded, drop entities owned by excluded specs, drop mixed-visibility open/archived changes and ADRs, drop authored diagrams mentioning excluded IDs/entities, reject excluded `--focus` IDs without echoing them, and run defense-in-depth string redaction (`[withheld]`) before serialization.
4. **Explicit versioned manifest policy contract:** `export_manifest` records `export_policy`, `export_policy_version: 1`, `visibility_default`, `adr_bodies_included`, `include_internal`, `excluded_visibility_count`, and accurate `disclosure_warning` — never excluded spec IDs.
5. **Visual-range native SVG text & tidy UI:** Replace `<foreignObject>` using `Range.getClientRects()` visual line wrapping and `Helvetica, Arial, sans-serif` fallback so wrapped labels stay inside boxes in Figma/Keynote/Illustrator/Inkscape. Bake the geometric SpecPlane mark + `Built with SpecPlane · specplane.dev` footer into every SVG/PNG export (including Blast, Map, and Layers via `serializeGraphToSvg`) and into `?embed=1`. Hide `Activity` in exports, hide `Copy embed` outside public web origins, and suppress `honesty()`/`starAsk()` in `?embed=1`.
