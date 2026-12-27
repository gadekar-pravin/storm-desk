# Storm Desk

A training exercise for emergency planners. You describe a disaster in one sentence. An AI duty officer opens an incident, gathers real evidence, writes a response plan with simulated crews, and shows it on a live dashboard. Then the situation gets worse, and you repair the plan together.

It is an MCP server ([FastMCP](https://gofastmcp.com)), a small agent (Gemini) and a page made with [Prefab](https://prefab.prefect.io). River levels, rain and earthquakes are real. Crews, shelters and the number of people to move are simulated. It is not an official warning, and not a judgement of the real response.

## Start it

You need [uv](https://docs.astral.sh/uv/) and a Gemini API key.

```bash
uv sync
```

```bash
GEMINI_API_KEY=... uv run python studio.py
```

Open the address it prints, and ask:

> Kerala, 14 August 2018: the rivers are rising after days of heavy rain. Open an incident, find out which places are in danger, save a response plan, and show me the dashboard.

Then press **Next day**. The plan breaks, and the page offers ways to repair it. Select one to see who would be left behind, ask the duty officer to explain the trade-off, use it, submit it, and approve it.

Your incidents are kept in `data/incidents/`; **All incidents** opens an earlier one. For a different disaster, with different tools and another dashboard, press **All incidents** and try the earthquake.

Without the page: `uv run python live.py "Kerala, 14 August 2018: ..."`. `GEMINI_MODEL` changes the model. `DESK_SOURCES=recorded` works without the internet, except for Gemini. The key is read from the environment and never saved.

## What one prompt does

| | Tools |
|---|---|
| Internet | `get_river_flow` and `rank_flood_places` ask Open-Meteo. For earthquakes, USGS. If a source fails, a recorded copy of the same day is used and the result says so. |
| Local file | `create_incident`, `read_incident`, `update_incident`, `delete_incident`: one JSON file for each incident in `data/incidents/` |
| Prefab | `open_dashboard`: the AI writes the headline and chooses the panels; the numbers in the panels come from the file |

## The AI starts with 3 of 28 tools

It sees `search_tools`, `call_tool` and `open_dashboard`. It has to find the other 25, and what it finds depends on the incident. In the main example:

| `search_tools("repair the plan")` | |
|---|---|
| 14 August | Nothing is open. "Repair is closed: the chosen plan has no conflict and no shortfall." |
| 15 August | `suggest_repairs`, `apply_repair` |

The server enforces this: a closed tool is refused also when it is called by name.

## Who may do what

| | Read | Change | Approve, delete, move the clock |
|---|---|---|---|
| Observer (`/observer`) | yes | no | no |
| Duty officer (the AI) | yes | yes | no |
| Coordinator (you) | yes | yes | yes |

The observer page follows what the coordinator opens. The role comes from an access token that is made at each start and never reaches the browser. An approval is valid only for the exact plan and evidence that you saw. If anything changes, it stops counting.

Every refusal by a tool says what happened, whether anything changed, and what to do next:

```
HAS_CONFLICTS: Plan 1 has 2 conflict(s): it uses evidence from 14 August, and the shelter in aluva is in an Extreme area. Nothing was submitted. Call suggest_repairs, then apply_repair.
```

## Tests and logs

```bash
uv run pytest
```

The tests run without an LLM and without the internet, over real HTTP with real tokens. The last output is in `logs/step-6/tests.txt`. The complete runs with Gemini are in `logs/step-3/`, `logs/step-4/` and `logs/step-6/`: every model call, tool call and answer.

## Files

| | |
|---|---|
| `desk_server.py` | The MCP server: all tools, and one guard in front of them |
| `stage.py` | Which tools are open, and why |
| `sources.py`, `evidence.py` | Asking and checking the sources; levels and gaps |
| `planning.py` | Capacity, checks, and the search for the best repairs |
| `store.py` | The incident files |
| `panels.py` | The dashboard |
| `agent.py`, `studio.py`, `live.py` | The agent; the web page; one request in the terminal |
| `SPEC.md` | The design, what was checked, and the known limits |

## Not done yet

The comparison of tokens with and without the tool search follows. River flow comes from a model with cells of about 5 km, not from gauges, and "high" is our own definition.
