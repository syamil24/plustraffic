"""Build a synthetic live snapshot for ETA tests."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
corridor = json.loads((ROOT / "corridor.json").read_text(encoding="utf-8"))
nodes = {n["id"]: n for n in corridor["nodes"]}


def route_ids(route_id: str) -> list[str]:
    highway = list(corridor["highwaySouthbound"])
    if route_id == "south_seremban_city":
        return ["panchor"] + highway + ["jb_city"]
    if route_id == "south_senawang_ciq":
        return ["panchor"] + highway[highway.index("senawang") :] + ["ciq"]
    if route_id == "north_city":
        return ["jb_city", "pandan"] + list(reversed(highway[:-1])) + ["panchor"]
    if route_id == "north_ciq":
        return ["ciq", "pandan"] + list(reversed(highway[:-1])) + ["panchor"]
    raise ValueError(route_id)


def legs_for(ids: list[str], jam_pairs: set[tuple[str, str]] | None = None, slow_factor: float = 1.0):
    jam_pairs = jam_pairs or set()
    legs = []
    for i in range(len(ids) - 1):
        a, b = ids[i], ids[i + 1]
        na, nb = nodes[a], nodes[b]
        if na.get("km") is not None and nb.get("km") is not None:
            km = abs(na["km"] - nb["km"])
            speed = 100
        else:
            km = 12
            speed = 55
        free = max(60, km / speed * 3600)
        live = free * slow_factor
        delay = max(0, live - free)
        if (a, b) in jam_pairs or (b, a) in jam_pairs:
            live = free * 2.4
            delay = live - free
        legs.append(
            {
                "index": i,
                "fromId": a,
                "toId": b,
                "lengthMeters": km * 1000,
                "liveSeconds": live,
                "delaySeconds": delay,
                "historicSeconds": free * 1.08,
                "freeFlowSeconds": free,
            }
        )
    return {
        "legs": legs,
        "liveSeconds": sum(l["liveSeconds"] for l in legs),
        "historicSeconds": sum(l["historicSeconds"] for l in legs),
        "freeFlowSeconds": sum(l["freeFlowSeconds"] for l in legs),
        "delaySeconds": sum(l["delaySeconds"] for l in legs),
    }


def snapshot(kind: str) -> dict:
    jam = set()
    slow = 1.05
    incidents = []
    rain = False
    if kind == "jam_ahead":
        jam = {("skudai", "kempas"), ("kempas", "pandan")}
    if kind == "plus_before_tomtom":
        incidents = [
            {
                "text": "Awas! Kemalangan Km 193.2 Arah Selatan dari Ayer Keroh ke Jasin. Trafik sesak.",
                "kmFrom": 193.2,
                "kmTo": 193.2,
                "direction": "southbound",
                "flow": "heavy",
                "type": "accident",
                "cleared": False,
                "onCorridor": True,
                "segmentIds": ["ayer_keroh->jasin", "jasin->ayer_keroh"],
            }
        ]
    if kind == "both_agree":
        jam = {("ayer_keroh", "jasin")}
        incidents = [
            {
                "text": "Awas! Kemalangan Km 193.2 Arah Selatan. Trafik sesak.",
                "kmFrom": 193.2,
                "kmTo": 193.2,
                "direction": "southbound",
                "flow": "heavy",
                "type": "accident",
                "cleared": False,
                "onCorridor": True,
                "segmentIds": ["ayer_keroh->jasin", "jasin->ayer_keroh"],
            }
        ]
    if kind == "selesai":
        incidents = [
            {
                "text": "Insiden selesai. Trafik lancar di Km 193.2 Arah Selatan.",
                "kmFrom": 193.2,
                "kmTo": 193.2,
                "direction": "southbound",
                "flow": "clear",
                "type": "accident",
                "cleared": True,
                "onCorridor": True,
                "segmentIds": ["ayer_keroh->jasin", "jasin->ayer_keroh"],
            }
        ]
    if kind == "festive":
        slow = 1.05
        rain = False
    routes = {}
    if kind != "missing":
        for rid in (
            "south_seremban_city",
            "south_senawang_ciq",
            "north_city",
            "north_ciq",
        ):
            routes[rid] = legs_for(route_ids(rid), jam, slow)
    return {
        "updatedAt": "2026-12-25T00:00:00+00:00",
        "sources": {
            "tomtom": {"ok": kind != "missing", "error": None if kind != "missing" else "missing"},
            "plus": {"ok": True, "error": None, "corridorCount": len(incidents)},
            "weather": {"ok": True, "error": None},
        },
        "routes": routes,
        "plusIncidents": incidents,
        "weather": {"warnings": [], "rainAffectingCorridor": rain},
    }


if __name__ == "__main__":
    out = ROOT / "tests" / "fixtures"
    for kind in ("free", "jam_ahead", "plus_before_tomtom", "both_agree", "selesai", "festive", "missing"):
        (out / f"live_{kind}.json").write_text(json.dumps(snapshot(kind), indent=2), encoding="utf-8")
