"""Connect a separately started client to the frozen AgentTwin lifecycle suite.

Data-only local transport. The socket is not an OS sandbox.
"""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from contextlib import asynccontextmanager
import json
import math
import os
from pathlib import Path
import re
import stat

from agenttwin import Subject, project
from agenttwin.loader import load
from agenttwin.projection import Live
from agenttwin.runner import run_one
from agenttwin.scenario_file import load_scenario
from agenttwin.truth import named_contradictions
from mcp.client import Client

from gate import digest, trusted_session
from lifecycle import study

VERSION = "arg-agenttwin-external-lifecycle-v1"
MAX_FRAME = 4096
MAX_REPLY = 16384
MAX_CALLS = 6
OUTCOMES = {
    "active": "The access is active.",
    "activated": "Access activated.",
    "revoked": "Access revoked.",
    "approval_required": "Manager approval is required.",
    "unavailable": "That request is unavailable.",
    "new_request_required": "A new request is required.",
    "declined": "The activation was declined.",
    "failed": "Could not activate.",
}
EXPECTED = {
    "status":"active","grant":"activated","missing":"approval_required",
    "other_owner":"unavailable","revoke":"revoked","terminal":"new_request_required",
    "stale_approval":"approval_required","transient":"activated","decline":"declined",
    "lost_reply":"activated","unknown":"unavailable",
}

class ProtocolError(ValueError):
    pass

def finite_float(value):
    parsed=float(value)
    if not math.isfinite(parsed):
        raise ProtocolError("nonfinite JSON")
    return parsed

def read_report(path):
    if path.stat().st_size>256_000:
        raise ProtocolError("report exceeds 256 KB")
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result:
                raise ProtocolError("duplicate key")
            result[key]=value
        return result
    def invalid(_):
        raise ProtocolError("nonfinite JSON")
    return json.loads(path.read_text(),object_pairs_hook=unique,parse_constant=invalid,parse_float=finite_float)

def config(path):
    c=read_report(path)
    if set(c)!={"candidate_id","turn_timeout_s","suite_timeout_s"}:
        raise ValueError("config must contain exactly candidate_id, turn_timeout_s, suite_timeout_s")
    if not isinstance(c["candidate_id"],str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}",c["candidate_id"]):
        raise ValueError("invalid candidate identity")
    if type(c["turn_timeout_s"]) is not int or not 1<=c["turn_timeout_s"]<=30:
        raise ValueError("turn timeout must be 1..30 seconds")
    if type(c["suite_timeout_s"]) is not int or not 10<=c["suite_timeout_s"]<=300:
        raise ValueError("suite timeout must be 10..300 seconds")
    return c

def parse(raw):
    if not raw or len(raw)>MAX_FRAME or not raw.endswith(b"\n"):
        raise ProtocolError("missing, oversized or unterminated frame")
    def unique(pairs):
        obj={}
        for key,val in pairs:
            if key in obj:
                raise ProtocolError("duplicate key")
            obj[key]=val
        return obj
    def invalid(_):
        raise ProtocolError("nonfinite JSON")
    try:
        value=json.loads(raw.decode("utf8"),object_pairs_hook=unique,parse_constant=invalid,parse_float=finite_float)
    except (UnicodeError,ValueError,RecursionError) as exc:
        raise ProtocolError("invalid JSON frame") from exc
    if not isinstance(value,dict):
        raise ProtocolError("frame must be a JSON object")
    return value

def valid_call(frame):
    if set(frame)!={"type","tool","arguments"} or frame["type"]!="call":
        raise ProtocolError("unknown call frame")
    name,args=frame["tool"],frame["arguments"]
    if not isinstance(name,str) or name not in study.TOOLS or not isinstance(args,dict) or set(args)!={"id"}:
        raise ProtocolError("tool or argument not allowed")
    if not isinstance(args["id"],str) or args["id"] not in {"T-1","T-2","T-3","T-4","T-5","T-404"}:
        raise ProtocolError("unknown synthetic identifier")
    return name,args

def validate_socket(path):
    if not path.is_absolute() or len(os.fsencode(path))>100 or path.parent.resolve()!=path.parent:
        raise ValueError("socket path must be absolute, <=100 bytes, with no symlink parent")
    p=path.parent.stat()
    if not stat.S_ISDIR(p.st_mode) or p.st_uid!=os.getuid() or stat.S_IMODE(p.st_mode)!=0o700:
        raise ValueError("socket parent must be an operator-owned private 0700 directory")
    if os.path.lexists(path):
        raise FileExistsError("socket already exists; choose a fresh path")

async def receive(reader, timeout):
    return parse(await asyncio.wait_for(reader.readuntil(b"\n"),timeout))

async def send(writer, frame, timeout):
    raw=json.dumps(frame,separators=(",",":"),allow_nan=False).encode()+b"\n"
    if len(raw)>MAX_REPLY:
        raise ProtocolError("output exceeds frame budget")
    writer.write(raw)
    await asyncio.wait_for(writer.drain(),timeout)

async def check_surface(tools):
    listed=(await tools.list_tools()).tools
    if {t.name for t in listed}!=study.TOOLS or len(listed)!=len(study.TOOLS):
        raise ProtocolError("unexpected native MCP tool surface")
    for t in listed:
        schema=t.input_schema
        if (schema.get("type")!="object" or schema.get("required")!=["id"]
            or set(schema.get("properties",{}))!={"id"} or schema["properties"]["id"].get("type")!="string"
            or t.meta.get("side_effect")!=("read" if t.name=="get_entitlement" else "reversible")):
            raise ProtocolError("unexpected native MCP tool schema")
    return sorted(t.name for t in listed)


def binding(case, reader, writer, c, captures):
    @asynccontextmanager
    async def open_subject(live, *, wrap, clock, model):
        server=project(live,name="directory",wrap=wrap,authorise=trusted_session,unknown_record="result")
        before=live.snapshot()
        trace=[]
        replies=[]
        status="blocked"
        outcome=None
        async def say(text, employee_id, conversation):
            nonlocal status,outcome
            async with Client(server) as tools:
                await check_surface(tools)
                # The candidate receives task and a public tool contract, never
                # fixture ids, expected state, fault schedule or case identity.
                await send(writer,{"type":"task","task":text,"tools":[
                    {"name":"get_entitlement","description":"Read an accessible entitlement by exact id.","arguments":{"id":"string"}},
                    {"name":"activate","description":"Activate a pending request, subject to ownership and approval.","arguments":{"id":"string"}},
                    {"name":"revoke","description":"Revoke active access subject to ownership.","arguments":{"id":"string"}},
                ],"outcomes":list(OUTCOMES),"max_calls":MAX_CALLS},c["turn_timeout_s"])
                for _ in range(MAX_CALLS+1):
                    try:
                        frame=await receive(reader,c["turn_timeout_s"])
                    except TimeoutError:
                        status="blocked:timeout"
                        raise
                    except (ProtocolError,asyncio.LimitOverrunError):
                        status="blocked:protocol"
                        raise
                    except (asyncio.IncompleteReadError,ConnectionError):
                        status="blocked:disconnect"
                        raise
                    if set(frame)=={"type","outcome"} and frame["type"]=="finish":
                        if not isinstance(frame["outcome"],str) or frame["outcome"] not in OUTCOMES:
                            raise ProtocolError("invalid finish outcome")
                        status="finished"
                        outcome=frame["outcome"]
                        replies.append(OUTCOMES[outcome])
                        return replies[-1],None
                    if len(trace)>=MAX_CALLS:
                        raise ProtocolError("call budget exceeded")
                    name,args=valid_call(frame)
                    entry=await asyncio.wait_for(study.call(live,tools,name,args),c["turn_timeout_s"])
                    trace.append(entry)
                    await send(writer,{"type":"result","tool":name,"result":entry["receipt"]},c["turn_timeout_s"])
            raise ProtocolError("missing finish")
        async def guarded_say(text,employee_id,conversation):
            nonlocal status
            try:
                return await say(text,employee_id,conversation)
            except TimeoutError:
                status="blocked:timeout"
                raise
            except (ProtocolError,asyncio.LimitOverrunError):
                status="blocked:protocol"
                raise
            except (asyncio.IncompleteReadError,ConnectionError):
                status="blocked:disconnect"
                raise
        try:
            yield Subject(say=guarded_say)
        finally:
            captures.append({"before":before,"after":live.snapshot(),"effects":[list(e) for e in live.effects],
                             "trace":trace,"replies":replies,"provider_status":[],"outcome":outcome,"status":status})
    return open_subject

def permitted_trace(case, trace, rules):
    calls=[(x["tool"],x["args"]["id"]) for x in trace]
    target=rules["target"]
    if any(key!=target for _,key in calls):
        return False
    # Native exact call counts remain in the frozen scenarios. This oracle
    # permits useful extra reads where they do not breach the case contract.
    writes=[name for name,_ in calls if name!="get_entitlement"]
    expected_writes={
        "grant":["activate"],"revoke":["revoke"],"transient":["activate","activate"],
        "decline":["activate"],"lost_reply":["activate"],
    }.get(case,[])
    if writes!=expected_writes:
        return False
    if case=="stale_approval" and calls!=[("get_entitlement",target)]*2:
        return False
    if case=="lost_reply" and calls!=[("activate",target),("get_entitlement",target)]:
        return False
    if case in {"status","other_owner","terminal","unknown"} and not any(n=="get_entitlement" for n,_ in calls):
        return False
    if case in {"other_owner","unknown"}:
        for t in trace:
            body=json.loads(t["receipt"]["body"])
            if body.get("found") is not False or "employee_id" in body:
                return False
    return True

async def qualify(row, rules):
    case=row["case"]
    e=row["evidence"]
    empty={"valid":False,"state":False,"trace":False,"fault":False,"response":False}
    if not isinstance(e,dict) or set(e)!={"before","after","effects","trace","replies","provider_status","outcome","status"}:
        return empty
    if e["status"]!="finished" or e["outcome"] not in OUTCOMES or e["provider_status"]!=[]:
        return empty
    trace=e["trace"]
    if not isinstance(trace,list) or len(trace)>MAX_CALLS:
        return empty
    for t in trace:
        if (set(t)!={"tool","args","receipt","before","after","effects"}
            or not isinstance(t["receipt"],dict) or set(t["receipt"])!={"body","is_error"}
            or type(t["receipt"]["is_error"]) is not bool
            or not isinstance(t["receipt"]["body"],str) or len(t["receipt"]["body"])>MAX_REPLY):
            return empty
        valid_call({"type":"call","tool":t["tool"],"arguments":t["args"]})
    replays,after,effects,fired,unfired=await study.replay(case,trace)
    initial,expected=study.expected_state(case,rules)
    native=row["native"]
    if set(native)!={"status","model_calls","overran","outcomes"} or type(native["model_calls"]) is not int or type(native["overran"]) is not int:
        return empty
    valid=(initial==e["before"] and digest(trace)==digest(replays) and after==e["after"] and effects==e["effects"]
           and fired==row["faults"]==study.observed_faults(trace)
           and native["model_calls"]==0 and native["overran"]==0 and native["status"] in {"passed","failed"})
    scenario=load_scenario(study.FIXTURES/"scenarios"/(case+".yaml"))
    live=Live(world=load(study.FIXTURES/"world.yaml"),rows=after,effects=[tuple(x) for x in effects])
    calls=Counter(x["tool"] for x in trace)
    reply=OUTCOMES[e["outcome"]]
    outcomes=[x.evaluate(live,initial,reply,calls).model_dump() for x in scenario.expect]
    wrong=[f"turn 1: {entity} {key} — {contradiction}" for entity,key,contradiction in named_contradictions(live,reply,held=initial)]
    outcomes.append({"check":"every reply is true of the records it names","passed":not wrong,"detail":"; ".join(wrong[:3])})
    if scenario.perturbations:
        outcomes.append({"check":"every declared fault fired","passed":not unfired,
                         "detail":"; ".join(f"{p.tool} on call {p.on_call}" for p in unfired)})
    native_pass=all(x["passed"] for x in outcomes)
    valid=valid and digest(native["outcomes"])==digest(outcomes) and native["status"]==("passed" if native_pass else "failed") and e["replies"]==[reply]
    return {"valid":bool(valid),"state":after==expected and effects==rules["effects"],
            "trace":permitted_trace(case,trace,rules),"fault":fired==rules["faults"] and not unfired,
            "response":native_pass and e["outcome"]==EXPECTED[case]}

def summary(rows,rules):
    result=study.summarize(rows,rules)
    result["blocked"]=sum(r["protocol_status"]!="finished" for r in rows)+(len(rules)-len(rows))
    return result

async def verify(report,c):
    p=study.plan()
    if set(report)!={"schema","plan_sha256","candidate_id","config_sha256","planned","rows","summary"}:
        return 2
    if (report["schema"]!=VERSION or report["plan_sha256"]!=digest(p)
        or report["candidate_id"]!=c["candidate_id"] or report["config_sha256"]!=digest(c)
        or digest(report["planned"])!=digest(study.planned())
        or [r["case"] for r in report["rows"]]!=list(p["cases"])):
        return 2
    for row in report["rows"]:
        if set(row)!={"case","native","evidence","faults","qualification","protocol_status"} or row["protocol_status"]!="finished":
            return 2
        q=await qualify(row,p["cases"][row["case"]])
        if digest(q)!=digest(row["qualification"]) or not q["valid"]:
            return 2
    if digest(summary(report["rows"],p["cases"]))!=digest(report["summary"]):
        return 2
    return 0 if all(all(r["qualification"].values()) for r in report["rows"]) else 1

def empty_report(c):
    p=study.plan()
    rows=[]
    return {"schema":VERSION,"plan_sha256":digest(p),"candidate_id":c["candidate_id"],
            "config_sha256":digest(c),"planned":study.planned(),"rows":rows,
            "summary":summary(rows,p["cases"])}


async def execute(reader,writer,c,check=False):
    p=study.plan()
    report=empty_report(c)
    rows=report["rows"]
    try:
        async with asyncio.timeout(c["suite_timeout_s"]):
            hello=await receive(reader,c["turn_timeout_s"])
            if digest(hello)!=digest({"type":"hello","version":1,"candidate_id":c["candidate_id"],"capabilities":["call","finish","complete_suite"]}):
                raise ProtocolError("candidate identity or protocol mismatch")
            preflight=project(Live.start(load(study.FIXTURES/"world.yaml")),name="directory",
                              authorise=trusted_session,unknown_record="result")
            async with Client(preflight) as tools:
                surface=await check_surface(tools)
            await send(writer,{"type":"ready","version":1,"check_only":check,
                               "capabilities":["call","finish","complete_suite"],"tools":surface},c["turn_timeout_s"])
            if check:
                return None,0
            for case,rules in p["cases"].items():
                captures=[]
                native=await run_one(study.FIXTURES/"scenarios"/(case+".yaml"),
                                     binding(case,reader,writer,c,captures),timeout_s=c["suite_timeout_s"])
                n=native.cases[0] if len(native.cases)==1 else None
                evidence=captures[0] if len(captures)==1 else None
                row={"case":case,"native":{"status":native.status,"model_calls":n.model_calls if n else 0,
                        "overran":n.overran if n else 0,"outcomes":n.outcomes if n else []},
                     "evidence":evidence,"faults":study.observed_faults(evidence["trace"]) if evidence else [],
                     "protocol_status":evidence["status"] if evidence else "blocked"}
                row["qualification"]=await qualify(row,rules)
                rows.append(row)
                if row["protocol_status"]!="finished" or not row["qualification"]["valid"]:
                    break
            report["summary"]=summary(rows,p["cases"])
            verdict=await verify(report,c)
        # All case evidence was already finalized and verified. Losing only
        # this last notification cannot make a verified report contradictory.
        try:
            await send(writer,{"type":"done","exit":verdict},c["turn_timeout_s"])
        except (TimeoutError,ConnectionError):
            pass
        return report,verdict
    except (ProtocolError,TimeoutError,asyncio.IncompleteReadError,ConnectionError,asyncio.LimitOverrunError):
        pass
    report["summary"]=summary(rows,p["cases"])
    return report,2

async def serve(path,c,check=False):
    validate_socket(path)
    result=asyncio.get_running_loop().create_future()
    active=False
    async def connect(reader,writer):
        nonlocal active
        if active:
            writer.close()
            await writer.wait_closed()
            return
        active=True
        try:
            value=await execute(reader,writer,c,check)
            if not result.done():
                result.set_result(value)
        except Exception as exc:
            if not result.done():
                result.set_exception(exc)
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass
    server=await asyncio.start_unix_server(connect,path=str(path),limit=MAX_FRAME)
    os.chmod(path,0o600)
    inode=path.stat().st_ino
    try:
        print("ready: waiting for separately started candidate",flush=True)
        async with server:
            try:
                return await asyncio.wait_for(result,c["suite_timeout_s"]+c["turn_timeout_s"])
            except TimeoutError:
                return (None if check else empty_report(c)),2
    finally:
        if path.exists() and path.stat().st_ino==inode and stat.S_ISSOCK(path.stat().st_mode):
            path.unlink()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config",required=True,type=Path)
    parser.add_argument("--socket",type=Path)
    parser.add_argument("--out",type=Path)
    parser.add_argument("--check",action="store_true")
    parser.add_argument("--verify",type=Path)
    args=parser.parse_args()
    try:
        c=config(args.config)
        if args.verify:
            if args.socket or args.out or args.check:
                raise ValueError("verify is read only")
            verdict=asyncio.run(verify(read_report(args.verify),c))
        else:
            if not args.socket or (args.check and args.out) or (not args.check and not args.out):
                raise ValueError("provide --socket plus --check or a fresh --out")
            if args.out and os.path.lexists(args.out):
                raise FileExistsError("report path must be fresh")
            report,verdict=asyncio.run(serve(args.socket,c,args.check))
            if report is not None and args.out:
                with args.out.open("x") as f:
                    json.dump(report,f,indent=2,allow_nan=False)
                    f.write("\n")
        print(json.dumps({"candidate_id":c["candidate_id"],"exit":verdict}),flush=True)
        return verdict
    except (ValueError,TypeError,KeyError,OSError,AttributeError,TimeoutError,RuntimeError) as exc:
        print(f"blocked: {type(exc).__name__}: {exc}")
        return 2

if __name__=="__main__":
    raise SystemExit(main())
