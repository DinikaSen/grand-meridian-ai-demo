"""Meridian Events & Venues — meeting rooms, event spaces, catering and AV.

Published in the MCP hub but used by neither sample app, deliberately. Its
job is to be the entry in the catalogue that the demo's own applications do
not consume, so that when an external agent is pointed at the hub it finds
something the apps did not already have, and the catalogue is visibly a
catalogue rather than a list of this demo's two dependencies.

It also serves a different audience from the rest: corporate event planners
and travel managers rather than leisure guests. One hub, more than one kind
of consumer.

Anonymous, like Concierge and Reservations. Tool docstrings are published
into the hub's agent-readable catalogue.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from mcp.server.mcpserver import MCPServer

from meridian_data import (
    AV_EQUIPMENT,
    CATERING_PACKAGES,
    EVENT_SPACES,
    SETUP_STYLES,
    property_or_error,
)

mcp = MCPServer("meridian-events")

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_SPACES_BY_ID: dict[str, dict[str, Any]] = {
    space["space_id"]: {**space, "property": code}
    for code, spaces in EVENT_SPACES.items()
    for space in spaces
}


def _is_free(space_id: str, on_date: str) -> bool:
    """Deterministic pseudo-diary, so the same query always answers the same."""
    digest = hashlib.sha256(f"{space_id}|{on_date}".encode()).digest()[0]
    return digest % 5 != 0


@mcp.tool()
def list_event_spaces(
    property_code: str,
    min_capacity: int | None = None,
    setup: str | None = None,
) -> dict[str, Any]:
    """List a property's meeting and event spaces, with capacities by setup style.

    Capacity depends heavily on how a room is laid out, so pass the setup the
    planner has in mind to filter on the number that actually matters to them.

    Args:
        property_code: The property, e.g. "MER-NYC".
        min_capacity: Only return spaces holding at least this many people.
            Optional.
        setup: The layout the capacity filter applies to. One of theatre,
            banquet, cabaret, boardroom, u_shape. Defaults to theatre when
            min_capacity is given.
    """
    prop, error = property_or_error(property_code)
    if error:
        return error

    style = "theatre" if setup is None else str(setup).strip().lower()
    if style not in SETUP_STYLES:
        return {"error": f"setup must be one of {', '.join(SETUP_STYLES)}."}

    spaces = EVENT_SPACES.get(prop["code"], [])

    if min_capacity is not None:
        if not isinstance(min_capacity, int) or isinstance(min_capacity, bool) or min_capacity < 1:
            return {"error": "min_capacity must be a positive whole number."}
        spaces = [s for s in spaces if s["capacity"].get(style, 0) >= min_capacity]

    return {
        "property_code": prop["code"],
        "property_name": prop["name"],
        "currency": "USD",
        "setup_filter": style if min_capacity is not None else None,
        "min_capacity": min_capacity,
        "spaces": [
            {
                "space_id": s["space_id"],
                "name": s["name"],
                "area_sqm": s["area_sqm"],
                "capacity": s["capacity"],
                "natural_light": s["natural_light"],
                "day_rate_usd": s["day_rate_usd"],
                "divisible_into": s["divisible_into"],
            }
            for s in spaces
        ],
        "count": len(spaces),
    }


@mcp.tool()
def get_space_details(space_id: str) -> dict[str, Any]:
    """Return full detail for one event space: dimensions, ceiling height, capacities and day rate.

    Args:
        space_id: The space, e.g. "NYC-GRAND". Call list_event_spaces to find one.
    """
    if not isinstance(space_id, str) or space_id.strip().upper() not in _SPACES_BY_ID:
        return {
            "error": f"Unknown space '{space_id}'.",
            "hint": "Call list_event_spaces for a property to get valid space_id values.",
        }

    space = _SPACES_BY_ID[space_id.strip().upper()]
    prop = property_or_error(space["property"])[0]
    return {
        "space_id": space["space_id"],
        "name": space["name"],
        "property_code": space["property"],
        "property_name": prop["name"] if prop else space["property"],
        "area_sqm": space["area_sqm"],
        "ceiling_height_m": space["ceiling_m"],
        "natural_light": space["natural_light"],
        "divisible_into": space["divisible_into"],
        "capacity_by_setup": space["capacity"],
        "day_rate_usd": space["day_rate_usd"],
        "currency": "USD",
    }


@mcp.tool()
def check_space_availability(space_id: str, event_date: str) -> dict[str, Any]:
    """Check whether an event space is free on a date.

    Args:
        space_id: The space, e.g. "LON-BALL".
        event_date: The date, ISO format YYYY-MM-DD.
    """
    if not isinstance(space_id, str) or space_id.strip().upper() not in _SPACES_BY_ID:
        return {"error": f"Unknown space '{space_id}'."}
    if not isinstance(event_date, str) or not _ISO_DATE.match(event_date):
        return {"error": "event_date must be an ISO date in YYYY-MM-DD format."}

    sid = space_id.strip().upper()
    space = _SPACES_BY_ID[sid]
    free = _is_free(sid, event_date)
    return {
        "space_id": sid,
        "name": space["name"],
        "property_code": space["property"],
        "event_date": event_date,
        "available": free,
        "day_rate_usd": space["day_rate_usd"],
        "note": None if free else "Held for another event. Ask the events team about alternatives.",
    }


@mcp.tool()
def list_catering_packages(package: str | None = None) -> dict[str, Any]:
    """List catering packages with per-person prices, what is included and minimum numbers.

    Args:
        package: Return only this package. One of day_delegate, executive_day,
            gala_dinner, reception. Optional.
    """
    packages = dict(CATERING_PACKAGES)
    if isinstance(package, str) and package.strip():
        key = package.strip().lower()
        if key not in CATERING_PACKAGES:
            return {
                "error": f"Unknown package '{package}'.",
                "known_packages": sorted(CATERING_PACKAGES.keys()),
            }
        packages = {key: CATERING_PACKAGES[key]}

    return {
        "currency": "USD",
        "packages": list(packages.values()),
        "count": len(packages),
    }


@mcp.tool()
def list_av_equipment() -> dict[str, Any]:
    """List audio-visual equipment available for hire, with day rates.

    Rates are per item per day unless the notes say otherwise.
    """
    return {"currency": "USD", "equipment": AV_EQUIPMENT, "count": len(AV_EQUIPMENT)}


@mcp.tool()
def estimate_event_cost(
    space_id: str,
    event_date: str,
    guests: int,
    setup: str | None = None,
    catering_package: str | None = None,
    days: int | None = None,
) -> dict[str, Any]:
    """Estimate the total cost of an event: room hire plus catering.

    Checks that the space holds the party in the chosen setup and that the
    catering package's minimum is met, so a planner finds out here rather
    than after a proposal goes out.

    AV is quoted separately — call list_av_equipment.

    Args:
        space_id: The space, e.g. "SIN-BAY".
        event_date: Start date, ISO format YYYY-MM-DD.
        guests: Number of attendees.
        setup: Layout. One of theatre, banquet, cabaret, boardroom, u_shape.
            Defaults to theatre.
        catering_package: One of day_delegate, executive_day, gala_dinner,
            reception. Optional; omit for room hire only.
        days: Length of the booking in days. Defaults to 1.
    """
    if not isinstance(space_id, str) or space_id.strip().upper() not in _SPACES_BY_ID:
        return {"error": f"Unknown space '{space_id}'."}
    if not isinstance(event_date, str) or not _ISO_DATE.match(event_date):
        return {"error": "event_date must be an ISO date in YYYY-MM-DD format."}
    if not isinstance(guests, int) or isinstance(guests, bool) or guests < 1:
        return {"error": "guests must be a positive whole number."}

    sid = space_id.strip().upper()
    space = _SPACES_BY_ID[sid]

    style = "theatre" if setup is None else str(setup).strip().lower()
    if style not in SETUP_STYLES:
        return {"error": f"setup must be one of {', '.join(SETUP_STYLES)}."}

    seats = space["capacity"].get(style, 0)
    if seats == 0:
        return {
            "error": f"{space['name']} cannot be laid out {style}.",
            "available_setups": [k for k, v in space["capacity"].items() if v > 0],
        }
    if guests > seats:
        return {
            "error": f"{space['name']} holds {seats} in {style} setup, not {guests}.",
            "capacity_by_setup": space["capacity"],
        }

    n_days = 1 if days is None else days
    if not isinstance(n_days, int) or isinstance(n_days, bool) or n_days < 1 or n_days > 14:
        return {"error": "days must be a whole number between 1 and 14."}

    room_hire = space["day_rate_usd"] * n_days
    lines = [
        {
            "line": f"{space['name']} room hire",
            "detail": f"{n_days} day(s) at {space['day_rate_usd']} USD",
            "amount_usd": room_hire,
        }
    ]

    catering_total = 0
    if catering_package:
        key = str(catering_package).strip().lower()
        if key not in CATERING_PACKAGES:
            return {
                "error": f"Unknown catering package '{catering_package}'.",
                "known_packages": sorted(CATERING_PACKAGES.keys()),
            }
        pkg = CATERING_PACKAGES[key]
        if guests < pkg["min_guests"]:
            return {
                "error": (
                    f"{pkg['name']} has a minimum of {pkg['min_guests']} guests; "
                    f"you have {guests}."
                ),
                "suggestion": "Choose another package or raise the guest count.",
            }
        catering_total = pkg["per_person_usd"] * guests * n_days
        lines.append(
            {
                "line": pkg["name"],
                "detail": f"{guests} guests x {pkg['per_person_usd']} USD x {n_days} day(s)",
                "amount_usd": catering_total,
            }
        )

    return {
        "space_id": sid,
        "space_name": space["name"],
        "property_code": space["property"],
        "event_date": event_date,
        "days": n_days,
        "guests": guests,
        "setup": style,
        "capacity_in_setup": seats,
        "available": _is_free(sid, event_date),
        "currency": "USD",
        "lines": lines,
        "subtotal_usd": room_hire + catering_total,
        "note": "Excludes AV and local taxes. Call list_av_equipment for AV rates.",
    }
