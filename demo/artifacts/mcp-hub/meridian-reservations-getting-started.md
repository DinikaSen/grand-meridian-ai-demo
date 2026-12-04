# Getting started with Meridian Reservations

## Connect

| | |
|---|---|
| Endpoint | `https://meridian-ai-gateway.choreolabsdemos.com:8443/default/meridian-reservations/mcp` |
| Transport | Streamable HTTP |
| Authentication | OAuth 2.0 bearer token, sent as `Authorization: Bearer <token>` |
| Identity provider | Meridian ThunderID, `https://meridian-thunderid.choreolabsdemos.com:8090` |
| Discovery | `https://meridian-ai-gateway.choreolabsdemos.com:8443/default/meridian-reservations/.well-known/oauth-protected-resource` |

A request without a valid token is answered with `401` and a `WWW-Authenticate`
header pointing at the discovery document above.

Client configuration:

```json
{
  "mcpServers": {
    "meridian-reservations": {
      "type": "http",
      "url": "https://meridian-ai-gateway.choreolabsdemos.com:8443/default/meridian-reservations/mcp",
      "headers": { "Authorization": "Bearer ${MERIDIAN_TOKEN}" }
    }
  }
}
```

## Who may call what

Searching (`list_room_types`, `search_availability`, `get_rate_details`): any signed-in application or user. `create_booking`: a signed-in user only; an application calling with its own identity is refused with 403.

## Property codes

Tools that take a `property_code` expect one of:

| Code | Hotel |
|---|---|
| `MER-LON` | Meridian London Mayfair |
| `MER-NYC` | Meridian New York Midtown |
| `MER-SIN` | Meridian Singapore Marina |
| `MER-DXB` | Meridian Dubai Creek |
| `MER-CMB` | Meridian Colombo Galle Face |

## Try asking

- "What deluxe rooms are free at MER-LON from 14 January 2027 for 3 nights, and what would that cost?"
