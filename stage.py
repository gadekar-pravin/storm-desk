"""Which tool packs are open for an incident, and why. Search, the guard and the page all ask this one function."""

from __future__ import annotations

from planning import count

PACKS = {
    "Start": ["list_incidents", "create_incident", "read_incident"],
    "Incident": ["update_incident", "get_detail", "read_playbook", "delete_incident"],
    "Flood evidence": ["get_river_flow", "get_rainfall", "rank_flood_places"],
    "Earthquake evidence": ["get_quake_facts", "get_shaking_by_city", "list_aftershocks", "rank_quake_areas"],
    "Evidence gap": ["find_substitute_evidence", "record_field_report"],
    "Planning": ["list_resources", "create_plan", "assign_crew", "check_plan"],
    "Repair": ["suggest_repairs", "apply_repair"],
    "Compare": ["compare_plans", "choose_plan"],
    "Release": ["submit_plan"],
}
PACK_OF = {tool: pack for pack, tools in PACKS.items() for tool in tools}


def chosen(incident: dict) -> dict | None:
    return next((p for p in incident["plans"] if p["id"] == incident["chosen_plan"]), None)


def packs(incident: dict | None) -> dict[str, tuple[bool, str]]:
    """Every pack as (open, why). The reason completes the sentence "It is open/closed because ..."."""
    if incident is None:
        return {name: (True, "it is always open") if name == "Start" else (False, "no incident_id was given") for name in PACKS}
    flood, plan = incident["hazard"] == "flood", chosen(incident)
    hazard = "a flood" if flood else "an earthquake"
    conflicts, shortfalls = (len(plan["conflicts"]), len(plan["shortfalls"])) if plan else (0, 0)
    no_plan = "no plan is chosen yet" if flood else "this exercise has no plans"

    def pack(is_open: bool, yes: str, no: str) -> tuple[bool, str]:
        return is_open, yes if is_open else no

    return {
        "Start": (True, "it is always open"),
        "Incident": (True, "an incident is open"),
        "Flood evidence": pack(flood, "the hazard is a flood", f"the hazard is {hazard}"),
        "Earthquake evidence": pack(not flood, "the hazard is an earthquake", f"the hazard is {hazard}"),
        "Evidence gap": pack(
            bool(incident["gaps"]),
            "a place cannot be judged" if flood else "a place has no population figure",
            "there is no known gap in the evidence",
        ),
        "Planning": pack(
            flood and bool(incident["places"]),
            "the flood places are ranked",
            "the flood places are not ranked yet" if flood else "this exercise has no plans",
        ),
        "Repair": pack(
            bool(conflicts or shortfalls),
            f"the chosen plan has {count(conflicts, 'conflict')} and {count(shortfalls, 'shortfall')}",
            "the chosen plan has no conflicts or shortfalls" if plan else no_plan,
        ),
        "Compare": pack(len(incident["plans"]) > 1, "there are two or more plans", "there are fewer than two plans"),
        "Release": pack(
            bool(plan) and not conflicts,
            "the chosen plan has no conflicts",
            f"the chosen plan has {count(conflicts, 'conflict')}" if plan else no_plan,
        ),
    }
