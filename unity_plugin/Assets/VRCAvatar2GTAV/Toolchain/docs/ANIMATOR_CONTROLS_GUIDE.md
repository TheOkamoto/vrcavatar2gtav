# Expressions Radial Wheel Controls Guide (`GTAVAnimatorControls.json`)

A plain-text manual of the menu (controls, slow motion, mouse feel, troubleshooting) is in [`EXPRESSION_MENU_MANUAL.txt`](EXPRESSION_MENU_MANUAL.txt).

The VRChat Animator runtime in GTA V provides an **8-sector Radial Wheel** styled after the **GTA V Weapon Wheel** (with slow motion and the signature green visual effect) and behaving like the **VRChat Expressions Menu** (submenus, toggles, buttons, Radial Puppets, and 2D/4D Puppets with avatar icons).

The first time GTA V launches with `GTAVVToon.asi`, **`GTAVAnimatorControls.json`** is automatically created in your GTA V root folder (next to `GTA5.exe`). You can edit it in any text editor and hot-reload it in-game without restarting by pressing **`F10`**.

---

## Default Controls

| Action | Keyboard + Mouse | Gamepad (PlayStation / Xbox) |
|---|---|---|
| **Open / Close Wheel** | **`F7`** (toggle) or **`MOUSE4`** (side mouse button) | **`L1` + `D-pad Down`** *(PS)* / **`LB` + `D-pad Down`** *(Xbox)* |
| **Navigate 8 Sectors / Adjust Puppet** | **Move mouse** | **Analog stick** (right stick) |
| **Slow motion on / off (wheel open)** | **`F8`** | none by default (add one with `wheel_slow_motion_toggle_keys`) |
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
  "gamepad_combo_buttons": ["L1"],
  "gamepad_combo_trigger": "DPAD_DOWN",
  "gamepad_confirm_button": "R2",
  "gamepad_back_button": "CANCEL",
  "wheel_color_follows_character": true,
  "wheel_slow_motion_enabled": true,
  "wheel_slow_motion_toggle_keys": ["F8"],
  "wheel_slow_motion_scale": 0.18,
  "wheel_green_tint_strength": 0.55,
  "wheel_sound_enabled": true,
  "enable_base_layer": false,
  "mouse_sensitivity": 0.50,
  "mouse_smoothing_ms": 70,
  "hover_hysteresis_deg": 6,
  "stick_sensitivity": 0.075
}
```

**Colours:** the wheel and the screen tint follow the character, like the Weapon Wheel: Michael blue, Franklin green, Trevor orange (`wheel_color_follows_character`; `false` keeps the green for everyone, `wheel_green_tint_strength` still sets how strong the tint is).

**Slow motion and mouse feel:** `wheel_slow_motion_enabled` turns the slow motion on or off while the wheel is open (`wheel_slow_motion_toggle_keys`, `F8` by default, flips it on the spot with the wheel open). `mouse_smoothing_ms` (`0`-`300`, default `70`) makes the pointer glide like VRChat's radial menu (`0` = raw mouse) and `hover_hysteresis_deg` (`0`-`20`, default `6`) keeps the highlight from flickering at a sector edge. `mouse_sensitivity` (`0.03`-`1.0`, default `0.50`) can also be set inside the game: the first page of the wheel has a **Mouse sensitivity** dial (shown when a sector is free, the wheel holds 8); turn it, confirm, and the value is saved into this file.

### Supported Key & Button Names
- **Keyboard & Mouse:** `"A"`–`"Z"`, `"0"`–`"9"`, `"F1"`–`"F12"`, `"MOUSE1"`–`"MOUSE5"` (`"XBUTTON1"`, `"XBUTTON2"`), `"ESC"`, `"ENTER"`, `"BACKSPACE"`, `"TAB"`, `"SPACE"`, `"SHIFT"`, `"CTRL"`, `"ALT"`, or any Windows Virtual-Key code (`1`–`255`).
- **Gamepad:** `"SQUARE"` / `"X"`, `"CIRCLE"` / `"B"`, `"CROSS"` / `"A"`, `"TRIANGLE"` / `"Y"`, `"CANCEL"`, `"R2"` / `"RT"`, `"L2"` / `"LT"`, `"R1"` / `"RB"`, `"L1"` / `"LB"`, `"DPAD_UP"`, `"DPAD_DOWN"`, `"DPAD_LEFT"`, `"DPAD_RIGHT"`, or any GTA V control index (`0`–`360`).

Save the JSON file and press **`F10`** in-game to reload immediately.

### Good to know
- A key missing from the file keeps its default. A gamepad button name that is empty or misspelled also keeps its default; it never turns into another button.
- While the wheel is open, the buttons bound to it (combo, confirm, back) and `D-pad Down` do not act in the game.
- A `GTAVAnimatorControls.json` written by an older version keeps its old values (the 1.x gamepad opener was `Square`/`B` + `R2`). Delete the file and start the game to get the 2.0 defaults.
- With `L1` / `LB` held, the game's Weapon Wheel may flash for a moment before the wheel opens. Choose another combo if it bothers you.

## Where the wheel, toggles and sounds come from (NDMF bake)

The wheel is **not** rebuilt per plugin. When *Run NDMF on the avatar first* is enabled in the Unity window (default), the exporter runs the avatar through NDMF on a throw-away clone, exactly like the VRChat upload. Everything any NDMF plugin generates (Modular Avatar merges, lilycalInventory props/folders, VRCFury hooks, ...) is then read as plain controllers, Expressions Menu and parameters (`--animator-ndmf-bake`, `layer_overrides.ndmf_bake`). A new NDMF plugin therefore works without new code. Optimisers such as Avatar Optimizer are stripped from the clone first, because they would rename the paths the GTA V export relies on. Without NDMF installed, the old offline Modular Avatar emulation is used.

Headless bake for scripted builds: `Unity.exe -batchmode -nographics -projectPath <project> -executeMethod Vrc2Gtav.Editor.Vrc2GtavNdmfBake.BatchRun -vrc2gtavJobs jobs.json` (jobs file: `{"jobs":[{"scene","avatar","output"}]}`, UTF-8).

### Sounds (`audio/` in each profile folder)

Every `AudioSource` that exists on the avatar after NDMF ran, and every clip played by a `VRCAnimatorPlayAudio` state behaviour, is exported. Unity decodes the clips (ogg, mp3, wav, ...) to 16-bit PCM WAV, the Python side copies them to `animator_profiles/<ped>/audio/` and lists them in `animator_manifest.json` (`audio.sources`, `audio.files`). In game, `GTAVVToon.asi` mixes them in a small built-in mixer (`scripts/vtoon_asi/u2r/u2r_audio_mixer.hpp`, `u2r_animator_audio.hpp`; U2R = Unity to RAGE):

- An `AudioSource` sounds while its GameObject (and every parent) is active, its component is enabled and it is not muted; `m_IsActive`, `AudioSource.m_Enabled` and `AudioSource.m_Volume` animation curves override the authored values, and a source whose animation stops driving it falls back to its default (Write Defaults behaviour). Looping sources keep running at volume 0, like Unity.
- `VRCAnimatorPlayAudio`: play/stop on state enter/exit, random or sequential clip, volume range and delay.
- Limits: sounds are 2D at their authored volume (no 3D falloff), no pitch, and clips over 96 MiB are skipped with a warning. Requires the NDMF bake (it is what carries the audio data).
- Sound check: create an empty `U2RAudioTest.flag` next to `GTA5.exe`, load a character (or press `F10`) and every clip of its bundle plays once, 2.5 s apart; `GTAVVToon.log` records the audio device, each clip and the peak level sent. Sounds that VRChat triggers by contact receivers cannot fire in GTA V, so this is how to hear them. Delete the flag afterwards.

### Dances and emotes (humanoid poses)

During the same bake, Unity plays every humanoid clip of the **Action** layer on the avatar and records the bones (20 samples per second, `*_poses.u2rp`), so the game shows Unity's own result instead of an approximation of the muscle system; `animator_poses.bin` is built from it. The 21 body bones are driven (fingers are not), and hip movement is scaled to the ped. Without the bake, only `.anim` files of the project are read, through an approximate muscle model.

`GTAVVToon.log` reports `[U2R perf]` lines (frame rate and the time the animator takes per frame), first after 10 s and then every minute.
The clip's "Based Upon" choices (original, feet, center of mass) are kept as authored. The pose is written right after the game's last pose pass of each frame (the log line ends with `pose_hook=active`), followed by the PhysBones chains, so the avatar does not tremble; on a game build where that pass is not recognised (`pose_hook=off` while dancing) the plugins fall back to their sync threads. Update `GTAVVToon.asi` and `GTAVPhysBones.asi` together.
For diagnostics, a file `U2RBurstCapture.flag` in the game folder records 600 consecutive frames of a dance to `U2RBurstCapture.bin`.

### Particle effects (`u2r_particles.json` in each profile folder)

Effects that start switched off and that your menu or animator turns on (a magic staff, for example) are read from the
avatar during the NDMF bake and simulated in game on the same ped bone. Effects that are already running when the
avatar loads are not ported.

Current limits: particles are drawn over the picture (the body and walls do not hide them), mesh particles are flat
round cards, there are no trail ribbons and nothing collides with the world.
