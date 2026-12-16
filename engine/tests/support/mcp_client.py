"""The HTTP client a test hands to the MCP SDK's streamable HTTP transport."""

import httpx2

#: The timeouts the MCP SDK gives the client it creates itself when none is
#: passed (``create_mcp_http_client``: 30 s to connect, write or wait for the
#: pool, 300 s between reads). A ``tools/call`` answer is a response the server
#: keeps open while the tool runs, so the read timeout bounds the tool, not the
#: network: the first ``browser_navigate`` launches Chromium. A bare
#: ``httpx2.AsyncClient`` reads for 5 s, which a loaded machine exceeds and the
#: real MCP client (the Claude CLI) never imposes.
MCP_CLIENT_TIMEOUT = httpx2.Timeout(30.0, read=300.0)


def mcp_http_client(token: str) -> httpx2.AsyncClient:
    """A client that presents the run's MCP token, with the SDK's timeouts."""
    return httpx2.AsyncClient(
        headers={"Authorization": f"Bearer {token}"}, timeout=MCP_CLIENT_TIMEOUT, trust_env=False
    )
