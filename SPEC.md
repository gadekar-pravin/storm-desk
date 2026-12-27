# Storm Desk: specification

**Status:** approved on 27 December 2026. All steps are built, except for the video, and their gates hold (section 12).

Facts marked *checked* were tested on 27 December 2026 against the live data sources, or with `prefab-ui` 0.22.0 and `fastmcp` 4.2.11. Section 14 lists what is not proven.

## 1. The idea

Storm Desk is a training exercise for emergency planners. You describe a disaster in one sentence. An AI duty officer opens an incident, gathers real evidence, writes a response plan with simulated crews, and puts it on a live dashboard. Then the situation gets worse, and you repair the plan together.

**Main prompt (flood):**

> "Kerala, 14 August 2018: the rivers are rising after days of heavy rain. Open an incident, find out which places are in danger, save a response plan, and show me the dashboard."

**Contrast prompt (earthquake):**

> "Kathmandu, 25 April 2015: a strong earthquake struck a few hours ago. Open an incident and show me where to look first."

Three things should stay with the viewer:

1. **The evidence decides the tools.** The AI starts with 3 of 28 tools. A flood opens flood tools. A broken plan opens repair tools.
2. **The hard choice happens in Prefab.** You try out a repair, see at once who would be left behind, ask the AI about it, and approve it, all on one screen.
3. **You decide.** The AI can propose a plan. It has no way to approve one.

### How it answers the feedback

| Feedback | Answer |
|---|---|
| "Not making full use of Prefab" | The main area of the screen is what the MCP tool returned, and it differs by hazard and by stage. Its controls call MCP tools, preview consequences and talk to the AI (section 7). |
| "Not making full use of progressive tool disclosure" | The same question to `search_tools` gives different tools before and after the evidence changes. The server enforces this, and the AI uses the newly opened tools on screen (section 5). |

### How it meets the assignment

| Requirement | Where it is met |
|---|---|
| Internet tool | `get_river_flow`, `get_rainfall`, `get_quake_facts` and others call public APIs. No key is needed (*checked*). |
| CRUD on a local file | One JSON file per incident: `create_incident`, `read_incident`, `update_incident`, `delete_incident` |
| Prefab UI | `open_dashboard` |
| One prompt that uses all three | The main prompt. The run log shows all three kinds. |
| Permission | Observers are refused every change. Only a person can approve a plan or a deletion (section 8). |
| Helpful errors | Every error says what to do next (section 9). |
| Contract tests | Run without an LLM or the internet (section 11) |

### What is real and what is simulated

The page always shows which is which, with a badge.

| Real | Simulated |
|---|---|
| River flow and rainfall for Kerala (Open-Meteo) | Crews, shelters and their capacity |
| Earthquakes, shaking and exposed population for Nepal (USGS) | Number of people to move, travel speed, crew speed |

Many people died in both disasters. The tone is sober: no scores, no sound effects, no "you win". The page says: "Training exercise. Not an official warning, and not a judgement of the real response."

### Not in this version

Live disasters, messages to anyone, road closures, routing, and an interactive map. Prefab has no map component, and a custom one would steal the show again.

## 2. The two scenarios

### Kerala 2018, in depth

Five places are judged by river flow. The levels come from the same model's own history, so no outside threshold is needed.

- **High level** of a place: the flow that was exceeded on only 1% of the days from 1998 to 2017.
- **Extreme:** above every single day from 1998 to 2017.
- **Watch:** at least 90% of the high level.
- **Order:** the highest percentage of the high level first. Where it is equal, the place with more people to move.

Daily flow in m³/s (*checked*):

| Place | High level | Highest day 1998–2017 | 13 Aug | 14 Aug | 15 Aug |
|---|---:|---:|---:|---:|---:|
| Aluva | 768 | 1,249 | 436 | 816 High | 1,655 Extreme |
| Chalakudy | 280 | 461 | 168 | 298 High | 595 Extreme |
| Chengannur | 302 | 552 | 127 | 285 Watch | 550 High |
| Idukki | 155 | 236 | 77 | 151 Watch | 267 Extreme |
| Kottayam | 32 | 79 | 15 | 21 | 46 High |

The two history columns are stored in `scenarios/kerala-2018.json`. `scripts/record.py` calculated them, and also saved the recorded copies. They are not fetched again on every run.

**The gap is real too.** Alappuzha is a sixth place on the list, on low ground beside the backwaters. The model sees almost no river there: its high level is under 6 m³/s. So the model cannot tell us whether the town will flood. The rule: below a high level of 10 m³/s, the tool reports "cannot be judged from this source", not "safe".

### The planning exercise

Rules, all simulated and shown on the page:

- Each day is a separate 12-hour exercise. Crews and shelters start fresh.
- One crew serves one place and one shelter for the whole day. Several crews may serve the same place.
- A crew moves 50 people per hour, after its preparation and its drive there (30 km/h over 1.4 times the straight distance). The trip to the shelter is ignored. Only whole people count.
- A place needs people moved when it is High, and twice as many when it is Extreme.
- A shelter in an Extreme place is unsafe.
- A place is "left out" when nobody is moved from it. Every place also shows how many of its people are moved, so that a small number cannot hide.

| | Values |
|---|---|
| Crews | Two in Kochi, one in Thrissur, one in Kollam, and a reserve in Kozhikode that is ready after 4 hours |
| People at High | Aluva 400, Chalakudy 300, Chengannur 300, Kottayam 150, Idukki 120 |
| Shelters | Aluva 500, Kochi 700, Thrissur 600, Kottayam 500 |

**14 August is easy.** 700 people in two places. Of 243 ways to assign the crews, 115 do everything (*checked*).

**15 August is hard.** 2,090 people in five places, and 1,800 safe shelter places. None of the 7,776 ways does everything (*checked*). Each good option leaves someone behind:

| Option | People moved | Who is left behind |
|---|---:|---|
| A. Move the most people | 1,686 | Aluva gets 546 of 800, and nobody is moved from Kottayam (150 people) |
| B. Leave no place out | 1,352 | Aluva gets 546 of 800, and Chalakudy gets 116 of 600 |
| C. Finish as many places as possible | 1,290 | Four places are finished, but nobody is moved from Aluva (800 people) |

(The absolute maximum is 1,700, but it leaves two places out for only 14 more people. Option A gives up at most 1% of the maximum to leave fewer places out. Of equally good plans, the one that sends the fewest crews of the chosen plan to another place is offered. Two options with the same plan are shown as one.)

There is no right answer. Python finds the options, the AI explains them, and you choose.

### Nepal 2015, as contrast

The clock stands at 25 April 2015, 12:11 UTC, six hours after the magnitude 7.8 earthquake.

- USGS lists 36 earthquakes of magnitude 4.5 or more within 300 km in those six hours: the main one and 35 others (*checked*).
- The USGS impact file lists cities with shaking and population: Kathmandu 7.9, Patan 7.7, Kirtipur 7.7, Bhaktapur 7.5 (*checked*).
- **Ranking:** the 14 places with a shaking of 6.5 or more, strongest first. Where it is equal, more people come first.
- **The gap:** for Bhaktapur, Lamjung, Khudi and Zham, that file gives a population of 0. That means "no figure", not "nobody lives there". Such a place is ranked by its shaking alone and marked.

This scenario stops after "where to look first". It has no crews, no plan and no second day. Its job is to show different tools and a different dashboard.

### Two rules about time

- **No tool returns a value from after the incident's clock**: not in a summary, a detail or a chart. The flood clock stands at the end of its UTC day.
- **Hindsight is labelled.** The river data is a model, not a gauge. USGS revised its files later; the impact file is version 9, from July 2015. The page says this beside the numbers.

All daily values use UTC days, for rain and for rivers, so that they match.

## 3. How it fits together

```
Browser
  host page (our own small JavaScript, no visible design)
    └─ iframe: one Prefab app, opened once and never reloaded
          top bar │ Slot "main" │ Slot "detail" │ side panel
          │  CallTool, SendMessage, UpdateContext
          ▼
studio.py   web server; runs the agent; owns the conversation, tool log and token counts
  ├─ coordinator connection  (read, write, approve)  ← clicks on the normal page
  ├─ agent connection        (read, write)           ← the AI
  └─ observer connection     (read)                  ← clicks and AI on the observer page
          ▼
desk_server.py   MCP server over local HTTP; owns incidents, evidence, plans and panels
  ├─ sources.py      Open-Meteo and USGS: asks, checks every answer, falls back to recorded/
  ├─ evidence.py     levels, people to move, gaps and substitutes
  ├─ stage.py        which tool packs are open, and why
  ├─ planning.py     capacity, checks and options (plain Python, no AI)
  ├─ store.py        incident files
  └─ panels.py       Prefab panels (with maps.py and theme.py)
```

**Who owns what.** The MCP server knows incidents. `studio.py` knows the conversation, the log and the tokens. The page gets both through one poll, which `studio.py` answers by adding its own state to the server's answer.

**One app, three slots.**

1. `desk_home` returns the frame once, when the page opens.
2. `open_dashboard` returns the main area. When the AI calls it, `studio.py` draws it again with the rights of the page and passes it on, and the page puts it into `Slot("main")`. The tool only reads. It changes no file.
3. `show_panel` returns one place for `Slot("detail")`, in the side column, so that opening it moves nothing.

What the user has typed is kept outside the slots, so that a refresh cannot delete it.

**The host page** gives Prefab the "MCP Apps host" that `CallTool`, `SendMessage` and `UpdateContext` need. It uses the official `AppBridge` from `@modelcontextprotocol/ext-apps` 2.2.0, whose type definitions document a `null` client with our own handlers. We bundle it with esbuild and keep the result in the repository. Three details come from FastMCP's development host: connect before the iframe loads, send the tool input once before the result, and serve the renderer from our own address. The Prefab renderer is bundled too, so the page needs no outside server.

- `studio.py` accepts only a fixed list of page actions. The browser cannot call any other tool, and never sees a token.
- MCP runs over local HTTP, not stdio, because FastMCP skips its own token checks over stdio (*checked*).
- **From Night Museum we reuse** the Gemini loop, the log with secrets removed, safe file writing, polling, and the protection of the local web page. The rule against framing must change for the iframe.

## 4. Tools

**28 tools for the AI, of which it sees 3 at the start.** Five more are only for the page. A tool stays in the catalogue only if a saved live log or an interaction on the page uses it.

**Always visible (3)**

| Tool | What it does |
|---|---|
| `search_tools(query, incident_id?)` | Returns up to 6 tools that are open now, with their inputs. Also names closed packs that match, and what opens them. |
| `call_tool(name, arguments)` | Runs a tool that was found |
| `open_dashboard(incident_id, headline, panels)` | Shows the incident. The AI writes the headline and chooses and orders the panels. |

**Found through search (25)**

| Pack | Opens when | Tools |
|---|---|---|
| Start (3) | always | `list_incidents`, `create_incident`, `read_incident` |
| Incident (4) | an incident is open | `update_incident`, `get_detail`, `read_playbook`, `delete_incident` |
| Flood evidence (3) | the hazard is a flood | `get_river_flow`, `get_rainfall`, `rank_flood_places` |
| Earthquake evidence (4) | the hazard is an earthquake | `get_quake_facts`, `get_shaking_by_city`, `list_aftershocks`, `rank_quake_areas` |
| Evidence gap (2) | a place cannot be judged | `find_substitute_evidence`, `record_field_report` |
| Planning (4) | flood places are ranked | `list_resources`, `create_plan`, `assign_crew`, `check_plan` |
| Repair (2) | the chosen plan has a conflict or a shortfall | `suggest_repairs`, `apply_repair` |
| Compare (2) | two or more plans exist | `compare_plans`, `choose_plan` |
| Release (1) | the chosen plan has no conflict | `submit_plan` |

**Only for the page (5):** `desk_home`, `poll_desk`, `show_panel`, `advance_clock`, `decide`.

Rules:

- **Reading from a source never changes the file.** Only `rank_flood_places`, `rank_quake_areas` and `advance_clock` save the evidence they used. So several reads can run in parallel. Once evidence is saved for the current clock, every tool answers from it and it is not fetched again, so the numbers on the page and in the conversation are the same.
- **An answer is used completely or not at all.** A missing or doubled day, an empty value, another unit, another place or an incomplete list makes it unusable. One question may take 10 seconds, everything included. Then the recorded copy goes through the same check, and the result carries a `warning`.
- `find_substitute_evidence` gives the rain in the place and the level of the nearest judged place, or the shaking and the nearest place with a figure. Each says why it does not close the gap.
- Every tool that changes the file takes `base_revision` and returns the new revision. If the file has changed since, nothing is saved.
- `create_plan` takes all actions at once and checks the plan itself. The first plan is chosen automatically.
- `assign_crew(plan, crew, place, shelter?)` covers adding, moving and freeing a crew, because a crew has only one task. Without a shelter, the nearest safe one with room is used. All numbers are worked out again with the current evidence, so the plan no longer counts as outdated. The other crews keep their shelter, also an unsafe one, which stays a conflict.
- **The AI never states numbers of people.** It says which crew goes where. Python fills in the rest.
- `apply_repair` saves the option as a new plan. This opens Compare, and the old plan stays.
- `record_field_report` stores who reported it, taken from the token. The AI may only pass on what the user said. A report is shown beside the gap. It does not invent a level.
- `create_incident` finds the scenario by place and date. If there is none, the error names the two that exist.
- Large results give a summary and a reference first. `get_detail(ref)` returns the rows.
- Every number from a source carries its source, unit, day, and "live" or "recorded copy".

## 5. Progressive tool disclosure

**Two mechanisms hold tools back:**

1. **Search.** The AI's list has 3 definitions. The other 25 arrive only when it looks for them.
2. **Stage.** Search returns only tools that make sense for this incident now. The server refuses the others, even by name.

The same idea is used for knowledge (`read_playbook` loads a short guide only when needed), for results (`get_detail`), and for the page, where controls appear with their pack. These are not tool disclosure, and the README will not claim that they are.

**One function decides.** `stage.packs(incident)` returns every pack with `open` or `closed` and a reason. Search, execution and the page all use it, so they cannot disagree.

**The proof in one picture.** The AI asks the same question twice:

| | `search_tools("repair the plan")` |
|---|---|
| 14 August | No open tool. "Repair is closed: the chosen plan has no conflicts or shortfalls." |
| 15 August | `suggest_repairs`, `apply_repair`, with their inputs |

**The AI must use what opens.** After "Next day", the page sends the AI a message. It searches, finds the repair tools, asks for options and recommends one. The user does not do this alone.

**How it is built** (tested on a small server, *checked*):

- A subclass of FastMCP's `BM25SearchTransform` replaces both the search tool and `call_tool`. Search ranks all 25 tools, keeps those that score at least 40% of the best match, and then returns the open ones and names the closed packs. So "repair the plan" does not return every tool that mentions a plan. A plural s is ignored; other word forms are not.
- FastMCP hides page tools from search and from `call_tool` when they are marked `visibility=["app"]`. **They can still be called directly by any role**, so this mark is not protection.
- Therefore one guard in front of every tool checks role, pack and revision, in this order. It is a FastMCP middleware, which runs for a direct call and again for the call that `call_tool` makes. A tool without a rule cannot be called at all. The guard raises `ToolError`, whose text reaches the caller unchanged.
- FastMCP's own scope checks are not used for roles. They answer "Unknown tool", which does not help the AI.
- Our `call_tool` refuses `open_dashboard` and asks for a direct call, because only a direct call carries the link to its page.

**Why not unlock tools per connection?** The current MCP specification forbids a tool list that changes because of other requests on a connection. The incident ID in the request decides instead. This also survives a reconnect.

**The "Tools" panel** lists the packs in two groups, open and closed, each with the reason; a pack folds out to its tools. It changes only because of real searches and calls. It shows how many of the 28 definitions the AI has received so far.

**An honest comparison.** We run the main prompt once with search and once with all definitions up front, with the same recorded data. The README shows both: model calls, input tokens, time and result. If search does not save tokens, the README says so.

## 6. The agent

- Gemini, with the same default model as Night Museum (`gemini-3.8-flash`).
- At most 25 model calls for one request. The goal for the main prompt is 15 or fewer.
- It judges and explains: which places matter most, what each option costs, which one fits the goal of the incident. Python calculates levels, travel, capacity and conflicts.
- It must say when evidence is missing, and may not call a place safe because of a gap.
- `UpdateContext` from the page (for example "the user is looking at Chengannur") is added to the next request. It does not start one.
- `SendMessage` from the page starts a request: what the user types. A button uses `CallTool(ask)`, which also names its incident. If one is running, the page says so and keeps the text.
- While a request runs, controls that change the plan are disabled. The user can press Stop at any time.
- The AI acts with the rights of the page it was asked from. On the observer page it can only read.

## 7. The dashboard

| Area | Flood | Earthquake |
|---|---|---|
| Top bar | Title, clock, "Next day", role, "Training exercise" | The same, without "Next day" |
| Numbers | 4 `Metric`s: places High or worse, people moved, places left out, free crews | 4 `Metric`s: magnitude, strongest shaking, further earthquakes, people in shaking 7 or more |
| Map | `Svg` in `Pages`: people to move, people left behind, and who goes to which shelter; one drawing for each repair | None |
| Main chart | One small `LineChart` for each river: flow as % of the high level, with the line where High starts | `Svg`: earthquakes by time and magnitude, the two strongest named |
| Places | `DataTable` with a level `Badge` and a `Sparkline`; a click opens the place | `DataTable` with shaking and population; "no figure" where it is missing |
| Second part | Plan board: one line of a `Table` per crew with place, people and shelter | `Progress` rows: people by strength of shaking, with the numbers |
| Repair | The options, one at a time, switched on the page. Always shown while the chosen plan has a conflict. | None |
| Approval | A `Dialog` with everything that is approved | The same, for a deletion |
| Detail | A place, or a gap | City |
| Side panel | `Tabs`: Duty officer, Tool log, Tools | The same |

### The repair, the centre of the app

After "Next day", the main area shows the options, for example "Move the most people", "Leave no place out" and "Finish as many places as possible".

1. **Select one.** The map and the crews change at once, marked "Preview, not saved". Each option names who is left behind: "Leaves all 800 in Aluva".
2. **Ask.** "Explain this trade-off" sends the AI the selected option (`CallTool(ask)`).
3. **Use it.** `CallTool(apply_repair)` saves it as a new plan.
4. **Submit and approve**, without leaving the screen.

### Other interactions

| You do | What happens |
|---|---|
| Click a place | `CallTool(show_panel)` fills the detail area; `UpdateContext` tells the AI what you are looking at |
| Give a crew another place with `Select` | `CallTool(assign_crew)`; the plan is checked and the numbers change |
| Press "Next day" | `CallTool(advance_clock)`, then `CallTool(ask)` to the AI |
| Move the slider "What if High started at … %" | A preview in the charts and the table. It is not saved. |
| Fill in a gap | `Form` with the report; `CallTool(record_field_report)` |
| Compare plans | `BarChart` per place and a table, in the plan card; "Choose this one" calls `CallTool(choose_plan)` |
| Press "Submit for approval" | `CallTool(submit_plan)`; the approval opens in a `Dialog` |
| Approve or decline | `CallTool(decide)` |

**Staying up to date.** `SetInterval` calls `poll_desk` every second, on both pages, for as long as the page is open. The answer has two counters: the revision of the incident, and the number of the last event in the studio (messages, tool calls, errors). If either changed, all visible panels are sent again. An answer older than the last one is ignored.

**The memorable moment.** "Next day" is pressed. All five places are now High or Extreme, the approval stamp disappears, and the Repair pack opens in the "Tools" panel. The AI finds the new tools and offers three options, and each one leaves someone behind.

**Quality.** Every state has words as well as colour. All controls work with the keyboard. It is readable at 1280 × 720. Empty, loading and failed states are designed.

## 8. Permission, approval and "Next day"

| Role | Rights | May do |
|---|---|---|
| Observer | read | Look at everything. Every change is refused. |
| AI duty officer | read, write | Gather evidence, write and change plans, submit |
| Coordinator (you) | read, write, approve | All of this, move the clock, and decide |

- `studio.py` creates the tokens at random at each start. They are never shown, logged or sent to the browser. A request without a token is refused.
- The server takes the role from the token. A role written in a tool call is ignored.
- `studio.py` serves two pages from one start: the coordinator's and the observer's.

### Conflicts, shortfalls and gaps

| | Example | Effect |
|---|---|---|
| Conflict | A crew has two tasks; a shelter is unsafe or too full; more people than a crew can move or a place needs; the plan uses old evidence; it moves nobody | Blocks submission |
| Shortfall | "Kottayam: 0 of 150 moved, 150 left behind" | Allowed. It is listed in the approval, and approving accepts it. |
| Gap | "Alappuzha cannot be judged" | Allowed. It is listed in the approval, with any field report. |

### Approval

1. `submit_plan` and `delete_incident` create one waiting request. Nothing is released or deleted yet. A new request replaces the old one.
2. The request has its own ID and a fingerprint of everything that matters: the action, the incident and its goal, the plan, the evidence, the clock, the shortfalls, and the gaps with their reports.
3. The dialog shows exactly these things.
4. `decide` sends back the ID and the fingerprint. The server compares both with the current state while it holds the file lock. If anything differs, nothing happens.
5. **An approval is valid only while its fingerprint still matches.** No tool has to remember to cancel it. `read_incident` shows this as `up_to_date`. A deletion is about the whole incident, so its fingerprint covers every plan.
6. A decided request cannot be used again. Declining keeps the plan and gives the AI your reason.

The fingerprint proves that you saw the current version. The token proves that it was you. Both are needed.

### What "Next day" does

One call to `advance_clock`, all in Python, in this order:

1. Check the role and the revision. The exercise ends on 15 August; after that, the call is refused.
2. Fetch the new evidence, or use the recorded copy and mark it.
3. Work out levels, people to move and unsafe shelters.
4. Check every plan again. Plans made with older evidence are marked "outdated".
5. Save everything as one new revision. The waiting request and the approval no longer match, so they stop counting.
6. Repair is now open, because the chosen plan has conflicts. Release is closed.

If step 2 fails and there is no recorded copy, nothing is saved and the clock does not move.

Then the page sends the AI: "The clock moved to 15 August. Check the plan, find ways to repair it, and recommend one."

## 9. What each failure says

These are the exact texts, as MCP tool errors. `tests/test_errors.py` produces every one of them and compares it with this table.

| Case | Text |
|---|---|
| Closed pack | `NOT_OPEN_YET: apply_repair is closed because the chosen plan has no conflicts or shortfalls. Nothing was changed. Call read_incident to see the current state.` |
| Observer | `READ_ONLY: You are connected as an observer, so assign_crew was refused. Nothing was changed. Do not try again. Tell the user that a coordinator must make this change.` |
| AI tries to approve | `PERSON_NEEDED: Only the coordinator can approve. Nothing was released. Call submit_plan, then tell the user that the plan is waiting for their decision.` |
| Unsafe shelter | `SHELTER_UNSAFE: The shelter in Aluva is in an Extreme area on 15 August. Nothing was saved. Choose Kochi, Thrissur or Kottayam, or leave the shelter out.` |
| Submission with a conflict | `HAS_CONFLICTS: Plan 1 has 2 conflict(s): it uses evidence from 14 August, and the shelter in aluva is in an Extreme area. Nothing was submitted. Call suggest_repairs, then apply_repair.` |
| Submitted again after approval | `ALREADY_APPROVED: Plan 1 is approved, and nothing changed since. Nothing was submitted. Tell the user that it is released.` |
| Outdated approval | `CHANGED_SINCE_SHOWN: The plan or its evidence changed after this approval was shown. Nothing was released. Look at the current version and submit it again.` |
| File changed | `CHANGED_MEANWHILE: The incident is at revision 9; you sent revision 7. Nothing was saved. Call read_incident, look at what changed, then try again.` |
| No such scenario | `NO_SCENARIO: There is no exercise for Chennai, 2015-12-01. Nothing was created. Available: Kerala, 14 August 2018 (flood); Kathmandu, 25 April 2015 (earthquake). Ask the user which one they want.` |
| End of the exercise | `END_OF_EXERCISE: This exercise ends on 15 August 2018. The clock did not move. Work with the current evidence.` |
| Source fails, no copy | `SOURCE_FAILED: Open-Meteo did not respond within 10 seconds, and there is no recorded copy. No value was made up, and nothing was changed. Try once more, then tell the user what is missing.` |
| Wrong arguments | `BAD_ARGUMENTS: assign_crew: "place" is missing. Nothing was changed. Example: {"incident_id": "kerala-flood-3f9a1c20", "base_revision": 3, "plan": "1", "crew": "boat-1", "place": "aluva"}` |
| Unknown tool | `UNKNOWN_TOOL: There is no tool named assign_boat. Nothing was changed. Call search_tools with a few words, such as "assign crew".` |

With more than one flood in `scenarios/` there is one more: a crew or a shelter of another scenario gets `NOT_HERE`, with those of this incident.

**Not errors, but results with a warning:** a recorded copy was used; a place cannot be judged; a plan has shortfalls. The AI gets the facts and a suggested next step.

The user sees a plain sentence for each failure, not the text for the model.

## 10. The incident file

`data/incidents/<id>.json`, one per incident.

```json
{
  "id": "kerala-flood-3f9a1c20",
  "revision": 7,
  "hazard": "flood",
  "scenario": "kerala-2018",
  "clock": "2018-08-14",
  "title": "Kerala floods",
  "goal": "Reach the places in danger first",
  "places": [{"id": "aluva", "level": "high", "percent": 106, "to_move": 400, "evidence": "flow:aluva:2018-08-14"}],
  "evidence": {"clock": "2018-08-14", "flow": {"source": "...", "unit": "...", "data": "live", "values": {"aluva": {"2018-08-14": 815.58}}}, "rain": {}},
  "gaps": [{"place": "alappuzha", "why": "the river there is too small for the model", "report": null}],
  "plans": [{"id": "1", "name": "First response", "evidence_clock": "2018-08-14",
             "actions": [{"crew": "boat-1", "place": "aluva", "shelter": "aluva", "people": 400},
                         {"crew": "boat-2", "place": "chalakudy", "shelter": "thrissur", "people": 300}],
             "conflicts": [], "shortfalls": []}],
  "chosen_plan": "1",
  "request": {"id": "r-51c2", "kind": "release", "fingerprint": "...", "status": "waiting"},
  "history": [{"revision": 7, "by": "agent", "what": "submitted plan 1"}]
}
```

- **Writing is atomic**, with a file lock. A crash leaves the old file or the new one, never half of one.
- **A damaged file**, also one that is valid JSON but not an incident, is reported by name and never overwritten. The other incidents still work.
- **IDs** are made by the server. A path or a dot in an ID is refused.
- **Text from outside** (source data, field reports) is data. It is shortened, shown as plain text, and never treated as an instruction to the AI.
- After a restart, incidents are still there. The conversation starts fresh.

## 11. Tests

All run with `uv run pytest`, without an LLM and without the internet. The sources are replaced by recorded answers.

| Group | What must hold |
|---|---|
| CRUD | Create, read, update and delete an incident; reading it afterwards gives the documented error |
| Permission | Over real HTTP with all three tokens: an observer is refused on every tool that changes data, directly and through `call_tool`. The file stays the same, byte for byte. No token means no access. |
| Approval | The AI cannot call `decide`, by either route. An old fingerprint, a used request and a double click change nothing. |
| Disclosure | For each pack: closed before its condition, open after it, closed again when it no longer holds. Two incidents do not affect each other. |
| No way around | Every tool of a closed pack is refused when called by name, by both routes. Page tools never appear in search. |
| Findability | At the stage where it is needed, each of the 25 tools is among the first 6 results for its natural phrases. The search knows no word forms except a plural s, so descriptions must contain the likely words. |
| Time | No summary, detail or chart contains a value later than the clock |
| Levels | The table in section 2 is reproduced from the recorded data |
| Planning | The counts and the three options in section 2 are reproduced as concrete plans. No option uses a crew twice, an unsafe shelter or too many beds. |
| No dead ends | From every state of the story there is a way to a new approval |
| Next day | One call gives the full new state. If the source fails without a copy, nothing changes. |
| Gaps | Alappuzha and Bhaktapur are never shown as safe or as empty |
| Errors | Every error says what happened, whether anything changed, and the next step |
| Page | Each panel builds for both hazards, in every state, and is valid Prefab |

Live runs with Gemini are saved as logs: two of each prompt, plus the pair for the comparison. I ask before running more, because of the monthly budget.

## 12. Build order

Each step ends with a gate. If a gate fails, we stop and change the design, not the gate. Each full step gets an advisor review before it is committed.

| Step | Build | Gate |
|---|---|---|
| 0a | **The bridge.** Host page, frame, one button, one slot | A click reaches the MCP server through `CallTool`, the returned part fills the slot and its own button works, and `SendMessage` and `UpdateContext` arrive in the studio |
| 0b | **Refreshing.** Something changes while the page is open | The page updates without a reload and without losing typed text |
| 0c | **The guard.** Three roles, three packs, two incidents | The tests "Permission", "Disclosure" and "No way around" pass for them, with exact error texts |
| 0d | **Gemini on a stub.** All 28 definitions with canned answers, one live run | It fills `call_tool` correctly, recovers from one refusal, and reaches the dashboard in 18 calls or fewer |
| 1 | Sources, recorded copies, incident file, evidence, gaps | The table in section 2 comes out of the tools |
| 2 | Planning, checks, repairs, approval, "Next day" | The whole story passes as a test without a page and without an LLM |
| 3 | Agent, plus a simple `open_dashboard` | The main prompt works from start to finish. **From here on, we have something we could hand in.** |
| 4 | Full flood dashboard with the repair | The whole story can be played in the browser |
| 5 | Observer page, all error texts, failed and empty states | Every text in section 9 can be produced |
| 6 | Earthquake pack and dashboard | The contrast prompt works, and no flood tool can be found in it |
| 7 | Attack it, polish it, measure tokens | Reviews done, comparison published |
| 8 | README and logs. The video follows after a last polish of the page. | Submitted |

**Step 0, built on 27 December 2026.** The data was canned (`stub.py`, gone since step 2); the rest is meant to stay.

| Gate | Result |
|---|---|
| 0a | Holds. Our page hosts the Prefab renderer with `ext-apps` 2.2.0. A click reaches the MCP server, the answer fills the slot, the buttons inside the slot work, and `SendMessage` and `UpdateContext` arrive in the studio. Tried in the browser with a scripted stand-in for Gemini. |
| 0b | Holds. While the user was typing, a change moved both panels to the next revision. Text, cursor and scroll position stayed. |
| 0c | Holds, for all nine packs instead of three: 36 tests over HTTP with three tokens. The expected packs are written out in the test, not taken from the code. |
| 0d | Holds. The main prompt took 11 to 13 model calls. With one forced refusal (`CHANGED_MEANWHILE`) it took 15, and the AI read the incident again and saved its plan. After "Next day" it found the repair tools and recommended an option. The logs are in `logs/step-0/`; 5 and 6 were made with the committed version, 1 to 4 before the review. |

Two advisors reviewed the code before the first commit. Fixed because of them: a revision must be a real whole number (text such as "4" got past the guard's own check), a deletion covers everything that would be lost, an old approval is marked `up_to_date: false`, a late answer cannot show the wrong incident, and a deleted incident leaves nothing on the page.

A last live run showed one more: the tool said "598 of 600" under `left_behind`, and the AI told the user that 598 people stay behind. Shortfalls now name both numbers.

**Step 1, built on 27 December 2026.** The evidence is real. The table in section 2 comes out of the tools, by test (typed in by hand, from recorded copies) and live. The tests in `tests/test_evidence.py` also cover failing sources, the time rule, gaps, the incident file and damaged files.

Two advisors reviewed it before the commit. Fixed because of them: the model's meaningless number for Alappuzha could be read before the ranking; a doubled day could replace a value; the 10 seconds were not a firm limit; ranking twice fetched twice; files with wrong types passed as good; and the simulated number of people stood under a real source.

**Step 2, built on 27 December 2026.** `planning.py` replaces the canned plans. The whole story runs as one test without a page and without an LLM: plan, approval, "Next day", three repairs, comparison, decline, new approval (`tests/test_planning.py`). The numbers in section 2 were also calculated with a second method (all cuts, with numpy); that changed option A from 1,684 to 1,686 and the maximum from 1,698 to 1,700, because the first exploration did not try every order. The search takes about 0.15 seconds.

Two advisors reviewed it before the commit. Fixed because of them: a new goal did not cancel an approval; a plan from an older file was not checked again; a repair note said "This helps everyone" although Alappuzha cannot be judged; and nothing explained why "Move the most people" stops at 1,686 of 1,700.

**Step 3, built on 27 December 2026.** The main prompt works from start to finish with Gemini and live sources, in the terminal and in the browser. The seven logs are in `logs/step-3/`; 1 and 2 were made before the rules for the AI were tightened.

| Request | Model calls | Tokens read | Seconds |
|---|---:|---:|---:|
| Main prompt | 12, 10, 10 | 46,291, 33,674, 34,786 | 55, 41, 43 |
| After "Next day" | 7, 6, 6 | 22,464, 17,001, 21,951 | 45, 33, 44 |
| "Leave no place out instead. Apply that repair and submit it." | 8 | 26,849 | 31 |

- The simple dashboard has numbers, a line chart, places, the chosen plan, gaps, "Next day", and the decision with Approve and Decline. It says on every view what is real and what is simulated. The plan that waits for a decision and the gaps are shown even if the AI leaves them out.
- Stop ends a run. If the AI ends before it opens the dashboard, the page shows what was saved, and the next request knows the incident.
- The logs showed three things that the rules now cover: the AI called Alappuzha "not safe" instead of unknown, gave simulated numbers as facts, and left an old headline after "Next day".
- In the browser, the whole story was played with Gemini: plan, "Next day", options, repair, submission, approval.

Two advisors reviewed it before the commit. Fixed because of them: an old headline stayed after a change (the page now writes one from the file until the AI writes a new one); the decision did not always show the levels it is about, nor name the plans that a deletion takes with it; in the terminal, "next-day" could move the clock of another incident; and the README named a test output that was not there. The logs were made before these fixes.

**Step 4, built on 27 December 2026.** The whole story can be played in the browser, by hand and with Gemini. The logs of one live conversation are in `logs/step-4/`.

- **The repair.** All options are drawn at once, and the page only switches between them (`RadioGroup` and `Pages`). So the numbers, bars and crews change without a call, and a look saves nothing. "Use this repair" saves exactly what was shown, by test.
- **The plan board.** One card for each crew with a `Select`. A change goes through `assign_crew`, so the plan is checked again at once.
- **The slider** moves the line in the chart, the count, and the levels in the table, which then carry a question mark.
- **A place** opens beside the tables: its flow in m³/s with both levels, its rain, and the crews that go there. A gap shows what is known nearby and takes a report from the field.
- **The "Tools" tab** shows all packs, open or closed with the reason, and which tools the AI has found and used.
- The page writes its own headline from the file as soon as the state changes, until the AI writes a new one. While the user works on a plan, the plan stays at the top.
- A choice on the page (a crew's place, a repair, an open dialog, a typed reason) belongs to one revision of one incident. Any change closes the dialog, so nobody can approve something other than what they opened.
- Accepted: if the incident changes between the two questions of one poll, the page shows the newer state a second later. Every button carries the revision that it was drawn with, so a click on an old state is refused.

**Step 5, built on 27 December 2026.**

- **The observer page** shows what the coordinator opens, a second later, without the controls. It cannot walk to another incident, and neither can its AI. Its server connection can only read, whatever the page does.
- **Two texts for one refusal.** The model gets the exact text of section 9, with the next tool to call. A person who clicks gets one plain sentence for the same code (`PLAIN` in `studio.py`), without names of tools.
- **One change at a time.** While a click is on its way, for example "Next day" while the sources answer, the page and the server refuse another change. So the message to the AI about the new day never meets another incident.
- **Nothing is open.** The page offers both example requests, and the saved incidents to open again, for example after a restart. A damaged file is named and left alone.
- **Loading.** A sentence stands there while the renderer loads. "Next day" says "Getting the new evidence" until the sources have answered.
- **No key.** The page says at once that the duty officer cannot answer. Everything else works.

**Step 6, built on 27 December 2026.** Two live runs of the contrast prompt are in `logs/step-6/`: 9 and 7 model calls, nothing refused, and no search returned a flood tool. In both, the AI left the charts out, because the description of that panel spoke only of rivers. It now names both hazards; that change was made after these runs. A test holds the same for the natural phrases.

- **The dashboard** has other parts than the flood: magnitude and shaking as numbers, a chart of the 36 earthquakes by time and size, bars for the people by strength of shaking, and a ranked table. It has no crews, no plan and no "Next day".
- **The gap is a different one.** These places are judged by their shaking; only the number of people is missing. So the page never says "cannot be judged" here, but "No population figure", and that this does not mean that nobody lives there.
- "Strongest shaking" is 9, the maximum of the whole map. The strongest listed place is Kathmandu with 7.9.

**Step 7, built on 27 December 2026.**

- **The comparison** (`scripts/compare.py`, logs in `logs/step-7/`): the main prompt, once with search and once with all 26 definitions up front, with recorded data. Input tokens: 35,924 against 60,608. Model calls: 10 against 9. Time: 48 and 49 seconds. Both saved a plan that moves all 700 people and made the dashboard. Not perfectly equal: the two runs chose different evidence to read, and a few texts of the server still advise to search. The first call shows why: 1,138 against 4,091 tokens, and the definitions are sent again with every call. It is one pair, so the size of the difference is an example. Three of the ten steps were searches, so search costs steps and saves tokens. It was measured before the last change to the description of the chart panel (step 6).
- **Attack.** 2,800 random calls with nonsense, over all tools and roles: each got a coded refusal or a valid answer, and no file broke. A shorter version with a fixed seed is a test.
- **Polish.** Enter sends a request and a field report. On a narrow screen the page is one column and nothing is cut off, except that the table of places scrolls sideways.

**Step 8, on 27 December 2026.** README and logs are finished. The video is still open: it follows after a last polish of the page.

**The last polish of the page, built on 27 December 2026.** Two looks were drawn first; the one with the map was chosen.

- **The map** is one `Svg` for each repair, all sent at once. The list, the map and the crews share the name of the choice, so one click switches them without a call. It replaces the bars for each place. The coast is drawn by hand from a few points, and the page says so.
- **Each crew has its own colour**, the same on the map and in the lists, and its name and number of people stand on its line. An arrowhead at the shelter shows the direction. The reserve is dashed as well. A line keeps off the sea where it can. It never crosses a place or shelter that it does not belong to, and a name never covers a place, a shelter or another name; a test measures that for the repairs and for other plans.
- **Magenta means danger or people left behind**, and nothing else. Each place also says it in words.
- **All colours and typefaces are in `theme.py`.** A test fails if a panel brings its own.
- **Each river has its own small chart** with the same scale. The slider moves the line in all of them.
- **The typeface travels with the page** (about 90 KB), because the page has no network.
- The earthquake has the same look, but no map: for it we have no plan to draw, only a ranking.

An advisor reviewed it before the commit. Fixed because of that: two lines ran across shelters that they had nothing to do with, one of them the closed shelter in Aluva. A second review found names on top of each other when several crews go to one place. A third one looked at the pictures only: a line ran over the sea as if the boat went that way, and the name of a short line stood between two places.

**After that polish, the main prompt and the second day were played with live Gemini.** All numbers were right, but the words had gaps. The rules of the AI now cover them: a recommendation says why it fits the goal and what the other options would cost; a conflict is told as the tool words it; a headline that says which places are Extreme names all of them; "every place is helped" is not said without the place that cannot be judged; two options are compared with both numbers, not with a difference that the AI worked out. The panel description now says that the totals belong in every dashboard with a plan. A replay of the second day followed all of these. It is one run, not a guarantee. The sentence about headlines was narrowed after it, so that an earthquake headline can still name only the first few places.

**If 0a fails:** use FastMCP's own approach, a browser MCP client behind a local proxy, with the versions it pins (`fastmcp/cli/apps_dev.py`).

**If 0d needs too many calls:** when a pack opens, send its definitions in compact form with the result, instead of only its name.

**If we must cut:** the slider, then the comparison chart. Never steps 0, 5 or 6: they are what the feedback asked for.

## 13. The video (about 4 minutes)

| Time | On screen | Proves |
|---|---|---|
| 0:00–0:20 | The dashboard on 15 August: "Five places in danger. Not enough crews. And an AI that started with 3 tools." | The idea |
| 0:20–1:20 | The main prompt. The tool log fills. A search for "repair the plan" finds nothing yet. The dashboard opens. | Internet, file and UI from one prompt; disclosure |
| 1:20–1:40 | Alappuzha: "cannot be judged" | Honest evidence |
| 1:40–2:00 | The plan is approved | Approval |
| 2:00–3:00 | "Next day". The same search now finds the repair tools. The AI offers three options. One is previewed, questioned, applied and approved. | Prefab does the work; disclosure; UI → MCP → AI |
| 3:00–3:20 | The observer page tries a change and is refused. The error text for the model is shown. | Permission and a real failure |
| 3:20–3:40 | The Nepal prompt: other tools, other dashboard | Disclosure by hazard |
| 3:40–4:00 | The saved file, the tests, the token comparison | Evidence |

Waiting time may be shortened in the video, and is marked when it is.

## 14. Checked and not proven

**Checked on 27 December 2026**

- Open-Meteo and USGS answer without a key, and give the river and earthquake values in section 2.
- The planning numbers, with a concrete place and shelter for every crew.
- Roles by token over HTTP, directly and through `call_tool`; our error texts arrive unchanged; page tools can be addressed directly by every role, and the guard decides who may run them.
- Unlocking per connection fails over HTTP without a login.
- The Prefab components, chart types and actions named here exist in 0.22.0.
- Rain per UTC day: the daily values equal the sums of the 24 hourly values, for all six places on 14 and 15 August.
- The main prompt stays within 15 model calls with the real tools: 10, 10 and 12 (step 3).
- Our own page can host Prefab, parts update without losing input, and Gemini fills the free-form `arguments` of `call_tool` (step 0, section 12).
- Search reads fewer tokens than all definitions up front, in one pair of runs: 35,924 against 60,608 (step 7).

**Not proven**

- How large that difference is on average. One pair is not a statistic.
- That the AI now shows the charts for the earthquake (step 6). The buttons and the page show them; no live run was made after the change.

**Known limits**

- River flow comes from a model with cells of about 5 km. It is not a gauge reading.
- "High" is our own definition, not an official warning level.
- The two scenarios are prepared. Another past flood or earthquake needs a new scenario file, and another kind of disaster needs code. The start page says so, and README.md has the steps.
- The high levels were calculated once. If Open-Meteo recalculates its model, `scripts/record.py` has to run again.
- The studio listens only on this computer, but any program or person using this computer can open the coordinator page. The AI cannot: it has no tool that opens web pages.

## 15. Decisions, confirmed on 27 December 2026

1. **A new folder and repository**, `storm-desk/`, beside `night-museum/`. Night Museum stays as it is.
2. **Both scenarios are replays.** No live disasters in this version.
3. **The earthquake part stops at "where to look first".** No crews or plans.
4. **Approval is needed for releasing a plan and deleting an incident**, not for every change to a draft.
5. **The AI chooses panels, but does not write Prefab code.** FastMCP can let the AI write one panel itself, in a sandbox. That would push Prefab further, but the result varies and can fail in a demo. My advice: decide after step 4, and only add it as an extra.

## 16. What the reviews changed

Two independent reviews were completed on 27 December 2026, by Fable (`claude-fable-5-2`) and Astra (`gpt-6.3-astra`). A third, by Gemini Carbon, failed without an answer. Fable said "go, after fixes"; Astra said "not before fixes". Both named nearly the same problems.

| Problem in the first draft | Now |
|---|---|
| 43 tools, some of them filler | 28, each one used in the story |
| The planning numbers ignored single shelters. "All five places reached" was true only on paper. | Recalculated with concrete plans; the choice is stated honestly |
| Dead ends: with one plan, nothing could be chosen or approved, and shortfalls could not be accepted | New rules for conflicts, shortfalls and the first plan |
| "Next day" was described in two contradictory ways | One call, six steps |
| Refusals would have arrived as "Unknown tool" | One guard with our own texts, tested |
| The AI never used the tools that opened | It finds and uses them after "Next day" |
| "Five levels of disclosure" was exaggerated | Two are claimed |
| It was unclear who owns the page, and what `open_dashboard` does | Section 3 |
| Gemini would have been tried only at step 3 | Step 0d |

**The look, second round, built on 27 December 2026.** The map and its colours stayed as they were.

- **Tools tab.** A large "5 of 28 tools received" with a bar, then the open and the closed packs, each with its reason. "Show 3 tools" folds a pack out. An `Accordion` was tried: in the version we use, its titles do not take values from a list that changes on the page.
- **Conversation.** Each message says who speaks, the oldest is at the top, and a line marks each incident and day that the talk is about. An answer keeps the incident and day of its question, also when the coordinator goes on in the meantime.
- **Start page.** One card for each example, which says where that example ends. For the coordinator, the box for a request is here; beside a dashboard, and for the observer, it stands under the conversation.
- **Earthquake.** The ranking is on the left and the charts are on the right. Our own `Svg` replaces `ScatterChart`, which cannot name a dot. The two strongest earthquakes are named.
- **People left behind** have a column in the table of places and a part of the bar under "People moved". On a phone the table leaves out the small curve and "Moved", so that "Left" fits.
- **One look.** The colours, typefaces, weights and corners that the browser really draws were read out on every screen. Three parts of Prefab did not follow the theme (the short message after a click, the key numbers and the dialog); `theme.py` now covers them.
- **Wording.** Every text that people see on the page was reviewed once for clearer English, and each change was checked by hand. The prompts that the page sends to the AI and the rules for the AI are unchanged. A few reasons and source messages are shared by the page and the tools, so the AI now reads the new wording there too.

**Replay, built on 27 December 2026.** A saved run plays again without a call to Gemini (`replay.py`).

- **What is real.** `Replay` stands in the place of the Gemini client and gives the replies from the log. Everything else is the same code as in a live run: the agent's loop, the MCP server with its guard, the search, the dashboard. So the Tool log and the Tools tab fill up as they did then.
- **Its own server.** The page starts a second MCP server with `DESK_SOURCES=recorded` and a temporary folder. While a replay is on, both pages use that one. The conversation from before is put aside and comes back when the replay is closed, so the real AI never hears of a replay. A replay writes no log.
- **New ids.** An incident and a request for approval get a new random id each time. The replay learns each pair from the tool results and translates what the log says.
- **It checks itself.** Each tool result is compared with the log, without what may differ: where the evidence came from, fingerprints, hints in words, and the reasons why a pack is open or closed. For a refusal the code counts, for a search the names of the tools found. A list of all incidents is not compared, because the others are not part of the run. A request that calls no tool has nothing to check. If something differs, the replay stops with a sentence that names the tool. The test `test_the_flood_plays_to_its_end_and_can_be_approved` therefore also shows that the tools still give the results that Gemini saw.
- **Only what was asked.** In a replay the page offers the next request of the saved run and nothing else. Any other question is refused, also on the observer page. A button names the incident that it is about, and the host page adds to each typed request what it shows (`where`). So a late click in a second tab, after the replay was closed, is refused and never reaches Gemini.
- **Which runs.** Finished runs of the page, by incident: the run that opened it and those that followed. The two sessions in `replays/` were made with `live.py` on 27 December 2026, on recorded evidence. A stopped run, a comparison and a damaged file are left out, and a session ends where one of its runs is missing.
- **Progress.** Until the dashboard is there, the page shows "Step 8 of 11" with a bar, what was done in plain words (`DID` in `studio.py`), the kind of work with its colour, and a moving line for what goes on now. A list of tool names alone looked like a page that hangs.
- **Limit.** Clicks between two requests are not in a log. If such a click changed the incident, the replay stops unless you make the same one.

## Colours, sea blue, built on 27 December 2026

Outside the map nearly everything was black on white. The map did not change; the rest now takes its blues.

- **Blue is the page, never a signal.** A deep bar at the top, a pale page with white panels, and one blue for what can be pressed or is selected.
- **Amber means be careful:** High, waiting for approval, and the notice about places that cannot be judged. It is one step below danger. The label Unknown stays white, because in amber it would look like High.
- **Magenta still means only danger or people left behind.** The highest day of the past years is now a dark line, and High an amber one.
- **Contrast.** Each pair of text and background was calculated: at least 4.5 to 1. Edges of inputs, marks and dots have at least 3 to 1. The gold edge of a notice has less, but the notice does not depend on it.
- On a phone the panels reach the edge of the screen, so that the tables keep their width.

## The page "How it works", built on 27 December 2026

- **Part of the frame** (`how.py`). It comes with the page, so it opens at once, also while the duty officer works. It has no tool and changes nothing. Both pages have it; only the coordinator can start the replay from it.
- **One choice, three parts.** The list of steps, the picture and the text share the state `how_step`, like the repairs and the map.
- **Facts from the logs.** `story()` reads the calls, the groups that were open and the tools received from `replays/`, the token counts from `logs/step-7/` and the refusal from `logs/step-0/`. The refusal comes from an early server; its words are still the same, and a test compares them. If a log is missing, the button is left out and everything else works.
- **The sentences are ours.** A test checks that the groups they name are the groups that opened in the log.

### Why MCP, why not all tools, why Prefab (`why.py`), added on 27 December 2026

- **MCP beside native tool calling.** One server serves the AI and both pages, and one guard checks them. The other picture has native tool calling alone: functions inside the AI app, so each page would need its own way in. The page says that Gemini still calls tools natively here, that one could build a shared server without MCP, and that for one app with one user native tool calling alone is simpler.
- **Not all tools at once.** One part instead of two: the moments of the flood, then the tokens of one run each way. The title of that card is calculated from `logs/step-7/compare.json`.
- **Prefab.** Four small functions draw a river with a slider. The page shows their source, read from the file with `inspect`, so the two cannot differ. The river comes from the recorded copy that the run used.
- **Play.** A Prefab timer (`SetInterval`) moves the shared state one step at a time, once. A click on a step stops it. The movement itself is CSS and is left out when the system asks for less motion; the steps still change.

## The tool log, new on 27 December 2026

- **The list.** Each request of the user is a heading, the newest one on top, with its calls in the order in which they happened. A line has a sentence for people, the tool, its most important values, its kind of work, and a check or a cross. The page shows the last 60 calls.
- **The window.** A click on a line opens it, with room for tables: the parameters, the result, and the call before and after. It comes from `calls.py` through `show_call`, which `studio.py` answers itself from its own log. So it is no MCP tool, the AI does not see it, and a call goes to the page only when somebody opens it.
- **Any answer can be shown.** Values stand beside their names, lists of things are tables, and what is deeper is a part of its own. The code knows no tool, except for the search: its answer has the full schema of each tool, and the table names only the parameters. A switch shows the raw JSON, indented but otherwise as the AI got it. A test compares the window with every call in `replays/`: no value may be missing.
- **The numbers of the calls never start again**, so a click in a tab that is behind cannot open another call. It gets "This call is no longer in the log."
- **The page of a replay** lists the same calls while there is no dashboard, with the same values, and opens the same window. The window stays open when the dashboard appears. The observer page sees the calls of the replay there too; its own tool log stays its own.
- **Not in it:** clicks of the coordinator. The log is about what the AI did.

## The start page, changed on 27 December 2026

- **The cards come from `scenarios/`.** The request in the card, its date and its picture belong to the scenario, so a new file is a new card. What was still written in the code about the two scenarios (the crews and shelters that a tool accepts, the years of the history, the month in a chart, the version of the impact file) comes from the file too. A file that is not complete is refused at the start, with what is missing.
- **The request box stays free text.** The cards are the list to choose from; each one fills the box. A list instead of the box would hide what the app is about: the AI understands a request in the user's own words, and nothing is created for a place or a date that has no scenario.
- **"Add your own scenario"** says what another flood or earthquake needs, and what is not possible without code.
- **Two illustrations**, made with Gemini (Nano Banana) and named as such on the page. They are drawings in the colours of the app, without destroyed buildings or victims, because the exercise must not look like a photo of the real event. They are decoration, so a screen reader skips them. They stand only on the start page.

## The copy for the web, built on 27 December 2026

- **Files instead of a server.** The real app has one desk for one coordinator, so visitors of a hosted copy would click in the same exercise. A recording has no shared state, no key, no cost and nothing to attack. The price: only what was recorded can be done.
- **The page is the same.** `publish.py` plays each saved run as a replay does, on the real MCP server, and keeps the answers to the calls of the page. `host/src/recorded.js` stands where `studio.py` stands, behind the same bridge (`page.js`), and gives the answers back at the time at which they came.
- **A tree of scenes.** A scene begins with one click and has its pictures with their times. The next click is found by its tool and its exact arguments, as the button sends them, so a click in the wrong place finds nothing. Both decisions follow the same scene: the incident file is put back between them.
- **What differs** is only what would be untrue: the start page, the sentence about tools that run again, and the end of the run.
- **One link, to the demo video.** The app is in a sandbox and cannot open a new tab. The button uses Prefab's `OpenLink`, which asks the host page, and that opens only the addresses in `site.json` (`links`), without a way back to our page. Prefab shows nothing if the browser blocks the new tab, so the address stands beside the button. The app on this computer has no link and opens nothing.
- **Prefab's page stays locked.** It can show a view from its own address, which on a public domain would let anybody make a link to a false notice. So its code is only text until a small script finds that it runs inside our page and without such an address.
- **Each run gets a new id** in the browser, because Prefab keeps choices under the id of the incident. Without it, a second look would start with the choices of the first.
- **Checks before writing:** no path of this computer, no e-mail address, no Google key. The same security headers as `studio.py`.
