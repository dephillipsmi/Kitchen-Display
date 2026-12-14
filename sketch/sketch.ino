#include <Arduino_Modulino.h>
#include <Arduino_RouterBridge.h>

ModulinoThermo thermo;
ModulinoDistance distance;

// Returns "tempC,humidity,distance_mm" (distance -1 = no reading)
String read_sensors() {
  float t = thermo.getTemperature();
  float h = thermo.getHumidity();
  int d = distance.available() ? (int)distance.get() : -1;
  return String(t, 1) + "," + String(h, 0) + "," + String(d);
}

void setup() {
  Bridge.begin();
  Modulino.begin();
  thermo.begin();
  distance.begin();
  Bridge.provide("read_sensors", read_sensors);
}

void loop() {}
