"""Meridian Reservations — room search, rates and booking.

The search tools are anonymous: anyone can look up availability and rates
without signing in, exactly as they can on a hotel's own website.

`create_booking` is different, and the difference is the point of this
server being in the demo. It is a real tool on a real server — nothing here
hides it. It is the **gateway** that decides who may see and call it, using
`mcp-authz`, so an anonymous caller is told the tool does not exist while a
caller with a user token gets it. Removing the policy at the gateway makes
the tool appear with no change to this code.

That is why it is written as a genuine write operation rather than a stub:
if it were obviously fake, the authorisation story would be a pantomime.

Tool docstrings are published into the hub's agent-readable catalogue.
"""

from __future__ import annotations

import hashlib
import random
import re
import string
from datetime import date, timedelta
from typing import Any

from mcp.server.mcpserver import MCPServer

from meridian_data import (
    BOOKINGS,
    PROPERTIES,
    RATE_PLANS,
    ROOM_TYPES,
    nightly_rate,
    property_or_error,
)

mcp = MCPServer("meridian-reservations")

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

MAX_NIGHTS = 30


def _parse_date(value: str, field: str) -> tuple[date | None, dict[str, Any] | None]:
    if not isinstance(value, str) or not _ISO_DATE.match(value):
        return None, {"error": f"{field} must be an ISO date in YYYY-MM-DD format."}
    try:
        return date.fromisoformat(value), None
    except ValueError:
        return None, {"error": f"{field} is not a real date."}


def _rooms_left(property_code: str, room_type: str, check_in: str) -> int:
    """Deterministic pseudo-inventory.

    Seeded from the property, room type and date so that the same query always
    returns the same answer — a demo where availability flickers between runs
    is a demo someone will have to apologise for mid-sentence.
    """
    seed = f"{property_code}|{room_type}|{check_in}".encode()
    digest = hashlib.sha256(seed).digest()[0]
    if room_type == "presidential":
        return 1 if digest % 4 else 0
    if room_type == "executive_suite":
        return digest % 5
    return digest % 12


@mcp.tool()
def list_room_types(property_code: str) -> dict[str, Any]:
    """List the room types a property offers, with size, occupancy and the current nightly rate.

    Rates shown are the flexible rate. Use get_rate_details to compare rate
    plans, or search_availability to price a specific stay.

    Args:
        property_code: The property, e.g. "MER-LON".
    """
    prop, error = property_or_error(property_code)
    if error:
        return error

    return {
        "property_code": prop["code"],
        "property_name": prop["name"],
        "currency": "USD",
        "room_types": [
            {
                "room_type": key,
                "name": room["name"],
                "size_sqm": room["size_sqm"],
                "max_guests": room["max_guests"],
                "description": room["description"],
                "from_rate_usd": nightly_rate(prop["code"], key, "flexible"),
            }
            for key, room in ROOM_TYPES.items()
        ],
    }


@mcp.tool()
def search_availability(
    property_code: str,
    check_in: str,
    nights: int | None = None,
    guests: int | None = None,
    room_type: str | None = None,
) -> dict[str, Any]:
    """Search room availability and total price for a stay.

    Returns one entry per room type that can take the party size, each with
    rooms remaining and the total for the stay on the flexible rate.

    Args:
        property_code: The property, e.g. "MER-SIN".
        check_in: Arrival date, ISO format YYYY-MM-DD.
        nights: Number of nights, 1 to 30. Defaults to 1.
        guests: Party size. Defaults to 2. Room types that cannot take the
            party are excluded from the results.
        room_type: Narrow to a single room type. Optional.
    """
    prop, error = property_or_error(property_code)
    if error:
        return error

    arrival, error = _parse_date(check_in, "check_in")
    if error:
        return error

    n = 1 if nights is None else nights
    if not isinstance(n, int) or isinstance(n, bool) or n < 1 or n > MAX_NIGHTS:
        return {"error": f"nights must be a whole number between 1 and {MAX_NIGHTS}."}

    party = 2 if guests is None else guests
    if not isinstance(party, int) or isinstance(party, bool) or party < 1 or party > 6:
        return {"error": "guests must be a whole number between 1 and 6."}

    candidates = dict(ROOM_TYPES)
    if isinstance(room_type, str) and room_type.strip():
        key = room_type.strip().lower()
        if key not in ROOM_TYPES:
            return {
                "error": f"Unknown room type '{room_type}'.",
                "known_room_types": sorted(ROOM_TYPES.keys()),
            }
        candidates = {key: ROOM_TYPES[key]}

    options = []
    for key, room in candidates.items():
        if room["max_guests"] < party:
            continue
        left = _rooms_left(prop["code"], key, check_in)
        rate = nightly_rate(prop["code"], key, "flexible")
        options.append(
            {
                "room_type": key,
                "name": room["name"],
                "size_sqm": room["size_sqm"],
                "max_guests": room["max_guests"],
                "nightly_rate_usd": rate,
                "total_usd": rate * n,
                "rooms_available": left,
                "available": left > 0,
            }
        )

    return {
        "property_code": prop["code"],
        "property_name": prop["name"],
        "check_in": check_in,
        "check_out": (arrival + timedelta(days=n)).isoformat(),
        "nights": n,
        "guests": party,
        "currency": "USD",
        "options": options,
        "count": len(options),
        "any_available": any(o["available"] for o in options),
    }


@mcp.tool()
def get_rate_details(property_code: str, room_type: str, rate_plan: str | None = None) -> dict[str, Any]:
    """Compare rate plans for a room type: price, cancellation terms and prepayment.

    Args:
        property_code: The property, e.g. "MER-NYC".
        room_type: One of standard, deluxe, twin, junior_suite,
            executive_suite, presidential.
        rate_plan: Return only this plan. One of flexible, advance, member.
            Optional; omit to compare all three.
    """
    prop, error = property_or_error(property_code)
    if error:
        return error

    if not isinstance(room_type, str) or room_type.strip().lower() not in ROOM_TYPES:
        return {
            "error": f"Unknown room type '{room_type}'.",
            "known_room_types": sorted(ROOM_TYPES.keys()),
        }
    key = room_type.strip().lower()

    plans = dict(RATE_PLANS)
    if isinstance(rate_plan, str) and rate_plan.strip():
        plan_key = rate_plan.strip().lower()
        if plan_key not in RATE_PLANS:
            return {
                "error": f"Unknown rate plan '{rate_plan}'.",
                "known_rate_plans": sorted(RATE_PLANS.keys()),
            }
        plans = {plan_key: RATE_PLANS[plan_key]}

    return {
        "property_code": prop["code"],
        "property_name": prop["name"],
        "room_type": key,
        "room_name": ROOM_TYPES[key]["name"],
        "currency": "USD",
        "rate_plans": [
            {
                "rate_plan": plan_key,
                "name": plan["name"],
                "nightly_rate_usd": nightly_rate(prop["code"], key, plan_key),
                "cancellation": plan["cancellation"],
                "prepayment": plan["prepayment"],
            }
            for plan_key, plan in plans.items()
        ],
    }


@mcp.tool()
def create_booking(
    property_code: str,
    room_type: str,
    check_in: str,
    guest_name: str,
    email: str,
    nights: int | None = None,
    guests: int | None = None,
    rate_plan: str | None = None,
) -> dict[str, Any]:
    """Create a room booking and return the confirmation code.

    Searching is open to anyone, but booking commits inventory in a guest's
    name, so access to this tool is controlled at the gateway rather than
    here. Callers without a signed-in user will not see it listed.

    Args:
        property_code: The property, e.g. "MER-LON".
        room_type: One of standard, deluxe, twin, junior_suite,
            executive_suite, presidential.
        check_in: Arrival date, ISO format YYYY-MM-DD.
        guest_name: Full name the room is held under.
        email: Contact email for the confirmation.
        nights: Number of nights, 1 to 30. Defaults to 1.
        guests: Party size. Defaults to 2.
        rate_plan: One of flexible, advance, member. Defaults to flexible.
    """
    prop, error = property_or_error(property_code)
    if error:
        return error

    if not isinstance(room_type, str) or room_type.strip().lower() not in ROOM_TYPES:
        return {
            "error": f"Unknown room type '{room_type}'.",
            "known_room_types": sorted(ROOM_TYPES.keys()),
        }
    key = room_type.strip().lower()

    arrival, error = _parse_date(check_in, "check_in")
    if error:
        return error

    n = 1 if nights is None else nights
    if not isinstance(n, int) or isinstance(n, bool) or n < 1 or n > MAX_NIGHTS:
        return {"error": f"nights must be a whole number between 1 and {MAX_NIGHTS}."}

    party = 2 if guests is None else guests
    if not isinstance(party, int) or isinstance(party, bool) or party < 1 or party > 6:
        return {"error": "guests must be a whole number between 1 and 6."}
    if ROOM_TYPES[key]["max_guests"] < party:
        return {
            "error": (
                f"A {ROOM_TYPES[key]['name']} takes at most "
                f"{ROOM_TYPES[key]['max_guests']} guests."
            )
        }

    if not isinstance(guest_name, str) or not guest_name.strip():
        return {"error": "guest_name is required."}
    if not isinstance(email, str) or not _EMAIL.match(email.strip()):
        return {"error": "email must be a valid email address."}

    plan = "flexible" if not rate_plan else str(rate_plan).strip().lower()
    if plan not in RATE_PLANS:
        return {
            "error": f"Unknown rate plan '{rate_plan}'.",
            "known_rate_plans": sorted(RATE_PLANS.keys()),
        }

    if _rooms_left(prop["code"], key, check_in) < 1:
        return {
            "error": (
                f"No {ROOM_TYPES[key]['name']} rooms left at {prop['name']} on {check_in}."
            ),
            "suggestion": "Call search_availability to see what else is open on that date.",
        }

    code = "MER" + "".join(random.choices(string.ascii_uppercase + string.digits, k=5))
    rate = nightly_rate(prop["code"], key, plan)
    booking = {
        "confirmation_code": code,
        "guest_subject": email.strip().lower(),
        "guest_name": guest_name.strip(),
        "property": prop["code"],
        "room_type": key,
        "rate_plan": plan,
        "check_in": check_in,
        "check_out": (arrival + timedelta(days=n)).isoformat(),
        "nights": n,
        "guests": party,
        "room_number": None,
        "status": "confirmed",
        "late_checkout_until": None,
        "upgrade_status": None,
        "notes": [],
    }
    BOOKINGS[code] = booking

    return {
        "confirmation_code": code,
        "status": "confirmed",
        "property_code": prop["code"],
        "property_name": prop["name"],
        "room_type": key,
        "room_name": ROOM_TYPES[key]["name"],
        "rate_plan": plan,
        "check_in": check_in,
        "check_out": booking["check_out"],
        "nights": n,
        "guests": party,
        "nightly_rate_usd": rate,
        "total_usd": rate * n,
        "currency": "USD",
        "cancellation": RATE_PLANS[plan]["cancellation"],
        "guest_name": booking["guest_name"],
        "email": email.strip(),
    }
