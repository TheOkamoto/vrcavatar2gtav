# Deployment & Technical Guide: VRChat Avatars in GTA V Legacy
## Unity Editor Plugin, 3D Conversion, Rigging, `GTAVVToon.asi`, Articulated Hands, Lip Sync, Single-Mip 2K `.ytd`s, Restore Vanilla & RPF7 Safety

**Language / Idioma / 言語:** **Technical Guide (EN)** | [Guia Técnico (PT-BR)](DEPLOYMENT_GUIDE.pt-BR.md) | [技術ガイド (日本語)](DEPLOYMENT_GUIDE.ja.md) | [README (EN)](../README.md) | [README (PT-BR)](../README.pt-BR.md) | [README (日本語)](../README.ja.md)

---

### Executive Configuration Summary

| GTA V Protagonist | In-Game Ped ID | VRChat Avatar | Outfit / Style | Character Folder |
| :--- | :--- | :--- | :--- | :--- |
| **Michael De Santa** | `player_zero` | `player_zero_michael` | Any BOOTH / VRChat humanoid avatar (e.g. *Shinano – Eternal Reunion*) | `player_zero/` |
| **Franklin Clinton** | `player_one` | `player_one_franklin` | Any BOOTH / VRChat humanoid avatar (e.g. *Shinano – Casual*) | `player_one/` |
| **Trevor Philips** | `player_two` | `player_two_trevor` | Any BOOTH / VRChat humanoid avatar (e.g. *Miltina – Classic Maid*) | `player_two/` |

---

## 1. Unified Directory Layout & Copyright Policy (First-Run)

The repository uses a modular structure separating version-controlled automation scripts, the Unity Editor plugin, and real-time ASI plugins from Rockstar Games base game files and locally generated build artifacts:

```text
vrc2gtav/
├── VRCAvatar2GTAV.unitypackage                      # Self-contained Unity Editor plugin + Toolchain (.gitignore / built via build_unitypackage.py)
├── RUN_MANAGER.bat                                  # Windows launcher with system locale detection
├── EXECUTAR_GERENCIADOR.bat                         # Portuguese-named launcher mirror
├── run_mod_manager.py                               # Master orchestrator (interactive menu + CLI)
├── setup_first_run.py                               # First-Run wizard entrypoint
├── vrc2gtav.cfg.example                             # Versioned INI configuration template
├── configs/                                         # Blendshape presets (*_blendshapes.cfg), PhysBones (*_physbones.cfg), & local npc_registry.json / active_multi_slots.json (.gitignore)
├── npcs/                                            # Local NPC & street ped workspaces / compiled models (gitignored)
├── unity_plugin/
│   ├── Assets/VRCAvatar2GTAV/
│   │   ├── Editor/                                  # 15 C# Editor scripts (VRCAvatar2GTAV.Editor.asmdef)
│   │   └── Toolchain/                               # Staged clean copy of scripts, launchers & docs for portable Unity installs
│   ├── build_unitypackage.py                        # Packages Editor UI + Toolchain into VRCAvatar2GTAV.unitypackage
│   └── install_unity_plugin.py                      # Non-destructive installer for existing Unity projects
├── README.md / README.pt-BR.md / README.ja.md       # Trilingual GitHub landing READMEs
├── docs/                                            # Deep-dive deployment, architecture & Unity UI guides
│   ├── DEPLOYMENT_GUIDE.md                          # This technical guide in English
│   ├── DEPLOYMENT_GUIDE.pt-BR.md                    # Matching technical guide in Portuguese
│   ├── DEPLOYMENT_GUIDE.ja.md                       # Matching technical guide in Japanese
│   ├── UNITY_UI_GUIDE.md / .pt-BR.md / .ja.md       # Illustrated Unity Exporter UI guides with screenshots
│   └── images/                                      # Unity Editor UI screenshots
│
├── _deploy_tools/                                   # Runtime mirror & empty dummy drawables
│   ├── head_000_r.ydd                               # 629-byte invisible dummy body mesh
│   ├── p_eyes_dummy.ydd                             # Invisible rigid prop dummy (p_*.ydd slots)
│   ├── setup_first_run.py                           # First-Run wizard (config + RPF extraction)
│   ├── restore_vanilla_helper.py                    # Selective per-ped Rockstar vanilla restore & multi-slot runner
│   ├── repack_and_deploy_everything.py              # RPF7 repacker + TOC patcher + ASI/profile deployer
│   └── ...                                          # Mirrors of VToon, PhysBones, eye-blink, hair, MA, NPC, i18n, paths helpers
│
├── scripts/                                         # Canonical Python/C++ source tree (English + i18n)
│   ├── common_tools/                                # Universal builders, manager, First-Run, VToon/Restore/NPC helpers, and test suite
│   ├── physbones_asi/                               # Real-time VRChat PhysBones ASI solver (GTAVPhysBones.asi / .ini)
│   └── vtoon_asi/                                   # Real-time D3D11 lilToon shader ASI (GTAVVToon.asi / .ini / vtoon_profiles)
│
├── player_zero/                                     # Execution mirror & local outputs for Michael (gitignored)
├── player_one/                                      # Execution mirror & local outputs for Franklin (gitignored)
└── player_two/                                      # Execution mirror & local outputs for Trevor (gitignored)
```

### Copyright Separation & `.gitignore` Policy
No copyrighted GTA V game files, BOOTH assets, or local render screenshots are tracked in Git or bundled in [`VRCAvatar2GTAV.unitypackage`](../VRCAvatar2GTAV.unitypackage). Folders and configs such as `staging/`, `renders/`, `backups/`, `imported_unity_projects/`, `npcs/`, `vtoon_profiles/`, `VRCAvatar2GTAV_Work/`, `vrc2gtav.cfg`, `configs/npc_registry.json`, `configs/active_multi_slots.json`, `player_*/3_textures_gtav/custom_hair_manifest.json`, `player_zero/5_rpf_package/`, `player_one/5_rpf_package/`, `player_two/5_rpf_package/`, as well as `.zip`, `.unitypackage`, `.yft`, `.ytd`, `.dds`, `.ydd.xml`, `.backup_*`, and compiled `.ydd` files are gitignored and built locally from the user's own legal installation during **First-Run**, **Unity Export**, or **NPC conversion**.

The only `.ydd` files stored under `_deploy_tools/` are the two minimal scratch-built dummy meshes:
- [`_deploy_tools/head_000_r.ydd`](../_deploy_tools/head_000_r.ydd) — 629-byte empty invisible body dummy.
- [`_deploy_tools/p_eyes_dummy.ydd`](../_deploy_tools/p_eyes_dummy.ydd) — empty rigid prop dummy used to suppress vanilla hats, eyewear, and ear props (`p_*.ydd`).

---

## 2. Cross-Platform `.cfg` Configuration & Trilingual Support (`en` / `ja` / `pt`)

### 2.1 `vrc2gtav.cfg` and Path Resolution
Paths are never hardcoded in scripts. [`scripts/common_tools/vrc2gtav_paths.py`](../scripts/common_tools/vrc2gtav_paths.py) resolves locations in the following precedence order:

1. **CLI flags (`--gtav-root`, `--unity-assets`, `--blender`, `--rage`).**
2. **Environment variables:** `VRC2GTAV_ROOT`, `VRC_ASSETS_DIR`, `GTAV_MODS_DIR`, `RAGE_CLI`, `BLENDER_EXE`, `VRC2GTAV_LANG`.
3. **Local `vrc2gtav.cfg` file:** initialized from [`vrc2gtav.cfg.example`](../vrc2gtav.cfg.example) during First-Run (`setup_first_run.py`) or saved by the Unity Exporter (`Vrc2GtavConfigDiscovery.SaveToConfig`).
4. **Cross-platform auto-detection:** detects native **Windows** vs. **Linux / WSL** execution and converts drive-letter paths (e.g., `D:/GTAV` ↔ `/mnt/d/GTAV`) via `pathlib.Path`.
5. **Unit `1.0` default scales & `.unity` extraction (`unity_scene_helper.py`):** Clean repository defaults (`unity_scene =` blank) keep all avatar body, head, bone, and prop scales at `1.0`. Setting `unity_scene` (and optional `unity_avatar_name`) under `[franklin]`, `[michael]`, or `[trevor]` extracts customized `Transform` / `PrefabInstance` scales (canceling `PhysBone`/Marshmallow scale wrappers) and height-normalizes bones before arm/hand retargeting.
6. **Default hair & texture fallback (`texture_calibration_helper.py`):** Blank or missing `custom_hair` / `fbx_hair` (*Neko Tied Bob hair*) or optional eye/makeup packs automatically fall back to the base avatar's built-in hair (`Hair_*` / `Shinano_hair.png` for Shinano, `Milltina_hair_*` / calibrated `Milltina_Hair.png` for Miltina) and base face texture (`Shinano_face.png`, `Milltina_Face.png`).
7. **Unity, `.cfg`, MA `ShapeChanger`/`BlendshapeSync` & `.anim` blendshape resolution (`blendshape_helper.py`, `modular_avatar_helper.py`, `universal_gtav_rigging_layer.py`):** Per-mesh blendshapes (facial `.anim` curves, body shrinks, outfit, accessory, and hair keys) are extracted live from `unity_scene` (+ nested `.prefab`s and FBX channel tables) or loaded from portable UTF-8 `.cfg` presets (`configs/player_zero_michael_blendshapes.cfg`, `configs/player_one_franklin_blendshapes.cfg`, `configs/player_two_trevor_blendshapes.cfg`) according to `blendshapes_source = auto | unity | cfg` and `--blendshapes-source` / `--blendshapes-cfg` / `--face-anim` / `--save-blendshapes-cfg` / `--export-blendshapes`. During automated builds for any Booth avatar, exported `.cfg` filenames automatically match the **Unity `.unity` scene name** (or `.zip`/`.unitypackage` archive stem in CLI mode) and start with `# Generated`, `# Project`, `# Scene`, and `# FBX` metadata comments. When `--face-anim` is blank or all-zero, Unity scene/preset facial blendshapes are preserved instead of wiped. In [`universal_gtav_builder.py`](../scripts/common_tools/universal_gtav_builder.py), Modular Avatar `ShapeChanger` (`Delete` > `m_threshold` face deletion vs `Set` weights such as `Toe_highheels=1.0`, `Shrink_Foot=0.03`) and `BlendshapeSync` (`RemapCurve`) are separated and applied *after* base weight resets so nested outfit prefabs are preserved, while manual `Shrink_* > 0.5` keys on `Body_base`/`Body` cull fully shrunk interior faces (`all` verts) before RPF7 poly budgeting.
8. **Universal custom Unity hair porting (`unity_hair_helper.py` + `blender_hair_helper.py`):** Any VRChat Unity hair (`.prefab`, `PrefabVariant` chains via `m_SourcePrefab`, Modular Avatar `MergeArmature`/`BoneProxy` setups, `m_Materials` overrides, or raw `.fbx` + `.mat`) can be assigned via `--hair` (`auto | default | none | <path>`), `custom_hair` in `vrc2gtav.cfg`, or interactive menu option `[8]` for any profile (`player_zero_michael`, `player_one_franklin`, `player_two_trevor`) or arbitrary Booth avatar. `unity_hair_helper.py` resolves `.fbx.meta` material maps, suppresses inactive/editor-only hair parts, preserves glass/lens transparency (`preserve_alpha`), bakes lilToon textures/`_Color`/`_MainTexHSVG` tints into UV tiles (`custom_hair_manifest.json`), and `blender_hair_helper.py` fits the mesh to the avatar skull (with `--hair-scale`, `--hair-offset`, and `_partition_component_by_z_bands`), transfers `SKEL_Head` skinning, and preserves base animal ears.
9. **Complete multi-ped VRChat PhysBones, Auto-Importer, Spoke Unwrapping & Priority Packer ([`physbone_helper.py`](../scripts/common_tools/physbone_helper.py) + [`scripts/physbones_asi/`](../scripts/physbones_asi/gtav_physbones.cpp)):** Custom articulated `PB_*` chains (kept inside RAGE's `<= 128` custom / `<= 255` total `.ydd` ceiling per ped, with `0` ELF tag collisions) are injected into Blender armatures + `.yft` skeletons and driven live in-game by `GTAVPhysBones.asi` and `GTAVPhysBones.ini` across up to **32 simultaneous tracked peds (`kMaxTrackedPeds = 32`)**, filtering `[Chain_*]` and `[Blink_*]` sections by `model = <ped_name>` / `modelHash` so protagonists and custom NPCs never collide, and applying VRChat `Advanced` (`integrationType == 1`) parent-relative `stiffness` in `ComputeChainMatrices` (reference presets: `configs/player_zero_michael_physbones.cfg`, `configs/player_one_franklin_physbones.cfg`, `configs/player_two_trevor_physbones.cfg`). Optional `Marshmallow PB` breast overrides are enabled automatically when the avatar scene has an active Marshmallow prefab (`physbones_marshmallow = auto`); `--physbones-marshmallow` forces them on and `--no-physbones-marshmallow` off. In `physbone_scene_extractor_layer.py`, `_unwrap_container_spokes` unwraps container spokes cleanly for lower-hair strands and bows/ribbons (`effective root transform`); dual-stage orphan pruning (`prune_orphaned_physbone_chains` on scene/prefab extract plus active-vertex `active_pb_vgrps_ci` filtering in Blender after `ShapeChanger`/`Shrink_*` face deletion) strips loose/unweighted dress PhysBones, and `PHYSBONE_PRIORITY_TIERS` elevates **hair/ears (`97–100`), breasts (`94`), and skirts (`90`)** above tails/wings (`82`), outerwear (`68`), and minor frills/ribbons while binding discarded over-limit props rigidly to `parent_bone`.

### 2.2 Trilingual Localization (`en` / `ja` / `pt`)
[`scripts/common_tools/vrc2gtav_i18n.py`](../scripts/common_tools/vrc2gtav_i18n.py) (and [`Vrc2GtavLocalization.cs`](../unity_plugin/Assets/VRCAvatar2GTAV/Editor/Vrc2GtavLocalization.cs) in Unity) provides full runtime translations in **English (`en`)**, **Japanese (`ja`)**, and **Portuguese (`pt`)**:
- **Auto-detection order:** `--lang` flag → `VRC2GTAV_LANG` environment variable → `[general] language` in `vrc2gtav.cfg` → OS locale (falling back to `en`).
- **Windows launchers:** [`RUN_MANAGER.bat`](../RUN_MANAGER.bat) and [`EXECUTAR_GERENCIADOR.bat`](../EXECUTAR_GERENCIADOR.bat) inspect `VRC2GTAV_LANG` or `HKCU\Control Panel\International\LocaleName` with `chcp 65001`.
- **Blender invocations:** custom arguments must follow Blender's `--` delimiter: `blender -b -P <script.py> -- --lang ja`.

---

## 3. Blender 3D Architecture & GTA V Rigging

### 3.1 Core Skeleton, Arms & Full Articulated Finger Bones
Vanilla protagonist `.yft` skeletons contain dozens of helper/cloth bones that destabilize stylized anime meshes. Each build retains the canonical humanoid core (`SKEL_ROOT`, `SKEL_Pelvis`, `SKEL_Spine_Root`, `SKEL_Spine0`..`SKEL_Spine3`, `SKEL_Neck_1`, `SKEL_Head`, legs, feet, `FACIAL_facialRoot`, `FACIAL_jaw`) combined with the articulated hand/arm system implemented in [`scripts/common_tools/hand_skeleton_helper.py`](../scripts/common_tools/hand_skeleton_helper.py):

- **30 1:1 finger bones:** `SKEL_L_Finger00` through `SKEL_L_Finger42` and `SKEL_R_Finger00` through `SKEL_R_Finger42` (`GTAV_FINGER_BONE_NAMES`).
- **8 arm & wrist helper bones:** `RB_L_ArmRoll`, `RB_R_ArmRoll`, `RB_L_ForeArmRoll`, `RB_R_ForeArmRoll`, `PH_L_Hand`, `PH_R_Hand`, `IK_L_Hand`, `IK_R_Hand` (`EXTRA_ARM_HELPER_BONES`).
- **Rest-pose relocation & `.yft` bind-pose patching:** `extract_avatar_arm_hand_targets` reads exact VRChat joint coordinates, `relocate_blender_armature_bones` repositions GTA V armature joints, and `patch_yft_skeleton` updates `.yft` bind transforms.

### 3.2 Critical Rigging & Geometry Fixes
1. **Twintail & sidelock bone rule:** bones containing `twin`, `pony`, or `twintail` map strictly to `SKEL_Head` so naive `"tail"` matching does not bind hair to `SKEL_Pelvis`.
2. **T-Pose to A-Pose (-55°):** VRChat arms are rotated downward into GTA V's native A-Pose before weight transfer and bone relocation.
3. **Submesh slot alignment (`map_blender_slots_to_unity_submeshes`):** Maps Blender FBX material slot indices onto Unity `Mesh` submesh first-triangle order so Modular Avatar `m_Materials` overrides match textures 1:1 in [`universal_gtav_builder.py`](../scripts/common_tools/universal_gtav_builder.py).
4. **RAGE `uint16` vertex split (`split_oversized_material_geometries`):** meshes exceeding `30000` vertices per chunk are split to stay within RAGE index limits, and `lod_dist_high` is set to `9998.0`.
5. **Hips, Skirt & Accessories ([`universal_gtav_builder.py`](../scripts/common_tools/universal_gtav_builder.py) + [`universal_atlas_builder.py`](../scripts/common_tools/universal_atlas_builder.py)):** Balances waist/hip skirt and belt weights across `SKEL_Pelvis`, `SKEL_L_Thigh`, and `SKEL_R_Thigh` (`<= 4` influences/vertex), aligns bone-attached accessories, and maps each material onto the single external atlas.

- **Low LOD model**: heavy meshes (4 000 triangles or more) also get a decimated `low` model (3% of the triangles, 1 500 to 12 000) with the same material slots, skin weights and UV layers as the high model, like the stock peds. A mesh with shape keys gets a warning and no `low` model. `VRC2GTAV_NO_LOD=1` skips it entirely. Measured in game: the engine keeps drawing the high model for our peds up to about 70 m, so no GPU gain has been seen yet.

### 3.3 Chains Without Bones, Hairstyle Swap, Unity Cloth and Posed Meshes

- **Chains left out by the bone budget:** a hair strand rides the bones of the most similar kept strand, but only when it starts within that strand's reach (its length, at least 10 cm). Chains, belts and jewelry never ride hair; they follow their parent bone. A loose arm strap that falls under gravity is set to hang along the arm, so it points down when the arm does.
- **Hairstyle swap:** a hairstyle hidden on load shares the bones of the visible one. When the menu shows it, `GTAVPhysBones.asi` simulates it with its own rest bones and physics.
- **Unity `Cloth`:** enabled components are exported from the NDMF bake and simulated for the player ped by `GTAVVToon.asi`.
- **Meshes the FX layer moves with extra bones** (a folding fan): Unity bakes each pose as a blendshape and applies the starting state.
- **Parts stored as Unity mesh files** (a split off ahoge, a choker): skinned renderers whose mesh is a `.asset` are imported on the avatar's bones. Compressed mesh files are reported and left out.
- **Files in another unit** (a hair FBX a hundred times smaller): when the scene enlarges a whole armature by one factor, that is kept; only single bones scaled out of proportion are treated as broken.

Cloth and posed meshes need the Unity export with the animator runtime and NDMF bake; an avatar given as a ZIP has neither.


### 3.4 PhysBones runtime options (`GTAVPhysBones.ini` `[General]`)

The exporter writes this file next to `GTAVPhysBones.asi`; a key that is left out uses the default.

| Key | Default | Meaning |
| :--- | :--- | :--- |
| `enabled` | `1` | `0` turns the plugin off |
| `target_ped_model` | `player_zero` (the exporter writes `all`) | Only shown in the log at start; each chain applies to the ped named by its own `model` |
| `velocity_scale` | `1.0` | Above `1.0` adds extra impulse from the ped's own movement; `1.0` and below add none |
| `max_delta_time` | `0.05` | Longest physics step in seconds (a longer frame is cut to it) |
| `collisions` | `1` | `0` turns the VRCPhysBoneCollider push-out off |
| `disable_idle_mouth_open` | `0` | `1` locks the ambient idle jaw opening of every ped; speech and cutscenes stay unlocked |
| `far_sim_distance_mid` / `far_sim_distance_far` | `30` / `70` | A ped this many metres from the camera simulates every 2nd / 4th frame and re-applies its last result (about 75% fewer simulations at 70 m and beyond). The player is never throttled. `0` turns a step off; both `0` simulate every ped every frame |
| `debug_gizmos` | `0` | Draws colliders and colliding chains (`F9` toggles) |
| `debug_trace` | `0` | Writes `GTAVPhysBonesTrace.csv`, one row per chain and tick |

---

## 4. Anime Lip Sync System (`FACIAL_jaw`)

To animate mouths cleanly during cutscenes, dialogue, and phone calls, all character builders compute `FACIAL_jaw` weights from the `vrc.v_aa` (or equivalent vowel-A / `JawOpen`) shape key displacement on `Body`, scaled by `--mouth-open-strength` (`DEFAULT_MOUTH_OPEN_STRENGTH = 0.70` in [`eye_blink_helper.py`](../scripts/common_tools/eye_blink_helper.py) and Unity UI slider):

```mermaid
flowchart TD
    FaceMesh["Face Mesh (Body)"] --> ShapeKey["1. Measure vrc.v_aa shape key displacement (abs(delta_z))"]
    ShapeKey --> JawFormula["2. Jaw weight = min(0.70, max(0.0, (abs(delta_z) / 0.0075) * 0.70))"]
    JawFormula --> HeadSplit["3. Complementary SKEL_Head weight (1.0 - jaw_weight)"]
    HeadSplit --> PreBMesh["4. Create FACIAL_jaw & SKEL_Head vertex groups BEFORE BMesh edits"]
    PreBMesh --> CleanAlpha["5. Strip unwanted shadow/blush decals via BMesh keeping weights"]
    CleanAlpha --> ActiveJoin["6. Keep Body as active object on join and export Sollumz .ydd"]
```

### Vertical Decay Formula
$$\text{weight}_{\text{jaw}} = \min\left(0.70, \max\left(0.0, \frac{|\Delta z|}{0.0075} \times 0.70\right)\right)$$
$$\text{weight}_{\text{head}} = 1.0 - \text{weight}_{\text{jaw}}$$

- **Why clamp at `0.70` by default?** GTA V jaw rotations assume realistic human jaw depth; scaling with `0.70` (configurable from `0.00` to `1.00` in Unity or via `--mouth-open-strength`) gives expressive yet clean anime mouth articulation.

---

## 5. Textures, Single-Mip `.ytd`s, Blood Decals & `GTAVVToon.asi`

### 5.1 Single-Mip (`--mips 1`) 2K `.ytd` Dictionaries, Embedded Maps & Blood Decals
- [`universal_atlas_builder.py`](../scripts/common_tools/universal_atlas_builder.py) bakes VRChat/Unity `.mat` / lilToon properties into **single-texture external `.ytd`** dictionaries compressed as **DXT5 (BC3)** and locked with **`--mips 1`** (`rage textures build --mips 1`) at **2048×2048** by default (configurable via `--atlas-size` `512/1024/2048/4096/8192`). Locking `--mips 1` prevents GTA V's texture streamer from downgrading ped mip levels when multiple custom avatars share a scene or cutscene.
- Supporting normal/bump and specular maps stay saved for embedded `.ydd` materials (using valid uncompressed `A8R8G8B8` DX9 DDS helpers in `blender_hair_helper.py` when flat/neutral so `DiffuseSampler` index `0` in external `.ytd` always binds cleanly). Transparent glass/eyewear materials retain alpha cleanly (`preserve_alpha=True`).
- Compiled meshes bind `ped.sps` with [`scripts/common_tools/ped_damage_helper.py`](../scripts/common_tools/ped_damage_helper.py) generating 6-zone cylindrical `UVMap 1` (`TexCoord1`) and vanilla ped vertex colors (`Color 1 = #FF8000FF`, `Color 2 = #00000000`) for native GTA V blood/wound decals (`--blood-decals`, enabled by default; `--no-blood-decals` switches to `ped_default.sps`). Whenever `TexCoord1` + `Tangent` push heavy outfits over RPF7's `16 MiB` (`0xFFFFFF`) entry limit, `enforce_ped_rpf7_poly_budget` automatically trims dense non-body accessories while preserving face/body geometry.
- **Poly budget warnings & atlas size:** `report_ped_poly_budget` prints translated notes when the joined ped is over the budget (`310,000` with blood decals, `420,000` without; double-sided meshes count twice), when it is more than twice the budget, and when it is still over after the automatic trim (the `.ydd` export guard then decimates every mesh once more). If the exported `.ydd` still exceeds `16 MiB`, the build stops with an error asking to reduce polygons in Unity. The atlas is raised automatically (up to `8192`) so every textured material keeps a `1024 px` tile. `8192` can also be chosen outright for sharper textures: it uses more memory, and if the `.ytd` does not fit in `16 MiB` the texture is halved to `4096`. Building one `8192` avatar peaked at about `9 GB` of RAM, so parallel slot builds are limited to what fits in free memory.

### 5.2 JOAAT Texture Order Stability
The RAGE Engine looks up `.ytd` textures using Jenkins One-at-a-Time (**JOAAT**) hashes. Using single-texture external `.ytd`s matching vanilla GTA V streamed ped layout guarantees consistent `DiffuseSampler` resolution without pitch-black textures or swapped maps.

### 5.3 Real-Time `GTAVVToon.asi` D3D11 lilToon Shader Engine (`scripts/vtoon_asi/`)
To overcome GTA V's harsh Lambertian PBR lighting and skin blur on anime characters, [`scripts/vtoon_asi/`](../scripts/vtoon_asi/gtav_vtoon.cpp) paired with [`scripts/common_tools/vtoon_profile_helper.py`](../scripts/common_tools/vtoon_profile_helper.py) runs a native Direct3D 11 shader override:
1. **8×4 BC-Aligned Watermark & Profile IDs (ids `1..31`)**: `stamp_vtoon_watermark_block` stamps a mip0 8×4 DXT-safe bottom-right signature (`char_id` `1..31`, story characters use `4..31`; protagonist IDs `player_zero=1`, `player_one=2`, `player_two=3`), matched against per-character UV-region LUTs and MatCap PNGs (`vtoon_profiles/` + `GTAVVToon.ini`) baked from Unity lilToon `.mat` files.
2. **D3D11, `DeviceContext1` & Overlay-Safe Hooking**: `vtoon_detour.hpp` and `gtav_vtoon.cpp` hook `D3D11CreateDevice*`, `ID3D11Device`, Immediate/Deferred `ID3D11DeviceContext`, `ID3D11DeviceContext1`, `IDXGISwapChain`, and `ScriptHookV`'s present callback (supporting overlays cleanly and **`F10` hot-reload** of `GTAVVToon.ini`).
3. **Custom HLSL Shaders (`vtoon_shaders_hlsl.hpp`)**:
   - `kVToonPedGBufferHlsl` (plus MSAA `SV_Coverage` alpha-to-coverage variants) writes calibrated GBuffer outputs with `targetAoEm.w = 1.0` to bypass GTA V's blurry `PS_pedSkinPassNG` skin pass while outputting `SV_Target4` VToon character metadata.
   - `kVToonDeferredOverlayHlsl` (non-MSAA and MSAA per-sample) replaces flat GTA lighting with lilToon Half-Lambert dual-border cel shading, warm SSS terminator tinting, rim lighting, MatCap hair highlights, and GTA's cascaded sun shadow softened per character (`vtoon_csm_soft_hlsl.hpp`, `vtoon_probe.hpp`).
   - **lilToon feature coverage**: 1st/2nd/3rd shadows with AO and strength masks, Rim Light, Rim Shade, Backlight, MatCap / MatCap 2nd, Reflection with per-pixel feature masks and the tiled Normal Map 2nd (`vtoon_bump2nd.py`, sampled in the G-buffer pass) — one module per feature (`vtoon_<feature>.py` / `vtoon_<feature>_hlsl.hpp`); the full list and every `GTAVVToon.ini` key are in the [VToon Guide](VTOON.md).
   - `kVToonForwardAlphaHlsl` overrides `ped_alpha.sps` forward passes for wispy semi-transparent bangs and translucent glasses lenses so eyelashes and eyes remain visible cleanly.
   - **lilToon outline (`vtoon_overlay_hlsl.hpp`) & optional inverted hull**: slots whose material uses a lilToon `*_o` shader carry `outline_color` / `outline_width` in `GTAVVToon.ini`; the overlay marks pixels next to a farther surface (reversed-Z depth ratio `outline_depth`, default `0.04`) and shades them with the outline colour like lilToon (no matcap, rim or specular). With `outline_distance=1` the ScriptHookV thread stores `GET_FINAL_RENDERED_CAM_FOV` / `GET_FINAL_RENDERED_CAM_NEAR_CLIP` every frame and the width becomes `_OutlineWidth` cm at the pixel's distance × `outline_scale` (capped at `2 × outline_px`, sub-pixel lines blended by coverage); without a known lens it falls back to `outline_px` at 1080p. The optional hull (`outline_hull_layer.py`, slot option `outline_hull`) adds back-facing geometry pushed out by `_OutlineWidth × 0.01 m × outline_hull`, scaled per vertex by the red channel of `_OutlineWidthMask` (and vertex colour when `_OutlineVertexR2Width = 1`).
   - **In-game screenshot autotest & debug HUD**: `vtoon_autotest_run.ps1` starts story mode with `GTAVVToon_autotest.ini`, frames each protagonist (face/body at night, in the sun and at dusk) and copies the PNGs to `VRCAvatar2GTAV_Work/autotest_results/<timestamp>`; `debug_hud=1` (or `F11` in game) shows the active VToon test switches.
4. **SHA-256 Sync Verification**: `repack_and_deploy_everything.py` verifies SHA-256 parity between built/staged `.asi` binaries and `GTAV` game directory copies on deployment.

---

## 6. Deployment Strategy, Selective Restore-Vanilla & Universal NPCs

GTA V ped components vary between `streamed` multi-slot characters (protagonists, `ig_*` story NPCs, `cs_*` cutscene NPCs) and packed `componentpeds` street pedestrians (`a_f_*`, `a_m_*`, etc.), alongside facial/head props (`*_p` / `p_*.ydd`).

### Replacement & Restore Architecture:
1. **Full Avatar in `uppr` (Protagonists) + Dummy Slots**: [`scripts/common_tools/apply_characters.py`](../scripts/common_tools/apply_characters.py) installs the compiled avatar across `uppr` slots, suppresses unused body parts (`lowr`, `feet`, `head`, `hair`, `berd`, `hand`, `teef`, `accs`, `task`, `jbib`) with [`_deploy_tools/head_000_r.ydd`](../_deploy_tools/head_000_r.ydd), and backs up/replaces 119 protagonist wearable prop entries (`p_head_*`, `p_eyes_*`, `p_ears_*`) plus NPC `*_p` props with [`_deploy_tools/p_eyes_dummy.ydd`](../_deploy_tools/p_eyes_dummy.ydd).
2. **Selective Restore-to-Vanilla ([`restore_vanilla_helper.py`](../scripts/common_tools/restore_vanilla_helper.py))**: Passing `--restore-peds player_zero` (or comma-separated peds / `--restore-all`, or clicking the Unity UI restore buttons) extracts **only** the requested ped's vanilla files from Rockstar's original RPFs into the existing `mods/`-seeded staging dirs—keeping all other modded protagonists and NPCs untouched—and prunes only those ped entries from `GTAVPhysBones.ini`, `GTAVVToon.ini`, and `configs/npc_registry.json`.
3. **Universal NPC & Cutscene Packing ([`npc_registry_helper.py`](../scripts/common_tools/npc_registry_helper.py), [`universal_gtav_builder.py`](../scripts/common_tools/universal_gtav_builder.py)):** Resolves `streamed` (`ig_*`, `cs_*`, `patchday*`) vs `componentpeds` (`peds.rpf`), remaps native jaw bones (`FB_Jaw_000` / `FACIAL_C_Jaw` / `FACIAL_jaw`), resolves `.001` vs `" 1"` bone suffixes (`0` ungrouped vertices), preserves `.ymt` dummy attributes, and registers builds in `configs/npc_registry.json` + `npcs/<ped_name>/`.

---

### 6.1 What the deploy reads from `staging/`, the protagonist guard and the backup

- **The deploy installs what `staging/` holds.** The `x64v.rpf` that lands in `mods/` is rebuilt from `staging/x64v_extracted`, and the protagonists only live in `staging/streamedpeds_players_extracted` (and the other `*_extracted` folders for NPCs and DLC). The base is the vanilla archive extracted by the First-Run, not the `mods/x64v.rpf` that is installed now.
- **Deleting `staging/` and building an NPC undoes your protagonist mods.** On a clean game this is harmless: the First-Run extracts everything from the vanilla archives and the first deploy creates `mods/x64v.rpf`. On a game that already has mods, a missing `streamedpeds_players_extracted` would put the vanilla `player_zero` / `player_one` / `player_two` back.
- **Protagonist guard.** Every command that installs into the game (builder, restore, manager, `repack_and_deploy_everything.py`) first checks, before it writes anything, that `mods/x64v.rpf` does not exist yet or the staging folders of the three protagonists are there; otherwise it stops with an explanation. It applies to every deploy, even an NPC that lives only in `x64e`, so a refused run never leaves the registry or the `.ini` files half changed. It never blocks a clean game with a finished First-Run; after an interrupted extraction it asks you to run the First-Run again, and the First-Run repairs it. `--force-setup` (the First-Run) rebuilds `staging/` from the vanilla archives on purpose and skips the guard: then the backup is what protects you (with `--no-backup` the previous state is lost). Do **not** run the First-Run to fix a refusal: it extracts from the vanilla archive. Extract from the installed one instead, then deploy again:
  1. `rage extract -o staging/x64v_extracted <GTA V>/mods/x64v.rpf`
  2. `rage extract -o staging/streamedpeds_players_extracted staging/x64v_extracted/models/cdimages/streamedpeds_players.rpf`
- **Restore to vanilla** puts the archives into the game first and removes the `.ini` / registry entries only after that worked; if a ped fails halfway, the main staging files of the peds already restored go back as they were (props and DLC extractions are not undone).
- **Backup (on by default).** Every archive the deploy is about to overwrite (`x64v.rpf`, `x64e.rpf`, DLC `dlc.rpf`) is copied first into `backups/deploy_<date>_<time>/`, with its SHA-256 in `manifest.json`. A file that did not change since its newest backup is not copied again, and of each archive the 3 newest copies are kept, plus its very first copy, which is your own mod from before the tool touched it (`VRC2GTAV_BACKUP_KEEP` changes the 3); older copies are deleted one by one and a set left with no copy is removed. Only the archives are covered, not the `.asi` / `.ini` files the deploy synchronises. It needs free space for the file plus 1 GiB (when the game, `staging/` and `backups/` share a drive, also room for the new archive and its temporary copy), otherwise the run stops and says so before changing anything. As soon as a build knows which archives it will overwrite (after the extractions, before the registry or any `.ini` is written) it backs them up, so a refusal for lack of space still comes before the first write. In a batch (several peds) the parent process checks the room and makes all the backups first, and its slots do not repeat them. The up-front check is made once, for the worst case: the archives this tool installs (the cfg ones, the `x64v`, the DLCs and the archives of the NPCs it has registered) that changed since their last backup; other authors' add-ons in `mods/` never count. The extractions still to be made into staging (about the size of the archive each one comes from) are counted too. The `x64e` + `x64v` + `x64g` archives together can pass 6 GB.
- **No backup.** `--no-backup` (`universal_gtav_builder.py`, `build_universal_avatar.py`, `run_mod_manager.py`, `repack_and_deploy_everything.py`) or the **No backup** box in the Unity panel (*Advanced Options*) skips the copy and its time and disk cost. The guard stays on either way. Setting `VRC2GTAV_NO_BACKUP=1` does the same for every child process.
- The guard watches the protagonists inside `x64v.rpf`. The DLC archives (`mppatchesng`, `patchday3ng`, `patchday4ng`) have no such guard: if you delete their staging folders, the First-Run recreates them from the vanilla DLC, so keep them (or extract them from the installed DLC) when you clean `staging/`. The backup is your safety net there.
- Tip: the progress bar of the builder only shows when its output is not piped and `VRC2GTAV_LOG_FILE` points to a log file.

## 7. RPF7 Repacking, Secondary Budget & Preventing `ERR_GEN_ZLIB_2`

[`scripts/common_tools/repack_and_deploy_everything.py`](../scripts/common_tools/repack_and_deploy_everything.py) repacks protagonist archives (`mppatches.rpf`, `mppatchesng_dlc.rpf`, `streamedpeds_players.rpf`, `streamedpedprops.rpf`, `x64v_modded.rpf`) alongside registered NPC/pedestrian archives (`x64e.rpf`, `x64g.rpf`, `x64v.rpf`, `patchday3ng`/`patchday4ng`) — using read-only `--keys` extraction without modifying `GTA5.exe` — with mandatory binary guards:

1. **`b'OPEN'` Header Flag (Offset 12):** sets offset 12 to `b'OPEN'` after verifying `b'7FPR'`.
2. **TOC `f_size` Zeroing:** zeroes compressed-size fields on uncompressed nested binary entries (preventing **`ERR_GEN_ZLIB_2`**).
3. **16 MiB (`0xFFFFFF`) Resource & 4.00 GiB Sector Offset Guards ([`ped_damage_helper.py`](../scripts/common_tools/ped_damage_helper.py)):** enforces polygon budgets (`enforce_ped_rpf7_poly_budget`), `.ydd`/`.yft` size limits (`validate_rpf7_resource_file`), `.ytd` single-entry limits (`enforce_ytd_rpf7_size_budget`), pre-pack directory scans (`assert_directory_rpf7_resources_valid`), and outer + nested RPF TOC audits (`inspect_rpf7_archive_limits`).
4. **Secondary Outfit Resolution Budgeting (`ensure_x64v_streamed_budget` & `--secondary-atlas-size`)**: Controls duplicate secondary outfit `.ytd`s (`uppr_diff_001+`) while always keeping primary `uppr_000` slots at full quality (`0` = auto, 1024 px; or `512` / `1024` / `2048`). Large archives are written by the streaming packer, which stores identical files once (a protagonist carries the same mesh and atlas on every outfit slot), so nothing is shrunk unless the archive is still above about 2.6 GiB; the chosen size applies only then.

---

## 8. Running the Pipeline (Unity Editor UI, First-Run, CLI & Tests)

### 8.1 Unity Editor Exporter Plugin (`Tools > VRCAvatar2GTAV > Export Avatar to GTA V`)
Install via [`VRCAvatar2GTAV.unitypackage`](../VRCAvatar2GTAV.unitypackage) or run:
```bash
python unity_plugin/install_unity_plugin.py --unity-project "/path/to/UnityProject"
# To rebuild VRCAvatar2GTAV.unitypackage from repo source after edits:
python unity_plugin/build_unitypackage.py
```
Key capabilities across the 15 C# Editor scripts (`unity_plugin/Assets/VRCAvatar2GTAV/Editor/`):
- **Shared vs. 4th Per-Protagonist Independent Mode (`PerProtagonistSlots`)**: Configure all selected protagonists together or use the 4th independent mode (`Michael`, `Franklin`, `Trevor` tabs) to swap either all three characters or just a single protagonist (leaving the other two modded protagonists untouched in `mods/` and `.ini`s) with independent avatars (Scene `GameObject`, `.prefab`, `.unity`, `.zip`, `.unitypackage`), textures, blendshape/PhysBone settings, `.anim` overrides, mouth opening (`0.70` default + reset button), and eye blink sliders—serialized to `configs/active_multi_slots.json` and executed sequentially in one RPF7 repack (`--slots-json`).
- **Textures & Live RPF7 Estimator (`Vrc2GtavTexturesPanel`)**: Configure Primary Atlas (`512`, `1024`, `2048`, `4096`, `8192`), Normal Map (`Auto`, `Off (64 px)`, `256`, `512`, `1024`), Secondary Outfit (`Auto (1024 px)`, `512`, `1024`, `2048`), global (`*`) or per-material `_MainTex` overrides, and inspect projected `.ytd` / RPF7 footprint before building.
- **Bundled Toolchain Isolation, Proportional Progress Bar & Runtime Pills (`Vrc2GtavConfigDiscovery`, `Vrc2GtavProcessRunner`)**: Defaults to `Assets/VRCAvatar2GTAV/Toolchain` while redirecting generated outputs into `<ProjectRoot>/VRCAvatar2GTAV_Work/`. Parses structured `[PROGRESS pct=...]` markers with `CultureInfo.InvariantCulture` for proportional 1–3 slot progress (`0–82%` builds + `82–100%` repack) and concise stage status captions (instead of stalling on intermediate `[VToon]` or `INFO:` log lines). Displays live runtime badges for `dinput8.dll`, `PhysBones.asi`, `VToon.asi`, `ScriptHookV.dll`, and `OpenIV.asi`/RageOpenV, switches `Auto` / `Windows Native` / `WSL`, provides a resizable console log, and includes one-click **Restore Vanilla** buttons (`Michael`, `Franklin`, `Trevor`, `All`).

### 8.2 First-Run Setup, `.zip`/Unity Ingestion & Blender 4.0.2 Auto-Download
```bash
python scripts/common_tools/setup_first_run.py --avatar-zip "/path/to/Shinano_ver1.02.zip" --download-blender --verbose
# Or via an existing Unity project / master orchestrator:
python run_mod_manager.py --setup --unity-project "/path/to/MyUnityProject" --download-blender --download-rage
# Or build & deploy any GTA V NPC / street ped directly from an avatar .zip or .unitypackage:
python run_mod_manager.py --npc ig_lamardavis --avatar-zip "/path/to/Karin.zip"
```
Includes portable Blender `4.0.2` + `Sollumz` & `rage-cli` auto-download into `tools/`, Zip-Slip protected extraction into `imported_unity_projects/`, 10-per-page paginated avatar picker, Native Modular Avatar (NDMF) bake, separate Face/Body blendshape prompts, and `error_handler_helper.py` timestamped `--verbose` logs in `logs/`.

### 8.3 Interactive Manager & CLI Modes
On Windows, double-click [`RUN_MANAGER.bat`](../RUN_MANAGER.bat) (or [`EXECUTAR_GERENCIADOR.bat`](../EXECUTAR_GERENCIADOR.bat)), or run via terminal:

```bash
# Universal Modular Avatar workflow (CLI or interactive wizard):
python scripts/common_tools/build_universal_avatar.py --avatar-zip "/path/to/Shinano_ver1.02.zip" --interactive --verbose

# Sequential multi-slot build from Unity/JSON manifest with explicit mouth opening & secondary resolution:
python scripts/common_tools/universal_gtav_builder.py --slots-json "configs/active_multi_slots.json" --secondary-atlas-size 2048

# Single-slot universal build with explicit atlas, mouth opening (0.70 default), and face .anim override:
python scripts/common_tools/universal_gtav_builder.py --source "/path/to/Avatar.prefab" --target-ped player_one --atlas-size 2048 --mouth-open-strength 0.70 --face-anim "/path/to/Face.anim"

# Selectively restore one protagonist or all modded peds back to Rockstar vanilla:
python scripts/common_tools/universal_gtav_builder.py --restore-peds player_zero
python scripts/common_tools/universal_gtav_builder.py --restore-all

# Master orchestrator interactive menu & protagonist builds:
python run_mod_manager.py
python run_mod_manager.py --character all
python run_mod_manager.py --character michael --lang en
python run_mod_manager.py --character franklin --avatar player_two_trevor --save-assignment
python run_mod_manager.py --character michael --hair "/path/to/CustomHair.prefab" --save-hair

# Custom NPCs & street pedestrians (or interactive option [11]):
python run_mod_manager.py --npc ig_lamardavis --avatar-zip "/path/to/Avatar.zip"
python scripts/common_tools/build_universal_avatar.py --avatar-zip "/path/to/Avatar.zip" --target-ped cs_lamardavis --deploy-npc
python run_mod_manager.py --all-npcs

# Deploy / repack only & environment audit:
python run_mod_manager.py --deploy-only
python run_mod_manager.py --check-env
```

#### Builder flags (`scripts/common_tools/universal_gtav_builder.py`)

The Unity exporter runs these same flags; open its **Generated Command Preview** foldout to copy the exact command for the current settings. `--help` prints this list.

| Flag | What it does |
| --- | --- |
| `--source PATH` | `.zip` / `.unitypackage` / `.prefab` / `.unity` / folder |
| `--avatar-name NAME` | Avatar root GameObject inside a `.unity` scene (or a prefab with several avatars) |
| `--target-ped PEDS` | `player_zero`, `player_one`, `player_two`, any NPC (`ig_lamardavis`) or a comma list |
| `--target-character NAME` | `michael` / `franklin` / `trevor` alias resolved from `vrc2gtav.cfg` |
| `--slots-json FILE` | Several ped→avatar slots in one run |
| `--no-deploy / --no-repack` | Build only / deploy without repacking the RPF7 |
| `--no-backup` | Do not copy the game archives into `backups/` before the deploy overwrites them (on by default, see 6.1) |
| `--atlas-only / --skip-atlas` | Only the texture atlas / reuse the last atlas |
| `--force-reextract` | Re-extract the `.zip` / `.unitypackage` |
| `--atlas-size N / --normal-size N / --secondary-atlas-size N` | Atlas sizes (default `2048`; normal `0` = default, `≤64` = flat) |
| `--texture-overrides FILE / --texture-override MAT=TEX` | Replace material textures (JSON map / repeatable pair) |
| `--import-face-blendshapes / --import-body-blendshapes` | Scene face / body weights (body includes MA ShapeChanger, BlendshapeSync and the VRChat FX starting state); `--no-…` to skip |
| `--blendshapes-source / --physbones-source` | `auto` / `unity` / `cfg` |
| `--blendshapes-cfg FILE / --physbones-cfg FILE` | Preset `.cfg` used with the `cfg` source |
| `--face-anim FILE` | Face `.anim` that overrides the scene expression |
| `--mouth-open-strength X` | Lip sync jaw ceiling (default `0.70`) |
| `--eye-blink / --eye-blink-strength X` | Natural blinking via `GTAVPhysBones.asi` (`--no-eye-blink` to disable) |
| `--force-blink` | Exception: keep the procedural blink on even when the avatar animator (FaceEmo) switches its blink off. By default the avatar decides, like VRChat |
| `--physbones-marshmallow` | Marshmallow-style breast PhysBones (`--no-…` to disable; detected in the scene when omitted) |
| `--blood-decals` | Blood and wound decals (default on, `--no-blood-decals`) |
| `--outline-hull X` | lilToon inverted-hull outline (`0` = off, `1` = lilToon width; adds polygons) |
| `--vtoon-char-id N` | `GTAVVToon.asi` character slot (default: chosen per ped) |
| `--restore-peds PEDS / --restore-all` | Restore peds to Rockstar vanilla |
| `--lang auto|en|ja|pt` | Message language |

### 8.4 Automated Validation Suite
[`scripts/common_tools/test_mod_suite.py`](../scripts/common_tools/test_mod_suite.py) validates both source invariants (including Unity C# exporter bounds, `.unitypackage` build & Toolchain mirror parity, VToon watermark/INI/ALU checks, single-mip `.ytd`s, Restore-Vanilla, scene/`.zip` `.cfg` headers & Booth compatibility, and multi-slot pipeline) and compiled game outputs:

```bash
# Full suite (18 checks; requires First-Run, build, and deploy):
python scripts/common_tools/test_mod_suite.py --lang en

# Source-only suite (15 checks; runs on a fresh clone prior to First-Run):
python scripts/common_tools/test_mod_suite.py --source-only --lang en
```

- **Release Blocker & SemVer Policy ([`.github/workflows/ci-release.yml`](../.github/workflows/ci-release.yml))**:
  - Any failure that prevents building or deploying into GTA V (missing imports/undefined globals detected by AST/`symtable`, broken installer preservation, or deploy/RPF validation failures) is a **hard release blocker** regardless of commit count.
  - Before tagging/publishing releases after 3D/shader/PhysBone changes, run local **Blender + RAGE** visual screenshot verification cleanly (keeping screenshots local in `renders/`/artifacts — **never commit or push screenshot images to GitHub**); any rigging/shader/PhysBone visual defect is also a **release blocker**.
  - Standard SemVer `.unitypackage` releases ship automatically every **3 commits** on `unity-ui`, while fixes for GTA V deployment blockers (`hotfix:` / `[release-blocker]` / `Release-Blocker: true`, or `workflow_dispatch` `release_blocker`) cut an immediate release bypassing the 3-commit rule.

---

## 9. Manual Step-by-Step Reference

```bash
# Step 1: Generate 2K single-mip texture atlases (.dds and .ytd via universal pipeline)
python scripts/common_tools/universal_atlas_builder.py --target-character michael --atlas-only
python scripts/common_tools/universal_atlas_builder.py --target-character franklin --atlas-only
python scripts/common_tools/universal_atlas_builder.py --target-character trevor --atlas-only

# Step 2: Compile 3D models in Blender + Sollumz (reuse built atlas via --skip-atlas)
python scripts/common_tools/universal_gtav_builder.py --target-character michael --skip-atlas --no-deploy
python scripts/common_tools/universal_gtav_builder.py --target-character franklin --skip-atlas --no-deploy
python scripts/common_tools/universal_gtav_builder.py --target-character trevor --skip-atlas --no-deploy

# Step 3: Populate staging slots (single protagonist, optional --avatar override, or all three)
python scripts/common_tools/apply_characters.py --character player_zero
python scripts/common_tools/apply_characters.py --character franklin --avatar player_two_trevor
python scripts/common_tools/apply_characters.py --character all

# Step 4: Repack RPFs (OPEN header + TOC fix + ASI/VToon/PhysBones sync) and install into mods/
python scripts/common_tools/repack_and_deploy_everything.py
```

---

## 10. Assets & Tools Credits

This repository contains **only automation scripts, C# Unity Editor plugin code, C++ ASI plugin sources/tools, launchers, documentation, and minimal empty dummy meshes**. All 3D character models, outfits, hair, eye textures, and expression presets belong to their respective creators and **are not bundled here**; obtain each asset from its official storefront below:

### 10.1 Avatars, Outfits, Hair & Eye Textures

> **Compatibility Note:** The assets listed below correspond to the **tested reference avatar configurations** used during development and validation. The project is designed to **work generically with any VRChat/Unity avatar**, without requiring these specific assets.

| Category | Asset Name | Creator / Shop | Used On | Official Link |
| :--- | :--- | :--- | :--- | :--- |
| **Base Avatar & Casual Outfit** | オリジナル3Dモデル「しなの」 (*Shinano*) | ポンデロニウム研究所 (`ponderogen`) | Michael, Franklin | [BOOTH](https://ponderogen.booth.pm/items/6106863) / [Shop](https://ponderogen.booth.pm/) |
| **Base Avatar & Maid Outfit** | オリジナル3Dモデル『ミルティナ』 (*Milltina*) | DOLOS art (`dolosart`) | Trevor | [BOOTH](https://dolosart.booth.pm/items/6538026) / [Shop](https://dolosart.booth.pm/) |
| **Dress, Shoes & Accessories** | 【15アバター対応】エターナル・リユニオン【MA対応】 (*Eternal Reunion* + *Pocket Watch*) | VAGRANT (`Vagrant Brand`) | Michael | [BOOTH](https://vagrant.booth.pm/items/5634313) / [Shop](https://vagrant.booth.pm/) |
| **Hair, Cat Ears, Clips & Halo (Optional)** | ねこタイドボブヘア (*Neko Tied Bob hair*) | Li-ne (`Li-ne_Shop`) | Michael *(defaults to Shinano hair if absent)* | [BOOTH](https://li-ne.booth.pm/items/7977491) / [Shop](https://li-ne.booth.pm/) |
| **Eye Texture (Shinano, Optional)** | `[eye17アバター対応]MoonButterfly eye & Rurune Make` | ha-oa | Michael, Franklin *(defaults to `Shinano_face.png`)* | [BOOTH](https://ha-oa.booth.pm/items/8483652) / [Shop](https://ha-oa.booth.pm/) |
| **Eye Texture (Milltina, Optional)** | お魚が泳ぐ あわあわ水光 Eye Texture【10Color】【23Avatar】 (`Milltina_AWEyes`) | NAGIMA (`nagikawamart`) | Trevor *(defaults to `Milltina_Face.png`)* | [BOOTH](https://nagikawamart.booth.pm/items/6837271) / [Shop](https://nagikawamart.booth.pm/) |

### 10.2 Tools, Shaders & Open-Source Utilities

| Tool / Project | Author / Maintainer | Pipeline Role | Official Link |
| :--- | :--- | :--- | :--- |
| **lilToon** (v2.4.1) | `lilxyzw` | Layer/mask/shader baseline for 2K atlas & `GTAVVToon.asi` | [GitHub](https://github.com/lilxyzw/lilToon) / [Docs](https://lilxyzw.github.io/lilToon/) |
| **FaceEmo** (v1.7.0) | `suzuryg` | Facial `.anim` authoring (`ShinanoDefAdultNewv5.anim`, `Miltina_close eyes_Base_adult.anim`) | [GitHub](https://github.com/suzuryg/face-emo) / [Docs](https://suzuryg.github.io/face-emo/) |
| **Modular Avatar** (v1.18.7) | `bd_` (Nadena) | Non-destructive Unity outfit/hair assembly (`waifuv4`) | [GitHub](https://github.com/bdunderscore/modular-avatar) / [Site](https://modular-avatar.nadena.dev/) |
| **Blender** (4.0.2) | Blender Foundation | Rigging, weight transfer, blendshapes, and verification renders | [Official Site](https://www.blender.org/) |
| **Sollumz** (v2.9.0) | `Skylumz`, `Colton`, `alexguirre` | Blender add-on for GTA V `.ydd` / `.yft` / XML import & export | [GitHub](https://github.com/Sollumz/Sollumz) / [Docs](https://docs.sollumz.org/) |
| **rage-cli** (`rage` 0.31.1) | `VIRUXE` | `.rpf` extraction/repacking, `--mips 1` `.ytd` builds, and RAGE renders | [GitHub](https://github.com/VIRUXE/rage-cli) |
| **RageOpenV** | `Chiheb-Bacha` | `.asi` plugin loading RPF archives from `mods/` in GTA V | [GitHub](https://github.com/Chiheb-Bacha/RageOpenV) |
| **ScriptHookV** | `Alexander Blade` | Runtime native/Present hook integration for `GTAVVToon.asi` & `GTAVPhysBones.asi` | [Website](https://www.dev-c.com/gtav/scripthookv/) |
| **Ultimate ASI Loader** | `ThirteenAG` | Proxy DLL (`dinput8.dll`) for loading `.asi` mods | [GitHub](https://github.com/ThirteenAG/Ultimate-ASI-Loader) |
