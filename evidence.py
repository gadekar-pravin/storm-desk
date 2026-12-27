"""What the evidence means: levels, people to move, and gaps. Plain Python on the answers from sources.py."""

from __future__ import annotations

import json
import math
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import sources

NEEDED = {  # by every scenario, and by each kind
    "all": "hazard slug title says request words date clock next_clock",
    "flood": "first_day map history places rules crews shelters",
    "earthquake": "event impact_version impact_from from around impact_file",
}


def read(file: Path) -> dict:
    """One scenario. A new file that is not complete is refused at the start, and not in the middle of an incident."""
    s = json.loads(file.read_text(encoding="utf-8"))
    wanted = f"{NEEDED['all']} {NEEDED.get(s.get('hazard'), '')}".split()
    wrong = [f"{k} is missing" for k in wanted if k not in s]
    if s.get("hazard") not in ("flood", "earthquake"):
        wrong.append("hazard has to be flood or earthquake")
    if len(s.get("crews", [])) > 5:
        wrong.append("it has more than five crews")
    if wrong:
        raise SystemExit(f'scenarios/{file.name} cannot be used: {"; ".join(wrong)}. See "Add a scenario" in README.md.')
    return s


SCENARIOS = {p.stem: read(p) for p in sorted((sources.HERE / "scenarios").glob("*.json"))}
SMALLEST_RIVER = 10  # m³/s: with a lower high level, the model sees no real river there
WATCH = 0.9  # of the high level
KINDS = {"flood": ("flow", "rain"), "earthquake": ("quakes", "impact")}


def years(scenario_id: str) -> tuple[str, str]:
    """The first and the last year of the history that the high levels come from."""
    first, last = SCENARIOS[scenario_id]["history"]
    return first[:4], last[:4]


def gather(scenario_id: str, clock: str) -> dict:
    """All evidence for one moment, to be saved with the incident."""
    s = SCENARIOS[scenario_id]
    kinds = KINDS[s["hazard"]]
    with ThreadPoolExecutor(len(kinds)) as pool:
        parts = pool.map(lambda kind: sources.get(kind, scenario_id, s, clock), kinds)
        return {"clock": clock} | dict(zip(kinds, parts, strict=True))


def look(incident: dict, kind: str) -> dict:
    """One kind of evidence: as saved with the incident, or straight from the source while nothing is saved for this clock."""
    saved = incident["evidence"]
    if saved and saved["clock"] == incident["clock"]:
        return saved[kind]
    return sources.get(kind, incident["scenario"], SCENARIOS[incident["scenario"]], incident["clock"])


def told(seen: dict) -> dict:
    """Where the numbers come from. This goes with every number."""
    return {k: seen[k] for k in ("source", "unit", "data", "recorded_on", "warning") if k in seen}


def judged(place: dict) -> bool:
    return place["high"] >= SMALLEST_RIVER


def flood_places(scenario_id: str, seen: dict) -> tuple[list[dict], list[dict]]:
    """Levels from the model's own history, the highest percentage first; more people to move first where it is equal. A place without a real river in the model is a gap, whatever its number says."""
    places, gaps, clock = [], [], seen["clock"]
    for p in SCENARIOS[scenario_id]["places"]:
        if not judged(p):
            gaps.append({"place": p["id"], "why": "the river there is too small for the model"})
            continue
        flow = seen["flow"]["values"][p["id"]][clock]
        level = "extreme" if flow > p["record"] else "high" if flow >= p["high"] else "watch" if flow >= WATCH * p["high"] else "normal"
        places.append(
            {
                "id": p["id"],
                "level": level,
                "percent": round(100 * flow / p["high"]),
                "to_move": p["people"] * {"extreme": 2, "high": 1}.get(level, 0),
                "evidence": f"flow:{p['id']}:{clock}",
            }
        )
    return sorted(places, key=lambda p: (-p["percent"], -p["to_move"])), gaps


def quake_places(seen: dict) -> tuple[list[dict], list[dict]]:
    """The strongest shaking first; more people first where it is equal. A place without a figure is ranked by its shaking alone."""
    cities = seen["impact"]["cities"]
    places = [
        {
            "id": c["id"],
            "level": "severe" if c["shaking"] >= 7.5 else "very strong",
            "shaking": c["shaking"],
            "people": c["people"],
            "evidence": "cities",
        }
        for c in cities
    ]
    return places, [{"place": c["id"], "why": "USGS gives no population figure for this place"} for c in cities if c["people"] is None]


def km(a: dict, b: dict) -> float:
    p, q = math.radians(a["lat"]), math.radians(b["lat"])
    x = math.sin((q - p) / 2) ** 2 + math.cos(p) * math.cos(q) * math.sin(math.radians(b["lon"] - a["lon"]) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(x))


def substitutes(incident: dict, place: str) -> list[dict]:
    """What else is known near a gap. None of it closes the gap, and each entry says so."""
    if incident["hazard"] == "flood":
        all_places = SCENARIOS[incident["scenario"]]["places"]
        here = next(p for p in all_places if p["id"] == place)
        near = min((p for p in all_places if judged(p)), key=lambda p: km(here, p))
        rain = look(incident, "rain")
        ranked = next(p for p in incident["places"] if p["id"] == near["id"])
        return [
            told(rain)
            | {
                "what": f"rain in {place}",
                "values": rain["values"][place],
                "limit": "Rain alone does not show whether the water rises here.",
            },
            {
                "what": f"the nearest judged place, {near['id']}, {km(here, near):.0f} km away",
                "level": ranked["level"],
                "evidence": ranked["evidence"],
                "limit": "That is another place. Its level does not apply here.",
            },
        ]
    impact = look(incident, "impact")
    cities = impact["cities"]
    here = next(c for c in cities if c["id"] == place)
    near = min((c for c in cities if c["people"]), key=lambda c: km(here, c))
    return [
        told(impact)
        | {
            "what": f"the shaking in {place} itself",
            "shaking": here["shaking"],
            "evidence": "cities",
            "limit": "It says how strong the shaking was, not how many people live there.",
        },
        told(impact)
        | {
            "what": f"the nearest place with a figure, {near['id']}, {km(here, near):.0f} km away",
            "shaking": near["shaking"],
            "people": near["people"],
            "limit": "That is another place. Do not use its figure here.",
        },
    ]
