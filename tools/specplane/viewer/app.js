(function () {
  let DATA = window.SPECPLANE_VIEW || { records: {}, changes: [], gaps: {}, impacts: {}, parse_errors: [] };
  const LEVEL_TABS = [
    ["all", "All"],
    ["system", "System"],
    ["capability", "Capabilities"],
    ["container", "Containers"],
    ["component", "Components"],
    ["foundation", "Foundations"],
  ];
  const PERSPECTIVES = [
    ["system", "System"],
    ["product", "Product"],
    ["quality", "Quality"],
    ["governance", "Governance"],
    ["ownership", "Ownership"],
  ];
  const LABELS = {
    map: "Map",
    blast: "Blast",
    layers: "Layers",
    journey: "Journey",
    diagrams: "Diagrams",
    data: "Data",
  };
  let diagramSeq = 0;
  const REL = {
    realized_by: "Realized by",
    implements: "Implements",
    uses: "Uses",
    depends_on: "Depends on",
    depended_on_by: "Depended on by",
  };
  const GAPS = [
    ["phase1_no_join", "Promises with no known realization", "Phase 1 capabilities. Normal for planned work: nothing realizes them yet."],
    ["open_changes", "Open changes", "Work in flight. Listed so nothing in specs/changes/ goes unseen."],
    ["replaced", "Replaced", "Leftovers. They stay visible and are not the default."],
    ["missing_success_sensor", "Open changes without a success sensor", "The change says what moves but not how anyone would know it worked."],
    ["inferred_unpromoted", "Inferred, not promoted", "Recovered from code. Useful to explore, not part of the live model until someone promotes the id."],
    ["pending_acceptance", "Pending or non-accepted specs", "Specs whose acceptance is pending, rejected, or deferred."],
    ["inactive_live", "Inactive or pilot live specs", "Live specs whose runtime activation is off (merged dark) or pilot."],
    ["stale_evidence", "Stale committed evidence", "Open changes whose committed evidence.json no longer matches the current spec revision or commit."],
  ];
  let findText = "";
  let changeStatusFilter = "all";
  let changeSortKey = "date";
  let changeSortDir = "desc";
  let historySortKey = "date";
  let historySortDir = "desc";
  let historyFilterText = "";
  let timelineKindFilter = "all";
  let timelineLifecycleFilter = "all";
  let timelineDecisionsOnly = false;
  let decisionStatusFilter = "all";
  let expanded = {};
  let openSections = {};
  const THEME_KEY = "specplane-view-theme";

  function systemTheme() {
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }

  function savedTheme() {
    try {
      const value = localStorage.getItem(THEME_KEY);
      return value === "light" || value === "dark" ? value : "";
    } catch (err) {
      return "";
    }
  }

  function applyTheme(name) {
    if (name === "light" || name === "dark") document.documentElement.setAttribute("data-theme", name);
    else document.documentElement.removeAttribute("data-theme");
  }

  function setTheme(name) {
    applyTheme(name);
    try { localStorage.setItem(THEME_KEY, name); } catch (err) { /* the page still switches */ }
  }

  applyTheme(savedTheme());

  function h(tag, props, children) {
    const node = document.createElement(tag);
    const p = props || {};
    if (p.class) node.className = p.class;
    if (p.id) node.id = p.id;
    if (p.href != null) node.setAttribute("href", p.href);
    if (p.target) node.setAttribute("target", p.target);
    if (p.rel) node.setAttribute("rel", p.rel);
    if (p.title) node.setAttribute("title", p.title);
    if (p.src) node.setAttribute("src", p.src);
    if (p.alt != null) node.setAttribute("alt", p.alt);
    if (p.label) node.setAttribute("aria-label", p.label);
    if (p.role) node.setAttribute("role", p.role);
    if (p.type) node.type = p.type;
    if (p.placeholder) node.placeholder = p.placeholder;
    if (p.value != null && (String(tag).toLowerCase() === "input" || String(tag).toLowerCase() === "option" || String(tag).toLowerCase() === "select")) node.value = p.value;
    if (p.selected && String(tag).toLowerCase() === "option") node.selected = true;
    if (p.open) node.open = true;
    if (p.on) {
      Object.keys(p.on).forEach(function (ev) { node.addEventListener(ev, p.on[ev]); });
    }
    function place(kid) {
      if (kid == null || kid === false) return;
      if (Array.isArray(kid)) { kid.forEach(place); return; }
      node.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
    }
    (children || []).forEach(place);
    return node;
  }

  function parse() {
    const raw = (location.hash || "#live").slice(1);
    const parts = raw.split("?");
    const path = parts[0] || "live";
    const query = new URLSearchParams(parts[1] || "");
    const bits = path.split("/");
    return { kind: bits[0] || "live", arg: decodeURIComponent(bits.slice(1).join("/")), query: query };
  }

  function href(path, query) {
    const q = new URLSearchParams(query || {});
    const s = q.toString();
    return "#" + path + (s ? "?" + s : "");
  }

  function go(path, query) {
    location.hash = href(path, query).slice(1);
  }

  function record(id) { return DATA.records[id]; }

  function levelOf(id) {
    const rec = record(id);
    if (rec && rec.level) return rec.level;
    const cut = id.indexOf(".");
    return cut > 0 ? id.slice(0, cut) : "";
  }

  function bitMark(bit) {
    return h("span", { class: "mark " + (bit || "live") });
  }

  function lifecycleTone(dim, value) {
    if (dim === "bit") {
      if (value === "live") return "lc-ok";
      if (value === "inferred") return "lc-warn";
      return "lc-muted";
    }
    if (dim === "acceptance") {
      if (value === "accepted") return "lc-ok";
      if (value === "rejected") return "lc-danger";
      return "lc-warn";
    }
    if (dim === "activation") {
      if (value === "on") return "lc-ok";
      if (value === "off") return "lc-danger";
      return "lc-warn";
    }
    return "lc-muted";
  }

  function recordStatus(rec) {
    const bit = rec.bit || "live";
    const bitText = bit === "inferred" ? "inferred · not live" : bit === "replaced" ? "replaced" + (rec.replaced_by ? " → " + rec.replaced_by : "") : "live";
    const reviewed = !!(rec.review_state && rec.review_state !== "unreviewed");
    const acc = rec.acceptance || "accepted";
    const act = rec.activation || "on";
    return h("div", { class: "statusline" }, [
      h("span", { class: "bit " + bit }, [bitText]),
      rec.merged_dark ? h("span", { class: "lc-pill lc-danger" }, ["merged dark"]) : null,
      acc !== "accepted" ? h("span", { class: "lc-pill " + lifecycleTone("acceptance", acc) }, ["acceptance " + acc]) : null,
      act !== "on" ? h("span", { class: "lc-pill " + lifecycleTone("activation", act) }, ["activation " + act]) : null,
      rec.review_state ? h("span", { class: reviewed ? "rev on" : "rev" }, [(reviewed ? "●" : "○") + " " + rec.review_state]) : null,
      rec.status ? h("span", { class: "st" }, ["status " + rec.status]) : null,
    ]);
  }

  function lifecycleTable(rec) {
    const rows = (rec.lifecycle_rows && rec.lifecycle_rows.length) ? rec.lifecycle_rows : [
      { dimension: "bit", value: rec.bit || "live", meaning: "Canonical spec state" },
      { dimension: "acceptance", value: rec.acceptance || "accepted", meaning: "Acceptance state" },
      { dimension: "activation", value: rec.activation || "on", meaning: "Runtime activation state" },
    ];
    return h("div", { class: "lifecycle-box" + (rec.merged_dark ? " merged-dark" : "") }, [
      rec.merged_dark ? h("div", { class: "lc-dark-banner" }, [
        "Merged dark — spec is live while activation is off or acceptance is pending.",
      ]) : null,
      h("table", { class: "lifecycle-tbl" }, [
        h("thead", {}, [
          h("tr", {}, [
            h("th", {}, ["Dimension"]),
            h("th", {}, ["Value"]),
            h("th", {}, ["Meaning"]),
          ]),
        ]),
        h("tbody", {}, rows.map(function (row) {
          const dim = row.dimension || "";
          const val = row.value || "";
          return h("tr", {}, [
            h("td", { class: "mono lc-dim" }, [dim]),
            h("td", {}, [h("span", { class: "lc-pill " + lifecycleTone(dim, val) }, [val])]),
            h("td", { class: "lc-meaning" }, [row.meaning || ""]),
          ]);
        })),
      ]),
    ]);
  }

  function changeState(change) {
    if (!change) return "in-flight";
    const st = String(change.state || "").toLowerCase();
    if (st === "archived") return "archived";
    if (st === "in-flight" || st === "") return "in-flight";
    return "closed";
  }

  function changeStatus(change) {
    const bucket = changeState(change);
    const rawState = String((change && (change.status || change.state)) || bucket);
    const toneClass = bucket === "archived" ? "archived" : bucket === "in-flight" ? "inflight" : "closed";
    return h("div", { class: "statusline" }, [
      h("span", { class: "bit " + toneClass }, [rawState]),
      change.kind ? h("span", { class: "st" }, ["kind " + change.kind]) : null,
      change.opened ? h("span", { class: "st" }, ["opened " + change.opened]) : null,
      change.shipped_at ? h("span", { class: "st" }, ["shipped " + change.shipped_at]) : null,
    ]);
  }

  function breakable(text) {
    const frag = document.createDocumentFragment();
    String(text).split(/([._/])/).forEach(function (part) {
      if (!part) return;
      frag.append(document.createTextNode(part));
      if (part === "." || part === "_" || part === "/") frag.append(document.createElement("wbr"));
    });
    return frag;
  }

  function idLink(id) {
    if (!id) return document.createTextNode("");
    if (String(id).indexOf("change.") === 0 || (DATA.changes || []).some(function (c) { return c.id === id; })) {
      const slug = String(id).replace(/^change:/, "").replace(/^change\./, "");
      return h("a", { class: "mono inflight", href: href("change/" + slug) }, [breakable(slug)]);
    }
    const rec = record(id);
    const cls = "mono" + (rec && rec.bit === "inferred" ? " bit inferred" : "");
    return h("a", { class: cls, href: href("id/" + encodeURIComponent(id)) }, [breakable(id)]);
  }

  function glyph(name) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    if (name === "sun") {
      path.setAttribute("fill", "none");
      path.setAttribute("stroke", "currentColor");
      path.setAttribute("stroke-width", "1.75");
      path.setAttribute("stroke-linecap", "round");
      path.setAttribute("stroke-linejoin", "round");
      path.setAttribute("d", "M12 3v2.25M18.364 5.636l-1.591 1.591M21 12h-2.25M18.364 18.364l-1.591-1.591M12 18.75V21M7.227 16.773l-1.591 1.591M5.25 12H3M7.227 7.227 5.636 5.636M15.75 12a3.75 3.75 0 1 1-7.5 0 3.75 3.75 0 0 1 7.5 0z");
    } else {
      path.setAttribute("fill", "currentColor");
      path.setAttribute("d", "M21.75 15A9.75 9.75 0 0 1 9 2.25 7.5 7.5 0 1 0 21.75 15z");
    }
    svg.append(path);
    return svg;
  }

  function parseErrorBanner() {
    const errs = DATA.parse_errors || [];
    if (!errs.length) return null;
    const hasRecords = Object.keys(DATA.records || {}).length > 0;
    return h("div", { class: "parse-error-banner", role: "alert" }, [
      h("div", { class: "parse-error-head" }, [
        hasRecords
          ? "YAML parse error — showing last good snapshot (banner clears automatically once fixed)"
          : "YAML parse error — showing partial snapshot (banner clears automatically once fixed)",
      ]),
      h("ul", { class: "parse-error-list" }, errs.map(function (err) {
        return h("li", {}, [
          h("span", { class: "mono" }, [err.file || "specs"]),
          ": ",
          String(err.message || "syntax error"),
        ]);
      })),
    ]);
  }

  function copyTextToClipboard(text, btn, doneLabel) {
    const labelOk = doneLabel || "Copied";
    const restore = btn ? btn.textContent : "";
    function flash() {
      if (!btn) return;
      btn.textContent = labelOk;
      btn.classList.add("is-copied");
      setTimeout(function () {
        btn.textContent = restore;
        btn.classList.remove("is-copied");
      }, 1600);
    }
    function fallback() {
      try {
        const ta = document.createElement("textarea");
        ta.value = text;
        ta.setAttribute("readonly", "readonly");
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        ta.remove();
        flash();
      } catch (err) { /* ignore clipboard errors */ }
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(flash, fallback);
    } else {
      fallback();
    }
  }

  function isPublicWebOrigin() {
    const proto = String(location.protocol || "");
    if (proto !== "http:" && proto !== "https:") return false;
    const host = String(location.hostname || "").toLowerCase();
    return host !== "127.0.0.1" && host !== "localhost" && host !== "::1" && host !== "[::1]";
  }

  function createSpecPlaneLogoEl(size, dark) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 64 64");
    svg.setAttribute("width", String(size));
    svg.setAttribute("height", String(size));
    svg.setAttribute("aria-hidden", "true");
    const paths = [
      ["M10 14.2L27.67 4L54 4L54 14.2ZM54 49.8L36.33 60L10 60L10 49.8Z", dark ? "#F4F4F6" : "#141413"],
      ["M10 14.2L54 39.6L54 49.8L10 24.4Z", dark ? "#9CA0A8" : "#575653"],
      ["M36.33 14.2L54 14.2L54 24.4ZM27.67 49.8L10 49.8L10 39.6Z", dark ? "#3E424B" : "#A8A6A0"],
    ];
    paths.forEach(function (pair) {
      const p = document.createElementNS(ns, "path");
      p.setAttribute("d", pair[0]);
      p.setAttribute("fill", pair[1]);
      svg.appendChild(p);
    });
    return svg;
  }

  function appendSpecPlaneLogoSvg(parentSvg, x, y, size, dark) {
    const ns = "http://www.w3.org/2000/svg";
    const g = document.createElementNS(ns, "g");
    const s = size / 64;
    g.setAttribute("transform", "translate(" + x + "," + y + ") scale(" + s + ")");
    const paths = [
      ["M10 14.2L27.67 4L54 4L54 14.2ZM54 49.8L36.33 60L10 60L10 49.8Z", dark ? "#F4F4F6" : "#141413"],
      ["M10 14.2L54 39.6L54 49.8L10 24.4Z", dark ? "#9CA0A8" : "#575653"],
      ["M36.33 14.2L54 14.2L54 24.4ZM27.67 49.8L10 49.8L10 39.6Z", dark ? "#3E424B" : "#A8A6A0"],
    ];
    paths.forEach(function (pair) {
      const p = document.createElementNS(ns, "path");
      p.setAttribute("d", pair[0]);
      p.setAttribute("fill", pair[1]);
      g.appendChild(p);
    });
    parentSvg.appendChild(g);
  }

  function buildEmbedSnippet() {
    const hash = location.hash || "#live";
    const sp = new URLSearchParams(location.search || "");
    sp.set("embed", "1");
    const embedUrl = location.origin + location.pathname + "?" + sp.toString() + hash;
    const safeUrl = embedUrl.replace(/"/g, "&quot;");
    return '<iframe src="' + safeUrl + '" title="SpecPlane view" width="100%" height="680" style="border:1px solid #2b2d32;border-radius:10px;" loading="lazy"></iframe>';
  }

  function shell(route, body) {
    const embed = isEmbedMode(route);
    const omittedExport = Boolean(DATA.provenance && DATA.provenance.omitted_in_export);
    const lenses = [
      ["live", "Live"],
      ["changes", "Changes"],
      ["timeline", "Timeline"],
      ["decisions", "Decisions"],
      ["gaps", "Gaps"],
    ];
    if (!omittedExport) {
      lenses.push(["activity", "Activity"]);
    }
    const nav = h("nav", { class: "nav" }, lenses.map(function (pair) {
      return h("a", { href: href(pair[0]), class: route.kind === pair[0] || (pair[0] === "live" && route.kind === "id") || (pair[0] === "changes" && route.kind === "change") ? "on" : "" }, [pair[1]]);
    }));
    const chosen = document.documentElement.getAttribute("data-theme") || systemTheme();
    const isDark = chosen === "dark";
    const next = isDark ? "light" : "dark";
    const theme = h("button", {
      type: "button",
      class: "theme-btn",
      label: next === "dark" ? "Dark" : "Light",
      on: { click: function () { setTheme(next); rerender(false); } },
    }, [glyph(next === "dark" ? "moon" : "sun")]);
    const embedBtn = isPublicWebOrigin()
      ? h("button", {
        type: "button",
        class: "embed-copy-btn",
        title: "Copy embeddable iframe snippet for this view",
        on: { click: function (ev) {
          copyTextToClipboard(buildEmbedSnippet(), ev.currentTarget, "Copied embed");
        } },
      }, ["Copy embed"])
      : null;
    const ctx = DATA.context || {};
    const rootName = ctx.spec_root || "specs";
    const branch = ctx.branch || "";
    const wts = Array.isArray(ctx.worktrees) ? ctx.worktrees : [];
    const brs = Array.isArray(ctx.branches) ? ctx.branches : [];
    const showSwitcher = Boolean(ctx.live_server && !embed && (wts.length > 1 || brs.length > 0));
    let whereEl;
    if (showSwitcher) {
      const selectedVal = (ctx.mode === "snapshot" && ctx.ref)
        ? ("ref:" + ctx.ref)
        : ("wt:" + (ctx.worktree || (wts[0] && wts[0].id) || ""));
      const wtGroup = h("optgroup", { label: "Active worktrees (live)" }, wts.map(function (wt) {
        const val = "wt:" + wt.id;
        const openNote = wt.open_changes ? (" (" + wt.open_changes + " open)") : "";
        return h("option", {
          value: val,
          selected: val === selectedVal ? "selected" : null,
        }, [wt.name + " @ " + wt.branch + openNote]);
      }));
      const brGroup = brs.length
        ? h("optgroup", { label: "Other branches (read-only snapshot)" }, brs.map(function (br) {
          const val = "ref:" + br.name;
          return h("option", {
            value: val,
            selected: val === selectedVal ? "selected" : null,
          }, [br.name + " (snapshot @ " + br.short_sha + ")"]);
        }))
        : null;
      const selectEl = h("select", {
        class: "wt-select",
        "aria-label": "Switch worktree or branch",
        on: {
          change: function (ev) {
            const raw = String(ev.target.value || "");
            const cut = raw.indexOf(":");
            if (cut <= 0) return;
            switchTarget(raw.slice(0, cut), raw.slice(cut + 1));
          },
        },
      }, [wtGroup, brGroup].filter(Boolean));
      const modeEl = (ctx.mode === "snapshot" && ctx.short_sha)
        ? h("span", { class: "snap-badge" }, ["snapshot @ " + ctx.short_sha])
        : h("span", { class: "where-mode" }, ["· read-only"]);
      whereEl = h("div", { class: "where has-switcher" }, [selectEl, modeEl]);
    } else {
      const where = rootName + "/" + (branch ? " @ " + branch : "") + " · read-only";
      whereEl = h("div", { class: "where" }, [where]);
    }
    const systems = Object.keys(DATA.records || {}).filter(function (id) {
      return (DATA.records[id] || {}).level === "system";
    }).sort();
    const top = h("header", { class: "top" }, [
      h("div", { class: "brand" }, [
        "SpecPlane",
        ...systems.map(function (id) {
          return h("a", { class: "sys", href: href("id/" + encodeURIComponent(id)) }, [breakable(id)]);
        }),
      ]),
      nav,
      h("div", { class: "top-end" }, [
        whereEl,
        embedBtn,
        theme,
      ]),
    ]);
    const embedFooter = embed
      ? h("footer", { class: "embed-attribution" }, [
        createSpecPlaneLogoEl(15, isDark),
        "Built with ",
        h("a", { href: "https://specplane.dev", target: "_blank", rel: "noopener noreferrer" }, ["SpecPlane"]),
      ])
      : null;
    return h("div", { class: "shell" + (embed ? " embed-mode" : "") }, [
      top,
      embed ? null : honesty(route),
      companionStrip(route),
      h("main", { class: "page" }, [parseErrorBanner(), embed ? null : starAsk(), body]),
      embedFooter,
    ]);
  }

  let provWorktreeFilter = "all";
  let provChangeFilter = "all";

  function countAllOverlaps() {
    let total = 0;
    (DATA.changes || []).forEach(function (c) {
      if (c.state !== "in-flight") return;
      const ovs = (((c.intent_diff || {}).risks) || {}).blast_overlaps || [];
      total += ovs.length;
    });
    return total;
  }

  function formatProvSummaryText(ev) {
    const s = ev && ev.summary;
    if (!s || typeof s !== "object") return "";
    const parts = [];
    if (typeof s.passed === "number" || typeof s.failed === "number" || typeof s.not_run === "number") {
      parts.push((s.passed || 0) + " pass");
      if (s.failed) parts.push(s.failed + " fail");
      if (s.not_run) parts.push(s.not_run + " not_run");
    } else if (s.coverage) {
      parts.push("coverage: " + s.coverage);
      if (s.decision_required) parts.push("decision required");
    } else if (typeof s.errors === "number") {
      parts.push(s.errors + " err · " + (s.warnings || 0) + " warn");
    } else if (typeof s.overlap_count === "number" && s.overlap_count > 0) {
      parts.push(s.overlap_count + " overlap");
    } else if (s.dry_run) {
      parts.push("dry-run");
    }
    return parts.join(" · ");
  }

  function companionStrip(route) {
    const ctx = DATA.context || {};
    const prov = DATA.provenance || {};
    const events = prov.events || [];
    if (!ctx.watch || isEmbedMode(route) || prov.omitted_in_export || !events.length) {
      return null;
    }
    const latest = events[0];
    const okCls = latest.ok ? "lc-ok" : "lc-err";
    const statusText = latest.ok ? "ok" : ("exit " + (latest.exit_code != null ? latest.exit_code : 1));
    const where = [latest.worktree || "", latest.branch || ""].filter(Boolean).join(" @ ");
    const chSlug = latest.change_id || "";
    const chObj = chSlug ? changeById(chSlug) : null;
    const sumText = formatProvSummaryText(latest);
    const latestRun = events.find(function (ev) { return ev.verb === "run" && ev.summary; });
    const evChip = (!sumText && latestRun) ? formatProvSummaryText(latestRun) : sumText;
    const overlapCount = countAllOverlaps();

    return h("div", { class: "companion-strip", role: "status", "aria-live": "polite" }, [
      h("span", { class: "companion-dot", title: "Live SSE watch" }),
      h("span", { class: "companion-label mono" }, [latest.verb || "event"]),
      h("span", { class: "lc-pill " + okCls }, [statusText]),
      where ? h("span", { class: "companion-meta mono" }, [where]) : null,
      chSlug ? (
        chObj
          ? h("a", { class: "companion-chip mono", href: href("change/" + encodeURIComponent(chSlug)) }, [chSlug])
          : h("span", { class: "companion-meta mono" }, [chSlug])
      ) : null,
      evChip ? h("span", { class: "companion-meta mono" }, [evChip]) : null,
      overlapCount > 0 ? h("span", { class: "companion-overlap" }, ["⚠ " + overlapCount + " overlap" + (overlapCount === 1 ? "" : "s")]) : null,
      h("a", { class: "companion-link", href: href("activity") }, ["Provenance →"]),
    ]);
  }

  function provenanceTable(events) {
    if (!events.length) {
      return h("p", { class: "note" }, ["No matching provenance events recorded yet."]);
    }
    return h("div", { class: "prov-table-wrap" }, [
      h("table", { class: "index prov-table" }, [
        h("thead", {}, [
          h("tr", {}, [
            h("th", {}, ["Time"]),
            h("th", {}, ["Verb"]),
            h("th", {}, ["Status"]),
            h("th", {}, ["Caller"]),
            h("th", {}, ["Worktree / Branch"]),
            h("th", {}, ["Change"]),
            h("th", {}, ["Targets"]),
            h("th", {}, ["Summary"]),
          ]),
        ]),
        h("tbody", {}, events.map(function (ev) {
          const okCls = ev.ok ? "lc-ok" : "lc-err";
          const statusText = ev.ok ? "ok" : ("exit " + (ev.exit_code != null ? ev.exit_code : 1));
          const tsShort = String(ev.ts || "").replace("T", " ").replace("Z", "");
          const wtText = [ev.worktree || "", ev.branch || ""].filter(Boolean).join(" @ ");
          const chSlug = ev.change_id || "";
          const chObj = chSlug ? changeById(chSlug) : null;
          const targets = Array.isArray(ev.targets) ? ev.targets : [];
          const sumText = formatProvSummaryText(ev);
          return h("tr", {}, [
            h("td", { class: "mono quiet prov-time" }, [tsShort]),
            h("td", { class: "mono" }, [
              ev.verb || "",
              ev.scope === "ci" ? h("span", { class: "level-pill prov-scope" }, ["ci"]) : null,
            ]),
            h("td", {}, [h("span", { class: "lc-pill " + okCls }, [statusText])]),
            h("td", { class: "mono quiet" }, [ev.caller || ""]),
            h("td", { class: "mono quiet" }, [wtText]),
            h("td", { class: "mono" }, [
              chSlug
                ? (chObj ? h("a", { href: href("change/" + encodeURIComponent(chSlug)) }, [chSlug]) : chSlug)
                : "",
            ]),
            h("td", { class: "mono quiet prov-targets" }, [targets.slice(0, 3).join(", ") + (targets.length > 3 ? " +" + (targets.length - 3) : "")]),
            h("td", { class: "mono quiet" }, [sumText]),
          ]);
        })),
      ]),
    ]);
  }

  function provenanceSection() {
    const prov = DATA.provenance || {};
    if (prov.omitted_in_export || !prov.enabled) return null;
    const events = prov.events || [];
    const totalEvents = typeof prov.total_events === "number" ? prov.total_events : events.length;
    const sizeLabel = prov.size_label || "0 B";
    const overMilestone = !!prov.over_milestone;
    const worktreesSeen = [];
    const changesSeen = [];
    events.forEach(function (ev) {
      if (ev.worktree && worktreesSeen.indexOf(ev.worktree) < 0) worktreesSeen.push(ev.worktree);
      if (ev.change_id && changesSeen.indexOf(ev.change_id) < 0) changesSeen.push(ev.change_id);
    });
    worktreesSeen.sort();
    changesSeen.sort();

    if (provWorktreeFilter !== "all" && worktreesSeen.indexOf(provWorktreeFilter) < 0) {
      provWorktreeFilter = "all";
    }
    if (provChangeFilter !== "all" && changesSeen.indexOf(provChangeFilter) < 0) {
      provChangeFilter = "all";
    }

    const filtered = events.filter(function (ev) {
      if (provWorktreeFilter !== "all" && ev.worktree !== provWorktreeFilter) return false;
      if (provChangeFilter !== "all" && ev.change_id !== provChangeFilter) return false;
      return true;
    });

    const wtSelect = h("select", {
      class: "prov-select",
      "aria-label": "Filter provenance by worktree",
      on: {
        change: function (e) {
          provWorktreeFilter = e.target.value;
          rerender(false);
        },
      },
    }, [
      h("option", { value: "all", selected: provWorktreeFilter === "all" ? "selected" : null }, ["All worktrees"]),
      ...worktreesSeen.map(function (wt) {
        return h("option", { value: wt, selected: provWorktreeFilter === wt ? "selected" : null }, [wt]);
      }),
    ]);

    const chSelect = h("select", {
      class: "prov-select",
      "aria-label": "Filter provenance by change",
      on: {
        change: function (e) {
          provChangeFilter = e.target.value;
          rerender(false);
        },
      },
    }, [
      h("option", { value: "all", selected: provChangeFilter === "all" ? "selected" : null }, ["All changes"]),
      ...changesSeen.map(function (cid) {
        return h("option", { value: cid, selected: provChangeFilter === cid ? "selected" : null }, [cid]);
      }),
    ]);

    return h("section", { class: "prov-section" }, [
      h("div", { class: "prov-head" }, [
        h("div", {}, [
          h("h2", {}, ["Repo Provenance"]),
          h("p", { class: "note" }, [
            "Append-only .specplane/events.jsonl merged read-only across active git worktrees (latest " + events.length + " shown). Not included in Copy summary or static exports.",
          ]),
        ]),
        h("span", { class: "prov-size-pill mono" + (overMilestone ? " prov-size-warn" : "") }, [
          totalEvents.toLocaleString() + " events · " + sizeLabel,
        ]),
      ]),
      overMilestone ? h("div", { class: "risk-banner risk-warn prov-milestone-note" }, [
        h("span", { class: "risk-title" }, [
          "Provenance log has reached " + totalEvents.toLocaleString() + " events (" + sizeLabel + "). It is gitignored and safe to archive or truncate anytime.",
        ]),
      ]) : null,
      events.length ? h("div", { class: "prov-filters" }, [wtSelect, chSelect]) : null,
      events.length ? provenanceTable(filtered) : h("p", { class: "note" }, ["No repo-local provenance events recorded yet. Run retrieve, blast, check_sync, or run to populate."]),
    ]);
  }

  let trail = [];

  function noteVisit(id) {
    const at = trail.lastIndexOf(id);
    if (at === trail.length - 1) return;
    if (at >= 0) trail = trail.slice(0, at + 1);
    else trail.push(id);
  }

  function crumb(id) {
    return h("span", { class: "crumb" }, [
      h("span", { class: "sep" }, ["›"]),
      h("a", { class: "mono", href: href("id/" + encodeURIComponent(id)) }, [breakable(id)]),
    ]);
  }

  function honesty(route) {
    if (route.kind === "id") {
      const rec = record(route.arg);
      if (!rec) return null;
      noteVisit(rec.id);
      const back = trail.length > 1 ? trail[trail.length - 2] : "";
      return h("div", { class: "bar" }, [
        h("div", { class: "trail" }, [
          h("a", { href: back ? href("id/" + encodeURIComponent(back)) : href("live") }, [back ? "← Back" : "← Live"]),
          ...trail.slice(0, -1).map(crumb),
          crumb(rec.id),
        ]),
        h("div", { class: "pin" }, [[rec.id, rec.bit || "live", rec.review_state].filter(Boolean).join(" · ")]),
      ]);
    }
    if (route.kind === "change") {
      return h("div", { class: "bar" }, [
        h("div", { class: "trail" }, [
          h("a", { href: href("changes") }, ["← Changes"]),
          h("span", { class: "crumb" }, [h("span", { class: "sep" }, ["›"]), h("span", { class: "mono inflight" }, [breakable(route.arg)])]),
        ]),
        h("div", { class: "pin" }, ["change · " + route.arg + " · " + changeState(changeById(route.arg))]),
      ]);
    }
    if (route.kind === "live" || route.kind === "changes" || route.kind === "timeline" || route.kind === "decisions" || route.kind === "gaps" || route.kind === "activity") trail = [];
    return null;
  }

  function matchesRecordQuery(rec, rawQuery) {
    const q = String(rawQuery || "").trim().toLowerCase();
    if (!q) return true;
    const haystack = [
      rec.id || "",
      rec.name || "",
      rec.purpose || "",
      rec.path || "",
      rec.level || levelOf(rec.id),
      rec.type || "",
      (rec.tags || []).join(" "),
    ].join(" ").toLowerCase();
    return q.split(/\s+/).every(function (token) {
      return haystack.indexOf(token) >= 0;
    });
  }

  function liveIndex(route) {
    const bit = route.query.get("bit") || "live";
    const rawLevel = route.query.get("level") || "all";
    const validLevels = LEVEL_TABS.map(function (pair) { return pair[0]; });
    const level = validLevels.indexOf(rawLevel) >= 0 ? rawLevel : "all";
    const allRecs = Object.keys(DATA.records || {}).sort().map(function (id) { return DATA.records[id]; });

    const bitCounts = { live: 0, inferred: 0, replaced: 0 };
    const levelCounts = { all: 0, system: 0, capability: 0, container: 0, component: 0, foundation: 0 };
    allRecs.forEach(function (rec) {
      const b = rec.bit || "live";
      if (bitCounts[b] != null) bitCounts[b] += 1;
      if (b === bit) {
        levelCounts.all += 1;
        const lv = rec.level || levelOf(rec.id);
        if (levelCounts[lv] != null) levelCounts[lv] += 1;
      }
    });

    const rows = allRecs.filter(function (rec) {
      if ((rec.bit || "live") !== bit) return false;
      const lv = rec.level || levelOf(rec.id);
      if (level !== "all" && lv !== level) return false;
      return matchesRecordQuery(rec, findText);
    });

    const levelPills = h("div", { class: "seg level-tabs", role: "tablist", label: "5C level filter" }, LEVEL_TABS.map(function (pair) {
      const key = pair[0];
      const label = pair[1];
      return h("button", {
        type: "button",
        class: level === key ? "on" : "",
        on: { click: function () { go("live", { bit: bit, level: key }); } },
      }, [label + " ", h("span", { class: "count" }, [String(levelCounts[key] || 0)])]);
    }));

    const bitFilters = h("div", { class: "seg" }, ["live", "inferred", "replaced"].map(function (name) {
      return h("button", {
        type: "button",
        class: bit === name ? "on" : "",
        on: { click: function () { go("live", { bit: name, level: level }); } },
      }, [name[0].toUpperCase() + name.slice(1) + " ", h("span", { class: "count" }, [String(bitCounts[name])])]);
    }));

    const findWrap = h("div", { class: "search-wrap" }, [
      h("input", {
        id: "find",
        class: "find global-search",
        type: "search",
        placeholder: "Search specs by id, name, purpose, path, level, type, or tags",
        value: findText,
        on: { input: function (ev) { findText = ev.target.value; rerender(true); } },
      }),
      h("kbd", { class: "kbd-hint", label: "Press / to focus search" }, ["/"]),
    ]);

    const table = h("table", { class: "index live-index" }, [
      h("thead", {}, [h("tr", {}, [h("th", {}, ["id"]), h("th", {}, ["level"]), h("th", {}, ["purpose"]), h("th", {}, ["bit"]), h("th", {}, [""])])]),
      h("tbody", {}, rows.length ? rows.map(function (rec) {
        const n = (rec.in_flight || []).length;
        const lv = rec.level || levelOf(rec.id);
        return h("tr", { on: { click: function () { go("id/" + encodeURIComponent(rec.id)); } } }, [
          h("td", {}, [bitMark(rec.bit), " ", idLink(rec.id)]),
          h("td", {}, [h("span", { class: "level-pill" }, [lv || "spec"])]),
          h("td", {}, [rec.purpose || ""]),
          h("td", { class: "quiet" }, [(rec.bit || "live") + (rec.review_state ? " · " + rec.review_state : "")]),
          h("td", {}, [n ? h("a", {
            class: "inflight",
            href: href("change/" + rec.in_flight[0].id),
            on: { click: function (ev) { ev.stopPropagation(); } },
          }, [n === 1 ? "1 open change" : n + " open changes"]) : ""]),
        ]);
      }) : [
        h("tr", { class: "empty-row" }, [
          h("td", {}, ["No specs match the current filter."]),
        ]),
      ]),
    ]);
    const feet = {
      live: "In flight is not a filter: an id is in flight when an open change names it.",
      inferred: "Inferred ids were recovered from code. They are explorable and stay marked until promoted.",
      replaced: "Replaced ids stay so history resolves. They are not part of the live model.",
    };
    return h("section", {}, [
      h("div", { class: "lede" }, [
        h("h1", {}, ["Live"]),
        h("p", { class: "note" }, ["All 5C specs in the spec root. Filter by level or press / to search across id, name, purpose, path, level, type, and tags."]),
      ]),
      h("div", { class: "tools-stack" }, [
        h("div", { class: "tools" }, [levelPills, findWrap]),
        h("div", { class: "tools" }, [bitFilters, h("span", { class: "quiet" }, [plural(rows.length, "spec") + " shown"])]),
      ]),
      table,
      h("p", { class: "quiet" }, [feet[bit] || feet.live]),
    ]);
  }

  function sortIndicator(activeKey, key, dir) {
    if (activeKey !== key) return " ↕";
    return dir === "asc" ? " ↑" : " ↓";
  }

  function toggleChangeSort(key) {
    if (changeSortKey === key) {
      changeSortDir = changeSortDir === "desc" ? "asc" : "desc";
    } else {
      changeSortKey = key;
      changeSortDir = key === "date" ? "desc" : "asc";
    }
    rerender(false);
  }

  function compareChanges(a, b) {
    const dir = changeSortDir === "asc" ? 1 : -1;
    if (changeSortKey === "date") {
      const da = a.opened || "";
      const db = b.opened || "";
      if (da !== db) {
        if (!da) return 1;
        if (!db) return -1;
        return da < db ? -dir : dir;
      }
      return String(a.id || "").localeCompare(String(b.id || ""));
    }
    if (changeSortKey === "status") {
      const sa = String(a.status || changeState(a) || "").toLowerCase() + " " + String(a.kind || "").toLowerCase();
      const sb = String(b.status || changeState(b) || "").toLowerCase() + " " + String(b.kind || "").toLowerCase();
      if (sa !== sb) return sa.localeCompare(sb) * dir;
      return String(a.id || "").localeCompare(String(b.id || ""));
    }
    return String(a.id || "").localeCompare(String(b.id || "")) * dir;
  }

  function changesIndex(route) {
    const rawState = route.query.get("state") || "in-flight";
    const state = rawState === "archived" ? "archived" : rawState === "closed" ? "closed" : "in-flight";
    const q = findText.trim().toLowerCase();
    const counts = { "in-flight": 0, closed: 0, archived: 0 };
    const statusOptions = {};
    (DATA.changes || []).forEach(function (c) {
      const st = changeState(c);
      counts[st] = (counts[st] || 0) + 1;
      if (st === state) {
        const label = String(c.status || st).trim();
        if (label) statusOptions[label] = true;
        if (c.kind) statusOptions[c.kind] = true;
      }
    });
    const statusKeys = Object.keys(statusOptions).sort();
    if (changeStatusFilter !== "all" && statusKeys.indexOf(changeStatusFilter) < 0) {
      changeStatusFilter = "all";
    }
    const rows = (DATA.changes || []).filter(function (c) {
      if (changeState(c) !== state) return false;
      if (changeStatusFilter !== "all") {
        const st = String(c.status || changeState(c)).trim();
        if (st !== changeStatusFilter && String(c.kind || "").trim() !== changeStatusFilter) return false;
      }
      if (!q) return true;
      const hay = [
        c.id || "",
        c.why || "",
        c.kind || "",
        c.status || "",
        c.opened || "",
        (c.promise_ids || []).join(" "),
        c.decision && c.decision.summary ? c.decision.summary : "",
        c.deferred && c.deferred.reason ? c.deferred.reason : "",
      ].join(" ").toLowerCase();
      return hay.indexOf(q) >= 0;
    }).slice().sort(compareChanges);

    const bucketLabels = {
      "in-flight": "In-flight",
      closed: "Deferred / Closed",
      archived: "Archived",
    };
    const filters = h("div", { class: "seg" }, ["in-flight", "closed", "archived"].map(function (name) {
      return h("button", {
        type: "button",
        class: state === name ? "on" : "",
        on: { click: function () { go("changes", { state: name }); } },
      }, [bucketLabels[name] + " ", h("span", { class: "count" }, [String(counts[name] || 0)])]);
    }));

    const statusSelect = h("select", {
      class: "filter-select",
      label: "Filter by status or kind",
      on: { change: function (ev) { changeStatusFilter = ev.target.value; rerender(false); } },
    }, [
      h("option", { value: "all", selected: changeStatusFilter === "all" }, ["All statuses / kinds"]),
      ...statusKeys.map(function (key) {
        return h("option", { value: key, selected: changeStatusFilter === key }, [key]);
      }),
    ]);

    const feet = {
      "in-flight": "Open change folders. Nothing here is live until it is promoted.",
      closed: "Non-open packets in specs/changes/ (deferred, superseded, or failed). Not open work.",
      archived: "Archived folders stay so the decision can be read. They are not open work.",
    };
    return h("section", { class: "changes-index" }, [
      h("div", { class: "lede" }, [
        h("h1", {}, ["Changes"]),
        h("p", { class: "note" }, ["Change folders. In-flight is open work. Archived is a folder under specs/changes/_archive."]),
      ]),
      h("div", { class: "tools" }, [
        filters,
        h("div", { class: "tools-right" }, [
          statusSelect,
          h("input", {
            id: "find", class: "find", type: "search", placeholder: "Find by slug, why, promise, or status", value: findText,
            on: { input: function (ev) { findText = ev.target.value; rerender(true); } },
          }),
        ]),
      ]),
      h("table", { class: "index changes" }, [
        h("thead", {}, [
          h("tr", {}, [
            h("th", {}, [h("button", { type: "button", class: "sort-btn" + (changeSortKey === "id" ? " on" : ""), on: { click: function () { toggleChangeSort("id"); } } }, ["Change ID" + sortIndicator(changeSortKey, "id", changeSortDir)])]),
            h("th", {}, [h("button", { type: "button", class: "sort-btn" + (changeSortKey === "status" ? " on" : ""), on: { click: function () { toggleChangeSort("status"); } } }, ["Status" + sortIndicator(changeSortKey, "status", changeSortDir)])]),
            h("th", {}, ["Promises"]),
            h("th", {}, ["Sensors"]),
            h("th", {}, [h("button", { type: "button", class: "sort-btn" + (changeSortKey === "date" ? " on" : ""), on: { click: function () { toggleChangeSort("date"); } } }, ["Date" + sortIndicator(changeSortKey, "date", changeSortDir)])]),
          ]),
        ]),
        h("tbody", {}, rows.map(function (c) {
          const sensor = c.check_sync && c.check_sync.sensors === "declared"
            ? (c.check_sync.sensor_rows || []).length + " sensors declared · not run"
            : "No success sensor declared";
          const stLabel = [c.status && c.status !== changeState(c) ? c.status : "", c.kind || ""].filter(Boolean).join(" · ") || changeState(c);
          return h("tr", { on: { click: function () { go("change/" + c.id); } } }, [
            h("td", {}, [h("a", { class: "mono" + (changeState(c) === "archived" ? "" : " inflight"), href: href("change/" + c.id) }, [breakable(c.id)])]),
            h("td", { class: "quiet mono kind" }, [stLabel]),
            h("td", { class: "promises" }, (c.promise_ids || []).map(function (id) { return idLink(id); })),
            h("td", { class: "quiet" }, [sensor]),
            h("td", { class: "opened" }, [c.opened ? "Opened " + c.opened : ""]),
          ]);
        })),
      ]),
      h("p", { class: "quiet" }, [feet[state]]),
    ]);
  }

  function changeById(id) {
    return (DATA.changes || []).find(function (c) { return c.id === id; }) || null;
  }

  function copySummary(text) {
    function mark() {
      const note = document.getElementById("copied");
      if (note) note.textContent = "Copied.";
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(mark);
    }
  }

  var LATER = "This command exited nonzero, and a later run of the same command exited 0. That is the order of the exits.";
  var COMMANDS = {
    validate: {
      about: "Checks that spec names, links, and the changelog are structurally honest. That keeps later commands from trusting broken YAML.",
      ok: "Exit 0. No structural errors were found.",
      bad: "Exit was not 0. At least one structural error was found, such as a broken link, a bad name, or a missing changelog entry."
    },
    retrieve: {
      about: "Returns the live promise for one id, and keeps any open change apart from that promise. That is how you see what is live before you change it.",
      ok: "Exit 0. The id was found and the live graph was printed.",
      bad: "Exit was not 0. The id was unknown, so nothing was invented."
    },
    context: {
      about: "Prints the specification, the open change, the declared implementation, and the evidence for one id or one declared file. That keeps those four sources apart when someone asks how something works.",
      ok: "Exit 0. The four sources were printed, or the file was reported as unmapped.",
      bad: "Exit was not 0. The id was unknown."
    },
    blast: {
      about: "Computes which specs a change can affect, from the declared links. That shows the likely impact before you edit.",
      ok: "Exit 0. The affected set was printed.",
      bad: "Exit was not 0. The starting id was unknown, or the affected set could not be built."
    },
    impact: {
      about: "Explains the same affected set as system, product, quality, governance, and ownership. That gives five readings of one blast.",
      ok: "Exit 0. Those readings were printed.",
      bad: "Exit was not 0. The starting id was unknown, or the readings could not be built."
    },
    check_sync: {
      about: "Checks that changed specs are named by an open change. That keeps a merge from treating uncovered work as if the spec already covered it. It does not run the bound checks.",
      ok: "Exit 0. Every changed id was covered, or the only notes were Phase 1 warnings.",
      bad: "Exit was not 0. A changed id had no open change covering it, or an empty impact list failed the check."
    },
    reconcile: {
      about: "Compares files a component declares with the files that changed. That shows a missing declared path, or a changed file no component declares. The result is advisory.",
      ok: "Exit 0. The comparison was printed.",
      bad: "Exit was not 0. The comparison could not be printed."
    },
    list_gaps: {
      about: "Lists advisory gaps, such as a missing sensor or a Phase 1 spec with no relationships. That is a queue to look at. It does not fail the command.",
      ok: "Exit 0. The queue was printed.",
      bad: "Exit was not 0. The queue could not be printed."
    },
    run: {
      about: "Runs checks already bound on one change and records the exits. That tells you whether those checks passed. A pass does not mean the whole spec is satisfied.",
      ok: "Exit 0. Every bound check that ran exited 0, or nothing was bound to run.",
      bad: "Exit was not 0. A bound check failed, or the change could not be run."
    },
    promote: {
      about: "Drops the inferred mark on named ids and appends a changelog row. That is how those ids become live. It does not accept an open change folder, and it does not promote a whole inventory.",
      ok: "Exit 0. The named ids were promoted.",
      bad: "Exit was not 0. A named id could not be promoted."
    },
    init: {
      about: "Copies the kit into a product repo and creates empty specs folders. That is how a project starts SpecPlane without copying this product's specs.",
      ok: "Exit 0. The kit was copied.",
      bad: "Exit was not 0. The copy did not finish."
    },
    uninstall: {
      about: "Removes the kit copy from a product repo and leaves specs/ in place. That undoes init. It does not remove the specplane command from the machine.",
      ok: "Exit 0. The kit copy was removed, or there was nothing to remove.",
      bad: "Exit was not 0. The checkout was refused, or a file could not be removed."
    },
    view: {
      about: "Generates the local readout and serves it on 127.0.0.1. That is the page a person reads. The count is recorded when that process exits.",
      ok: "Exit 0. The server process ended with exit code 0.",
      bad: "Exit was not 0. The server process ended some other way, including being stopped."
    },
    mcp: {
      about: "Starts the stdio server for retrieve, blast, impact, check_sync, list_gaps, and run. That is how an agent host calls those commands. The count is recorded when that process exits.",
      ok: "Exit 0. The server process ended with exit code 0.",
      bad: "Exit was not 0. The server process ended some other way."
    },
    telemetry_status: {
      about: "Says whether the local command log is on. Nothing is uploaded.",
      ok: "Exit 0. The on or off state was printed.",
      bad: "Exit was not 0. The state could not be printed."
    },
    telemetry_show: {
      about: "Prints the local event file. Nothing is uploaded.",
      ok: "Exit 0. The local file was printed.",
      bad: "Exit was not 0. The local file could not be printed."
    },
    telemetry_enable: {
      about: "Turns the local command log on. Nothing is uploaded.",
      ok: "Exit 0. Recording was turned on.",
      bad: "Exit was not 0. Recording could not be turned on."
    },
    telemetry_disable: {
      about: "Turns the local command log off. Nothing is uploaded.",
      ok: "Exit 0. Recording was turned off.",
      bad: "Exit was not 0. Recording could not be turned off."
    },
    usage_status: {
      about: "Says whether the local command log is on. Nothing is uploaded.",
      ok: "Exit 0. The on or off state was printed.",
      bad: "Exit was not 0. The state could not be printed."
    },
    usage_show: {
      about: "Prints the local event file. Nothing is uploaded.",
      ok: "Exit 0. The local file was printed.",
      bad: "Exit was not 0. The local file could not be printed."
    },
    usage_enable: {
      about: "Turns the local command log on. Nothing is uploaded.",
      ok: "Exit 0. Recording was turned on.",
      bad: "Exit was not 0. Recording could not be turned on."
    },
    usage_disable: {
      about: "Turns the local command log off. Nothing is uploaded.",
      ok: "Exit 0. Recording was turned off.",
      bad: "Exit was not 0. Recording could not be turned off."
    },
    usage_report: {
      about: "Prints counts for the last 30 days. The printout has no installation id and no project id. Nothing is sent.",
      ok: "Exit 0. The counts were printed.",
      bad: "Exit was not 0. The counts could not be printed."
    },
    usage: {
      about: "Recorded when the CLI is started without a recognized command. That is the help path.",
      ok: "Exit 0. Help was printed.",
      bad: "Exit was not 0. The CLI was started with arguments it did not recognize."
    }
  };

  function helpButton(label, tip) {
    return h("button", { type: "button", class: "help", label: label }, [
      "?",
      h("span", { class: "tip", role: "tooltip" }, [tip]),
    ]);
  }

  function activityTable(lines) {
    var byName = {};
    var order = [];
    var caller = "";
    lines.forEach(function (line) {
      var later = line.match(/^(\S+) nonzero, then later ok · (\d+)$/);
      if (later) {
        if (!byName[later[1]]) {
          byName[later[1]] = { name: later[1], ok: "0", bad: "0", later: "0" };
          order.push(later[1]);
        }
        byName[later[1]].later = later[2];
        return;
      }
      if (line.indexOf("caller · ") === 0) {
        caller = line.slice("caller · ".length);
        return;
      }
      var row = line.match(/^(\S+) (\d+) · (\d+) ok(?: · (\d+) nonzero)?$/);
      if (!row) return;
      byName[row[1]] = {
        name: row[1],
        ok: row[3],
        bad: row[4] || "0",
        later: (byName[row[1]] && byName[row[1]].later) || "0",
      };
      if (order.indexOf(row[1]) < 0) order.push(row[1]);
    });
    var body = order.map(function (name) {
      var row = byName[name];
      var info = COMMANDS[name] || {
        about: "A local command count.",
        ok: "Exit 0.",
        bad: "Exit was not 0.",
      };
      return h("tr", {}, [
        h("td", { class: "mono" }, [name]),
        h("td", { class: "about" }, [info.about]),
        h("td", { class: "count" }, [
          row.ok,
          helpButton("What ok means", info.ok),
        ]),
        row.bad === "0"
          ? h("td", { class: "count quiet" }, ["—"])
          : h("td", { class: "count" }, [
            row.bad,
            helpButton("What a nonzero exit means", info.bad),
          ]),
        row.later === "0"
          ? h("td", { class: "count quiet" }, ["—"])
          : h("td", { class: "count" }, [
            row.later,
            helpButton("What this sequence means", LATER),
          ]),
      ]);
    });
    var table = h("table", { class: "index activity" }, [
      h("thead", {}, [
        h("tr", {}, [
          h("th", {}, ["Command"]),
          h("th", {}, ["What it does"]),
          h("th", {}, ["OK"]),
          h("th", {}, ["Nonzero"]),
          h("th", {}, ["Later ok"]),
        ]),
      ]),
      h("tbody", {}, body),
    ]);
    if (!caller) return table;
    return h("div", { class: "activity-block" }, [
      table,
      h("p", { class: "callers" }, [
        "Started as  ",
        caller,
        helpButton(
          "What these names mean",
          "agent_skill (or a tool-specific label like cursor_skill) means a skill set SPECPLANE_CALLER when it ran the CLI. unattributed means that variable was not set. That is normal. It is not a failed check."
        ),
      ]),
    ]);
  }

  function starAsk() {
    const activity = DATA.activity || {};
    if (!activity.star) return null;
    return h("div", { class: "star-ask" }, [
      h("p", {}, ["You have used SpecPlane on this project for a couple of days."]),
      h("a", {
        href: activity.star_url || "https://github.com/gauravbaruah/SpecPlane",
        target: "_blank",
        rel: "noreferrer",
      }, ["Star SpecPlane on GitHub"]),
    ]);
  }

  function shareAsk(activity) {
    if (!activity.remind) return null;
    return h("div", { class: "share-ask" }, [
      h("p", {}, ["These counts are for this project on this machine. Copy the summary and paste it on a new GitHub issue if you want SpecPlane's developers to see it."]),
      h("a", {
        href: activity.issue_url || "https://github.com/gauravbaruah/SpecPlane/issues/new",
        target: "_blank",
        rel: "noreferrer",
      }, ["Open a GitHub issue"]),
    ]);
  }

  function activityIndex() {
    const activity = DATA.activity || {};
    const lines = activity.lines || [];
    const text = activity.text || lines.join("\n");
    const notice = lines.length === 1 ? lines[0] : "";
    const showTable = notice !== "No local events in the last 30 days."
      && notice !== "No local events for this project in the last 30 days."
      && notice !== "Local command events are off."
      && notice !== "Local command events are omitted from static exports.";
    return h("section", { class: "activity-index" }, [
      h("div", { class: "lede" }, [
        h("h1", {}, ["Activity"]),
        h("p", { class: "note" }, ["This project on this machine, last 30 days. Nothing here is uploaded."]),
      ]),
      shareAsk(activity),
      h("div", { class: "tools" }, [
        h("button", {
          type: "button",
          class: "copy-btn",
          on: { click: function () { copySummary(text); } },
        }, ["Copy summary"]),
        h("span", { id: "copied", class: "quiet" }, [""]),
      ]),
      showTable ? activityTable(lines) : h("p", { class: "note" }, [notice]),
      provenanceSection(),
    ]);
  }

  function gapsIndex() {
    const gaps = DATA.gaps || {};
    return h("section", { class: "gaps-index" }, [
      h("div", { class: "lede" }, [
        h("h1", {}, ["Gaps"]),
        h("p", { class: "note" }, ["Where SpecPlane knows its model is incomplete. Advisory: nothing here is an error, and nothing here has been filled in for you."]),
      ]),
      ...GAPS.map(function (bucket) {
        const ids = gaps[bucket[0]] || [];
        return h("div", { class: "bucket" }, [
          h("div", { class: "bucket-head" }, [
            h("h2", {}, [bucket[1]]),
            h("span", { class: "bucket-key" }, [bucket[0] + " · " + ids.length]),
          ]),
          h("p", { class: "meaning" }, [bucket[2]]),
          ids.length ? h("table", { class: "index gaps" }, [
            h("tbody", {}, ids.map(function (entry) {
              if (entry && typeof entry === "object") {
                const slug = entry.change || "";
                const reasons = (entry.stale_reasons || []).join(", ") || "stale";
                const runTag = entry.latest_run_id ? "run " + entry.latest_run_id : "stale evidence";
                return h("tr", {
                  on: { click: function () { if (slug) go("change/" + slug); } },
                }, [
                  h("td", {}, [h("span", { class: "idcell" }, [bitMark("inflight"), idLink(slug)])]),
                  h("td", {}, [reasons]),
                  h("td", { class: "gap-bit inflight" }, [runTag]),
                ]);
              }
              const id = entry;
              const change = changeById(id);
              const rec = change ? null : record(id);
              const purpose = change ? (change.why || "") : (rec && rec.purpose) || "";
              const bit = change
                ? "in-flight" + (change.kind ? " · " + change.kind : "")
                : rec && rec.bit === "inferred" ? "inferred · not live" : (rec && rec.bit) || "";
              return h("tr", {
                on: { click: function () { go(change ? "change/" + id : "id/" + encodeURIComponent(id)); } },
              }, [
                h("td", {}, [h("span", { class: "idcell" }, [bitMark(change ? "inflight" : rec && rec.bit), idLink(id)])]),
                h("td", {}, [purpose]),
                h("td", { class: "gap-bit" + (change ? " inflight" : rec && rec.bit === "inferred" ? " bit inferred" : rec && rec.bit === "replaced" ? " replaced" : "") }, [bit]),
              ]);
            })),
          ]) : h("div", { class: "gap-empty" }, ["(none)"]),
        ]);
      }),
    ]);
  }

  function recordPage(route) {
    const rec = record(route.arg);
    if (!rec) return h("p", {}, ["Not in this spec root: ", route.arg]);
    const graph = (DATA.impacts || {})[rec.id];
    const projections = rec.projections || ["map"];
    const rawProj = route.query.get("proj") || route.query.get("tab") || "";
    const proj = projections.indexOf(rawProj) >= 0 ? rawProj : projections[0];
    const node = route.query.get("node") || "";
    const persp = route.query.get("persp") || "system";
    return h("div", { class: "split" }, [
      h("div", { class: "copy" }, [
        h("div", { class: "identity" }, [
          h("div", { class: "eyebrow" }, [rec.level || "record"]),
          h("div", { class: "row" }, [bitMark(rec.bit), h("span", { class: rec.bit === "replaced" ? "id-title replaced" : "id-title" }, [breakable(rec.id)])]),
          recordStatus(rec),
          rec.path ? h("div", { class: "quiet mono" }, [breakable(rec.path)]) : null,
        ]),
        lifecycleTable(rec),
        h("div", { class: "promise" }, [
          h("div", { class: "kicker" }, ["Promise"]),
          h("p", { class: "purpose" }, [rec.purpose || (rec.bit === "inferred" ? "retrieve returns no live slice for an inferred id." : "")]),
        ]),
        flight(rec),
        definition(rec, graph),
        promiseTrace(rec),
        realization(rec, graph),
        questions(rec, graph),
        sourceHistory(rec),
      ]),
      h("div", { class: "stage" }, [
        switcher(projections, proj, function (name) { go("id/" + encodeURIComponent(rec.id), { proj: name }); }),
        proj === "blast" ? perspectiveRow(persp, function (name) {
          go("id/" + encodeURIComponent(rec.id), { proj: "blast", persp: name, node: node });
        }) : null,
        drawProjection(rec, graph, proj, node, persp, function (id) {
          const query = { proj: proj, persp: persp, node: id };
          const dg = route.query.get("dg");
          if (dg) query.dg = dg;
          go("id/" + encodeURIComponent(rec.id), query);
        }),
      ]),
    ]);
  }

  function flight(rec) {
    if (!rec.in_flight || !rec.in_flight.length) return null;
    return h("div", { class: "strips" }, rec.in_flight.map(function (c) {
      return h("div", { class: "strip" }, [
        h("div", {}, [h("span", { class: "acc-sub" }, ["In flight"]), " ", idLink(c.id), c.kind ? h("span", { class: "quiet" }, [" " + c.kind]) : ""]),
        c.why ? h("div", {}, [c.why]) : null,
        h("a", { href: href("change/" + c.id) }, ["Open change →"]),
      ]);
    }));
  }

  function plural(n, one, many) {
    return n + " " + (n === 1 ? one : (many || one + "s"));
  }

  function section(key, title, sub, summary, body, startOpen) {
    if (openSections[key] == null) openSections[key] = !!startOpen;
    const open = !!openSections[key];
    return h("div", { class: "acc" }, [
      h("button", { class: "acc-head", type: "button", on: { click: function () { openSections[key] = !open; rerender(false); } } }, [
        h("span", { class: "acc-text" }, [
          h("span", {}, [h("span", { class: "acc-title" }, [title + " "]), h("span", { class: "acc-sub" }, [sub])]),
          summary ? h("span", { class: "acc-sum" }, [summary]) : null,
        ]),
        h("span", { class: "acc-chev" }, [open ? "Close ↑" : "Open ↓"]),
      ]),
      open ? h("div", { class: "acc-body" }, body) : null,
    ]);
  }

  function productItems(graph, id) {
    if (!graph) return [];
    const items = ((graph.perspectives || {}).product || {}).items || [];
    return items.filter(function (item) { return item.subject === id; });
  }

  function block(label, src, rows) {
    const body = (rows || []).filter(Boolean);
    if (!body.length) return null;
    return h("div", { class: "blk" }, [
      h("div", { class: "blk-head" }, [
        h("span", { class: "blk-label" }, [label]),
        src ? h("span", { class: "blk-src" }, [src]) : null,
      ]),
      ...body,
    ]);
  }

  function textRow(text) {
    if (!text) return null;
    return h("div", { class: "item" }, [String(text)]);
  }

  function kvLines(pairs) {
    return (pairs || []).filter(function (pair) { return pair && pair[1]; }).map(function (pair) {
      return h("div", { class: "kv-line" }, [
        h("span", { class: "kv-k" }, [pair[0]]),
        h("span", { class: "kv-v" }, [pair[1] instanceof Node ? pair[1] : String(pair[1])]),
      ]);
    });
  }

  function kvRow(pairs) {
    const lines = kvLines(pairs);
    if (!lines.length) return null;
    return h("div", { class: "item" }, lines);
  }

  function idListRow(label, ids) {
    if (!ids.length) return null;
    return h("div", { class: "item" }, [
      h("div", { class: "kv-k" }, [label]),
      h("div", { class: "ids" }, ids.map(idLink)),
    ]);
  }

  function sourceKey(item) {
    const source = item.source || "";
    const cut = source.lastIndexOf(".");
    return cut >= 0 ? source.slice(cut + 1) : source;
  }

  function fieldValue(item) {
    const detail = String(item.detail || "");
    const prefix = sourceKey(item) + ": ";
    return detail.indexOf(prefix) === 0 ? detail.slice(prefix.length) : detail;
  }

  function splitOnce(text) {
    const raw = String(text || "");
    const cut = raw.indexOf(": ");
    if (cut < 0) return ["", raw];
    return [raw.slice(0, cut), raw.slice(cut + 2)];
  }

  function ofKind(items, kinds) {
    return items.filter(function (item) { return kinds.indexOf(item.kind) >= 0; });
  }

  function flowRow(item) {
    const pairs = [];
    if (item.kinds && item.kinds.length) pairs.push(["kinds", item.kinds.join(", ")]);
    if (item.stages && item.stages.length) pairs.push(["stages", item.stages.join(" → ")]);
    const outcomes = item.outcomes || {};
    Object.keys(outcomes).forEach(function (key) {
      const texts = outcomes[key];
      if (texts && texts.length) pairs.push([key, texts.join("; ")]);
    });
    return h("div", { class: "item" }, [
      item.flow_id ? h("div", { class: "row-id" }, [item.flow_id]) : null,
      item.goal ? h("div", {}, [item.goal]) : (!item.flow_id ? String(item.detail || "") : null),
      ...kvLines(pairs),
    ]);
  }

  function definitionSummary(duties, flows, constraints, success, road) {
    const parts = [];
    if (duties.length) parts.push(plural(duties.length, "responsibility", "responsibilities"));
    if (flows.length) parts.push(plural(flows.length, "flow"));
    if (constraints.length) {
      const klass = constraints.filter(function (item) { return sourceKey(item) === "data_classification"; })[0];
      parts.push(klass ? "constraints (" + fieldValue(klass) + ")" : "constraints");
    }
    const primary = success.filter(function (item) { return item.kind === "success_metric"; })[0];
    if (primary && primary.detail) parts.push("target: " + primary.detail);
    const roadItem = road.filter(function (item) { return item.kind === "roadmap"; })[0];
    if (roadItem) {
      const detail = String(roadItem.detail || "");
      const phase = ((detail.match(/phase=(.*?)(?: priority=|$)/) || [])[1] || "").trim();
      const priority = ((detail.match(/priority=(.*)$/) || [])[1] || "").trim();
      const bit = [phase, priority].filter(Boolean).join(" ");
      if (bit) parts.push(bit);
    }
    return parts.join(" · ");
  }

  function definition(rec, graph) {
    const items = productItems(graph, rec.id);
    const duties = (rec.responsibilities && rec.responsibilities.length)
      ? rec.responsibilities.slice()
      : ofKind(items, ["responsibility"]).map(function (item) { return item.detail; });
    const flows = ofKind(items, ["flow"]);
    const business = ofKind(items, ["business_value"]);
    const constraints = ofKind(items, ["constraint"]);
    const success = ofKind(items, ["success_metric", "success_target", "success_metric_source"]);
    const events = ofKind(items, ["analytics_event"]);
    const road = ofKind(items, ["roadmap", "roadmap_dependency", "roadmap_enables"]);
    const refs = ofKind(items, ["flow_ref"]);
    const blocks = [
      duties.length ? block("Responsibilities", "responsibilities", duties.map(textRow)) : null,
      flows.length ? block("Flows", "flows", flows.map(flowRow)) : null,
      business.length ? block("Business value", "business_value", [kvRow(business.map(function (item) {
        const key = sourceKey(item);
        const labels = { user_outcome: "user_outcome", objective: "objective", revenue_dependency: "revenue", strategic_priority: "priority" };
        return [labels[key] || key, fieldValue(item)];
      }))]) : null,
      constraints.length ? block("Constraints", "constraints", [kvRow(constraints.map(function (item) {
        const key = sourceKey(item);
        return [key === "data_classification" ? "classification" : key, fieldValue(item)];
      }))]) : null,
      success.length ? block("Success", "success_metrics", [kvRow(success.map(function (item) {
        if (item.kind === "success_metric") return ["primary", item.detail || ""];
        const parts = splitOnce(item.detail);
        const name = parts[0] || (item.kind === "success_metric_source" ? "derived_from" : "target");
        return [item.kind === "success_metric_source" ? name + " from" : name, parts[1] || item.detail || ""];
      }))]) : null,
      events.length ? block("Analytics events", "analytics_events", events.map(function (item) { return textRow(item.detail); })) : null,
      road.length ? block("Roadmap", "roadmap", roadmapRows(road)) : null,
      refs.length ? block("Flow slice", "planning.user_flows", refs.map(function (item) {
        return kvRow([["flow_ref", item.detail || ""]]);
      })) : null,
    ].filter(Boolean);
    if (!blocks.length) return null;
    return section("def:" + rec.id, "Definition", "what is promised", definitionSummary(duties, flows, constraints, success, road), blocks);
  }

  function roadmapRows(items) {
    const rows = [];
    ofKind(items, ["roadmap"]).forEach(function (item) {
      const detail = String(item.detail || "");
      const phase = ((detail.match(/phase=(.*?)(?: priority=|$)/) || [])[1] || "").trim();
      const priority = ((detail.match(/priority=(.*)$/) || [])[1] || "").trim();
      rows.push(kvRow([["phase", phase], ["priority", priority]]));
    });
    [["depends_on", "roadmap_dependency"], ["enables", "roadmap_enables"]].forEach(function (pair) {
      const ids = ofKind(items, [pair[1]]).map(function (item) { return item.related_id || item.detail; }).filter(Boolean);
      if (ids.length) rows.push(idListRow(pair[0], ids));
    });
    return rows;
  }

  function checkGroup(item) {
    if (item.kind === "acceptance_criterion") return ["Acceptance criteria", "validation.acceptance_criteria"];
    if (item.kind === "edge_case" || item.kind === "readiness") return ["Edge cases & readiness", "validation"];
    if (item.kind === "test_strategy") return ["Test strategy", "validation.test_strategy"];
    if (item.kind === "apis" || item.kind === "events" || item.kind === "states") return ["Contracts", "contracts"];
    if (item.strategy || item.rollback_trigger || item.source === "rollout") return ["Rollout", "rollout"];
    return ["Observability", "observability"];
  }

  function checkRow(item) {
    if (item.strategy || item.rollback_trigger) return kvRow([["strategy", item.strategy || ""], ["rollback", item.rollback_trigger || ""]]);
    if (item.kind === "test_strategy" && item.name) return kvRow([[item.name, item.detail || ""]]);
    if (item.kind === "apis" || item.kind === "events" || item.kind === "states") return kvRow([[item.kind, item.detail || ""]]);
    return textRow(item.detail || item.kind || "");
  }

  function realization(rec, graph) {
    const realized = (rec.links || []).filter(function (link) { return link.rel === "realized_by"; }).map(function (link) { return link.id; });
    const quality = graph ? (graph.perspectives || {}).quality || {} : {};
    const own = rec.level !== "capability";
    const rows = [];
    ["criteria", "verification", "contracts", "sensors", "rollout"].forEach(function (key) {
      (quality[key] || []).forEach(function (item) {
        if (item.kind === "data_models") return;
        const subject = item.subject || "";
        if (own ? subject === rec.id : realized.indexOf(subject) >= 0) rows.push(item);
      });
    });
    if (!realized.length && !rows.length) {
      if (rec.level === "capability" && rec.bit !== "inferred") {
        return h("p", { class: "note" }, ["Nothing realizes this yet. realized_by is added by engineering when work is planned; that is normal for a planned capability."]);
      }
      return null;
    }
    const containers = realized.filter(function (id) { return levelOf(id) === "container"; });
    const components = realized.filter(function (id) { return levelOf(id) !== "container"; });
    const blocks = [
      block("Realized by", "realized_by", [
        idListRow("containers", containers),
        idListRow("components", components),
      ]),
    ];
    const order = ["Contracts", "Acceptance criteria", "Edge cases & readiness", "Test strategy", "Observability", "Rollout"];
    const buckets = {};
    rows.forEach(function (item) {
      const grouped = checkGroup(item);
      const subject = item.subject || rec.id;
      buckets[subject] = buckets[subject] || {};
      const slot = buckets[subject][grouped[0]] || { src: grouped[1], rows: [] };
      slot.rows.push(checkRow(item));
      buckets[subject][grouped[0]] = slot;
    });
    const subjects = realized.filter(function (id) { return buckets[id]; });
    Object.keys(buckets).forEach(function (id) {
      if (subjects.indexOf(id) < 0) subjects.push(id);
    });
    subjects.forEach(function (subject) {
      order.forEach(function (label) {
        const slot = buckets[subject][label];
        if (!slot) return;
        blocks.push(block(label, subject + " · " + slot.src, slot.rows));
      });
    });
    const present = blocks.filter(Boolean);
    const acceptance = rows.filter(function (item) { return item.kind === "acceptance_criterion"; }).length;
    const slos = rows.filter(function (item) { return item.kind === "slos"; }).length;
    const strategy = (rows.filter(function (item) { return item.strategy; })[0] || {}).strategy;
    const summary = [
      containers.length ? plural(containers.length, "container") : "",
      components.length ? plural(components.length, "component") : "",
      acceptance ? plural(acceptance, "acceptance criterion", "acceptance criteria") : "",
      slos ? plural(slos, "SLO") : "",
      strategy ? strategy + " rollout" : "",
    ].filter(Boolean).join(" · ");
    return section("real:" + rec.id, "Realization", "how it is built and checked", summary, present);
  }

  function questions(rec, graph) {
    const items = productItems(graph, rec.id).filter(function (item) { return item.kind === "open_question"; });
    if (!items.length) return null;
    return section("ask:" + rec.id, "Open questions", "declared unknowns", plural(items.length, "question"), items.map(itemRow));
  }

  function traceStep(label, src, gap, items) {
    return h("div", { class: "trace-step" }, [
      h("div", { class: "trace-label" }, [label]),
      h("div", { class: gap ? "trace-box gap" : "trace-box" }, [
        h("div", { class: "trace-src" }, [src]),
        h("div", { class: "trace-items" }, items),
      ]),
    ]);
  }

  function checkText(measured) {
    const checks = measured.checks || {};
    if (checks.missing) return measured.emitted_by + " is not in this spec root.";
    if (!checks.declared) return measured.emitted_by + ": no validation declared";
    const parts = [];
    if (checks.acceptance) parts.push(plural(checks.acceptance, "acceptance criterion", "acceptance criteria"));
    if (checks.strategies && checks.strategies.length) parts.push(checks.strategies.join(", ") + " tests declared");
    return measured.emitted_by + ": " + parts.join("; ");
  }

  function promiseTrace(rec) {
    const trace = rec.trace || {};
    const targets = trace.targets || [];
    const sensors = trace.sensors || [];
    if (!targets.length && !sensors.length) return null;
    let missing = 0;
    const traced = targets.some(function (target) { return (target.measured_by || []).length; });
    const rows = targets.map(function (target) {
      const measured = target.measured_by || [];
      const steps = [traceStep("Target", "success_metrics.targets", false, [
        h("span", { class: "row-id" }, [target.name]),
        h("span", {}, [" " + target.value]),
      ])];
      if (!measured.length) return h("div", { class: "trace" }, steps);
      const orphans = measured.filter(function (item) { return !item.emitted_by; });
      missing += orphans.length;
      steps.push(traceStep("Measured by", "success_metrics.derived_from", false, measured.map(function (item) {
        return h("span", { class: "row-id" }, [item.name]);
      })));
      steps.push(traceStep("Emitted by", "analytics_events.emitted_by", orphans.length > 0, measured.map(function (item) {
        return item.emitted_by
          ? idLink(item.emitted_by)
          : h("span", { class: "note" }, [item.name + " has no emitted_by. Nothing in the model produces it."]);
      })));
      const linked = measured.filter(function (item) { return item.emitted_by; });
      steps.push(traceStep("Checked by", "component validation", !linked.length, linked.length
        ? linked.map(function (item) { return h("span", {}, [checkText(item)]); })
        : [h("span", { class: "note" }, ["Not connected in the model."])]));
      return h("div", { class: "trace" }, steps);
    });
    if (targets.length && !traced) {
      rows.push(h("p", { class: "note" }, ["derived_from is not represented, so these targets are not traced to an event."]));
    }
    sensors.forEach(function (sensor) {
      rows.push(h("div", { class: "trace-sensor" }, [
        h("div", { class: "trace-src" }, ["open change sensor on this promise · " + sensor.change + " · success.yaml"]),
        h("div", {}, [sensor.must]),
        h("div", { class: "trace-src" }, ["declared · not executed"]),
      ]));
    });
    const summary = [
      targets.length ? plural(targets.length, "target") + (traced ? " traced through events to components" : "") : "",
      missing ? plural(missing, "event") + " with no emitter" : "",
      sensors.length ? plural(sensors.length, "open-change sensor") + ", not run" : "",
    ].filter(Boolean).join(" · ");
    return section("trace:" + rec.id, "Promise → realization", "how success is judged and checked", summary, rows);
  }

  function toggleHistorySort(key) {
    if (historySortKey === key) {
      historySortDir = historySortDir === "desc" ? "asc" : "desc";
    } else {
      historySortKey = key;
      historySortDir = key === "date" ? "desc" : "asc";
    }
    rerender(false);
  }

  function compareHistory(a, b) {
    const dir = historySortDir === "asc" ? 1 : -1;
    if (historySortKey === "date") {
      const da = a.date || "";
      const db = b.date || "";
      if (da !== db) {
        if (!da) return 1;
        if (!db) return -1;
        return da < db ? -dir : dir;
      }
    }
    return String(a.summary || "").localeCompare(String(b.summary || "")) * dir;
  }

  function changelogTable(entries) {
    const q = historyFilterText.trim().toLowerCase();
    const filtered = entries.filter(function (entry) {
      if (!q) return true;
      const hay = [entry.date || "", entry.summary || "", entry.author || ""].join(" ").toLowerCase();
      return hay.indexOf(q) >= 0;
    }).slice().sort(compareHistory);
    return h("div", { class: "history-table-wrap" }, [
      entries.length > 1 ? h("input", {
        id: "history-find",
        class: "find history-find",
        type: "search",
        placeholder: "Filter changelog by date, author, or summary",
        value: historyFilterText,
        on: { input: function (ev) { historyFilterText = ev.target.value; rerender(false); } },
      }) : null,
      h("table", { class: "lifecycle-tbl history-tbl" }, [
        h("thead", {}, [
          h("tr", {}, [
            h("th", {}, [h("button", { type: "button", class: "sort-btn" + (historySortKey === "date" ? " on" : ""), on: { click: function () { toggleHistorySort("date"); } } }, ["Date" + sortIndicator(historySortKey, "date", historySortDir)])]),
            h("th", {}, [h("button", { type: "button", class: "sort-btn" + (historySortKey === "summary" ? " on" : ""), on: { click: function () { toggleHistorySort("summary"); } } }, ["Summary" + sortIndicator(historySortKey, "summary", historySortDir)])]),
          ]),
        ]),
        h("tbody", {}, filtered.map(function (entry) {
          const text = (entry.summary || "") + (entry.breaking ? " · breaking" : "");
          return h("tr", {}, [
            h("td", { class: "mono lc-dim" }, [entry.date || "undated"]),
            h("td", { class: "lc-meaning" }, [text]),
          ]);
        })),
      ]),
    ]);
  }

  function sourceHistory(rec) {
    const history = rec.history || {};
    const changelog = history.changelog || [];
    const refs = history.refs || [];
    const paths = history.realization_paths || [];
    const meta = [
      ["version", history.version],
      ["introduced_in", history.introduced_in],
      ["last_updated", history.last_updated],
      ["owner", history.owner],
    ];
    if (!rec.path && !meta.some(function (pair) { return pair[1]; }) && !changelog.length && !refs.length && !paths.length) return null;
    const fileRows = [];
    if (rec.path) fileRows.push(h("div", { class: "item" }, [breakable(rec.path)]));
    if (meta.some(function (pair) { return pair[1]; })) fileRows.push(kvRow(meta));
    if (paths.length) fileRows.push(kvRow([["realization.paths", paths.join(", ")]]));
    const blocks = [
      fileRows.length ? block("File", "the repository is the source", fileRows) : null,
      changelog.length ? block("Changelog", "changelog", [changelogTable(changelog)]) : null,
      refs.length ? block("Refs", "refs", refs.map(function (ref) {
        const label = [ref.title, ref.type ? "(" + ref.type + ")" : ""].filter(Boolean).join(" ");
        return kvRow([[ref.id || ref.path || ref.url || "ref", label || ref.path || ref.url || ""]]);
      })) : null,
    ].filter(Boolean);
    const summary = [rec.path, history.version ? "v" + history.version : ""].filter(Boolean).join(" · ");
    return section("src:" + rec.id, "Source & history", "why SpecPlane says this", summary, blocks);
  }

  function itemRow(item) {
    return h("div", { class: "item" }, [
      item.detail || item.goal || item.kind || "",
      h("div", { class: "src" }, [(item.subject ? item.subject + " · " : "") + (item.source || "")]),
    ]);
  }

  function switcher(names, current, onclick) {
    return h("div", { class: "tabs seg" }, names.map(function (name) {
      return h("button", { class: name === current ? "on" : "", on: { click: function () { onclick(name); } } }, [LABELS[name] || name]);
    }));
  }

  function perspectiveRow(current, onclick) {
    return h("div", { class: "persp" }, [
      h("span", { class: "quiet" }, ["Read this blast for"]),
      ...PERSPECTIVES.map(function (pair) {
        return h("button", { class: pair[0] === current ? "on" : "", on: { click: function () { onclick(pair[0]); } } }, [pair[1]]);
      }),
    ]);
  }

  function drawProjection(rec, graph, proj, selected, persp, onselect) {
    if (proj === "map") return graphBlock(mapColumns(rec, graph), selected, onselect, mapWhy(rec, selected, graph), "derived · from declared links", "", "Where this sits: the declared links one hop out from the selected id.", { filename: rec.id + "-map", caption: rec.id + " · Map" });
    if (proj === "layers") return graphBlock(layerColumns(rec), selected, onselect, layerWhy(rec, selected), "derived · 5C placement", "", "The same declared links placed on the 5C axis around the selected id.", { filename: rec.id + "-layers", caption: rec.id + " · Layers" });
    if (proj === "journey") return journeyBlock(rec, graph, selected, onselect);
    if (proj === "diagrams") return diagramBlock(rec, selected, onselect);
    if (proj === "data") return dataBlock(rec, graph);
    if (proj === "blast") return blastBlock(graph, rec.id, selected, persp, onselect);
    return null;
  }

  function linksOf(id, rel) {
    const rec = record(id);
    return ((rec && rec.links) || []).filter(function (link) { return link.rel === rel; });
  }

  function listedBy(id, field) {
    const out = [];
    Object.keys(DATA.records).forEach(function (other) {
      const list = DATA.records[other][field] || [];
      if (list.indexOf(id) >= 0) out.push(other);
    });
    return out;
  }

  function pushNode(nodes, id, via) {
    if (!id || nodes.some(function (node) { return node.id === id && node.sub === via; })) return;
    nodes.push(nodeModel(id, { via: via }));
  }

  function nodeKey(id, via) {
    return String(id) + "\t" + String(via || "");
  }

  function edgeKind(a, b) {
    const left = record(a);
    const right = record(b);
    if ((left && left.bit === "inferred") || (right && right.bit === "inferred")) return "inferred";
    return "declared";
  }

  function mapColumns(rec, graph) {
    const level = rec.level || "";
    const context = [];
    const middle = [];
    const uses = [];
    const edges = [];
    const selected = [nodeModel(rec.id, { selected: true })];
    function tie(fromId, fromVia, toId, toVia) {
      const from = nodeKey(fromId, fromVia);
      const to = nodeKey(toId, toVia);
      if (edges.some(function (edge) { return edge.from === from && edge.to === to; })) return;
      edges.push({ from: from, to: to, kind: edgeKind(fromId, toId) });
    }
    function laid(pairs) {
      const cols = mapCols(pairs);
      cols.edges = edges;
      return cols;
    }
    if (level === "capability") {
      listedBy(rec.id, "system_context").forEach(function (id) {
        pushNode(context, id, "system_context");
        tie(id, "system_context", rec.id, "");
      });
      productItems(graph, rec.id).forEach(function (item) {
        const id = item.related_id || item.detail;
        if (item.kind === "roadmap_dependency") {
          pushNode(context, id, "roadmap.depends_on");
          tie(id, "roadmap.depends_on", rec.id, "");
        }
        if (item.kind === "roadmap_enables") {
          pushNode(context, id, "roadmap.enables");
          tie(rec.id, "", id, "roadmap.enables");
        }
      });
      (rec.links || []).forEach(function (link) {
        if (link.rel === "realized_by") {
          pushNode(middle, link.id, "realized_by");
          tie(rec.id, "", link.id, "realized_by");
        }
      });
      middle.forEach(function (node) {
        linksOf(node.id, "uses").forEach(function (link) {
          const via = "uses · " + shortId(node.id);
          pushNode(uses, link.id, via);
          tie(node.id, "realized_by", link.id, via);
        });
      });
      return laid([
        ["Context", context],
        ["Selected", selected],
        ["Realized by", middle],
        ["Uses", uses],
      ]);
    }
    if (level === "component") {
      linksOf(rec.id, "implements").forEach(function (link) {
        pushNode(context, link.id, "implements");
        tie(rec.id, "", link.id, "implements");
      });
      listedBy(rec.id, "contains").forEach(function (id) {
        pushNode(context, id, "contains");
        tie(id, "contains", rec.id, "");
      });
      linksOf(rec.id, "depended_on_by").forEach(function (link) {
        pushNode(context, link.id, "depended_on_by");
        tie(link.id, "depended_on_by", rec.id, "");
      });
      linksOf(rec.id, "depends_on").forEach(function (link) {
        pushNode(middle, link.id, "depends_on");
        tie(rec.id, "", link.id, "depends_on");
      });
      linksOf(rec.id, "uses").forEach(function (link) {
        pushNode(uses, link.id, "uses");
        tie(rec.id, "", link.id, "uses");
      });
      return laid([
        ["Serves & contained in", context],
        ["Selected", selected],
        ["Depends on", middle],
        ["Uses", uses],
      ]);
    }
    if (level === "container") {
      listedBy(rec.id, "contains").forEach(function (id) {
        pushNode(context, id, "contains");
        tie(id, "contains", rec.id, "");
      });
      linksOf(rec.id, "implements").forEach(function (link) {
        pushNode(context, link.id, "implements");
        tie(rec.id, "", link.id, "implements");
      });
      (rec.contains || []).forEach(function (id) {
        pushNode(middle, id, "contains");
        tie(rec.id, "", id, "contains");
      });
      linksOf(rec.id, "uses").forEach(function (link) {
        pushNode(uses, link.id, "uses");
        tie(rec.id, "", link.id, "uses");
      });
      return laid([
        ["Context", context],
        ["Selected", selected],
        ["Contains", middle],
        ["Uses", uses],
      ]);
    }
    if (level === "foundation") {
      Object.keys(DATA.records).forEach(function (other) {
        if (linksOf(other, "uses").some(function (link) { return link.id === rec.id; })) {
          pushNode(context, other, "used_by");
          tie(other, "used_by", rec.id, "");
        }
      });
      return laid([
        ["Used by", context],
        ["Selected", selected],
      ]);
    }
    return laid([["Selected", selected]]);
  }

  function mapCols(pairs) {
    return pairs.filter(function (pair) { return pair[0] === "Selected" || pair[1].length; }).map(function (pair) {
      return { head: pair[0], nodes: pair[1] };
    });
  }

  function layerColumns(rec) {
    const buckets = { capability: [], system: [], container: [], component: [], foundation: [] };
    const edges = [];
    function place(level, id, via, selected) {
      const bucket = buckets[level];
      if (!bucket || !id) return null;
      const found = bucket.filter(function (node) { return node.id === id; })[0];
      if (found) {
        if (selected) found.selectedId = true;
        return found;
      }
      const node = nodeModel(id, { via: via, selected: !!selected });
      bucket.push(node);
      return node;
    }
    function tie(from, to) {
      if (!from || !to || from.key === to.key) return;
      if (edges.some(function (edge) { return edge.from === from.key && edge.to === to.key; })) return;
      edges.push({ from: from.key, to: to.key, kind: edgeKind(from.id, to.id) });
    }
    function foundationsOf(comp) {
      linksOf(comp.id, "uses").forEach(function (link) {
        if (levelOf(link.id) !== "foundation") return;
        tie(comp, place("foundation", link.id, "uses · " + shortId(comp.id)));
      });
    }
    function systemsFor(cap) {
      listedBy(cap.id, "system_context").forEach(function (id) {
        if (levelOf(id) !== "system") return;
        tie(place("system", id, "system_context"), cap);
      });
    }
    const level = rec.level || levelOf(rec.id);
    if (level === "capability") {
      const self = place("capability", rec.id, "", true);
      systemsFor(self);
      (rec.links || []).forEach(function (link) {
        if (link.rel !== "realized_by") return;
        const lv = levelOf(link.id);
        if (lv === "container" || lv === "component") place(lv, link.id, "realized_by");
      });
      buckets.system.forEach(function (sys) {
        const holds = ((record(sys.id) || {}).contains) || [];
        buckets.container.forEach(function (box) {
          if (holds.indexOf(box.id) >= 0) tie(sys, box);
        });
      });
      buckets.container.forEach(function (box) {
        const holds = ((record(box.id) || {}).contains) || [];
        buckets.component.forEach(function (comp) {
          if (holds.indexOf(comp.id) >= 0) tie(box, comp);
        });
      });
      buckets.component.forEach(foundationsOf);
    } else if (level === "system") {
      const self = place("system", rec.id, "", true);
      (rec.system_context || []).forEach(function (id) { tie(self, place("capability", id, "system_context")); });
      (rec.contains || []).forEach(function (id) {
        const lv = levelOf(id);
        if (lv === "container") {
          const box = place("container", id, "contains");
          tie(self, box);
          ((record(id) || {}).contains || []).forEach(function (child) {
            if (levelOf(child) !== "component") return;
            const comp = place("component", child, "contains");
            tie(box, comp);
            foundationsOf(comp);
          });
        } else if (lv === "component") {
          const comp = place("component", id, "contains");
          tie(self, comp);
          foundationsOf(comp);
        }
      });
    } else if (level === "container") {
      const self = place("container", rec.id, "", true);
      listedBy(rec.id, "contains").forEach(function (id) {
        if (levelOf(id) !== "system") return;
        tie(place("system", id, "contains"), self);
      });
      linksOf(rec.id, "implements").forEach(function (link) { systemsFor(place("capability", link.id, "implements")); });
      (rec.contains || []).forEach(function (id) {
        if (levelOf(id) !== "component") return;
        const comp = place("component", id, "contains");
        tie(self, comp);
        foundationsOf(comp);
      });
    } else if (level === "component") {
      const self = place("component", rec.id, "", true);
      linksOf(rec.id, "implements").forEach(function (link) { systemsFor(place("capability", link.id, "implements")); });
      listedBy(rec.id, "contains").forEach(function (id) {
        if (levelOf(id) !== "container") return;
        const box = place("container", id, "contains");
        tie(box, self);
        listedBy(id, "contains").forEach(function (sys) {
          if (levelOf(sys) === "system") tie(place("system", sys, "contains"), box);
        });
      });
      foundationsOf(self);
    } else if (level === "foundation") {
      const self = place("foundation", rec.id, "", true);
      Object.keys(DATA.records).forEach(function (other) {
        if (levelOf(other) !== "component") return;
        if (!linksOf(other, "uses").some(function (link) { return link.id === rec.id; })) return;
        const comp = place("component", other, "uses");
        tie(comp, self);
        listedBy(other, "contains").forEach(function (id) {
          if (levelOf(id) === "container") tie(place("container", id, "contains"), comp);
        });
      });
    } else {
      place(buckets[level] ? level : "capability", rec.id, "", true);
    }
    const cols = ["capability", "system", "container", "component", "foundation"].filter(function (name) {
      return buckets[name].length;
    }).map(function (name) {
      return { head: name.charAt(0).toUpperCase() + name.slice(1), nodes: buckets[name] };
    });
    cols.edges = edges;
    return cols;
  }

  function nodeModel(id, extra) {
    const rec = record(id);
    const via = (extra && extra.via) || "";
    return {
      id: id,
      key: nodeKey(id, via),
      bit: rec ? rec.bit : "",
      epistemic: rec && rec.bit === "inferred" ? "inferred" : "declared",
      sub: via,
      change: false,
      selectedId: extra && extra.selected,
    };
  }

  function graphBlock(cols, selected, onselect, extra, prov, kind, caption, exportMeta) {
    const edges = cols.edges || [];
    const graph = h("div", { class: "graph" + (kind ? " " + kind : "") + (edges.length ? " linked" : "") }, cols.map(function (col) {
      return h("div", { class: "col" }, [
        h("div", { class: "colhead" }, [col.head]),
        ...visibleNodes(col, selected, onselect),
      ]);
    }));
    if (edges.length) graph.setAttribute("data-edges", JSON.stringify(edges));
    return h("div", {}, [
      caption || prov ? h("div", { class: "proj-note" }, [
        caption ? h("div", {}, [caption]) : null,
        prov ? h("div", { class: "mono" }, [prov]) : null,
      ]) : null,
      expandable("graph-frame", graph, exportMeta),
      legend(edges),
      extra || null,
    ]);
  }

  function legend(edges) {
    const items = [
      ["declared", "declared link"],
      ["derived", "derived reach"],
      ["inferred", "inferred link"],
      ["unknown", "not represented"],
    ];
    if ((edges || []).some(function (edge) { return edge.kind === "promised"; })) {
      items.unshift(["promised", "declared promise"]);
    }
    return h("div", { class: "legend" }, items.map(function (pair) {
      return h("span", {}, [h("span", { class: "swatch " + pair[0] }), pair[1]]);
    }));
  }

  function visibleNodes(col, selected, onselect) {
    if (col.further) {
      return [h("button", {
        class: "more further-box",
        on: { click: function () { expanded.furtherHops = true; rerender(false); } },
      }, ["+" + col.count + " more ids at " + col.minDist + "+ hops — select to expand"])];
    }
    const key = col.head;
    const nodes = col.nodes || [];
    const open = expanded[key];
    const shown = open || nodes.length <= 7 ? nodes : nodes.slice(0, 6);
    const out = shown.map(function (node) { return nodeButton(node, selected, onselect); });
    if (!open && nodes.length > 7) {
      out.push(h("button", { class: "more", on: { click: function () { expanded[key] = true; rerender(false); } } }, ["+" + (nodes.length - 6) + " more"]));
    }
    return out;
  }

  function idParts(id) {
    const text = String(id || "");
    const cut = text.indexOf(".");
    if (cut < 0) return { pre: "", name: text };
    return { pre: text.slice(0, cut + 1), name: text.slice(cut + 1) };
  }

  function nodeButton(node, selected, onselect) {
    const current = node.distance === 0 || !!node.selectedId;
    const focus = !!(selected && node.id === selected);
    const cls = ["node", node.epistemic || "declared", node.bit || "", node.change ? "change" : "", node.dim ? "dim" : "", current ? "is-current" : "", focus ? "is-focus" : ""].filter(Boolean).join(" ");
    const parts = idParts(node.id);
    const flight = ((record(node.id) || {}).in_flight || []).map(function (change) { return change.id; }).filter(Boolean);
    const lines = (node.lines || []).filter(Boolean);
    const button = h("button", { class: cls, on: { click: function () { onselect(node.id); } } }, [
      parts.pre ? h("div", { class: "pre" }, [parts.pre]) : null,
      h("div", { class: "id" }, [breakable(parts.name || node.id)]),
      node.sub ? h("div", { class: "sub" }, [node.sub]) : null,
      !current && flight.length ? h("div", { class: "tag" }, ["↳ " + flight.join(", ")]) : null,
      ...lines.map(function (line) { return h("div", { class: "line", title: line }, [line]); }),
    ]);
    if (node.key) button.setAttribute("data-key", node.key);
    return button;
  }

  function mapCurve(a, b) {
    function n(value) { return Math.round(value * 10) / 10; }
    if (Math.abs(a.x - b.x) < 1) {
      const x0 = n(a.x + a.w / 2);
      return a.y < b.y
        ? "M" + x0 + " " + n(a.y + a.h) + " L" + x0 + " " + n(b.y)
        : "M" + x0 + " " + n(a.y) + " L" + x0 + " " + n(b.y + b.h);
    }
    const fwd = b.x > a.x;
    const x1 = n(fwd ? a.x + a.w : a.x);
    const x2 = n(fwd ? b.x : b.x + b.w);
    const y1 = n(a.y + a.h / 2);
    const y2 = n(b.y + b.h / 2);
    const mx = n((x1 + x2) / 2);
    return "M" + x1 + " " + y1 + " C" + mx + " " + y1 + " " + mx + " " + y2 + " " + x2 + " " + y2;
  }

  function drawEdges(graph) {
    const raw = graph.getAttribute("data-edges");
    if (!raw) return;
    let edges;
    try { edges = JSON.parse(raw); } catch (err) { return; }
    const box = graph.getBoundingClientRect();
    const pos = {};
    graph.querySelectorAll("[data-key]").forEach(function (el) {
      const rect = el.getBoundingClientRect();
      pos[el.getAttribute("data-key")] = {
        x: rect.left - box.left,
        y: rect.top - box.top,
        w: rect.width,
        h: rect.height,
      };
    });
    const parts = [];
    edges.forEach(function (edge) {
      const from = pos[edge.from];
      const to = pos[edge.to];
      if (!from || !to) return;
      parts.push(edge.kind + " " + mapCurve(from, to));
    });
    const sig = parts.join("|");
    if (graph._edgeSig === sig) return;
    graph._edgeSig = sig;
    const previous = graph.querySelector(".edges");
    if (previous) previous.remove();
    if (!parts.length) return;
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("class", "edges");
    svg.setAttribute("aria-hidden", "true");
    parts.forEach(function (part) {
      const cut = part.indexOf(" ");
      const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
      path.setAttribute("class", part.slice(0, cut));
      path.setAttribute("d", part.slice(cut + 1));
      svg.appendChild(path);
    });
    graph.insertBefore(svg, graph.firstChild);
  }

  function paintMapEdges() {
    document.querySelectorAll(".graph.linked").forEach(function (graph) {
      drawEdges(graph);
      if (graph._edgeObs || typeof ResizeObserver === "undefined") return;
      graph._edgeObs = new ResizeObserver(function () { drawEdges(graph); });
      graph._edgeObs.observe(graph);
    });
  }

  function shortRel(rel) {
    return String(rel || "").replace(/\..*$/, "") || "linked";
  }

  function shortId(id) {
    const s = String(id || "");
    const i = s.lastIndexOf(".");
    return i >= 0 ? s.slice(i + 1) : s;
  }

  function hopRel(node) {
    if (!node.distance) return "selected";
    const steps = node.path || [];
    const via = steps.length ? steps[steps.length - 1].from : "";
    const rel = node.relationship || "";
    return via ? rel + " · " + via : rel;
  }

  function isTerminal(node) {
    return node.level === "foundation" || shortRel(node.relationship) === "uses";
  }

  function hopLines(node, persp, inSet, graph) {
    const hop = !node.distance
      ? "selected"
      : isTerminal(node)
        ? "terminal · not expanding"
        : (node.direct && node.distance === 1 ? "direct" : node.distance + " hops");
    if (persp === "system") return [hop, node.epistemic_state || "declared"];
    const extra = perspectiveLines(graph, node, persp, inSet);
    return [hop, extra[0] || node.epistemic_state || "declared"];
  }

  function blastCards(graph, persp, nodes) {
    const known = perspectiveSubjects(graph, persp);
    return nodes.map(function (node) {
      const inSet = !known || known.has(node.id);
      return {
        id: node.id,
        key: node.id,
        distance: node.distance || 0,
        bit: (record(node.id) || {}).bit || "",
        epistemic: node.epistemic_state || "declared",
        sub: hopRel(node),
        lines: hopLines(node, persp, inSet, graph),
        change: node.level === "change" || String(node.id).indexOf("change.") === 0,
        dim: known && !inSet,
      };
    });
  }

  function blastEdges(graph, visible) {
    const edges = [];
    const seen = {};
    (graph.affected || []).forEach(function (node) {
      if (!visible[node.id]) return;
      const steps = node.path || [];
      const last = steps[steps.length - 1];
      if (!last || !last.from || last.from === node.id || !visible[last.from]) return;
      const pair = last.from + "\t" + node.id;
      if (seen[pair]) return;
      seen[pair] = true;
      const rel = last.relationship || "";
      let kind = "derived";
      if (rel === "promises" || rel === "promise_ids") kind = "promised";
      else if (edgeKind(last.from, node.id) === "inferred") kind = "inferred";
      edges.push({ from: last.from, to: node.id, kind: kind });
    });
    return edges;
  }

  function blastBlock(graph, selfId, selected, persp, onselect) {
    if (!graph) return h("p", { class: "note" }, ["impact returned nothing for this id."]);
    const byDist = {};
    (graph.affected || []).forEach(function (node) {
      const d = node.distance || 0;
      byDist[d] = byDist[d] || [];
      byDist[d].push(node);
    });
    if (expanded.furtherFor !== selfId) {
      expanded.furtherHops = false;
      expanded.furtherFor = selfId;
    }
    const dists = Object.keys(byDist).map(Number).sort(function (a, b) { return a - b; });
    const cols = [];
    dists.forEach(function (dist) {
      if (dist >= 3 && !expanded.furtherHops) return;
      const head = dist === 0 ? "Selected" : dist === 1 ? "1 hop · direct" : dist + " hops";
      cols.push({ head: head, nodes: blastCards(graph, persp, byDist[dist]) });
    });
    const far = dists.filter(function (dist) { return dist >= 3; }).reduce(function (n, dist) { return n + byDist[dist].length; }, 0);
    if (far && !expanded.furtherHops) {
      cols.push({ head: "Further", further: true, count: far, minDist: 3 });
    }
    const visible = {};
    cols.forEach(function (col) {
      (col.nodes || []).forEach(function (node) { visible[node.id] = true; });
    });
    cols.edges = blastEdges(graph, visible);
    const chosen = selected
      ? (graph.affected || []).filter(function (node) { return node.id === selected; })[0]
      : null;
    const changeBlast = String(selfId).indexOf("change.") === 0;
    const panel = chosen
      ? whyPanel(chosen, graph, persp)
      : aboutBox(
        changeBlast
          ? [
            "What this change says it touches, and what the kernel reaches from there. Only the promised ids are a claim.",
            "A solid accent curve is a promise this change declares. A dotted curve is reach the kernel derives.",
            "Select a node to see the hop chain. Foundations are listed and not expanded.",
          ]
          : [
            "If this changes, what else should someone care about. Grouped by hop distance; nearer means more directly affected.",
            "A dotted curve is the hop the kernel recorded. It is not a second walk.",
            "Select a node to see the hop chain. Foundations are listed and not expanded.",
          ],
        changeBlast ? "declared promise · derived reach" : "derived · kernel impact"
      );
    const absence = absenceLine(graph, persp);
    const takeaway = perspectiveTakeawayBox(graph, persp);
    return graphBlock(cols, selected, onselect, h("div", {}, [takeaway, absence, panel]), "derived · kernel impact", "blast", "", {
      filename: selfId + "-blast-" + persp,
      caption: selfId + " · Blast · " + persp,
    });
  }

  function perspectiveTakeawayBox(graph, persp) {
    const p = (graph && graph.perspectives) || {};
    const affected = (graph && graph.affected) || [];
    const MAX_ROWS = 8;
    let subtitle = "";
    let body = null;

    if (persp === "system") {
      subtitle = "Structural reach — which specs and hop distances this change touches.";
      const counts = {};
      affected.forEach(function (n) {
        const lvl = String(n.level || "other");
        counts[lvl] = (counts[lvl] || 0) + 1;
      });
      const order = ["system", "container", "capability", "component", "foundation"];
      const pills = order.filter(function (k) { return counts[k]; }).map(function (k) {
        return h("span", { class: "level-pill" }, [k + ": " + counts[k]]);
      });
      body = pills.length ? h("div", { class: "persp-pills" }, pills) : h("div", { class: "quiet" }, ["No affected nodes."]);
    } else {
      let rows = [];
      if (persp === "product") {
        subtitle = "User outcomes, flows, and product promises in this blast.";
        rows = ((p.product || {}).items || []).map(function (item) {
          return [item.subject, item.kind || "product", item.summary || item.detail || item.text || ""];
        });
      } else if (persp === "quality") {
        subtitle = "Acceptance criteria, tests, journeys, and runtime contracts to verify.";
        const q = p.quality || {};
        ["criteria", "verification", "journeys", "sensors", "contracts", "rollout"].forEach(function (key) {
          (q[key] || []).forEach(function (item) {
            rows.push([item.subject, item.kind || key, item.summary || item.detail || item.statement || ""]);
          });
        });
      } else if (persp === "governance") {
        subtitle = "Legal, privacy, security constraints, and foundation invariants.";
        rows = ((p.governance || {}).concerns || []).map(function (item) {
          return [item.subject, item.concern || "concern", item.detail || item.statement || item.source || ""];
        });
      } else if (persp === "ownership") {
        subtitle = "Who owns the affected specs and declared code paths.";
        rows = ((p.ownership || {}).associations || []).map(function (item) {
          return [item.subject, item.owner || "unowned", item.source || item.epistemic_state || ""];
        });
      }
      if (rows.length) {
        const shown = rows.slice(0, MAX_ROWS);
        const extra = rows.length - shown.length;
        body = h("div", { class: "persp-items" }, [
          ...shown.map(function (r) {
            return h("div", { class: "persp-row" }, [
              r[0] ? idLink(r[0]) : null,
              r[1] ? h("span", { class: "level-pill" }, [String(r[1])]) : null,
              r[2] ? h("span", { class: "persp-detail" }, [String(r[2])]) : null,
            ]);
          }),
          extra > 0 ? h("div", { class: "quiet" }, ["+" + extra + " more item(s) — select nodes above to inspect."]) : null,
        ]);
      } else {
        body = h("div", { class: "quiet" }, ["Nothing declared for this perspective in the affected subgraph."]);
      }
    }

    return h("div", { class: "persp-takeaway" }, [
      h("div", { class: "why-head" }, ["Takeaway · " + persp.charAt(0).toUpperCase() + persp.slice(1)]),
      h("div", { class: "persp-sub" }, [subtitle]),
      body,
    ]);
  }

  function perspectiveSubjects(graph, persp) {
    const p = graph.perspectives || {};
    if (persp === "system") return null;
    if (persp === "product") return new Set(((p.product || {}).items || []).map(function (item) { return item.subject; }).filter(Boolean));
    if (persp === "quality") {
      const q = p.quality || {};
      const ids = [];
      ["criteria", "verification", "journeys", "sensors", "contracts", "rollout"].forEach(function (key) {
        (q[key] || []).forEach(function (item) { if (item.subject) ids.push(item.subject); });
      });
      return new Set(ids);
    }
    if (persp === "governance") return new Set(((p.governance || {}).concerns || []).map(function (item) { return item.subject; }));
    if (persp === "ownership") return new Set(((p.ownership || {}).associations || []).map(function (item) { return item.subject; }));
    return null;
  }

  function perspectiveLines(graph, node, persp, inSet) {
    if (persp === "system") return [node.epistemic_state || "declared", ""];
    if (!inSet) {
      if (persp === "governance") return ["not represented", "No governance relationship identified in the current model."];
      if (persp === "ownership") return ["not represented", "No ownership information represented."];
      if (persp === "quality") return ["not represented", "Quality evidence not represented."];
      return ["not represented", ""];
    }
    const text = annotation(graph, node, persp, inSet);
    const cut = text.indexOf(" · ");
    if (cut < 0) return [text, ""];
    return [text.slice(0, cut), text.slice(cut + 3)];
  }

  function annotation(graph, node, persp, inSet) {
    if (persp === "system" || inSet === false && persp === "system") {
      return (node.epistemic_state || "declared") + (node.relationship ? " · " + node.relationship : "");
    }
    if (!inSet) {
      if (persp === "governance") return "No governance relationship identified in the current model.";
      if (persp === "ownership") return "No ownership information represented.";
      if (persp === "quality") return "Quality evidence not represented.";
      return "not represented";
    }
    const p = graph.perspectives || {};
    if (persp === "ownership") {
      const hit = ((p.ownership || {}).associations || []).filter(function (item) { return item.subject === node.id; })[0];
      return hit ? "owner " + hit.owner + " · " + hit.epistemic_state : "No ownership information represented.";
    }
    if (persp === "governance") {
      const hit = ((p.governance || {}).concerns || []).filter(function (item) { return item.subject === node.id; })[0];
      return hit ? hit.concern + " · " + (hit.source || "declared") : "No governance relationship identified in the current model.";
    }
    if (persp === "product") {
      const hit = ((p.product || {}).items || []).filter(function (item) { return item.subject === node.id; })[0];
      return hit ? (hit.kind || "product") : "not represented";
    }
    if (persp === "quality") {
      const q = p.quality || {};
      const hit = ["criteria", "verification", "journeys", "sensors", "contracts", "rollout"].reduce(function (found, key) {
        return found || (q[key] || []).filter(function (item) { return item.subject === node.id; })[0];
      }, null);
      return hit ? (hit.kind || "quality") + " · " + (hit.source || "") : "Quality evidence not represented.";
    }
    return (node.epistemic_state || "declared") + (node.relationship ? " · " + node.relationship : "");
  }

  function absenceLine(graph, persp) {
    const p = graph.perspectives || {};
    if (persp === "governance" && !((p.governance || {}).concerns || []).length) {
      const line = (((p.governance || {}).gaps || [])[0] || {}).statement || "No governance relationship identified in the current model.";
      return h("p", { class: "note" }, [line, " That is not a finding of no impact."]);
    }
    if (persp === "ownership") {
      const missing = ((p.ownership || {}).gaps || []).length;
      const found = ((p.ownership || {}).associations || []).length;
      if (!found) return h("p", { class: "note" }, ["No ownership information represented."]);
      if (missing) return h("p", { class: "note" }, [found + " declare an owner. The rest are not represented."]);
    }
    return null;
  }

  function aboutBox(lines, prov) {
    return h("div", { class: "why" }, [
      h("div", { class: "why-head" }, ["About this projection"]),
      ...lines.map(function (line) { return h("div", {}, [line]); }),
      prov ? h("div", { class: "src" }, [prov]) : null,
    ]);
  }

  function whyBox(id, text, prov, extra) {
    return h("div", { class: "why" }, [
      h("div", { class: "why-head" }, ["Why this is here"]),
      h("div", { class: "mono" }, [breakable(id)]),
      h("div", {}, [text]),
      h("div", { class: "src" }, [prov]),
      (record(id) || String(id).indexOf("change.") === 0) ? h("a", { href: href(String(id).indexOf("change.") === 0 ? "change/" + String(id).replace(/^change\./, "") : "id/" + encodeURIComponent(id)) }, ["Open " + id + " →"]) : null,
      extra || null,
    ]);
  }

  function mapWhy(rec, selected, graph) {
    if (!selected) return aboutBox([
      "Each node is here because one declared field names it. Select a node to see which field.",
      "Nodes are ids. Open one to move the selection; the page recomposes around it.",
    ], "derived · from declared links");
    if (selected === rec.id) return whyBox(selected, "The selected id.", "declared · this record");
    let via = "";
    mapColumns(rec, graph).forEach(function (col) {
      (col.nodes || []).forEach(function (node) {
        if (node.id === selected && node.sub) via = node.sub;
      });
    });
    if (!via) return whyBox(selected, "A declared link names this id.", "declared");
    return whyBox(selected, via + " names this id from " + rec.id + ".", "declared · " + via);
  }

  function layerWhy(rec, selected) {
    if (!selected) return aboutBox([
      "Capability is the value axis; system, container, and component are the structural axis. Foundations are shared rules.",
    ], "derived · 5C placement");
    if (selected === rec.id) return whyBox(selected, "The selected id.", "declared · this record");
    let via = "";
    layerColumns(rec).forEach(function (col) {
      (col.nodes || []).forEach(function (node) {
        if (node.id === selected && node.sub) via = node.sub;
      });
    });
    if (!via) return whyBox(selected, "A declared link places this id on the 5C axis.", "declared");
    return whyBox(selected, via + " places this id on the 5C axis from " + rec.id + ".", "declared · " + via);
  }

  function whyPanel(node, graph, persp) {
    const steps = node.path || [];
    const chain = steps.length
      ? steps.map(function (step) { return step.from + " —" + step.relationship + "→ " + step.to; }).join("  ·  ")
      : "The selected id.";
    return whyBox(
      node.id,
      chain,
      (node.epistemic_state || "declared") + (node.relationship ? " · " + node.relationship : "") + " · impact.affected.path",
      h("div", {}, [node.note ? h("div", { class: "note" }, [node.note]) : null, perspectiveDetail(graph, node.id, persp)])
    );
  }

  function perspectiveDetail(graph, id, persp) {
    const p = graph.perspectives || {};
    if (persp === "product") {
      return h("div", {}, productItems(graph, id).slice(0, 6).map(itemRow));
    }
    if (persp === "governance") {
      const hits = ((p.governance || {}).concerns || []).filter(function (item) { return item.subject === id; });
      if (!hits.length) return h("p", { class: "note" }, ["No governance relationship identified in the current model."]);
      return h("div", {}, hits.map(function (item) {
        return h("div", { class: "item" }, [(item.statements || []).join("; "), h("div", { class: "src" }, [item.subject + " · " + item.source])]);
      }));
    }
    if (persp === "ownership") {
      const hits = ((p.ownership || {}).associations || []).filter(function (item) { return item.subject === id; });
      if (!hits.length) return h("p", { class: "note" }, ["No ownership information represented."]);
      return h("div", {}, hits.map(function (item) {
        return h("div", { class: "item" }, [item.owner, h("div", { class: "src" }, [item.source + " · " + item.epistemic_state])]);
      }));
    }
    return null;
  }

  function outcomeLines(outcomes) {
    if (!outcomes || typeof outcomes !== "object") return [];
    return Object.keys(outcomes).map(function (key) {
      const value = outcomes[key];
      const text = Array.isArray(value) ? value.join(", ") : String(value);
      return key + ": " + text;
    });
  }

  function diagramBadges(diagram) {
    const badges = [];
    if (diagram.auto_projected) {
      badges.push(h("span", { class: "diag-badge auto" }, ["Auto-projected"]));
    }
    if (diagram.diagram_role) {
      badges.push(h("span", { class: "diag-badge role" }, [diagram.diagram_role]));
    }
    return badges;
  }

  function diagramPicker(list, index, onpick) {
    const allAuto = list.length > 0 && list.every(function (d) { return !!d.auto_projected; });
    return h("div", { class: "picker" }, [
      h("div", { class: "picker-head" }, [
        h("span", {}, [allAuto ? plural(list.length, "auto-projected diagram") : plural(list.length, "diagram") + " declared here"]),
        h("div", { class: "pager" }, [
          h("button", { type: "button", on: { click: function () { onpick((index - 1 + list.length) % list.length); } } }, ["‹"]),
          h("span", { class: "mono" }, [(index + 1) + " of " + list.length]),
          h("button", { type: "button", on: { click: function () { onpick((index + 1) % list.length); } } }, ["›"]),
        ]),
      ]),
      h("div", {}, list.map(function (diagram, i) {
        return h("button", {
          type: "button",
          class: "pick" + (i === index ? " on" : ""),
          on: { click: function () { onpick(i); } },
        }, [
          h("span", { class: "mono" }, [String(i + 1)]),
          h("span", { class: "pick-title" }, [
            diagram.title || diagram.type || "diagram",
            ...diagramBadges(diagram),
          ]),
          h("span", { class: "quiet" }, [diagram.type || "diagram"]),
        ]);
      })),
    ]);
  }


  function applyMermaidTheme() {
    if (!window.mermaid || !window.mermaid.initialize) return;
    const style = getComputedStyle(document.documentElement);
    function token(name) {
      return style.getPropertyValue(name).trim();
    }
    const dark = (document.documentElement.getAttribute("data-theme") || systemTheme()) === "dark";
    window.mermaid.initialize({
      startOnLoad: false,
      securityLevel: "strict",
      theme: "base",
      themeVariables: {
        darkMode: dark,
        background: token("--bg-sunken"),
        textColor: token("--ink-1"),
        attributeBackgroundColorOdd: token("--bg-surface"),
        attributeBackgroundColorEven: token("--bg-raised"),
        fontFamily: "Schibsted Grotesk, sans-serif",
        fontSize: "14px",
        primaryColor: token("--bg-surface"),
        primaryTextColor: token("--ink-1"),
        primaryBorderColor: token("--ink-4"),
        secondaryColor: token("--bg-raised"),
        secondaryTextColor: token("--ink-1"),
        secondaryBorderColor: token("--ink-4"),
        tertiaryColor: token("--bg-sunken"),
        tertiaryTextColor: token("--ink-1"),
        tertiaryBorderColor: token("--ink-4"),
        lineColor: token("--ink-4"),
        textColor: token("--ink-1"),
        mainBkg: token("--bg-surface"),
        nodeBorder: token("--ink-4"),
        clusterBkg: token("--bg-sunken"),
        clusterBorder: token("--ink-4"),
        titleColor: token("--ink-1"),
        edgeLabelBackground: token("--bg-sunken"),
        actorBkg: token("--bg-surface"),
        actorBorder: token("--ink-4"),
        actorTextColor: token("--ink-1"),
        actorLineColor: token("--ink-4"),
        signalColor: token("--ink-3"),
        signalTextColor: token("--ink-2"),
        labelBoxBkgColor: token("--bg-surface"),
        labelBoxBorderColor: token("--ink-4"),
        labelTextColor: token("--ink-1"),
        loopTextColor: token("--ink-2"),
        noteBkgColor: token("--bg-raised"),
        noteTextColor: token("--ink-1"),
        noteBorderColor: token("--ink-4"),
        activationBkgColor: token("--bg-raised"),
        activationBorderColor: token("--ink-4"),
        sequenceNumberColor: token("--ink-1"),
      },
    });
  }

  function releaseWheel(frame) {
    frame.addEventListener("wheel", function (ev) {
      ev.stopPropagation();
    }, { capture: true, passive: true });
  }

  function sizeDiagram(svg) {
    const box = (svg.getAttribute("viewBox") || "").trim().split(/[\s,]+/);
    const width = Number(box[2]);
    const height = Number(box[3]);
    if (!(width > 0) || !(height > 0)) return;
    svg.setAttribute("width", String(width));
    svg.setAttribute("height", String(height));
    svg.style.maxWidth = "none";
    svg.style.width = width + "px";
    svg.style.height = height + "px";
  }

  function plainLabel(text) {
    return String(text || "").replace(/\s+/g, " ").trim();
  }

  function wireDiagram(svg, selected, onselect) {
    const hosts = [];
    svg.querySelectorAll("g.node").forEach(function (node) { hosts.push(node); });
    svg.querySelectorAll("text.actor").forEach(function (text) {
      if (text.parentElement && hosts.indexOf(text.parentElement) < 0) hosts.push(text.parentElement);
    });
    hosts.forEach(function (host) {
      let label = "";
      const named = host.querySelector(".nodeLabel");
      if (named && named.closest("g.node") === host) label = plainLabel(named.textContent);
      if (!label) {
        const actor = host.querySelector(":scope > text.actor");
        if (actor) label = plainLabel(actor.textContent);
      }
      if (!label || !record(label)) return;
      host.classList.add("spec-id");
      if (selected && label === selected) host.classList.add("is-focus");
      host.addEventListener("click", function (ev) {
        ev.stopPropagation();
        onselect(label);
      });
    });
  }

  let expandedFrame = null;

  function syncExpandButtons() {
    document.querySelectorAll(".expand-btn").forEach(function (btn) {
      const frame = btn.closest(".graph-frame, .diagram-frame");
      btn.textContent = frame && frame === expandedFrame ? "Close" : "Expand";
    });
  }

  function closeExpand() {
    if (expandedFrame) expandedFrame.classList.remove("is-expanded");
    expandedFrame = null;
    document.body.classList.remove("is-expanded");
    const backdrop = document.querySelector(".expand-backdrop");
    if (backdrop) backdrop.hidden = true;
    syncExpandButtons();
  }

  function toggleExpand(frame) {
    if (expandedFrame === frame) {
      closeExpand();
      return;
    }
    if (expandedFrame) expandedFrame.classList.remove("is-expanded");
    expandedFrame = frame;
    frame.classList.add("is-expanded");
    document.body.classList.add("is-expanded");
    const backdrop = document.querySelector(".expand-backdrop");
    if (backdrop) backdrop.hidden = false;
    syncExpandButtons();
    paintMapEdges();
  }

  function expandable(className, picture, exportMeta) {
    const frame = h("div", { class: className });
    const barBtns = [];
    if (exportMeta) {
      barBtns.push(
        h("button", {
          type: "button",
          class: "diagram-action-btn",
          title: "Download diagram as SVG",
          on: { click: function (ev) {
            ev.stopPropagation();
            downloadGraphSvg(picture, exportMeta);
          } },
        }, ["SVG"]),
        h("button", {
          type: "button",
          class: "diagram-action-btn",
          title: "Download diagram as 2× Retina PNG",
          on: { click: function (ev) {
            ev.stopPropagation();
            downloadGraphPng(picture, exportMeta);
          } },
        }, ["PNG 2×"])
      );
    }
    barBtns.push(
      h("button", {
        type: "button",
        class: "expand-btn",
        on: { click: function (ev) {
          ev.stopPropagation();
          toggleExpand(frame);
        } },
      }, ["Expand"])
    );
    frame.append(
      h("div", { class: "diagram-bar" }, barBtns),
      h("div", { class: "expand-stage" }, [picture])
    );
    return frame;
  }

  function safeExportSlug(name) {
    const cleaned = String(name || "specplane-diagram")
      .toLowerCase()
      .replace(/[^a-z0-9._-]+/g, "-")
      .replace(/-+/g, "-")
      .replace(/^[.-]+|[.-]+$/g, "");
    return cleaned || "specplane-diagram";
  }

  function triggerDataUrlDownload(url, filename) {
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  function triggerBlobDownload(blob, filename) {
    const url = URL.createObjectURL(blob);
    triggerDataUrlDownload(url, filename);
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  }

  function extractForeignObjectLines(fo) {
    const copy = fo.cloneNode(true);
    copy.querySelectorAll("br").forEach(function (br) {
      br.parentNode.replaceChild(document.createTextNode("\n"), br);
    });
    return String(copy.textContent || "")
      .split(/\r?\n/)
      .map(function (line) { return line.replace(/\s+/g, " ").trim(); })
      .filter(Boolean);
  }

  function extractForeignObjectVisualLines(liveFo, fallbackFo) {
    if (liveFo) {
      const walker = document.createTreeWalker(liveFo, NodeFilter.SHOW_TEXT, null);
      const chunks = [];
      let node;
      while ((node = walker.nextNode())) {
        const raw = node.nodeValue || "";
        if (!raw) continue;
        const range = document.createRange();
        range.selectNodeContents(node);
        const rects = Array.prototype.slice.call(range.getClientRects()).filter(function (r) {
          return r.width > 0.5 && r.height > 0.5;
        });
        if (!rects.length) continue;
        const distinctRows = [];
        rects.forEach(function (r) {
          const prev = distinctRows[distinctRows.length - 1];
          if (!prev || Math.abs(r.top - prev.top) >= 4) distinctRows.push({ top: r.top });
        });
        if (distinctRows.length <= 1) {
          const text = raw.replace(/\s+/g, " ");
          if (text.trim()) chunks.push({ top: distinctRows[0].top, text: text });
        } else {
          let curLine = "";
          let curTop = null;
          for (let i = 0; i < raw.length; i += 1) {
            const cr = document.createRange();
            cr.setStart(node, i);
            cr.setEnd(node, i + 1);
            const r = cr.getBoundingClientRect();
            if (r.width === 0 && r.height === 0) {
              curLine += raw[i];
              continue;
            }
            if (curTop !== null && Math.abs(r.top - curTop) >= 4) {
              if (curLine.trim()) chunks.push({ top: curTop, text: curLine.replace(/\s+/g, " ") });
              curLine = raw[i];
              curTop = r.top;
            } else {
              curLine += raw[i];
              if (curTop === null) curTop = r.top;
            }
          }
          if (curLine.trim() && curTop !== null) {
            chunks.push({ top: curTop, text: curLine.replace(/\s+/g, " ") });
          }
        }
      }
      if (chunks.length) {
        chunks.sort(function (a, b) { return a.top - b.top; });
        const rows = [];
        chunks.forEach(function (ch) {
          const last = rows[rows.length - 1];
          if (last && Math.abs(ch.top - last.top) < 4) {
            last.text += ch.text;
          } else {
            rows.push({ top: ch.top, text: ch.text });
          }
        });
        const merged = rows.map(function (row) { return row.text.replace(/\s+/g, " ").trim(); }).filter(Boolean);
        if (merged.length) return merged;
      }
    }
    return extractForeignObjectLines(fallbackFo);
  }

  function stripForeignObjectsToSvgText(svgNode, fallbackInk, liveSvgEl) {
    const ns = "http://www.w3.org/2000/svg";
    const liveFos = liveSvgEl ? Array.prototype.slice.call(liveSvgEl.querySelectorAll("foreignObject")) : [];
    const list = Array.prototype.slice.call(svgNode.querySelectorAll("foreignObject"));
    list.forEach(function (fo, idx) {
      const x = parseFloat(fo.getAttribute("x") || "0") || 0;
      const y = parseFloat(fo.getAttribute("y") || "0") || 0;
      const w = parseFloat(fo.getAttribute("width") || "0") || 0;
      const hgt = parseFloat(fo.getAttribute("height") || "0") || 0;
      const liveFo = liveFos[idx];
      let fill = fallbackInk || "#1d1f24";
      let fontSize = "13px";
      let fontWeight = "400";
      if (liveFo) {
        const sample = liveFo.querySelector("span, div, p") || liveFo;
        const cs = getComputedStyle(sample);
        if (cs.color) fill = cs.color;
        if (cs.fontSize) fontSize = cs.fontSize;
        if (cs.fontWeight) fontWeight = cs.fontWeight;
      }
      const lines = extractForeignObjectVisualLines(liveFo, fo);
      const cx = x + w / 2;
      const cy = y + hgt / 2;
      const textEl = document.createElementNS(ns, "text");
      textEl.setAttribute("x", String(cx));
      textEl.setAttribute("y", String(cy));
      textEl.setAttribute("text-anchor", "middle");
      textEl.setAttribute("dominant-baseline", "central");
      textEl.setAttribute("font-family", "Helvetica, Arial, sans-serif");
      textEl.setAttribute("font-size", fontSize);
      textEl.setAttribute("font-weight", fontWeight);
      textEl.setAttribute("fill", fill);
      textEl.setAttribute("stroke", "none");
      textEl.setAttribute("stroke-width", "0");
      textEl.setAttribute("style", "stroke: none !important; stroke-width: 0 !important;");
      if (lines.length <= 1) {
        textEl.textContent = lines[0] || "";
      } else {
        const fontPx = parseFloat(fontSize) || 13;
        const lineH = fontPx * 1.25;
        const startY = cy - ((lines.length - 1) * lineH) / 2;
        lines.forEach(function (line, li) {
          const tspan = document.createElementNS(ns, "tspan");
          tspan.setAttribute("x", String(cx));
          tspan.setAttribute("y", String(startY + li * lineH));
          tspan.setAttribute("dominant-baseline", "central");
          tspan.textContent = line;
          textEl.appendChild(tspan);
        });
      }
      if (fo.parentNode) fo.parentNode.replaceChild(textEl, fo);
    });
    return svgNode;
  }

  function prepareExportSvg(svgEl, contextLabel) {
    const ns = "http://www.w3.org/2000/svg";
    const cloned = svgEl.cloneNode(true);
    let w = 0;
    let hgt = 0;
    const vb = (svgEl.getAttribute("viewBox") || "").trim().split(/[\s,]+/);
    if (vb.length === 4) {
      w = Number(vb[2]);
      hgt = Number(vb[3]);
    }
    if (!(w > 0) || !(hgt > 0)) {
      const rect = svgEl.getBoundingClientRect();
      w = Math.max(240, Math.ceil(rect.width || 640));
      hgt = Math.max(120, Math.ceil(rect.height || 320));
    }
    const style = getComputedStyle(document.documentElement);
    const dark = (document.documentElement.getAttribute("data-theme") || systemTheme()) === "dark";
    const bg = (style.getPropertyValue("--bg-sunken") || "").trim() || (dark ? "#141517" : "#f3f1ec");
    const border = (style.getPropertyValue("--border") || "").trim() || (dark ? "#2b2d32" : "#e4e1da");
    const ink1 = (style.getPropertyValue("--ink-1") || "").trim() || (dark ? "#ecebe7" : "#1d1f24");
    const ink3 = (style.getPropertyValue("--ink-3") || "").trim() || (dark ? "#9c9da2" : "#62656d");

    const pad = 24;
    const footerH = 38;
    const totalW = Math.ceil(Math.max(420, w) + pad * 2);
    const totalH = Math.ceil(hgt + pad * 2 + footerH);
    const contentOffsetX = pad + Math.max(0, (totalW - pad * 2 - w) / 2);

    const outer = document.createElementNS(ns, "svg");
    outer.setAttribute("xmlns", ns);
    outer.setAttribute("xmlns:xlink", "http://www.w3.org/1999/xlink");
    outer.setAttribute("width", String(totalW));
    outer.setAttribute("height", String(totalH));
    outer.setAttribute("viewBox", "0 0 " + totalW + " " + totalH);

    const bgRect = document.createElementNS(ns, "rect");
    bgRect.setAttribute("x", "0");
    bgRect.setAttribute("y", "0");
    bgRect.setAttribute("width", String(totalW));
    bgRect.setAttribute("height", String(totalH));
    bgRect.setAttribute("fill", bg);
    outer.appendChild(bgRect);

    cloned.setAttribute("x", String(contentOffsetX));
    cloned.setAttribute("y", String(pad));
    cloned.setAttribute("width", String(w));
    cloned.setAttribute("height", String(hgt));
    cloned.removeAttribute("style");
    outer.appendChild(cloned);

    const divY = pad + hgt + 10;
    const line = document.createElementNS(ns, "line");
    line.setAttribute("x1", String(pad));
    line.setAttribute("y1", String(divY));
    line.setAttribute("x2", String(totalW - pad));
    line.setAttribute("y2", String(divY));
    line.setAttribute("stroke", border);
    line.setAttribute("stroke-width", "1");
    outer.appendChild(line);

    const midY = divY + 18;
    appendSpecPlaneLogoSvg(outer, pad, midY - 8, 16, dark);

    const brandText = document.createElementNS(ns, "text");
    brandText.setAttribute("x", String(pad + 22));
    brandText.setAttribute("y", String(midY));
    brandText.setAttribute("dominant-baseline", "central");
    brandText.setAttribute("font-family", "Helvetica, Arial, sans-serif");
    brandText.setAttribute("font-size", "12");
    brandText.setAttribute("font-weight", "600");
    brandText.setAttribute("fill", ink1);
    brandText.textContent = "Built with SpecPlane";
    outer.appendChild(brandText);

    const domainText = document.createElementNS(ns, "text");
    domainText.setAttribute("x", String(pad + 150));
    domainText.setAttribute("y", String(midY));
    domainText.setAttribute("dominant-baseline", "central");
    domainText.setAttribute("font-family", "ui-monospace, SFMono-Regular, Menlo, monospace");
    domainText.setAttribute("font-size", "11");
    domainText.setAttribute("fill", ink3);
    domainText.textContent = "· specplane.dev";
    outer.appendChild(domainText);

    const cleanCtx = String(contextLabel || "").replace(/^SpecPlane\s*·\s*/i, "").trim();
    if (cleanCtx && totalW > 380) {
      const maxChars = Math.max(16, Math.floor((totalW - pad * 2 - 260) / 6.5));
      const trimmedCtx = cleanCtx.length > maxChars
        ? cleanCtx.slice(0, maxChars - 1) + "…"
        : cleanCtx;
      const rightText = document.createElementNS(ns, "text");
      rightText.setAttribute("x", String(totalW - pad));
      rightText.setAttribute("y", String(midY));
      rightText.setAttribute("text-anchor", "end");
      rightText.setAttribute("dominant-baseline", "central");
      rightText.setAttribute("font-family", "ui-monospace, SFMono-Regular, Menlo, monospace");
      rightText.setAttribute("font-size", "11");
      rightText.setAttribute("fill", ink3);
      rightText.textContent = trimmedCtx;
      outer.appendChild(rightText);
    }

    const svgXml = new XMLSerializer().serializeToString(outer);
    return { svgXml: svgXml, width: totalW, height: totalH, svgNode: outer, ink1: ink1, bg: bg };
  }

  function serializeGraphToSvg(graphEl) {
    const ns = "http://www.w3.org/2000/svg";
    drawEdges(graphEl);
    const box = graphEl.getBoundingClientRect();
    const ox = box.left - (graphEl.scrollLeft || 0);
    const oy = box.top - (graphEl.scrollTop || 0);
    const w = Math.max(1, Math.ceil(Math.max(graphEl.scrollWidth || 0, box.width || 0)));
    const hgt = Math.max(1, Math.ceil(Math.max(graphEl.scrollHeight || 0, box.height || 0)));

    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("xmlns", ns);
    svg.setAttribute("width", String(w));
    svg.setAttribute("height", String(hgt));
    svg.setAttribute("viewBox", "0 0 " + w + " " + hgt);

    const defs = document.createElementNS(ns, "defs");
    svg.appendChild(defs);

    const edgesGroup = document.createElementNS(ns, "g");
    graphEl.querySelectorAll(".edges path").forEach(function (srcPath) {
      const cs = getComputedStyle(srcPath);
      const p = document.createElementNS(ns, "path");
      p.setAttribute("d", srcPath.getAttribute("d") || "");
      p.setAttribute("fill", "none");
      p.setAttribute("stroke", cs.stroke || "#8a8c92");
      p.setAttribute("stroke-width", cs.strokeWidth || "1.5");
      if (cs.strokeDasharray && cs.strokeDasharray !== "none") {
        p.setAttribute("stroke-dasharray", cs.strokeDasharray);
      }
      if (cs.opacity && cs.opacity !== "1") p.setAttribute("opacity", cs.opacity);
      edgesGroup.appendChild(p);
    });
    svg.appendChild(edgesGroup);

    function appendWrappedTextNodes(parent, hostEl, clipId) {
      const g = document.createElementNS(ns, "g");
      if (clipId) g.setAttribute("clip-path", "url(#" + clipId + ")");
      const walker = document.createTreeWalker(hostEl, NodeFilter.SHOW_TEXT, null);
      let node;
      while ((node = walker.nextNode())) {
        const raw = node.nodeValue || "";
        if (!raw.trim()) continue;
        const parentEl = node.parentElement;
        if (!parentEl) continue;
        const cs = getComputedStyle(parentEl);
        const range = document.createRange();
        range.selectNodeContents(node);
        const rects = Array.prototype.slice.call(range.getClientRects()).filter(function (r) {
          return r.width > 0.5 && r.height > 0.5;
        });
        if (!rects.length) continue;
        // Group fragments that share the same visual baseline row so <wbr> splits merge cleanly.
        const lines = [];
        rects.forEach(function (r) {
          const last = lines[lines.length - 1];
          if (last && Math.abs(last.top - r.top) < 4) {
            last.right = Math.max(last.right, r.right);
            last.bottom = Math.max(last.bottom, r.bottom);
          } else {
            lines.push({ left: r.left, top: r.top, right: r.right, bottom: r.bottom });
          }
        });
        if (lines.length === 1) {
          const r0 = lines[0];
          const t = document.createElementNS(ns, "text");
          t.setAttribute("x", String(Math.round((r0.left - ox) * 10) / 10));
          t.setAttribute("y", String(Math.round(((r0.top + r0.bottom) / 2 - oy) * 10) / 10));
          t.setAttribute("dominant-baseline", "central");
          t.setAttribute("font-family", cs.fontFamily || "-apple-system, BlinkMacSystemFont, Segoe UI, sans-serif");
          t.setAttribute("font-size", cs.fontSize || "13px");
          t.setAttribute("font-weight", cs.fontWeight || "400");
          t.setAttribute("fill", cs.color || "#ecebe7");
          t.textContent = raw;
          g.appendChild(t);
        } else {
          // Multi-line wrapped node: measure line breaks via character ranges.
          const chunks = [];
          let curLine = "";
          let curRect = null;
          for (let i = 0; i < raw.length; i += 1) {
            const cr = document.createRange();
            cr.setStart(node, i);
            cr.setEnd(node, i + 1);
            const r = cr.getBoundingClientRect();
            if (r.width === 0 && r.height === 0) {
              curLine += raw[i];
              continue;
            }
            if (curRect && Math.abs(r.top - curRect.top) >= 4) {
              chunks.push({ text: curLine, rect: curRect });
              curLine = raw[i];
              curRect = { left: r.left, top: r.top, right: r.right, bottom: r.bottom };
            } else {
              curLine += raw[i];
              if (!curRect) curRect = { left: r.left, top: r.top, right: r.right, bottom: r.bottom };
              else {
                curRect.right = Math.max(curRect.right, r.right);
                curRect.bottom = Math.max(curRect.bottom, r.bottom);
              }
            }
          }
          if (curLine && curRect) chunks.push({ text: curLine, rect: curRect });
          chunks.forEach(function (ch) {
            const txt = ch.text.replace(/\s+$/, "");
            if (!txt.trim()) return;
            const t = document.createElementNS(ns, "text");
            t.setAttribute("x", String(Math.round((ch.rect.left - ox) * 10) / 10));
            t.setAttribute("y", String(Math.round(((ch.rect.top + ch.rect.bottom) / 2 - oy) * 10) / 10));
            t.setAttribute("dominant-baseline", "central");
            t.setAttribute("font-family", cs.fontFamily || "-apple-system, BlinkMacSystemFont, Segoe UI, sans-serif");
            t.setAttribute("font-size", cs.fontSize || "13px");
            t.setAttribute("font-weight", cs.fontWeight || "400");
            t.setAttribute("fill", cs.color || "#ecebe7");
            t.textContent = txt;
            g.appendChild(t);
          });
        }
      }
      parent.appendChild(g);
    }

    graphEl.querySelectorAll(".colhead").forEach(function (head) {
      appendWrappedTextNodes(svg, head, "");
    });

    let clipSeq = 0;
    graphEl.querySelectorAll("button.node, button.more").forEach(function (card) {
      const r = card.getBoundingClientRect();
      if (r.width < 1 || r.height < 1) return;
      const cs = getComputedStyle(card);
      const x = Math.round((r.left - ox) * 10) / 10;
      const y = Math.round((r.top - oy) * 10) / 10;
      const cw = Math.round(r.width * 10) / 10;
      const ch = Math.round(r.height * 10) / 10;
      const rx = parseFloat(cs.borderTopLeftRadius) || 8;
      const sw = parseFloat(cs.borderTopWidth) || 1;

      const cardGroup = document.createElementNS(ns, "g");
      if (cs.opacity && cs.opacity !== "1") cardGroup.setAttribute("opacity", cs.opacity);

      const rect = document.createElementNS(ns, "rect");
      rect.setAttribute("x", String(x));
      rect.setAttribute("y", String(y));
      rect.setAttribute("width", String(cw));
      rect.setAttribute("height", String(ch));
      rect.setAttribute("rx", String(rx));
      rect.setAttribute("fill", cs.backgroundColor || "#1f2024");
      rect.setAttribute("stroke", cs.borderTopColor || "#393c42");
      rect.setAttribute("stroke-width", String(sw));
      if (cs.borderTopStyle === "dashed") rect.setAttribute("stroke-dasharray", "5 4");
      cardGroup.appendChild(rect);

      const clipId = "spclip" + (++clipSeq);
      const cp = document.createElementNS(ns, "clipPath");
      cp.setAttribute("id", clipId);
      const cr = document.createElementNS(ns, "rect");
      cr.setAttribute("x", String(x + 2));
      cr.setAttribute("y", String(y + 1));
      cr.setAttribute("width", String(Math.max(1, cw - 4)));
      cr.setAttribute("height", String(Math.max(1, ch - 2)));
      cr.setAttribute("rx", String(Math.max(0, rx - 1)));
      cp.appendChild(cr);
      defs.appendChild(cp);

      appendWrappedTextNodes(cardGroup, card, clipId);
      svg.appendChild(cardGroup);
    });

    return svg;
  }

  function exportSvgAsSvgFile(svgEl, liveSvgEl, meta) {
    const m = meta || {};
    const prepared = prepareExportSvg(svgEl, m.caption || "");
    if (liveSvgEl) stripForeignObjectsToSvgText(prepared.svgNode, prepared.ink1, liveSvgEl);
    const nativeSvgXml = new XMLSerializer().serializeToString(prepared.svgNode);
    const filename = safeExportSlug(m.filename || "specplane-diagram") + ".svg";
    triggerBlobDownload(new Blob([nativeSvgXml], { type: "image/svg+xml;charset=utf-8" }), filename);
  }

  function exportSvgAsPngFile(svgEl, liveSvgEl, meta) {
    const m = meta || {};
    const prepared = prepareExportSvg(svgEl, m.caption || "");
    const filename = safeExportSlug(m.filename || "specplane-diagram") + ".png";
    const maxDim = Math.max(prepared.width, prepared.height, 1);
    const scale = Math.min(2, 16000 / maxDim);

    function renderAttempt(xmlString, allowFallback) {
      const img = new Image();
      img.onload = function () {
        try {
          const canvas = document.createElement("canvas");
          canvas.width = Math.max(1, Math.round(prepared.width * scale));
          canvas.height = Math.max(1, Math.round(prepared.height * scale));
          const ctx = canvas.getContext("2d");
          if (!ctx) return;
          ctx.scale(scale, scale);
          ctx.fillStyle = prepared.bg;
          ctx.fillRect(0, 0, prepared.width, prepared.height);
          ctx.drawImage(img, 0, 0, prepared.width, prepared.height);
          if (canvas.toBlob) {
            canvas.toBlob(function (blob) {
              if (blob) {
                triggerBlobDownload(blob, filename);
              } else if (allowFallback && liveSvgEl) {
                stripForeignObjectsToSvgText(prepared.svgNode, prepared.ink1, liveSvgEl);
                renderAttempt(new XMLSerializer().serializeToString(prepared.svgNode), false);
              }
            }, "image/png");
          } else {
            triggerDataUrlDownload(canvas.toDataURL("image/png"), filename);
          }
        } catch (err) {
          if (allowFallback && liveSvgEl) {
            stripForeignObjectsToSvgText(prepared.svgNode, prepared.ink1, liveSvgEl);
            renderAttempt(new XMLSerializer().serializeToString(prepared.svgNode), false);
          }
        }
      };
      img.onerror = function () {
        if (allowFallback && liveSvgEl) {
          stripForeignObjectsToSvgText(prepared.svgNode, prepared.ink1, liveSvgEl);
          renderAttempt(new XMLSerializer().serializeToString(prepared.svgNode), false);
        }
      };
      img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(xmlString);
    }

    renderAttempt(prepared.svgXml, true);
  }

  function downloadDiagramSvg(host, meta) {
    const svgEl = host && host.querySelector ? host.querySelector("svg") : null;
    if (!svgEl) return;
    exportSvgAsSvgFile(svgEl, svgEl, meta);
  }

  function downloadDiagramPng(host, meta) {
    const svgEl = host && host.querySelector ? host.querySelector("svg") : null;
    if (!svgEl) return;
    exportSvgAsPngFile(svgEl, svgEl, meta);
  }

  function downloadGraphSvg(graphEl, meta) {
    if (!graphEl) return;
    const svgEl = serializeGraphToSvg(graphEl);
    exportSvgAsSvgFile(svgEl, null, meta);
  }

  function downloadGraphPng(graphEl, meta) {
    if (!graphEl) return;
    const svgEl = serializeGraphToSvg(graphEl);
    exportSvgAsPngFile(svgEl, null, meta);
  }

  function diagramFrame(picture, exportMeta) {
    const frame = h("div", { class: "diagram-frame" });
    frame.append(
      h("div", { class: "diagram-bar" }, [
        h("button", {
          type: "button",
          class: "diagram-action-btn",
          title: "Download diagram as SVG",
          on: { click: function (ev) {
            ev.stopPropagation();
            downloadDiagramSvg(picture, exportMeta);
          } },
        }, ["SVG"]),
        h("button", {
          type: "button",
          class: "diagram-action-btn",
          title: "Download diagram as 2× Retina PNG",
          on: { click: function (ev) {
            ev.stopPropagation();
            downloadDiagramPng(picture, exportMeta);
          } },
        }, ["PNG 2×"]),
        h("button", {
          type: "button",
          class: "expand-btn",
          on: { click: function (ev) {
            ev.stopPropagation();
            toggleExpand(frame);
          } },
        }, ["Expand"]),
      ]),
      h("div", { class: "expand-stage" }, [picture])
    );
    releaseWheel(frame);
    return frame;
  }

  function diagramPicture(diagram, selected, onselect, exportMeta) {
    const host = h("div", { class: "diagram" });
    const frame = diagramFrame(host, exportMeta);
    const source = diagram.mermaid || "";
    if (source && window.mermaid && window.mermaid.render) {
      applyMermaidTheme();
      const id = "spdiag" + (++diagramSeq);
      window.mermaid.render(id, source).then(function (result) {
        const holder = document.createElement("div");
        holder.innerHTML = result.svg;
        const svg = holder.querySelector("svg");
        host.replaceChildren();
        if (!svg) {
          host.append(h("pre", {}, [source]));
          return;
        }
        sizeDiagram(svg);
        wireDiagram(svg, selected, onselect);
        host.append(svg);
      }).catch(function () {
        host.replaceChildren(h("pre", {}, [source]));
      });
    } else if (source) {
      host.append(h("pre", {}, [source]));
    }
    return frame;
  }

  function mermaidSource(rec, index, source) {
    if (!source) return null;
    const key = "src:" + rec.id + ":" + index;
    const open = !!expanded[key];
    return h("div", { class: "mermaid-source" }, [
      h("button", {
        type: "button",
        class: "more",
        on: { click: function () { expanded[key] = !open; rerender(false); } },
      }, [open ? "Hide Mermaid source ↑" : "View Mermaid source ↓"]),
      open ? h("pre", {}, [source]) : null,
    ]);
  }

  function diagramBlock(rec, selected, onselect) {
    const list = rec.diagrams || [];
    if (!list.length) return h("p", { class: "note" }, ["No diagram declared on this id."]);
    let index = parseInt(parse().query.get("dg") || "0", 10);
    if (!(index >= 0 && index < list.length)) index = 0;
    const diagram = list[index];
    const source = diagram.mermaid || "";
    const isAuto = !!diagram.auto_projected;
    function pick(i) {
      go("id/" + encodeURIComponent(rec.id), { proj: "diagrams", dg: String(i) });
    }
    const provText = isAuto
      ? "auto-projected · from " + (diagram.source || "structured spec fields")
      : "declared · diagrams on this id";
    const badges = diagramBadges(diagram);
    const why = selected
      ? whyBox(selected, (isAuto ? "Auto-projected in “" : "Declared in “") + (diagram.title || diagram.type || "diagram") + "”.", isAuto ? "auto-projected · diagrams" : "declared · diagrams")
      : aboutBox([
        isAuto
          ? "This diagram was auto-projected from structured spec fields because no hand-authored diagram is declared on this id."
          : "This diagram is declared Mermaid. A label that is an id can be followed.",
      ], isAuto ? "auto-projected · diagrams" : "declared · diagrams");
    return h("div", {}, [
      h("div", { class: "diag-meta" }, [
        h("span", { class: "quiet" }, [provText]),
        ...badges,
      ]),
      diagramPicker(list, index, pick),
      diagram.description ? h("p", { class: "note" }, [diagram.description]) : null,
      diagramPicture(diagram, selected, onselect, {
        filename: rec.id + "-" + (diagram.title || diagram.type || "diagram"),
        caption: "SpecPlane · " + rec.id + (diagram.title ? " · " + diagram.title : ""),
      }),
      mermaidSource(rec, index, source),
      why,
    ]);
  }


  function dataBlock(rec, graph) {
    const contracts = ((((graph || {}).perspectives || {}).quality || {}).contracts) || [];
    const mine = contracts.filter(function (item) {
      return item.subject === rec.id && item.kind === "data_models" && item.models;
    });
    if (!mine.length) return h("p", { class: "note" }, ["No data model declared on this id."]);
    const cards = [];
    mine.forEach(function (item) {
      Object.keys(item.models).forEach(function (name) {
        cards.push(h("div", { class: "col" }, [
          h("div", { class: "colhead" }, [name]),
          h("div", { class: "node" }, [modelFields(item.models[name]) || name]),
          h("div", { class: "src" }, [item.subject + " · " + (item.source || "contracts.data_models")]),
        ]));
      });
    });
    return h("div", {}, [
      h("div", { class: "quiet" }, ["declared · implementation.contracts.data_models"]),
      aboutBox([
        "Entities are declared on this id. A reference the model does not declare is left as written, not filled in.",
      ], "declared · data models"),
      expandable("graph-frame", h("div", { class: "graph" }, cards)),
    ]);
  }

  function modelFields(value) {
    if (Array.isArray(value)) return value.join(", ");
    if (value && typeof value === "object") {
      const fields = value.fields;
      return Array.isArray(fields) ? fields.join(", ") : Object.keys(value).join(", ");
    }
    if (value != null && value !== "") return String(value);
    return "";
  }

  function journeyWhy(selected, staged) {
    if (!selected) return aboutBox([
      "Stages run left to right in the order the flow declares them.",
      "A stage is not matched to a handler.",
    ], "declared · flows");
    if (staged) return whyBox(selected, "Declared as a stage on this flow. No handler is inferred.", "declared · flows.stages");
    return whyBox(selected, "Declared as a flow on this id. It has no stage list.", "declared · flows");
  }

  function stageColumns(item) {
    const stages = item.stages || [];
    const flow = item.flow_id || "flow";
    const edges = [];
    const cols = stages.map(function (stage, index) {
      const node = {
        id: stage,
        key: nodeKey(flow, stage),
        bit: "",
        epistemic: "declared",
        sub: "stage",
      };
      if (index) edges.push({ from: nodeKey(flow, stages[index - 1]), to: node.key, kind: "declared" });
      return { head: (index + 1) + " " + stage, nodes: [node] };
    });
    cols.edges = edges;
    return cols;
  }

  function flowCards(items) {
    const nodes = items.map(function (item, index) {
      const name = item.flow_id || item.detail || ("flow " + (index + 1));
      const lines = [];
      if (item.goal && item.goal !== name) lines.push(item.goal);
      outcomeLines(item.outcomes).forEach(function (line) { lines.push(line); });
      return {
        id: name,
        key: nodeKey("flow", String(index) + " " + name),
        bit: "",
        epistemic: "declared",
        sub: "flow",
        lines: lines.slice(0, 3),
      };
    });
    return [{ head: "Flows", nodes: nodes }];
  }

  function journeyBlock(rec, graph, selected, onselect) {
    const flows = productItems(graph, rec.id).filter(function (item) { return item.kind === "flow"; });
    const journeys = (((graph || {}).perspectives || {}).quality || {}).journeys || [];
    const mine = journeys.filter(function (item) { return item.subject === rec.id; });
    const staged = flows.filter(function (item) { return (item.stages || []).length; });
    const prose = flows.filter(function (item) { return !(item.stages || []).length; });
    const hit = staged.some(function (item) { return (item.stages || []).indexOf(selected) >= 0; });
    return h("div", {}, [
      h("div", { class: "quiet" }, ["declared · flows on this id"]),
      journeyWhy(selected, hit),
      ...staged.map(function (item) {
        const endings = outcomeLines(item.outcomes);
        return h("div", { class: "blk" }, [
          item.flow_id || item.goal ? h("div", { class: "blk-label" }, [item.flow_id || item.goal]) : null,
          item.goal && item.flow_id ? h("div", { class: "quiet" }, [item.goal]) : null,
          graphBlock(stageColumns(item), selected, onselect, null, "", "", ""),
          endings.length ? h("div", { class: "quiet" }, [endings.join(" · ")]) : null,
        ]);
      }),
      prose.length ? graphBlock(flowCards(prose), selected, onselect, null, "", "", "") : null,
      ...mine.map(function (item) {
        const bits = [];
        if ((item.exceptions || []).length) bits.push("exceptions: " + item.exceptions.join(", "));
        if ((item.recovery || []).length) bits.push("recovery: " + item.recovery.join(", "));
        return h("div", { class: "item" }, [
          item.flow_id || "journey",
          bits.length ? h("div", {}, [bits.join(" · ")]) : null,
          h("div", { class: "src" }, [item.subject + " · " + (item.source || "flows")]),
        ]);
      }),
    ]);
  }

  function changePage(route) {
    const change = (DATA.changes || []).filter(function (item) { return item.id === route.arg; })[0];
    if (!change) return h("p", {}, ["No change named ", route.arg]);
    const graph = (DATA.impacts || {})["change:" + change.id];
    const node = route.query.get("node") || "";
    const persp = route.query.get("persp") || "system";
    const sync = change.check_sync || {};
    const idiff = change.intent_diff || null;
    if (idiff) {
      return intentDiffChangePage(route, change, idiff, graph, sync, node, persp);
    }
    return h("div", { class: "split" }, [
      h("div", { class: "copy" }, [
        h("div", { class: "identity" }, [
          h("div", { class: "eyebrow" }, ["Change"]),
          h("div", { class: "row" }, [
            bitMark(changeState(change) === "archived" ? "archived" : "inflight"),
            h("span", { class: "id-title" + (changeState(change) === "archived" ? "" : " inflight") }, [breakable(change.id)]),
          ]),
          changeStatus(change),
        ]),
        h("div", { class: "promise" }, [
          h("div", { class: "kicker" }, ["Why"]),
          h("p", { class: "purpose" }, [change.why || ""]),
        ]),
        section("decl:" + change.id, "What the change declares", "proposal.yaml · delta.yaml · success.yaml", "", [
          promiseBlock(change),
          decisionMetaBlock(change),
          deltaBlock(change.delta),
          sensorBlock(sync),
        ], true),
        section("chk:" + change.id, "What SpecPlane checked", "check_sync · run", "", [
          block("Coverage", "check_sync", [
            h("div", { class: "item" }, [changeState(change) === "archived"
              ? "This folder is archived. It is not an open change."
              : "SpecPlane checked declared coverage. It did not verify behavior."]),
            kvRow([
              ["coverage", sync.coverage || ""],
              ["sensors", sync.sensors || ""],
              ["behavior", sync.behavior || "unverified"],
            ]),
          ]),
          block("Run", "run", [
            h("div", { class: "item" }, ["SpecPlane did not certify that an implementation satisfies the spec."]),
          ]),
        ], true),
        section("inf:" + change.id, "What SpecPlane infers", "blast", "", [
          block("Reach", "", [
            h("div", { class: "item" }, ["Ids past the ones this change names are reached by the kernel from declared links. The change does not claim them."]),
          ]),
        ], true),
        section("src:" + change.id, "Source", "the repository is the source", change.folder || ("specs/changes/" + change.id + "/"), [
          block("Files", "", changeFiles(change, sync).map(function (path) {
            return h("div", { class: "item quiet" }, [path]);
          })),
        ]),
      ]),
      h("div", { class: "stage" }, [
        switcher(change.projections || ["blast"], "blast", function () {}),
        perspectiveRow(persp, function (name) { go("change/" + change.id, { persp: name, node: node }); }),
        blastBlock(graph, "change." + change.id, node, persp, function (id) {
          go("change/" + change.id, { persp: persp, node: id });
        }),
      ]),
    ]);
  }

  function formatDiffValue(val) {
    if (val === null || val === undefined) return "(none)";
    if (typeof val === "object") {
      try { return JSON.stringify(val); } catch (err) { return String(val); }
    }
    return String(val);
  }

  function roleLegendChip(role, label, count) {
    return h("span", { class: "role-chip role-" + role }, [
      h("span", { class: "role-dot" }),
      label + (typeof count === "number" ? " (" + count + ")" : ""),
    ]);
  }

  function riskSeamBanner(idiff) {
    const risks = idiff.risks || {};
    const prompt = idiff.review_prompt || {};
    const newCaps = risks.new_capabilities || [];
    const invs = risks.foundation_invariants || [];
    const seams = risks.entity_seams || [];
    const assumps = risks.runtime_assumptions || [];
    const drifts = risks.structural_drift_warnings || [];
    const overlaps = risks.blast_overlaps || [];
    const riskTier = String(idiff.risk_tier || prompt.risk_tier || (prompt.tier === "warning" ? "governed" : (prompt.tier === "silent" ? "observe" : "review")));
    const total = newCaps.length + invs.length + seams.length + assumps.length + drifts.length + overlaps.length;
    if (!total && prompt.tier !== "warning") {
      return h("div", { class: "risk-banner risk-quiet" }, [
        h("span", { class: "risk-tier-pill tier-" + riskTier }, [riskTier]),
        h("span", { class: "risk-title" }, ["No elevated seam or invariant triggers detected on this change."]),
      ]);
    }
    const items = [];
    if (newCaps.length) {
      items.push(h("div", { class: "risk-row" }, [
        h("span", { class: "risk-tag" }, ["New capability"]),
        h("span", {}, newCaps.map(idLink)),
      ]));
    }
    invs.forEach(function (inv) {
      items.push(h("div", { class: "risk-row" }, [
        h("span", { class: "risk-tag" }, ["Invariant"]),
        h("span", {}, [h("span", { class: "mono" }, [inv.foundation || ""]), " · ", inv.id || "", ": ", inv.rule || ""]),
      ]));
    });
    seams.forEach(function (seam) {
      let detail;
      if (seam.role === "owner") {
        const usedBy = (seam.used_by_capabilities || []).join(", ");
        const cascade = (seam.delete_cascade || []).join(", ");
        detail = " (owned by " + (seam.owner || "unknown")
          + (usedBy ? " · used by " + usedBy : "")
          + (cascade ? " · cascade: " + cascade : "") + ")";
      } else {
        const cascade = (seam.delete_cascade || []).join(", ");
        detail = " (consumed by " + (seam.consumer || "unknown")
          + " · owned by " + (seam.owner || "unknown")
          + (cascade ? " · cascade: " + cascade : "") + ")";
      }
      items.push(h("div", { class: "risk-row" }, [
        h("span", { class: "risk-tag" }, ["Entity seam"]),
        h("span", {}, [h("span", { class: "mono" }, [seam.entity || ""]), detail]),
      ]));
    });
    assumps.forEach(function (item) {
      items.push(h("div", { class: "risk-row" }, [
        h("span", { class: "risk-tag" }, ["Runtime"]),
        h("span", {}, [h("span", { class: "mono" }, [item.container || ""]), ": ", item.assumption || ""]),
      ]));
    });
    const ctx = DATA.context || {};
    const knownWts = new Set((ctx.worktrees || []).map(function (w) { return String(w.id || ""); }));
    overlaps.forEach(function (ov) {
      const isDirect = ov.overlap_kind === "direct";
      const peerSlug = ov.change_id || "";
      const peerLocal = ov.source === "local" && changeById(peerSlug);
      const canJumpWt = Boolean(
        ctx.live_server
        && ov.source === "worktree"
        && ov.worktree
        && knownWts.has(String(ov.worktree))
      );
      const where = (ov.source !== "local" && ov.worktree) ? (" [" + ov.worktree + (ov.branch ? " @ " + ov.branch : "") + "]") : "";
      const shared = (ov.direct_ids || []).concat(ov.indirect_ids || []);
      let peerEl;
      if (peerLocal) {
        peerEl = h("a", { class: "mono", href: href("change/" + encodeURIComponent(peerSlug)) }, [peerSlug]);
      } else if (canJumpWt) {
        const jumpHref = "?wt=" + encodeURIComponent(String(ov.worktree)) + "#" + href("change/" + encodeURIComponent(peerSlug)).slice(1);
        peerEl = h("a", {
          class: "mono overlap-jump",
          href: jumpHref,
          on: {
            click: function (ev) {
              if (ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey || ev.button !== 0) return;
              ev.preventDefault();
              switchTarget("wt", String(ov.worktree), { targetRoute: "change/" + encodeURIComponent(peerSlug) });
            },
          },
        }, [peerSlug]);
      } else {
        peerEl = h("span", { class: "mono" }, [peerSlug]);
      }
      items.push(h("div", { class: "risk-row" }, [
        h("span", { class: "risk-tag " + (isDirect ? "risk-tag-overlap-direct" : "risk-tag-warn") }, [
          isDirect ? "Direct overlap" : "Blast overlap",
        ]),
        h("span", {}, [
          peerEl,
          where,
          shared.length ? (" · " + shared.join(", ")) : "",
        ]),
      ]));
    });
    drifts.forEach(function (warn) {
      items.push(h("div", { class: "risk-row" }, [
        h("span", { class: "risk-tag risk-tag-warn" }, ["Drift hint"]),
        h("span", {}, [warn]),
      ]));
    });
    return h("div", { class: "risk-banner risk-warn" }, [
      h("div", { class: "risk-head" }, [
        h("span", { class: "risk-tier-pill tier-" + riskTier }, [riskTier]),
        h("span", { class: "risk-title" }, [
          prompt.tier === "warning" ? "⚠ High-impact change — review invariants & seams" : "Seam & invariant notes",
        ]),
        (prompt.triggers || []).length
          ? h("span", { class: "quiet mono" }, [prompt.triggers.join(" · ")])
          : null,
      ]),
      h("div", { class: "risk-list" }, items),
    ]);
  }

  function intentDiffBeforeAfterTab(idiff) {
    const diffs = idiff.diffs || [];
    if (!diffs.length) {
      return h("div", { class: "gap-empty" }, ["No ADDED, MODIFIED, or REMOVED entries declared in delta.yaml."]);
    }
    const isArchived = Boolean(idiff.projection_mode && idiff.projection_mode !== "current_impact");
    const leftPaneLabel = isArchived ? "Before (at promotion)" : "Live now";
    return h("div", { class: "diff-cards" }, diffs.map(function (d) {
      const op = String(d.op || "modify").toLowerCase();
      const mode = String(d.mode || "prose");
      const before = d.before || null;
      const beforeUnavailable = Boolean(d.before_unavailable);
      const fields = d.field_diffs || [];
      const drifts = d.drift_warnings || [];
      const roleCls = op === "added" ? "role-added" : (op === "removed" || op === "retire" || op === "replace") ? "role-retired" : "role-modified";
      return h("div", { class: "diff-card" }, [
        h("div", { class: "diff-card-head" }, [
          h("span", { class: "role-chip " + roleCls }, [op.toUpperCase()]),
          d.id ? h("span", { class: "mono diff-id" }, [idLink(d.id)]) : null,
          h("span", { class: "level-pill" }, [mode]),
        ]),
        fields.length ? h("div", { class: "diff-fields" }, fields.map(function (fd) {
          const itemDiffs = Array.isArray(fd.item_diffs) ? fd.item_diffs : [];
          if (itemDiffs.length) {
            return h("div", { class: "diff-field-row diff-field-items" }, [
              h("span", { class: "mono diff-field-op" }, [fd.op || "set"]),
              h("span", { class: "mono diff-field-path" }, [fd.path || ""]),
              h("div", { class: "diff-item-lines" }, itemDiffs.map(function (line) {
                const isAdd = String(line).indexOf("+ ") === 0 || String(line).indexOf(": + ") >= 0;
                const isRem = String(line).indexOf("- ") === 0 || String(line).indexOf(": - ") >= 0;
                const cls = isAdd ? "diff-item-add" : (isRem ? "diff-item-rem" : "");
                return h("div", { class: "mono diff-item-line " + cls }, [line]);
              })),
            ]);
          }
          const beforeText = fd.before_unavailable ? "(historical unavailable)" : formatDiffValue(fd.before);
          return h("div", { class: "diff-field-row" }, [
            h("span", { class: "mono diff-field-op" }, [fd.op || "set"]),
            h("span", { class: "mono diff-field-path" }, [fd.path || ""]),
            h("span", { class: "diff-val diff-before" }, [beforeText]),
            h("span", { class: "diff-arrow" }, ["→"]),
            h("span", { class: "diff-val diff-after" }, [formatDiffValue(fd.after)]),
          ]);
        })) : null,
        h("div", { class: "diff-split" }, [
          h("div", { class: "diff-pane" }, [
            h("div", { class: "kicker" }, [leftPaneLabel]),
            before
              ? h("div", {}, [
                before.purpose ? h("div", {}, [before.purpose]) : h("div", { class: "quiet" }, ["(no live purpose text)"]),
                h("div", { class: "quiet mono diff-meta" }, [
                  [before.status ? "status: " + before.status : "", before.version ? "v" + before.version : "", before.responsibilities_count ? before.responsibilities_count + " resp." : ""].filter(Boolean).join(" · "),
                ]),
              ])
              : h("div", { class: "quiet" }, [
                beforeUnavailable
                  ? "Historical before-state unavailable"
                  : (op === "added" ? "Not yet on live specs." : "(no live spec matched)"),
              ]),
          ]),
          h("div", { class: "diff-pane" }, [
            h("div", { class: "kicker" }, ["Proposed delta"]),
            d.summary
              ? h("div", {}, [d.summary])
              : h("div", { class: "quiet" }, [fields.length ? "Structured patch only (no prose summary)." : "(no delta summary)"]),
          ]),
        ]),
        drifts.length ? h("div", { class: "diff-drifts" }, drifts.map(function (w) {
          return h("div", { class: "diff-drift-line" }, ["⚠ " + w]);
        })) : null,
      ]);
    }));
  }

  function intentDiffEvidenceTab(idiff, sync) {
    const ev = idiff.evidence || {};
    const sensors = ev.sensors || [];
    const criteria = ev.criteria || [];
    const counters = [
      ["Criteria", ev.criteria_total || 0],
      ["Sensors", ev.sensors_total || 0],
      ["Bound", ev.bound_count || 0],
      ["must_not", ev.must_not_count || 0],
      ["Passed", ev.passed_count || 0],
      ["Failed", ev.failed_count || 0],
      ["Not run", ev.not_run_count || 0],
      ["Manual", ev.manual_count || 0],
    ];
    return h("div", { class: "intent-ev" }, [
      h("div", { class: "ev-counters" }, counters.map(function (pair) {
        return h("div", { class: "ev-counter" }, [
          h("div", { class: "ev-num" }, [String(pair[1])]),
          h("div", { class: "ev-label" }, [pair[0]]),
        ]);
      })),
      ev.stale ? h("div", { class: "risk-banner risk-warn" }, [
        h("div", { class: "risk-title" }, ["⚠ Committed evidence.json is stale (" + (ev.stale_reasons || []).join(", ") + ")."]),
      ]) : null,
      sensors.length ? h("table", { class: "index ev-table" }, [
        h("thead", {}, [
          h("tr", {}, [
            h("th", {}, ["Sensor"]),
            h("th", {}, ["Polarity"]),
            h("th", {}, ["Claim"]),
            h("th", {}, ["Binding"]),
            h("th", {}, ["Status"]),
          ]),
        ]),
        h("tbody", {}, sensors.map(function (s) {
          const stCls = s.status === "passed" ? "lc-ok" : (s.status === "not_run" ? "lc-warn" : "lc-err");
          return h("tr", {}, [
            h("td", { class: "mono" }, [s.id || "(unnamed)"]),
            h("td", {}, [h("span", { class: "level-pill" + (s.polarity === "must_not" ? " pill-must-not" : "") }, [s.polarity || "must"])]),
            h("td", {}, [s.claim || ""]),
            h("td", { class: "mono quiet" }, [s.evidence || "none"]),
            h("td", {}, [h("span", { class: "lc-pill " + stCls }, [s.status || "not_run"])]),
          ]);
        })),
      ]) : h("div", { class: "gap-empty" }, ["No sensors declared in success.yaml."]),
      criteria.length ? block("Acceptance criteria", "success.yaml criteria", criteria.map(function (c) {
        return h("div", { class: "item" }, [
          h("span", { class: "mono" }, [c.id || ""]),
          c.promise ? h("span", { class: "quiet" }, [" · ", idLink(c.promise)]) : null,
          c.outcome ? h("div", {}, [c.outcome]) : null,
        ]);
      })) : null,
      block("Coverage & honesty", "check_sync · run", [
        h("div", { class: "item" }, ["Declared coverage and bound exits do not certify behavior. The viewer does not invoke checks."]),
        kvRow([
          ["coverage", sync.coverage || ""],
          ["sensors", sync.sensors || ""],
          ["behavior", sync.behavior || "unverified"],
        ]),
      ]),
      changeProvenanceDrawer(idiff),
    ]);
  }

  function changeProvenanceDrawer(idiff) {
    const prov = DATA.provenance || {};
    if (prov.omitted_in_export || !prov.enabled) return null;
    const slug = idiff.change_id || "";
    const promiseSet = {};
    (idiff.promise_ids || []).forEach(function (pid) { promiseSet[pid] = true; });
    const matching = (prov.events || []).filter(function (ev) {
      if (slug && ev.change_id === slug) return true;
      const targets = Array.isArray(ev.targets) ? ev.targets : [];
      return targets.some(function (t) { return !!promiseSet[t]; });
    }).slice(0, 20);
    if (!matching.length) return null;
    return h("details", { class: "prov-drawer", open: "open" }, [
      h("summary", { class: "prov-drawer-sum" }, [
        "Change Provenance (" + matching.length + " recent event" + (matching.length === 1 ? "" : "s") + ")",
      ]),
      provenanceTable(matching),
    ]);
  }

  function intentDiffDecisionTab(change, idiff) {
    const dec = idiff.decision || {};
    const adrs = dec.linked_adrs || [];
    const blocks = [];
    if (dec.exists) {
      blocks.push(block("Change decision", "decision.md", [
        h("div", { class: "item" }, [
          h("div", { class: "diag-meta" }, [
            dec.status ? h("span", { class: "lc-pill " + (dec.status === "decided" ? "lc-ok" : "lc-warn") }, [dec.status]) : null,
            ...(dec.decision_ids || []).map(function (id) { return h("span", { class: "level-pill" }, [id]); }),
          ]),
          dec.summary ? h("div", {}, [dec.summary]) : null,
          dec.body_omitted ? h("div", { class: "quiet" }, ["Decision body omitted from this export."]) : (dec.body_preview ? h("pre", { class: "dec-preview" }, [dec.body_preview]) : null),
          (dec.supersedes || []).length ? h("div", { class: "quiet mono" }, ["supersedes: " + dec.supersedes.join(", ")]) : null,
          dec.superseded_by ? h("div", { class: "quiet mono" }, ["superseded_by: " + dec.superseded_by]) : null,
        ]),
      ]));
    }
    if (adrs.length) {
      blocks.push(block("Linked ADRs", "specs/decisions/", adrs.map(function (adr) {
        return h("div", { class: "item" }, [
          h("div", { class: "diag-meta" }, [
            h("span", { class: "mono" }, [adr.id || ""]),
            adr.status ? h("span", { class: "lc-pill " + (adr.status === "decided" ? "lc-ok" : "lc-warn") }, [adr.status]) : null,
          ]),
          adr.summary ? h("div", {}, [adr.summary]) : null,
        ]);
      })));
    }
    const extra = decisionMetaBlock(Object.assign({}, change, { decision: { exists: false } }));
    if (extra) blocks.push(extra);
    if (!blocks.length) {
      return h("div", { class: "gap-empty" }, ["No decision.md or linked ADRs for this change."]);
    }
    return h("div", {}, blocks);
  }

  function themeSubgraphMermaid(source) {
    if (!source) return "";
    const dark = (document.documentElement.getAttribute("data-theme") || systemTheme()) === "dark";
    const defs = dark ? {
      added: "fill:#143322,stroke:#4ade80,color:#dcfce7,stroke-width:3px;",
      modified: "fill:#382810,stroke:#fbbf24,color:#fef3c7,stroke-width:3px;",
      retired: "fill:#3b181b,stroke:#f87171,color:#fee2e2,stroke-width:3px;",
      context: "fill:#23262d,stroke:#94a3b8,color:#e2e8f0,stroke-width:2.5px;",
      foundation: "fill:#1e222a,stroke:#cbd5e1,color:#e2e8f0,stroke-width:2.5px,stroke-dasharray:6 4;",
    } : {
      added: "fill:#ccefd9,stroke:#15803d,color:#052e16,stroke-width:3px;",
      modified: "fill:#fde3a7,stroke:#b45309,color:#451a03,stroke-width:3px;",
      retired: "fill:#fccfcf,stroke:#b91c1c,color:#450a0a,stroke-width:3px;",
      context: "fill:#e4e6eb,stroke:#64748b,color:#1e293b,stroke-width:2.5px;",
      foundation: "fill:#e4e6eb,stroke:#475569,color:#1e293b,stroke-width:2.5px,stroke-dasharray:6 4;",
    };
    return String(source).replace(
      /^(\s*classDef\s+(added|modified|retired|context|foundation)\s+)[^;]+;/gm,
      function (_m, prefix, name) { return prefix + defs[name]; }
    );
  }

  function intentDiffFlowsArchTab(route, change, subjDiags, activeTab, persp, node) {
    const drole = route.query.get("drole") || "all";
    const roles = [];
    const seen = {};
    subjDiags.forEach(function (d) {
      const r = String(d.diagram_role || d.type || "diagram").trim();
      if (r && !seen[r]) {
        seen[r] = true;
        roles.push(r);
      }
    });
    const activeRole = drole !== "all" && seen[drole] ? drole : "all";
    const shown = activeRole === "all"
      ? subjDiags
      : subjDiags.filter(function (d) {
        return String(d.diagram_role || d.type || "diagram").trim() === activeRole;
      });
    const onSelectNode = function (id) {
      if (DATA.records && DATA.records[id]) go("id/" + encodeURIComponent(id));
    };
    return h("div", { class: "flows-arch-wrap" }, [
      roles.length > 1 ? h("div", { class: "flows-role-bar" }, [
        h("button", {
          type: "button",
          class: "pill" + (activeRole === "all" ? " on" : ""),
          on: { click: function () { go("change/" + change.id, { itab: activeTab, persp: persp, node: node, drole: "all" }); } },
        }, ["All (" + subjDiags.length + ")"]),
        ...roles.map(function (r) {
          const count = subjDiags.filter(function (d) {
            return String(d.diagram_role || d.type || "diagram").trim() === r;
          }).length;
          return h("button", {
            type: "button",
            class: "pill" + (activeRole === r ? " on" : ""),
            on: { click: function () { go("change/" + change.id, { itab: activeTab, persp: persp, node: node, drole: r }); } },
          }, [r + " (" + count + ")"]);
        }),
      ]) : null,
      h("div", { class: "flows-arch-list" }, shown.map(function (d) {
        const mode = String(d.preview_mode || "live");
        return h("div", { class: "flow-card" }, [
          h("div", { class: "flow-card-head" }, [
            h("div", { class: "flow-card-title" }, [
              idLink(d.spec_id),
              h("span", { class: "flow-title-text" }, [d.title || ""]),
            ]),
            h("div", { class: "diag-meta" }, [
              diagramBadges(d),
              mode === "live_vs_proposed" ? h("span", { class: "lc-pill pill-proposed" }, ["Live vs. Proposed"]) : null,
              mode === "proposed_only" ? h("span", { class: "lc-pill pill-proposed" }, ["Proposed"]) : null,
            ]),
          ]),
          d.description ? h("div", { class: "quiet" }, [d.description]) : null,
          mode === "live_vs_proposed"
            ? h("div", { class: "flows-compare" }, [
              h("div", { class: "flow-pane" }, [
                h("div", { class: "kicker" }, ["Live now"]),
                diagramPicture({ mermaid: d.live_mermaid || "" }, node, onSelectNode, {
                  filename: change.id + "-" + d.spec_id + "-" + (d.title || "flow") + "-live",
                  caption: "SpecPlane · " + change.id + " · " + d.spec_id + " · " + (d.title || "Flow") + " (Live)",
                }),
              ]),
              h("div", { class: "flow-pane" }, [
                h("div", { class: "kicker" }, ["Proposed (patched)"]),
                diagramPicture({ mermaid: d.proposed_mermaid || "" }, node, onSelectNode, {
                  filename: change.id + "-" + d.spec_id + "-" + (d.title || "flow") + "-proposed",
                  caption: "SpecPlane · " + change.id + " · " + d.spec_id + " · " + (d.title || "Flow") + " (Proposed)",
                }),
              ]),
            ])
            : diagramPicture({ mermaid: d.mermaid || d.proposed_mermaid || "" }, node, onSelectNode, {
              filename: change.id + "-" + d.spec_id + "-" + (d.title || "flow"),
              caption: "SpecPlane · " + change.id + " · " + d.spec_id + " · " + (d.title || "Flow"),
            }),
        ]);
      })),
    ]);
  }

  function intentDiffChangePage(route, change, idiff, graph, sync, node, persp) {
    const subjDiags = idiff.subject_diagrams || [];
    const allowedTabs = ["before_after", "evidence", "decision"];
    const tabItems = [
      ["before_after", "Before / After"],
      ["evidence", "Criteria & Evidence"],
      ["decision", "Decision & Tradeoffs"],
    ];
    if (subjDiags.length) {
      allowedTabs.push("flows_arch");
      tabItems.push(["flows_arch", "Flows & Architecture (" + subjDiags.length + ")"]);
    }
    const itab = route.query.get("itab") || "before_after";
    const activeTab = allowedTabs.indexOf(itab) >= 0 ? itab : "before_after";
    const sg = idiff.subgraph || { nodes: [], edges: [], counts: {} };
    const counts = sg.counts || {};
    const prompt = idiff.review_prompt || {};
    const riskTier = String(idiff.risk_tier || prompt.risk_tier || (prompt.tier === "warning" ? "governed" : (prompt.tier === "silent" ? "observe" : "review")));
    let tabBody;
    if (activeTab === "evidence") tabBody = intentDiffEvidenceTab(idiff, sync);
    else if (activeTab === "decision") tabBody = intentDiffDecisionTab(change, idiff);
    else if (activeTab === "flows_arch") tabBody = intentDiffFlowsArchTab(route, change, subjDiags, activeTab, persp, node);
    else tabBody = intentDiffBeforeAfterTab(idiff);

    return h("div", { class: "intent-page" }, [
      h("div", { class: "intent-head" }, [
        h("div", { class: "identity" }, [
          h("div", { class: "eyebrow" }, ["Change · Intent Diff"]),
          h("div", { class: "row" }, [
            bitMark(changeState(change) === "archived" ? "archived" : "inflight"),
            h("span", { class: "id-title" + (changeState(change) === "archived" ? "" : " inflight") }, [breakable(change.id)]),
            prompt.tier === "warning" ? h("span", { class: "lc-pill lc-warn" }, ["review recommended"]) : null,
          ]),
          changeStatus(change),
        ]),
        h("div", { class: "promise" }, [
          h("div", { class: "kicker" }, ["Why"]),
          h("p", { class: "purpose" }, [change.why || ""]),
        ]),
      ]),
      h("div", { class: "intent-hero" }, [
        h("div", { class: "intent-hero-head" }, [
          h("span", { class: "kicker" }, ["Affected Subgraph"]),
          h("div", { class: "intent-legend" }, [
            roleLegendChip("added", "Added", counts.added || 0),
            roleLegendChip("modified", "Modified", counts.modified || 0),
            roleLegendChip("retired", "Retired", counts.retired || 0),
            roleLegendChip("context", "Context", counts.context || 0),
            h("span", { class: "role-chip role-foundation" }, ["Foundation (terminal)"]),
          ]),
        ]),
        idiff.subgraph_mermaid
          ? diagramPicture(
            { mermaid: themeSubgraphMermaid(idiff.subgraph_mermaid) },
            node,
            function (id) {
              if (DATA.records && DATA.records[id]) go("id/" + encodeURIComponent(id));
            },
            {
              filename: change.id + "-affected-subgraph",
              caption: "SpecPlane · " + change.id + " · Affected Subgraph" + (riskTier ? " · " + riskTier : ""),
            }
          )
          : h("div", { class: "gap-empty" }, ["No affected nodes declared."]),
        riskSeamBanner(idiff),
      ]),
      h("div", { class: "intent-tabs", role: "tablist" }, tabItems.map(function (pair) {
        const key = pair[0];
        return h("button", {
          type: "button",
          class: "intent-tab" + (activeTab === key ? " on" : ""),
          role: "tab",
          on: {
            click: function () {
              go("change/" + change.id, { itab: key, persp: persp, node: node });
            },
          },
        }, [pair[1]]);
      })),
      h("div", { class: "intent-tab-body" }, [tabBody]),
      section("blast:" + change.id, "Interactive 5-Perspective Blast", "system · product · quality · governance · ownership", "", [
        perspectiveRow(persp, function (name) {
          go("change/" + change.id, { itab: activeTab, persp: name, node: node });
        }),
        blastBlock(graph, "change." + change.id, node, persp, function (id) {
          go("change/" + change.id, { itab: activeTab, persp: persp, node: id });
        }),
      ], false),
      section("src:" + change.id, "Source", "the repository is the source", change.folder || ("specs/changes/" + change.id + "/"), [
        block("Files", "", changeFiles(change, sync).map(function (path) {
          return h("div", { class: "item quiet" }, [path]);
        })),
      ], false),
    ]);
  }

  function decisionMetaBlock(change) {
    const dec = change && change.decision;
    const def = change && change.deferred;
    const rec = change && change.recovery;
    const rows = [];
    if (dec && dec.exists) {
      rows.push(h("div", { class: "item" }, [
        h("div", { class: "diag-meta" }, [
          dec.status ? h("span", { class: "lc-pill " + (dec.status === "decided" ? "lc-ok" : "lc-warn") }, [dec.status]) : null,
          ...(dec.decision_ids || []).map(function (id) { return h("span", { class: "level-pill" }, [id]); }),
        ]),
        dec.summary ? h("div", {}, [dec.summary]) : null,
        (dec.supersedes || []).length ? h("div", { class: "quiet mono" }, ["supersedes: " + dec.supersedes.join(", ")]) : null,
        dec.superseded_by ? h("div", { class: "quiet mono" }, ["superseded_by: " + dec.superseded_by]) : null,
      ]));
    }
    if (def) {
      rows.push(h("div", { class: "item" }, [
        h("div", {}, kvLines([
          ["deferred", def.reason || ""],
          ["owner", def.owner || ""],
          ["trigger", def.trigger || ""],
          ["due", def.due || ""],
        ])),
      ]));
    }
    if (rec) {
      rows.push(h("div", { class: "item" }, [
        h("div", {}, kvLines([
          ["recovery", rec.label || ""],
          ["pr", rec.source_pull_request != null ? String(rec.source_pull_request) : ""],
          ["commit", rec.source_commit || ""],
        ])),
      ]));
    }
    if (change && change.has_attempted) {
      rows.push(h("div", { class: "item quiet" }, ["Includes attempted: notes from exploration."]));
    }
    if (!rows.length) return null;
    return block("Decision & Governance", "decision.md · proposal.yaml", rows);
  }

  function timelineIndex() {
    const tl = DATA.timeline || { entries: [] };
    const entries = tl.entries || [];
    const kinds = {};
    const lifecycles = {};
    entries.forEach(function (e) {
      if (e.kind) kinds[e.kind] = true;
      if (e.lifecycle) lifecycles[e.lifecycle] = true;
    });
    const q = findText.trim().toLowerCase();
    const filtered = entries.filter(function (e) {
      if (timelineKindFilter !== "all" && String(e.kind || "") !== timelineKindFilter) return false;
      if (timelineLifecycleFilter !== "all" && String(e.lifecycle || "") !== timelineLifecycleFilter) return false;
      if (timelineDecisionsOnly && !((e.decision_ids || []).length || e.decision_status || e.decision_summary)) return false;
      if (!q) return true;
      const hay = [
        e.id || "",
        e.summary || "",
        e.decision_summary || "",
        (e.decision_ids || []).join(" "),
        (e.touched_ids || []).join(" "),
      ].join(" ").toLowerCase();
      return hay.indexOf(q) >= 0;
    });

    const groups = [];
    const byDate = {};
    filtered.forEach(function (entry) {
      const key = entry.date || "Undated";
      if (!byDate[key]) {
        byDate[key] = [];
        groups.push({ date: key, items: byDate[key] });
      }
      byDate[key].push(entry);
    });

    return h("section", { class: "timeline-index" }, [
      h("div", { class: "lede" }, [
        h("h1", {}, ["Timeline"]),
        h("p", { class: "note" }, ["Chronological ledger joining change packets, direct changelogs, and specs/decisions/ ADRs."]),
      ]),
      h("div", { class: "tools" }, [
        h("div", { class: "tools-right" }, [
          h("select", {
            class: "filter-select",
            label: "Filter timeline kind",
            on: { change: function (ev) { timelineKindFilter = ev.target.value; rerender(false); } },
          }, [
            h("option", { value: "all", selected: timelineKindFilter === "all" }, ["All kinds"]),
            ...Object.keys(kinds).sort().map(function (k) {
              return h("option", { value: k, selected: timelineKindFilter === k }, [k]);
            }),
          ]),
          h("select", {
            class: "filter-select",
            label: "Filter timeline lifecycle",
            on: { change: function (ev) { timelineLifecycleFilter = ev.target.value; rerender(false); } },
          }, [
            h("option", { value: "all", selected: timelineLifecycleFilter === "all" }, ["All lifecycles"]),
            ...Object.keys(lifecycles).sort().map(function (lc) {
              return h("option", { value: lc, selected: timelineLifecycleFilter === lc }, [lc]);
            }),
          ]),
          h("button", {
            type: "button",
            class: "expand-btn" + (timelineDecisionsOnly ? " on" : ""),
            on: { click: function () { timelineDecisionsOnly = !timelineDecisionsOnly; rerender(false); } },
          }, [timelineDecisionsOnly ? "Decisions only: ON" : "Decisions only"]),
        ]),
        h("input", {
          id: "find",
          class: "find",
          type: "search",
          placeholder: "Filter timeline by id, summary, decision, or spec",
          value: findText,
          on: { input: function (ev) { findText = ev.target.value; rerender(true); } },
        }),
      ]),
      h("div", { class: "quiet" }, [plural(filtered.length, "entry", "entries") + " shown"]),
      ...(groups.length ? groups.map(function (grp) {
        return h("div", { class: "bucket tl-group" }, [
          h("h2", { class: "tl-date" }, [grp.date]),
          h("div", { class: "tl-list" }, grp.items.map(function (entry) {
            const linkNode = entry.source === "change"
              ? h("a", { class: "mono", href: href("change/" + entry.id) }, [breakable(entry.id)])
              : h("span", { class: "mono" }, [breakable(entry.id)]);
            return h("div", { class: "item tl-card" }, [
              h("div", { class: "diag-meta" }, [
                linkNode,
                h("span", { class: "level-pill" }, [entry.source || "change"]),
                entry.kind ? h("span", { class: "level-pill" }, [entry.kind]) : null,
                entry.lifecycle ? h("span", { class: "lc-pill " + (entry.lifecycle === "promoted" || entry.lifecycle === "live" || entry.lifecycle === "decided" ? "lc-ok" : "lc-warn") }, [entry.lifecycle]) : null,
                entry.breaking ? h("span", { class: "lc-pill lc-danger" }, ["BREAKING"]) : null,
              ]),
              entry.summary ? h("div", {}, [entry.summary]) : null,
              (entry.touched_ids || []).length ? h("div", { class: "ids" }, entry.touched_ids.map(idLink)) : null,
              ((entry.decision_ids || []).length || entry.decision_summary) ? h("div", { class: "quiet" }, [
                "Decisions" + ((entry.decision_ids || []).length ? " (" + entry.decision_ids.join(", ") + ")" : "") + (entry.decision_summary ? ": " + entry.decision_summary : ""),
              ]) : null,
              (entry.supersedes || []).length ? h("div", { class: "quiet mono" }, ["supersedes: " + entry.supersedes.join(", ")]) : null,
              entry.superseded_by ? h("div", { class: "quiet mono" }, ["superseded_by: " + entry.superseded_by]) : null,
            ]);
          })),
        ]);
      }) : [h("p", { class: "quiet" }, ["No timeline entries match the current filter."])]),
    ]);
  }

  function decisionsIndex() {
    const adrs = DATA.decisions || [];
    const changeDecs = (DATA.changes || []).filter(function (c) {
      return c.decision && c.decision.exists;
    });
    const statuses = {};
    adrs.forEach(function (d) { if (d.status) statuses[d.status] = true; });
    changeDecs.forEach(function (c) { if (c.decision && c.decision.status) statuses[c.decision.status] = true; });
    const q = findText.trim().toLowerCase();

    function matchRow(parts) {
      if (!q) return true;
      return parts.join(" ").toLowerCase().indexOf(q) >= 0;
    }

    const filteredAdrs = adrs.filter(function (d) {
      if (decisionStatusFilter !== "all" && String(d.status || "") !== decisionStatusFilter) return false;
      return matchRow([d.id || "", d.title || "", d.summary || "", d.domain || "", (d.affected_spec_ids || []).join(" ")]);
    });
    const filteredChangeDecs = changeDecs.filter(function (c) {
      const dec = c.decision || {};
      if (decisionStatusFilter !== "all" && String(dec.status || "") !== decisionStatusFilter) return false;
      return matchRow([c.id || "", dec.summary || "", (dec.decision_ids || []).join(" "), (c.promise_ids || []).join(" ")]);
    });

    return h("section", { class: "decisions-index" }, [
      h("div", { class: "lede" }, [
        h("h1", {}, ["Decisions"]),
        h("p", { class: "note" }, ["Canonical ADRs under specs/decisions/ alongside per-change decision.md records."]),
      ]),
      h("div", { class: "tools" }, [
        h("select", {
          class: "filter-select",
          label: "Filter decision status",
          on: { change: function (ev) { decisionStatusFilter = ev.target.value; rerender(false); } },
        }, [
          h("option", { value: "all", selected: decisionStatusFilter === "all" }, ["All statuses"]),
          ...Object.keys(statuses).sort().map(function (st) {
            return h("option", { value: st, selected: decisionStatusFilter === st }, [st]);
          }),
        ]),
        h("input", {
          id: "find",
          class: "find",
          type: "search",
          placeholder: "Filter decisions by id, summary, domain, or spec",
          value: findText,
          on: { input: function (ev) { findText = ev.target.value; rerender(true); } },
        }),
      ]),
      h("div", { class: "bucket" }, [
        h("div", { class: "bucket-head" }, [
          h("h2", {}, ["Architecture Decision Records (specs/decisions/)"]),
          h("span", { class: "bucket-key" }, [String(filteredAdrs.length)]),
        ]),
        filteredAdrs.length ? h("div", { class: "tl-list" }, filteredAdrs.map(function (d) {
          return h("div", { class: "item tl-card" }, [
            h("div", { class: "diag-meta" }, [
              h("span", { class: "mono" }, [breakable(d.id)]),
              d.status ? h("span", { class: "lc-pill " + (d.status === "accepted" || d.status === "decided" ? "lc-ok" : "lc-warn") }, [d.status]) : null,
              d.domain ? h("span", { class: "level-pill" }, [d.domain]) : null,
              d.date ? h("span", { class: "quiet" }, [d.date]) : null,
            ]),
            d.summary ? h("div", {}, [d.summary]) : null,
            (d.affected_spec_ids || []).length ? h("div", { class: "ids" }, d.affected_spec_ids.map(idLink)) : null,
            (d.supersedes || []).length ? h("div", { class: "quiet mono" }, ["supersedes: " + d.supersedes.join(", ")]) : null,
            (d.superseded_by || []).length ? h("div", { class: "quiet mono" }, ["superseded_by: " + d.superseded_by.join(", ")]) : null,
            d.ref ? h("div", { class: "src" }, [d.ref]) : null,
          ]);
        })) : h("div", { class: "gap-empty" }, ["No matching ADR files under specs/decisions/."]),
      ]),
      h("div", { class: "bucket" }, [
        h("div", { class: "bucket-head" }, [
          h("h2", {}, ["Change Decisions (decision.md)"]),
          h("span", { class: "bucket-key" }, [String(filteredChangeDecs.length)]),
        ]),
        filteredChangeDecs.length ? h("div", { class: "tl-list" }, filteredChangeDecs.map(function (c) {
          const dec = c.decision || {};
          return h("div", { class: "item tl-card" }, [
            h("div", { class: "diag-meta" }, [
              h("a", { class: "mono", href: href("change/" + c.id) }, [breakable(c.id)]),
              dec.status ? h("span", { class: "lc-pill " + (dec.status === "decided" ? "lc-ok" : "lc-warn") }, [dec.status]) : null,
              c.opened ? h("span", { class: "quiet" }, [c.opened]) : null,
              ...(dec.decision_ids || []).map(function (id) { return h("span", { class: "level-pill" }, [id]); }),
            ]),
            dec.summary ? h("div", {}, [dec.summary]) : null,
            (c.promise_ids || []).length ? h("div", { class: "ids" }, c.promise_ids.map(idLink)) : null,
            (dec.supersedes || []).length ? h("div", { class: "quiet mono" }, ["supersedes: " + dec.supersedes.join(", ")]) : null,
            dec.superseded_by ? h("div", { class: "quiet mono" }, ["superseded_by: " + dec.superseded_by]) : null,
          ]);
        })) : h("div", { class: "gap-empty" }, ["No change decision records found."]),
      ]),
    ]);
  }

  function isEmbedMode(route) {
    try {
      const sp = new URLSearchParams(location.search || "");
      if (sp.get("embed") === "1") return true;
    } catch (err) { /* ignore */ }
    return !!(route && route.query && route.query.get("embed") === "1");
  }

  function applyInitialSearchRoute() {
    try {
      const sp = new URLSearchParams(location.search || "");
      const focus = sp.get("focus") || "";
      const tab = sp.get("tab") || sp.get("proj") || "";
      if (location.hash && location.hash !== "#" && location.hash !== "#live") return;
      if (focus) {
        if (DATA.records && DATA.records[focus]) {
          location.hash = href("id/" + encodeURIComponent(focus), tab ? { proj: tab } : {}).slice(1);
          return;
        }
        if (changeById(focus)) {
          const cQuery = {};
          if (tab === "change" || !tab) {
            cQuery.itab = sp.get("itab") || "before_after";
          } else {
            cQuery.proj = tab;
          }
          location.hash = href("change/" + encodeURIComponent(focus), cQuery).slice(1);
          return;
        }
      }
      if (tab && ["live", "changes", "timeline", "decisions", "gaps", "activity"].indexOf(tab) >= 0) {
        location.hash = "#" + tab;
      }
    } catch (err) { /* ignore */ }
  }

  function promiseBlock(change) {
    const ids = change.promise_ids || [];
    if (!ids.length) return null;
    return block("Promise ids", "proposal.yaml promise_ids", [
      h("div", { class: "item" }, [h("div", { class: "ids" }, ids.map(idLink))]),
    ]);
  }

  function deltaClaim(key) {
    if (key === "ADDED") return "not on the live spec yet";
    if (key === "MODIFIED") return "the live promise changes";
    if (key === "REMOVED") return "leaves the live spec";
    if (key === "RENAMED") return "the name changes";
    return "";
  }

  function deltaBlock(delta) {
    const keys = delta ? Object.keys(delta) : [];
    if (!keys.length) return null;
    const rows = [];
    keys.forEach(function (key) {
      (delta[key] || []).forEach(function (line) {
        if (typeof line === "string") line = { text: line };
        rows.push(h("div", { class: "item" }, [
          line.text ? h("div", {}, [line.text]) : null,
          h("div", {}, kvLines([
            ["claim", deltaClaim(key)],
            ["id", line.id ? idLink(line.id) : ""],
            ["group", line.group || ""],
          ])),
        ]));
      });
    });
    if (!rows.length) return null;
    return block("Delta", "delta.yaml", rows);
  }

  function sensorBlock(sync) {
    const rows = (sync && sync.sensor_rows) || [];
    if (!rows.length) return block("Success sensors", "success.yaml sensors", [
      h("div", { class: "item" }, ["No success sensor declared."]),
    ]);
    return block("Success sensors", "success.yaml sensors", rows.map(function (row) {
      return h("div", { class: "item" }, [
        row.must ? h("div", { class: "sensor" }, [row.must]) : null,
        h("div", {}, kvLines([
          ["id", row.id || ""],
          ["promise", row.promise ? idLink(row.promise) : ""],
          ["bound check", row.bound_check || "none · not_run"],
        ])),
      ]);
    }));
  }

  function changeFiles(change, sync) {
    const folder = change.folder || ("specs/changes/" + change.id + "/");
    const names = ["proposal.yaml"];
    if (change.delta && Object.keys(change.delta).length) names.push("delta.yaml");
    if (((sync && sync.sensor_rows) || []).length) names.push("success.yaml");
    return names.map(function (name) { return folder + name; });
  }

  function rerender(keepFind) {
    const input = document.getElementById("find");
    const pos = keepFind && input ? input.selectionStart : null;
    render();
    if (keepFind) {
      const next = document.getElementById("find");
      if (next) {
        next.focus();
        next.selectionStart = next.selectionEnd = pos;
      }
    }
  }

  function render() {
    closeExpand();
    const route = parse();
    if (document.body) document.body.classList.toggle("embed-mode", isEmbedMode(route));
    let body;
    if (route.kind === "changes") body = changesIndex(route);
    else if (route.kind === "timeline") body = timelineIndex(route);
    else if (route.kind === "decisions") body = decisionsIndex(route);
    else if (route.kind === "gaps") body = gapsIndex();
    else if (route.kind === "activity") body = activityIndex();
    else if (route.kind === "id") body = recordPage(route);
    else if (route.kind === "change") body = changePage(route);
    else body = liveIndex(route);
    document.getElementById("app").replaceChildren(shell(route, body));
    paintMapEdges();
  }

  function getActiveTargetFromUrl() {
    try {
      const sp = new URLSearchParams(location.search || "");
      const ref = (sp.get("ref") || "").trim();
      if (ref) return { kind: "ref", value: ref };
      const wt = (sp.get("wt") || "").trim();
      if (wt) return { kind: "wt", value: wt };
    } catch (err) { /* ignore */ }
    return { kind: "default", value: "" };
  }

  function currentPayloadScriptUrl(kind, value, extraVersion) {
    const q = new URLSearchParams();
    if (kind === "ref" && value) {
      q.set("ref", String(value));
    } else if (kind === "wt" && value) {
      q.set("wt", String(value));
    }
    q.set("v", String(extraVersion != null && extraVersion !== "" ? extraVersion : Date.now()));
    return "payload.js?" + q.toString();
  }

  function resolveActiveTarget() {
    const ctx = DATA.context || {};
    if (ctx.mode === "snapshot" && ctx.ref) {
      return { kind: "ref", value: String(ctx.ref) };
    }
    if (ctx.worktree) {
      return { kind: "wt", value: String(ctx.worktree) };
    }
    return getActiveTargetFromUrl();
  }

  function loadPayloadScriptUrl(scriptUrl, onLoad, onError) {
    const tag = document.createElement("script");
    tag.src = scriptUrl;
    tag.async = false;
    tag.onload = function () {
      const next = window.SPECPLANE_VIEW;
      tag.remove();
      if (!next || typeof next !== "object") {
        if (onError) onError();
        return;
      }
      if (onLoad) onLoad(next);
    };
    tag.onerror = function () {
      tag.remove();
      if (onError) onError();
    };
    document.body.appendChild(tag);
  }

  function switchTarget(kind, value, opts) {
    if (!location || String(location.protocol || "").indexOf("http") !== 0) return;
    const scriptUrl = currentPayloadScriptUrl(kind, value, Date.now());
    loadPayloadScriptUrl(scriptUrl, function (next) {
      try {
        const sp = new URLSearchParams(location.search || "");
        sp.delete("wt");
        sp.delete("ref");
        sp.delete("focus");
        sp.delete("tab");
        sp.delete("itab");
        if (kind === "ref") sp.set("ref", String(value || ""));
        else if (kind === "wt") sp.set("wt", String(value || ""));
        const nextSearch = sp.toString();
        const newUrl = location.pathname + (nextSearch ? ("?" + nextSearch) : "") + (location.hash || "#live");
        if (history && history.replaceState) history.replaceState(null, "", newUrl);
      } catch (err) { /* ignore */ }
      DATA = next;
      if (opts && opts.targetRoute) {
        location.hash = "#" + String(opts.targetRoute).replace(/^#/, "");
        return;
      }
      const route = parseRoute();
      if (route.kind === "id" && !(DATA.records && DATA.records[route.arg])) {
        location.hash = "#live";
        return;
      }
      if (route.kind === "change" && !changeById(route.arg)) {
        location.hash = "#changes";
        return;
      }
      rerender(false);
    });
  }

  function reloadPayloadScript(version) {
    loadPayloadScriptUrl("payload.js?v=" + encodeURIComponent(String(version || Date.now())), function (next) {
      const keepFind = !!(document.activeElement && document.activeElement.id === "find");
      DATA = next;
      rerender(keepFind);
    });
  }

  function reloadActivePayload(version) {
    const ctx = DATA.context || {};
    if (ctx.live_server && location && String(location.protocol || "").indexOf("http") === 0) {
      const target = resolveActiveTarget();
      const scriptUrl = currentPayloadScriptUrl(target.kind, target.value, version);
      loadPayloadScriptUrl(
        scriptUrl,
        function (next) {
          const keepFind = !!(document.activeElement && document.activeElement.id === "find");
          DATA = next;
          rerender(keepFind);
        },
        function () {
          reloadPayloadScript(version);
        }
      );
      return;
    }
    reloadPayloadScript(version);
  }

  function connectLiveEvents() {
    if (!DATA.context || (!DATA.context.watch && !DATA.context.live_server)) return;
    if (typeof EventSource === "undefined" || !location || String(location.protocol || "").indexOf("http") !== 0) return;
    let source;
    try {
      source = new EventSource("/events");
    } catch (err) {
      return;
    }
    source.addEventListener("update", function (ev) {
      let version = Date.now();
      try {
        const meta = JSON.parse(ev.data || "{}");
        if (meta && meta.version != null) version = meta.version;
      } catch (err) { /* fallback to timestamp */ }
      reloadActivePayload(version);
    });
  }

  function focusSearch() {
    let input = document.getElementById("find");
    if (!input) {
      go("live");
      input = document.getElementById("find");
    }
    if (input) {
      input.focus();
      input.select();
    }
  }

  const expandBackdrop = h("div", { class: "expand-backdrop", on: { click: closeExpand } });
  expandBackdrop.hidden = true;
  document.body.appendChild(expandBackdrop);
  window.addEventListener("hashchange", function () { render(); });
  document.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape") {
      closeExpand();
      if (document.activeElement && document.activeElement.id === "find") {
        document.activeElement.blur();
      }
      return;
    }
    if (ev.key === "/" && !ev.ctrlKey && !ev.metaKey && !ev.altKey) {
      const tag = (ev.target && ev.target.tagName ? ev.target.tagName : "").toLowerCase();
      if (tag === "input" || tag === "textarea" || tag === "select" || (ev.target && ev.target.isContentEditable)) return;
      ev.preventDefault();
      focusSearch();
    }
  });
  function bootstrapViewer() {
    const target = getActiveTargetFromUrl();
    const ctx = DATA.context || {};
    const needTargetLoad = Boolean(
      ctx.live_server
      && location
      && String(location.protocol || "").indexOf("http") === 0
      && (
        target.kind === "ref"
        || (target.kind === "wt" && target.value && target.value !== ctx.worktree)
      )
    );
    function finishBootstrap() {
      applyInitialSearchRoute();
      render();
      connectLiveEvents();
    }
    if (!needTargetLoad) {
      finishBootstrap();
      return;
    }
    loadPayloadScriptUrl(
      currentPayloadScriptUrl(target.kind, target.value, Date.now()),
      function (next) {
        DATA = next;
        finishBootstrap();
      },
      function () {
        finishBootstrap();
      }
    );
  }

  bootstrapViewer();
})();
