"""The Storm Desk MCP server. Every call, by either route, passes one guard: role, then pack, then revision.

The evidence is real (sources.py, evidence.py). Crews, shelters and repairs are simulated (planning.py).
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

import evidence
import panels as show
import planning
import sources
import stage
import store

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
            if name == "submit_plan" and (plan := stage.chosen(incident)):
                raise has_conflicts(plan)
            raise ToolError(
                f"NOT_OPEN_YET: {name} is closed because {why}. Nothing was changed. Call read_incident to see the current state."
            )
    if type(args.get("base_revision")) is int:  # anything else is refused by the input check
        store.check_revision(incident, args["base_revision"])


def has_conflicts(plan: dict) -> ToolError:
    return ToolError(
        f"HAS_CONFLICTS: Plan {plan['id']} has {len(plan['conflicts'])} conflict(s): {', and '.join(plan['conflicts'])}. Nothing was submitted. Call suggest_repairs, then apply_repair."
    )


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
PlanId = Annotated[str, Field(description="The number of the plan, for example 1. Not its name.")]
Place = Annotated[str, Field(description="A place id from the ranking, for example aluva")]
Crew, Shelter = (  # of all scenarios; known() refuses one that belongs to another scenario
    Literal[*dict.fromkeys(x["id"] for s in evidence.SCENARIOS.values() for x in s.get(kind, []))] for kind in ("crews", "shelters")
)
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


def known(incident: dict, crew: str, shelter: str | None) -> None:
    """The crew and the shelter belong to this scenario."""
    s = evidence.SCENARIOS[incident["scenario"]]
    for what, asked, there in (("crew", crew, s["crews"]), ("shelter", shelter, s["shelters"])):
        if asked and asked not in (ids := [x["id"] for x in there]):
            raise ToolError(f"NOT_HERE: There is no {what} {asked} in this incident. Nothing was saved. Use one of: {', '.join(ids)}.")


def safe_shelter(incident: dict, shelter: str | None) -> None:
    if shelter in (closed := planning.unsafe(incident)):
        safe = [s["id"].capitalize() for s in evidence.SCENARIOS[incident["scenario"]]["shelters"] if s["id"] not in closed]
        raise ToolError(
            f"SHELTER_UNSAFE: The shelter in {shelter.capitalize()} is in an Extreme area on {planning.day(incident['clock'])}. Nothing was saved. {f'Choose {" or ".join(filter(None, (", ".join(safe[:-1]), safe[-1])))}, or leave' if safe else 'Leave'} the shelter out."
        )


def outcome(plan: dict, incident: dict) -> dict:
    """What a plan achieves, with those who are left behind."""
    plan, need = planning.check(plan, incident), planning.needs(incident)
    got = planning.moved(plan, need)
    return {
        "plan": plan["id"],
        "name": plan["name"],
        "people_moved": sum(got.values()),
        "people_to_move": sum(need.values()),
        "moved_by_place": {p: got[p] for p, n in need.items() if n},
        "conflicts": plan["conflicts"],
        "shortfalls": plan["shortfalls"],
        "idle": plan["idle"],
    }


def known_place(incident: dict, place: str) -> None:
    if place not in {p["id"] for p in incident["places"]}:
        raise ToolError(
            f"NO_PLACE: {place[:40]!r} is not a ranked place. Nothing was saved. Use one of: {', '.join(p['id'] for p in incident['places'])}."
        )


# Start
@tool()
def list_incidents() -> dict:
    """List the saved incidents, with title, clock and revision."""
    good, damaged = store.every()
    out = {"incidents": [{k: i[k] for k in ("id", "title", "hazard", "clock", "revision")} for i in good]}
    return out | (
        {"damaged_files": damaged, "note": "These files cannot be read and were left as they are. Tell the user."} if damaged else {}
    )


@tool("write", place="Kerala", date="2018-08-14", goal="Reach the places in danger first")
def create_incident(
    place: Annotated[str, Field(max_length=80)],
    date: Annotated[str, Field(description="The day, as YYYY-MM-DD", pattern=r"^\d{4}-\d{2}-\d{2}$")],
    goal: Annotated[str, Field(description="What the response should achieve, in one sentence", pattern=r"\S", max_length=200)],
) -> dict:
    """Create, open or start a new incident for a disaster, such as a flood or an earthquake, at a place on a date. Creates the incident file."""
    match = next(
        ((k, s) for k, s in evidence.SCENARIOS.items() if s["date"] == date and any(w.casefold() in place.casefold() for w in s["words"])),
        None,
    )
    if not match:
        raise ToolError(
            f"NO_SCENARIO: There is no exercise for {place}, {date}. Nothing was created. Available: {'; '.join(s['says'] for s in evidence.SCENARIOS.values())}. Ask the user which one they want."
        )
    key, s = match
    incident = store.create(
        s["slug"], {"hazard": s["hazard"], "scenario": key, "clock": s["clock"], "title": s["title"], "goal": goal}, who()[0]
    )
    return short(incident) | {
        "hazard": s["hazard"],
        "clock": s["clock"],
        "next": "Search for tools for this hazard, with this incident_id.",
    }


@tool(incident_id=AN_ID)
def read_incident(incident_id: Id) -> dict:
    """Read the current state of one incident: clock, places, gaps, plans, conflicts, waiting request and which packs are open or closed.
    The evidence itself comes from the evidence tools and get_detail. A request or release with up_to_date false no longer counts: something changed after it."""
    incident = store.load(incident_id)
    saved = incident["evidence"] or {}
    return {k: v for k, v in standing(incident).items() if k != "history"} | {
        "evidence": {kind: evidence.told(seen) for kind, seen in saved.items() if kind != "clock"},
        "packs": {p: ("open: " if o else "closed: ") + why for p, (o, why) in stage.packs(incident).items()},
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
    new = {k: v.strip() for k, v in (("title", title), ("goal", goal)) if v and v.strip()}
    if not new:
        raise ToolError("NOTHING_TO_CHANGE: Neither a title nor a goal was given. Nothing was changed. Give one of them, or both.")
    with store.change(incident_id, base_revision, who()[0], f"changed the {' and the '.join(new)}") as i:
        i |= new
    return short(i)


@tool(incident_id=AN_ID, ref="flow:aluva:2018-08-14")
def get_detail(
    incident_id: Id, ref: Annotated[str, Field(description="A reference from another result, such as flow:aluva:2018-08-14", max_length=80)]
) -> dict:
    """Get the detail rows behind an evidence reference, such as the daily flow values of one place, or every earthquake."""
    i = store.load(incident_id)
    kind, _, rest = ref.partition(":")
    place, _, day = rest.partition(":")
    flood, rows = i["hazard"] == "flood", None
    if flood and kind in ("flow", "rain"):
        seen = evidence.look(i, kind)
        by_day = seen["values"].get(place, {})
        rows = [{"day": d, kind: v} for d, v in by_day.items() if d <= day] if day in by_day else None
        if kind == "flow" and any(p["id"] == place and not evidence.judged(p) for p in evidence.SCENARIOS[i["scenario"]]["places"]):
            rows = None  # the model has numbers for it, but they mean nothing
    elif not flood and ref in ("quakes", "cities"):
        seen = evidence.look(i, {"quakes": "quakes", "cities": "impact"}[ref])
        rows = [seen["main"], *seen["others"]] if ref == "quakes" else [named(c) for c in seen["cities"]]
    if rows is None:
        raise ToolError(
            f"NO_DETAIL: {ref!r} is not a reference of this incident at its clock. Nothing was changed. Use a 'ref' or 'evidence' value from an evidence tool or from a ranked place."
        )
    return evidence.told(seen) | {"ref": ref, "rows": rows}


@tool(incident_id=AN_ID)
def read_playbook(incident_id: Id) -> dict:
    """Read the short playbook: guidance and advice on good practice for this kind of disaster."""
    return {"guide": (sources.HERE / "playbooks" / f"{store.load(incident_id)['hazard']}.md").read_text(encoding="utf-8")}


@tool("write", incident_id=AN_ID, base_revision=3, reason="Opened by mistake")
def delete_incident(incident_id: Id, base_revision: Revision, reason: Annotated[str, Field(max_length=200)]) -> dict:
    """Ask to delete or remove an incident. Nothing is deleted until the coordinator approves it on the page."""
    with store.change(incident_id, base_revision, who()[0], "asked to delete the incident") as i:
        i["request"] = request(i, "delete", reason)
    return short(i) | {"status": "waiting for the coordinator's decision. Nothing is deleted yet."}


# Flood evidence
def for_places(i: dict, kind: str, more) -> dict:
    seen, clock = evidence.look(i, kind), i["clock"]
    rows = [
        {"place": p["id"], **more(p, seen["values"][p["id"]][clock], f"{kind}:{p['id']}:{clock}")}
        for p in evidence.SCENARIOS[i["scenario"]]["places"]
    ]
    return evidence.told(seen) | {"day": clock, "places": rows}


@tool(incident_id=AN_ID)
def get_river_flow(incident_id: Id) -> dict:
    """Get the river flow (discharge) of every flood place on the incident's day, compared with its high level."""

    i = store.load(incident_id)
    first, last = evidence.years(i["scenario"])

    def row(p: dict, flow: float, ref: str) -> dict:
        if not evidence.judged(p):
            return {
                "judged": False,
                "why": "Cannot be judged from this source: the river is too small for the model. This does not mean that the place is safe.",
            }
        return {"flow": round(flow), "high_level": round(p["high"]), f"highest_day_{first}_to_{last}": round(p["record"]), "ref": ref}

    return for_places(i, "flow", row)


@tool(incident_id=AN_ID)
def get_rainfall(incident_id: Id) -> dict:
    """Get the rainfall (rain in mm) at every flood place on the incident's day."""
    return for_places(store.load(incident_id), "rain", lambda p, rain, ref: {"rain": rain, "ref": ref})


def with_reports(gaps: list[dict], before: list[dict]) -> list[dict]:
    """What the user reported about a place stays when the evidence is judged again."""
    said = {g["place"]: g["report"] for g in before}
    return [g | {"report": said.get(g["place"])} for g in gaps]


def judge(i: dict, seen: dict) -> None:
    """Save the evidence with everything that follows from it: levels, gaps, and every plan checked again."""
    i["evidence"] = seen
    i["places"], gaps = evidence.flood_places(i["scenario"], seen) if i["hazard"] == "flood" else evidence.quake_places(seen)
    i["gaps"] = with_reports(gaps, i["gaps"])
    i["plans"] = [planning.check(p, i) for p in i["plans"]]


def gathered(incident_id: str) -> dict:
    """The evidence for the current clock: as saved, or asked for before the file is locked. If the incident changes meanwhile,
    the revision stops the caller."""
    i = store.load(incident_id)
    if i["evidence"] and i["evidence"]["clock"] == i["clock"]:
        return i["evidence"]
    return evidence.gather(i["scenario"], i["clock"])


@tool("write", incident_id=AN_ID, base_revision=1)
def rank_flood_places(incident_id: Id, base_revision: Revision) -> dict:
    """Rank the flood places by danger: judge which places are at risk, save the levels and the number of people to move, and name evidence gaps."""
    seen = gathered(incident_id)
    with store.change(incident_id, base_revision, who()[0], "ranked the flood places") as i:
        judge(i, seen)
    return (
        short(i)
        | evidence.told(seen["flow"])
        | {
            "places": i["places"],
            "gaps": i["gaps"],
            "meaning": f"High: a flow exceeded on only 1% of the days from {' to '.join(evidence.years(i['scenario']))}. This is our own definition, not an official warning level. to_move is simulated for this exercise.",
            "next": "Planning is open. Search for it.",
        }
    )


# Earthquake evidence
def named(c: dict) -> dict:
    return {"city": c["id"], "shaking": c["shaking"], "people": c["people"] or "no figure (this does not mean zero)"}


@tool(incident_id="nepal-quake-3f9a1c20")
def get_quake_facts(incident_id: Id) -> dict:
    """Get the facts of the main earthquake: magnitude, depth, time and strongest shaking."""
    i = store.load(incident_id)
    quakes, impact = evidence.look(i, "quakes"), evidence.look(i, "impact")
    main = {k: v for k, v in quakes["main"].items() if k != "id"}
    return {
        "main_earthquake": evidence.told(quakes) | main,
        "shaking": evidence.told(impact)
        | {
            "strongest": impact["strongest_shaking"],
            "people_by_shaking": impact["people_by_shaking"],
            "left_out": "Shaking weaker than 6, because it reaches beyond the edge of the map.",
        },
    }


@tool(incident_id="nepal-quake-3f9a1c20")
def get_shaking_by_city(incident_id: Id) -> dict:
    """Get the earthquake shaking (intensity) and exposed population for each city."""
    seen = evidence.look(store.load(incident_id), "impact")
    return evidence.told(seen) | {"listed": len(seen["cities"]), "strongest": [named(c) for c in seen["cities"][:8]], "ref": "cities"}


@tool(incident_id="nepal-quake-3f9a1c20")
def list_aftershocks(incident_id: Id) -> dict:
    """List the aftershocks: further earthquakes after the main one, up to the incident's clock."""
    i = store.load(incident_id)
    seen = evidence.look(i, "quakes")
    strongest = sorted(seen["others"], key=lambda q: -q["magnitude"])[:5]
    return evidence.told(seen) | {
        "until": i["clock"],
        "least_magnitude": evidence.SCENARIOS[i["scenario"]]["around"]["minmagnitude"],
        "count": len(seen["others"]),
        "strongest": [{k: q[k] for k in ("time", "magnitude", "where")} for q in strongest],
        "ref": "quakes",
    }


@tool("write", incident_id="nepal-quake-3f9a1c20", base_revision=1)
def rank_quake_areas(incident_id: Id, base_revision: Revision) -> dict:
    """Rank the earthquake areas: decide where to look first by shaking and population, save the ranking, and name evidence gaps."""
    seen = gathered(incident_id)
    with store.change(incident_id, base_revision, who()[0], "ranked the earthquake areas") as i:
        judge(i, seen)
    return short(i) | evidence.told(seen["impact"]) | {"places": i["places"], "gaps": i["gaps"]}


# Evidence gap
def gap_of(i: dict, place: str) -> dict:
    for g in i["gaps"]:
        if g["place"] == place:
            return g
    raise ToolError(
        f"NO_GAP: {place!r} has no gap in its evidence. Nothing was saved. Places with a gap: {', '.join(g['place'] for g in i['gaps'])}."
    )


@tool(incident_id=AN_ID, place="alappuzha")
def find_substitute_evidence(incident_id: Id, place: Annotated[str, Field(max_length=40)]) -> dict:
    """Find substitute evidence for a gap: other sources for a place that cannot be judged or has missing data."""
    i = store.load(incident_id)
    gap_of(i, place)
    return {
        "place": place,
        "substitutes": evidence.substitutes(i, place),
        "note": "None of this closes the gap. Say what is known nearby, and ask the user for a report from the field.",
    }


@tool("write", incident_id=AN_ID, base_revision=3, place="alappuzha", report="Water in the streets near the canal")
def record_field_report(
    incident_id: Id,
    base_revision: Revision,
    place: Annotated[str, Field(max_length=40)],
    report: Annotated[str, Field(description="Only what the user said, in their words", min_length=3, pattern=r"\S", max_length=300)],
) -> dict:
    """Record a field report that the user gave for a gap, a place that cannot be judged. Never invent one."""
    with store.change(incident_id, base_revision, who()[0], f"recorded a field report for {place}") as i:
        gap_of(i, place)["report"] = {"text": report, "by": who()[0], "clock": i["clock"]}
    return short(i)


# Planning
@tool(incident_id=AN_ID)
def list_resources(incident_id: Id) -> dict:
    """List the resources: available crews (boats) and shelters with their free capacity."""
    i = store.load(incident_id)
    s, closed, can = evidence.SCENARIOS[i["scenario"]], planning.unsafe(i), planning.capacity(i["scenario"])
    places = [p for p, n in planning.needs(i).items() if n]
    return {
        "simulated": True,
        "crews": [{"crew": c["id"], "home": c["home"], "people_per_day": {p: can[c["id"]][p] for p in places}} for c in s["crews"]],
        "shelters": [{"shelter": x["id"], "beds": x["beds"], "safe": x["id"] not in closed} for x in s["shelters"]],
        "rule": "One crew serves one place and one shelter for the whole day. Several crews may serve the same place.",
    }


def set_plan(i: dict, plan: dict) -> dict:
    """Check a plan and put it in its place, or add it."""
    plan = planning.check(plan, i)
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
    name: Annotated[str, Field(pattern=r"\S", max_length=60)],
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
            known(i, a.crew, a.shelter), known_place(i, a.place), safe_shelter(i, a.shelter)
        if twice := [c for c, n in Counter(a.crew for a in actions).items() if n > 1]:
            raise ToolError(
                f"CREW_TWICE: {', '.join(twice)} has more than one task. Nothing was saved. Give each crew one place, and send the whole plan again."
            )
        plan = set_plan(
            i,
            {"id": next_id(i), "name": name, "evidence_clock": i["clock"], "actions": planning.fill(i, [a.model_dump() for a in actions])},
        )
    return short(i) | {"plan": plan}


@tool("write", incident_id=AN_ID, base_revision=3, plan="1", crew="boat-1", place="aluva")
def assign_crew(
    incident_id: Id,
    base_revision: Revision,
    plan: PlanId,
    crew: Crew,
    place: Annotated[str | None, Field(description="The new place, or null to free the crew")],
    shelter: Shelter | None = None,
) -> dict:
    """Assign one crew in a plan: send a crew (boat) to a place, move it, or free it. The other crews keep their place and shelter; all numbers are worked out again."""
    with store.change(incident_id, base_revision, who()[0], f"assigned {crew}") as i:
        old = plan_of(i, plan)
        known(i, crew, shelter)
        if place is not None:
            known_place(i, place), safe_shelter(i, shelter)
        tasks = [a for a in old["actions"] if a["crew"] != crew] + ([{"crew": crew, "place": place, "shelter": shelter}] if place else [])
        new = set_plan(i, old | {"evidence_clock": i["clock"], "actions": planning.fill(i, tasks)})
    return short(i) | {"plan": new}


@tool(incident_id=AN_ID, plan="1")
def check_plan(incident_id: Id, plan: PlanId) -> dict:
    """Check a plan for conflicts and shortfalls against the current evidence."""
    i = store.load(incident_id)
    return outcome(plan_of(i, plan), i)


# Repair
@tool(incident_id=AN_ID)
def suggest_repairs(incident_id: Id) -> dict:
    """Suggest repair options for a broken plan: ways to fix its conflicts and shortfalls, with who would be left behind."""
    i = store.load(incident_id)
    found, top = planning.options(i)
    need, out = planning.needs(i), []
    for o in found:
        got = planning.moved(o, need)
        out.append(
            o
            | {
                "people_moved": sum(got.values()),
                "people_to_move": sum(need.values()),
                "left_behind": planning.left_behind(need, got),
                "same_as_chosen_plan": o["actions"] == (stage.chosen(i) or {}).get("actions"),
            }
        )
    if not out:
        note = "Nobody has to be moved from the ranked places."
    elif any(not o["left_behind"] for o in out):
        note = "The first option moves everyone who has to be moved from the ranked places."
    else:
        note = "No option helps everyone. Explain the choice; the user decides."
    if out and out[0]["people_moved"] < top:
        note += f" A plan that moves {top} people exists, but it leaves more places out. That is why {out[0]['name']!r} stops at {out[0]['people_moved']}."
    if i["gaps"]:
        note += f" Not covered, because it cannot be judged: {', '.join(g['place'] for g in i['gaps'])}."
    return {"simulated": True, "revision": i["revision"], "options": out, "most_people_any_plan_can_move": top, "note": note}


@tool("write", incident_id=AN_ID, base_revision=6, option="no-place-left-out")
def apply_repair(incident_id: Id, base_revision: Revision, option: Literal["most-people", "no-place-left-out", "finish-places"]) -> dict:
    """Apply one repair option: save it as a new plan and choose it. The old, broken plan stays."""
    found = {o["option"]: o for o in planning.options(store.load(incident_id))[0]}
    with store.change(incident_id, base_revision, who()[0], f"applied the repair {option}") as i:
        if option not in found:
            raise ToolError(
                f"NO_OPTION: {option} is not offered now. Nothing was saved. "
                + (f"Another option gives the same plan. Use one of: {', '.join(found)}." if found else "Nobody has to be moved.")
            )
        o = found[option]
        plan = set_plan(i, {"id": next_id(i), "name": o["name"], "evidence_clock": i["clock"], "actions": o["actions"]})
        i["chosen_plan"] = plan["id"]
    return short(i) | {"plan": plan}


# Compare
@tool(incident_id=AN_ID, plans=["1", "2"])
def compare_plans(incident_id: Id, plans: Annotated[list[PlanId], Field(min_length=2, max_length=3)]) -> dict:
    """Compare two or three plans side by side: people moved, conflicts and shortfalls."""
    i = store.load(incident_id)
    return {"plans": [outcome(plan_of(i, x), i) for x in dict.fromkeys(plans)]}


@tool("write", incident_id=AN_ID, base_revision=7, plan="2")
def choose_plan(incident_id: Id, base_revision: Revision, plan: PlanId) -> dict:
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
        matters = [kind, i["id"], i["goal"], i["clock"], i["places"], i["gaps"], stage.chosen(i)]
    return hashlib.sha256(json.dumps(matters, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def standing(i: dict) -> dict:
    """The incident, with whether its request and its release still match. No tool has to remember to cancel an approval."""
    r, done = i["request"], i["released"]
    return i | {
        "request": r and r | {"up_to_date": r["fingerprint"] == fingerprint(i, r["kind"])},
        "released": done and done | {"up_to_date": done["fingerprint"] == fingerprint(i, "release")},
    }


def request(i: dict, kind: str, reason: str) -> dict:
    return {
        "id": f"r-{os.urandom(4).hex()}",
        "kind": kind,
        "reason": reason,
        "fingerprint": fingerprint(i, kind),
        "status": "waiting",
        "answer": None,
    }


@tool("write", incident_id=AN_ID, base_revision=4, reason="All people in danger can be moved")
def submit_plan(
    incident_id: Id, base_revision: Revision, reason: Annotated[str, Field(description="Why this plan, in one sentence", max_length=200)]
) -> dict:
    """Submit the chosen plan for approval and release. Nothing is released until the coordinator approves it on the page."""
    with store.change(incident_id, base_revision, who()[0], "submitted the plan") as i:
        plan = set_plan(i, stage.chosen(i))  # checked once more, in case the file is older than a rule
        if plan["conflicts"]:
            raise has_conflicts(plan)
        if (done := standing(i)["released"]) and done["up_to_date"]:
            raise ToolError(
                f"ALREADY_APPROVED: Plan {plan['id']} is approved, and nothing changed since. Nothing was submitted. Tell the user that it is released."
            )
        i["request"] = request(i, "release", reason)
    return short(i) | {
        "status": "waiting for the coordinator's decision. Nothing is released yet.",
        "approving_accepts": {"shortfalls": plan["shortfalls"], "gaps": i["gaps"], "crews_that_move_nobody": plan["idle"]},
    }


# Shown to the user
@tool(ui=True, incident_id=AN_ID, headline="Two places are above their high level", panels=["numbers", "places", "plan"])
def open_dashboard(
    incident_id: Id,
    headline: Annotated[str, Field(description="One sentence for the user: what matters most now", max_length=140)],
    panels: Annotated[
        list[Literal["numbers", "chart", "places", "plan", "repair", "gaps"]],
        Field(
            description="Which panels to show, most important first. numbers: the totals, such as people moved and places left out; it belongs in every dashboard with a plan. chart: for a flood the rivers day by day; for an earthquake all further earthquakes, and the people by strength of shaking. plan: crews, shelters, and who is left behind. repair: the repair options side by side, for the user to try out.",
            min_length=1,
            max_length=6,
        ),
    ],
):
    """Show the incident to the user as a live dashboard. Call it directly, after evidence or a plan is saved. It changes nothing."""
    return show.main_area(standing(store.load(incident_id)), headline, panels, "approve" in who()[1])


# ---------- only for the page ----------
@tool(page=True)
def desk_home() -> Any:
    """The frame of the page."""
    return show.frame("approve" in who()[1])


@tool(page=True, incident_id=AN_ID)
def poll_desk(incident_id: str | None = None) -> dict:
    """The current incident for the page. Without an id: what is saved, so that the user can open one."""
    return {"incident": standing(store.load(incident_id))} if incident_id else list_incidents()


@tool(page=True, incident_id=AN_ID, kind="place", item="aluva")
def show_panel(incident_id: Id, kind: Literal["place"], item: Annotated[str, Field(max_length=40)]):
    """One part for the detail area."""
    return show.place(store.load(incident_id), item, "approve" in who()[1])


@tool("decide", page=True, incident_id=AN_ID, base_revision=4)
def advance_clock(incident_id: Id, base_revision: Revision) -> dict:
    """Move the exercise to the next day."""
    now = store.load(incident_id)
    later = evidence.SCENARIOS[now["scenario"]]["next_clock"]
    if later in (None, now["clock"]):
        raise ToolError(
            f"END_OF_EXERCISE: This exercise ends on {planning.day(now['clock'])} {now['clock'][:4]}. The clock did not move. Work with the current evidence."
        )
    seen = evidence.gather(now["scenario"], later)
    with store.change(incident_id, base_revision, who()[0], "moved the clock to the next day") as i:
        i["clock"] = later
        judge(i, seen)
    return short(i)


@tool("decide", page=True, incident_id=AN_ID, request_id="r-51c2aa10", fingerprint_shown="...", decision="approve")
def decide(
    incident_id: Id,
    request_id: str,
    fingerprint_shown: str,
    decision: Literal["approve", "decline"],
    reason: Annotated[str | None, Field(description="Why it was declined; the AI is told", max_length=200)] = None,
) -> dict:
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
        r["answer"] = reason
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
