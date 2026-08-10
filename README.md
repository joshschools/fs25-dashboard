# FS25 Dashboard

Public-facing [Farming Simulator 25](https://www.farming-simulator.com/) dedicated-server dashboard.

Proxies and caches the official Web API so the security `code` never reaches the browser, then serves a small UI: players, money, map overlays, fields, vehicles, dealer sales, crop prices, and mods.

## Install

**Requirements:** Python 3.11+ (stdlib only) or Docker. A running FS25 dedicated server with **Web API enabled** (Miscellaneous settings).

1. Copy config and set your server URL + API code:

```bash
cp .env.example .env
# edit FS25_BASE_URL and FS25_API_CODE
```

2. Run:

```bash
# Local
python3 server.py          # → http://localhost:8080

# Docker
docker compose up --build  # → http://localhost:8090
```

The dashboard must reach the FS host on `FS25_BASE_URL` (same LAN, VPN, or `network_mode: host` in Docker if bridge networking cannot).

For public HTTPS, use Cloudflare Tunnel to expose only the localhost dashboard. See [DEPLOY.md](DEPLOY.md) for the `fs25.schools.ltd` setup; never expose the raw Web API or `FS25_API_CODE`.

### Optional: crop data on the Fields panel

Mount read-only access to the dedi savegame and point at `fields.xml`:

```yaml
# docker-compose.yml (add under dashboard:)
volumes:
  - /path/to/dedi/savegame1:/data:ro
environment:
  FS25_FIELDS_ENRICH: /data/fields.xml
```

Or set `FS25_FIELDS_ENRICH` to a mod-written `fields.json` (FarmMonitor-compatible). Omit entirely for ownership-only fields.

### Optional: dealer sales on the Sales panel

Mount read-only access to the dedi savegame and point at `sales.xml`:

```yaml
# docker-compose.yml (add under dashboard:)
volumes:
  - /path/to/dedi/savegame1:/data:ro
environment:
  FS25_SALES_FILE: /data/sales.xml
```

Omit `FS25_SALES_FILE` to hide sales data (the panel explains that the feed is disabled).

## Configuration

| Variable | Required | Default | Purpose |
|----------|----------|---------|---------|
| `FS25_BASE_URL` | yes | — | Dedi Web API base, e.g. `http://192.168.1.50:8080` |
| `FS25_API_CODE` | yes | — | Web API security code (**secret**) |
| `LISTEN_ADDR` | no | `0.0.0.0:8080` | Dashboard bind address |
| `CACHE_TTL` | no | `60s` | Upstream feed cache |
| `DASHBOARD_TITLE` | no | `FS25 Dashboard` | Header / page title |
| `CURRENCY` | no | `USD` | Money formatting (ISO 4217, e.g. `EUR`) |
| `MAP_INSET` | no | `0.25` | Map JPEG border fraction per side; tune if markers are offset |
| `MAP_FLIP_Z` | no | `false` | Set `true` if map markers appear mirrored N/S |
| `FS25_FIELDS_ENRICH` | no | — | Path to `fields.xml` or `fields.json` for crop enrichment |
| `FS25_SALES_FILE` | no | — | Path to savegame `sales.xml` for dealer/player listings |
| `ASSET_HINTS_FILE` | no | — | JSON stem→kind overrides applied at startup |
| `SUBMISSIONS_FILE` | no | — | Enable “Suggest type” UI; append suggestions to this JSONL file |
| `SUBMISSIONS_ADMIN_TOKEN` | no | — | Required to list submissions via `GET /api/submissions?token=…` |

Map tuning: if equipment or field markers sit in the wrong place, adjust `MAP_INSET` (try `0` for maps that fill the whole JPEG, or `0.25` for the stock dedi border). Toggle `MAP_FLIP_Z=true` if they look flipped vertically.

### Classification submissions

When `SUBMISSIONS_FILE` is set, the Vehicles and Mods panels show **Suggest** actions for items the classifier could not pin down (`other`, `mod`, `vehicle`, `object`). Submissions append to a JSONL file (one JSON object per line) with rate limiting per IP.

Review suggestions:

```bash
curl "http://localhost:8080/api/submissions?token=YOUR_ADMIN_TOKEN"
```

Promote approved vehicle stems into `ASSET_HINTS_FILE` (copy from `data/asset_hints.example.json`) and restart the dashboard — no code change needed.

## API (JSON, no secrets)

| Path | Source |
|------|--------|
| `GET /api/health` | liveness |
| `GET /api/stats` | `/feed/dedicated-server-stats.xml` (+ `ui` config block) |
| `GET /api/fields` | stats feed farmlands/fields, optional crop enrichment |
| `GET /api/career` | savegame `careerSavegame` |
| `GET /api/vehicles` | savegame `vehicles` |
| `GET /api/sales` | savegame `sales.xml` (when `FS25_SALES_FILE` is set) |
| `GET /api/economy` | savegame `economy` |
| `GET /api/map.jpg` | `/feed/dedicated-server-stats-map.jpg` |
| `POST /api/submissions` | user classification suggestions (when enabled) |
| `GET /api/submissions?token=` | list suggestions (admin token if configured) |

## Known limitations

- **Vehicle types** use filename heuristics (path keywords + a small hint table). Unknown or mod equipment falls back to generic labels (`mod`, `vehicle`, `other`) with humanized names — nothing breaks, but classification may be coarse on heavily modded farms.
- **Economy panel** shows seasonal price curves; the Web API does not expose the current in-game period — pick it manually in the UI.
- **Field crop data** without `FS25_FIELDS_ENRICH` is ownership/area only; growth state requires savegame or mod export access.
- **Sales panel** requires read access to savegame `sales.xml` via `FS25_SALES_FILE`; the Web API does not expose dealer listings.

## Security

- Never put `FS25_API_CODE` in frontend JS, public URLs, or git.
- Keep the raw Web API LAN-only; expose only this dashboard (or put it behind a reverse proxy / VPN).
- Do not commit a real `.env`.

## License

MIT
