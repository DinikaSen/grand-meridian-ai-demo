"""Meridian Stay — a signed-in guest's own bookings, loyalty and requests.

This is the server the on-behalf-of story is built on. Every tool acts as
the end user the gateway authenticated, not as the application, and the
difference matters: an application-level credential that could read any
booking would turn the assistant into a way to ask "show me the reservation
for room 412" and get an answer.

## Two layers of control, deliberately

**The gateway** decides which tools a caller may see, using `mcp-authz` on
claims from the ThunderID token — tier for the upgrade and late-checkout
tools, role for the staff tools. That is the layer the demo shows.

**This server** independently checks ownership on every call. A guest asking
for a confirmation code that is not theirs is refused here even if the
gateway's policy were removed or misconfigured.

The second layer is not redundancy for its own sake. A demo that leaks
another guest's booking the moment a policy is detached teaches the wrong
lesson about what a gateway is for: it enforces policy centrally, it does
not excuse the service behind it from checking.

Tool docstrings are published into the hub's agent-readable catalogue.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from mcp.server.mcpserver import Context, MCPServer

from identity import no_identity_error, resolve_candidates
from meridian_data import (
    BOOKINGS,
    GUESTS,
    LOYALTY_TIERS,
    PROPERTIES,
    ROOM_TYPES,
    STAFF,
    nightly_rate,
)

mcp = MCPServer("meridian-stay")

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")

# The latest check-out each tier may ask for without the front desk.
TIER_LATE_CHECKOUT = {
    "none": None,
    "silver": "13:00",
    "gold": "14:00",
    "platinum": "16:00",
}

UPGRADE_TIERS = {"platinum"}


def _caller(ctx: Context) -> tuple[dict[str, Any] | None, str, dict[str, Any] | None]:
    """Resolve the caller to (record, kind, error) where kind is guest or staff."""
    candidates = resolve_candidates(ctx.headers)
    if not candidates:
        return None, "", no_identity_error(ctx.headers)

    for candidate in candidates:
        key = candidate.lower()
        if key in GUESTS:
            return GUESTS[key], "guest", None
        if key in STAFF:
            return STAFF[key], "staff", None

    return None, "", {
        "error": (
            f"The signed-in user '{candidates[0]}' is not a Meridian Circle member or a "
            "member of staff, so there is nothing to show."
        ),
        "hint": "Demo identities are alice@, raj@ and frontdesk@meridianhotels.com.",
    }


def _booking_summary(booking: dict[str, Any]) -> dict[str, Any]:
    prop = PROPERTIES.get(booking["property"], {})
    room = ROOM_TYPES.get(booking["room_type"], {})
    return {
        "confirmation_code": booking["confirmation_code"],
        "status": booking["status"],
        "property_code": booking["property"],
        "property_name": prop.get("name", booking["property"]),
        "city": prop.get("city"),
        "room_type": booking["room_type"],
        "room_name": room.get("name", booking["room_type"]),
        "room_number": booking["room_number"],
        "rate_plan": booking["rate_plan"],
        "check_in": booking["check_in"],
        "check_out": booking["check_out"],
        "nights": booking["nights"],
        "guests": booking["guests"],
        "nightly_rate_usd": nightly_rate(booking["property"], booking["room_type"], booking["rate_plan"]),
        "late_checkout_until": booking["late_checkout_until"],
        "upgrade_status": booking["upgrade_status"],
    }


def _own_booking(
    guest: dict[str, Any], confirmation_code: str
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Fetch a booking, refusing any that does not belong to this guest."""
    if not isinstance(confirmation_code, str) or not confirmation_code.strip():
        return None, {"error": "confirmation_code is required."}

    code = confirmation_code.strip().upper()
    booking = BOOKINGS.get(code)

    # One message whether the booking is missing or someone else's: telling a
    # caller that a code exists but belongs to another guest is itself a leak.
    if not booking or booking["guest_subject"] != guest["subject"]:
        return None, {
            "error": f"No booking with confirmation code '{code}' found on your account.",
            "hint": "Call get_my_bookings to list the bookings on your account.",
        }
    return booking, None


# --------------------------------------------------------------------------
# Guest tools
# --------------------------------------------------------------------------


@mcp.tool()
def get_my_bookings(ctx: Context, include_past: bool | None = None) -> dict[str, Any]:
    """List the signed-in guest's own bookings.

    Returns only bookings belonging to the authenticated user. There is no
    way to ask for another guest's bookings with this tool.

    Args:
        include_past: Include completed and cancelled stays. Defaults to
            false, which returns only upcoming and in-house bookings.
    """
    guest, kind, error = _caller(ctx)
    if error:
        return error
    if kind != "guest":
        return {"error": "This tool is for Meridian Circle members. Staff should use find_booking."}

    mine = [b for b in BOOKINGS.values() if b["guest_subject"] == guest["subject"]]
    if not include_past:
        mine = [b for b in mine if b["status"] in ("confirmed", "in_house")]
    mine.sort(key=lambda b: b["check_in"])

    return {
        "guest_name": guest["name"],
        "member_number": guest["member_number"],
        "bookings": [_booking_summary(b) for b in mine],
        "count": len(mine),
        "include_past": bool(include_past),
    }


@mcp.tool()
def get_my_loyalty(ctx: Context) -> dict[str, Any]:
    """Return the signed-in guest's Meridian Circle tier, points balance and benefits.

    Includes how many points remain to the next tier.
    """
    guest, kind, error = _caller(ctx)
    if error:
        return error
    if kind != "guest":
        return {"error": "This tool is for Meridian Circle members."}

    tier = LOYALTY_TIERS[guest["tier"]]
    return {
        "guest_name": guest["name"],
        "member_number": guest["member_number"],
        "tier": guest["tier"],
        "tier_name": tier["name"],
        "benefits": tier["benefits"],
        "points": guest["points"],
        "next_tier": guest["next_tier"],
        "points_to_next_tier": guest["points_to_next_tier"],
        "member_since": guest["member_since"],
    }


@mcp.tool()
def get_my_preferences(ctx: Context) -> dict[str, Any]:
    """Return the signed-in guest's stay preferences — floor, bed, pillow, newspaper, dietary."""
    guest, kind, error = _caller(ctx)
    if error:
        return error
    if kind != "guest":
        return {"error": "This tool is for Meridian Circle members."}

    return {
        "guest_name": guest["name"],
        "member_number": guest["member_number"],
        "preferences": dict(guest["preferences"]),
    }


@mcp.tool()
def set_my_preferences(
    ctx: Context,
    floor: str | None = None,
    bed: str | None = None,
    pillow: str | None = None,
    newspaper: str | None = None,
    dietary: str | None = None,
) -> dict[str, Any]:
    """Update the signed-in guest's stay preferences. Only the fields passed are changed.

    Args:
        floor: Preferred floor. One of high, low, any.
        bed: Preferred bed. One of king, twin, any.
        pillow: Preferred pillow. One of firm, soft, memory_foam.
        newspaper: Preferred newspaper title, or "none".
        dietary: Dietary requirement, e.g. vegetarian, vegan, halal, none.
    """
    guest, kind, error = _caller(ctx)
    if error:
        return error
    if kind != "guest":
        return {"error": "This tool is for Meridian Circle members."}

    allowed = {
        "floor": {"high", "low", "any"},
        "bed": {"king", "twin", "any"},
        "pillow": {"firm", "soft", "memory_foam"},
    }
    updates = {
        "floor": floor,
        "bed": bed,
        "pillow": pillow,
        "newspaper": newspaper,
        "dietary": dietary,
    }

    changed = {}
    for field, value in updates.items():
        if value is None:
            continue
        if not isinstance(value, str) or not value.strip():
            return {"error": f"{field} must be a non-empty string."}
        clean = value.strip()
        if field in allowed and clean.lower() not in allowed[field]:
            return {"error": f"{field} must be one of {', '.join(sorted(allowed[field]))}."}
        changed[field] = clean.lower() if field in allowed else clean

    if not changed:
        return {
            "error": "Nothing to change. Pass at least one preference.",
            "current": dict(guest["preferences"]),
        }

    guest["preferences"].update(changed)
    return {
        "guest_name": guest["name"],
        "updated": changed,
        "preferences": dict(guest["preferences"]),
    }


@mcp.tool()
def modify_my_booking(
    ctx: Context,
    confirmation_code: str,
    check_in: str | None = None,
    nights: int | None = None,
    guests: int | None = None,
) -> dict[str, Any]:
    """Change the dates or party size of one of the signed-in guest's own bookings.

    Args:
        confirmation_code: The booking to change, e.g. "MER7Q42K".
        check_in: New arrival date, ISO format YYYY-MM-DD. Optional.
        nights: New number of nights, 1 to 30. Optional.
        guests: New party size. Optional.
    """
    guest, kind, error = _caller(ctx)
    if error:
        return error
    if kind != "guest":
        return {"error": "This tool is for Meridian Circle members."}

    booking, error = _own_booking(guest, confirmation_code)
    if error:
        return error
    if booking["status"] != "confirmed":
        return {
            "error": f"This booking is {booking['status']} and cannot be changed online.",
            "hint": "Ask the front desk.",
        }

    arrival = date.fromisoformat(booking["check_in"])
    if check_in is not None:
        if not isinstance(check_in, str) or not _ISO_DATE.match(check_in):
            return {"error": "check_in must be an ISO date in YYYY-MM-DD format."}
        try:
            arrival = date.fromisoformat(check_in)
        except ValueError:
            return {"error": "check_in is not a real date."}

    n = booking["nights"]
    if nights is not None:
        if not isinstance(nights, int) or isinstance(nights, bool) or nights < 1 or nights > 30:
            return {"error": "nights must be a whole number between 1 and 30."}
        n = nights

    party = booking["guests"]
    if guests is not None:
        if not isinstance(guests, int) or isinstance(guests, bool) or guests < 1 or guests > 6:
            return {"error": "guests must be a whole number between 1 and 6."}
        max_guests = ROOM_TYPES[booking["room_type"]]["max_guests"]
        if guests > max_guests:
            return {
                "error": (
                    f"A {ROOM_TYPES[booking['room_type']]['name']} takes at most "
                    f"{max_guests} guests."
                )
            }
        party = guests

    booking["check_in"] = arrival.isoformat()
    booking["nights"] = n
    booking["check_out"] = (arrival + timedelta(days=n)).isoformat()
    booking["guests"] = party

    return {
        "message": "Booking updated.",
        "booking": _booking_summary(booking),
    }


@mcp.tool()
def cancel_my_booking(ctx: Context, confirmation_code: str) -> dict[str, Any]:
    """Cancel one of the signed-in guest's own bookings.

    Advance Purchase bookings are non-refundable; the cancellation still goes
    through and the response says so.

    Args:
        confirmation_code: The booking to cancel, e.g. "MER338XB".
    """
    guest, kind, error = _caller(ctx)
    if error:
        return error
    if kind != "guest":
        return {"error": "This tool is for Meridian Circle members."}

    booking, error = _own_booking(guest, confirmation_code)
    if error:
        return error
    if booking["status"] == "cancelled":
        return {"error": "That booking is already cancelled."}
    if booking["status"] == "in_house":
        return {
            "error": "You are currently checked in on this booking, so it cannot be cancelled.",
            "hint": "Ask the front desk about an early departure.",
        }

    booking["status"] = "cancelled"
    refundable = booking["rate_plan"] != "advance"
    return {
        "message": f"Booking {booking['confirmation_code']} cancelled.",
        "confirmation_code": booking["confirmation_code"],
        "refundable": refundable,
        "note": (
            "A refund will be processed to the original payment method."
            if refundable
            else "This was an Advance Purchase rate and is non-refundable."
        ),
        "booking": _booking_summary(booking),
    }


@mcp.tool()
def request_late_checkout(ctx: Context, confirmation_code: str, until: str) -> dict[str, Any]:
    """Request a later check-out time on one of the signed-in guest's own bookings.

    How late a guest may ask for depends on their Meridian Circle tier, so
    which callers can reach this tool at all is decided from the tier claim
    at the gateway.

    Args:
        confirmation_code: The booking, e.g. "MER9KD71".
        until: Requested check-out time, 24-hour HH:MM, e.g. "16:00".
    """
    guest, kind, error = _caller(ctx)
    if error:
        return error
    if kind != "guest":
        return {"error": "This tool is for Meridian Circle members."}

    booking, error = _own_booking(guest, confirmation_code)
    if error:
        return error
    if not isinstance(until, str) or not _TIME.match(until.strip()):
        return {"error": "until must be a 24-hour time in HH:MM format, e.g. 16:00."}

    requested = until.strip()
    latest = TIER_LATE_CHECKOUT.get(guest["tier"])
    if latest is None:
        return {
            "error": "Late check-out is a Meridian Circle benefit. Join the programme to request it.",
            "tier": guest["tier"],
        }
    if requested > latest:
        return {
            "error": (
                f"{LOYALTY_TIERS[guest['tier']]['name']} guarantees check-out to "
                f"{latest}. For {requested}, ask the front desk on arrival."
            ),
            "tier": guest["tier"],
            "latest_guaranteed": latest,
            "requested": requested,
        }

    booking["late_checkout_until"] = requested
    return {
        "message": f"Late check-out confirmed until {requested}.",
        "confirmation_code": booking["confirmation_code"],
        "tier": guest["tier"],
        "late_checkout_until": requested,
        "booking": _booking_summary(booking),
    }


@mcp.tool()
def request_suite_upgrade(ctx: Context, confirmation_code: str) -> dict[str, Any]:
    """Request a suite upgrade on one of the signed-in guest's own bookings.

    A Platinum benefit, subject to availability on arrival. Access to this
    tool is decided from the tier claim at the gateway.

    Args:
        confirmation_code: The booking, e.g. "MER9KD71".
    """
    guest, kind, error = _caller(ctx)
    if error:
        return error
    if kind != "guest":
        return {"error": "This tool is for Meridian Circle members."}

    booking, error = _own_booking(guest, confirmation_code)
    if error:
        return error
    if guest["tier"] not in UPGRADE_TIERS:
        return {
            "error": (
                "Suite upgrades on arrival are a Meridian Circle Platinum benefit."
            ),
            "tier": guest["tier"],
            "required_tier": "platinum",
        }
    if booking["room_type"] in ("executive_suite", "presidential"):
        return {
            "error": "This booking is already a suite.",
            "room_type": booking["room_type"],
        }

    booking["upgrade_status"] = "requested"
    return {
        "message": "Suite upgrade requested. It will be confirmed at check-in subject to availability.",
        "confirmation_code": booking["confirmation_code"],
        "tier": guest["tier"],
        "upgrade_status": "requested",
        "booking": _booking_summary(booking),
    }


# --------------------------------------------------------------------------
# Staff tools
#
# Reachable only by callers whose token carries the front-desk role. The
# gateway decides that from the role claim; this server checks it again.
# --------------------------------------------------------------------------


@mcp.tool()
def find_booking(ctx: Context, confirmation_code: str) -> dict[str, Any]:
    """Look up any guest's booking by confirmation code. Front desk only.

    Unlike get_my_bookings this is not scoped to the caller, which is exactly
    why it is restricted to staff.

    Args:
        confirmation_code: The booking to find, e.g. "MER7Q42K".
    """
    staff, kind, error = _caller(ctx)
    if error:
        return error
    if kind != "staff":
        return {"error": "This tool is restricted to Meridian front desk staff."}

    if not isinstance(confirmation_code, str) or not confirmation_code.strip():
        return {"error": "confirmation_code is required."}
    booking = BOOKINGS.get(confirmation_code.strip().upper())
    if not booking:
        return {"error": f"No booking with confirmation code '{confirmation_code}'."}

    summary = _booking_summary(booking)
    summary["guest_name"] = booking["guest_name"]
    summary["notes"] = list(booking["notes"])
    return {"booking": summary, "found_by": staff["name"]}


@mcp.tool()
def assign_room(ctx: Context, confirmation_code: str, room_number: str) -> dict[str, Any]:
    """Assign a room number to a booking. Front desk only.

    Args:
        confirmation_code: The booking, e.g. "MER7Q42K".
        room_number: The room to assign, e.g. "1412".
    """
    staff, kind, error = _caller(ctx)
    if error:
        return error
    if kind != "staff":
        return {"error": "This tool is restricted to Meridian front desk staff."}

    booking = BOOKINGS.get(str(confirmation_code).strip().upper()) if confirmation_code else None
    if not booking:
        return {"error": f"No booking with confirmation code '{confirmation_code}'."}
    if not isinstance(room_number, str) or not room_number.strip():
        return {"error": "room_number is required."}

    booking["room_number"] = room_number.strip()
    return {
        "message": f"Room {booking['room_number']} assigned to {booking['confirmation_code']}.",
        "booking": _booking_summary(booking),
        "assigned_by": staff["name"],
    }


@mcp.tool()
def approve_upgrade(ctx: Context, confirmation_code: str, room_type: str) -> dict[str, Any]:
    """Approve a requested suite upgrade and move the booking to a suite. Front desk only.

    Args:
        confirmation_code: The booking, e.g. "MER9KD71".
        room_type: The suite to move them to. One of junior_suite,
            executive_suite, presidential.
    """
    staff, kind, error = _caller(ctx)
    if error:
        return error
    if kind != "staff":
        return {"error": "This tool is restricted to Meridian front desk staff."}

    booking = BOOKINGS.get(str(confirmation_code).strip().upper()) if confirmation_code else None
    if not booking:
        return {"error": f"No booking with confirmation code '{confirmation_code}'."}

    suites = {"junior_suite", "executive_suite", "presidential"}
    if not isinstance(room_type, str) or room_type.strip().lower() not in suites:
        return {"error": f"room_type must be one of {', '.join(sorted(suites))}."}
    if booking["upgrade_status"] != "requested":
        return {
            "error": "There is no upgrade request on that booking.",
            "upgrade_status": booking["upgrade_status"],
        }

    booking["room_type"] = room_type.strip().lower()
    booking["upgrade_status"] = "approved"
    return {
        "message": f"Upgrade approved to {ROOM_TYPES[booking['room_type']]['name']}.",
        "booking": _booking_summary(booking),
        "approved_by": staff["name"],
    }


@mcp.tool()
def add_booking_note(ctx: Context, confirmation_code: str, note: str) -> dict[str, Any]:
    """Add an internal note to a booking. Front desk only. Notes are not shown to guests.

    Args:
        confirmation_code: The booking, e.g. "MER7Q42K".
        note: The note to add.
    """
    staff, kind, error = _caller(ctx)
    if error:
        return error
    if kind != "staff":
        return {"error": "This tool is restricted to Meridian front desk staff."}

    booking = BOOKINGS.get(str(confirmation_code).strip().upper()) if confirmation_code else None
    if not booking:
        return {"error": f"No booking with confirmation code '{confirmation_code}'."}
    if not isinstance(note, str) or not note.strip():
        return {"error": "note is required."}

    entry = f"{note.strip()} — {staff['name']}"
    booking["notes"].append(entry)
    return {
        "message": "Note added.",
        "confirmation_code": booking["confirmation_code"],
        "notes": list(booking["notes"]),
    }
