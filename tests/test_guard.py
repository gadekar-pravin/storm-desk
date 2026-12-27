"""Gate 0c: permission, disclosure, and no way around. All over HTTP, by both routes."""

import asyncio

import httpx2
import pytest
from conftest import FIRST
from fastmcp import Client

import desk_server
import stage

CHANGING = [n for n, r in desk_server.RULES.items() if r["right"] != "read"]
PAGE = ["desk_home", "poll_desk", "show_panel", "advance_clock", "decide"]


def example(name, incident_id, revision):
    """The tool's own example, pointed at a real incident."""
    args = dict(desk_server.RULES[name]["example"])
    return args | {k: v for k, v in (("incident_id", incident_id), ("base_revision", revision)) if k in args}


def find(desk, query, incident_id=None, role="agent"):
    ok, r = desk(role, "search_tools", query=query, **({"incident_id": incident_id} if incident_id else {}))
    assert ok, r
    return [t["name"] for t in r["open_now"]], {c["pack"]: c["why"] for c in r.get("closed_now", [])}


def test_everyone_sees_the_same_three_tools(server):
    async def names(token):
        async with Client(server.url, auth=token) as c:
            return {t.name for t in await c.list_tools()}

    for token in server.tokens.values():
        assert asyncio.run(names(token)) == {"search_tools", "call_tool", "open_dashboard"}


def test_there_are_28_tools_for_the_ai_and_five_for_the_page():
    assert len(stage.PACK_OF) == 25 and set(desk_server.RULES) == set(stage.PACK_OF) | {
        "search_tools",
        "call_tool",
        "open_dashboard",
    } | set(PAGE)


@pytest.mark.parametrize("token", [None, "wrong"])
def test_no_valid_token_means_no_access(server, token):
    r = httpx2.post(
        server.url,
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={"Accept": "application/json, text/event-stream"} | ({"Authorization": f"Bearer {token}"} if token else {}),
    )
    assert r.status_code == 401


@pytest.mark.parametrize("proxy", [False, True])
def test_an_observer_can_change_nothing(desk, flood, proxy):
    flood.step("rank_flood_places")
    before = desk.files()
    assert len(CHANGING) == 13
    for name in CHANGING:
        ok, text = desk("observer", name, proxy=proxy, **example(name, flood.id, flood.now["revision"]))
        assert (
            not ok
            and text
            == f"READ_ONLY: You are connected as an observer, so {name} was refused. Nothing was changed. Do not try again. Tell the user that a coordinator must make this change."
        )
    assert desk.files() == before


@pytest.mark.parametrize("proxy", [False, True])
def test_the_ai_cannot_approve_or_move_the_clock(desk, flood, proxy):
    (
        flood.step("rank_flood_places"),
        flood.step("create_plan", name="First", actions=FIRST),
        flood.step("submit_plan", reason="Everyone is moved"),
    )
    before, waiting = desk.files(), desk("agent", "read_incident", incident_id=flood.id)[1]["request"]
    ok, text = desk(
        "agent",
        "decide",
        proxy=proxy,
        incident_id=flood.id,
        request_id=waiting["id"],
        fingerprint_shown=waiting["fingerprint"],
        decision="approve",
    )
    assert (
        not ok
        and text
        == "PERSON_NEEDED: Only the coordinator can approve. Nothing was released. Call submit_plan, then tell the user that the plan is waiting for their decision."
    )
    ok, text = desk("agent", "advance_clock", proxy=proxy, incident_id=flood.id, base_revision=flood.now["revision"])
    assert not ok and text.startswith("PERSON_NEEDED: Only the coordinator can use advance_clock.")
    assert desk.files() == before


def test_page_tools_are_not_for_the_model(desk, flood):
    for query in ("page panel home frame", "poll", "decide approve", "advance clock next day", "show panel"):
        assert not set(find(desk, query, flood.id)[0]) & set(PAGE)
    for name in ("desk_home", "poll_desk", "show_panel"):
        ok, text = desk("agent", name, proxy=True, **example(name, flood.id, 1))
        assert not ok and text.startswith("PAGE_ONLY: ")


def test_a_role_in_the_arguments_is_no_help(desk, flood):
    ok, text = desk("observer", "rank_flood_places", incident_id=flood.id, base_revision=1, role="coordinator")
    assert not ok and text.startswith("READ_ONLY: ")


# ---------- disclosure ----------
def test_the_same_question_gets_another_answer(desk, flood):
    """The proof from the spec, section 5."""
    flood.step("rank_flood_places"), flood.step("create_plan", name="First", actions=FIRST)
    names, closed = find(desk, "repair the plan", flood.id)
    assert names == [] and closed == {"Repair": "Repair is closed: the chosen plan has no conflict and no shortfall."}
    flood.step("advance_clock", role="coordinator")
    names, closed = find(desk, "repair the plan", flood.id)
    assert set(names) == {"suggest_repairs", "apply_repair"} and not closed


# Which packs are open when, written down from section 5 of the spec and not taken from stage.py.
FLOOD = {"Start", "Incident", "Flood evidence"}
RANKED = FLOOD | {"Evidence gap", "Planning"}
QUAKE = {"Start", "Incident", "Earthquake evidence"}


@pytest.mark.parametrize("proxy", [False, True])
def test_a_tool_works_only_while_its_pack_is_open(desk, flood, proxy):
    quake = desk("agent", "create_incident", place="Kathmandu", date="2015-04-25", goal="Look first where it is worst")[1]["incident_id"]
    seen = set()

    def look(incident_id, open_now):
        before = desk.files()
        for name, pack in stage.PACK_OF.items():
            if name == "create_incident":
                continue  # needs no incident, and would add a file
            args = example(name, incident_id, 0)  # revision 0 is always old, so an open tool that changes something stops there
            ok, answer = desk("agent", name, proxy=proxy, **args)
            seen.add((pack, pack in open_now))
            if pack not in open_now and name == "submit_plan" and "Repair" in open_now:
                assert not ok and answer == (
                    "HAS_CONFLICTS: Plan 1 has 2 conflict(s): it uses evidence from 14 August, and the shelter in aluva is in an Extreme area. "
                    "Nothing was submitted. Call suggest_repairs, then apply_repair."
                )
            elif pack not in open_now:
                assert not ok and answer.startswith(f"NOT_OPEN_YET: {name} is closed because "), (name, answer)
                assert answer.endswith(". Nothing was changed. Call read_incident to see the current state.")
            elif "base_revision" in args:
                assert not ok and answer.startswith("CHANGED_MEANWHILE: "), (name, answer)
            else:
                assert ok or not answer.startswith("NOT_OPEN_YET"), (name, answer)
        assert desk.files() == before

    look(flood.id, FLOOD), look(quake, QUAKE)
    assert desk("agent", "rank_quake_areas", proxy=proxy, incident_id=quake, base_revision=1)[0]
    look(quake, QUAKE | {"Evidence gap"})
    flood.step("rank_flood_places"), look(flood.id, RANKED)
    flood.step("create_plan", name="First", actions=FIRST), look(flood.id, RANKED | {"Release"})
    flood.step("advance_clock", role="coordinator"), look(flood.id, RANKED | {"Repair"})
    flood.step("apply_repair", option="no-place-left-out"), look(flood.id, RANKED | {"Repair", "Compare", "Release"})
    assert seen == {(p, o) for p in stage.PACKS for o in (True, False)} - {("Start", False), ("Incident", False)}


def test_a_pack_closes_again(desk, flood):
    flood.step("rank_flood_places"), flood.step("create_plan", name="Half", actions=FIRST[:1])
    assert "suggest_repairs" in find(desk, "suggest repairs", flood.id)[0]  # nobody goes to Chalakudy yet
    flood.step("assign_crew", plan="1", crew="boat-2", place="chalakudy")
    names, closed = find(desk, "suggest repairs", flood.id)
    assert "suggest_repairs" not in names and "Repair" in closed


@pytest.mark.parametrize("proxy", [False, True])
@pytest.mark.parametrize("odd", ["1", "2", 1.0, True, None])
def test_only_a_whole_number_is_a_revision(desk, flood, proxy, odd):
    """Otherwise the guard would skip it, and a change in between could let a call through a closed pack."""
    before = desk.files()
    ok, text = desk("agent", "rank_flood_places", proxy=proxy, incident_id=flood.id, base_revision=odd)
    assert not ok and text.startswith('BAD_ARGUMENTS: rank_flood_places: "base_revision"') and desk.files() == before


def test_two_incidents_do_not_affect_each_other(desk, flood):
    other = desk("agent", "create_incident", place="Kerala", date="2018-08-14", goal="The other one")[1]["incident_id"]
    flood.step("rank_flood_places")
    assert "create_plan" in find(desk, "create a plan", flood.id)[0]
    names, closed = find(desk, "create a plan", other)
    assert "create_plan" not in names and closed["Planning"] == "Planning is closed: the flood places are not ranked yet."


def test_without_an_incident_only_the_start_is_open(desk):
    names, _ = find(desk, "open a new incident")
    assert names[0] == "create_incident" and not set(names) - set(stage.PACKS["Start"])
    assert find(desk, "river flow")[1] == {"Flood evidence": "Flood evidence is closed: no incident_id was given."}


PHRASES = {
    "list_incidents": ["saved incidents", "list incidents"],
    "create_incident": ["open incident", "create a new incident", "start incident for a flood"],
    "read_incident": ["read incident", "current state of the incident"],
    "update_incident": ["change the title", "rename incident", "update incident goal"],
    "get_detail": ["detail of the evidence", "daily flow values"],
    "read_playbook": ["playbook", "guidance good practice"],
    "delete_incident": ["delete incident", "remove the incident"],
    "get_river_flow": ["river flow", "river discharge", "river levels"],
    "get_rainfall": ["rainfall", "how much rain"],
    "rank_flood_places": ["rank places", "which places are in danger", "judge flood risk"],
    "get_quake_facts": ["earthquake magnitude", "facts about the earthquake"],
    "get_shaking_by_city": ["shaking by city", "population exposed to shaking"],
    "list_aftershocks": ["aftershocks", "further earthquakes"],
    "rank_quake_areas": ["where to look first", "rank areas"],
    "find_substitute_evidence": ["substitute evidence", "other sources for a gap"],
    "record_field_report": ["field report", "record a report"],
    "list_resources": ["available crews", "shelters capacity", "resources"],
    "create_plan": ["create a plan", "save response plan"],
    "assign_crew": ["assign crew", "move a boat to another place"],
    "check_plan": ["check the plan", "plan conflicts"],
    "suggest_repairs": ["repair options", "fix the plan", "suggest repairs"],
    "apply_repair": ["apply repair", "repair the plan"],
    "compare_plans": ["compare plans", "plans side by side"],
    "choose_plan": ["choose a plan", "which plan counts"],
    "submit_plan": ["submit plan", "approval", "release the plan"],
}


def test_each_tool_is_found_when_it_is_needed(desk, flood):
    assert set(PHRASES) == set(stage.PACK_OF)
    quake = desk("agent", "create_incident", place="Nepal", date="2015-04-25", goal="Look first where it is worst")[1]
    assert desk("agent", "rank_quake_areas", incident_id=quake["incident_id"], base_revision=1)[0]
    flood.step("rank_flood_places"), flood.step("create_plan", name="First", actions=FIRST)
    flood.step("advance_clock", role="coordinator"), flood.step("apply_repair", option="no-place-left-out")
    missed = []
    for name, phrases in PHRASES.items():
        where = quake["incident_id"] if stage.PACK_OF[name] == "Earthquake evidence" else flood.id
        missed += [(name, p, got) for p in phrases if name not in (got := find(desk, p, where)[0])]
    assert not missed


# ---------- what the other refusals say ----------
def test_refusals_say_what_to_do(desk, flood):
    for proxy in (False, True):
        assert (
            desk("agent", "assign_boat", proxy=proxy)[1]
            == 'UNKNOWN_TOOL: There is no tool named assign_boat. Nothing was changed. Call search_tools with a few words, such as "assign crew".'
        )
        assert (
            desk("agent", "rank_flood_places", proxy=proxy, incident_id=flood.id, base_revision=9)[1]
            == "CHANGED_MEANWHILE: The incident is at revision 1; you sent revision 9. Nothing was saved. Call read_incident, look at what changed, then try again."
        )
        text = desk("agent", "rank_flood_places", proxy=proxy, incident_id=flood.id)[1]
        assert text.startswith('BAD_ARGUMENTS: rank_flood_places: "base_revision" is missing. Nothing was changed. Example: {')
        assert desk("agent", "read_incident", proxy=proxy, incident_id="../../etc/passwd")[1].startswith("NO_INCIDENT: ")
        assert desk("agent", "create_incident", proxy=proxy, place="Chennai", date="2015-12-01", goal="x")[1].startswith(
            "NO_SCENARIO: There is no exercise for Chennai, 2015-12-01."
        )
    assert desk("agent", "open_dashboard", proxy=True, incident_id=flood.id, headline="x", panels=["places"])[1].startswith(
        "CALL_DIRECTLY: "
    )


def shown(desk, flood):
    return desk("coordinator", "read_incident", incident_id=flood.id)[1]


def decide(desk, flood, r, decision="approve"):
    return desk("coordinator", "decide", incident_id=flood.id, request_id=r["id"], fingerprint_shown=r["fingerprint"], decision=decision)


@pytest.fixture
def submitted(flood):
    flood.step("rank_flood_places"), flood.step("create_plan", name="First", actions=FIRST)
    flood.step("submit_plan", reason="Everyone is moved")
    return flood


def test_only_the_shown_version_can_be_approved_and_only_once(desk, submitted):
    first = shown(desk, submitted)["request"]
    submitted.step("assign_crew", plan="1", crew="boat-2", place=None)
    assert shown(desk, submitted)["request"]["up_to_date"] is False
    ok, text = decide(desk, submitted, first)
    assert not ok and text.startswith("CHANGED_SINCE_SHOWN: ")
    submitted.step("submit_plan", reason="Again")
    assert decide(desk, submitted, first)[1].startswith("ALREADY_DECIDED: ")  # the old one was replaced
    second = shown(desk, submitted)["request"]
    assert decide(desk, submitted, second)[0]
    after = desk.files()
    ok, text = decide(desk, submitted, second)
    assert not ok and text.startswith("ALREADY_DECIDED: ") and desk.files() == after


def test_the_browser_must_send_what_it_showed(desk, submitted):
    before, r = desk.files(), shown(desk, submitted)["request"]
    assert decide(desk, submitted, r | {"fingerprint": "0" * 64})[1].startswith("CHANGED_SINCE_SHOWN: ")
    assert decide(desk, submitted, r | {"id": "r-00000000"})[1].startswith("ALREADY_DECIDED: ")
    assert desk.files() == before


@pytest.mark.parametrize("later", ["assign_crew", "advance_clock"])
def test_an_approval_stops_counting_when_something_changes(desk, submitted, later):
    assert decide(desk, submitted, shown(desk, submitted)["request"])[0]
    now = shown(desk, submitted)
    assert now["released"]["plan"] == "1" and now["released"]["up_to_date"] is True
    submitted.now["revision"] = now["revision"]
    if later == "assign_crew":
        submitted.step("assign_crew", plan="1", crew="boat-2", place=None)
    else:
        submitted.step("advance_clock", role="coordinator")
    now = shown(desk, submitted)
    assert now["released"]["up_to_date"] is False and now["request"]["up_to_date"] is False


def test_declining_releases_nothing(desk, submitted):
    assert decide(desk, submitted, shown(desk, submitted)["request"], "decline")[0]
    now = shown(desk, submitted)
    assert now["request"]["status"] == "declined" and now["released"] is None and len(now["plans"]) == 1


def test_a_deletion_covers_only_what_was_shown(desk, submitted):
    submitted.step("delete_incident", reason="Opened by mistake")
    first = shown(desk, submitted)["request"]
    submitted.step("create_plan", name="Second", actions=FIRST[:1])  # not the chosen plan, but it would be lost too
    before = desk.files()
    assert decide(desk, submitted, first)[1].startswith("CHANGED_SINCE_SHOWN: ") and desk.files() == before
    submitted.step("delete_incident", reason="Opened by mistake")
    assert decide(desk, submitted, shown(desk, submitted)["request"])[0]
    assert f"{submitted.id}.json" in before and f"{submitted.id}.json" not in desk.files()


def test_a_field_report_survives_a_new_ranking(desk, flood):
    flood.step("rank_flood_places")
    place = shown(desk, flood)["gaps"][0]["place"]
    flood.step("record_field_report", place=place, report="Water in the streets")
    flood.step("rank_flood_places")
    assert shown(desk, flood)["gaps"][0]["report"]["text"] == "Water in the streets"


def test_a_shortfall_cannot_be_misread(desk, flood):
    """The AI once read "598 of 600" as people left behind."""
    flood.step("rank_flood_places"), flood.step("create_plan", name="First", actions=FIRST)
    flood.step("advance_clock", role="coordinator")
    options = {o["option"]: o["left_behind"] for o in desk("agent", "suggest_repairs", incident_id=flood.id)[1]["options"]}
    assert options["most-people"] == ["aluva: 546 of 800 moved, 254 left behind", "kottayam: 0 of 150 moved, 150 left behind"]
