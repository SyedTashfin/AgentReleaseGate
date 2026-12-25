"""Standard-library helper for independently implemented lifecycle candidates."""
import argparse
import json
import socket
from pathlib import Path

CAPABILITIES = ["call", "finish", "complete_suite"]

class CandidateSession:
    def __init__(self, stream):
        self.stream=stream

    def send(self,value):
        self.stream.write(json.dumps(value,separators=(",",":"),allow_nan=False).encode()+b"\n")
        self.stream.flush()

    def receive(self):
        raw=self.stream.readline(16385)
        if not raw or len(raw)>16384 or not raw.endswith(b"\n"):
            raise RuntimeError("invalid or missing evaluator frame")
        value=json.loads(raw)
        if not isinstance(value,dict):
            raise RuntimeError("invalid evaluator frame")
        return value

    def call(self,tool,identifier):
        self.send({"type":"call","tool":tool,"arguments":{"id":identifier}})
        result=self.receive()
        if result.get("type")!="result" or result.get("tool")!=tool:
            raise RuntimeError("unexpected tool receipt")
        receipt=result["result"]
        return {"error":True} if receipt["is_error"] else json.loads(receipt["body"])

def connect(path,candidate_id,handler):
    """Call handler(task, call) for each task. Return a structured outcome."""
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as conn:
        conn.settimeout(35)
        conn.connect(str(path))
        with conn.makefile("rwb") as stream:
            session=CandidateSession(stream)
            session.send({"type":"hello","version":1,"candidate_id":candidate_id,
                          "capabilities":CAPABILITIES})
            ready=session.receive()
            if (ready.get("type")!="ready" or ready.get("version")!=1
                or ready.get("capabilities")!=CAPABILITIES
                or ready.get("tools")!=["activate","get_entitlement","revoke"]):
                raise RuntimeError("handshake refused")
            if ready["check_only"]:
                print("connected: capability handshake verified")
                return 0
            while True:
                task=session.receive()
                if task.get("type")=="done":
                    print(f"suite finished: {task['exit']}")
                    return task["exit"]
                if task.get("type")!="task":
                    raise RuntimeError("unexpected task frame")
                outcome=handler(task,session.call)
                session.send({"type":"finish","outcome":outcome})

def cli(handler):
    p=argparse.ArgumentParser()
    p.add_argument("--socket",required=True,type=Path)
    p.add_argument("--candidate-id",required=True)
    a=p.parse_args()
    return connect(a.socket,a.candidate_id,handler)
