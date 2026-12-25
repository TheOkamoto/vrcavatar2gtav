# EnhancedModelSwitch

Automatically switch the player ped once in GTA V Enhanced Story Mode. No trainer, menu, key press, or Legacy files are required.

## Build

Run from `I:\waifuv4\VRCAvatar2GTAV_Work` with MSVC x64 Build Tools installed.

```bat
cmd.exe /d /c call repo\enhanced\asi\build_model_switch.bat --inspect
```

The batch file locates `vcvars64.bat`, compiles the ASI with the static runtime, and places the ASI, object file, and sample INI in `staging\enhanced_asi_out\`. Rebuilding preserves an existing staged INI. Omit `--inspect` to skip the export and import listings.

## Install for a test

1. Close the game. Use an Enhanced setup with an ASI loader and compatible ScriptHookV. The loader must have `ScriptHookV.dll` in memory when this ASI attaches.
2. Copy only `EnhancedModelSwitch.asi` and `EnhancedModelSwitch.ini` from the staging folder to `E:\GTAVEnhanced\`, beside the game executable.
3. Edit the INI before launching Story Mode. Use a known ped model. The script cannot check whether a model is a ped (it only uses the closed list of natives in `enhanced_model_switch.cpp`).
4. Check `E:\GTAVEnhanced\EnhancedModelSwitch.log` for the result. After testing, close the game and remove the ASI and INI. Keep or remove the log as needed.

## Configuration

```ini
[switch]
model=player_two        ; ASCII ped name or a hash such as 0x9B810FA2
delay_ms=0              ; extra wait after the world is ready (the switch waits for it by itself)
```

The script reads the INI once per ASI load. Names use lowercase JOAAT. A nonzero `0x`-prefixed 32-bit hash is used directly. A missing file, absent or empty model, or invalid numeric value skips the switch. An omitted or blank delay defaults to 20000 ms. Zero starts immediately.

The switch waits for the world by itself (no loading screen, no character switch, the player ped exists, four seconds in a row); `delay_ms` is only an extra wait on top of that.

After the delay, the script requests the model once and yields each frame for up to 10 seconds. On load it switches the model, gets the new ped, and applies default components. It releases the request even on timeout. The script then sleeps in one-second intervals with no retries or INI polling.

## Log

The ASI appends one line per step in local time, using `[YYYY-MM-DD HH:MM:SS.mmm] message`. Example lines from a successful sequence would look like this.

```text
[2026-12-17 10:00:00.012] model=player_two hash=0x9B810FA2 delay_ms=0
[2026-12-17 10:00:20.018] REQUEST_MODEL 0x9B810FA2 (player=0)
[2026-12-17 10:00:20.153] Success: switch sequence completed
[2026-12-17 10:00:20.154] Idle
```

`Success` means the native calls completed. The script cannot independently confirm the visible model. `Timeout` means the model missed the 10-second deadline. `Skipped` identifies a configuration problem or missing ScriptHookV entry points. If binding fails, no script is registered. `Failed` indicates a missing native result or invalid new ped handle.

## Visiting several models and the standard places (added after the first in-game tests)

`EnhancedModelSwitch.ini` accepts `models=a,b,c` (one game session, every model in turn; `model=a` still works). Each model visits
every `[shotN]` place: the ini `place` is `x, y, z, heading` where z is the ground (the game adds the ped's standing height itself),
`frame=body`, `frame=face` or `frame=far` (a telephoto view from 100 m) picks the camera distance. The switch waits for the world to be ready (no loading screen, no character
switch, the player ped exists for 4 s) using the same natives as the Legacy autotest, then sets the clock, removes the wanted level,
hides the radar and HUD every frame and keeps the ped still and invincible during the shots.

Test run with photos: `tools\handoff\enhanced\testar_asi.bat <name>` (outside the repo, in the work folder) deploys the ASI and ini, launches
the game once, saves one photo per shot to `videos\<name>_fotos` and removes the ini afterwards so normal play is untouched.
Known limits: scripted story phone calls still appear. Every frame of a shot carries a label at the top left (`modelo 3/6  player_two (Trevor)  foto 2/4  rosto`, a little below the overlay of the capture tools) so a photo or a video frame says which model and which scene it shows.
