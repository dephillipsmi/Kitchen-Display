import csv, html, io, json, os, re, ssl, statistics, subprocess, threading, time, urllib.error, urllib.request, urllib.parse, zipfile
from datetime import datetime, date, timedelta, timezone

import holidays
import icalendar, recurring_ical_events
from arduino.app_utils import App, Bridge
from arduino.app_bricks.web_ui import WebUI
from skyfield.api import Loader, wgs84
import linkcheck

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(HERE, "config.json")))

# The app runs in a container whose clock is usually UTC. "timezone" (an IANA name such as "America/New_York") makes
# quiet hours, "today", the calendar and the midnight history fetch all use your local time. "" keeps the system zone.
TZ_NAME = str(CFG.get("timezone", "")).strip()
if TZ_NAME:
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo(TZ_NAME)                      # raises if the name is unknown or tzdata is missing
        os.environ["TZ"] = TZ_NAME
        time.tzset()
    except Exception as e:
        print("timezone %r not usable (%s); using the system zone" % (TZ_NAME, e))
        TZ_NAME = ""
print("local time zone: %s, now %s" % (TZ_NAME or "system", datetime.now().strftime("%Y-%m-%d %H:%M %Z")))

state = {"temp": None, "hum": None, "dist": -1, "pir": 0,
         "weather": None, "forecast": [], "events": [], "calendar": None, "weather_status": None, "holidays": [], "passes": None, "alerts": None, "awake": True, "sleep_mode": CFG.get("sleep_mode", "blank"), "updated": 0, "boiler": None, "furnace": None, "history": None, "furnace_label": str(CFG.get("furnace_label", "Furnace"))[:24], "boiler_label": str(CFG.get("boiler_label", "Boiler"))[:24],
         "station_enabled": bool(str(CFG.get("station_url", "")).strip()),
         "precip_unit": "in" if CFG.get("units", "imperial") == "imperial" else "mm"}
state["home"] = {"lat": CFG["lat"], "lon": CFG["lon"], "radar_zoom": CFG.get("radar_zoom", 7), "carto_key": CFG.get("carto_key", "")}

last_seen = time.time()
last_ok = time.time()


def _parse_hm(v):
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", str(v))
    if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
        return int(m.group(1)) * 60 + int(m.group(2))
    return None


# Quiet hours: the screen stays black from quiet_start to quiet_end (24 h "HH:MM", local time; may span midnight).
# Walking up to the sensor does not light it; a touch does, for sleep_after_seconds. "" for either key turns it off.
QUIET_START = _parse_hm(CFG.get("quiet_start", "23:30"))
QUIET_END = _parse_hm(CFG.get("quiet_end", "06:00"))
if (QUIET_START is None) != (QUIET_END is None) or QUIET_START == QUIET_END:
    if str(CFG.get("quiet_start", "x")).strip() or str(CFG.get("quiet_end", "x")).strip():
        print("quiet hours off: quiet_start and quiet_end must both be HH:MM and different (got %r, %r)"
              % (CFG.get("quiet_start"), CFG.get("quiet_end")))
    QUIET_START = QUIET_END = None


# wake_sensor: what lights the screen. "distance" (Modulino Distance, wake_distance_mm), "movement" (PIR on D14) or "both" (either one).
WAKE_SENSOR = str(CFG.get("wake_sensor", "distance")).strip().lower()
if WAKE_SENSOR not in ("distance", "movement", "both"):
    print("wake_sensor must be distance, movement or both (got %r); using distance" % CFG.get("wake_sensor"))
    WAKE_SENSOR = "distance"


def quiet_now():
    if QUIET_START is None:
        return False
    n = datetime.now()
    m = n.hour * 60 + n.minute
    return (QUIET_START <= m < QUIET_END) if QUIET_START < QUIET_END else (m >= QUIET_START or m < QUIET_END)


quiet_touch = 0.0


def wake():
    """Someone is near or touched the screen: restart the sleep timer."""
    global last_seen, quiet_touch
    last_seen = time.time()
    state["last_wake"] = last_seen
    if quiet_now():
        quiet_touch = last_seen
    return {"ok": True}


def sensor_loop():
    """Reads the Modulinos and sets state["awake"]. The host helper (host/screen_control.py)
    watches that flag and powers the monitor on or off."""
    global last_ok
    sensor_err = [False]
    wake_mm = CFG.get("wake_distance_mm", 1000)
    use_dist = WAKE_SENSOR in ("distance", "both")
    use_pir = WAKE_SENSOR in ("movement", "both")
    sleep_after = CFG.get("sleep_after_seconds", 120)
    while True:
        try:
            parts = Bridge.call("read_sensors").split(",")
            t, h, d = parts[:3]
            state["pir"] = int(parts[3]) if len(parts) > 3 else 0   # older sketch: no PIR field
            tc = float(t)  # the Modulino Thermo reports Celsius
            state["temp"] = tc * 9 / 5 + 32 if CFG.get("units", "imperial") == "imperial" else tc
            state["hum"], state["dist"] = float(h), int(d)
            last_ok = time.time()
            if not quiet_now() and ((use_dist and 0 < state["dist"] < wake_mm) or (use_pir and state["pir"])):
                wake()
            if sensor_err[0]:
                print("sensor recovered")
            sensor_err[0] = False
        except Exception as e:
            if not sensor_err[0]:  # log once per failure streak, not twice a second
                print("sensor error:", e)
            sensor_err[0] = True
        timer_awake = time.time() - last_seen < sleep_after
        sensor_dead = time.time() - last_ok > 30  # fail open: never go dark because the sensor is broken
        if quiet_now():                                # black all night; only a touch lights it, for sleep_after seconds
            state["awake"] = time.time() - quiet_touch < sleep_after
        else:
            state["awake"] = (not CFG.get("sleep_enabled", True)) or timer_awake or sensor_dead
        time.sleep(0.2)


def fetch_json(url):
    with urllib.request.urlopen(url, timeout=15) as r:
        return json.load(r)


# "boiler_history_file" in config.json can move the history somewhere else (absolute path, or relative to python/).
BOILER_HIST_FILE = os.path.join(HERE, str(CFG.get("boiler_history_file") or os.path.join("data", "boiler_history.json")))
boiler_hist = []                       # [[unix time, temperature in the display units], ...], oldest first
boiler_hist_lock = threading.Lock()


def boiler_hist_hours():
    return min(max(float(CFG.get("boiler_history_hours", 48)), 1), 168)


def boiler_hist_load():
    """Read the saved history (so a restart does not empty the graph) and drop what is too old."""
    try:
        with open(BOILER_HIST_FILE) as f:
            pts = json.load(f)
        cutoff = time.time() - boiler_hist_hours() * 3600
        with boiler_hist_lock:
            boiler_hist[:] = [[float(t), float(v)] for t, v in pts if t >= cutoff]
        print("boiler history: loaded %d points from %s" % (len(boiler_hist), BOILER_HIST_FILE))
    except FileNotFoundError:
        print("boiler history: no saved file yet (%s)" % BOILER_HIST_FILE)
    except Exception as e:
        print("boiler history not loaded:", e)


def boiler_hist_save(quiet=True):
    try:
        os.makedirs(os.path.dirname(BOILER_HIST_FILE), exist_ok=True)
        with boiler_hist_lock:
            data = list(boiler_hist)
        tmp = BOILER_HIST_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.replace(tmp, BOILER_HIST_FILE)      # whole file or nothing, even if the power fails mid-write
        if not quiet:
            print("boiler history: saved %d points to %s" % (len(data), BOILER_HIST_FILE))
    except Exception as e:
        print("boiler history not saved:", e)


_prev_handlers = {}


def _save_on_exit(signum=None, frame=None):
    """Reloading or stopping the app sends SIGTERM: write the history first so the last minutes are not lost."""
    boiler_hist_save(quiet=False)
    if CFG.get("furnace_url", "").strip():
        furnace_hist_save(quiet=False)
    prev = _prev_handlers.get(signum)
    if callable(prev):
        prev(signum, frame)
    elif signum is not None:
        raise SystemExit(0)


try:
    import atexit, signal
    atexit.register(_save_on_exit)
    for _sig in (signal.SIGTERM, signal.SIGINT):
        _prev_handlers[_sig] = signal.getsignal(_sig)
        signal.signal(_sig, _save_on_exit)
except Exception as _e:                      # not the main thread, or no signal support: periodic saves still work
    print("boiler history: no save-on-exit:", _e)


def boiler_hist_add(samples):
    """Add one graph point: the median of the (time, temperature) samples taken since the last point
    (a median, so one bad sample cannot pull the point off)."""
    now = sum(t for t, _ in samples) / len(samples)          # at the middle of the interval it covers
    temp = statistics.median(v for _, v in samples)
    with boiler_hist_lock:
        boiler_hist.append([round(now, 1), round(float(temp), 1)])
        cutoff = now - boiler_hist_hours() * 3600
        while boiler_hist and boiler_hist[0][0] < cutoff:
            boiler_hist.pop(0)


def boiler_history():
    with boiler_hist_lock:
        pts = list(boiler_hist)
    return {"points": pts, "hours": boiler_hist_hours(), "unit": "F" if CFG.get("units", "imperial") == "imperial" else "C",
            "label": state.get("boiler_label", "Boiler"), "low": bool((state.get("boiler") or {}).get("low")),
            "low_temp": float(CFG.get("boiler_low_temp", 0)), "every": max(10, int(CFG.get("boiler_history_seconds", 60)))}


# Furnace history: one record per "furnace_history_seconds": [unix time, heat s, cool s, fan s, idle s, conflict s],
# the seconds the monitor reported each mode during that interval. Saved like the boiler history.
FURNACE_HIST_FILE = os.path.join(HERE, str(CFG.get("furnace_history_file") or os.path.join("data", "furnace_history.json")))
furnace_hist = []
furnace_hist_lock = threading.Lock()
FURNACE_KEYS = ("heat", "cool", "fan", "idle", "conflict")


def furnace_hist_hours():
    return min(max(float(CFG.get("furnace_history_hours", 48)), 1), 168)


def furnace_hist_load():
    try:
        with open(FURNACE_HIST_FILE) as f:
            recs = json.load(f)
        cutoff = time.time() - furnace_hist_hours() * 3600
        with furnace_hist_lock:
            furnace_hist[:] = [[float(r[0])] + [float(v) for v in r[1:6]] for r in recs if r[0] >= cutoff]
        print("furnace history: loaded %d points from %s" % (len(furnace_hist), FURNACE_HIST_FILE))
    except FileNotFoundError:
        print("furnace history: no saved file yet (%s)" % FURNACE_HIST_FILE)
    except Exception as e:
        print("furnace history not loaded:", e)


def furnace_hist_save(quiet=True):
    try:
        os.makedirs(os.path.dirname(FURNACE_HIST_FILE), exist_ok=True)
        with furnace_hist_lock:
            data = list(furnace_hist)
        tmp = FURNACE_HIST_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.replace(tmp, FURNACE_HIST_FILE)
        if not quiet:
            print("furnace history: saved %d points to %s" % (len(data), FURNACE_HIST_FILE))
    except Exception as e:
        print("furnace history not saved:", e)


def furnace_hist_add(t, secs):
    """secs: seconds in each of FURNACE_KEYS during the interval that ends at t."""
    with furnace_hist_lock:
        furnace_hist.append([round(t, 1)] + [round(secs[k], 1) for k in FURNACE_KEYS])
        cutoff = t - furnace_hist_hours() * 3600
        while furnace_hist and furnace_hist[0][0] < cutoff:
            furnace_hist.pop(0)


def furnace_history():
    with furnace_hist_lock:
        pts = list(furnace_hist)
    return {"points": pts, "hours": furnace_hist_hours(), "every": max(10, int(CFG.get("furnace_history_seconds", 60))),
            "label": state.get("furnace_label", "Furnace"), "keys": list(FURNACE_KEYS)}


def boiler_loop():
    """Polls the ESP32 boiler sensor (esp32/boiler_sensor) at config "boiler_url" for the hot-water
    pipe temperature. Disabled when boiler_url is empty. One missed poll keeps the last value;
    after 60 s without a good reading the display shows "--" and the error."""
    url = CFG.get("boiler_url", "").strip()
    if not url:
        return
    every = CFG.get("boiler_poll_seconds", 10)
    imperial = CFG.get("units", "imperial") == "imperial"
    last_good_t = 0
    hist_every = max(10, int(CFG.get("boiler_history_seconds", 60)))   # one graph point per this many seconds
    last_saved = time.time()                                       # first periodic save one interval from now
    window = []                                                   # good readings since the last graph point
    boiler_hist_load()
    low_temp = float(CFG.get("boiler_low_temp", 0))                          # 0 = no low-temperature warning (the default)
    low_secs = float(CFG.get("boiler_low_minutes", 5)) * 60
    low_clear = low_temp + (3 if imperial else 2)             # back above this to clear the warning (no flicker)
    low_since = None                                          # when the water first went below low_temp
    low = False
    max_step = float(CFG.get("boiler_max_step", 20 if imperial else 11))    # 0 = off; display units per poll
    last_acc = None                                           # last accepted temperature
    rejects = 0                                               # consecutive jumps ignored
    state["boiler"] = {"temp": None, "ok": False, "updated": 0, "error": "waiting for sensor", "low": False}
    while True:
        try:
            d = fetch_json(url)
            if not d.get("ok"):
                raise RuntimeError(d.get("fault") or "sensor not ready")
            last_good_t = time.time()
            raw = d["temp_f"] if imperial else d["temp_c"]
            if max_step and last_acc is not None and abs(raw - last_acc) > max_step and rejects < 2:
                rejects += 1                                  # not physical for a pipe: wait to see if the next reading agrees
                print("boiler: ignored a jump from %.1f to %.1f (%d)" % (last_acc, raw, rejects))
                raw = last_acc
            else:
                rejects = 0
                last_acc = raw
            if low_temp:
                if raw < low_temp:
                    low_since = low_since or last_good_t
                    low = low or last_good_t - low_since >= low_secs
                else:
                    low_since = None
                    if raw >= low_clear:
                        low = False
            state["boiler"] = {"temp": raw, "ok": True, "updated": last_good_t, "error": None, "low": low}
            if window and last_good_t - window[0][0] >= hist_every:   # interval complete: save the mean of its readings
                boiler_hist_add(window)
                window = []
            window.append((last_good_t, state["boiler"]["temp"]))
            if last_good_t - last_saved >= 300:        # to disk every 5 minutes (flash wear), and on exit
                boiler_hist_save(quiet=False)
                last_saved = last_good_t
        except Exception as e:
            msg = "%s: %s" % (type(e).__name__, e)
            b = dict(state["boiler"])
            b["error"] = msg
            if time.time() - last_good_t > 60:
                b["ok"] = False
                b["low"] = False                                  # no reading, no warning (the block shows the error)
                low, low_since = False, None
                window = []                                       # sensor lost: do not average across the outage
            state["boiler"] = b
            print("boiler error:", msg)
        time.sleep(every)


FURNACE_MODES = {"heat": "Heating", "cool": "Cooling", "fan": "Fan only", "idle": "Idle", "conflict": "Heat+AC!"}


def furnace_loop():
    """Polls the furnace monitor ESP32 (esp32/furnace_monitor) at config "furnace_url" (http://<ip>/api/status)
    for what the heating and cooling system is doing now. Disabled when furnace_url is empty. One missed poll keeps
    the last value; after 60 s without a good reply the display says offline."""
    url = CFG.get("furnace_url", "").strip()
    if not url:
        return
    every = max(2, int(CFG.get("furnace_poll_seconds", 5)))
    hist_every = max(10, int(CFG.get("furnace_history_seconds", 60)))
    last_good_t = 0
    last_saved = time.time()
    secs = {k: 0.0 for k in FURNACE_KEYS}                  # seconds per mode since the last history record
    interval_start = 0.0
    prev_t = 0.0
    furnace_hist_load()
    state["furnace"] = {"mode": None, "text": "waiting", "ok": False, "updated": 0, "error": "waiting for monitor"}
    while True:
        try:
            d = fetch_json(url)
            mode = str(d.get("mode", ""))
            if not d.get("ok"):
                text = "Starting"                      # the monitor is still settling after power-up
            else:
                text = FURNACE_MODES.get(mode, mode[:16] or "?")
            now = time.time()
            if d.get("ok") and mode in secs:
                if not interval_start or now - prev_t > 3 * every + 10:    # first reading, or after an outage: new interval
                    secs = {k: 0.0 for k in FURNACE_KEYS}
                    interval_start = now
                else:
                    secs[mode] += now - prev_t                            # time since the last good reading, in this mode
                    if now - interval_start >= hist_every:
                        furnace_hist_add(now, secs)
                        secs = {k: 0.0 for k in FURNACE_KEYS}
                        interval_start = now
                prev_t = now
                if now - last_saved >= 300:
                    furnace_hist_save(quiet=False)
                    last_saved = now
            last_good_t = now
            state["furnace"] = {"mode": mode, "text": text, "ok": bool(d.get("ok")), "updated": now, "error": None}
        except Exception as e:
            msg = "%s: %s" % (type(e).__name__, e)
            f = dict(state["furnace"])
            f["error"] = msg
            if time.time() - last_good_t > 60:
                f.update(ok=False, mode=None, text="Offline")
            state["furnace"] = f
            print("furnace error:", msg)
        time.sleep(every)


STATION_UNITS = {"\u2109": "\u00b0F", "\u2103": "\u00b0C"}          # the station sends the one-character F and C symbols
# A reading is shown with an arrow once it changes by more than this much per hour (up or down), by units.
# Override or extend with "station_trend": {"MPH": 2, ...} in config.json.
STATION_TREND = {"\u00b0F": 1.0, "\u00b0C": 0.6, "%RH": 3.0, "MPH": 1.5, "Degrees": 15.0, "Volts": 0.1}
station = {"enabled": False, "ok": False, "rows": [], "updated": 0, "error": "waiting for station",
           "label": str(CFG.get("station_label", "Weather Station"))[:32]}


def station_text(v):
    """Station text can arrive with HTML entities in it (&#8457; or &deg;F, even double encoded); decode them
    to real characters here. The page escapes everything it shows, so decoded text is safe."""
    v = str(v if v is not None else "")
    for _ in range(3):
        d = html.unescape(v)
        if d == v:
            break
        v = d
    return v


def station_rows(data):
    """Turn the station's JSON list into display rows: name, reading, units, trend (up/down/flat/None).
    The station's "slope" is the fitted change per x unit, and x is minutes (config "station_slope_seconds"
    says how many seconds one x unit is; default 60). Channels without a slope (rain totals) get no arrow."""
    if isinstance(data, dict) and str(data.get("status", "")).lower() == "error":
        raise RuntimeError("station: " + str(data.get("message") or "unspecified error"))   # {"status":"error","message":"..."}
    if not isinstance(data, list):
        raise ValueError("station reply is not a list")
    per_h = 3600.0 / float(CFG.get("station_slope_seconds", 60))
    limits = dict(STATION_TREND)
    limits.update(CFG.get("station_trend", {}))
    rows = []
    for c in data:
        if not isinstance(c, dict) or "reading" not in c:
            continue
        u = station_text(c.get("units"))
        for sym, txt in STATION_UNITS.items():       # the one-character F and C symbols become degree sign + letter
            u = u.replace("\u00b0" + sym, sym).replace(sym + txt[-1], sym).replace(sym, txt)
        trend = None
        if isinstance(c.get("slope"), (int, float)):
            lim = limits.get(u)
            rate = c["slope"] * per_h
            trend = "flat" if not lim or abs(rate) < lim else ("up" if rate > 0 else "down")
        rows.append({"name": station_text(c.get("channelname", "?"))[:48], "reading": c["reading"], "units": str(u)[:12],
                     "trend": trend, "time": str(c.get("timestamp", ""))[:19]})
    if not rows:
        raise ValueError("station reply has no readings")
    return rows


def station_loop():
    """Polls the weather station's JSON API (config "station_url" and "station_key") and serves the rows
    to station.html through /api/station. The key is added to the request here and never sent to the page.
    Disabled when station_url is empty."""
    url = str(CFG.get("station_url", "")).strip()
    if not url:
        return
    key = str(CFG.get("station_key", ""))
    if url.split(":", 1)[0].lower() not in ("http", "https"):
        station.update(enabled=True, ok=False, error="station_url must start with http:// or https://")
        return
    headers = {"User-Agent": "kitchen-display", "Accept": "application/json"}
    if "{key}" in url:
        url = url.replace("{key}", urllib.parse.quote(key, safe=""))
    elif key and CFG.get("station_key_header"):
        headers[str(CFG["station_key_header"])] = key
    elif key:
        sep = "&" if "?" in url else "?"
        url += sep + urllib.parse.urlencode({CFG.get("station_key_param", "apikey"): key})
    # Self-signed certificate: "station_cafile" names the station's certificate (PEM) so it is trusted and
    # pinned; "station_insecure_tls": true skips certificate checking for this one connection instead.
    ctx = None
    if url.lower().startswith("https"):
        if CFG.get("station_insecure_tls"):
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        elif CFG.get("station_cafile"):
            ctx = ssl.create_default_context(cafile=os.path.join(HERE, CFG["station_cafile"]))
    every = max(10, int(CFG.get("station_poll_seconds", 60)))
    station["enabled"] = True
    while True:
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=15, context=ctx) as r:
                raw = r.read(1000000)
                info = "HTTP %s, %s, %d bytes" % (r.status, r.headers.get("Content-Type", "no content type"), len(raw))
            text = raw.decode("utf-8-sig", "replace")
            if CFG.get("station_debug"):               # "station_debug": true prints every reply
                print("station reply (%s): %s" % (info, text[:2000].replace(key, "***") if key else text[:2000]))
            try:
                data = json.loads(text)
            except ValueError as e:
                # Show what came back: an empty body, an HTML login or error page, a redirect target, etc.
                shown = text[:500].replace(key, "***") if key else text[:500]
                print("station reply is not JSON (%s): %r" % (info, shown))
                raise ValueError("reply is not JSON (%s): %s" % (info, shown[:60] or "empty body"))
            rows = station_rows(data)
            station.update(ok=True, rows=rows, updated=time.time(), error=None)
        except Exception as e:
            msg = ("%s: %s" % (type(e).__name__, e))
            if isinstance(e, urllib.error.HTTPError):    # an error status may still carry the station's JSON message
                try:
                    d = json.loads(e.read(4096))
                    if isinstance(d, dict) and d.get("message"):
                        msg = "station: %s (HTTP %s)" % (d["message"], e.code)
                except Exception:
                    pass
            if key:
                msg = msg.replace(key, "***").replace(urllib.parse.quote(key, safe=""), "***")
            station.update(ok=False, error=msg[:120])
            print("station error:", msg)
        time.sleep(every)


def retry_delay(fails, cap):
    """Seconds to wait after the nth failure in a row: 15, 30, 60 ... never more than cap.
    The first retries are quick because the usual cause is the network not being up yet at boot."""
    return min(15 * 2 ** (fails - 1), cap)


weather_refresh = threading.Event()  # set by /api/refresh_weather to query OpenWeather right now


def weather_loop():
    wait, fails = 600, 0
    while True:
        try:
            q = urllib.parse.urlencode({"lat": CFG["lat"], "lon": CFG["lon"],
                                        "units": CFG["units"], "appid": CFG["openweather_key"]})
            base = "https://api.openweathermap.org/data/2.5/"
            cur = fetch_json(base + "weather?" + q)
            fc = fetch_json(base + "forecast?" + q)  # 3-hourly, 5 days
            state["weather"] = {"temp": cur["main"]["temp"], "feels": cur["main"]["feels_like"],
                                "desc": cur["weather"][0]["description"],
                                "icon": cur["weather"][0]["icon"], "hum": cur["main"]["humidity"],
                                "wind": cur["wind"]["speed"]}
            city = fc.get("city") or {}
            days = {}
            # bucket days in the forecast location's own timezone, not the Q's system zone
            tzoff = int(city.get("timezone", 0))
            loc = timezone(timedelta(seconds=tzoff))
            state["wx_tzoff"] = tzoff
            # OpenWeather reports rain and snow in millimetres whatever "units" is; use inches for imperial
            mm = 1 / 25.4 if state["precip_unit"] == "in" else 1.0
            for it in fc["list"]:
                t = datetime.fromtimestamp(it["dt"], loc).replace(tzinfo=None)  # local wall time
                d = t.date().isoformat()
                x = days.setdefault(d, {"date": d, "hi": -999, "lo": 999, "icon": None, "hours": []})
                x["hi"] = max(x["hi"], it["main"]["temp_max"])
                x["lo"] = min(x["lo"], it["main"]["temp_min"])
                if "12:00" in it["dt_txt"] or x["icon"] is None:
                    x["icon"] = it["weather"][0]["icon"]
                x["hours"].append({"time": t.isoformat(timespec="minutes"), "temp": it["main"]["temp"],
                                   "feels": it["main"]["feels_like"], "icon": it["weather"][0]["icon"],
                                   "desc": it["weather"][0]["description"], "pop": it.get("pop", 0),
                                   "wind": it["wind"]["speed"], "gust": it["wind"].get("gust"),
                                   "hum": it["main"]["humidity"], "clouds": it.get("clouds", {}).get("all"),
                                   "rain": round((it.get("rain") or {}).get("3h", 0) * mm, 3),
                                   "snow": round((it.get("snow") or {}).get("3h", 0) * mm, 3)})
            out = list(days.values())[:5]
            for k, x in enumerate(out):  # day summary for the detail page
                h = x["hours"]
                x["pop"] = max(i["pop"] for i in h)
                x["rain"] = round(sum(i["rain"] for i in h), 3)
                x["snow"] = round(sum(i["snow"] for i in h), 3)
                x["wind"] = max(i["wind"] for i in h)
                x["hum"] = sum(i["hum"] for i in h) / len(h)
                # the forecast feed gives one sunrise/sunset; later days are shifted by whole days
                x["sunrise"] = city.get("sunrise") and city["sunrise"] + 86400 * k
                x["sunset"] = city.get("sunset") and city["sunset"] + 86400 * k
                x["desc"] = max(h, key=lambda i: 1 if "12:00" in i["time"] else 0)["desc"]
            state["forecast"] = out
            state["weather_status"] = {"updated": time.time(), "error": None, "last_ok": time.time()}
            wait, fails = CFG.get("weather_refresh_seconds", 600), 0
        except Exception as e:
            print("weather error:", e)
            old = state.get("weather_status") or {}
            state["weather_status"] = {"updated": time.time(), "error": str(e)[:80], "last_ok": old.get("last_ok")}
            fails += 1  # e.g. no network yet at boot: try again soon
            wait = retry_delay(fails, CFG.get("weather_retry_seconds", 60))
        weather_refresh.wait(wait)
        weather_refresh.clear()


calendar_refresh = threading.Event()  # set by /api/refresh to reload the calendar right now


def calendar_sources():
    """config.json: "calendar_urls": ["url", ...] or [{"name": "Family", "url": "..."}, ...].
    The older single "calendar_url" still works."""
    urls = CFG.get("calendar_urls") or ([CFG["calendar_url"]] if CFG.get("calendar_url") else [])
    out = []
    for i, u in enumerate(urls):
        if isinstance(u, str):
            u = {"name": "Calendar %d" % (i + 1), "url": u}
        out.append(u)
    return out


def month_shift(d, n):
    """First day of the month n months from d's month."""
    i = d.year * 12 + d.month - 1 + n
    return date(i // 12, i % 12 + 1, 1)


def calendar_window():
    """Events are loaded from calendar_months_back months before this month (default 2) up to
    calendar_months_ahead months after it (default 6); the screen cannot page beyond that."""
    t = date.today()
    return (month_shift(t, -CFG.get("calendar_months_back", 2)),
            month_shift(t, CFG.get("calendar_months_ahead", 6) + 1))


def load_one_calendar(url):
    url = url.replace("webcal://", "https://")
    req = urllib.request.Request(url, headers={"User-Agent": "kitchen-display", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=30) as r:
        cal = icalendar.Calendar.from_ical(r.read())
    start, end = calendar_window()
    out = []
    for ev in recurring_ical_events.of(cal).between(start, end):
        s, e = ev["DTSTART"].dt, ev["DTEND"].dt if "DTEND" in ev else ev["DTSTART"].dt
        allday = not isinstance(s, datetime)
        out.append({"title": str(ev.get("SUMMARY", "")), "allday": allday,
                    "start": s.isoformat(), "end": e.isoformat()})
    return out


last_good = {}  # url -> events from its last successful load


def load_calendar():
    """Loads every configured calendar. One failing calendar keeps its old events and reports
    an error, but does not hide the others. Raises only if every calendar fails."""
    sources = calendar_sources()
    if not sources:
        raise ValueError("no calendar_urls in config.json")
    errors = []
    for src in sources:
        try:
            last_good[src["url"]] = load_one_calendar(src["url"])
        except Exception as e:
            errors.append("%s: %s: %s" % (src["name"], type(e).__name__, e))
    events = []
    for src in sources:
        events += last_good.get(src["url"], [])
    if len(errors) == len(sources):
        raise RuntimeError("; ".join(errors))
    return events, "; ".join(errors) or None


def calendar_loop():
    fails = 0
    while True:
        try:
            events, err = load_calendar()
            state["events"] = events
            a, b = calendar_window()
            state["calendar"] = {"updated": time.time(), "error": err, "count": len(events),
                                 "from": a.isoformat(), "to": b.isoformat()}
            if err:
                print("calendar error:", err)
            if err:   # at least one calendar failed: retry soon (its old events are kept)
                fails += 1
                wait = retry_delay(fails, CFG.get("calendar_retry_seconds", 60))
            else:
                fails, wait = 0, CFG.get("calendar_refresh_seconds", 120)
        except Exception as e:
            msg = "%s: %s" % (type(e).__name__, e)
            print("calendar error:", msg)
            old = state.get("calendar") or {}
            state["calendar"] = {"updated": old.get("updated", 0), "error": msg,
                                 "count": len(state["events"]), "from": old.get("from"), "to": old.get("to")}
            fails += 1  # retry failures quickly
            wait = retry_delay(fails, CFG.get("calendar_retry_seconds", 60))
        calendar_refresh.wait(wait)
        calendar_refresh.clear()


TLE_URL = "https://celestrak.org/NORAD/elements/gp.php?CATNR=25544&FORMAT=tle"
COMPASS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
           "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
sf_loader = Loader(os.path.join(HERE, "data"))  # caches the TLE and de421.bsp


def compass(az):
    return COMPASS[int((az + 11.25) // 22.5) % 16]


def compute_passes(sat, ts, eph, home, days=10, count=3):
    """Passes above 10 degrees that are visible: ISS sunlit, sky dark (sun below -6 deg)."""
    t0 = ts.now()
    t1 = ts.from_datetime(t0.utc_datetime() + timedelta(days=days))
    times, events = sat.find_events(home, t0, t1, altitude_degrees=10.0)
    observer = eph["earth"] + home
    passes, cur = [], {}
    for t, ev in zip(times, events):
        alt, az, _ = (sat - home).at(t).altaz()
        iso = t.utc_datetime().astimezone().isoformat()
        if ev == 0:
            cur = {"start": iso, "from": compass(az.degrees)}
        elif ev == 1 and cur:
            sun_alt = observer.at(t).observe(eph["sun"]).apparent().altaz()[0].degrees
            cur["max_el"] = round(alt.degrees)
            cur["visible"] = bool(sat.at(t).is_sunlit(eph)) and bool(sun_alt < -6)
        elif ev == 2 and cur:
            cur["end"], cur["to"] = iso, compass(az.degrees)
            if cur.get("visible"):
                passes.append(cur)
            cur = {}
    return passes[:count]


def pass_loop():
    home = wgs84.latlon(CFG["lat"], CFG["lon"])
    ts = sf_loader.timescale()
    eph = None
    while True:
        try:
            if eph is None:
                eph = sf_loader("de421.bsp")  # ~17 MB, downloaded once
            path = os.path.join(HERE, "data", "iss.tle")
            stale = not os.path.exists(path) or time.time() - os.path.getmtime(path) > 86400
            sat = sf_loader.tle_file(TLE_URL, reload=stale, filename="iss.tle")[0]
            state["passes"] = compute_passes(sat, ts, eph, home)
            time.sleep(3600)
        except Exception as e:
            print("pass error:", e)
            time.sleep(600)


def fetch_json_ua(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": "kitchen-display"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def iso_to_epoch(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def ago_text(t):
    m = int((time.time() - t) / 60)
    return "%d min ago" % m if m < 90 else "%d h ago" % (m // 60) if m < 2880 else "%d days ago" % (m // 1440)


def when(t):
    return datetime.fromtimestamp(t).strftime("%a %b %d, %I:%M %p").replace(" 0", " ") + " (" + ago_text(t) + ")"


def http_only(u):
    return u if isinstance(u, str) and u.startswith(("http://", "https://")) else None


def src_usgs():  # earthquakes M4.5+, past 24 h
    d = fetch_json_ua("https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_day.geojson")
    out = []
    for f in d["features"]:
        p = f["properties"]
        lon, lat, *rest = f["geometry"]["coordinates"]
        m = p.get("mag") or 0
        t = (p.get("time") or 0) / 1000
        details = [["Magnitude", "%s %s" % (m, p.get("magType") or "")],
                   ["Location", p.get("place") or ""], ["Time", when(t)]]
        if rest:
            details.append(["Depth", "%.0f km" % rest[0]])
        if p.get("tsunami"):
            details.append(["Tsunami", "Tsunami information issued"])
        if p.get("felt"):
            details.append(["Felt reports", str(p["felt"])])
        if p.get("alert"):
            details.append(["PAGER alert", str(p["alert"]).title()])
        links = [{"label": "USGS event page", "url": http_only(p.get("url"))}]
        out.append({"type": "quake", "title": p.get("title", "Earthquake"), "lat": lat, "lon": lon, "time": t,
                    "sev": 3 if m >= 6.5 else 2 if m >= 5.5 else 1, "details": details,
                    "links": [l for l in links if l["url"]], "source": "USGS"})
    return out


def src_eonet():  # NASA EONET open natural events (wildfire, storm, volcano, flood...)
    d = fetch_json_ua("https://eonet.gsfc.nasa.gov/api/v3/events?status=open&days=7")
    out = []
    for ev in d["events"]:
        pts = [g for g in ev["geometry"] if g.get("type") == "Point"]
        if not pts:
            continue
        g = pts[-1]
        cat = ev["categories"][0]
        typ = {"wildfires": "fire", "severeStorms": "storm", "volcanoes": "volcano",
               "floods": "flood"}.get(cat["id"], "other")
        t = iso_to_epoch(g["date"])
        details = [["Category", cat.get("title", "")], ["Last update", when(t)]]
        if g.get("magnitudeValue") is not None:
            details.append(["Magnitude", "%s %s" % (g["magnitudeValue"], g.get("magnitudeUnit") or "")])
        if ev.get("description"):
            details.append(["About", ev["description"]])
        links = [{"label": "Source: " + str(sr.get("id", "link")), "url": http_only(sr.get("url"))}
                 for sr in ev.get("sources", [])[:3]]
        out.append({"type": typ, "title": ev["title"], "lat": g["coordinates"][1], "lon": g["coordinates"][0],
                    "time": t, "sev": 1, "details": details, "links": [l for l in links if l["url"]],
                    "source": "NASA EONET"})
    return out


def src_gdacs():  # current disaster alerts with Green/Orange/Red levels (quakes skipped: USGS covers them)
    d = fetch_json_ua("https://www.gdacs.org/gdacsapi/api/Events/geteventlist/latest")
    names = {"TC": "Tropical cyclone", "FL": "Flood", "VO": "Volcano", "WF": "Wildfire", "DR": "Drought"}
    out = []
    for f in d["features"]:
        p = f["properties"]
        if f["geometry"]["type"] != "Point" or p.get("eventtype") == "EQ":
            continue
        if str(p.get("iscurrent", "true")).lower() != "true":
            continue
        typ = {"TC": "storm", "FL": "flood", "VO": "volcano", "WF": "fire"}.get(p.get("eventtype"), "other")
        sev = {"Red": 3, "Orange": 2}.get(p.get("alertlevel"), 1)
        lon, lat = f["geometry"]["coordinates"][:2]
        t = iso_to_epoch(p["fromdate"]) if p.get("fromdate") else 0
        details = [["Type", names.get(p.get("eventtype"), p.get("eventtype") or "")],
                   ["Alert level", p.get("alertlevel") or ""]]
        if p.get("country"):
            details.append(["Country", str(p["country"])])
        sd = p.get("severitydata")
        if isinstance(sd, dict) and sd.get("severitytext"):
            details.append(["Severity", sd["severitytext"]])
        if p.get("description") and p.get("description") != p.get("name"):
            details.append(["About", p["description"]])
        if t:
            details.append(["Started", when(t)])
        u = p.get("url")
        report = http_only(u.get("report")) if isinstance(u, dict) else http_only(u)
        out.append({"type": typ, "title": p.get("name") or p.get("eventname") or "Disaster alert",
                    "lat": lat, "lon": lon, "time": t, "sev": sev, "details": details,
                    "links": [{"label": "GDACS report", "url": report}] if report else [], "source": "GDACS"})
    return out


def fetch_bytes(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": "kitchen-display"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


CAMEO = {"18": "Assault", "19": "Armed fight", "20": "Mass violence"}
gdelt_cache = {}  # export file name -> {(lat, lon): {"n", "place", "kinds", "urls"}}


def gdelt_file(url):
    """Aggregate one 15-minute GDELT 2.0 events file: violent events (CAMEO root 18/19/20) by place."""
    z = zipfile.ZipFile(io.BytesIO(fetch_bytes(url)))
    agg = {}
    with z.open(z.namelist()[0]) as fh:
        for row in csv.reader(io.TextIOWrapper(fh, encoding="utf-8", errors="replace"), delimiter="\t"):
            if len(row) < 58 or row[28] not in CAMEO:
                continue
            if row[51] not in ("2", "3", "4", "5"):  # skip country-level (centroid) locations
                continue
            try:
                key = (round(float(row[56]), 2), round(float(row[57]), 2))
                n = int(row[31] or 1)
            except ValueError:
                continue
            e = agg.setdefault(key, {"n": 0, "place": row[52], "kinds": {}, "urls": []})
            e["n"] += n
            e["kinds"][CAMEO[row[28]]] = e["kinds"].get(CAMEO[row[28]], 0) + n
            if len(row) > 60 and http_only(row[60]) and len(e["urls"]) < 3 and row[60] not in e["urls"]:
                e["urls"].append(row[60])
    return agg


def src_gdelt():  # violent-event news from GDELT 2.0 event files, last ~2 hours
    latest = fetch_bytes("http://data.gdeltproject.org/gdeltv2/lastupdate.txt").decode().split("\n")[0].split()[-1]
    m = re.search(r"(.*/)(\d{14})\.export\.CSV\.zip", latest)
    if not m:
        raise ValueError("unexpected lastupdate.txt: " + latest)
    base, stamp = m.group(1), datetime.strptime(m.group(2), "%Y%m%d%H%M%S")
    names = [(stamp - timedelta(minutes=15 * i)).strftime("%Y%m%d%H%M%S") for i in range(8)]
    for nm in names:
        if nm not in gdelt_cache:
            try:
                gdelt_cache[nm] = gdelt_file("%s%s.export.CSV.zip" % (base, nm))
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise
    for nm in list(gdelt_cache):
        if nm not in names:
            del gdelt_cache[nm]
    total = {}
    for agg in gdelt_cache.values():
        for key, e in agg.items():
            t = total.setdefault(key, {"n": 0, "place": e["place"], "kinds": {}, "urls": []})
            t["n"] += e["n"]
            for k, v in e["kinds"].items():
                t["kinds"][k] = t["kinds"].get(k, 0) + v
            for u in e["urls"]:
                if len(t["urls"]) < 3 and u not in t["urls"]:
                    t["urls"].append(u)
    when_t = stamp.replace(tzinfo=timezone.utc).timestamp()
    out = []
    for key, e in sorted(total.items(), key=lambda kv: -kv[1]["n"])[:300]:
        kinds = ", ".join("%s (%d)" % kv for kv in sorted(e["kinds"].items(), key=lambda kv: -kv[1]))
        out.append({"type": "conflict", "title": "%s (%d reports)" % (e["place"], e["n"]), "lat": key[0], "lon": key[1],
                    "time": when_t, "sev": 2 if e["n"] >= 50 else 1,
                    "details": [["Place", e["place"]], ["News mentions", str(e["n"])],
                                ["Event types", kinds], ["Window", "Last 2 hours, latest data " + when(when_t)],
                                ["Note", "Automated news analysis (GDELT): unverified reports, not confirmed incidents"]],
                    "links": [{"label": "News article %d" % (i + 1), "url": u} for i, u in enumerate(e["urls"])],
                    "source": "GDELT"})
    return out


alert_store, alert_errors = {}, {}


# Links to these hosts are not offered (config "blocked_link_hosts"; subdomains count): the site refuses access.
BLOCKED_LINK_HOSTS = CFG.get("blocked_link_hosts", ["metoc.navy.mil"])


def clean_links(x):
    keep = [l for l in x.get("links", []) if not linkcheck.blocked(l.get("url", ""), BLOCKED_LINK_HOSTS)]
    return x if len(keep) == len(x.get("links", [])) else dict(x, links=keep)


def publish_alerts():
    state["alerts"] = {"updated": time.time(),
                       "items": [clean_links(x) for v in list(alert_store.values()) for x in v],
                       "sources": sorted(alert_store), "errors": dict(alert_errors)}


def run_source(name, fn):
    """Each feed runs in its own thread so a slow or failing one never blocks the others."""
    while True:
        try:
            alert_store[name] = fn()
            alert_errors.pop(name, None)
        except Exception as e:
            alert_errors[name] = "%s: %s" % (type(e).__name__, e)
            print("alert feed %s failed: %s" % (name, alert_errors[name]))
        publish_alerts()
        time.sleep(120 if name in alert_errors else 600)  # retry failures sooner


def start_alerts():
    publish_alerts()  # page leaves "Loading" immediately, even if every feed fails
    for name, fn in (("USGS", src_usgs), ("NASA EONET", src_eonet), ("GDACS", src_gdacs), ("GDELT", src_gdelt)):
        threading.Thread(target=run_source, args=(name, fn), daemon=True).start()


HOLIDAY_NAMES = {"Washington's Birthday": "Presidents' Day",
                 "Juneteenth National Independence Day": "Juneteenth",
                 "Martin Luther King Jr. Day": "MLK Day"}


def holiday_loop():
    """US holidays computed offline with the 'holidays' package (no network, no key)."""
    while True:
        try:
            cats = ("public", "unofficial") if CFG.get("popular_holidays", True) else ("public",)
            y = date.today().year
            h = holidays.US(years=[y - 1, y, y + 1], categories=cats)
            state["holidays"] = [{"date": d.isoformat(), "title": HOLIDAY_NAMES.get(n, n)}
                                 for d, n in sorted(h.items())]
        except Exception as e:
            print("holiday error:", e)
        time.sleep(86400)


# Today in history: Wikipedia's "On this day" feed (Wikimedia, free, no key), fetched once per day and cached in python/data.
HISTORY_FILE = os.path.join(HERE, str(CFG.get("history_file") or os.path.join("data", "history.json")))
HISTORY_URL = str(CFG.get("history_url") or "https://api.wikimedia.org/feed/v1/wikipedia/en/onthisday/selected/{mm}/{dd}")


def history_clean(items, limit=12):
    out = []
    for it in items or []:
        try:
            text = re.sub(r"\s+", " ", str(it.get("text", ""))).strip()
            if text:
                out.append({"year": int(it["year"]), "text": text[:400]})
        except Exception:
            continue
    out.sort(key=lambda x: x["year"])
    return out[:max(1, min(int(CFG.get("history_max_items", limit)), 30))]


def history_set(day, items):
    state["history"] = {"date": day.isoformat(), "label": day.strftime("%B ") + str(day.day), "items": items} if items else None


def history_loop():
    if not CFG.get("history_enabled", True):
        return
    cached = None
    try:
        with open(HISTORY_FILE) as f:
            cached = json.load(f)
    except Exception:
        pass
    while True:
        today = date.today()
        if cached and cached.get("date") == today.isoformat() and cached.get("items"):
            history_set(today, cached["items"])        # already have today's list
            wait = 3600
        else:
            history_set(today, [])                     # an old day's list is never shown as today's
            try:
                data = fetch_json_ua(HISTORY_URL.format(mm="%02d" % today.month, dd="%02d" % today.day), timeout=20)
                items = history_clean(data.get("selected") or data.get("events"))
                if not items:
                    raise ValueError("no entries in the feed")
                cached = {"date": today.isoformat(), "items": items}
                os.makedirs(os.path.dirname(HISTORY_FILE), exist_ok=True)
                tmp = HISTORY_FILE + ".tmp"
                with open(tmp, "w") as f:
                    json.dump(cached, f)
                os.replace(tmp, HISTORY_FILE)
                history_set(today, items)
                print("history: %d entries for %s" % (len(items), today.isoformat()))
                wait = 3600
            except Exception as e:
                print("history error:", e)
                wait = 600
        time.sleep(wait)



# Satellite tracking (satellites.py): amateur-radio satellites from satellites.json, TLEs from CelesTrak.
import satellites
sat_tracker = satellites.Tracker(os.path.join(HERE, "data"), CFG["lat"], CFG["lon"], sf_loader.timescale(),
                                 min_el=CFG.get("sat_min_elevation", 10))


def sat_handler(sid):
    def handler():
        return sat_tracker.info(sid)
    return handler


# WebUI brick: serves the pages in ../assets (index.html, lcars.html, satellite.html, weather.html, threats.html)
# on port 7000 and exposes the JSON the pages poll.
ui = WebUI()
def slim_state():
    """What the pages poll every 2 s. The alert list (hundreds of KB once the feeds load) is left out;
    only threats.html needs it and fetches /api/alerts."""
    return {k: v for k, v in state.items() if k != "alerts"}


def alerts_state():
    return {"alerts": state.get("alerts"), "home": state.get("home")}


ui.expose_api("GET", "/api/state", slim_state)
ui.expose_api("GET", "/api/alerts", alerts_state)


IMAGE_DIR = os.path.join(os.path.dirname(HERE), "assets", "images")
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".avif", ".svg")
_img_cache = [0.0, []]


def image_files():
    """Picture files in assets/images (names only, sorted, re-read at most every 5 s)."""
    now = time.time()
    if now - _img_cache[0] > 5:
        try:
            names = [n for n in os.listdir(IMAGE_DIR)
                     if not n.startswith(".") and n.lower().endswith(IMAGE_EXTS)
                     and os.path.isfile(os.path.join(IMAGE_DIR, n))]
        except OSError:
            names = []
        _img_cache[:] = [now, sorted(names, key=str.lower)]
    return _img_cache[1]


def effective_sleep_mode():
    """"images" with no picture files falls back to "blank"."""
    mode = state["sleep_mode"]
    if quiet_now() and mode == "images":
        return "blank"                                  # no pictures glowing at night
    return "blank" if mode == "images" and not image_files() else mode


def image_seconds():
    try:
        return min(3600.0, max(2.0, float(CFG.get("image_seconds", 15))))
    except (TypeError, ValueError):
        return 15.0


def awake_status():
    """Small and fast: polled twice a second by assets/blank.js for the black-screen sleep."""
    return {"awake": state["awake"], "sleep_mode": effective_sleep_mode(),
            "local_time": datetime.now().strftime("%a %H:%M %Z"), "dist": state["dist"], "pir": state["pir"], "wake_sensor": WAKE_SENSOR, "wake_mm": CFG.get("wake_distance_mm", 1000), "quiet": quiet_now(),
            "since_wake": round(time.time() - last_seen, 1), "sensor_age": round(time.time() - last_ok, 1),
            "image_seconds": image_seconds(),
            "blank_hosts": CFG.get("blank_hosts", ["localhost", "127.0.0.1", "[::1]"]),
            "theme": CFG.get("theme", "trek")}


def image_list():
    """The slideshow pictures, fetched by assets/blank.js when the sleep slideshow starts."""
    return {"images": image_files()}


ui.expose_api("GET", "/api/awake", awake_status)
ui.expose_api("GET", "/api/images", image_list)

def link_info(u: str = ""):
    """Can this page be shown inside the app, and a QR code for it (assets/article.html)."""
    info = linkcheck.check(u)
    try:
        info["qr"] = linkcheck.qr_svg(u) if u.startswith(("http://", "https://")) else ""
    except Exception as e:
        info["qr"] = ""
        print("qr error:", e)
    return info


ui.expose_api("GET", "/api/linkinfo", link_info)


def refresh_calendar():
    calendar_refresh.set()
    return {"ok": True}


def refresh_weather():
    weather_refresh.set()
    return {"ok": True}


ui.expose_api("GET", "/api/station", lambda: station)
ui.expose_api("GET", "/api/boiler_history", boiler_history)
ui.expose_api("GET", "/api/furnace_history", furnace_history)
ui.expose_api("GET", "/api/refresh", refresh_calendar)
ui.expose_api("GET", "/api/refresh_weather", refresh_weather)
ui.expose_api("GET", "/api/wake", wake)
ui.expose_api("GET", "/api/satellites", sat_tracker.catalog_json)
for _e in sat_tracker.catalog:
    ui.expose_api("GET", "/api/sat/" + _e["id"], sat_handler(_e["id"]))


for fn in (sensor_loop, boiler_loop, furnace_loop, station_loop, weather_loop, calendar_loop, pass_loop, start_alerts, holiday_loop, history_loop,
           sat_tracker.tle_loop):
    threading.Thread(target=fn, daemon=True).start()


def loop():
    time.sleep(1)


App.run(user_loop=loop)
