"""The copy for the web: every click that it offers has an answer, and nothing private gets into it."""

import asyncio
import json
import re

import pytest

import panels
import publish
import studio


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    folder = tmp_path_factory.mktemp("web") / "site"
    with pytest.MonkeyPatch.context() as m:
        m.setattr(panels, "FAST", 200)  # the saved waits of Gemini are not needed here
        asyncio.run(publish.publish(folder))
    return folder


@pytest.fixture(scope="module")
def films(site):
    """The flood with its decision, then the earthquake."""
    found = json.loads((site / "site.json").read_text())["films"].values()
    return sorted(found, key=len, reverse=True)


def every(tree, kind, key="action"):
    """All parts of a view with this action or type."""
    if isinstance(tree, dict):
        if tree.get(key) == kind:
            yield tree
        tree = list(tree.values())
    if isinstance(tree, list):
        for x in tree:
            yield from every(x, kind, key)


def kept(site, name):
    return json.loads((site / "data" / f"{name}.json").read_text())


def test_the_saved_runs_are_there_from_the_start_to_both_decisions(films):
    flood, quake = films
    names = [s["on"].split(" ")[0] for s in flood]
    assert names == ["start_replay", "advance_clock", "ask", "ask", "ask", "decide", "decide"]
    assert [s["after"] for s in flood] == [None, 0, 1, 2, 3, 4, 4]  # both decisions follow the same scene
    assert [s["on"].split(" ")[0] for s in quake] == ["start_replay"]


def test_each_scene_starts_at_once_and_comes_to_an_end(films):
    for s in (s for f in films for s in f):
        times = [f["t"] for f in s["frames"]]
        assert times[0] == 0 and times == sorted(times)
        assert not s["frames"][-1]["desk"]["running"]
        assert not s["answer"].get("isError")


def test_every_file_that_the_browser_may_ask_for_exists(site, films):
    wanted = set()
    for s in (s for f in films for s in f):
        wanted |= {f["main"] for f in s["frames"] if f["main"]} | set(s["places"].values()) | {n for c in s["calls"].values() for _, n in c}
    assert len(wanted) > 100 and all((site / "data" / f"{n}.json").is_file() for n in wanted)


def test_the_buttons_on_the_page_lead_to_the_next_scene(site, films):
    """The browser finds the next scene by the name and the arguments of the button, so they must be the same."""
    for film in films:
        for n, s in enumerate(film):
            last = s["frames"][-1]
            offered = set()
            for call in every(kept(site, last["main"]), "toolCall"):
                args = call.get("arguments", {})
                offered.add(publish.key(call["tool"], args))
            for after in (x for x in film if x["after"] == n and not x["on"].startswith("ask ")):
                assert after["on"] in offered
            for after in (x for x in film if x["after"] == n and x["on"].startswith("ask ")):
                want = json.loads(after["on"][4:])  # from the button Continue, or from Next day
                told = last["desk"]["replay"]["next"]
                assert want == {"incident_id": last["desk"]["incident_id"], "text": told}


def test_each_listed_call_and_place_can_be_opened(site, films):
    for s in (s for f in films for s in f):
        for f in s["frames"]:
            desk = f["desk"]
            for work, listed in (("false", [c for r in desk["log"] for c in r["calls"]]), ("true", desk["work"])):
                known = {n for n, _ in s["calls"].get(f"{desk['last_call']} {work}", [])}
                assert {c["n"] for c in listed} <= known
        desk = s["frames"][-1]["desk"]
        places = {c["arguments"]["item"] for c in every(kept(site, s["frames"][-1]["main"]), "toolCall") if c["tool"] == "show_panel"}
        assert places and all(f"{desk['revision']} {p}" in s["places"] for p in places)


def test_the_page_promises_only_what_it_can_do(site):
    text = (site / "site.json").read_text()
    start = json.loads(text)["home"]["structuredContent"]
    assert "Send" not in [b.get("label") for b in every(start["view"], "Button", "type")][:4]
    assert "Try the flood" not in text and "Add your own scenario" not in text and "The tools actually run again" not in text
    assert '"ai":false' not in text  # or it would say that a key is missing
    assert panels.RECORDED in text and panels.THE_END in text


def test_the_link_to_the_video_is_one_that_the_host_page_may_open(site):
    copy = json.loads((site / "site.json").read_text())
    assert {a["url"] for a in every(copy["home"], "openLink")} == set(copy["links"]) == {panels.VIDEO}


def test_nothing_private_gets_in(site):
    for f in site.rglob("*"):
        if f.is_file() and f.name not in ("app.html", "recorded.js"):  # Prefab's own page, and our code with a library
            assert not publish.PRIVATE.search(f.read_text()), f.name


@pytest.mark.parametrize("secret", ["/Users/someone/x", "/var/folders/ab/x", "a.b@example.org", "AIza" + "x" * 35])
def test_something_private_stops_it(tmp_path, secret):
    with pytest.raises(SystemExit, match="something private"):
        publish.Site(tmp_path / "s").keep({"text": secret})
    assert not list((tmp_path / "s" / "data").iterdir())


def test_the_app_is_locked_in_as_on_this_computer(site):
    said = (site / "_headers").read_text()
    assert studio.HOST_POLICY in said and studio.APP_POLICY in said


def test_prefabs_page_does_not_run_by_itself(site):
    """It can show a view from its address, so on a public address it may only run inside our page."""
    page = (site / "app.html").read_text()
    assert '<script type="module"' not in page.split("<body>")[0][:2000] and page.count('<script type="text/plain">') == 1
    assert page.rindex("window !== window.top && !location.hash") > page.index('<script type="text/plain">')
    with pytest.raises(SystemExit, match="has changed"):
        publish.locked("<html><body></body></html>")


def test_the_kept_choices_carry_the_id_of_the_incident(site):
    """recorded.js gives each run a new id by replacing the end of this one. So the end must stand in the names of the choices."""
    for film in json.loads((site / "site.json").read_text())["films"].values():
        end = film[0]["frames"][-1]["desk"]["incident_id"][-8:]
        assert re.fullmatch("[0-9a-f]{8}", end)
        for scene in film:
            for frame in scene["frames"]:
                page = (site / "data" / f"{frame['main']}.json").read_text() if frame["main"] else ""
                assert all(end in name for name in re.findall(r'"name": ?"((?:pick|at)_[^"]+)"', page))


def test_another_folder_is_never_replaced(tmp_path, monkeypatch, capsys):
    (tmp_path / "site.json").write_text("{}")  # looks like ours, but there is more in it
    (tmp_path / "mine.txt").write_text("keep me")
    monkeypatch.setattr("sys.argv", ["publish.py", "--to", str(tmp_path)])
    assert publish.main() == 2 and (tmp_path / "mine.txt").read_text() == "keep me"
