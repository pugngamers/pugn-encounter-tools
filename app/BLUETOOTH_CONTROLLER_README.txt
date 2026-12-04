PokéBot Turbo 2.1.1 — AllyBluetoothPad v0.5 integration

On the receiving Windows computer, open your game in Manual mode. Under
Emulator > Controller input choose one input path:
- Auto (default): XInput first, then a generic Windows joystick.
- Xbox / XInput: local Ally controls or the companion receiver's optional Xbox
  mode (requires an existing functioning ViGEmBus installation for the latter).
- Bluetooth generic HID: native BLE gamepad if Windows exposes it via WinMM.
  Open joy.cpl first and confirm the buttons and POV hat register. Disconnect
  unrelated generic controllers: this backend selects the first usable device.
- Keyboard receiver only: use the v0.5 receiver's GBA keyboard mode; the default
  PokéBot keys already match it (X, Z, A, S, Return, BackSpace and arrow keys).
  If your existing key bindings are customized, check profiles/keys.yml.

The mode selection is per running emulator session, with Auto at next startup.
Click/tap the game window to focus it. Generic HID buttons 1/2/5/6/7/8 map to
A/B/L/R/Select/Start; hat maps to movement; button 4 (Y) toggles fullscreen.
XInput Y still toggles fullscreen. Keyboard receiver mode uses F11 (if mapped
by the receiver) or touchscreen double tap for fullscreen. No additional
Bluetooth software or drivers are installed by PokéBot.

Pair/connect using the separate AllyBluetoothPad v0.5 project first. Its Windows
build and physical Bluetooth transport have not been validated in this environment.
The new generic path uses Windows WinMM joystick APIs; registration and mapping
can vary by device/Windows driver. If joy.cpl doesn't see it, try the project's
GBA keyboard receiver rather than disabling Windows security. Native generic
support is not a guarantee that the Ally can advertise as a working BLE HID device.
Use a disposable save first; test press, release, diagonals, focus loss,
disconnect, Y and the Manual-to-automation transition. Avoid simultaneous input
sources. Seven offline Python tests passed; no Windows hardware test performed.
