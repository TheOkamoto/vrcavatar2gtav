# Expressions Radial Wheel Controls Guide (`GTAVAnimatorControls.json`)

The VRChat Animator runtime in GTA V provides an **8-sector Radial Wheel** styled after the **GTA V Weapon Wheel** (with slow motion and the signature green visual effect) and behaving like the **VRChat Expressions Menu** (submenus, toggles, buttons, Radial Puppets, and 2D/4D Puppets with avatar icons).

The first time GTA V launches with `GTAVVToon.asi`, **`GTAVAnimatorControls.json`** is automatically created in your GTA V root folder (next to `GTA5.exe`). You can edit it in any text editor and hot-reload it in-game without restarting by pressing **`F10`**.

---

## Default Controls

| Action | Keyboard + Mouse | Gamepad (PlayStation / Xbox) |
|---|---|---|
| **Open / Close Wheel** | **`F7`** (toggle) or **`MOUSE4`** (side mouse button) | **`Square` + `R2`** *(PS)* / **`B` + `RT`** or **`X` + `RT`** *(Xbox)* |
| **Navigate 8 Sectors / Adjust Puppet** | **Move mouse** | **Analog stick** (right stick) |
| **Select / Confirm** | **Left click (`MOUSE1`)** or `ENTER` | **`R2`** *(PS)* / **`RT`** *(Xbox)* |
| **Back / Close** | **Right click (`MOUSE2`)**, `BACKSPACE`, or center `BACK`/`CLOSE` | **`Circle`** *(PS)* / **`B`** *(Xbox)* |
| **Close Immediately** | **`ESC`** or **`F7`** | Repeat combo or **`Circle`/`B`** on root |
| **Hot-Reload JSON** | **`F10`** | — |

---

## Editing `GTAVAnimatorControls.json`

```json
{
  "toggle_keys": ["F7"],
  "hold_keys": ["MOUSE4"],
  "confirm_keys": ["MOUSE1", "ENTER"],
  "back_keys": ["MOUSE2", "BACKSPACE"],
  "close_keys": ["ESC"],
  "gamepad_enabled": true,
  "gamepad_combo_buttons": ["SQUARE", "B"],
  "gamepad_combo_trigger": "R2",
  "gamepad_confirm_button": "R2",
  "gamepad_back_button": "CANCEL",
  "wheel_slow_motion_scale": 0.18,
  "wheel_green_tint_strength": 0.55,
  "wheel_sound_enabled": true,
  "enable_base_layer": false,
  "mouse_sensitivity": 0.16,
  "stick_sensitivity": 0.075
}
```

### Supported Key & Button Names
- **Keyboard & Mouse:** `"A"`–`"Z"`, `"0"`–`"9"`, `"F1"`–`"F12"`, `"MOUSE1"`–`"MOUSE5"` (`"XBUTTON1"`, `"XBUTTON2"`), `"ESC"`, `"ENTER"`, `"BACKSPACE"`, `"TAB"`, `"SPACE"`, `"SHIFT"`, `"CTRL"`, `"ALT"`, or any Windows Virtual-Key code (`1`–`255`).
- **Gamepad:** `"SQUARE"` / `"X"`, `"CIRCLE"` / `"B"`, `"CROSS"` / `"A"`, `"TRIANGLE"` / `"Y"`, `"CANCEL"`, `"R2"` / `"RT"`, `"L2"` / `"LT"`, `"R1"` / `"RB"`, `"L1"` / `"LB"`, `"DPAD_UP"`, `"DPAD_DOWN"`, `"DPAD_LEFT"`, `"DPAD_RIGHT"`, or any GTA V control index (`0`–`360`).

Save the JSON file and press **`F10`** in-game to reload immediately.
