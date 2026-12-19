/*
  Boiler water temperature sensor: ESP32 + Adafruit MCP9600 + type K thermocouple.

  Joins your Wi-Fi and serves the temperature over HTTP:
    GET /api/temp   JSON, e.g.
      {"ok":true,"temp_c":71.25,"temp_f":160.25,"cold_junction_c":22.31,
       "age_ms":412,"uptime_s":3600,"rssi":-58,"fault":null}
    GET /           small status page

  "ok" is true only when the last reading is good and less than 10 s old.
  When it is false, "fault" says why (sensor not found, open/short, out of range, stale).

  Libraries (Arduino Library Manager): "Adafruit MCP9600 Library" (pulls in Adafruit BusIO and
  Adafruit Unified Sensor). Board package: "esp32" by Espressif.
  Wiring: MCP9600 VIN to 3V3, GND to GND, SDA/SCL to the pins below, thermocouple to the + / - screws
  (type K: yellow +, red -). ADDR pin open = I2C address 0x67.
*/
#include <WiFi.h>
#include <WebServer.h>
#include <ESPmDNS.h>
#include <Wire.h>
#include <Adafruit_I2CDevice.h>
#include <Adafruit_I2CRegister.h>
#include <Adafruit_MCP9600.h>
#include "secrets.h"

// ---- settings -------------------------------------------------------------
#define SDA_PIN 21                       // default I2C pins on most ESP32 dev boards; change to suit
#define SCL_PIN 22
#define MCP_ADDR 0x67
const char *HOSTNAME = "boiler-temp";    // also reachable as boiler-temp.local where mDNS works
const float TEMP_OFFSET_C = 0.0;         // calibration: added to the reading (compare with a reference thermometer)
const float MIN_VALID_C = -20.0;         // readings outside this range are reported as a fault
const float MAX_VALID_C = 300.0;
const unsigned long READ_MS = 1000;      // sensor sample period
const unsigned long STALE_MS = 10000;    // a reading older than this makes "ok" false
const unsigned long WIFI_RETRY_MS = 15000;
const unsigned long WIFI_REBOOT_MS = 600000;  // reboot if Wi-Fi has been down this long
// ---------------------------------------------------------------------------

Adafruit_MCP9600 mcp;
WebServer server(80);

bool sensorReady = false;
float tempC = NAN, coldC = NAN;
unsigned long lastGood = 0;              // millis() of the last good reading (0 = none yet)
const char *fault = "no reading yet";
unsigned long lastRead = 0, lastWifiTry = 0, wifiDownSince = 0;
bool mdnsUp = false;


void configureSensor() {
  mcp.setThermocoupleType(MCP9600_TYPE_K);
  mcp.setADCresolution(MCP9600_ADCRESOLUTION_18);
  mcp.setAmbientResolution(RES_ZERO_POINT_0625);
  mcp.setFilterCoefficient(3);           // light smoothing; 0 = off, 7 = heaviest

}

void readSensor() {
  
  if (!sensorReady) {
    if (!mcp.begin(MCP_ADDR)) { fault = "MCP9600 init failed"; return; }
    configureSensor();
    sensorReady = true;
  }
  float t = mcp.readThermocouple();
  float c = mcp.readAmbient();
  uint8_t st = mcp.getStatus();
  if (isnan(t) || isnan(c)) { fault = "read error"; return; }
  if (st & MCP960X_STATUS_INPUTRANGE) { fault = "thermocouple input out of range"; return; }
  t += TEMP_OFFSET_C;
  if (t < MIN_VALID_C || t > MAX_VALID_C) { fault = "reading out of range (check thermocouple)"; return; }
  tempC = t;
  coldC = c;
  lastGood = millis();
  fault = nullptr;
}

void handleTemp() {
  unsigned long now = millis();
  bool have = lastGood != 0;
  unsigned long age = have ? now - lastGood : 0;
  bool stale = have && age > STALE_MS;
  const char *why = fault ? fault : (stale ? "stale reading" : nullptr);
  bool ok = have && !why;

  char tc[16] = "null", tf[16] = "null", cj[16] = "null", ag[16] = "null", fl[96] = "null";
  if (have) {
    snprintf(tc, sizeof tc, "%.2f", tempC);
    snprintf(tf, sizeof tf, "%.2f", tempC * 9.0 / 5.0 + 32.0);
    snprintf(cj, sizeof cj, "%.2f", coldC);
    snprintf(ag, sizeof ag, "%lu", age);
  }
  if (why) snprintf(fl, sizeof fl, "\"%s\"", why);
  char body[320];
  snprintf(body, sizeof body,
           "{\"ok\":%s,\"temp_c\":%s,\"temp_f\":%s,\"cold_junction_c\":%s,\"age_ms\":%s,"
           "\"uptime_s\":%lu,\"rssi\":%d,\"fault\":%s}",
           ok ? "true" : "false", tc, tf, cj, ag, now / 1000, WiFi.RSSI(), fl);
  server.sendHeader("Cache-Control", "no-store");
  server.sendHeader("Access-Control-Allow-Origin", "*");
  server.send(200, "application/json", body);
}

void handleRoot() {
  char body[200];
  if (lastGood && !fault)
    snprintf(body, sizeof body, "Boiler water: %.1f C / %.1f F\nAPI: /api/temp\n", tempC, tempC * 9.0 / 5.0 + 32.0);
  else
    snprintf(body, sizeof body, "Boiler sensor fault: %s\nAPI: /api/temp\n", fault ? fault : "no reading");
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
      Serial.print("Wi-Fi Mac ");
      Serial.println(WiFi.macAddress());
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
  wifiStart();
  server.on("/", handleRoot);
  server.on("/api/temp", handleTemp);
  server.begin();
  readSensor();
}

void loop() {
  wifiService();
  server.handleClient();
  if (millis() - lastRead >= READ_MS) {
    lastRead = millis();
    readSensor();
  }
}
