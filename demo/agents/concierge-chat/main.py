"""Static-file host for the concierge chat page — deployed as its own Agent
Manager component in the same project as the two agents it talks to.

Same project means same address, so the browser never sends a cross-origin
request to the agents and the gateway's CORS policy never comes into it.

Not an agent in any real sense; just a static-file server that deploys
through the same buildpack pipeline as the agents.
"""

from __future__ import annotations

import os

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

app = FastAPI(title="Meridian Hotels Concierge Chat")


@app.get("/health")
def health() -> dict[str, bool]:
    return {"ok": True}


# html=True serves index.html for "/" and lets client-relative asset paths
# resolve normally regardless of whatever path prefix the
# gateway routes this component under.
app.mount("/", StaticFiles(directory="web", html=True), name="static")

if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run(app, host="0.0.0.0", port=port)
