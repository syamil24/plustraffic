"""Parse public PLUS incident text and map it onto the Seremban-JB corridor."""

from __future__ import annotations

import html
import re
from typing import Any

INCIDENT_RE = re.compile(
    r"(?P<body>(?:\d{1,2}[:.]\d{2}\s*hrs?.{0,40})?(?:Awas!?\s*)?.{0,40}"
    r"(?:Kemalangan|kemalangan|Kerja penyelenggaraan|Trafik|trafik|Insiden|insiden|"
    r"Treler|Lori|Kenderaan|Kereta|Bas|Penutupan|Hujan|Smartlane|sesak|perlahan)"
    r".{10,400})",
    re.I | re.S,
)
CARD_RE = re.compile(
    r'class="font-normal-18">(?P<body>.*?)</p>',
    re.I | re.S,
)
KM_RE = re.compile(r"Km\s*(\d+(?:\.\d+)?)", re.I)
KM_RANGE_RE = re.compile(
    r"Km\s*(\d+(?:\.\d+)?)\s*[-–]\s*Km\s*(\d+(?:\.\d+)?)",
    re.I,
)
DIR_RE = re.compile(r"arah\s+(Selatan|Utara)", re.I)
FROM_TO_RE = re.compile(
    r"dari\s+(.+?)\s+ke\s+(.+?)(?:\.| Trafik| Lorong| Pandu| Harap|$)",
    re.I,
)

FLOW_PATTERNS = [
    ("clear", re.compile(r"insiden selesai|trafik lancar|kembali lancar", re.I)),
    ("stopped", re.compile(r"tidak bergerak", re.I)),
    ("heavy", re.compile(r"trafik sesak", re.I)),
    ("slow", re.compile(r"trafik perlahan", re.I)),
    ("controlled", re.compile(r"trafik terkawal", re.I)),
]

TYPE_PATTERNS = [
    ("accident", re.compile(r"kemalangan", re.I)),
    ("breakdown", re.compile(r"rosak", re.I)),
    ("roadwork", re.compile(r"penyelenggaraan|kerja", re.I)),
    ("closure", re.compile(r"ditutup|penutupan", re.I)),
    ("weather", re.compile(r"hujan|banjir", re.I)),
    ("congestion", re.compile(r"trafik (sesak|perlahan|tidak bergerak)", re.I)),
]


def _clean(text: str) -> str:
    text = html.unescape(text)
    text = re.sub(r"<br\s*/?>", " ", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def extract_incident_texts(page_html: str) -> list[str]:
    cards = [_clean(m.group("body")) for m in CARD_RE.finditer(page_html)]
    cards = [c for c in cards if len(c) > 20]
    if cards:
        return cards
    found = []
    for match in INCIDENT_RE.finditer(_clean(page_html)):
        body = match.group("body").strip()
        if body and body not in found:
            found.append(body)
    return found


def _flow_status(text: str) -> str:
    for name, pattern in FLOW_PATTERNS:
        if pattern.search(text):
            return name
    return "unknown"


def _incident_type(text: str) -> str:
    for name, pattern in TYPE_PATTERNS:
        if pattern.search(text):
            return name
    return "other"


def parse_incident(text: str) -> dict[str, Any]:
    km_range = KM_RANGE_RE.search(text)
    km_match = KM_RE.search(text)
    direction_match = DIR_RE.search(text)
    from_to = FROM_TO_RE.search(text)
    km_from = km_to = None
    if km_range:
        a = float(km_range.group(1))
        b = float(km_range.group(2))
        km_from, km_to = max(a, b), min(a, b)
    elif km_match:
        km_from = km_to = float(km_match.group(1))
    direction = None
    if direction_match:
        direction = "southbound" if direction_match.group(1).lower() == "selatan" else "northbound"
    return {
        "text": text,
        "kmFrom": km_from,
        "kmTo": km_to,
        "direction": direction,
        "fromToll": from_to.group(1).strip() if from_to else None,
        "toToll": from_to.group(2).strip() if from_to else None,
        "flow": _flow_status(text),
        "type": _incident_type(text),
        "cleared": _flow_status(text) == "clear",
    }


def _node_by_alias(corridor: dict[str, Any], label: str | None) -> dict[str, Any] | None:
    if not label:
        return None
    needle = re.sub(r"[^a-z0-9]+", " ", label.lower()).strip()
    best = None
    best_len = 0
    for node in corridor["nodes"]:
        names = [node["name"], node["id"].replace("_", " ")] + node.get("aliases", [])
        for alias in names:
            alias_n = re.sub(r"[^a-z0-9]+", " ", alias.lower()).strip()
            if alias_n and alias_n in needle and len(alias_n) > best_len:
                best = node
                best_len = len(alias_n)
    return best


def corridor_km_bounds(corridor: dict[str, Any]) -> tuple[float, float]:
    kms = [n["km"] for n in corridor["nodes"] if n.get("km") is not None]
    return min(kms), max(kms)


def map_incident_to_segments(
    incident: dict[str, Any],
    corridor: dict[str, Any],
) -> dict[str, Any]:
    lo, hi = corridor_km_bounds(corridor)
    mapped = dict(incident)
    mapped["onCorridor"] = False
    mapped["segmentIds"] = []

    km_from = incident.get("kmFrom")
    km_to = incident.get("kmTo")
    from_node = _node_by_alias(corridor, incident.get("fromToll"))
    to_node = _node_by_alias(corridor, incident.get("toToll"))

    if km_from is None and from_node and from_node.get("km") is not None:
        km_from = from_node["km"]
    if km_to is None and to_node and to_node.get("km") is not None:
        km_to = to_node["km"]
    if km_from is not None and km_to is None:
        km_to = km_from
    if km_to is not None and km_from is None:
        km_from = km_to

    named_tolls = bool(incident.get("fromToll") or incident.get("toToll"))
    if named_tolls and from_node is None and to_node is None:
        mapped["kmFrom"] = km_from
        mapped["kmTo"] = km_to if km_to is not None else km_from
        return mapped

    if km_from is None:
        mapped["kmFrom"] = None
        mapped["kmTo"] = None
        return mapped

    high = max(km_from, km_to)
    low = min(km_from, km_to)
    mapped["kmFrom"] = high
    mapped["kmTo"] = low

    tolls_on_corridor = bool(
        from_node
        and to_node
        and from_node.get("km") is not None
        and to_node.get("km") is not None
    )
    if (high < lo - 8 or low > hi + 8) and not tolls_on_corridor:
        return mapped

    highway = corridor["highwaySouthbound"]
    nodes = {n["id"]: n for n in corridor["nodes"]}
    segment_ids = []
    pad = 2.0
    for i in range(len(highway) - 1):
        a = nodes[highway[i]]
        b = nodes[highway[i + 1]]
        seg_high = max(a["km"], b["km"])
        seg_low = min(a["km"], b["km"])
        if low - pad <= seg_high and high + pad >= seg_low:
            segment_ids.append(f"{a['id']}->{b['id']}")
            segment_ids.append(f"{b['id']}->{a['id']}")

    if tolls_on_corridor:
        start = highway.index(from_node["id"]) if from_node["id"] in highway else None
        end = highway.index(to_node["id"]) if to_node["id"] in highway else None
        if start is not None and end is not None:
            lo_i, hi_i = min(start, end), max(start, end)
            for i in range(lo_i, hi_i):
                a = highway[i]
                b = highway[i + 1]
                for sid in (f"{a}->{b}", f"{b}->{a}"):
                    if sid not in segment_ids:
                        segment_ids.append(sid)

    mapped["onCorridor"] = bool(segment_ids)
    mapped["segmentIds"] = segment_ids
    return mapped


def parse_plus_page(page_html: str, corridor: dict[str, Any]) -> list[dict[str, Any]]:
    incidents = []
    for text in extract_incident_texts(page_html):
        parsed = parse_incident(text)
        mapped = map_incident_to_segments(parsed, corridor)
        incidents.append(mapped)
    return incidents
