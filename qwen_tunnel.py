#!/usr/bin/env python3
"""Local relay for the laptop's Local Qwen Agent.

Listens on 127.0.0.1:18080. For each connection it opens
  ssh root@192.0.2.2 (hypervisor) -> pct exec 107 -> python forwarder -> 192.0.2.9:8080
so the request reaches llama-server from the agent host (192.0.2.10), which the model
server's firewall already allows. Replace the example addresses with your own. No lab configuration is changed.
Standard library only.
"""
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request

LISTEN = ("127.0.0.1", 18080)
PVE = "root@192.0.2.2"
FWD = """import os,socket,sys,threading
s=socket.create_connection(("192.0.2.9",8080))
def up():
    f=sys.stdin.buffer
    while True:
        d=f.read1(65536)
        if not d: break
        s.sendall(d)
    try: s.shutdown(socket.SHUT_WR)
    except OSError: pass
threading.Thread(target=up,daemon=True).start()
o=sys.stdout.buffer
while True:
    d=s.recv(65536)
    if not d: break
    o.write(d); o.flush()
os._exit(0)
"""
HEX = FWD.encode().hex()
REMOTE = 'pct exec 107 -- python3 -c "exec(bytes.fromhex(\'%s\').decode())"' % HEX
LOG = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "LocalQwenAgent", "tunnel.log")
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def log(msg):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except OSError:
        pass


def pump_sock_to_proc(c, p):
    try:
        while True:
            d = c.recv(65536)
            if not d:
                break
            p.stdin.write(d)
            p.stdin.flush()
    except OSError:
        pass
    finally:
        try:
            p.stdin.close()
        except OSError:
            pass


def pump_proc_to_sock(c, p):
    try:
        while True:
            d = p.stdout.read1(65536)
            if not d:
                break
            c.sendall(d)
    except OSError:
        pass
    finally:
        try:
            c.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def handle(c):
    try:
        p = subprocess.Popen(["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
                              "-o", "ServerAliveInterval=30", PVE, REMOTE],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             creationflags=NOWIN)
    except OSError as e:
        log("ssh failed to start: %s" % e)
        c.close()
        return
    t = threading.Thread(target=pump_sock_to_proc, args=(c, p), daemon=True)
    t.start()
    pump_proc_to_sock(c, p)
    try:
        p.wait(timeout=10)
    except subprocess.TimeoutExpired:
        p.kill()
    err = p.stderr.read().decode("utf-8", "replace").strip()
    if err:
        log("ssh: " + err[:500])
    c.close()


def alive():
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/health" % LISTEN[1], timeout=15) as r:
            return r.status == 200
    except Exception:
        return False


def main():
    if "--check" in sys.argv:
        print("relay OK" if alive() else "relay NOT working")
        return
    srv = socket.socket()
    if os.name == "nt":
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        srv.bind(LISTEN)
    except OSError:
        return  # already running
    srv.listen(16)
    log("relay listening on %s:%d" % LISTEN)
    while True:
        c, _ = srv.accept()
        threading.Thread(target=handle, args=(c,), daemon=True).start()


if __name__ == "__main__":
    main()
