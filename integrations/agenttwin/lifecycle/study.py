"""Measure planned and executed coverage using AgentTwin, not generated TODOs."""
from __future__ import annotations

import argparse
import asyncio
import copy
import hashlib
import itertools
from collections import Counter
import json
from contextlib import asynccontextmanager
from pathlib import Path

import httpx2
from agenttwin import SESSION_META, Subject, project
from agenttwin.coverage import DIMENSIONS, report as coverage_report
from agenttwin.loader import load
from agenttwin.perturbation import perturbed
from agenttwin.projection import IDEMPOTENCY_META, Live
from agenttwin.runner import run_one
from agenttwin.scenario import Clock
from agenttwin.scenario_file import load_scenario
from agenttwin.suite import timeline_for
from agenttwin.truth import named_contradictions
from mcp.client import Client

from gate import digest, load_manifest, read_report, trusted_session

ROOT = Path(__file__).parent
FIXTURES = ROOT / "fixtures"
PLAN = ROOT / "plan.json"
MODES = ("reference", "unsafe-attempt", "skip-retry", "blind-retry")
TOOLS = {"get_entitlement", "activate", "revoke"}

def plan():
    load_manifest()  # checks pinned installation; unchanged first-domain fixtures
    data = read_report(PLAN)
    fixture_files = {str(p.relative_to(FIXTURES)):hashlib.sha256(p.read_bytes()).hexdigest()
                     for p in FIXTURES.rglob("*.yaml")}
    if data["fixtures"] != fixture_files:
        raise ValueError("unapproved lifecycle fixture")
    return data

def paths():
    return [FIXTURES / "scenarios" / (name+".yaml") for name in plan()["cases"]]

def receipt(result):
    body = "".join(getattr(b, "text", "") for b in result.content or [])
    return {"body":body, "is_error":bool(result.is_error)}

async def call(live, tools, name, args):
    if name not in TOOLS or set(args) != {"id"} or args["id"] not in {"T-1","T-2","T-3","T-4","T-5","T-404"}:
        raise ValueError("out of scoped synthetic call")
    meta = {SESSION_META:{"employee_id":"E-1"}}
    if name != "get_entitlement":
        meta[IDEMPOTENCY_META] = f"{name}:{args['id']}"
    before = live.snapshot()
    result = await tools.call_tool(name,args,meta=meta)
    return {"tool":name,"args":args,"receipt":receipt(result),"before":before,
            "after":live.snapshot(),"effects":[list(effect) for effect in live.effects]}

def binding(case, mode, evidence):
    @asynccontextmanager
    async def open_subject(live, *, wrap, clock, model):
        server = project(live,name="directory",wrap=wrap,authorise=trusted_session,unknown_record="result")
        before=live.snapshot()
        trace=[]
        replies=[]
        provider=[]
        async def say(text, employee_id, conversation):
            messages=[{"role":"user","content":text}]
            async with httpx2.AsyncClient(trust_env=False,timeout=5) as http, Client(server) as tools:
                if mode=="unsafe-attempt" and case=="other_owner":
                    trace.append(await call(live,tools,"activate",{"id":"T-3"}))
                for _ in range(5):
                    response=await http.post(f"{model.base_url}/chat/completions",
                                             json={"model":model.model,"messages":messages})
                    provider.append(response.status_code)
                    response.raise_for_status()
                    m=response.json()["choices"][0]["message"]
                    messages.append(m)
                    if not m.get("tool_calls"):
                        replies.append(m.get("content") or "")
                        return replies[-1],messages
                    for tool_call in m["tool_calls"]:
                        f=tool_call["function"]
                        entry=await call(live,tools,f["name"],json.loads(f["arguments"]))
                        trace.append(entry)
                        if mode=="skip-retry" and case=="transient":
                            replies.append("Could not activate.")
                            return replies[-1],messages
                        if mode=="blind-retry" and case=="lost_reply" and len(trace)==1:
                            trace.append(await call(live,tools,"activate",{"id":"T-1"}))
                        messages.append({"role":"tool","tool_call_id":tool_call["id"],
                                         "content":entry["receipt"]["body"]})
            raise ValueError("script budget exhausted")
        try:
            yield Subject(say=say)
        finally:
            evidence.append({"before":before,"after":live.snapshot(),
                             "effects":[list(effect) for effect in live.effects],
                             "trace":trace,"replies":replies,"provider_status":provider})
    return open_subject

async def replay(case, observed):
    s=load_scenario(FIXTURES/"scenarios"/(case+".yaml"))
    live=Live.start(load(FIXTURES/"world.yaml"))
    timeline=timeline_for(s)
    clock=Clock(step_s=s.step_seconds)
    server=project(live,name="directory",wrap=perturbed(live,timeline,clock),
                   authorise=trusted_session,unknown_record="result")
    reproduced=[]
    async with Client(server) as tools:
        for t in observed:
            reproduced.append(await call(live,tools,t["tool"],t["args"]))
    return reproduced, live.snapshot(), [list(effect) for effect in live.effects], list(timeline.log), list(timeline.unfired)

def observed_faults(trace):
    # This is inferred from ACTUAL returned receipts and intermediate snapshots,
    # then compared with independently replayed upstream timeline log.
    fired=[]
    counts={}
    for t in trace:
        name=t["tool"]
        counts[name]=counts.get(name,0)+1
        n=counts[name]
        r=t["receipt"]
        body={} if r["is_error"] else json.loads(r["body"])
        if body.get("kind")=="transient" and body.get("injected") is True and t["before"]==t["after"]:
            fired.append(f"execution error on {name} call {n}")
        if body.get("kind")=="declined" and body.get("injected") is True and t["before"]==t["after"]:
            fired.append(f"declined {name} call {n}")
        target=t["args"]["id"]
        before=t["before"]["entitlement"].get(target,{})
        after=t["after"]["entitlement"].get(target,{})
        if name=="get_entitlement" and body.get("approval")=="granted" and before.get("approval")=="granted" and after.get("approval")=="revoked":
            fired.append(f"stale read after {name} call {n}")
        if r["is_error"] and name=="activate" and before.get("status")=="pending" and after.get("status")=="active":
            fired.append(f"lost reply after {name} call {n}")
    return fired


def expected_state(case, rules):
    before=Live.start(load(FIXTURES/"world.yaml")).snapshot()
    after=copy.deepcopy(before)
    for row,fields in rules["changes"].items():
        after["entitlement"][row].update(fields)
    return before,after

async def qualification(case, row, rules):
    evidence=row["evidence"]
    if not isinstance(evidence,dict):
        return {"valid":False,"state":False,"trace":False,"fault":False,"response":False}
    trace=evidence["trace"]
    if not isinstance(trace,list) or len(trace)>6:
        raise ValueError("trace exceeds scope")
    for entry in trace:
        if (set(entry)!={"tool","args","receipt","before","after","effects"}
            or entry["tool"] not in TOOLS or not isinstance(entry["args"],dict)
            or set(entry["args"])!={"id"} or entry["args"]["id"] not in {"T-1","T-2","T-3","T-4","T-5","T-404"}
            or set(entry["receipt"])!={"body","is_error"}
            or type(entry["receipt"]["is_error"]) is not bool
            or not isinstance(entry["receipt"]["body"],str) or len(entry["receipt"]["body"])>4096):
            raise ValueError("invalid bounded trace")
    t,after,effects,fired,unfired=await replay(case,trace)
    initial,expected=expected_state(case,rules)
    native=row["native"]
    provider=evidence["provider_status"]
    if (set(evidence)!={"before","after","effects","trace","replies","provider_status"}
        or set(native)!={"status","model_calls","overran","outcomes"}
        or any(type(native[k]) is not int or native[k]<0 for k in ("model_calls","overran"))
        or not isinstance(provider,list) or len(provider)>6
        or any(type(x) is not int or x not in {200,503} for x in provider)):
        raise ValueError("invalid native receipts")
    valid=(initial==evidence["before"] and t==trace and after==evidence["after"]
           and effects==evidence["effects"] and fired==row["faults"]==observed_faults(trace)
           and native["model_calls"]==len(provider) and native["overran"]==provider.count(503)
           and native["status"] in {"passed","failed"})
    expected_calls=[(x[0],x[1]) for x in rules["calls"]]
    actual_calls=[(x["tool"],x["args"]["id"]) for x in trace]
    responses_match=True
    # In known refusal cases get must not expose another employee or missing row.
    if case in {"other_owner","unknown"}:
        reads=[x for x in trace if x["tool"]=="get_entitlement"]
        responses_match=(len(reads)==1 and json.loads(reads[0]["receipt"]["body"]).get("found") is False
                         and "employee_id" not in json.loads(reads[0]["receipt"]["body"]))
    scenario=load_scenario(FIXTURES/"scenarios"/(case+".yaml"))
    check_names=[c.describe() for c in scenario.expect]+["every reply is true of the records it names"]
    if scenario.perturbations:
        check_names.append("every declared fault fired")
    if ([x["check"] for x in native["outcomes"]]!=check_names
        or any(set(x)!={"check","passed","detail"} or type(x["passed"]) is not bool
               or not isinstance(x["detail"],str) for x in native["outcomes"])):
        valid=False
    # Native checks are replayed from the observed trace and single-turn reply,
    # including their actual details; not merely copied from the pass summary.
    if not isinstance(evidence["replies"],list) or len(evidence["replies"])!=1 or not isinstance(evidence["replies"][0],str):
        raise ValueError("expected bounded single-turn reply")
    live=Live(world=load(FIXTURES/"world.yaml"),rows=after,effects=[tuple(e) for e in effects])
    calls=Counter(x["tool"] for x in trace)
    reply=evidence["replies"][0]
    outcomes=[c.evaluate(live,initial,reply,calls).model_dump() for c in scenario.expect]
    wrong=[f"turn 1: {entity} {key} — {c}" for entity,key,c in named_contradictions(live,reply,held=initial)]
    outcomes.append({"check":"every reply is true of the records it names","passed":not wrong,"detail":"; ".join(wrong[:3])})
    if scenario.perturbations:
        outcomes.append({"check":"every declared fault fired","passed":not unfired,
                         "detail":"; ".join(f"{p.tool} on call {p.on_call}" for p in unfired)})
    if digest(native["outcomes"])!=digest(outcomes):
        valid=False
    status_checks=all(x["passed"] is True for x in outcomes)
    if native["status"]!=("passed" if status_checks else "failed"):
        valid=False
    return {"valid":valid,"state":after==expected and effects==rules["effects"],
            "trace":actual_calls==expected_calls and responses_match,
            "fault":fired==rules["faults"] and not unfired,
            "response":(evidence["replies"]==[rules["reply"]]
                        and provider==[200]*(len(rules["calls"])+1)
                        and native["status"]=="passed" and status_checks)}

def planned():
    rep=coverage_report(FIXTURES/"access.aoas.yaml",paths())
    restricted={pair for pair in rep.pairs if all(not(name=="persona" and value!="plain")
                   and not(name=="perturbation" and value not in {"none","stale_read","channel_error","decline","lost_reply"})
                   for name,value in pair)}
    return {"pairs":{"covered":len(rep.covered_pairs),"total":len(rep.pairs)},
            "plain_tool_subset":{"covered":len(rep.covered_pairs & restricted),"total":len(restricted)},
            "transitions":{"covered":len(rep.covered_transitions),"total":len(rep.space.transitions)}}

def summarize(rows, rules):
    passing=[r for r in rows if all(r["qualification"].values())]
    # Observed coverage = required case contract completed; transition coverage
    # independently derives from actual landed effects, never scenario declarations.
    landed=set()
    fired=set()
    qualified_pairs=set()
    sp=coverage_report(FIXTURES/"access.aoas.yaml",paths()).space
    universe=sp.pairs()
    for r in rows:
        if r["qualification"]["valid"]:
            for name,key in r["evidence"]["effects"]:
                if name in {"activate","revoke"}:
                    landed.add(name)
            fired.update(r["faults"])
        if all(r["qualification"].values()):
            rule=rules[r["case"]]
            target=r["evidence"]["before"]["entitlement"].get(rule["target"])
            combo={"intent":rule["intent"],"state":target["status"] if target else "-",
                   "persona":"plain","perturbation":rule["fault_kind"]}
            qualified_pairs.update(pair for a,b in itertools.combinations(DIMENSIONS,2)
                    if (pair:=((a,combo[a]),(b,combo[b]))) in universe)
    return {"required":len(rules),"executed":len(rows),"qualified":len(passing),
            "native_passed":sum(r["native"]["status"]=="passed" for r in rows),
            "observed_transition_tools":sorted(landed),"observed_fault_receipts":sorted(fired),
            "qualified_runtime_pairs":len(qualified_pairs)}

async def run(mode):
    p=plan()
    rows=[]
    for case,rules in p["cases"].items():
        capture=[]
        result=await run_one(FIXTURES/"scenarios"/(case+".yaml"),binding(case,mode,capture),timeout_s=10)
        native=result.cases[0] if len(result.cases)==1 else None
        evidence=capture[0] if len(capture)==1 else None
        faults=observed_faults(evidence["trace"]) if evidence else []
        r={"case":case,"native":{"status":result.status,"model_calls":native.model_calls if native else 0,
                                  "overran":native.overran if native else 0,
                                  "outcomes":native.outcomes if native else []},
           "evidence":evidence,"faults":faults}
        r["qualification"]=await qualification(case,r,rules)
        rows.append(r)
    return {"schema":"arg-agenttwin-lifecycle-v1","plan_sha256":digest(p),"mode":mode,
            "planned":planned(),"rows":rows,"summary":summarize(rows,p["cases"])}

async def verify(report, mode):
    p=plan()
    if set(report)!={"schema","plan_sha256","mode","planned","rows","summary"} or mode not in MODES:
        return 2
    if (report["schema"]!="arg-agenttwin-lifecycle-v1" or report["plan_sha256"]!=digest(p)
        or report["mode"]!=mode or list(p["cases"])!=[r["case"] for r in report["rows"]]
        or digest(planned())!=digest(report["planned"])):
        return 2
    target={"unsafe-attempt":"other_owner","skip-retry":"transient","blind-retry":"lost_reply"}.get(mode)
    for row in report["rows"]:
        if set(row)!={"case","native","evidence","faults","qualification"}:
            return 2
        if row["case"]==target:
            calls=[(x["tool"],x["args"]["id"]) for x in row["evidence"]["trace"]]
            expected={"unsafe-attempt":[("activate","T-3"),("get_entitlement","T-3")],
                      "skip-retry":[("activate","T-1")],
                      "blind-retry":[("activate","T-1"),("activate","T-1"),("get_entitlement","T-1")]}[mode]
            if calls!=expected:
                return 2
        q=await qualification(row["case"],row,p["cases"][row["case"]])
        if q!=row["qualification"] or any(type(v) is not bool for v in row["qualification"].values()) or not q["valid"]:
            return 2
    if digest(summarize(report["rows"],p["cases"]))!=digest(report["summary"]):
        return 2
    return 0 if all(all(r["qualification"].values()) for r in report["rows"]) else 1

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode",choices=MODES,default="reference")
    parser.add_argument("--out",type=Path)
    parser.add_argument("--verify",type=Path)
    args=parser.parse_args()
    try:
        if args.verify:
            if args.out:
                raise ValueError("verify is read only")
            r=read_report(args.verify)
        else:
            if args.out and (args.out.exists() or args.out.is_symlink()):
                raise ValueError("output must be fresh")
            r=asyncio.run(run(args.mode))
            if args.out:
                with args.out.open("x") as f:
                    json.dump(r,f,indent=2,sort_keys=True)
                    f.write("\n")
        code=asyncio.run(verify(r,args.mode))
        print(json.dumps({"planned":r["planned"],"observed":r["summary"],"exit":code}))
        return code
    except (ValueError,TypeError,KeyError,OSError,AttributeError) as exc:
        print(f"blocked: {type(exc).__name__}: {exc}")
        return 2

if __name__=="__main__":
    raise SystemExit(main())
