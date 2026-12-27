"""One JSON file per incident, written atomically under a lock."""

from __future__ import annotations

import json
import os
import re
import secrets
import tempfile
from contextlib import contextmanager
from pathlib import Path

from fastmcp.exceptions import ToolError
from filelock import FileLock, Timeout

DATA = Path(os.environ.get("DESK_DATA") or Path(__file__).parent / "data" / "incidents")
ID = re.compile(r"[a-z0-9-]{1,40}-[0-9a-f]{8}")


def file(incident_id: str) -> Path:
    path = DATA / f"{incident_id}.json"
    if not isinstance(incident_id, str) or not ID.fullmatch(incident_id) or not path.is_file():
        raise ToolError(
            f"NO_INCIDENT: There is no incident {str(incident_id)[:60]!r}. Nothing was changed. Call list_incidents to see the saved ones, or create_incident to open a new one."
        )
    return path


def load(incident_id: str) -> dict:
    path = file(incident_id)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError as e:
        raise ToolError(
            f"DAMAGED_FILE: {path.name} cannot be read. It was left as it is. Use another incident, and tell the user that this file needs repair."
        ) from e


def save(incident: dict) -> None:
    """A crash leaves the old file or the new one, never half of one."""
    DATA.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=DATA, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(incident, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, DATA / f"{incident['id']}.json")
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def check_revision(incident: dict, base_revision) -> None:
    if base_revision != incident["revision"]:
        raise ToolError(
            f"CHANGED_MEANWHILE: The incident is at revision {incident['revision']}; you sent revision {base_revision}. Nothing was saved. Call read_incident, look at what changed, then try again."
        )


@contextmanager
def lock():
    DATA.mkdir(parents=True, exist_ok=True)
    held = FileLock(DATA / ".lock", timeout=10)
    try:
        held.acquire()
    except Timeout as e:
        raise ToolError("BUSY: Another change is being saved. Nothing was changed. Try again.") from e
    try:
        yield
    finally:
        held.release()


@contextmanager
def change(incident_id: str, base_revision: int, by: str, what: str):
    """Change an incident. The revision is compared under the lock, so whatever the guard checked for it still holds.
    Nothing is saved if the block raises."""
    with lock():
        incident = load(incident_id)
        check_revision(incident, base_revision)
        yield incident
        incident["revision"] += 1
        incident["history"].append({"revision": incident["revision"], "by": by, "what": what})
        save(incident)


def create(slug: str, fields: dict, by: str) -> dict:
    incident = (
        {"id": f"{slug}-{secrets.token_hex(4)}", "revision": 1}
        | fields
        | {
            "places": [],
            "gaps": [],
            "plans": [],
            "chosen_plan": None,
            "request": None,
            "released": None,
            "history": [{"revision": 1, "by": by, "what": "opened the incident"}],
        }
    )
    with lock():
        save(incident)
    return incident


def every() -> list[dict]:
    """The good files only."""
    out = []
    for path in sorted(DATA.glob("*.json")):
        try:
            out.append(json.loads(path.read_text(encoding="utf-8")))
        except ValueError:
            continue
    return out
