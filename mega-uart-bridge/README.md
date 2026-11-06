# Optional Arduino Mega UART bridge

The Mega 2560 bridges USB serial to the radio's 38400 baud UART. It does not carry audio. The TV box can use a compatible serial adapter instead.

Connect Mega pin 18 (TX1) to the radio RX contact, the sleeve of the 3.5 mm plug, through a 5 V to 3.3 V level shifter. A 1 kΩ series resistor and 2 kΩ resistor to ground form a suitable divider. Connect the radio TX contact, the ring of the 2.5 mm plug, to Mega pin 19 (RX1). Connect the 2.5 mm sleeve to Mega GND. The 3.5 mm sleeve is **not** ground. Never connect Mega TX1 directly to the radio input.

Install [PlatformIO](https://platformio.org/install), then run `pio run` and `pio run -t upload` in this directory. Set `upload_port` in `platformio.ini` if automatic port detection fails.
