"""Canned answers for planning. Step 2 replaces this file with planning.py.
How many people a crew moves is only a rough constant here."""

from __future__ import annotations

CREWS = {"boat-1": 546, "boat-2": 502, "boat-3": 460, "boat-4": 420, "reserve": 116}  # people per day, a constant for now
SHELTERS = {"aluva": 500, "kochi": 700, "thrissur": 600, "kottayam": 500}
NEAREST = {
    "aluva": ["aluva", "kochi", "thrissur", "kottayam"],
    "chalakudy": ["thrissur", "aluva", "kochi", "kottayam"],
    "chengannur": ["kottayam", "kochi", "aluva", "thrissur"],
    "idukki": ["kottayam", "aluva", "kochi", "thrissur"],
    "kottayam": ["kottayam", "kochi", "aluva", "thrissur"],
}
OPTIONS = {
    "most-people": (
        "Move the most people",
        [
            ("boat-1", "aluva", "kochi", 546),
            ("boat-2", "chalakudy", "kottayam", 500),
            ("boat-3", "idukki", "thrissur", 240),
            ("boat-4", "chengannur", "thrissur", 300),
            ("reserve", "chalakudy", "kochi", 98),
        ],
    ),
    "no-place-left-out": (
        "Leave no place out",
        [
            ("boat-1", "aluva", "kochi", 546),
            ("boat-2", "chengannur", "thrissur", 300),
            ("boat-3", "kottayam", "kochi", 150),
            ("boat-4", "idukki", "thrissur", 240),
            ("reserve", "chalakudy", "kottayam", 116),
        ],
    ),
    "finish-places": (
        "Finish as many places as possible",
        [
            ("boat-1", "chalakudy", "kochi", 502),
            ("boat-2", "chengannur", "thrissur", 300),
            ("boat-3", "kottayam", "kochi", 150),
            ("boat-4", "idukki", "thrissur", 240),
            ("reserve", "chalakudy", "kottayam", 98),
        ],
    ),
}
PLAYBOOK = {
    "flood": "Reach places above their high level first. Do not send people to a shelter in an Extreme place. Say what you could not judge.",
    "earthquake": "Look first where shaking and population are both high. A missing population figure is not zero people.",
}


def left_behind(need: dict, moved: dict) -> list[str]:
    """Both numbers in words, because "598 of 600" alone was once read as 598 left behind."""
    return [f"{p}: {moved[p]} of {n} moved, {n - moved[p]} left behind" for p, n in need.items() if moved[p] < n]


def check(plan: dict, incident: dict) -> dict:
    """The plan with its conflicts and shortfalls worked out again."""
    need = {p["id"]: p["to_move"] for p in incident["places"]}
    unsafe = {p["id"] for p in incident["places"] if p["level"] == "extreme"}
    conflicts = [f"it uses evidence from {plan['evidence_clock']}"] if plan["evidence_clock"] != incident["clock"] else []
    conflicts += [f"the shelter in {s} is in an Extreme area" for s in sorted({a["shelter"] for a in plan["actions"]} & unsafe)]
    moved = {p: sum(a["people"] for a in plan["actions"] if a["place"] == p) for p in need}
    return plan | {
        "conflicts": conflicts,
        "shortfalls": left_behind(need, moved),
    }


def fill(wanted: list[dict], incident: dict) -> list[dict]:
    """The AI says which crew goes where. The numbers are filled in here."""
    need = {p["id"]: p["to_move"] for p in incident["places"]}
    unsafe = {p["id"] for p in incident["places"] if p["level"] == "extreme"}
    room, out = dict(SHELTERS), []
    for a in wanted:
        left = need[a["place"]] - sum(x["people"] for x in out if x["place"] == a["place"])
        shelter = a.get("shelter") or next((s for s in NEAREST[a["place"]] if s not in unsafe and room[s] > 0), "kochi")
        people = max(0, min(CREWS[a["crew"]], left, room[shelter]))
        room[shelter] -= people
        out.append({"crew": a["crew"], "place": a["place"], "shelter": shelter, "people": people})
    return out
