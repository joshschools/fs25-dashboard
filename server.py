#!/usr/bin/env python3
"""FS25 dashboard: proxy/cache dedicated-server Web API; serve static UI."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

log = logging.getLogger("fs25-dashboard")


def env(name: str, default: str | None = None) -> str | None:
    v = os.environ.get(name)
    if v is None or v == "":
        return default
    return v


def parse_ttl(raw: str) -> float:
    raw = raw.strip().lower()
    if raw.endswith("ms"):
        return float(raw[:-2]) / 1000.0
    if raw.endswith("s"):
        return float(raw[:-1])
    if raw.endswith("m"):
        return float(raw[:-1]) * 60.0
    return float(raw)


class Cache:
    def __init__(self, ttl: float) -> None:
        self.ttl = ttl
        self._lock = threading.Lock()
        self._items: dict[str, tuple[float, bytes, str]] = {}

    def get(self, key: str) -> tuple[bytes, str] | None:
        now = time.monotonic()
        with self._lock:
            item = self._items.get(key)
            if not item:
                return None
            expires, data, ct = item
            if now > expires:
                return None
            return data, ct

    def set(self, key: str, data: bytes, content_type: str) -> None:
        with self._lock:
            self._items[key] = (time.monotonic() + self.ttl, data, content_type)


class FS25Client:
    def __init__(self, base_url: str, code: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.code = code

    def fetch(self, path: str, query: dict[str, str] | None = None) -> tuple[bytes, str]:
        q = dict(query or {})
        q["code"] = self.code
        url = f"{self.base_url}{path}?{urlencode(q)}"
        req = Request(url, headers={"User-Agent": "fs25-dashboard/0.1"})
        try:
            with urlopen(req, timeout=20) as resp:
                data = resp.read()
                ct = resp.headers.get("Content-Type") or "application/octet-stream"
                return data, ct
        except HTTPError as e:
            raise RuntimeError(f"upstream {path}: HTTP {e.code}") from e
        except URLError as e:
            raise RuntimeError(f"upstream {path}: {e.reason}") from e

    def stats(self) -> tuple[bytes, str]:
        return self.fetch("/feed/dedicated-server-stats.xml")

    def map_jpg(self) -> tuple[bytes, str]:
        return self.fetch("/feed/dedicated-server-stats-map.jpg")

    def savegame(self, file: str) -> tuple[bytes, str]:
        return self.fetch("/feed/dedicated-server-savegame.html", {"file": file})


def _f(text: str | None) -> float:
    try:
        return float((text or "").strip())
    except ValueError:
        return 0.0


def _i(text: str | None) -> int:
    try:
        return int(float((text or "").strip()))
    except ValueError:
        return 0


def display_name(filename: str) -> str:
    base = Path(filename).name
    if base.endswith(".xml"):
        base = base[:-4]
    return base or filename


def parse_stats(data: bytes) -> dict[str, Any]:
    root = ET.fromstring(data)
    slots = root.find("Slots")
    players = []
    for p in slots.findall("Player") if slots is not None else []:
        used = (p.get("isUsed") or "").lower() == "true"
        players.append(
            {
                "name": (p.text or "").strip() or None,
                "isUsed": used,
                "isAdmin": (p.get("isAdmin") or "").lower() == "true",
            }
        )
    mods = []
    mods_el = root.find("Mods")
    for m in mods_el.findall("Mod") if mods_el is not None else []:
        mods.append(
            {
                "name": m.get("name") or "",
                "author": m.get("author") or "",
                "version": m.get("version") or "",
                "title": (m.text or "").strip(),
            }
        )
    return {
        "game": root.get("game"),
        "version": root.get("version"),
        "name": root.get("name"),
        "mapName": root.get("mapName"),
        "mapSize": root.get("mapSize"),
        "dayTime": root.get("dayTime"),
        "slots": {
            "capacity": _i(slots.get("capacity") if slots is not None else None),
            "numUsed": _i(slots.get("numUsed") if slots is not None else None),
        },
        "players": players,
        "mods": mods,
    }


def parse_career(data: bytes) -> dict[str, Any]:
    root = ET.fromstring(data)
    settings = root.find("settings")
    statistics = root.find("statistics")
    environment = root.find("environment")
    return {
        "savegameName": (settings.findtext("savegameName") if settings is not None else None),
        "mapTitle": (settings.findtext("mapTitle") if settings is not None else None),
        "saveDate": (settings.findtext("saveDate") if settings is not None else None),
        "money": _f(statistics.findtext("money") if statistics is not None else None),
        "economicDifficulty": (
            settings.findtext("economicDifficulty") if settings is not None else None
        ),
        "timeScale": _f(settings.findtext("timeScale") if settings is not None else None),
        "currentDay": _i(environment.findtext("currentDay") if environment is not None else None),
    }


def parse_vehicles(data: bytes) -> list[dict[str, Any]]:
    root = ET.fromstring(data)
    out: list[dict[str, Any]] = []
    for v in root.findall("vehicle"):
        filename = v.get("filename") or ""
        item: dict[str, Any] = {
            "id": v.get("uniqueId") or "",
            "name": display_name(filename),
            "filename": filename,
            "ageDays": _f(v.get("age")),
            "price": _f(v.get("price")),
            "farmId": v.get("farmId") or "",
            "propertyState": v.get("propertyState") or "",
            "operatingHours": _f(v.get("operatingTime")) / 3600.0,
        }
        wearable = v.find("wearable")
        if wearable is not None:
            item["damage"] = _f(wearable.get("damage"))
        washable = v.find("washable")
        if washable is not None:
            dirt = washable.find("dirtNode")
            if dirt is not None:
                item["dirt"] = _f(dirt.get("amount"))
        fill_unit = v.find("fillUnit")
        if fill_unit is not None:
            unit = fill_unit.find("unit")
            if unit is not None:
                item["fillType"] = unit.get("fillType") or ""
                item["fillLevel"] = _f(unit.get("fillLevel"))
        component = v.find("component")
        if component is not None and component.get("position"):
            parts = component.get("position", "").split()
            if len(parts) >= 3:
                item["x"], item["y"], item["z"] = _f(parts[0]), _f(parts[1]), _f(parts[2])
        out.append(item)
    return out


def parse_economy(data: bytes) -> dict[str, Any]:
    root = ET.fromstring(data)
    fill_types = []
    for ft in root.find("fillTypes").findall("fillType") if root.find("fillTypes") is not None else []:
        name = ft.get("fillType") or ""
        if not name or name == "UNKNOWN":
            continue
        history = []
        latest = 0.0
        hist = ft.find("history")
        if hist is not None:
            for period in hist.findall("period"):
                price = _f(period.text)
                history.append({"period": period.get("period") or "", "price": price})
                latest = price
        fill_types.append(
            {
                "name": name,
                "totalAmount": _f(ft.get("totalAmount")),
                "history": history,
                "latestPrice": latest,
            }
        )
    return {"fillTypes": fill_types}


class App:
    def __init__(self, client: FS25Client, cache: Cache, web_root: Path) -> None:
        self.client = client
        self.cache = cache
        self.web_root = web_root.resolve()

    def cached(self, key: str, fetch: Callable[[], tuple[bytes, str]]) -> bytes:
        hit = self.cache.get(key)
        if hit:
            return hit[0]
        data, ct = fetch()
        self.cache.set(key, data, ct)
        return data


def make_handler(app: App) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:
            log.info("%s - %s", self.address_string(), fmt % args)

        def _security(self) -> None:
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "SAMEORIGIN")

        def _send(self, code: int, body: bytes, content_type: str, cache_control: str = "no-store") -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache_control)
            self._security()
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, payload: Any) -> None:
            body = json.dumps(payload, indent=2).encode("utf-8") + b"\n"
            self._send(code, body, "application/json; charset=utf-8")

        def _err(self, err: Exception) -> None:
            log.exception("api error")
            self._json(502, {"error": str(err)})

        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            try:
                if path == "/api/health":
                    self._json(
                        200,
                        {
                            "ok": True,
                            "cacheTTL": f"{app.cache.ttl}s",
                            "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        },
                    )
                    return
                if path == "/api/stats":
                    data = app.cached("stats", app.client.stats)
                    self._json(200, parse_stats(data))
                    return
                if path == "/api/career":
                    data = app.cached("career", lambda: app.client.savegame("careerSavegame"))
                    self._json(200, parse_career(data))
                    return
                if path == "/api/vehicles":
                    data = app.cached("vehicles", lambda: app.client.savegame("vehicles"))
                    vehicles = parse_vehicles(data)
                    self._json(200, {"vehicles": vehicles, "count": len(vehicles)})
                    return
                if path == "/api/economy":
                    data = app.cached("economy", lambda: app.client.savegame("economy"))
                    self._json(200, parse_economy(data))
                    return
                if path == "/api/map.jpg":
                    hit = app.cache.get("map")
                    if hit:
                        data, ct = hit
                    else:
                        data, ct = app.client.map_jpg()
                        app.cache.set("map", data, ct)
                    self._send(200, data, ct, cache_control="public, max-age=30")
                    return

                # static
                rel = "index.html" if path in ("/", "") else path.lstrip("/")
                file_path = (app.web_root / rel).resolve()
                if not str(file_path).startswith(str(app.web_root)) or not file_path.is_file():
                    self._json(404, {"error": "not found"})
                    return
                data = file_path.read_bytes()
                ct = {
                    ".html": "text/html; charset=utf-8",
                    ".css": "text/css; charset=utf-8",
                    ".js": "text/javascript; charset=utf-8",
                    ".svg": "image/svg+xml",
                    ".png": "image/png",
                    ".jpg": "image/jpeg",
                }.get(file_path.suffix.lower(), "application/octet-stream")
                self._send(200, data, ct, cache_control="public, max-age=60")
            except Exception as e:  # noqa: BLE001
                self._err(e)

    return Handler


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    base = env("FS25_BASE_URL", "http://192.168.1.115:8080")
    code = env("FS25_API_CODE")
    if not code:
        raise SystemExit("FS25_API_CODE is required (Web API security code)")
    listen = env("LISTEN_ADDR", ":8080") or ":8080"
    web_root = Path(env("WEB_ROOT", "web") or "web")
    ttl = parse_ttl(env("CACHE_TTL", "60s") or "60s")

    host, _, port_s = listen.rpartition(":")
    host = host.strip() or "0.0.0.0"
    if host.startswith("["):
        host = "0.0.0.0"
    port = int(port_s)

    app = App(FS25Client(base, code), Cache(ttl), web_root)
    httpd = ThreadingHTTPServer((host, port), make_handler(app))
    log.info("listening on %s:%s (proxying %s, cache=%ss)", host, port, base, ttl)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
