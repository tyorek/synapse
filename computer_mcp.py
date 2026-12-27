#!/usr/bin/env python3
"""Local MCP server (stdio) exposing one tool, use_computer, for Synapse on Linux (KDE Plasma Wayland) and Windows.

Lets the local agent see and operate the desktop:
  screenshot, cursor_position, list_windows   (read-only)
  move, click, double_click, right_click, middle_click, drag, scroll,
  type, key, focus_window, wait               (acts on the desktop)

Screenshots: spectacle -b -n (KWin ScreenShot2), saved under the state dir.
Windows:     a short KWin script loaded over D-Bus that reports back to this process.
Input:       dotool (uinput virtual keyboard/mouse; works on Wayland). Only used when the
             server is NOT in dry-run mode.

Dry run: start with --dry-run or set USE_COMPUTER_DRY_RUN=1. Input and focus actions are
validated and logged to computer-mcp.log as the dotool/KWin commands that would run, but
nothing is sent to the desktop.

MCP stdio transport, JSON-RPC 2.0, newline-delimited. Standard library + PyGObject (gi) on Linux;
standard library ctypes (user32/gdi32) + Pillow on Windows. Same tool schema on both.
"""
import datetime
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid

HOME = os.path.expanduser("~")
IS_WIN = os.name == "nt"
if IS_WIN:
    STATE = os.path.join(os.environ.get("LOCALAPPDATA", os.path.join(HOME, "AppData", "Local")), "LocalQwenAgent")
else:
    STATE = os.path.join(os.environ.get("XDG_STATE_HOME", os.path.join(HOME, ".local", "state")), "local-qwen-agent")
SHOT_DIR = os.path.join(STATE, "screenshots")
LOG = os.path.join(STATE, "computer-mcp.log")
DRY_RUN = "--dry-run" in sys.argv[1:] or os.environ.get("USE_COMPUTER_DRY_RUN", "") not in ("", "0", "false", "no")
SERVER_VERSION = "1.0"

READ_ACTIONS = {"screenshot", "cursor_position", "list_windows", "read_image"}
INPUT_ACTIONS = {"move", "click", "double_click", "right_click", "middle_click", "drag", "scroll", "type", "key"}
OTHER_ACTIONS = {"focus_window", "wait"}
ALL_ACTIONS = READ_ACTIONS | INPUT_ACTIONS | OTHER_ACTIONS
BUTTONS = {"left", "middle", "right"}

KEY_ALIASES = {
    "ctrl": "leftctrl", "control": "leftctrl", "ctl": "leftctrl", "lctrl": "leftctrl", "rctrl": "rightctrl",
    "shift": "leftshift", "lshift": "leftshift", "rshift": "rightshift",
    "alt": "leftalt", "lalt": "leftalt", "altgr": "rightalt", "ralt": "rightalt",
    "super": "leftmeta", "meta": "leftmeta", "win": "leftmeta", "cmd": "leftmeta", "windows": "leftmeta",
    "return": "enter", "esc": "esc", "escape": "esc", "del": "delete", "ins": "insert",
    "pgup": "pageup", "pgdn": "pagedown", "pgdown": "pagedown", "page_down": "pagedown", "page_up": "pageup", "arrowup": "up", "arrowdown": "down",
    "arrowleft": "left", "arrowright": "right", "backspace": "backspace", "bksp": "backspace",
    "space": "space", "spacebar": "space", "plus": "equal", "printscreen": "sysrq", "print": "sysrq",
    "-": "minus", "=": "equal", "[": "leftbrace", "]": "rightbrace", "\\": "backslash", ";": "semicolon",
    "'": "apostrophe", "`": "grave", ",": "comma", ".": "dot", "/": "slash",
}


def log(msg):
    try:
        os.makedirs(STATE, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write("%s %s%s\n" % (datetime.datetime.now().isoformat(timespec="seconds"), "[dry-run] " if DRY_RUN else "", msg))
    except Exception:
        pass


def num(v, name):
    if isinstance(v, bool) or v is None:
        raise ValueError("%s must be a number" % name)
    try:
        return float(v)
    except (TypeError, ValueError):
        raise ValueError("%s must be a number" % name)


# ------------------------------------------------------------------ KWin bridge
class KWinBridge:
    """Runs short KWin scripts that report results to this process over the session bus."""

    def __init__(self):
        self.bus = None
        self.name = "org.synapse.ComputerMCP.p%d" % os.getpid()
        self.results = {}
        self.events = {}
        self.lock = threading.Lock()
        self.loop = None

    def start(self):
        import gi
        from gi.repository import Gio, GLib
        self.Gio, self.GLib = Gio, GLib
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        node = Gio.DBusNodeInfo.new_for_xml(
            '<node><interface name="org.synapse.ComputerMCP">'
            '<method name="Report"><arg type="s" direction="in"/><arg type="s" direction="in"/></method>'
            '</interface></node>')
        self.bus.register_object("/ComputerMCP", node.interfaces[0], self._on_call, None, None)
        self.bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
                           GLib.Variant("(su)", (self.name, 4)), None, 0, -1, None)
        self.loop = GLib.MainLoop()
        threading.Thread(target=self.loop.run, daemon=True).start()

    def _on_call(self, conn, sender, path, iface, method, params, inv):
        token, data = params.unpack()
        with self.lock:
            self.results[token] = data
            ev = self.events.get(token)
        if ev:
            ev.set()
        inv.return_value(None)

    def _kwin(self, method, *args):
        r = subprocess.run(["gdbus", "call", "--session", "--dest", "org.kde.KWin", "--object-path", "/Scripting",
                            "--method", "org.kde.kwin.Scripting." + method] + list(args),
                           capture_output=True, text=True, timeout=8)
        return (r.stdout + r.stderr).strip()

    def run(self, body, timeout=6.0):
        """body is JS that must call report(<json string>). Returns the parsed JSON."""
        if self.bus is None:
            self.start()
        token = uuid.uuid4().hex
        ev = threading.Event()
        with self.lock:
            self.events[token] = ev
        js = ("function report(s) { callDBus(%s, \"/ComputerMCP\", \"org.synapse.ComputerMCP\", \"Report\", %s, s); }\n"
              "try {\n%s\n} catch (e) { report(JSON.stringify({error: String(e)})); }\n") % (
            json.dumps(self.name), json.dumps(token), body)
        path = os.path.join(STATE, "computer-mcp-kwin-%d.js" % os.getpid())
        plugin = "synapse-computer-mcp-%d-%s" % (os.getpid(), token[:6])
        os.makedirs(STATE, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(js)
        try:
            self._kwin("loadScript", path, plugin)
            self._kwin("start")
            if not ev.wait(timeout):
                raise RuntimeError("KWin script did not report back within %.0fs" % timeout)
            with self.lock:
                data = self.results.pop(token, "")
        finally:
            self._kwin("unloadScript", plugin)
            with self.lock:
                self.events.pop(token, None)
                self.results.pop(token, None)
        out = json.loads(data)
        if isinstance(out, dict) and out.get("error"):
            raise RuntimeError("KWin script error: %s" % out["error"])
        return out


KWIN = KWinBridge()

WINDOWS_JS = r"""
var l = workspace.windowList ? workspace.windowList() : workspace.clientList();
var wins = [];
for (var i = 0; i < l.length; i++) {
    var w = l[i];
    try {
        wins.push({id: String(w.internalId), caption: String(w.caption), cls: String(w.resourceClass),
                   x: Math.round(w.x), y: Math.round(w.y), w: Math.round(w.width), h: Math.round(w.height),
                   minimized: !!w.minimized, active: !!w.active, normal: !!w.normalWindow,
                   desktop: !!w.desktopWindow, dock: !!w.dock, onAllDesktops: !!w.onAllDesktops});
    } catch (e) {}
}
var cp = workspace.cursorPos;
var vs = workspace.virtualScreenSize;
report(JSON.stringify({windows: wins, cursor: [Math.round(cp.x), Math.round(cp.y)], screen: [vs.width, vs.height]}));
"""


def focus_js(match):
    return r"""
var want = %s;
var l = workspace.windowList ? workspace.windowList() : workspace.clientList();
var hit = null;
for (var i = 0; i < l.length && !hit; i++) { if (String(l[i].internalId) === want) hit = l[i]; }
var wl = want.toLowerCase();
for (var i = 0; i < l.length && !hit; i++) {
    var w = l[i];
    if (!w.normalWindow) continue;
    if (String(w.caption).toLowerCase().indexOf(wl) >= 0 || String(w.resourceClass).toLowerCase().indexOf(wl) >= 0) hit = w;
}
if (!hit) { report(JSON.stringify({found: false})); } else {
    if (hit.minimized) hit.minimized = false;
    try { workspace.activeWindow = hit; } catch (e) {}
    try { if (workspace.activeClient !== undefined) workspace.activeClient = hit; } catch (e) {}
    report(JSON.stringify({found: true, id: String(hit.internalId), caption: String(hit.caption), cls: String(hit.resourceClass)}));
}
""" % json.dumps(match)


def windows_state():
    return KWIN.run(WINDOWS_JS)


def screen_size():
    try:
        s = windows_state().get("screen")
        if s and s[0] and s[1]:
            return int(s[0]), int(s[1])
    except Exception as e:
        log("screen size via KWin failed: %r" % e)
    return None


def fmt_windows(st, include_panels=False):
    lines = []
    sw, sh = st.get("screen", [0, 0])
    lines.append("Screen: %dx%d px. Cursor: %s." % (sw, sh, tuple(st.get("cursor", []))))
    for w in st.get("windows", []):
        if not include_panels and (w.get("desktop") or w.get("dock") or not w.get("normal")):
            continue
        flags = []
        if w.get("active"):
            flags.append("ACTIVE")
        if w.get("minimized"):
            flags.append("minimized")
        lines.append("- %s | app %s | id %s | at (%d,%d) size %dx%d%s" % (
            w.get("caption"), w.get("cls"), w.get("id"), w.get("x"), w.get("y"), w.get("w"), w.get("h"),
            (" | " + ", ".join(flags)) if flags else ""))
    if len(lines) == 1:
        lines.append("(no application windows)")
    return "\n".join(lines)


# ------------------------------------------------------------------ screenshots
# ------------------------------------------------------------------ OCR (screen text)
# Tesseract 5 installed user-level (no sudo) under ~/.local/share/synapse-ocr.
OCR_ROOT = os.path.join(HOME, ".local", "share", "synapse-ocr")
OCR_BIN = os.path.join(OCR_ROOT, "usr", "bin", "tesseract")
OCR_DATA = os.path.join(OCR_ROOT, "usr", "share", "tesseract-ocr", "5", "tessdata")
OCR_MAX_CHARS = 9000


def ocr_available():
    return os.path.exists(OCR_BIN) or bool(shutil.which("tesseract"))


def _tess(path, psm):
    exe = OCR_BIN if os.path.exists(OCR_BIN) else shutil.which("tesseract")
    env = dict(os.environ)
    if exe == OCR_BIN:
        lib = os.path.join(OCR_ROOT, "usr", "lib", "x86_64-linux-gnu")
        env["LD_LIBRARY_PATH"] = lib + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
        env["TESSDATA_PREFIX"] = OCR_DATA
    r = subprocess.run([exe, path, "stdout", "--psm", str(psm), "-l", "eng"], capture_output=True, text=True,
                       timeout=90, env=env)
    if r.returncode != 0:
        raise RuntimeError("tesseract failed: %s" % (r.stderr.strip()[:200] or r.returncode))
    return r.stdout


def _clean(text):
    out = []
    for ln in text.splitlines():
        ln = " ".join(ln.split())
        # drop lines that are OCR noise (icons, art): no run of 2+ letters/digits
        if not ln or not any(c.isalnum() for c in ln):
            continue
        alnum = sum(c.isalnum() for c in ln)
        if alnum < 2 or (len(ln) > 3 and alnum / len(ln) < 0.34):
            continue
        out.append(ln)
    return out


def ocr_image(path, psm=None):
    """Return (text, note). Upscales small images; tries the light-on-dark inversion too."""
    if not ocr_available():
        return "", "OCR is not installed"
    from PIL import Image, ImageOps
    im = Image.open(path)
    im = ImageOps.exif_transpose(im).convert("L")
    scale = 1
    if im.size[0] < 1400:
        scale = 2
        im = im.resize((im.size[0] * 2, im.size[1] * 2), Image.LANCZOS)
    tmpdir = os.path.join(STATE, "ocr-tmp")
    os.makedirs(tmpdir, mode=0o700, exist_ok=True)
    base = os.path.join(tmpdir, "ocr-%d-%s" % (os.getpid(), uuid.uuid4().hex[:6]))
    try:
        p1 = base + ".png"
        im.save(p1)
        mode = int(psm) if psm else 3
        lines = _clean(_tess(p1, mode))
        words = sum(len(l.split()) for l in lines)
        # Light text on dark backgrounds (games, dark themes): retry inverted and keep the richer result.
        mean = sum(im.resize((64, 64)).getdata()) / 4096.0
        if mean < 128 or words < 15:
            p2 = base + "-inv.png"
            ImageOps.invert(im).save(p2)
            lines2 = _clean(_tess(p2, mode))
            if sum(len(l.split()) for l in lines2) > words * 1.15:
                lines = lines2
        text = "\n".join(lines)
        note = ""
        if len(text) > OCR_MAX_CHARS:
            text = text[:OCR_MAX_CHARS] + "\n... [OCR text truncated; use region [x,y,w,h] to read part of the screen]"
        return text, note
    finally:
        for suf in (".png", "-inv.png"):
            try:
                os.remove(base + suf)
            except OSError:
                pass


def ocr_block(path, psm=None):
    try:
        text, note = ocr_image(path, psm)
    except Exception as e:
        log("OCR failed for %s: %r" % (path, e))
        return "\nScreen text (OCR) failed: %s" % e
    if note:
        return "\nScreen text (OCR): " + note
    if not text.strip():
        return "\nScreen text (OCR): no readable text found."
    return ("\nScreen text read by OCR (reading order is approximate; icons, pictures, colors and layout are not described; "
            "stylized game fonts may be misread):\n" + text)


def ocr_by_window(path, psm=None):
    """OCR each visible application window separately so side-by-side windows don't interleave."""
    try:
        st = windows_state()
        from PIL import Image
        im = Image.open(path)
    except Exception:
        return ocr_block(path, psm)
    wins = [w for w in st.get("windows", []) if w.get("normal") and not w.get("minimized") and not w.get("desktop") and not w.get("dock")]
    if len(wins) < 2:
        return ocr_block(path, psm)
    sw, sh = st.get("screen", im.size)
    fx, fy = im.size[0] / float(sw or im.size[0]), im.size[1] / float(sh or im.size[1])
    tmp = os.path.join(STATE, "ocr-tmp"); os.makedirs(tmp, mode=0o700, exist_ok=True)
    out = []
    # active window first, then left to right
    wins.sort(key=lambda w: (not w.get("active"), w.get("x", 0)))
    for k, w in enumerate(wins):
        x0 = max(0, int(w["x"] * fx)); y0 = max(0, int(w["y"] * fy))
        x1 = min(im.size[0], int((w["x"] + w["w"]) * fx)); y1 = min(im.size[1], int((w["y"] + w["h"]) * fy))
        if x1 - x0 < 40 or y1 - y0 < 40:
            continue
        cp = os.path.join(tmp, "win-%d-%d.png" % (os.getpid(), k))
        try:
            im.crop((x0, y0, x1, y1)).save(cp)
            blk = ocr_block(cp, psm)
        finally:
            try: os.remove(cp)
            except OSError: pass
        blk = blk.replace("Screen text read by OCR", "Text read by OCR", 1)
        out.append("\n=== Window: %s (app %s, at (%d,%d) size %dx%d%s) ===%s" % (
            w.get("caption"), w.get("cls"), w.get("x"), w.get("y"), w.get("w"), w.get("h"),
            ", ACTIVE" if w.get("active") else "", blk))
    return "\nOCR is done per window (a window hidden behind another is read as it appears on screen)." + "".join(out) if out else ocr_block(path, psm)


def prune_shots(keep=40):
    try:
        files = sorted((os.path.join(SHOT_DIR, f) for f in os.listdir(SHOT_DIR) if f.endswith(".png")), key=os.path.getmtime)
        for f in files[:-keep]:
            os.remove(f)
    except Exception:
        pass


def take_screenshot(args):
    os.makedirs(SHOT_DIR, mode=0o700, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    full = os.path.join(SHOT_DIR, "screen-%s.png" % stamp)
    target = str(args.get("target") or "fullscreen").lower()
    cmd = ["spectacle", "-b", "-n"]
    cmd += ["-a"] if target in ("active", "active_window", "activewindow") else ["-f"]
    if args.get("pointer"):
        cmd.append("-p")
    cmd += ["-o", full]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    for _ in range(20):
        if os.path.exists(full) and os.path.getsize(full) > 0:
            break
        time.sleep(0.1)
    if not os.path.exists(full):
        raise RuntimeError("spectacle did not produce a screenshot: %s" % (r.stderr.strip() or r.returncode))
    prune_shots()
    info = {"path": full, "bytes": os.path.getsize(full)}
    try:
        from PIL import Image
        im = Image.open(full)
        info["size"] = im.size
        region = args.get("region")
        if isinstance(region, (list, tuple)) and len(region) == 4:
            x, y, w, h = [int(num(v, "region")) for v in region]
            x = max(0, x); y = max(0, y)
            crop = im.crop((x, y, min(im.size[0], x + w), min(im.size[1], y + h)))
            full = os.path.join(SHOT_DIR, "screen-%s-region.png" % stamp)
            crop.save(full)
            info.update({"path": full, "bytes": os.path.getsize(full), "size": crop.size, "region": [x, y, w, h]})
            im = crop
        mw = int(args.get("max_width") or 1600)
        if im.size[0] > mw:
            small = im.convert("RGB")
            small.thumbnail((mw, mw))
            prev = os.path.join(SHOT_DIR, os.path.basename(full)[:-4] + "-preview.jpg")
            small.save(prev, quality=82)
            info["preview"] = prev
            info["preview_size"] = small.size
    except ImportError:
        pass
    return info


# ------------------------------------------------------------------ input (dotool)
def dotool_keys():
    try:
        out = subprocess.run(["dotool", "--list-keys"], capture_output=True, text=True, timeout=5).stdout
        names = set()
        for line in out.splitlines():
            parts = line.split()
            if parts:
                names.add(parts[0].lower())
        return names
    except Exception:
        return set()


KEYS = None


def norm_key(k):
    global KEYS
    if KEYS is None:
        KEYS = dotool_keys()
    k0 = str(k).strip()
    kl = k0.lower()
    kl = KEY_ALIASES.get(kl, kl)
    if KEYS and kl not in KEYS and len(k0) == 1 and k0.lower() in KEYS:
        kl = k0.lower()
    if KEYS and kl not in KEYS:
        raise ValueError("unknown key %r" % k0)
    return kl


def parse_combo(keys):
    if isinstance(keys, list):
        parts = [str(k) for k in keys]
    else:
        s = str(keys).strip()
        parts = [p for p in s.replace(" ", "+").split("+") if p] if s != "+" else ["+"]
        if s.endswith("++"):
            parts.append("+")
    if not parts:
        raise ValueError("key needs a key or shortcut, e.g. 'enter' or 'ctrl+l'")
    return "+".join(norm_key(p) for p in parts)


def pct(v, size):
    v = max(0.0, min(float(size - 1), v))
    return "%.5f" % (v / float(size - 1) if size > 1 else 0.0)


def coords(args, screen, required=True, kx="x", ky="y"):
    if args.get(kx) is None or args.get(ky) is None:
        if required:
            raise ValueError("%s and %s are required (screen pixels)" % (kx, ky))
        return None
    x, y = num(args.get(kx), kx), num(args.get(ky), ky)
    if screen and not (0 <= x < screen[0] and 0 <= y < screen[1]):
        raise ValueError("(%g,%g) is outside the %dx%d screen" % (x, y, screen[0], screen[1]))
    return x, y


def build_dotool(action, args, screen):
    """Return (dotool script lines, human summary). Raises ValueError on bad input."""
    lines = []
    sw, sh = screen if screen else (None, None)

    def moveto(x, y):
        if not screen:
            raise ValueError("screen size unknown; cannot map pixel coordinates")
        lines.append("mouseto %s %s" % (pct(x, sw), pct(y, sh)))

    if action == "move":
        x, y = coords(args, screen)
        moveto(x, y)
        return lines, "move mouse to (%g,%g)" % (x, y)
    if action in ("click", "double_click", "right_click", "middle_click"):
        button = {"right_click": "right", "middle_click": "middle"}.get(action, str(args.get("button") or "left").lower())
        if button not in BUTTONS:
            raise ValueError("button must be left, middle or right")
        count = 2 if action == "double_click" else int(args.get("count") or 1)
        count = max(1, min(3, count))
        c = coords(args, screen, required=False)
        if c:
            moveto(*c)
        for _ in range(count):
            lines.append("click " + button)
        mods = args.get("modifiers")
        return lines, "%s %s click%s%s" % (button, count if count > 1 else "",
                                        (" at (%g,%g)" % c) if c else " at current position",
                                        (" with " + str(mods)) if mods else "")
    if action == "drag":
        x, y = coords(args, screen)
        x2, y2 = coords(args, screen, kx="to_x", ky="to_y")
        button = str(args.get("button") or "left").lower()
        if button not in BUTTONS:
            raise ValueError("button must be left, middle or right")
        moveto(x, y)
        lines.append("buttondown " + button)
        steps = 8
        for i in range(1, steps + 1):
            moveto(x + (x2 - x) * i / steps, y + (y2 - y) * i / steps)
        lines.append("buttonup " + button)
        return lines, "drag %s from (%g,%g) to (%g,%g)" % (button, x, y, x2, y2)
    if action == "scroll":
        c = coords(args, screen, required=False)
        if c:
            moveto(*c)
        direction = str(args.get("direction") or "down").lower()
        amount = abs(int(num(args.get("amount", 3), "amount")))
        amount = max(1, min(50, amount))
        if direction in ("down", "up"):
            lines.append("wheel %d" % (-amount if direction == "down" else amount))
        elif direction in ("left", "right"):
            lines.append("hwheel %d" % (amount if direction == "right" else -amount))
        else:
            raise ValueError("direction must be up, down, left or right")
        return lines, "scroll %s %d%s" % (direction, amount, (" at (%g,%g)" % c) if c else "")
    if action == "type":
        text = args.get("text")
        if text is None or text == "":
            raise ValueError("type needs text")
        text = str(text)
        parts = text.split("\n")
        for i, p in enumerate(parts):
            if p:
                lines.append("type " + p)
            if i < len(parts) - 1:
                lines.append("key enter")
        return lines, "type %d chars: %s" % (len(text), text if len(text) <= 80 else text[:80] + "...")
    if action == "key":
        keys = args.get("keys", args.get("key"))
        if keys is None:
            raise ValueError("key needs keys, e.g. 'enter', 'ctrl+l', 'alt+tab'")
        combos = keys if isinstance(keys, list) and keys and isinstance(keys[0], list) else [keys]
        out = []
        for cb in combos:
            combo = parse_combo(cb)
            lines.append("key " + combo)
            out.append(combo)
        rep = int(args.get("repeat") or 1)
        if rep > 1:
            lines = lines * max(1, min(50, rep))
        return lines, "press " + ", ".join(out) + (" x%d" % rep if rep > 1 else "")
    raise ValueError("unknown input action %r" % action)


def send_dotool(lines):
    exe = shutil.which("dotool")
    if not exe:
        raise RuntimeError("dotool is not installed")
    if not os.access("/dev/uinput", os.W_OK):
        raise RuntimeError("no write access to /dev/uinput for this user")
    # Give the virtual devices a moment to be picked up by the compositor on first use.
    r = subprocess.run([exe], input="\n".join(lines) + "\n", capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError("dotool failed: %s" % (r.stderr.strip() or r.returncode))


# ------------------------------------------------------------------ tool
TOOL = {
    "name": "use_computer",
    "description": (
        "See and operate this computer's desktop. One action per call. Coordinates are screen pixels "
        "from the top-left, as listed by list_windows (the screen size is reported there and by screenshot).\n"
        "Read-only actions: screenshot (saves a PNG of the whole desktop, or target='active' for the active window, "
        "optional region [x,y,w,h]; returns the path, the list of open windows, and the TEXT visible on screen read by OCR), "
        "read_image (path = an image or screenshot file, optional region; returns the text in that image via OCR), list_windows (titles, app, "
        "position, size, which is active, cursor position, screen size), cursor_position.\n"
        "Actions that operate the desktop: move (x,y), click (optional x,y, button left/middle/right, count), "
        "double_click (optional x,y), right_click (optional x,y), middle_click, drag (x,y to to_x,to_y), "
        "scroll (direction up/down/left/right, amount, optional x,y), type (text; newlines press Enter), "
        "key (keys like 'enter', 'ctrl+l', 'alt+tab', 'super'; repeat), focus_window (window = title/app substring "
        "or id from list_windows), wait (seconds, max 10).\n"
        "Typical loop: screenshot or list_windows, act, screenshot again to check the result."
        + (" DRY-RUN MODE: operating actions are logged but not performed." if DRY_RUN else "")),
    "inputSchema": {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": sorted(ALL_ACTIONS)},
            "x": {"type": "number", "description": "Screen pixel X"},
            "y": {"type": "number", "description": "Screen pixel Y"},
            "to_x": {"type": "number"}, "to_y": {"type": "number"},
            "button": {"type": "string", "enum": ["left", "middle", "right"]},
            "count": {"type": "integer"},
            "direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
            "amount": {"type": "integer"},
            "text": {"type": "string"},
            "keys": {"description": "Key or shortcut string, e.g. 'ctrl+shift+t'", "type": "string"},
            "repeat": {"type": "integer"},
            "window": {"type": "string", "description": "Window title or app substring, or window id"},
            "target": {"type": "string", "enum": ["fullscreen", "active"]},
            "region": {"type": "array", "items": {"type": "number"}, "description": "[x, y, width, height] crop"},
            "pointer": {"type": "boolean", "description": "Include the mouse pointer in the screenshot"},
            "path": {"type": "string", "description": "read_image: image file to read"},
            "ocr": {"type": "boolean", "description": "screenshot: include OCR text (default true)"},
            "seconds": {"type": "number"},
            "reason": {"type": "string", "description": "Short reason"},
        },
        "required": ["action"],
    },
    "annotations": {"readOnlyHint": False},
}


def result_text(text, is_error=False):
    return {"content": [{"type": "text", "text": text}], "isError": bool(is_error)}


def do_action(args):
    action = str(args.get("action") or "").strip().lower()
    if action not in ALL_ACTIONS:
        return result_text("Unknown action %r. Actions: %s" % (action, ", ".join(sorted(ALL_ACTIONS))), True)
    try:
        if action == "list_windows":
            return result_text(fmt_windows(windows_state(), include_panels=bool(args.get("include_panels"))))
        if action == "cursor_position":
            st = windows_state()
            act = [w["caption"] for w in st.get("windows", []) if w.get("active")]
            return result_text("Cursor at %s on a %dx%d screen. Active window: %s" % (
                tuple(st.get("cursor", [])), st["screen"][0], st["screen"][1], act[0] if act else "(none)"))
        if action == "screenshot":
            info = take_screenshot(args)
            try:
                wins = fmt_windows(windows_state())
            except Exception as e:
                wins = "(window list unavailable: %s)" % e
            txt = "Screenshot saved: %s (%s px, %d bytes)%s." % (
                info["path"], "x".join(map(str, info.get("size", ("?", "?")))), info["bytes"],
                (", crop of region %s" % info["region"]) if info.get("region") else "")
            if info.get("preview"):
                txt += " Smaller preview: %s (%dx%d)." % ((info["preview"],) + tuple(info["preview_size"]))
            txt += "\nWindows:\n" + wins
            if args.get("ocr", True) is not False:
                if not info.get("region") and str(args.get("target") or "fullscreen").lower() not in ("active", "active_window", "activewindow"):
                    txt += ocr_by_window(info["path"], args.get("psm"))
                else:
                    txt += ocr_block(info["path"], args.get("psm"))
            return result_text(txt)
        if action == "read_image":
            path = os.path.expanduser(str(args.get("path") or "").strip())
            if not path:
                raise ValueError("read_image needs path (an image file)")
            if not os.path.isabs(path):
                path = os.path.join(HOME, path)
            if not os.path.isfile(path):
                return result_text("No such image file: %s" % path, True)
            low = path.lower()
            low_n = low.replace("\\", "/")
            if any(x in low_n for x in ("/.ssh/", "/.gnupg/", "keepass", "/.password", "logins.json", "key4.db")):
                return result_text("BLOCKED: secret/credential location.", True)
            try:
                from PIL import Image
                size = Image.open(path).size
            except Exception as e:
                return result_text("Not a readable image: %s (%s)" % (path, e), True)
            region = args.get("region")
            if isinstance(region, (list, tuple)) and len(region) == 4:
                x, y, w, h = [int(num(v, "region")) for v in region]
                im = Image.open(path).crop((max(0, x), max(0, y), min(size[0], x + w), min(size[1], y + h)))
                tmp = os.path.join(STATE, "ocr-tmp"); os.makedirs(tmp, mode=0o700, exist_ok=True)
                path2 = os.path.join(tmp, "region-%d.png" % os.getpid()); im.save(path2)
                res = "Image %s (%dx%d px), crop of region %s." % (path, size[0], size[1], [x, y, w, h]) + ocr_block(path2, args.get("psm"))
                try: os.remove(path2)
                except OSError: pass
                return result_text(res)
            return result_text("Image %s (%dx%d px)." % (path, size[0], size[1]) + ocr_block(path, args.get("psm")))
        if action == "wait":
            s = max(0.0, min(10.0, num(args.get("seconds", 1), "seconds")))
            time.sleep(s)
            return result_text("Waited %.1f s." % s)
        if action == "focus_window":
            want = str(args.get("window") or "").strip()
            if not want:
                raise ValueError("focus_window needs window (title/app substring or id)")
            if DRY_RUN:
                st = windows_state()
                wl = want.lower()
                hits = [w for w in st.get("windows", []) if w.get("id") == want or
                        (w.get("normal") and (wl in w.get("caption", "").lower() or wl in w.get("cls", "").lower()))]
                log("focus_window %r -> would activate %s" % (want, hits[0]["caption"] if hits else "(no match)"))
                return result_text("DRY RUN: would focus %s (matched %r). Nothing was changed." % (
                    ("'%s'" % hits[0]["caption"]) if hits else "nothing",
                    want))
            if IS_WIN:
                hit = focus_window_win(want)
                res = {"found": bool(hit)}
                if hit:
                    res.update({"caption": hit["caption"], "cls": hit["cls"]})
            else:
                res = KWIN.run(focus_js(want))
            if not res.get("found"):
                return result_text("No window matches %r. Use list_windows to see titles." % want, True)
            log("focus_window %r -> %s" % (want, res.get("caption")))
            return result_text("Focused window '%s' (app %s)." % (res.get("caption"), res.get("cls")))
        # input actions
        screen = screen_size()
        lines, summary = build_dotool(action, args, screen)
        mods = args.get("modifiers") if action in ("click", "double_click", "right_click", "middle_click") else None
        if mods:
            ml = [norm_key(m) for m in (mods if isinstance(mods, list) else str(mods).split("+")) if m]
            lines = ["keydown " + "+".join(ml)] + lines + ["keyup " + "+".join(ml)]
        if DRY_RUN:
            how = "SendInput" if IS_WIN else "dotool"
            log("%s: would run %s: %s" % (summary, how, " ; ".join(lines)))
            return result_text("DRY RUN: would %s. %s commands: %s. Nothing was sent to the desktop." % (summary, how, " ; ".join(lines)))
        if IS_WIN:
            perform_input(action, args, lines, summary)
        else:
            send_dotool(lines)
        log("%s: ran" % summary)
        time.sleep(0.3)
        return result_text("Did: %s. Take a screenshot or list_windows to check the result." % summary)
    except ValueError as e:
        return result_text("Invalid arguments for %s: %s" % (action, e), True)
    except Exception as e:
        log("%s failed: %r" % (action, e))
        return result_text("use_computer %s failed: %s" % (action, e), True)


# ------------------------------------------------------------------ Windows backend (ctypes + Pillow)
if IS_WIN:
    import ctypes
    from ctypes import wintypes

    _u32 = ctypes.WinDLL("user32", use_last_error=True)
    _g32 = ctypes.WinDLL("gdi32", use_last_error=True)

    def _dpi_aware():
        try:
            if ctypes.WinDLL("user32").SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
                return
        except Exception:
            pass
        try:
            ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
            return
        except Exception:
            pass
        try:
            _u32.SetProcessDPIAware()
        except Exception:
            pass

    _dpi_aware()

    SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 76, 77, 78, 79
    GWL_EXSTYLE = -20
    WS_EX_TOOLWINDOW = 0x00000080
    DWMWA_CLOAKED = 14

    def _virtual_origin():
        return _u32.GetSystemMetrics(SM_XVIRTUALSCREEN), _u32.GetSystemMetrics(SM_YVIRTUALSCREEN)

    def _virtual_size():
        w, h = _u32.GetSystemMetrics(SM_CXVIRTUALSCREEN), _u32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
        if not w or not h:
            w, h = _u32.GetSystemMetrics(0), _u32.GetSystemMetrics(1)
        return int(w), int(h)

    def _proc_name(hwnd):
        pid = wintypes.DWORD()
        _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        try:
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            h = k32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return ""
            try:
                buf = ctypes.create_unicode_buffer(1024)
                size = wintypes.DWORD(1024)
                if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                    return os.path.splitext(os.path.basename(buf.value))[0]
            finally:
                k32.CloseHandle(h)
        except Exception:
            pass
        return ""

    def _cloaked(hwnd):
        try:
            v = wintypes.DWORD()
            ctypes.WinDLL("dwmapi").DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(v), ctypes.sizeof(v))
            return bool(v.value)
        except Exception:
            return False

    _WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def windows_state():
        ox, oy = _virtual_origin()
        fg = _u32.GetForegroundWindow()
        wins = []

        def cb(hwnd, _lp):
            try:
                if not _u32.IsWindowVisible(hwnd):
                    return True
                n = _u32.GetWindowTextLengthW(hwnd)
                if n <= 0:
                    return True
                buf = ctypes.create_unicode_buffer(n + 1)
                _u32.GetWindowTextW(hwnd, buf, n + 1)
                title = buf.value
                if not title.strip() or _cloaked(hwnd):
                    return True
                ex = _u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                tool = bool(ex & WS_EX_TOOLWINDOW)
                r = wintypes.RECT()
                _u32.GetWindowRect(hwnd, ctypes.byref(r))
                minimized = bool(_u32.IsIconic(hwnd))
                wins.append({"id": str(int(hwnd)), "caption": title, "cls": _proc_name(hwnd),
                             "x": r.left - ox, "y": r.top - oy, "w": r.right - r.left, "h": r.bottom - r.top,
                             "minimized": minimized, "active": int(hwnd) == int(fg or 0),
                             "normal": not tool, "desktop": False, "dock": tool, "onAllDesktops": False})
            except Exception:
                pass
            return True

        _u32.EnumWindows(_WNDENUMPROC(cb), 0)
        pt = wintypes.POINT()
        _u32.GetCursorPos(ctypes.byref(pt))
        sw, sh = _virtual_size()
        return {"windows": wins, "cursor": [pt.x - ox, pt.y - oy], "screen": [sw, sh]}

    def screen_size():
        return _virtual_size()

    def _grab():
        from PIL import ImageGrab
        try:
            return ImageGrab.grab(all_screens=True)
        except TypeError:
            return ImageGrab.grab()

    def _draw_pointer(im):
        try:
            class CURSORINFO(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), ("hCursor", wintypes.HANDLE), ("pt", wintypes.POINT)]
            ci = CURSORINFO()
            ci.cbSize = ctypes.sizeof(ci)
            if not _u32.GetCursorInfo(ctypes.byref(ci)) or ci.flags != 1:
                return
            ox, oy = _virtual_origin()
            from PIL import ImageWin
            hdc = _u32.GetDC(0)
            # Draw the cursor onto a copy via GDI is awkward; mark pointer position with a small ring instead.
            _u32.ReleaseDC(0, hdc)
            from PIL import ImageDraw
            d = ImageDraw.Draw(im)
            x, y = ci.pt.x - ox, ci.pt.y - oy
            d.ellipse((x - 8, y - 8, x + 8, y + 8), outline=(255, 0, 0), width=3)
        except Exception as e:
            log("pointer mark failed: %r" % e)

    def take_screenshot(args):
        os.makedirs(SHOT_DIR, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        full = os.path.join(SHOT_DIR, "screen-%s.png" % stamp)
        im = _grab().convert("RGB")
        target = str(args.get("target") or "fullscreen").lower()
        if target in ("active", "active_window", "activewindow"):
            fg = _u32.GetForegroundWindow()
            if fg:
                r = wintypes.RECT()
                _u32.GetWindowRect(fg, ctypes.byref(r))
                ox, oy = _virtual_origin()
                box = (max(0, r.left - ox), max(0, r.top - oy), min(im.size[0], r.right - ox), min(im.size[1], r.bottom - oy))
                if box[2] - box[0] > 4 and box[3] - box[1] > 4:
                    im = im.crop(box)
        if args.get("pointer"):
            _draw_pointer(im)
        im.save(full)
        prune_shots()
        info = {"path": full, "bytes": os.path.getsize(full), "size": im.size}
        region = args.get("region")
        if isinstance(region, (list, tuple)) and len(region) == 4:
            x, y, w, h = [int(num(v, "region")) for v in region]
            x = max(0, x); y = max(0, y)
            crop = im.crop((x, y, min(im.size[0], x + w), min(im.size[1], y + h)))
            full = os.path.join(SHOT_DIR, "screen-%s-region.png" % stamp)
            crop.save(full)
            info.update({"path": full, "bytes": os.path.getsize(full), "size": crop.size, "region": [x, y, w, h]})
            im = crop
        mw = int(args.get("max_width") or 1600)
        if im.size[0] > mw:
            small = im.convert("RGB")
            small.thumbnail((mw, mw))
            prev = os.path.join(SHOT_DIR, os.path.basename(full)[:-4] + "-preview.jpg")
            small.save(prev, quality=82)
            info["preview"] = prev
            info["preview_size"] = small.size
        return info

    # ---- OCR: use tesseract if it is installed; otherwise say so (same messages as Linux).
    def ocr_available():
        return bool(_tess_exe())

    def _tess_exe():
        for c in (shutil.which("tesseract"),
                  os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Tesseract-OCR", "tesseract.exe"),
                  os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Tesseract-OCR", "tesseract.exe")):
            if c and os.path.exists(c):
                return c
        return None

    def _tess(path, psm):
        exe = _tess_exe()
        flags = 0x08000000  # CREATE_NO_WINDOW
        r = subprocess.run([exe, path, "stdout", "--psm", str(psm), "-l", "eng"], capture_output=True, text=True,
                           timeout=90, creationflags=flags)
        if r.returncode != 0:
            raise RuntimeError("tesseract failed: %s" % (r.stderr.strip()[:200] or r.returncode))
        return r.stdout

    # ---- keys
    _VK = {
        "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "leftshift": 0xA0, "rightshift": 0xA1, "leftctrl": 0xA2,
        "rightctrl": 0xA3, "leftalt": 0xA4, "rightalt": 0xA5, "pause": 0x13, "capslock": 0x14, "esc": 0x1B,
        "space": 0x20, "pageup": 0x21, "pagedown": 0x22, "end": 0x23, "home": 0x24, "left": 0x25, "up": 0x26,
        "right": 0x27, "down": 0x28, "sysrq": 0x2C, "insert": 0x2D, "delete": 0x2E, "leftmeta": 0x5B, "rightmeta": 0x5C,
        "menu": 0x5D, "numlock": 0x90, "scrolllock": 0x91,
        "minus": 0xBD, "equal": 0xBB, "leftbrace": 0xDB, "rightbrace": 0xDD, "backslash": 0xDC, "semicolon": 0xBA,
        "apostrophe": 0xDE, "grave": 0xC0, "comma": 0xBC, "dot": 0xBE, "slash": 0xBF,
    }
    for _i in range(10):
        _VK[str(_i)] = 0x30 + _i
        _VK["kp%d" % _i] = 0x60 + _i
    for _i in range(26):
        _VK[chr(ord("a") + _i)] = 0x41 + _i
    for _i in range(1, 25):
        _VK["f%d" % _i] = 0x6F + _i
    _EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5C, 0xA3, 0xA5, 0x2C, 0x90}

    def dotool_keys():
        return set(_VK)

    def norm_key(k):
        k0 = str(k).strip()
        kl = k0.lower()
        kl = KEY_ALIASES.get(kl, kl)
        if kl not in _VK:
            raise ValueError("unknown key %r" % k0)
        return kl

    # ---- SendInput
    ULONG_PTR = ctypes.c_size_t

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class _HARDWAREINPUT(ctypes.Structure):
        _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]

    class _INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

    def _send(inputs):
        n = len(inputs)
        arr = (_INPUT * n)(*inputs)
        sent = _u32.SendInput(n, arr, ctypes.sizeof(_INPUT))
        if sent != n:
            raise RuntimeError("SendInput sent %d of %d events (error %d; the target window may be elevated)" % (sent, n, ctypes.get_last_error()))

    def _mouse(flags, dx=0, dy=0, data=0):
        i = _INPUT()
        i.type = 0
        i.mi = _MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, 0)
        return i

    def _key(vk=0, scan=0, flags=0):
        i = _INPUT()
        i.type = 1
        i.ki = _KEYBDINPUT(vk, scan, flags, 0, 0)
        return i

    def _abs_move(x, y):
        ox, oy = _virtual_origin()
        sw, sh = _virtual_size()
        ax = int(round((x + ox - ox) * 65535.0 / max(1, sw - 1)))
        ay = int(round((y + oy - oy) * 65535.0 / max(1, sh - 1)))
        # MOUSEEVENTF_MOVE | ABSOLUTE | VIRTUALDESK
        _send([_mouse(0x0001 | 0x8000 | 0x4000, max(0, min(65535, ax)), max(0, min(65535, ay)))])

    _BTN = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}

    def _click(button, count):
        down, up = _BTN[button]
        for k in range(count):
            _send([_mouse(down), _mouse(up)])
            if k < count - 1:
                time.sleep(0.06)

    def _vk_events(name, up=False):
        vk = _VK[name]
        flags = (0x0002 if up else 0) | (0x0001 if vk in _EXTENDED else 0)
        return _key(vk=vk, flags=flags)

    def _press_combo(combo):
        names = combo.split("+") if combo != "+" else ["+"]
        ev = [_vk_events(n) for n in names] + [_vk_events(n, True) for n in reversed(names)]
        _send(ev)

    def _type_text(text):
        for ch in text:
            if ch == "\n":
                _press_combo("enter")
                continue
            if ch == "\r":
                continue
            if ch == "\t":
                _press_combo("tab")
                continue
            units = ch.encode("utf-16-le")
            ev = []
            for j in range(0, len(units), 2):
                u = units[j] | (units[j + 1] << 8)
                ev.append(_key(scan=u, flags=0x0004))
                ev.append(_key(scan=u, flags=0x0004 | 0x0002))
            _send(ev)
            time.sleep(0.004)

    def perform_input(action, args, lines, summary):
        """Execute a validated input action on Windows with SendInput."""
        screen = screen_size()
        mods = args.get("modifiers") if action in ("click", "double_click", "right_click", "middle_click") else None
        ml = []
        if mods:
            ml = [norm_key(m) for m in (mods if isinstance(mods, list) else str(mods).split("+")) if m]
        if ml:
            _send([_vk_events(m) for m in ml])
        try:
            if action == "move":
                _abs_move(*coords(args, screen))
            elif action in ("click", "double_click", "right_click", "middle_click"):
                button = {"right_click": "right", "middle_click": "middle"}.get(action, str(args.get("button") or "left").lower())
                count = 2 if action == "double_click" else max(1, min(3, int(args.get("count") or 1)))
                c = coords(args, screen, required=False)
                if c:
                    _abs_move(*c)
                    time.sleep(0.05)
                _click(button, count)
            elif action == "drag":
                x, y = coords(args, screen)
                x2, y2 = coords(args, screen, kx="to_x", ky="to_y")
                button = str(args.get("button") or "left").lower()
                down, up = _BTN[button]
                _abs_move(x, y)
                time.sleep(0.05)
                _send([_mouse(down)])
                try:
                    for i in range(1, 9):
                        _abs_move(x + (x2 - x) * i / 8.0, y + (y2 - y) * i / 8.0)
                        time.sleep(0.02)
                finally:
                    _send([_mouse(up)])
            elif action == "scroll":
                c = coords(args, screen, required=False)
                if c:
                    _abs_move(*c)
                    time.sleep(0.05)
                direction = str(args.get("direction") or "down").lower()
                amount = max(1, min(50, abs(int(num(args.get("amount", 3), "amount")))))
                if direction in ("down", "up"):
                    _send([_mouse(0x0800, data=(amount * 120) if direction == "up" else (-amount * 120))])
                else:
                    _send([_mouse(0x1000, data=(amount * 120) if direction == "right" else (-amount * 120))])
            elif action == "type":
                _type_text(str(args.get("text")))
            elif action == "key":
                keys = args.get("keys", args.get("key"))
                combos = keys if isinstance(keys, list) and keys and isinstance(keys[0], list) else [keys]
                rep = max(1, min(50, int(args.get("repeat") or 1)))
                for _ in range(rep):
                    for cb in combos:
                        _press_combo(parse_combo(cb))
                        time.sleep(0.03)
        finally:
            if ml:
                _send([_vk_events(m, True) for m in reversed(ml)])

    def focus_window_win(want):
        st = windows_state()
        wl = want.lower()
        hit = None
        for w in st["windows"]:
            if w["id"] == want:
                hit = w
                break
        for w in st["windows"]:
            if hit:
                break
            if w.get("normal") and (wl in w["caption"].lower() or wl in w["cls"].lower()):
                hit = w
        if not hit:
            return None
        hwnd = int(hit["id"])
        if _u32.IsIconic(hwnd):
            _u32.ShowWindow(hwnd, 9)  # SW_RESTORE
        if not _u32.SetForegroundWindow(hwnd):
            # Foreground lock: attach to the current foreground thread briefly and retry.
            fg = _u32.GetForegroundWindow()
            cur = ctypes.WinDLL("kernel32").GetCurrentThreadId()
            t_fg = _u32.GetWindowThreadProcessId(fg, None) if fg else 0
            if t_fg and t_fg != cur:
                _u32.AttachThreadInput(cur, t_fg, True)
                _u32.BringWindowToTop(hwnd)
                _u32.SetForegroundWindow(hwnd)
                _u32.AttachThreadInput(cur, t_fg, False)
            else:
                _u32.BringWindowToTop(hwnd)
        return hit


# ------------------------------------------------------------------ MCP stdio loop
def send(msg):
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


def main():
    for stream in (sys.stdin, sys.stdout):
        try:
            stream.reconfigure(encoding="utf-8", newline="\n")
        except Exception:
            pass
    log("computer MCP server started pid %d" % os.getpid())
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            req = json.loads(raw)
        except ValueError:
            send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
            continue
        mid = req.get("id")
        method = req.get("method", "")
        if mid is None:
            continue  # notification
        if method == "initialize":
            pv = (req.get("params") or {}).get("protocolVersion") or "2024-11-05"
            send({"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": pv, "capabilities": {"tools": {"listChanged": False}},
                                                     "serverInfo": {"name": "synapse-computer", "version": SERVER_VERSION}}})
        elif method == "ping":
            send({"jsonrpc": "2.0", "id": mid, "result": {}})
        elif method == "tools/list":
            send({"jsonrpc": "2.0", "id": mid, "result": {"tools": [TOOL]}})
        elif method == "tools/call":
            p = req.get("params") or {}
            if p.get("name") != "use_computer":
                send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": "unknown tool %r" % p.get("name")}})
                continue
            args = p.get("arguments") or {}
            send({"jsonrpc": "2.0", "id": mid, "result": do_action(args if isinstance(args, dict) else {})})
        else:
            send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "method not found: %s" % method}})
    log("computer MCP server stopped")


if __name__ == "__main__":
    main()
