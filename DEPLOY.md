# Deploy: https://fs25.schools.ltd

Public HTTPS for the CornHub FS25 dashboard via **Cloudflare Tunnel**.
The Farming Simulator Web API (`192.168.1.115:8080`) and `FS25_API_CODE` stay on the LAN / server-side only.

## Architecture

```
Internet → Cloudflare (HTTPS, fs25.schools.ltd)
              ↓ Cloudflare Tunnel (outbound only)
         cloudflared (this host)
              ↓ http://127.0.0.1:8080
         fs25-dashboard (server.py)
              ↓ LAN http://192.168.1.115:8080 + code=… (server-side)
         FS dedicated server Web API  [NOT exposed publicly]
```

| Piece | Where | Notes |
|-------|--------|------|
| DNS | Cloudflare zone `schools.ltd` | CNAME `fs25` → `<tunnel-uuid>.cfargotunnel.com` (proxied) |
| Tunnel | `cloudflared` on the dashboard host | Outbound to Cloudflare; no router port forwards |
| Dashboard | `127.0.0.1:8080` | Proxies/caches FS feeds; keeps API code secret |
| FS Web API | `192.168.1.115:8080` | LAN-only; never publish or port-forward |

## One-time setup (this machine)

Prereqs: `cloudflared`, Python 3.11+, `.env` with `FS25_BASE_URL` + `FS25_API_CODE`.

```bash
# 1) Auth (browser) — pick the schools.ltd zone
cloudflared tunnel login

# 2) Create tunnel + DNS
cloudflared tunnel create fs25-dashboard
cloudflared tunnel route dns fs25-dashboard fs25.schools.ltd

# 3) Local config (~/.cloudflared/config.yml) — see deploy/cloudflared.config.example.yml
#    Point hostname fs25.schools.ltd → http://127.0.0.1:8080

# 4) Install user services
mkdir -p ~/.config/systemd/user
cp deploy/fs25-dashboard.service ~/.config/systemd/user/
cp deploy/cloudflared-fs25.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now fs25-dashboard.service cloudflared-fs25.service
loginctl enable-linger "$USER"   # keep services up after logout
```

Dashboard SSL mode on Cloudflare: **Full** is fine (origin is HTTP on localhost through the tunnel). Prefer **Full (strict)** only if you terminate TLS at the origin.

## Restart / update

```bash
cd ~/Projects/fs25-dashboard
git pull
systemctl --user restart fs25-dashboard.service
# The tunnel stays running while the dashboard restarts. Restart it only when
# cloudflared or its config changed:
# systemctl --user restart cloudflared-fs25.service

systemctl --user status fs25-dashboard.service cloudflared-fs25.service
journalctl --user -u fs25-dashboard.service -u cloudflared-fs25.service -f
```

Docker alternative: `docker compose up -d --build` (maps host `:8090`), then point the tunnel ingress at `http://127.0.0.1:8090` instead.

## Security checklist

- [x] Raw FS Web API (`:8080` / `:8443` on the game host) is **not** published via tunnel or port-forward
- [x] `FS25_API_CODE` only in `.env` / process env — never in git, HTML, or JS
- [x] Public hostname serves only the dashboard proxy (`/`, `/api/*`)
- [ ] Smoke-test public URL: UI loads; `/api/stats` JSON works; responses contain no `code=` / API secret
- [ ] Optional: Cloudflare WAF / Bot Fight; avoid caching personalized JSON incorrectly (public stats ~60s OK)
- [ ] Optional: Cloudflare Access if you want login before the public stats page

## Do not

- Commit `.env`, tunnel credentials JSON, or `TUNNEL_TOKEN`
- Tunnel `192.168.1.115:8080` or `:8443` directly
- Put `FS25_API_CODE` in Cloudflare Worker/Pages env that reaches the browser
