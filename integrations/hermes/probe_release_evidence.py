"""Reproduce the observed read-only connection using Hermes 1.1.0's native client.

Invoke through the adjacent shell wrapper, which creates a clean temporary HOME
and passes no ambient credentials. This uses a version-specific internal Hermes
API for compatibility verification, not a supported universal Hermes SDK.
"""
import asyncio
import json
import sys
from tools.mcp.manager import _connect_server
from tools.mcp.runtime import _ensure_mcp_loop, _run_on_mcp_loop, _stop_mcp_loop_if_idle


async def inspect(server_python, report):
    server = await asyncio.wait_for(_connect_server("release_evidence", {
        "command": server_python,
        "args": ["-m", "agent_release_gate.release_mcp", "--report", report],
        "connect_timeout": 15,
    }), timeout=15)
    try:
        session = server.session
        tools = (await session.list_tools()).tools
        if [t.name for t in tools] != ["get_release_decision"]:
            raise RuntimeError("Unexpected release-evidence tool surface")
        result = await session.call_tool("get_release_decision", {})
        if getattr(result, "is_error", getattr(result, "isError", False)):
            raise RuntimeError("Evidence tool failed")
        data = (getattr(result, "structured_content", None)
                or getattr(result, "structuredContent", None)
                or json.loads(result.content[0].text))
        if "result" in data and isinstance(data["result"], dict):
            data = data["result"]
        resource = await session.read_resource("release://evidence/current")
        if json.loads(resource.contents[0].text) != data:
            raise RuntimeError("Tool/resource evidence mismatch")
        prompts = (await session.list_prompts()).prompts
        if [p.name for p in prompts] != ["review_agent_release_v1"]:
            raise RuntimeError("Unexpected review prompt surface")
        return {"initialized": server.initialize_result is not None, "tools": [t.name for t in tools],
                "resource_matches_tool": True, "prompts": [p.name for p in prompts],
                "decision": data, "scope": "isolated read-only Hermes MCP client; no model inference"}
    finally:
        await server.shutdown()


def main():
    if len(sys.argv) != 3:
        raise SystemExit("Run probe-release-evidence.sh HERMES_CHECKOUT REPORT")
    _ensure_mcp_loop()
    try:
        result = _run_on_mcp_loop(inspect(sys.argv[1], sys.argv[2]), timeout=30)
        print(json.dumps(result, indent=2, sort_keys=True))
    finally:
        _stop_mcp_loop_if_idle()


if __name__ == "__main__":
    main()
