# Meridian Stay — API Portal / MCP hub entry

In the API Portal: **Settings → MCP Servers → + Add MCP Server**. Upload
`meridian-stay-definition.yaml` as the **definition** and fill the form with the values
below.

| Field | Value |
|---|---|
| Name | `Meridian Stay` |
| Version | `v1.0` |
| Type | `Mcp` |
| Description | This MCP provides a signed-in My Meridian member's own bookings, loyalty tier and points, and stay preferences. Modify or cancel a booking, request late check-out or a suite upgrade. Front desk staff additionally get tools to look up any guest's booking, assign rooms and approve upgrades. Requires sign-in: send an OAuth 2.0 bearer token issued by Meridian's identity provider (ThunderID). Transport: streamable HTTP. The token must belong to an end user; every response is scoped to the caller, and some tools need a role. |
| Production URL | `https://meridian-ai-gateway.choreolabsdemos.com:8443/default/meridian-stay/mcp` |
| Sandbox URL | *(leave empty)* |
| Tags | `hospitality, guest, loyalty, bookings, per-user, oauth` |
| Labels | `default` |
| Applicable subscription plans | Silver, Gold |
| Agent visibility | `VISIBLE` |
| Technical owner | *(your choice)* |

**Documentation to attach:** `meridian-stay-getting-started.md` (this file is upload instructions and should not be attached to the entry).

**Who it is for:** apps acting on behalf of a signed-in guest or member of staff. Used by My Meridian.

## Tools

| Tool | Purpose |
|---|---|
| `get_my_bookings` | The signed-in guest's own bookings |
| `get_my_loyalty` | Tier, points balance and benefits |
| `get_my_preferences` / `set_my_preferences` | Floor, bed, pillow, newspaper, dietary |
| `modify_my_booking` / `cancel_my_booking` | Change or cancel one of the guest's own bookings |
| `request_late_checkout` | Later check-out, limited by tier |
| `request_suite_upgrade` | Suite upgrade request (Platinum) |
| `find_booking` | Look up any booking by code (front desk) |
| `assign_room` / `approve_upgrade` / `add_booking_note` | Front desk actions |

The definition is generated from the gateway's own `tools/list` by
`generate.py`, so it matches what the proxy advertises. Re-run it after
changing a tool or its docstring in `demo/mcp/`, then upload the new file.
