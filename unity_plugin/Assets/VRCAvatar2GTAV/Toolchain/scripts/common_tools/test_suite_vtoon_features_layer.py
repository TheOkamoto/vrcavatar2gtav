"""Source-only checks for the per-feature lilToon modules (vtoon_<feature>.py), called from the PhysBones/Unity suite."""

import os
import tempfile
from pathlib import Path


def _flat_light_checks(print_status_result) -> bool:
    import vtoon_profile_helper as vtp

    asi_dir = Path(__file__).resolve().parent.parent / "vtoon_asi"
    passed = vtp.DEFAULT_GLOBAL_CONFIG.get("flat_light") == "1.00"
    passed &= '"flat_light"' in (asi_dir / "vtoon_config.hpp").read_text(encoding="utf-8")
    for shader_name in ("vtoon_overlay_hlsl.hpp", "vtoon_shaders_hlsl.hpp"):  # opaque pass and ped_alpha pass
        shader = (asi_dir / shader_name).read_text(encoding="utf-8")
        passed &= "dot(dirAxis, lightNormal)" in shader and "lightNormal.z + gLightNaturalAmbient0.w" in shader
    overlay = (asi_dir / "vtoon_overlay_hlsl.hpp").read_text(encoding="utf-8")  # G-buffer occlusion, natural and artificial
    passed &= "natTmp = lerp(natTmp, natFlat" in overlay and "artTmp = lerp(artTmp, artFlat" in overlay
    return print_status_result("VToon lighting: one light colour per view, faces are not modelled by the ambient", passed, "")


def _terminal_progress_checks(print_status_result) -> bool:
    import os
    from unittest.mock import patch

    with patch("terminal_progress.shutil.get_terminal_size", return_value=os.terminal_size((80, 8))) as size:
        result = _check_terminal_output(size)
    return print_status_result(*result)


def _check_terminal_output(size) -> tuple:
    import io
    import os
    import re
    import subprocess
    import sys
    import time
    from unittest.mock import patch
    import terminal_progress

    class Screen(io.TextIOBase):
        """A fixed viewport with scrollback. Setting margins also homes the cursor."""

        def __init__(self) -> None:
            self.rows, self.history = [], []
            self.row = self.col = 0
            self.resize(*size.return_value)

        def resize(self, columns, lines):
            size.return_value = os.terminal_size((columns, lines))
            self.rows = (self.rows + [""] * lines)[:lines]
            self.bottom = lines - 1
            self.row = min(self.row, self.bottom)

        def isatty(self) -> bool:
            return True

        def advance_row(self):
            if self.row == self.bottom:
                self.history.append(self.rows.pop(0))
                self.rows.insert(self.bottom, "")
            else:
                self.row = min(self.row + 1, len(self.rows) - 1)

        def write(self, text: str) -> int:
            index = 0
            while index < len(text):
                char = text[index]
                if text.startswith("\x1b7", index):
                    self.saved = self.row, self.col
                    index += 2
                    continue
                if text.startswith("\x1b8", index):
                    self.row, self.col = self.saved
                    index += 2
                    continue
                if text.startswith("\x1bD", index):  # index, without a carriage return
                    self.advance_row()
                    index += 2
                    continue
                if char == "\x1b":
                    found = re.match(r"\x1b\[([0-9;]*)([A-Za-z])", text[index:])
                    if found.group(2) == "K" and found.group(1) == "2":
                        self.rows[self.row] = ""
                    elif found.group(2) == "A":
                        self.row = max(0, self.row - int(found.group(1) or 1))
                    elif found.group(2) == "H":
                        row, col = map(int, found.group(1).split(";"))
                        self.row, self.col = min(row, len(self.rows)) - 1, col - 1
                    elif found.group(2) == "r":
                        self.row = self.col = 0
                        self.bottom = len(self.rows) - 1
                        if found.group(1):
                            top, bottom = map(int, found.group(1).split(";"))
                            assert top == 1 and top < bottom <= len(self.rows)
                            self.bottom = bottom - 1
                    index += len(found.group(0))
                    continue
                if char == "\n":
                    self.col = 0
                    self.advance_row()
                elif char == "\r":
                    self.col = 0
                else:
                    line = self.rows[self.row].ljust(self.col)
                    self.rows[self.row] = line[: self.col] + char + line[self.col + 1:]
                    self.col += 1
                index += 1
            return len(text)

        def shown(self) -> list:
            return [line.rstrip() for line in self.rows]

    screen, copy = Screen(), io.StringIO()
    bar = terminal_progress.ProgressBarStream(screen, lambda: "Progress", mirror=copy)
    pinned = []

    def put(text: str) -> None:
        bar.write(text)
        heads = [pos for pos, line in enumerate(screen.shown()) if re.search(r"Progress: \[ *\d+%\]", line)]
        pinned.append(heads == [len(screen.rows) - 1] and screen.row <= screen.bottom == len(screen.rows) - 2)

    put("[PROGRESS pct=1.0] start\n")
    early = screen.row == 1 and screen.rows[0] == "start"
    screen.resize(80, 10)
    bar.redraw()  # height only, identical frame
    resized = screen.bottom == 8 and "Progress:" in screen.rows[-1] and not screen.rows[7]
    screen.resize(80, 10)  # a move can reset the margins without changing the size
    put("plain line\n")
    screen.resize(60, 7)
    put("[PROGRESS pct=30.0] stage\n")
    resized &= len(screen.rows[-1]) < 60
    for percent in (10, 40, 70):
        put(f"\r  [PROGRESSO] copy {percent}.0%".ljust(50))
        pinned.append(f"copy {percent}.0%" in screen.rows[-2])
    screen.resize(60, 8)
    bar.flush()
    resized &= "copy 70.0%" in screen.rows[-2] and "Progress:" in screen.rows[-1]
    put("\r  [PROGRESSO] copy 100.0%".ljust(50) + "\n")
    put("after the counter\n")
    put("[PROGRESS pct=20.0] behind\n")  # the bar never goes back
    never_back = int(bar._pct or 0) == 30
    suite_bar, suite_stream = terminal_progress._active, terminal_progress._stream_children  # the suite runs under a bar too: put it back
    terminal_progress._active, terminal_progress._stream_children = bar, True
    child_python = [sys.executable, "-X", "utf8", "-B", "-c"]
    try:
        child = "import sys\nfor n in range(3): print('child', n, flush=True)\nprint('[PROGRESS pct=90.0] from child', flush=True)"
        terminal_progress.run_child([*child_python, child], stdin=subprocess.DEVNULL, check=True)
        pinned.append("from child" in screen.rows[-3] and "[ 90%]" in screen.rows[-1])
    finally:
        terminal_progress._active, terminal_progress._stream_children = suite_bar, suite_stream
    put("[PROGRESS pct=99.5] last\n")
    last_row = screen.shown()[-1]
    solid = "\u2588" in last_row and "#" not in last_row and "[ 99%]" in last_row
    bar.finish()
    rows = screen.history + screen.shown()
    restored = screen.bottom == len(screen.rows) - 1 and screen.row > 0 and screen.rows[screen.row - 1] == "last" and screen.col == 0
    kept = all(any(want in row for row in rows) for want in ("start", "plain line", "copy 100.0%", "after the counter", "child 0", "child 2", "from child", "last"))
    clean = (
        not any(old in row for row in rows for old in ("copy 10.0%", "copy 40.0%", "copy 70.0%"))  # old counter states are replaced
        and "pct=" not in "".join(rows)
        and "\x1b" not in copy.getvalue()
        and "copy 100.0%" in copy.getvalue()
        and "from child" in copy.getvalue()
        and not any(re.search(r"Progress: \[", row) for row in rows)  # finish removes the bar
    )
    class Tty(io.StringIO):
        def isatty(self) -> bool:
            return True

    state = (terminal_progress._active, terminal_progress._stream_children, terminal_progress._steps_done,
             terminal_progress._steps_expected, terminal_progress._can_pin_line, sys.stdout, sys.stderr, os.environ.get("VRC2GTAV_LOG_FILE"),
             terminal_progress._overall)
    try:
        # a pipe is not a terminal (the Unity window): no bar, same text, run_child is a plain subprocess.run
        terminal_progress._active, sys.stdout = None, io.StringIO()
        with terminal_progress.progress_bar(lambda: "Progress") as inactive:
            print("[PROGRESS pct=5.0] x")
        piped = sys.stdout.getvalue()
        quiet = terminal_progress.run_child([*child_python, "pass"], check=True).returncode == 0
        no_terminal = inactive is None and piped == "[PROGRESS pct=5.0] x\n" and quiet
        sys.stdout = Tty()
        with patch.dict(os.environ, {terminal_progress.DISABLE_ENV_VAR: "1"}):
            with terminal_progress.progress_bar(lambda: "Progress") as disabled:
                print("[PROGRESS pct=5.0] x")
        no_terminal &= disabled is None and sys.stdout.getvalue() == piped
        # only finished work moves the bar: two of four steps = 50 %, and waiting does not change it (a stuck step must show as stuck)
        probe = terminal_progress.ProgressBarStream(io.StringIO(), lambda: "Progress")
        terminal_progress._active = probe
        terminal_progress.set_overall(0, 1)  # alone: inside the two-run suite the bar counts both runs
        terminal_progress.expect_steps(4)
        terminal_progress.step()
        terminal_progress.step()
        honest = int(probe._pct or 0) == 50
        time.sleep(0.6)
        honest = honest and int(probe._pct or 0) == 50
        # one bar for several runs (the six suite runs): run 2 of 4 starts at 25 % and ends at 50 %
        terminal_progress.set_overall(1, 4)
        overall_ok = [terminal_progress.overall_percent(share) for share in (0.0, 0.5, 1.0)] == [25.0, 37.5, 50.0]
        # a failing child behaves like subprocess.run: CalledProcessError with the code, or the code when not checked
        terminal_progress._active, terminal_progress._stream_children = probe, True
        failing = [*child_python, "import sys; sys.exit(3)"]
        child_code = terminal_progress.run_child(failing).returncode
        try:
            terminal_progress.run_child(failing, check=True)
            raised = False
        except subprocess.CalledProcessError as error:
            raised = error.returncode == 3
        child_ok = child_code == 3 and raised
        # a bad log path never stops the build; the screen is restored afterwards
        terminal_progress._active, terminal_progress._can_pin_line = None, lambda _stream: True
        sys.stdout, sys.stderr = Tty(), io.StringIO()
        os.environ["VRC2GTAV_LOG_FILE"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "no_such_dir", "log.txt")
        screen_out = sys.stdout
        with terminal_progress.progress_bar(lambda: "Progress") as pinned_bar:
            print("[PROGRESS pct=10.0] inside")
        log_ok = pinned_bar is not None and "inside" in screen_out.getvalue() and sys.stdout is screen_out  # and the screen is back to what it was
        os.environ.pop("VRC2GTAV_LOG_FILE")
        for error in (RuntimeError, KeyboardInterrupt):
            sys.stdout = interrupted = Screen()
            interrupted.row = interrupted.bottom
            interrupted.rows[-2] = "previous"
            try:
                with terminal_progress.progress_bar(lambda: "Progress"):
                    print("partial", end="", flush=True)
                    terminal_progress.feed("[PROGRESS pct=1]")
                    print(" line", end="", flush=True)
                    restored &= interrupted.bottom == len(interrupted.rows) - 2
                    raise error()
            except error:
                restored &= sys.stdout is interrupted and interrupted.bottom == len(interrupted.rows) - 1
                restored &= interrupted.rows[-4:] == ["previous", "partial line", "", ""] and interrupted.row == interrupted.bottom - 1
    finally:
        (terminal_progress._active, terminal_progress._stream_children, terminal_progress._steps_done,
         terminal_progress._steps_expected, terminal_progress._can_pin_line, sys.stdout, sys.stderr, saved_log,
         terminal_progress._overall) = state
        if saved_log is None:
            os.environ.pop("VRC2GTAV_LOG_FILE", None)
        else:
            os.environ["VRC2GTAV_LOG_FILE"] = saved_log
    # finish() leaves nothing that would hide the next bar; a narrow terminal never wraps the bar line
    output = Screen()
    again = terminal_progress.ProgressBarStream(output, lambda: "Progress")
    again.write("[PROGRESS pct=10.0] a\n")
    again.write("unfinished")
    again.finish()
    again.write("[PROGRESS pct=20.0] b\n")
    came_back = output.rows[:3] == ["a", "unfinished", "b"] and "[ 20%]" in output.rows[-1]
    output.resize(20, 7)
    again.redraw()
    narrow = output.rows[-1]
    again.finish()
    fits = 0 < len(narrow) <= 19
    passed = all(pinned) and early and resized and restored and solid and never_back and kept and clean and honest and overall_ok and no_terminal and child_ok and log_ok and came_back and fits
    return (
        "Terminal progress bar: pinned from start to end (lines, in-place counter, child process), solid bar, plain log copy",
        passed,
        f"pinned={sum(pinned)}/{len(pinned)} early={early} resized={resized} restored={restored} solid={solid} back={never_back} kept={kept} clean={clean} honest={honest} overall={overall_ok} pipe={no_terminal} child={child_ok} log={log_ok} fin={came_back} narrow={fits}",
    )


def _radial_sensitivity_puppet_checks(print_status_result) -> bool:
    """The wheel offers the mouse sensitivity as a radial puppet on the root page, applies it live and saves only that number."""
    u2r_dir = Path(__file__).resolve().parent.parent / "vtoon_asi" / "u2r"
    settings = (u2r_dir / "u2r_radial_settings.hpp").read_text(encoding="utf-8")
    menu = (u2r_dir / "u2r_radial_menu.hpp").read_text(encoding="utf-8")
    autotest = (u2r_dir / "u2r_animator_autotest.hpp").read_text(encoding="utf-8")
    passed = 'kRadialMouseSensitivityParam = "__vtoon_mouse_sensitivity"' in settings and "ctrl.typeId = 203;" in settings
    passed &= "kRadialMouseSensitivityMin = 0.03f" in settings and "kRadialMouseSensitivityMax = 1.0f" in settings  # same clamp as the mouse_sensitivity key
    passed &= 'keyText = "\\"mouse_sensitivity\\""' in settings and "MoveFileExA(" in settings and "MOVEFILE_REPLACE_EXISTING" in settings
    passed &= '#include "u2r_radial_settings.hpp"' in menu
    # root page only, and only with a free sector (the wheel holds 8)
    passed &= "if (pageStack_.size() <= 1u && !currentPage_.controls.empty() && currentPage_.controls.size() < 8u) {" in menu and "push_back(MakeMouseSensitivityControl());" in menu
    passed &= "puppetVal_ = IsMouseSensitivityControl(ctrlRef) ? bindings_.mouseSensitivity" in menu  # the dial starts at the current value
    passed &= "bindings_.mouseSensitivity = puppetVal_;" in menu and "void ApplyRadialPuppetValue()" in menu
    passed &= menu.count("SaveMouseSensitivityIfActive();") == 2  # leaving the puppet and closing the wheel with it open
    passed &= menu.count("ApplyRadialPuppetValue();") >= 2  # pointer and autotest
    passed &= '"puppet_value"' in autotest and "AutotestSetPuppetValue(shotSpec.puppetValue)" in autotest
    passed &= len([line for line in menu.splitlines() if line.strip() and not line.lstrip().startswith("//")]) <= 1000
    # review fixes: blanks incl. line breaks after the colon, the key is only a quoted name followed by a colon, no stray .tmp,
    # the dial opens at the current value, no entry without avatar controls, a scripted test never rewrites the user's JSON
    passed &= "inline bool IsJsonBlank(char chr)" in settings and "text[afterKey] == ':'" in settings and "DeleteFileA(tmpPath.c_str())" in settings
    passed &= "MouseSensitivityDialPointer(puppetVal_, cursorX_, cursorY_)" in menu and "!currentPage_.controls.empty() && currentPage_.controls.size() < 8u" in menu
    passed &= "!gameRootDir_.empty() && !autotestOverride_" in menu
    passed &= "CloseWheel(natives);  // while still in test mode" in menu
    # a long centre title (the puppet name, the avatar name) breaks onto a second line like VRChat; one width both measures and draws
    overlay = (u2r_dir / "u2r_radial_overlay.hpp").read_text(encoding="utf-8")
    passed &= "kTitleWidth = 224" in overlay and "RECT wrapped{0, 0, kTitleWidth, 0};" in overlay and "if (titleLines == 2) {" in overlay
    # F8 flips the slow motion with the wheel open and undoes the time scale it applied; a test shot can keep the real keyboard (`allow_input`)
    passed &= "slowMotionLive_ = !slowMotionLive_;" in menu and "natives.Call(kNativeSetTimeScale, 1.0f);" in menu
    passed &= '" slow=" + (slowMotionLive_ ? "ON" : "OFF") + " scaleApplied="' in menu
    hud = (u2r_dir.parent / "vtoon_debug_hud.hpp").read_text(encoding="utf-8")
    passed &= "radialMenu.Tick(natives_, !animTestActive || animAutoTest.WantsUserInput());" in hud and '"allow_input"' in autotest
    return print_status_result("Radial menu: mouse sensitivity puppet on the root page (free sector only), live, saved into GTAVAnimatorControls.json", passed, "")


def _rain_wetness_checks(print_status_result) -> bool:
    import vtoon_profile_helper as vtp

    asi_dir = Path(__file__).resolve().parent.parent / "vtoon_asi"
    config = (asi_dir / "vtoon_config.hpp").read_text(encoding="utf-8")
    hook = (asi_dir / "vtoon_d3d11_hook.hpp").read_text(encoding="utf-8")
    shaders = (asi_dir / "vtoon_shaders_hlsl.hpp").read_text(encoding="utf-8")
    wet = (asi_dir / "vtoon_wet_hlsl.hpp").read_text(encoding="utf-8")
    transfer = (asi_dir / "vtoon_light_transfer_hlsl.hpp").read_text(encoding="utf-8")

    def body_of(source: str, signature: str) -> str:
        """Text from `signature` to the next top-level function, so the checks cannot match another pass by accident."""
        start = source.find(signature)
        if start < 0:
            return ""
        end = source.find("\nPedGbufOutput ", start + 1) if "PedGbufOutput" in signature else source.find("\nfloat4 MainForwardAlpha", start + 1)
        return source[start:end if end > 0 else len(source)]

    gbuffer_pass = body_of(shaders, "PedGbufOutput MainPedGBuffer(")
    alpha_start = shaders.find("MainForwardAlpha(")
    alpha_pass = shaders[alpha_start:] if alpha_start >= 0 else ""
    passed = vtp.DEFAULT_GLOBAL_CONFIG.get("rain_wetness") == "1.00"
    passed &= '"rain_wetness"' in config and "drawTint[0] = runtimeConfig_.rainWetness" in hook and "lightParams[1] = runtimeConfig_.rainWetness" in hook
    passed &= shaders.count('#include "vtoon_wet_hlsl.hpp"') == 2  # opaque G-buffer pass and ped_alpha pass
    passed &= bool(gbuffer_pass) and bool(alpha_pass)
    # both ped passes: rain, water, darker richer albedo, more gloss
    for ped_pass, wet_source in ((gbuffer_pass, "drawTint.x"), (alpha_pass, "lightParams.y")):
        passed &= f"VToonRainWet(gDynamicBakesAndWetness.z, {wet_source})" in ped_pass
        passed &= "VToonWaterWet(pedPadBefore[0]," in ped_pass and "VToonWetAlbedo(" in ped_pass and "VToonWetGloss(" in ped_pass
    passed &= alpha_pass.find("float rainWet =") < alpha_pass.find("float specHairMask") and alpha_pass.find("float rainWet =") >= 0  # declared before use
    passed &= "saturate(gameWet)" in wet and "float VToonWaterWet(" in wet and "kVToonPedOriginAboveFeet" in wet
    # after the water: the flag and the first height are gone, the second height and the amount keep the drying curve (measured on the beach)
    passed &= "float stillDamp = 1.0 - smoothstep(gameWater.y - 0.04, gameWater.y + 0.04, heightAboveFeet);" in wet
    passed &= "(flag * below + (1.0 - flag) * stillDamp) * amount" in wet and "float amount = saturate(gameWater.w);" in wet
    passed &= "!shotSpec.keepWet" in (asi_dir / "u2r" / "u2r_animator_autotest.hpp").read_text(encoding="utf-8")
    # water: the G-buffer pass has no world position, so the height comes from the wvp matrix and the viewport (top + height); the alpha pass has worldPos
    passed &= "VToonHeightFromScreen(worldViewProjMtx[3], worldViewProjMtx[2], inputData.svPosition.y - drawTint.y, drawTint.z)" in gbuffer_pass
    passed &= "inputData.worldPos.z - worldMtx[3].z" in alpha_pass
    passed &= 0 <= shaders.find("cbuffer rage_matrices : register(b1)") < shaders.find("PedGbufOutput MainPedGBuffer(")  # b1 is declared for the G-buffer pass
    passed &= "RSGetViewports" in hook and "drawTint[1] = (viewportCount > 0u) ? viewport.TopLeftY" in hook and "drawTint[2] = (viewportCount > 0u) ? viewport.Height" in hook
    # light transfer samples the neighbour albedo with the same wet look, else the darkening counts twice near opaque strands
    passed &= "VToonWetAlbedo(saturate(diffuseTex.SampleLevel(diffuseSamp, tapUv, albedoLod)" in transfer and "rainWet, shadedHdr, xferConfidence" in alpha_pass
    return print_status_result("VToon wet: rain and water (below the game's wet height, then drying by the game's amount) darken and shine both ped passes and the light transfer, ini rain_wetness scales it", passed, "")


def run_vtoon_feature_checks(print_status_result) -> bool:
    """Main Color 2nd / 3rd bake: decal clip, angle-free UV, colour-only layer, skipped UV modes."""
    import numpy
    from PIL import Image

    import vtoon_main_layers

    suite_passed = True
    grid_u = numpy.array([[0.25, 0.75]], dtype=numpy.float32)
    grid_v = numpy.array([[0.25, 0.75]], dtype=numpy.float32)
    same_u, same_v = vtoon_main_layers.decal_uv(grid_u, grid_v, (1.0, 1.0, 0.0, 0.0), 0.0, {})
    turned_u, turned_v = vtoon_main_layers.decal_uv(grid_u, grid_v, (1.0, 1.0, 0.0, 0.0), 3.14159265, {})
    copied_u, _copied_v = vtoon_main_layers.decal_uv(grid_u, grid_v, (1.0, 1.0, 0.0, 0.0), 0.0, {"ShouldCopy": True})
    with tempfile.TemporaryDirectory() as layer_dir:
        Image.new("RGBA", (4, 4), (255, 255, 255, 255)).save(white_png := str(Path(layer_dir) / "white.png"))
        decal_info = {
            "floats": {"_UseMain2ndTex": 1.0, "_Main2ndTexIsDecal": 1.0, "_UseMain3rdTex": 1.0, "_Main3rdTex_UVMode": 1.0},
            "colors": {"_Color2nd": (1.0, 0.0, 0.0, 1.0), "_Color3rd": (0.0, 1.0, 0.0, 1.0)},
            "tex_envs": {"_Main2ndTex": {"path": white_png, "scale": (2.0, 2.0), "offset": (0.0, 0.0)},
                         "_Main3rdTex": {"path": white_png, "scale": (1.0, 1.0), "offset": (0.0, 0.0)}},
        }
        decal_rgb, _decal_alpha = vtoon_main_layers.bake_main_layers(numpy.zeros((8, 8, 3), numpy.float32), numpy.full((8, 8, 1), 255.0), decal_info, True)
    tint_info = {"floats": {"_UseMain2ndTex": 1.0, "_Main2ndTexAlphaMode": 2.0}, "colors": {"_Color2nd": (0.0, 0.0, 1.0, 0.5)}, "tex_envs": {}}
    tint_rgb, tint_alpha = vtoon_main_layers.bake_main_layers(numpy.zeros((2, 2, 3), numpy.float32), numpy.full((2, 2, 1), 255.0), tint_info, True)
    layers_ok = (
        numpy.allclose(same_u, grid_u) and numpy.allclose(same_v, grid_v)
        and numpy.allclose(turned_u, [[0.75, 0.25]], atol=1e-4) and numpy.allclose(turned_v, [[0.75, 0.25]], atol=1e-4)
        and numpy.allclose(copied_u, [[0.75, 0.75]])
        and decal_rgb[7, 0, 0] > 0.99 and decal_rgb[0, 7, 0] < 0.01  # decal only in the bottom-left quarter (uv 0..0.5)
        and float(decal_rgb[..., 1].max()) < 0.01  # UV1 layer is not baked on UV0
        and numpy.allclose(tint_rgb[..., 2], 1.0) and numpy.allclose(tint_alpha, 127.5)  # texture-less colour layer
    )
    suite_passed &= print_status_result(
        "Main Color 2nd/3rd: lilToon decal UV (angle, Copy), decal clipped once, colour-only layer, alpha mode, UV1 layer skipped",
        layers_ok,
        f"decal_corner={decal_rgb[7, 0].round(2).tolist()} far={decal_rgb[0, 7].round(2).tolist()} tint={tint_rgb[0, 0].round(2).tolist()} alpha={float(tint_alpha[0, 0, 0])}",
    )
    suite_passed &= _fur_checks(print_status_result)
    suite_passed &= _slot_variant_checks(print_status_result)
    suite_passed &= _material_role_checks(print_status_result)
    suite_passed &= _matcap_tile_checks(print_status_result)
    suite_passed &= _glitter_checks(print_status_result)
    suite_passed &= _emission_anim_checks(print_status_result)
    suite_passed &= _outline_texture_checks(print_status_result)
    suite_passed &= _neck_hold_checks(print_status_result)
    suite_passed &= _flat_light_checks(print_status_result)
    suite_passed &= _rain_wetness_checks(print_status_result)
    suite_passed &= _radial_sensitivity_puppet_checks(print_status_result)
    suite_passed &= _terminal_progress_checks(print_status_result)
    suite_passed &= _gem_checks(print_status_result)
    suite_passed &= _shadow_model_checks(print_status_result)
    suite_passed &= _warp_shadow_checks(print_status_result)
    suite_passed &= _hlsl_literal_size_checks(print_status_result)
    suite_passed &= _packaged_asi_checks(print_status_result)
    suite_passed &= _micro_normal_checks(print_status_result)
    return suite_passed


def _matcap_tile_checks(print_status_result) -> bool:
    """Own main MatCap per slot: grid tile shared with MatCap 2nd, deduplicated, and different MatCaps never share a slot."""
    from PIL import Image

    import vtoon_matcap2nd
    import vtoon_slot_variants

    with tempfile.TemporaryDirectory() as cap_dir:
        Image.new("RGB", (8, 8), (255, 0, 0)).save(red_png := Path(cap_dir) / "red.png")
        Image.new("RGB", (8, 8), (0, 0, 255)).save(blue_png := Path(cap_dir) / "blue.png")
        tile_slots = {0: {}, 7: {}, 9: {}}
        wide_img = vtoon_matcap2nd.attach_matcap2nd_grid(Image.new("RGB", (512, 512)), {0: red_png}, tile_slots, {0: blue_png, 7: red_png, 9: None})
        tile_px = vtoon_matcap2nd.TILE_PX
        main_path = vtoon_matcap2nd.matcap_main_texture_from_mat(
            {"floats": {"_UseMatCap": 1.0}, "tex_guids": {"_MatCapTex": "cap"}}, lambda tex_guid: str(blue_png))
        off_path = vtoon_matcap2nd.matcap_main_texture_from_mat({"floats": {}, "tex_guids": {"_MatCapTex": "cap"}}, lambda tex_guid: str(blue_png))
        split_slots = vtoon_slot_variants.assign_variant_slots([
            {"slot_type": 0, "area": 0.3, "fields": {"rim_border": 0.5}, "matcap_tex": red_png},
            {"slot_type": 0, "area": 0.2, "fields": {"rim_border": 0.5}, "matcap_tex": blue_png},
            {"slot_type": 0, "area": 0.1, "fields": {"rim_border": 0.5}, "matcap_tex": red_png},
        ])
        tiles_ok = (
            wide_img.size == (1024, 512) and tile_slots[0] == {"matcap2nd_tile": 0.0, "matcap_tile": 1.0}
            and tile_slots[7] == {"matcap_tile": 0.0} and tile_slots[9] == {}  # same texture reuses tile 0, no texture keeps the quadrant
            and wide_img.getpixel((512 + tile_px + 4, 4)) == (0, 0, 255)
            and main_path == blue_png and off_path is None and split_slots == [0, 9, 0]
        )
    return print_status_result(
        "VToon own MatCap per slot: main MatCap tiles in the shared grid (deduplicated), different MatCap textures get different slots",
        tiles_ok,
        f"slots={tile_slots} split={split_slots}",
    )


def _glitter_checks(print_status_result) -> bool:
    """lilToon Glitter fields: HDR colour, params, off state fixed, tiling rescaled to the atlas region."""
    import vtoon_glitter

    glitter_mat = {"floats": {"_UseGlitter": 1.0, "_GlitterSensitivity": 8.25, "_GlitterShadowMask": 1.0},
                   "colors": {"_GlitterColor": (2.0, 2.0, 2.0, 1.0), "_GlitterParams1": (256.0, 128.0, 0.9, 400.0),
                              "_GlitterParams2": (0.001, 0.5, 0.25, 0.1)}}
    glitter_fields = vtoon_glitter.glitter_fields_from_mat(glitter_mat)
    vtoon_glitter.glitter_tiling_to_atlas(glitter_fields, 0.25, 0.5)
    uv1_fields = vtoon_glitter.glitter_fields_from_mat({"floats": {"_UseGlitter": 1.0, "_GlitterUVMode": 1.0}})
    glitter_ok = (
        abs(glitter_fields["glitter_color"][0] - 2.0 ** 2.2) < 1e-6 and glitter_fields["glitter_color"][3] == 1.0
        and glitter_fields["glitter_tiling"] == (1024.0, 256.0) and glitter_fields["glitter_size"] == 0.9
        and glitter_fields["glitter_contrast"] == 400.0 and glitter_fields["glitter_angle"] == 0.5
        and glitter_fields["glitter_light_direction"] == 0.25 and glitter_fields["glitter_random_color"] == 0.1
        and glitter_fields["glitter_sensitivity"] == 8.25 and glitter_fields["glitter_shadow_mask"] == 1.0
        and uv1_fields["glitter_color"][3] == 0.0 and uv1_fields == vtoon_glitter.glitter_fields_from_mat({})
    )
    # _GlitterColorTex: a mask that is white on a quarter of the texture leaves a quarter of the glitter colour
    from PIL import Image

    with tempfile.TemporaryDirectory() as tmp_dir:
        mask_path = Path(tmp_dir) / "glitter_mask.png"
        mask_img = Image.new("RGBA", (64, 64), (0, 0, 0, 255))
        mask_img.paste((255, 255, 255, 255), (0, 0, 32, 32))
        mask_img.save(mask_path)
        masked_fields = vtoon_glitter.glitter_fields_from_mat({**glitter_mat, "tex_guids": {"_GlitterColorTex": "mask_guid"}})
        vtoon_glitter.glitter_color_tex_scale(masked_fields, {"tex_guids": {"_GlitterColorTex": "mask_guid"}}, lambda tex_guid: mask_path)
        import vtoon_feature_mask_lut
        glitter_mask_info = vtoon_glitter.glitter_mask_fields_from_mat(
            {**glitter_mat, "tex_guids": {"_GlitterColorTex": "mask_guid"}}, lambda tex_guid: mask_path
        )
        lut3_img = vtoon_feature_mask_lut.attach_feature_mask_half(
            Image.new("RGBA", (64, 64), (0, 255, 128, 0)),
            [{"u0": 0.0, "v0": 0.0, "u1": 1.0, "v1": 1.0, **glitter_mask_info}],
        )
        strip3_ok = (
            lut3_img.size == (192, 64)
            and lut3_img.getpixel((128 + 8, 8)) == (255, 255, 255, 255)
            and lut3_img.getpixel((128 + 48, 48)) == (0, 0, 0, 255)
        )
    masked_ok = abs(masked_fields["glitter_color"][0] - 0.25 * 2.0 ** 2.2) < 1e-3 and masked_fields["glitter_color"][3] == 1.0
    return print_status_result(
        "lilToon Glitter: HDR colour, params, cell tiling rescaled to the atlas region, off / UV1 materials identical, colour texture average + 3-strip per-pixel mask",
        glitter_ok and masked_ok and strip3_ok,
        f"tiling={glitter_fields['glitter_tiling']} color={glitter_fields['glitter_color']} masked={masked_fields['glitter_color']} strip3={strip3_ok}",
    )


def _slot_variant_checks(print_status_result) -> bool:
    """Per-material VToon slots: a metal button's settings no longer leak into tights sharing its surface type."""
    import vtoon_profile_helper as vtp
    import vtoon_slot_variants

    metal_id = vtp.SLOT_METAL
    # Real pair from an outfit colour pack: Coat Button (HDR backlight, no MatCap) and metallic Tights with a faint MatCap
    button_mat = {"floats": {"_Metallic": 0.964, "_UseReflection": 1.0, "_UseBacklight": 1.0, "_UseRim": 0.0},
                  "colors": {"_BacklightColor": (9.08, 9.08, 9.08, 1.0)}, "tex_guids": {}}
    tights_mat = {"floats": {"_Metallic": 0.889, "_UseReflection": 1.0, "_UseMatCap": 1.0, "_MatCapBlendMode": 1.0, "_UseRim": 1.0},
                  "colors": {"_MatCapColor": (1.0, 1.0, 1.0, 0.089)}, "tex_guids": {"_MatCapTex": "matcap"}}
    button_slot = vtp.build_vtoon_slot_from_mat(button_mat, metal_id, albedo_color_already_baked=True)
    tights_slot = vtp.build_vtoon_slot_from_mat(tights_mat, metal_id, albedo_color_already_baked=True)
    picked = vtoon_slot_variants.assign_variant_slots([
        {"slot_type": metal_id, "area": 0.01, "fields": button_slot},
        {"slot_type": metal_id, "area": 0.04, "fields": tights_slot},
        {"slot_type": metal_id, "area": 0.02, "fields": dict(tights_slot)},
        {"slot_type": vtp.SLOT_CLOTH, "area": 0.04, "fields": {}},
    ])
    crowded = vtoon_slot_variants.assign_variant_slots(
        [{"slot_type": 0, "area": 1.0 - idx * 0.01, "fields": {"rim_border": 2.0 ** idx}} for idx in range(10)])
    variants_ok = (
        picked == [9, metal_id, metal_id, vtp.SLOT_CLOTH]  # largest metal keeps the base slot, identical settings share it
        and tights_slot["matcap_color"] == (1.0, 1.0, 1.0, 1.0) and tights_slot["use_rim"] == 1.0  # own MatCap: LUT carries 0.089
        and button_slot["matcap_color"][:3] == (0.80, 0.72, 0.68) and button_slot["use_rim"] == 1.0  # preset metal shine kept
        and crowded[:8] == [0, 9, 10, 11, 12, 13, 14, 15] and crowded[8:] == [15, 15]  # pool used up: closest slot of the type
    )
    # Shinano's Big_Body skin sets `_ShadowBorderRange: 0` with a pink border colour: the profile keeps the 0 (forcing the 0.08 default drew
    # a wide pink band along the terminator); in the shader a range of 0 leaves lilToon's own tint inside the blur of the 1st shadow only
    skin_off = vtp.build_vtoon_slot_from_mat({"floats": {"_ShadowBorderRange": 0.0}, "colors": {"_ShadowBorderColor": (1.0, 0.46, 0.64, 1.0)}}, vtp.SLOT_SKIN)
    skin_default = vtp.build_vtoon_slot_from_mat({"floats": {}, "colors": {}}, vtp.SLOT_SKIN)
    variants_ok &= skin_off["shadow_border_range"] == 0.0 and skin_default["shadow_border_range"] == 0.08
    # Overflow cloth with Glitter off must merge with plain cloth, not a Glitter-on variant
    plain_cloth = vtp.build_vtoon_slot_from_mat({"floats": {}, "colors": {}}, vtp.SLOT_CLOTH)
    glint_cloth = vtp.build_vtoon_slot_from_mat({"floats": {"_UseGlitter": 1.0}, "colors": {"_GlitterColor": (1.0, 1.0, 1.0, 1.0)}}, vtp.SLOT_CLOTH)
    overflow_entries = [
        {"slot_type": vtp.SLOT_CLOTH, "area": 0.50 - idx * 0.01, "fields": dict(plain_cloth, rim_border=0.1 * (idx + 1))}
        for idx in range(7)
    ] + [
        {"slot_type": vtp.SLOT_CLOTH, "area": 0.20, "fields": glint_cloth},
        {"slot_type": vtp.SLOT_CLOTH, "area": 0.10, "fields": dict(plain_cloth, rim_border=0.95)},
    ]
    overflow_slots = vtoon_slot_variants.assign_variant_slots(overflow_entries)
    glint_slot_idx = overflow_slots[7]
    variants_ok &= overflow_slots[8] != glint_slot_idx
    # Authored low _ShadowStrength on skin (e.g. Mafuyu 0.103) stays low instead of being clamped up to 0.50;
    # shadowless Glitter-on charms (_UseShadow=0) keep shadow_border_range 0 and never absorb shadowed Glitter cloth
    mafuyu_skin = vtp.build_vtoon_slot_from_mat({"floats": {"_ShadowStrength": 0.103}, "colors": {}}, vtp.SLOT_SKIN)
    unlit_glint = vtp.build_vtoon_slot_from_mat({"floats": {"_UseShadow": 0.0, "_UseGlitter": 1.0}, "colors": {"_GlitterColor": (1.0, 1.0, 1.0, 1.0)}}, vtp.SLOT_CLOTH)
    lit_glint = vtp.build_vtoon_slot_from_mat({"floats": {"_UseShadow": 1.0, "_ShadowStrength": 1.0, "_UseGlitter": 1.0}, "colors": {"_GlitterColor": (1.0, 1.0, 1.0, 0.066)}}, vtp.SLOT_CLOTH)
    unlit_mix = vtoon_slot_variants.assign_variant_slots(
        [{"slot_type": vtp.SLOT_CLOTH, "area": 0.50 - idx * 0.01, "fields": dict(plain_cloth, rim_border=0.1 * (idx + 1))} for idx in range(7)]
        + [{"slot_type": vtp.SLOT_CLOTH, "area": 0.20, "fields": unlit_glint}, {"slot_type": vtp.SLOT_CLOTH, "area": 0.10, "fields": lit_glint}]
    )
    variants_ok &= abs(mafuyu_skin["shadow_strength"] - 0.103) < 1e-4 and unlit_glint["shadow_border_range"] == 0.0 and unlit_mix[8] != unlit_mix[7]
    # The larger garment claims the type's own slot, even against a shadowed one a hair smaller (Airi's stockings)
    near_tie = vtoon_slot_variants.assign_variant_slots(
        [{"slot_type": vtp.SLOT_CLOTH, "area": 0.2001, "fields": dict(plain_cloth, shadow_strength=0.0)},
         {"slot_type": vtp.SLOT_CLOTH, "area": 0.2, "fields": dict(plain_cloth, shadow_strength=1.0, rim_border=0.9)}]
    )
    variants_ok &= near_tie[0] == vtp.SLOT_CLOTH and near_tie[1] != vtp.SLOT_CLOTH
    # MatCap follows the material enabled every surface role: enabled only where the original turns it enabled
    for role in (vtp.SLOT_HAIR, vtp.SLOT_HAIR_ALPHA, vtp.SLOT_EYES, vtp.SLOT_NAILS, vtp.SLOT_METAL, vtp.SLOT_TRANSPARENT):
        off, unstated, enabled = (
            vtp.build_vtoon_slot_from_mat({"floats": floats, "colors": {}, "tex_guids": {}}, role)["use_matcap"]
            for floats in ({"_UseMatCap": 0.0}, {}, {"_UseMatCap": 1.0})
        )
        variants_ok &= (off, unstated, enabled) == (0.0, 0.0, 1.0)
    return print_status_result(
        "VToon per-material slots: same-type materials with different lilToon settings get free LUT slots 9..15, metal with own MatCap keeps it, skin border range 0 stays off",
        variants_ok,
        f"picked={picked} crowded={crowded} overflow_glint={glint_slot_idx} plain_join={overflow_slots[8]} tights_mc={tights_slot['matcap_color']} button_mc={button_slot['matcap_color']}",
    )


def _material_role_checks(print_status_result) -> bool:
    """Whole words decide metal, the face mesh's materials are face, and package textures resolve."""
    import unity_hair_bake_layer
    import universal_atlas_builder as atlas

    metal = ("pin", "ring", "acc", "metal")
    words_ok = (not atlas._names_token("_Lueur MakeUp Pink", metal) and not atlas._names_token("NeckKazari", metal)
                and all(atlas._names_token(name, metal) for name in ("Hairpins", "earring", "Lazy_Hair_ACC", "MetalParts")))
    plan = {"mesh_materials": {"Body": [{"name": "MakeUp Pink"}], "Body_base": [{"name": "Big_Body"}]}}
    face_ok = (atlas._face_mesh_materials(plan) == {"makeup pink"}
               and atlas._face_mesh_materials({"mesh_materials": {"Body": [{"name": "Big_Body"}]}}) == set())
    guid = "0123456789abcdef0123456789abcdef"
    with tempfile.TemporaryDirectory() as root:
        project = Path(root)
        (project / "Assets").mkdir()
        (matcaps := project / "Packages" / "shader.pack").mkdir(parents=True)
        (matcaps / "cap.png").write_bytes(b"png")
        (matcaps / "cap.png.meta").write_text(f"fileFormatVersion: 2\nguid: {guid}\n", encoding="utf-8")
        found = unity_hair_bake_layer.resolve_unity_guid(guid, project / "Assets", unity_assets_root=project / "Assets")
        package_ok = found is not None and found.name == "cap.png"
    import vtoon_profile_helper as vtp

    metallic_ok = (vtp.effective_metallic({"_Metallic": 1.0, "_UseReflection": 0.0}) == 0.0
                   and vtp.effective_metallic({"_Metallic": 0.9, "_UseReflection": 1.0}) == 0.9
                   and vtp.effective_metallic({"_Metallic": 0.9}) == 0.9)
    words_ok = words_ok and metallic_ok
    import u2r_name_tokens

    friends = (("hair_pink", "pin"), ("Brown_Hair", "brow"), ("UnderWear", "ear"), ("Shinano_L", "shin"), ("Braid", "bra"))
    real = (("Earring", "ear"), ("BunnyEarL", "ear"), ("DogEars", "ear"), ("Eyebrow", "brow"), ("Hairpin", "pin"))
    words_ok = (words_ok and not any(u2r_name_tokens.has_token(name, (word,)) for name, word in friends)
                and all(u2r_name_tokens.has_token(name, (word,)) for name, word in real))
    lost = {"floats": {"_UseMatCap2nd": 1.0}, "tex_guids": {"_MatCap2ndTex": "missing"}}
    atlas._drop_unfound_matcap2nd("cloth", lost, lambda _guid: None)
    words_ok = words_ok and lost["floats"]["_UseMatCap2nd"] == 0.0
    return print_status_result(
        "VToon material roles: metal by whole words (not the pin in Pink), face mesh materials shaded as face, package matcaps found",
        words_ok and face_ok and package_ok, f"words={words_ok} face={face_ok} package={package_ok}")


def _fur_checks(print_status_result) -> bool:
    """lilToon Fur strip: shader detection, two-pass length, parameter slices, noise slice, non-fur material skipped."""
    import numpy
    from PIL import Image

    import vtoon_fur

    with tempfile.TemporaryDirectory() as fur_dir:
        Image.new("RGB", (8, 8), (200, 200, 200)).save(noise_png := str(Path(fur_dir) / "noise.png"))
        Path(noise_png + ".meta").write_text("  sRGBTexture: 0\n", encoding="utf-8")
        fur_mat = {
            "shader_guid": "54bc8b41278802d4a81b27fe402994e2",  # lts_fur_two
            "floats": {"_FurCutoutLength": 1.5, "_FurLayerNum": 4.0, "_FurRootOffset": -0.5, "_FurAO": 0.8, "_FurGravity": 0.0},
            "colors": {"_FurVector": (0.0, 0.0, 1.0, 0.02), "_FurRimColor": (0.5, 0.5, 0.5, 1.0)},
            "tex_guids": {"_FurNoiseMask": "noise"},
            "tex_scales": {"_FurNoiseMask": (32.0, 32.0)},
        }
        fur_fields = vtoon_fur.fur_fields_from_mat(fur_mat, lambda tex_guid: noise_png)
        plain_fields = vtoon_fur.fur_fields_from_mat({"shader_guid": "plain", "floats": {}}, lambda tex_guid: noise_png)
        fur_strip = vtoon_fur.build_fur_strip([{"u0": 0.0, "v0": 0.0, "u1": 0.5, "v1": 0.5, **fur_fields}, {"u0": 0.5, "v0": 0.5, "u1": 1.0, "v1": 1.0}])
    strip_px = numpy.asarray(fur_strip) if fur_strip is not None else numpy.zeros((1, 1, 4), numpy.uint8)
    size_px = vtoon_fur.SLICE_SIZE
    fur_ok = (
        plain_fields == {} and abs(fur_fields.get("fur_length", 0.0) - 0.03) < 1e-6 and fur_fields.get("fur_layers") == 3
        and fur_fields.get("fur_cutout") is True and fur_strip is not None and fur_strip.size == (size_px, size_px * 5)
        and strip_px[10, 10, 0] == 4 and strip_px[10, 10, 1] == round(6.0 / vtoon_fur.TILING_LOG2_RANGE * 255.0)  # log2(32 / 0.5)
        and strip_px[10, 10, 2] == round(0.03 / vtoon_fur.LENGTH_RANGE * 255.0) and strip_px[size_px - 10, size_px - 10, 0] == 0
        and strip_px[size_px + 10, 10, 3] == 3 + 4 and strip_px[size_px * 2 + 10, 10, 2] == 255  # layers + cutout, +Z vector
        and strip_px[size_px * 4 + 10, 10, 0] == 200  # linear noise kept as is
    )
    return print_status_result(
        "lilToon Fur: fur shader detection, two-pass fin length, region / shape / vector slices, noise slice, plain material skipped",
        fur_ok,
        f"fields={ {field_key: fur_fields.get(field_key) for field_key in ('fur_length', 'fur_layers', 'fur_cutout')} } region={strip_px[10, 10].tolist()}",
    )


def _emission_anim_checks(print_status_result) -> bool:
    """Blinking / scrolling emission: static one stays baked, moving one gets its marker, tinted map slice and numbers."""
    from PIL import Image

    import vtoon_emission_anim

    with tempfile.TemporaryDirectory() as emis_dir:
        Image.new("RGBA", (4, 4), (200, 100, 50, 255)).save(map_png := str(Path(emis_dir) / "map.png"))
        static_mat = {"floats": {"_UseEmission": 1.0}, "colors": {"_EmissionColor": (1.0, 1.0, 1.0, 1.0)}}
        moving_mat = {
            "floats": {"_UseEmission": 1.0, "_UseEmission2nd": 1.0},
            "colors": {"_Emission2ndColor": (1.0, 0.5, 0.0, 0.5), "_Emission2ndMap_ScrollRotate": (0.2, -0.5, 0.0, 0.0)},
            "tex_guids": {"_Emission2ndMap": "map"},
            "tex_scales": {"_Emission2ndMap": (2.0, 3.0)},
        }
        static_fields = vtoon_emission_anim.emission_fields_from_mat(static_mat, lambda tex_guid: map_png)
        moving_fields = vtoon_emission_anim.emission_fields_from_mat(moving_mat, lambda tex_guid: map_png)
        region = {"u0": 0.5, "v0": 0.0, "u1": 1.0, "v1": 0.5, **moving_fields}
        strip_path, ini_keys = vtoon_emission_anim.write_emission_anim([{"u0": 0.0}, region, dict(region)], Path(emis_dir), "peda")
        size_px = vtoon_emission_anim.SLICE_SIZE
        with Image.open(strip_path) as strip_img:
            strip_size = strip_img.size
            inside = strip_img.getpixel((size_px - 10, 10))
            outside = strip_img.getpixel((10, 10))
            tinted = strip_img.getpixel((10, size_px + 10))
        gone_path, gone_keys = vtoon_emission_anim.write_emission_anim([{"u0": 0.0}], Path(emis_dir), "peda")
        stale_left = Path(strip_path).is_file()
    numbers = [float(value) for value in ini_keys.get("emis_anim0", "0").split(",")]
    anim_ok = (
        static_fields == {} and strip_size == (size_px, size_px * 2)
        and inside[:2] == (1, 255) and outside[0] == 0
        and tinted[:3] == (100, 25, 0)  # map * colour * alpha
        and numbers == [0.5, 0.0, 1.0, 0.5, 2.0, 3.0, 0.0, 0.0, 0.2, -0.5, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
        and gone_path is None and gone_keys == {} and not stale_left and list(ini_keys) == ["emis_anim0"]
        # Blender's Python loads this module too and has no PIL
        and "\nfrom PIL" not in Path(vtoon_emission_anim.__file__).read_text(encoding="utf-8")
        and not vtoon_emission_anim.first_emission_moves(lambda name: static_mat["floats"].get(name, 0.0),
                                                         lambda name: static_mat["colors"].get(name, (0.0, 0.0, 0.0, 0.0)))
    )
    return print_status_result(
        "lilToon animated emission: static stays baked, scrolling one gets marker, tinted map slice and numbers, stale strip removed",
        anim_ok,
        f"strip={strip_size} marker={inside[:2]} tinted={tinted[:3]} numbers={numbers[:6]}",
    )


def _neck_hold_checks(print_status_result) -> bool:
    """A choker resting on the neck stops swinging; a ribbon hanging clear and a hair chain keep their physics."""
    import fitted_garment_helper

    def _chain(name, tag):
        return {"name": name, "parent_bone_tag": tag, "config": {"pull": 0.2, "max_angle_x": 45.0}, "bones": [{"name": name + "_0", "max_angle": 45.0}]}

    choker, ribbon, hair = _chain("choker", 39317), _chain("ribbon", 39317), _chain("hair", 31086)
    tail = _chain("tail", 39317)  # a ribbon tail lying on the skin on one side: touches it, does not go around
    measured = {"ribbon": (0.4, 80.0), "tail": (1.0, 7.0)}
    held = fitted_garment_helper.hold_neck_hugging_chains(
        [choker, ribbon, hair, tail], 39317, lambda names: measured.get(names[0].split("_")[0], (0.99, 80.0)))
    passed = held == ["choker"] and choker["config"]["pull"] == 1.0 and choker["bones"][0]["max_angle"] < 1.0
    passed &= ribbon["config"]["pull"] == 0.2 and hair["bones"][0]["max_angle"] == 45.0 and tail["config"]["pull"] == 0.2
    cover = fitted_garment_helper._angle_coverage  # a vertical pendant (one bearing) wraps nothing
    passed &= cover([90.0, 90.0]) == 0.0 and cover([0.0, 90.0, 180.0, 270.0]) == 270.0 and cover([350.0, 10.0]) == 20.0
    return print_status_result("PhysBones: a choker worn tight around the neck does not swing, hanging ribbons do", passed, f"held={held}")


def _outline_texture_checks(print_status_result) -> bool:
    """lilToon draws the outline as _OutlineColor x _OutlineTex, never x _Color; no texture keeps the plain colour."""
    from PIL import Image

    import vtoon_profile_helper

    guid = "0123456789abcdef0123456789abcdef"
    with tempfile.TemporaryDirectory() as mat_dir:
        Image.new("RGBA", (4, 4), (128, 255, 0, 255)).save(Path(mat_dir) / "outline.png")
        (Path(mat_dir) / "outline.png.meta").write_text(f"fileFormatVersion: 2\nguid: {guid}\n", encoding="utf-8")
        mat_path = Path(mat_dir) / "hair.mat"
        colour_yaml = "    - _OutlineColor: {r: 0.5, g: 0.5, b: 0.5, a: 1}\n    - _Color: {r: 0, g: 0, b: 1, a: 1}\n"
        mat_path.write_text(
            f"  m_SavedProperties:\n    m_TexEnvs:\n    - _OutlineTex:\n        m_Texture: {{fileID: 2800000, guid: {guid}, type: 3}}\n"
            f"    m_Colors:\n{colour_yaml}", encoding="utf-8")
        textured = vtoon_profile_helper.outline_color_from_mat(vtoon_profile_helper.parse_liltoon_mat_file(mat_path))
        mat_path.write_text(f"  m_SavedProperties:\n    m_Colors:\n{colour_yaml}", encoding="utf-8")
        plain = vtoon_profile_helper.outline_color_from_mat(vtoon_profile_helper.parse_liltoon_mat_file(mat_path))
    base = 0.5 ** 2.2
    expected = (base * (128.0 / 255.0) ** 2.2, base, 0.0)
    multiplied = all(abs(got - want) < 1e-3 for got, want in zip(textured, expected))
    untouched = all(abs(got - base) < 1e-6 for got in plain)
    return print_status_result(
        "Outline colour is _OutlineColor times _OutlineTex like lilToon",
        multiplied and untouched,
        f"textured={textured} plain={plain}",
    )


def _text_before(text: str, first: str, second: str) -> bool:
    """`first` and `second` are both in `text`, `first` earlier (a missing piece fails the check instead of raising)."""
    return first in text and second in text and text.index(first) < text.index(second)


def _lil_raw(value: float, border: float, blur: float, range_below: float = 0.0) -> float:
    """Python mirror of ComputeTooningRaw (vtoon_tooning_hlsl.hpp): lilToon lilTooningNoSaturateScale with the 0.004 width floor."""
    def sat(number: float) -> float:
        return min(1.0, max(0.0, number))

    lower = sat(border - blur * 0.5 - range_below)
    upper = sat(border + blur * 0.5)
    return (value - lower) / max(upper - lower, 0.004)


def _lil_step(value: float, border: float, blur: float, range_below: float = 0.0) -> float:
    """ComputeTooningStep: the raw ramp clamped to 0..1."""
    return min(1.0, max(0.0, _lil_raw(value, border, blur, range_below)))


def _lil_reference(albedo, shades, alphas, steps, band, main, strength, edge):
    """ONE channel in the order of lil_common_frag.hlsl 1066-1133: shadow colours blended by alpha * (1 - step), main strength,
    min against the lit colour, border colour, and the strength only in the final mix. Written apart from the shader mirror below."""
    def mix(start, end, amount):
        return start + (end - start) * amount

    indirect = albedo * shades[0]
    indirect = mix(indirect, albedo * shades[1], alphas[0] - steps[1] * alphas[0])
    indirect = mix(indirect, albedo * shades[2], alphas[1] - steps[2] * alphas[1])
    indirect = min(mix(indirect, indirect * albedo, main), albedo)
    indirect = mix(indirect, albedo, band * edge)
    return mix(indirect, albedo, mix(1.0, steps[0], strength))


def _lil_cel(albedo, shades, alphas, steps, band, main, strength, edge):
    """ONE channel of the shadow block of EvaluateLilToonSurface (vtoon_shaders_hlsl.hpp), written the way the shader writes it."""
    base = albedo * shades[0]
    base = base + (albedo * shades[1] - base) * min(1.0, max(0.0, alphas[0])) * (1.0 - steps[1])
    base = base + (albedo * shades[2] - base) * min(1.0, max(0.0, alphas[1])) * (1.0 - steps[2])
    base = base + (base * albedo - base) * min(1.0, max(0.0, main))
    base = min(base, albedo)
    base = base + (albedo - base) * min(1.0, max(0.0, band * edge))
    blend = 1.0 + (steps[0] - 1.0) * strength
    return base + (albedo - base) * blend


def _shadow_model_checks(print_status_result) -> bool:
    """The cel shadow follows lilToon: ramps clamped to 0..1, 2nd shadow alpha, lilToon's own order, border colour that lightens."""
    import random

    import vtoon_profile_helper as vtp
    import vtoon_slot_variants as variants

    asi_dir = Path(__file__).resolve().parent.parent / "vtoon_asi"
    shaders = (asi_dir / "vtoon_shaders_hlsl.hpp").read_text(encoding="utf-8")
    tooning = (asi_dir / "vtoon_tooning_hlsl.hpp").read_text(encoding="utf-8")
    config = (asi_dir / "vtoon_config.hpp").read_text(encoding="utf-8")
    features = {name: (asi_dir / f"vtoon_{name}_hlsl.hpp").read_text(encoding="utf-8") for name in ("rimshade", "backlight", "reflection")}
    alpha_slot = vtp.build_vtoon_slot_from_mat({"colors": {"_Shadow2ndColor": (0.5, 0.5, 0.5, 0.25)}, "floats": {}})
    plain_slot = vtp.build_vtoon_slot_from_mat({"floats": {}})
    off_slot = vtp.build_vtoon_slot_from_mat({"colors": {"_Shadow2ndColor": (0.5, 0.5, 0.5, 0.0)}, "floats": {"_UseShadow": 0.0}})
    zero_slot = vtp.build_vtoon_slot_from_mat({"colors": {"_Shadow2ndColor": (0.5, 0.5, 0.5, 0.0)}, "floats": {}})
    # the profile keeps the alpha (alpha 0 is a real value), a material without the property keeps the shader default, 1
    passed = alpha_slot["shadow_2nd_alpha"] == 0.25 and zero_slot["shadow_2nd_alpha"] == 0.0
    passed &= plain_slot["shadow_2nd_alpha"] == 1.0 and off_slot["shadow_2nd_alpha"] == 1.0
    passed &= 'keyStr == "shadow_2nd_alpha") {' in config and "rimShadeParams[3] = std::strtof" in config and "mat.rimShadeParams[3] = 1.0f;" in config
    passed &= "slots have no shadow_2nd_alpha" in config and "secondAlphaKeys < secondColorKeys" in config  # a mixed ini is told in the log
    # one definition of the ramp, first in the shared shader text; the three features use it instead of their own smoothstep
    passed &= shaders.count("float ComputeTooningStep(") == 0 and tooning.count("float ComputeTooningStep(") == 1
    passed &= _text_before(shaders, '#include "vtoon_tooning_hlsl.hpp"', '#include "vtoon_rimshade_hlsl.hpp"')
    passed &= all("smoothstep(" not in text and "ComputeTooningStep(" in text for text in features.values())
    passed &= "saturate(borderVal - blurVal * 0.5 - rangeVal)" in tooning and "(lightVal - borderMin) / max(borderMax - borderMin, 0.004)" in tooning
    passed &= "ComputeTooningBand" not in shaders and "ComputeTooningBand" not in tooning
    # the shadow block: unclamped steps times the AO mask, then clamped; lilToon's order; only the final mix takes the strength
    block = shaders[max(0, shaders.find("float step1 =")):max(0, shaders.find("float3 outColor = baseCelAlbedo"))]
    passed &= block.count("saturate(ComputeTooningRaw(") == 4 and "* aoAfter.r);" in block and "0.85" not in block and "borderFactor" not in block
    passed &= "saturate(matSlot.rimShadeParams.w) * (1.0 - step2)" in block and "saturate(matSlot.shadow3rdColor.w) * (1.0 - step3)" in block
    passed &= _text_before(block, "min(shadowedAlbedo, tintedAlbedo)", "saturate(borderStep * matSlot.shadowBorderColor.rgb)")
    passed &= "lerp(1.0, step1, shadowMaskWeight)" in block and "shadowMaskWeight" not in block.partition("float shadowMaskWeight")[2].partition("lerp(1.0, step1")[0].partition("\n")[2]
    # numbers: a border below blur/2 no longer opens a ramp on the wrong side (6 installed slots lit the middle of the surface)
    passed &= _lil_step(0.0, 0.1, 0.5) == 0.0 and abs(_lil_step(0.5, 0.5, 0.2) - 0.5) < 1e-9
    passed &= abs(_lil_step(0.3, 0.5, 0.1, 0.3) - 0.375) < 1e-9
    # _ShadowPostAO: the ramp is NOT clamped before the AO mask (lit pixel 0.9, mask 0.5: still lit; clamping first gave 0.5)
    passed &= abs(min(1.0, max(0.0, _lil_raw(0.9, 0.5, 0.16) * 0.5)) - 1.0) < 1e-9 and abs(_lil_step(0.9, 0.5, 0.16) * 0.5 - 0.5) < 1e-9
    # the shader order equals the lilToon order over seeded random materials (strength below 1, main strength, 3rd shadow, border colour)
    generator = random.Random(20261224)
    worst = 0.0
    for case_index in range(4000):
        albedo, strength, main = generator.uniform(0.05, 1.0), generator.choice((1.0, generator.uniform(0.0, 1.0))), generator.choice((0.0, generator.uniform(0.0, 1.0)))
        shades = [generator.uniform(0.0, generator.choice((1.0, 1.5))) for channel_index in range(3)]
        alphas = (generator.choice((0.0, 1.0, generator.uniform(0.0, 1.0))), generator.choice((0.0, generator.uniform(0.0, 1.0))))
        steps = [generator.uniform(0.0, 1.0) for channel_index in range(3)]
        band, edge = generator.uniform(0.0, 1.0), generator.choice((0.0, 1.0, generator.uniform(0.0, 1.0)))
        worst = max(worst, abs(_lil_cel(albedo, shades, alphas, steps, band, main, strength, edge) - _lil_reference(albedo, shades, alphas, steps, band, main, strength, edge)))
    passed &= worst < 1e-9
    # alpha 0 switches the 2nd shadow off; a black 2nd shadow reaches black (the old 0.85 weight stopped at 15 % of the albedo)
    base = _lil_cel(0.8, (0.7, 0.0, 0.0), (0.0, 0.0), (0.0, 0.0, 1.0), 0.0, 0.0, 1.0, 0.0)
    deep = _lil_cel(0.8, (0.7, 0.0, 0.0), (1.0, 0.0), (0.0, 0.0, 1.0), 0.0, 0.0, 1.0, 0.0)
    passed &= abs(base - 0.56) < 1e-9 and abs(deep) < 1e-9
    # the border colour only lightens (black = nothing) and never passes the lit colour
    edge = _lil_cel(0.8, (0.5, 0.5, 0.5), (1.0, 0.0), (0.0, 0.0, 1.0), 0.5, 0.0, 1.0, 1.0)
    none = _lil_cel(0.8, (0.5, 0.5, 0.5), (1.0, 0.0), (0.0, 0.0, 1.0), 0.5, 0.0, 1.0, 0.0)
    passed &= edge > none > 0.0 and edge <= 0.8
    # skin and face: the 1st shadow colour is replaced when it is light, so the 2nd follows (left alone it would be LIGHTER than the 1st)
    for slot_kind in (vtp.SLOT_SKIN, vtp.SLOT_FACE):
        light = vtp.build_vtoon_slot_from_mat({"colors": {"_ShadowColor": (0.98, 0.93, 0.94, 1.0), "_Shadow2ndColor": (0.945, 0.909, 0.935, 1.0)}, "floats": {}}, slot_kind)
        dark = vtp.build_vtoon_slot_from_mat({"colors": {"_ShadowColor": (0.5, 0.4, 0.45, 1.0), "_Shadow2ndColor": (0.3, 0.2, 0.25, 1.0)}, "floats": {}}, slot_kind)
        passed &= all(second <= first + 1e-9 for first, second in zip(light["shadow_color"], light["shadow_2nd_color"]))
        passed &= dark["shadow_2nd_color"] == tuple(pow(channel, 2.2) for channel in (0.3, 0.2, 0.25))  # a dark 1st shadow keeps the author's 2nd untouched
        # a light 1st with a 2nd that is already darker than the replacement: the author's 2nd (the Unity colour) is kept, not darkened again
        dark_second = vtp.build_vtoon_slot_from_mat({"colors": {"_ShadowColor": (0.98, 0.95, 0.95, 1.0), "_Shadow2ndColor": (0.3, 0.2, 0.25, 1.0)}, "floats": {}}, slot_kind)
        passed &= dark_second["shadow_2nd_color"] == tuple(pow(channel, 2.2) for channel in (0.3, 0.2, 0.25))
        # the 3rd shadow follows the replaced 1st: never lighter than it in any channel; one that is not lighter is left alone; none (alpha 0) stays none
        third_light = vtp.build_vtoon_slot_from_mat({"colors": {"_ShadowColor": (0.98, 0.93, 0.94, 1.0), "_Shadow3rdColor": (0.95, 0.92, 0.94, 1.0)}, "floats": {}}, slot_kind)
        third_dark = vtp.build_vtoon_slot_from_mat({"colors": {"_ShadowColor": (0.98, 0.93, 0.94, 1.0), "_Shadow3rdColor": (0.3, 0.2, 0.25, 0.6)}, "floats": {}}, slot_kind)
        third_none = vtp.build_vtoon_slot_from_mat({"colors": {"_ShadowColor": (0.98, 0.93, 0.94, 1.0)}, "floats": {}}, slot_kind)
        passed &= all(third <= first + 1e-9 for first, third in zip(third_light["shadow_color"], third_light["shadow_3rd_color"][:3]))
        passed &= third_light["shadow_3rd_color"][3] == 1.0 and third_dark["shadow_3rd_color"][3] == 0.6
        passed &= all(abs(third - pow(channel, 2.2)) < 1e-9 for third, channel in zip(third_dark["shadow_3rd_color"][:3], (0.3, 0.2, 0.25)))
        passed &= third_none["shadow_3rd_color"] == (0.0, 0.0, 0.0, 0.0)
    # the default border colour is lilToon's (1, 0.1, 0): it tints by lightening, so it keeps almost nothing in green and blue
    border = plain_slot["shadow_border_color"]
    passed &= border[0] == 1.0 and border[1] < 0.01 and border[2] == 0.0 and "mat.shadowBorderColor[1] = 0.0063f;" in config
    # slots: a 2nd shadow switched off shows nothing, so its colour never splits two slots; alpha 0 against alpha 1 still does
    zero_first = {"shadow_2nd_alpha": 0.0, "shadow_2nd_color": (0.0, 0.0, 0.0), "shadow_2nd_border": 0.3}
    zero_second = {"shadow_2nd_alpha": 0.0, "shadow_2nd_color": (0.9, 0.8, 0.7), "shadow_2nd_border": 0.6}
    one_first = {"shadow_2nd_alpha": 1.0, "shadow_2nd_color": (0.0, 0.0, 0.0), "shadow_2nd_border": 0.3}
    passed &= variants.slot_settings_distance(zero_first, zero_second) == 0.0 and variants.slot_settings_distance(zero_first, one_first) > variants.SAME_SETTINGS_DISTANCE
    return print_status_result("VToon cel shadow: lilToon ramps and order (strength last, PostAO after the mask), 2nd shadow alpha, lighter border colour, skin 2nd shadow, slot split", passed, f"worst={worst:.2e} edge={edge:.3f}")


LUMINANCE_WEIGHTS = (0.2126, 0.7152, 0.0722)


def _find_vcvars() -> str:
    """vcvars64.bat of a Visual Studio install (VRC2GTAV_VCVARS overrides the search), or an empty string."""
    override = os.environ.get("VRC2GTAV_VCVARS", "")
    if override and Path(override).is_file():
        return override
    for program_dir in ("C:/Program Files (x86)/Microsoft Visual Studio", "C:/Program Files/Microsoft Visual Studio"):
        for candidate in sorted(Path(program_dir).glob("*/*/VC/Auxiliary/Build/vcvars64.bat"), reverse=True):
            return str(candidate)
    return ""


def _shade_input(normal, sun_direction, sun_color, ambient, shadow, occlusion, receive) -> float:
    """The `shadeInput` of EvaluateLilToonSurface for the harness inputs (sun soft cap 1, shadow scale 1, ambient boost 1)."""
    def unit(vector):
        length = sum(channel * channel for channel in vector) ** 0.5 or 1.0
        return [channel / length for channel in vector]

    def luminance(color):
        return sum(channel * weight for channel, weight in zip(color, LUMINANCE_WEIGHTS))

    normal, sun_direction = unit(normal), unit(sun_direction)
    ambient_luminance = max(luminance(ambient), 1e-4)
    sun_ratio = max(luminance(sun_color), 0.0) / max(ambient_luminance, 0.04)
    soft_luminance = luminance(sun_color) / (1.0 + sun_ratio * (0.08 / 1.0))
    direction_strength = min(1.0, max(0.0, soft_luminance / max(soft_luminance + ambient_luminance * 0.85, 1e-4)))
    half_lambert = min(1.0, max(0.0, sum(left * right for left, right in zip(normal, sun_direction)) * 0.5 + 0.5))
    hemisphere = min(1.0, max(0.0, normal[2] * 0.30 + 0.70))
    directional = hemisphere + (half_lambert - hemisphere) * direction_strength
    shadow_weight = 1.0 + (shadow - 1.0) * min(1.0, max(0.0, receive * direction_strength))
    return directional * shadow_weight * (0.88 + (1.0 - 0.88) * occlusion)


def _warp_case(generator):
    """One seeded random material and light for the WARP harness: (the 144 floats, the lilToon-order colour ratio per channel)."""
    def clamp01(number):
        return min(1.0, max(0.0, number))

    shade_top = generator.choice((1.0, 1.5))  # a colour above 1 is rare, but then lilToon's min against the lit colour decides the result
    first_shade, second_shade, third_shade = ([generator.uniform(0.0, shade_top) for channel_index in range(3)] for repeat_index in range(3))
    edge = [generator.choice((0.0, 1.0, generator.uniform(0.0, 1.0))) for channel_index in range(3)]
    first_border, first_blur = generator.uniform(0.05, 0.95), generator.choice((0.0, 0.02, generator.uniform(0.0, 0.5)))
    second_border, second_blur = generator.uniform(0.05, 0.95), generator.uniform(0.0, 0.5)
    third_border, third_blur = generator.uniform(0.05, 0.95), generator.uniform(0.0, 0.5)
    border_range = generator.choice((0.0, 0.08, generator.uniform(0.0, 0.4)))
    strength = generator.choice((1.0, generator.uniform(0.05, 1.0)))
    second_alpha = generator.choice((1.0, 0.0, generator.uniform(0.0, 1.0)))
    third_alpha = generator.choice((0.0, generator.uniform(0.0, 1.0)))
    main_strength = generator.choice((0.0, generator.uniform(0.0, 1.0)))
    post_occlusion = generator.choice((0.0, 1.0))
    receive = 0.65
    albedo = [generator.uniform(0.05, 1.0) for channel_index in range(3)]
    mask_color = [generator.choice((1.0, generator.uniform(0.1, 1.0))) for channel_index in range(3)]
    strength_mask = generator.choice((1.0, generator.uniform(0.3, 1.0)))
    lut_green = generator.choice((0.9, 1.0))
    normal = [generator.uniform(-1.0, 1.0) for channel_index in range(3)]
    sun_direction = [generator.uniform(-1.0, 1.0) for channel_index in range(3)]
    sun_color = [generator.uniform(0.3, 3.0)] * 3
    ambient = [generator.uniform(0.0, 0.8)] * 3
    shadow = generator.choice((1.0, generator.uniform(0.0, 1.0)))
    occlusion = generator.choice((1.0, generator.uniform(0.0, 1.0)))
    material = [[0.0] * 4 for row_index in range(29)]
    material[0] = [1.0, 1.0, 1.0, 0.001]                                # colorTint
    material[1] = first_shade + [first_border]                          # shadowColor, _ShadowBorder
    material[2] = second_shade + [first_blur]                           # shadow2ndColor, _ShadowBlur
    material[3] = list(edge) + [border_range]                           # shadowBorderColor, _ShadowBorderRange
    material[4] = [0.75, 0.75, 0.8, 0.5]                                # rimColor (rim light stays off: tuningC.y = 0)
    material[5] = [1.0, 1.0, 1.0, 0.5]                                  # matcapColor (off: tuningC.z = 0)
    material[6] = [strength, second_border, second_blur, receive]       # tuningA
    material[7] = [0.12, 1.0, 0.15, 2.5]                                # tuningB
    material[8] = [0.25, 0.0, 0.0, 0.0]                                 # tuningC: no rim, no MatCap, no specular
    material[11] = third_shade + [third_alpha]                          # shadow3rdColor
    material[12] = [third_border, third_blur, main_strength, post_occlusion]  # shadowExtra
    material[14] = [0.5, 1.0, 1.0, second_alpha]                        # rimShadeParams, w = _Shadow2ndColor alpha
    material[16] = [0.35, 0.05, 5.0, 1.0]                               # backlightParams
    material[24] = [0.0, -1.0, -1.0, 0.0]                               # matcap2ndExtra
    floats = [value for row in material for value in row]
    floats += normal + [shadow] + sun_direction + [occlusion] + sun_color + [0.0] + ambient + [0.0] + albedo + [0.0]
    floats += [0.0, lut_green, 0.0, 0.0] + mask_color + [strength_mask]
    shade = _shade_input(normal, sun_direction, sun_color, ambient, shadow, occlusion, receive)
    after = mask_color if post_occlusion >= 0.5 else [1.0, 1.0, 1.0]
    before = [1.0, 1.0, 1.0] if post_occlusion >= 0.5 else mask_color
    steps = [
        clamp01(_lil_raw(shade * before[0], first_border, first_blur) * after[0]),
        clamp01(_lil_raw(shade * before[1], second_border, second_blur) * after[1]),
        clamp01(_lil_raw(shade * before[2], third_border, third_blur) * after[2]),
    ]
    band = clamp01(_lil_raw(shade * before[0], first_border, first_blur, border_range) * after[0])
    weight = clamp01(strength * lut_green * strength_mask)
    expected = [
        _lil_reference(albedo[channel], (first_shade[channel], second_shade[channel], third_shade[channel]),
                       (clamp01(second_alpha), clamp01(third_alpha)), steps, band, main_strength, weight, edge[channel]) / albedo[channel]
        for channel in range(3)
    ]
    return floats, expected


def _warp_shadow_checks(print_status_result) -> bool:
    """The REAL shader code, built the way the game builds it. Compiles every shader variant GTAVVToon.asi compiles at load (a failure there
    keeps the whole VToon off in the game), then draws the shadow block on a software (WARP) device for seeded random materials and compares
    it with the lilToon-order reference. Windows with Visual Studio only; elsewhere (Linux, CI, no MSVC) it reports that it was skipped."""
    import random
    import subprocess

    label = "VToon shaders: the 13 variants of the game compile, and the shadow block draws what lilToon's order says (WARP, seeded random materials)"
    vcvars = _find_vcvars() if os.name == "nt" else ""
    if not vcvars:
        return print_status_result(label, True, "skipped: needs Windows with Visual Studio (vcvars64.bat)")
    asi_dir = Path(__file__).resolve().parent.parent / "vtoon_asi"
    harness = asi_dir / "vtoon_shadow_harness.cpp"
    with tempfile.TemporaryDirectory() as work_dir:
        # one command line instead of a .bat: a folder with accents or Japanese in its name works too
        command = ('cmd.exe /c ""%s" >nul && cd /d "%s" && cl /nologo /EHsc /std:c++17 /utf-8 /I"%s" "%s" /Fe:harness.exe /Fo:harness.obj '
                   '/link d3d11.lib d3dcompiler.lib dxgi.lib"' % (vcvars, work_dir, asi_dir, harness))
        try:
            build = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
        except (subprocess.TimeoutExpired, OSError) as error:
            return print_status_result(label, False, f"the harness did not build in time or could not start: {error}")
        harness_exe = Path(work_dir, "harness.exe")
        if build.returncode != 0 or not harness_exe.is_file():
            return print_status_result(label, False, "harness did not build: " + (build.stdout + build.stderr)[-400:])
        generator = random.Random(20261224)
        cases = [_warp_case(generator) for case_index in range(400)]
        cases.append(_warp_case(random.Random(7)))
        cases_path, out_path = Path(work_dir, "cases.txt"), Path(work_dir, "out.txt")
        cases_path.write_text("\n".join(" ".join(repr(float(value)) for value in case[0]) for case in cases) + "\n", encoding="ascii")
        try:
            compile_run = subprocess.run([str(harness_exe), "--compile"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
            run = subprocess.run([str(harness_exe), str(cases_path), str(out_path)], capture_output=True, text=True, timeout=600)
        except (subprocess.TimeoutExpired, OSError) as error:
            return print_status_result(label, False, f"the harness did not finish: {error}")
        lines = out_path.read_text(encoding="ascii").splitlines() if out_path.is_file() else []
    if compile_run.returncode != 0 or "variants=13 failures=0" not in compile_run.stdout:
        return print_status_result(label, False, "a shader variant of the game does not compile: " + compile_run.stdout[-500:])
    if run.returncode != 0 or len(lines) != len(cases):
        return print_status_result(label, False, f"harness failed (code {run.returncode}): {(run.stdout + run.stderr)[-300:]}")
    worst, checked = 0.0, 0
    for (floats, expected), line in zip(cases, lines):
        shaded_and_lit = [float(value) for value in line.split()]
        for channel in range(3):
            lit = shaded_and_lit[3 + channel]
            if lit < 1e-6 or lit >= 63.9:  # a clamped or black light term has no ratio
                continue
            checked += 1
            worst = max(worst, abs(shaded_and_lit[channel] / lit - expected[channel]))
    return print_status_result(label, checked > 1000 and worst < 2e-4, f"variants=13 cases={len(cases)} channels={checked} worst_error={worst:.2e}")


def _hlsl_literal_size_checks(print_status_result) -> bool:
    """MSVC refuses a single string literal of more than 16380 bytes (C2026). Each `R"HLSL(...)HLSL"` piece of the shader sources stays under 16300,
    so the build breaks here, with a clear message, before the next line pushes it over: then split the piece in two."""
    import re

    asi_dir = Path(__file__).resolve().parent.parent / "vtoon_asi"
    largest, largest_file = 0, ""
    for source in sorted(asi_dir.glob("*hlsl.hpp")):
        text = source.read_bytes().decode("utf-8").replace("\r\n", "\n")
        for piece in re.findall(r'R"HLSL\((.*?)\)HLSL"', text, re.S):
            if len(piece.encode("utf-8")) > largest:
                largest, largest_file = len(piece.encode("utf-8")), source.name
    return print_status_result("VToon HLSL: every string-literal piece stays under the MSVC limit (16380 bytes) with a margin", 0 < largest <= 16300, f"largest={largest} bytes in {largest_file}")


def _packaged_asi_checks(print_status_result) -> bool:
    """The GTAVVToon.asi that ships in the package was built from the shader text of this checkout: every `R"HLSL(...)HLSL"` piece of the sources is
    inside the binary (the compiler embeds them as they are) and so is the ini key the shader reads. A shader change without a rebuilt ASI fails here;
    the deploy copies the packaged ASI over the installed one, so an old binary would undo the change in the game."""
    import re

    repo_root = Path(__file__).resolve().parent.parent.parent
    asi_dir = repo_root / "scripts" / "vtoon_asi"
    binaries = [repo_root / "player_zero" / "5_rpf_package" / "GTAVVToon.asi",
                repo_root / "unity_plugin" / "Assets" / "VRCAvatar2GTAV" / "Toolchain" / "player_zero" / "5_rpf_package" / "GTAVVToon.asi"]
    if not asi_dir.is_dir() or not binaries[0].is_file():
        return print_status_result("The packaged GTAVVToon.asi matches the shader source", True, "skipped: not a full checkout")
    missing = []
    for binary in binaries:
        if not binary.is_file():
            continue  # the Unity copy is mirrored only where the plugin folder exists
        payload = binary.read_bytes()
        for source in sorted(asi_dir.glob("*hlsl.hpp")):
            text = source.read_bytes().decode("utf-8").replace("\r\n", "\n")
            for piece in re.findall(r'R"HLSL\((.*?)\)HLSL"', text, re.S):
                if piece.encode("utf-8") not in payload:
                    missing.append(f"{binary.parent.parent.parent.name}:{source.name}")
        if b"shadow_2nd_alpha" not in payload:
            missing.append(f"{binary.parent.parent.parent.name}:shadow_2nd_alpha")
    identical = len({binary.read_bytes() for binary in binaries if binary.is_file()}) == 1  # the package and the Unity copy are the same file
    return print_status_result("The packaged GTAVVToon.asi matches the shader source (every HLSL piece and the profile key are inside; both copies equal)", not missing and identical, f"missing={sorted(set(missing))[:6]}")


def _micro_normal_checks(print_status_result) -> bool:
    """A normal map tiled 8 times or more (skin pores at 100x) is not stretched once over the atlas cell: the parser reads the tiling and
    the atlas builder repeats such a map as Unity does while one repeat is 8 px wide in the normal atlas the game receives (32 px in the cell
    at the default 1/4), and leaves the cell flat after that. The reader
    takes plain, signed, scientific and CRLF forms."""
    import universal_atlas_builder

    def tiling_of(mat_body: str) -> tuple:
        with tempfile.TemporaryDirectory() as mat_dir:
            mat_path = Path(mat_dir) / "Tiled.mat"
            mat_path.write_bytes(mat_body.encode("utf-8"))
            return tuple(universal_atlas_builder.parse_unity_material_file(mat_path, {})["bump_tiling"])

    def bump_block(scale_text: str, line_end: str = "\n") -> str:
        return line_end.join(["m_Name: Tiled", "    - _BumpMap:", "        m_Texture: {fileID: 2800000, guid: 0123456789abcdef0123456789abcdef, type: 3}",
                              "        m_Scale: " + scale_text, "        m_Offset: {x: 0, y: 0}", ""])

    passed = tiling_of(bump_block("{x: 100, y: 100}")) == (100.0, 100.0)
    passed &= tiling_of(bump_block("{x: -100, y: 2.5}")) == (-100.0, 2.5)
    passed &= tiling_of(bump_block("{x: 1e+02, y: 1E-05}")) == (100.0, 1e-05)
    passed &= tiling_of(bump_block("{x: 30, y: 30}", "\r\n")) == (30.0, 30.0)
    passed &= tiling_of("m_Name: Plain\n") == (1.0, 1.0)  # no normal map: the default, 1x1
    builder_text = (Path(__file__).resolve().parent / "universal_atlas_builder.py").read_text(encoding="utf-8")
    passed &= "bump_img = _bump_cell_image(bump_tex, bump_tiling, cell_width, cell_height, normal_ratio)" in builder_text and "max_bump_tile" not in builder_text
    passed &= "_MICRO_NORMAL_TILING = 8.0" in builder_text and "_MICRO_NORMAL_MIN_REPEAT_PX = 8" in builder_text
    passed &= "planned_normal_size = min(atlas_size, normal_size) if normal_size > 0 else min(atlas_size, 512)" in builder_text
    passed &= "normal_ratio = planned_normal_size / float(atlas_size)" in builder_text
    passed &= '"bump_tiling": mat_info.get("bump_tiling", [1.0, 1.0]),' in builder_text  # the value reaches the cell that decides
    passed &= 'bump_scale_uv = _tex_scale_prop("_BumpMap") or tuple(parent_info.get("bump_tiling") or (1.0, 1.0))' in builder_text  # a child keeps its parent's tiling
    passed &= 'entry_data.get("bump_tiling")' in builder_text
    if universal_atlas_builder.Image is not None:
        passed &= _micro_normal_behaviour(universal_atlas_builder)
    return print_status_result("Atlas: a normal map tiled 8x or more is repeated as Unity does, not stretched once (the tiling is read in plain, signed, scientific and CRLF forms)", passed)


def _micro_normal_behaviour(builder) -> bool:
    """The cell a tiled normal map fills: stretched once under 8x; repeated at 8x or more while one repeat is 8 px wide in the normal atlas
    the game receives (32 px in the cell at the default 1/4); flat after that. Red climbs along the columns and green along the rows, so a
    swapped or a missing axis shows."""
    ramp = builder.Image.new("RGBA", (256, 256))
    ramp.putdata([(column, row, 255, 255) for row in range(256) for column in range(256)])
    with tempfile.TemporaryDirectory() as folder:
        ramp_path = Path(folder) / "ramp.png"
        ramp.save(ramp_path)

        def pixel_at(tiling, cell, column, row, channel, ratio=0.25):
            cell_image = builder._bump_cell_image(ramp_path, tiling, cell, cell, ratio)
            return None if cell_image is None else cell_image.getpixel((column, row))[channel]

        def red_at(tiling, cell, column):
            return pixel_at(tiling, cell, column, 0, 0)

        def green_at(tiling, cell, row):
            return pixel_at(tiling, cell, 0, row, 1)

        passed = red_at((4, 4), 1024, 1) < 8 and red_at((4, 4), 1024, 1020) > 240  # under 8x: one ramp over the whole cell, as before
        passed &= green_at((4, 4), 1024, 1) < 8 and green_at((4, 4), 1024, 1020) > 240
        passed &= red_at((12, 12), 1024, 1) < 8 and red_at((12, 12), 1024, 40) > 100 and red_at((12, 12), 1024, 86) < 24  # 12x: the ramp starts again
        passed &= green_at((12, 12), 1024, 1) < 8 and green_at((12, 12), 1024, 40) > 100 and green_at((12, 12), 1024, 86) < 24  # ...down the rows too
        passed &= red_at((-12, -12), 1024, 40) > 100 and red_at((-12, -12), 1024, 86) < 24  # the sign is ignored: it repeats the same way
        passed &= red_at((0, 0), 1024, 1020) > 240  # a degenerate tiling stays one stretch
        passed &= red_at((100, 100), 1024, 0) is None  # pores at 100x: a repeat is 10 px, the cell stays flat
        passed &= red_at((8, 8), 512, 0) is not None and red_at((16, 16), 512, 0) is not None and red_at((17, 17), 512, 0) is None  # the 32 px limit
        passed &= red_at((8, 8), 1024, 127) > 240 and red_at((8, 8), 1024, 129) < 24 and red_at((7.9, 7.9), 1024, 129) > 24  # 8x repeats, 7.9x does not
        # each axis counts by itself and is not swapped: (1, 10) is one ramp across and ten down, (10, 1) the other way round
        passed &= red_at((1, 10), 1024, 1020) > 240 and green_at((1, 10), 1024, 1) < 8 and green_at((1, 10), 1024, 50) > 100 and green_at((1, 10), 1024, 103) < 24
        passed &= green_at((10, 1), 1024, 1020) > 240 and red_at((10, 1), 1024, 1) < 8 and red_at((10, 1), 1024, 50) > 100 and red_at((10, 1), 1024, 103) < 24
        passed &= red_at((100, 1), 1024, 0) is None and red_at((1, 100), 1024, 0) is None  # the height counts too
        passed &= red_at((8.6, 8.6), 1024, 116) < 24 and green_at((8.6, 8.6), 1024, 116) < 24  # 8.6 rounds to 9 repeats of 113 px, not 8 of 128
        # the limit follows the normal atlas the game receives, not the diffuse cell: 12x in 1024 px is 85 px a repeat
        passed &= pixel_at((12, 12), 1024, 0, 0, 0, 0.25) is not None and pixel_at((12, 12), 1024, 0, 0, 0, 0.125) is not None
        passed &= pixel_at((12, 12), 1024, 0, 0, 0, 0.0625) is None and pixel_at((24, 24), 1024, 0, 0, 0, 0.125) is None
        passed &= pixel_at((4, 4), 1024, 0, 0, 0, 0.0625) is not None  # under 8x the ratio does not matter
        # a tiling no one writes does not stop the build
        passed &= red_at((float("inf"), 1), 1024, 0) is None and red_at((1, float("nan")), 1024, 0) is None
        cell_image = builder._bump_cell_image(ramp_path, (12, 12), 1000, 700)
        passed &= cell_image is not None and cell_image.size == (1000, 700)  # a cell that does not divide still comes out whole
        wide = builder._bump_cell_image(ramp_path, (10, 14), 1000, 700)  # a cell that is not square: 100 px across a repeat, 50 down
        passed &= wide is not None and wide.size == (1000, 700) and wide.getpixel((99, 0))[0] > 240 and wide.getpixel((102, 0))[0] < 24
        passed &= wide.getpixel((0, 49))[1] > 240 and wide.getpixel((0, 52))[1] < 24
    return passed


def _gem_checks(print_status_result) -> bool:
    """lilToon Gem materials reach the shader through gem_* keys (and only they do); the shader piece is wired after the reflection."""
    import vtoon_gem
    import vtoon_profile_helper as vtp

    asi_dir = Path(__file__).resolve().parent.parent / "vtoon_asi"
    gem_mat = {"shader_guid": "a8d94439709469942bc7dcc9156ba110", "floats": {"_GemEnvContrast": 4.5, "_GemParticleLoop": 8.0, "_GemChromaticAberration": 0.385},
               "colors": {"_GemParticleColor": (4.0, 2.0, 1.0, 1.0)}}
    fields = vtoon_gem.gem_fields_from_mat(gem_mat)
    slot = vtp.build_vtoon_slot_from_mat(gem_mat)
    plain = vtp.build_vtoon_slot_from_mat({"shader_guid": "", "floats": {}})
    config = (asi_dir / "vtoon_config.hpp").read_text(encoding="utf-8")
    shaders = (asi_dir / "vtoon_shaders_hlsl.hpp").read_text(encoding="utf-8")
    gem_hlsl = (asi_dir / "vtoon_gem_hlsl.hpp").read_text(encoding="utf-8")
    passed = fields == {"gem_env_contrast": 4.5, "gem_particle_loop": 8.0, "gem_chromatic": 0.385, "gem_particle_strength": 4.0 ** 2.2}  # the HDR colour goes to linear like the other pieces
    passed &= slot.get("gem_env_contrast") == 4.5 and "gem_env_contrast" not in plain  # other materials keep the zeros: not a gem
    passed &= vtoon_gem.gem_fields_from_mat({"shader_guid": "69f861c14129e724096c0955f8079012"}).get("gem_env_contrast") == 2.0  # ltsmulti_gem, defaults
    passed &= vtoon_gem.gem_fields_from_mat({"shader_guid": "0e3ece1bd59542743bccadb21f68318e"}) == {}  # another transparent lilToon shader
    for key, field in (("gem_env_contrast", "reflectionToon[3]"), ("gem_particle_loop", "reflectionApply[1]"), ("gem_chromatic", "reflectionApply[2]"), ("gem_particle_strength", "reflectionApply[3]")):
        passed &= f'"{key}") curMatPtr->{field}' in config.replace('keyStr == "', '"').replace('"" ', '"')
    passed &= shaders.index("ApplyLilReflection(outColor") < shaders.index("ApplyLilGem(outColor") and 'vtoon_gem_hlsl.hpp"' in shaders
    passed &= "if (gemContrast < 0.999) return litColor;" in gem_hlsl and "min(gemColor, float3(4.0, 4.0, 4.0))" in gem_hlsl
    import vtoon_slot_variants as variants

    # a gem never takes a slot from a material that already has one: the 16 slots are full, the gem merges into its type, nothing else moves
    cloth = [{"slot_type": 0, "area": 100.0 - variant_no, "fields": {"shadow_strength": 0.1 * variant_no}} for variant_no in range(9)]
    small_alpha = {"slot_type": 5, "area": 3.0, "fields": {"shadow_strength": 0.7}}
    plain_metal = {"slot_type": 7, "area": 2.0, "fields": {"shadow_strength": 0.9}}
    gem_entry = {"slot_type": 7, "area": 1.0, "fields": dict(fields)}
    without_gem = variants.assign_variant_slots(cloth + [small_alpha, plain_metal])
    with_gem = variants.assign_variant_slots(cloth + [small_alpha, plain_metal, gem_entry])
    passed &= with_gem[:-1] == without_gem  # every other material keeps its slot, so no avatar changes look because of a gem
    return print_status_result("lilToon Gem: gem_* keys only for Gem shaders, packed in the reserved material fields, shaded after the reflection", passed, str(fields))
