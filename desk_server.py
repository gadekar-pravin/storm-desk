"""The Storm Desk MCP server. Every call, by either route, passes one guard: role, then pack, then revision.

Step 0: all tools have their final names and inputs, but answer from stub.py.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
from collections import Counter
from typing import Annotated, Any, Literal

from fastmcp import Context, FastMCP
from fastmcp.apps.config import AppConfig
from fastmcp.exceptions import ToolError, ValidationError
from fastmcp.server.auth import StaticTokenVerifier
from fastmcp.server.dependencies import get_access_token
from fastmcp.server.middleware import Middleware
from fastmcp.server.transforms.search import BM25SearchTransform
from fastmcp.tools.base import Tool, ToolResult
from pydantic import BaseModel, ConfigDict, Field
from pydantic import ValidationError as BadInput

import panels as show
import stage
import store
import stub

MAX_FOUND = 6
CLOSE_ENOUGH = 0.4  # a tool is a result only if it scores at least this share of the best match in the whole catalogue
SMALL_WORDS = set(
    "a an and are can do for from get how i in is it me my of on or please the this to tool tools use want what which with".split()
)

RULES: dict[str, dict] = {}  # tool name -> the right it needs, its pack, and an example call. A tool that is not here cannot be called.
NEEDS = {"read": "read", "write": "write", "decide": "approve"}


def who() -> tuple[str, set[str]]:
    """The caller, from the access token. A role written into a tool call is never looked at."""
    token = get_access_token()
    return (token.client_id, set(token.scopes)) if token else ("nobody", set())


def examine(name: str, args: dict) -> None:
    """The guard. It raises a refusal that the caller can act on, or returns."""
    rule = RULES.get(name)
    if rule is None:
        raise ToolError(
            f'UNKNOWN_TOOL: There is no tool named {name[:60]}. Nothing was changed. Call search_tools with a few words, such as "assign crew".'
        )
    rights = who()[1]
    if NEEDS[rule["right"]] not in rights:
        if "read" not in rights:
            raise ToolError("NO_ACCESS: This connection has no rights. Nothing was changed. Connect with a valid token.")
        if "write" not in rights:
            raise ToolError(
                f"READ_ONLY: You are connected as an observer, so {name} was refused. Nothing was changed. Do not try again. Tell the user that a coordinator must make this change."
            )
        if name == "decide":
            raise ToolError(
                "PERSON_NEEDED: Only the coordinator can approve. Nothing was released. Call submit_plan, then tell the user that the plan is waiting for their decision."
            )
        raise ToolError(
            f"PERSON_NEEDED: Only the coordinator can use {name}. Nothing was changed. Tell the user that they can do this on the page."
        )
    if not isinstance(args.get("incident_id"), str):
        return  # a missing or odd id is reported by the input check, which names every problem at once
    incident = store.load(args["incident_id"])
    if pack := rule["pack"]:
        is_open, why = stage.packs(incident)[pack]
        if not is_open:
            raise ToolError(
                f"NOT_OPEN_YET: {name} is closed because {why}. Nothing was changed. Call read_incident to see the current state."
            )
    if type(args.get("base_revision")) is int:  # anything else is refused by the input check
        store.check_revision(incident, args["base_revision"])


def explain(name: str, problem: BadInput) -> ToolError:
    """Say in one line what is wrong with the arguments, and show a call that works."""
    said = []
    for e in problem.errors()[:4]:
        field = ".".join(str(x) for x in e["loc"]) or "the input"
        said.append(
            f'"{field}" is missing'
            if e["type"] in ("missing_argument", "missing")
            else f'"{field}" is not an input of this tool'
            if e["type"] in ("unexpected_keyword_argument", "extra_forbidden")
            else f'"{field}": {e["msg"][:120]}'
        )
    return ToolError(f"BAD_ARGUMENTS: {name}: {'; '.join(said)}. Nothing was changed. Example: {json.dumps(RULES[name]['example'])}")


class Guard(Middleware):
    """FastMCP runs this for a direct call, and again for the inner call that call_tool makes."""

    async def on_call_tool(self, context, call_next):
        name, args = context.message.name, context.message.arguments or {}
        examine(name, args)
        try:
            return await call_next(context)
        except ValidationError as e:
            if isinstance(e.__cause__, BadInput):
                raise explain(name, e.__cause__) from e
            raise


# ---------- finding tools ----------
def words(text: str) -> list[str]:
    """Words without a plural s, so that "plans" finds "plan"."""
    found = re.findall(r"[a-z0-9]{2,}", text.casefold().replace("_", " "))
    return [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in found if w not in SMALL_WORDS]


def rank(tools: list[Tool], query: str) -> list[tuple[float, Tool]]:
    """BM25 over names (counted three times), descriptions and input names."""
    docs = [Counter(words(f"{t.name} " * 3 + (t.description or "") + " " + " ".join(t.parameters.get("properties", {})))) for t in tools]
    size = sum(d.total() for d in docs) / max(len(docs), 1)
    seen, scores = Counter(w for d in docs for w in d), []
    for tool, doc in zip(tools, docs, strict=True):
        score = sum(
            math.log((len(docs) - seen[w] + 0.5) / (seen[w] + 0.5) + 1) * doc[w] * 2.5 / (doc[w] + 1.5 * (0.25 + 0.75 * doc.total() / size))
            for w in set(words(query))
            if doc[w]
        )
        scores.append((score, tool))
    return sorted((s for s in scores if s[0] > 0), key=lambda s: -s[0])


def compact(schema: dict) -> dict:
    """The input schema without titles, which cost tokens and say nothing."""
    if isinstance(schema, dict):
        return {k: compact(v) for k, v in schema.items() if not (k == "title" and isinstance(v, str))}
    return [compact(v) for v in schema] if isinstance(schema, list) else schema


class FindTools(BM25SearchTransform):
    """FastMCP's search pattern, with two additions: the stage of the incident, and an answer about closed packs."""

    def _make_search_tool(self) -> Tool:
        async def search_tools(
            query: Annotated[
                str, Field(description="A few words for what you want to do, such as 'river flow' or 'assign crew'", max_length=200)
            ],
            incident_id: Annotated[
                str | None, Field(description="The open incident. Without it, only the tools for opening an incident are found.")
            ] = None,
            ctx: Context = None,  # type: ignore[assignment]
        ) -> dict[str, Any]:
            """Find tools by what they do. Returns the tools that are open now, with their inputs, and names closed ones with the reason. What is open changes as the incident develops, so search again after a change. Run a found tool with call_tool."""
            open_packs = stage.packs(store.load(incident_id) if incident_id else None)
            hits = rank([t for t in await self._get_visible_tools(ctx) if t.name in stage.PACK_OF], query)
            good = [t for score, t in hits if score >= CLOSE_ENOUGH * hits[0][0]]
            found = [t for t in good if open_packs[stage.PACK_OF[t.name]][0]][:MAX_FOUND]
            closed = {p: open_packs[p][1] for t in good if not open_packs[p := stage.PACK_OF[t.name]][0]}
            out: dict[str, Any] = {
                "open_now": [{"name": t.name, "description": t.description, "arguments": compact(t.parameters)} for t in found]
            }
            if closed:
                out["closed_now"] = [{"pack": p, "why": f"{p} is closed: {why}."} for p, why in closed.items()]
            if not found:
                out["next"] = "No open tool matches. " + (
                    "Do what opens the closed pack first, or go on without it." if closed else "Try other words."
                )
            return out

        return Tool.from_function(fn=search_tools, name=self._search_tool_name)

    def _make_call_tool(self) -> Tool:
        async def call_tool(
            name: Annotated[str, Field(description="The name of a tool that search_tools returned")],
            arguments: Annotated[
                dict[str, Any] | None,
                Field(description='An object with the inputs of that tool, for example {"incident_id": "...", "base_revision": 3}'),
            ] = None,
            ctx: Context = None,  # type: ignore[assignment]
        ) -> ToolResult:
            """Run a tool that search_tools found, with the arguments that it described."""
            if name in ("search_tools", "call_tool", "open_dashboard"):
                raise ToolError(f"CALL_DIRECTLY: {name} is not run through call_tool. Nothing was changed. Call {name} itself.")
            if name in RULES and not RULES[name]["pack"]:  # a page tool: the guard may allow it, but it is not for the model
                examine(name, arguments or {})
                raise ToolError(f"PAGE_ONLY: {name} belongs to the page. Nothing was changed. Use open_dashboard to show something.")
            return await ctx.fastmcp.call_tool(name, arguments or {})

        return Tool.from_function(fn=call_tool, name=self._call_tool_name)


# ---------- the tools ----------
mcp = FastMCP("Storm Desk", auth=StaticTokenVerifier(tokens={}))
Id = Annotated[str, Field(description="The incident id, for example kerala-flood-3f9a1c20")]
Revision = Annotated[int, Field(strict=True, description="The revision you last saw. If the incident changed since, nothing is saved.")]
Place = Annotated[str, Field(description="A place id from the ranking, for example aluva")]
Crew = Literal["boat-1", "boat-2", "boat-3", "boat-4", "reserve"]
Shelter = Literal["aluva", "kochi", "thrissur", "kottayam"]
AN_ID = "kerala-flood-3f9a1c20"


class Task(BaseModel):
    """One crew works at one place all day."""

    model_config = ConfigDict(extra="forbid")
    crew: Crew
    place: str
    shelter: Shelter | None = None


def tool(right: str = "read", page: bool = False, ui: bool = False, **example):
    """Register a tool together with its rule, so that no tool can exist without one."""

    def add(fn):
        RULES[fn.__name__] = {"right": right, "pack": stage.PACK_OF.get(fn.__name__), "example": example}
        if RULES[fn.__name__]["pack"] is None and not (page or ui):
            raise RuntimeError(f"{fn.__name__} is in no pack")
        return mcp.tool(app=AppConfig(visibility=["app"]) if page else True if ui else None, annotations={"readOnlyHint": right == "read"})(
            fn
        )

    return add


for own in ("search_tools", "call_tool"):
    RULES[own] = {
        "right": "read",
        "pack": None,
        "example": {"query": "river flow", "incident_id": AN_ID}
        if own == "search_tools"
        else {"name": "read_incident", "arguments": {"incident_id": AN_ID}},
    }


def short(incident: dict) -> dict:
    """What the AI needs after a change: the new revision and what is open now."""
    return {
        "incident_id": incident["id"],
        "revision": incident["revision"],
        "open_packs": [p for p, (is_open, _) in stage.packs(incident).items() if is_open],
    }


def plan_of(incident: dict, plan_id: str) -> dict:
    for p in incident["plans"]:
        if p["id"] == plan_id:
            return p
    raise ToolError(
        f"NO_PLAN: There is no plan {plan_id[:20]!r}. Nothing was changed. This incident has: {', '.join(p['id'] for p in incident['plans']) or 'no plans yet'}."
    )


def known_place(incident: dict, place: str) -> None:
    if place not in {p["id"] for p in incident["places"]}:
        raise ToolError(
            f"NO_PLACE: {place[:40]!r} is not a ranked place. Nothing was saved. Use one of: {', '.join(p['id'] for p in incident['places'])}."
        )


# Start
@tool()
def list_incidents() -> dict:
    """List the saved incidents, with title, clock and revision."""
    return {"incidents": [{k: i[k] for k in ("id", "title", "hazard", "clock", "revision")} for i in store.every()]}


@tool("write", place="Kerala", date="2018-08-14", goal="Reach the places in danger first")
def create_incident(
    place: Annotated[str, Field(max_length=80)],
    date: Annotated[str, Field(description="The day, as YYYY-MM-DD", pattern=r"^\d{4}-\d{2}-\d{2}$")],
    goal: Annotated[str, Field(description="What the response should achieve, in one sentence", max_length=200)],
) -> dict:
    """Create, open or start a new incident for a disaster, such as a flood or an earthquake, at a place on a date. Creates the incident file."""
    match = next(
        ((k, s) for k, s in stub.SCENARIOS.items() if s["date"] == date and any(w in place.casefold() for w in s["words"].split())), None
    )
    if not match:
        raise ToolError(
            f"NO_SCENARIO: There is no exercise for {place}, {date}. Nothing was created. Available: {'; '.join(s['says'] for s in stub.SCENARIOS.values())}. Ask the user which one they want."
        )
    key, s = match
    incident = store.create(
        s["slug"], {"hazard": s["hazard"], "scenario": key, "clock": s["date"], "title": s["title"], "goal": goal}, who()[0]
    )
    return short(incident) | {"hazard": s["hazard"], "clock": s["date"], "next": "Search for tools for this hazard, with this incident_id."}


@tool(incident_id=AN_ID)
def read_incident(incident_id: Id) -> dict:
    """Read the current state of one incident: clock, places, gaps, plans, conflicts, waiting request and which packs are open or closed.
    A request or release with up_to_date false no longer counts: something changed after it."""
    incident = store.load(incident_id)
    return {k: v for k, v in standing(incident).items() if k != "history"} | {
        "packs": {p: ("open: " if o else "closed: ") + why for p, (o, why) in stage.packs(incident).items()}
    }


# Incident
@tool("write", incident_id=AN_ID, base_revision=3, goal="Reach the places in danger first")
def update_incident(
    incident_id: Id,
    base_revision: Revision,
    title: Annotated[str | None, Field(max_length=60)] = None,
    goal: Annotated[str | None, Field(max_length=200)] = None,
) -> dict:
    """Update or rename an incident: change its title or its goal."""
    with store.change(incident_id, base_revision, who()[0], "updated the title or goal") as i:
        i |= {k: v for k, v in (("title", title), ("goal", goal)) if v}
    return short(i)


@tool(incident_id=AN_ID, ref="flow:aluva:2018-08-14")
def get_detail(
    incident_id: Id, ref: Annotated[str, Field(description="A reference from another result, such as flow:aluva:2018-08-14", max_length=80)]
) -> dict:
    """Get the detail rows behind an evidence reference, such as the daily flow values of one place."""
    clock, parts = store.load(incident_id)["clock"], ref.split(":")
    if len(parts) != 3 or parts[0] != "flow" or parts[1] not in stub.HIGH:
        raise ToolError(
            "NO_DETAIL: This reference is not known. Nothing was changed. Use a reference from the 'evidence' field of a ranked place."
        )
    return {
        "ref": ref,
        "unit": "m3/s",
        "source": "Open-Meteo river model",
        "rows": [{"day": d, "flow": v[parts[1]]} for d, v in stub.FLOW.items() if d <= clock],
    }


@tool(incident_id=AN_ID)
def read_playbook(incident_id: Id) -> dict:
    """Read the short playbook: guidance and advice on good practice for this kind of disaster."""
    return {"guide": stub.PLAYBOOK[store.load(incident_id)["hazard"]]}


@tool("write", incident_id=AN_ID, base_revision=3, reason="Opened by mistake")
def delete_incident(incident_id: Id, base_revision: Revision, reason: Annotated[str, Field(max_length=200)]) -> dict:
    """Ask to delete or remove an incident. Nothing is deleted until the coordinator approves it on the page."""
    with store.change(incident_id, base_revision, who()[0], "asked to delete the incident") as i:
        i["request"] = request(i, "delete", reason)
    return short(i) | {"status": "waiting for the coordinator's decision. Nothing is deleted yet."}


# Flood evidence
def no_value(place: str) -> dict:
    return {
        "place": place,
        "judged": False,
        "why": "cannot be judged from this source: the river is too small for the model. This does not mean that the place is safe.",
    }


@tool(incident_id=AN_ID)
def get_river_flow(incident_id: Id) -> dict:
    """Get the river flow (discharge) of every flood place on the incident's day, compared with its high level."""
    clock = store.load(incident_id)["clock"]
    return {
        "day": clock,
        "unit": "m3/s",
        "source": "Open-Meteo river model, not a gauge",
        "copy": "recorded",
        "places": [{"place": p, "flow": v, "high_level": stub.HIGH[p], "ref": f"flow:{p}:{clock}"} for p, v in stub.FLOW[clock].items()]
        + [no_value("alappuzha")],
    }


@tool(incident_id=AN_ID)
def get_rainfall(incident_id: Id) -> dict:
    """Get the rainfall (rain in mm) at every flood place on the incident's day."""
    clock = store.load(incident_id)["clock"]
    return {
        "day": clock,
        "unit": "mm per UTC day",
        "source": "Open-Meteo archive",
        "copy": "recorded",
        "places": [{"place": p, "rain": v} for p, v in stub.RAIN[clock].items()],
    }


def with_reports(gaps: list[dict], before: list[dict]) -> list[dict]:
    """What the user reported about a place stays when the evidence is judged again."""
    said = {g["place"]: g["report"] for g in before}
    return [g | {"report": said.get(g["place"])} for g in gaps]


def judge(i: dict) -> None:
    """Levels, gaps and every plan again, for the day on the incident's clock."""
    i["places"], gaps = stub.judge(i["clock"])
    i["gaps"] = with_reports(gaps, i["gaps"])
    i["plans"] = [stub.check(p, i) for p in i["plans"]]


@tool("write", incident_id=AN_ID, base_revision=1)
def rank_flood_places(incident_id: Id, base_revision: Revision) -> dict:
    """Rank the flood places by danger: judge which places are at risk, save the levels and the number of people to move, and name evidence gaps."""
    with store.change(incident_id, base_revision, who()[0], "ranked the flood places") as i:
        judge(i)
    return short(i) | {"places": i["places"], "gaps": i["gaps"], "next": "Planning is open. Search for it."}


# Earthquake evidence
@tool(incident_id="nepal-quake-3f9a1c20")
def get_quake_facts(incident_id: Id) -> dict:
    """Get the facts of the main earthquake: magnitude, depth, time and strongest shaking."""
    return {"magnitude": 7.8, "depth_km": 8, "time": "2015-04-25T06:11:25Z", "strongest_shaking": 9, "source": "USGS"}


@tool(incident_id="nepal-quake-3f9a1c20")
def get_shaking_by_city(incident_id: Id) -> dict:
    """Get the earthquake shaking (intensity) and exposed population for each city."""
    return {
        "source": "USGS impact file, version 9 of July 2015",
        "cities": [{"city": c, "shaking": s, "people": p if p else "no figure (not zero)"} for c, s, p in stub.CITIES],
    }


@tool(incident_id="nepal-quake-3f9a1c20")
def list_aftershocks(incident_id: Id) -> dict:
    """List the aftershocks: further earthquakes after the main one, up to the incident's clock."""
    return {"count": 35, "least_magnitude": 4.5, "strongest": 6.6, "hours": 6, "source": "USGS"}


@tool("write", incident_id="nepal-quake-3f9a1c20", base_revision=1)
def rank_quake_areas(incident_id: Id, base_revision: Revision) -> dict:
    """Rank the earthquake areas: decide where to look first by shaking and population, save the ranking, and name evidence gaps."""
    with store.change(incident_id, base_revision, who()[0], "ranked the earthquake areas") as i:
        i["places"] = [
            {"id": c, "level": "severe" if s >= 7.5 else "very strong", "shaking": s, "people": p, "evidence": f"shaking:{c}"}
            for c, s, p in stub.CITIES
        ]
        i["gaps"] = with_reports([{"place": "bhaktapur", "why": "USGS gives no population figure"}], i["gaps"])
    return short(i) | {"places": i["places"], "gaps": i["gaps"]}


# Evidence gap
@tool(incident_id=AN_ID, place="alappuzha")
def find_substitute_evidence(incident_id: Id, place: Annotated[str, Field(max_length=40)]) -> dict:
    """Find substitute evidence for a gap: other sources for a place that cannot be judged or has missing data."""
    return {"place": place, "substitutes": [], "note": "No other source judges this place. Ask the user for a report from the field."}


@tool("write", incident_id=AN_ID, base_revision=3, place="alappuzha", report="Water in the streets near the canal")
def record_field_report(
    incident_id: Id,
    base_revision: Revision,
    place: Annotated[str, Field(max_length=40)],
    report: Annotated[str, Field(description="Only what the user said, in their words", min_length=3, max_length=300)],
) -> dict:
    """Record a field report that the user gave for a gap, a place that cannot be judged. Never invent one."""
    with store.change(incident_id, base_revision, who()[0], f"recorded a field report for {place}") as i:
        gap = next((g for g in i["gaps"] if g["place"] == place), None)
        if gap is None:
            raise ToolError(
                f"NO_GAP: {place!r} has no gap in its evidence. Nothing was saved. Places with a gap: {', '.join(g['place'] for g in i['gaps'])}."
            )
        gap["report"] = {"text": report, "by": who()[0]}
    return short(i)


# Planning
@tool(incident_id=AN_ID)
def list_resources(incident_id: Id) -> dict:
    """List the resources: available crews (boats) and shelters with their free capacity."""
    i = store.load(incident_id)
    unsafe = {p["id"] for p in i["places"] if p["level"] == "extreme"}
    return {
        "simulated": True,
        "crews": [{"crew": c, "people_per_day": n} for c, n in stub.CREWS.items()],
        "shelters": [{"shelter": s, "beds": n, "safe": s not in unsafe} for s, n in stub.SHELTERS.items()],
        "rule": "One crew serves one place and one shelter for the whole day.",
    }


def set_plan(i: dict, plan: dict) -> dict:
    """Check a plan and put it in its place, or add it."""
    plan = stub.check(plan, i)
    i["plans"] = (
        [plan if p["id"] == plan["id"] else p for p in i["plans"]]
        if any(p["id"] == plan["id"] for p in i["plans"])
        else [*i["plans"], plan]
    )
    i["chosen_plan"] = i["chosen_plan"] or plan["id"]
    return plan


def next_id(i: dict) -> str:
    return str(max((int(p["id"]) for p in i["plans"]), default=0) + 1)


@tool(
    "write",
    incident_id=AN_ID,
    base_revision=2,
    name="First response",
    actions=[{"crew": "boat-1", "place": "aluva"}, {"crew": "boat-2", "place": "chalakudy", "shelter": "thrissur"}],
)
def create_plan(
    incident_id: Id,
    base_revision: Revision,
    name: Annotated[str, Field(max_length=60)],
    actions: Annotated[
        list[Task],
        Field(
            description="Which crew goes where. Leave the shelter out to use the nearest safe one. Numbers of people are worked out for you.",
            min_length=1,
            max_length=5,
        ),
    ],
) -> dict:
    """Create and save a response plan: assign all crews to places at once. The plan is checked for conflicts and shortfalls."""
    with store.change(incident_id, base_revision, who()[0], f"created the plan {name}") as i:
        for a in actions:
            known_place(i, a.place)
        if twice := [c for c, n in Counter(a.crew for a in actions).items() if n > 1]:
            raise ToolError(
                f"CREW_TWICE: {', '.join(twice)} has more than one task. Nothing was saved. Give each crew one place, and send the whole plan again."
            )
        plan = set_plan(
            i, {"id": next_id(i), "name": name, "evidence_clock": i["clock"], "actions": stub.fill([a.model_dump() for a in actions], i)}
        )
    return short(i) | {"plan": plan}


@tool("write", incident_id=AN_ID, base_revision=3, plan="1", crew="boat-1", place="aluva")
def assign_crew(
    incident_id: Id,
    base_revision: Revision,
    plan: str,
    crew: Crew,
    place: Annotated[str | None, Field(description="The new place, or null to free the crew")],
    shelter: Shelter | None = None,
) -> dict:
    """Assign one crew in a plan: send a crew (boat) to a place, move it, or free it."""
    with store.change(incident_id, base_revision, who()[0], f"assigned {crew}") as i:
        old = plan_of(i, plan)
        if place is not None:
            known_place(i, place)
        tasks = [a for a in old["actions"] if a["crew"] != crew] + ([{"crew": crew, "place": place, "shelter": shelter}] if place else [])
        new = set_plan(i, old | {"actions": stub.fill(tasks, i)})
    return short(i) | {"plan": new}


@tool(incident_id=AN_ID, plan="1")
def check_plan(incident_id: Id, plan: str) -> dict:
    """Check a plan for conflicts and shortfalls against the current evidence."""
    i = store.load(incident_id)
    p = stub.check(plan_of(i, plan), i)
    return {"plan": plan, "conflicts": p["conflicts"], "shortfalls": p["shortfalls"]}


# Repair
@tool(incident_id=AN_ID)
def suggest_repairs(incident_id: Id) -> dict:
    """Suggest repair options for a broken plan: ways to fix its conflicts and shortfalls, with who would be left behind."""
    i = store.load(incident_id)
    if i["clock"] != stub.LAST_DAY:
        return {"options": [], "note": "Use assign_crew to send a free crew to the place with the shortfall."}
    need = {p["id"]: p["to_move"] for p in i["places"]}
    out = []
    for key, (name, acts) in stub.OPTIONS.items():
        moved = {p: sum(a[3] for a in acts if a[1] == p) for p in need}
        out.append(
            {
                "option": key,
                "name": name,
                "people_moved": sum(moved.values()),
                "of": sum(need.values()),
                "left_behind": stub.left_behind(need, moved),
            }
        )
    return {"options": out, "note": "No option helps everyone. Explain the choice; the user decides."}


@tool("write", incident_id=AN_ID, base_revision=6, option="no-place-left-out")
def apply_repair(incident_id: Id, base_revision: Revision, option: Literal["most-people", "no-place-left-out", "finish-places"]) -> dict:
    """Apply one repair option: save it as a new plan and choose it. The old, broken plan stays."""
    with store.change(incident_id, base_revision, who()[0], f"applied the repair {option}") as i:
        name, acts = stub.OPTIONS[option]
        plan = set_plan(
            i,
            {
                "id": next_id(i),
                "name": name,
                "evidence_clock": i["clock"],
                "actions": [dict(zip(("crew", "place", "shelter", "people"), a, strict=True)) for a in acts],
            },
        )
        i["chosen_plan"] = plan["id"]
    return short(i) | {"plan": plan}


# Compare
@tool(incident_id=AN_ID, plans=["1", "2"])
def compare_plans(incident_id: Id, plans: Annotated[list[str], Field(min_length=2, max_length=3)]) -> dict:
    """Compare two or three plans side by side: people moved, conflicts and shortfalls."""
    i = store.load(incident_id)
    return {
        "plans": [
            {
                "plan": p["id"],
                "name": p["name"],
                "people_moved": sum(a["people"] for a in p["actions"]),
                "conflicts": p["conflicts"],
                "shortfalls": p["shortfalls"],
            }
            for p in (plan_of(i, x) for x in plans)
        ]
    }


@tool("write", incident_id=AN_ID, base_revision=7, plan="2")
def choose_plan(incident_id: Id, base_revision: Revision, plan: str) -> dict:
    """Choose which of the saved plans counts. Only the chosen plan can be submitted."""
    with store.change(incident_id, base_revision, who()[0], f"chose plan {plan}") as i:
        i["chosen_plan"] = plan_of(i, plan)["id"]
    return short(i)


# Release
def fingerprint(i: dict, kind: str) -> str:
    """Everything that the approval is about. If any of it changes, the fingerprint no longer matches."""
    if kind == "delete":  # everything that would be lost
        matters = [kind, {k: v for k, v in i.items() if k not in ("revision", "history", "request")}]
    else:
        matters = [kind, i["id"], i["clock"], i["places"], i["gaps"], stage.chosen(i)]
    return hashlib.sha256(json.dumps(matters, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def standing(i: dict) -> dict:
    """The incident, with whether its request and its release still match. No tool has to remember to cancel an approval."""
    r, done = i["request"], i["released"]
    return i | {
        "request": r and r | {"up_to_date": r["fingerprint"] == fingerprint(i, r["kind"])},
        "released": done and done | {"up_to_date": done["fingerprint"] == fingerprint(i, "release")},
    }


def request(i: dict, kind: str, reason: str) -> dict:
    return {"id": f"r-{os.urandom(4).hex()}", "kind": kind, "reason": reason, "fingerprint": fingerprint(i, kind), "status": "waiting"}


@tool("write", incident_id=AN_ID, base_revision=4, reason="All people in danger can be moved")
def submit_plan(
    incident_id: Id, base_revision: Revision, reason: Annotated[str, Field(description="Why this plan, in one sentence", max_length=200)]
) -> dict:
    """Submit the chosen plan for approval and release. Nothing is released until the coordinator approves it on the page."""
    with store.change(incident_id, base_revision, who()[0], "submitted the plan") as i:
        i["request"] = request(i, "release", reason)
    return short(i) | {"status": "waiting for the coordinator's decision. Nothing is released yet."}


# Shown to the user
@tool(ui=True, incident_id=AN_ID, headline="Two places are above their high level", panels=["numbers", "places", "plan"])
def open_dashboard(
    incident_id: Id,
    headline: Annotated[str, Field(description="One sentence for the user: what matters most now", max_length=140)],
    panels: Annotated[
        list[Literal["numbers", "chart", "places", "plan", "gaps"]],
        Field(description="Which panels to show, most important first", min_length=1, max_length=5),
    ],
):
    """Show the incident to the user as a live dashboard. Call it directly, after evidence or a plan is saved. It changes nothing."""
    return show.main_area(store.load(incident_id), headline, panels)


# ---------- only for the page ----------
@tool(page=True)
def desk_home() -> Any:
    """The frame of the page."""
    return show.frame("approve" in who()[1])


@tool(page=True, incident_id=AN_ID)
def poll_desk(incident_id: str | None = None) -> dict:
    """The current incident for the page, or nothing."""
    return {"incident": standing(store.load(incident_id)) if incident_id else None}


@tool(page=True, incident_id=AN_ID, kind="place", item="aluva")
def show_panel(incident_id: Id, kind: Literal["place"], item: Annotated[str, Field(max_length=40)]):
    """One part for the detail area."""
    return show.place(store.load(incident_id), item)


@tool("decide", page=True, incident_id=AN_ID, base_revision=4)
def advance_clock(incident_id: Id, base_revision: Revision) -> dict:
    """Move the exercise to the next day."""
    with store.change(incident_id, base_revision, who()[0], "moved the clock to the next day") as i:
        if i["hazard"] != "flood" or i["clock"] >= stub.LAST_DAY:
            raise ToolError(f"END_OF_EXERCISE: This exercise ends on {i['clock']}. The clock did not move. Work with the current evidence.")
        i["clock"] = stub.LAST_DAY
        judge(i)
    return short(i)


@tool("decide", page=True, incident_id=AN_ID, request_id="r-51c2aa10", fingerprint_shown="...", decision="approve")
def decide(incident_id: Id, request_id: str, fingerprint_shown: str, decision: Literal["approve", "decline"]) -> dict:
    """The coordinator's decision on the waiting request."""
    with store.lock():  # deliberately without a revision: the fingerprint says whether anything that matters has changed
        i = store.load(incident_id)
        r = i["request"]
        if not r or r["id"] != request_id or r["status"] != "waiting":
            raise ToolError("ALREADY_DECIDED: This request is no longer waiting. Nothing was changed. Look at the current version.")
        if fingerprint_shown != r["fingerprint"] or fingerprint(i, r["kind"]) != r["fingerprint"]:
            raise ToolError(
                "CHANGED_SINCE_SHOWN: The plan or its evidence changed after this approval was shown. Nothing was released. Look at the current version and submit it again."
            )
        if decision == "approve" and r["kind"] == "delete":
            store.file(incident_id).unlink()
            return {"deleted": incident_id}
        r["status"] = "approved" if decision == "approve" else "declined"
        if decision == "approve":
            i["released"] = {"plan": i["chosen_plan"], "fingerprint": r["fingerprint"]}
        i["revision"] += 1
        i["history"].append({"revision": i["revision"], "by": who()[0], "what": f"{r['status']} the request to {r['kind']}"})
        store.save(i)
    return short(i) | {"status": r["status"]}


mcp.add_middleware(Guard())
mcp.add_transform(FindTools(always_visible=["open_dashboard"]))


def allow(tokens: dict[str, str]) -> None:
    """tokens: {"observer": "...", "agent": "...", "coordinator": "..."}"""
    rights = {"observer": ["read"], "agent": ["read", "write"], "coordinator": ["read", "write", "approve"]}
    mcp.auth = StaticTokenVerifier(tokens={tokens[r]: {"client_id": r, "scopes": s} for r, s in rights.items()})


def main() -> int:
    ask = argparse.ArgumentParser(description="The Storm Desk MCP server. studio.py starts it for you.")
    ask.add_argument("--port", type=int, required=True)
    port = ask.parse_args().port
    try:
        allow(json.loads(os.environ["DESK_TOKENS"]))
    except (KeyError, ValueError):
        print("Start studio.py instead. It creates the access tokens that this server needs.", file=sys.stderr)
        return 2
    mcp.run(transport="http", host="127.0.0.1", port=port, show_banner=False, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
