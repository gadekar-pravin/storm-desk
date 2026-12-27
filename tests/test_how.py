"""The page "How it works": what it says must be what the logs, the tools and the server say."""

import itertools
import json

import pytest
from conftest import ROOT  # also puts the project on the path

import how
import panels
import replay
import stage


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
    "text", [None, "{", '{"runs": [{"way": "search", "tokens in, all calls": null}, {"way": "up-front", "tokens in, all calls": 5}]}']
)
def test_without_the_logs_everything_else_still_works(text, tmp_path, monkeypatch):
    if text:
        (tmp_path / "compare.json").write_text(text, encoding="utf-8")
    monkeypatch.setattr(how, "COMPARED", tmp_path / "compare.json")
    monkeypatch.setattr(how, "story", how.story.__wrapped__)
    page = dump()
    assert "How it works" not in page and "No incident is open" in page
