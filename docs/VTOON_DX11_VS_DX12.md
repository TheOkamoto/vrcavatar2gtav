# VToon on GTA V Legacy (DX11) and Enhanced (DX12): how the same shader is applied

**English** · [Português (BR)](VTOON_DX11_VS_DX12.pt-BR.md) · [日本語](VTOON_DX11_VS_DX12.ja.md)

Back to [VToon (Legacy)](VTOON.md) · [Deployment & Technical Guide](DEPLOYMENT_GUIDE.md)

The lilToon-style shading itself is **one piece of code**: `EvaluateLilToonSurface` (cel steps, MatCap, rim, reflection, glitter, emission, outline) lives in
`scripts/vtoon_asi/` and the Enhanced plugin compiles that same source (`enhanced/vtoon/vtoon_core_export.cpp`). What differs is how each game lets us put that
code between the game's own draws, and therefore **where its inputs come from**. This page describes both plumbings and what the difference means for a shader change.
Facts here are read from the code; the Enhanced hashes and indices are for GTA V Enhanced build 1.0.1158.16.

## 1. The two plugins at a glance

| | Legacy (`GTAVVToon.asi`, Direct3D 11) | Enhanced (`VToonTrace.asi`, Direct3D 12) |
| :--- | :--- | :--- |
| Entry | trampolines on `D3D11CreateDevice*` (`vtoon_detour.hpp`), then the COM v-tables of the device and each context are patched | waits for `D3D12Core.dll`, creates a throw-away device and patches the **shared v-tables** of `ID3D12Device`, `ID3D12GraphicsCommandList` and the pipeline library |
| What is hooked | `CreatePixelShader`, `CreateDeferredContext`, `PSSetShader`, `PSSetShaderResources`, `OMSetRenderTargets`, `Draw`, `DrawIndexed`, `DrawInstanced`, `ExecuteCommandList` | device: `CreateGraphicsPipelineState`, `CreateRootSignature`, `CreateCommandList`, `CreateRenderTargetView`; list: `DrawIndexedInstanced`, `DrawInstanced`, `SetPipelineState`, `OMSetRenderTargets`, `IASetVertexBuffers`, `RSSetViewports`, `SetGraphicsRootSignature`, `SetGraphicsRootDescriptorTable`, `SetDescriptorHeaps`, `Reset`; the pipeline-library load methods |
| How a game shader is recognised | when the game creates a pixel shader, `D3DReflect` reads its cbuffers, local variables and textures and classifies it (`PedGbufStandard`, `PedGbufHairCutout`, `PedGbufHairA2C`, `PedForwardAlpha`, `DirectionalLighting`, `LocalLight`...) | a table of **vertex-shader and pixel-shader hash pairs** plus the vertex stride and the render-target formats of the pipeline (`PassFor` in `vtoon_live.hpp`): opaque ped = 3 `B8G8R8A8` targets and stride 72 or 64; translucent ped = 5 targets with `SRC_ALPHA` blending; the sun lighting pass = three known pixel-shader hashes on one `R16G16B16A16F` target |
| How a character is recognised | the diffuse atlas carries an 8x4 watermark in mip 0; a tiny GPU probe pass (`vtoon_probe.hpp`) reads the signature of each resident atlas texture once and caches the verdict | the same watermark, read **inside the pixel shader** (`VToonCharacterId` in `vtoon_id.hlsli`); the draw is replayed and the shader discards it if the atlas is not an avatar |
| Private resources | extra SRVs/CBVs bound to free slots (`t19` lit scene copy, `t20` mask, `b12` hair split...) | GTA V Enhanced uses **bindless descriptor heaps and a root signature of three descriptor tables**, so the plugin copies each root signature and appends private **root parameters in `space3`** (constants, root SRVs, a root UAV), addressed by GPU virtual address |
| Replacing a draw | swaps the pixel shader (and often the blend state) of the very draw, or replays it into scratch targets | creates **copies of the game's PSO** with the VToon pixel shaders and the extended root signature (depth test EQUAL, no depth write) and replays the draw with them after the game's own draw |
| Per-pixel data for the lighting pass | extra render target (`VToonMaskRT`) written in the G-buffer pass | a **raw buffer of 32 bytes per pixel** written through a root UAV by an early-depth-stencil pixel shader (`MainMaskOnly`, `vtoon_mask.hlsl`), with a frame tag inside the buffer |
| Threads | one immediate context plus deferred contexts | command lists are recorded on several threads and can migrate between them: the plugin keeps a table keyed by list (`vtoon_recorder.hpp`), never thread-local state |
| Game data it cannot read from a render callback | ScriptHookV thread: camera angle, hour, interior, FOV, near clip | same: a ScriptHookV script (`vtoon_scene.hpp`) samples them into atomics that the draw hook reads |

## 2. The frame, pass by pass

```
                 Legacy (DX11)                                   Enhanced (DX12)
G-buffer ped     MainPedGBuffer REPLACES the ped shader:         the game's ped draw runs first; the plugin replays it with
                 albedo, normal (+bump), specular, AO natural    MainMaterial (albedo for the local lights, specular 0)
                 and artificial (own formulas), mask RT          and with MainMaskOnly (32 B/pixel into the mask buffer)
Sun lighting     the game's pass runs, then the overlay          the game's DirectionalLighting draw runs, then a copy of its
                 (MainDeferredOverlay) draws over the            PSO with our pixel shader and blending OFF draws over the
                 character pixels                                character pixels (it discards every other pixel)
Local lights     point / spot volumes add on the G-buffer        same, on the albedo MainMaterial wrote
Translucent      MainForwardAlpha (+ optional light transfer)    MainMaterial with VTOON_FORWARD (+ optional light transfer)
```

### Legacy in short
1. The ped's G-buffer draw is replaced by a VToon shader. It computes the albedo, the bump-perturbed normal and **its own occlusion terms** from the vertex colour and the
   game's constants (`vertAo * globalScalars...`), and writes the mask render target with the character id, the specular intensity and the atlas uv.
2. After the game's directional light, the overlay reads **its own G-buffer** (albedo, normal, specular, AO) and the mask, shades with the shared core and writes the result.
3. Translucent hair and cloth go through `MainForwardAlpha`; the opaque neighbour's lit scene is copied (`t19`) so the light can be transferred.

### Enhanced in short
1. The game's own ped draw happens as usual and the plugin replays it with copies of its pipeline: `MainMaterial` (opaque variant) writes the albedo that the game's local lights read
   (and zero specular), `MainMaskOnly` stores what the overlay needs (albedo, depth, atlas uv, normal with the normal maps applied, role flags). The wetness is applied to the albedo in both.
2. The overlay is a copy of the game's `DirectionalLighting` pipeline with our pixel shader. Its inputs are the mask buffer **plus the game's own G-buffer channels**: the occlusion
   in `t15`, stencil in `t16`, depth in `t17`, and the constant buffers `b4` (misc) and `b5` (lighting) of that pass. Everything it does not find in the mask comes from there.
3. Translucent parts use `MainMaterial` with `VTOON_FORWARD`, reading `b2`, `b5`, `b6`, `b7` and `b9` of the ped draw (matrices, misc, lighting, ped constants, water).

## 3. What the difference means when you change a shader

| Input of the shading | Legacy | Enhanced | Consequence |
| :--- | :--- | :--- | :--- |
| Albedo | G-buffer (its own) | mask buffer | same value; the **G-buffer albedo of the Enhanced only feeds the local lights** |
| Normal | G-buffer (its own, with bump) | mask buffer (normal maps applied in `MainMaskOnly`) | same |
| Natural / artificial AO | computed in the G-buffer pass; **artificial AO is 0 outdoors** | the game's own channels (`t15`) | needs compensation: the door gate on the artificial term |
| Specular mask | from the ped's specular map (and the wetness is added to it) | zero | the wet gloss cannot be ported until the original mask exists |
| Sun colour and ambient | `b5/b6` of the Legacy lighting globals | `b5` of the lighting pass (indices 43-49 for the ambient) | same constants, different register |
| Exposure | `misc[14].z` | `b4[14].z` | same |
| Camera lens, hour, interior flag | ScriptHookV thread | ScriptHookV thread (`vtoon_scene.hpp`) | same |
| Wetness (rain, water) | `gDynamicBakesAndWetness.z` (cb5), `pedPadBefore[0]` (cb13) | `b7[3].z` and `b9[0]` of the ped draw, found by diffing two constant-buffer dumps | same meaning, other registers |
| Local lights on the translucent pass | a loop over the forward light list | none | open |
| Sun shadow on the translucent pass | cascaded shadow map sampled in the pass | constant 1 | open |

Rules of thumb:
- **The core is shared**, so a change inside `EvaluateLilToonSurface` (or any `*_hlsl.hpp` it includes) reaches both games; a change in the overlay, the G-buffer or the mask is per game.
- **A value the Legacy writes itself is a value the Enhanced must reconstruct** from the game's channels: when a number is wrong only in the Enhanced, compare the inputs first
  (the Legacy `debug_mode` shows its occlusion terms; the Enhanced `def_cb_probe` logs per-material averages).
- The Enhanced cannot add a shader resource without a **root parameter** (`vtoon_gen9.hpp`): every new buffer needs a slot in `Extend` / `ExtendDeferred`, a binding in `Draw` / `DrawNonIndexed` and
  an entry in the offline test's root signature (`vtoon_link_test.hpp`). The 16-DWORD `Lighting` constant block is full; spare bits live in `reservedTwo` (`overlayFlags`) and in fields a pass does not read.
- Shader hashes, vertex strides and render-target formats are **specific to one game build**. A game update can move the hashes; the plugin then simply stops recognising the pass.

## 4. Test and debug tools

| | Legacy | Enhanced |
| :--- | :--- | :--- |
| Reload settings in game | `F10` (`GTAVVToon.ini`) | `F10` (`VToonTrace.ini`, log `VToonTrace_reload.log`) |
| Debug views | `debug_mode` (several views, e.g. 5 shows the occlusion terms), `F11` panel | `view_debug` (mask tags), `def_cb_probe` (per-material averages in `VToonTrace.log`), the constant-buffer probe (`probe-cb`) |
| Automatic photos | `vtoon_autotest.hpp` (ScriptHookV), shots from an ini | `EnhancedModelSwitch.asi` scenes (`place`, `hour`, `frame`), driven by the same kind of ini |
| Offline check | none | `build_trace.bat` compiles every shader with DXC and runs the D3D12 debug layer on WARP (`build_three.bat`) |
