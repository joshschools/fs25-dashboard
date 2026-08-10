#!/usr/bin/env python3
"""FS25 dashboard: proxy/cache dedicated-server Web API; serve static UI."""

from __future__ import annotations

import html
import json
import logging
import math
import os
import re
import threading
import time
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode
from urllib.request import Request, urlopen

log = logging.getLogger("fs25-dashboard")

MAX_UPSTREAM_BYTES = 10 * 1024 * 1024
MAX_SUBMISSION_BYTES = 16 * 1024

# Classifier fell back to these — good candidates for user submissions.
GENERIC_KINDS = frozenset({"other", "mod", "vehicle", "object"})

# User-provided stem → kind overrides (from ASSET_HINTS_FILE); checked before built-in hints.
_USER_STEM_HINTS: dict[str, str] = {}


def load_dotenv(path: Path) -> None:
    """Load KEY=VALUE pairs from a .env file without overriding existing env."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip("'").strip('"')
        if key and key not in os.environ:
            os.environ[key] = value


def env(name: str, default: str | None = None) -> str | None:
    v = os.environ.get(name)
    if v is None or v == "":
        return default
    return v


def parse_bool(raw: str | None) -> bool:
    return (raw or "").strip().lower() in {"1", "true", "yes", "on"}


def parse_inset(raw: str | None, default: float = 0.25) -> float:
    """Map-image border fraction per side. Clamped so the playable span stays > 0."""
    try:
        value = float((raw or "").strip())
    except ValueError:
        return default
    if not math.isfinite(value):
        return default
    return min(max(value, 0.0), 0.45)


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
        self._inflight: dict[str, threading.Event] = {}
        self._inflight_lock = threading.Lock()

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

    def get_or_load(self, key: str, loader: Callable[[], tuple[bytes, str]]) -> tuple[bytes, str]:
        """Return cached value, or run loader once (single-flight) on miss."""
        hit = self.get(key)
        if hit:
            return hit
        with self._inflight_lock:
            ev = self._inflight.get(key)
            leader = ev is None
            if leader:
                ev = threading.Event()
                self._inflight[key] = ev
        if not leader:
            ev.wait(timeout=60)
            hit = self.get(key)
            if hit:
                return hit
            return loader()
        try:
            data, ct = loader()
            self.set(key, data, ct)
            return data, ct
        finally:
            with self._inflight_lock:
                self._inflight.pop(key, None)
            ev.set()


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
                data = resp.read(MAX_UPSTREAM_BYTES + 1)
                if len(data) > MAX_UPSTREAM_BYTES:
                    raise RuntimeError(f"upstream {path}: response too large")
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
        value = float((text or "").strip())
    except ValueError:
        return 0.0
    return value if math.isfinite(value) else 0.0


def _i(text: str | None) -> int:
    try:
        value = float((text or "").strip())
        if not math.isfinite(value):
            return 0
        return int(value)
    except (ValueError, OverflowError):
        return 0


PERIODS = [
    "EARLY_SPRING",
    "MID_SPRING",
    "LATE_SPRING",
    "EARLY_SUMMER",
    "MID_SUMMER",
    "LATE_SUMMER",
    "EARLY_AUTUMN",
    "MID_AUTUMN",
    "LATE_AUTUMN",
    "EARLY_WINTER",
    "MID_WINTER",
    "LATE_WINTER",
]

PERIOD_LABELS = {
    "EARLY_SPRING": "Early Spring",
    "MID_SPRING": "Mid Spring",
    "LATE_SPRING": "Late Spring",
    "EARLY_SUMMER": "Early Summer",
    "MID_SUMMER": "Mid Summer",
    "LATE_SUMMER": "Late Summer",
    "EARLY_AUTUMN": "Early Autumn",
    "MID_AUTUMN": "Mid Autumn",
    "LATE_AUTUMN": "Late Autumn",
    "EARLY_WINTER": "Early Winter",
    "MID_WINTER": "Mid Winter",
    "LATE_WINTER": "Late Winter",
}

BRAND_LABELS = {
    "johnDeere": "John Deere",
    "caseIH": "Case IH",
    "poettinger": "Pöttinger",
    "vaderstad": "Väderstad",
    "bigBagPallet": "Big Bag",
    "liquidTank": "Liquid Tank",
    "jungheinrich": "Jungheinrich",
    "farmtech": "Farmtech",
    "brantner": "Brantner",
    "krampe": "Krampe",
    "amazone": "Amazone",
    "claas": "Claas",
    "krone": "Krone",
    "albutt": "Albutt",
    "agriSpread": "Agri-Spread",
    "canAm": "Can-Am",
    "jcb": "JCB",
    "abi": "ABI",
    "pioneer": "Pioneer",
}

# Stable filter keys → UI labels. Order is legend / select preference.
KIND_LABELS: dict[str, str] = {
    "tractor": "Tractor",
    "harvester": "Harvester",
    "header": "Header",
    "trailer": "Trailer",
    "frontloader": "Frontloader",
    "forklift": "Forklift",
    "tool": "Tool / implement",
    "baler": "Baler",
    "spreader": "Spreader",
    "utility": "Utility vehicle",
    "bike": "Bike",
    "fertilizer": "Fertilizer",
    "herbicide": "Herbicide",
    "lime": "Lime",
    "seed": "Seed",
    "bigbag": "Big bag",
    "pallet": "Pallet",
    "mod": "Mod",
    "vehicle": "Vehicle",
    "object": "Object",
    "other": "Other",
}

# (kind, substrings matched against lowercased path). First match wins.
_KIND_PATH_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("header", ("header", "cornheader")),
    ("frontloader", ("frontloader", "palletfork", "wheelloader", "skidsteer", "telehandler")),
    ("forklift", ("forklift", "jungheinrich", "/efg")),
    ("baler", ("baler", "bigpack", "squarebaler", "roundbaler")),
    ("spreader", ("spreader", "agrispread", "manurespreader", "slurrytank", "slurryspreader")),
    ("harvester", ("harvester", "combine", "colossus")),
    ("bike", ("/bike", "dirtbike", "motorcycle")),
    ("utility", ("gator", "outlander", "ranger", "canam", "utv", "atv", "quadbike")),
    (
        "trailer",
        (
            "trailer",
            "tipper",
            "augerwagon",
            "lowloader",
            "semitrailer",
            "dolly",
            "watertrailer",
            "liquidtrailer",
            "mobiletank",
            "hooklift",
        ),
    ),
    (
        "tool",
        (
            "cultivat",
            "plow",
            "plough",
            "harrow",
            "roller",
            "seeder",
            "planter",
            "sower",
            "mower",
            "tedder",
            "rake",
            "rotocare",
            "rexius",
            "citan",
            "sprayer",
            "subsoiler",
            "powerharrow",
            "cleaningcart",
            "weeder",
            "mulcher",
            "topper",
            "haulm",
        ),
    ),
    (
        "tractor",
        (
            "tractor",
            "fastrac",
            "/puma",
            "xerion",
            "magnum",
            "optum",
            "quadtrac",
            "steiger",
            "roundfender",
            "lizard_mt",
        ),
    ),
]

# Short model codes matched only against the file stem (word-ish boundaries).
_TRACTOR_STEM_CODES = ("t7", "t8", "6r", "7r", "8r", "9r", "4640")

_OBJECT_KIND_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("fertilizer", ("fertilizer",)),
    ("herbicide", ("herbicide",)),
    ("lime", ("lime",)),
    ("seed", ("seed", "pioneer", "seeds")),
    ("bigbag", ("bigbag", "bigbagpallet")),
    ("pallet", ("pallet", "liquidtank")),
]


def humanize_id(value: str) -> str:
    """Turn WHEAT / frontloaderPalletFork / FS25_Foo into readable labels."""
    if not value:
        return ""
    s = value
    if s.startswith("$moddir$"):
        s = s[len("$moddir$") :]
    s = s.replace("\\", "/").split("/")[-1]
    if s.endswith(".xml"):
        s = s[:-4]
    if s in BRAND_LABELS:
        return BRAND_LABELS[s]
    if s in PERIOD_LABELS:
        return PERIOD_LABELS[s]
    # SCREAMING_SNAKE
    if "_" in s and s.upper() == s:
        return " ".join(p.capitalize() for p in s.split("_") if p)
    # ALLCAPS token (WHEAT, HERBICIDE)
    if s.isupper():
        return s.capitalize()
    # plain lowercase brand/token
    if s.islower() and s.isalpha():
        return s.capitalize()
    if "_" in s:
        parts = []
        for p in s.split("_"):
            if not p:
                continue
            if p.upper() == p and len(p) <= 4:
                parts.append(p)
            else:
                parts.append(p[:1].upper() + p[1:])
        return " ".join(parts).replace("Fs25 ", "").replace("FS25 ", "")
    # camelCase / PascalCase / alnum model codes
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", s)
    spaced = re.sub(r"([A-Za-z])(\d)", r"\1 \2", spaced)
    spaced = re.sub(r"(\d)([A-Za-z])", r"\1 \2", spaced)
    spaced = spaced.strip()
    if spaced:
        spaced = spaced[0].upper() + spaced[1:]
    return spaced


def day_clock(day_time_ms: str | None) -> str | None:
    """Convert FS dayTime milliseconds-since-midnight to HH:MM."""
    if not day_time_ms:
        return None
    try:
        ms = int(float(day_time_ms))
    except ValueError:
        return None
    total_sec = (ms // 1000) % (24 * 3600)
    hours = total_sec // 3600
    minutes = (total_sec % 3600) // 60
    return f"{hours:02d}:{minutes:02d}"


def _match_kind(haystack: str, rules: list[tuple[str, tuple[str, ...]]]) -> str | None:
    for kind, needles in rules:
        if any(n in haystack for n in needles):
            return kind
    return None


def _stem_has_model_code(stem: str, codes: tuple[str, ...]) -> bool:
    for code in codes:
        if re.search(rf"(?<![a-z0-9]){re.escape(code)}(?![0-9])", stem):
            return True
    return False


# Explicit stems / path fragments for this farm + common FS25 stock (checked first).
_KIND_STEM_HINTS: dict[str, str] = {
    "puma": "tractor",
    "xerion12": "tractor",
    "xerion": "tractor",
    "fastracicon8000": "tractor",
    "fastrac": "tractor",
    "jd_4640": "tractor",
    "johndeere110_120_roundfender": "tractor",
    "lizard_mt": "tractor",
    "tr34090": "trailer",
    "hp20": "trailer",
    "dpw1800": "trailer",
    "watertrailer550": "trailer",
    "liquidtrailer": "trailer",
    "mobiletank": "trailer",
    "frontloader683r": "frontloader",
    "frontloaderpalletfork": "frontloader",
    "efgs50s": "forklift",
    "bigpack1290hdpvc": "baler",
    "as2100": "spreader",
    "rotocarev12400": "tool",
    "rexius1230": "tool",
    "citan15001c": "tool",
    "cleaningcart": "tool",
    "colossus9000": "harvester",
    "titancornheaderunreal": "header",
    "titanheaderunreal": "header",
    "gator2x4": "utility",
    "outlandermax": "utility",
    "bike": "bike",
    "lizard_350_excf": "bike",
    "herbicidetank": "herbicide",
    "bigbagpallet_fertilizer": "fertilizer",
    "bigbagpallet_lime": "lime",
    "pioneerpallet": "seed",
}


def classify_asset_kind(filename: str, fill_type: str = "") -> str:
    """Infer a human-useful equipment kind from path / fill evidence."""
    raw = filename or ""
    path = raw.replace("\\", "/").lower()
    fill = (fill_type or "").lower()
    stem = Path(path).stem.lower()
    hay = f"{path} {stem}"

    is_mod = path.startswith("$moddir$")
    is_pdlc = path.startswith("$pdlcdir$")
    parts = path.split("/")

    # Fill-backed supplies only for placeables (not spreaders that carry fertilizer).
    is_placeable = (
        "data/objects/" in path
        or "/objects/" in path
        or "bigbag" in path
        or "/pallets/" in path
    )
    if is_placeable and fill in {"fertilizer", "herbicide", "lime", "seeds", "seed"}:
        return "seed" if fill.startswith("seed") else fill

    if stem in _USER_STEM_HINTS:
        return _USER_STEM_HINTS[stem]
    if stem in _KIND_STEM_HINTS:
        return _KIND_STEM_HINTS[stem]

    if _stem_has_model_code(stem, _TRACTOR_STEM_CODES):
        return "tractor"

    # Placeable objects / bags
    if is_placeable:
        obj = _match_kind(hay, _OBJECT_KIND_RULES)
        if obj:
            return obj
        return "object"

    # Path heuristics for vehicles, mods, and DLC
    matched = _match_kind(hay, _KIND_PATH_RULES)
    if matched:
        return matched

    if is_mod:
        return "mod"
    if is_pdlc and len(parts) >= 3 and parts[1] == "vehicles":
        return "vehicle"
    if len(parts) >= 3 and parts[0] == "data" and parts[1] == "vehicles":
        return "vehicle"
    return "other"


def vehicle_meta(filename: str, fill_type: str = "") -> dict[str, str]:
    raw = filename or ""
    is_mod = raw.startswith("$moddir$")
    is_pdlc = raw.startswith("$pdlcdir$")
    parts = raw.replace("\\", "/").split("/")
    brand = ""

    if is_mod:
        # $moddir$FS25_Some_Mod/… → brand from mod folder title
        mod_folder = parts[0][len("$moddir$") :] if parts else ""
        brand = humanize_id(mod_folder) or "Mod"
    elif is_pdlc:
        # $pdlcdir$pack/vehicles/brand/model/…
        if len(parts) >= 4 and parts[1] == "vehicles":
            brand = humanize_id(parts[2])
        else:
            brand = humanize_id(parts[0][len("$pdlcdir$") :] if parts else "") or "DLC"
    elif len(parts) >= 3 and parts[0] == "data":
        if parts[1] == "vehicles":
            brand = humanize_id(parts[2])
        elif parts[1] == "objects":
            if parts[2] == "pallets" and len(parts) >= 4:
                brand = humanize_id(parts[3])
            else:
                brand = humanize_id(parts[2])
        elif len(parts) > 2:
            brand = humanize_id(parts[2])

    kind = classify_asset_kind(raw, fill_type)
    kind_label = KIND_LABELS.get(kind, humanize_id(kind) or kind)
    name = humanize_id(Path(raw).name)
    path_l = raw.replace("\\", "/").lower()
    if kind == "fertilizer":
        name = "Fertilizer big bag" if "bigbag" in path_l else "Fertilizer"
    elif kind == "lime":
        name = "Lime big bag" if "bigbag" in path_l else "Lime"
    elif kind == "herbicide":
        name = "Herbicide tank" if "tank" in path_l else "Herbicide"
    elif kind == "seed":
        name = "Seed pallet"
    return {
        "name": name,
        "brand": brand,
        "kind": kind,
        "kindLabel": kind_label,
        "searchText": " ".join(
            x
            for x in [name, brand, kind, kind_label, humanize_id(raw), raw, fill_type]
            if x
        ).lower(),
    }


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
        title = html.unescape((m.text or "").strip())
        name = m.get("name") or ""
        author = html.unescape(m.get("author") or "")
        mods.append(
            {
                "name": name,
                "author": author,
                "version": m.get("version") or "",
                "title": title or humanize_id(name),
                "searchText": f"{title} {name} {author}".lower(),
            }
        )
    day_time = root.get("dayTime")
    return {
        "game": root.get("game"),
        "version": root.get("version"),
        "name": root.get("name"),
        "mapName": root.get("mapName"),
        "mapSize": root.get("mapSize"),
        "dayTime": day_time,
        "clock": day_clock(day_time),
        "slots": {
            "capacity": _i(slots.get("capacity") if slots is not None else None),
            "numUsed": _i(slots.get("numUsed") if slots is not None else None),
        },
        "players": players,
        "mods": mods,
    }


def parse_fields(data: bytes) -> dict[str, Any]:
    """Farmlands + Fields from dedicated-server-stats.xml (ownership/area only)."""
    root = ET.fromstring(data)

    farmlands: list[dict[str, Any]] = []
    by_id: dict[int, dict[str, Any]] = {}
    farmlands_el = root.find("Farmlands")
    for fl in farmlands_el.findall("Farmland") if farmlands_el is not None else []:
        fid = _i(fl.get("id"))
        owner = _i(fl.get("owner"))
        area_ha = round(_f(fl.get("area")), 2)
        price = round(_f(fl.get("price")))
        name = fl.get("name") or str(fid)
        item: dict[str, Any] = {
            "id": fid,
            "name": name,
            "owner": owner,
            "isOwned": owner != 0,
            "areaHa": area_ha,
            "price": price,
            "x": round(_f(fl.get("x"))),
            "z": round(_f(fl.get("z"))),
        }
        farmlands.append(item)
        by_id[fid] = item

    fields: list[dict[str, Any]] = []
    fields_el = root.find("Fields")
    for field in fields_el.findall("Field") if fields_el is not None else []:
        fid = _i(field.get("id"))
        item = {
            "id": fid,
            "x": round(_f(field.get("x"))),
            "z": round(_f(field.get("z"))),
            "isOwned": (field.get("isOwned") or "").lower() == "true",
        }
        match = by_id.get(fid)
        if match is not None:
            item["areaHa"] = match["areaHa"]
        fields.append(item)

    owned = [f for f in farmlands if f["isOwned"]]
    unowned = [f for f in farmlands if not f["isOwned"]]
    return {
        "farmlands": farmlands,
        "fields": fields,
        "summary": {
            "farmlandCount": len(farmlands),
            "ownedFarmlands": len(owned),
            "ownedAreaHa": round(sum(f["areaHa"] for f in owned), 2),
            "ownedValue": round(sum(f["price"] for f in owned)),
            "unownedAreaHa": round(sum(f["areaHa"] for f in unowned), 2),
            "fieldCount": len(fields),
            "ownedFields": sum(1 for f in fields if f["isOwned"]),
            "enrichment": None,
        },
    }


def _strip_bom(data: bytes) -> bytes:
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:]
    return data


def _crop_token(raw: str | None) -> str | None:
    value = (raw or "").strip()
    if not value:
        return None
    upper = value.upper()
    if upper in {"UNKNOWN", "NONE", "FALLOW", "0"}:
        return None
    return upper


def _enrichment_from_parts(
    *,
    crop: str | None,
    planned: str | None,
    growth_stage: int,
    ground_type: str | None,
    ready: bool | None,
    weed_state: int | None = None,
) -> dict[str, Any]:
    ground = (ground_type or "").strip().upper() or None
    if ready is None:
        ready = bool(ground and "HARVEST_READY" in ground)
    item: dict[str, Any] = {
        "crop": crop,
        "cropLabel": humanize_id(crop) if crop else None,
        "plannedCrop": planned,
        "plannedCropLabel": humanize_id(planned) if planned else None,
        "growthStage": growth_stage,
        "groundType": ground,
        "groundLabel": humanize_id(ground) if ground else None,
        "readyToHarvest": bool(ready),
    }
    if weed_state is not None:
        item["weedState"] = weed_state
    return item


def parse_fields_enrichment_xml(data: bytes) -> dict[int, dict[str, Any]]:
    """Savegame fields.xml — crop/growth snapshot written on autosave."""
    root = ET.fromstring(_strip_bom(data))
    out: dict[int, dict[str, Any]] = {}
    for field in root.findall("field"):
        fid = _i(field.get("id"))
        if fid <= 0:
            continue
        crop = _crop_token(field.get("fruitType"))
        planned = _crop_token(field.get("plannedFruit"))
        out[fid] = _enrichment_from_parts(
            crop=crop,
            planned=planned,
            growth_stage=_i(field.get("growthState")),
            ground_type=field.get("groundType"),
            ready=None,
            weed_state=_i(field.get("weedState")),
        )
    return out


def parse_fields_enrichment_json(data: bytes) -> dict[int, dict[str, Any]]:
    """Optional mod export (FarmMonitor-style fields.json or our shape)."""
    payload = json.loads(_strip_bom(data).decode("utf-8"))
    rows: list[Any]
    if isinstance(payload, list):
        rows = payload
    elif isinstance(payload, dict):
        candidates = payload.get("fields")
        if not isinstance(candidates, list):
            candidates = payload.get("data")
        rows = candidates if isinstance(candidates, list) else []
    else:
        rows = []

    out: dict[int, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        fid = _i(str(row.get("id") if row.get("id") is not None else row.get("farmlandId") or 0))
        if fid <= 0:
            continue
        crop = _crop_token(
            str(row.get("crop") or row.get("fruitType") or row.get("fruit") or "")
        )
        planned = _crop_token(str(row.get("plannedCrop") or row.get("plannedFruit") or ""))
        ready_raw = row.get("readyToHarvest", row.get("harvestReady"))
        ready: bool | None
        if isinstance(ready_raw, bool):
            ready = ready_raw
        elif ready_raw is None:
            ready = None
        else:
            ready = str(ready_raw).strip().lower() in {"1", "true", "yes"}
        out[fid] = _enrichment_from_parts(
            crop=crop,
            planned=planned,
            growth_stage=_i(str(row.get("growthStage") if row.get("growthStage") is not None else 0)),
            ground_type=str(row.get("groundType") or "") or None,
            ready=ready,
            weed_state=_i(str(row["weedState"])) if row.get("weedState") is not None else None,
        )
    return out


def load_field_enrichment(path: Path) -> tuple[dict[int, dict[str, Any]], str] | None:
    """Load optional crop enrichment from a filesystem path. Returns None if unset/missing."""
    if not path.is_file():
        return None
    data = path.read_bytes()
    suffix = path.suffix.lower()
    if suffix == ".json":
        return parse_fields_enrichment_json(data), "json"
    if suffix in {".xml", ""}:
        return parse_fields_enrichment_xml(data), "xml"
    # sniff
    stripped = _strip_bom(data).lstrip()
    if stripped.startswith(b"{") or stripped.startswith(b"["):
        return parse_fields_enrichment_json(data), "json"
    return parse_fields_enrichment_xml(data), "xml"


def merge_field_enrichment(
    payload: dict[str, Any],
    enrichment: dict[int, dict[str, Any]] | None,
    *,
    source: str | None = None,
    path: str | None = None,
) -> dict[str, Any]:
    """Attach optional crop/growth fields; Phase 1 shape unchanged when enrichment is absent."""
    summary = dict(payload.get("summary") or {})
    if not enrichment:
        summary["enrichment"] = None
        payload["summary"] = summary
        return payload

    enriched = 0
    ready = 0
    for field in payload.get("fields") or []:
        hit = enrichment.get(_i(str(field.get("id"))))
        if not hit:
            continue
        field.update(hit)
        enriched += 1
        if hit.get("readyToHarvest"):
            ready += 1

    # Table UI is farmland-centric; copy the same optional keys when ids align.
    for fl in payload.get("farmlands") or []:
        hit = enrichment.get(_i(str(fl.get("id"))))
        if hit:
            fl.update(hit)

    summary["enrichment"] = {
        "source": source,
        "path": path,
        "fieldCount": len(enrichment),
        "enrichedFields": enriched,
        "readyToHarvest": ready,
    }
    payload["summary"] = summary
    return payload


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
        "playTimeHours": _f(statistics.findtext("playTime") if statistics is not None else None),
        "economicDifficulty": (
            settings.findtext("economicDifficulty") if settings is not None else None
        ),
        "timeScale": _f(settings.findtext("timeScale") if settings is not None else None),
        "plannedDaysPerPeriod": _i(
            settings.findtext("plannedDaysPerPeriod") if settings is not None else None
        ),
        "growthMode": _i(settings.findtext("growthMode") if settings is not None else None),
        "currentDay": _i(environment.findtext("currentDay") if environment is not None else None),
    }


def load_asset_hints(path: Path | None) -> dict[str, str]:
    """Load optional stem→kind overrides from JSON: {\"stems\": {\"puma\": \"tractor\"}}."""
    if path is None or not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        log.warning("asset hints %s: %s", path, e)
        return {}
    stems = payload.get("stems") if isinstance(payload, dict) else None
    if not isinstance(stems, dict):
        return {}
    valid = set(KIND_LABELS)
    out: dict[str, str] = {}
    for raw_key, raw_kind in stems.items():
        key = str(raw_key).strip().lower()
        kind = str(raw_kind).strip().lower()
        if key and kind in valid:
            out[key] = kind
    return out


def apply_user_stem_hints(hints: dict[str, str]) -> None:
    _USER_STEM_HINTS.clear()
    _USER_STEM_HINTS.update(hints)


def annotate_vehicles(vehicles: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for v in vehicles:
        v["needsReview"] = v.get("kind") in GENERIC_KINDS
    return vehicles


class SubmissionsStore:
    """Append-only JSONL store for classification suggestions."""

    def __init__(
        self,
        path: Path,
        *,
        admin_token: str | None = None,
        max_per_hour: int = 30,
    ) -> None:
        self.path = path
        self.admin_token = admin_token
        self.max_per_hour = max(1, max_per_hour)
        self._lock = threading.Lock()
        self._recent: dict[str, list[float]] = {}

    @property
    def enabled(self) -> bool:
        return True

    def _rate_ok(self, ip: str) -> bool:
        now = time.monotonic()
        window = 3600.0
        with self._lock:
            times = [t for t in self._recent.get(ip, []) if now - t < window]
            if len(times) >= self.max_per_hour:
                self._recent[ip] = times
                return False
            times.append(now)
            self._recent[ip] = times
        return True

    def append(self, record: dict[str, Any], remote: str) -> None:
        if not self._rate_ok(remote):
            raise ValueError("rate limit exceeded — try again later")
        record = dict(record)
        record["submittedAt"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        record["remoteAddr"] = remote
        line = json.dumps(record, allow_nan=False) + "\n"
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(line)

    def list_records(self, token: str | None) -> list[dict[str, Any]]:
        if self.admin_token and token != self.admin_token:
            raise PermissionError("invalid admin token")
        if not self.path.is_file():
            return []
        out: list[dict[str, Any]] = []
        for raw in self.path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict):
                out.append(row)
        return out


def _clean_str(value: Any, *, max_len: int = 500) -> str:
    return str(value or "").strip()[:max_len]


def validate_submission(body: Any) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise ValueError("body must be a JSON object")
    # Honeypot for bots — must stay empty.
    if _clean_str(body.get("website")):
        raise ValueError("invalid submission")

    kind = _clean_str(body.get("type")).lower()
    if kind not in {"vehicle", "mod"}:
        raise ValueError("type must be vehicle or mod")

    suggested = _clean_str(body.get("suggestedKind")).lower()
    note = _clean_str(body.get("note"), max_len=2000)
    if suggested and suggested not in KIND_LABELS:
        raise ValueError("suggestedKind is not a recognized equipment type")
    if not suggested and not note:
        raise ValueError("pick a suggested type or add a note")

    record: dict[str, Any] = {
        "type": kind,
        "suggestedKind": suggested or None,
        "note": note or None,
    }

    if kind == "vehicle":
        record.update(
            {
                "itemId": _clean_str(body.get("itemId"), max_len=120),
                "filename": _clean_str(body.get("filename"), max_len=400),
                "name": _clean_str(body.get("name"), max_len=200),
                "brand": _clean_str(body.get("brand"), max_len=200),
                "currentKind": _clean_str(body.get("currentKind"), max_len=40),
            }
        )
        suggested_name = _clean_str(body.get("suggestedName"), max_len=200)
        suggested_brand = _clean_str(body.get("suggestedBrand"), max_len=200)
        if suggested_name:
            record["suggestedName"] = suggested_name
        if suggested_brand:
            record["suggestedBrand"] = suggested_brand
        if not record["filename"] and not record["itemId"]:
            raise ValueError("vehicle submission needs filename or itemId")
    else:
        record.update(
            {
                "modName": _clean_str(body.get("modName") or body.get("name"), max_len=200),
                "title": _clean_str(body.get("title"), max_len=300),
                "author": _clean_str(body.get("author"), max_len=200),
            }
        )
        suggested_title = _clean_str(body.get("suggestedTitle"), max_len=300)
        if suggested_title:
            record["suggestedTitle"] = suggested_title
        if not record["modName"]:
            raise ValueError("mod submission needs modName")

    return record


def parse_vehicles(data: bytes) -> list[dict[str, Any]]:
    root = ET.fromstring(data)
    out: list[dict[str, Any]] = []
    for v in root.findall("vehicle"):
        filename = v.get("filename") or ""
        fill_type = ""
        fill_level = 0.0
        fill_unit = v.find("fillUnit")
        if fill_unit is not None:
            unit = fill_unit.find("unit")
            if unit is not None:
                fill_type = unit.get("fillType") or ""
                fill_level = _f(unit.get("fillLevel"))
        meta = vehicle_meta(filename, fill_type)
        fill_label = humanize_id(fill_type) if fill_type else ""
        item: dict[str, Any] = {
            "id": v.get("uniqueId") or f"idx-{len(out)}",
            "name": meta["name"],
            "brand": meta["brand"],
            "kind": meta["kind"],
            "kindLabel": meta["kindLabel"],
            "filename": filename,
            "ageDays": _f(v.get("age")),
            "price": _f(v.get("price")),
            "farmId": v.get("farmId") or "",
            "propertyState": v.get("propertyState") or "",
            "propertyLabel": humanize_id(v.get("propertyState") or "") or "—",
            "operatingHours": _f(v.get("operatingTime")) / 3600.0,
            "fillType": fill_type,
            "fillLabel": fill_label,
            "fillLevel": fill_level,
            "searchText": " ".join(
                x
                for x in [
                    meta["searchText"],
                    fill_type,
                    fill_label,
                    v.get("propertyState") or "",
                ]
                if x
            ).lower(),
        }
        wearable = v.find("wearable")
        if wearable is not None:
            item["damage"] = _f(wearable.get("damage"))
        washable = v.find("washable")
        if washable is not None:
            dirt = washable.find("dirtNode")
            if dirt is not None:
                item["dirt"] = _f(dirt.get("amount"))
        component = v.find("component")
        if component is not None and component.get("position"):
            parts = component.get("position", "").split()
            if len(parts) >= 3:
                item["x"], item["y"], item["z"] = _f(parts[0]), _f(parts[1]), _f(parts[2])
        out.append(item)
    return out


def parse_sales(data: bytes) -> list[dict[str, Any]]:
    root = ET.fromstring(data)
    out: list[dict[str, Any]] = []
    for item in root.findall("item"):
        filename = item.get("xmlFilename") or ""
        meta = vehicle_meta(filename)
        is_generated = parse_bool(item.get("isGenerated"))
        out.append(
            {
                "id": f"idx-{len(out)}",
                "name": meta["name"],
                "brand": meta["brand"],
                "kind": meta["kind"],
                "kindLabel": meta["kindLabel"],
                "xmlFilename": filename,
                "price": _f(item.get("price")),
                "ageDays": _f(item.get("age")),
                "operatingHours": _f(item.get("operatingTime")) / 3600.0,
                "wear": _f(item.get("wear")),
                "damage": _f(item.get("damage")),
                "timeLeft": int(_f(item.get("timeLeft"))),
                "isGenerated": is_generated,
                "saleType": "generated" if is_generated else "player",
                "saleTypeLabel": "Dealer" if is_generated else "Player sale",
                "searchText": " ".join(
                    x
                    for x in [
                        meta["searchText"],
                        "dealer" if is_generated else "player sale",
                    ]
                    if x
                ).lower(),
            }
        )
    return out


def parse_economy(data: bytes) -> dict[str, Any]:
    root = ET.fromstring(data)
    fill_types = []
    fill_types_el = root.find("fillTypes")
    for ft in fill_types_el.findall("fillType") if fill_types_el is not None else []:
        name = ft.get("fillType") or ""
        if not name or name == "UNKNOWN":
            continue
        by_period: dict[str, float] = {}
        hist = ft.find("history")
        if hist is not None:
            for period in hist.findall("period"):
                key = period.get("period") or ""
                if key:
                    by_period[key] = _f(period.text)
        history = []
        prices = []
        for idx, key in enumerate(PERIODS):
            price = by_period.get(key, 0.0)
            history.append(
                {
                    "period": key,
                    "label": PERIOD_LABELS[key],
                    "index": idx,
                    "price": price,
                }
            )
            if price > 0:
                prices.append(price)
        if not prices:
            continue
        best = max(history, key=lambda h: h["price"])
        worst = min((h for h in history if h["price"] > 0), key=lambda h: h["price"])
        fill_types.append(
            {
                "id": name,
                "name": humanize_id(name),
                "totalAmount": _f(ft.get("totalAmount")),
                "history": history,
                "bestPeriod": best,
                "worstPeriod": worst,
                "minPrice": min(prices),
                "maxPrice": max(prices),
                "searchText": f"{humanize_id(name)} {name}".lower(),
            }
        )
    return {
        "periods": [{"id": p, "label": PERIOD_LABELS[p], "index": i} for i, p in enumerate(PERIODS)],
        "fillTypes": fill_types,
        "note": (
            "Seasonal sell-price curve from the dedicated-server economy feed. "
            "The Web API does not expose the current in-game period — set it in the UI."
        ),
    }


class App:
    def __init__(
        self,
        client: FS25Client,
        cache: Cache,
        web_root: Path,
        fields_enrich_path: Path | None = None,
        sales_path: Path | None = None,
        ui: dict[str, Any] | None = None,
        submissions: SubmissionsStore | None = None,
    ) -> None:
        self.client = client
        self.cache = cache
        self.web_root = web_root.resolve()
        self.fields_enrich_path = fields_enrich_path
        self.sales_path = sales_path
        self.ui = ui or {}
        self.submissions = submissions

    def stats_payload(self) -> dict[str, Any]:
        payload = parse_stats(self.cached("stats", self.client.stats))
        payload["ui"] = self.ui
        return payload

    def vehicles_payload(self) -> dict[str, Any]:
        vehicles = annotate_vehicles(parse_vehicles(self.client.savegame("vehicles")[0]))
        present = {v["kind"] for v in vehicles}
        kinds = [
            {"id": kid, "label": label}
            for kid, label in KIND_LABELS.items()
            if kid in present
        ]
        return {"vehicles": vehicles, "count": len(vehicles), "kinds": kinds}

    def cached(self, key: str, fetch: Callable[[], tuple[bytes, str]]) -> bytes:
        data, _ct = self.cache.get_or_load(key, fetch)
        return data

    def cached_json(self, key: str, producer: Callable[[], Any]) -> bytes:
        """Parse once per TTL and cache the serialized JSON response body."""

        def load() -> tuple[bytes, str]:
            payload = producer()
            body = json.dumps(payload, indent=2, allow_nan=False).encode("utf-8") + b"\n"
            return body, "application/json; charset=utf-8"

        body, _ct = self.cache.get_or_load(f"json:{key}", load)
        return body

    def fields_payload(self) -> dict[str, Any]:
        payload = parse_fields(self.cached("stats", self.client.stats))
        enrich_path = self.fields_enrich_path
        if enrich_path is None:
            return merge_field_enrichment(payload, None)
        try:
            loaded = load_field_enrichment(enrich_path)
        except Exception:  # noqa: BLE001
            log.exception("fields enrichment failed for %s", enrich_path)
            return merge_field_enrichment(payload, None)
        if loaded is None:
            return merge_field_enrichment(payload, None)
        enrichment, source = loaded
        return merge_field_enrichment(
            payload,
            enrichment,
            source=source,
            path=str(enrich_path),
        )

    def sales_payload(self) -> dict[str, Any]:
        sales_path = self.sales_path
        if sales_path is None:
            return {"items": [], "count": 0, "source": None}
        try:
            items = parse_sales(sales_path.read_bytes())
        except Exception:  # noqa: BLE001
            log.exception("sales load failed for %s", sales_path)
            return {"items": [], "count": 0, "source": str(sales_path), "error": "load failed"}
        present = {item["kind"] for item in items}
        kinds = [
            {"id": kid, "label": label}
            for kid, label in KIND_LABELS.items()
            if kid in present
        ]
        return {
            "items": items,
            "count": len(items),
            "source": str(sales_path),
            "kinds": kinds,
        }


def make_handler(app: App) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        # Keep-alive from cloudflared / browsers idles between polls; a short
        # socket timeout produces spurious "Request timed out" and can strand
        # in-flight JSON refreshes so the Fields panel never fills.
        timeout = None
        server_version = "fs25-dashboard/0.1"
        sys_version = ""

        def log_message(self, fmt: str, *args: Any) -> None:
            log.info("%s - %s", self.address_string(), fmt % args)

        def _security(self) -> None:
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "SAMEORIGIN")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data:; "
                "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
                "font-src 'self' https://fonts.gstatic.com; "
                "object-src 'none'; base-uri 'self'; frame-ancestors 'self'",
            )

        def _send(self, code: int, body: bytes, content_type: str, cache_control: str = "no-store") -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache_control)
            self._security()
            self.end_headers()
            self._headers_sent = True
            if not getattr(self, "_head_only", False):
                self.wfile.write(body)

        def _json(self, code: int, payload: Any) -> None:
            body = json.dumps(payload, indent=2, allow_nan=False).encode("utf-8") + b"\n"
            self._send(code, body, "application/json; charset=utf-8")

        def _json_bytes(self, body: bytes) -> None:
            self._send(200, body, "application/json; charset=utf-8")

        def _err(self, err: Exception) -> None:
            log.exception("api error")
            if getattr(self, "_headers_sent", False):
                self.close_connection = True
                return
            if isinstance(err, RuntimeError):
                self._json(502, {"error": "upstream request failed"})
            else:
                self._json(500, {"error": "internal error"})

        def do_HEAD(self) -> None:  # noqa: N802
            self._head_only = True
            self.do_GET()

        def _read_json_body(self) -> Any:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0:
                raise ValueError("empty body")
            if length > MAX_SUBMISSION_BYTES:
                raise ValueError("payload too large")
            raw = self.rfile.read(length)
            return json.loads(raw.decode("utf-8"))

        def _query_token(self) -> str | None:
            qs = self.path.split("?", 1)
            if len(qs) < 2:
                return None
            params = parse_qs(qs[1], keep_blank_values=True)
            tok = params.get("token", [None])[0]
            return tok.strip() if tok else None

        def do_POST(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            try:
                if path != "/api/submissions":
                    self._json(404, {"error": "not found"})
                    return
                store = app.submissions
                if store is None:
                    self._json(503, {"error": "submissions disabled"})
                    return
                body = self._read_json_body()
                record = validate_submission(body)
                store.append(record, self.client_address[0])
                self._json(201, {"ok": True})
            except ValueError as e:
                self._json(400, {"error": str(e)})
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True
            except json.JSONDecodeError:
                self._json(400, {"error": "invalid JSON"})
            except Exception as e:  # noqa: BLE001
                self._err(e)

        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            try:
                if path == "/api/submissions":
                    store = app.submissions
                    if store is None:
                        self._json(503, {"error": "submissions disabled"})
                        return
                    try:
                        rows = store.list_records(self._query_token())
                    except PermissionError:
                        self._json(403, {"error": "forbidden"})
                        return
                    self._json(200, {"submissions": rows, "count": len(rows)})
                    return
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
                    self._json_bytes(app.cached_json("stats", app.stats_payload))
                    return
                if path == "/api/fields":
                    self._json_bytes(app.cached_json("fields", app.fields_payload))
                    return
                if path == "/api/career":
                    self._json_bytes(
                        app.cached_json(
                            "career",
                            lambda: parse_career(app.client.savegame("careerSavegame")[0]),
                        )
                    )
                    return
                if path == "/api/vehicles":
                    self._json_bytes(app.cached_json("vehicles", app.vehicles_payload))
                    return
                if path == "/api/sales":
                    self._json_bytes(app.cached_json("sales", app.sales_payload))
                    return
                if path == "/api/economy":
                    self._json_bytes(
                        app.cached_json(
                            "economy",
                            lambda: parse_economy(app.client.savegame("economy")[0]),
                        )
                    )
                    return
                if path == "/api/map.jpg":
                    data, ct = app.cache.get_or_load("map", app.client.map_jpg)
                    max_age = max(1, int(app.cache.ttl))
                    self._send(200, data, ct, cache_control=f"public, max-age={max_age}")
                    return

                # static
                rel = "index.html" if path in ("/", "") else path.lstrip("/")
                file_path = (app.web_root / rel).resolve()
                try:
                    in_root = file_path.is_relative_to(app.web_root)
                except ValueError:
                    in_root = False
                if not in_root or not file_path.is_file():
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
                cache = "no-cache" if file_path.suffix.lower() in {".html", ".js", ".css"} else "public, max-age=60"
                self._send(200, data, ct, cache_control=cache)
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True
            except Exception as e:  # noqa: BLE001
                self._err(e)

    return Handler


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    here = Path(__file__).resolve().parent
    load_dotenv(here / ".env")
    load_dotenv(Path.cwd() / ".env")

    base = env("FS25_BASE_URL")
    if not base:
        raise SystemExit(
            "FS25_BASE_URL is required (your FS25 dedicated server, e.g. http://192.168.1.50:8080)"
        )
    code = env("FS25_API_CODE")
    if not code:
        raise SystemExit("FS25_API_CODE is required (set it in .env or the environment)")
    listen = env("LISTEN_ADDR", "0.0.0.0:8080") or "0.0.0.0:8080"
    web_root = Path(env("WEB_ROOT", str(here / "web")) or str(here / "web"))
    ttl = parse_ttl(env("CACHE_TTL", "60s") or "60s")
    enrich_raw = env("FS25_FIELDS_ENRICH")
    enrich_path = Path(enrich_raw).expanduser() if enrich_raw else None
    sales_raw = env("FS25_SALES_FILE")
    sales_path = Path(sales_raw).expanduser() if sales_raw else None

    hints_raw = env("ASSET_HINTS_FILE")
    hints_path = Path(hints_raw).expanduser() if hints_raw else None
    apply_user_stem_hints(load_asset_hints(hints_path))

    submissions: SubmissionsStore | None = None
    submissions_raw = env("SUBMISSIONS_FILE")
    if submissions_raw:
        submissions = SubmissionsStore(
            Path(submissions_raw).expanduser(),
            admin_token=env("SUBMISSIONS_ADMIN_TOKEN"),
        )

    # UI config forwarded to the frontend via /api/stats.
    ui = {
        "title": env("DASHBOARD_TITLE", "FS25 Dashboard"),
        "currency": (env("CURRENCY", "USD") or "USD").upper(),
        "mapInset": parse_inset(env("MAP_INSET")),
        "mapFlipZ": parse_bool(env("MAP_FLIP_Z")),
        "submissionsEnabled": submissions is not None,
        "kindOptions": [{"id": k, "label": v} for k, v in KIND_LABELS.items()],
    }

    host, _, port_s = listen.rpartition(":")
    host = host.strip() or "0.0.0.0"
    if host.startswith("["):
        log.warning("IPv6 LISTEN_ADDR %r is not supported; binding 0.0.0.0 instead", listen)
        host = "0.0.0.0"
    port = int(port_s)

    app = App(
        FS25Client(base, code),
        Cache(ttl),
        web_root,
        fields_enrich_path=enrich_path,
        sales_path=sales_path,
        ui=ui,
        submissions=submissions,
    )
    httpd = ThreadingHTTPServer((host, port), make_handler(app))
    log.info(
        "listening on %s:%s (proxying %s, cache=%ss, fields_enrich=%s, sales=%s, submissions=%s, asset_hints=%s)",
        host,
        port,
        base,
        ttl,
        enrich_path or "off",
        sales_path or "off",
        submissions.path if submissions else "off",
        hints_path or "off",
    )
    httpd.serve_forever()


if __name__ == "__main__":
    main()
