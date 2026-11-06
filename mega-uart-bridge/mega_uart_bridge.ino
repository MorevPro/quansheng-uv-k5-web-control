// Transparent 38400-baud UART bridge for Quansheng Dock on Arduino Mega 2560.
// USB serial (Serial) <-> pins 18 TX1 / 19 RX1 (Serial1).
// No audio or PTT handling. Do not connect TX1 directly to a 3.3 V radio input.

void setup() {
  Serial.begin(38400);
  Serial1.begin(38400);
}

void loop() {
  while (Serial.available() > 0) {
    Serial1.write((uint8_t)Serial.read());
  }
  while (Serial1.available() > 0) {
    Serial.write((uint8_t)Serial1.read());
  }
}
