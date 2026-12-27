"""Make a copy of the saved runs for the web: files only, without a server, a key or an AI.

    uv run python publish.py        writes the folder site/, which any host for static files can serve

Each saved run is played once on the real MCP server, as a replay does it, and every answer that the browser would get is kept: what the page
shows and when, the windows of the tool log, the details of the places, and both decisions about the plan. host/src/recorded.js gives these
answers back. A click that was not recorded gets a plain refusal, never a made-up answer.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import json
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import evidence
import panels
import replay
import studio
import theme

HERE = Path(__file__).parent
LOOK = 0.05  # seconds between two looks at a run
LONGEST = 300  # seconds for one request
NOT_RECORDED = (
    "This change is not available in this recorded copy. Follow the steps in the saved run, or run Storm Desk on your own computer."
)
PRIVATE = re.compile(
    r"/Users/|/home/|/private/|/var/folders/|/tmp/|AIza[0-9A-Za-z_-]{20}|[\w.+-]+@[\w-]+\.\w{2,}"
)  # none of it may get into the copy
PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Storm Desk — Recorded demo</title>
<meta name="description" content="A training exercise with an AI agent, its MCP server, and a dashboard made with Prefab. This page plays saved runs.">
<style>html,body{margin:0;height:100%}iframe{display:block;border:0;width:100%;height:100%}
#wait{position:absolute;margin:40px;}LOADING_LOOK</style></head>
<body><p id="wait" role="status">Storm Desk is loading.<noscript> JavaScript is required.</noscript></p><iframe id="app" title="Storm Desk" sandbox="allow-scripts allow-forms"></iframe>
<script type="module" src="/recorded.js"></script></body></html>"""

# A host for static files must send these with the pages, as studio.py does. Cloudflare reads them from the file _headers.
HEADERS = f"""/
  Content-Security-Policy: {studio.HOST_POLICY}
  X-Content-Type-Options: nosniff
  Referrer-Policy: no-referrer
/app
  Content-Security-Policy: {studio.APP_POLICY}
  X-Content-Type-Options: nosniff
/data/*
  Cache-Control: public, max-age=31536000, immutable
"""

OURS = {"data", "site.json", "index.html", "app.html", "recorded.js", "_headers"}
# Prefab's page can also show a view that stands in its address. On a public address anybody could make a link that shows a false notice under
# our name. So its code is only text at first, and runs only inside our own page and without such an address.
LOCKED = """<script>
if (window !== window.top && !location.hash) {
  for (const code of document.querySelectorAll('script[type="text/plain"]')) {
    const run = document.createElement("script");
    run.type = "module";
    run.textContent = code.textContent;
    code.replaceWith(run);
  }
}
</script>"""


def locked(html: str) -> str:
    """Prefab's page, with its code asleep until LOCKED wakes it."""
    begins = '<script type="module" crossorigin>'
    if html.count(begins) != 1 or html.count("</body>") < 1:
        raise SystemExit("Prefab's page has changed. Check how it starts before you publish it.")
    at = html.rindex("</body>")
    return html[:at].replace(begins, '<script type="text/plain">') + LOCKED + html[at:]


def key(name: str, args: dict) -> str:
    """How the browser finds the answer to a click. The reason for
    declining is free text and the speed changes nothing, so they do not count. recorded.js does the same."""
    return (
        name
        + " "
        + json.dumps({k: args[k] for k in sorted(args) if k not in ("reason", "fast")}, separators=(",", ":"), ensure_ascii=False)
    )


class Site:
    """The folder. Large answers are files named after their content, so nothing is kept twice."""

    def __init__(self, folder: Path):
        self.folder = folder
        (folder / "data").mkdir(parents=True)

    def write(self, name: str, text: str) -> None:
        if found := PRIVATE.search(text.replace("\\/", "/")):
            raise SystemExit(f"{name} contains something private ({found[0][:12]}...). Nothing was published.")
        (self.folder / name).write_text(text, encoding="utf-8")

    def keep(self, value) -> str:
        text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        name = hashlib.sha256(text.encode()).hexdigest()[:16]
        if not (self.folder / "data" / f"{name}.json").exists():
            self.write(f"data/{name}.json", text)
        return name


class Camera:
    """Plays one saved run and keeps what the page gets. A scene begins with a click and ends when nothing changes any more."""

    def __init__(self, desk: studio.Desk, site: Site):
        self.desk, self.site, self.scenes = desk, site, []
        self.seen, self.known, self.calls = -1, set(), 0

    async def look(self, scene: dict, start: float) -> None:
        out = (await self.desk.tool("poll_desk", {"seen": self.seen}))["structuredContent"]
        if "desk" not in out:
            return
        self.seen, desk = out["event"], out["desk"]
        at = round((time.monotonic() - start) * panels.FAST, 1) if scene["frames"] else 0
        scene["frames"].append({"t": at, "main": self.site.keep(out["main"]), "desk": desk})
        if desk["incident_id"] and desk["revision"] not in self.known:
            self.known.add(desk["revision"])
            i = self.desk.incident_now
            for place in dict.fromkeys([p["id"] for p in i["places"]] + [g["place"] for g in i["gaps"]]):  # also what cannot be judged
                answer = await self.desk.tool("show_panel", {"incident_id": desk["incident_id"], "kind": "place", "item": place})
                if not answer["isError"]:
                    scene["places"][f"{desk['revision']} {place}"] = self.site.keep(answer)
        if desk["last_call"] != self.calls:
            self.calls = desk["last_call"]
            for work, steps in (("false", self.desk.steps), ("true", self.desk.played()[0])):
                scene["calls"][f"{self.calls} {work}"] = [
                    [s["n"], self.site.keep(await self.desk.tool("show_call", {"n": s["n"], "move": 0, "work": work == "true"}))]
                    for s in list(steps)
                ]

    async def click(self, name: str, args: dict, after: int | None) -> int:
        """The scene that a click begins, until the duty officer has finished. The run is played fast; the times are those of the real one."""
        scene = {"on": key(name, args), "after": after, "frames": [], "places": {}, "calls": {}}
        self.known, self.calls = set(), 0  # a decision can lead to the same revision in two ways
        start = time.monotonic()
        scene["answer"] = await self.desk.tool(name, args)
        if scene["answer"].get("isError"):
            raise SystemExit(f"{name} was refused: {scene['answer']['content'][0]['text']}")
        while self.desk.running:
            await self.look(scene, start)
            if time.monotonic() - start > LONGEST:
                raise SystemExit("A saved run did not end. Nothing was published.")
            await asyncio.sleep(LOOK)
        await self.look(scene, start)
        self.scenes.append(scene)
        return len(self.scenes) - 1


@contextlib.asynccontextmanager
async def stage_for(session: replay.Session | None):
    """A desk with an MCP server and a folder of its own."""
    with tempfile.TemporaryDirectory(prefix="storm-desk-film-") as folder:
        async with studio.desk_server(Path(folder), DESK_SOURCES="recorded") as (clients, tokens):
            pair = clients["coordinator"], clients["agent"]
            desk = studio.Desk("coordinator", *pair, SimpleNamespace(name="none"), Path(folder) / "logs", tokens, None, pair)
            desk.replays = {session.id: session} if session else {}
            yield desk, Path(folder)


async def film(session: replay.Session, site: Site) -> list[dict]:
    """A saved run from the start to both decisions."""
    async with stage_for(session) as (desk, folder):
        camera = Camera(desk, site)
        at = await camera.click("start_replay", {"replay": session.id, "fast": True}, None)
        while desk.replay.next:
            here = {"incident_id": desk.show["incident_id"]}
            if desk.replay.about["clock"]:
                at = await camera.click("advance_clock", here | {"base_revision": desk.revision}, at)
            at = await camera.click("ask", here | {"text": desk.replay.next}, at)
        if desk.replay.about["state"] != "ended":
            raise SystemExit(f"The saved run stopped: {desk.messages[-1]['text']} Nothing was published.")
        request = desk.incident_now["request"]
        if request and request["status"] == "waiting":
            shown = {"incident_id": desk.show["incident_id"], "request_id": request["id"], "fingerprint_shown": request["fingerprint"]}
            file = folder / f"{desk.show['incident_id']}.json"
            before = file.read_bytes()
            for decision in ("approve", "decline"):
                file.write_bytes(before)  # both start from the same state
                await desk.tool("poll_desk", {})
                await camera.click("decide", shown | {"decision": decision}, at)
        return camera.scenes


async def publish(folder: Path) -> dict:
    """Write everything into an empty folder and say what it holds."""
    site = Site(folder)
    films = {s.id: s for s in replay.sessions(replay.FOLDER)}
    of = {  # the longest run of each scenario
        name: max(
            (f for f in films.values() if s["request"].startswith(f.runs[0][0]["text"].split(":")[0])),
            key=lambda f: len(f.runs),
            default=None,
        )
        for name, s in evidence.SCENARIOS.items()
    }
    of = {name: f.id for name, f in of.items() if f}
    async with stage_for(None) as (desk, _):
        home = await desk.call("desk_home", {})
        home["structuredContent"] = panels.frame(True, of).to_json()
        first = (await desk.tool("poll_desk", {}))["structuredContent"]["desk"] | {"replays": []}
    scenes = dict(zip(of.values(), await asyncio.gather(*(film(films[i], site) for i in of.values())), strict=True))
    site.write(
        "site.json",
        json.dumps(
            {"home": home, "first": first, "fast": panels.FAST, "refused": NOT_RECORDED, "links": [panels.VIDEO], "films": scenes},
            ensure_ascii=False,
            separators=(",", ":"),
        ),
    )
    site.write("index.html", PAGE.replace("LOADING_LOOK", theme.LOADING))
    (folder / "app.html").write_text(locked(studio.get_renderer_html(mode="bundled")), encoding="utf-8")
    shutil.copy(HERE / "static" / "recorded.js", folder / "recorded.js")
    site.write("_headers", HEADERS)
    files = [f for f in folder.rglob("*") if f.is_file()]  # noqa: ASYNC240
    return {"scenes": {k: len(v) for k, v in scenes.items()}, "files": len(files), "bytes": sum(f.stat().st_size for f in files)}


def main() -> int:
    ask = argparse.ArgumentParser(description="Make a copy of the saved runs for the web.")
    ask.add_argument("--to", type=Path, default=HERE / "site")
    folder = ask.parse_args().to
    if folder.exists() and {f.name for f in folder.iterdir()} - OURS:
        print(f"{folder} holds something else, so it was left unchanged. Choose another folder with --to.", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(prefix="storm-desk-site-") as new:  # the old copy stays until the new one is complete
        made = asyncio.run(publish(Path(new) / "site"))
        shutil.rmtree(folder, ignore_errors=True)
        shutil.copytree(Path(new) / "site", folder)
    print(f"{folder}: {made['files']} files, {made['bytes'] / 1e6:.1f} MB, scenes: {', '.join(map(str, made['scenes'].values()))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
