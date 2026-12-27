"""The tool log: what the page gets, and a window that leaves nothing out."""

import json

import pytest
from conftest import ROOT  # also puts the project on the path
from starlette.testclient import TestClient
from test_replay import FLOOD, goes_on, next_day, poll, quick, start, use  # noqa: F401  quick: a replay without waiting

import calls
import panels
import studio

LOGGED = [
    e
    for path in [*sorted((ROOT / "replays").glob("*.jsonl")), ROOT / "logs/step-0/4-refused-then-recovered.jsonl"]
    for e in map(json.loads, path.read_text(encoding="utf-8").splitlines())
    if e["event"] == "tool"
]


@pytest.fixture(scope="module")
def web(tmp_path_factory):
    folder = tmp_path_factory.mktemp("calls")
    with TestClient(studio.create_app(folder / "incidents", folder / "logs", None), base_url="http://127.0.0.1") as client:
        yield client


def drawn(event: dict) -> list[str]:
    """Every text of the window without the part with the raw JSON."""
    texts = []

    def walk(v):
        if isinstance(v, dict):
            if v.get("type") != "Code":
                [walk(x) for x in v.values()]
        elif isinstance(v, list):
            [walk(x) for x in v]
        else:
            texts.append(str(v))

    walk(calls.details(studio.step(event) | {"n": 1, "event": event}, 0, 1, panels.plain, panels.SAY).to_json()["view"])
    return texts


def leaves(v):
    for x in v.values() if isinstance(v, dict) else v if isinstance(v, list) else ():
        yield from leaves(x)
    if not isinstance(v, (dict, list)):
        yield calls.words(v)


@pytest.mark.parametrize("event", LOGGED, ids=lambda e: e["args"].get("name", e["tool"]))
def test_the_window_shows_every_value_of_a_call(event):
    texts = "\n".join(drawn(event))
    args = event["args"].get("arguments", {}) if event["tool"] == "call_tool" else event["args"]
    answer = json.loads(event["result"]) if event["result"].startswith("{") else event["result"]
    if event["tool"] == "search_tools" and event["ok"]:  # of a found tool: name, description and the names of its parameters
        found = [[t["name"], t["description"], *t["arguments"].get("properties", {})] for t in answer.pop("open_now")]
        answer["found"] = found
    missing = [x for x in (*leaves(args), *leaves(answer)) if x not in texts]
    assert not missing


def test_an_answer_in_any_form_can_be_shown():
    deep = {"a": {"b": {"c": {"d": {"e": {"f": "bottom"}}}}}}
    for value in (
        deep,
        [],
        {},
        None,
        "text",
        [1, [2, 3]],
        [{"a": 1}, "mixed"],
        [{"rows": [{"x": [{"y": 1}]}]}],
        [{"n": i} for i in range(90)],
    ):
        event = {"tool": "call_tool", "args": {"name": "made_up", "arguments": {}}, "ok": True, "result": json.dumps(value)}
        assert "This tool call has no parameters." in drawn(event)
    assert "30 more rows are in the raw JSON." in drawn(event)
    assert any("bottom" in t for t in drawn(event | {"result": json.dumps(deep)}))
    assert not any("{{ desk.event" in t for t in drawn(event | {"result": '{"a": "{{ desk.event }}"}'}))


def test_braces_stay_text_and_the_raw_json_stays_true():
    said = {"{{ desk.event }}": "{{ desk.clock }}", "deep": {"{{ item }}": ["{{ words }}"]}}
    event = {"tool": "call_tool", "args": {"name": "x", "arguments": said}, "ok": True, "result": json.dumps(said)}
    view = calls.details(studio.step(event) | {"n": 1, "event": event}, 0, 1, panels.plain, panels.SAY).to_json()["view"]
    codes = []

    def walk(v):
        if isinstance(v, dict):
            codes.extend([v["content"]] if v.get("type") == "Code" else [])
            [walk(x) for x in v.values()]
        elif isinstance(v, list):
            [walk(x) for x in v]

    walk(view)
    assert [json.loads(c) for c in codes] == [said, said]
    assert not any("{{ " + x in json.dumps(view) for x in ("desk.event", "desk.clock", "item }}", "words"))


def test_parameters_in_the_wrong_place_are_shown():
    event = next(e for e in LOGGED if not e["ok"])
    args = {"name": "read_incident", "incident_id": "kerala-flood-1", "arguments": {}}
    assert "kerala-flood-1" in drawn(event | {"args": args})
    assert "kerala-flood-1" in drawn(event | {"args": {"name": "read_incident", "arguments": "kerala-flood-1"}})


def test_an_odd_result_does_not_stop_the_run():
    for odd in ("{not json", '{"a": 1}\n{"b": 2}', "[1]", "7", ""):
        event = {"tool": "call_tool", "args": {"name": "read_incident", "arguments": {}}, "ok": True, "result": odd}
        assert studio.step(event)["gist"] == "" and drawn(event)


def test_two_choices_look_different():
    answer = {"plan": {"actions": [], "id": "2"}}
    assert (
        calls.gist("choose_plan", {"plan": "2"}, answer) == "Plan 2"
        and calls.gist("compare_plans", {"plans": ["1", "2"]}, {}) == "Plans 1, 2"
    )
    assert calls.gist("get_detail", {"ref": "flow:aluva:2018-08-14"}, {}) == "flow:aluva:2018-08-14"


def test_the_log_is_ordered_by_request_and_a_call_opens(web):
    desk = start(web, FLOOD)["desk"]
    first = desk["log"][0]
    assert len(desk["log"]) == 1 and first["asked"].startswith("Kerala, 14 August 2018")
    assert [c["gist"] for c in first["calls"] if c["tool"] == "create_plan"] == ["2 crews, 700 people"]
    assert "event" not in first["calls"][0]  # a call goes to the page only when somebody opens it
    next_day(web, desk)
    desk = poll(web)["desk"]
    desk = goes_on(web, desk)["desk"]
    assert len(desk["log"]) == 2 and desk["log"][1]["asked"] == first["asked"]
    numbers = [c["n"] for r in reversed(desk["log"]) for c in r["calls"]]
    assert numbers == sorted(numbers) and desk["last_call"] == numbers[-1]

    def opened(n, move=0):
        return use(web, "show_call", n=n, move=move).json()

    plan = next(c for c in first["calls"] if c["tool"] == "create_plan")
    assert opened(plan["n"])["structuredContent"]["about"] == {"title": "Saved a response plan", "tool": "create_plan"}
    assert opened(plan["n"], 1)["structuredContent"]["about"]["tool"] == "read_incident"
    for n, move in ((numbers[-1], 1), (numbers[0], -1), (0, 0), ("1", 0), (plan["n"], 5), (None, None), (plan["n"], [1])):
        assert "no longer in the log" in str(opened(n, move)), (n, move)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(studio, "CALLS", 3)
        short = poll(web)["desk"]
    assert sum(len(r["calls"]) for r in short["log"]) == 3 and short["more_calls"] == len(numbers) - 3
    use(web, "open_incident", incident_id=None)
    assert "no longer in the log" in str(opened(plan["n"]))  # the replay is closed, and its calls are gone
    assert start(web, FLOOD)["desk"]["log"][0]["calls"][0]["n"] > numbers[-1]


def test_a_refused_call_says_why():
    event = next(e for e in LOGGED if not e["ok"])
    line = studio.step(event)
    assert (
        not line["ok"]
        and line["title"] == "Refused: create_plan"
        and line["gist"].startswith("CHANGED_MEANWHILE")
        and event["result"] in drawn(event)
    )


def test_a_step_of_a_replay_opens_on_both_pages(web):
    desk = start(web, FLOOD)["desk"]
    seen = poll(web, page="/observer")["desk"]
    assert [s["n"] for s in seen["work"]] == [s["n"] for s in desk["work"]] and seen["log"] == []
    plan = next(s["n"] for s in desk["work"] if s["tool"] == "create_plan")

    def opened(page, n, work=True, move=0):
        return use(web, "show_call", page, n=n, move=move, work=work).json()

    pages = [opened(page, plan)["structuredContent"] for page in ("/", "/observer")]
    assert pages[0] == pages[1] and pages[0]["about"]["tool"] == "create_plan" and '"work": true' in json.dumps(pages[0]["view"])
    assert desk["last_work"] == seen["last_work"] == desk["work"][-1]["n"]
    assert "no longer in the log" in str(opened("/observer", plan, work=False))  # the log of the observer page is its own
    use(web, "open_incident", incident_id=None)
    poll(web, page="/observer")
    assert "no longer in the log" in str(opened("/observer", plan)) and "no longer in the log" in str(opened("/", plan))


def test_a_late_click_never_opens_a_call_of_another_log(web):
    """Both pages have calls of their own from before the replay, with the same numbers."""
    desks, opened = web.app.state.desks, []
    use(web, "open_incident", incident_id=None)
    poll(web, page="/observer")
    kept = {role: d.steps for role, d in desks.items()}
    try:
        for d in desks.values():
            d.steps = [studio.step(LOGGED[0]) | {"n": n, "event": LOGGED[0], "part": 0, "asked": "private"} for n in range(1, 400)]
        start(web, FLOOD)
        at = poll(web, page="/observer")["desk"]["work"][0]["n"]
        assert use(web, "show_call", "/observer", n=at, move=0, work=True).status_code == 200
        use(web, "open_incident", incident_id=None)
        for _ in ("before the observer page hears of the end", "after"):
            for page in ("/observer", "/"):
                opened += [str(use(web, "show_call", page, n=n, move=0, work=True).json()) for n in (1, at, 399)]
            poll(web, page="/observer")
        assert len(opened) == 12 and all("no longer in the log" in r for r in opened)
        assert use(web, "show_call", "/observer", n=1, move=0).json()["structuredContent"]  # its own log is still there
    finally:
        for role, d in desks.items():
            d.steps = kept[role]
