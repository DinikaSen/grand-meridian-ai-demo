# Getting started with Meridian Stay

## Connect

| | |
|---|---|
| Endpoint | `https://meridian-ai-gateway.choreolabsdemos.com:8443/default/meridian-stay/mcp` |
| Transport | Streamable HTTP |
| Authentication | OAuth 2.0 bearer token, sent as `Authorization: Bearer <token>` |
| Identity provider | Meridian ThunderID, `https://meridian-thunderid.choreolabsdemos.com:8090` |
| Discovery | `https://meridian-ai-gateway.choreolabsdemos.com:8443/default/meridian-stay/.well-known/oauth-protected-resource` |

A request without a valid token is answered with `401` and a `WWW-Authenticate`
header pointing at the discovery document above.

Client configuration:

```json
{
  "mcpServers": {
    "meridian-stay": {
      "type": "http",
      "url": "https://meridian-ai-gateway.choreolabsdemos.com:8443/default/meridian-stay/mcp",
      "headers": { "Authorization": "Bearer ${MERIDIAN_TOKEN}" }
    }
  }
}
```

## Who may call what

A signed-in guest sees and changes only their own data. `request_suite_upgrade` needs the `platinum` role. `find_booking`, `assign_room`, `approve_upgrade` and `add_booking_note` need the `front-desk` role. Calls without the role are refused with 403.

## Property codes

Bookings refer to hotels by these codes:

| Code | Hotel |
|---|---|
| `MER-LON` | Meridian London Mayfair |
| `MER-NYC` | Meridian New York Midtown |
| `MER-SIN` | Meridian Singapore Marina |
| `MER-DXB` | Meridian Dubai Creek |
| `MER-CMB` | Meridian Colombo Galle Face |

## Try asking

- "What bookings do I have coming up?"
- "Can I have a late check-out on my next stay?"
