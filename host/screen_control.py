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
Switch events are always printed (with the app state), so a log file shows what happened when it went dark.
If a touch (or any input) wakes the monitor while the app says "asleep", it tells the app
(/api/wake) so the sleep timer restarts. If the app can't be reached, the monitor is left ON.

Run with --debug to see a startup report and a status line every few seconds.
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

URL = os.environ.get("KITCHEN_URL", "http://localhost:7000")
ENV = dict(os.environ, DISPLAY=os.environ.get("DISPLAY", ":0"))
DEBUG = "--debug" in sys.argv
# After the monitor has been off at least this many seconds, wake it with force off / pause / force on.
# 0 = every wake-up, -1 = never (a single force on). Environment variable KITCHEN_CYCLE_AFTER.
CYCLE_AFTER = float(os.environ.get("KITCHEN_CYCLE_AFTER", "0"))
CYCLE_PAUSE = float(os.environ.get("KITCHEN_CYCLE_PAUSE", "2"))   # seconds between off and on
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


def wake_monitor(off_for, force_cycle=False):
    if force_cycle or (CYCLE_AFTER >= 0 and off_for >= CYCLE_AFTER):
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


def tick(ctx):
    dist = None
    try:
        st = get("/api/state")
        awake, dist = bool(st.get("awake", True)), st.get("dist")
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
    ctx = {"off_at": 0, "slept_at": 0, "status": "", "prev_awake": None}
    if DEBUG:
        print("screen_control started. App: %s  DISPLAY=%s" % (URL, ENV["DISPLAY"]), flush=True)
        q = xset("q").stdout
        for line in q.splitlines():
            if "DPMS" in line or "Monitor" in line or "timeout" in line or "prefer blanking" in line:
                print("  xset q:", line.strip(), flush=True)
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
