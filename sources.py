"""The outside sources: Open-Meteo for rivers and rain, USGS for earthquakes. No key is needed.

Every answer is checked before it is used, and cut at the incident's clock. If a source fails, the recorded copy in recorded/ goes
through the same check. If that fails too, the caller gets an error and never an invented value.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import xml.etree.ElementTree as ET
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx2
from fastmcp.exceptions import ToolError

HERE = Path(__file__).parent
SECONDS = 10
MAX_BYTES = 2_000_000
STRONG = 6.5  # "very strong" shaking and more; weaker places are not listed


class Unusable(ValueError):
    """The answer is not what we asked for."""


# ---------- what is asked ----------
def per_place(s: dict, clock: str, **more) -> dict:
    where = {"latitude": ",".join(str(p["lat"]) for p in s["places"]), "longitude": ",".join(str(p["lon"]) for p in s["places"])}
    return where | {"start_date": s["first_day"], "end_date": clock} | more


def ask_flow(s: dict, clock: str) -> tuple[str, dict]:
    return "https://flood-api.open-meteo.com/v1/flood", per_place(s, clock, daily="river_discharge")


def ask_rain(s: dict, clock: str) -> tuple[str, dict]:
    return "https://archive-api.open-meteo.com/v1/archive", per_place(s, clock, daily="precipitation_sum", timezone="GMT")


def ask_quakes(s: dict, clock: str) -> tuple[str, dict]:
    when = {"starttime": s["from"].rstrip("Z"), "endtime": clock.rstrip("Z"), "orderby": "time-asc", "format": "geojson"}
    return "https://earthquake.usgs.gov/fdsnws/event/1/query", s["around"] | when


def ask_impact(s: dict, clock: str) -> tuple[str, dict]:
    return s["impact_file"], {}


# ---------- how an answer is read ----------
def number(value, least: float = 0, most: float = 1e9) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not least <= value <= most:  # also refuses NaN
        raise Unusable(f"{value!r} is not a number we can use")
    return float(value)


def words(value, most: int = 60) -> str:
    """Text from outside: one short line."""
    return " ".join(str(value).split())[:most]


def days(first: str, last: str) -> list[str]:
    a, b = date.fromisoformat(first), date.fromisoformat(last)
    return [(a + timedelta(n)).isoformat() for n in range((b - a).days + 1)]


def series(got: dict, field: str, unit: str, wanted: list[str]) -> list[float]:
    """The values for exactly these days. Later days may follow; they are left out."""
    if got["utc_offset_seconds"] != 0 or got["daily_units"][field] != unit:
        raise Unusable("other units or another time zone")
    times, values = got["daily"]["time"], got["daily"][field]
    if times[: len(wanted)] != wanted or len(times) != len(values):
        raise Unusable("the days are not the ones we asked for")
    return [number(v) for v in values[: len(wanted)]]


def same_place(got: dict, place: dict) -> bool:
    return abs(got["latitude"] - place["lat"]) <= 0.1 and abs(got["longitude"] - place["lon"]) <= 0.1


def read_daily(field: str, unit: str):
    def read(body: str, s: dict, clock: str) -> dict:
        wanted, values = days(s["first_day"], clock), {}
        for place, got in zip(s["places"], json.loads(body), strict=True):
            if not same_place(got, place):
                raise Unusable("the answer is about another place")
            values[place["id"]] = dict(zip(wanted, series(got, field, unit, wanted), strict=True))
        return {"values": values}

    return read


def read_quakes(body: str, s: dict, clock: str) -> dict:
    answer, out = json.loads(body), []
    start, end, least = datetime.fromisoformat(s["from"]), datetime.fromisoformat(clock), s["around"]["minmagnitude"]
    if answer["metadata"]["count"] != len(answer["features"]) or len({f["id"] for f in answer["features"]}) != len(answer["features"]):
        raise Unusable("the list is not complete")
    for f in answer["features"]:
        p, at = f["properties"], datetime.fromtimestamp(number(f["properties"]["time"], most=1e13) / 1000, UTC)
        if start <= at <= end:
            out.append(
                {
                    "id": words(f["id"], 20),
                    "time": at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "magnitude": number(p["mag"], least, 10),
                    "depth_km": round(number(f["geometry"]["coordinates"][2], -10, 1000), 1),
                    "where": words(p["place"]),
                }
            )
    out.sort(key=lambda q: q["time"])
    main = next((q for q in out if q["id"] == s["event"]), None)
    if main is None:
        raise Unusable("the main earthquake is missing")
    return {"main": main, "others": [q for q in out if q["time"] > main["time"]]}


def read_impact(body: str, s: dict, clock: str) -> dict:
    if "<!DOCTYPE" in body or "<!ENTITY" in body:
        raise Unusable("this XML defines its own entities")
    root, cities = ET.fromstring(body), {}  # noqa: S314 - no entities, and the size is limited
    event = root.find("event")
    if (event.get("eventcode"), event.get("number")) != (s["event"], s["impact_version"]):
        raise Unusable("the file is about another earthquake, or another version")
    for c in root.iter("city"):
        shaking = number(float(c.get("mmi")), 0, 12)
        name = words(c.get("name"), 40)
        if shaking >= STRONG and (key := re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")):
            people = int(number(float(c.get("population"))))
            where = {"lat": number(float(c.get("lat")), -90, 90), "lon": number(float(c.get("lon")), -180, 180)}
            # In this file, 0 people means "no figure". It never means that nobody lives there.
            cities.setdefault(key, {"id": key, "name": name, "shaking": round(shaking, 1), "people": people or None} | where)
    if not any(c["people"] for c in cities.values()):
        raise Unusable("no city with a figure is listed")
    exposed = [
        {"shaking": round((float(e.get("dmin")) + float(e.get("dmax"))) / 2), "people": int(number(float(e.get("exposure"))))}
        for e in root.iter("exposure")
        if e.get("rangeInsideMap") == "1"  # weaker shaking reaches beyond the edge of the map, so its count is not complete
    ]
    return {
        "strongest_shaking": number(float(event.get("maxmmi")), 0, 12),
        "cities": sorted(cities.values(), key=lambda c: (-c["shaking"], -(c["people"] or 0))),
        "people_by_shaking": exposed,
    }


KINDS = {
    "flow": (
        "Open-Meteo",
        ask_flow,
        read_daily("river_discharge", "m³/s"),
        {"source": "Open-Meteo river model, not a gauge", "unit": "m³/s, mean of the UTC day"},
    ),
    "rain": (
        "Open-Meteo",
        ask_rain,
        read_daily("precipitation_sum", "mm"),
        {"source": "Open-Meteo weather archive, not a gauge", "unit": "mm per UTC day"},
    ),
    "quakes": (
        "USGS",
        ask_quakes,
        read_quakes,
        {"source": "USGS earthquake catalogue, revised later", "unit": "magnitude; depth in km; time in UTC"},
    ),
    "impact": (
        "USGS",
        ask_impact,
        read_impact,
        {
            "source": "USGS impact file, version {impact_version} from {impact_from}, so it was calculated after the incident's clock",
            "unit": "shaking as intensity from 1 to 10",
        },
    ),
}


# ---------- live, or the recorded copy ----------
async def download(url: str, params: dict) -> bytes:
    body = b""
    async with (
        asyncio.timeout(SECONDS),  # for everything together; the timeouts of the library are per step
        httpx2.AsyncClient(timeout=SECONDS, headers={"User-Agent": "storm-desk-exercise"}) as client,
        client.stream("GET", url, params=params) as r,
    ):
        r.raise_for_status()
        async for chunk in r.aiter_bytes():
            body += chunk
            if len(body) > MAX_BYTES:
                raise Unusable("the answer is too large")
    return body


def fetch(url: str, params: dict) -> str:
    """The tools run in worker threads, so each question can have its own small event loop."""
    return asyncio.run(download(url, params)).decode("utf-8")


def copy_of(scenario_id: str, kind: str) -> Path:
    return HERE / "recorded" / f"{scenario_id}-{kind}.json"


BROKEN = (ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError, OverflowError, ET.ParseError)


def get(kind: str, scenario_id: str, s: dict, clock: str) -> dict:
    """One kind of evidence up to the clock, with its source, its unit, and whether it is live."""
    name, ask, read, about = KINDS[kind]
    about = about | {"source": about["source"].format(**s)}
    why = "was not contacted because this start uses recorded copies"
    if os.environ.get("DESK_SOURCES") != "recorded":
        try:
            return about | {"data": "live"} | read(fetch(*ask(s, clock)), s, clock)
        except (TimeoutError, httpx2.TimeoutException):
            why = f"did not respond within {SECONDS} seconds"
        except httpx2.HTTPStatusError as e:
            why = f"responded with error {e.response.status_code}"
        except httpx2.HTTPError:
            why = "could not be reached"
        except BROKEN:
            why = "sent a response that cannot be used"
    try:
        copy = json.loads(copy_of(scenario_id, kind).read_text(encoding="utf-8"))
        return (
            about
            | {"data": "recorded copy", "recorded_on": copy["recorded_on"], "warning": f"{name} {why}."}
            | read(copy["body"], s, clock)
        )
    except (OSError, *BROKEN) as e:
        raise ToolError(
            f"SOURCE_FAILED: {name} {why}, and there is no recorded copy. No value was made up, and nothing was changed. Try once more, then tell the user what is missing."
        ) from e
