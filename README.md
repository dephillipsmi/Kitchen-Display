# Kitchen Display (Arduino UNO Q)

Touch-screen kitchen dashboard. This has a Star Trek TNG theme styling. This can display Apple iOS calendars and Google Calendars.

## Hardware
This requires the following hardware:
- Arduino Uno Q processor
- Arduino Thermo Modulino
- Arduino Distance Modulino
- Touch Screen Display
- USB Hub with HDMI Output
- xFL to RP-SMA cable (uFL to RP-SMA won't work)
- Case (3D Printed)
- WiFi Antenna
- Misc cables
- Misc metric machine screws

## Optional Hardware
This allows monitoring of another remote temperature.
- Adafruit ESP32 Feather V2 w.FL Antenna - 8MB Flash + 2 MB PSRAM - STEMMA QT
- Adafruit MCP9600 thermocouple amplifier
- Type K Thermocouple
- xFL to RP-SMA cable (uFL to RP-SMA won't work)
- WiFi Antenna
- Case (3D Printed)
- Misc metric machine bolts
- USB-C cable and 5V Power wall wart

## Other Requirements
OpenWeather API Key

Also see Calendar section about links to calendars to be displayed.

## Layout
- `sketch/sketch.ino` - MCU side: reads Modulino Thermo and Distance, exposes them over the Bridge.
- `python/main.py` - Linux side: sensors, calendar, weather, ISS passes, global alerts, data served to the pages through the WebUI brick (port 7000).
- `python/config.json` - calendar link, OpenWeather key, home coordinates, sleep and wake settings.
- `host/screen_control.py` - runs on the board's desktop and powers the monitor off and on.
- `assets/index.html` - Main display (Star Trek TNG LCARS style).
- `assets/iss.html` - ISS tracker with next visible passes.
- `assets/threats.html` - Global alert map (USGS, NASA EONET, GDACS, GDELT event files).

## Setup
1. Create an App Lab app and copy these files in (or import this folder): `app.yaml`, `sketch/`, `python/` and `assets/` (the pages). `app.yaml` enables the WebUI brick. In App Lab, add libraries Arduino_Modulino and Arduino_RouterBridge.
2. Edit `python/config.json`: `calendar_urls` (the Apple shared calendar public `webcal://` link and/or a Google Calendar secret iCal address; see Calendars below), OpenWeather API key.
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
   ```
   cp host/screen_control.py ~/screen_control.py
   cp host/screen-control.desktop ~/.config/autostart/screen-control.desktop
   ```
   (Edit the path in the `.desktop` file if your home folder is not `/home/arduino`.) Delete `~/.config/autostart/no-blank.desktop` if you created it earlier: the helper already turns off the desktop's automatic blanking and takes over. It needs `xset` (`sudo apt install x11-xserver-utils`) and an X11 desktop.
   - Wakes when the Modulino Distance reads under `wake_distance_mm` (default 1000 mm = 1 m), or when the screen is touched.
   - Sleeps `sleep_after_seconds` (default 120) after the last detection.
   - Set `"sleep_enabled": false` in `config.json` to keep the screen on all the time.
   - If the app or the sensor stops working, the monitor stays on.
   - To watch it work, run `python3 ~/screen_control.py --debug` in a terminal **on the board's own desktop** (not over ssh, where DISPLAY is not set; if you must use ssh, run `DISPLAY=:0 python3 ~/screen_control.py --debug`). It prints a startup report (DISPLAY and the `xset q` DPMS lines, which should include `DPMS is Enabled` and `Monitor is On`), then a status line every 5 seconds (`app awake=... distance=... mm monitor=on|off`). Problems such as `xset` missing, `xset` failing, DPMS unavailable or the app being unreachable are always printed as `WARNING` lines, even without `--debug`. To check the sensor, open `http://localhost:7000/api/state` and look at `dist` (mm) and `awake` while you walk toward the screen. A `dist` of -1 means no reading.

## Calendars
`calendar_urls` in `config.json` is a list; add as many calendars as you like and their events are merged. Each entry is a URL string or `{"name": "...", "url": "..."}`. If one calendar fails to load, its last good events stay on screen and the error shows in the calendar status; the others still update. The old single `calendar_url` setting still works.
- **Apple:** share the calendar publicly and use the `webcal://` link.
- **Google:** Google Calendar on the web, Settings, pick the calendar, Integrate calendar, copy **Secret address in iCal format** (ends in `basic.ics`). Anyone with that link can read the calendar, so keep it private. Google can take a while (sometimes hours) to reflect new events in this feed, so new Google events may appear later than Apple ones.

## Notes
- Tap any day on the calendar to list that day's events in the right-hand panel; tap **Back to today** (or wait 60 seconds) to return. Change `SEL_TIMEOUT_MS` in `assets/index.html` to alter the timeout (0 = never).
- Global alerts page: filter by severity, time window and distance from home (set by `lat`/`lon` in `config.json`), plus the category buttons. Tap an alert for details and links. Filter choices are remembered on the display. The time filter uses each event's last update or start time, so long-running events such as cyclones can disappear under short windows.
- The calendar reloads every 2 minutes (`calendar_refresh_seconds`). Tap the month title on the screen to reload it immediately. The top right of the calendar shows the last update time, or an error if the calendar could not be fetched. Apple can take a few minutes to update a published calendar's public link after an event is added.
- US holidays appear on the calendar and in Today's list, computed offline by the `holidays` package. Set `"popular_holidays": false` in `config.json` to show only federal holidays (no Valentine's Day, Easter, Mother's Day, Halloween and so on).
- The world map is bundled offline (`assets/world.js`), so no map-tile service or API key is needed. Internet is still needed for weather icons, the Leaflet library, and ISS and alert data.
- Check the terminal for lines like `gdacs error` or `gdelt error`; those feeds were written from documentation, not tested.
- The public calendar link is readable by anyone who has it.
