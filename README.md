# Storm Desk

A training exercise for emergency planners. You describe a disaster in one sentence. An AI duty officer opens an incident, gathers real evidence, writes a response plan with simulated crews, and shows it on a live dashboard. Then the situation gets worse, and you repair the plan together.

It is an MCP server ([FastMCP](https://gofastmcp.com)), a small agent (Gemini) and a page made with [Prefab](https://prefab.prefect.io). River levels, rain and earthquakes are real. Crews, shelters and the number of people to move are simulated. It is not an official warning, and not a judgement of the real response.

**[Watch the video](https://youtu.be/petI7vBV7f8)** (5 minutes): one prompt, the tool calls, the dashboard, an approval and a refused call, with Gemini live. Waiting times are cut, and the video says where.

**[Try the recorded demo](https://stormdesk.pravingadekar.com)** in your browser. It plays recorded runs made with Gemini, and nothing needs to be installed. The full app, with a live AI, runs on your own computer.

## Start it

You need [uv](https://docs.astral.sh/uv/) and a Gemini API key. Without a key you can [play a saved run](#play-a-saved-run).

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

## Play a saved run

The start page lists saved runs. **Play** shows one at the speed that Gemini had, **Play 6× faster** in a fraction of the time. No call to Gemini is made, so it costs nothing and needs no key.

- What the duty officer says and asks for comes from the log. The tools really run again, on the recorded copies of the evidence, and the dashboard is made from their results.
- You still press **Next day**, **Continue** and **Approve** yourself.
- The replay compares each tool result with the log. If one differs, for example because you gave a crew another place or because the live evidence of your own run differs from the recorded copy, it stops and says so.
- A replay has its own MCP server and a temporary folder. It never touches your incidents, and nothing of it is saved.

Two sessions come with Storm Desk, in [`replays/`](replays/): the whole flood, from the first request to the approval, and the earthquake. Your own newest runs (`logs/run_*`) are offered below them. A run fits only as long as the tools give the same results, and clicks between two requests, such as another place for a crew, are not in a log.

### A copy for the web

This is what runs at [stormdesk.pravingadekar.com](https://stormdesk.pravingadekar.com).

```
uv run python publish.py
```

This plays the saved runs once on the real MCP server, records every answer that the browser would get, and writes them into the folder `site/`: files only, without a server, a key or an AI. Any host for static files can serve it, if it also sends the headers in `site/_headers` and serves `app.html` at `/app`; Cloudflare does both.

- The page is the same Prefab page. The runs, the tool log, the details of the places, the previews of the repairs, **Next day** and both decisions work.
- What was not recorded, such as giving a crew another place, is refused with a sentence that says so. No answer is made up.
- A visitor shares nothing with other visitors, and nothing is saved.
- Prefab's own page can show a view from its address. In the copy its code runs only inside the page of Storm Desk, so nobody can make a link that shows something else under your domain.
- `publish.py` stops if it finds a path of this computer, an e-mail address or a Google key in the recording. Prefab's own page and the script in `static/` are not searched.

## How it works, on a page

**How it works** in the top bar opens a page that explains Storm Desk with one of the saved runs:

- the way from a request to a decision, in seven steps, with a picture that lights up what is at work,
- why MCP: the same four calls with MCP and with native tool calling alone, as a moving picture,
- why the AI does not get all tools at once: which tools are open at each moment of the flood, which ones the AI has received by then, and the tokens this saved,
- why Prefab: a few lines of Python beside the live part of the page that they make,
- what is real, what is simulated, and what only the coordinator can do,
- a refusal from a real run, and what the AI did next.

The calls, the groups of tools, the refusal and the token counts are read from the logs, not written by hand. The Python on the page is the source of the functions that draw the part beside it. A **Play** button goes through each picture once; nothing plays by itself.

## What one prompt does

| | Tools |
|---|---|
| Internet | `get_river_flow` and `rank_flood_places` ask Open-Meteo. For earthquakes, USGS. If a source fails, a recorded copy of the same day is used and the result says so. |
| Local file | `create_incident`, `read_incident`, `update_incident`, `delete_incident`: one JSON file for each incident in `data/incidents/` |
| Prefab | `open_dashboard`: the AI writes the headline and chooses the panels; the numbers in the panels come from the file. A broken plan and its repairs, a waiting approval and every gap are always shown. |

## What the page can do

- **See the plan on a map**: how many people each place has to move, who is left behind, and which boat takes whom to which shelter.
- **Try out a repair** before anything is saved: the map, the people left behind and the crews of each option change at once.
- **Give a crew another place** from a list. The plan is checked again, and conflicts appear under the headline.
- **Move the line** from which a river counts as High, as a preview in the small river charts and the table.
- **Open a place** to see its river, its rain and what the plan sends there. For a place that cannot be judged: what is known nearby, and a form for a report from the field.
- **Ask the duty officer** from a button. It knows which place you are looking at.
- **Approve, decline or delete** in a dialog that shows everything the decision is about.
- **Start with a card** for each scenario, or describe it in your own words.
- **Read the tool log**, by request. A click on a call opens its parameters and its result as tables, or as the raw JSON that the AI got. The steps of a replay open in the same way.
- **See the tools** that are open now, why the others are closed, and which ones the AI has found and used.

All of it is made with Prefab components. The only script of our own is the small host page (`host/`), because an MCP app needs a host that shows it.

## The AI starts with 3 of 28 tools

It sees `search_tools`, `call_tool` and `open_dashboard`. It has to find the other 25, and what it finds depends on the incident. In the main example:

| `search_tools("repair the plan", incident_id)` | |
|---|---|
| 14 August | Nothing is open. "Repair is closed: the chosen plan has no conflicts or shortfalls." |
| 15 August | `suggest_repairs`, `apply_repair` |

The server enforces this: a closed tool is refused also when it is called by name.

All tools of the server. **W** marks those that change the incident file:

| Group | Opens when | Tools |
|---|---|---|
| Always visible | always | `open_dashboard`: show the incident as a Prefab dashboard. `search_tools` and `call_tool`: find the other tools and call them. |
| Start | always | `list_incidents`: the saved incidents. `create_incident` (W): open an incident. `read_incident`: its state, plans and open groups. |
| Incident | an incident is open | `update_incident` (W): change the title or the goal. `get_detail`: the rows behind a figure. `read_playbook`: a short guide. `delete_incident` (W): ask for the deletion; the coordinator decides. |
| Flood evidence | the disaster is a flood | `get_river_flow`: river flow of each place, from Open-Meteo. `get_rainfall`: the rain there. `rank_flood_places` (W): judge the danger and save it. |
| Earthquake evidence | the disaster is an earthquake | `get_quake_facts`, `get_shaking_by_city`, `list_aftershocks`: from USGS. `rank_quake_areas` (W): where to look first. |
| Evidence gap | a place cannot be judged, or its population is unknown | `find_substitute_evidence`: what is known nearby. `record_field_report` (W): save a report from the field. |
| Planning | the flood places are ranked | `list_resources`: crews and shelters. `create_plan` (W): save a plan. `assign_crew` (W): change one crew. `check_plan`: conflicts and people left behind. |
| Repair | the chosen plan has a conflict or leaves people behind | `suggest_repairs`: up to three ways out. `apply_repair` (W): save one as a new plan. |
| Compare | there are two or more plans | `compare_plans`: side by side. `choose_plan` (W): the one that counts. |
| Release | the chosen plan has no conflict | `submit_plan` (W): ask for the approval. |

Five more belong to the page and are never offered to the AI: `desk_home`, `poll_desk`, `show_panel`, `advance_clock` and `decide`. The last two need the coordinator's token.

What does the search cost or save? The main request, once each way, with the same recorded data:

| | With search | All 26 definitions up front |
|---|---|---|
| Tokens read, first call | 1,138 | 4,091 |
| Tokens read, whole run | 35,924 | 60,608 |
| Model calls | 10 | 9 |
| Seconds | 48 | 49 |
| Result | plan for all 700 people saved, dashboard made | plan for all 700 people saved, dashboard made |

So search needed one more step and read 41% fewer tokens. This is one pair of runs, not a statistic. Repeat it with `uv run python scripts/compare.py --logs logs/mine`.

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

## Add a scenario

Storm Desk has two: the Kerala flood of August 2018 and the Nepal earthquake of April 2015. A request about any other place or date creates nothing, and the answer names the scenarios that exist. Another past flood or earthquake needs one file in `scenarios/` and no new code:

1. Copy `scenarios/kerala-2018.json` or `scenarios/nepal-2015.json` to a new name, such as `scenarios/kerala-2019.json`, and change it.
2. Run `uv run python scripts/record.py kerala-2019`. It asks the live sources once, and saves the answers in `recorded/` for work without the internet. For a flood it also calculates the high level of each river from the years in `history`, and writes them into your file.
3. Start Storm Desk again. The scenario has its own card on the start page. A picture is optional: `scenarios/kerala-2019.webp`.

In both kinds: `words` and `date` are how a request finds the scenario, `says` is its name in an answer, `request` is the text of its card ("place, date: what you want"), and `clock` is the moment up to which the evidence counts.

| | What the file needs |
|---|---|
| Earthquake | From its page at [earthquake.usgs.gov](https://earthquake.usgs.gov): the event number, and the address and version of the PAGER file `pager.xml`, with the month it is from. Then the area and the time in which other earthquakes are listed. |
| Flood | Places with their coordinates and the people to move, up to five crews, shelters and the rules for boats. These numbers are simulated. A shelter with the id of a place becomes unsafe when that place is Extreme. Then the map: its north-west corner, the coast as a few points from north to south, and the name of the sea. The first day of the evidence, and the next day for the button "Next day", or `null`. |

What to expect:

- The levels come from the data, not from the news. For a flood, look at the river flow first and choose a day on which it is high. On 8 August 2019, for example, the model shows five places of Kerala as normal, and the sixth, Alappuzha, cannot be judged.
- The map can only show a coast in the west, and an area of about 1.2 degrees from west to east and 1.7 degrees from north to south.
- The steps were tried with the Konkan flood of July 2021, with its own places, crews and shelters, and with the earthquake in Türkiye of February 2023.
- An earthquake has no crews and no plan. It ends with where to look first.
- Another kind of disaster, such as a cyclone, needs new sources, tools and a dashboard, so it needs code.

## Tests and logs

```bash
uv run pytest
```

The tests run without an LLM and without the internet, over real HTTP with real tokens. The output of all 307 tests at the time of the video is in [`logs/video/tests.txt`](logs/video/tests.txt).

Complete runs with Gemini, with every model call, tool call and answer. The first five are the runs in the [demo video](https://youtu.be/petI7vBV7f8), with live river data:

| What to see | Log |
|---|---|
| One prompt that uses the internet, the local file and the Prefab dashboard | [`logs/video/1-main-prompt.md`](logs/video/1-main-prompt.md) |
| After "Next day" the AI finds the repair tools that were closed before | [`logs/video/2-next-day.md`](logs/video/2-next-day.md) |
| The plan is submitted; the approval is left to the person | [`logs/video/3-submit-for-approval.md`](logs/video/3-submit-for-approval.md) |
| A refused call: an observer asks for a new title, and the error says what to do next | [`logs/video/4-observer-rename-refused.md`](logs/video/4-observer-rename-refused.md) |
| A deletion waits for the coordinator | [`logs/video/5-delete-waits-for-approval.md`](logs/video/5-delete-waits-for-approval.md) |
| The whole flood with the rules of today, in four requests: plan, repair, trade-off, submit | [`replays/`](replays/), from `run_20261227_162657_215372.md` on |
| Another disaster: other tools, another dashboard | [`logs/step-6/1-earthquake-prompt.md`](logs/step-6/1-earthquake-prompt.md) |
| The same prompt with and without the tool search | [`logs/step-7/`](logs/step-7/) |
| A refused call, and how the AI recovers (step 0, with an early server) | [`logs/step-0/4-refused-then-recovered.md`](logs/step-0/4-refused-then-recovered.md) |

The other folders are from earlier build steps.

## Files

| | |
|---|---|
| `desk_server.py` | The MCP server: all tools, and one guard in front of them |
| `stage.py` | Which tools are open, and why |
| `sources.py`, `evidence.py` | Asking and checking the sources; levels and gaps |
| `planning.py` | Capacity, checks, and the search for the best repairs |
| `store.py` | The incident files |
| `panels.py`, `maps.py`, `theme.py` | The dashboard; the map of a flood; colours and type |
| `how.py`, `why.py` | The page "How it works"; `why.py` has the three parts with a Play button |
| `calls.py` | The tool log and the window with the parameters and the result of a call |
| `agent.py`, `studio.py`, `live.py` | The agent; the web page; one request in the terminal |
| `replay.py`, `replays/` | Playing saved runs again; the runs that come with Storm Desk |
| `publish.py`, `host/src/recorded.js` | The copy of the saved runs for the web, and what answers its clicks in the browser |
| `scenarios/`, `recorded/`, `playbooks/` | The two exercises with their pictures, the recorded copies of the sources, and the rules the AI can read |
| `scripts/` | Recording the sources again; the token comparison |
| `host/`, `static/host.js` | The small page that hosts the Prefab app: its source, and the built file. Node is needed only to build it again. |
| `static/fonts/` | The typeface Barlow, under the SIL Open Font License (`LICENSE.txt` there). `npm run fonts` in `host/` copies it again. |
| `tests/` | All tests, and a scripted stand-in for Gemini (`tests/scripted.py`) to try the page without a key |
| `mockup.html` | The first sketch of the page; not used by the app |
| `SPEC.md` | The design, what was checked, and the known limits |

## Known limits

The coast on the map is a sketch, and a line there says who goes to which shelter, not which way. River flow comes from a model with cells of about 5 km, not from gauges, and "high" is our own definition.
