"""Ask the live sources once, and keep the answers: the high levels in scenarios/, and the recorded copies in recorded/.

Run it:  uv run python scripts/record.py                 for all scenarios
         uv run python scripts/record.py kerala-2018     for one of them, such as a new one
It needs the internet. The app and the tests do not run it.
"""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import httpx2

import sources
from evidence import KINDS, SCENARIOS


def high_levels(s: dict) -> None:
    """High: exceeded on only 1% of the days of the history. Record: the highest of all those days."""
    url, params = sources.ask_flow(s, s["history"][1])
    answer = httpx2.get(url, params=params | {"start_date": s["history"][0]}, timeout=90).raise_for_status().json()
    for place, got in zip(s["places"], answer, strict=True):
        if not sources.same_place(got, place):
            raise SystemExit(f"The answer for {place['id']} is about another place. Nothing was written.")
        flows = sorted(sources.series(got, "river_discharge", "m³/s", sources.days(*s["history"])))
        place["high"], place["record"] = flows[int(0.99 * len(flows))], flows[-1]
        print(f"{place['id']:12} {len(flows)} days  high {place['high']}  record {place['record']}")


files = {}  # written together at the end, so that levels and copies always belong together
asked = sys.argv[1:] or list(SCENARIOS)
if unknown := set(asked) - set(SCENARIOS):
    raise SystemExit(f"There is no {', '.join(sorted(unknown))} in scenarios/. Nothing was written. Available: {', '.join(SCENARIOS)}.")
try:
    for scenario_id, s in ((x, SCENARIOS[x]) for x in asked):
        if s["hazard"] == "flood":
            high_levels(s)
            files[sources.HERE / "scenarios" / f"{scenario_id}.json"] = json.dumps(s, indent=2, ensure_ascii=False)
        last = s["next_clock"] or s["clock"]
        for kind in KINDS[s["hazard"]]:
            _, ask, read, _ = sources.KINDS[kind]
            url, params = ask(s, last)
            body = sources.fetch(url, params)
            read(body, s, last)  # stops here if it cannot be used
            copy = {
                "url": str(httpx2.URL(url, params=params) if params else url),
                "recorded_on": f"{datetime.now(UTC):%Y-%m-%d}",
                "body": body,
            }
            files[sources.copy_of(scenario_id, kind)] = json.dumps(copy, indent=1, ensure_ascii=False)
            print(f"{scenario_id} {kind}: {len(body)} characters")
except httpx2.HTTPError as e:
    wait = " It allows only a few long questions a minute, so wait a minute and try again." if "429" in str(e) else ""
    raise SystemExit(f"A source did not answer: {str(e).splitlines()[0] or type(e).__name__}. Nothing was written.{wait}") from None
for path, text in files.items():
    path.write_text(text + "\n", encoding="utf-8")
