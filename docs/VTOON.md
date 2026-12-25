# `GTAVVToon.asi` — lilToon in GTA V Legacy

**English** · [Português (BR)](VTOON.pt-BR.md) · [日本語](VTOON.ja.md)

`GTAVVToon.asi` is a Direct3D 11 plugin that redraws converted avatars with lilToon-style toon shading instead of GTA V's ped PBR lighting. The converter reads every lilToon `.mat` of the avatar and writes the values into `GTAVVToon.ini` plus a few PNG maps in `vtoon_profiles/`. Nothing is set per avatar by hand: any lilToon avatar gets its own profile.

Back to the [README](../README.md) · [Deployment & Technical Guide](DEPLOYMENT_GUIDE.md)

> **After updating to v2.7.7, rebuild your avatars from Unity.** The shadow model now follows lilToon's own order and the profile of every material gains `shadow_2nd_alpha` (the strength of its 2nd shadow). An avatar built before keeps working (a profile without the key counts as 1.0 and the game log says `GTAVVToon.ini: N slots have no shadow_2nd_alpha`), but a material whose 2nd shadow is switched off in Unity shows a dark band until the avatar is rebuilt.

See also: [VToon on Legacy (DX11) and Enhanced (DX12)](VTOON_DX11_VS_DX12.md) — how the same shader is applied in each game.

---

## 1. How it works

1. **Export** — [`vtoon_profile_helper.py`](../scripts/common_tools/vtoon_profile_helper.py) parses each lilToon material (including `m_Parent` inheritance) and its atlas tile. Each feature has its own module (`vtoon_<feature>.py` in `scripts/common_tools/`, shader piece `vtoon_<feature>_hlsl.hpp` in `scripts/vtoon_asi/`).
2. **Recognition** — the ped's diffuse `.ytd` carries a small 8×4 watermark in mip 0 with the character id (`1..31`; protagonists `player_zero=1`, `player_one=2`, `player_two=3`). The ASI reads it and picks the matching `[Char_N]` profile.
3. **G-buffer pass** — the ped's deferred draw is replaced by a VToon shader that writes the material slot, the normal (with lilToon Normal Map 2nd) and turns off GTA's blurry skin pass.
4. **Overlay pass** — after GTA's lighting, a full-screen pass relights the character pixels with lilToon's shading (shadows, rim, MatCap, reflection, outline…). Translucent `ped_alpha` draws (hair tips, glasses) get a matching forward shader.
5. **Hot reload** — `F10` in game reloads `GTAVVToon.ini` and the PNGs; `F11` shows or hides the debug panel.

## 2. Supported lilToon features

| lilToon feature | In GTA V | INI keys / files |
| :--- | :--- | :--- |
| Main color / texture, static Emission | Baked into the diffuse atlas (static) | — |
| Animated Emission (blink, scroll / rotate; 1st and 2nd emission) | Left out of the atlas and drawn by the VToon pass from a strip of emission maps (up to 8 effects per character): `_EmissionBlink`, `_EmissionMap_ScrollRotate`, `_EmissionBlendMask` | `emis_png`, `emis_anim<n>` (`[Char_N]`), `vtoon_emission_anim.py` |
| Main Color 2nd / 3rd | Baked into the atlas like lilToon: decals (clipped once, angle, Copy / Flip, first flipbook frame), MSDF, blend mask, Normal / Add / Screen / Multiply, alpha modes; UV0 layers only, the unlit share is baked as lit | `vtoon_main_layers.py` |
| Alpha cutout / transparent | Cutout threshold, forward `ped_alpha` shader, hair depth writes like Unity, light taken over from the opaque neighbour, per-triangle split of garments with clear parts; a sheer veil (a see-through shirt, tights) stays opaque with what lies under it baked into its texels by its alpha (`blender_sheer_garment_layer.py`) | `cutoff`, `double_sided`, `[Global]` `hair_zwrite`, `hair_unity_alpha`, `alpha_light_transfer`, `alpha_boost` |
| Shadow (1st / 2nd / 3rd) | Half-Lambert cel borders with blur, in lilToon's own order: the 2nd shadow blends in by its alpha (`shadow_2nd_alpha`), the border colour (`shadow_border_color`, `shadow_border_range`) lightens the shadow edge towards the lit colour, and the shadow strength only mixes the final colour | `shadow_color`, `shadow_border`, `shadow_blur`, `shadow_2nd_*`, `shadow_3rd_*`, `shadow_border_color`, `shadow_border_range`, `shadow_strength`, `shadow_main_strength`, `shadow_receive`, `shadow_post_ao` |
| Shadow AO map / strength mask | `_ShadowBorderMask` (with AO shift) and `_ShadowStrengthMask` packed per character | `shadow_png` |
| Sun shadow (receive) | GTA's cascaded sun shadow, softened over a small screen disk of the same character so it does not cut blocky patches on faces | `shadow_receive`, `[Global]` `shadow_scale` |
| Lighting limits | `_LightMinLimit` / `_LightMaxLimit` | `light_min_limit`, `light_max_limit` |
| Rim Light | Fresnel rim with border, blur and main-colour mix | `use_rim`, `rim_color`, `rim_border`, `rim_blur`, `rim_fresnel`, `rim_main_strength` |
| Rim Shade | Darkened rim | `rim_shade_color`, `rim_shade_border`, `rim_shade_blur`, `rim_shade_fresnel` |
| Backlight | Light through thin edges facing away from the sun | `backlight_color`, `backlight_border`, `backlight_blur`, `backlight_directivity`, `backlight_view_strength`, `backlight_main_strength`, `backlight_receive_shadow` |
| MatCap | MatCap texture with mask; each clothing or accessory slot keeps its own `_MatCapTex` (a tile of the MatCap PNG), hair and skin use the role MatCap. `_MatCapMainStrength` tints it with the main colour and `_MatCapLod` blurs the tile | `use_matcap`, `matcap_color`, `matcap_main_strength`, `matcap_tile`, `matcap_png` |
| MatCap 2nd | Second MatCap with blend mode, lighting, shadow mask and per-pixel mask | `matcap2nd_*` (`color`, `blend`, `blend_mode`, `enable_lighting`, `shadow_mask`, `main_strength`, `tile`) |
| Reflection / Specular | Smoothness, metallic, reflectance, toon specular, blend mode, anisotropy (hair) | `reflection_*`, `specular_intensity`, `anisotropy` |
| Feature masks | `_MetallicGlossMap`, `_MatCap2ndBlendMask`, `_ReflectionColorTex`, `_SmoothnessTex` per pixel (right half of the LUT PNG) | `lut_png` |
| Normal Map | Main `_BumpMap` goes into the `.ydd` material | — |
| Normal Map 2nd | Tiled detail normal with `_Bump2ndMap` tiling, `_Bump2ndScale` and `_Bump2ndScaleMask` | `bump2nd_png` |
| Fur | lilToon fins grown by a geometry shader in the G-buffer pass: `_FurVector` (+ `_FurVectorTex`), length, gravity, randomize, `_FurLayerNum`, noise with its tiling, `_FurMask`, `_FurLengthMask`, root width, fur AO and fur rim; cutout / two-pass shaders use their cutout pass. Opaque in the G-buffer (cut at half alpha), no touch | `fur_png` |
| Glitter | lilToon Voronoi glitter over the material UV (rescaled to the atlas region): colour, tiling, particle size, contrast, sensitivity, post contrast, angle, light direction, random colour, main strength, lighting and shadow mask. A sparkle stops at twice a lit white surface, like the clipped HDR sparkle in Unity. The colour texture is applied per pixel, so a mask that keeps the glitter on part of a material (eye sparkle on a face texture) keeps it there. Not supported: shape texture, scale randomize, backface mask, animation speed, UV1 | `glitter_*` (`color`, `tiling`, `size`, `contrast`, `sensitivity`, `post_contrast`, `angle`, `light_direction`, `random_color`, `main_strength`, `enable_lighting`, `shadow_mask`) |
| Gem | lilToon Gem approximated: reflection of the surroundings tinted by the gem colour, with facet glints, only on materials that have their own VToon slot. The refracted background is not reproduced (GTA V gives the VToon passes no copy of the screen) | `gem_env_contrast`, `gem_particle_loop`, `gem_chromatic`, `gem_particle_strength` |
| Wetness (rain, sea, wading) | Avatars darken and shine like the game's own peds: rain wets every pixel, water wets what lies below the wet height above the feet, and after leaving the water the avatar dries gradually (the game's own amount, about a minute after a deep swim) below the deepest wet height; hair counts it only once | `[Global]` `rain_wetness` |
| Outline | Screen-space outline in lilToon width (metres), thinner with distance; optional real inverted hull from the exporter | `outline_color`, `outline_width`, `[Global]` `outline*` |

A face MatCap (eye or lip shine) stays a MatCap; only body skin turns an oily MatCap into sun specular.

**Not supported yet:** Main 2nd/3rd layers on UV1–3 or MatCap UV, Dissolve, Parallax, Distance Fade, AudioLink, Refraction (also the background a Gem refracts) and shadow colour textures (`_ShadowColorTex`, …).

## 3. Material slots

Each material gets a slot type, which picks small shading rules (skin warmth, eye and hair handling):

| `slot_type` | Use | `slot_type` | Use |
| :--- | :--- | :--- | :--- |
| `0` | Cloth | `5` | Translucent hair (`ped_alpha`) |
| `1` | Skin | `6` | Nails |
| `2` | Face | `7` | Metal |
| `3` | Eyes | `8` | Transparent (glass, lenses) |
| `4` | Hair | | |

A character has 16 slots (`S` = 0–15). Slots 0–8 start as the base slot of their type; when two materials of the same type have clearly different settings (a brass button and matte tights are both Metal), the second one gets a free slot 9–15 with its own settings and keeps its `slot_type`. Materials with near-identical settings and the same MatCap texture share one slot. A Metal material with its own MatCap keeps that MatCap and its rim setting instead of the brass preset.

## 4. `GTAVVToon.ini`

The file sits next to the ASI in the GTA V folder. The exporter rewrites the `[Char_*]` / `[Mat_*]` sections of the characters it builds and keeps the others and your `[Global]` values.

### `[Global]`

| Key | Default | Meaning |
| :--- | :--- | :--- |
| `enabled` | `1` | `0` turns VToon off |
| `daylight_scale` | `0.94` | Overall strength of sun and sky light |
| `min_world_lum` / `max_world_lum` | `0.25` / `0.86` | Clamp of the scene light the toon shading uses (keeps night readable and noon from washing out) |
| `sun_soft_cap` | `0.96` | Soft ceiling of direct sun |
| `ambient_boost` | `1.00` | Ambient multiplier |
| `shadow_scale` | `0.85` | Strength of received shadows |
| `alpha_boost` | `1.00` | Opacity multiplier for translucent draws |
| `alpha_light_transfer` | `1` | Translucent parts take the light of the opaque part next to them |
| `hair_zwrite` | `1` | Translucent hair writes depth like lilToon in Unity |
| `hair_unity_alpha` | `1` | Hair blends with its plain alpha like Unity |
| `outline` | `1` | Screen-space lilToon outline |
| `outline_distance` | `1` | `1`: lilToon width in metres (thinner with distance); `0`: fixed `outline_px` |
| `outline_px` | `1.5` | Fixed width at 1080p, or the cap (×2) in distance mode |
| `outline_scale` | `1.0` | Multiplies the lilToon width in distance mode |
| `outline_depth` | `0.04` | Depth step that counts as an edge |
| `rain_wetness` | `1.00` | `0` = rain never wets avatars, `1` = as wet as the game makes the ped (darker, shinier), up to `1.5` |
| `debug_hud` | `0` | Shows the test-switch panel at start (`F11` toggles) |
| `debug_mode` | `0` | Developer debug views |

### `[Char_N]`

`name` (ped model), `lut_png` (material regions + feature masks), `matcap_png`, `shadow_png`, `bump2nd_png`, `fur_png`, `emis_png` — paths relative to the game folder (`vtoon_profiles\…`). Missing maps are simply skipped.

### `[Mat_N_S]`

One section per material slot `S` of character `N`, holding the keys of the table in section 2 plus `color`, `slot_type`, `cutoff` and `double_sided`. Values are generated from the `.mat`; edit them only to experiment (`F10` reloads), since the next export overwrites them.

## 5. Testing and debugging

- **Autotest** — `scripts/vtoon_asi/vtoon_autotest_run.ps1` starts story mode with `GTAVVToon_autotest.ini` (shot list in [`vtoon_autotest_default.ini`](../scripts/vtoon_asi/vtoon_autotest_default.ini)), frames each protagonist (face and body at night, in the sun and at dusk) and copies the PNGs to `VRCAvatar2GTAV_Work/autotest_results/<timestamp>`.
- **Animator autotest** — `scripts/vtoon_asi/u2r/u2r_animator_autotest_run.ps1` runs `GTAVAnimator_autotest.ini` (next to `GTAVVToon.asi`) and does not freeze the ped between shots, so emotes, dances and walking are captured live. Keys per `[ShotN]`: `model` (changes the player to any ped model), `npc` (spawns one or more ped models, comma-separated, 4 m in front of the player), `place = x, y, z, heading`, `move = walk | run | sprint | stop`, `follow = 1` (the camera follows the ped), `frame`, `azimuth`, `distance`, `wait_ms`, `hour`, `weather`, `wet_height` (metres) and `log_cb` (constant buffer dump). The PNGs and `status.txt` go to the `output_dir` folder under the game folder.
- **Debug panel** — `debug_hud=1` or `F11` shows which VToon switches are active.
- **Build** — [`build_vtoon_asi.py`](../scripts/vtoon_asi/build_vtoon_asi.py) compiles the ASI; the deploy step checks the SHA-256 of the copy in the game folder.
