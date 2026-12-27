"""The real server over real HTTP, with three real tokens. No LLM and no internet."""

import asyncio
import json
import os
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastmcp import Client

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
os.environ["DESK_SOURCES"] = "recorded"  # no test uses the internet; the server of the page tests inherits this


@pytest.fixture(scope="session")
def server(tmp_path_factory):
    data = tmp_path_factory.mktemp("incidents")
    tokens = {r: secrets.token_urlsafe(24) for r in ("observer", "agent", "coordinator")}
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    log = (data / "server.log").open("w")
    process = subprocess.Popen(
        [sys.executable, str(ROOT / "desk_server.py"), "--port", str(port)],
        stdout=log,
        stderr=log,
        env={
            "PATH": os.environ["PATH"],
            "DESK_SOURCES": "recorded",
            "DESK_TOKENS": json.dumps(tokens),
            "DESK_DATA": str(data),
            "FASTMCP_ENV_FILE": os.devnull,
        },
    )
    for _ in range(100):
        if process.poll() is not None:
            break
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                break
        time.sleep(0.1)
    assert process.poll() is None, (data / "server.log").read_text()
    yield SimpleNamespace(url=f"http://127.0.0.1:{port}/mcp", tokens=tokens, data=data)
    process.terminate()
    process.wait(10)


@pytest.fixture
def desk(server):
    """desk(role, tool, **arguments) -> (worked, answer). With proxy=True the call goes through call_tool."""

    def run(role, name, /, proxy=False, **args):
        async def go():
            async with Client(server.url, auth=server.tokens[role]) as c:
                r = await (
                    c.call_tool("call_tool", {"name": name, "arguments": args}, raise_on_error=False)
                    if proxy
                    else c.call_tool(name, args, raise_on_error=False)
                )
                text = r.content[0].text if r.content else ""
                return not r.is_error, (r.structured_content or {}) if not r.is_error else text

        return asyncio.run(go())

    run.files = lambda: {p.name: p.read_bytes() for p in server.data.glob("*.json")}
    run.server = server
    return run


@pytest.fixture
def flood(desk):
    """A fresh flood incident: (id, a function that calls a changing tool with the current revision)."""
    ok, made = desk("agent", "create_incident", place="Kerala", date="2018-08-14", goal="Reach the places in danger first")
    assert ok, made
    now = {"revision": made["revision"]}

    def step(name, /, role="agent", **args):
        ok, answer = desk(role, name, incident_id=made["incident_id"], base_revision=now["revision"], **args)
        assert ok, answer
        now["revision"] = answer["revision"]
        return answer

    return SimpleNamespace(id=made["incident_id"], step=step, now=now)


FIRST = [{"crew": "boat-1", "place": "aluva"}, {"crew": "boat-2", "place": "chalakudy"}]
