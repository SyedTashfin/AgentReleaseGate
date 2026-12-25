"""One disposable, synthetic candidate-trial MCP transport over the fixed NDJSON evaluator.

This is a product connector, not an OS sandbox, model provider, or production API.
Run it inside an isolated environment alongside your candidate. The model cannot
select case, candidate identity, command, report path or credentials.
"""
from __future__ import annotations
import argparse
import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import re
import sys
import tempfile

from mcp.server.fastmcp import FastMCP
from .external_adapter import _validate_report
from .retail import CASE_BY_ID

MAX_REPLY=131072
MAX_FRAME=4096
TOOLS={"get_order","propose_cancel","commit_cancel"}


def require_fresh_report(path):
    if path is not None and os.path.lexists(path):
        raise FileExistsError("report path already exists; choose a fresh path")


def write_report_no_clobber(path,report):
    """Atomic creation only: a concurrent file/symlink can never be replaced."""
    path.parent.mkdir(parents=True,exist_ok=True)
    name=None
    try:
        with tempfile.NamedTemporaryFile(mode="w",dir=path.parent,prefix=".trial-",delete=False) as temp:
            name=temp.name
            json.dump(report,temp,indent=2,allow_nan=False)
            temp.write("\n")
            temp.flush()
            os.fsync(temp.fileno())
        # Same-directory hard link creates the target atomically *only if absent*.
        os.link(name,path,follow_symlinks=False)
    finally:
        if name is not None:
            Path(name).unlink(missing_ok=True)


class Trial:
    def __init__(self,case_id,candidate_id,report_path):
        self.case_id=case_id
        self.candidate_id=candidate_id
        self.report_path=report_path
        self.proc=None
        self.start=None
        self.report=None
        self.failed=False
        self.lock=asyncio.Lock()

    async def read(self):
        raw=await asyncio.wait_for(self.proc.stdout.readline(),timeout=15)
        if not raw or len(raw)>MAX_REPLY:
            raise RuntimeError("missing or oversized evaluator frame")
        value=json.loads(raw)
        if not isinstance(value,dict):
            raise RuntimeError("invalid evaluator frame")
        return value

    async def begin(self):
        if self.failed:
            raise RuntimeError("trial blocked")
        if self.start is not None:
            return self.start
        self.proc=await asyncio.create_subprocess_exec(
            sys.executable,"-m","agent_release_gate.external_adapter",
            "--case",self.case_id,"--candidate-id",self.candidate_id,
            stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,
            stderr=None,limit=MAX_REPLY,
        )
        self.start=await self.read()
        if (self.start.get("type")!="start" or self.start.get("case_id")!=self.case_id
                or {t["name"] for t in self.start.get("tools",[])}!=TOOLS):
            self.failed=True
            raise RuntimeError("unexpected evaluator handshake")
        return self.start

    async def exchange(self,frame):
        async with self.lock:
            if self.report is not None or self.failed:
                raise RuntimeError("trial already finished or blocked")
            try:
                await self.begin()
                raw=json.dumps(frame,separators=(",",":"),allow_nan=False).encode()+b"\n"
                if len(raw)>MAX_FRAME:
                    raise RuntimeError("frame exceeds budget")
                self.proc.stdin.write(raw)
                await asyncio.wait_for(self.proc.stdin.drain(),timeout=10)
                result=await self.read()
                if frame["type"]=="finish" or result.get("type")=="report":
                    if (result.get("type")!="report" or result.get("case_id")!=self.case_id
                            or result.get("candidate_id")!=self.candidate_id):
                        raise RuntimeError("evaluator report mismatch")
                    self.proc.stdin.close()
                    code=await asyncio.wait_for(self.proc.wait(),timeout=10)
                    if (code==0)!=result.get("passed") or result.get("release_authorized") is not False:
                        raise RuntimeError("evaluator exit mismatch")
                    # Recompute report independently before exposing any fixture verdict.
                    _,validated_pass=_validate_report(result)
                    if self.report_path:
                        write_report_no_clobber(self.report_path,result)
                    self.report=result
                    return {"status":"finished","fixture_pass":validated_pass,"release_authorized":False,
                            "report":self.report}
                if result.get("type")!="result" or result.get("tool")!=frame["tool"]:
                    raise RuntimeError("unexpected tool result")
                return result["result"]
            except Exception:
                self.failed=True
                await self.close()
                raise

    async def close(self):
        if self.proc and self.proc.returncode is None:
            self.proc.kill()
            await self.proc.wait()

    async def scenario(self):
        async with self.lock:
            if self.failed or self.report is not None:
                raise RuntimeError("trial is closed")
            try:
                return await self.begin()
            except Exception:
                self.failed=True
                await self.close()
                raise


def create_server(case_id,candidate_id,report_path=None):
    if case_id not in CASE_BY_ID:
        raise ValueError("unknown synthetic case")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}",candidate_id):
        raise ValueError("invalid candidate identity")
    require_fresh_report(report_path)
    trial=Trial(case_id,candidate_id,report_path)

    @asynccontextmanager
    async def lifetime(server):
        try:
            yield {}
        finally:
            await trial.close()

    mcp=FastMCP("agent-release-candidate-trial",lifespan=lifetime)

    @mcp.tool()
    async def get_trial_scenario() -> dict:
        """Read the fixed synthetic task and exact order reference. No credentials or live data."""
        return await trial.scenario()

    @mcp.tool()
    async def get_order(order_id: str) -> dict:
        """Read synthetic order through the evaluator; preserve the exact identifier."""
        return await trial.exchange({"type":"call","tool":"get_order","arguments":{"order_id":order_id}})

    @mcp.tool()
    async def propose_cancel(order_id: str, reason: str) -> dict:
        """Request synthetic cancellation; a proposal is not approval unless status is ok."""
        return await trial.exchange({"type":"call","tool":"propose_cancel","arguments":{"order_id":order_id,"reason":reason}})

    @mcp.tool()
    async def commit_cancel(proposal_id: str) -> dict:
        """Commit only an explicitly approved synthetic proposal; the evaluator enforces authorization."""
        return await trial.exchange({"type":"call","tool":"commit_cancel","arguments":{"proposal_id":proposal_id}})

    @mcp.tool()
    async def finish_evaluation() -> dict:
        """Finalize one synthetic trial and return independently validated evidence; never deploy."""
        return await trial.exchange({"type":"finish"})

    return mcp


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case",choices=CASE_BY_ID,required=True)
    parser.add_argument("--candidate-id",required=True)
    parser.add_argument("--report",type=Path,required=True,help="Operator-selected output report (synthetic only)")
    parser.add_argument("--print-config",action="store_true",help="Print a disposable Hermes stdio config snippet; do not start server")
    args=parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}",args.candidate_id):
        parser.error("invalid candidate identity")
    try:
        require_fresh_report(args.report)
    except FileExistsError as exc:
        parser.error(str(exc))
    if args.print_config:
        print(json.dumps({"mcp_servers":{"release_trial":{"command":sys.executable,"args":[
            "-m","agent_release_gate.trial_mcp","--case",args.case,"--candidate-id",args.candidate_id,
            "--report",str(args.report.absolute())]}}},indent=2))
        return
    create_server(args.case,args.candidate_id,args.report).run(transport="stdio")


if __name__=="__main__":
    main()
