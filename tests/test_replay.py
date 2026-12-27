"""Saved runs play again without Gemini, and a run that no longer fits stops with a clear sentence."""

import asyncio
import json
import os
import re
import shutil
import threading
import time

import pytest
from conftest import ROOT  # noqa: F401  puts the project on the path
from starlette.testclient import TestClient
from test_page import poll, post, settle

import agent
import calls
import panels
import replay
import stage
import studio

FLOOD, QUAKE = "kerala-flood-", "nepal-quake-"


class Never:
    """The real AI. A replay must not ask it anything."""

    name = "never"

    async def ask(self, *_):
        raise AssertionError("Gemini was asked")


@pytest.fixture(scope="module")
def web(tmp_path_factory):
    folder = tmp_path_factory.mktemp("page")
    with TestClient(studio.create_app(folder / "incidents", folder / "logs", Never()), base_url="http://127.0.0.1") as client:
        client.folder = folder
        yield client


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(panels, "FAST", 100_000)


def use(web, name, page="/", **args):
    return post(web, "/ui/tool", {"name": name, "arguments": args}, page)


def start(web, hazard):
    use(web, "open_incident", incident_id=None)
    saved = next(r for r in poll(web)["desk"]["replays"] if r["id"].startswith(hazard))
    assert use(web, "start_replay", replay=saved["id"], fast=True).status_code == 200
    return settle(web)


def next_day(web, desk):
    r = use(web, "advance_clock", incident_id=desk["incident_id"], base_revision=desk["revision"])
    assert not r.json()["isError"], r.text


def goes_on(web, desk):
    assert use(web, "ask", incident_id=desk["incident_id"], text=desk["replay"]["next"]).status_code == 200
    return settle(web)


def test_the_flood_plays_to_its_end_and_can_be_approved(web):
    news = start(web, FLOOD)
    desk = news["desk"]
    assert desk["incident_id"].startswith(FLOOD) and desk["incident_id"] not in {r["id"] for r in desk["replays"]}
    assert (
        desk["replay"]["clock"]
        and news["main"]
        and desk["received"] > 3
        and {s["tool"] for s in desk["log"][0]["calls"]} >= {"create_plan"}
    )
    next_day(web, desk)
    asked = 1
    while desk["replay"]["next"]:
        desk, asked = goes_on(web, desk)["desk"], asked + 1
    assert desk["replay"]["state"] == "ended" and asked == 4, desk["messages"][-1]
    now = use(web, "poll_desk", seen=-1).json()["structuredContent"]
    assert "Approve" in json.dumps(now["main"])
    assert not (web.folder / "logs").exists() and not list((web.folder / "incidents").glob("*.json"))


def test_the_earthquake_plays_to_its_end(web):
    desk = start(web, QUAKE)["desk"]
    assert desk["replay"]["state"] == "ended" and desk["incident_id"].startswith(QUAKE)
    assert desk["incident_id"] in desk["messages"][-1]["text"] or QUAKE not in desk["messages"][-1]["text"]  # never the id of the log


def test_a_replay_answers_only_what_was_asked_in_the_saved_run(web):
    start(web, FLOOD)
    for page in ("/", "/observer"):
        poll(web, page=page)
        r = post(web, "/ui/message", {"text": "What about tomorrow?"}, page)
        assert r.status_code == 409 and r.json()["message"] == studio.ONLY_SAVED


def test_a_click_that_changes_the_story_stops_the_replay(web):
    """The saved run would now talk about a plan that is no longer there."""
    desk = start(web, FLOOD)["desk"]
    r = use(web, "assign_crew", incident_id=desk["incident_id"], base_revision=desk["revision"], plan="1", crew="boat-4", place="aluva")
    assert not r.json()["isError"], r.text
    next_day(web, poll(web)["desk"])
    desk = goes_on(web, desk)["desk"]
    assert desk["messages"][-1]["text"].startswith("The replay stopped here") and desk["replay"]["state"] == "stopped"
    assert not desk["replay"]["next"]


def test_the_conversation_from_before_the_replay_comes_back(web):
    leader = web.app.state.desks["coordinator"]
    use(web, "open_incident", incident_id=None)
    leader.messages = [{"who": "You", "text": "before", "part": 0, "at": None, "about": ""}]
    news = start(web, QUAKE)
    assert "before" not in json.dumps(news["desk"]["messages"]) and news["desk"]["replay"]
    use(web, "start_replay", replay=news["desk"]["replays"][0]["id"], fast=True)  # one replay straight after another
    settle(web)
    use(web, "open_incident", incident_id=None)
    desk = poll(web)["desk"]
    assert [m["text"] for m in desk["messages"]] == ["before"] and desk["replay"] is None and desk["received"] == 3


def test_the_observer_sees_the_replay_and_cannot_start_one(web):
    desk = start(web, QUAKE)["desk"]
    seen = poll(web, page="/observer")["desk"]
    assert seen["incident_id"] == desk["incident_id"] and seen["replay"]["day"] == desk["replay"]["day"]
    assert use(web, "start_replay", "/observer", replay=desk["replays"][0]["id"]).status_code == 409
    use(web, "open_incident", incident_id=None)
    assert poll(web, page="/observer")["desk"]["replay"] is None


def test_a_late_click_never_reaches_the_real_ai(web):
    """Two tabs: one closes the replay, and the other still shows its Continue button, or its open place."""
    desk = start(web, FLOOD)["desk"]
    use(web, "open_incident", incident_id=None)
    said = poll(web)["desk"]["messages"]
    post(web, "/ui/context", {"text": "The user is looking at aluva.", "where": desk["where"]})
    assert web.app.state.desks["coordinator"].looking_at == ""
    for r in (
        use(web, "ask", incident_id=desk["incident_id"], text=desk["replay"]["next"]),
        post(web, "/ui/message", {"text": desk["replay"]["next"], "where": desk["where"]}),
    ):
        assert r.status_code == 409 and r.json()["message"] == studio.MOVED_ON
    assert poll(web)["desk"]["messages"] == said


def test_an_observer_cannot_ask_before_the_page_knows_of_the_replay(web):
    use(web, "open_incident", incident_id=None)
    before = poll(web, page="/observer")["desk"]
    start(web, QUAKE)
    r = post(web, "/ui/message", {"text": "is it safe?", "where": before["where"]}, "/observer")
    assert r.status_code == 409 and r.json()["message"] == studio.ONLY_SAVED
    poll(web, page="/observer")
    use(web, "open_incident", incident_id=None)
    assert post(web, "/ui/message", {"text": "is it safe?"}, "/observer").json()["message"] == studio.MOVED_ON


def test_the_observer_sees_the_progress_of_the_coordinator(web, monkeypatch):
    use(web, "open_incident", incident_id=None)
    monkeypatch.setattr(panels, "FAST", 20)
    saved = next(r for r in poll(web)["desk"]["replays"] if r["id"].startswith(QUAKE))
    use(web, "start_replay", replay=saved["id"], fast=True)
    at, seen = [], -1
    for _ in range(200):
        news = poll(web, seen, page="/observer")
        if "desk" in news:
            seen, desk = news["event"], news["desk"]
            if not desk["replay"]["running"]:
                break
            assert len(desk["work"]) <= desk["replay"]["at"] and not desk["log"] and not desk["running"]
            at.append(desk["replay"]["at"])
        time.sleep(0.02)
    settle(web)
    assert at == sorted(at) and len(set(at)) > 3


def test_an_answer_for_the_observer_survives_a_replay(web, monkeypatch):
    """A real question from before the replay is answered while the replay is on."""
    use(web, "open_incident", incident_id=None)
    poll(web, page="/observer")
    go = threading.Event()

    async def slow(*_):
        await asyncio.to_thread(go.wait, 10)
        return "late answer"

    with monkeypatch.context() as m:
        m.setattr(studio.agent, "run_agent", slow)
        assert post(web, "/ui/message", {"text": "how sure is it?"}, "/observer").status_code == 200
    start(web, QUAKE)
    assert poll(web, page="/observer")["desk"]["replay"]
    go.set()
    settle(web, "/observer")
    use(web, "open_incident", incident_id=None)
    assert [m["text"] for m in poll(web, page="/observer")["desk"]["messages"]] == ["how sure is it?", "late answer"]


def test_the_page_tells_each_step_in_plain_words(web):
    assert set(studio.DID) == set(stage.PACK_OF) | {"search_tools", "open_dashboard"}
    assert {kind for kind, _ in studio.DID.values()} | {"Other"} == set(calls.KINDS)
    desk = start(web, QUAKE)["desk"]
    assert desk["work"] == desk["log"][0]["calls"] and desk["work"][0]["title"].startswith("Searched for tools: ")
    assert desk["replay"]["at"] == desk["replay"]["of"] == len(desk["work"]) + 1


@pytest.mark.parametrize("wrong", ["no-such-run", None, 3, "../replays"])
def test_only_an_offered_run_can_be_started(web, wrong):
    assert use(web, "start_replay", replay=wrong).status_code == 409


def test_every_saved_run_still_fits_the_tools_and_holds_no_secret():
    """The runs that come with Storm Desk: whole, with the texts that the page sends today, and without anything private."""
    found = list(replay.offered(replay.FOLDER / "none").values())
    assert [s.runs[0][0]["text"] for s in found] == [panels.KERALA, panels.NEPAL] and [len(s.runs) for s in found] == [4, 1]
    assert sum(len(s.runs) for s in found) == len(list(replay.FOLDER.glob("*.jsonl")))
    for path in replay.FOLDER.iterdir():
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"AIza|/Users/|Bearer |@gmail", text), path.name


def test_own_runs_are_found_and_unusable_files_are_left_out(tmp_path):
    flood = sorted(replay.FOLDER.glob("*.jsonl"))
    for path in flood:
        shutil.copy(path, tmp_path)
    whole = flood[0].read_text(encoding="utf-8")
    lines = whole.splitlines()
    first = json.loads(lines[0])
    for n, text in enumerate(
        [
            "",
            "not json",
            "[1, 2]",
            "[]\n[]",
            "\n".join(lines[:-1]),  # stopped
            "\n".join([json.dumps(first | {"tools": ["everything"]}), *lines[1:]]),
            "\n".join([json.dumps(first | {"context": None}), *lines[1:]]),
            *(
                "\n".join([*lines[:-1], json.dumps(json.loads(lines[-1]) | {"t": t})])
                for t in (float("inf"), float("nan"), -1, "4", 10**400)
            ),
            "\n".join([*lines[:-1], '{"t": 40}', lines[-1]]),
            "\n".join([*lines[:-1], '{"t": 40, "event": "tool", "tool": "x"}', lines[-1]]),
            whole + " " * replay.LARGEST,
        ]
    ):
        (tmp_path / f"run_202611{n + 10}_000000_000000.jsonl").write_text(text)
    os.mkfifo(tmp_path / "run_20261230_000000_000000.jsonl")  # reading it would wait for ever
    (tmp_path / "run_someday.jsonl").write_text(whole)
    (tmp_path / "run_20261231_000000_000000.jsonl").write_bytes(b"\xff\xfe\x00")
    assert sorted(len(s.runs) for s in replay.sessions(tmp_path)) == [1, 4]
    assert replay.sessions(tmp_path / "nowhere") == []


def test_a_session_ends_where_a_run_is_missing(tmp_path):
    """The second run was stopped, so the third would not fit any more."""
    first, second, third, *_ = sorted(p for p in replay.FOLDER.glob("*.jsonl") if FLOOD in p.read_text(encoding="utf-8"))
    for path in (first, third):
        shutil.copy(path, tmp_path)
    lines = second.read_text(encoding="utf-8").splitlines()
    for broken in (lines[:4], [*lines[:4], '{"t": 3', *lines[4:]]):  # stopped, or damaged in the middle
        (tmp_path / second.name).write_text("\n".join(broken), encoding="utf-8")
        assert [len(s.runs) for s in replay.sessions(tmp_path)] == [1]


def test_a_changed_tool_result_is_noticed_and_a_new_wording_is_not():
    again = replay.Replay(replay.sessions(replay.FOLDER)[0])
    saved = {"tool": "call_tool", "args": {"name": "x"}, "ok": True, "result": '{"id":"kerala-flood-00000001","n":1,"data":"live"}'}
    assert again.same(saved, {"result": '{"id":"kerala-flood-00000002","n":1,"data":"recorded copy","warning":"w"}'})
    assert again.now("see kerala-flood-00000001") == "see kerala-flood-00000002"
    assert not again.same(saved, {"result": '{"id":"kerala-flood-00000002","n":2}'})
    assert not again.same(saved, {"result": '{"id":"kerala-flood-00000003","n":1}'})  # another incident than before
    assert not again.same(saved, {"error": "BUSY: x"})
    packs = saved | {"result": '{"packs":{"Release":"open: old words"},"open_packs":["Release"]}'}
    assert again.same(packs, {"result": '{"packs":{"Release":"open: new words"},"open_packs":["Release"]}'})
    assert not again.same(packs, {"result": '{"packs":{"Release":"closed: x"},"open_packs":["Release"]}'})
    assert not again.same(packs, {"result": '{"packs":{"Release":"open: x"},"open_packs":[]}'})
    assert not again.same(saved | {"result": '{"guide":"old"}'}, {"result": '{"guide":"new"}'})
    refused = saved | {"ok": False, "result": "BUSY: old words"}
    assert again.same(refused, {"error": "BUSY: new words"}) and not again.same(refused, {"error": "NOT_OPEN_YET: x"})


def test_a_replay_keeps_the_pace_of_the_saved_run(monkeypatch):
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(replay.asyncio, "sleep", sleep)
    saved = next(s for s in replay.sessions(replay.FOLDER) if s.id.startswith(QUAKE))
    for pace in (1, 6):
        waits.clear()
        again = replay.Replay(saved, pace)
        again.begin()
        again.replies = [(w, reply, []) for w, reply, _ in again.replies]
        part = agent.types.Part(text="x")
        while again.replies:
            asyncio.run(again.ask([agent.types.Content(role="user", parts=[part])], [], None))
        assert sum(waits) * pace == pytest.approx(saved.runs[0][-1]["t"], abs=2)
