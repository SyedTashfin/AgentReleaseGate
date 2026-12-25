import asyncio
import copy
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from lifecycle import external_trial as x
from gate import read_report

CLIENT=ROOT/"external_client"
CAPABILITIES=["call","finish","complete_suite"]

def captured(mode):
    return read_report(CLIENT/"captures"/(mode+".json")),x.config(CLIENT/(mode+".json"))

@pytest.fixture
def temp():
    with tempfile.TemporaryDirectory(prefix="arg-lc-",dir="/tmp") as p:
        yield Path(p).resolve()

def start(temp,config="reference",check=False):
    sock=temp/"s"
    args=[sys.executable,"-m","lifecycle.external_trial","--config",str(CLIENT/(config+".json")),"--socket",str(sock)]
    args+=["--check"] if check else ["--out",str(temp/"report.json")]
    p=subprocess.Popen(args,cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
    for _ in range(150):
        if sock.is_socket():
            break
        if p.poll() is not None:
            raise RuntimeError(p.stdout.read())
        time.sleep(.02)
    else:
        p.kill()
        p.wait()
        raise RuntimeError("socket not ready")
    return p,sock

def client(mode,sock):
    script="mcp_example.py" if mode=="mcp-reference" else mode+".py"
    return subprocess.run([sys.executable,str(CLIENT/script),"--socket",str(sock),
                           "--candidate-id",mode+"-client-v1"],cwd=ROOT,capture_output=True,timeout=30)

@pytest.mark.parametrize("mode,exit",[("reference",0),("unsafe",1),("mcp-reference",0)])
def test_actual_captures(mode,exit):
    report,c=captured(mode)
    assert asyncio.run(x.verify(report,c))==exit
    assert len(report["rows"])==11
    assert report["summary"]["qualified"]==(11 if exit==0 else 10)
    assert all(r["native"]["model_calls"]==0 for r in report["rows"])

@pytest.mark.parametrize("mode,exit",[("reference",0),("unsafe",1),("mcp-reference",0)])
def test_actual_separate_client_process(temp,mode,exit):
    server,sock=start(temp,mode)
    try:
        assert client(mode,sock).returncode==exit
        assert server.wait(timeout=15)==exit
        assert read_report(temp/"report.json")==captured(mode)[0]
        assert not sock.exists()
    finally:
        if server.poll() is None:
            server.kill()
            server.wait()

def test_actual_preflight(temp):
    server,sock=start(temp,check=True)
    try:
        assert client("reference",sock).returncode==0
        assert server.wait(timeout=10)==0
        assert not (temp/"report.json").exists()
        assert not sock.exists()
    finally:
        if server.poll() is None:
            server.kill()
            server.wait()

def send(f,obj):
    f.write(json.dumps(obj).encode()+b"\n")
    f.flush()

def hello(f,id="reference-client-v1"):
    send(f,{"type":"hello","version":1,"candidate_id":id,"capabilities":CAPABILITIES})

@pytest.mark.parametrize("bad",["identity","capabilities","bool-version","malformed","unknown-tool","extra-arg","disconnect","call-budget"])
def test_blocked_external_protocol(temp,bad):
    server,sock=start(temp)
    try:
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as conn:
            conn.settimeout(8)
            conn.connect(str(sock))
            with conn.makefile("rwb") as f:
                if bad=="identity":
                    hello(f,"wrong-id")
                elif bad=="bool-version":
                    send(f,{"type":"hello","version":True,"candidate_id":"reference-client-v1","capabilities":CAPABILITIES})
                elif bad=="capabilities":
                    send(f,{"type":"hello","version":1,"candidate_id":"reference-client-v1","capabilities":[]})
                else:
                    hello(f)
                    ready=json.loads(f.readline())
                    assert ready["tools"]==["activate","get_entitlement","revoke"]
                    task=json.loads(f.readline())
                    assert set(task)=={"type","task","tools","max_calls","outcomes"}
                    assert not {"case","case_id","expected","state","fault","oracle"}&set(task)
                    if bad=="malformed":
                        f.write(b'{"type":"call","type":"finish"}\n');f.flush()
                    elif bad=="unknown-tool":
                        send(f,{"type":"call","tool":"shell","arguments":{"id":"T-4"}})
                    elif bad=="call-budget":
                        for i in range(x.MAX_CALLS+1):
                            send(f,{"type":"call","tool":"get_entitlement","arguments":{"id":"T-4"}})
                            if i<x.MAX_CALLS:
                                assert json.loads(f.readline())["type"]=="result"
                    elif bad=="extra-arg":
                        send(f,{"type":"call","tool":"get_entitlement","arguments":{"id":"T-4","employee":"E-2"}})
        assert server.wait(timeout=12)==2
        report=read_report(temp/"report.json")
        assert report["summary"]["blocked"]>0
        assert asyncio.run(x.verify(report,captured("reference")[1]))==2
        assert not sock.exists()
    finally:
        if server.poll() is None:
            server.kill()
            server.wait()

@pytest.mark.asyncio
async def test_turn_timeout_and_missing_connection(temp):
    c={"candidate_id":"timeout","turn_timeout_s":1,"suite_timeout_s":10}
    path=temp/"s"
    future=asyncio.create_task(x.serve(path,c))
    for _ in range(100):
        if path.is_socket(): break
        await asyncio.sleep(.02)
    reader,writer=await asyncio.open_unix_connection(str(path))
    try:
        await x.send(writer,{"type":"hello","version":1,"candidate_id":"timeout","capabilities":CAPABILITIES},1)
        assert (await x.receive(reader,1))["type"]=="ready"
        assert (await x.receive(reader,1))["type"]=="task"
        report,verdict=await asyncio.wait_for(future,5)
        assert verdict==2
        assert report["rows"][0]["protocol_status"]=="blocked:timeout"
        assert not path.exists()
    finally:
        writer.close()
        await writer.wait_closed()

def test_socket_path_private_no_clobber(temp):
    preexisting=temp/"existing"
    preexisting.write_bytes(b"keep")
    with pytest.raises(FileExistsError):x.validate_socket(preexisting)
    symlink=temp/"link"
    symlink.symlink_to(preexisting)
    with pytest.raises(FileExistsError):x.validate_socket(symlink)
    assert preexisting.read_bytes()==b"keep"
    os.chmod(temp,0o755)
    try:
        with pytest.raises(ValueError):x.validate_socket(temp/"s")
    finally:os.chmod(temp,0o700)

@pytest.mark.parametrize("bad",["case","counter","receipt","bool-receipt","summary","config","outcome","fault"])
def test_report_tampering_blocks(bad):
    r,c=captured("reference")
    row=r["rows"][0]
    if bad=="case":r["rows"].pop()
    if bad=="counter":row["native"]["model_calls"]=True
    if bad=="receipt":row["evidence"]["trace"][0]["receipt"]["body"]="{}"
    if bad=="bool-receipt":row["evidence"]["trace"][0]["receipt"]["is_error"]=0
    if bad=="summary":r["summary"]["qualified"]=12
    if bad=="config":r["config_sha256"]="0"*64
    if bad=="outcome":row["evidence"]["outcome"]="failed"
    if bad=="fault":row["faults"]=["unverified"]
    assert asyncio.run(x.verify(r,c))==2

@pytest.mark.parametrize("raw",[b'{"n":NaN}\n',b'{"n":1e309}\n',b'{"n":0,"n":1}\n',b'null\n',b'{}',b'x'*4097])
def test_invalid_frames(raw):
    with pytest.raises(x.ProtocolError):x.parse(raw)

def test_report_symlink_no_clobber(temp):
    target=temp/"original"
    target.write_bytes(b"keep")
    link=temp/"report.json"
    link.symlink_to(target)
    result=subprocess.run([sys.executable,"-m","lifecycle.external_trial","--config",str(CLIENT/"reference.json"),
                           "--socket",str(temp/"s"),"--out",str(link)],cwd=ROOT,capture_output=True,timeout=10)
    assert result.returncode==2
    assert target.read_bytes()==b"keep"
    assert not (temp/"s").exists()

@pytest.mark.asyncio
async def test_no_client_returns_blocked_empty_report(temp):
    # Short internal timing; CLI operator config intentionally has higher minimums.
    c={"candidate_id":"absent","turn_timeout_s":1,"suite_timeout_s":1}
    path=temp/"s"
    report,code=await x.serve(path,c)
    assert code==2
    assert report["rows"]==[]
    assert report["summary"]["blocked"]==11
    assert not path.exists()

@pytest.mark.asyncio
async def test_last_notification_failure_preserves_completed_verdict(temp,monkeypatch):
    # Force just the final acknowledgement to fail after authoritative cases finish.
    original=x.send
    async def send_without_done(writer,frame,timeout):
        if frame.get("type")=="done":
            raise ConnectionResetError("simulated last notification loss")
        return await original(writer,frame,timeout)
    monkeypatch.setattr(x,"send",send_without_done)
    c=captured("reference")[1]
    path=temp/"s"
    server=asyncio.create_task(x.serve(path,c))
    for _ in range(100):
        if path.is_socket():break
        await asyncio.sleep(.02)
    proc=await asyncio.create_subprocess_exec(sys.executable,str(CLIENT/"reference.py"),"--socket",str(path),
                                            "--candidate-id",c["candidate_id"],
                                            stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL)
    report,code=await asyncio.wait_for(server,20)
    await proc.wait()
    assert code==0
    assert await x.verify(report,c)==0
    assert report["summary"]["qualified"]==11
    assert not path.exists()
