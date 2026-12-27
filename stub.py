"""Canned answers for step 0. Steps 1 and 2 replace this file with sources.py and planning.py.
The river values are the real ones from the spec. How many people a crew moves is only a rough constant here."""

from __future__ import annotations

SCENARIOS = {
    "kerala-2018": {
        "slug": "kerala-flood",
        "words": "kerala",
        "date": "2018-08-14",
        "hazard": "flood",
        "title": "Kerala floods",
        "says": "Kerala, 14 August 2018 (flood)",
    },
    "nepal-2015": {
        "slug": "nepal-quake",
        "words": "kathmandu nepal",
        "date": "2015-04-25",
        "hazard": "earthquake",
        "title": "Nepal earthquake",
        "says": "Kathmandu, 25 April 2015 (earthquake)",
    },
}
LAST_DAY = "2018-08-15"
HIGH = {"aluva": 768, "chalakudy": 280, "chengannur": 302, "idukki": 155, "kottayam": 32}  # exceeded on 1% of the days, 1998-2017
RECORD = {"aluva": 1249, "chalakudy": 461, "chengannur": 552, "idukki": 236, "kottayam": 79}
FLOW = {
    "2018-08-13": {"aluva": 436, "chalakudy": 168, "chengannur": 127, "idukki": 77, "kottayam": 15},
    "2018-08-14": {"aluva": 816, "chalakudy": 298, "chengannur": 285, "idukki": 151, "kottayam": 21},
    "2018-08-15": {"aluva": 1655, "chalakudy": 595, "chengannur": 550, "idukki": 267, "kottayam": 46},
}
RAIN = {
    "2018-08-14": {"aluva": 73, "chalakudy": 114, "chengannur": 58, "idukki": 125, "kottayam": 86},
    "2018-08-15": {"aluva": 120, "chalakudy": 117, "chengannur": 111, "idukki": 214, "kottayam": 135},
}
PEOPLE = {"aluva": 400, "chalakudy": 300, "chengannur": 300, "idukki": 120, "kottayam": 150}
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
CITIES = [
    ("kathmandu", 7.9, 1442271),
    ("patan", 7.7, 183310),
    ("kirtipur", 7.7, 44632),
    ("bhaktapur", 7.5, None),
    ("panaoti", 7.4, 27602),
    ("bharatpur", 6.9, 107157),
]
PLAYBOOK = {
    "flood": "Reach places above their high level first. Do not send people to a shelter in an Extreme place. Say what you could not judge.",
    "earthquake": "Look first where shaking and population are both high. A missing population figure is not zero people.",
}


def judge(clock: str) -> tuple[list[dict], list[dict]]:
    """Levels and gaps for a day of the flood."""
    places = []
    for place, flow in FLOW[clock].items():
        level = "extreme" if flow > RECORD[place] else "high" if flow > HIGH[place] else "watch" if flow >= 0.9 * HIGH[place] else "normal"
        places.append(
            {
                "id": place,
                "level": level,
                "percent": round(100 * flow / HIGH[place]),
                "to_move": PEOPLE[place] * {"extreme": 2, "high": 1}.get(level, 0),
                "evidence": f"flow:{place}:{clock}",
            }
        )
    return sorted(places, key=lambda p: -p["percent"]), [{"place": "alappuzha", "why": "river too small for the model", "report": None}]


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
