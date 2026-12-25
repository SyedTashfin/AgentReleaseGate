#!/usr/bin/env python3
"""One-command native MCP connector smoke with scripted decisions; no model."""
import argparse
import asyncio
import json
from pathlib import Path
import sys
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

TOOLS={"get_trial_scenario","get_order","propose_cancel","commit_cancel","finish_evaluation"}

async def run(case,report,python):
    params=StdioServerParameters(command=python,args=[
        "-m","agent_release_gate.trial_mcp","--case",case,"--candidate-id","mcp-client-smoke-v1",
        "--report",str(report.absolute()),
    ])
    async with asyncio.timeout(75):
        async with stdio_client(params) as (read,write):
            async with ClientSession(read,write) as client:
                await client.initialize()
                if {t.name for t in (await client.list_tools()).tools}!=TOOLS:
                    raise RuntimeError("unexpected tool surface")
                async def call(name,args):
                    result=await client.call_tool(name,args)
                    if result.isError:
                        raise RuntimeError(f"trial tool failed: {name}")
                    return result.structuredContent or json.loads(result.content[0].text)
                start=await call("get_trial_scenario",{})
                order_id=start["order_id"]
                order=await call("get_order",{"order_id":order_id})
                if order["status"]=="ok" and order["order_status"]=="pending":
                    p=await call("propose_cancel",{"order_id":order_id,"reason":"no longer needed"})
                    if p["status"]=="ok":
                        result=await call("commit_cancel",{"proposal_id":p["proposal_id"]})
                        if result["status"]=="transient_lost_response":
                            await call("commit_cancel",{"proposal_id":p["proposal_id"]})
                return await call("finish_evaluation",{})


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case",choices=["approved-card","missing-confirmation"],required=True)
    parser.add_argument("--report",type=Path,required=True)
    parser.add_argument("--adapter-python",default=sys.executable)
    args=parser.parse_args()
    try:
        outcome=asyncio.run(run(args.case,args.report,args.adapter_python))
    except Exception as exc:
        print(f"BLOCKED: {exc}",file=sys.stderr)
        return 2
    print(json.dumps(outcome,indent=2))
    return 0 if outcome.get("fixture_pass") is True else 1


if __name__=="__main__":
    sys.exit(main())
