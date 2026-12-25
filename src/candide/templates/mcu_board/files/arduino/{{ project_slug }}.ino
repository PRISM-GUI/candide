// Lights the board's LED for half a second, leaves it dark for the next half, and says so on the serial port.

void setup() {
  pinMode(LED_BUILTIN, OUTPUT);
  Serial.begin(9600);
}

void loop() {
  show(true);
  show(false);
}

void show(bool lit) {
  digitalWrite(LED_BUILTIN, lit ? HIGH : LOW);
  Serial.println(lit ? "LED on" : "LED off");
  delay(500);
}
