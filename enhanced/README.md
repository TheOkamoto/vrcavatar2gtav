# GTA V Enhanced

Replace story NPCs (`ig_*`) and protagonists (`player_*`) with avatars from the builder.
Only GTA V Enhanced is required. OpenRPF loads the generated archives in game.

## Enhanced e Legacy

O Enhanced está em desenvolvimento. Os testes usam o modo história com OpenRPF, atlas 4K e ray tracing, DLSS e geração de quadros desligados. A instalação do Legacy não é necessária para converter um avatar.

| Recurso | Legacy | Enhanced |
| --- | --- | --- |
| Renderização | DirectX 11, VToon com iluminação diferida | DirectX 12, ASI nativo experimental, sem ReShade |
| Modelos | Gen8 | Gen9, com esqueleto nativo ou conversão de pacotes Gen8 |
| Builder | Pipeline Unity e Blender original | Mesmos argumentos de CLI e barra em PT, EN e JA. Cadastro separado em enhanced_build e saída automática do CMD em 10 s |
| Texturas | Atlas 8K utilizável | 4K BC3 com mips. 8K adiado por falha visual |
| Rosto e franja | Transferência de luz da superfície opaca vizinha | Aproximação por horário e ambiente. Ainda há diferenças de exposição e cor |
| Animator | Camadas e controles em tempo real | NDMF, Modular Avatar e FX avaliados em tempo de execução pelo plugin (M2, ligado por padrão): blendshapes, partes ligáveis, laços e cloth. O menu de expressões ainda está pendente |
| Física | Runtime de PhysBones do Legacy | Builder exporta os dados. A simulação completa no jogo ainda não foi validada |

### Instalação de teste

1. Configure o projeto e indique o diretório do Enhanced. Feche o jogo (o builder se recusa a rodar com ele aberto).
2. Compile o avaliador do Animator e execute o builder abaixo com a cena e o bake NDMF correspondentes. Ele instala sozinho os RPFs, os arquivos de dados do VToon, o filtro de desenho, as cadeias, o ponto de vista e os dois plugins (compilados e versionados em `enhanced\runtime`). Todo arquivo que ele substitui é salvo antes em `backups`.
3. Para um teste isolado, aponte VRC2GTAV_ENHANCED_MODS_DIR para uma pasta chamada `mods` dentro de uma pasta de teste (os arquivos de execução vão para a pasta acima dela), ou para qualquer nome junto com VRC2GTAV_ENHANCED_RUNTIME_DIR. Sem isso, uma pasta de mods que não se chama `mods` é recusada.
4. Confira o log, o YFT, o YDD e o atlas. O modo experimental vtoon-forward separa cabelo e outras transparências; o filtro de desenho é gerado pela conversão de cada avatar, não reutilize o de outra malha.
5. Para voltar ao jogo original use `--restore-peds` ou `--restore-all` do builder (também refaz ou remove os arquivos de execução). O gerenciador interativo e o runtime completo do Legacy continuam separados.

## Build an avatar

Use the shared builder from a Windows console with a configured vrc2gtav.cfg.
Set VRC2GTAV_ENHANCED_DIR to the Enhanced game directory if it differs from E:\GTAVEnhanced.
The launcher uses the Legacy console banner, progress bar and a 10-second automatic exit on success or failure.
Set VRC2GTAV_LOG_FILE to mirror the console to a UTF-8 log. Keep stdout attached.

    enhanced\builder.bat --help
    enhanced\builder.bat --slots-json slots.json --lang pt
    enhanced\builder.bat --source Assets\Shinano.unity --avatar-name "Shinano Eternal Reunion" --target-ped player_zero --atlas-size 4096 --animator-export --animator-ndmf-bake er.json --no-deploy

The common builder keeps the Enhanced registry and intermediate assets under
`<project_root>/enhanced_build`. Use a new NDMF export whose referenced assets still exist.
Run `enhanced\vtoon\build_animator.bat` before conversion for startup pose evaluation.
The optional `animator_runtime/startup_parameters.txt` takes one NAME=VALUE per line.
By default the mesh keeps every vertex and triangle and the plugin poses it while you play (the M2: `u2r_host = 1` and `m2_morph = 1` in `VToonTrace.ini`, both on by default): blendshapes, toggles of parts, looping parts and the cloth. The builder converts every avatar for it, and tells the meshes of an avatar apart from those of the others (a key two installed avatars share would leave both unposed; the install warns if one still does). With `U2R_RUNTIME_POSE=0` and `m2_morph = 0` the initial pose is baked into the HIGH meshes instead (`startup_parameters.txt` only counts then). The menu of expressions is still pending.
For compatible meshes the Gen9 worker also writes a per-character draw filter in
`5_rpf_package/VToonTrace.txt`. Regenerate it after changing the mesh or Animator.
After the archives are installed the builder also brings the run-time files to the game folder (the folder that holds `mods`, or
`VRC2GTAV_ENHANCED_RUNTIME_DIR`), for EVERY avatar it has installed (`mods/vrc2gtav_peds.json`): the six `VToonTrace_*.bin` data files,
`VToonTrace.txt` (draw filter), `GTAVPhysBones.ini` (chains) and `GTAVView.ini` (point of view), `VToonTrace.ini` (only the keys it lacks,
yours are never changed) and the two plugins, copied from `enhanced\runtime` (the compiled plugins committed with this code) or from
`VRC2GTAV_ENHANCED_ASI_DIR` when they differ. After changing the plugin sources, `vtoon\build_trace.bat` builds `VToonTrace.asi` and
`asi\build_physbones.bat` builds `GTAVPhysBones.asi` into `staging\enhanced_vtoon`; `runtime\update_plugins.bat` copies them into
`enhanced\runtime` and writes `plugins.json` there (their hashes and the data format they read; the builder refuses a plugin that does not
match, or that is missing). Both build scripts stamp the plugin they compile with the git tree of its sources (`enhanced/vtoon`,
`enhanced/asi`, `scripts/vtoon_asi`, `scripts/physbones_asi`) and whatever was not committed in them; `update_plugins.bat` copies a plugin only
when its stamp is clean, belongs to the file and names the sources checked out now, so a plugin built with uncommitted changes (a probe) can
never be committed as the release, even if the changes are put away afterwards. Order: commit the sources, build both plugins, run
`update_plugins.bat`, commit the plugins. Without a package named, `build_trace.bat` compiles the diagnostic shader against a neutral package
(`vtoon\neutral_package.py`), so the plugin carries the numbers of no avatar. The data of all avatars lives in the
same files, so a build is refused, before anything is written, when it would leave out an avatar the installed data still speaks of: build the
avatars together, in the same builder folder. The game must be closed. The build runs in two parts: every avatar is converted first (that is
what makes its draw filter); then the run-time data files and the DLC packs are made in the work folder and everything is checked (the data
against those definitive filters, the plugins, the leftovers of an earlier update, what the generator made); only then are the backups
saved (`backups/enhanced` for the archives, `backups/enhanced_runtime` for these files; `--no-backup` turns it off; of each file
the 3 newest copies and the very first one stay, `VRC2GTAV_BACKUP_KEEP` changes the 3) and the archives written,
so a refused build leaves nothing behind.
Never copy a plugin by hand without the data files next to it: the builder publishes both together. Data made before the
`shadow_2nd_alpha` key draw every avatar without its 2nd shadow, and the plugin log says `profiles: the 2nd shadow strength is 0 in
every slot ...`: run the builder again. The run-time files are published all together or not at all: when a step fails the earlier ones
are put back, and a file that could not be put back is named. The update writes a journal (`.vrc2gtav_publication.json`, beside the files)
before the first copy, when the swaps begin and when every new file is in place (it names only files of the folder the builder manages, with the
size and SHA-256 of the new ones: a file somebody put there meanwhile is never removed or overwritten, it is named). A process that dies in the
middle, or a rollback that could not be completed, is undone (or finished, when the files were all in) by the next operation of the builder,
before it does anything else, and before the checks that read the installed data; a journal that cannot be written at the end makes the update
fail and undo itself instead of being reported as done. The archives are written
before the run-time files and are not undone by a failure of the latter. The registry (`mods/vrc2gtav_peds.json`) keeps, for each avatar, the id
of its package, the ids of the banks the run-time files may hold (the confirmed one, and those of updates that were never confirmed) and whether
an installation is under way: it says so before the first archive is swapped, and an avatar whose installation did not finish (the process
died, a pack could not be written) is not trusted: nothing is built on it until it is built again or restored. A build that fails before it
replaced an archive leaves the registry as it was.

One operation at a time on a mods folder AND on its run-time folder (two locks the system frees when the process ends, however it ends: two mods
folders that share a run-time folder do not overlap either): a restore or a cleanup refuses at once when another runs, a build whose packages are
ready waits up to an hour (it says so every minute). The lock needs a folder that takes file locks: not a network drive or a synced folder. The game
and the folder are checked before anything is recovered. What a killed operation left
(its packing folders in `mods`, scratch folders, its work folder) is removed by the next one, only what carries the builder's mark; the half-copied
`.new` files of an update are removed by the recovery of its journal (one that no journal claims is refused before anything is installed, never deleted). The journal
also holds the size and SHA-256 of the files before the update: a journal that said `done` is only reopened when a file is the old one again (the user editing a `.ini` does
not), the files are all judged before one is touched, a copy of the old file put back by hand is recognised, and a file that is gone with no way back beside it is told, not refused for ever. The builds of the plugins run one at a time (`staging\enhanced_vtoon\.build.lock`). What is not detected: a source file of a plugin edited and put
back while it compiles, a package changed by hand while its avatar is being converted, and a partial backup set a killed process leaves (its manifest
lists only what it copied).

`--restore-peds` and `--restore-all` give the peds back to the game's own files and take them out of the run-time data. An avatar restored
while the data cannot be made again (another avatar has no package here) is marked as leaving in the registry: its chains and view are taken
out, its bank stays, and the next restore or build finishes the cleanup. The mark names the archive file the restore left (a process that
dies between the swap and the registry leaves it right), and the DLC packs the restore left: a pack, or the main archive, put back by hand
makes the avatar installed again (a pack that is gone does not), and the next restore does it again. Every avatar is marked with the packs it is in, and
a restore that swaps a pack renews the marks of the avatars restored before in it. Data files whose owner the registry cannot show (avatars installed
by hand, a registry that was lost) are never removed by a restore: `enhanced\clean_runtime.bat` lists them and `--apply` removes them after a
backup (the plugins, `VToonTrace.ini` and the archives of the avatars stay).

`--no-deploy` stops before Gen9 conversion. `--no-repack` writes loose Gen9 files under
`mods/loose` for inspection. Only packed deployments are tracked by `--restore-all`.
For an isolated build, set VRC2GTAV_ENHANCED_MODS_DIR to a separate folder named `mods` (the run-time files go to the folder above it), or to any name together with VRC2GTAV_ENHANCED_RUNTIME_DIR.
Use the direct replacement commands below for existing packages.

## Replace a built avatar

    enhanced\replace_avatar.bat ig_davenorton player_two --dry-run
    enhanced\replace_avatar.bat ig_davenorton player_two

Run from the repository root. The batch launcher keeps the console attached for the apt-style
`terminal_progress.py` bar. Redirected output includes `[PROGRESS pct=...]` lines.
A dry run checks the inputs and lists base archive replacements without converting or writing mods.
Use `--lang pt`, `--lang en` or `--lang ja` to select the progress label. The default `--lang auto`
checks `VRC2GTAV_LANG`, the optional project language setting and then the system locale.

## Inputs

By default, `npcs` is next to the repository. For each ped, keep these builder outputs in place.

| Under `npcs/<ped>/` | Enhanced destination |
| --- | --- |
| `5_rpf_package/<ped>.yft` | `<ped>.yft` |
| `5_rpf_package/uppr_000_u.ydd` | `<ped>/uppr_000_u.ydd` |
| `3_textures_gtav/<ped>_atlas.ytd` | `<ped>/uppr_diff_000_a_uni.ytd` |

For a standalone package, place `<ped>_atlas.ytd` next to the YFT and YDD in `5_rpf_package`.
If both copies exist, the builder's `3_textures_gtav` atlas takes priority.

The atlas keeps its internal texture name. Alternate torso slots use the same avatar and atlas.
Other `.ydd` and `.ytd` slots come from the Enhanced ped directory and receive empty components.
Metadata and cloth files stay in place. The empty drawable is bundled at
`_deploy_tools/head_000_r.ydd`. RAGE builds a 16x16 placeholder texture.
Enhanced ignores game and asset paths in `vrc2gtav.cfg`.

`gen9_worker.py` uses Blender's Python with szio and pymateria. It converts each distinct gen8
input once per ped, restores fragment fields, handles the two skeleton layouts and keys each
drawable by the JOAAT of its filename without the extension.

## Output and configuration

`replace_avatar.py` rebuilds `x64e.rpf` for story NPCs and `x64v.rpf` for protagonists.
It also empties conflicting slots under `update/x64/dlcpacks/<pack>/dlc.rpf`.
Repacking preserves an existing mod archive when present. Pass all peds you want in the same
archive together, including peds that share a DLC.

| Variable | Default |
| --- | --- |
| `VRC2GTAV_LANG` | `auto` for the progress bar and shared messages (`pt`, `en`, `ja`) |
| `VRC2GTAV_NPCS_DIR` | `<work folder>/npcs` |
| `VRC2GTAV_ENHANCED_DIR` | `E:\GTAVEnhanced` |
| `VRC2GTAV_ENHANCED_MODS_DIR` | `<Enhanced>/mods` for both base and DLC archives |
| `VRC2GTAV_WORK_DIR` | `<work folder>/staging/enhanced_work` |
| `VRC2GTAV_RAGE` | `<work folder>/tools/rage.exe` |
| `VRC2GTAV_BLENDER_DIR` | `BlenderTools/blender-4.0.2-windows-x64` in the work folder or its parent |

Use a fresh temporary work path separate from the inputs and output. The command removes
its work directory on success and leaves it for diagnosis on failure.

### Tip: if you have MochiFitter, there is nothing to worry about

MochiFitter's legacy Blender mode (the Install button) downloads Blender 4.0.2 for Windows x64 from
`download.blender.org/release/Blender4.0/` into `BlenderTools/blender-4.0.2-windows-x64` in the Unity project
root, which is the exact version and folder this project looks for. Its default mode (SuperMochiFitter) does
not use Blender, and without it the first-run helper downloads the same 4.0.2 for you. So nobody needs to
install or choose a Blender by hand. Only change that folder if you decide to move to a newer Blender; in
that case install it in a separate folder and pass it with `VRC2GTAV_BLENDER_DIR`, so MochiFitter keeps
finding its 4.0.2.

Checked in a read-only review before moving: Sollumz 2.9.0 declares Windows wheels of pymateria 0.2.0
for Python 3.10 to 3.14, so a newer Blender is not blocked by pymateria. `gen9_worker.py` never imports
`bpy`. What does break from Blender 4.1 on is the Legacy code that calls `use_auto_smooth` and
`calc_normals_split` (`blender_hair_helper.py`, `blender_alpha_seam_layer.py`, `u2r_mesh_asset.py`),
and the `4.0.2` pin in `avatar_archive_helper.py`, `run_mod_manager.py` and the build scripts.

## VToon DX12 development

The in-game renderer still uses the native Enhanced shader. Hidden accessories may show,
and PhysBones, cloth and other ASI features remain unavailable.

The standalone test needs x64 MSVC Build Tools, a Windows SDK with DXC and a Shader Model 6
D3D12 device. From the repository root, use one of the following commands.

    enhanced\vtoon\build_test.bat
    enhanced\vtoon\build_test.bat --hardware
    enhanced\vtoon\build_test.bat --compile-only
    enhanced\vtoon\build_test.bat --hardware --atlas "I:\path\atlas.dds" 1

The default adapter is WARP. Hardware mode selects DXGI adapter 0. The optional atlas
test accepts an absolute path to a square DXT5 DDS and the expected profile ID (1–31,
or 0 for an unmarked texture). It uploads mip 0 as BC3 UNORM and verifies the two
identifier blocks on the device. It runs separately from the synthetic rendering test.
Resizing preserves valid solid ID blocks at 8 × 4 pixels. Rebuild old downscaled atlases
from the marked source before using identification.

The build tool consumes only the HLSL headers in `scripts/vtoon_asi` from this checkout.
It writes the DXIL and test executables to `../staging/enhanced_vtoon` relative to the
repository. No game installation or D3D11 device is needed. The renderer uses a private
pixel descriptor table (b0–b13, then t0–t24), static samplers and single-sample targets.
The synthetic VS and engine constants are fixtures. The tests check the five G-buffer
outputs, directional light, shadow, LUT selection, depth rejection and hair blending.
## Native Story Mode test for Michael

The optional `vtoon-material` ASI uses the exported player_zero materials and the
converted HIGH mesh. It replays only matching opaque draws with depth equality
and RGB writes to target 0. The native deferred renderer still applies world lighting.
Gen9 uses five colour targets already. None is available for the Legacy mask.

Build with Visual Studio x64, the Windows SDK (DXC), Python and Pillow. Set
`VTOON_PACKAGE` to the absolute path of the builder's player_zero directory.
The package needs the atlas manifest and the matching INI and PNG profiles.
Builds are avatar-specific. Do not reuse the binary with a different package.

    enhanced\vtoon\build_trace.bat

This generates `VToonTrace.asi` in `staging\enhanced_vtoon` under the work
directory and runs WARP tests. Use the Python shipped with Blender with the
same pymateria installation as the Gen9 converter to generate the matching filter.

    python -I -B enhanced\vtoon\vtoon_geometry.py "path\to\converted\uppr_000_u.ydd" "path\to\VToonTrace.txt" --site "path\to\site-packages"

Use only in offline Story Mode with ScriptHookV and the ASI loader. Keep the
ASI, the TXT and the data files (`VToonTrace_profiles.bin`,
`VToonTrace_panels.bin`, `VToonTrace_normal.bin`, `VToonTrace_bump2nd.bin`,
`VToonTrace_emission.bin`, and `VToonTrace_fur.bin` when an avatar has lilToon
Fur) together next to the game executable for the test. Without
`VToonTrace_fur.bin` the avatar simply has no fur (one line in the log).
The avatars are data, as in the Legacy: the ASI reads the files once at start
(it refuses a set whose sizes and CRC32 do not match the profile file), so a new
avatar is new files and the ASI is only rebuilt for a new feature. Remove them
after closing the game. Inspect `VToonTrace.log` for panel upload, successful
pipelines, draw count and skipped bindings. The first five minutes are logged.
The material mode stays active for the session.

The filter checks the Gen9 shader pair, target formats, index and vertex counts,
stride, 4K atlas dimensions and character marker 1. The optional diagnostic
`--mode vtoon-untagged` also accepts ID 0 for old 4K builds. A valid marker is
preferable. Other diagnostics include `trace`, `preview-uv`, `preview-atlas`
(swaps green and blue), `preview-inputs` (coloured strips) and `vtoon-lit`
(region samples only). Diagnostic modes without material buffers stop after five minutes.

The opaque material mode uses the shared VToon surface evaluator, per-pixel LUT,
feature, glitter and shadow masks, and MatCap. It estimates the key direction
from game time, reads the rendered camera orientation and reduces directional
lighting indoors. The native sun vector, per-pixel camera position, second
normal map, forward alpha and the separate deferred overlay remain open work.
The supported shader pairs are version-specific. Recheck after game updates.

### Comparing VToon with Legacy

Use the same avatar, outfit, camera script and 4K atlas for both games. Render
the same Unity scene root in batch mode. Keep resolution scaling, frame
generation and ray tracing off throughout parity work. Compare against Legacy
first and record Unity lighting separately. Reserve RT and DLSS for the final
validation pass. Keep test profiles and archives separate from installed mods.

The experimental vtoon-parity mode uses the same geometry and atlas checks
as vtoon-material. It biases hair normals upward and caps the face and hair
gain by the largest linear RGB component. It also tests writing zero to RGB
on target 2. This target still needs confirmation in Gen9. Keep the original
material mode as a control. The viewport in the trace is the last observed
single viewport on a matching draw. It cannot establish a DLSS quality mode.

Use asi/watch_enhanced.bat with -GameDir followed by the install directory
to follow existing ASI logs on Windows. The console reports the source of
each line. OpenRPF details depend on whether the loader emits its own log.
Use -Once for a snapshot.

Offline checks in enhanced/vtoon

- Run vtoon_compare.py without arguments for RGB bounds and ratio tests.
  Pass a JSON sampling plan for PNG measurements. Each scene maps named
  inputs to an image path and normalized regions. Include a legacy reference
  in each scene. Coordinates are left, top, right, bottom relative to the PNG.
- Run vtoon_uv_report.py --site SITE YDD MANIFEST with the converter Python.
  Use --gen8 for the source package. Cross-check the reported HIGH signatures
  with the actual Gen9 trace. A transparent draw may span multiple materials.
- build_test.bat and build_test.bat --hardware exercise the offline hair and
  lens passes. build_trace.bat checks the five-target blend and depth snapshot.
  The live ASI still leaves alpha to the game. On candidate=alpha lines,
  rgb and alpha list D3D12 source factor, destination factor and blend operation
  in that order. Inspect each target mask and zWrite before changing this pass.
