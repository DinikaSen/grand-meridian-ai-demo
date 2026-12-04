# Meridian Reservations — API Portal / MCP hub entry

In the API Portal: **Settings → MCP Servers → + Add MCP Server**. Upload
`meridian-reservations-definition.yaml` as the **definition** and fill the form with the values
below.

| Field | Value |
|---|---|
| Name | `Meridian Reservations` |
| Version | `v1.0` |
| Type | `Mcp` |
| Description | This MCP provides room availability, rates and booking across Meridian Hotels. Search room types, check availability and total price for a stay, and compare the Flexible, Advance Purchase and Member rate plans. Searching is open to anyone; creating a booking requires a signed-in user. |
| Production URL | `https://meridian-ai-gateway.choreolabsdemos.com:8443/default/meridian-reservations/mcp` |
| Sandbox URL | *(leave empty)* |
| Tags | `hospitality, reservations, availability, rates, booking` |
| Labels | `default` |
| Applicable subscription plans | Bronze, Silver, Gold |
| Agent visibility | `VISIBLE` |
| Technical owner | *(your choice)* |

**Who it is for:** booking and travel agents. Used by the Meridian chat agent (search tools only).

## Tools

| Tool | Purpose |
|---|---|
| `list_room_types` | Room types at a property with size, occupancy and from-rate |
| `search_availability` | Availability and total price for dates, party size and room type |
| `get_rate_details` | Compare rate plans: price, cancellation terms, prepayment |
| `create_booking` | Create a booking and return a confirmation code |

The definition is generated from the gateway's own `tools/list` by
`generate.py`, so it matches what the proxy advertises. Re-run it after
changing a tool or its docstring in `demo/mcp/`, then upload the new file.
