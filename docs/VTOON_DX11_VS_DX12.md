# VToon on GTA V Legacy (DX11) and Enhanced (DX12): how the same shader is applied

**English** · [Português (BR)](VTOON_DX11_VS_DX12.pt-BR.md) · [日本語](VTOON_DX11_VS_DX12.ja.md)

Back to [VToon (Legacy)](VTOON.md) · [Deployment & Technical Guide](DEPLOYMENT_GUIDE.md)

The lilToon-style shading core is **one piece of code**: `EvaluateLilToonSurface` (cel steps, MatCap, rim, reflection, glitter...) lives in
`scripts/vtoon_asi/vtoon_shaders_hlsl.hpp` and the Enhanced plugin compiles that same source (`enhanced/vtoon/vtoon_core_export.cpp`). The animated emission and the outline are **not**
part of it: each game's overlay adds them (`vtoon_emission_anim_hlsl.hpp` and the overlay in the Legacy, `vtoon_emission_gen9.hlsli` and `vtoon_deferred.hlsl` in the Enhanced).
What differs is how each game lets us put that code between the game's own draws, and therefore **where its inputs come from**. This page describes both plumbings and what the
difference means for a shader change. The facts are read from the code (and audited against it); the Enhanced hashes and indices are for GTA V Enhanced build 1.0.1158.16.

## 1. The two plugins at a glance

| | Legacy (`GTAVVToon.asi`, Direct3D 11) | Enhanced (`VToonTrace.asi`, Direct3D 12) |
| :--- | :--- | :--- |
| Entry | trampolines on `D3D11CreateDevice*` (`vtoon_detour.hpp`), then the COM v-tables of the device and of each context are patched; after a `Flush` the six `Draw*` methods also get inline detours in `d3d11.dll` | waits for `D3D12Core.dll`, calls `D3D12CreateDevice` (the adapter's device, the one the game uses) and patches the **shared v-tables** of `ID3D12Device`, `ID3D12GraphicsCommandList` and the pipeline library |
| What is hooked | device: `CreateBuffer`, `CreatePixelShader`, `CreateDeferredContext(1)`, `GetImmediateContext(1)`; context: `PSSetShader`, `Draw`, `DrawIndexed`, `DrawInstanced`, `DrawIndexedInstanced`, the two indirect draws, `ClearState`, `Flush`, `ExecuteCommandList`; swap chain: `Present` when the ScriptHookV present callback is not registered. The bindings are not hooked: they are **read back at draw time** (`PSGetShaderResources`, `OMGetRenderTargets`) | device: `CreateGraphicsPipelineState`, `CreateRootSignature`, `CreateCommandList`, `CreateRenderTargetView`; list: `DrawIndexedInstanced`, `DrawInstanced`, `SetPipelineState`, `OMSetRenderTargets`, `IASetVertexBuffers`, `RSSetViewports`, `SetGraphicsRootSignature`, `SetGraphicsRootDescriptorTable`, `SetDescriptorHeaps`, `Reset`; the two pipeline-library load methods |
| How a game shader is recognised | when the game creates a pixel shader, `D3DReflect` reads the cbuffer names and variables, the bound resources and the number of input and output parameters, and classifies it (`PedGbufStandard`, `PedGbufHairCutout`, `PedGbufHairA2C`, `PedForwardAlpha`, `DirectionalLighting`, `LocalLight`...) | a table of **(vertex shader, pixel shader) hash pairs** plus the vertex stride and the pipeline's render-target formats (`PassFor`, `vtoon_live.hpp`): opaque ped = 5 targets (four `B8G8R8A8` and one `R16G16_FLOAT`), `D32S8` depth, no blend, stride 72 or 64, and a mesh listed in `VToonTrace.txt`; translucent ped = 5 targets with `SRC_ALPHA` blending (`CompatibleAlpha`); the sun lighting pass (`IsDeferredLightingMatch`) = a hash pair on one `R16G16B16A16F` target, `D32S8`, no blend; the ini key `deferred_pass` chooses which of the three known pairs are accepted (the default takes two of them) |
| How a character is recognised | the diffuse atlas carries an 8x4 watermark in mip 0; a tiny GPU probe pass (`vtoon_probe.hpp`) reads the signature of each resident atlas texture once and caches the verdict | the same watermark, read **inside the pixel shader** (`VToonCharacterId`, `vtoon_id.hlsli`); `MainMaterial` discards the draw when the atlas is not an avatar, `MainMaskOnly` returns without writing (`[earlydepthstencil]` forbids `discard`) |
| Private resources | extra SRVs/CBVs bound to free slots (`t19` lit scene copy, `t20` mask, `b12` hair split...) | GTA V Enhanced uses **bindless descriptor heaps**: the ped passes have a root signature of three descriptor tables and the sun lighting pass of two, so the plugin copies each root signature, appends private **root parameters in `space3`** (root constants passed by value, root SRVs and a root UAV addressed by GPU virtual address) and a static sampler `s0, space3` |
| Replacing a draw | swaps the pixel shader (and often the blend state) of the very draw, or replays it into scratch targets | creates **copies of the game's PSO** with the VToon pixel shaders and the extended root signature. Opaque ped: the game's draw runs first, then copies replay it (depth test EQUAL, no depth write). Translucent ped: the game's draw is replaced by a copy that only writes alpha and the other targets, then a hair copy (depth writes on, the game's depth function), then the VToon copy (no depth write). Sun lighting: a copy with our pixel shader, depth test off and blend off |
| Per-pixel data for the lighting pass | an extra render target (`VToonMaskRT`, `R32G32B32A32_FLOAT`) written in the G-buffer pass | a **raw buffer of 32 bytes per pixel** written through a root UAV by `MainMaskOnly` (`vtoon_mask.hlsl`, `[earlydepthstencil]`), with a frame tag inside the buffer |
| Threads | one immediate context plus deferred contexts | command lists are recorded on several threads and can migrate between them: the plugin keeps a table keyed by list (`vtoon_recorder.hpp`), never thread-local state |
| Game data a render callback cannot read | the ScriptHookV thread samples only the camera **FOV and near clip** (for the distance outline) and drives the autotest; the camera ray comes from the GPU, the interior flag from the stencil and `globalScalars2.z`, and the hour is not used | a ScriptHookV script (`vtoon_scene.hpp`) samples camera angles, hour, interior flag, FOV and near clip into atomics that the draw hook reads (the shaders still prefer the GPU's camera forward vector) |

## 2. The frame, pass by pass

```
                 Legacy (DX11)                                   Enhanced (DX12)
G-buffer ped     MainPedGBuffer REPLACES the ped shader:         the game's ped draw runs first; the plugin replays it with
                 albedo, normal (+bump), AO natural and          MainMaterial (albedo for the local lights, specular 0)
                 artificial (own formulas), mask RT              and with MainMaskOnly (32 B/pixel into the mask buffer)
Sun lighting     the game's pass runs, then the overlay          the game's DirectionalLighting draw runs, then a copy of its
                 (MainDeferredOverlay) draws over the            PSO with our pixel shader and blending OFF draws over the
                 character pixels                                character pixels (it discards every other pixel)
Local lights     point / spot volumes add on the G-buffer        same, on the albedo MainMaterial wrote
Translucent      MainForwardAlpha (+ optional light transfer)    MainMaterial with VTOON_FORWARD (+ optional light transfer)
```

### Legacy in short
1. The ped's G-buffer draw is replaced by a VToon shader. It computes the albedo, the bump-perturbed normal and **its own occlusion terms** from the vertex colour and the
   game's constants (`vertAo * globalScalars...`), and writes the mask render target with the character id plus the specular intensity (in `.x`), the depth and the atlas uv.
2. After the game's directional light, the overlay reads **its own G-buffer** (albedo, normal, AO; the specular channel only carries the game's sun shadow in `.w`) and the mask,
   shades with the shared core and writes the result.
3. Translucent hair and cloth go through `MainForwardAlpha`; the opaque neighbour's lit scene is copied (`t19`) so the light can be transferred.

### Enhanced in short
1. The game's own ped draw happens as usual and the plugin replays it with copies of its pipeline: `MainMaterial` (opaque variant) writes the albedo that the game's local lights read
   (and zero specular), `MainMaskOnly` stores what the overlay needs (albedo, depth, atlas uv, normal with the normal maps applied, role flags). The wetness is applied to the albedo in both.
2. The overlay is a copy of the game's `DirectionalLighting` pipeline with our pixel shader. Its inputs are the mask buffer **plus the game's own G-buffer channels**: the sun shadow in `t14.w`,
   the occlusion in `t15`, stencil in `t16`, depth in `t17`, and the constant buffers `b4` (misc) and `b5` (lighting) of that pass. Everything it does not find in the mask comes from there.
3. Translucent parts use `MainMaterial` with `VTOON_FORWARD`, reading `b2`, `b5`, `b6`, `b7` and `b9` of the ped draw (matrices, misc, lighting, ped constants, water).

## 3. What the difference means when you change a shader

| Input of the shading | Legacy | Enhanced | Consequence |
| :--- | :--- | :--- | :--- |
| Albedo | G-buffer (its own) | mask buffer | same value; the **G-buffer albedo of the Enhanced only feeds the local lights** (written unscaled outdoors, scaled indoors) |
| Normal | G-buffer (its own, with bump) | mask buffer (normal maps applied in `MainMaskOnly`) | same |
| Natural / artificial AO | computed in the G-buffer pass; **the artificial one is 0 outdoors** | the game's own channels (`t15`) | needs compensation: the door gate on the artificial term |
| Specular mask | the ped's specular map times its intensity, carried in the mask `.x` (the wetness is added to it) | zero | the wet gloss cannot be ported until the original mask exists |
| Sun colour and ambient | `lighting_globals` in `b3` (ambient at indices 43 to 49) and `lighting_locals` in `b11` | `b5` of the sun lighting pass (ambient at indices 43 to 49) | same constants, other registers |
| Exposure | `misc_globals` in `b2`, `miscRaw[14].z` (`[13].z` on the older layout) | `b4[14].z` | same value |
| Sun shadow | the game's resolved cascade in the G-buffer specular `.w`, softened over a disk | `t14.w`, softened over the same disk; **the face takes half of it** (the Gen9 cascades are sharper) | the face patch around the mouth at noon |
| Camera lens, interior flag | ScriptHookV (lens only); interior from the stencil and `globalScalars2.z` | ScriptHookV script (`vtoon_scene.hpp`); interior from the script flag and the stencil | see section 1 |
| Wetness (rain, water) | `gDynamicBakesAndWetness.z` (`more_stuff`, `b5`), `pedPadBefore[0]` (`b13`) | `b7[3].z` and `b9[0]` of the ped draw, found by diffing two constant-buffer dumps | same meaning, other registers |
| Local lights on the translucent pass | a loop over the forward light list | none | open |
| Sun shadow on the translucent pass | cascaded shadow map sampled in the pass | the Legacy's `SampleForwardCsmShadow` on the game's own cascades (`vtoon_sunshadow_gen9.hlsli`: four cascades in `t14`, eight taps, slope-scaled bias), **on by default** like the Legacy; the ini key `translucent_sun_shadow = 0` lights the pass with the sun again | done |

Rules of thumb:
- **The shading core is shared**, so a change inside `EvaluateLilToonSurface` (or any `*_hlsl.hpp` it includes) reaches both games; a change in the overlay, the G-buffer, the mask, the emission or the outline is per game.
- **A value the Legacy writes itself is a value the Enhanced must reconstruct** from the game's channels: when a number is wrong only in the Enhanced, compare the inputs first
  (the Legacy `debug_mode` shows its occlusion terms; the Enhanced `def_cb_probe` logs per-material averages).
- The Enhanced cannot add a shader resource without a **root parameter** (`vtoon_gen9.hpp`): every new private buffer needs a slot in `Extend` / `ExtendDeferred` and a binding in `Draw` / `DrawNonIndexed`.
  The offline link test builds its root signature through `Extend`, so private slots follow automatically; `vtoon_link_test.hpp` only changes when a shader starts to read a new **game** resource (`space0` / `space1`).
  The 16-DWORD `Lighting` constant block is full: spare bits live in `reservedTwo` (`overlayFlags`) and in fields a pass does not read.
- Shader hashes, vertex strides and render-target formats are **specific to one game build**. A game update can move the hashes; the plugin then simply stops recognising the pass.

## 4. Test and debug tools

| | Legacy | Enhanced |
| :--- | :--- | :--- |
| Reload settings in game | `F10` (`GTAVVToon.ini`) | `F10` (`VToonTrace.ini`, log `VToonTrace_reload.log`) |
| Debug views | `debug_mode` (several views, e.g. 5 shows the occlusion terms), `F11` panel | `view_debug` (mask tags), `def_cb_probe` (per-material averages in `VToonTrace.log`), the constant-buffer probe (`probe-cb`) |
| Automatic photos | `vtoon_autotest.hpp` (ScriptHookV) takes the shots itself and saves PNGs | `EnhancedModelSwitch.asi` (`enhanced/asi/enhanced_model_switch.cpp`) switches the model, teleports and aims the camera from an ini (`place`, `hour`, `frame`); the photos are taken by external scripts |
| Offline check | `build_test.bat` and `vtoon_compile.cpp` compile the Legacy shaders with DXC and run `vtoon_smoke` on WARP; `scripts/common_tools/test_mod_suite.py` | `build_trace.bat` compiles every shader with DXC and runs `vtoon_trace_test` on WARP; set `VTOON_D3D12_DEBUG=1` to run it under the D3D12 debug layer |
