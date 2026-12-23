#!/usr/bin/env python3
"""Powers the monitor off and on to follow the kitchen display app.

Runs on the UNO Q desktop (X11), outside the App Lab container, so it can reach the display.
Four times a second it asks the app (http://localhost:7000/api/state) whether anyone is near:
  awake=False -> `xset dpms force off`   (monitor standby, backlight off)
  awake=True  -> `xset dpms force on`
Every wake-up after a sleep this script started is a power cycle (CYCLE_AFTER seconds off, default 0 = always):
`xset dpms force off`, a short pause, then `force on`. A plain `force on` can leave the monitor dark while X
believes it is On; off-then-on brings it back. The cycle is also done when the app goes from asleep to awake
even if X reports the monitor as On, because that is exactly the stuck state.
A touch wakes the screen at once: a small watcher thread reports touch input (via `xinput test-xi2 --root`,
or else by reading the touchscreen's /dev/input device), and a touch while the monitor is asleep calls /api/wake
and wakes the monitor immediately instead of waiting for X to notice.
Switch events are always printed (with the app state), so a log file shows what happened when it went dark.
If a touch (or any input) wakes the monitor while the app says "asleep", it tells the app
(/api/wake) so the sleep timer restarts. If the app can't be reached, the monitor is left ON.

If the app's config says "sleep_mode": "blank" (the default) or "images", the page itself goes black (or shows pictures) when nobody is near and
this script never switches the monitor off; it only makes sure the monitor is ON (waking it if something put it
to sleep). "sleep_mode": "dpms" gives the behaviour above.

Run with --debug to see a startup report and a status line every few seconds.
"""
import ctypes
import ctypes.util
import json
import os
import re
import select
import shutil
import subprocess
import sys
import threading
import time
import urllib.request

URL = os.environ.get("KITCHEN_URL", "http://localhost:7000")
ENV = dict(os.environ, DISPLAY=os.environ.get("DISPLAY", ":0"))
DEBUG = "--debug" in sys.argv
# After the monitor has been off at least this many seconds, wake it with force off / pause / force on.
# 0 = every wake-up, -1 = never (a single force on). Environment variable KITCHEN_CYCLE_AFTER.
CYCLE_AFTER = float(os.environ.get("KITCHEN_CYCLE_AFTER", "0"))
CYCLE_PAUSE = float(os.environ.get("KITCHEN_CYCLE_PAUSE", "2"))   # seconds between off and on
# A touch wakes at once. After a sleep shorter than this many seconds a plain `force on` is used (fastest);
# after a longer one the off/pause/on cycle. Environment variable KITCHEN_TOUCH_CYCLE_AFTER.
TOUCH_CYCLE_AFTER = float(os.environ.get("KITCHEN_TOUCH_CYCLE_AFTER", "20"))
warned = set()


def log(*a):
    if DEBUG:
        print(time.strftime("%H:%M:%S"), *a, flush=True)


def event(*a):
    """Always printed (also without --debug): one line per switch, for the log file."""
    print(time.strftime("%Y-%m-%d %H:%M:%S"), *a, flush=True)


def warn(key, *a):
    """Problems are always shown (once per kind), with or without --debug."""
    if key not in warned:
        warned.add(key)
        print("screen_control WARNING:", *a, file=sys.stderr, flush=True)


def xset(*args):
    try:
        r = subprocess.run(["xset", *args], env=ENV, capture_output=True, text=True, timeout=5)
    except FileNotFoundError:
        warn("noxset", "xset not found. Install it: sudo apt install x11-xserver-utils")
        return subprocess.CompletedProcess(args, 1, "", "xset not found")
    if r.returncode != 0:
        warn("xset " + " ".join(args), "'xset %s' failed: %s (DISPLAY=%s)" % (" ".join(args), r.stderr.strip(), ENV["DISPLAY"]))
    return r


class CursorHider:
    """Hides the mouse pointer for the whole screen (XFixes) while the black-screen sleep is showing. The browser
    sometimes keeps drawing the arrow after the page asks for no cursor, until the pointer is moved. The hide is
    tied to this process's X connection: if the helper exits the pointer comes back by itself."""

    def __init__(self):
        self.hidden = False
        self.dpy = None
        self.root = None
        self.x11 = self.xf = None
        self.failed = False

    def _open(self):
        x11, xf = ctypes.util.find_library("X11"), ctypes.util.find_library("Xfixes")
        if not x11 or not xf:
            raise RuntimeError("libX11 or libXfixes not found")
        self.x11, self.xf = ctypes.CDLL(x11), ctypes.CDLL(xf)
        self.x11.XOpenDisplay.restype = ctypes.c_void_p
        self.x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        self.x11.XDefaultRootWindow.restype = ctypes.c_ulong
        self.x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        self.x11.XFlush.argtypes = [ctypes.c_void_p]
        self.xf.XFixesHideCursor.argtypes = self.xf.XFixesShowCursor.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        self.dpy = self.x11.XOpenDisplay(ENV["DISPLAY"].encode())
        if not self.dpy:
            raise RuntimeError("cannot open display " + ENV["DISPLAY"])
        self.root = self.x11.XDefaultRootWindow(self.dpy)

    def set(self, hide):
        if hide == self.hidden or self.failed:
            return
        try:
            if self.dpy is None:
                self._open()
            (self.xf.XFixesHideCursor if hide else self.xf.XFixesShowCursor)(self.dpy, self.root)
            self.x11.XFlush(self.dpy)
            self.hidden = hide
            event("mouse pointer " + ("hidden" if hide else "shown"))
        except Exception as e:
            self.failed = True
            warn("cursor", "cannot hide the mouse pointer (%s); the page still asks the browser to hide it" % e)


class TouchWatcher(threading.Thread):
    """Sets .last to the time of the latest touch or pointer input. Uses `xinput test-xi2 --root` if it is
    installed (sudo apt install xinput), otherwise reads the /dev/input devices whose name contains 'touch'."""

    def __init__(self):
        super().__init__(daemon=True)
        self.last = 0.0
        self.how = None

    def run(self):
        while True:
            try:
                if shutil.which("xinput"):
                    self.how = "xinput"
                    self.run_xinput()
                else:
                    self.how = "evdev"
                    self.run_evdev()
            except Exception as e:
                warn("touchwatch", "touch watcher (%s) failed: %s" % (self.how, e))
            time.sleep(5)

    def run_xinput(self):
        p = subprocess.Popen(["xinput", "test-xi2", "--root"], env=ENV, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, text=True, bufsize=1)
        for line in p.stdout:
            if line.startswith("EVENT type") and "Raw" in line:
                self.last = time.time()
        warn("xinputend", "'xinput test-xi2' ended; retrying")

    def run_evdev(self):
        paths, name = [], None
        try:
            txt = open("/proc/bus/input/devices").read()
        except OSError as e:
            raise RuntimeError("cannot list input devices (%s); install xinput: sudo apt install xinput" % e)
        for block in txt.split("\n\n"):
            m = re.search(r'N: Name="([^"]*)"', block)
            h = re.search(r"H: Handlers=(.*)", block)
            if m and h and "touch" in m.group(1).lower():
                for ev in re.findall(r"event\d+", h.group(1)):
                    paths.append("/dev/input/" + ev)
        if not paths:
            raise RuntimeError("no touchscreen device found; install xinput: sudo apt install xinput")
        files = []
        for pth in paths:
            try:
                files.append(open(pth, "rb", buffering=0))
            except OSError as e:
                raise RuntimeError("cannot read %s (%s); install xinput (sudo apt install xinput) or add the user to "
                                   "the 'input' group" % (pth, e))
        while True:
            r, _, _ = select.select(files, [], [], 5)
            for f in r:
                if f.read(4096):
                    self.last = time.time()


def wake_monitor(off_for, force_cycle=None):
    """force_cycle None: cycle if off for CYCLE_AFTER seconds or more; True/False: decided by the caller."""
    if force_cycle is None:
        force_cycle = CYCLE_AFTER >= 0 and off_for >= CYCLE_AFTER
    if force_cycle:
        event("wake: power cycling the monitor (off %d s; force off, %.0f s, force on)" % (off_for, CYCLE_PAUSE))
        xset("dpms", "force", "off")
        time.sleep(CYCLE_PAUSE)
    else:
        event("wake: force on")
    xset("dpms", "force", "on")


def monitor_on():
    out = xset("q").stdout
    m = re.search(r"Monitor is (\w+)", out)
    if not m:
        warn("nomon", "xset q shows no 'Monitor is ...' line: DPMS is disabled or the display is unreachable. "
                      "The monitor cannot be switched off until that is fixed.")
        return True
    return m.group(1) == "On"


def get(path):
    with urllib.request.urlopen(URL + path, timeout=3) as r:
        return json.load(r)


def setup():
    # No automatic blanking; only this script switches the monitor. DPMS must stay enabled for "force" to work.
    xset("s", "off")
    xset("s", "noblank")
    xset("+dpms")
    xset("dpms", "0", "0", "0")


def touch_wake(ctx):
    """A touch while we have the monitor switched off: wake it now."""
    t = ctx["watcher"].last
    if t <= ctx["touch_done"]:
        return False
    ctx["touch_done"] = t
    if not ctx["slept_at"] or t < ctx["off_at"] + 0.5:   # not asleep, or the touch is the one that just preceded the sleep
        return False
    off_for = time.time() - ctx["slept_at"]
    event("touch while the monitor was off %d s: waking now" % off_for)
    try:
        get("/api/wake")
    except Exception as e:
        warn("wakecall", "touch: /api/wake failed (%s)" % e)
    wake_monitor(off_for, force_cycle=off_for >= TOUCH_CYCLE_AFTER)
    ctx["slept_at"] = 0
    ctx["off_at"] = 0
    ctx["touch_done"] = time.time()   # ignore the input generated while the monitor came back
    return True


def tick(ctx):
    if touch_wake(ctx):
        return
    dist = None
    try:
        st = get("/api/state")
        awake, dist = bool(st.get("awake", True)), st.get("dist")
        if st.get("sleep_mode") in ("blank", "images"):
            ctx["cursor"].set(not awake)   # pointer hidden while the page is black
            awake = True                   # the page blanks itself; the monitor stays on
        else:
            ctx["cursor"].set(False)
    except Exception as e:
        awake = True  # fail open: app not running or not reachable
        warn("app", "cannot reach the app at %s (%s). Keeping the monitor on." % (URL, e))
    on = monitor_on()
    ctx["status"] = "app awake=%s  distance=%s mm  monitor=%s" % (awake, dist, "on" if on else "off")
    rising = awake and ctx["prev_awake"] is False
    ctx["prev_awake"] = awake
    if awake:
        ctx["off_at"] = 0
    if awake and not on:
        wake_monitor(time.time() - ctx["slept_at"] if ctx["slept_at"] else 0)
        ctx["slept_at"] = 0
    elif rising and on and ctx["slept_at"]:
        # We switched the monitor off, the app is awake again and X says On: if the screen is dark anyway
        # (monitor stuck in sleep) a plain force on would do nothing, so power cycle it.
        event("app awake again, X says On after our sleep (distance=%s mm): cycling the monitor to be sure" % dist)
        wake_monitor(time.time() - ctx["slept_at"], force_cycle=True)
        ctx["slept_at"] = 0
    elif not awake and on:
        if ctx["off_at"] and time.time() - ctx["off_at"] > 3:
            event("monitor was woken by touch/input; restarting the sleep timer")
            ctx["slept_at"] = 0
            try:
                get("/api/wake")
            except Exception as e:
                log("wake call failed:", e)
            ctx["off_at"] = 0
        else:
            event("sleep: force off (app awake=False, distance=%s mm)" % dist)
            xset("dpms", "force", "off")
            ctx["off_at"] = time.time()
            ctx["slept_at"] = ctx["slept_at"] or ctx["off_at"]


def main():
    setup()
    watcher = TouchWatcher()
    watcher.start()
    ctx = {"off_at": 0, "slept_at": 0, "status": "", "prev_awake": None, "watcher": watcher, "touch_done": 0.0, "cursor": CursorHider()}
    if DEBUG:
        print("screen_control started. App: %s  DISPLAY=%s" % (URL, ENV["DISPLAY"]), flush=True)
        q = xset("q").stdout
        for line in q.splitlines():
            if "DPMS" in line or "Monitor" in line or "timeout" in line or "prefer blanking" in line:
                print("  xset q:", line.strip(), flush=True)
        time.sleep(1)
        print("  touch watcher: %s" % watcher.how, flush=True)
        print("Printing a status line every 5 seconds; a line also appears whenever the monitor is switched.", flush=True)
    last_print = 0
    while True:
        try:
            tick(ctx)
        except Exception as e:
            warn("err", "unexpected error:", e)
        if DEBUG and time.time() - last_print >= 5:
            log(ctx["status"])
            last_print = time.time()
        time.sleep(0.25)


if __name__ == "__main__":
    main()
