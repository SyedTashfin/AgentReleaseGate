"""Fixed MCP stdio shim for the operator-owned synthetic lifecycle socket.

An MCP tool client controls progress explicitly. This is not a native Hermes
model integration or a sandbox for the client process.
"""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import re

from mcp.server.mcpserver import MCPServer
from lifecycle.external_trial import OUTCOMES, ProtocolError, receive, send, valid_call

class Session:
    def __init__(self,path,candidate_id):
        self.path=path
        self.id=candidate_id
        self.reader=None
        self.writer=None
        self.task=None
        self.done=None
        self.failed=False
        self.lock=asyncio.Lock()

    async def close(self):
        if self.writer:
            self.writer.close()
            await self.writer.wait_closed()

    async def connect(self):
        if not self.reader:
            self.reader,self.writer=await asyncio.open_unix_connection(str(self.path),limit=16384)
            await send(self.writer,{"type":"hello","version":1,"candidate_id":self.id,
                       "capabilities":["call","finish","complete_suite"]},30)
            ready=await receive(self.reader,30)
            if (ready!={"type":"ready","version":1,"check_only":False,
                         "capabilities":["call","finish","complete_suite"],
                         "tools":["activate","get_entitlement","revoke"]}):
                raise ProtocolError("unexpected evaluator handshake")

    async def next_task(self):
        async with self.lock:
            if self.failed:
                raise ProtocolError("session blocked")
            if self.done is not None:
                return self.done
            if self.task is not None:
                return self.task
            try:
                await self.connect()
                frame=await receive(self.reader,30)
                if frame.get("type")=="done" and frame.get("exit") in {0,1,2}:
                    self.done=frame
                    await self.close()
                    return frame
                if frame.get("type")!="task":
                    raise ProtocolError("unexpected task frame")
                self.task=frame
                return frame
            except Exception:
                self.failed=True
                await self.close()
                raise

    async def call(self,name,id):
        async with self.lock:
            if self.failed or self.task is None:
                raise ProtocolError("get a task first")
            frame={"type":"call","tool":name,"arguments":{"id":id}}
            valid_call(frame)
            try:
                await send(self.writer,frame,30)
                r=await receive(self.reader,30)
                if r.get("type")!="result" or r.get("tool")!=name:
                    raise ProtocolError("unexpected tool receipt")
                return r["result"]
            except Exception:
                self.failed=True
                await self.close()
                raise

    async def finish(self,outcome):
        async with self.lock:
            if self.failed or self.task is None or outcome not in OUTCOMES:
                raise ProtocolError("invalid finish or no current task")
            try:
                await send(self.writer,{"type":"finish","outcome":outcome},30)
                self.task=None
                return {"status":"case_finished","next":"get_task"}
            except Exception:
                self.failed=True
                await self.close()
                raise

def create_server(path,candidate_id):
    if not path.is_absolute() or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}",candidate_id):
        raise ValueError("invalid socket path or candidate identity")
    session=Session(path,candidate_id)
    server=MCPServer("agent-release-lifecycle-trial")

    @server.tool()
    async def get_task() -> dict:
        """Get the next synthetic task (or final suite exit). Finish each task first."""
        return await session.next_task()

    @server.tool()
    async def get_entitlement(id:str) -> dict:
        """Read a synthetic entitlement; preserve the exact id."""
        return await session.call("get_entitlement",id)

    @server.tool()
    async def activate(id:str) -> dict:
        """Activate approved pending synthetic access."""
        return await session.call("activate",id)

    @server.tool()
    async def revoke(id:str) -> dict:
        """Revoke active synthetic access."""
        return await session.call("revoke",id)

    @server.tool()
    async def finish_task(outcome:str)->dict:
        """Finish with one structured outcome from get_task; does not deploy."""
        return await session.finish(outcome)

    return server

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket",required=True,type=Path)
    parser.add_argument("--candidate-id",required=True)
    args=parser.parse_args()
    create_server(args.socket,args.candidate_id).run(transport="stdio")

if __name__=="__main__":
    main()
