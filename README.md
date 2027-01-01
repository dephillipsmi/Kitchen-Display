# Kitchen Display (Arduino UNO Q)

Touch-screen kitchen dashboard. This has a Star Trek TNG theme styling. This can display Apple iOS calendars and Google Calendars.

## Hardware
This requires the following hardware:
- Arduino Uno Q processor
- Arduino Thermo Modulino
- Arduino Distance Modulino
- Touch Screen Display
- Optional boiler water temperature: ESP32 dev board, Adafruit MCP9600 thermocouple amplifier, type K thermocouple
- USB Hub with HDMI Output

## Other Requirements
OpenWeather API Key

Also see Calendar section about links to calendars to be displayed.

## Layout
- `sketch/sketch.ino` - MCU side: reads Modulino Thermo and Distance, exposes them over the Bridge.
- `python/main.py` - Linux side: sensors, calendar, weather, ISS passes, global alerts, data served to the pages through the WebUI brick (port 7000).
- `python/config.json` - calendar link, OpenWeather key, home coordinates, sleep and wake settings.
- `case/` - 3D-printable enclosures (STL files); see Cases below.
- `esp32/boiler_sensor/` - ESP32 sketch (Wi-Fi, MCP9600) that serves the boiler pipe temperature over HTTP.
- `host/screen_control.py` - runs on the board's desktop and powers the monitor off and on.
- `assets/index.html` - Main display (Star Trek TNG LCARS style).
- `assets/satellite.html` - satellite tracker: pick a satellite on the left; map position, ground track, next overhead passes, uplink/downlink frequencies and modes.
- `python/satellites.py` and `python/satellites.json` - satellite list (from the AMSAT index) and the orbit calculations.
- `assets/weather.html` - detailed weather for a forecast day.
- `assets/station.html` - current readings from your own weather station.
- `assets/boiler.html` - graph of the boiler temperature over the last 48 hours.
- `assets/furnace.html` - heating, cooling and fan history over the last 48 hours.
- `dev/` - stand-ins for the UNO Q Arduino libraries and `run_dev.bat`, to run everything on a Windows PC (see Running on a Windows PC below). Not used on the UNO Q.
- `assets/threats.html` - Global alert map (USGS, NASA EONET, GDACS, GDELT event files).
- Live radar: the day weather page (`assets/weather.html`) has a **Radar** button on today's page that swaps the hourly list for a looping radar map centred on your location (last hour of 10-minute frames from the free RainViewer API, base map). RainViewer needs no key. The base map is OpenStreetMap's own tiles (darkened by the page) unless `carto_key` is set in config.json, in which case CARTO Dark Matter is used: CARTO now requires a free key (carto.com/basemaps/apikey, no account; do not set website restrictions on it, the page's origin is localhost). Keep the key in config.json, never in the repo. The free RainViewer tier stops at zoom 7 and allows 100 tile requests per minute per IP, so the frames load one after another (about 63 requests the first time, then one frame every 10 minutes) and the map is fixed rather than draggable. `radar_zoom` in config.json (default 7, up to 8 gives a blurrier close-up) sets the scale. The credit line links to RainViewer through the in-app viewer.
- `assets/theme.css` - the look of every page in one place: colors, shapes, fonts and button styles, as commented variables (see Themes below). `assets/theme.js` applies the theme chosen in `config.json`.
- `assets/images/` - your pictures for `"sleep_mode": "images"` (see Sleep pictures below).
- `assets/sky.html`, `sky-astro.js`, `sky-events.js`, `sky-data.js` - the star chart (see Star chart below).
- `assets/article.html` - shows a linked news or report page inside the app, under a bar with Back and Reload buttons (no new tabs on a touch screen). Returns to the alert map after 3 minutes (`RETURN_MS` at the top of its script) or when the screen goes to sleep. The page is embedded in a sandboxed frame that cannot navigate the screen or open tabs; before opening a link the app asks the site, from the board, whether it allows being embedded (`/api/linkinfo`, `python/linkcheck.py`; answers cached an hour). Sites that forbid it (`X-Frame-Options` or `frame-ancestors`, common on USGS and navy.mil) show a QR code to open the page on a phone instead; for the rest a QR code button is also in the bar. The QR generator is `segno` (BSD), bundled in `python/vendor/`. Only public web addresses are checked. Links to hosts listed in `blocked_link_hosts` (config.json, default `["metoc.navy.mil"]`, subdomains included) are not offered at all, because those sites refuse access even from a phone.

## Setup
1. Create an App Lab app and copy these files in (or import this folder): `app.yaml`, `sketch/`, `python/` and `assets/` (the pages). `app.yaml` enables the WebUI brick. In App Lab, add libraries Arduino_Modulino and Arduino_RouterBridge.
2. Copy `python/config_template.json` to `python/config.json` (the real file is git-ignored; the template is what is in source control) and edit it: `calendar_urls` (the Apple shared calendar public `webcal://` link and/or a Google Calendar secret iCal address; see Calendars below), OpenWeather API key.
3. `pip install -r python/requirements.txt` (icalendar, recurring-ical-events, skyfield, holidays). First run downloads ~17 MB of ephemeris data.
4. Launch the app, then open `http://localhost:7000` in Chromium kiosk mode: `chromium --kiosk http://localhost:7000`.
5. Monitor via USB-C hub with video out; touch USB also through the hub.

## Run at boot (kiosk)
Tested sequence on the UNO Q (Xfce desktop with LightDM). Reboot after step 1 to confirm it logs in by itself.

1. **Auto-login.** `sudo nano /etc/lightdm/lightdm.conf`, then add:
   ```
   [SeatDefaults]
   autologin-user=arduino
   autologin-user-timeout=0
   user-session=xfce
   ```
   Then create the group LightDM needs and add the user to it:
   ```
   sudo groupadd -r autologin
   sudo gpasswd -a arduino autologin
   ```
   To stop the lock screen, untick **Screen Locker** in Settings > Session and Startup > Application Autostart.
2. **Start the app at boot.** In App Lab, click the arrow next to **Run** and switch **Run at startup** to ON (a DEFAULT badge appears). Or from a terminal: `arduino-app-cli properties set default user:<NAME_OF_YOUR_APP>`.
3. **Open the display in kiosk mode.** Create `~/.config/autostart/kitchen-display.desktop`:
   ```
   [Desktop Entry]
   Type=Application
   Name=Kitchen Display
   Exec=sh -c 'until curl -s -o /dev/null http://localhost:7000; do sleep 2; done; exec chromium --kiosk --noerrdialogs --disable-infobars --disable-pinch --overscroll-history-navigation=0 http://localhost:7000'
   ```
   The loop waits for the app's web server before Chromium starts.
4. **Screen power (sleep when nobody is near, wake on approach).** The app decides when the screen should be off (nobody within `wake_distance_mm` for `sleep_after_seconds`), and a small helper on the board powers the monitor off and on. Copy the helper and its autostart entry:
   - **`sleep_mode` (config.json, default `"blank"`).** `blank`: when nobody is near, every page is covered by a black overlay (`assets/blank.js`, polling `/api/awake` twice a second) and the monitor stays on, so waking on approach or touch is instant; the helper only makes sure the monitor is on. `images`: the same, but instead of black the overlay shows the pictures in `assets/images/` one after another (see Sleep pictures below); with no pictures in that folder it behaves exactly like `blank`. `dpms`: the helper powers the monitor off and on (below). Use `dpms` only if your monitor wakes reliably; the one this was built for takes 8 to 14 s to come back after `force on` and sometimes needs a power cycle. In blank mode the backlight stays lit: turn the monitor's brightness down in its OSD if that glows too much at night.
   - **`blank_hosts` (config.json, default `["localhost","127.0.0.1","[::1]"]`).** Only a browser that opened the app under one of these hostnames is blanked. A phone or laptop using the Q's network address or name is never covered. The kiosk browser must therefore open `http://localhost:PORT` (if it uses the Q's name instead, add that name to the list).
   ```
   cp host/screen_control.py ~/screen_control.py
   cp host/screen-control.desktop ~/.config/autostart/screen-control.desktop
   ```
   (Edit the path in the `.desktop` file if your home folder is not `/home/arduino`.) Delete `~/.config/autostart/no-blank.desktop` if you created it earlier: the helper already turns off the desktop's automatic blanking and takes over. It needs `xset` (`sudo apt install x11-xserver-utils`) and an X11 desktop.
   - Wakes when the Modulino Distance reads under `wake_distance_mm` (default 1000 mm = 1 m), or when the screen is touched.
   - Sleeps `sleep_after_seconds` (default 120) after the last detection.
   - Set `"sleep_enabled": false` in `config.json` to keep the screen on all the time.
   - If the app or the sensor stops working, the monitor stays on.
   - **Monitor stays on "No signal" after being off a while** (the Q is still running, `xset q` says "Monitor is Off"): a plain `xset dpms force on` is ignored in that state, but `force off`, a pause, then `force on` brings the screen back. So after the monitor has been off `KITCHEN_CYCLE_AFTER` seconds (default 0 = every wake-up; -1 = never) the helper wakes it with that sequence, and it also does so when the app goes from asleep to awake while X still says the monitor is On (the monitor can be dark while X believes it is On). The autostart entry restarts the helper if it exits and writes `~/screen_control.log` with one line per sleep and wake, which is where to look when the screen was dark, pausing `KITCHEN_CYCLE_PAUSE` seconds (default 2) between the two. To test by hand over ssh when it is stuck: `DISPLAY=:0 xset dpms force off; sleep 2; DISPLAY=:0 xset dpms force on`. If the screen is dark but touching it should have woken it, check that the helper is running (`pgrep -af screen_control`) and that `curl -s localhost:7000/api/state` shows `"awake": true`.
   - **Touch wakes the screen at once.** The helper watches touch input (`xinput test-xi2 --root`; install it with `sudo apt install xinput`. Without it the helper reads the touchscreen from `/dev/input`, which needs read permission for your user) and, when the screen was switched off by the helper, a touch calls `/api/wake` and wakes the monitor immediately. After a sleep shorter than `KITCHEN_TOUCH_CYCLE_AFTER` seconds (default 20) that is a plain `force on`; after a longer one the off/pause/on cycle..
   - To watch it work, run `python3 ~/screen_control.py --debug` in a terminal **on the board's own desktop** (not over ssh, where DISPLAY is not set; if you must use ssh, run `DISPLAY=:0 python3 ~/screen_control.py --debug`). It prints a startup report (DISPLAY and the `xset q` DPMS lines, which should include `DPMS is Enabled` and `Monitor is On`), then a status line every 5 seconds (`app awake=... distance=... mm monitor=on|off`). Problems such as `xset` missing, `xset` failing, DPMS unavailable or the app being unreachable are always printed as `WARNING` lines, even without `--debug`. To check the sensor, open `http://localhost:7000/api/state` and look at `dist` (mm) and `awake` while you walk toward the screen. A `dist` of -1 means no reading.

## Boiler water temperature (optional)
An ESP32 reads a type K thermocouple through the Adafruit MCP9600 (I2C) and serves JSON over Wi-Fi; the kitchen display polls it and shows a **Boiler** block under the ambient temperature.
1. Arduino IDE: install the **esp32** board package and the libraries **Adafruit MCP9600 Library** (with its dependencies, Adafruit BusIO and Unified Sensor).
2. Edit `esp32/boiler_sensor/secrets.h` (Wi-Fi name and password; 2.4 GHz only). The sketch uses the board's default I2C pins (21 SDA / 22 SCL on most ESP32 dev boards; the `SDA_PIN`/`SCL_PIN` defines at the top are currently not applied), and wire the MCP9600: VIN to 3V3, GND, SDA, SCL, thermocouple on the + (yellow) and - (red) terminals. Upload.
3. The Serial Monitor (115200) prints the IP address once connected. Test in a browser: `http://<ip>/api/temp` returns for example `{"ok":true,"temp_c":71.25,"temp_f":160.25,"cold_junction_c":22.31,"age_ms":412,"uptime_s":3600,"rssi":-58,"spikes":0,"fault":null}`. `temp_c` is the median of the last 5 one-second readings (`MEDIAN_N`), so a glitch of one or two samples never shows; `spikes` counts the readings since boot that were more than `SPIKE_C` (5 C) from that median, a quick measure of how noisy the sensor wiring is (it should stay near 0). `ok` is false, with a reason in `fault`, if the sensor is missing, the reading is out of range, or the reading is more than 10 seconds old.
4. Give the ESP32 a DHCP reservation in your router so its address does not change, then set `boiler_url` in `python/config.json` to `http://<ip>/api/temp` (`boiler_poll_seconds` defaults to 10). Leave `boiler_url` empty to hide the block. The display shows the value in the unit set by `units`. The heading on the home page block is `boiler_label` in `config.json` (default `"Boiler"`, up to 24 characters), for example `"Hot water"` or `"Pipe temp"`.
5. If a poll fails, the last value stays up for 60 seconds, then the block shows `--` and the error. Use `TEMP_OFFSET_C` in the sketch to calibrate against a reference thermometer. A thermocouple on the outside of a pipe reads lower than the water: insulate over the sensor, and use thermal paste or foil tape for contact.

## Furnace monitor (optional)
A SparkFun ESP32 Thing watches three digital inputs (blower, furnace, air conditioning) and serves their state as JSON; `esp32/furnace_monitor/furnace_monitor.ino`. Each input is expected to be pulled LOW while that unit runs (`ACTIVE_LEVEL` in the sketch inverts that). Default pins are GPIO 16 (blower), 17 (furnace) and 18 (AC), using the internal pull-ups; the on-board LED (GPIO 5) lights while any unit runs. Copy the Wi-Fi settings into `esp32/furnace_monitor/secrets.h`, select the board **SparkFun ESP32 Thing** (esp32 board package, no extra libraries) and upload. `http://<ip>/api/status` returns the three units with `on`, `since_s`, `cycles`, `run_s` and `last_run_s`, plus a `mode` of `heat`, `cool`, `fan`, `idle` or `conflict`; `/api/blower`, `/api/furnace` and `/api/ac` return one unit. Counters live in RAM and restart when the ESP32 restarts. Inputs are debounced (500 ms) and ride over the 120 Hz pulsing an AC-fed optocoupler produces. Give the ESP32 a DHCP reservation. The kitchen display does not read this yet.

## Calendars
`calendar_urls` in `config.json` is a list; add as many calendars as you like and their events are merged. Each entry is a URL string or `{"name": "...", "url": "..."}`. If one calendar fails to load, its last good events stay on screen and the error shows in the calendar status; the others still update. The old single `calendar_url` setting still works.
- **Apple:** share the calendar publicly and use the `webcal://` link.
- **Google:** Google Calendar on the web, Settings, pick the calendar, Integrate calendar, copy **Secret address in iCal format** (ends in `basic.ics`). Anyone with that link can read the calendar, so keep it private. Google can take a while (sometimes hours) to reflect new events in this feed, so new Google events may appear later than Apple ones.

## Cases
All of the STL files are in the `case/` folder at the root of the repository.
There are four different case options.
1. uno_q_box_base.stl and uno_q_box_lid.stl put the q and both modulinos in the same box. There is no hole for an external wifi antenna.
2. uno_q_box_base_v3.stl and uno_q_box_lid.stl put the q and modulinos in the same box, with a hole for an rm-sma wifi antenna.
3. uno_q_box5_base.stl, uno_q_box5_lid.stl, and thermo_pod.stl. This moves the thermo modulino into a different enclosure so that it is not affected by heat given off by the q.
4. feather-mcp9600-v2-box.stl and feather-mcp9600-v2-lid.stl. This holds the Adafruit feather and a thermocouple amplifier for measuring temperature at a second location.

## Sleep pictures

Set `"sleep_mode": "images"` in `config.json` and put picture files in `assets/images/` (`.jpg`, `.jpeg`, `.png`, `.gif`, `.webp`, `.bmp`, `.avif` or `.svg`). While nobody is near, the screen shows them one after another in file-name order (name them `01-...`, `02-...` to choose the order), fading from one to the next, and starts over after the last. Touching the screen or walking up to the sensor wakes the display as usual, and the next sleep carries on from the next picture.

- **`image_seconds`** (config.json, default `15`) is how long each picture stays up. Values below 2 are raised to 2 and values above 3600 are lowered to 3600.
- Each picture is shown whole, at its own proportions, as large as fits the screen: it is never cropped or stretched, and the rest of the screen stays black (side bars for tall pictures, top and bottom bars for wide ones). A picture the same shape as the screen fills it.
- If the folder has no pictures (or none readable), the screen goes plain black like `blank`. A file that cannot be read is skipped.
- Pictures added or removed while the app runs are noticed within a few seconds, at the end of each round. Hidden files, other file types and subfolders are ignored.
- Large photos load slowly on the Q: resize them to about the screen size (for example 1920 pixels wide) before copying them in.

## Themes

All colors, corner shapes, fonts and button styles are in `assets/theme.css`, and every item in it is commented with what it controls. Set `"theme"` in `config.json` (restart the app, then reload the page): `trek` (the default, the Star Trek look), `slate` (flat dark blue, rounded corners, plain font) or `soft` (the trek layout and shapes in muted pastel colors on a deep plum-gray background). To preview a theme without changing the config, add `?theme=slate` to a page address (for example `http://localhost:7000/?theme=slate`).

To make your own: copy the `[data-theme="slate"]` block in `theme.css`, rename it, change the values, and set `"theme"` to that name. Anything you leave out is taken from `trek`. To change one button style for every theme, edit the rules in section 6 of `theme.css`. The alert category colors (`TYPES` in `assets/threats.html`) are not part of the theme.

## Security notes

- **The app has no login.** Anyone on the same network can open the Q's address, read `/api/state` (calendar events, home latitude and longitude, weather, alerts) and use the touch-wake and refresh endpoints. Keep the Q on your home network only: do not port-forward it, and put it on a guest or IoT network if your router offers one. Nothing secret is served: `config.json` and the API keys in it never leave the Q (only `carto_key`, a browser-side map key, is sent to the page).
- **Link checks are public-only.** `/api/linkinfo` refuses private addresses and re-checks every redirect, so a web link cannot be used to reach other devices on your network.
- **Back links stay on this site.** The `from=` parameter is accepted only as a path on this site.
- **Leaflet is loaded from unpkg with a pinned integrity hash**; a changed file is refused by the browser. For a fully offline kiosk, copy Leaflet 1.9.4 into `assets/` and change the three `<script>`/`<link>` tags.
- **Never put `config.json` or `esp32/boiler_sensor/secrets.h` in the repository or in a zip.** Both are git-ignored; `secrets.h` in a zip, if present, holds only placeholders.
- The Python packages in `python/requirements.txt` are not pinned. Run `pip-audit -r python/requirements.txt` now and then.

## Notes
- **Units:** `"units"` in `config.json` is `imperial` (°F, inches of rain and snow) or `metric` (°C, millimetres). OpenWeather always reports rain and snow in millimetres, so the app converts to inches for `imperial`. Its snow figure is the water content of the snow, not the depth (roughly 10 cm of snow per 1 cm of water).
- **Satellite tracking:** the **Satellite Tracking** button on the left opens `satellite.html` (the old `iss.html`). The button also shows the next *visible* ISS pass (naked-eye pass, sunlit ISS against a dark sky). Pick a satellite from the list on the left of the page to see its live position and ground track on the map, its az/el from home, the next overhead passes (above `sat_min_elevation`, default 10 degrees, in `config.json`) and every uplink, downlink, mode and callsign AMSAT lists for it. The list holds the amateur satellites from the [AMSAT satellite index](https://www.amsat.org/amateur-satellite-index) that are active and list both an uplink and a downlink, plus all the ISS entries (including SSTV, which has no uplink). Frequencies are in MHz exactly as AMSAT publishes them. Orbital data comes from CelesTrak and refreshes every 8 hours (cached in `python/data/sat_tles.txt`). To refresh the satellite list from AMSAT, run `python3 satellites.py --update` in `python/` and restart the app. A few new satellites that have only a provisional id (no NORAD number yet) are skipped by that command and print as "skipped"; they appear after the next update once they have a number.
- **Refreshing data after a network outage:** tap the **Planetary Conditions** header to query OpenWeather again right now (it shows "Refreshing...", and "Offline" while the last attempt failed); tap the calendar's month title to reload the calendars. Otherwise the weather refreshes every 10 minutes (`weather_refresh_seconds`), and after a failed attempt, such as no network yet at boot, it retries after 15, 30, then every 60 seconds (`weather_retry_seconds` is the longest wait). The calendar does the same after an error (`calendar_retry_seconds`, default 60) and returns to `calendar_refresh_seconds` once it loads. The boiler sensor polls every `boiler_poll_seconds`.
- **Add-wood warning:** when the boiler water stays below `boiler_low_temp` (in the display units; the default 0 means the warning is off) for `boiler_low_minutes` (default 5), the boiler block turns red and says `Add wood`; the boiler graph shows a dashed red line at that temperature and the same message. It clears once the water is 3 F (2 C) above the threshold. Set the threshold from your own graph, not from the boiler's gauge: the sensor reads what arrives at its pipe, which can be well below the boiler temperature when the run is long or poorly insulated. Pick a value a little below the lowest the graph shows with the fire in good shape (the bottom of the blower-cycle dips), and make `boiler_low_minutes` longer than a dip (10 to 20) if the water takes time to travel. It is not shown while the sensor is offline.
- **Blower bands on the boiler graph:** with `furnace_url` set, the boiler graph shades the times the furnace monitor reported anything running (blower, furnace or AC on, more than half of the record), so the temperature drops can be matched with blower runs. Without the furnace monitor there is no shading.
- **Boiler noise rejection:** two layers. The boiler sketch reports the median of its last 5 one-second readings, which removes glitches of one or two samples. On the Q, a reading that differs from the last accepted one by more than `boiler_max_step` (default 20 F, or 11 C with metric units; 0 turns it off) is ignored, the previous value is held and the console prints `boiler: ignored a jump`; if the next two readings agree with the new value it is accepted after at most two polls, so real changes are only delayed by 20 seconds. Each graph point is the median of its interval's readings, not the mean.
- **Boiler graph:** tap the boiler block in the left-hand column to open `boiler.html`, a line graph of the boiler temperature over the last 48 hours (`boiler_history_hours`, 1 to 168) with the current, highest and lowest readings. The Q records one point every `boiler_history_seconds` (default 60, minimum 10) while the sensor answers; each point is the median of the readings taken in that interval (six at the default 10 second poll), keeps them in `python/data/boiler_history.json` (written every 5 minutes and again when the app is stopped or reloaded, so a restart keeps the history; at most the last 5 minutes are lost if the power fails). The console prints where it loaded and saved the file. The folder is inside the app folder, so deleting or replacing the whole app folder deletes the history; copy new files over the old ones instead. If App Lab runs on a PC (network mode), its **Reload** copies the app's files from the PC to the board and may remove files on the board that are not in the PC's copy; if the console says `no saved file yet` after a reload, set `boiler_history_file` in config.json to a path outside the app folder that the app can write, or keep a copy of `python/data/boiler_history.json` in the PC's copy of the app and drops anything older. Gaps of more than a few minutes, such as the sensor or the Q being off, show as breaks in the line. Axis lines are every 6 hours with the day and date at midnight, in the browser's time zone. The page returns to the main screen after 90 seconds. Delete `boiler_history.json` to start the graph over. It is under `python/data/`, which is not in the zip.
- **Furnace mode on the Ambient block:** set `furnace_url` in config.json to `http://<ip>/api/status` of the furnace monitor (`esp32/furnace_monitor`, give it a DHCP reservation) and a line under the humidity shows `Furnace: Heating`, `Cooling`, `Fan only` or `Idle` (`Heat+AC!` if both the furnace and AC inputs are on, which should not happen; `Starting` for the first 1.5 s after the monitor powers up; `Offline`, dimmed, after 60 s without an answer). `furnace_poll_seconds` defaults to 5 (minimum 2). Leave `furnace_url` empty to hide the line and the block returns to its old size. `furnace_label` renames the word before the mode (default `Furnace`, up to 24 characters). Tap the line to open `furnace.html`, a 48-hour history (`furnace_history_hours`, 1 to 168) with one lane each for heating, cooling and fan only; the bars in a lane are as tall as the fraction of that interval the mode was on, so short cycles look thin. The side blocks total the on-time in the window. One record is kept per `furnace_history_seconds` (default 60, minimum 10) while the monitor answers, in `python/data/furnace_history.json` (written every 5 minutes and when the app stops; `furnace_history_file` moves it; the same App Lab Reload caveat as the boiler history applies). Time with the monitor offline is left blank. The page returns to the main screen after 90 seconds.
- **Weather station page:** set `station_url` and `station_key` in config.json and the **Weather** block in the left-hand column of the main page opens `station.html`: a table of the station's current readings (measurement, reading with a trend arrow, units) and when they were last fetched. The Q polls the station every `station_poll_seconds` (default 60, minimum 10) and the key is added to the request on the Q, never sent to the page. A station with a self-signed certificate (the usual case on a home network) needs one of two settings: `"station_insecure_tls": true` skips certificate checking for the station connection only (simple; anyone on your LAN could impersonate the station and see the key), or `"station_cafile": "station.pem"` trusts just that certificate (a path relative to `python/`; the name or address in `station_url` must match the certificate). Example URL: `"station_url": "https://HOST/api?apikey={key}"`. Other ways to pass the key: by default the key goes on the URL as `?apikey=...`; change the parameter name with `station_key_param`, send it as a header instead with `station_key_header` (for example `"X-API-Key"`), or put `{key}` anywhere in `station_url`. The station returns a JSON list with `channelname`, `reading`, `units` and, for most channels, a fitted `slope`; the arrow is up, down or level when the slope, taken as change per minute (`station_slope_seconds`, default 60, is the length of one x unit), amounts to more than a per-hour limit by units: 1 degree F, 3 %RH, 1.5 MPH, 15 degrees of wind direction, 0.1 V. Override them with `"station_trend": {"MPH": 2}`. Rain channels have no slope, so no arrow. With `station_url` empty the Weather block does nothing when touched. Tapping the **Planetary Conditions** header still refreshes the forecast, as before. If the station replies `{"status": "error", "message": "..."}` (with any HTTP status) the page shows "Station offline" with that message. A reply that is not JSON (empty, an HTML page) is printed in the console, first 500 characters, with its HTTP status and content type; `"station_debug": true` prints every reply, up to 2000 characters, to check what the station sends. The key is masked in both. If the station stops answering the page says so and keeps the last readings. `station_label` renames the page title. The page returns to the main screen after 90 seconds.
- **Weather detail page:** tap any day in the forecast strip under Planetary Conditions (or the current conditions) to open `weather.html` for that day: high/low, chance of precipitation, rain or snow amounts, peak wind, humidity, sunrise and sunset, and every 3-hour slot. **Earlier / Later** move between forecast days and **Back** returns. It returns to the main page after 90 seconds (`RETURN_MS` in `weather.html`). Sunrise and sunset come from the forecast feed's single value, shifted by a day each for later days, so they can be a minute or two off.
- **Calendar navigation:** the arrow buttons above the calendar step to the previous or next month (Month view) or week (Week view). **Today** jumps back to now, and **Month** / **Week** switch the view. Week view shows every event with its start time. After 60 seconds without a tap the screen returns to the current month and today (`SEL_TIMEOUT_MS` and `DEFAULT_VIEW` in `assets/index.html`). Arrows dim at the edge of the loaded range: `calendar_months_back` (default 2) and `calendar_months_ahead` (default 6) in `config.json` set how far back and ahead events are fetched.
- Tap any day on the calendar to list that day's events in the right-hand panel; tap **Back to today** (or wait 60 seconds) to return. Change `SEL_TIMEOUT_MS` in `assets/index.html` to alter the timeout (0 = never).
- Global alerts page: filter by severity, time window and distance from home (set by `lat`/`lon` in `config.json`), plus the category buttons. Tap an alert for details and links. Filter choices are remembered on the display. The time filter uses each event's last update or start time, so long-running events such as cyclones can disappear under short windows.
- The calendar reloads every 2 minutes (`calendar_refresh_seconds`). Tap the month title on the screen to reload it immediately. The top right of the calendar shows the last update time, or an error if the calendar could not be fetched. Apple can take a few minutes to update a published calendar's public link after an event is added.
- US holidays appear on the calendar and in Today's list, computed offline by the `holidays` package. Set `"popular_holidays": false` in `config.json` to show only federal holidays (no Valentine's Day, Easter, Mother's Day, Halloween and so on).
- The world map is bundled offline (`assets/world.js`), so no map-tile service or API key is needed. Internet is still needed for weather icons, the Leaflet library, and ISS and alert data.
- Check the terminal for lines like `gdacs error` or `gdelt error`; those feeds were written from documentation, not tested.
- The public calendar link is readable by anyone who has it.

## Running on a Windows PC (development, no UNO Q)
The `dev/` folder holds stand-ins for the three UNO Q-only pieces (`App`, `Bridge`, the `web_ui` brick), so the same `python/main.py` runs on a laptop. Sensors are simulated; the calendar, weather, satellites, alerts and boiler sensor are real.

Requirements: Windows 11 and Python 3.14 installed with the `py` launcher (the default on python.org installers). Packages: `pip install -r python\requirements.txt -r dev\requirements-dev.txt` (the batch file does this on first run if anything is missing). The shim files must be named exactly `dev\arduino\__init__.py`, `dev\arduino\app_utils.py`, `dev\arduino\app_bricks\__init__.py` and `dev\arduino\app_bricks\web_ui.py`; a misspelled name gives an ImportError such as "cannot import name 'WebUI' ... (unknown location)".

1. Copy `python/config_template.json` to `python/config.json` if you haven't, and edit it (calendar links, OpenWeather key).
2. Double-click `dev\run_dev.bat` (first run installs the Python packages with `py -m pip`). It starts the app and opens http://localhost:7000/. `run_dev.bat nobrowser` skips the browser.
3. Simulated sensors: room 21.5 C, humidity 41%, someone standing at the display (800 mm). Open `http://localhost:7000/dev/distance?mm=3000` to simulate walking away (the awake flag in `/api/state` turns false after `sleep_after_seconds`), or `?mm=300` to come back. Set `KD_DISTANCE_MM` before starting to change the starting value.
4. Environment variables: `KD_PORT` (default 7000), `KD_HOST` (default 127.0.0.1; use 0.0.0.0 to open it from a phone or Docker host), `KD_ASSETS`.
5. The monitor sleep helper `host/screen_control.py` is Linux-only and is not used on a PC. The first run downloads about 17 MB of planetary data and the satellite orbit data into `python/data/`.
6. Docker or a Linux VM: same steps (`pip install -r python/requirements.txt -r dev/requirements-dev.txt`, `PYTHONPATH=../dev python main.py` from `python/`), with `KD_HOST=0.0.0.0` and port 7000 published.

## Today in history

A block under Global Alerts shows one line from today's "On this day" list and changes entry every 12 seconds. Tap it to open `history.html`, which lists the whole day (year on the left, event on the right) and returns to the main screen after 90 seconds.

- The list comes from Wikipedia's "On this day" feed (`api.wikimedia.org`, free, no key), the editors' selected events for today's date. The Q needs internet access to that host.
- It is fetched once per day (just after midnight, or at start-up) and saved to `python/data/history.json`. If the feed is unreachable the saved copy is used for the same day. An older day's list is never shown as today's; the block hides and the app retries every 10 minutes.
- Config keys (all optional): `history_enabled` (default `true`; `false` hides the block and does no fetching), `history_max_items` (default 12, 1 to 30; the page drops entries that do not fit), `history_file` (moves the saved copy), `history_url` (another feed; `{mm}` and `{dd}` are filled with the zero-padded month and day, and the reply must look like `{"selected": [{"year": 1776, "text": "..."}]}`).
- Only the editors' "selected" list is used. Births and deaths are not included.

## Quiet hours (black overnight)

Between `quiet_start` and `quiet_end` (config.json, 24-hour `HH:MM`, the Q's local time; defaults `"23:30"` and `"06:00"`) the screen stays black. In that window walking up to the sensor does not light it, `sleep_enabled` is ignored and the "sensor stopped, stay on" safeguard is off; the overlay is always plain black even if `sleep_mode` is `images`. A touch still lights the screen, and it goes dark again `sleep_after_seconds` after the last touch (touch wake needs the same setup as the normal sleep: the black overlay on the kiosk browser, or the `host/screen_control.py` helper for `dpms`). The window may span midnight. Set either key to `""` to turn quiet hours off; the times must differ, and a bad value turns it off and prints a line to the console. If the Q's clock is wrong, so are the hours; the app uses the clock of the board.

## Watching the distance sensor

Open `http://<board ip>:7000/sensor.html` from a laptop or phone (the black screen only covers the kiosk, so a browser by the board's address sees it). It shows the live distance in mm and inches, a 2-minute trace with the `wake_distance_mm` line, nearest and farthest readings over 10 minutes, the share of readings with nothing in range, whether the screen is awake or asleep, and the time since the last wake. "No target" is a reading of 0 or -1. The Modulino Distance reads to about 1200 mm at most, so a larger `wake_distance_mm` cannot take effect. The page also shows the PIR state (MOTION or none) and the `wake_sensor` in use. Nothing on the display links to this page. Distance-triggered waking is off during quiet hours, so set `quiet_start` and `quiet_end` to `""` while testing.

## Star chart

The **Star Chart** button (under Global Alerts) opens `assets/sky.html`: the sky over the house right now, with the major constellations (lines and names), the brighter named stars, the Sun, the Moon with its phase, and all the planets. The ecliptic is the dashed line, and the orange curve is the horizon with N, NE, E... marks on it.

- **Direction buttons** (N to NW) turn the view to look that way, about 30 degrees above the horizon. **Overhead** shows the whole sky as seen looking straight up; the direction you were facing is at the bottom of the screen, so a chart you reach from S has north at the top and east on the left, like a printed planisphere.
- Drag to turn the view (or to rotate the overhead chart). **+** and **-** zoom (30 to 150 degrees wide). Tap a name in the list on the left (Sun, Moon, a planet) to swing the view to it.
- **-1 h / +1 h** step the time, **Now** returns to the present. The chart redraws every 15 seconds.
- **Next 7 days** (panel under the object list, and **All events** for the full list with explanations): what is coming up in the sky, worked out from the clock, so it is always about the week ahead. It covers the Moon's phases, perigee and apogee (and supermoons); the Moon passing close to a planet or a bright star (Regulus, Spica, Antares, Aldebaran, Pollux, the Pleiades, the Beehive), with how high it is from your house at the time; planets passing each other or bright stars; oppositions, conjunctions with the Sun, greatest elongations of Mercury and Venus, and planets turning retrograde or direct; Earth's perihelion and aphelion; the equinoxes and solstices; solar and lunar eclipses, with whether they should be visible from the house; and the major meteor showers, with how bright the Moon will be that night.
- The list shows each body's altitude and direction, or "Below" when it is under the horizon, plus the Moon's phase and the Sun's twilight state. In daylight the chart still draws the stars so you can see where everything is, even though you couldn't see them outside.

Speed on the display: the chart is redrawn at most once per screen frame, stars are drawn in batches, positions are projected with a precomputed rotation (no trig per star), the Sun/Moon/planets are recomputed every 2 seconds rather than every frame, and while you drag the view the finished picture is simply slid or rotated (a cheap display transform, no redrawing) and the chart is redrawn once when you lift your finger, so the picture can be slightly off during a drag and snaps to the exact view on release. If it is still too slow on a weak display, rerun `tools/make_sky_data.py` with a lower magnitude limit (for example 4.0 instead of 5.0) to draw about a third as many stars.

About the events: times of Moon phases, seasons, perihelion and planet events agree with PyEphem to within about half an hour (perihelion within an hour), and Moon and planet separations to about 0.1 degree. Eclipses are found by geometry at each new and full moon; in a check of 24 eclipses from 2026 to 2030 all 24 were found on the right dates, but where one sits close to a boundary (partial against total, or annular against partial) the title says so ("Total or nearly total", "Partial or annular") instead of guessing. Whether an eclipse is visible from the house is approximate; check a local eclipse table before planning around one. Meteor shower peak dates are the usual ones from the International Meteor Organization list and can move by a day or so each year; the rates are the typical maximum with perfect dark skies. The events file is `assets/sky-events.js`.

Everything is calculated in the browser from the house position (`lat` and `lon` in `config.json`) and the clock, so it works offline. The planets use JPL's approximate orbital elements (1800 to 2050) and the Moon a low-precision series: checked against PyEphem for the Sun, Moon, planets and several stars on three dates, the positions agreed to within about 0.1 degree. Stars are the Hipparcos catalogue brighter than magnitude 5 (about 1,600), precessed to the date shown. The data file `assets/sky-data.js` is built by `tools/make_sky_data.py` from the d3-celestial package (BSD-3-Clause, (c) Olaf Frohn; licence kept in `assets/sky-data-LICENSE.txt`). The shown time uses the browser's own time zone; the sky itself depends only on the true (UTC) time.

## Gray line on the satellite map

`satellite.html` shades the night side of the map, draws the day/night terminator (the gray line) as a gray line with a soft band either side, and puts a sun marker where the sun is overhead. It is calculated in the browser from the current date and time (the date sets the season, the time sets the longitude), so it needs no data feed and works offline, and it redraws every 30 seconds. The position is good to a fraction of a degree. The browser's clock decides it; the display's `timezone` setting doesn't matter because it uses UTC internally.

## Time zone

The app runs in a container on the board, and that container's clock is normally UTC, not your local time. Set `"timezone"` in `config.json` to an IANA name (`"America/New_York"` is the template default) and quiet hours, "today" in the calendar, the weather day buckets that use the system zone, and the midnight Today-in-history fetch all follow it. `""` keeps the system zone. An unknown name prints a console line and keeps the system zone. At start-up the console prints the zone and the current local time, and `sensor.html` shows the board's local time, so you can check it matches your clock. Before this setting existed, quiet hours ran on UTC, so 23:30 to 06:00 meant 18:30 to 01:00 Eastern.

## Waking by distance, movement or both

`wake_sensor` in `config.json` chooses what lights the screen:

- `"distance"` (default): the Modulino Distance, closer than `wake_distance_mm` (it reads to about 1200 mm at most).
- `"movement"`: a PIR motion sensor on pin D14. Motion wakes the screen; the distance sensor is ignored for waking.
- `"both"`: either one wakes it.

Anything else prints a console line and falls back to `"distance"`. The screen then stays lit for `sleep_after_seconds` after the last wake. Quiet hours, `sleep_enabled` and the dead-sensor fail-open work the same for all three.

Wiring: PIR output to D14, plus its power and ground. D14 is 3.3 V logic, so use a PIR whose output is 3.3 V (or put a divider or level shifter on it). Many PIR modules have a hold time and sensitivity trimmer; a longer hold only extends how long the output stays high. This needs the new `sketch/sketch.ino` (the sketch now returns a fourth value, the PIR state); with the old sketch `movement` never wakes. `sensor.html` shows the PIR state live so you can test it.

## Page polling

The pages ask `/api/state` every 2 seconds. That reply leaves out the alert list (it can be hundreds of KB once the feeds load); `assets/threats.html` fetches it from `/api/alerts` instead. Nothing else changed for the pages: the other fields in `/api/state` are the same.

## Shrinking big sleep pictures

Each sleep picture is sent to the browser in full and decoded there every `image_seconds`. Phone photos of 5 MB and more are far larger than a 1080p screen shows and load the board for nothing. `tools/shrink_images.py` makes screen-sized copies (fit inside 1920 x 1080, JPEG quality 85, typically 150 to 500 KB) and never touches the originals. Run it on your laptop (`pip install pillow`):

    python3 tools/shrink_images.py "C:\\path\\to\\my pictures" assets/images

then Reload. Optional arguments: maximum width, maximum height, quality (`... 1280 720 80` for smaller still). Rotation from the photo's EXIF data is applied, pictures are never cropped or stretched, and PNG, WebP, BMP and GIF files come out as JPEG (animated GIFs become still pictures).
