# sensor_board

![sensor_board, iso view](../../docs/img/sensor_board.png)

Prompt: "A custom circuit board, 40 x 30 mm, that carries a microcontroller module, an IMU and a
temperature sensor, powered from USB, with four mounting holes, plus a printed case with a snap
lid. Budget $40."

- Board: FR-4, 40 x 30 x 1.6 mm, four M2 holes at (+-17, +-12). XIAO RP2040 (USB-C is the power
  input), GY-521 MPU-6050 on I2C, DS18B20 on one-wire. Every net is a board trace (`trace=True`).
- Checked: nets clean (`wire check`), modules on the board (`wire board --on board`), KiCad net
  list (`wire kicad`), board priced by `make` as a PCB ($12 for five with shipping, estimate),
  case clears the board by 0.6 mm and the lid clears it by 1.4 mm, lid hooks at 2.3 % strain of
  4 % (`calc snap_fit_strain`), $38.18 of $40, report without gaps.
- Not done: gerbers for this 40 x 30 board part. `wire board --gerber` writes a board house's files
  (outline, holes, and, where pins have a `pos`, pads and routed copper) for a carrier it generates,
  here 43.4 x 50.7 mm with outline and drill only, as these modules give no pin positions (run
  2026-12-12). The XIAO, DS18B20 and screw prices are remembered, not read (offers marked estimate).
