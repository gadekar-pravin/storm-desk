"""The page "How it works": what it says must be what the logs, the tools and the server say."""

import itertools
import json
import re

import pytest
from conftest import ROOT  # also puts the project on the path

import evidence
import how
import panels
import replay
import stage
import why


@pytest.fixture(scope="module")
def told():
    return how.story()


def dump(coordinator=True) -> str:
    return json.dumps(panels.frame(coordinator).to_json(), ensure_ascii=False)


def test_the_page_tells_about_a_run_that_can_be_watched(told, tmp_path):
    assert told["id"] in replay.offered(tmp_path)
    assert f'"replay": "{told["id"]}"' in dump() and "Watch a saved run" not in dump(coordinator=False)


def test_the_page_opens_from_the_bar_for_everyone():
    for coordinator in (True, False):
        page = dump(coordinator)
        assert "How it works" in page and "How Storm Desk works" in page and len(page) < 400_000


def test_each_moment_says_which_groups_opened(told):
    """The sentences in MOMENTS are ours, the groups come from the log."""
    opened, before = [], []
    for now in told["moments"]:
        opened.append(({*now["open"]} - {*before}, {*before} - {*now["open"]}))
        before = now["open"]
    assert opened == [
        ({"Start"}, set()),
        ({"Incident", "Flood evidence"}, set()),
        ({"Planning", "Evidence gap"}, set()),
        ({"Release"}, set()),
        ({"Repair"}, {"Release"}),
        ({"Release", "Compare"}, set()),
    ]
    assert [name for name, (is_open, _) in stage.packs(None).items() if is_open] == told["moments"][0]["open"]
    got = [m["received"] for m in told["moments"]]
    assert got[0] == {*how.ALWAYS} and all(a <= b for a, b in itertools.pairwise(got)) and got[-1] <= {*how.ALWAYS, *stage.PACK_OF}


def test_the_examples_belong_to_their_steps(told):
    calls = [call.split("(")[0] for call, _ in told["example"]]
    assert calls == ["", "search_tools", "create_incident", "get_river_flow", "create_plan", "open_dashboard", "submit_plan"]
    assert len(told["example"]) == len(how.STEPS) and all(said for _, said in told["example"])
    for _, _, lit in how.STEPS:
        assert {*lit.split()} <= {*how.BOXES, *how.ARROWS}


def test_the_refusal_still_has_the_words_of_today(told):
    source = (ROOT / "store.py").read_text(encoding="utf-8")
    code, (_, changed, then) = told["refusal"]["code"], told["refusal"]["parts"]
    assert told["refusal"]["tool"] == "create_plan" and f"{code}: The incident is at revision" in source and f"{changed} {then}" in source


@pytest.mark.parametrize(
    "text",
    [
        None,
        "{",
        '{"runs": [{"way": "search", "tokens in, all calls": null}, {"way": "up-front", "tokens in, all calls": 5}]}',
        '{"runs": [{"way": "search", "tokens in, all calls": 5}, {"way": "up-front", "tokens in, all calls": 0}]}',
    ],
)
def test_without_the_logs_everything_else_still_works(text, tmp_path, monkeypatch):
    if text:
        (tmp_path / "compare.json").write_text(text, encoding="utf-8")
    monkeypatch.setattr(how, "COMPARED", tmp_path / "compare.json")
    monkeypatch.setattr(how, "story", how.story.__wrapped__)
    page = dump()
    assert "How it works" not in page and "No incident is open" in page


def test_the_guard_refuses_as_the_picture_says():
    """The words are ours, the codes and who gets them come from the server."""
    source = (ROOT / "desk_server.py").read_text(encoding="utf-8")
    refused = {title: code for title, _, code, *_ in why.CASES if code}
    assert refused == {"The AI tries to approve it": "PERSON_NEEDED", "An observer tries to move a crew": "READ_ONLY"}
    assert "PERSON_NEEDED: Only the coordinator can approve." in source and "READ_ONLY: You are connected as an observer" in source


@pytest.mark.parametrize("mcp", [True, False])
def test_a_refused_call_stops_at_the_check(mcp):
    for _, who, code, *_ in why.CASES:
        drawn = why.wiring(mcp, who, bool(code), "")
        first_tool = 352 if mcp else 326
        reached = f" L{first_tool} " in drawn.split("offset-path:path('", 1)[1].split("'", 1)[0]
        assert reached is not bool(code) and ('class="arrived"><circle' in drawn) is bool(code)


def test_the_python_on_the_page_is_what_runs(told):
    page = json.loads(dump())
    shown = [x["content"] for x in nodes(page) if x.get("type") == "Code" and x.get("language") == "python"]
    assert shown == [why.body(part) for _, part in why.PARTS] and 'Slider(name="how_limit"' in shown[2]
    assert sum(x.get("type") == "Slider" and x.get("name") == "how_limit" for x in nodes(page)) == 1


def test_the_live_part_has_the_river_of_the_run_and_the_levels_of_the_app(told):
    said = told["example"][3][1]  # "Aluva: 816 m³/s. High level: 768 m³/s."
    flow, high = (int(n) for n in re.findall(r"(\d+) m³/s", said))
    assert told["river"]["place"] in said and told["river"]["now"] == round(100 * flow / high)
    slider = next(x for x in nodes(json.loads(dump())) if x.get("type") == "Slider" and x.get("name") == "how_limit")
    assert told["river"]["now"] >= evidence.WATCH * slider["max"]  # below High it is Watch, never Normal


def test_nothing_plays_until_somebody_presses_play():
    page = json.loads(dump())
    assert page["state"]["how_play"] == "" and page["state"]["how_bars"] is True and page["state"]["how_part"] > len(why.PARTS)
    plays = [x for x in nodes(page) if x.get("type") == "Button" and "'Playing' : 'Play'" in str(x.get("label"))]
    timers = [a for x in plays for a in x["onClick"] if a.get("action") == "setInterval"]
    assert len(plays) == 3 and len(timers) == 4 and all(a["count"] for a in timers)


def nodes(x):
    if isinstance(x, dict):
        yield x
        x = list(x.values())
    for y in x if isinstance(x, list) else ():
        yield from nodes(y)
