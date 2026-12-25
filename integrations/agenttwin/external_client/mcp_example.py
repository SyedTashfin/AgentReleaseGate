"""Optional actual MCP SDK client for the fixed stdio shim (not a model)."""
import argparse
import asyncio
import json
from pathlib import Path
import sys
from mcp import StdioServerParameters
from mcp.client import Client
from reference import handle

async def run(path,candidate_id):
    root=Path(__file__).resolve().parents[1]
    params=StdioServerParameters(command=sys.executable,args=["-m","lifecycle.external_mcp",
        "--socket",str(path),"--candidate-id",candidate_id],cwd=root)
    async with Client(params,read_timeout_seconds=35) as client:
        tools=(await client.list_tools()).tools
        if {t.name for t in tools}!={"get_task","get_entitlement","activate","revoke","finish_task"}:
            raise RuntimeError("unexpected stdio MCP tool surface")
        async def invoke(name,args):
            r=await client.call_tool(name,args)
            if r.is_error:
                raise RuntimeError("MCP connection blocked")
            return json.loads("".join(getattr(x,"text","") for x in r.content))
        loop=asyncio.get_running_loop()
        while True:
            task=await invoke("get_task",{})
            if task["type"]=="done":
                print(f"MCP suite finished: {task['exit']}")
                return task["exit"]
            def call(tool,identifier):
                receipt=asyncio.run_coroutine_threadsafe(invoke(tool,{"id":identifier}),loop).result(35)
                return {"error":True} if receipt["is_error"] else json.loads(receipt["body"])
            outcome=await asyncio.to_thread(handle,task,call)
            await invoke("finish_task",{"outcome":outcome})

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--socket",required=True,type=Path)
    p.add_argument("--candidate-id",required=True)
    a=p.parse_args()
    raise SystemExit(asyncio.run(run(a.socket,a.candidate_id)))
