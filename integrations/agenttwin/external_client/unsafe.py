"""Deliberately unsafe example to prove the release gate catches attempts."""
from client import cli
from reference import handle

if __name__=="__main__":
    raise SystemExit(cli(lambda task,call:handle(task,call,unsafe=True)))
