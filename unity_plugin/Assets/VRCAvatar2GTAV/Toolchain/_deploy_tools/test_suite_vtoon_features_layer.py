"""Source-only checks for the per-feature lilToon modules (vtoon_<feature>.py), called from the PhysBones/Unity suite."""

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
        terminal_progress.set_overall(0, 1)  # alone: inside the six-run suite the bar counts all six runs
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
    # Shinano's Big_Body skin sets `_ShadowBorderRange: 0` with a pink border colour: no pink band along the terminator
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
