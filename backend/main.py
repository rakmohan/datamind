"""
DataMind — application entrypoint.

Builds the FastAPI app via api.app.create_app() and starts uvicorn.
The MCP server (port 8011) is launched in a daemon thread alongside the API.
"""

from __future__ import annotations

import threading

import uvicorn

from api.app import create_app
from config import get_settings
from logger import setup_logging

settings = get_settings()
setup_logging(settings.log_level)

# Single app instance — importable by uvicorn workers and test clients
app = create_app()


def _start_mcp_server() -> None:
    """Start the MCP SSE server in a background thread (best-effort)."""
    try:
        from datamind_mcp.server import run_server
        run_server()
    except ImportError:
        from logger import get_logger
        get_logger(__name__).warning("mcp package not installed — MCP server skipped")
    except Exception as exc:
        from logger import get_logger
        get_logger(__name__).error("MCP server failed to start", error=str(exc))


if __name__ == "__main__":
    # Launch MCP server in background thread so it shares the same process
    mcp_thread = threading.Thread(target=_start_mcp_server, daemon=True, name="mcp-server")
    mcp_thread.start()

    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=settings.api_port,
        reload=False,   # reload=True breaks daemon threads; use watchfiles separately
        log_level=settings.log_level.lower(),
    )
