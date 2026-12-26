/*
  Furnace monitor: SparkFun ESP32 Thing watching three digital inputs (blower, furnace, air conditioning)
  and serving their state over HTTP. Each input is pulled LOW by your interface circuit while that unit
  is running.

    GET /api/status    everything, e.g.
      {"ok":true,"mode":"heat",
       "blower": {"on":true, "since_s":312,"cycles":4,"run_s":5120,"last_run_s":601},
       "furnace":{"on":true, "since_s":305,"cycles":4,"run_s":4400,"last_run_s":540},
       "ac":     {"on":false,"since_s":86100,"cycles":0,"run_s":0,"last_run_s":0},
       "uptime_s":86400,"rssi":-61}
    GET /api/blower    one unit:  {"name":"blower","on":true,"since_s":312,...}
    GET /api/furnace
    GET /api/ac
    GET /              small text page

  Fields (per unit)
    on          true while the unit is running (after debouncing)
    since_s     seconds in the current state; if the state has not changed since power-up, seconds since power-up
    cycles      number of starts seen since power-up (a unit already running at power-up is not counted)
    run_s       total seconds running since power-up, including the run in progress
    last_run_s  length of the last completed run in seconds (0 = none yet)
  Top level
    ok          true once the inputs have settled after power-up
    mode        "heat" (furnace on), "cool" (AC on), "fan" (blower only), "idle", or "conflict" (furnace and AC both on)
    uptime_s, rssi (Wi-Fi signal, dBm)
  Counters are kept in RAM only: they restart from zero when the ESP32 restarts.

  Wiring: each input pin to your interface output (LOW = running); GND to the interface ground. The pins use
  the ESP32's internal pull-up (about 45 kohm); add an external 10 kohm pull-up to 3V3 if your interface is
  an open-collector or optocoupler output and the wiring is long or noisy. Never connect mains or 24 VAC
  directly to a pin: 3.3 V maximum.

  If your interface is an optocoupler fed from 24 VAC, the pin pulses low about 120 times a second while the
  unit runs instead of staying low. That is handled: an input counts as "low" for HOLD_MS after its last low
  sample, and a change must then be stable for DEBOUNCE_MS before it is reported.

  Pin choice (SparkFun ESP32 Thing): GPIO 16, 17 and 18 are free, work with internal pull-ups and are not
  boot "strapping" pins. Avoid 0, 2, 5, 12 and 15 (boot), 6 to 11 (flash) and 34 to 39 (input only, no pull-up).
  GPIO 5 drives the Thing's blue LED, which this sketch lights while any unit is running.

  Board package: "esp32" by Espressif; board "SparkFun ESP32 Thing". No extra libraries.
*/
#include <WiFi.h>
#include <WebServer.h>
#include <ESPmDNS.h>
#include "esp_timer.h"
#include "secrets.h"

// ---- settings -------------------------------------------------------------
#define PIN_BLOWER  16
#define PIN_FURNACE 17
#define PIN_AC      18
#define ACTIVE_LEVEL LOW                 // pin level while a unit is running; HIGH if your interface is inverted
#define STATUS_LED  5                    // the Thing's blue LED, on while any unit runs; -1 for none
const char *HOSTNAME = "furnace-monitor";    // also reachable as furnace-monitor.local where mDNS works
const unsigned long HOLD_MS = 40;        // count as running for this long after the last active sample (rides over 60 Hz pulses);
                                         // 0 if the pin stays low while the unit runs (DC-driven interface)
const unsigned long DEBOUNCE_MS = 500;   // a change must last this long before it is reported
const unsigned long SETTLE_MS = 1500;    // after power-up, "ok" is false for this long
const unsigned long WIFI_RETRY_MS = 15000;
const unsigned long WIFI_REBOOT_MS = 600000;  // reboot if Wi-Fi has been down this long
// ---------------------------------------------------------------------------

struct Unit {
  const char *name;
  uint8_t pin;
  uint64_t lastActive;     // ms of the last sample at the active level (0 = never)
  bool raw;                // active within HOLD_MS
  uint64_t rawSince;       // when raw last changed
  bool on;                 // debounced state
  uint64_t since;          // when "on" last changed (0 = power-up)
  uint32_t cycles;
  uint64_t runMs;          // completed runs only
  uint64_t lastRunMs;
};

Unit units[3] = {
  {"blower", PIN_BLOWER},
  {"furnace", PIN_FURNACE},
  {"ac", PIN_AC},
};
enum { BLOWER, FURNACE, AC };

WebServer server(80);
unsigned long lastWifiTry = 0, wifiDownSince = 0;
bool mdnsUp = false;

uint64_t ms64() { return esp_timer_get_time() / 1000ULL; }   // 64 bit: no rollover after 49 days

void serviceInputs() {
  uint64_t now = ms64();
  bool any = false;
  for (Unit &u : units) {
    if (digitalRead(u.pin) == ACTIVE_LEVEL) u.lastActive = now ? now : 1;
    bool raw = u.lastActive && (now - u.lastActive) <= HOLD_MS;      // HOLD_MS 0 = follow the pin directly
    if (raw != u.raw) { u.raw = raw; u.rawSince = now; }
    if (u.raw != u.on && now - u.rawSince >= DEBOUNCE_MS) {
      if (u.on) {                                   // run ended
        u.lastRunMs = now - u.since;
        u.runMs += u.lastRunMs;
      } else {
        u.cycles++;
      }
      u.on = u.raw;
      u.since = now;
    }
    any = any || u.on;
  }
  if (STATUS_LED >= 0) digitalWrite(STATUS_LED, any ? HIGH : LOW);
}

// One unit as JSON, written to out; returns the length.
int unitJson(const Unit &u, char *out, size_t n, bool withName) {
  uint64_t now = ms64();
  uint64_t run = u.runMs + (u.on ? now - u.since : 0);
  return snprintf(out, n, "{%s%s%s\"on\":%s,\"since_s\":%lu,\"cycles\":%lu,\"run_s\":%lu,\"last_run_s\":%lu}",
                  withName ? "\"name\":\"" : "", withName ? u.name : "", withName ? "\"," : "",
                  u.on ? "true" : "false", (unsigned long)((now - u.since) / 1000), (unsigned long)u.cycles,
                  (unsigned long)(run / 1000), (unsigned long)(u.lastRunMs / 1000));
}

const char *modeName() {
  if (units[FURNACE].on && units[AC].on) return "conflict";
  if (units[FURNACE].on) return "heat";
  if (units[AC].on) return "cool";
  if (units[BLOWER].on) return "fan";
  return "idle";
}

void sendJson(const char *body) {
  server.sendHeader("Cache-Control", "no-store");
  server.sendHeader("Access-Control-Allow-Origin", "*");
  server.send(200, "application/json", body);
}

void handleStatus() {
  char b[200], f[200], a[200], body[760];
  unitJson(units[BLOWER], b, sizeof b, false);
  unitJson(units[FURNACE], f, sizeof f, false);
  unitJson(units[AC], a, sizeof a, false);
  snprintf(body, sizeof body,
           "{\"ok\":%s,\"mode\":\"%s\",\"blower\":%s,\"furnace\":%s,\"ac\":%s,\"uptime_s\":%lu,\"rssi\":%d}",
           ms64() >= SETTLE_MS ? "true" : "false", modeName(), b, f, a,
           (unsigned long)(ms64() / 1000), WiFi.RSSI());
  sendJson(body);
}

void handleUnit(int i) {
  char body[220];
  unitJson(units[i], body, sizeof body, true);
  sendJson(body);
}

void handleRoot() {
  char body[300];
  snprintf(body, sizeof body, "Furnace monitor: %s\nblower %s, furnace %s, ac %s\nAPI: /api/status /api/blower /api/furnace /api/ac\n",
           modeName(), units[BLOWER].on ? "ON" : "off", units[FURNACE].on ? "ON" : "off", units[AC].on ? "ON" : "off");
  server.send(200, "text/plain", body);
}

void wifiStart() {
  WiFi.mode(WIFI_STA);
  WiFi.setHostname(HOSTNAME);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  lastWifiTry = millis();
}

void wifiService() {
  unsigned long now = millis();
  if (WiFi.status() == WL_CONNECTED) {
    wifiDownSince = 0;
    if (!mdnsUp) {
      mdnsUp = MDNS.begin(HOSTNAME);
      if (mdnsUp) MDNS.addService("http", "tcp", 80);
      Serial.print("Wi-Fi up, IP ");
      Serial.println(WiFi.localIP());
    }
    return;
  }
  mdnsUp = false;
  if (!wifiDownSince) wifiDownSince = now;
  if (now - lastWifiTry > WIFI_RETRY_MS) {
    Serial.println("Wi-Fi down, retrying");
    WiFi.disconnect();
    WiFi.begin(WIFI_SSID, WIFI_PASS);
    lastWifiTry = now;
  }
  if (now - wifiDownSince > WIFI_REBOOT_MS) ESP.restart();
}

void setup() {
  Serial.begin(115200);
  for (Unit &u : units) pinMode(u.pin, INPUT_PULLUP);
  if (STATUS_LED >= 0) pinMode(STATUS_LED, OUTPUT);
  uint64_t now = ms64();
  for (Unit &u : units) {                    // start in the state the pins show right now
    u.raw = u.on = (digitalRead(u.pin) == ACTIVE_LEVEL);
    u.lastActive = u.on ? (now ? now : 1) : 0;
    u.rawSince = u.since = now;
  }
  wifiStart();
  server.on("/", handleRoot);
  server.on("/api/status", handleStatus);
  server.on("/api/blower", []() { handleUnit(BLOWER); });
  server.on("/api/furnace", []() { handleUnit(FURNACE); });
  server.on("/api/ac", []() { handleUnit(AC); });
  server.begin();
}

void loop() {
  serviceInputs();                           // every pass: the loop runs thousands of times a second
  wifiService();
  server.handleClient();
  delay(1);                                  // 1 kHz sampling is plenty; leaves time for Wi-Fi
}
