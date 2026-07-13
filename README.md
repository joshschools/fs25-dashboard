# FS25 Dashboard

Public-facing [Farming Simulator 25](https://www.farming-simulator.com/) dedicated-server dashboard.

It proxies and caches the official Web API feeds so the server security `code` never reaches the browser, then serves a small overview UI (players, money, map, vehicles, crop prices, mods).

## Why a custom app?

Research summary (adopt vs build):

| Option | Fit |
|--------|-----|
| Giants Web Stats sample (PHP) | Official pattern, but dated and usually embeds the API code in deploy config awkwardly |
| [FS25-Farm-Dashboard](https://github.com/WizardlyPayload/FS25-Farm-Dashboard) / FarmMonitor | Rich farm data, but requires a **game mod** + companion app / FTP — not a thin public Web API proxy |
| Docker FS25 server managers | Host/control the game process; not a public stats site |
| Old FS17 status pages | Abandoned; same feed idea, not FS25-ready |

**Decision: build a lightweight Dockerized proxy + UI** that talks only to the dedicated-server Web API.

## Architecture

```
Browser  →  fs25-dashboard (:8090)  →  FS dedicated server Web API (:8080)
                 │                         code=… added server-side
                 └─ caches feeds (~60s)
```

Env vars (see `.env.example`):

- `FS25_BASE_URL` — e.g. `http://192.168.1.115:8080`
- `FS25_API_CODE` — Web API security code from server Miscellaneous settings (**secret**)
- `FS25_FIELDS_ENRICH` — optional path to savegame `fields.xml` or a mod `fields.json`
  (crop / growth / harvest-ready merge into `/api/fields`; omit to keep Phase 1 ownership-only)
- `CACHE_TTL` — default `60s`
- `LISTEN_ADDR` — default `:8080`

## Quick start (local)

Python 3.11+ (stdlib only — no pip packages required):

```bash
cp .env.example .env
# edit FS25_API_CODE

python3 server.py
# open http://localhost:8080
```

`server.py` loads `.env` automatically (no shell `export`/`source` needed).

## Docker

```bash
cp .env.example .env
# edit FS25_API_CODE

docker compose up --build
# open http://localhost:8090
```

The container must be able to reach the FS host on the LAN (`192.168.1.x`). If bridge networking cannot, use `network_mode: host` or run on a host already on that network.

To enable crop enrichment in Docker, mount the dedi savegame (or modSettings export) read-only and set `FS25_FIELDS_ENRICH` to the file inside the container, e.g. `/data/savegame1/fields.xml`.

## API (JSON, no secrets)

| Path | Source feed |
|------|-------------|
| `GET /api/health` | liveness |
| `GET /api/stats` | `/feed/dedicated-server-stats.xml` |
| `GET /api/fields` | stats feed `Farmlands`/`Fields`, optionally enriched from `FS25_FIELDS_ENRICH` |
| `GET /api/career` | savegame `careerSavegame` |
| `GET /api/vehicles` | savegame `vehicles` |
| `GET /api/economy` | savegame `economy` |
| `GET /api/map.jpg` | `/feed/dedicated-server-stats-map.jpg` |

## Security

- Never put `FS25_API_CODE` in frontend JS, public URLs, or git.
- Prefer keeping the raw Web API (`:8080`) LAN-only; expose only this dashboard (or put it behind a reverse proxy / VPN).
- Do not commit a real `.env`.

## License

MIT
