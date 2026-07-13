const PERIOD_KEY = "fs25-current-period";

const statusEl = document.getElementById("refresh-status");
const panels = [...document.querySelectorAll("[data-panel-section]")];
const navLinks = [...document.querySelectorAll(".nav a")];

const state = {
  stats: null,
  career: null,
  vehicles: [],
  kinds: [],
  farmlands: [],
  fields: [],
  fieldsSummary: null,
  economy: null,
  sales: [],
  salesKinds: [],
  salesSource: null,
  mods: [],
  selectedId: null,
  selectedFarmlandId: null,
  submitDraft: null,
  /**
   * Dedicated-server map.jpg may paint the playable overview inside a
   * decorative border. World ±mapSize/2 maps into the playable square.
   * Image top ≈ −Z (MAP_FLIP_Z=true if markers look mirrored). JS sets the
   * --map-scale CSS var to 1/(1−2·mapInset) so the playable region fills the
   * stage. Markers live in stage space (not inside the scaled layer) so they
   * stay circular; worldToStagePercent maps world → stage %.
   * Both values are server-configurable (MAP_INSET / MAP_FLIP_Z) and arrive
   * via /api/stats "ui"; these are the defaults until the first refresh.
   */
  flipZ: false,
  /** Fraction of image width/height used as empty border on each side. */
  mapInset: 0.25,
};

const mapStages = [...document.querySelectorAll("[data-map-stage]")];
const mapDetailEl = document.getElementById("map-detail");

/** Server-provided UI config (/api/stats "ui"): branding, currency, map projection. */
function applyUiConfig(ui) {
  if (!ui) return;
  if (typeof ui.mapInset === "number" && ui.mapInset >= 0 && ui.mapInset < 0.5) {
    state.mapInset = ui.mapInset;
    // .map-layer zooms the JPEG so the playable region fills the stage.
    const scale = 1 / (1 - 2 * state.mapInset);
    document.documentElement.style.setProperty("--map-scale", String(scale));
  }
  if (typeof ui.mapFlipZ === "boolean") state.flipZ = ui.mapFlipZ;
  if (ui.title) {
    document.title = ui.title === "FS25 Dashboard" ? ui.title : `${ui.title} — FS25 Dashboard`;
    const mark = document.querySelector(".brand-mark");
    if (mark) mark.textContent = ui.title;
  }
}

// Default projection until /api/stats returns ui config (matches MAP_INSET=0.25).
document.documentElement.style.setProperty(
  "--map-scale",
  String(1 / (1 - 2 * state.mapInset)),
);

function submissionsEnabled() {
  return !!state.stats?.ui?.submissionsEnabled;
}

function kindOptionsAll() {
  return state.stats?.ui?.kindOptions || state.kinds || [];
}

function showToast(message, { ms = 3200 } = {}) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.textContent = message;
  el.hidden = false;
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => {
    el.hidden = true;
  }, ms);
}

function syncSubmissionUiVisibility() {
  const wrap = document.getElementById("vehicle-unknown-wrap");
  if (wrap) wrap.hidden = !submissionsEnabled();
}

function populateSubmitKindSelect(currentKind) {
  const select = document.getElementById("submit-kind");
  if (!select) return;
  const options = kindOptionsAll();
  select.innerHTML =
    `<option value="">— pick one —</option>`
    + options
      .map(
        (k) =>
          `<option value="${escapeHtml(k.id)}"${k.id === currentKind ? " selected" : ""}>${escapeHtml(k.label || k.id)}</option>`,
      )
      .join("");
}

function openSubmitDialog(draft) {
  if (!submissionsEnabled()) {
    showToast("Submissions are not enabled on this server.");
    return;
  }
  state.submitDraft = draft;
  const dialog = document.getElementById("submit-dialog");
  const context = document.getElementById("submit-context");
  const status = document.getElementById("submit-status");
  const titleField = document.getElementById("submit-title-field");
  const nameField = document.getElementById("submit-name-field");
  const brandField = document.getElementById("submit-brand-field");
  const note = document.getElementById("submit-note");
  const suggestedTitle = document.getElementById("submit-suggested-title");
  const suggestedName = document.getElementById("submit-suggested-name");
  const suggestedBrand = document.getElementById("submit-suggested-brand");
  const honeypot = document.getElementById("submit-website");
  if (!dialog || !context) return;

  document.getElementById("submit-title").textContent =
    draft.type === "mod" ? "Suggest mod details" : "Suggest equipment type";

  if (draft.type === "vehicle") {
    context.textContent = `${draft.name || "Equipment"} · currently “${draft.currentKindLabel || draft.currentKind || "unknown"}”`;
    titleField.hidden = true;
    nameField.hidden = false;
    brandField.hidden = false;
    suggestedName.value = "";
    suggestedBrand.value = "";
    populateSubmitKindSelect(draft.currentKind);
  } else {
    context.textContent = `${draft.title || draft.modName} · ${draft.modName}`;
    titleField.hidden = false;
    nameField.hidden = true;
    brandField.hidden = true;
    suggestedTitle.value = "";
    populateSubmitKindSelect("");
  }

  note.value = "";
  if (status) {
    status.hidden = true;
    status.textContent = "";
    status.className = "submit-status";
  }
  if (honeypot) honeypot.value = "";

  if (typeof dialog.showModal === "function") dialog.showModal();
}

function closeSubmitDialog() {
  const dialog = document.getElementById("submit-dialog");
  if (dialog?.open) dialog.close();
  state.submitDraft = null;
}

async function sendSubmission(payload) {
  const res = await fetch("/api/submissions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.error || res.statusText);
}

function vehicleSuggestButton(v) {
  if (!submissionsEnabled()) return "";
  return `<button type="button" class="link-btn" data-suggest-vehicle="${escapeHtml(v.id)}">Suggest type</button>`;
}

function modSuggestButton(m) {
  if (!submissionsEnabled()) return "";
  return `<button type="button" class="link-btn" data-suggest-mod="${escapeHtml(m.name)}">Suggest</button>`;
}

function money(n) {
  const currency = state.stats?.ui?.currency || "USD";
  try {
    return new Intl.NumberFormat(undefined, {
      style: "currency",
      currency,
      maximumFractionDigits: 0,
    }).format(n || 0);
  } catch {
    // Invalid CURRENCY env value — fall back rather than break every render.
    return new Intl.NumberFormat(undefined, {
      style: "currency",
      currency: "USD",
      maximumFractionDigits: 0,
    }).format(n || 0);
  }
}

function pct(n) {
  return `${Math.round((n || 0) * 100)}%`;
}

function hours(n) {
  return `${(n || 0).toFixed(1)} h`;
}

function price(n) {
  return Math.round(n || 0).toLocaleString();
}

function escapeHtml(s) {
  return String(s ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function hasPosition(v) {
  return v != null && Number.isFinite(v.x) && Number.isFinite(v.z);
}

function mapSize() {
  const n = Number(state.stats?.mapSize);
  return Number.isFinite(n) && n > 0 ? n : 2048;
}

function fmtCoord(n) {
  return Number.isFinite(n) ? n.toFixed(1) : "—";
}

/** World X/Z → CSS % within the full map image (including decorative border). */
function worldToPercent(x, z) {
  const size = mapSize();
  const half = size / 2;
  const inset = state.mapInset;
  const span = 1 - 2 * inset;
  const nx = (x + half) / size;
  const nz = state.flipZ ? (half - z) / size : (z + half) / size;
  return {
    left: (inset + nx * span) * 100,
    top: (inset + nz * span) * 100,
  };
}

/** World X/Z → CSS % within the visible stage (playable area only). */
function worldToStagePercent(x, z) {
  const size = mapSize();
  const half = size / 2;
  const nx = (x + half) / size;
  const nz = state.flipZ ? (half - z) / size : (z + half) / size;
  return {
    left: nx * 100,
    top: nz * 100,
  };
}

/** Map image % → world X/Z (inverse of worldToPercent). */
function percentToWorld(leftPct, topPct) {
  const size = mapSize();
  const half = size / 2;
  const inset = state.mapInset;
  const span = 1 - 2 * inset;
  const nx = (leftPct / 100 - inset) / span;
  const nz = (topPct / 100 - inset) / span;
  const x = nx * size - half;
  const z = state.flipZ ? half - nz * size : nz * size - half;
  return { x, z };
}

function kindMatchesFilter(kind, filter) {
  if (filter === "all") return true;
  return kind === filter;
}

function kindLabel(kind) {
  const hit = state.kinds.find((k) => k.id === kind);
  if (hit?.label) return hit.label;
  if (!kind) return "Other";
  return kind.charAt(0).toUpperCase() + kind.slice(1);
}

function currentKindFilter() {
  return document.getElementById("vehicle-kind")?.value || "all";
}

function setKindFilter(kind, { syncSelect = true } = {}) {
  const next = kind || "all";
  if (syncSelect) {
    const select = document.getElementById("vehicle-kind");
    if (select) select.value = next;
  }
  renderKindControls();
  renderVehicles();
  renderMapMarkers();
}

async function getJSON(path) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 25_000);
  try {
    const res = await fetch(path, { cache: "no-store", signal: ctrl.signal });
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      throw new Error(body.error || res.statusText);
    }
    return await res.json();
  } catch (err) {
    if (err?.name === "AbortError") throw new Error(`${path} timed out`);
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

function showPanel(name) {
  for (const panel of panels) {
    const on = panel.dataset.panelSection === name;
    panel.hidden = !on;
    panel.classList.toggle("is-visible", on);
  }
  for (const link of navLinks) {
    link.classList.toggle("is-active", link.dataset.panel === name);
  }
}

navLinks.forEach((link) => {
  link.addEventListener("click", (e) => {
    e.preventDefault();
    const name = link.dataset.panel;
    const next = `#${name}`;
    if (location.hash === next) {
      showPanel(name);
    } else {
      location.hash = name;
    }
  });
});

function syncPanelFromHash() {
  const name = (location.hash || "#overview").slice(1);
  showPanel(
    ["overview", "fields", "vehicles", "sales", "economy", "mods"].includes(name) ? name : "overview",
  );
}

function renderOverview() {
  const { stats, career } = state;
  if (!stats || !career) return;

  document.getElementById("server-name").textContent = stats.name || "FS25 Server";
  document.getElementById("server-meta").textContent = [
    stats.mapName || career.mapTitle || "Unknown map",
    stats.version ? `FS ${stats.version}` : null,
    career.saveDate || null,
    stats.clock ? `In-game ${stats.clock}` : null,
  ]
    .filter(Boolean)
    .join(" · ");

  const players = (stats.players || []).filter((p) => p.isUsed);
  const rows = [
    ["Players", `${stats.slots?.numUsed ?? 0} / ${stats.slots?.capacity ?? "?"}`],
    ["Farm money", money(career.money)],
    ["Difficulty", career.economicDifficulty || "—"],
    ["Time scale", career.timeScale ? `${career.timeScale}×` : "—"],
    ["Online now", players.length ? players.map((p) => p.name || "Player").join(", ") : "Nobody online"],
    ["Mods loaded", String(stats.mods?.length ?? 0)],
  ];
  document.getElementById("overview-stats").innerHTML = rows
    .map(([k, v]) => `<div><dt>${k}</dt><dd>${escapeHtml(String(v))}</dd></div>`)
    .join("");
}

function filteredVehicles() {
  const q = document.getElementById("vehicle-search").value.trim().toLowerCase();
  const kind = currentKindFilter();
  const unknownOnly = document.getElementById("vehicle-unknown-only")?.checked;
  const sort = document.getElementById("vehicle-sort").value;
  let list = state.vehicles.slice();
  if (kind !== "all") list = list.filter((v) => kindMatchesFilter(v.kind, kind));
  if (unknownOnly) list = list.filter((v) => v.needsReview);
  if (q) list = list.filter((v) => (v.searchText || "").includes(q));
  list.sort((a, b) => {
    if (sort === "hours") return (b.operatingHours || 0) - (a.operatingHours || 0);
    if (sort === "damage") return (b.damage || 0) - (a.damage || 0);
    if (sort === "brand") return (a.brand || "").localeCompare(b.brand || "") || a.name.localeCompare(b.name);
    if (sort === "x") {
      const ax = Number.isFinite(a.x) ? a.x : Number.MAX_SAFE_INTEGER;
      const bx = Number.isFinite(b.x) ? b.x : Number.MAX_SAFE_INTEGER;
      return ax - bx;
    }
    if (sort === "z") {
      const az = Number.isFinite(a.z) ? a.z : Number.MAX_SAFE_INTEGER;
      const bz = Number.isFinite(b.z) ? b.z : Number.MAX_SAFE_INTEGER;
      return az - bz;
    }
    return a.name.localeCompare(b.name);
  });
  return list;
}

function currentOwnershipFilter() {
  return document.getElementById("field-status")?.value || "all";
}

function setOwnershipFilter(status, { syncSelect = true } = {}) {
  const next = status || "all";
  if (syncSelect) {
    const select = document.getElementById("field-status");
    if (select) select.value = next;
  }
  renderFieldLegend();
  renderFields();
  renderMapMarkers();
}

function farmlandWithField() {
  const fieldIds = new Set((state.fields || []).map((f) => f.id));
  return (state.farmlands || []).map((fl) => ({
    ...fl,
    fieldId: fieldIds.has(fl.id) ? fl.id : null,
    searchText: [
      fl.name,
      fl.id,
      fl.fieldId,
      fl.isOwned ? "owned" : "sale for sale",
      fl.crop,
      fl.cropLabel,
      fl.plannedCrop,
      fl.plannedCropLabel,
      fl.groundType,
      fl.groundLabel,
      fl.readyToHarvest ? "ready harvest" : "",
    ]
      .filter(Boolean)
      .join(" ")
      .toLowerCase(),
  }));
}

function filteredFarmlands() {
  const q = document.getElementById("field-search")?.value.trim().toLowerCase() || "";
  const status = currentOwnershipFilter();
  const sort = document.getElementById("field-sort")?.value || "name";
  let list = farmlandWithField();
  if (status === "owned") list = list.filter((f) => f.isOwned);
  if (status === "sale") list = list.filter((f) => !f.isOwned);
  if (q) list = list.filter((f) => f.searchText.includes(q));
  list.sort((a, b) => {
    if (sort === "area") return (b.areaHa || 0) - (a.areaHa || 0);
    if (sort === "price") return (b.price || 0) - (a.price || 0);
    if (sort === "status") {
      return Number(b.isOwned) - Number(a.isOwned) || String(a.name).localeCompare(String(b.name));
    }
    if (sort === "crop") {
      return (a.cropLabel || a.crop || "").localeCompare(b.cropLabel || b.crop || "")
        || String(a.name).localeCompare(String(b.name), undefined, { numeric: true });
    }
    if (sort === "ready") {
      return Number(!!b.readyToHarvest) - Number(!!a.readyToHarvest)
        || String(a.name).localeCompare(String(b.name), undefined, { numeric: true });
    }
    return String(a.name).localeCompare(String(b.name), undefined, { numeric: true });
  });
  return list;
}

function selectFarmland(id, { scrollRow = false } = {}) {
  state.selectedFarmlandId = id == null ? null : Number(id);
  renderMapMarkers();
  renderFields();
  if (scrollRow && id != null) {
    const row = document.querySelector(`#field-rows tr[data-id="${CSS.escape(String(id))}"]`);
    row?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }
}

function fieldMarkerSize(areaHa, maxArea) {
  const min = 8;
  const max = 22;
  if (!(maxArea > 0) || !(areaHa > 0)) return 10;
  const t = Math.sqrt(areaHa / maxArea);
  return Math.round(min + Math.min(1, t) * (max - min));
}

function farmlandTitle(fl) {
  const area = Number.isFinite(fl.areaHa) ? `${fl.areaHa.toFixed(2)} ha` : "—";
  const status = fl.isOwned ? `Farm ${fl.owner}` : money(fl.price);
  const crop = fl.cropLabel || fl.crop || (fl.readyToHarvest ? "Ready" : null);
  return crop
    ? `Parcel ${fl.name} · ${crop} · ${area} · ${status}`
    : `Parcel ${fl.name} · ${area} · ${status}`;
}

function cropCell(fl) {
  if (fl.cropLabel || fl.crop) {
    return escapeHtml(fl.cropLabel || fl.crop);
  }
  if (fl.plannedCropLabel || fl.plannedCrop) {
    return `<span class="sub">Planned ${escapeHtml(fl.plannedCropLabel || fl.plannedCrop)}</span>`;
  }
  if (fl.groundLabel || fl.groundType) {
    return `<span class="sub">${escapeHtml(fl.groundLabel || fl.groundType)}</span>`;
  }
  return "—";
}

function growthCell(fl) {
  const hasEnrichment = state.fieldsSummary?.enrichment;
  if (!hasEnrichment) return "—";
  const bits = [];
  if (Number.isFinite(fl.growthStage) && (fl.crop || fl.growthStage > 0)) {
    bits.push(`Stage ${fl.growthStage}`);
  }
  if (fl.readyToHarvest) bits.push("Ready");
  else if (fl.groundLabel) bits.push(fl.groundLabel);
  return bits.length ? escapeHtml(bits.join(" · ")) : "—";
}

function renderFields() {
  const tbody = document.getElementById("field-rows");
  const empty = document.getElementById("field-empty");
  if (!tbody || !empty) return;

  if (!state.fieldsSummary) {
    tbody.innerHTML = "";
    empty.hidden = false;
    empty.textContent = "Loading field data…";
    return;
  }

  const list = filteredFarmlands();
  empty.textContent = "No parcels match that filter.";
  empty.hidden = list.length > 0;
  tbody.innerHTML = list
    .map((fl) => {
      const selected = fl.id === state.selectedFarmlandId ? " is-selected" : "";
      const status = fl.isOwned
        ? `<span class="status-pill is-owned">Owned · farm ${escapeHtml(String(fl.owner))}</span>`
        : `<span class="status-pill">For sale</span>`;
      const priceCell = fl.isOwned ? "—" : money(fl.price);
      const coords = hasPosition(fl)
        ? `<span class="coord-cell">${fmtCoord(fl.x)}, ${fmtCoord(fl.z)}</span>`
        : `<span class="coord-cell missing">—</span>`;
      const readyCls = fl.readyToHarvest ? " is-ready" : "";
      return `<tr class="${selected.trim()}${readyCls}" data-id="${escapeHtml(String(fl.id))}" tabindex="0">
        <td><strong>${escapeHtml(String(fl.name))}</strong></td>
        <td>${fl.fieldId != null ? escapeHtml(String(fl.fieldId)) : "—"}</td>
        <td>${cropCell(fl)}</td>
        <td>${growthCell(fl)}</td>
        <td>${Number.isFinite(fl.areaHa) ? `${fl.areaHa.toFixed(2)} ha` : "—"}</td>
        <td>${status}</td>
        <td>${priceCell}</td>
        <td>${coords}</td>
      </tr>`;
    })
    .join("");
}

function renderFieldsSummary() {
  const s = state.fieldsSummary;
  const root = document.getElementById("fields-stats");
  const lede = document.getElementById("fields-lede");
  if (!root || !lede) return;
  if (!s) {
    root.innerHTML = "";
    lede.textContent = "Waiting for field feed…";
    return;
  }
  const enrich = s.enrichment;
  if (enrich) {
    lede.textContent =
      `Crop/growth from ${enrich.source || "enrichment"} · ${enrich.readyToHarvest || 0} ready to harvest`
      + (enrich.path ? ` · snapshot file may lag until the next autosave` : "");
  } else {
    lede.textContent =
      "Ownership and area from the live stats feed — set FS25_FIELDS_ENRICH for crop/growth.";
  }
  const rows = [
    ["Owned land", `${s.ownedFarmlands} / ${s.farmlandCount}`],
    ["Owned area", `${Number(s.ownedAreaHa || 0).toFixed(2)} ha`],
    ["Owned value", money(s.ownedValue)],
    ["Still for sale", `${Number(s.unownedAreaHa || 0).toFixed(2)} ha`],
  ];
  if (enrich) {
    rows.push(["Ready to harvest", String(enrich.readyToHarvest || 0)]);
  }
  root.innerHTML = rows
    .map(([k, v]) => `<div><dt>${k}</dt><dd>${escapeHtml(String(v))}</dd></div>`)
    .join("");
}

function renderFieldLegend() {
  const filterNow = currentOwnershipFilter();
  for (const legend of document.querySelectorAll('[data-map-legend][data-legend-kind="farmlands"]')) {
    const chips = [
      { id: "owned", label: "Owned" },
      { id: "sale", label: "For sale" },
    ]
      .map((k) => {
        const on = filterNow === k.id ? " is-active" : "";
        return `<button type="button" class="map-legend-btn${on}" data-ownership="${escapeHtml(k.id)}"
          aria-pressed="${filterNow === k.id ? "true" : "false"}">${escapeHtml(k.label)}</button>`;
      })
      .join("");
    const hint =
      filterNow === "all"
        ? `<p class="map-legend-hint">Click ownership to filter the map and table</p>`
        : `<p class="map-legend-hint">Filtering · <button type="button" class="map-legend-btn is-active" data-ownership="all" aria-pressed="true">Show all</button></p>`;
    legend.innerHTML = chips + hint;
  }
}

function selectVehicle(id, { scrollRow = false } = {}) {
  state.selectedId = id || null;
  renderMapMarkers();
  renderMapDetail();
  renderVehicles();
  if (scrollRow && id) {
    const row = document.querySelector(`#vehicle-rows tr[data-id="${CSS.escape(id)}"]`);
    row?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }
}

function vehicleSummaryHtml(v) {
  const fill = v.fillType
    ? `${escapeHtml(v.fillLabel || v.fillType)} (${Math.round(v.fillLevel || 0).toLocaleString()})`
    : "—";
  const wear = [v.damage != null ? `Dmg ${pct(v.damage)}` : null, v.dirt != null ? `Dirt ${pct(v.dirt)}` : null]
    .filter(Boolean)
    .join(" · ") || "—";
  const coords = hasPosition(v)
    ? `X ${fmtCoord(v.x)} · Y ${fmtCoord(v.y)} · Z ${fmtCoord(v.z)}`
    : "No position in savegame";
  return {
    fill,
    wear,
    coords,
  };
}

function renderMapDetail() {
  if (!mapDetailEl) return;
  const v = state.vehicles.find((item) => item.id === state.selectedId);
  if (!v) {
    mapDetailEl.hidden = true;
    mapDetailEl.innerHTML = "";
    return;
  }
  const { fill, wear, coords } = vehicleSummaryHtml(v);
  mapDetailEl.hidden = false;
  mapDetailEl.innerHTML = `
    <h3>${escapeHtml(v.name)}</h3>
    <p class="sub">${escapeHtml(v.brand || "—")} · ${escapeHtml(v.kindLabel || kindLabel(v.kind))} · ${escapeHtml(v.propertyLabel || v.propertyState || "—")}</p>
    <dl>
      <dt>Position</dt><dd>${coords}</dd>
      <dt>Fill</dt><dd>${fill}</dd>
      <dt>Hours</dt><dd>${hours(v.operatingHours)}</dd>
      <dt>Wear</dt><dd>${wear}</dd>
    </dl>
    <div class="map-detail-actions">
      <button type="button" data-goto-vehicles>Open in Vehicles</button>
      ${submissionsEnabled() ? `<button type="button" data-suggest-vehicle="${escapeHtml(v.id)}">Suggest type</button>` : ""}
      <button type="button" class="ghost" data-clear-selection>Clear</button>
    </div>
  `;
  mapDetailEl.querySelector("[data-goto-vehicles]")?.addEventListener("click", () => {
    location.hash = "vehicles";
    selectVehicle(v.id, { scrollRow: true });
  });
  mapDetailEl.querySelector("[data-clear-selection]")?.addEventListener("click", () => {
    selectVehicle(null);
  });
  mapDetailEl.querySelector("[data-suggest-vehicle]")?.addEventListener("click", () => {
    openSubmitDialog({
      type: "vehicle",
      itemId: v.id,
      filename: v.filename,
      name: v.name,
      brand: v.brand,
      currentKind: v.kind,
      currentKindLabel: v.kindLabel || kindLabel(v.kind),
    });
  });
}

function markerTitle(v) {
  const pos = hasPosition(v) ? `X ${fmtCoord(v.x)}, Z ${fmtCoord(v.z)}` : "No coords";
  return `${v.name} · ${pos}`;
}

function renderMapMarkers() {
  const matchedVehicles = new Set(filteredVehicles().map((v) => v.id));
  const positionedVehicles = state.vehicles.filter(hasPosition);
  const matchedFarmlands = new Set(filteredFarmlands().map((f) => f.id));
  const positionedFarmlands = state.farmlands.filter(hasPosition);
  const maxArea = Math.max(0, ...positionedFarmlands.map((f) => f.areaHa || 0));

  for (const stage of mapStages) {
    const layer = stage.querySelector("[data-map-markers]");
    if (!layer) continue;
    const source = stage.dataset.mapSource || "vehicles";

    if (source === "farmlands") {
      layer.innerHTML = positionedFarmlands
        .map((fl) => {
          const { left, top } = worldToStagePercent(fl.x, fl.z);
          const ownership = fl.isOwned ? "owned" : "sale";
          const dimmed = matchedFarmlands.has(fl.id) ? "" : " is-dimmed";
          const selected = fl.id === state.selectedFarmlandId ? " is-selected" : "";
          const ready = fl.readyToHarvest ? " is-ready" : "";
          const size = fieldMarkerSize(fl.areaHa, maxArea);
          return `<button type="button" class="map-marker is-field${dimmed}${selected}${ready}"
            data-id="${escapeHtml(String(fl.id))}"
            data-ownership="${ownership}"
            style="left:${left.toFixed(3)}%;top:${top.toFixed(3)}%;--marker-size:${size}px"
            title="${escapeHtml(farmlandTitle(fl))}"
            aria-label="${escapeHtml(farmlandTitle(fl))}"></button>`;
        })
        .join("");
      continue;
    }

    layer.innerHTML = positionedVehicles
      .map((v) => {
        const { left, top } = worldToStagePercent(v.x, v.z);
        const dimmed = matchedVehicles.has(v.id) ? "" : " is-dimmed";
        const selected = v.id === state.selectedId ? " is-selected" : "";
        return `<button type="button" class="map-marker${dimmed}${selected}"
          data-id="${escapeHtml(v.id)}"
          data-kind="${escapeHtml(v.kind || "other")}"
          style="left:${left.toFixed(3)}%;top:${top.toFixed(3)}%"
          title="${escapeHtml(markerTitle(v))}"
          aria-label="${escapeHtml(markerTitle(v))}"></button>`;
      })
      .join("");
  }
}

function renderKindControls() {
  const active = currentKindFilter();
  const kinds = state.kinds.length
    ? state.kinds
    : [...new Set(state.vehicles.map((v) => v.kind).filter(Boolean))].map((id) => ({
        id,
        label: kindLabel(id),
      }));

  const select = document.getElementById("vehicle-kind");
  if (select) {
    const kindKey = kinds.map((k) => k.id).join("\0");
    if (select.dataset.kindKey !== kindKey) {
      const options = [`<option value="all">All</option>`]
        .concat(
          kinds.map(
            (k) =>
              `<option value="${escapeHtml(k.id)}" ${k.id === active ? "selected" : ""}>${escapeHtml(k.label)}</option>`,
          ),
        )
        .join("");
      select.innerHTML = options;
      select.dataset.kindKey = kindKey;
    }
    if (![...select.options].some((o) => o.value === active)) {
      select.value = "all";
    } else {
      select.value = active;
    }
  }

  const filterNow = currentKindFilter();
  for (const legend of document.querySelectorAll('[data-map-legend][data-legend-kind="vehicles"]')) {
    const chips = kinds
      .map((k) => {
        const on = filterNow === k.id ? " is-active" : "";
        return `<button type="button" class="map-legend-btn${on}" data-kind="${escapeHtml(k.id)}"
          aria-pressed="${filterNow === k.id ? "true" : "false"}">${escapeHtml(k.label)}</button>`;
      })
      .join("");
    const hint =
      filterNow === "all"
        ? `<p class="map-legend-hint">Click a type to filter the map and Vehicles table</p>`
        : `<p class="map-legend-hint">Filtering · <button type="button" class="map-legend-btn is-active" data-kind="all" aria-pressed="true">Show all</button></p>`;
    legend.innerHTML = chips + hint;
  }
}

function refreshMapImages() {
  const bust = Date.now();
  for (const stage of mapStages) {
    const img = stage.querySelector(".map-image");
    if (img) img.src = `/api/map.jpg?t=${bust}`;
  }
}

function stagePointerWorld(stage, clientX, clientY) {
  const img = stage.querySelector(".map-image");
  if (!img) return null;
  /* Image lives in a scaled layer (--map-scale); getBoundingClientRect is the
     full JPEG in screen space. Visible stage = playable region inside mapInset. */
  const rect = img.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return null;
  const leftPct = ((clientX - rect.left) / rect.width) * 100;
  const topPct = ((clientY - rect.top) / rect.height) * 100;
  if (leftPct < 0 || leftPct > 100 || topPct < 0 || topPct > 100) return null;
  const insetPct = state.mapInset * 100;
  const inside =
    leftPct >= insetPct &&
    leftPct <= 100 - insetPct &&
    topPct >= insetPct &&
    topPct <= 100 - insetPct;
  return { ...percentToWorld(leftPct, topPct), inside };
}

function bindMapInteractions() {
  for (const stage of mapStages) {
    const tooltip = stage.querySelector("[data-map-tooltip]");
    const coordsEl = stage.closest(".map-wrap")?.querySelector("[data-map-coords]");
    const markers = stage.querySelector("[data-map-markers]");
    const source = stage.dataset.mapSource || "vehicles";

    stage.addEventListener("mousemove", (e) => {
      const world = stagePointerWorld(stage, e.clientX, e.clientY);
      if (coordsEl) {
        if (!world) {
          coordsEl.textContent = "Hover map for world X / Z";
        } else if (!world.inside) {
          coordsEl.textContent = "Outside playable map";
        } else {
          coordsEl.textContent =
            `Cursor X ${fmtCoord(world.x)} · Z ${fmtCoord(world.z)} · map ${mapSize()}`;
        }
      }
    });

    stage.addEventListener("mouseleave", () => {
      if (coordsEl) coordsEl.textContent = "Hover map for world X / Z";
      if (tooltip) {
        tooltip.hidden = true;
        tooltip.innerHTML = "";
      }
    });

    markers?.addEventListener("pointerover", (e) => {
      const btn = e.target.closest(".map-marker");
      if (!btn || !tooltip) return;
      if (source === "farmlands") {
        const fl = state.farmlands.find((item) => String(item.id) === btn.dataset.id);
        if (!fl) return;
        const area = Number.isFinite(fl.areaHa) ? `${fl.areaHa.toFixed(2)} ha` : "—";
        const detail = fl.isOwned
          ? `Owned · farm ${escapeHtml(String(fl.owner))}`
          : `For sale · ${escapeHtml(money(fl.price))}`;
        const cropLine = fl.cropLabel || fl.crop
          ? `${escapeHtml(fl.cropLabel || fl.crop)}${fl.readyToHarvest ? " · ready" : fl.growthStage != null ? ` · stage ${escapeHtml(String(fl.growthStage))}` : ""}`
          : fl.groundLabel
            ? escapeHtml(fl.groundLabel)
            : null;
        tooltip.hidden = false;
        tooltip.innerHTML = `<strong>Parcel ${escapeHtml(String(fl.name))}</strong>
          <p class="sub">${escapeHtml(area)}</p>
          ${cropLine ? `<p class="sub">${cropLine}</p>` : ""}
          <p class="sub">${detail}</p>`;
      } else {
        const v = state.vehicles.find((item) => item.id === btn.dataset.id);
        if (!v) return;
        tooltip.hidden = false;
        tooltip.innerHTML = `<strong>${escapeHtml(v.name)}</strong>
          <p class="sub">${escapeHtml(v.kindLabel || kindLabel(v.kind))}${v.brand ? ` · ${escapeHtml(v.brand)}` : ""}</p>
          <p class="sub">${hasPosition(v) ? `X ${fmtCoord(v.x)} · Y ${fmtCoord(v.y)} · Z ${fmtCoord(v.z)}` : "No position"}</p>`;
      }
      /* Tooltip sits outside the scaled layer — position vs visible stage. */
      const rect = stage.getBoundingClientRect();
      const left = ((e.clientX - rect.left) / rect.width) * 100;
      const top = ((e.clientY - rect.top) / rect.height) * 100;
      tooltip.style.left = `${Math.min(left, 72)}%`;
      tooltip.style.top = `${Math.min(top, 78)}%`;
    });

    markers?.addEventListener("pointerout", (e) => {
      if (!tooltip) return;
      if (e.relatedTarget && markers.contains(e.relatedTarget)) return;
      tooltip.hidden = true;
      tooltip.innerHTML = "";
    });

    markers?.addEventListener("click", (e) => {
      const btn = e.target.closest(".map-marker");
      if (!btn) return;
      e.stopPropagation();
      if (source === "farmlands") {
        const id = Number(btn.dataset.id);
        selectFarmland(id === state.selectedFarmlandId ? null : id);
      } else {
        selectVehicle(btn.dataset.id === state.selectedId ? null : btn.dataset.id);
      }
    });

    stage.addEventListener("click", (e) => {
      if (e.target.closest(".map-marker")) return;
      if (source === "farmlands") selectFarmland(null);
      else selectVehicle(null);
    });
  }
}

function renderVehicles() {
  const list = filteredVehicles();
  const withPos = list.filter(hasPosition).length;
  document.getElementById("vehicle-count").textContent =
    `${list.length} shown · ${state.vehicles.length} total · ${withPos} on map`;
  const tbody = document.getElementById("vehicle-rows");
  const empty = document.getElementById("vehicle-empty");
  empty.hidden = list.length > 0;
  tbody.innerHTML = list
    .map((v) => {
      const { fill, wear } = vehicleSummaryHtml(v);
      const coords = hasPosition(v)
        ? `<span class="coord-cell">${fmtCoord(v.x)}, ${fmtCoord(v.z)}</span>`
        : `<span class="coord-cell missing">—</span>`;
      const selected = v.id === state.selectedId ? " is-selected" : "";
      return `<tr class="${selected.trim()}" data-id="${escapeHtml(v.id)}" tabindex="0">
        <td>
          <strong>${escapeHtml(v.name)}</strong>
          ${v.needsReview ? `<span class="tag-unknown">Unknown</span>` : ""}
          <div class="sub">${escapeHtml(v.kindLabel || kindLabel(v.kind))}</div>
          ${vehicleSuggestButton(v)}
        </td>
        <td>${escapeHtml(v.brand || "—")}</td>
        <td>${fill}</td>
        <td>${hours(v.operatingHours)}</td>
        <td>${wear}</td>
        <td>${coords}</td>
        <td>${escapeHtml(v.propertyLabel || v.propertyState || "—")}</td>
      </tr>`;
    })
    .join("");
}

function salesKindLabel(kind) {
  const hit = state.salesKinds.find((k) => k.id === kind);
  if (hit?.label) return hit.label;
  return kindLabel(kind);
}

function filteredSales() {
  const q = document.getElementById("sales-search")?.value.trim().toLowerCase() || "";
  const kind = document.getElementById("sales-kind")?.value || "all";
  const filter = document.getElementById("sales-filter")?.value || "all";
  const sort = document.getElementById("sales-sort")?.value || "price";
  let list = state.sales.slice();

  if (q) list = list.filter((s) => (s.searchText || "").includes(q));
  if (kind !== "all") list = list.filter((s) => s.kind === kind);
  if (filter === "generated") list = list.filter((s) => s.isGenerated);
  if (filter === "player") list = list.filter((s) => !s.isGenerated);

  list.sort((a, b) => {
    if (sort === "price") return (b.price || 0) - (a.price || 0);
    if (sort === "time") return (a.timeLeft || 0) - (b.timeLeft || 0);
    if (sort === "hours") return (b.operatingHours || 0) - (a.operatingHours || 0);
    if (sort === "wear") return (a.wear || 0) - (b.wear || 0);
    if (sort === "age") return (b.ageDays || 0) - (a.ageDays || 0);
    return (a.name || "").localeCompare(b.name || "");
  });
  return list;
}

function renderSalesControls() {
  const select = document.getElementById("sales-kind");
  if (!select) return;
  const kinds = state.salesKinds.length
    ? state.salesKinds
    : [...new Set(state.sales.map((s) => s.kind).filter(Boolean))].map((id) => ({
        id,
        label: kindLabel(id),
      }));
  const key = kinds.map((k) => k.id).join("\0");
  if (select.dataset.kindKey !== key) {
    const current = select.value || "all";
    select.innerHTML =
      `<option value="all">All</option>` +
      kinds
        .map(
          (k) =>
            `<option value="${escapeHtml(k.id)}">${escapeHtml(k.label || kindLabel(k.id))}</option>`,
        )
        .join("");
    select.dataset.kindKey = key;
    select.value = kinds.some((k) => k.id === current) ? current : "all";
  }
}

function renderSales() {
  const note = document.getElementById("sales-note");
  const countEl = document.getElementById("sales-count");
  const tbody = document.getElementById("sales-rows");
  const empty = document.getElementById("sales-empty");
  if (!tbody) return;

  if (!state.salesSource) {
    if (note) {
      note.textContent =
        "Set FS25_SALES_FILE to your savegame sales.xml to show dealer listings.";
    }
    if (countEl) countEl.textContent = "Sales feed disabled";
    if (empty) {
      empty.hidden = false;
      empty.textContent = "Sales feed not configured.";
    }
    tbody.innerHTML = "";
    return;
  }

  const list = filteredSales();
  if (note) {
    note.textContent = `${state.sales.length} listing${state.sales.length === 1 ? "" : "s"} from savegame sales.xml`;
  }
  if (countEl) {
    countEl.textContent = `${list.length} shown · ${state.sales.length} total`;
  }
  if (empty) {
    empty.hidden = list.length > 0;
    empty.textContent = "No listings match that filter.";
  }

  tbody.innerHTML = list
    .map((s) => {
      const wear =
        [s.damage != null && s.damage > 0 ? `Dmg ${pct(s.damage)}` : null, s.wear != null ? `Wear ${pct(s.wear)}` : null]
          .filter(Boolean)
          .join(" · ") || "—";
      const listingClass = s.isGenerated ? "tag-dealer" : "tag-player";
      return `<tr data-id="${escapeHtml(s.id)}">
        <td>
          <strong>${escapeHtml(s.name)}</strong>
          <div class="sub">${escapeHtml(s.brand || "—")}</div>
        </td>
        <td>${escapeHtml(s.kindLabel || salesKindLabel(s.kind))}</td>
        <td>${money(s.price)}</td>
        <td>${Math.round(s.ageDays || 0)} d</td>
        <td>${hours(s.operatingHours)}</td>
        <td>${wear}</td>
        <td>${s.timeLeft ?? "—"} d</td>
        <td><span class="${listingClass}">${escapeHtml(s.saleTypeLabel || (s.isGenerated ? "Dealer" : "Player sale"))}</span></td>
      </tr>`;
    })
    .join("");
}

function currentPeriodId() {
  const saved = localStorage.getItem(PERIOD_KEY);
  const periods = state.economy?.periods || [];
  if (saved && periods.some((p) => p.id === saved)) return saved;
  return periods[0]?.id || "EARLY_SPRING";
}

function periodIndex(id) {
  return (state.economy?.periods || []).findIndex((p) => p.id === id);
}

function enrichCrop(crop, nowIdx) {
  const history = crop.history || [];
  const present = history[nowIdx] || history[0];
  const past = history.slice(0, nowIdx);
  const future = history.slice(nowIdx + 1);
  const next = future[0] || null;
  const peakAhead = future.reduce(
    (best, p) => (!best || p.price > best.price ? p : best),
    null,
  );
  const deltaNext = next ? next.price - (present?.price || 0) : 0;
  return { ...crop, present, past, future, next, peakAhead, deltaNext };
}

function filteredCrops() {
  if (!state.economy) return [];
  const q = document.getElementById("economy-search").value.trim().toLowerCase();
  const filter = document.getElementById("economy-filter").value;
  const sort = document.getElementById("economy-sort").value;
  const nowIdx = Math.max(0, periodIndex(currentPeriodId()));
  let list = state.economy.fillTypes.map((c) => enrichCrop(c, nowIdx));

  if (q) list = list.filter((c) => (c.searchText || "").includes(q));
  if (filter === "stocked") list = list.filter((c) => (c.totalAmount || 0) > 0);
  if (filter === "rising") list = list.filter((c) => c.deltaNext > 0);
  if (filter === "falling") list = list.filter((c) => c.deltaNext < 0);
  if (filter === "peak-soon") {
    list = list.filter(
      (c) => c.peakAhead && c.present && c.peakAhead.price > c.present.price,
    );
  }

  list.sort((a, b) => {
    if (sort === "now") return (b.present?.price || 0) - (a.present?.price || 0);
    if (sort === "next") return (b.next?.price || 0) - (a.next?.price || 0);
    if (sort === "best") return (b.maxPrice || 0) - (a.maxPrice || 0);
    if (sort === "stock") return (b.totalAmount || 0) - (a.totalAmount || 0);
    if (sort === "delta") return (b.deltaNext || 0) - (a.deltaNext || 0);
    return a.name.localeCompare(b.name);
  });
  return list;
}

function sparkline(crop, nowIdx) {
  const max = Math.max(...crop.history.map((h) => h.price), 1);
  return crop.history
    .map((h) => {
      const height = Math.max(8, Math.round((h.price / max) * 100));
      let cls = "bar";
      if (h.index < nowIdx) cls += " past";
      else if (h.index === nowIdx) cls += " now";
      else cls += " future";
      if (h.period === crop.bestPeriod?.period) cls += " best";
      return `<span class="${cls}" style="--h:${height}%" title="${escapeHtml(h.label)}: ${price(h.price)}"></span>`;
    })
    .join("");
}

function renderEconomyControls() {
  const select = document.getElementById("economy-period");
  const periods = state.economy?.periods || [];
  const current = currentPeriodId();
  const periodKey = periods.map((p) => p.id).join("\0");
  if (select.dataset.periodKey !== periodKey) {
    select.innerHTML = periods
      .map(
        (p) =>
          `<option value="${escapeHtml(p.id)}" ${p.id === current ? "selected" : ""}>${escapeHtml(p.label)}</option>`,
      )
      .join("");
    select.dataset.periodKey = periodKey;
  }
  select.value = current;
  const label = periods.find((p) => p.id === current)?.label || current;
  document.getElementById("period-hint").textContent =
    `Treating ${label} as “now”. Past periods are earlier in the year; future periods are still ahead.`;
  document.getElementById("economy-note").textContent =
    state.economy?.note || "Seasonal sell prices across the year.";
}

function renderEconomy() {
  if (!state.economy) return;
  renderEconomyControls();
  const list = filteredCrops();
  const nowIdx = Math.max(0, periodIndex(currentPeriodId()));
  const root = document.getElementById("economy-list");
  const empty = document.getElementById("economy-empty");
  empty.hidden = list.length > 0;

  root.innerHTML = list
    .map((crop) => {
      const delta = crop.deltaNext;
      const deltaCls = delta > 0 ? "up" : delta < 0 ? "down" : "flat";
      const deltaText =
        crop.next == null
          ? "End of year"
          : `${delta > 0 ? "+" : ""}${price(delta)} next (${escapeHtml(crop.next.label)})`;
      const stock =
        crop.totalAmount > 0
          ? `${Math.round(crop.totalAmount).toLocaleString()} stored`
          : "Nothing stored";
      const pastAvg =
        crop.past.length > 0
          ? Math.round(crop.past.reduce((s, p) => s + p.price, 0) / crop.past.length)
          : null;
      const futureBest = crop.peakAhead
        ? `${price(crop.peakAhead.price)} in ${crop.peakAhead.label}`
        : "—";

      return `<article class="crop-card">
        <header class="crop-head">
          <div>
            <h3>${escapeHtml(crop.name)}</h3>
            <p class="sub">${escapeHtml(stock)} · Year range ${price(crop.minPrice)}–${price(crop.maxPrice)}</p>
          </div>
          <div class="crop-now">
            <span class="eyebrow">Now</span>
            <strong>${price(crop.present?.price)}</strong>
            <span class="sub">${escapeHtml(crop.present?.label || "")}</span>
          </div>
        </header>
        <div class="price-strip">
          <div>
            <span class="eyebrow">Past</span>
            <strong>${pastAvg == null ? "—" : price(pastAvg)}</strong>
            <span class="sub">${crop.past.length ? `avg of ${crop.past.length}` : "Start of year"}</span>
          </div>
          <div>
            <span class="eyebrow">Present</span>
            <strong>${price(crop.present?.price)}</strong>
            <span class="sub">${escapeHtml(crop.present?.label || "")}</span>
          </div>
          <div>
            <span class="eyebrow">Next</span>
            <strong class="${deltaCls}">${crop.next ? price(crop.next.price) : "—"}</strong>
            <span class="sub ${deltaCls}">${deltaText}</span>
          </div>
          <div>
            <span class="eyebrow">Best ahead</span>
            <strong>${escapeHtml(futureBest)}</strong>
            <span class="sub">Peak later this year</span>
          </div>
        </div>
        <div class="spark" aria-hidden="true">${sparkline(crop, nowIdx)}</div>
        <details class="crop-details">
          <summary>Full year prices</summary>
          <ol class="period-list">
            ${crop.history
              .map((h) => {
                let when = "future";
                if (h.index < nowIdx) when = "past";
                if (h.index === nowIdx) when = "now";
                return `<li class="${when}">
                  <span>${escapeHtml(h.label)}</span>
                  <span>${price(h.price)}</span>
                  <span class="tag">${when}</span>
                </li>`;
              })
              .join("")}
          </ol>
        </details>
      </article>`;
    })
    .join("");
}

function filteredMods() {
  const q = document.getElementById("mod-search").value.trim().toLowerCase();
  let list = state.mods.slice();
  if (q) list = list.filter((m) => (m.searchText || "").includes(q));
  return list.sort((a, b) => (a.title || a.name).localeCompare(b.title || b.name));
}

function renderMods() {
  const list = filteredMods();
  document.getElementById("mod-empty").hidden = list.length > 0;
  document.getElementById("mod-list").innerHTML = list
    .map(
      (m) => `<li>
        <div>
          <strong>${escapeHtml(m.title || m.name)}</strong>
          <br /><small>${escapeHtml(m.author || "unknown")} · ${escapeHtml(m.version || "")}</small>
          ${modSuggestButton(m)}
        </div>
        <small>${escapeHtml(m.name)}</small>
      </li>`,
    )
    .join("");
}

function bindFilters() {
  const rerenderVehicles = () => {
    renderVehicles();
    renderMapMarkers();
    renderKindControls();
  };
  const rerenderFields = () => {
    renderFields();
    renderMapMarkers();
    renderFieldLegend();
  };
  const rerenderEconomy = () => renderEconomy();
  const rerenderSales = () => {
    renderSalesControls();
    renderSales();
  };
  const rerenderMods = () => renderMods();

  document.getElementById("vehicle-search").addEventListener("input", rerenderVehicles);
  document.getElementById("vehicle-kind").addEventListener("change", (e) => {
    setKindFilter(e.target.value, { syncSelect: false });
  });
  document.getElementById("vehicle-sort").addEventListener("change", rerenderVehicles);
  document.getElementById("vehicle-unknown-only")?.addEventListener("change", rerenderVehicles);

  document.getElementById("sales-search")?.addEventListener("input", rerenderSales);
  document.getElementById("sales-kind")?.addEventListener("change", rerenderSales);
  document.getElementById("sales-filter")?.addEventListener("change", rerenderSales);
  document.getElementById("sales-sort")?.addEventListener("change", rerenderSales);

  document.getElementById("vehicle-rows").addEventListener("click", (e) => {
    const suggest = e.target.closest("[data-suggest-vehicle]");
    if (suggest) {
      e.stopPropagation();
      const v = state.vehicles.find((item) => item.id === suggest.dataset.suggestVehicle);
      if (v) {
        openSubmitDialog({
          type: "vehicle",
          itemId: v.id,
          filename: v.filename,
          name: v.name,
          brand: v.brand,
          currentKind: v.kind,
          currentKindLabel: v.kindLabel || kindLabel(v.kind),
        });
      }
      return;
    }
    const row = e.target.closest("tr[data-id]");
    if (!row) return;
    selectVehicle(row.dataset.id === state.selectedId ? null : row.dataset.id);
  });
  document.getElementById("vehicle-rows").addEventListener("keydown", (e) => {
    if (e.key !== "Enter" && e.key !== " ") return;
    const row = e.target.closest("tr[data-id]");
    if (!row) return;
    e.preventDefault();
    selectVehicle(row.dataset.id === state.selectedId ? null : row.dataset.id);
  });

  document.getElementById("field-search").addEventListener("input", rerenderFields);
  document.getElementById("field-status").addEventListener("change", (e) => {
    setOwnershipFilter(e.target.value, { syncSelect: false });
  });
  document.getElementById("field-sort").addEventListener("change", rerenderFields);

  document.getElementById("field-rows").addEventListener("click", (e) => {
    const row = e.target.closest("tr[data-id]");
    if (!row) return;
    const id = Number(row.dataset.id);
    selectFarmland(id === state.selectedFarmlandId ? null : id);
  });
  document.getElementById("field-rows").addEventListener("keydown", (e) => {
    if (e.key !== "Enter" && e.key !== " ") return;
    const row = e.target.closest("tr[data-id]");
    if (!row) return;
    e.preventDefault();
    const id = Number(row.dataset.id);
    selectFarmland(id === state.selectedFarmlandId ? null : id);
  });

  document.addEventListener("click", (e) => {
    const ownershipBtn = e.target.closest(".map-legend-btn[data-ownership]");
    if (ownershipBtn) {
      const status = ownershipBtn.dataset.ownership;
      const next = status === currentOwnershipFilter() ? "all" : status;
      setOwnershipFilter(next);
      return;
    }
    const btn = e.target.closest(".map-legend-btn[data-kind]");
    if (!btn) return;
    const kind = btn.dataset.kind;
    const next = kind === currentKindFilter() ? "all" : kind;
    setKindFilter(next);
  });

  document.getElementById("economy-search").addEventListener("input", rerenderEconomy);
  document.getElementById("economy-filter").addEventListener("change", rerenderEconomy);
  document.getElementById("economy-sort").addEventListener("change", rerenderEconomy);
  document.getElementById("economy-period").addEventListener("change", (e) => {
    localStorage.setItem(PERIOD_KEY, e.target.value);
    renderEconomy();
  });

  document.getElementById("mod-search").addEventListener("input", rerenderMods);
  document.getElementById("mod-list").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-suggest-mod]");
    if (!btn) return;
    const modName = btn.dataset.suggestMod;
    const m = state.mods.find((item) => item.name === modName);
    if (!m) return;
    openSubmitDialog({
      type: "mod",
      modName: m.name,
      title: m.title,
      author: m.author,
    });
  });
}

function bindSubmissionForm() {
  const form = document.getElementById("submit-form");
  const dialog = document.getElementById("submit-dialog");
  if (!form || !dialog) return;

  document.querySelectorAll("[data-close-submit]").forEach((btn) => {
    btn.addEventListener("click", closeSubmitDialog);
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const draft = state.submitDraft;
    const status = document.getElementById("submit-status");
    const sendBtn = document.getElementById("submit-send");
    if (!draft) return;

    const payload = {
      type: draft.type,
      suggestedKind: document.getElementById("submit-kind")?.value || "",
      note: document.getElementById("submit-note")?.value || "",
      website: document.getElementById("submit-website")?.value || "",
    };

    if (draft.type === "vehicle") {
      Object.assign(payload, {
        itemId: draft.itemId,
        filename: draft.filename,
        name: draft.name,
        brand: draft.brand,
        currentKind: draft.currentKind,
        suggestedName: document.getElementById("submit-suggested-name")?.value || "",
        suggestedBrand: document.getElementById("submit-suggested-brand")?.value || "",
      });
    } else {
      Object.assign(payload, {
        modName: draft.modName,
        title: draft.title,
        author: draft.author,
        suggestedTitle: document.getElementById("submit-suggested-title")?.value || "",
      });
    }

    if (status) {
      status.hidden = false;
      status.className = "submit-status";
      status.textContent = "Sending…";
    }
    if (sendBtn) sendBtn.disabled = true;

    try {
      await sendSubmission(payload);
      closeSubmitDialog();
      showToast("Thanks — your suggestion was recorded.");
    } catch (err) {
      if (status) {
        status.className = "submit-status is-error";
        status.textContent = err.message || "Could not send suggestion";
      }
    } finally {
      if (sendBtn) sendBtn.disabled = false;
    }
  });
}

async function refresh() {
  statusEl.textContent = "Refreshing…";
  try {
    const results = await Promise.allSettled([
      getJSON("/api/stats"),
      getJSON("/api/career"),
      getJSON("/api/vehicles"),
      getJSON("/api/economy"),
      getJSON("/api/fields"),
      getJSON("/api/sales"),
    ]);
    const labels = ["stats", "career", "vehicles", "economy", "fields", "sales"];
    const failed = [];
    results.forEach((r, i) => {
      if (r.status === "rejected") failed.push(labels[i]);
    });

    if (results[0].status === "fulfilled") {
      state.stats = results[0].value;
      state.mods = state.stats.mods || [];
      applyUiConfig(state.stats.ui);
      syncSubmissionUiVisibility();
    }
    if (results[1].status === "fulfilled") state.career = results[1].value;
    if (results[2].status === "fulfilled") {
      state.vehicles = results[2].value.vehicles || [];
      state.kinds = results[2].value.kinds || [];
    }
    if (results[3].status === "fulfilled") state.economy = results[3].value;
    if (results[4].status === "fulfilled") {
      state.farmlands = results[4].value.farmlands || [];
      state.fields = results[4].value.fields || [];
      state.fieldsSummary = results[4].value.summary || null;
    }
    if (results[5].status === "fulfilled") {
      state.sales = results[5].value.items || [];
      state.salesKinds = results[5].value.kinds || [];
      state.salesSource = results[5].value.source || null;
    }

    if (state.selectedId && !state.vehicles.some((v) => v.id === state.selectedId)) {
      state.selectedId = null;
    }
    if (
      state.selectedFarmlandId != null &&
      !state.farmlands.some((f) => f.id === state.selectedFarmlandId)
    ) {
      state.selectedFarmlandId = null;
    }

    renderOverview();
    renderKindControls();
    renderVehicles();
    renderFieldsSummary();
    renderFieldLegend();
    renderFields();
    renderSalesControls();
    renderSales();
    renderMapMarkers();
    renderMapDetail();
    renderEconomy();
    renderMods();
    refreshMapImages();
    if (failed.length === results.length) {
      statusEl.textContent = `Error: all feeds failed (${failed.join(", ")})`;
    } else if (failed.length) {
      statusEl.textContent = `Updated ${new Date().toLocaleTimeString()} · ${failed.join(", ")} failed`;
    } else {
      statusEl.textContent = `Updated ${new Date().toLocaleTimeString()}`;
    }
  } catch (err) {
    statusEl.textContent = `Error: ${err.message}`;
  }
}

bindFilters();
bindSubmissionForm();
bindMapInteractions();
syncPanelFromHash();
window.addEventListener("hashchange", syncPanelFromHash);
renderFieldsSummary();
renderFields();
refresh();
setInterval(refresh, 60_000);
