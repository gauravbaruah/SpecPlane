---
id: decision.slice2_5_export_distribution
change_id: slice2_5_export_distribution
date: 2026-12-23
status: decided
summary: "Ship zero-ops local and client-side export formats (single-file .html, SVG/2x PNG with caption strip, ?embed=1 attribution + Copy embed, GitHub Pages CI snippet) before building hosted accounts or storage."
affected_spec_ids:
  - capability.specplane_viewer
  - component.cli_view
---

# Slice 2.5 Design Decisions

1. **Zero-ops before hosted accounts:** Squeeze distribution upside out of local/client-side exports (single-file `.html` for Slack/Jira/email drag-and-drop, crisp 2x Retina PNG/SVG for X/LinkedIn/Substack/PRs/slides, `?embed=1` attribution + Copy embed for blogs/docs, and a GitHub Pages Action template) before building `specplane.dev` accounts or hosted snapshot storage.
2. **Suffix auto-detection for single-file HTML:** `specplane view --export <path>` auto-selects single-file mode when the target ends with `.html` or `.htm`, preserving directory export (`index.html`, `data.json`, `export_manifest.json`, assets) unchanged. Both paths run the exact same `_filter_payload_for_export` + `_sanitize_export_payload` privacy pipeline and strip `@font-face` rules so offline `file://` opens have zero broken requests.
3. **Inline script/JSON safety:** Inlined `window.SPECPLANE_VIEW` JSON escapes `<` as `\u003c` (plus `\u2028`/`\u2029`), and inlined JS/CSS escape closing `</script` and `</style` tags so arbitrary spec or ADR text can never break out of inline tags.
4. **Pure client-side PNG/SVG export with `<foreignObject>` fallback:** Exported SVGs wrap the cloned Mermaid SVG with solid active-theme background, padding, and a toggleable bottom caption strip (`SpecPlane · <context>`). 2x Retina PNG export renders that SVG via `<canvas>` and retries once after converting `<foreignObject>` HTML labels into native SVG `<text>` if strict browser canvas tainting occurs. Zero network calls.
