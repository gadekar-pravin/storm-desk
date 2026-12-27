"""Gate of step 2: the whole story without a page and without an LLM, and the planning numbers of the spec."""

import json
import random
from itertools import product

import pytest
from conftest import FIRST

import evidence
import planning

KERALA = "kerala-2018"
# Written down by hand from section 2 of the spec, and calculated once with another method (all cuts, with numpy).
NEED = {
    "2018-08-14": {"aluva": 400, "chalakudy": 300, "chengannur": 0, "idukki": 0, "kottayam": 0},
    "2018-08-15": {"aluva": 800, "chalakudy": 600, "chengannur": 300, "idukki": 240, "kottayam": 150},
}
CAN = {
    "boat-1": {"aluva": 546, "chalakudy": 502, "chengannur": 419, "idukki": 419, "kottayam": 491},
    "boat-2": {"aluva": 546, "chalakudy": 502, "chengannur": 419, "idukki": 419, "kottayam": 491},
    "boat-3": {"aluva": 487, "chalakudy": 532, "chengannur": 269, "idukki": 337, "kottayam": 343},
    "boat-4": {"aluva": 274, "chalakudy": 227, "chengannur": 488, "idukki": 334, "kottayam": 416},
    "reserve": {"aluva": 72, "chalakudy": 116, "chengannur": 0, "idukki": 0, "kottayam": 0},
}
BEDS = {"aluva": 500, "kochi": 700, "thrissur": 600, "kottayam": 500}
HARD = {
    "most-people": (1686, ["aluva: 546 of 800 moved, 254 left behind", "kottayam: 0 of 150 moved, 150 left behind"]),
    "no-place-left-out": (1352, ["aluva: 546 of 800 moved, 254 left behind", "chalakudy: 116 of 600 moved, 484 left behind"]),
    "finish-places": (1290, ["aluva: 0 of 800 moved, 800 left behind"]),
}


def on(clock, crews=()):
    """An incident on that day, with a chosen plan that sends these crews."""
    seen = {"clock": clock, "flow": evidence.sources.get("flow", KERALA, evidence.SCENARIOS[KERALA], clock)}
    i = {"scenario": KERALA, "clock": clock, "places": evidence.flood_places(KERALA, seen)[0], "plans": [], "chosen_plan": "1"}
    tasks = [{"crew": c, "place": p} for c, p in crews]
    i["plans"] = [{"id": "1", "evidence_clock": clock, "actions": planning.fill(i, tasks)}]
    return i


@pytest.fixture(autouse=True)
def recorded(monkeypatch):
    monkeypatch.setenv("DESK_SOURCES", "recorded")


def valid(actions, clock):
    """The rules of the exercise, checked without planning.py."""
    assert len({a["crew"] for a in actions}) == len(actions)
    assert all(0 < a["people"] <= CAN[a["crew"]][a["place"]] for a in actions)
    for p, n in NEED[clock].items():
        assert sum(a["people"] for a in actions if a["place"] == p) <= n
    for s, n in BEDS.items():
        assert sum(a["people"] for a in actions if a["shelter"] == s) <= n
    assert clock == "2018-08-14" or "aluva" not in {a["shelter"] for a in actions}


# ---------- the numbers ----------
def test_what_each_crew_can_move():
    assert planning.capacity(KERALA) == CAN


def test_the_first_day_is_easy_and_the_second_is_hard():
    def ways(clock):
        need = {p: n for p, n in NEED[clock].items() if n}
        beds = {s: n for s, n in BEDS.items() if clock == "2018-08-14" or s != "aluva"}
        every, good = 0, 0
        for where in product([None, *need], repeat=5):
            every += 1
            some = [(p, CAN[c][p]) for c, p in zip(CAN, where, strict=True) if p]
            if all(sum(n for q, n in some if q == p) >= need[p] for p in need) and sum(beds.values()) >= sum(need.values()):
                good += any(
                    planning.most([(p, n, s) for (p, n), s in zip(some, shelters, strict=True)], need, beds) == sum(need.values())
                    for shelters in product(beds, repeat=len(some))
                )
        return every, good

    assert ways("2018-08-14") == (243, 115)
    assert ways("2018-08-15") == (7776, 0)


@pytest.mark.parametrize("crews", [(), (("boat-1", "aluva"), ("boat-2", "chalakudy")), tuple((c, "kottayam") for c in CAN)])
def test_the_three_options_are_real_plans(crews):
    i = on("2018-08-15", crews)
    options, top = planning.options(i)
    assert top == 1700 and [o["option"] for o in options] == list(HARD)
    for o in options:
        valid(o["actions"], "2018-08-15")
        plan = planning.check({"id": "2", "evidence_clock": i["clock"], "actions": o["actions"]}, i)
        assert (sum(a["people"] for a in o["actions"]), plan["shortfalls"], plan["conflicts"], plan["idle"]) == (*HARD[o["option"]], [], [])


def test_when_everything_is_possible_there_is_one_option():
    i = on("2018-08-14", [("boat-4", "aluva")])
    options, top = planning.options(i)
    assert top == 700 and [o["option"] for o in options] == ["most-people"]
    valid(options[0]["actions"], "2018-08-14")
    assert sum(a["people"] for a in options[0]["actions"]) == 700


def test_the_two_ways_to_count_the_most_people_agree():
    """The smallest cut (most) and filling one crew after the other (split) are different methods."""
    rng = random.Random(4)  # noqa: S311, not a secret
    for _ in range(400):
        need, beds = {p: rng.randint(1, 60) for p in "ABC"}, {s: rng.randint(1, 60) for s in "xyz"}
        crews = [(rng.choice("ABC"), rng.randint(1, 50), rng.choice("xyz")) for _ in range(5)]
        people = planning.split(crews, need, beds)
        assert sum(people) == planning.most(crews, need, beds)
        assert all(0 <= n <= can for n, (_, can, _) in zip(people, crews, strict=True))
        assert all(sum(n for n, c in zip(people, crews, strict=True) if c[0] == p) <= need[p] for p in need)
        assert all(sum(n for n, c in zip(people, crews, strict=True) if c[2] == s) <= beds[s] for s in beds)


def test_the_order_of_the_tasks_does_not_matter():
    i = on("2018-08-15")
    tasks = [{"crew": c, "place": "aluva"} for c in CAN]
    assert planning.fill(i, tasks) == planning.fill(i, tasks[::-1])


def test_every_conflict_is_named():
    i = on("2018-08-15")
    task = lambda crew, shelter, people: {"crew": crew, "place": "aluva", "shelter": shelter, "people": people}
    check = lambda *actions, clock="2018-08-15": planning.check({"id": "1", "evidence_clock": clock, "actions": list(actions)}, i)[
        "conflicts"
    ]
    assert check(task("boat-1", "kochi", 500)) == []
    assert check(task("boat-1", "kochi", 500), clock="2018-08-14") == ["it uses evidence from 14 August"]
    assert check(task("boat-1", "aluva", 500)) == ["the shelter in aluva is in an Extreme area"]
    assert check(task("boat-1", "kochi", 400), task("boat-2", "kochi", 400)) == ["the shelter in kochi has 700 beds for 800 people"]
    assert check(task("boat-1", "kochi", 400), task("boat-1", "thrissur", 400)) == ["boat-1 has more than one task"]
    assert check() == ["it moves nobody"]
    assert check(task("boat-4", "kochi", 300)) == ["boat-4 can move 274 people from aluva, not 300"]
    assert check(task("boat-1", "kochi", 500), task("boat-2", "thrissur", 400)) == [
        "it moves 900 people from aluva, but only 800 have to move"
    ]


# ---------- the story ----------
def seen(desk, flood):
    return desk("coordinator", "read_incident", incident_id=flood.id)[1]


def decide(desk, flood, decision="approve", **more):
    r = seen(desk, flood)["request"]
    ok, answer = desk(
        "coordinator", "decide", incident_id=flood.id, request_id=r["id"], fingerprint_shown=r["fingerprint"], decision=decision, **more
    )
    if ok:
        flood.now["revision"] = answer["revision"]
    return ok, answer


def test_the_whole_story(desk, flood):
    # 14 August: a plan that helps everyone, approved
    flood.step("rank_flood_places")
    resources = desk("agent", "list_resources", incident_id=flood.id)[1]
    assert resources["crews"][0] == {"crew": "boat-1", "home": "kochi", "people_per_day": {"aluva": 546, "chalakudy": 502}}
    assert {s["shelter"]: (s["beds"], s["safe"]) for s in resources["shelters"]} == {s: (n, True) for s, n in BEDS.items()}
    first = flood.step("create_plan", name="First response", actions=FIRST)["plan"]
    assert first["actions"] == [
        {"crew": "boat-1", "place": "aluva", "shelter": "aluva", "people": 400},
        {"crew": "boat-2", "place": "chalakudy", "shelter": "thrissur", "people": 300},
    ]
    assert first["conflicts"] == first["shortfalls"] == []
    waiting = flood.step("submit_plan", reason="Everyone is moved")
    assert waiting["approving_accepts"]["shortfalls"] == [] and waiting["approving_accepts"]["gaps"][0]["place"] == "alappuzha"
    assert decide(desk, flood)[0] and seen(desk, flood)["released"]["up_to_date"]

    # 15 August: one call, and the approval stops counting
    flood.step("advance_clock", role="coordinator")
    now = seen(desk, flood)
    assert {p["id"]: p["to_move"] for p in now["places"]} == NEED["2018-08-15"] and not now["released"]["up_to_date"]
    assert now["plans"][0]["actions"] == first["actions"]
    assert now["plans"][0]["conflicts"] == ["it uses evidence from 14 August", "the shelter in aluva is in an Extreme area"]
    assert not {s["shelter"]: s["safe"] for s in desk("agent", "list_resources", incident_id=flood.id)[1]["shelters"]}["aluva"]

    # three ways to repair it, and each leaves someone behind
    offered = desk("agent", "suggest_repairs", incident_id=flood.id)[1]
    assert offered["most_people_any_plan_can_move"] == 1700 and offered["revision"] == flood.now["revision"]
    assert offered["note"] == (
        "No option helps everyone. Explain the choice; the user decides. A plan that moves 1700 people exists, but it leaves more places out. "
        "That is why 'Move the most people' stops at 1686. Not covered, because it cannot be judged: alappuzha."
    )
    assert {o["option"]: (o["people_moved"], o["left_behind"]) for o in offered["options"]} == HARD
    for key in HARD:  # asked again each time: of equally good plans, the one closest to the chosen plan is offered
        o = next(o for o in desk("agent", "suggest_repairs", incident_id=flood.id)[1]["options"] if o["option"] == key)
        plan = flood.step("apply_repair", option=key)["plan"]
        assert plan["actions"] == o["actions"] and plan["conflicts"] == [] and plan["shortfalls"] == o["left_behind"]
    now = seen(desk, flood)
    assert now["chosen_plan"] == "4" and now["plans"][0]["actions"] == first["actions"]

    # compared, chosen, declined, submitted again, approved
    side = desk("agent", "compare_plans", incident_id=flood.id, plans=["2", "3", "4"])[1]["plans"]
    assert [p["people_moved"] for p in side] == [1686, 1352, 1290] and side[1]["moved_by_place"]["chalakudy"] == 116
    flood.step("choose_plan", plan="3")
    assert flood.step("submit_plan", reason="No place is left out")["approving_accepts"]["shortfalls"] == HARD["no-place-left-out"][1]
    assert decide(desk, flood, "decline", reason="Too few from Chalakudy")[0]
    now = seen(desk, flood)
    assert (now["request"]["status"], now["request"]["answer"]) == ("declined", "Too few from Chalakudy") and not now["released"][
        "up_to_date"
    ]
    flood.step("choose_plan", plan="2"), flood.step("submit_plan", reason="Most people")
    assert decide(desk, flood)[0]
    now = seen(desk, flood)
    assert now["released"]["plan"] == "2" and now["released"]["up_to_date"]
    before = desk.files()
    ok, text = desk("coordinator", "advance_clock", incident_id=flood.id, base_revision=flood.now["revision"])
    assert not ok and text == (
        "END_OF_EXERCISE: This exercise ends on 15 August 2018. The clock did not move. Work with the current evidence."
    )
    assert desk.files() == before


@pytest.mark.parametrize("repair", [True, False])
@pytest.mark.parametrize(
    "state",
    ["empty plan", "half a plan", "next day", "next day, crew changed", "declined, next day", "approved, next day", "waiting, next day"],
)
def test_there_is_always_a_way_to_an_approval(desk, flood, state, repair):
    flood.step("rank_flood_places"), flood.step("create_plan", name="First", actions=FIRST)
    if state == "empty plan":
        flood.step("assign_crew", plan="1", crew="boat-1", place=None), flood.step("assign_crew", plan="1", crew="boat-2", place=None)
        assert seen(desk, flood)["plans"][0]["conflicts"] == ["it moves nobody"]
    if state == "half a plan":
        flood.step("assign_crew", plan="1", crew="boat-2", place=None)
    if state.split(",")[0] in ("declined", "approved", "waiting"):
        flood.step("submit_plan", reason="x")
        if not state.startswith("waiting"):
            assert decide(desk, flood, "decline" if state.startswith("declined") else "approve")[0]
        assert seen(desk, flood)["request"]["status"] == state.split(",")[0]
    if "next day" in state:
        flood.step("advance_clock", role="coordinator")
    if state == "next day, crew changed":
        plan = flood.step("assign_crew", plan="1", crew="boat-2", place="chengannur")["plan"]
        assert plan["conflicts"] == ["the shelter in aluva is in an Extreme area"]  # the numbers are new; boat-1 keeps its shelter
        assert flood.step("assign_crew", plan="1", crew="boat-1", place="aluva")["plan"]["conflicts"] == []
    if state == "waiting, next day":
        assert decide(desk, flood)[1].startswith("CHANGED_SINCE_SHOWN: ")
    if repair:
        flood.step("apply_repair", option="most-people")
    else:
        plan = flood.step("create_plan", name="By hand", actions=[{"crew": "boat-3", "place": "aluva"}])["plan"]
        flood.step("choose_plan", plan=plan["id"])
    flood.step("submit_plan", reason="Again")
    assert decide(desk, flood)[0] and seen(desk, flood)["released"]["up_to_date"]


def test_an_unsafe_shelter_is_refused(desk, flood):
    flood.step("rank_flood_places"), flood.step("create_plan", name="First", actions=FIRST), flood.step("advance_clock", role="coordinator")
    before, now = desk.files(), {"incident_id": flood.id, "base_revision": flood.now["revision"]}
    for name, args in (
        ("create_plan", {"name": "x", "actions": [{"crew": "boat-1", "place": "aluva", "shelter": "aluva"}]}),
        ("assign_crew", {"plan": "1", "crew": "boat-1", "place": "aluva", "shelter": "aluva"}),
    ):
        assert desk("agent", name, **now, **args) == (
            False,
            "SHELTER_UNSAFE: The shelter in Aluva is in an Extreme area on 15 August. Nothing was saved. "
            "Choose Kochi, Thrissur or Kottayam, or leave the shelter out.",
        )
    assert desk.files() == before


def test_an_option_that_is_not_offered_changes_nothing(desk, flood):
    flood.step("rank_flood_places"), flood.step("create_plan", name="Half", actions=FIRST[:1])
    before = desk.files()
    ok, text = desk("agent", "apply_repair", incident_id=flood.id, base_revision=flood.now["revision"], option="finish-places")
    offered = desk("agent", "suggest_repairs", incident_id=flood.id)[1]
    assert offered["note"] == (
        "The first option moves everyone who has to be moved from the ranked places. Not covered, because it cannot be judged: alappuzha."
    )
    assert not ok and text.startswith("NO_OPTION: ") and text.endswith("Use one of: most-people.") and desk.files() == before


def test_a_new_goal_needs_a_new_approval(desk, flood):
    flood.step("rank_flood_places"), flood.step("create_plan", name="First", actions=FIRST), flood.step("submit_plan", reason="x")
    flood.step("update_incident", goal="Leave no place out")
    assert not seen(desk, flood)["request"]["up_to_date"] and decide(desk, flood)[1].startswith("CHANGED_SINCE_SHOWN: ")
    flood.step("submit_plan", reason="x")
    assert decide(desk, flood)[0]
    flood.step("update_incident", goal="Reach the places in danger first")
    assert not seen(desk, flood)["released"]["up_to_date"]


def test_a_plan_from_an_older_file_is_checked_before_it_is_submitted(desk, flood):
    """The canned plans of step 1 let the reserve move 116 people from Aluva, and had no list of idle crews."""
    flood.step("rank_flood_places"), flood.step("create_plan", name="First", actions=[{"crew": "reserve", "place": "aluva"}])
    path = desk.server.data / f"{flood.id}.json"
    i = json.loads(path.read_text())
    i["plans"][0]["actions"][0]["people"] = 116
    del i["plans"][0]["idle"]
    path.write_text(json.dumps(i))
    before = desk.files()
    ok, text = desk("agent", "submit_plan", incident_id=flood.id, base_revision=flood.now["revision"], reason="x")
    assert not ok and text.startswith("HAS_CONFLICTS: Plan 1 has 1 conflict(s): reserve can move 72 people from aluva, not 116.")
    assert desk("agent", "check_plan", incident_id=flood.id, plan="1")[1]["idle"] == [] and desk.files() == before


@pytest.mark.parametrize("hazard", ["flood", "earthquake"])
def test_the_playbook_is_the_file(desk, flood, hazard):
    where = flood.id
    if hazard == "earthquake":
        where = desk("agent", "create_incident", place="Nepal", date="2015-04-25", goal="Look first where it is worst")[1]["incident_id"]
    guide = desk("agent", "read_playbook", incident_id=where)[1]["guide"]
    assert guide == (evidence.sources.HERE / "playbooks" / f"{hazard}.md").read_text() and "not official guidance" in guide
