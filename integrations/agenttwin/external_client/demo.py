"""One-command fixed example only; the evaluator never launches candidate code."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
CLIENT=ROOT/"external_client"

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode",choices=["reference","unsafe","mcp-reference"],default="reference")
    parser.add_argument("--check",action="store_true")
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    if args.check and args.out or not args.check and args.out is None:
        parser.error("choose --check or --out FRESH_REPORT")
    if args.check and args.mode=="mcp-reference":
        parser.error("check-only uses the standard-library reference or unsafe client")
    if args.out and os.path.lexists(args.out):
        parser.error("report must be a fresh path")
    with tempfile.TemporaryDirectory(prefix="arg-lc-",dir="/tmp") as p:
        sock=Path(p).resolve()/"s"
        evaluator=[sys.executable,"-m","lifecycle.external_trial","--config",str(CLIENT/(args.mode+".json")),"--socket",str(sock)]
        evaluator+=["--check"] if args.check else ["--out",str(args.out.absolute())]
        script="mcp_example.py" if args.mode=="mcp-reference" else args.mode+".py"
        candidate=[sys.executable,str(CLIENT/script),"--socket",str(sock),"--candidate-id",args.mode+"-client-v1"]
        # Fixed, reviewed scripts only. This convenience command is not the
        # reusable evaluator and accepts no candidate command or URL.
        proc=subprocess.Popen(evaluator,cwd=ROOT,stderr=subprocess.DEVNULL)
        try:
            for _ in range(150):
                if sock.is_socket():
                    break
                if proc.poll() is not None:
                    return 2
                time.sleep(.02)
            else:
                return 2
            result=subprocess.run(candidate,cwd=ROOT,timeout=70)
            code=proc.wait(timeout=10)
            return code if result.returncode==code else 2
        except subprocess.TimeoutExpired:
            return 2
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()

if __name__=="__main__":
    raise SystemExit(main())
