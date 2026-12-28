"""Stand-in for the Arduino App Lab `arduino.app_utils` module (UNO Q only), so main.py runs on a PC.

Bridge.call("read_sensors") returns simulated Modulino readings "temp_C,humidity,distance_mm,pir".
Simulated PIR: start with KD_PIR=1, or put 1 / 0 in the file named by KD_PIR_FILE and change it while running.
Change the simulated distance while running:  http://localhost:7000/dev/distance?mm=2000
(below wake_distance_mm = someone is at the display; far away = the sleep timer runs).
Or start with the environment variable KD_DISTANCE_MM=...
"""
import math
import os
import time

SIM = {"distance_mm": int(os.environ.get("KD_DISTANCE_MM", "800")), "temp_c": 21.5, "hum": 41.0}


def _pir():
    f = os.environ.get("KD_PIR_FILE")
    if f:
        try:
            return int(open(f).read().strip() or 0)
        except Exception:
            return 0
    return int(os.environ.get("KD_PIR", "0"))
_servers = []       # WebUI objects created by main.py; App.run starts them


class _Bridge:
    def call(self, name, *args, **kwargs):
        if name == "read_sensors":
            t = SIM["temp_c"] + 0.4 * math.sin(time.time() / 60)   # slow wobble so the display visibly updates
            return "%.2f,%.1f,%d,%d" % (t, SIM["hum"], SIM["distance_mm"], _pir())
        raise RuntimeError("dev Bridge: unknown function %r" % name)


Bridge = _Bridge()


class _App:
    @staticmethod
    def run(user_loop=None):
        for s in _servers:
            s.start()
        try:
            while True:
                if user_loop:
                    user_loop()
                else:
                    time.sleep(1)
        except KeyboardInterrupt:
            print("stopped")


App = _App
