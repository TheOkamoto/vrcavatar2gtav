# Guia Técnico e de Implantação: Avatares VRChat no GTA V Legacy
## Plugin do Unity Editor, Conversão 3D, Rigging, `GTAVVToon.asi`, Mãos Articuladas, Lip Sync, `.ytd` 2K de Mip Único, Restore Vanilla e Segurança RPF7

**Idioma / Language / 言語:** [Technical Guide (EN)](DEPLOYMENT_GUIDE.md) | **Guia Técnico (PT-BR)** | [技術ガイド (日本語)](DEPLOYMENT_GUIDE.ja.md) | [UI Unity (PT-BR)](UNITY_UI_GUIDE.pt-BR.md) | [README (EN)](../README.md) | [README (PT-BR)](../README.pt-BR.md) | [README (日本語)](../README.ja.md)

---

### Resumo Executivo da Configuração

| Protagonista GTA V | ID no Jogo (`ped`) | Perfil Padrão | Vestimenta / Estilo de Referência | Pasta de Staging |
| :--- | :--- | :--- | :--- | :--- |
| **Michael De Santa** | `player_zero` | `player_zero_michael` | Avatar humanoide VRChat / BOOTH (ex.: *Shinano – Eternal Reunion*) | `player_zero/` |
| **Franklin Clinton** | `player_one` | `player_one_franklin` | Avatar humanoide VRChat / BOOTH (ex.: *Shinano – Casual*) | `player_one/` |
| **Trevor Philips** | `player_two` | `player_two_trevor` | Avatar humanoide VRChat / BOOTH (ex.: *Miltina – Classic Maid*) | `player_two/` |

---

## 1. Estrutura Unificada e Política de Copyright (First-Run)

O repositório segue uma arquitetura modular que separa os scripts de automação versionados, o plugin do Unity Editor e os plugins ASI em tempo real dos arquivos originais da Rockstar Games e das pastas de compilação geradas localmente:

```text
vrc2gtav/
├── VRCAvatar2GTAV.unitypackage                      # Plugin autocontido para Unity + Toolchain (.gitignore / compilado via build_unitypackage.py)
├── RUN_MANAGER.bat                                  # Inicializador Windows com detecção de idioma
├── EXECUTAR_GERENCIADOR.bat                         # Espelho em português do inicializador Windows
├── run_mod_manager.py                               # Orquestrador principal (menu interativo + CLI)
├── setup_first_run.py                               # Ponto de entrada do First-Run
├── vrc2gtav.cfg.example                             # Modelo versionado de configuração (.cfg)
├── configs/                                         # Predefinições de blendshapes (*_blendshapes.cfg), PhysBones (*_physbones.cfg), npc_registry.json e active_multi_slots.json (.gitignore)
├── npcs/                                            # Workspaces locais e modelos compilados de NPCs e pedestres (.gitignore)
├── unity_plugin/
│   ├── Assets/VRCAvatar2GTAV/
│   │   ├── Editor/                                  # 15 scripts C# do Unity Editor (VRCAvatar2GTAV.Editor.asmdef)
│   │   └── Toolchain/                               # Cópia empacotada dos scripts limpos e guias para uso portátil no Unity
│   ├── build_unitypackage.py                        # Gera o pacote VRCAvatar2GTAV.unitypackage sem assets proprietários
│   └── install_unity_plugin.py                      # Instalador não destrutivo para projetos Unity existentes
├── README.md / README.pt-BR.md / README.ja.md       # READMEs trilíngues na página inicial do GitHub
├── docs/                                            # Guias técnicos, de arquitetura e da UI no Unity
│   ├── DEPLOYMENT_GUIDE.md                          # Guia técnico completo em inglês
│   ├── DEPLOYMENT_GUIDE.pt-BR.md                    # Este guia técnico em português
│   ├── DEPLOYMENT_GUIDE.ja.md                       # Guia técnico equivalente em japonês
│   ├── UNITY_UI_GUIDE.md / .pt-BR.md / .ja.md       # Guias da interface no Unity com capturas de tela
│   └── images/                                      # Capturas da interface no Unity Editor
│
├── _deploy_tools/                                   # Espelho operacional e dummies leves
│   ├── head_000_r.ydd                               # Malha dummy invisível de 629 bytes (slots de corpo)
│   ├── p_eyes_dummy.ydd                             # Malha prop dummy rígida invisível (slots p_*.ydd)
│   ├── setup_first_run.py                           # Assistente First-Run (configuração + extração RPF)
│   ├── restore_vanilla_helper.py                    # Restauração seletiva ao original Rockstar e executor multi-slot
│   ├── repack_and_deploy_everything.py              # Empacotador RPF7 + correção de TOC + sincronizador de ASIs/perfis
│   └── ...                                          # Espelhos de VToon, PhysBones, piscar, cabelo, MA, NPCs, i18n, paths
│
├── scripts/                                         # Código-fonte canônico (Python/C++ em inglês + i18n)
│   ├── common_tools/                                # Gerenciador, builders universais, First-Run, MA/Blender/VToon/Restore/NPCs, i18n, test_mod_suite.py
│   ├── physbones_asi/                               # Solver de VRChat PhysBones em tempo real (GTAVPhysBones.asi / .ini)
│   └── vtoon_asi/                                   # Shader lilToon D3D11 em tempo real (GTAVVToon.asi / .ini / vtoon_profiles)
│
├── player_zero/                                     # Saída e staging para Michael (player_zero)
├── player_one/                                      # Saída e staging para Franklin (player_one)
└── player_two/                                      # Saída e staging para Trevor (player_two)
```

### Separação de Copyright e Arquivos Ignorados (`.gitignore`)
Nenhum arquivo original do GTA V, asset BOOTH ou renderização local é enviado ao GitHub nem incluído no [`VRCAvatar2GTAV.unitypackage`](../VRCAvatar2GTAV.unitypackage). Pastas e configs como `staging/`, `renders/`, `backups/`, `imported_unity_projects/`, `npcs/`, `vtoon_profiles/`, `VRCAvatar2GTAV_Work/`, `vrc2gtav.cfg`, `configs/npc_registry.json`, `configs/active_multi_slots.json`, `player_*/3_textures_gtav/custom_hair_manifest.json`, `player_zero/5_rpf_package/`, `player_one/5_rpf_package/`, `player_two/5_rpf_package/`, além de `.zip`, `.unitypackage`, `.yft`, `.ytd`, `.dds`, `.ydd.xml`, `.backup_*` e `.ydd` compilados, são mantidos fora do controle de versão e reconstruídos localmente a partir da cópia legal do usuário durante o **First-Run**, **Exportação no Unity** ou **conversão de NPCs**.

Os únicos arquivos `.ydd` versionados em `_deploy_tools/` são os dois dummies mínimos criados do zero:
- [`_deploy_tools/head_000_r.ydd`](../_deploy_tools/head_000_r.ydd) — malha dummy de corpo invisível (629 bytes).
- [`_deploy_tools/p_eyes_dummy.ydd`](../_deploy_tools/p_eyes_dummy.ydd) — malha dummy rígida invisível para ocultar chapéus, óculos e acessórios nativos (`p_*.ydd`).

---

## 2. Configuração Multiplataforma (`.cfg`) e Internacionalização (`en` / `ja` / `pt`)

### 2.1 Arquivo `vrc2gtav.cfg` e Resolução de Caminhos
Os caminhos de trabalho não são fixos em código. O módulo [`scripts/common_tools/vrc2gtav_paths.py`](../scripts/common_tools/vrc2gtav_paths.py) resolve os diretórios na seguinte ordem de prioridade:

1. **Argumentos de linha de comando (`--gtav-root`, `--unity-assets`, `--blender`, `--rage`).**
2. **Variáveis de ambiente:** `VRC2GTAV_ROOT`, `VRC_ASSETS_DIR`, `GTAV_MODS_DIR`, `RAGE_CLI`, `BLENDER_EXE`, `VRC2GTAV_LANG`.
3. **Arquivo local `vrc2gtav.cfg`:** criado a partir de [`vrc2gtav.cfg.example`](../vrc2gtav.cfg.example) durante o First-Run (`setup_first_run.py`) ou gravado pela UI do Unity (`Vrc2GtavConfigDiscovery.SaveToConfig`).
4. **Detecção automática multiplataforma:** reconhece execução no **Windows** nativo ou no **Linux / WSL** (traduzindo `D:/GTAV` ↔ `/mnt/d/GTAV` via `pathlib.Path`).
5. **Escala padrão `1.0` e extração automática de `.unity` (`unity_scene_helper.py`):** No repositório limpo (`unity_scene =` vazio), todas as escalas corporais, de cabeça, ossos e acessórios permanecem em `1.0`. Ao informar `unity_scene` (e opcionalmente `unity_avatar_name`), o extrator lê `Transform` / sobrescritas de `PrefabInstance` (cancelando multiplicadores de `PhysBone`/Marshmallow) e normaliza as proporções antes da realocação de braços e mãos.
6. **Fallback automático de cabelo e rosto padrão (`texture_calibration_helper.py`):** Quando `custom_hair` / `fbx_hair` (*Neko Tied Bob hair*) ou texturas opcionais de olhos/maquiagem estão vazias ou ausentes no disco, ambos os avatares usam o cabelo padrão original (`Hair_*` / `Shinano_hair.png` na Shinano; `Milltina_hair_*` / `Milltina_Hair.png` calibrada na Miltina) e o rosto base (`Shinano_face.png`, `Milltina_Face.png`).
7. **Importação Unity, MA `ShapeChanger`/`BlendshapeSync`, `.cfg` e preservação de `.anim` (`blendshape_helper.py`, `modular_avatar_helper.py`, `universal_gtav_rigging_layer.py`):** Todos os *blendshapes* (expressões faciais `.anim`, encolhimentos do corpo, roupas, acessórios e cabelos) são importados de `unity_scene` (`.unity` + `.prefab`s + canais do FBX) ou carregados de predefinições UTF-8 (`configs/player_zero_michael_blendshapes.cfg`, `configs/player_one_franklin_blendshapes.cfg`, `configs/player_two_trevor_blendshapes.cfg`) segundo `blendshapes_source = auto | unity | cfg` e as flags `--blendshapes-source`, `--blendshapes-cfg`, `--face-anim`, `--save-blendshapes-cfg` e `--export-blendshapes`. Na exportação automática de qualquer avatar da BOOTH, o nome dos `.cfg`s acompanha o nome da cena `.unity` (ou do `.zip`/`.unitypackage` na CLI) com cabeçalho `# Generated`, `# Project`, `# Scene` e `# FBX`. Quando `--face-anim` está vazio ou todos os pesos do `.anim` são zero, os *blendshapes* faciais da cena Unity ou `.cfg` são preservados sem serem apagados. No [`universal_gtav_builder.py`](../scripts/common_tools/universal_gtav_builder.py), `MA ShapeChanger` (`Delete` > `m_threshold` vs. `Set` como `Toe_highheels=1.0` e `Shrink_Foot=0.03`) e `MA BlendshapeSync` (`RemapCurve`) são separados e aplicados *após* o reset dos pesos base (preservando prefabs aninhados), enquanto chaves manuais `Shrink_* > 0.5` em `Body_base`/`Body` removem faces internas (`all` vértices) antes do orçamento de polígonos RPF7.
8. **Porte universal de cabelos customizados Unity (`unity_hair_helper.py` + `blender_hair_helper.py`):** Qualquer cabelo VRChat do Unity (`.prefab`, cadeias de `PrefabVariant` via `m_SourcePrefab`, anexos *Modular Avatar* `MergeArmature`/`BoneProxy`, sobrescritas `m_Materials`, ou `.fbx` + `.mat`) pode ser selecionado via `--hair` (`auto | default | none | <caminho>`), `custom_hair` no `vrc2gtav.cfg` ou opção `[8]` do menu interativo em qualquer perfil (`player_zero_michael`, `player_one_franklin`, `player_two_trevor`) ou avatar BOOTH universal. O `unity_hair_helper.py` resolve mapas `.fbx.meta`, oculta partes desativadas/EditorOnly, preserva transparência de lentes/vidros (`preserve_alpha`) e assa texturas/cores lilToon (`_Color`, `_MainTexHSVG`) em ladrilhos UV (`custom_hair_manifest.json`), enquanto `blender_hair_helper.py` alinha ao crânio do avatar (`--hair-scale`, `--hair-offset` e `_partition_component_by_z_bands`), aplica *skinning* em `SKEL_Head` e preserva as orelhas animais originais.
9. **VRChat PhysBones multi-ped, Desembrulho de Fios Inferiores/Laços & Priorização ([`physbone_helper.py`](../scripts/common_tools/physbone_helper.py) + [`scripts/physbones_asi/`](../scripts/physbones_asi/gtav_physbones.cpp)):** Cadeias articuladas `PB_*` (dentro do teto `<= 128` customizados / `<= 255` totais do `.ydd` por ped com `0` colisões ELF) são simuladas em tempo real pelo `GTAVPhysBones.asi` e `GTAVPhysBones.ini` para até **32 peds simultâneos (`kMaxTrackedPeds = 32`)**, filtrando `[Chain_*]` e `[Blink_*]` por `model = <ped_name>` / `modelHash` e aplicando rigidez `stiffness` relativa ao pai do modo `Advanced` (`integrationType == 1`): ex. `player_zero_michael` (`configs/player_zero_michael_physbones.cfg`), `player_one_franklin` (`configs/player_one_franklin_physbones.cfg`) e `player_two_trevor` (`configs/player_two_trevor_physbones.cfg`). O `Marshmallow PB` é ligado sozinho quando a cena do avatar tem o prefab Marshmallow ativo (`physbones_marshmallow = auto`); `--physbones-marshmallow` força ligado e `--no-physbones-marshmallow` desligado. Em `physbone_scene_extractor_layer.py`, `_unwrap_container_spokes` desembrulha raios de containers para fios inferiores e laços (`rootTransform` efetivo); a poda em duas etapas (`prune_orphaned_physbone_chains` na extração Unity + filtro `active_pb_vgrps_ci` no Blender após o corte de `ShapeChanger`/`Shrink_*`) elimina PhysBones soltos ou de roupas removidas, e `PHYSBONE_PRIORITY_TIERS` prioriza **cabelos/orelhas (`97–100`), seios (`94`) e saias (`90`)** no topo acima de caudas/asas (`82`), casacos (`68`) e fitas/babados, vinculando excedentes rigidamente ao `parent_bone`.

### 2.2 Sistema Trilíngue (`en` / `ja` / `pt`)
[`scripts/common_tools/vrc2gtav_i18n.py`](../scripts/common_tools/vrc2gtav_i18n.py) e [`Vrc2GtavLocalization.cs`](../unity_plugin/Assets/VRCAvatar2GTAV/Editor/Vrc2GtavLocalization.cs) oferecem traduções completas em **inglês (`en`)**, **japonês (`ja`)** e **português (`pt`)**:
- **Detecção automática:** lê `--lang` → `VRC2GTAV_LANG` → `[general] language` no `vrc2gtav.cfg` → *locale* do sistema operacional (*fallback* para `en`).
- **Inicializadores Windows:** [`RUN_MANAGER.bat`](../RUN_MANAGER.bat) e [`EXECUTAR_GERENCIADOR.bat`](../EXECUTAR_GERENCIADOR.bat) configuram `chcp 65001` e exibem mensagens no idioma detectado.
- **Uso dentro do Blender:** argumentos customizados devem seguir após `--`: `blender -b -P <script.py> -- --lang pt`.

---

## 3. Arquitetura 3D no Blender e Rigging GTA V

### 3.1 Esqueleto Base, Braços e Articulação Completa das Mãos
Cada build preserva o esqueleto humanoide canônico (`SKEL_ROOT`, `SKEL_Pelvis`, `SKEL_Spine_Root`, `SKEL_Spine0`..`SKEL_Spine3`, `SKEL_Neck_1`, `SKEL_Head`, pernas, pés, `FACIAL_facialRoot`, `FACIAL_jaw`) acrescido dos ossos gerenciados por [`scripts/common_tools/hand_skeleton_helper.py`](../scripts/common_tools/hand_skeleton_helper.py):

- **30 ossos de dedos 1:1:** `SKEL_L_Finger00` até `SKEL_L_Finger42` e `SKEL_R_Finger00` até `SKEL_R_Finger42` (`GTAV_FINGER_BONE_NAMES`).
- **8 ossos auxiliares de braço/punho:** `RB_L_ArmRoll`, `RB_R_ArmRoll`, `RB_L_ForeArmRoll`, `RB_R_ForeArmRoll`, `PH_L_Hand`, `PH_R_Hand`, `IK_L_Hand`, `IK_R_Hand` (`EXTRA_ARM_HELPER_BONES`).
- **Realocação e patch no `.yft`:** `extract_avatar_arm_hand_targets`, `relocate_blender_armature_bones` e `patch_yft_skeleton` ajustam as juntas do esqueleto e gravam as matrizes de *bind pose* nos arquivos `.yft`.

### 3.2 Correções Críticas de Rigging e Geometria
1. **Marias-chiquinhas e cabelos laterais (*Twintails*):** ossos com `twin`, `pony` ou `twintail` vinculam-se estritamente a `SKEL_Head`, evitando que o quadril (`SKEL_Pelvis`) puxe o cabelo.
2. **Conversão de T-Pose para A-Pose (-55°):** rotaciona os braços do avatar VRChat para a A-Pose nativa da RAGE Engine antes da transferência de pesos.
3. **Ordem de submeshes Unity (`map_blender_slots_to_unity_submeshes`):** mapeia os slots de material do FBX no Blender seguindo a ordem exata de primeiro triângulo do `Mesh` no Unity para manter sobrescritas `m_Materials` sincronizadas em [`universal_gtav_builder.py`](../scripts/common_tools/universal_gtav_builder.py).
4. **Limite `uint16` de vértices (`split_oversized_material_geometries`):** subdivide malhas acima de `30000` vértices por chunk e define `lod_dist_high = 9998.0`.
5. **Quadris, Saia & Acessórios ([`universal_gtav_builder.py`](../scripts/common_tools/universal_gtav_builder.py) + [`universal_atlas_builder.py`](../scripts/common_tools/universal_atlas_builder.py)):** redistribui automaticamente pesos do quadril entre `SKEL_Pelvis`, `SKEL_L_Thigh` e `SKEL_R_Thigh` (`<= 4` influências/vértice), alinha adereços acoplados por ossos/raízes e mapeia cada material no atlas `.ytd` único.

- **Modelo de LOD baixo**: malhas pesadas (a partir de 4 000 triângulos) também recebem um modelo `low` decimado (3% dos triângulos, de 1 500 a 12 000) com os mesmos slots de material, pesos de skin e camadas de UV do modelo alto, como os peds originais. Uma malha com shape keys recebe um aviso e fica sem modelo `low`. `VRC2GTAV_NO_LOD=1` pula tudo. Medido no jogo: a engine continua desenhando o modelo alto dos nossos peds até cerca de 70 m, então ainda não houve ganho de GPU.

### 3.3 Correntes sem ossos próprios, troca de cabelo, Unity Cloth e malhas com pose

- **Correntes que ficam fora do limite de ossos:** uma mecha usa os ossos da mecha mantida mais parecida, mas só quando começa ao alcance dela (o comprimento dela, no mínimo 10 cm). Correntes, cintos e joias nunca pegam carona no cabelo; seguem o osso pai. Uma tira solta no braço que cai com a gravidade é alinhada ao braço, para apontar para baixo quando o braço abaixa.
- **Troca de cabelo:** um penteado oculto ao carregar divide os ossos com o visível. Quando o menu o mostra, o `GTAVPhysBones.asi` o simula com os próprios ossos de repouso e a própria física.
- **`Cloth` do Unity:** componentes ativos são exportados do bake NDMF e simulados pelo `GTAVVToon.asi` no ped do jogador.
- **Malhas que a camada FX move com ossos extras** (um leque que abre e fecha): o Unity grava cada pose como blendshape e aplica o estado inicial.
- **Peças guardadas como arquivo de malha do Unity** (um topete separado, uma gargantilha): renderizadores com pele cuja malha é um `.asset` são importados nos ossos do avatar. Arquivos de malha comprimidos são avisados e ficam de fora.
- **Arquivos em outra unidade** (um FBX de cabelo cem vezes menor): quando a cena amplia a armadura inteira pelo mesmo fator, isso é mantido; só ossos isolados fora de proporção são tratados como defeito.

Cloth e malhas com pose exigem a exportação pelo Unity com o runtime do animator e o bake NDMF; um avatar entregue em ZIP não tem nenhum dos dois.


### 3.4 Opções de runtime do PhysBones (`GTAVPhysBones.ini` `[General]`)

O exportador grava este arquivo ao lado do `GTAVPhysBones.asi`; uma chave que não existe usa o padrão.

| Chave | Padrão | Significado |
| :--- | :--- | :--- |
| `enabled` | `1` | `0` desliga o plugin |
| `target_ped_model` | `player_zero` (o exportador grava `all`) | Só aparece no log ao iniciar; cada cadeia vale para o ped do próprio `model` |
| `velocity_scale` | `1.0` | Acima de `1.0` soma impulso extra do movimento do próprio ped; `1.0` ou menos não soma nada |
| `max_delta_time` | `0.05` | Maior passo de física em segundos (um frame mais longo é cortado nele) |
| `collisions` | `1` | `0` desliga o empurrão do VRCPhysBoneCollider |
| `disable_idle_mouth_open` | `0` | `1` trava a abertura ociosa da mandíbula de todos os peds; fala e cutscenes continuam destravadas |
| `far_sim_distance_mid` / `far_sim_distance_far` | `30` / `70` | Um ped a essa distância (em metros) da câmera simula a cada 2º / 4º frame e reaplica o último resultado (cerca de 75% menos simulações a 70 m ou mais). O jogador nunca é reduzido. `0` desliga um degrau; os dois em `0` simulam todo ped em todo frame |
| `debug_gizmos` | `0` | Desenha colisores e cadeias em colisão (`F9` alterna) |
| `debug_trace` | `0` | Grava o `GTAVPhysBonesTrace.csv`, uma linha por cadeia e por tick |

---

## 4. Sistema de Lip Sync (Sincronia Labial de Anime)

Para que as personagens movimentem a boca em cutscenes, diálogos e ligações telefônicas, todos os construtores derivam os pesos do osso `FACIAL_jaw` diretamente do *shape key* `vrc.v_aa` da malha facial (`Body`), escalados por `--mouth-open-strength` (`DEFAULT_MOUTH_OPEN_STRENGTH = 0.70` em [`eye_blink_helper.py`](../scripts/common_tools/eye_blink_helper.py) e na interface do Unity):

```mermaid
flowchart TD
    FaceMesh["Malha Facial (Body)"] --> ShapeKey["1. Ler deslocamento do shape key vrc.v_aa (abs(delta_z))"]
    ShapeKey --> JawFormula["2. Peso jaw = min(0.70, max(0.0, (abs(delta_z) / 0.0075) * 0.70))"]
    JawFormula --> HeadSplit["3. Peso SKEL_Head complementar (1.0 - peso_jaw)"]
    HeadSplit --> PreBMesh["4. Criar Vertex Groups FACIAL_jaw e SKEL_Head ANTES do BMesh"]
    PreBMesh --> CleanAlpha["5. Limpar decals/materiais auxiliares via BMesh preservando pesos"]
    CleanAlpha --> ActiveJoin["6. Manter Body ativo no join e compilar .ydd via Sollumz"]
```

### Fórmula de Decaimento Vertical
$$\text{peso}_{\text{jaw}} = \min\left(0.70, \max\left(0.0, \frac{|\Delta z|}{0.0075} \times 0.70\right)\right)$$
$$\text{peso}_{\text{head}} = 1.0 - \text{peso}_{\text{jaw}}$$

- **Por que limitar o padrão em `0.70`?** As animações faciais do GTA V foram calibradas para mandíbulas humanas realistas; usar `0.70` como padrão (ajustável de `0.00` a `1.00` no Unity ou via `--mouth-open-strength`) entrega abertura labial natural e expressiva em rostos de anime.

---

## 5. Texturas, `.ytd` de Mip Único, Decals de Sangue e `GTAVVToon.asi`

### 5.1 Padrão 2K de Textura Única (`--mips 1`), Mapas Embutidos e Decals
- [`universal_atlas_builder.py`](../scripts/common_tools/universal_atlas_builder.py) compila texturas **DXT5 (BC3)** em **2048×2048** por padrão (`--atlas-size` `512/1024/2048/4096/8192`) dentro de dicionários `.ytd` externos com **textura única e `--mips 1`** (`rage textures build --mips 1`), evitando que o *texture streamer* do GTA V reduza a nitidez dos personagens quando vários avatares dividem a mesma cena ou cutscene.
- Mapas normal/bump e especular permanecem salvos para os materiais embutidos do `.ydd` (usando helpers DX9 DDS válidos `A8R8G8B8` em `blender_hair_helper.py` quando neutros, mantendo o índice `0` do `.ytd` externo livre para `DiffuseSampler`). Materiais transparentes de óculos/lentes preservam o canal alpha (`preserve_alpha=True`).
- O shader base utiliza `ped.sps` junto a [`scripts/common_tools/ped_damage_helper.py`](../scripts/common_tools/ped_damage_helper.py), gerando projeção cilíndrica `UVMap 1` (`TexCoord1`) em 6 zonas e cores de vértice padrão (`Color 1 = #FF8000FF`, `Color 2 = #00000000`) para decals de sangue/ferimentos (`--blood-decals` ativo por padrão; `--no-blood-decals` muda para `ped_default.sps`), além de `enforce_ped_rpf7_poly_budget` para não exceder `16 MiB` (`0xFFFFFF`).
- **Avisos de orçamento de polígonos e tamanho da atlas:** `report_ped_poly_budget` imprime avisos traduzidos quando o ped unido passa do orçamento (`310.000` com decals de sangue, `420.000` sem; malhas de dupla face contam em dobro), quando passa do dobro e quando ainda passa depois do corte automático (a proteção de exportação do `.ydd` decima todas as malhas mais uma vez). Se o `.ydd` exportado ainda passar de `16 MiB`, o build para com um erro pedindo para diminuir os polígonos no Unity. A atlas sobe automaticamente (até `8192`) para que cada material com textura mantenha um bloco de `1024 px`. `8192` também pode ser escolhido direto para texturas mais nítidas: gasta mais memória e, se o `.ytd` não couber em `16 MiB`, a textura é reduzida à metade (`4096`). Construir um avatar em `8192` chegou a cerca de `9 GB` de RAM, então os slots em paralelo ficam limitados ao que cabe na memória livre.

### 5.2 Ordem JOAAT
A RAGE Engine resolve texturas no `.ytd` pelo hash Jenkins One-at-a-Time (**JOAAT**). Gerar `.ytd`s externos de textura única seguindo exatamente o layout *streamed* original garante ligação confiável em `DiffuseSampler`.

### 5.3 Motor Shader D3D11 lilToon em Tempo Real (`GTAVVToon.asi` — `scripts/vtoon_asi/`)
Para substituir a iluminação PBR dura e o filtro borrado de pele do GTA V por sombreamento cel estilo lilToon, [`scripts/vtoon_asi/`](../scripts/vtoon_asi/gtav_vtoon.cpp) + [`scripts/common_tools/vtoon_profile_helper.py`](../scripts/common_tools/vtoon_profile_helper.py) operam em tempo real no Direct3D 11:
1. **Marca d'água mip0 alinhada `8×4` (ids `1..31`)**: `stamp_vtoon_watermark_block` grava um bloco DXT-safe `8×4` no canto inferior direito (`char_id` `1..31`, personagens da história usam `4..31`; IDs `player_zero=1`, `player_one=2`, `player_two=3`), associado às LUTs por região UV e PNGs de MatCap (`vtoon_profiles/` + `GTAVVToon.ini`) gerados direto dos arquivos `.mat` do lilToon.
2. **Hooks D3D11, `DeviceContext1` e Proteção de Overlays**: `vtoon_detour.hpp` e `gtav_vtoon.cpp` interceptam `D3D11CreateDevice*`, `ID3D11Device`, `ID3D11DeviceContext` imediato/diferido, `ID3D11DeviceContext1`, `IDXGISwapChain` e o callback Present do `ScriptHookV` (preservando overlays e habilitando **hot-reload via `F10`** do `GTAVVToon.ini`).
3. **Shaders HLSL Embutidos (`vtoon_shaders_hlsl.hpp`)**:
   - `kVToonPedGBufferHlsl` (incluindo variantes MSAA `SV_Coverage` A2C) grava `targetAoEm.w = 1.0` para ignorar o pass `PS_pedSkinPassNG` de pele borrada do GTA V e escreve metadados VToon em `SV_Target4`.
   - `kVToonDeferredOverlayHlsl` (padrão e por amostra MSAA) aplica Half-Lambert de duas bordas, terminador SSS quente, *rim light*, MatCap em cabelo/roupas e a sombra em cascata do sol do GTA suavizada por personagem (`vtoon_csm_soft_hlsl.hpp`, `vtoon_probe.hpp`).
   - **Cobertura das features do lilToon**: sombras 1ª/2ª/3ª com máscaras de AO e de força, Rim Light, Rim Shade, Backlight, MatCap / MatCap 2nd, Reflection com máscaras de feature por pixel e o Normal Map 2nd repetido (`vtoon_bump2nd.py`, amostrado no passe de G-buffer) — um módulo por feature (`vtoon_<feature>.py` / `vtoon_<feature>_hlsl.hpp`); a lista completa e todas as chaves do `GTAVVToon.ini` estão no [Guia do VToon](VTOON.pt-BR.md).
   - `kVToonForwardAlphaHlsl` sobrescreve o pass `ped_alpha.sps` em franjas semitransparentes e lentes de óculos para manter cílios e olhos visíveis.
   - **Outline do lilToon (`vtoon_overlay_hlsl.hpp`) e casco invertido opcional**: slots cujo material usa um shader lilToon `*_o` levam `outline_color` / `outline_width` no `GTAVVToon.ini`; o overlay marca os pixels vizinhos de uma superfície mais distante (razão de profundidade reversed-Z `outline_depth`, padrão `0.04`) e os sombreia com a cor do outline como o lilToon (sem matcap, rim ou especular). Com `outline_distance=1` a thread do ScriptHookV grava `GET_FINAL_RENDERED_CAM_FOV` / `GET_FINAL_RENDERED_CAM_NEAR_CLIP` a cada frame e a largura vira `_OutlineWidth` cm na distância do pixel × `outline_scale` (limitada a `2 × outline_px`, linhas abaixo de um pixel misturadas pela cobertura); sem a lente conhecida volta para `outline_px` em 1080p. O casco opcional (`outline_hull_layer.py`, opção de slot `outline_hull`) adiciona geometria de faces traseiras empurrada por `_OutlineWidth × 0.01 m × outline_hull`, escalada por vértice pelo canal vermelho da `_OutlineWidthMask` (e pela cor de vértice quando `_OutlineVertexR2Width = 1`).
   - **Autoteste com prints no jogo e HUD de debug**: `vtoon_autotest_run.ps1` inicia o modo história com `GTAVVToon_autotest.ini`, enquadra cada protagonista (rosto/corpo à noite, no sol e no fim de tarde) e copia os PNGs para `VRCAvatar2GTAV_Work/autotest_results/<data_hora>`; `debug_hud=1` (ou `F11` no jogo) mostra as chaves de teste ativas do VToon.
4. **Checagem SHA-256 na Implantação**: `repack_and_deploy_everything.py` valida por SHA-256 que os `.asi` copiados na pasta do GTA V correspondem exatamente às versões compiladas/empacotadas.

---

## 6. Estratégia de Deploy, Restore-Vanilla Seletivo e NPCs Universais

1. **Avatar Completo no `uppr` + Dummies (`_deploy_tools/head_000_r.ydd`, `p_eyes_dummy.ydd`)**: [`scripts/common_tools/apply_characters.py`](../scripts/common_tools/apply_characters.py) preenche os slots `uppr`, oculta demais partes humanas com o dummy de 629 bytes e substitui 119 slots de props dos protagonistas (e props `*_p` de NPCs) após backup automático.
2. **Restauração Seletiva ao Original ([`restore_vanilla_helper.py`](../scripts/common_tools/restore_vanilla_helper.py))**: Ao rodar `--restore-peds player_zero` (ou `--restore-all`, ou clicar nos botões *Restaurar GTA V Original* no Unity), o script extrai dos RPFs originais da Rockstar **apenas** os arquivos do ped solicitado para o staging existente — mantendo intactos os demais protagonistas/NPCs modificados — e limpa apenas suas entradas em `GTAVPhysBones.ini`, `GTAVVToon.ini` e `configs/npc_registry.json`.
3. **Pipeline Universal de NPCs e Cutscenes ([`npc_registry_helper.py`](../scripts/common_tools/npc_registry_helper.py), [`universal_gtav_builder.py`](../scripts/common_tools/universal_gtav_builder.py)):** detecta `streamed` (`ig_*`, `cs_*`, `patchday*`) vs `componentpeds` (`peds.rpf`), remapeia mandíbula nativa (`FB_Jaw_000` / `FACIAL_C_Jaw` / `FACIAL_jaw`), casa sufixos `.001` vs `" 1"`, preserva `.ymt` e registra tudo em `configs/npc_registry.json` + `npcs/<ped_name>/`.

---

### 6.1 O que o deploy lê do `staging/`, a guarda dos protagonistas e o backup

- **O deploy instala o que o `staging/` contém.** O `x64v.rpf` que chega em `mods/` é remontado de `staging/x64v_extracted`, e os protagonistas só vivem em `staging/streamedpeds_players_extracted` (mais as outras pastas `*_extracted` de NPCs e DLC). A base é o arquivo vanilla extraído pelo First-Run, não o `mods/x64v.rpf` instalado agora.
- **Apagar o `staging/` e fazer build de NPC desfaz os mods dos protagonistas.** Num jogo limpo isso não faz mal: o First-Run extrai tudo dos arquivos vanilla e o primeiro deploy cria o `mods/x64v.rpf`. Num jogo que já tem mods, a falta do `streamedpeds_players_extracted` traria de volta o `player_zero` / `player_one` / `player_two` do vanilla.
- **Guarda dos protagonistas.** Todo comando que instala no jogo (builder, restauração, gerenciador, `repack_and_deploy_everything.py`) confere primeiro, antes de gravar qualquer coisa, que o `mods/x64v.rpf` ainda não existe ou que as pastas de staging dos três protagonistas estão lá; senão ele para com uma explicação. Vale para todo deploy, até para um NPC que mora só no `x64e`, e por isso uma execução recusada nunca deixa o registro ou os `.ini` pela metade. Nunca bloqueia um jogo limpo com o First-Run concluído; depois de uma extração interrompida ela pede para rodar o First-Run de novo, e o First-Run conserta. `--force-setup` (o First-Run) refaz o `staging/` a partir dos arquivos vanilla de propósito e pula a guarda: aí o backup é a sua proteção (com `--no-backup` o estado anterior se perde). **Não** rode o First-Run para consertar uma recusa: ele extrai do arquivo vanilla. Extraia do instalado e rode o deploy de novo:
  1. `rage extract -o staging/x64v_extracted <GTA V>/mods/x64v.rpf`
  2. `rage extract -o staging/streamedpeds_players_extracted staging/x64v_extracted/models/cdimages/streamedpeds_players.rpf`
- **Restaurar ao vanilla** instala os arquivos no jogo primeiro e só remove as entradas de `.ini` e do registro depois que deu certo; se um ped falhar no meio, os arquivos principais do staging dos peds já restaurados voltam como estavam (extrações de props e DLC não são desfeitas).
- **Backup (ligado por padrão).** Cada arquivo que o deploy vai sobrescrever (`x64v.rpf`, `x64e.rpf`, `dlc.rpf` de DLC) é copiado antes para `backups/deploy_<data>_<hora>/`, com o SHA-256 em `manifest.json`. Arquivo que não mudou desde o backup mais recente não é copiado de novo, e de cada arquivo ficam as 3 cópias mais novas e a primeira cópia, que é o seu mod de antes de a ferramenta mexer (`VRC2GTAV_BACKUP_KEEP` muda o 3); as cópias antigas saem uma a uma e o conjunto que fica sem nenhuma cópia é removido. Só os arquivos `.rpf` são cobertos, não os `.asi` / `.ini` que o deploy sincroniza. Precisa de espaço livre do tamanho do arquivo mais 1 GiB (quando o jogo, o `staging/` e o `backups/` estão no mesmo disco, também o espaço do arquivo novo e da cópia temporária); senão a execução para e avisa antes de mudar qualquer coisa. Assim que o build sabe quais arquivos vai sobrescrever (depois das extrações, antes de gravar o registro ou qualquer `.ini`) ele faz o backup deles, então uma recusa por falta de espaço ainda vem antes da primeira gravação. Num lote (vários peds) o processo pai confere o espaço e faz todos os backups primeiro, e os slots não os repetem. A checagem do início é feita uma vez, para o pior caso: os arquivos que esta ferramenta instala (os do cfg, o `x64v`, as DLCs e os arquivos dos NPCs registrados) que mudaram desde o último backup; add-ons de outros autores em `mods/` nunca entram na conta. As extrações que ainda faltam fazer no staging (do tamanho do arquivo de onde cada uma sai) entram também. `x64e` + `x64v` + `x64g` juntos passam de 6 GB.
- **Sem backup.** `--no-backup` (`universal_gtav_builder.py`, `build_universal_avatar.py`, `run_mod_manager.py`, `repack_and_deploy_everything.py`) ou a caixa **Sem backup** no painel do Unity (*Opções Avançadas*) pula a cópia e o custo de tempo e disco. A guarda continua ligada de qualquer jeito. `VRC2GTAV_NO_BACKUP=1` faz o mesmo para todos os processos filhos.
- A guarda vigia os protagonistas dentro do `x64v.rpf`. As DLCs (`mppatchesng`, `patchday3ng`, `patchday4ng`) não têm guarda: se você apagar o staging delas, o First-Run as recria da DLC vanilla; mantenha-as (ou extraia da DLC instalada) quando limpar o `staging/`. O backup é a rede de segurança ali.
- Dica: a barra de progresso do builder só aparece quando a saída não passa por pipe e `VRC2GTAV_LOG_FILE` aponta para um arquivo de log.

## 7. Empacotamento RPF7, Orçamento Secundário e Prevenção do `ERR_GEN_ZLIB_2`

[`scripts/common_tools/repack_and_deploy_everything.py`](../scripts/common_tools/repack_and_deploy_everything.py) empacota `mppatches.rpf`, `mppatchesng_dlc.rpf`, `streamedpeds_players.rpf`, `streamedpedprops.rpf`, `x64v_modded.rpf`, `x64e.rpf`, `x64g.rpf`, `patchday3ng` e `patchday4ng` usando `--keys` somente leitura (sem alterar `GTA5.exe`) e garantindo:
1. **Flag `b'OPEN'` (Offset 12)** após verificar `b'7FPR'`.
2. **Zeramento de `f_size` na TOC** em binários não comprimidos aninhados (impedindo **`ERR_GEN_ZLIB_2`**).
3. **Limites de 16 MiB (`0xFFFFFF`) e 4.00 GiB ([`ped_damage_helper.py`](../scripts/common_tools/ped_damage_helper.py)):** `enforce_ped_rpf7_poly_budget`, `validate_rpf7_resource_file`, `enforce_ytd_rpf7_size_budget`, `assert_directory_rpf7_resources_valid` e auditoria `inspect_rpf7_archive_limits`.
4. **Orçamento Secundário (`ensure_x64v_streamed_budget` e `--secondary-atlas-size`)**: Mantém o slot primário `uppr_000` sempre em qualidade total e só reduz as duplicatas `uppr_diff_001+` se o arquivo não couber (`0` = automático, 1024 px; ou `512` / `1024` / `2048`). Os arquivos grandes são gravados pelo empacotador em fluxo, que guarda cada arquivo idêntico uma só vez (o protagonista leva a mesma malha e o mesmo atlas em todas as roupas), então nada é reduzido a não ser que o arquivo ainda passe de cerca de 2,6 GiB; o tamanho escolhido vale apenas nesse caso.

---

## 8. Como Executar (Plugin Unity UI, First-Run, CLI e Testes)

### 8.1 Plugin Exportador no Unity Editor (`Tools > VRCAvatar2GTAV > Export Avatar to GTA V`)
Importe [`VRCAvatar2GTAV.unitypackage`](../VRCAvatar2GTAV.unitypackage) no seu projeto Unity ou instale pela CLI:
```bash
python unity_plugin/install_unity_plugin.py --unity-project "/caminho/ProjetoUnity"
# Para recompilar VRCAvatar2GTAV.unitypackage após alterações no repositório:
python unity_plugin/build_unitypackage.py
```
Principais recursos dos 15 scripts C# (`unity_plugin/Assets/VRCAvatar2GTAV/Editor/`):
- **Modo Compartilhado vs. 4ª Opção Independente por Protagonista (`PerProtagonistSlots`)**: Use um único perfil ou habilite a 4ª opção de abas independentes para **Michael**, **Franklin** e **Trevor** — permitindo tanto construir os 3 juntos quanto trocar **apenas um protagonista** mantendo os outros dois intactos em `mods/` e nos `.ini`s (GameObject da cena, `.prefab`, `.unity`, `.zip`, `.unitypackage`, overrides de textura, blendshapes/PhysBones, `.anim` facial, abertura da boca padrão `0.70` + botão `"0.70"`, força de piscar), salvando `configs/active_multi_slots.json` para execução sequencial com empacotamento único (`--slots-json`).
- **Painel de Texturas & Estimador RPF7 (`Vrc2GtavTexturesPanel`)**: Atlas Primário (`512`, `1024`, `2048`, `4096`, `8192`), Mapa Normal (`Auto`, `Off (64 px)`, `256`, `512`, `1024`), Roupas Secundárias (`Auto (1024 px)`, `512`, `1024`, `2048`), sobrescritas globais (`*`) ou por material (`_MainTex`) e cálculo em tempo real do tamanho no `x64v.rpf`.
- **Toolchain Embutido, Barra de Progresso Proporcional & Status Runtime (`Vrc2GtavConfigDiscovery`, `Vrc2GtavProcessRunner`)**: Prioriza `Assets/VRCAvatar2GTAV/Toolchain` e redireciona os arquivos de trabalho para `<RaizDoProjeto>/VRCAvatar2GTAV_Work/`. Interpreta marcadores `[PROGRESS pct=...]` (`CultureInfo.InvariantCulture`) para atualizar a barra proporcionalmente entre `1–3` slots (`0–82%` dos builds + `82–100%` do empacotamento RPF7) com rótulos limpos de etapa sem travar em linhas intermediárias como `[VToon]` ou `INFO:`. Mostra pílulas de status de `dinput8.dll`, `PhysBones.asi`, `VToon.asi`, `ScriptHookV.dll` e `OpenIV.asi`/RageOpenV, alterna `Auto` / `Windows Native` / `WSL`, traz console redimensionável e botões **Restaurar Original** (`Michael`, `Franklin`, `Trevor`, `Todos`).

### 8.2 First-Run, Ingestão de `.zip`/Unity e Download do Blender 4.0.2
```bash
python scripts/common_tools/setup_first_run.py --avatar-zip "/caminho/Shinano_ver1.02.zip" --download-blender --verbose
# Ou via projeto Unity existente:
python run_mod_manager.py --setup --unity-project "/caminho/ProjetoUnity" --download-blender --download-rage
# Ou converter e instalar qualquer NPC / pedestre direto de .zip / .unitypackage:
python run_mod_manager.py --npc ig_lamardavis --avatar-zip "/caminho/Karin.zip"
```

### 8.3 Orquestrador Interativo e CLI
No Windows, abra [`RUN_MANAGER.bat`](../RUN_MANAGER.bat) (ou [`EXECUTAR_GERENCIADOR.bat`](../EXECUTAR_GERENCIADOR.bat)), ou execute no terminal:

```bash
# Construtor universal Modular Avatar (10 opções/página + Next):
python scripts/common_tools/build_universal_avatar.py --avatar-zip "/caminho/Shinano_ver1.02.zip" --interactive --verbose

# Build multi-slot sequencial com manifesto JSON:
python scripts/common_tools/universal_gtav_builder.py --slots-json "configs/active_multi_slots.json" --secondary-atlas-size 2048

# Build avulso definindo resolução, abertura da boca (padrão 0.70) e .anim facial:
python scripts/common_tools/universal_gtav_builder.py --source "/caminho/Avatar.prefab" --target-ped player_one --atlas-size 2048 --mouth-open-strength 0.70 --face-anim "/caminho/Face.anim"

# Restauração seletiva ao padrão original do GTA V:
python scripts/common_tools/universal_gtav_builder.py --restore-peds player_zero
python scripts/common_tools/universal_gtav_builder.py --restore-all

# Menu interativo e builds de protagonistas:
python run_mod_manager.py
python run_mod_manager.py --character all
python run_mod_manager.py --character michael --lang pt
python run_mod_manager.py --character franklin --avatar player_two_trevor --save-assignment
python run_mod_manager.py --character michael --hair "/caminho/CustomHair.prefab" --save-hair

# NPCs customizados e pedestres de rua (ou opção [11] do menu):
python run_mod_manager.py --npc ig_lamardavis --avatar-zip "/caminho/Avatar.zip"
python scripts/common_tools/build_universal_avatar.py --avatar-zip "/caminho/Avatar.zip" --target-ped cs_lamardavis --deploy-npc
python run_mod_manager.py --all-npcs

# Apenas repacotar / implantar ou diagnosticar ambiente:
python run_mod_manager.py --deploy-only
python run_mod_manager.py --check-env
```

#### Flags do builder (`scripts/common_tools/universal_gtav_builder.py`)

O exportador do Unity roda exatamente essas flags; abra a **Prévia do Comando Gerado** para copiar o comando das configurações atuais. O `--help` mostra esta lista.

| Flag | O que faz |
| --- | --- |
| `--source PATH` | `.zip` / `.unitypackage` / `.prefab` / `.unity` / pasta |
| `--avatar-name NAME` | GameObject raiz do avatar dentro de uma cena `.unity` (ou de um prefab com vários avatares) |
| `--target-ped PEDS` | `player_zero`, `player_one`, `player_two`, qualquer NPC (`ig_lamardavis`) ou lista com vírgulas |
| `--target-character NAME` | Apelido `michael` / `franklin` / `trevor` resolvido pelo `vrc2gtav.cfg` |
| `--slots-json FILE` | Vários slots ped→avatar numa execução |
| `--no-deploy / --no-repack` | Só construir / instalar sem reempacotar o RPF7 |
| `--no-backup` | Não copiar os arquivos do jogo para `backups/` antes de o deploy sobrescrevê-los (ligado por padrão, ver 6.1) |
| `--atlas-only / --skip-atlas` | Só o atlas de texturas / reaproveitar o último atlas |
| `--force-reextract` | Extrair de novo o `.zip` / `.unitypackage` |
| `--atlas-size N / --normal-size N / --secondary-atlas-size N` | Tamanhos de atlas (padrão `2048`; normal `0` = padrão, `≤64` = plano) |
| `--texture-overrides FILE / --texture-override MAT=TEX` | Trocar texturas de materiais (mapa JSON / par repetível) |
| `--import-face-blendshapes / --import-body-blendshapes` | Pesos de rosto / corpo da cena (corpo inclui MA ShapeChanger, BlendshapeSync e o estado inicial do FX do VRChat); `--no-…` desliga |
| `--blendshapes-source / --physbones-source` | `auto` / `unity` / `cfg` |
| `--blendshapes-cfg FILE / --physbones-cfg FILE` | Preset `.cfg` usado com a fonte `cfg` |
| `--face-anim FILE` | `.anim` de rosto que substitui a expressão da cena |
| `--mouth-open-strength X` | Abertura máxima da boca no lip sync (padrão `0.70`) |
| `--eye-blink / --eye-blink-strength X` | Piscar natural pelo `GTAVPhysBones.asi` (`--no-eye-blink` desliga) |
| `--force-blink` | Exceção: mantém o piscar procedural ligado mesmo quando o animator do avatar (FaceEmo) desliga o piscar. Por padrão o avatar decide, como no VRChat |
| `--physbones-marshmallow` | PhysBones de seios estilo marshmallow (`--no-…` desliga; sem a opção, é detectado na cena) |
| `--blood-decals` | Decals de sangue e ferimentos (padrão ligado, `--no-blood-decals`) |
| `--outline-hull X` | Contorno inverted hull do lilToon (`0` = desligado, `1` = largura do lilToon; soma polígonos) |
| `--vtoon-char-id N` | Slot de personagem do `GTAVVToon.asi` (padrão: escolhido por ped) |
| `--restore-peds PEDS / --restore-all` | Restaurar peds para o original da Rockstar |
| `--lang auto|en|ja|pt` | Idioma das mensagens |

### 8.4 Suíte de Validação Automatizada
O arquivo [`scripts/common_tools/test_mod_suite.py`](../scripts/common_tools/test_mod_suite.py) valida tanto regras de código-fonte (UI C#, `.unitypackage` e espelhos `Toolchain/`, VToon LUT/watermark/INI, `--mips 1`, Restore Vanilla, nomes `.cfg` + compatibilidade BOOTH e multi-slot) quanto os arquivos compilados em `mods/`:

```bash
# Modo completo (18 suítes; requer First-Run, build e deploy):
python scripts/common_tools/test_mod_suite.py --lang pt

# Modo apenas código-fonte (15 suítes; roda em clone limpo antes do First-Run):
python scripts/common_tools/test_mod_suite.py --source-only --lang pt
```

- **Política de Release Blocker & SemVer ([`.github/workflows/ci-release.yml`](../.github/workflows/ci-release.yml))**:
  - Qualquer falha que impeça construir ou implantar no GTA V (imports ausentes/globais indefinidos detectados via AST/`symtable`, quebra de configs na atualização do plugin ou falhas nas suítes de deploy/RPF) é um **release blocker absoluto**, bloqueando a release independentemente da contagem de commits.
  - Em alterações 3D/shaders/PhysBones antes de publicar releases, execute também a validação visual local (**Blender + RAGE**), mantendo os prints apenas localmente em `renders/`/artefatos (**nunca suba imagens de print para o GitHub**); qualquer defeito visual de rigging, shader ou PhysBones também é **release blocker**.
  - Releases SemVer padrão do `.unitypackage` saem a cada **3 commits** em `unity-ui`, porém correções de bloqueios de implantação no GTA V (`hotfix:` / `[release-blocker]` / `Release-Blocker: true` ou `release_blocker` no dispatch manual) disparam uma release imediata sem aguardar 3 commits.

---

## 9. Referência Técnica Manual (Passo a Passo)

```bash
# 1. Gerar atlas 2K de mip único (.dds e .ytd via pipeline universal)
python scripts/common_tools/universal_atlas_builder.py --target-character michael --atlas-only
python scripts/common_tools/universal_atlas_builder.py --target-character franklin --atlas-only
python scripts/common_tools/universal_atlas_builder.py --target-character trevor --atlas-only

# 2. Compilar modelos 3D no Blender + Sollumz (sem re-gerar atlas)
python scripts/common_tools/universal_gtav_builder.py --target-character michael --skip-atlas --no-deploy
python scripts/common_tools/universal_gtav_builder.py --target-character franklin --skip-atlas --no-deploy
python scripts/common_tools/universal_gtav_builder.py --target-character trevor --skip-atlas --no-deploy

# 3. Aplicar nos diretórios de staging (individual, com --avatar opcional, ou todos)
python scripts/common_tools/apply_characters.py --character player_zero
python scripts/common_tools/apply_characters.py --character franklin --avatar player_two_trevor
python scripts/common_tools/apply_characters.py --character all

# 4. Empacotar RPFs (OPEN + correção de TOC + sync ASI/VToon/PhysBones) e instalar na pasta mods/
python scripts/common_tools/repack_and_deploy_everything.py
```

---

## 10. Créditos dos Assets e Ferramentas

Este repositório contém **apenas scripts de automação em Python, código C# do plugin Unity, fontes/ferramentas ASI em C++, inicializadores, documentação e malhas dummy vazias**. Todos os modelos 3D, roupas, cabelos, texturas de olhos e predefinições de expressão pertencem aos seus respectivos criadores e **não estão incluídos aqui**; adquira cada item diretamente nas lojas oficiais no BOOTH:

### 10.1 Avatares Base, Roupas, Cabelos e Acessórios

> **Nota de Compatibilidade:** Os assets listados abaixo são apenas as **configurações testadas dos avatares de referência** usadas no desenvolvimento e validação do projeto. A intenção é **funcionar com qualquer avatar**, sem exigir esses assets específicos.

| Categoria | Nome do Asset | Criador / Loja | Personagem | Link Oficial |
| :--- | :--- | :--- | :--- | :--- |
| **Avatar Base & Roupa Casual** | オリジナル3Dモデル「しなの」 (*Shinano*) | ポンデロニウム研究所 (`ponderogen`) | Michael, Franklin | [BOOTH](https://ponderogen.booth.pm/items/6106863) / [Loja](https://ponderogen.booth.pm/) |
| **Avatar Base & Vestido Maid** | オリジナル3Dモデル『ミルティナ』 (*Milltina*) | DOLOS art (`dolosart`) | Trevor | [BOOTH](https://dolosart.booth.pm/items/6538026) / [Loja](https://dolosart.booth.pm/) |
| **Vestido, Sapatos & Acessórios** | 【15アバター対応】エターナル・リユニオン【MA対応】 (*Eternal Reunion* + *Pocket Watch*) | VAGRANT (`Vagrant Brand`) | Michael | [BOOTH](https://vagrant.booth.pm/items/5634313) / [Loja](https://vagrant.booth.pm/) |
| **Cabelo, Orelhas, Presilhas & Halo (Opcional)** | ねこタイドボブヘア (*Neko Tied Bob hair*) | Li-ne (`Li-ne_Shop`) | Michael *(usa cabelo padrão Shinano se ausente)* | [BOOTH](https://li-ne.booth.pm/items/7977491) / [Loja](https://li-ne.booth.pm/) |
| **Textura de Olhos (Shinano, Opcional)** | `[eye17アバター対応]MoonButterfly eye & Rurune Make` | ha-oa | Michael, Franklin *(usa `Shinano_face.png` se ausente)* | [BOOTH](https://ha-oa.booth.pm/items/8483652) / [Loja](https://ha-oa.booth.pm/) |
| **Textura de Olhos (Milltina, Opcional)** | お魚が泳ぐ あわあわ水光 Eye Texture【10Color】【23Avatar】 (`Milltina_AWEyes`) | NAGIMA (`nagikawamart`) | Trevor *(usa `Milltina_Face.png` se ausente)* | [BOOTH](https://nagikawamart.booth.pm/items/6837271) / [Loja](https://nagikawamart.booth.pm/) |

### 10.2 Ferramentas, Shaders e Utilitários Utilizados

| Ferramenta / Projeto | Autor / Mantenedor | Uso no Pipeline | Link Oficial |
| :--- | :--- | :--- | :--- |
| **lilToon** (v2.4.1) | `lilxyzw` | Referência de camadas, máscaras e shader para atlas 2K & `GTAVVToon.asi` | [GitHub](https://github.com/lilxyzw/lilToon) / [Docs](https://lilxyzw.github.io/lilToon/) |
| **FaceEmo** (v1.7.0) | `suzuryg` | Autoria e exportação dos `.anim` faciais (`ShinanoDefAdultNewv5.anim`, `Miltina_close eyes_Base_adult.anim`) | [GitHub](https://github.com/suzuryg/face-emo) / [Docs](https://suzuryg.github.io/face-emo/) |
| **Modular Avatar** (v1.18.7) | `bd_` (Nadena) | Montagem não destrutiva de roupas e cabelos no Unity (`waifuv4`) | [GitHub](https://github.com/bdunderscore/modular-avatar) / [Site](https://modular-avatar.nadena.dev/) |
| **Blender** (4.0.2) | Blender Foundation | Rigging, transferência de pesos, blendshapes e renders | [Site Oficial](https://www.blender.org/) |
| **Sollumz** (v2.9.0) | `Skylumz`, `Colton`, `alexguirre` | Add-on do Blender para importação/exportação `.ydd` / `.yft` / XML | [GitHub](https://github.com/Sollumz/Sollumz) / [Docs](https://docs.sollumz.org/) |
| **rage-cli** (`rage` 0.31.1) | `VIRUXE` | Extração/empacotamento `.rpf`, compilação `.ytd` (`--mips 1`) e renders RAGE | [GitHub](https://github.com/VIRUXE/rage-cli) |
| **RageOpenV** | `Chiheb-Bacha` | Plugin `.asi` para carregar RPFs em `mods/` no GTA V | [GitHub](https://github.com/Chiheb-Bacha/RageOpenV) |
| **ScriptHookV** | `Alexander Blade` | Integração Present/hotkey e nativos para `GTAVVToon.asi` e `GTAVPhysBones.asi` | [Site](https://www.dev-c.com/gtav/scripthookv/) |
| **Ultimate ASI Loader** | `ThirteenAG` | Proxy DLL (`dinput8.dll`) para carregamento de mods `.asi` | [GitHub](https://github.com/ThirteenAG/Ultimate-ASI-Loader) |
