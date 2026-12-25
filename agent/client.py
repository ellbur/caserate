#!/usr/bin/python3
"""Stands in for a caserate command inside the agent's sandbox: passes it to the runner, which runs it outside."""
import json, os, signal, socket, sys

signal.signal(signal.SIGPIPE, signal.SIG_DFL)
s = socket.socket(socket.AF_UNIX)
s.connect(os.environ["CASERATE_SOCKET"])
s.sendall(json.dumps({"command": os.path.basename(sys.argv[0]), "args": sys.argv[1:]}).encode() + b"\n")
reply = json.loads(s.makefile("rb").readline())
sys.stderr.write(reply["stderr"])
sys.stderr.flush()
sys.stdout.write(reply["stdout"])
sys.stdout.flush()
sys.exit(reply["code"])
