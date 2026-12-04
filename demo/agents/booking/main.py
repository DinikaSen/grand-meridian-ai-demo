"""Entry point: Agent Manager starts the agent with `python main.py`."""

from __future__ import annotations

import uvicorn

import tracing  # noqa: F401  must run before `import agent` so the LangChain instrumentor is in place first
from agent import PORT, app

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=PORT)
