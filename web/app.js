const statusEl = document.getElementById("refresh-status");
const panels = [...document.querySelectorAll("[data-panel-section]")];
const navLinks = [...document.querySelectorAll(".nav a")];

function money(n) {
  return new Intl.NumberFormat(undefined, {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  }).format(n || 0);
}

function pct(n) {
  return `${Math.round((n || 0) * 100)}%`;
}

function hours(n) {
  return `${(n || 0).toFixed(1)} h`;
}

async function getJSON(path) {
  const res = await fetch(path, { cache: "no-store" });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.error || res.statusText);
  }
  return res.json();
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
    showPanel(link.dataset.panel);
    history.replaceState(null, "", `#${link.dataset.panel}`);
  });
});

function renderOverview(stats, career) {
  document.getElementById("server-name").textContent = stats.name || "FS25 Server";
  document.getElementById("server-meta").textContent =
    `${stats.mapName || career.mapTitle || "Unknown map"} · FS ${stats.version || "?"} · ${career.saveDate || "—"}`;

  const players = (stats.players || []).filter((p) => p.isUsed);
  const statsEl = document.getElementById("overview-stats");
  const rows = [
    ["Players", `${stats.slots?.numUsed ?? 0} / ${stats.slots?.capacity ?? "?"}`],
    ["Money", money(career.money)],
    ["Difficulty", career.economicDifficulty || "—"],
    ["Day", career.currentDay || "—"],
    ["Online", players.length ? players.map((p) => p.name || "Player").join(", ") : "Nobody online"],
    ["Mods", String(stats.mods?.length ?? 0)],
  ];
  statsEl.innerHTML = rows
    .map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`)
    .join("");
}

function renderVehicles(payload) {
  const vehicles = payload.vehicles || [];
  document.getElementById("vehicle-count").textContent =
    `${payload.count ?? vehicles.length} vehicles / attachments`;
  const tbody = document.getElementById("vehicle-rows");
  tbody.innerHTML = vehicles
    .slice()
    .sort((a, b) => a.name.localeCompare(b.name))
    .map((v) => {
      const fill = v.fillType
        ? `${v.fillType} (${Math.round(v.fillLevel || 0)})`
        : "—";
      return `<tr>
        <td>${escapeHtml(v.name)}</td>
        <td>${escapeHtml(fill)}</td>
        <td>${hours(v.operatingHours)}</td>
        <td>${pct(v.damage)}</td>
        <td>${pct(v.dirt)}</td>
        <td>${escapeHtml(v.propertyState || "—")}</td>
      </tr>`;
    })
    .join("");
}

function renderEconomy(economy) {
  const items = (economy.fillTypes || [])
    .filter((f) => f.latestPrice > 0)
    .sort((a, b) => a.name.localeCompare(b.name));
  document.getElementById("economy-rows").innerHTML = items
    .map((f) => `<tr>
      <td>${escapeHtml(f.name)}</td>
      <td>${Math.round(f.latestPrice)}</td>
      <td>${f.totalAmount ? Math.round(f.totalAmount).toLocaleString() : "—"}</td>
    </tr>`)
    .join("");
}

function renderMods(stats) {
  const mods = stats.mods || [];
  document.getElementById("mod-list").innerHTML = mods
    .map((m) => `<li>
      <div>
        <strong>${escapeHtml(m.title || m.name)}</strong>
        <br /><small>${escapeHtml(m.author || "unknown")} · ${escapeHtml(m.version || "")}</small>
      </div>
      <small>${escapeHtml(m.name)}</small>
    </li>`)
    .join("");
}

function escapeHtml(s) {
  return String(s)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

async function refresh() {
  statusEl.textContent = "Refreshing…";
  try {
    const [stats, career, vehicles, economy] = await Promise.all([
      getJSON("/api/stats"),
      getJSON("/api/career"),
      getJSON("/api/vehicles"),
      getJSON("/api/economy"),
    ]);
    renderOverview(stats, career);
    renderVehicles(vehicles);
    renderEconomy(economy);
    renderMods(stats);
    const map = document.getElementById("map-image");
    map.src = `/api/map.jpg?t=${Date.now()}`;
    statusEl.textContent = `Updated ${new Date().toLocaleTimeString()}`;
  } catch (err) {
    statusEl.textContent = `Error: ${err.message}`;
  }
}

const initial = (location.hash || "#overview").slice(1);
showPanel(["overview", "vehicles", "economy", "mods"].includes(initial) ? initial : "overview");
refresh();
setInterval(refresh, 60_000);
