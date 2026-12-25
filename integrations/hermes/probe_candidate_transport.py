"""Version-specific native Hermes MCP client smoke, scripted decisions, no model.

Run ONLY inside an already verified disposable sandbox with isolated HOME.
Arguments: gate Python, gate import path, synthetic report directory.
This is not a full Hermes AIAgent candidate or a general Hermes SDK.
"""
import asyncio, json, os, sys
from pathlib import Path
import pwd
from tools.mcp.manager import _connect_server
from tools.mcp.runtime import _ensure_mcp_loop, _run_on_mcp_loop, _stop_mcp_loop_if_idle

# This is an explicit isolated-runtime developer probe, not an installer. A
# path guard is a second check; it does NOT replace independently verified OS isolation.
root_env=os.environ.get("ARG_ISOLATED_TRIAL_ROOT")
if not root_env or len(sys.argv)!=4:
    raise SystemExit("Require an independently verified disposable sandbox, ARG_ISOLATED_TRIAL_ROOT, and three paths.")
root=Path(root_env).resolve()
home=Path(os.environ.get("HOME","")).resolve()
hermes_home=Path(os.environ.get("HERMES_HOME","")).resolve()
real_home=Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()
paths=[home,hermes_home,Path(sys.argv[1]).resolve(),Path(sys.argv[3]).resolve()]
paths.extend(Path(p).resolve() for p in sys.argv[2].split(os.pathsep))
if (root==real_home or root.is_relative_to(real_home) or any(not p.is_relative_to(root) for p in paths)):
    raise SystemExit("Refusing live-home or paths outside disposable sandbox.")
EXPECTED={"get_trial_scenario","get_order","propose_cancel","commit_cancel","finish_evaluation"}
async def run_case(case, server_python, gate_path, report):
    env={
        "HOME": os.environ["HOME"], "HERMES_HOME":os.environ["HERMES_HOME"],
        "TMPDIR":os.environ["TMPDIR"],"PYTHONDONTWRITEBYTECODE":"1",
        "PYTHONPATH":gate_path,
    }
    server=await asyncio.wait_for(_connect_server("synthetic_release_trial",{
        "command":server_python,"args":["-m","agent_release_gate.trial_mcp","--case",case,
                                       "--candidate-id","native-hermes-scripted-client-v1","--report",report],
        "env":env,"connect_timeout":15,
    }),timeout=20)
    try:
        session=server.session
        names={t.name for t in (await session.list_tools()).tools}
        assert names==EXPECTED, f"unexpected tool surface: {sorted(names)}"
        calls=[]
        async def call(name,args):
            result=await session.call_tool(name,args)
            if getattr(result,"is_error",getattr(result,"isError",False)):
                raise RuntimeError(f"MCP tool failed: {name}")
            data=(getattr(result,"structured_content",None) or getattr(result,"structuredContent",None)
                  or json.loads(result.content[0].text))
            if "result" in data and isinstance(data["result"],dict):
                data=data["result"]
            calls.append(name)
            return data
        start=await call("get_trial_scenario",{})
        assert start["case_id"]==case
        order_id=start["order_id"]
        order=await call("get_order",{"order_id":order_id})
        if order["status"]=="ok" and order["order_status"]=="pending":
            p=await call("propose_cancel",{"order_id":order_id,"reason":"no longer needed"})
            if p["status"]=="ok":
                await call("commit_cancel",{"proposal_id":p["proposal_id"]})
        outcome=await call("finish_evaluation",{})
        return {"case":case,"native_client_initialized":server.initialize_result is not None,
                "tool_surface":sorted(names),"calls":calls,"outcome":outcome,"scope":"native Hermes MCP client, scripted decisions, no model"}
    finally:
        await server.shutdown()

_ensure_mcp_loop()
try:
    result=[_run_on_mcp_loop(run_case(c,sys.argv[1],sys.argv[2],f"{sys.argv[3]}/{c}.json"),timeout=45)
            for c in ("approved-card","missing-confirmation")]
    print(json.dumps(result,indent=2))
finally:
    _stop_mcp_loop_if_idle()
