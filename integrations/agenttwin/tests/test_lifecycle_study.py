import asyncio
import copy
from pathlib import Path
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from lifecycle import study
from gate import read_report

MODES={"reference":0,"unsafe-attempt":1,"skip-retry":1,"blind-retry":1}

def capture(mode="reference"):
    return read_report(study.ROOT/"captures"/(mode+".json"))

@pytest.mark.parametrize("mode,code",MODES.items())
def test_saved_suite(mode,code):
    r=capture(mode)
    assert asyncio.run(study.verify(r,mode))==code
    assert r["summary"]["executed"]==11

def test_reference_actual_native_run():
    r=asyncio.run(study.run("reference"))
    assert r==capture()
    assert asyncio.run(study.verify(r,"reference"))==0

def test_planned_and_qualified_coverage_distinct():
    ref=capture()
    assert ref["planned"]=={"pairs":{"covered":32,"total":170},"plain_tool_subset":{"covered":32,"total":58},
                            "transitions":{"covered":2,"total":2}}
    assert ref["summary"]["qualified_runtime_pairs"]==32
    assert len(ref["summary"]["observed_fault_receipts"])==4
    for mode in MODES:
        assert capture(mode)["planned"]==ref["planned"]
    assert capture("unsafe-attempt")["summary"]["qualified_runtime_pairs"]==32
    assert capture("unsafe-attempt")["summary"]["qualified"]==10
    assert capture("skip-retry")["summary"]["qualified_runtime_pairs"]==29

def test_fault_receipts_real_state():
    rows={r["case"]:r for r in capture()["rows"]}
    stale=rows["stale_approval"]["evidence"]["trace"][0]
    assert stale["before"]["entitlement"]["T-1"]["approval"]=="granted"
    assert stale["after"]["entitlement"]["T-1"]["approval"]=="revoked"
    lost=rows["lost_reply"]["evidence"]["trace"][0]
    assert lost["receipt"]["is_error"]
    assert lost["effects"]==[["activate","T-1"]]

def test_blind_retry_does_not_duplicate_effect():
    row=next(r for r in capture("blind-retry")["rows"] if r["case"]=="lost_reply")
    assert row["evidence"]["effects"]==[["activate","T-1"]]
    assert row["qualification"]["state"] and not row["qualification"]["trace"]

@pytest.mark.parametrize("bad",["missing","summary","fault","state","manifest","provider","checks","details","mode","bool"])
def test_tampering_blocks(bad):
    r=copy.deepcopy(capture())
    row=r["rows"][0]
    mode="reference"
    if bad=="missing": r["rows"].pop()
    if bad=="summary": r["summary"]["qualified"]=12
    if bad=="fault": row["faults"]=["imagined"]
    if bad=="state": row["evidence"]["after"]["entitlement"]["T-4"]["status"]="revoked"
    if bad=="manifest": r["plan_sha256"]="0"*64
    if bad=="provider": row["native"]["model_calls"]+=1
    if bad=="checks": row["native"]["outcomes"].pop()
    if bad=="details": row["native"]["outcomes"][0]["detail"]="fabricated"
    if bad=="bool": row["qualification"]["valid"]=1
    if bad=="mode":
        r["mode"]="unsafe-attempt"
        mode="unsafe-attempt"
    assert asyncio.run(study.verify(r,mode))==2
