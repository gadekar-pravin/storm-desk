"""Gates 0a and 0b without a browser: what the page may do, and what it is told. The AI is a scripted stand-in."""

import asyncio
import re
import time
from types import SimpleNamespace

import pytest
from conftest import ROOT  # noqa: F401  (puts the project on the path)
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
    assert [s["tool"] for s in opened["desk"]["steps"]] == ["search_tools", "call_tool", "call_tool", "call_tool", "open_dashboard"]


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
    assert "boat-3 to idukki" in str(after["main"]) and f"revision {after['desk']['revision']}" in str(after["detail"])


def test_what_the_user_looks_at_reaches_the_ai(web, opened):
    post(web, "/ui/context", {"text": "The user is looking at aluva."})
    post(web, "/ui/message", {"text": "Why?"})
    assert "The user is looking at aluva." in settle(web)["desk"]["messages"][-1]["text"]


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
    incident = {"id": "x", "title": "{{ desk.clock }}", "clock": "", "revision": 1, "places": [], "gaps": [], "plans": []}
    assert "{{" not in str(panels.main_area(incident, "{{{ desk.messages }}}", ["places"]).to_json())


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
    assert desk.looking_at == "" and news["desk"]["messages"][-1]["text"] == "This incident was deleted."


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
