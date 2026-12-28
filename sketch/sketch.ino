#include <Arduino_Modulino.h>
#include <Arduino_RouterBridge.h>

ModulinoThermo thermo;
ModulinoDistance distance;

// PIR motion sensor output on D14 (3.3 V logic; HIGH = motion).
const int PIR_PIN = 14;

// Returns "tempC,humidity,distance_mm,pir" (distance -1 = no reading, pir 1 = motion)
String read_sensors() {
  float t = thermo.getTemperature();
  float h = thermo.getHumidity();
  int d = distance.available() ? (int)distance.get() : -1;
  int m = digitalRead(PIR_PIN) == HIGH ? 1 : 0;
  return String(t, 1) + "," + String(h, 0) + "," + String(d) + "," + String(m);
}

void setup() {
  pinMode(PIR_PIN, INPUT);
  Bridge.begin();
  Modulino.begin();
  thermo.begin();
  distance.begin();
  Bridge.provide("read_sensors", read_sensors);
}

void loop() {}
