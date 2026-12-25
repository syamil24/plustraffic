"""On-demand live snapshot collector for the PLUS Seremban-JB estimator."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

COLLECTOR_DIR = Path(__file__).resolve().parent
if str(COLLECTOR_DIR) not in sys.path:
    sys.path.insert(0, str(COLLECTOR_DIR))

from plus_incidents import parse_plus_page  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
WEB_DATA = ROOT / "web" / "data"
LIVE_PATH = WEB_DATA / "live.json"
HISTORY_PATH = WEB_DATA / "history.jsonl"
PROFILES_PATH = WEB_DATA / "profiles.json"
CORRIDOR_PATH = ROOT / "corridor.json"
USER_AGENT = "plus-traffic-buildup/1.0 (personal estimator)"
TOMTOM_BASE = "https://api.tomtom.com/routing/1/calculateRoute"
WEATHER_URL = "https://api.data.gov.my/weather/warning/"
PLUS_URL = "https://www.plus.com.my/"


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def node_map(corridor: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {n["id"]: n for n in corridor["nodes"]}


def loc(node: dict[str, Any]) -> str:
    return f"{node['lat']},{node['lon']}"


def route_nodes(corridor: dict[str, Any], route_id: str) -> list[str]:
    highway = list(corridor["highwaySouthbound"])
    dest = "jb_city"
    if route_id.endswith("_ciq"):
        dest = "ciq"
    if route_id.startswith("south_seremban"):
        return ["panchor"] + highway + [dest]
    if route_id.startswith("south_senawang"):
        start = highway.index("senawang")
        return ["panchor"] + highway[start:] + [dest]
    if route_id.startswith("north_city"):
        return ["jb_city", "pandan"] + list(reversed(highway[:-1])) + ["panchor"]
    if route_id.startswith("north_ciq"):
        return ["ciq", "pandan"] + list(reversed(highway[:-1])) + ["panchor"]
    raise ValueError(route_id)


ROUTE_IDS = [
    "south_seremban_city",
    "south_senawang_ciq",
    "north_city",
    "north_ciq",
]


def http_get(url: str, timeout: int = 25) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except Exception:
        curl = shutil.which("curl") or shutil.which("curl.exe")
        if not curl:
            raise
        proc = subprocess.run(
            [
                curl,
                "-fsSL",
                "--max-time",
                str(timeout),
                "-A",
                USER_AGENT,
                url,
            ],
            capture_output=True,
            timeout=timeout + 5,
            check=False,
        )
        if proc.returncode != 0:
            err = proc.stderr.decode("utf-8", "replace").strip() or f"curl exit {proc.returncode}"
            raise RuntimeError(err) from None
        return proc.stdout


def find_browser() -> str | None:
    env = os.environ.get("PLUS_BROWSER")
    if env and Path(env).exists():
        return env
    candidates = [
        shutil.which("msedge"),
        shutil.which("chrome"),
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
        shutil.which("google-chrome"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        "/usr/bin/microsoft-edge",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
    ]
    for path in candidates:
        if path and Path(path).exists():
            return path
    return None


def fetch_plus_html() -> tuple[str, str]:
    browser = find_browser()
    if browser:
        cmd = [
            browser,
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--virtual-time-budget=15000",
            "--dump-dom",
            PLUS_URL,
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                timeout=40,
                check=False,
            )
            html = proc.stdout.decode("utf-8", "replace")
            if "font-normal-18" in html or "hrs" in html.lower():
                return html, "rendered-public-page"
        except (subprocess.TimeoutExpired, OSError):
            pass
    html = http_get(PLUS_URL).decode("utf-8", "replace")
    return html, "static-html"


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    from math import atan2, cos, radians, sin, sqrt

    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return 6371000 * 2 * atan2(sqrt(a), sqrt(1 - a))


def fetch_baseline_points(key: str, waypoints: list[dict[str, Any]]) -> list[tuple[float, float]]:
    locations = ":".join(loc(n) for n in waypoints)
    query = urllib.parse.urlencode(
        {
            "key": key,
            "traffic": "false",
            "travelMode": "car",
            "routeType": "fastest",
            "routeRepresentation": "polyline",
        }
    )
    url = f"{TOMTOM_BASE}/{locations}/json?{query}"
    payload = json.loads(http_get(url, timeout=40).decode("utf-8"))
    points: list[tuple[float, float]] = []
    for leg in payload["routes"][0].get("legs", []):
        for point in leg.get("points", []):
            points.append((float(point["latitude"]), float(point["longitude"])))
    return points


def snap_nodes_to_polyline(
    nodes: list[dict[str, Any]], points: list[tuple[float, float]]
) -> list[dict[str, Any]]:
    if not points:
        return nodes
    snapped: list[dict[str, Any]] = []
    start_idx = 0
    for node in nodes:
        if node.get("kind") in {"origin", "destination"}:
            snapped.append(node)
            continue
        best_idx = start_idx
        best_dist = float("inf")
        for idx in range(start_idx, len(points)):
            dist = _haversine_m(node["lat"], node["lon"], points[idx][0], points[idx][1])
            if dist < best_dist:
                best_dist = dist
                best_idx = idx
        prev = snapped[-1] if snapped else None
        if prev and _haversine_m(prev["lat"], prev["lon"], points[best_idx][0], points[best_idx][1]) < 400:
            for idx in range(best_idx + 1, len(points)):
                if _haversine_m(prev["lat"], prev["lon"], points[idx][0], points[idx][1]) >= 400:
                    best_idx = idx
                    break
        start_idx = best_idx
        copy = dict(node)
        copy["lat"] = points[best_idx][0]
        copy["lon"] = points[best_idx][1]
        snapped.append(copy)
    return snapped


def fetch_tomtom_route(key: str, nodes: list[dict[str, Any]]) -> dict[str, Any]:
    locations = ":".join(loc(n) for n in nodes)
    query = urllib.parse.urlencode(
        {
            "key": key,
            "traffic": "true",
            "computeTravelTimeFor": "all",
            "travelMode": "car",
            "routeType": "fastest",
            "routeRepresentation": "polyline",
        }
    )
    url = f"{TOMTOM_BASE}/{locations}/json?{query}"
    payload = json.loads(http_get(url, timeout=40).decode("utf-8"))
    route = payload["routes"][0]
    points: list[tuple[float, float]] = []
    for leg in route.get("legs", []):
        for point in leg.get("points", []):
            points.append((float(point["latitude"]), float(point["longitude"])))
    summary = route.get("summary", {})
    return {
        "points": points,
        "lengthMeters": summary.get("lengthInMeters"),
        "liveSeconds": summary.get("travelTimeInSeconds"),
        "delaySeconds": summary.get("trafficDelayInSeconds"),
        "historicSeconds": summary.get("historicTrafficTravelTimeInSeconds"),
        "freeFlowSeconds": summary.get("noTrafficTravelTimeInSeconds"),
    }


def _polyline_cumulative(points: list[tuple[float, float]]) -> list[float]:
    cum = [0.0]
    for i in range(1, len(points)):
        cum.append(cum[-1] + _haversine_m(points[i - 1][0], points[i - 1][1], points[i][0], points[i][1]))
    return cum


def synthesize_corridor_legs(
    corridor_ids: list[str],
    nodes: dict[str, dict[str, Any]],
    route: dict[str, Any],
) -> dict[str, Any]:
    points = route.get("points") or []
    snapped = snap_nodes_to_polyline([nodes[i] for i in corridor_ids], points)
    cum = _polyline_cumulative(points) if points else []
    indexes = []
    start_idx = 0
    for node in snapped:
        if not points:
            indexes.append(0)
            continue
        best_idx = start_idx
        best_dist = float("inf")
        for idx in range(start_idx, len(points)):
            dist = _haversine_m(node["lat"], node["lon"], points[idx][0], points[idx][1])
            if dist < best_dist:
                best_dist = dist
                best_idx = idx
        start_idx = best_idx
        indexes.append(best_idx)

    total_poly = cum[-1] if cum else float(route.get("lengthMeters") or 1)
    legs = []
    for i in range(len(corridor_ids) - 1):
        if cum:
            seg_m = max(200.0, cum[indexes[i + 1]] - cum[indexes[i]])
        else:
            a, b = nodes[corridor_ids[i]], nodes[corridor_ids[i + 1]]
            if a.get("km") is not None and b.get("km") is not None:
                seg_m = abs(a["km"] - b["km"]) * 1000
            else:
                seg_m = _haversine_m(a["lat"], a["lon"], b["lat"], b["lon"]) * 1.25
        share = seg_m / max(total_poly, 1.0)
        legs.append(
            {
                "index": i,
                "fromId": corridor_ids[i],
                "toId": corridor_ids[i + 1],
                "lengthMeters": round(seg_m),
                "liveSeconds": round((route.get("liveSeconds") or 0) * share),
                "delaySeconds": round((route.get("delaySeconds") or 0) * share),
                "historicSeconds": round((route.get("historicSeconds") or 0) * share),
                "freeFlowSeconds": round((route.get("freeFlowSeconds") or 0) * share),
            }
        )
    return {
        "legs": legs,
        "lengthMeters": route.get("lengthMeters"),
        "liveSeconds": route.get("liveSeconds"),
        "delaySeconds": route.get("delaySeconds"),
        "historicSeconds": route.get("historicSeconds"),
        "freeFlowSeconds": route.get("freeFlowSeconds"),
    }


def tomtom_waypoints(route_id: str, nodes: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    if route_id == "south_seremban_city":
        return [nodes["panchor"], nodes["seremban"], nodes["jb_city"]]
    if route_id == "south_senawang_ciq":
        return [nodes["panchor"], nodes["senawang"], nodes["ciq"]]
    if route_id == "north_city":
        return [nodes["jb_city"], nodes["senawang"], nodes["panchor"]]
    if route_id == "north_ciq":
        return [nodes["ciq"], nodes["senawang"], nodes["panchor"]]
    raise ValueError(route_id)


def _corridor_land_weather(text: str) -> bool:
    t = text.lower()
    marine = any(
        marker in t
        for marker in (
            "waters of",
            "perairan",
            "rough seas",
            "laut bergelora",
            "straits of melaka",
            "selat melaka",
        )
    )
    inland_place = bool(
        re.search(
            r"negeri sembilan|n\.\s*sembilan|negeri melaka|melaka \(|malacca \(|negeri johor|johor \(",
            t,
        )
    )
    if marine:
        return inland_place
    if inland_place:
        return True
    if re.search(r"states of[^.]*\b(melaka|malacca|johor)\b", t):
        return True
    if "melaka" in t or "malacca" in t:
        return True
    return False


def fetch_weather() -> dict[str, Any]:
    raw = json.loads(http_get(WEATHER_URL, timeout=20).decode("utf-8"))
    relevant = []
    for item in raw if isinstance(raw, list) else []:
        issue = item.get("warning_issue") or {}
        text = " ".join(
            str(part or "")
            for part in (
                issue.get("title_en"),
                item.get("heading_en"),
                item.get("text_en"),
                issue.get("title_bm"),
                item.get("heading_bm"),
                item.get("text_bm"),
            )
        )
        if not _corridor_land_weather(text):
            continue
        relevant.append(
            {
                "title": issue.get("title_en") or item.get("heading_en"),
                "validFrom": item.get("valid_from"),
                "validTo": item.get("valid_to"),
                "text": item.get("text_en") or item.get("heading_en"),
            }
        )
    rain_words = ("rain", "hujan", "ribut", "thunderstorm", "ribut petir")
    rain = any(
        any(word in ((w.get("title") or "") + " " + (w.get("text") or "")).lower() for word in rain_words)
        for w in relevant
    )
    return {"warnings": relevant[:8], "rainAffectingCorridor": rain}


def update_profiles(snapshot: dict[str, Any]) -> None:
    try:
        stamp = datetime.fromisoformat(snapshot["updatedAt"].replace("Z", "+00:00"))
    except Exception:  # noqa: BLE001
        stamp = datetime.now(timezone.utc)
    local = stamp.astimezone()
    weekday = str(local.weekday())
    hour = str(local.hour)
    profiles: dict[str, Any] = {"segments": {}}
    if PROFILES_PATH.exists():
        try:
            profiles = load_json(PROFILES_PATH)
        except json.JSONDecodeError:
            profiles = {"segments": {}}
    segments = profiles.setdefault("segments", {})
    for route in snapshot.get("routes", {}).values():
        for leg in route.get("legs", []):
            live = leg.get("liveSeconds")
            if not live:
                continue
            key = f"{leg.get('fromId')}->{leg.get('toId')}|{weekday}|{hour}"
            bucket = segments.setdefault(key, {"count": 0, "avgLiveSeconds": 0.0})
            count = int(bucket.get("count") or 0) + 1
            prev = float(bucket.get("avgLiveSeconds") or 0)
            bucket["count"] = count
            bucket["avgLiveSeconds"] = prev + (float(live) - prev) / count
            if leg.get("historicSeconds"):
                bucket["historicSeconds"] = leg["historicSeconds"]
    PROFILES_PATH.write_text(json.dumps(profiles, indent=2), encoding="utf-8")


def fallback_live() -> dict[str, Any]:
    if LIVE_PATH.exists():
        try:
            return load_json(LIVE_PATH)
        except json.JSONDecodeError:
            pass
    return {
        "updatedAt": None,
        "sources": {
            "tomtom": {"ok": False, "error": "No live snapshot yet"},
            "plus": {"ok": False, "error": "No live snapshot yet"},
            "weather": {"ok": False, "error": "No live snapshot yet"},
        },
        "routes": {},
        "plusIncidents": [],
        "weather": {"warnings": [], "rainAffectingCorridor": False},
    }


def collect_snapshot() -> dict[str, Any]:
    corridor = load_json(CORRIDOR_PATH)
    nodes = node_map(corridor)
    now = datetime.now(timezone.utc).isoformat()
    snapshot: dict[str, Any] = {
        "updatedAt": now,
        "sources": {},
        "routes": {},
        "plusIncidents": [],
        "weather": {"warnings": [], "rainAffectingCorridor": False},
    }

    previous = fallback_live()
    key = os.environ.get("TOMTOM_API_KEY", "").strip()
    if not key:
        snapshot["sources"]["tomtom"] = {
            "ok": False,
            "error": "TOMTOM_API_KEY is not set",
        }
    else:
        try:
            for route_id in ROUTE_IDS:
                ids = route_nodes(corridor, route_id)
                raw = fetch_tomtom_route(key, tomtom_waypoints(route_id, nodes))
                snapshot["routes"][route_id] = synthesize_corridor_legs(ids, nodes, raw)
            snapshot["sources"]["tomtom"] = {"ok": True, "error": None, "requests": len(ROUTE_IDS)}
        except urllib.error.HTTPError as exc:
            snapshot["sources"]["tomtom"] = {
                "ok": False,
                "error": f"TomTom HTTP {exc.code}",
                "quotaExceeded": exc.code == 429,
            }
        except Exception as exc:  # noqa: BLE001
            message = str(exc)
            snapshot["sources"]["tomtom"] = {
                "ok": False,
                "error": message,
                "quotaExceeded": "429" in message or "quota" in message.lower(),
            }

    if not snapshot["routes"] and previous.get("routes"):
        snapshot["routes"] = previous["routes"]
        snapshot["sources"].setdefault("tomtom", {})
        snapshot["sources"]["tomtom"]["fallback"] = "last-snapshot"
        snapshot["tomtomFallbackAt"] = previous.get("updatedAt")

    try:
        html, method = fetch_plus_html()
        incidents = parse_plus_page(html, corridor)
        snapshot["plusIncidents"] = incidents
        snapshot["sources"]["plus"] = {
            "ok": True,
            "error": None,
            "method": method,
            "count": len(incidents),
            "corridorCount": sum(1 for i in incidents if i.get("onCorridor")),
        }
    except Exception as exc:  # noqa: BLE001
        snapshot["sources"]["plus"] = {"ok": False, "error": str(exc)}
        if previous.get("plusIncidents"):
            snapshot["plusIncidents"] = previous["plusIncidents"]
            snapshot["sources"]["plus"]["fallback"] = "last-snapshot"

    try:
        snapshot["weather"] = fetch_weather()
        snapshot["sources"]["weather"] = {"ok": True, "error": None}
    except Exception as exc:  # noqa: BLE001
        snapshot["sources"]["weather"] = {"ok": False, "error": str(exc)}
        if previous.get("weather"):
            snapshot["weather"] = previous["weather"]
            snapshot["sources"]["weather"]["fallback"] = "last-snapshot"

    WEB_DATA.mkdir(parents=True, exist_ok=True)
    LIVE_PATH.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
    compact_routes = {}
    for route_id, route in snapshot.get("routes", {}).items():
        compact_routes[route_id] = {
            "liveSeconds": route.get("liveSeconds"),
            "historicSeconds": route.get("historicSeconds"),
            "delaySeconds": route.get("delaySeconds"),
            "legs": [
                {
                    "fromId": leg.get("fromId"),
                    "toId": leg.get("toId"),
                    "liveSeconds": leg.get("liveSeconds"),
                    "historicSeconds": leg.get("historicSeconds"),
                    "delaySeconds": leg.get("delaySeconds"),
                }
                for leg in route.get("legs", [])
            ],
        }
    with HISTORY_PATH.open("a", encoding="utf-8") as fh:
        fh.write(
            json.dumps(
                {
                    "updatedAt": now,
                    "sources": snapshot["sources"],
                    "routes": compact_routes,
                    "plusCorridorCount": sum(
                        1 for i in snapshot.get("plusIncidents", []) if i.get("onCorridor")
                    ),
                    "rainAffectingCorridor": snapshot.get("weather", {}).get(
                        "rainAffectingCorridor", False
                    ),
                }
            )
            + "\n"
        )
    shutil.copyfile(CORRIDOR_PATH, WEB_DATA / "corridor.json")
    shutil.copyfile(ROOT / "calendar.json", WEB_DATA / "calendar.json")
    if snapshot.get("routes") and snapshot.get("sources", {}).get("tomtom", {}).get("ok"):
        update_profiles(snapshot)
    elif not PROFILES_PATH.exists():
        PROFILES_PATH.write_text(json.dumps({"segments": {}}, indent=2), encoding="utf-8")
    return snapshot


def load_dotenv() -> None:
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


if __name__ == "__main__":
    load_dotenv()
    result = collect_snapshot()
    print(json.dumps({"updatedAt": result["updatedAt"], "sources": result["sources"]}, indent=2))
