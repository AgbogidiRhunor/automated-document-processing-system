(function () {
  "use strict";
  const root = document.getElementById("wf-builder");
  if (!root) return;

  const schema = JSON.parse(document.getElementById("wf-schema").textContent);
  const initial = JSON.parse(document.getElementById("wf-initial").textContent);
  const state = {
    trigger: initial.trigger_type || "processing_completed",
    triggerConfig: initial.trigger_config || {},
    conditions: (initial.conditions || []).map(c => ({ type: c.type, config: Object.assign({}, c.config) })),
    actions: (initial.actions || []).map(a => ({ type: a.type, config: Object.assign({}, a.config) })),
  };

  const $ = id => document.getElementById(id);
  function h(tag, attrs, ...children) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === "class") el.className = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else if (v !== false && v !== null && v !== undefined) el.setAttribute(k, v === true ? "" : v);
    }
    for (const c of children.flat()) if (c != null) el.append(c.nodeType ? c : document.createTextNode(c));
    return el;
  }

  function optionsFor(spec) {
    if (spec.kind === "category") return schema.options.category.map(o => [o.value, o.label]);
    if (spec.kind === "profile") return schema.options.profile.map(o => [o.value, o.label]);
    return spec.options || [];
  }

  function fieldInput(spec, config, onChange) {
    let value = config[spec.name];
    if (value === undefined) { value = spec.default !== undefined ? spec.default : (spec.kind === "checkbox" ? false : ""); config[spec.name] = value; }
    const id = "f" + Math.random().toString(36).slice(2, 9);
    let input;
    if (spec.kind === "select" || spec.kind === "category" || spec.kind === "profile") {
      input = h("select", { class: "select", id });
      if (spec.kind !== "profile" && !spec.required === false) { /* keep */ }
      if (spec.kind === "category") input.append(h("option", { value: "" }, "Choose…"));
      for (const [v, l] of optionsFor(spec)) {
        const opt = h("option", { value: v }, l);
        if (String(v) === String(value)) opt.selected = true;
        input.append(opt);
      }
      input.addEventListener("change", () => { config[spec.name] = input.value; onChange(); });
    } else if (spec.kind === "checkbox") {
      input = h("input", { type: "checkbox", class: "checkbox", id });
      input.checked = !!value;
      input.addEventListener("change", () => { config[spec.name] = input.checked; onChange(); });
      return h("div", { class: "field" }, h("label", { class: "check-label", for: id }, input, h("span", {}, spec.label)));
    } else if (spec.kind === "textarea") {
      input = h("textarea", { class: "input", id, rows: 2 }, value);
      input.addEventListener("input", () => { config[spec.name] = input.value; onChange(); });
    } else {
      const type = spec.kind === "number" ? "number" : spec.kind === "date" ? "date" : "text";
      input = h("input", { class: "input", id, type, value: value, placeholder: spec.placeholder || "", step: spec.kind === "number" ? "any" : false });
      input.addEventListener("input", () => { config[spec.name] = input.value; onChange(); });
    }
    return h("div", { class: "field" }, h("label", { for: id }, spec.label + (spec.required ? " *" : "")), input);
  }

  function stepCard(kind, index, list, defs, rerender) {
    const step = list[index];
    const typeSelect = h("select", { class: "select" });
    for (const [key, def] of Object.entries(defs)) {
      const opt = h("option", { value: key }, def.label);
      if (key === step.type) opt.selected = true;
      typeSelect.append(opt);
    }
    typeSelect.addEventListener("change", () => { step.type = typeSelect.value; step.config = {}; rerender(); });

    const move = (delta) => {
      const j = index + delta;
      if (j < 0 || j >= list.length) return;
      [list[index], list[j]] = [list[j], list[index]];
      rerender();
    };
    const head = h("div", { class: "wf-step-head" },
      kind === "action" ? h("span", { class: "wf-handle", title: "Drag to reorder", "aria-hidden": "true" }, "⠿") : null,
      h("span", { class: "wf-num" }, String(index + 1)),
      typeSelect,
      kind === "action" ? h("button", { type: "button", class: "icon-btn sm", title: "Move up", onclick: () => move(-1) }, "↑") : null,
      kind === "action" ? h("button", { type: "button", class: "icon-btn sm", title: "Move down", onclick: () => move(1) }, "↓") : null,
      h("button", { type: "button", class: "icon-btn sm", title: "Remove", onclick: () => { list.splice(index, 1); rerender(); } }, "✕"),
    );
    const fields = h("div", { class: "wf-fields" },
      defs[step.type].fields.map(spec => fieldInput(spec, step.config, renderSummary)));
    const card = h("div", { class: "wf-step", draggable: kind === "action" }, head, fields);

    if (kind === "action") {
      const handle = head.querySelector(".wf-handle");
      card.addEventListener("dragstart", e => {
        if (!e.target.closest(".wf-step") || !handle.matches(":hover") && e.target !== card) { /* allow */ }
        e.dataTransfer.setData("text/plain", String(index));
        e.dataTransfer.effectAllowed = "move";
        card.classList.add("dragging");
      });
      card.addEventListener("dragend", () => card.classList.remove("dragging"));
      card.addEventListener("dragover", e => { e.preventDefault(); card.classList.add("drag-over"); });
      card.addEventListener("dragleave", () => card.classList.remove("drag-over"));
      card.addEventListener("drop", e => {
        e.preventDefault();
        card.classList.remove("drag-over");
        const from = parseInt(e.dataTransfer.getData("text/plain"), 10);
        if (Number.isNaN(from) || from === index) return;
        const [moved] = list.splice(from, 1);
        list.splice(index, 0, moved);
        rerender();
      });
    }
    return card;
  }

  function renderTrigger() {
    const select = $("wf-trigger");
    select.innerHTML = "";
    for (const t of schema.triggers) {
      const opt = h("option", { value: t.value }, t.label);
      if (t.value === state.trigger) opt.selected = true;
      select.append(opt);
    }
    $("wf-trigger-help").textContent = (schema.triggers.find(t => t.value === state.trigger) || {}).help || "";
    const box = $("wf-schedule");
    box.hidden = state.trigger !== "scheduled";
    box.innerHTML = "";
    if (state.trigger === "scheduled") {
      const cfg = state.triggerConfig;
      if (!cfg.mode) cfg.mode = "once";
      const mode = h("select", { class: "select" },
        h("option", { value: "once" }, "Run once at a date and time"),
        h("option", { value: "interval" }, "Repeat at an interval"));
      mode.value = cfg.mode;
      mode.addEventListener("change", () => { state.triggerConfig = { mode: mode.value }; renderTrigger(); renderSummary(); });
      box.append(h("div", { class: "field" }, h("label", {}, "Schedule"), mode));
      if (cfg.mode === "once") {
        const dt = h("input", { class: "input", type: "datetime-local", value: (cfg.run_at || "").slice(0, 16) });
        dt.addEventListener("input", () => { cfg.run_at = dt.value; renderSummary(); });
        box.append(h("div", { class: "field" }, h("label", {}, "Run at"), dt));
      } else {
        const mins = h("input", { class: "input", type: "number", min: 5, value: cfg.interval_minutes || 1440 });
        cfg.interval_minutes = cfg.interval_minutes || 1440;
        mins.addEventListener("input", () => { cfg.interval_minutes = mins.value; renderSummary(); });
        box.append(h("div", { class: "field" }, h("label", {}, "Every (minutes)"), mins));
      }
    }
  }

  function renderList(containerId, kind, list, defs, defaultType) {
    const el = $(containerId);
    el.innerHTML = "";
    const rerender = () => { renderList(containerId, kind, list, defs, defaultType); renderSummary(); };
    list.forEach((_, i) => el.append(stepCard(kind, i, list, defs, rerender)));
    if (!list.length) el.append(h("p", { class: "muted small" }, kind === "condition" ? "No conditions — the workflow always runs." : "No actions yet."));
  }

  function describe(defs, step) {
    const def = defs[step.type];
    if (!def) return step.type;
    const bits = def.fields.map(f => step.config[f.name]).filter(v => v !== "" && v !== undefined && v !== false);
    return def.label + (bits.length ? " (" + bits.join(", ") + ")" : "");
  }

  function renderSummary() {
    const ol = $("wf-summary");
    ol.innerHTML = "";
    const trig = (schema.triggers.find(t => t.value === state.trigger) || {}).label || state.trigger;
    ol.append(h("li", { class: "flow-step flow-trigger" }, h("span", { class: "flow-tag" }, "When"), trig));
    state.conditions.forEach(c => ol.append(h("li", { class: "flow-step flow-condition" }, h("span", { class: "flow-tag" }, "If"), describe(schema.conditions, c))));
    state.actions.forEach((a, i) => ol.append(h("li", { class: "flow-step flow-action" }, h("span", { class: "flow-tag" }, String(i + 1)), describe(schema.actions, a))));
  }

  function renderAll() {
    renderTrigger();
    renderList("wf-condition-list", "condition", state.conditions, schema.conditions);
    renderList("wf-action-list", "action", state.actions, schema.actions);
    renderSummary();
  }

  $("wf-trigger").addEventListener("change", e => {
    state.trigger = e.target.value;
    if (state.trigger !== "scheduled") state.triggerConfig = {};
    renderTrigger(); renderSummary();
  });
  $("wf-add-condition").addEventListener("click", () => {
    state.conditions.push({ type: Object.keys(schema.conditions)[0], config: {} }); renderAll();
  });
  $("wf-add-action").addEventListener("click", () => {
    state.actions.push({ type: Object.keys(schema.actions)[0], config: {} }); renderAll();
  });

  $("wf-form").addEventListener("submit", () => {
    // Convert the datetime-local value to an ISO string the server understands
    $("wf-trigger-config").value = JSON.stringify(state.trigger === "scheduled" ? state.triggerConfig : {});
    $("wf-conditions").value = JSON.stringify(state.conditions);
    $("wf-actions").value = JSON.stringify(state.actions);
    const hidden = document.createElement("input");
    hidden.type = "hidden"; hidden.name = "trigger_type"; hidden.value = state.trigger;
    $("wf-form").append(hidden);
  });

  renderAll();
})();
