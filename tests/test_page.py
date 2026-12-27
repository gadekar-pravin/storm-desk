"""Gates 0a and 0b without a browser: what the page may do, and what it is told. The AI is a scripted stand-in."""

import asyncio
import re
import time
from types import SimpleNamespace

import pytest
from conftest import FIRST  # also puts the project on the path
from fastmcp import Client
from scripted import Scripted
from starlette.testclient import TestClient

import panels
import studio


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
    assert [s["tool"] for s in reversed(opened["desk"]["steps"])] == [
        "search_tools",
        "create_incident",
        "rank_flood_places",
        "create_plan",
        "open_dashboard",
    ]
    assert opened["desk"]["steps"][-1]["for"] == "open incident" and "create_incident" in opened["desk"]["steps"][-1]["said"]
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
                "crew": "boat-3",
                "place": "idukki",
            },
        },
    ).json()
    assert not r["isError"], r
    after = poll(web, seen=before["event"], item="aluva")
    assert after["event"] > before["event"] and after["desk"]["revision"] == before["desk"]["revision"] + 1
    assert (
        "'Boat 3'" not in str(before["main"])
        and "'Boat 3'" in str(after["main"])
        and f"revision {after['desk']['revision']}" in str(after["detail"])
    )


def test_what_the_user_looks_at_reaches_the_ai(web, opened):
    post(web, "/ui/context", {"text": "The user is looking at aluva."})
    post(web, "/ui/message", {"text": "Why?"})
    assert "The user is looking at aluva." in settle(web)["desk"]["messages"][0]["text"]


def test_the_page_can_call_only_its_own_tools(web, opened):
    for name in ("delete_incident", "create_incident", "call_tool", "search_tools", "desk_home", "nonsense"):
        r = post(web, "/ui/tool", {"name": name, "arguments": {}})
        assert r.status_code == 409 and r.json()["message"] == "The page may not use this tool."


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
    assert r["isError"] and r["content"][0]["text"].startswith("READ_ONLY: ")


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
    plan = {"id": "1", "name": bad, "actions": [], "conflicts": [], "shortfalls": []}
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
            found[view["label"]] = view
        for v in view.values():
            buttons(v, found)
    elif isinstance(view, list):
        for v in view:
            buttons(v, found)
    return found


def press(web, label):
    """What the browser does: send exactly what stands in the button. Returns the new buttons and the new text."""
    action = buttons(poll(web)["main"])[label]["onClick"]
    action = action[0] if isinstance(action, list) else action
    args = {k: "Too few from Chalakudy" if v == "{{ reason }}" else v for k, v in action["arguments"].items()}
    r = post(web, "/ui/tool", {"name": action["tool"], "arguments": args}).json()
    assert not r["isError"], r
    news = poll(web)
    return buttons(news["main"]), str(news["main"])


def test_the_buttons_carry_a_plan_to_its_approval_and_on_to_the_next_day(web, opened):
    now, text = press(web, "Submit for approval")
    assert "Two places are above" not in text and "Plan 1 waits for approval" in text  # the old headline went with the old state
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
    assert {"Approve", "Decline", "Next day"} <= set(buttons(view["coordinator"]))
    assert "Only the coordinator can decide." in str(view["observer"]) and set(buttons(view["observer"])) == {"Look closer"}


def test_stop_ends_the_run_and_the_next_one_works(web, opened):
    post(web, "/ui/message", {"text": "later, please"})
    assert poll(web)["desk"]["running"]
    post(web, "/ui/tool", {"name": "stop_run", "arguments": {}})
    assert settle(web)["desk"]["messages"][0]["text"].startswith("You stopped this.")
    post(web, "/ui/message", {"text": "Still there?"})
    assert "I was told: Still there?" in settle(web)["desk"]["messages"][0]["text"]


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
    assert made != opened["desk"]["incident_id"] and "This is what was saved so far" in str(poll(web)["main"])
    post(web, "/ui/message", {"text": "Which one?"})
    assert f"The open incident is {made}." in settle(web)["desk"]["messages"][0]["text"]


PANELS = ["numbers", "chart", "places", "plan", "gaps"]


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
    assert "No plan is saved yet" in text and "Alappuzha cannot be judged" in text and "recorded copy of" in text
    flood.step("create_plan", name="First", actions=FIRST)
    assert "700 of 700" in draw(flood.id)
    flood.step("submit_plan", reason="x"), draw(flood.id)
    short = str(desk("coordinator", "open_dashboard", incident_id=flood.id, headline="x", panels=["numbers"])[1]["view"])
    assert "Alappuzha cannot be judged" in short and "'Boat 1'" in short and "'106%'" in short  # also when the AI leaves them out
    flood.step("assign_crew", plan="1", crew="boat-2", place=None)
    assert "it can no longer be approved" in draw(flood.id)
    flood.step("delete_incident", reason="x")
    text = draw(flood.id)
    assert "This cannot be undone" in text and "Also lost: plan 1, First" in text and flood.id in text
    flood.step("advance_clock", role="coordinator"), draw(flood.id)
    flood.step("apply_repair", option="finish-places")
    text = draw(flood.id)
    assert "Aluva: 0 of 800 moved, 800 left behind." in text and "1,290 of 2,090" in text


class Server:
    """A stand-in for the MCP server. `during` runs while poll_desk is waiting."""

    def __init__(self):
        self.files, self.during = {"a": 1, "b": 1}, lambda: None

    async def call_tool(self, name, args, raise_on_error):
        if name == "poll_desk":
            self.during()
        found = args["incident_id"] in self.files
        incident = {"revision": self.files.get(args["incident_id"]), "clock": f"clock of {args['incident_id']}"}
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
    assert news["main"] == "open_dashboard b" and news["desk"]["incident_id"] == "b" and news["desk"]["clock"] == "clock of b"


def test_a_deleted_incident_leaves_nothing_behind(tmp_path):
    server, desk = a_desk(tmp_path)
    asyncio.run(desk.news({"seen": -1}))
    desk.looking_at = "The user is looking at aluva."
    del server.files["a"]
    news = asyncio.run(desk.news({"seen": -1, "item": "aluva"}))
    assert news["main"] is None and news["desk"]["incident_id"] is None and news["desk"]["clock"] == "" and "detail" not in news
    assert desk.looking_at == "" and news["desk"]["messages"][0]["text"] == "This incident was deleted."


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
