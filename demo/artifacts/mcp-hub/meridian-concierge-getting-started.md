# Getting started with Meridian Concierge

## Connect

| | |
|---|---|
| Endpoint | `https://meridian-ai-gateway.choreolabsdemos.com:8443/default/meridian-concierge/mcp` |
| Transport | Streamable HTTP |
| Authentication | OAuth 2.0 bearer token, sent as `Authorization: Bearer <token>` |
| Identity provider | Meridian ThunderID, `https://meridian-thunderid.choreolabsdemos.com:8090` |
| Discovery | `https://meridian-ai-gateway.choreolabsdemos.com:8443/default/meridian-concierge/.well-known/oauth-protected-resource` |

A request without a valid token is answered with `401` and a `WWW-Authenticate`
header pointing at the discovery document above.

### Claude Code

Add this to a `.mcp.json` file in your project folder. Claude Code signs you in
through your browser the first time it connects (run `/mcp`, pick the server
and choose **Authenticate**), then keeps the token fresh by itself.

```json
{
  "mcpServers": {
    "meridian-concierge": {
      "type": "http",
      "url": "https://meridian-ai-gateway.choreolabsdemos.com:8443/default/meridian-concierge/mcp",
      "oauth": {
        "authServerMetadataUrl": "https://meridian-thunderid.choreolabsdemos.com:8090/.well-known/openid-configuration",
        "clientId": "6FgYK8xbGVb6qw6fCrnuYg",
        "callbackPort": 8088
      }
    }
  }
}
```

`clientId` is Meridian's shared public client for MCP tools. It has no secret:
what you may do is decided by the user who signs in. Port 8088 must be free on
your machine, because the sign-in returns to `http://localhost:8088/callback`.

### Any other client

Send a token you already hold as a header:

```json
{
  "mcpServers": {
    "meridian-concierge": {
      "type": "http",
      "url": "https://meridian-ai-gateway.choreolabsdemos.com:8443/default/meridian-concierge/mcp",
      "headers": { "Authorization": "Bearer ${MERIDIAN_TOKEN}" }
    }
  }
}
```

## Who may call what

Any signed-in application or user. No roles are needed.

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

- "What time does the pool close at the Singapore hotel, and where should I eat nearby?"
- "Which Meridian hotels have a spa?"
