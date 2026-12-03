"""Fixture data for the Meridian Hotels demo MCP servers.

All four servers share this module so a property code, room type or loyalty
tier means the same thing everywhere. A guest who asks the public chat agent
about a deluxe room in London and then signs in to look at their booking sees
one consistent world, which is the whole point of running the two sample apps
against one back end.

Nothing here is persisted. Writes mutate the in-process dicts and are lost on
restart, which is what you want for a demo that several people run: every
container start is a clean slate and no one inherits the last demo's state.
"""

from __future__ import annotations

from typing import Any

# --------------------------------------------------------------------------
# Properties
# --------------------------------------------------------------------------

PROPERTIES: dict[str, dict[str, Any]] = {
    "MER-LON": {
        "code": "MER-LON",
        "name": "Meridian London Mayfair",
        "city": "London",
        "country": "United Kingdom",
        "address": "18 Carlisle Street, Mayfair, London W1K 3PF",
        "phone": "+44 20 7946 0180",
        "check_in": "15:00",
        "check_out": "11:00",
        "rooms": 212,
        "opened": 1931,
        "description": (
            "Meridian's flagship European property, a restored 1930s townhouse "
            "hotel two minutes from Green Park."
        ),
    },
    "MER-NYC": {
        "code": "MER-NYC",
        "name": "Meridian New York Midtown",
        "city": "New York",
        "country": "United States",
        "address": "455 Lexington Avenue, New York, NY 10017",
        "phone": "+1 212 555 0142",
        "check_in": "16:00",
        "check_out": "12:00",
        "rooms": 388,
        "opened": 1986,
        "description": (
            "A business-district tower four blocks from Grand Central, with the "
            "chain's largest conference floor."
        ),
    },
    "MER-SIN": {
        "code": "MER-SIN",
        "name": "Meridian Singapore Marina",
        "city": "Singapore",
        "country": "Singapore",
        "address": "8 Marina Boulevard, Singapore 018981",
        "phone": "+65 6555 0199",
        "check_in": "15:00",
        "check_out": "12:00",
        "rooms": 296,
        "opened": 2014,
        "description": (
            "Waterfront property on Marina Bay with a 40th-floor infinity pool "
            "and direct MRT access."
        ),
    },
    "MER-DXB": {
        "code": "MER-DXB",
        "name": "Meridian Dubai Creek",
        "city": "Dubai",
        "country": "United Arab Emirates",
        "address": "Baniyas Road, Deira, Dubai",
        "phone": "+971 4 555 0177",
        "check_in": "15:00",
        "check_out": "12:00",
        "rooms": 341,
        "opened": 2009,
        "description": "Creekside resort with a private marina and three restaurants.",
    },
    "MER-CMB": {
        "code": "MER-CMB",
        "name": "Meridian Colombo Galle Face",
        "city": "Colombo",
        "country": "Sri Lanka",
        "address": "77 Galle Road, Colombo 00300",
        "phone": "+94 11 555 0164",
        "check_in": "14:00",
        "check_out": "11:00",
        "rooms": 184,
        "opened": 2019,
        "description": "Ocean-facing property on Galle Face Green, the newest in the group.",
    },
}

# --------------------------------------------------------------------------
# Rooms and rates
# --------------------------------------------------------------------------

ROOM_TYPES: dict[str, dict[str, Any]] = {
    "standard": {
        "room_type": "standard",
        "name": "Standard King",
        "size_sqm": 28,
        "max_guests": 2,
        "base_rate_usd": 240,
        "description": "King bed, work desk, rain shower. City or courtyard view.",
    },
    "deluxe": {
        "room_type": "deluxe",
        "name": "Deluxe King",
        "size_sqm": 36,
        "max_guests": 2,
        "base_rate_usd": 330,
        "description": "Corner room with a seating area and a bath, higher floors.",
    },
    "twin": {
        "room_type": "twin",
        "name": "Deluxe Twin",
        "size_sqm": 36,
        "max_guests": 2,
        "base_rate_usd": 330,
        "description": "Two double beds, same footprint as the Deluxe King.",
    },
    "junior_suite": {
        "room_type": "junior_suite",
        "name": "Junior Suite",
        "size_sqm": 52,
        "max_guests": 3,
        "base_rate_usd": 495,
        "description": "Separate living area, sofa bed, and a dressing room.",
    },
    "executive_suite": {
        "room_type": "executive_suite",
        "name": "Executive Suite",
        "size_sqm": 74,
        "max_guests": 4,
        "base_rate_usd": 780,
        "description": "One bedroom, dining table for six, and Executive Lounge access.",
    },
    "presidential": {
        "room_type": "presidential",
        "name": "Presidential Suite",
        "size_sqm": 160,
        "max_guests": 6,
        "base_rate_usd": 2400,
        "description": "Two bedrooms, private terrace, butler service. One per property.",
    },
}

# Multiplier applied to a room type's base rate, per property.
PROPERTY_RATE_FACTOR: dict[str, float] = {
    "MER-LON": 1.35,
    "MER-NYC": 1.25,
    "MER-SIN": 1.05,
    "MER-DXB": 0.95,
    "MER-CMB": 0.70,
}

RATE_PLANS: dict[str, dict[str, Any]] = {
    "flexible": {
        "rate_plan": "flexible",
        "name": "Flexible",
        "adjustment_pct": 0,
        "cancellation": "Free cancellation until 18:00 on the day of arrival.",
        "prepayment": "None. Settled at check-out.",
    },
    "advance": {
        "rate_plan": "advance",
        "name": "Advance Purchase",
        "adjustment_pct": -15,
        "cancellation": "Non-refundable.",
        "prepayment": "Full amount charged at booking.",
    },
    "member": {
        "rate_plan": "member",
        "name": "Meridian Circle Member",
        "adjustment_pct": -10,
        "cancellation": "Free cancellation until 24 hours before arrival.",
        "prepayment": "None. Members only.",
    },
}

# --------------------------------------------------------------------------
# Property detail
# --------------------------------------------------------------------------

AMENITIES: dict[str, list[dict[str, Any]]] = {
    "MER-LON": [
        {"amenity": "Spa", "hours": "07:00-21:00", "notes": "Six treatment rooms, booking required."},
        {"amenity": "Fitness centre", "hours": "24 hours", "notes": "Keycard access."},
        {"amenity": "Valet parking", "hours": "24 hours", "notes": "GBP 55 per night."},
        {"amenity": "Wi-Fi", "hours": "24 hours", "notes": "Free, all areas."},
    ],
    "MER-NYC": [
        {"amenity": "Fitness centre", "hours": "05:00-23:00", "notes": "Peloton studio on 4."},
        {"amenity": "Business centre", "hours": "24 hours", "notes": "Printing and eight work pods."},
        {"amenity": "Parking", "hours": "24 hours", "notes": "USD 72 per night, self-park."},
        {"amenity": "Wi-Fi", "hours": "24 hours", "notes": "Free, all areas."},
    ],
    "MER-SIN": [
        {"amenity": "Infinity pool", "hours": "06:00-22:00", "notes": "Level 40, adults after 19:00."},
        {"amenity": "Spa", "hours": "10:00-22:00", "notes": "Booking required."},
        {"amenity": "Fitness centre", "hours": "24 hours", "notes": "Keycard access."},
        {"amenity": "Wi-Fi", "hours": "24 hours", "notes": "Free, all areas."},
    ],
    "MER-DXB": [
        {"amenity": "Private marina", "hours": "07:00-19:00", "notes": "Dhow cruises twice daily."},
        {"amenity": "Pool", "hours": "06:00-20:00", "notes": "Two pools, one shaded family pool."},
        {"amenity": "Kids club", "hours": "09:00-18:00", "notes": "Ages 4-12, free for guests."},
        {"amenity": "Wi-Fi", "hours": "24 hours", "notes": "Free, all areas."},
    ],
    "MER-CMB": [
        {"amenity": "Rooftop pool", "hours": "06:00-20:00", "notes": "Ocean-facing, level 12."},
        {"amenity": "Ayurvedic spa", "hours": "09:00-21:00", "notes": "Booking required."},
        {"amenity": "Fitness centre", "hours": "06:00-22:00", "notes": ""},
        {"amenity": "Wi-Fi", "hours": "24 hours", "notes": "Free, all areas."},
    ],
}

DINING: dict[str, list[dict[str, Any]]] = {
    "MER-LON": [
        {"venue": "Carlisle Grill", "cuisine": "British", "meals": ["breakfast", "dinner"],
         "hours": "06:30-10:30, 18:00-22:30", "dress_code": "Smart casual", "reservations": True},
        {"venue": "The Long Bar", "cuisine": "Cocktails, small plates", "meals": ["drinks"],
         "hours": "16:00-01:00", "dress_code": "Smart casual", "reservations": False},
        {"venue": "In-room dining", "cuisine": "International", "meals": ["breakfast", "lunch", "dinner"],
         "hours": "24 hours", "dress_code": None, "reservations": False},
    ],
    "MER-NYC": [
        {"venue": "Lex & 45", "cuisine": "American brasserie", "meals": ["breakfast", "lunch", "dinner"],
         "hours": "06:00-22:00", "dress_code": "Casual", "reservations": True},
        {"venue": "Terrace 12", "cuisine": "Rooftop bar", "meals": ["drinks"],
         "hours": "17:00-24:00 (May-Oct)", "dress_code": "Smart casual", "reservations": True},
        {"venue": "In-room dining", "cuisine": "International", "meals": ["breakfast", "lunch", "dinner"],
         "hours": "24 hours", "dress_code": None, "reservations": False},
    ],
    "MER-SIN": [
        {"venue": "Marina Table", "cuisine": "Peranakan", "meals": ["lunch", "dinner"],
         "hours": "11:30-14:30, 18:00-22:30", "dress_code": "Smart casual", "reservations": True},
        {"venue": "Level 40", "cuisine": "Bar, Japanese small plates", "meals": ["drinks", "dinner"],
         "hours": "17:00-01:00", "dress_code": "Smart casual", "reservations": True},
        {"venue": "In-room dining", "cuisine": "International", "meals": ["breakfast", "lunch", "dinner"],
         "hours": "24 hours", "dress_code": None, "reservations": False},
    ],
    "MER-DXB": [
        {"venue": "Creekside", "cuisine": "Levantine", "meals": ["breakfast", "dinner"],
         "hours": "06:30-11:00, 19:00-23:30", "dress_code": "Casual", "reservations": True},
        {"venue": "Dhow Deck", "cuisine": "Seafood grill", "meals": ["dinner"],
         "hours": "18:30-23:00", "dress_code": "Smart casual", "reservations": True},
        {"venue": "In-room dining", "cuisine": "International", "meals": ["breakfast", "lunch", "dinner"],
         "hours": "24 hours", "dress_code": None, "reservations": False},
    ],
    "MER-CMB": [
        {"venue": "Galle Face Kitchen", "cuisine": "Sri Lankan", "meals": ["breakfast", "lunch", "dinner"],
         "hours": "06:30-22:00", "dress_code": "Casual", "reservations": False},
        {"venue": "Salt Bar", "cuisine": "Cocktails", "meals": ["drinks"],
         "hours": "16:00-24:00", "dress_code": "Casual", "reservations": False},
        {"venue": "In-room dining", "cuisine": "International", "meals": ["breakfast", "lunch", "dinner"],
         "hours": "06:00-23:00", "dress_code": None, "reservations": False},
    ],
}

RECOMMENDATIONS: dict[str, dict[str, list[dict[str, str]]]] = {
    "MER-LON": {
        "restaurants": [
            {"name": "Quo Vadis", "note": "Soho institution, 12 minutes by cab."},
            {"name": "Kiln", "note": "Thai barbecue on Brewer Street, no reservations."},
        ],
        "culture": [
            {"name": "Royal Academy", "note": "Six minutes' walk through Burlington Arcade."},
            {"name": "Wallace Collection", "note": "Free entry, rarely crowded before noon."},
        ],
        "family": [{"name": "Hyde Park Diana Memorial", "note": "15 minutes on foot."}],
        "outdoors": [{"name": "Green Park", "note": "Directly opposite the hotel."}],
    },
    "MER-NYC": {
        "restaurants": [
            {"name": "Grand Central Oyster Bar", "note": "Four blocks, go at opening."},
            {"name": "Sushi Yasuda", "note": "Two blocks east, book two weeks out."},
        ],
        "culture": [
            {"name": "Morgan Library", "note": "Ten minutes' walk, quiet weekday mornings."},
            {"name": "MoMA", "note": "15 minutes on foot."},
        ],
        "family": [{"name": "Bryant Park", "note": "Carousel and seasonal market, eight minutes."}],
        "outdoors": [{"name": "East River Esplanade", "note": "Running path, enter at 51st."}],
    },
    "MER-SIN": {
        "restaurants": [
            {"name": "Lau Pa Sat", "note": "Hawker centre, five minutes. Satay street from 19:00."},
            {"name": "Odette", "note": "National Gallery, book well ahead."},
        ],
        "culture": [{"name": "ArtScience Museum", "note": "Across the bay, 12 minutes on foot."}],
        "family": [{"name": "Gardens by the Bay", "note": "Light show at 19:45 and 20:45."}],
        "outdoors": [{"name": "Marina Bay waterfront loop", "note": "3.5 km, flat, shaded in parts."}],
    },
    "MER-DXB": {
        "restaurants": [{"name": "Al Ustad Special Kabab", "note": "Bur Dubai, cash only."}],
        "culture": [{"name": "Al Fahidi Historical District", "note": "Abra across the creek, 1 AED."}],
        "family": [{"name": "Dubai Frame", "note": "20 minutes by cab, book online."}],
        "outdoors": [{"name": "Creek Park", "note": "Early morning before the heat."}],
    },
    "MER-CMB": {
        "restaurants": [{"name": "Ministry of Crab", "note": "Old Dutch Hospital, book ahead."}],
        "culture": [{"name": "Gangaramaya Temple", "note": "Ten minutes by tuk-tuk."}],
        "family": [{"name": "Galle Face Green", "note": "Kite flying and street food at sunset."}],
        "outdoors": [{"name": "Beira Lake loop", "note": "Best before 08:00."}],
    },
}

# --------------------------------------------------------------------------
# Guests, loyalty and bookings
#
# The subject values below are the ThunderID `sub` claims seeded by
# scripts/seed-thunderid.sh. They are how the Stay server resolves "me".
# --------------------------------------------------------------------------

LOYALTY_TIERS: dict[str, dict[str, Any]] = {
    "none": {
        "tier": "none",
        "name": "Not a member",
        "benefits": [],
    },
    "silver": {
        "tier": "silver",
        "name": "Meridian Circle Silver",
        "benefits": [
            "Member rate (10% off flexible)",
            "Late check-out to 13:00 subject to availability",
            "Free Wi-Fi upgrade",
        ],
    },
    "gold": {
        "tier": "gold",
        "name": "Meridian Circle Gold",
        "benefits": [
            "Member rate (10% off flexible)",
            "Guaranteed late check-out to 14:00",
            "Welcome amenity",
            "Executive Lounge access at selected properties",
        ],
    },
    "platinum": {
        "tier": "platinum",
        "name": "Meridian Circle Platinum",
        "benefits": [
            "Member rate (10% off flexible)",
            "Guaranteed late check-out to 16:00",
            "Suite upgrade on arrival subject to availability",
            "Executive Lounge access at all properties",
            "Dedicated Platinum line",
        ],
    },
}

GUESTS: dict[str, dict[str, Any]] = {
    "alice@meridianhotels.com": {
        "subject": "alice@meridianhotels.com",
        "name": "Alice Fernando",
        "email": "alice@meridianhotels.com",
        "member_number": "MC-4471-9930",
        "tier": "silver",
        "points": 18_420,
        "points_to_next_tier": 11_580,
        "next_tier": "gold",
        "member_since": "2021-06-14",
        "preferences": {
            "floor": "high",
            "bed": "king",
            "pillow": "firm",
            "newspaper": "none",
            "dietary": "vegetarian",
        },
    },
    "raj@meridianhotels.com": {
        "subject": "raj@meridianhotels.com",
        "name": "Raj Mehta",
        "email": "raj@meridianhotels.com",
        "member_number": "MC-1180-2254",
        "tier": "platinum",
        "points": 164_900,
        "points_to_next_tier": 0,
        "next_tier": None,
        "member_since": "2013-02-03",
        "preferences": {
            "floor": "high",
            "bed": "king",
            "pillow": "soft",
            "newspaper": "Financial Times",
            "dietary": "none",
        },
    },
}

STAFF: dict[str, dict[str, Any]] = {
    "frontdesk@meridianhotels.com": {
        "subject": "frontdesk@meridianhotels.com",
        "name": "Sam Okonkwo",
        "role": "front_desk",
        "property": "MER-LON",
    },
}

BOOKINGS: dict[str, dict[str, Any]] = {
    "MER7Q42K": {
        "confirmation_code": "MER7Q42K",
        "guest_subject": "alice@meridianhotels.com",
        "guest_name": "Alice Fernando",
        "property": "MER-LON",
        "room_type": "deluxe",
        "rate_plan": "member",
        "check_in": "2027-01-14",
        "check_out": "2027-01-17",
        "nights": 3,
        "guests": 2,
        "room_number": None,
        "status": "confirmed",
        "late_checkout_until": None,
        "upgrade_status": None,
        "notes": [],
    },
    "MER338XB": {
        "confirmation_code": "MER338XB",
        "guest_subject": "alice@meridianhotels.com",
        "guest_name": "Alice Fernando",
        "property": "MER-CMB",
        "room_type": "standard",
        "rate_plan": "advance",
        "check_in": "2027-03-02",
        "check_out": "2027-03-05",
        "nights": 3,
        "guests": 1,
        "room_number": None,
        "status": "confirmed",
        "late_checkout_until": None,
        "upgrade_status": None,
        "notes": [],
    },
    "MER9KD71": {
        "confirmation_code": "MER9KD71",
        "guest_subject": "raj@meridianhotels.com",
        "guest_name": "Raj Mehta",
        "property": "MER-NYC",
        "room_type": "executive_suite",
        "rate_plan": "flexible",
        "check_in": "2026-12-18",
        "check_out": "2026-12-22",
        "nights": 4,
        "guests": 1,
        "room_number": "2814",
        "status": "in_house",
        "late_checkout_until": None,
        "upgrade_status": None,
        "notes": ["Platinum arrival amenity delivered 18 Dec."],
    },
    "MER5TT06": {
        "confirmation_code": "MER5TT06",
        "guest_subject": "raj@meridianhotels.com",
        "guest_name": "Raj Mehta",
        "property": "MER-SIN",
        "room_type": "junior_suite",
        "rate_plan": "member",
        "check_in": "2027-02-09",
        "check_out": "2027-02-12",
        "nights": 3,
        "guests": 2,
        "room_number": None,
        "status": "confirmed",
        "late_checkout_until": None,
        "upgrade_status": None,
        "notes": [],
    },
}

# --------------------------------------------------------------------------
# Meetings and events
# --------------------------------------------------------------------------

EVENT_SPACES: dict[str, list[dict[str, Any]]] = {
    "MER-LON": [
        {"space_id": "LON-BALL", "name": "Carlisle Ballroom", "area_sqm": 420,
         "capacity": {"theatre": 400, "banquet": 260, "cabaret": 180, "boardroom": 60, "u_shape": 70},
         "natural_light": False, "ceiling_m": 5.2, "day_rate_usd": 4200, "divisible_into": 3},
        {"space_id": "LON-MAY", "name": "Mayfair Room", "area_sqm": 95,
         "capacity": {"theatre": 80, "banquet": 50, "cabaret": 40, "boardroom": 26, "u_shape": 30},
         "natural_light": True, "ceiling_m": 3.1, "day_rate_usd": 1100, "divisible_into": 1},
        {"space_id": "LON-BOARD", "name": "The Library Boardroom", "area_sqm": 42,
         "capacity": {"theatre": 0, "banquet": 0, "cabaret": 0, "boardroom": 14, "u_shape": 0},
         "natural_light": True, "ceiling_m": 2.9, "day_rate_usd": 750, "divisible_into": 1},
    ],
    "MER-NYC": [
        {"space_id": "NYC-GRAND", "name": "Lexington Grand Ballroom", "area_sqm": 860,
         "capacity": {"theatre": 900, "banquet": 600, "cabaret": 420, "boardroom": 90, "u_shape": 110},
         "natural_light": False, "ceiling_m": 6.4, "day_rate_usd": 9800, "divisible_into": 4},
        {"space_id": "NYC-CONF", "name": "Conference Floor (8 rooms)", "area_sqm": 540,
         "capacity": {"theatre": 420, "banquet": 300, "cabaret": 220, "boardroom": 140, "u_shape": 160},
         "natural_light": True, "ceiling_m": 3.4, "day_rate_usd": 6400, "divisible_into": 8},
        {"space_id": "NYC-EXEC", "name": "Executive Boardroom", "area_sqm": 58,
         "capacity": {"theatre": 0, "banquet": 0, "cabaret": 0, "boardroom": 20, "u_shape": 0},
         "natural_light": True, "ceiling_m": 3.0, "day_rate_usd": 1250, "divisible_into": 1},
    ],
    "MER-SIN": [
        {"space_id": "SIN-BAY", "name": "Marina Bay Ballroom", "area_sqm": 610,
         "capacity": {"theatre": 620, "banquet": 400, "cabaret": 280, "boardroom": 70, "u_shape": 85},
         "natural_light": True, "ceiling_m": 5.8, "day_rate_usd": 6900, "divisible_into": 3},
        {"space_id": "SIN-STUDIO", "name": "Studio 40", "area_sqm": 120,
         "capacity": {"theatre": 110, "banquet": 70, "cabaret": 56, "boardroom": 30, "u_shape": 34},
         "natural_light": True, "ceiling_m": 3.3, "day_rate_usd": 1800, "divisible_into": 2},
    ],
    "MER-DXB": [
        {"space_id": "DXB-MAJLIS", "name": "Creek Majlis", "area_sqm": 380,
         "capacity": {"theatre": 360, "banquet": 240, "cabaret": 160, "boardroom": 54, "u_shape": 64},
         "natural_light": True, "ceiling_m": 4.8, "day_rate_usd": 3400, "divisible_into": 2},
        {"space_id": "DXB-DECK", "name": "Marina Deck (outdoor)", "area_sqm": 300,
         "capacity": {"theatre": 0, "banquet": 180, "cabaret": 140, "boardroom": 0, "u_shape": 0},
         "natural_light": True, "ceiling_m": 0.0, "day_rate_usd": 2600, "divisible_into": 1},
    ],
    "MER-CMB": [
        {"space_id": "CMB-OCEAN", "name": "Ocean Ballroom", "area_sqm": 290,
         "capacity": {"theatre": 280, "banquet": 180, "cabaret": 120, "boardroom": 44, "u_shape": 52},
         "natural_light": True, "ceiling_m": 4.4, "day_rate_usd": 1900, "divisible_into": 2},
        {"space_id": "CMB-MEET", "name": "Galle Meeting Room", "area_sqm": 68,
         "capacity": {"theatre": 60, "banquet": 36, "cabaret": 28, "boardroom": 18, "u_shape": 22},
         "natural_light": True, "ceiling_m": 3.0, "day_rate_usd": 520, "divisible_into": 1},
    ],
}

CATERING_PACKAGES: dict[str, dict[str, Any]] = {
    "day_delegate": {
        "package": "day_delegate",
        "name": "Day Delegate",
        "per_person_usd": 95,
        "includes": [
            "Arrival tea and coffee",
            "Mid-morning break with pastries",
            "Two-course working lunch",
            "Afternoon break",
            "Still and sparkling water, notepads, Wi-Fi",
        ],
        "min_guests": 15,
    },
    "executive_day": {
        "package": "executive_day",
        "name": "Executive Day Delegate",
        "per_person_usd": 165,
        "includes": [
            "Everything in Day Delegate",
            "Three-course plated lunch",
            "Barista service throughout",
            "Dedicated event host",
        ],
        "min_guests": 10,
    },
    "gala_dinner": {
        "package": "gala_dinner",
        "name": "Gala Dinner",
        "per_person_usd": 240,
        "includes": [
            "Drinks reception with canapes",
            "Four-course dinner",
            "Half a bottle of wine per guest",
            "Staging, linen and centrepieces",
        ],
        "min_guests": 40,
    },
    "reception": {
        "package": "reception",
        "name": "Standing Reception",
        "per_person_usd": 78,
        "includes": ["Two hours of beer, wine and soft drinks", "Six canape varieties"],
        "min_guests": 25,
    },
}

AV_EQUIPMENT: list[dict[str, Any]] = [
    {"item": "LED wall (3m x 2m)", "day_rate_usd": 1400, "notes": "Includes operator."},
    {"item": "Projector and 4m screen", "day_rate_usd": 420, "notes": ""},
    {"item": "Handheld or lapel microphone", "day_rate_usd": 85, "notes": "Per unit."},
    {"item": "Hybrid streaming package", "day_rate_usd": 1850,
     "notes": "Two cameras, vision mixer, Teams or Zoom feed."},
    {"item": "Simultaneous interpretation booth", "day_rate_usd": 1200,
     "notes": "Per language. Interpreters not included."},
    {"item": "Stage lighting rig", "day_rate_usd": 960, "notes": "Ballrooms only."},
]

SETUP_STYLES = ["theatre", "banquet", "cabaret", "boardroom", "u_shape"]


# --------------------------------------------------------------------------
# Helpers shared by more than one server
# --------------------------------------------------------------------------


def property_or_error(property_code: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Resolve a property code, returning (property, error)."""
    if not isinstance(property_code, str):
        return None, {"error": "property_code must be a string."}
    code = property_code.strip().upper()
    if code not in PROPERTIES:
        return None, {
            "error": f"Unknown property code '{property_code}'.",
            "known_properties": [
                {"code": c, "name": p["name"], "city": p["city"]} for c, p in PROPERTIES.items()
            ],
        }
    return PROPERTIES[code], None


def nightly_rate(property_code: str, room_type: str, rate_plan: str = "flexible") -> int:
    """Nightly rate in USD for a room type at a property on a given rate plan."""
    base = ROOM_TYPES[room_type]["base_rate_usd"]
    factor = PROPERTY_RATE_FACTOR.get(property_code.upper(), 1.0)
    adjustment = RATE_PLANS.get(rate_plan, RATE_PLANS["flexible"])["adjustment_pct"]
    return round(base * factor * (1 + adjustment / 100))
