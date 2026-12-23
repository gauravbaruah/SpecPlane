---
id: decision.slice2_5_export_hardening
change_id: slice2_5_export_hardening
date: 2026-12-23
status: decided
summary: "Separate meta.visibility from data_classification, fail closed on --public exports without config opt-in, omit excluded IDs from manifests, and convert foreignObject labels to native SVG text on every SVG download."
affected_spec_ids:
  - capability.specplane_viewer
  - component.cli_view
  - component.cli_validate
---

# Slice 2.5 Export Hardening Decisions

1. **Separate `meta.visibility` from `constraints.data_classification`:** `data_classification` describes the sensitivity of runtime data a capability handles, not whether the spec itself may be shared externally. `meta.visibility` (`public | internal | private`) governs export inclusion, defaulting `internal` and `private` out of static exports unless `--include-internal` is explicitly passed.
2. **Fail-closed `--public` opt-in:** GitHub Pages sites built from private repositories are publicly reachable on Free, Pro, and Team plans (private Pages requires GitHub Enterprise Cloud). `--public` refuses to run unless `{"export": {"public": true}}` is set in `specplane.config.json`, and rejects `--include-internal`.
3. **Zero ID leakage in `export_manifest`:** When specs are excluded by `meta.visibility`, `export_manifest` records only `excluded_visibility_count` and `include_internal`, never the excluded spec IDs.
4. **Native SVG `<text>` on every SVG download:** Design tools (Figma, Illustrator, Keynote, PowerPoint, Inkscape) drop HTML `<foreignObject>` labels inside SVGs. Every SVG download converts `<foreignObject>` nodes to native SVG `<text>` elements while reading live computed color, font size, and font weight from the rendered DOM.
5. **Tidy local/exported/embed UI & default logo footer:** Remove the `Caption: on/off` toggle and bake the geometric SpecPlane mark + `Built with SpecPlane · specplane.dev` footer into every SVG/PNG export (including 5-Perspective Blast, Map, and Layers via `serializeGraphToSvg`) and into `?embed=1`. Hide `Activity` when `provenance.omitted_in_export` is true, hide `Copy embed` unless hosted on a public web origin (not `localhost`, `127.0.0.1`, `[::1]`, or `file:`), and suppress `honesty()` breadcrumb links and `starAsk()` inside `?embed=1`.
