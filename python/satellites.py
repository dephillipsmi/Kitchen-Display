"""Amateur-radio satellite tracking for the kitchen display.

- python/satellites.json is the list of satellites (name, NORAD id, uplink/downlink/mode rows).
  It is built from the AMSAT amateur satellite index data (github.com/palewire/amateur-satellite-database,
  file amsat-active-frequencies.json). Rebuild it any time with:  python3 satellites.py --update
- Orbital elements (TLEs) come from CelesTrak and are refreshed every few hours.
- Tracker.info(id) gives the live position, look angles from home, ground track and next passes.
"""
import json
import os
import re
import sys
import threading
import time
import urllib.request
from datetime import timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
CATALOG = os.path.join(HERE, "satellites.json")
AMSAT_URL = ("https://raw.githubusercontent.com/palewire/amateur-satellite-database/main/data/"
             "amsat-active-frequencies.json")
CELESTRAK = "https://celestrak.org/NORAD/elements/gp.php?%s&FORMAT=tle"
TLE_GROUPS = ("GROUP=stations", "GROUP=amateur")
COMPASS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
           "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
ISS_NORAD = "25544"


def compass(az):
    return COMPASS[int((az + 11.25) // 22.5) % 16]


# ---------------------------------------------------------------- catalog
def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def build_catalog(rows):
    """AMSAT 'active' rows -> one entry per satellite name.
    Kept: rows with BOTH an uplink and a downlink frequency, plus every ISS row (the ISS SSTV
    downlink has no uplink). Rows whose id is not a real NORAD number (new launches that only
    have a provisional id such as A1101) are skipped because they cannot be tracked yet."""
    out, skipped = {}, []
    for r in rows:
        name, norad = r["name"].strip(), str(r["norad_id"] or "").strip()
        is_iss = norad == ISS_NORAD
        if not is_iss and not (r.get("uplink") and r.get("downlink")):
            continue
        if not norad.isdigit():
            skipped.append(name)
            continue
        e = out.setdefault(name, {"id": slug(name), "name": name, "norad": int(norad), "entries": []})
        e["entries"].append({k: (r.get(k) or "").strip() or None
                             for k in ("uplink", "downlink", "beacon", "mode", "callsign")})
    cat = sorted(out.values(), key=lambda e: (e["norad"] != int(ISS_NORAD), e["name"].lower()))
    by_norad = {}
    for e in cat:
        by_norad.setdefault(e["norad"], []).append(e["name"])
    for e in cat:
        e["also"] = [n for n in by_norad[e["norad"]] if n != e["name"]]
    return cat, skipped


def update_catalog():
    with urllib.request.urlopen(AMSAT_URL, timeout=60) as r:
        rows = json.load(r)
    cat, skipped = build_catalog(rows)
    with open(CATALOG, "w") as f:
        json.dump({"source": AMSAT_URL, "built": time.strftime("%Y-%m-%d"), "satellites": cat}, f, indent=1)
    print("wrote %d satellites to %s" % (len(cat), CATALOG))
    if skipped:
        print("skipped (no NORAD number yet):", ", ".join(skipped))


# ---------------------------------------------------------------- TLEs
def parse_tles(text):
    out, lines = {}, [l.rstrip() for l in text.splitlines() if l.strip()]
    for i, l in enumerate(lines):
        if l.startswith("1 ") and i + 1 < len(lines) and lines[i + 1].startswith("2 "):
            try:
                n = int(l[2:7])
            except ValueError:
                continue
            name = lines[i - 1].strip() if i and not lines[i - 1].startswith(("1 ", "2 ")) else str(n)
            out[n] = (name, l, lines[i + 1])
    return out


def http_text(url):
    req = urllib.request.Request(url, headers={"User-Agent": "kitchen-display"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


class Tracker:
    def __init__(self, data_dir, lat, lon, ts, min_el=10.0, catalog_path=CATALOG):
        from skyfield.api import wgs84
        self.ts, self.min_el = ts, min_el
        self.home = wgs84.latlon(lat, lon)
        self.lat, self.lon = lat, lon
        self.cache_path = os.path.join(data_dir, "sat_tles.txt")
        with open(catalog_path) as f:
            self.catalog = json.load(f)["satellites"]
        self.by_id = {e["id"]: e for e in self.catalog}
        self.tles, self.tle_time = {}, 0
        self.sats, self.passes = {}, {}      # EarthSatellite and pass cache per NORAD number
        self.lock = threading.Lock()
        self.error = None
        os.makedirs(data_dir, exist_ok=True)
        if os.path.exists(self.cache_path):
            self.tles = parse_tles(open(self.cache_path).read())
            self.tle_time = os.path.getmtime(self.cache_path)

    # -- orbital data refresh (background thread)
    def tle_loop(self, every_hours=8):
        while True:
            try:
                self.refresh_tles()
                time.sleep(every_hours * 3600)
            except Exception as e:
                self.error = "%s: %s" % (type(e).__name__, e)
                print("satellite TLE error:", self.error)
                time.sleep(1800)

    def refresh_tles(self):
        if self.tles and time.time() - self.tle_time < 4 * 3600:
            return
        got = {}
        for g in TLE_GROUPS:
            try:
                got.update(parse_tles(http_text(CELESTRAK % g)))
            except Exception as e:
                print("satellite TLE group %s failed: %s" % (g, e))
        wanted = {e["norad"] for e in self.catalog}
        for n in sorted(wanted - set(got)):      # not in either group: ask for it by number
            try:
                got.update(parse_tles(http_text(CELESTRAK % ("CATNR=%d" % n))))
            except Exception:
                pass
            time.sleep(1)
        if not got:
            raise RuntimeError("no orbital data downloaded")
        merged = dict(self.tles)
        merged.update(got)
        with self.lock:
            self.tles, self.tle_time, self.error = merged, time.time(), None
            self.sats.clear()
            self.passes.clear()
        with open(self.cache_path, "w") as f:
            for n, (name, l1, l2) in merged.items():
                f.write("%s\n%s\n%s\n" % (name, l1, l2))
        print("satellite TLEs updated: %d of %d wanted" % (len(wanted & set(merged)), len(wanted)))

    # -- data for the pages
    def catalog_json(self):
        return {"satellites": [{k: e[k] for k in ("id", "name", "norad", "also", "entries")}
                               for e in self.catalog],
                "have_tles": len(self.tles), "tle_age_hours": self.tle_age_hours()}

    def tle_age_hours(self):
        return round((time.time() - self.tle_time) / 3600, 1) if self.tle_time else None

    def _sat(self, norad):
        from skyfield.api import EarthSatellite
        s = self.sats.get(norad)
        if s is None and norad in self.tles:
            name, l1, l2 = self.tles[norad]
            s = self.sats[norad] = EarthSatellite(l1, l2, name, self.ts)
        return s

    def info(self, sid):
        e = self.by_id.get(sid)
        if not e:
            return {"error": "unknown satellite"}
        out = {"id": e["id"], "name": e["name"], "norad": e["norad"], "tle_age_hours": self.tle_age_hours()}
        with self.lock:
            sat = self._sat(e["norad"])
            if sat is None:
                out["error"] = "No orbital data for this satellite yet" + (" (%s)" % self.error if self.error else "")
                return out
            try:
                self._position(sat, out)
                out["passes"] = self._passes(e["norad"], sat)
                out["tle_epoch_days"] = round(float(self.ts.now() - sat.epoch), 1)
            except Exception as ex:      # e.g. decayed satellite
                out["error"] = "%s: %s" % (type(ex).__name__, ex)
        return out

    def _position(self, sat, out):
        import numpy as np
        t = self.ts.now()
        geo = sat.at(t)
        sp = subpoint(geo)
        alt_el, az, rng = (sat - self.home).at(t).altaz()
        v = float(np.linalg.norm(geo.velocity.km_per_s)) * 3600
        h = sp.elevation.km
        re_ = 6371.0
        out.update({"lat": float(sp.latitude.degrees), "lon": float(sp.longitude.degrees), "alt_km": float(h),
                    "speed_kmh": v, "footprint_km": 2 * re_ * float(np.arccos(re_ / (re_ + h))),
                    "az": float(az.degrees), "el": float(alt_el.degrees), "range_km": float(rng.km),
                    "dir": compass(az.degrees), "above": bool(alt_el.degrees > 0),
                    "now": time.time()})
        times = self.ts.tt_jd(t.tt + np.arange(-45, 46, 2) / 1440.0)
        g = subpoint(sat.at(times))
        out["track"] = [[float(a), float(b)] for a, b in zip(g.latitude.degrees, g.longitude.degrees)]

    def _passes(self, norad, sat, days=4, count=6):
        c = self.passes.get(norad)
        now = time.time()
        if c and now - c[0] < 600 and (not c[1] or P_end(c[1][0]) > now):
            return c[1]
        t0 = self.ts.now()
        t1 = self.ts.from_datetime(t0.utc_datetime() + timedelta(days=days))
        times, events = sat.find_events(self.home, t0, t1, altitude_degrees=self.min_el)
        passes, cur = [], {}
        iso = lambda t: t.utc_datetime().astimezone().isoformat()
        if len(events) and events[0] != 0:      # already above the minimum elevation right now
            alt, az, _ = (sat - self.home).at(t0).altaz()
            cur = {"start": iso(t0), "from": compass(az.degrees), "from_az": round(az.degrees), "in_progress": True}
        for t, ev in zip(times, events):
            alt, az, _ = (sat - self.home).at(t).altaz()
            if ev == 0:
                cur = {"start": iso(t), "from": compass(az.degrees), "from_az": round(az.degrees)}
            elif ev == 1 and cur:
                cur["max_el"] = round(alt.degrees)
                cur["max_time"] = iso(t)
            elif ev == 2 and cur:
                cur.update({"end": iso(t), "to": compass(az.degrees), "to_az": round(az.degrees)})
                cur.setdefault("max_el", round(alt.degrees))
                passes.append(cur)
                cur = {}
        passes = passes[:count]
        self.passes[norad] = (now, passes)
        return passes


def P_end(p):
    from datetime import datetime
    return datetime.fromisoformat(p["end"]).timestamp()


def subpoint(geo):
    """Point under the satellite, with its height above the ellipsoid."""
    from skyfield.api import wgs84
    f = getattr(wgs84, "geographic_position_of", None)
    return f(geo) if f else geo.subpoint()


if __name__ == "__main__":
    if "--update" in sys.argv:
        update_catalog()
    else:
        print(__doc__)
