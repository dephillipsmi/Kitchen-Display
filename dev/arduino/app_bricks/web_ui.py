"""Stand-in for the Arduino `web_ui` brick: serves ../assets and the expose_api() routes (FastAPI + uvicorn)."""
import os
import sys
import threading
import time

import uvicorn
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from arduino import app_utils


class WebUI:
    def __init__(self, *args, **kwargs):
        self.app = FastAPI()
        self.port = int(os.environ.get("KD_PORT", "7000"))
        self.host = os.environ.get("KD_HOST", "127.0.0.1")
        # assets live next to python/ in the project: <project>/assets
        main_dir = os.path.dirname(os.path.abspath(sys.argv[0]))
        self.assets = os.environ.get("KD_ASSETS") or os.path.join(os.path.dirname(main_dir), "assets")

        def dev_distance(mm: int = None):
            if mm is not None:
                app_utils.SIM["distance_mm"] = mm
            return {"distance_mm": app_utils.SIM["distance_mm"]}
        self.app.add_api_route("/dev/distance", dev_distance, methods=["GET"])
        app_utils._servers.append(self)

    def expose_api(self, method, path, function):
        self.app.add_api_route(path, function, methods=[method.upper()])

    def start(self):
        # mounted last so the /api routes registered by main.py win over the static files
        self.app.mount("/", StaticFiles(directory=self.assets, html=True), name="assets")
        cfg = uvicorn.Config(self.app, host=self.host, port=self.port, log_level="warning")
        server = uvicorn.Server(cfg)
        server.install_signal_handlers = lambda: None      # not in the main thread
        threading.Thread(target=server.run, daemon=True).start()
        print("Kitchen display (dev) at http://%s:%d/   assets: %s" % (
            "localhost" if self.host == "127.0.0.1" else self.host, self.port, self.assets))
        print("Simulated sensors. Try http://localhost:%d/dev/distance?mm=3000 to walk away." % self.port)
