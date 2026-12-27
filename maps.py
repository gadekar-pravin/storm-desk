"""The map of a flood: who is left behind, and which shelter the others go to. One drawing for each plan or repair.
And the earthquakes after the main one, because the ready chart cannot name a dot."""

from collections import defaultdict
from html import escape
from itertools import pairwise
from math import ceil, dist, floor, hypot, sqrt

import evidence
import planning
from theme import COAST, CREWS, DANGER, INK, LAND, LINE, NARROW, PAPER, QUIET, SEA, WATER, stroke

WIDTH, HEIGHT, DEGREE = 520, 745, 420  # DEGREE: this many units for one degree. Near the equator, east and north are equal enough.
BIGGEST = 28  # the radius for the largest number of people that any place can have to move


def draw(i: dict, actions: list[dict] | None) -> str:
    """Without a plan (None), the circles only say how many people have to move."""
    s, need, closed = evidence.SCENARIOS[i["scenario"]], planning.needs(i), planning.unsafe(i)
    got = planning.moved({"actions": actions or []}, need)
    top = 2 * max(p.get("people", 0) for p in s["places"])
    side = s["map"]["labels"]

    def at(lon: float, lat: float) -> tuple[float, float]:
        return round((lon - s["map"]["west"]) * DEGREE, 1), round((s["map"]["north"] - lat) * DEGREE, 1)

    def radius(people: int) -> float:
        return round(BIGGEST * sqrt(people / top), 1)

    spots = {p["id"]: (*at(p["lon"], p["lat"]), max(8, radius(need.get(p["id"], 0)))) for p in s["places"]}
    shelters, words = {}, []
    for h in s["shelters"]:  # a shelter in a ranked place stands beside its circle
        x, y = at(h["lon"], h["lat"])
        shelters[h["id"]] = (x + spots[h["id"]][2] + 22, y) if h["id"] in spots else (x, y)
        if h["id"] not in spots:
            words.append(label(x, y, 8, side.get(h["id"], "right"), [(f"{h['id'].title()} shelter", INK)]))
    for p in i["places"]:
        x, y, r = spots[p["id"]]
        left = need[p["id"]] - got[p["id"]]
        says = (
            (p["level"].capitalize(), QUIET)
            if not need[p["id"]]
            else (f"{need[p['id']]} to move", INK)
            if actions is None
            else (f"{left} left behind", DANGER)
            if left
            else ("all moved", QUIET)
        )
        words.append(
            label(
                x,
                y,
                r + (32 if p["id"] in shelters else 0),
                side.get(p["id"], "right"),
                [(f"{p['id'].title()} {p['percent']}%", INK), says],
            )
        )
    for g in i["gaps"]:
        x, y, r = spots[g["place"]]
        words.append(label(x, y, r, side.get(g["place"], "right"), [(g["place"].title(), INK), ("cannot be judged", INK)]))

    shore = [at(*c) for c in s["map"]["coast"]]
    crews, routes, texts, used = [c["id"] for c in s["crews"]], [], [b for _, b in words], defaultdict(list)
    for a in actions or []:
        if a["people"]:
            (x, y, _), end, wide = spots[a["place"]], shelters[a["shelter"]], max(3, a["people"] / 60)
            others = [box(*spot) for p, spot in spots.items() if p != a["place"]]
            others += [box(*spot, 7) for h, spot in shelters.items() if h != a["shelter"]]
            m = middle((x, y), end, others, texts, wide / 2, used[a["place"], a["shelter"]], shore)
            routes.append((a, wide, ((x, y), m, end)))
    # A light edge under each line, so that it stands out from the sea and where two of them cross.
    lines, edges, heads, tips = [], [], [], []
    for a, wide, way in routes:
        path, head, tip = arrow(way, wide, spots[a["place"]][2])
        lines.append(f'<path d="{path}" {stroke(crews.index(a["crew"]), wide)}/>')
        edges.append(f'<path d="{path}" stroke-width="{wide + 4:.1f}"/>')
        heads.append(f'<path d="{head}" fill="{CREWS[crews.index(a["crew"])]}"/>')
        tips.append(box(*tip, 5))
    tags, marks = [], [box(*spot) for spot in spots.values()] + [box(*spot, 7) for spot in shelters.values()] + tips
    for a, _, way in sorted(
        routes, key=lambda route: dist(route[2][0], route[2][2])
    ):  # the short ones have the least choice, so they come first
        crossed = [box(*on(*other, n / 30), wide / 2) for _, wide, other in routes if other is not way for n in range(31)]
        words_ = f"{a['crew'].replace('-', ' ').title()}: {a['people']}"
        tags.append(tag(words_, CREWS[crews.index(a["crew"])], way, spots[a["place"]][2], marks + [b for _, b in tags], texts, crossed))
    circles = "".join(
        f'<circle cx="{x}" cy="{y}" r="{r}"{"" if p in need else " stroke-dasharray=" + chr(34) + "3 3" + chr(34)}/>'
        for p, (x, y, r) in spots.items()
    )
    behind = "".join(
        f'<circle cx="{spots[p][0]}" cy="{spots[p][1]}" r="{radius(n - got[p])}"/>'
        for p, n in need.items()
        if actions is not None and n > got[p]
    )
    squares = "".join(
        f'<rect x="{x - 7}" y="{y - 7}" width="14" height="14"/>'
        if h not in closed
        else f'<g fill="{PAPER}" stroke="{DANGER}" stroke-width="2"><rect x="{x - 7}" y="{y - 7}" width="14" height="14"/><path d="M{x - 7} {y - 7} l14 14 m0 -14 l-14 14"/></g>'
        for h, (x, y) in shelters.items()
    )
    coast = " L".join(f"{x} {y}" for x, y in shore)
    sea = at(*s["map"]["sea"]["at"])
    grid = "".join(f"M0 {y} H{WIDTH} " for y in range(84, HEIGHT, DEGREE // 2)) + "".join(
        f"M{x} 0 V{HEIGHT} " for x in range(21, WIDTH, DEGREE // 2)
    )
    return (
        f'<svg viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-label="{told(i, actions, need, got)}" style="display:block;width:100%;height:auto;background:{SEA};font:600 16px {NARROW.replace(chr(34), "")}">'
        f'<path d="M{coast} L{WIDTH} {HEIGHT} L{WIDTH} 0 Z" fill="{LAND}"/><path d="M{coast}" fill="none" stroke="{COAST}" stroke-width="2.5"/>'
        f'<path d="{grid}" stroke="{INK}" stroke-opacity="0.1" fill="none"/>'
        f'<text x="{sea[0]}" y="{sea[1]}" text-anchor="middle" font-size="18" letter-spacing="2" fill="{COAST}">{s["map"]["sea"]["name"]}</text>'
        f'<g fill="none" stroke="{PAPER}">{"".join(edges)}</g><g fill="none">{"".join(lines)}</g>'
        f'<g stroke="{PAPER}" stroke-width="3" stroke-linejoin="round" paint-order="stroke">{"".join(heads)}</g>'
        f'<g fill="{PAPER}" stroke="{INK}" stroke-width="2">{circles}</g><g fill="{DANGER}">{behind}</g><g fill="{INK}">{squares}</g>'
        f'<g stroke="{LAND}" stroke-width="4" stroke-linejoin="round" paint-order="stroke">{"".join(text for text, _ in words)}</g>{"".join(text for text, _ in tags)}</svg>'
    )


def told(i: dict, actions: list[dict] | None, need: dict, got: dict) -> str:
    """The map in words, for people who cannot see it."""
    if actions is None:
        return "Map. " + " ".join(f"{p.title()}: {n} people to move." for p, n in need.items())
    return "Map. " + " ".join(f"{p.title()}: {got[p]} of {n} moved." for p, n in need.items() if n)


def label(x: float, y: float, r: float, side: str, lines: list[tuple[str, str]]) -> tuple[str, tuple]:
    """Text beside a circle, and the box that it fills."""
    wide, high = 7.6 * max(len(text) for text, _ in lines), 18 * len(lines)
    anchor = {"right": "start", "below": "start", "corner": "start", "left": "end", "above": "middle"}[side]
    x0 = {"right": x + r + 8, "below": x + r - 20, "corner": x + 0.7 * r + 8, "left": x - r - 8, "above": x}[side]
    y0 = {"right": y - high / 2, "left": y - high / 2, "above": y - r - 8 - high, "below": y + 13, "corner": y - 0.7 * r - high - 3}[side]
    start = {"start": x0, "end": x0 - wide, "middle": x0 - wide / 2}[anchor]
    text = "".join(
        f'<text x="{x0:.1f}" y="{y0 + 14 + 18 * n:.1f}" text-anchor="{anchor}" fill="{colour}">{words}</text>'
        for n, (words, colour) in enumerate(lines)
    )
    return text, (start, y0, start + wide, y0 + high)


def box(x: float, y: float, r: float) -> tuple:
    return x - r, y - r, x + r, y + r


def on(a: tuple, m: tuple, b: tuple, t: float) -> tuple[float, float]:
    """The point of a curve at t, from 0 (a) to 1 (b)."""
    x, y = ((1 - t) ** 2 * a[k] + 2 * t * (1 - t) * m[k] + t**2 * b[k] for k in (0, 1))
    return x, y


def arrow(way: tuple, wide: float, r: float) -> tuple[str, str, tuple]:
    """The line as far as its arrowhead, the arrowhead, which ends just before the shelter, and its point. r: the circle where the line starts."""
    (a, m, b), steps = way, [n / 800 for n in range(800, -1, -1)]
    tip = next(p for p in (on(*way, t) for t in steps) if max(abs(p[0] - b[0]), abs(p[1] - b[1])) >= 9)
    long, half = min(10 + wide / 2, dist(a, tip) - r), wide / 2 + 4
    t = next((t for t in steps if dist(on(*way, t), b) > dist(tip, b) and dist(on(*way, t), tip) >= long), 0)
    x, y = on(*way, t)
    dx, dy = (tip[0] - x) / dist(tip, (x, y)), (tip[1] - y) / dist(tip, (x, y))
    bend = [a[k] + (m[k] - a[k]) * t for k in (0, 1)]
    return (
        f"M{a[0]} {a[1]} Q{bend[0]:.1f} {bend[1]:.1f} {x + dx:.1f} {y + dy:.1f}",
        f"M{tip[0]:.1f} {tip[1]:.1f} L{x - dy * half:.1f} {y + dx * half:.1f} L{x + dy * half:.1f} {y - dx * half:.1f} Z",
        (tip[0] - dx * long / 2, tip[1] - dy * long / 2),
    )


def at_sea(x: float, y: float, shore: list[tuple]) -> bool:
    """The shore runs from north to south, with the sea on its west side."""
    return any(y0 <= y < y1 and x < x0 + (x1 - x0) * (y - y0) / (y1 - y0) for (x0, y0), (x1, y1) in pairwise(shore))


def middle(a: tuple, b: tuple, marks: list[tuple], texts: list[tuple], half: float, used: list, shore: list) -> tuple[float, float]:
    """Where to bend the line from a place to its shelter, so that it crosses no other place or shelter, and stays off the sea and the labels if it can.
    Two crews on the same way get two lines: "used" has the bends that are taken."""

    def at(bend: float) -> tuple[float, float]:
        return round((a[0] + b[0]) / 2 + bend * (b[1] - a[1])), round((a[1] + b[1]) / 2 - bend * (b[0] - a[0]))

    def cost(bend: float) -> float:
        hits, near = 1000 * sum(abs(bend - taken) < 0.5 for taken in used), 4 + half
        for n in range(1, 60):
            x, y = on(a, at(bend), b, n / 60)
            for weight, boxes in ((50, marks), (3, texts)):
                hits += weight * sum(x0 - near < x < x1 + near and y0 - near < y < y1 + near for x0, y0, x1, y1 in boxes)
            hits += 9 * (not 5 < x < WIDTH - 5) + 5 * at_sea(x - near, y, shore)
        return hits + abs(bend)

    used.append(min((k / 20 for k in range(-30, 31)), key=cost))
    return at(used[-1])


def tag(words: str, colour: str, way: tuple, r: float, marks: list[tuple], texts: list[tuple], lines: list[tuple]) -> tuple[str, tuple]:
    """The crew and its number of people, on its line. It never covers a place, a shelter or another tag (marks). If the line has no such
    spot, the tag stands as near to it as possible: for a line inside one place (r is its circle) under or above it, else beside it."""
    wide, high = 6.6 * len(words) + 14, 20

    def covered(x: float, y: float, boxes: list[tuple]) -> int:
        w, h = wide / 2 + 3, high / 2 + 3
        return sum(x0 < x + w and x1 > x - w and y0 < y + h and y1 > y - h for x0, y0, x1, y1 in boxes)

    def best(spots: list[tuple]) -> tuple | None:
        inside = [s for s in spots if wide / 2 + 3 < s[0] < WIDTH - wide / 2 - 3 and high < s[1] < HEIGHT - high]
        free = [s for s in inside if not covered(s[0], s[1], marks)]
        return min(free, key=lambda s: s[2] + 10 * covered(s[0], s[1], texts) + covered(s[0], s[1], lines), default=None)

    track = [(*on(*way, n / 40), abs(n / 40 - 0.5)) for n in range(4, 37)]
    aside = [(x + dx, y + dy, hypot(dx, dy) / 8) for x, y, _ in track[::8] for dx in range(-120, 121, 15) for dy in range(-90, 91, 10)]
    (x0, y0), _, (x1, y1) = way
    inside = dist((x0, y0), (x1, y1)) < r + 25
    under = [((x0 + x1) / 2 + dx, y0 + max(r, 18) + 15, abs(dx) / 8) for dx in range(-70, 71, 5)]
    above = [(x, 2 * y0 - y, far + 0.8) for x, y, far in under]
    x, y, _ = (inside and best(under + above)) or best(track) or best(aside) or track[16]
    x0, y0 = x - wide / 2, y - high / 2
    return (
        f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{wide:.0f}" height="{high}" rx="10" fill="{PAPER}" stroke="{colour}" stroke-width="2"/>'
        f'<text x="{x:.1f}" y="{y + 5:.1f}" text-anchor="middle" font-size="14" fill="{INK}">{words}</text>',
        (x0, y0, x0 + wide, y0 + high),
    )


def quakes(main: float, others: list[dict]) -> str:
    """Each earthquake by hours after the main one and by magnitude. The two strongest have their names beside them."""
    left, right, top, bottom = 26, 428, 14, 214
    low = min([4, *(floor(q["magnitude"]) for q in others)])
    high, last = max(ceil(main), low + 1), max(1, ceil(max((q["hours"] for q in others), default=1)))

    def x(hours: float) -> float:
        return round(left + (right - left) * hours / last, 1)

    def y(size: float) -> float:
        return round(bottom - (bottom - top) * (size - low) / (high - low), 1)

    out, says = [], f"Earthquakes by magnitude and by hours after the main earthquake. Main earthquake: {main}."
    for size in range(low, high + 1):
        out.append(
            f'<path d="M{left} {y(size)} H{right}" stroke="{INK if size == low else LINE}"/><text x="{left - 8}" y="{y(size) + 4}" text-anchor="end">{size}</text>'
        )
    out += [f'<text x="{x(h)}" y="{bottom + 18}" text-anchor="middle">{h}</text>' for h in range(0, last + 1, ceil(last / 8))]
    out.append(f'<text x="{(left + right) / 2}" y="{bottom + 38}" text-anchor="middle">Hours after the main earthquake</text>')
    strongest = max(others, key=lambda q: q["magnitude"], default=None)
    out += [
        f'<circle cx="{x(q["hours"])}" cy="{y(q["magnitude"])}" r="4" fill="{WATER}" fill-opacity="0.75"/>'
        for q in others
        if q is not strongest
    ]

    def named(hours: float, size: float, first: str, second: str = "") -> None:
        side, anchor = (12, "start") if hours <= last / 2 else (-12, "end")
        out.append(f'<circle cx="{x(hours)}" cy="{y(size)}" r="6" fill="{INK}"/>')
        out.append(
            f'<text x="{x(hours) + side}" y="{y(size) + 4}" text-anchor="{anchor}" font-weight="600" fill="{INK}">{escape(first)}</text>'
        )
        if second:
            out.append(f'<text x="{x(hours) + side}" y="{y(size) + 22}" text-anchor="{anchor}">{escape(second)}</text>')

    named(0, main, f"{main}, the main earthquake")
    if strongest:
        named(strongest["hours"], strongest["magnitude"], f"{strongest['magnitude']} at {strongest['time']} UTC", strongest["where"])
        says += f" Strongest later earthquake: {strongest['magnitude']} at {strongest['time']} UTC, {strongest['where']}."
    return (
        f'<svg viewBox="0 0 440 256" width="100%" role="img" aria-label="{escape(says)}" font-size="15" fill="{QUIET}">{"".join(out)}</svg>'
    )
