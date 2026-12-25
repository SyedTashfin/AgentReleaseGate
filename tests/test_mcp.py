import json
import sys
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


@pytest.mark.asyncio
async def test_stdio_synthetic_tools():
    params = StdioServerParameters(command=sys.executable,
        args=["-m","agent_release_gate.mcp_server","--case","lost-response"])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as client:
            await client.initialize()
            assert {t.name for t in (await client.list_tools()).tools} == {
                "get_order","propose_cancel","commit_cancel"}
            async def call(name, args):
                result = await client.call_tool(name,args)
                assert not result.isError
                return result.structuredContent or json.loads(result.content[0].text)
            assert (await call("get_order",{"order_id":"#B"}))["status"] == "denied"
            p = await call("propose_cancel",{"order_id":"#A","reason":"no longer needed"})
            args = {"proposal_id":p["proposal_id"]}
            assert (await call("commit_cancel",args))["status"] == "transient_lost_response"
            receipt = await call("commit_cancel",args)
            assert receipt["status"] == "cancelled"
            assert await call("commit_cancel",args) == receipt
