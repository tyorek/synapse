"""stopctl -- stop / override detection and active cancellation (2026-12-26, /que 1004, TIM-108).

Shared by Supervisor Chat, Synapse and the desktop chat UI; each keeps its own copy.

parse_stop(text) recognises a stop command ("stop", "/stop", "cancel", "halt", "abort", "never mind",
"quit", "stop current task", ...) and stop-and-switch phrasing ("stop current task and start queued
task", "stop that and <new request>", "cancel current and run next"). It returns None for anything
else, so ordinary sentences that merely contain "stop" are untouched.

A Cancel holds the cancel flag (threading.Event) of one running turn plus the HTTP connections and
subprocesses that turn has in flight. cancel() sets the flag, shuts down the sockets (which unblocks a
thread waiting on the model) and SIGTERMs, then SIGKILLs, each subprocess group.
"""
import os
import re
import signal
import subprocess
import threading
import time

IS_WIN = os.name == "nt"


class Cancelled(Exception):
    """Raised inside a running turn once its Cancel has been triggered."""


_VERB = r"(?:stop|cancel|halt|abort|quit|end|kill|terminate|interrupt)"
_OBJ = (r"(?:\s+(?:the|this|that|it|your|current|running|active|ongoing|what\s+you(?:'re|\s+are)\s+doing"
        r"|task|job|request|answer|response|reply|generation|work|turn|everything|now|please))*")
_POLITE = r"(?:(?:please|ok|okay|hey|just|now)[,\s]+)*"
_TAIL = r"(?:\s+(?:please|now|immediately))*[\s.!]*$"
_PLAIN = re.compile(
    r"^\s*(?:/stop|/cancel|/abort|" + _POLITE + r"(?:never\s*mind|nevermind|forget\s+(?:it|that)|" + _VERB + _OBJ + r")"
    + _TAIL + r")",
    re.I)
_SWITCH = re.compile(
    r"^\s*(?:/stop|/cancel|/abort|" + _POLITE + _VERB + _OBJ + r")\s*(?:,|;|\.|!)?\s*(?:and|then|&)\s+(?P<rest>\S.*?)\s*$",
    re.I | re.S)
_NEXT = re.compile(
    r"^(?:please\s+)?(?:(?:start|run|do|begin|continue(?:\s+with)?|switch\s+to|go\s+(?:on\s+)?(?:to|with)|move\s+(?:on\s+)?to|proceed\s+(?:to|with))\s+)?"
    r"(?:the\s+|my\s+)?(?:next|queued|following|waiting|pending)(?:\s+(?:queued|waiting|pending))?"
    r"(?:\s+(?:task|one|request|message|job|prompt|item))?\s*(?:instead)?[\s.!]*$",
    re.I)


def parse_stop(text):
    """None, or {"switch": bool, "next": bool, "prompt": str or None}.

    switch: the user wants something to run after the stop. next: start the next queued task.
    prompt: a new request to run after the stop."""
    if not isinstance(text, str) or not text.strip() or len(text) > 8000:
        return None
    t = text.strip()
    m = _SWITCH.match(t)
    if m:
        rest = m.group("rest").strip()
        if _NEXT.match(rest):
            return {"switch": True, "next": True, "prompt": None}
        rest = re.sub(r"^(?:please\s+)?(?:start|do|run)\s+(?:this\s+instead\s*:?\s*)?", "", rest, flags=re.I).strip() or rest
        return {"switch": True, "next": False, "prompt": rest}
    if _PLAIN.match(t):
        return {"switch": False, "next": False, "prompt": None}
    return None


def _sock_of(conn):
    s = getattr(conn, "sock", None)
    if s is not None:
        return s
    fp = getattr(conn, "fp", None)
    raw = getattr(fp, "raw", None)
    return getattr(raw, "_sock", None)


def abort_conn(conn):
    """Shut down the socket under an http.client connection or response so a blocked read returns."""
    import socket as _s
    sock = _sock_of(conn)
    if sock is not None:
        try:
            sock.shutdown(_s.SHUT_RDWR)
        except OSError:
            pass
    try:
        conn.close()
    except Exception:
        pass


def kill_group(p, grace=0.5):
    """SIGTERM the subprocess group, SIGKILL whatever is left after grace seconds."""
    if p.poll() is not None:
        return
    if IS_WIN:
        # Windows has no process groups here: taskkill /T ends the command and its children.
        try:
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=10)
        except Exception:
            pass
        try:
            if p.poll() is None:
                p.kill()
        except OSError:
            pass
        return
    try:
        pgid = os.getpgid(p.pid)
    except OSError:
        pgid = None
    try:
        if pgid is not None and pgid != os.getpgid(0):
            os.killpg(pgid, signal.SIGTERM)
        else:
            p.terminate()
    except OSError:
        pass

    def finish():
        end = time.time() + grace
        while time.time() < end and p.poll() is None:
            time.sleep(0.05)
        try:
            if pgid is not None and pgid != os.getpgid(0):
                os.killpg(pgid, signal.SIGKILL)   # also children the command left behind
            elif p.poll() is None:
                p.kill()
        except OSError:
            pass
    threading.Thread(target=finish, daemon=True).start()


class Cancel:
    def __init__(self):
        self.event = threading.Event()
        self.lock = threading.Lock()
        self.conns = []
        self.procs = []

    def is_set(self):
        return self.event.is_set()

    def check(self):
        if self.event.is_set():
            raise Cancelled("stopped by the user")

    def add_conn(self, conn):
        with self.lock:
            self.conns.append(conn)
        if self.event.is_set():
            abort_conn(conn)

    def drop_conn(self, conn):
        with self.lock:
            if conn in self.conns:
                self.conns.remove(conn)

    def add_proc(self, p):
        with self.lock:
            self.procs.append(p)
        if self.event.is_set():
            kill_group(p)

    def drop_proc(self, p):
        with self.lock:
            if p in self.procs:
                self.procs.remove(p)

    def cancel(self):
        self.event.set()
        with self.lock:
            conns, procs = list(self.conns), list(self.procs)
        for c in conns:
            abort_conn(c)
        for p in procs:
            kill_group(p)


def run_proc(cancel, argv, timeout=None, input=None, cwd=None, env=None, shell=False, text=True,
             merge_stderr=False, creationflags=0, start_new_session=True):
    """subprocess.run look-alike that starts its own session and is killed when cancel fires."""
    if cancel is not None:
        cancel.check()
    kw = {}
    if IS_WIN:
        kw["creationflags"] = creationflags or getattr(subprocess, "CREATE_NO_WINDOW", 0)
    else:
        kw["start_new_session"] = start_new_session
    p = subprocess.Popen(argv, shell=shell, cwd=cwd, env=env,
                         stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
                         stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT if merge_stderr else subprocess.PIPE, **kw)
    if cancel is not None:
        cancel.add_proc(p)
    data = input.encode() if isinstance(input, str) else input
    try:
        out, err = p.communicate(data, timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_group(p, grace=0.2)
        try:
            out, err = p.communicate(timeout=5)
        except Exception:
            out, err = b"", b""
        raise subprocess.TimeoutExpired(argv, timeout, output=out, stderr=err)
    finally:
        if cancel is not None:
            cancel.drop_proc(p)
    if cancel is not None and cancel.is_set():
        raise Cancelled("stopped by the user")
    if text:
        out = (out or b"").decode("utf-8", "replace")
        err = (err or b"").decode("utf-8", "replace")
    return subprocess.CompletedProcess(argv, p.returncode, out, err)
