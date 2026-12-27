"""Crews, shelters and plans: capacity, checks, and the best repairs. Plain Python, no AI. Everything here is simulated.

One crew serves one place and one shelter for the whole day. The AI says which crew goes where; the numbers are worked out here.
"""

from __future__ import annotations

from collections import Counter
from datetime import date
from functools import lru_cache
from itertools import combinations, permutations, product

import evidence

NEARLY = 0.99  # "Move the most people" may give up this little of the maximum to leave fewer places out
NAMES = {
    "most-people": "Move the most people",
    "no-place-left-out": "Leave no place out",
    "finish-places": "Finish as many places as possible",
}


def day(clock: str) -> str:
    d = date.fromisoformat(clock[:10])
    return f"{d.day} {d:%B}"


@lru_cache
def capacity(scenario_id: str) -> dict[str, dict[str, int]]:
    """How many people each crew can move from each place in one day, after its preparation and its drive there."""
    s = evidence.SCENARIOS[scenario_id]
    r = s["rules"]

    def hours(crew: dict, place: dict) -> float:
        return r["hours"] - crew["ready_after_hours"] - r["detour"] * evidence.km(crew, place) / r["km_per_hour"]

    return {
        c["id"]: {p["id"]: max(0, int(r["people_per_hour"] * hours(c, p))) for p in s["places"] if evidence.judged(p)} for c in s["crews"]
    }


def needs(incident: dict) -> dict[str, int]:
    return {p["id"]: p["to_move"] for p in incident["places"]}


def unsafe(incident: dict) -> set[str]:
    return {p["id"] for p in incident["places"] if p["level"] == "extreme"}


@lru_cache
def nearest(scenario_id: str, place: str) -> list[str]:
    s = evidence.SCENARIOS[scenario_id]
    here = next(p for p in s["places"] if p["id"] == place)
    return [x["id"] for x in sorted(s["shelters"], key=lambda x: evidence.km(here, x))]


def count(n: int, what: str) -> str:
    return f"{n} {what}{'s' * (n != 1)}"


def moved(plan: dict, need: dict) -> dict[str, int]:
    return {p: sum(a["people"] for a in plan["actions"] if a["place"] == p) for p in need}


def left_behind(need: dict, got: dict) -> list[str]:
    """Both numbers in words, because "598 of 600" alone was once read as 598 left behind."""
    return [f"{p}: {got[p]} of {n} moved, {n - got[p]} left behind" for p, n in need.items() if got[p] < n]


def fill(incident: dict, tasks: list[dict]) -> list[dict]:
    """People and shelters for "this crew goes there". The strongest crew of a place comes first, whatever the order of the tasks."""
    can, left, closed = capacity(incident["scenario"]), needs(incident), unsafe(incident)
    room = {s["id"]: s["beds"] for s in evidence.SCENARIOS[incident["scenario"]]["shelters"]}
    out = {}
    for t in sorted(tasks, key=lambda t: (-can[t["crew"]][t["place"]], t["crew"])):
        crew, place = t["crew"], t["place"]
        load = min(can[crew][place], left[place])
        safe = [s for s in nearest(incident["scenario"], place) if s not in closed]
        shelter = t.get("shelter") or next((s for s in safe if room[s] >= load), max(safe, key=room.get))
        people = min(load, room[shelter])
        left[place] -= people
        room[shelter] -= people
        out[crew] = {"crew": crew, "place": place, "shelter": shelter, "people": people}
    return [out[c] for c in can if c in out]


def check(plan: dict, incident: dict) -> dict:
    """The plan with its conflicts, its shortfalls, and the crews that move nobody."""
    need, closed, acts, can = needs(incident), unsafe(incident), plan["actions"], capacity(incident["scenario"])
    beds = {s["id"]: s["beds"] for s in evidence.SCENARIOS[incident["scenario"]]["shelters"]}
    used = Counter()
    for a in acts:
        used[a["shelter"]] += a["people"]
    conflicts = [f"it uses evidence from {day(plan['evidence_clock'])}"] if plan["evidence_clock"] != incident["clock"] else []
    conflicts += [f"the shelter in {s} is in an Extreme area" for s in sorted(used.keys() & closed)]
    conflicts += [f"the shelter in {s} has {beds[s]} beds for {n} people" for s, n in used.items() if n > beds[s]]
    conflicts += [f"{c} has more than one task" for c, n in Counter(a["crew"] for a in acts).items() if n > 1]
    conflicts += [
        f"{a['crew']} can move {can[a['crew']][a['place']]} people from {a['place']}, not {a['people']}"
        for a in acts
        if a["people"] > can[a["crew"]][a["place"]]
    ]
    conflicts += [f"it moves {n} people from {p}, but only {need[p]} have to move" for p, n in moved(plan, need).items() if n > need[p]]
    if not sum(used.values()):
        conflicts.append("it moves nobody")
    idle = [f"{a['crew']} moves nobody from {a['place']}" for a in acts if not a["people"]]
    return plan | {"conflicts": conflicts, "shortfalls": left_behind(need, moved(plan, need)), "idle": idle}


# ---------- the best repairs ----------
def most(crews: list[tuple[str, int, str]], need: dict, beds: dict) -> int:
    """The largest number of people that crews (place, people per day, shelter) can move. Exact: it is the smallest cut,
    so no split of the people between the crews can do better."""
    places = {p for p, _, _ in crews}
    return min(
        sum(beds[s] for s in full) + sum(min(need[p], sum(n for q, n, s in crews if q == p and s not in full)) for p in places)
        for size in range(len(beds) + 1)
        for full in combinations(beds, size)
    )


def split(crews: list[tuple[str, int, str]], need: dict, beds: dict) -> list[int]:
    """People for each crew, so that the total is the largest possible and, among those, most places are finished.
    Filling the crews one after the other reaches the maximum in at least one order."""
    best = None
    for order in permutations(range(len(crews))):
        left, room, got = dict(need), dict(beds), [0] * len(crews)
        for i in order:
            place, can, shelter = crews[i]
            got[i] = min(can, left[place], room[shelter])
            left[place] -= got[i]
            room[shelter] -= got[i]
        score = (sum(got), sum(not left[p] for p in need))
        if best is None or score > best[0]:
            best = (score, got)
    return best[1]


@lru_cache(maxsize=64)
def search(scenario_id: str, need_of: tuple, closed: tuple, now: tuple) -> dict[str, tuple]:
    """The best assignment for each goal: {option: (actions, most people possible at all)}. `now` is where the crews of the chosen plan go;
    of equally good assignments, the one that sends fewest crews to another place wins.

    Two shortcuts that hold for this exercise, and that the tests pin: a place counts as left out when no crew goes there, and ways that
    finish the same number of places are compared by the most people they could move."""
    need, can = {p: n for p, n in need_of if n}, capacity(scenario_id)
    beds = {s["id"]: s["beds"] for s in evidence.SCENARIOS[scenario_id]["shelters"] if s["id"] not in closed}
    ways = []
    for where in product([None, *need], repeat=len(can)):
        by_place = Counter()
        for crew, p in zip(can, where, strict=True):
            if p:
                by_place[p] += can[crew][p]
        if any(p and not can[c][p] for c, p in zip(can, where, strict=True)):
            continue  # sends a crew that cannot move anyone
        bound = min(sum(min(need[p], n) for p, n in by_place.items()), sum(beds.values()))
        changes = sum(a != b for a, b in zip(where, now, strict=True))
        ways.append((where, len(need) - len(by_place), sum(n >= need[p] for p, n in by_place.items()), bound, changes))

    def crews(where: tuple, shelters: tuple) -> list:
        to = iter(shelters)
        return [(p, can[c][p], next(to)) for c, p in zip(can, where, strict=True) if p]

    def total(where: tuple, only: tuple = ()) -> int:
        """The best of all shelter choices. With `only`, the people from other places do not count."""
        want, best = {p: n for p, n in need.items() if not only or p in only}, 0
        some = [(p, can[c][p]) for c, p in zip(can, where, strict=True) if p in want]
        bound = min(sum(min(want[p], sum(n for q, n in some if q == p)) for p in want), sum(beds.values()))
        for shelters in product(beds, repeat=len(some)):
            best = max(best, most([(p, n, s) for (p, n), s in zip(some, shelters, strict=True)], want, beds))
            if best == bound:
                break
        return best

    def pick(some: list) -> tuple[int, tuple | None]:
        """The most people among these ways, and the way that changes fewest crews."""
        key, best = (0,), None
        for where, _, _, bound, changes in sorted(some, key=lambda w: (-w[3], w[4])):
            if bound < key[0]:
                break
            this = (total(where), -changes, -sum(p is not None for p in where))
            if this > key:
                key, best = this, where
        return key[0], best

    top = pick(ways)[0]
    if not top:
        return {}
    chosen = {}
    for out in range(len(need) + 1):  # the fewest places left out
        people, where = pick([w for w in ways if w[1] == out])
        if people:
            chosen.setdefault("no-place-left-out", (where, ()))
        if people >= NEARLY * top:
            chosen["most-people"] = (where, ())
            break
    for done in range(len(need), 0, -1):  # the most places finished
        best = (0, None, ())
        for only in combinations(need, done):
            whole = sum(need[p] for p in only)
            some = [w for w in ways if w[2] >= done and total(w[0], only) == whole]
            people, where = pick(some)
            if people > best[0]:
                best = (people, where, only)
        if best[1]:
            chosen["finish-places"] = best[1:]
            break

    def finished(where: tuple, only: tuple) -> tuple:
        """Shelters and people for the chosen way: the most people, then the most places finished, then the shortest way to the shelters."""
        some, best = [(c, p) for c, p in zip(can, where, strict=True) if p], None
        for shelters in product(beds, repeat=len(some)):
            people = split(crews(where, shelters), need, beds)
            got = Counter()
            for (_, p), n in zip(some, people, strict=True):
                got[p] += n
            far = sum(nearest(scenario_id, p).index(s) for (_, p), s in zip(some, shelters, strict=True))
            score = (all(got[p] == need[p] for p in only), sum(people), sum(got[p] == need[p] for p in need), -far)
            if best is None or score > best[0]:
                best = (score, [(c, p, s, n) for (c, p), s, n in zip(some, shelters, people, strict=True)])
        return tuple(best[1])

    return {name: finished(*chosen[name]) for name in NAMES if name in chosen} | {"": top}


def options(incident: dict) -> tuple[list[dict], int]:
    """The best plan for each goal, and the most people that any plan could move today. Two goals with the same plan count once."""
    now = next((p for p in incident["plans"] if p["id"] == incident["chosen_plan"]), {"actions": []})
    at = {a["crew"]: a["place"] for a in now["actions"]}
    need, crews = needs(incident), capacity(incident["scenario"])
    found = dict(
        search(incident["scenario"], tuple(sorted(need.items())), tuple(sorted(unsafe(incident))), tuple(at.get(c) for c in crews))
    )
    top, out, seen = found.pop("", 0), [], set()
    for key, actions in found.items():
        if actions not in seen:
            seen.add(actions)
            acts = [{"crew": c, "place": p, "shelter": s, "people": n} for c, p, s, n in actions]
            out.append({"option": key, "name": NAMES[key], "actions": acts})
    return out, top
