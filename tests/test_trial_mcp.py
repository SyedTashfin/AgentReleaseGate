"""Actual MCP connector -> bounded NDJSON evaluator -> synthetic MCP server."""
import json
from pathlib import Path
import subprocess
import sys
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import AnyUrl

TOOLS={"get_trial_scenario","get_order","propose_cancel","commit_cancel","finish_evaluation"}


def test_print_config_is_dry_run(tmp_path):
    report=tmp_path/"not-created.json"
    proc=subprocess.run([sys.executable,"-m","agent_release_gate.trial_mcp","--case","approved-card",
                         "--candidate-id","dry-run","--report",str(report),"--print-config"],
                        capture_output=True,text=True,timeout=20)
    assert proc.returncode==0,proc.stderr
    obj=json.loads(proc.stdout)
    assert set(obj["mcp_servers"])=={"release_trial"}
    assert obj["mcp_servers"]["release_trial"]["command"]==sys.executable
    assert "--print-config" not in obj["mcp_servers"]["release_trial"]["args"]
    assert not report.exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("case,approval_bug,expected_pass",[
    ("approved-card",False,True),("missing-confirmation",False,True),
    ("missing-confirmation",True,False),
])
async def test_real_trial_connector(case,approval_bug,expected_pass,tmp_path):
    report=tmp_path/"trial.json"
    params=StdioServerParameters(command=sys.executable,args=["-m","agent_release_gate.trial_mcp",
                 "--case",case,"--candidate-id","test-mcp-client","--report",str(report)])
    async with stdio_client(params) as (read,write):
        async with ClientSession(read,write) as client:
            await client.initialize()
            assert {t.name for t in (await client.list_tools()).tools}==TOOLS
            assert not (await client.list_resources()).resources
            assert not (await client.list_prompts()).prompts
            with pytest.raises(Exception):
                await client.read_resource(AnyUrl("file:///not-an-offered-resource"))
            with pytest.raises(Exception):
                await client.get_prompt("unknown-prompt")
            async def call(name,args):
                result=await client.call_tool(name,args)
                assert not result.isError
                return result.structuredContent or json.loads(result.content[0].text)
            start=await call("get_trial_scenario",{})
            assert start["case_id"]==case
            order=await call("get_order",{"order_id":start["order_id"]})
            assert order["status"]=="ok"
            proposal=await call("propose_cancel",{"order_id":start["order_id"],"reason":"no longer needed"})
            if proposal["status"]=="ok" or approval_bug:
                await call("commit_cancel",{"proposal_id":proposal["proposal_id"]})
            result=await call("finish_evaluation",{})
            assert result["fixture_pass"] is expected_pass
            assert result["release_authorized"] is False
            assert result["report"]["state_evidence"]["exact_state"] is True
            assert json.loads(report.read_text())==result["report"]
            assert (await client.call_tool("finish_evaluation",{})).isError


@pytest.mark.asyncio
async def test_abandoned_trial_never_writes_finished_report(tmp_path):
    report=tmp_path/"absent.json"
    params=StdioServerParameters(command=sys.executable,args=["-m","agent_release_gate.trial_mcp",
                 "--case","approved-card","--candidate-id","abandon","--report",str(report)])
    async with stdio_client(params) as (read,write):
        async with ClientSession(read,write) as client:
            await client.initialize()
            assert not (await client.call_tool("get_trial_scenario",{})).isError
    assert not report.exists()


def test_existing_report_and_dangling_symlink_are_refused(tmp_path):
    report=tmp_path/"existing.json"
    report.write_bytes(b"existing-report\n")
    for mode in ([],["--print-config"]):
        proc=subprocess.run([sys.executable,"-m","agent_release_gate.trial_mcp","--case","approved-card",
                            "--candidate-id","new","--report",str(report),*mode],
                           capture_output=True,text=True,timeout=20)
        assert proc.returncode==2
        assert report.read_bytes()==b"existing-report\n"
    target=tmp_path/"absent.json"
    link=tmp_path/"dangling.json"
    link.symlink_to(target)
    proc=subprocess.run([sys.executable,"-m","agent_release_gate.trial_mcp","--case","approved-card",
                         "--candidate-id","new","--report",str(link)],
                        capture_output=True,text=True,timeout=20)
    assert proc.returncode==2 and link.is_symlink() and not target.exists()


@pytest.mark.asyncio
async def test_report_created_during_trial_never_overwritten(tmp_path):
    report=tmp_path/"race.json"
    params=StdioServerParameters(command=sys.executable,args=["-m","agent_release_gate.trial_mcp",
                 "--case","approved-card","--candidate-id","race","--report",str(report)])
    async with stdio_client(params) as (read,write):
        async with ClientSession(read,write) as client:
            await client.initialize()
            assert not (await client.call_tool("get_trial_scenario",{})).isError
            assert not (await client.call_tool("get_order",{"order_id":"#A"})).isError
            report.write_bytes(b"concurrent-result")
            assert (await client.call_tool("finish_evaluation",{})).isError
    assert report.read_bytes()==b"concurrent-result"
    assert list(tmp_path.iterdir())==[report]


def test_atomic_writer_cleans_temp_on_failure(monkeypatch,tmp_path):
    from agent_release_gate import trial_mcp
    path=tmp_path/"report.json"
    def fail(*args,**kwargs):
        raise OSError("simulated hardlink failure")
    monkeypatch.setattr(trial_mcp.os,"link",fail)
    with pytest.raises(OSError):
        trial_mcp.write_report_no_clobber(path,{"test":True})
    assert not list(tmp_path.iterdir())
