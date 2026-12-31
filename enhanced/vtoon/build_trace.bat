@echo off
setlocal
set "src=%~dp0"
for %%I in ("%src%..\..\..\staging\enhanced_vtoon") do set "out=%%~fI"
if not exist "%out%\" mkdir "%out%"
pushd "%out%" || exit /b 1
rem The builds of the plugins write into this one folder: one at a time (a second one would write over the files of the first).
mkdir "%out%\.build.lock" 2>nul || goto busy
rem The state the plugin is built from (sources, what is not committed in them, the VTOON_* variables) is read now, and stamped when it is done.
set "build_id=%RANDOM%%RANDOM%%RANDOM%"
python -X utf8 "%src%..\plugin_manifest.py" begin VToonTrace.asi --id %build_id% || goto failed
set "TMP=%out%"
set "TEMP=%out%"
set "vswhere=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if not exist "%vswhere%" goto failed
set "vcvars="
for /f "usebackq delims=" %%I in (`"%vswhere%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "vcvars=%%I\VC\Auxiliary\Build\vcvars64.bat"
if not exist "%vcvars%" goto failed
call "%vcvars%" || goto failed

set "PATH=%WindowsSdkDir%bin\%WindowsSDKVersion%x64;%PATH%"
dxc.exe -T ps_6_0 -E MainUV -WX "%src%vtoon_preview.hlsl" -Fh vtoon_preview.inc -Vn g_uvPreview || goto failed
dxc.exe -T ps_6_0 -E MainAtlas -WX "%src%vtoon_atlas.hlsl" -Fh vtoon_atlas.inc -Vn g_atlasPreview || goto failed
dxc.exe -T ps_6_0 -E MainInputs -WX "%src%vtoon_inputs.hlsl" -Fh vtoon_inputs.inc -Vn g_inputPreview || goto failed
set "flags=/I. /nologo /O2 /EHsc /std:c++17 /MT /W4 /utf-8"
rem Without a package named, the diagnostic shader is compiled against a neutral one (neutral_package.py), not against an avatar's numbers.
if not defined VTOON_PACKAGE (
  python -X utf8 "%src%neutral_package.py" "%out%\neutral_package" || goto failed
  set "VTOON_PACKAGE=%out%\neutral_package"
)
if not defined VTOON_PED_NAME set "VTOON_PED_NAME=player_zero"
if defined VTOON_EXTRA_PED2 if not defined VTOON_EXTRA_PED (
  echo VTOON_EXTRA_PED2 needs VTOON_EXTRA_PED to be set first
  goto failed
)
if defined VTOON_EXTRA_PED3 if not defined VTOON_EXTRA_PED2 (
  echo VTOON_EXTRA_PED3 needs VTOON_EXTRA_PED2 to be set first
  goto failed
)
if defined VTOON_EXTRA_PED4 if not defined VTOON_EXTRA_PED3 (
  echo VTOON_EXTRA_PED4 needs VTOON_EXTRA_PED3 to be set first
  goto failed
)
if defined VTOON_EXTRA_PED4 (
  python -B "%src%vtoon_gen9_profiles.py" "%VTOON_PACKAGE%" vtoon_lit_profile.hlsli --ped-name "%VTOON_PED_NAME%" --extra-ped "%VTOON_EXTRA_PED%" --extra-ped "%VTOON_EXTRA_PED2%" --extra-ped "%VTOON_EXTRA_PED3%" --extra-ped "%VTOON_EXTRA_PED4%" || goto failed
) else if defined VTOON_EXTRA_PED3 (
  python -B "%src%vtoon_gen9_profiles.py" "%VTOON_PACKAGE%" vtoon_lit_profile.hlsli --ped-name "%VTOON_PED_NAME%" --extra-ped "%VTOON_EXTRA_PED%" --extra-ped "%VTOON_EXTRA_PED2%" --extra-ped "%VTOON_EXTRA_PED3%" || goto failed
) else if defined VTOON_EXTRA_PED2 (
  python -B "%src%vtoon_gen9_profiles.py" "%VTOON_PACKAGE%" vtoon_lit_profile.hlsli --ped-name "%VTOON_PED_NAME%" --extra-ped "%VTOON_EXTRA_PED%" --extra-ped "%VTOON_EXTRA_PED2%" || goto failed
) else if defined VTOON_EXTRA_PED (
  python -B "%src%vtoon_gen9_profiles.py" "%VTOON_PACKAGE%" vtoon_lit_profile.hlsli --ped-name "%VTOON_PED_NAME%" --extra-ped "%VTOON_EXTRA_PED%" || goto failed
) else (
  python -B "%src%vtoon_gen9_profiles.py" "%VTOON_PACKAGE%" vtoon_lit_profile.hlsli --ped-name "%VTOON_PED_NAME%" || goto failed
)
cl.exe %flags% /I"%src%..\..\scripts\vtoon_asi" "%src%vtoon_core_export.cpp" || goto failed
vtoon_core_export.exe || goto failed
dxc.exe -T ps_6_0 -HV 2018 -I . -D VTOON_PARITY=1 -D VTOON_USE_TBN=1 -D VTOON_PED_GBUFFER=1 -E MainPedGBuffer -WX "%src%vtoon_material.hlsl" -Fh vtoon_ped_gbuffer_a.inc -Vn g_pedGBufferA || goto failed
dxc.exe -T gs_6_0 -HV 2018 -I . -E MainFurGs -WX "%src%vtoon_fur_gs.hlsl" -Fh vtoon_fur_gs.inc -Vn g_furGs || goto failed
dxc.exe -T ps_6_0 -HV 2018 -I . -D VTOON_PARITY=1 -D VTOON_USE_TBN=1 -D VTOON_PED_GBUFFER=1 -D VTOON_FUR=1 -E MainPedGBuffer -WX "%src%vtoon_material.hlsl" -Fh vtoon_ped_gbuffer_fur.inc -Vn g_pedGBufferFur || goto failed
dxc.exe -T ps_6_0 -HV 2018 -E MainPedReplicaA -WX "%src%vtoon_ped_replica_a.hlsl" -Fh vtoon_ped_replica_a.inc -Vn g_pedReplicaA || goto failed
dxc.exe -T ps_6_0 -HV 2018 -I . -E MainLit -WX "%src%vtoon_lit.hlsl" -Fh vtoon_lit.inc -Vn g_lit || goto failed
dxc.exe -T ps_6_0 -HV 2018 -I . -E MainMaterial -WX "%src%vtoon_material.hlsl" -Fh vtoon_material.inc -Vn g_material || goto failed
dxc.exe -T ps_6_0 -HV 2018 -I . -D VTOON_PARITY=1 -E MainMaterial -WX "%src%vtoon_material.hlsl" -Fh vtoon_parity.inc -Vn g_parity || goto failed
dxc.exe -T ps_6_0 -HV 2018 -I . -D VTOON_PARITY=1 -D VTOON_USE_TBN=1 -E MainMaterial -WX "%src%vtoon_material.hlsl" -Fh vtoon_parity_tbn.inc -Vn g_parityTbn || goto failed
dxc.exe -T ps_6_0 -HV 2018 -I . -D VTOON_PARITY=1 -D VTOON_USE_TBN=1 -D VTOON_DAMAGE=1 -E MainMaterial -WX "%src%vtoon_material.hlsl" -Fh vtoon_parity_tbn_damage.inc -Vn g_parityTbnDamage || goto failed
dxc.exe -T ps_6_0 -HV 2018 -I . -D VTOON_PARITY=1 -D VTOON_FORWARD=1 %VTOON_XFER_DEFS% -E MainMaterial -WX "%src%vtoon_material.hlsl" -Fh vtoon_forward.inc -Vn g_forward || goto failed
dxc.exe -T ps_6_0 -HV 2018 -I . -D VTOON_PARITY=1 -D VTOON_FORWARD=1 -D VTOON_USE_TBN=1 %VTOON_XFER_DEFS% -E MainMaterial -WX "%src%vtoon_material.hlsl" -Fh vtoon_forward_tbn.inc -Vn g_forwardTbn || goto failed
dxc.exe -T ps_6_0 -HV 2018 -I . -E MainDeferredOverlay -WX "%src%vtoon_deferred.hlsl" -Fh vtoon_deferred.inc -Vn g_deferredOverlay || goto failed
dxc.exe -T ps_6_0 -HV 2018 -I . -D DEF_CB_PROBE=1 -E MainDeferredOverlay -WX "%src%vtoon_deferred.hlsl" -Fh vtoon_deferred_probe.inc -Vn g_deferredOverlayProbe || goto failed
dxc.exe -T ps_6_0 -HV 2018 -I . -D VTOON_NATIVE_RAY=1 -E MainDeferredOverlay -WX "%src%vtoon_deferred.hlsl" -Fh vtoon_deferred_ray.inc -Vn g_deferredOverlayRay || goto failed
dxc.exe -T ps_6_0 -HV 2018 -I . -E MainMaskOnly -WX "%src%vtoon_mask.hlsl" -Fh vtoon_mask.inc -Vn g_maskOnly || goto failed
dxc.exe -T ps_6_0 -HV 2018 -I . -D VTOON_USE_TBN=1 -E MainMaskOnly -WX "%src%vtoon_mask.hlsl" -Fh vtoon_mask_tbn.inc -Vn g_maskOnlyTbn || goto failed
dxc.exe -T ps_6_0 -HV 2018 -I . -D VTOON_USE_TBN=1 -D VTOON_DAMAGE=1 -E MainMaskOnly -WX "%src%vtoon_mask.hlsl" -Fh vtoon_mask_tbn_damage.inc -Vn g_maskOnlyTbnDamage || goto failed
dxc.exe -T ps_6_0 -HV 2018 -I . -D VTOON_USE_TBN=1 -D VTOON_TEST_BUMPINESS=1 -E MainMaskOnly -WX "%src%vtoon_mask.hlsl" -Fh vtoon_mask_tbn_test.inc -Vn g_maskTbnTest || goto failed
dxc.exe -T ps_6_0 -HV 2018 -I . -D VTOON_FUR=1 -E MainMaskOnly -WX "%src%vtoon_mask.hlsl" -Fh vtoon_mask_fur.inc -Vn g_maskOnlyFur || goto failed
dxc.exe -T ps_6_0 -HV 2018 -I . -D VTOON_USE_TBN=1 -D VTOON_FUR=1 -E MainMaskOnly -WX "%src%vtoon_mask.hlsl" -Fh vtoon_mask_tbn_fur.inc -Vn g_maskOnlyTbnFur || goto failed
dxc.exe -T vs_6_0 -E MainLinkVertex -WX "%src%vtoon_link_test_vs.hlsl" -Fh vtoon_link_test_vs.inc -Vn g_linkVs || goto failed
dxc.exe -T vs_6_0 -E MainLinkAlphaVertex -WX "%src%vtoon_link_test_vs.hlsl" -Fh vtoon_link_alpha_vs.inc -Vn g_linkAlphaVs || goto failed
dxc.exe -T cs_6_0 -E MainMaskLayoutTest -WX "%src%vtoon_mask_layout_test.hlsl" -Fh vtoon_mask_layout_test.inc -Vn g_maskLayoutTest || goto failed
dxc.exe -T ps_6_0 -HV 2018 -I . -E MainCbProbe -WX "%src%vtoon_cb_probe.hlsl" -Fh vtoon_cb_probe.inc -Vn g_cbProbeOpaque || goto failed
dxc.exe -T ps_6_0 -HV 2018 -I . -D PROBE_ALPHA=1 -E MainCbProbe -WX "%src%vtoon_cb_probe.hlsl" -Fh vtoon_cb_probe_alpha.inc -Vn g_cbProbeAlpha || goto failed
rem The wheel of the expression menu (M3): its two shaders, and the test that draws it on WARP before the plugin that carries it is built.
dxc.exe -T vs_6_0 -E MainRadialVs -WX "%src%vtoon_radial_overlay.hlsl" -Fh vtoon_radial_vs.inc -Vn g_radialVs || goto failed
dxc.exe -T ps_6_0 -E MainRadialPs -WX "%src%vtoon_radial_overlay.hlsl" -Fh vtoon_radial_ps.inc -Vn g_radialPs || goto failed
cl.exe %flags% "%src%u2r_radial_overlay_gen9_test.cpp" d3d12.lib dxgi.lib user32.lib gdi32.lib ole32.lib windowscodecs.lib || goto failed
u2r_radial_overlay_gen9_test.exe "%out%\u2r_radial_overlay_gen9_test.png" || goto failed
rem The particle sprites of the avatar (M4): their two shaders, and the test that draws them on WARP (alpha, additive, mip chain, stretched, the ring of slots) before the plugin that carries them is built.
dxc.exe -T vs_6_0 -E MainParticleVs -WX "%src%vtoon_particle_overlay.hlsl" -Fh vtoon_particle_vs.inc -Vn g_particleVs || goto failed
dxc.exe -T ps_6_0 -E MainParticlePs -WX "%src%vtoon_particle_overlay.hlsl" -Fh vtoon_particle_ps.inc -Vn g_particlePs || goto failed
cl.exe %flags% "%src%u2r_particle_overlay_gen9_test.cpp" d3d12.lib dxgi.lib user32.lib gdi32.lib ole32.lib windowscodecs.lib || goto failed
u2r_particle_overlay_gen9_test.exe "%out%\u2r_particle_overlay_gen9_test.png" || goto failed
rem The menu test script (steps, waits, checks, the `set` verb of the game tests): offline, with a fake wheel.
cl.exe %flags% "%src%u2r_menu_test_gen9_test.cpp" || goto failed
u2r_menu_test_gen9_test.exe || goto failed
rem The gate that keeps the hidden swap chain of the M2 out of the start of Streamline (the crash in sl.pcl.dll of 26/12 and 28-29/12/2026): its test, with the model of the crash, runs first.
cl.exe %flags% "%src%vtoon_sl_gate_test.cpp" user32.lib || goto failed
vtoon_sl_gate_test.exe || goto failed
rem The limit of avatars of the fur file (the 16 left behind when the profiles went to 24 took the fur of every avatar away): the test of ValidateFur.
cl.exe %flags% "%src%vtoon_fur_validate_test.cpp" || goto failed
vtoon_fur_validate_test.exe || goto failed
cl.exe %flags% /LD "%src%vtoon_asi.cpp" /Fe:VToonTrace.asi d3d12.lib dxgi.lib user32.lib winmm.lib gdi32.lib ole32.lib windowscodecs.lib || goto failed
rem The ASI reads these four files from its own folder (see ReadSidecar), so they ship beside it and the ASI stays small.
copy /y vtoon_panels.bin VToonTrace_panels.bin >nul || goto failed
copy /y vtoon_normal.bin VToonTrace_normal.bin >nul || goto failed
copy /y vtoon_bump2nd.bin VToonTrace_bump2nd.bin >nul || goto failed
copy /y vtoon_emission.bin VToonTrace_emission.bin >nul || goto failed
copy /y vtoon_profiles.bin VToonTrace_profiles.bin >nul || goto failed
if exist vtoon_fur.bin (copy /y vtoon_fur.bin VToonTrace_fur.bin >nul || goto failed) else (del VToonTrace_fur.bin 2>nul)
cl.exe %flags% "%src%vtoon_trace_test.cpp" d3d12.lib dxgi.lib user32.lib || goto failed
vtoon_trace_test.exe || goto failed
rem Optional, needs the game's native shaders dumped by dump_native (they are not in the repository): the replica of the ped pixel shader
rem against the native one on WARP, every branch forced.
if defined VTOON_NATIVE_DUMP (
  dxc.exe -T vs_6_0 -HV 2018 -E MainPedDiffVs -WX "%src%vtoon_ped_diff_vs.hlsl" -Fh vtoon_ped_diff_vs.inc -Vn g_pedDiffVs || goto failed
  cl.exe %flags% "%src%vtoon_ped_diff_test.cpp" d3d12.lib dxgi.lib || goto failed
  vtoon_ped_diff_test.exe || goto failed
  rem the wounds the avatar's passes put on a colour (VToonPedDamage) against the same native shader, damage on and off, tattoo off
  dxc.exe -T ps_6_0 -HV 2018 -I . -E MainDamageProbe -WX "%src%vtoon_damage_probe.hlsl" -Fh vtoon_damage_probe.inc -Vn g_damageProbe || goto failed
  cl.exe %flags% "%src%vtoon_damage_diff_test.cpp" d3d12.lib dxgi.lib || goto failed
  vtoon_damage_diff_test.exe || goto failed
)
python -X utf8 "%src%..\plugin_manifest.py" stamp VToonTrace.asi --id %build_id% || goto failed
rmdir "%out%\.build.lock" 2>nul
popd
exit /b 0
:failed
rmdir "%out%\.build.lock" 2>nul
popd
exit /b 1
:busy
echo Another build of the plugins is running in %out%. If none is, delete the folder %out%\.build.lock and run this again.
popd
exit /b 1
