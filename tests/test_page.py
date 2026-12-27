"""Gates 0a and 0b without a browser: what the page may do, and what it is told. The AI is a scripted stand-in."""

import asyncio
import json
import random
import re
import time
from itertools import combinations
from math import dist
from types import SimpleNamespace
from typing import get_args
from xml.etree import ElementTree

import pytest
from conftest import FIRST, ROOT  # also puts the project on the path
from fastmcp import Client
from fastmcp.exceptions import ToolError
from scripted import Scripted
from starlette.testclient import TestClient

import desk_server
import evidence
import maps
import panels
import planning
import stage
import store
import studio
from theme import DANGER


@pytest.fixture(scope="module")
def web(tmp_path_factory):
    folder = tmp_path_factory.mktemp("page")
    with TestClient(studio.create_app(folder / "incidents", folder / "logs", Scripted()), base_url="http://127.0.0.1") as client:
        client.folder = folder
        yield client


def key(web, path="/"):
    return re.search(r'"key": "([^"]+)"', web.get(path).text)[1]


def post(web, path, body, page="/", **headers):
    return web.post(path, json=body, headers={"X-Page-Key": key(web, page)} | headers)


def poll(web, seen=-1, item="", page="/"):
    return post(web, "/ui/tool", {"name": "poll_desk", "arguments": {"seen": seen, "item": item}}, page).json()["structuredContent"]


def settle(web, page="/"):
    for _ in range(100):
        news = poll(web, page=page)
        if not news["desk"]["running"]:
            return news
        time.sleep(0.05)
    raise AssertionError("the run did not end")


@pytest.fixture(scope="module")
def opened(web):
    assert post(web, "/ui/message", {"text": "Kerala, 14 August 2018"}).status_code == 200
    return settle(web)


def test_the_ai_opens_the_dashboard_on_the_page(opened):
    assert opened["main"]["type"] == "Div" and opened["desk"]["incident_id"].startswith("kerala-flood-") and opened["desk"]["revision"] == 3
    assert [s["tool"] for s in opened["desk"]["log"][0]["calls"]] == [
        "search_tools",
        "create_incident",
        "rank_flood_places",
        "create_plan",
        "open_dashboard",
    ]
    first = opened["desk"]["log"][0]["calls"][0]
    assert first["title"] == "Searched for tools: open incident" and "create_incident" in first["gist"]
    assert opened["desk"]["received"] > 3


def test_nothing_is_sent_again_without_a_change(web, opened):
    event = poll(web)["event"]
    assert poll(web, seen=event) == {"event": event}


def test_a_click_that_changes_something_reaches_every_panel(web, opened):
    before = poll(web, item="aluva")
    r = post(
        web,
        "/ui/tool",
        {
            "name": "assign_crew",
            "arguments": {
                "incident_id": before["desk"]["incident_id"],
                "base_revision": before["desk"]["revision"],
                "plan": "1",
                "crew": "boat-2",
                "place": "idukki",
            },
        },
    ).json()
    assert not r["isError"], r
    after = poll(web, seen=before["event"], item="aluva")
    assert after["event"] > before["event"] and after["desk"]["revision"] == before["desk"]["revision"] + 1
    assert "Chalakudy: 0 of 300 moved, 300 left behind" not in str(before["main"]) and "Chalakudy: 0 of 300 moved" in str(after["main"])
    assert "The plan sends Boat 1 (400)." in str(after["detail"])


def test_what_the_user_looks_at_reaches_the_ai(web, opened):
    here = poll(web)["desk"]["incident_id"]
    post(web, "/ui/context", {"text": f"The user is looking at aluva in {here}."})
    post(web, "/ui/context", {"text": "The user is looking at idukki in kerala-flood-00000000."})  # late, from an incident that is closed
    post(web, "/ui/message", {"text": "Why?"})
    said = settle(web)["desk"]["messages"][-1]["text"]
    assert f"The user is looking at aluva in {here}." in said and "idukki in kerala" not in said


def test_the_page_can_call_only_its_own_tools(web, opened):
    for name in ("delete_incident", "create_incident", "call_tool", "search_tools", "desk_home", "nonsense"):
        r = post(web, "/ui/tool", {"name": name, "arguments": {}})
        assert r.status_code == 409 and r.json()["message"] == "This page is not allowed to use this tool."


def test_the_observer_page_is_refused_by_the_server(web, opened):
    r = post(
        web,
        "/ui/tool",
        {
            "name": "assign_crew",
            "arguments": {"incident_id": opened["desk"]["incident_id"], "base_revision": 1, "plan": "1", "crew": "boat-3", "place": None},
        },
        page="/observer",
    ).json()
    assert r["isError"] and r["content"][0]["text"] == studio.PLAIN["READ_ONLY"]


def test_other_websites_cannot_use_the_page(web):
    assert web.post("/ui/message", json={"text": "hi"}).status_code == 403
    assert post(web, "/ui/message", {"text": "hi"}, Origin="https://evil.example").status_code == 403
    assert web.get("/", headers={"Host": "evil.example"}).status_code == 400
    assert "frame-ancestors 'none'" in web.get("/").headers["content-security-policy"]
    assert web.get("/app").headers["content-security-policy"].startswith("sandbox allow-scripts")


@pytest.mark.parametrize("body", [b"", b"[]", b"{", b'{"name": 3, "arguments": {}}', b'{"name": "poll_desk"}'])
def test_broken_requests_get_a_sentence(web, body):
    r = web.post("/ui/tool", content=body, headers={"X-Page-Key": key(web)})
    assert r.status_code == 400 and r.json()["message"]


def test_no_token_reaches_the_browser_or_the_log(web, opened):
    tokens = [c.transport.auth.token.get_secret_value() for c in web.app.state.clients.values()]
    assert len(set(tokens)) == 3
    seen = web.get("/").text + web.get("/observer").text + str(poll(web)) + "".join(p.read_text() for p in (web.folder / "logs").iterdir())
    assert not any(t in seen for t in tokens)


def test_each_page_gets_its_own_rights(web):
    desks, clients = web.app.state.desks, web.app.state.clients
    assert desks["coordinator"].page is clients["coordinator"] and desks["coordinator"].ai is clients["agent"]
    assert desks["observer"].page is clients["observer"] and desks["observer"].ai is clients["observer"]


def test_a_long_message_is_refused_and_not_cut(web):
    r = post(web, "/ui/message", {"text": "a" * 501})
    assert r.status_code == 409 and r.json()["message"] == "This has 501 characters. Please use at most 500."


def test_braces_in_a_text_are_only_text():
    bad = "{{{ desk.messages }}}"
    gap = {"place": "alappuzha", "why": "x", "report": {"text": bad, "by": "agent", "clock": "2018-08-14"}}
    plan = {"id": "1", "name": bad, "actions": [], "conflicts": [], "shortfalls": [], "idle": [], "evidence_clock": "2018-08-14"}
    request = {"id": "r", "kind": "release", "reason": bad, "status": "waiting", "fingerprint": "f", "up_to_date": True}
    incident = {"id": "x", "hazard": "flood", "scenario": "kerala-2018", "title": bad, "goal": bad, "clock": "2018-08-14", "revision": 1}
    incident |= {"places": [], "gaps": [gap], "plans": [plan], "chosen_plan": "1", "request": request, "released": None}
    incident["evidence"] = {"clock": "2018-08-14"}
    seen = str(panels.main_area(incident, bad, ["plan", "gaps"], False).to_json())
    assert seen.count("{ {") >= 6 and "desk.messages }}" in seen and "{{ desk.messages" not in seen


def click(web, name, **args):
    now = poll(web)["desk"]
    given = {"incident_id": now["incident_id"], "base_revision": now["revision"]} | args
    r = post(web, "/ui/tool", {"name": name, "arguments": given}).json()
    assert not r["isError"], r
    return str(poll(web)["main"])


def buttons(view, found=None):
    """Every button of a view, by its label."""
    found = {} if found is None else found
    if isinstance(view, dict):
        if view.get("type") == "Button":
            found["Next day" if "Next day" in view["label"] else view["label"]] = view
        for v in view.values():
            buttons(v, found)
    elif isinstance(view, list):
        for v in view:
            buttons(v, found)
    return found


def press(web, label):
    """What the browser does: send exactly what stands in the button. Returns the new buttons and the new text."""
    action = buttons(poll(web)["main"])[label]["onClick"]
    action = next(a for a in (action if isinstance(action, list) else [action]) if a["action"] == "toolCall")
    args = {k: "Too few from Chalakudy" if v == "{{ reason }}" else v for k, v in action["arguments"].items()}
    r = post(web, "/ui/tool", {"name": action["tool"], "arguments": args}).json()
    assert not r["isError"], r
    news = poll(web)
    return buttons(news["main"]), str(news["main"])


def test_the_buttons_carry_a_plan_to_its_approval_and_on_to_the_next_day(web, opened):
    now, text = press(web, "Submit for approval")
    assert "Two places are above" not in text and "Plan 1 is waiting for approval" in text  # the old headline went with the old state
    assert "Waiting for approval" in text and "Alappuzha cannot be judged" in text and "Submit for approval" not in now
    now, text = press(web, "Decline")
    assert "Declined" in text and "Approve" not in now
    press(web, "Submit for approval")
    now, text = press(web, "Approve")
    assert "'Approved'" in text and not {"Approve", "Decline", "Submit for approval"} & set(now)
    now, text = press(web, "Next day")
    assert "Two places are above" not in text and "15 August: 5 places are High or worse. Plan 1 has 2 conflicts" in text
    assert "It uses evidence from 14 August" in text and "'Approved'" not in text and not {"Next day", "Submit for approval"} & set(now)


def test_the_observer_sees_no_decision_buttons(desk, flood):
    flood.step("rank_flood_places"), flood.step("create_plan", name="First", actions=FIRST), flood.step("submit_plan", reason="x")
    view = {r: desk(r, "open_dashboard", incident_id=flood.id, headline="x", panels=PANELS)[1]["view"] for r in ("coordinator", "observer")}
    PLACES = {"Aluva", "Chalakudy", "Chengannur", "Idukki", "Kottayam", "Alappuzha"}
    assert {"Approve", "Decline", "Next day"} <= set(buttons(view["coordinator"]))
    assert "Only the coordinator can decide." in str(view["observer"]) and set(buttons(view["observer"])) == PLACES | {
        "What is known nearby",
        "View",
        "Back to 100%",
    }


def test_stop_ends_the_run_and_the_next_one_works(web, opened):
    post(web, "/ui/message", {"text": "later, please"})
    assert poll(web)["desk"]["running"]
    post(web, "/ui/tool", {"name": "stop_run", "arguments": {}})
    assert settle(web)["desk"]["messages"][-1]["text"].startswith("You stopped this.")
    post(web, "/ui/message", {"text": "Still there?"})
    assert "I was told: Still there?" in settle(web)["desk"]["messages"][-1]["text"]


def test_stopping_in_the_middle_of_a_tool_call_leaves_the_connection_usable(server, flood):
    flood.step("rank_flood_places"), flood.step("create_plan", name="First", actions=FIRST)
    flood.step("advance_clock", role="coordinator")

    async def go():
        async with Client(server.url, auth=server.tokens["agent"]) as c:
            stopped = 0
            for wait in (0.002, 0.005, 0.01, 0.02):
                call = asyncio.create_task(c.call_tool("suggest_repairs", {"incident_id": flood.id}))
                await asyncio.sleep(wait)
                stopped += call.cancel()  # False when the answer was faster
                await asyncio.wait([call])
                assert not (await c.call_tool("read_incident", {"incident_id": flood.id})).is_error
            assert stopped

    asyncio.run(go())


def test_work_without_a_dashboard_is_shown_anyway_and_remembered(web, opened):
    post(web, "/ui/message", {"text": "silent"})
    news = settle(web)
    made = news["desk"]["incident_id"]
    assert made != opened["desk"]["incident_id"] and "This is what has been saved so far" in str(poll(web)["main"])
    post(web, "/ui/message", {"text": "Which one?"})
    assert f"The open incident is {made}." in settle(web)["desk"]["messages"][-1]["text"]


PANELS = ["numbers", "chart", "places", "plan", "repair", "gaps"]


def test_every_panel_can_be_drawn_in_every_state(desk, flood):
    """For both hazards and both kinds of reader."""
    quake = desk("agent", "create_incident", place="Nepal", date="2015-04-25", goal="Look first where it is worst")[1]["incident_id"]

    def draw(incident_id):
        for role in ("coordinator", "observer"):
            for panels_ in ([p] for p in PANELS):
                assert desk(role, "open_dashboard", incident_id=incident_id, headline="x", panels=panels_)[0]
            ok, seen = desk(role, "open_dashboard", incident_id=incident_id, headline="x", panels=PANELS)
            assert ok, seen
        return str(seen["view"])

    assert "nothing is judged" in draw(quake) and "nothing is judged" in draw(flood.id)
    assert desk("agent", "rank_quake_areas", incident_id=quake, base_revision=1)[0]
    text = draw(quake)
    assert "no figure" in text and "calculated after the incident" in text and "Simulated" not in text
    flood.step("rank_flood_places")
    text = draw(flood.id)
    assert "No plan is saved yet" in text and "Alappuzha cannot be judged" in text and "recorded copy from" in text
    flood.step("create_plan", name="First", actions=FIRST)
    assert "700 of 700" in draw(flood.id)
    flood.step("submit_plan", reason="x"), draw(flood.id)
    short = str(desk("coordinator", "open_dashboard", incident_id=flood.id, headline="x", panels=["numbers"])[1]["view"])
    assert "Alappuzha cannot be judged" in short and "'Boat 1'" in short and "'percent': 106" in short  # also when the AI leaves them out
    flood.step("assign_crew", plan="1", crew="boat-2", place=None)
    assert "it can no longer be approved" in draw(flood.id)
    flood.step("delete_incident", reason="x")
    text = draw(flood.id)
    assert "This cannot be undone" in text and "Also lost: plan 1, First" in text and flood.id in text
    flood.step("advance_clock", role="coordinator"), draw(flood.id)
    flood.step("apply_repair", option="finish-places")
    text = draw(flood.id)
    assert "Aluva: 0 of 800 moved, 800 left behind." in text and "1,290 of 2,090" in text


def every(view, kind):
    """Every part of one type, in the order of the page."""
    if isinstance(view, list):
        return [x for v in view for x in every(v, kind)]
    if not isinstance(view, dict):
        return []
    return [view] * (view.get("type") == kind) + [x for v in view.values() for x in every(v, kind)]


def shown(desk, role, incident_id, *panels_):
    return desk(role, "open_dashboard", incident_id=incident_id, headline="x", panels=list(panels_))[1]["view"]


@pytest.fixture
def broken(flood):
    """15 August with the plan of 14 August."""
    flood.step("rank_flood_places"), flood.step("create_plan", name="First", actions=FIRST), flood.step("advance_clock", role="coordinator")
    return flood


def test_a_broken_plan_brings_its_repairs_and_each_button_saves_what_was_previewed(desk, broken):
    """The AI asked for the numbers only."""
    view = shown(desk, "coordinator", broken.id, "numbers")
    group, (maps_, details) = every(view, "RadioGroup")[0], every(view, "Pages")
    assert group["name"] == maps_["name"] == details["name"] == panels.own("pick", broken.id, 4)  # one click switches all of them
    assert group["value"] == maps_["value"] == details["value"] == "most-people"
    pages = every(details, "Page")
    assert [p["value"] for p in pages] == ["most-people", "no-place-left-out", "finish-places"]
    said = [
        "Move the most people\nMoves 1,686 of 2,090. Leaves 254 in Aluva and all 150 in Kottayam.",
        "Leave no place out\nMoves 1,352 of 2,090. Leaves 484 in Chalakudy and 254 in Aluva.",
        "Finish as many places as possible\nMoves 1,290 of 2,090. Leaves all 800 in Aluva.",
    ]
    assert [(r["option"], r["label"]) for r in every(group, "Radio")] == [(p["value"], s) for p, s in zip(pages, said, strict=True)]
    for page, drawn, moved in zip(pages, every(maps_, "Page"), (1686, 1352, 1290), strict=True):
        assert "Preview, not saved" in str(page) and drawn["value"] == page["value"]
        assert buttons(page)["Use this repair"]["onClick"]["arguments"]["option"] == page["value"]
        svg = every(drawn, "Svg")[0]["content"]
        told = [(int(a), int(b)) for a, b in re.findall(r"(\d+) of (\d+) moved", svg)]
        assert sum(a for a, _ in told) == moved and sum(b for _, b in told) == 2090
        assert [int(n) for n in re.findall(r">(\d+) left behind<", svg)] == [b - a for a, b in told if a < b]
    sent = buttons(pages[1])["Use this repair"]["onClick"]
    ok, saved = desk("coordinator", sent["tool"], **sent["arguments"])
    assert ok and saved["plan"]["name"] == "Leave no place out" and sum(a["people"] for a in saved["plan"]["actions"]) == 1352
    for a in saved["plan"]["actions"]:
        assert f"{a['people']} people to the shelter in {a['shelter'].capitalize()}" in str(pages[1])
    after = shown(desk, "coordinator", broken.id, "numbers")
    assert "Ways to repair" not in str(after)  # nothing is broken any more, and the AI did not ask for it
    again = shown(desk, "coordinator", broken.id, "repair")
    assert {x["value"] for kind in ("RadioGroup", "Pages") for x in every(again, kind)} == {
        "no-place-left-out"
    }  # what was saved stays selected
    now = [p for p in every(again, "Page") if p["value"] == "no-place-left-out"]
    assert "This is the saved plan." in str(now[0]) and "This is the current plan" in str(now[1])
    assert "Submit for approval" in buttons(now[1]) and "Use this repair" not in buttons(now[1])
    assert "Use this repair" not in buttons(shown(desk, "observer", broken.id, "repair"))


def test_the_map_shows_the_plan_that_is_saved(desk, flood):
    """Drawn as data and never as something that runs: the renderer cleans it too, but nothing should be left for it to do."""

    def svg():
        return every(shown(desk, "observer", flood.id, "places"), "Svg")[0]["content"]

    flood.step("rank_flood_places")
    before = svg()
    assert ">400 to move<" in before and "left behind" not in before and "<path d=" in before
    assert ">Alappuzha<" in before and ">cannot be judged<" in before and "stroke-dasharray" in before
    flood.step("create_plan", name="<script>x</script>", actions=FIRST)
    assert "all moved" in svg() and "script" not in svg() and "to move" not in svg()
    assert ElementTree.fromstring(svg()).tag == "svg"  # noqa: S314 (our own drawing)
    flood.step("advance_clock", role="coordinator")
    assert ">254 left behind<" in svg() and svg().count("l14 14") == 1  # the first repair; only the shelter in Aluva is crossed out
    assert "Preview of the selected repair. Not saved." in str(shown(desk, "observer", flood.id, "places"))


def test_every_colour_and_typeface_comes_from_the_theme(desk, broken):
    """A chart without its own colour would get one that the renderer picks."""
    for file in ("panels.py", "maps.py", "studio.py"):
        code = (ROOT / file).read_text(encoding="utf-8")
        assert not re.findall(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b|(?:bg|text|border|fill|stroke)-[a-z]+-\d{2,3}\b", code), file
        assert not re.findall(r"font-family|sans-serif", code), file
    broken.step("apply_repair", option="most-people")
    views = [shown(desk, "coordinator", broken.id, "chart", "places", "plan", "repair")]
    views += [desk("coordinator", "show_panel", incident_id=broken.id, kind="place", item=x)[1]["view"] for x in ("aluva", "alappuzha")]
    for chart in (c for v in views for kind in ("LineChart", "BarChart") for c in every(v, kind)):
        assert all(s.get("color") for s in chart["series"]), chart["ariaLabel"]


def test_each_crew_has_one_colour_on_the_map_and_in_its_list(desk, broken):
    view = shown(desk, "coordinator", broken.id, "repair")
    swatch = {}
    for row in every(view, "TableRow"):
        for svg, text in zip(every(row, "Svg"), every(row, "Text"), strict=False):
            swatch.setdefault(text["content"], set()).add(re.search(r'stroke="(#\w+)"', svg["content"])[1])
    assert set(swatch) == {"Boat 1", "Boat 2", "Boat 3", "Boat 4", "Reserve"} and all(len(c) == 1 for c in swatch.values())
    colours = {crew: min(c) for crew, c in swatch.items()}
    assert len(set(colours.values())) == 5 and DANGER not in colours.values()
    for svg in (x["content"] for x in every(view, "Svg") if "Map." in x["content"]):
        tags = re.findall(r'stroke="(#\w+)" stroke-width="2"/><text[^>]*>([\w ]+): (\d+)<', svg)
        assert {crew: colour for colour, crew, _ in tags} == colours
        assert sum(int(n) for *_, n in tags) == sum(int(n) for n in re.findall(r"(\d+) of \d+ moved", svg))


def faults(svg):
    """What is wrong in a drawing: a line across a place or shelter that it does not belong to, or a tag over one of them or over another tag."""
    circles = [tuple(map(float, c)) for c in re.findall(r'<circle cx="([\d.]+)" cy="([\d.]+)" r="([\d.]+)"', svg)]
    squares = [(float(x) + 7, float(y) + 7, 7.0) for x, y in re.findall(r'<rect x="([\d.]+)" y="([\d.]+)" width="14"', svg)]
    paths = re.findall(r'd="M([\d.]+) ([\d.]+) Q(-?[\d.]+) (-?[\d.]+) ([\d.]+) ([\d.]+)" stroke="#\w+" stroke-width="([\d.]+)"', svg)
    points = [tuple(map(float, p)) for p in re.findall(r'<path d="M([\d.]+) ([\d.]+) L[\d. ]+ L[\d. ]+ Z" fill="#\w+"/>', svg)]
    tags = [tuple(map(float, b)) for b in re.findall(r'<rect x="(-?[\d.]+)" y="(-?[\d.]+)" width="([\d.]+)" height="20"', svg)]
    found = (
        []
        if len(squares) == 4 and len(set(paths)) == len(paths) == len(tags) == len(points)
        else [(len(squares), len(paths), len(tags), len(points))]
    )
    for path, point in zip(paths, points, strict=False):
        ax, ay, mx, my, bx, by, wide = map(float, path)
        goal = min(squares, key=lambda s: dist(s, (*point, 7.0)))
        found += [("arrow", point, goal)] * (not 8 < dist(goal, (*point, 7.0)) < 13.5)
        others = [s for s in circles + squares if s[:2] != (ax, ay) and s != goal]
        for t in (n / 100 for n in range(101)):
            x, y = ((1 - t) ** 2 * a + 2 * t * (1 - t) * m + t**2 * b for a, m, b in ((ax, mx, bx), (ay, my, by)))
            found += [("line", path, o) for o in others if ((x - o[0]) ** 2 + (y - o[1]) ** 2) ** 0.5 <= o[2] + wide / 2]
    for x, y, w in tags:
        found += [("tag", (x, y), o) for o in circles + squares if x - o[2] < o[0] < x + w + o[2] and y - o[2] < o[1] < y + 20 + o[2]]
        found += [("edge", (x, y))] * (x < 0 or y < 0 or x + w > maps.WIDTH or y + 20 > maps.HEIGHT)
    return found + [("tags", a, b) for a, b in combinations(tags, 2) if abs(a[1] - b[1]) < 20 and a[0] < b[0] + b[2] and b[0] < a[0] + a[2]]


def test_the_map_is_readable_for_the_repairs_and_for_any_plan_that_a_user_can_make(desk, broken):
    """Else a good repair looks as if it used the closed shelter in Aluva, or a number is hidden."""
    drawings = [x["content"] for x in every(shown(desk, "observer", broken.id, "repair"), "Svg") if "Map." in x["content"]]
    assert len(drawings) == 3 and not any(faults(svg) for svg in drawings)
    i, pick = store.read(desk.server.data / f"{broken.id}.json"), random.Random(4)  # noqa: S311 (not a secret)
    crews, places_ = [list(x) for x in (planning.capacity(i["scenario"]), planning.needs(i))]
    tasks = [[(c, pick.choice([None, *places_])) for c in crews] for _ in range(40)]
    tasks += [
        list(zip(crews, x, strict=True)) for x in ((None, "chalakudy", "aluva", "aluva", "aluva"), (None, None, "aluva", None, "aluva"))
    ]
    for task in tasks:
        svg = maps.draw(i, planning.fill(i, [{"crew": c, "place": p} for c, p in task if p]))
        assert not faults(svg), task


def test_a_crew_gets_another_place_from_its_list(desk, broken):
    broken.step("apply_repair", option="most-people")
    lists = every(shown(desk, "coordinator", broken.id, "plan"), "Select")
    assert len(lists) == 5 and not every(shown(desk, "observer", broken.id, "plan"), "Select")
    sent = lists[0]["onChange"]
    assert sent["arguments"]["place"] == "{{ $event == 'free' ? null : $event }}"
    ok, new = desk("coordinator", sent["tool"], **(sent["arguments"] | {"place": "kottayam"}))
    assert ok and {"crew": "boat-1", "place": "kottayam"}.items() <= new["plan"]["actions"][0].items()
    names = {x["name"] for x in every(shown(desk, "coordinator", broken.id, "plan"), "Select")}
    assert not names & {x["name"] for x in lists}  # so the page never shows a choice from an older revision


def test_a_choice_never_reaches_another_incident_or_another_revision(desk, flood):
    """Prefab keeps a value under its name for as long as the page is open."""

    def names(incident_id):
        view = shown(desk, "coordinator", incident_id, "plan", "numbers")
        return {x["name"] for kind in ("Select", "RadioGroup", "Dialog", "Input") for x in every(view, kind)}

    other = desk("agent", "create_incident", place="Kerala", date="2018-08-14", goal="Another one")[1]["incident_id"]
    seen = []
    for incident_id in (flood.id, other):
        for n, (tool, args) in enumerate(
            [("rank_flood_places", {}), ("create_plan", {"name": "P", "actions": FIRST}), ("submit_plan", {"reason": "x"})], 1
        ):
            assert desk("agent", tool, incident_id=incident_id, base_revision=n, **args)[0]
        seen.append(names(incident_id))
    assert len(seen[0]) == 7 and not seen[0] & seen[1]  # five crews, the dialog and its reason
    flood.now["revision"] = 4
    flood.step("assign_crew", plan="1", crew="boat-2", place=None)
    view = shown(desk, "coordinator", flood.id, "plan")
    assert not seen[0] & names(flood.id) and "Approve" not in buttons(view) and "Submit the plan again." in str(view)


def test_the_slider_is_marked_as_a_preview_wherever_it_changes_something(desk, flood):
    flood.step("rank_flood_places")
    view = str(shown(desk, "observer", flood.id, "places"))  # the table without the chart
    assert "Preview, not saved" in view and "Back to 100%" in view
    assert "(97.94 >= limit ? 1 : 0)" in view or "(97.937 >= limit ? 1 : 0)" in view  # Idukki; its table says 98


def test_the_dialog_shows_everything_that_is_approved(desk, broken):
    broken.step("record_field_report", place="alappuzha", report="Water at the canal")
    broken.step("apply_repair", option="no-place-left-out"), broken.step("submit_plan", reason="x")
    text = str(every(shown(desk, "coordinator", broken.id, "numbers"), "Dialog")[0])
    for part in (
        "Chalakudy: 116 of 600 moved, 484 left behind",
        "Alappuzha cannot be judged",
        "Extreme",
        "Reserve: 116 to Thrissur",
        "Goal: Reach the places in danger first",
        "Open-Meteo river model",
        "Report from the agent, 15 August: Water at the canal",
        broken.id,
    ):
        assert part in text


def test_a_gap_says_what_is_known_nearby_and_takes_a_report(desk, flood):
    flood.step("rank_flood_places")
    see = lambda role: desk(role, "show_panel", incident_id=flood.id, kind="place", item="alappuzha")[1]["view"]
    assert "does not mean that it is safe" in str(see("observer")) and "Save report" not in buttons(see("observer"))
    sent = every(see("coordinator"), "Form")[0]["onSubmit"]
    assert desk("coordinator", sent["tool"], **(sent["arguments"] | {"report": "Water near the canal"}))[0]
    assert "Report from the coordinator, 14 August: Water near the canal" in str(see("observer"))


def test_the_tools_tab_says_what_is_open_and_what_the_ai_has_found(flood):
    before = studio.groups(None, set(), set())
    assert sum(len(p["tools"]) for packs in before.values() for p in packs) == 25 and [p["name"] for p in before["open"]] == ["Start"]
    assert {"No incident_id was given"} == {p["why"] for p in before["closed"]}
    incident = {"hazard": "flood", "plans": [], "chosen_plan": None, "gaps": [], "places": []}
    now = studio.groups(incident, {"get_river_flow", "get_rainfall"}, {"get_rainfall"})
    evidence = next(p for p in now["open"] if p["name"] == "Flood evidence")
    assert evidence["why"] == "The hazard is a flood" and "Earthquake evidence" in [p["name"] for p in now["closed"]]
    assert {t["name"]: t["state"] for t in evidence["tools"]} == {
        "get_river_flow": "found",
        "get_rainfall": "used",
        "rank_flood_places": "not found yet",
    }


def test_the_observer_page_follows_the_coordinator(web, opened):
    here, there = poll(web)["desk"], poll(web, page="/observer")
    assert there["desk"]["incident_id"] == here["incident_id"] and there["desk"]["revision"] == here["revision"]
    assert "Next day" not in buttons(there["main"]) and not every(there["main"], "Select")
    go = {"name": "open_incident", "arguments": {"incident_id": None}}
    assert post(web, "/ui/tool", go, "/observer").status_code == 409 and poll(web, page="/observer")["main"]  # it cannot walk away
    post(web, "/ui/tool", go)
    assert poll(web)["main"] is None and poll(web, page="/observer")["main"] is None


def test_the_start_page_has_a_card_for_every_scenario(monkeypatch):
    third = evidence.SCENARIOS["kerala-2018"] | {"request": "Kerala, 8 August 2019: it rains again."}
    monkeypatch.setitem(evidence.SCENARIOS, "kerala-2019", third)
    pages = {role: json.dumps(panels.frame(role == "coordinator").to_json(), ensure_ascii=False) for role in ("coordinator", "observer")}
    for s in evidence.SCENARIOS.values():
        assert s["request"] in pages["coordinator"]
    assert "one of the 3 scenarios" in pages["coordinator"] and pages["coordinator"].count("data:image/webp;base64,") == 2
    assert "Add your own scenario" in pages["coordinator"] and "Add your own scenario" not in pages["observer"]
    assert pages["coordinator"].count('"Try the flood"') == 2 and "Try the" not in pages["observer"]


@pytest.mark.parametrize("request_", ["Kerala floods again", "Kerala, 8 August 2019: ", ""])
def test_a_scenario_with_an_unusual_request_does_not_break_the_start_page(monkeypatch, request_):
    monkeypatch.setitem(
        evidence.SCENARIOS, "new", evidence.SCENARIOS["kerala-2018"] | {"request": request_, "says": "Kerala, 8 August 2019"}
    )
    assert "Kerala, 8 August 2019" in json.dumps(panels.frame(True).to_json())


def test_crews_and_shelters_come_from_the_scenario(monkeypatch):
    assert get_args(desk_server.Crew) == ("boat-1", "boat-2", "boat-3", "boat-4", "reserve")
    assert get_args(desk_server.Shelter) == ("aluva", "kochi", "thrissur", "kottayam")
    here = {"crews": [{"id": "pune-1"}], "shelters": [{"id": "satara"}]}
    monkeypatch.setitem(evidence.SCENARIOS, "elsewhere", here)
    desk_server.known({"scenario": "elsewhere"}, "pune-1", "satara"), desk_server.known({"scenario": "elsewhere"}, "pune-1", None)
    for crew, shelter, there in (("boat-1", None, "pune-1"), ("pune-1", "kochi", "satara")):
        with pytest.raises(ToolError, match=f"NOT_HERE: .*Nothing was saved. Use one of: {there}."):
            desk_server.known({"scenario": "elsewhere"}, crew, shelter)


@pytest.mark.parametrize(
    "base, change, says",
    [
        ("nepal-2015", {"impact_from": None}, "impact_from is missing"),
        ("kerala-2018", {"map": None}, "map is missing"),
        ("kerala-2018", {"crews": [{"id": str(n)} for n in range(6)]}, "more than five crews"),
        ("kerala-2018", {"hazard": "cyclone"}, "hazard has to be flood or earthquake"),
    ],
)
def test_a_scenario_file_that_is_not_complete_is_refused_at_the_start(tmp_path, base, change, says):
    s = {k: v for k, v in (evidence.SCENARIOS[base] | change).items() if v is not None or k == "next_clock"}
    file = tmp_path / "new.json"
    file.write_text(json.dumps(s), encoding="utf-8")
    with pytest.raises(SystemExit, match=f"scenarios/new.json cannot be used: .*{says}.*README.md"):
        evidence.read(file)
    file.write_text(json.dumps(evidence.SCENARIOS[base]), encoding="utf-8")
    assert evidence.read(file) == evidence.SCENARIOS[base]


def test_the_labels_come_from_the_scenario(monkeypatch):
    s = evidence.SCENARIOS["kerala-2018"]
    monkeypatch.setitem(evidence.SCENARIOS, "kerala-2018", s | {"history": ["2001-01-01", "2020-12-31"]})
    assert evidence.years("kerala-2018") == ("2001", "2020")
    nepal = evidence.SCENARIOS["nepal-2015"]
    about = evidence.sources.get("impact", "nepal-2015", nepal, nepal["clock"])["source"]
    assert about == "USGS impact file, version 9 from July 2015, so it was calculated after the incident's clock"


def test_a_saved_incident_can_be_opened_again(web, opened):
    """As after a restart: the conversation is gone, the incidents are not."""
    post(web, "/ui/tool", {"name": "open_incident", "arguments": {"incident_id": None}})
    (web.folder / "incidents" / "broken-00000000.json").write_text("{")
    seen = poll(web)["desk"]
    assert opened["desk"]["incident_id"] in [i["id"] for i in seen["saved"]] and seen["damaged"] == ["broken-00000000.json"]
    assert poll(web, seen=seen["event"]) == {"event": seen["event"]}  # the list alone is not news
    post(web, "/ui/tool", {"name": "open_incident", "arguments": {"incident_id": opened["desk"]["incident_id"]}})
    seen = poll(web)
    assert "Kerala floods" in str(seen["main"]) and seen["desk"]["incident_id"] == opened["desk"]["incident_id"]
    (web.folder / "incidents" / "broken-00000000.json").unlink()


def test_a_refused_click_gets_a_plain_sentence(web, opened):
    old = {"incident_id": opened["desk"]["incident_id"], "base_revision": 1, "place": "alappuzha", "report": "x"}
    r = post(web, "/ui/tool", {"name": "record_field_report", "arguments": old}).json()
    assert r["isError"] and r["content"][0]["text"] == studio.PLAIN["CHANGED_MEANWHILE"]


def test_the_plain_sentences_belong_to_real_codes_and_name_no_tool():
    """The person has buttons, not tools."""
    source = "".join((ROOT / f"{name}.py").read_text(encoding="utf-8") for name in ("desk_server", "store", "sources"))
    assert all(f'"{code}: ' in source for code in studio.PLAIN)
    assert not [s for s in studio.PLAIN.values() if any(tool in s for tool in desk_server.RULES)]


def test_without_a_key_the_page_says_so_before_anyone_writes(tmp_path):
    with TestClient(studio.create_app(tmp_path / "incidents", tmp_path / "logs"), base_url="http://127.0.0.1") as web:
        assert poll(web)["desk"]["ai"] is False and poll(web)["desk"]["saved"] == []


def test_the_earthquake_has_its_own_dashboard_and_no_flood_tool(desk):
    quake = desk("agent", "create_incident", place="Kathmandu", date="2015-04-25", goal="Look first where it is worst")[1]["incident_id"]
    assert desk("agent", "rank_quake_areas", incident_id=quake, base_revision=1)[0]
    view = shown(desk, "coordinator", quake, "numbers", "places", "chart", "plan", "repair")
    numbers = {m["label"]: m["value"] for m in every(view, "Metric")}
    assert numbers == {
        "Magnitude": "7.8",
        "Strongest shaking, out of 10": "9",
        "Later earthquakes, 4.5 or more": "35",
        "People in shaking 7 or more (estimate)": "6.5 million",
    }
    dots, table = every(view, "Svg")[0]["content"], every(view, "DataTable")[0]["rows"]
    assert dots.count("<circle") == 36 and "7.8, the main earthquake" in dots and "6.6 at 06:45 UTC" in dots and "Bharatpur" in dots
    assert "40.9 million" in str(view) and "11,711" in str(view)
    assert [r["people"] for r in table[:4]] == [1442271, 183310, 44632, "no figure"]
    text = str(view)
    assert "Nothing here is simulated" in text and "does not mean that nobody lives there" in text
    for wrong in ("cannot be judged", "not mean that it is safe", "Boat", "Next day", "Submit", "river"):
        assert wrong not in text
    detail = str(desk("coordinator", "show_panel", incident_id=quake, kind="place", item="bhaktapur")[1]["view"])
    assert "Number 4 of 14" in detail and "Kankrabari Dovan, 6 km away" in detail and "nobody lives there" in detail
    incident = desk("coordinator", "poll_desk", incident_id=quake)[1]["incident"]
    assert ("Evidence gap", "A place has no population figure") in [
        (p["name"], p["why"]) for p in studio.groups(incident, set(), set())["open"]
    ]
    flood_tools = {t for pack in ("Flood evidence", "Planning", "Repair", "Compare", "Release") for t in stage.PACKS[pack]}
    for query in ("river flow", "flood places", "rain", "boats and crews", "create a plan", "repair the plan", "submit"):
        found = desk("agent", "search_tools", query=query, incident_id=quake)[1]
        assert not flood_tools & {t["name"] for t in found["open_now"]}


class Server:
    """A stand-in for the MCP server. `during` runs while poll_desk is waiting."""

    def __init__(self):
        self.files, self.during = {"a": 1, "b": 1}, lambda: None
        self.clocks, self.titles = {"a": "2018-08-14", "b": "2018-08-15"}, {}

    async def call_tool(self, name, args, raise_on_error):
        if name == "poll_desk":
            self.during()
        found = args["incident_id"] in self.files
        clock = self.clocks[args["incident_id"]]
        incident = {"revision": self.files.get(args["incident_id"]), "clock": clock, "hazard": "flood"}
        incident |= {
            "id": args["incident_id"],
            "title": self.titles.get(args["incident_id"], args["incident_id"]),
            "plans": [],
            "chosen_plan": None,
            "gaps": [],
            "places": [],
        }
        return SimpleNamespace(
            is_error=not found,
            content=[] if found else [SimpleNamespace(type="text", text="NO_INCIDENT: gone")],
            structured_content={"incident": incident, "view": f"{name} {args['incident_id']}"} if found else None,
        )


def a_desk(tmp_path):
    server = Server()
    desk = studio.Desk("coordinator", server, server, None, tmp_path, [])
    desk.show = {"incident_id": "a"}
    return server, desk


def test_a_late_answer_does_not_show_the_wrong_incident(tmp_path):
    server, desk = a_desk(tmp_path)
    server.during = lambda: setattr(desk, "show", {"incident_id": "b"}) if desk.show["incident_id"] == "a" else None
    asyncio.run(desk.news({"seen": -1}))
    news = asyncio.run(desk.news({"seen": -1}))
    assert news["main"] == "open_dashboard b" and news["desk"]["incident_id"] == "b" and news["desk"]["clock"] == "2018-08-15"


def test_a_deleted_incident_leaves_nothing_behind(tmp_path):
    server, desk = a_desk(tmp_path)
    asyncio.run(desk.news({"seen": -1}))
    desk.looking_at = "The user is looking at aluva."
    del server.files["a"]
    news = asyncio.run(desk.news({"seen": -1, "item": "aluva"}))
    assert news["main"] is None and news["desk"]["incident_id"] is None and news["desk"]["clock"] == "" and "detail" not in news
    assert desk.looking_at == "" and news["desk"]["messages"][0]["text"] == "This incident was deleted."


def test_the_observer_page_stays_with_the_coordinators_incident(tmp_path, monkeypatch):
    server, leader = a_desk(tmp_path)
    leader.show = {"incident_id": "a", "headline": "", "panels": ["numbers"]}
    follower = studio.Desk("observer", server, server, object(), tmp_path, [], leader)
    heard = []

    async def wanders(client, model, text, log, about, shown, touched):
        heard.append(about)
        shown({"incident_id": "b", "headline": "x", "panels": ["numbers"]})
        return "ok"

    monkeypatch.setattr(studio.agent, "run_agent", wanders)

    async def go():
        assert (await follower.news({"seen": -1}))["desk"]["incident_id"] == "a"
        follower.looking_at = "The user is looking at aluva."
        await follower.message("show me the other one")
        await follower.task
        assert (await follower.news({"seen": -1}))["desk"]["incident_id"] == "a"
        leader.open("b")
        assert (await follower.news({"seen": -1}))["main"] == "open_dashboard b"
        await follower.message("what is this?")
        await follower.task

    asyncio.run(go())
    assert "The open incident is a. The user is looking at aluva." in heard[0]
    assert heard[1].startswith("The open incident is b.") and "aluva" not in heard[1]


def test_the_conversation_says_which_incident_and_day_it_is_about(tmp_path):
    """A question from before the incident gets its name afterwards, and older parts keep theirs."""
    _, desk = a_desk(tmp_path)
    desk.show = None

    async def go():
        await desk.message("open one")
        desk.open("a")
        await desk.news({"seen": -1})
        await desk.message("and now?")
        await desk.news({"seen": -1})
        await desk.tool("open_incident", {"incident_id": "b"})
        await desk.news({"seen": -1})
        await desk.message("and this one?")
        return (await desk.news({"seen": -1}))["desk"]["messages"]

    said = [(m["text"], m["about"]) for m in asyncio.run(go()) if m["who"] == "You"]
    assert said == [("open one", "a, 14 August"), ("and now?", ""), ("and this one?", "b, 15 August")]


def test_two_incidents_with_one_name_stay_apart_in_the_conversation(tmp_path):
    server, desk = a_desk(tmp_path)
    server.titles, server.clocks = {"a": "Kerala floods", "b": "Kerala floods"}, {"a": "2018-08-14", "b": "2018-08-14"}

    async def go():
        for incident in ("a", "b"):
            await desk.tool("open_incident", {"incident_id": incident})
            await desk.news({"seen": -1})
            await desk.message("what is known?")
            news = await desk.news({"seen": -1})
        return news["desk"]["messages"]

    assert [m["about"] for m in asyncio.run(go()) if m["who"] == "You"] == ["Kerala floods, 14 August"] * 2


@pytest.mark.parametrize("change", ["incident", "day"])
def test_a_late_answer_stays_with_its_question(tmp_path, monkeypatch, change):
    """The coordinator goes on while the observer still waits for an answer."""
    server, leader = a_desk(tmp_path)
    leader.show = {"incident_id": "a", "headline": "", "panels": ["numbers"]}
    follower = studio.Desk("observer", server, server, object(), tmp_path, [], leader)

    async def go():
        answer = asyncio.Event()

        async def slow(*_):
            await answer.wait()
            return "late"

        monkeypatch.setattr(studio.agent, "run_agent", slow)
        await follower.news({"seen": -1})
        await follower.message("how sure is it?")
        await asyncio.sleep(0)
        if change == "incident":
            leader.open("b")
        else:
            server.clocks["a"], server.files["a"] = "2018-08-15", 2
        await follower.news({"seen": -1})
        answer.set()
        await follower.task
        await follower.news({"seen": -1})
        await follower.message("and now?")
        return (await follower.news({"seen": -1}))["desk"]["messages"]

    new = "b, 15 August" if change == "incident" else "a, 15 August"
    assert [(m["text"], m["about"]) for m in asyncio.run(go())] == [("how sure is it?", "a, 14 August"), ("late", ""), ("and now?", new)]


def test_an_observer_cannot_ask_while_the_page_changes_to_another_incident(tmp_path):
    """The question would be about the one incident and the answer about the other."""
    server, leader = a_desk(tmp_path)
    leader.show = {"incident_id": "a", "headline": "", "panels": ["numbers"]}
    follower = studio.Desk("observer", server, server, None, tmp_path, [], leader)
    asyncio.run(follower.news({"seen": -1}))
    refused = []

    def asks():
        with pytest.raises(studio.Refused) as no:
            follower.message("is it safe?").send(None)
        refused.append(str(no.value))

    leader.open("b")
    server.during = asks

    async def go():
        asks()  # before the page has seen the change
        await follower.news({"seen": -1})  # and while it waits for the other incident

    asyncio.run(go())
    assert refused == [studio.MOVED_ON] * 2 and not follower.messages


def test_nothing_else_happens_while_the_clock_moves(tmp_path):
    """Otherwise the page could open another incident, and then tell the AI that the clock of that one has moved."""
    server, desk = a_desk(tmp_path)

    async def go():
        moving, answered = asyncio.Event(), server.call_tool

        async def slow(name, args, raise_on_error):
            if name == "advance_clock":
                await moving.wait()
            return await answered(name, args, raise_on_error)

        server.call_tool = slow
        click = asyncio.create_task(desk.tool("advance_clock", {"incident_id": "a"}))
        await asyncio.sleep(0)
        for other in (desk.tool("open_incident", {"incident_id": "b"}), desk.tool("decide", {"incident_id": "a"}), desk.message("hello")):
            with pytest.raises(studio.Refused, match="still being processed"):
                await other
        assert not (await desk.tool("show_panel", {"incident_id": "a"}))["isError"]
        moving.set()
        assert not (await click)["isError"] and desk.show == {"incident_id": "a"}
        await desk.tool("open_incident", {"incident_id": "b"})
        assert desk.show["incident_id"] == "b"
        with pytest.raises(studio.Refused, match="Another incident is open now"):  # another tab still shows a
            await desk.tool("advance_clock", {"incident_id": "a"})

    asyncio.run(go())


def test_a_run_that_breaks_still_ends_with_a_sentence(tmp_path, monkeypatch):
    async def broken(*_):
        raise OSError("disk full")

    monkeypatch.setattr(studio.agent, "run_agent", broken)
    _, desk = a_desk(tmp_path)
    desk.model = object()

    async def go():
        await desk.message("hello")
        await desk.task

    asyncio.run(go())
    assert not desk.running and desk.messages[-1]["text"].startswith("Something went wrong on this computer")
