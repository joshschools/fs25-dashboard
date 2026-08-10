# Plan: Field data on the FS25 dashboard

Implementation plan for adding field/farmland data to this dashboard. Written for an
implementing agent; all findings below were verified against the live server on
2026-07-13 unless marked otherwise.

## Background / verified findings

The dedicated-server Web API stats feed (`/feed/dedicated-server-stats.xml?code=…`,
already proxied by `FS25Client.stats()` in `server.py`) contains **two blocks the
dashboard currently ignores**:

```xml
<Farmlands>
  <Farmland name="1" id="1" owner="0" area="20.345600" price="457776"
            x="-917.243652" z="68.707733"/>
  <!-- 72 entries on the current map -->
</Farmlands>
<Fields>
  <Field id="32" x="-421.568176" z="228.118698" isOwned="true"/>
  <!-- 38 entries on the current map -->
</Fields>
```

Semantics:

- `Farmland` = purchasable land parcel. `name` is the display label, `owner` is a
  farm ID (`0` = unowned / NPC), `area` is **hectares**, `price` is the purchase
  price, `x`/`z` are world coordinates of the parcel center.
- `Field` = workable field. Only `id`, center `x`/`z`, and `isOwned` are exposed.
  Field IDs generally correspond to farmland IDs/names but not always 1:1
  (some farmlands have no field, e.g. meadows/forest). Join loosely by id when
  possible; never assume every farmland has a field or vice versa.
- The same feed's `<Vehicles>` block also carries live per-vehicle
  `name/category/type/x/y/z/fillTypes/fillLevels` — richer live positions than the
  savegame `vehicles` endpoint. Out of scope here, but do not break its parsing;
  `parse_stats()` currently skips it.

**Not available from the Web API** (verified by probing): crop type, growth stage,
harvest readiness, soil state. The savegame endpoint only serves
`careerSavegame`, `vehicles`, `economy` — other `file=` values (`fields`,
`farmland`, `precisionFarming`, `environment`, …) return empty responses. Crop
state lives in binary `.gdm` density maps, so it is unreachable without an
in-game Lua mod (Phase 2).

## Phase 1 — Fields & farmland from the existing stats feed (no mods)

Goal: an ownership/land overview panel plus a map overlay, using only data the
dashboard already fetches. Everything stays stdlib-only Python + vanilla JS,
consistent with the existing code.

### 1. `server.py` — parsing

- Extend `parse_stats()` (or add a sibling `parse_fields(data)` reusing the same
  cached upstream fetch) to read the `Farmlands` and `Fields` elements.
- Suggested JSON shape for a new endpoint `GET /api/fields`:

```json
{
  "farmlands": [
    { "id": 1, "name": "1", "owner": 0, "isOwned": false,
      "areaHa": 20.35, "price": 457776, "x": -917.2, "z": 68.7 }
  ],
  "fields": [
    { "id": 32, "x": -421.6, "z": 228.1, "isOwned": true, "areaHa": 20.1 }
  ],
  "summary": {
    "farmlandCount": 72, "ownedFarmlands": 3,
    "ownedAreaHa": 45.2, "ownedValue": 1017000,
    "fieldCount": 38, "ownedFields": 2
  }
}
```

- `fields[].areaHa` comes from the matching farmland (by id) when one exists,
  else omit it.
- Round floats sensibly (2 decimals for ha, whole numbers for money/coords).
- Implementation notes:
  - Use the existing single-flight cache: the stats XML is already cached under
    key `stats`; fetch via the same `app.client.stats()` and cache the JSON body
    under `json:fields` with `app.cached_json`, matching the other endpoints.
  - Follow the existing `_f`/`_i` defensive parsing helpers; elements may be
    absent on some maps — return empty lists, never 500.
- Wire the route into `do_GET` next to the other `/api/*` routes, and document
  it in the README's API table.

### 2. `web/` — UI

Add a **Fields** panel (nav entry between Overview and Vehicles in
`web/index.html`; follow the existing `data-panel` / `data-panel-section`
pattern — the tab switching in `app.js` is generic).

Panel contents:

- **Summary stats** row: owned farmland count / total, owned hectares, owned
  land value, unowned hectares still purchasable.
- **Map overlay**: reuse the existing map figure markup
  (`map-wrap`/`map-stage`/`data-map-markers`) and the `worldToStagePercent()`
  projection helper already in `web/app.js` (world ±mapSize/2 → stage %,
  mapSize comes from `/api/stats`). Render one marker per farmland, colored by
  ownership (owned = accent color, unowned = muted), sized/labeled by area.
  Tooltip: name, area ha, price (unowned) or owner (owned). The marker,
  tooltip, and legend plumbing is generic over `mapStages` — extending it is
  preferable to duplicating it.
- **Table**: farmland name, field id (if any), area ha, status
  (Owned / For sale), price, coords. Sortable by area/price/status via a
  `<select>` like the vehicles table; search box optional.

Polling: fetch `/api/fields` in the same refresh cycle as the other feeds
(`~60s`, driven by the existing refresh loop in `app.js`).

### 3. Acceptance checks

- `curl -s localhost:8080/api/fields | python3 -m json.tool` returns farmlands,
  fields and a consistent summary against the live server.
- Owned farmland (there is at least one: field 32 area is owned) renders
  distinctly on the map and in the table.
- A stats XML without `<Farmlands>`/`<Fields>` (edit a captured sample) yields
  empty arrays and a zeroed summary, not an error.
- Existing endpoints and panels unchanged.

## Phase 2 (optional, later) — crop & growth data via a server-side mod

Only relevant if crop type / growth stage / harvest readiness are wanted.
**Do not start this without confirming file access to the dedicated-server
host** (the machine behind `FS25_BASE_URL`).

**Implemented (2026-07-13):** dedi filesystem access is available via the
`fs25-data` SMB mount. The dashboard reads optional enrichment from
`FS25_FIELDS_ENRICH` — typically savegame `fields.xml` (crop / growth /
ground type, updated on autosave) or a mod-written `fields.json`
(FarmMonitor-compatible keys). No in-game Lua mod is required for the
savegame-XML path; a mod exporter remains useful when fresher-than-autosave
data is needed.
- Mechanism: GIANTS' Lua sandbox has no HTTP client, so every known exporter
  writes JSON/XML to `modSettings/<ModName>/` on the machine running the game.
  The dashboard must read that file via a mounted volume (if the dedi runs on
  infrastructure we control), or FTP/SMB polling otherwise.
- Reference implementations:
  - `Cypris2010/FS25_FarmMonitor` — best data model: `fields.json` every 60s
    with per-field crop, growth stage, harvest readiness, projected yield,
    7 soil-condition values, seed/material estimates. README only claims
    singleplayer + player-hosted MP; dedicated-server behavior unverified.
  - `WizardlyPayload/FS25-Farm-Dashboard` — explicitly supports dedicated
    servers (mod writes `data.json` server-side, companion app polls via FTP).
    Proves the pattern works on a dedi.
- Recommended approach: a minimal custom exporter mod (crib from FarmMonitor's
  field exporter, MIT-check first) writing a single `fields.json`, plus a small
  reader in `server.py` (filesystem or `ftplib`, both stdlib) merged into
  `/api/fields` as optional enrichment fields (`crop`, `growthStage`,
  `readyToHarvest`, …). The UI should treat these as optional and degrade to
  Phase 1 rendering when absent.

## Out of scope

- **Precision Farming DLC data** (soil type, nitrogen, pH): stored in binary
  GDM files, no export mechanism, and PF's Lua runs in an isolated environment
  whose map API other mods cannot reliably reach (verified by
  `FS25_SoilFertilizer`'s PFBridge attempts). Not feasible today.
- If per-field soil chemistry ever becomes a requirement, the alternative is
  replacing PF with `TheCodingDad-TisonK/FS25_SoilFertilizer`, which persists a
  parseable `soilData.xml` — a savegame/mod decision for the server admin, not
  a dashboard change.
