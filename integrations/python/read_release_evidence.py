#!/usr/bin/env python3
"""Connect as an independent MCP client to the read-only local release evidence server."""
import argparse
import asyncio
import json
from pathlib import Path
import sys
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import AnyUrl


async def read(report, adapter_python):
    params = StdioServerParameters(command=adapter_python, args=[
        "-m", "agent_release_gate.release_mcp", "--report", str(report.resolve()),
    ])
    async with asyncio.timeout(30):
        async with stdio_client(params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as client:
                await client.initialize()
                tools = {item.name for item in (await client.list_tools()).tools}
                if tools != {"get_release_decision"}:
                    raise RuntimeError(f"unexpected MCP tool surface: {sorted(tools)}")
                resources = {str(item.uri) for item in (await client.list_resources()).resources}
                prompts = {item.name for item in (await client.list_prompts()).prompts}
                if resources != {"release://evidence/current"} or prompts != {"review_agent_release_v1"}:
                    raise RuntimeError("unexpected MCP resource or prompt surface")
                result = await client.call_tool("get_release_decision", {})
                if result.isError:
                    raise RuntimeError("evidence tool returned an error")
                from_tool = result.structuredContent or json.loads(result.content[0].text)
                contents = (await client.read_resource(AnyUrl("release://evidence/current"))).contents
                if len(contents) != 1:
                    raise RuntimeError("unexpected MCP resource response")
                from_resource = json.loads(contents[0].text)
                if from_tool != from_resource:
                    raise RuntimeError("tool and resource evidence disagree")
                return from_tool


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--adapter-python", default=sys.executable)
    args = parser.parse_args()
    try:
        evidence = asyncio.run(read(args.report,args.adapter_python))
    except Exception as exc:
        print(f"BLOCKED: read-only MCP connection failed: {exc}",file=sys.stderr)
        return 2
    print(json.dumps(evidence,indent=2))
    # A regression report is a successful retrieval, not a release approval.
    return 0 if evidence.get("status") != "blocked_invalid_evidence" else 2


if __name__ == "__main__":
    sys.exit(main())
