"""Every text that SPEC.md promises in section 9 is produced here for real, and compared with the table."""

import json
import random
import re

import pytest
from conftest import FIRST, ROOT
from fastmcp.exceptions import ToolError

import desk_server
import sources
import store

ROWS = dict(
    re.findall(
        r"^\| ([^|]+?) \| `([A-Z_]+: .+?)` \|$", (ROOT / "SPEC.md").read_text(encoding="utf-8").split("## 9.")[1].split("## 10.")[0], re.M
    )
)


def same(text: str) -> str:
    """Without what differs from one incident to the next: its id and its revisions."""
    return re.sub(r"revision \d+", "revision #", re.sub(r"(flood|quake)-[0-9a-f]{8}", r"\1-#", text))


def ready(flood, *, conflict=False):
    flood.step("rank_flood_places"), flood.step("create_plan", name="First response", actions=FIRST)
    if conflict:
        flood.step("advance_clock", role="coordinator")


def closed(desk, flood):
    ready(flood)
    return desk("agent", "apply_repair", incident_id=flood.id, base_revision=3, option="most-people")


def observer(desk, flood):
    return desk("observer", "assign_crew", incident_id=flood.id, base_revision=1, plan="1", crew="boat-1", place="aluva")


def the_ai_approves(desk, flood):
    return desk("agent", "decide", incident_id=flood.id, request_id="r", fingerprint_shown="f", decision="approve")


def unsafe(desk, flood):
    ready(flood, conflict=True)
    return desk("agent", "assign_crew", incident_id=flood.id, base_revision=4, plan="1", crew="boat-1", place="aluva", shelter="aluva")


def conflict(desk, flood):
    ready(flood, conflict=True)
    return desk("agent", "submit_plan", incident_id=flood.id, base_revision=4, reason="x")


def outdated(desk, flood):
    ready(flood)
    flood.step("submit_plan", reason="x")
    r = desk("coordinator", "poll_desk", incident_id=flood.id)[1]["incident"]["request"]
    flood.step("assign_crew", plan="1", crew="boat-2", place=None)
    return desk("coordinator", "decide", incident_id=flood.id, request_id=r["id"], fingerprint_shown=r["fingerprint"], decision="approve")


def again(desk, flood):
    ready(flood)
    flood.step("submit_plan", reason="x")
    r = desk("coordinator", "poll_desk", incident_id=flood.id)[1]["incident"]["request"]
    shown = {"incident_id": flood.id, "request_id": r["id"], "fingerprint_shown": r["fingerprint"]}
    assert desk("coordinator", "decide", **shown, decision="approve")[0]
    return desk("agent", "submit_plan", incident_id=flood.id, base_revision=5, reason="x")


def changed(desk, flood):
    ready(flood)
    return desk("agent", "update_incident", incident_id=flood.id, base_revision=1, goal="x")


def no_scenario(desk, flood):
    return desk("agent", "create_incident", place="Chennai", date="2015-12-01", goal="x")


def the_end(desk, flood):
    ready(flood, conflict=True)
    return desk("coordinator", "advance_clock", incident_id=flood.id, base_revision=4)


def wrong(desk, flood):
    ready(flood)
    return desk("agent", "assign_crew", incident_id=flood.id, base_revision=3, plan="1", crew="boat-1")


def unknown(desk, flood):
    return desk("agent", "call_tool", name="assign_boat", arguments={})


CASES = {
    "Closed pack": closed,
    "Observer": observer,
    "AI tries to approve": the_ai_approves,
    "Unsafe shelter": unsafe,
    "Submission with a conflict": conflict,
    "Submitted again after approval": again,
    "Outdated approval": outdated,
    "File changed": changed,
    "No such scenario": no_scenario,
    "End of the exercise": the_end,
    "Wrong arguments": wrong,
    "Unknown tool": unknown,
}


def test_the_table_and_the_cases_are_complete():
    assert set(ROWS) == set(CASES) | {"Source fails, no copy"}


@pytest.mark.parametrize("case", CASES)
def test_the_promised_text_arrives_unchanged(desk, flood, case):
    ok, text = CASES[case](desk, flood)
    assert not ok and same(text) == same(ROWS[case])


def test_a_source_that_fails_without_a_copy(monkeypatch, tmp_path):
    """In this process, because it needs a source that is too slow. The clock does not move and nothing is saved."""
    monkeypatch.setenv("DESK_SOURCES", "live")
    monkeypatch.setattr(store, "DATA", tmp_path)
    monkeypatch.setattr(sources, "copy_of", lambda *_: tmp_path / "nothing")

    def slow(*_):
        raise TimeoutError

    monkeypatch.setattr(sources, "fetch", slow)
    made = desk_server.create_incident("Kerala", "2018-08-14", "x")
    before = store.load(made["incident_id"])
    with pytest.raises(ToolError) as e:
        desk_server.advance_clock(made["incident_id"], 1)
    assert str(e.value) == ROWS["Source fails, no copy"] and store.load(made["incident_id"]) == before


NONSENSE = [
    None,
    "",
    0,
    -1,
    1e308,
    True,
    [],
    {},
    "{{ desk }}",
    "../../etc/passwd",
    "a" * 5000,
    "\x00",
    "💧",
    [None],
    "1",
    2,
    3,
    "aluva",
    ["numbers"],
]


def test_nonsense_gets_a_coded_answer_and_breaks_no_file(desk, flood):
    """400 random calls over all tools and roles, with the seed fixed so that a failure can be repeated."""
    flood.step("rank_flood_places")
    pick, codes = random.Random(4), set()  # noqa: S311 - not a secret
    for _ in range(400):
        name, role = pick.choice(list(desk_server.RULES)), pick.choice(["observer", "agent", "coordinator"])
        args = dict(desk_server.RULES[name]["example"])
        if "incident_id" in args:
            args["incident_id"] = flood.id
        for k in args:
            if pick.random() < 0.3:
                args[k] = pick.choice(NONSENSE)
        ok, answer = desk(role, name, **args)
        if not ok:
            assert re.match(r"[A-Z]+(_[A-Z]+)*: ", answer) and "Traceback" not in answer, (role, name, args, answer)
            codes.add(answer.split(":")[0])
    assert len(codes) >= 6
    for text in desk.files().values():
        json.loads(text)
    ok, view = desk("observer", "open_dashboard", incident_id=flood.id, headline="x", panels=["numbers", "chart", "places", "plan", "gaps"])
    assert ok, view
