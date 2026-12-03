"""Meridian Concierge — public information about Meridian Hotels properties.

Anonymous by design. Nothing this server returns depends on who is asking,
which is what makes it the right back end for the public chat agent and the
easy first entry in the MCP hub for a developer to try.

Tool docstrings here are not internal comments: the gateway publishes them
into the hub's agent-readable catalogue, so they are read by models deciding
whether to call a tool. Write them for that reader.
"""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import MCPServer

from meridian_data import (
    AMENITIES,
    DINING,
    PROPERTIES,
    RECOMMENDATIONS,
    ROOM_TYPES,
    property_or_error,
)

mcp = MCPServer("meridian-concierge")


@mcp.tool()
def list_properties(city: str | None = None, country: str | None = None) -> dict[str, Any]:
    """List Meridian Hotels properties, optionally narrowed by city or country.

    Use this first when the guest names a city rather than a property, to get
    the property_code that every other tool needs.

    Args:
        city: Filter to one city, e.g. "London". Case-insensitive. Optional.
        country: Filter to one country, e.g. "Singapore". Case-insensitive. Optional.
    """
    results = list(PROPERTIES.values())
    if isinstance(city, str) and city.strip():
        needle = city.strip().lower()
        results = [p for p in results if p["city"].lower() == needle]
    if isinstance(country, str) and country.strip():
        needle = country.strip().lower()
        results = [p for p in results if p["country"].lower() == needle]

    return {
        "properties": [
            {
                "property_code": p["code"],
                "name": p["name"],
                "city": p["city"],
                "country": p["country"],
                "rooms": p["rooms"],
                "description": p["description"],
            }
            for p in results
        ],
        "count": len(results),
        "filters": {"city": city, "country": country},
    }


@mcp.tool()
def get_property_info(property_code: str) -> dict[str, Any]:
    """Return address, phone, check-in and check-out times and room types for one property.

    Args:
        property_code: The property, e.g. "MER-LON". Call list_properties if unknown.
    """
    prop, error = property_or_error(property_code)
    if error:
        return error

    return {
        "property_code": prop["code"],
        "name": prop["name"],
        "address": prop["address"],
        "city": prop["city"],
        "country": prop["country"],
        "phone": prop["phone"],
        "check_in": prop["check_in"],
        "check_out": prop["check_out"],
        "rooms": prop["rooms"],
        "opened": prop["opened"],
        "description": prop["description"],
        "room_types": [
            {"room_type": k, "name": v["name"], "max_guests": v["max_guests"]}
            for k, v in ROOM_TYPES.items()
        ],
    }


@mcp.tool()
def get_amenities(property_code: str) -> dict[str, Any]:
    """Return a property's amenities with opening hours — pool, spa, gym, parking, Wi-Fi.

    Args:
        property_code: The property, e.g. "MER-SIN".
    """
    prop, error = property_or_error(property_code)
    if error:
        return error

    items = AMENITIES.get(prop["code"], [])
    return {
        "property_code": prop["code"],
        "property_name": prop["name"],
        "amenities": items,
        "count": len(items),
    }


@mcp.tool()
def get_dining(property_code: str, meal: str | None = None) -> dict[str, Any]:
    """Return a property's restaurants and bars, with hours, dress code and whether booking is needed.

    Args:
        property_code: The property, e.g. "MER-NYC".
        meal: Narrow to venues serving one meal. One of breakfast, lunch,
            dinner, drinks. Optional; omit for all venues.
    """
    prop, error = property_or_error(property_code)
    if error:
        return error

    venues = DINING.get(prop["code"], [])
    if isinstance(meal, str) and meal.strip():
        needle = meal.strip().lower()
        valid = {"breakfast", "lunch", "dinner", "drinks"}
        if needle not in valid:
            return {"error": f"meal must be one of {', '.join(sorted(valid))}."}
        venues = [v for v in venues if needle in v["meals"]]

    return {
        "property_code": prop["code"],
        "property_name": prop["name"],
        "venues": venues,
        "count": len(venues),
        "filtered_by_meal": meal,
    }


@mcp.tool()
def get_local_recommendations(property_code: str, category: str) -> dict[str, Any]:
    """Return curated recommendations near a property, by category.

    These are the concierge desk's own suggestions, with a note on each about
    distance or when to go.

    Args:
        property_code: The property, e.g. "MER-LON".
        category: One of restaurants, culture, family, outdoors.
    """
    prop, error = property_or_error(property_code)
    if error:
        return error

    by_category = RECOMMENDATIONS.get(prop["code"], {})
    if not isinstance(category, str) or category.strip().lower() not in by_category:
        return {
            "error": f"No recommendations for that category at {prop['name']}.",
            "available_categories": sorted(by_category.keys()),
        }

    key = category.strip().lower()
    return {
        "property_code": prop["code"],
        "property_name": prop["name"],
        "category": key,
        "recommendations": by_category[key],
        "count": len(by_category[key]),
    }
