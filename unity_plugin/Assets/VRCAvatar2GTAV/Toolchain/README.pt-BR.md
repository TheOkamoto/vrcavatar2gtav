<div align="center">

# `vrcavatar2gtav`

**Pipeline automatizado via Plugin do Unity Editor e CLI para converter avatares Unity/FBX do VRChat em protagonistas, NPCs de história/cutscene e pedestres do GTA V Legacy — com shader `GTAVVToon.asi` em tempo real e física `GTAVPhysBones.asi`**

[![Licença: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Jogo: GTA V Legacy](https://img.shields.io/badge/Game-GTA%20V%20Legacy-2ea44f.svg)](docs/DEPLOYMENT_GUIDE.pt-BR.md)
[![Unity Plugin: VRCAvatar2GTAV](https://img.shields.io/badge/Unity%20Plugin-Tools%20%E2%86%92%20VRCAvatar2GTAV-5865F2.svg)](docs/DEPLOYMENT_GUIDE.pt-BR.md)
[![Blender: 4.0.2 + Sollumz v2.9.0](https://img.shields.io/badge/Blender-4.0.2%20%2B%20Sollumz%20v2.9.0-orange.svg)](https://docs.sollumz.org/)
[![rage--cli: 0.31.1](https://img.shields.io/badge/rage--cli-0.31.1-blue.svg)](https://github.com/VIRUXE/rage-cli)
[![i18n: EN | JA | PT](https://img.shields.io/badge/i18n-EN%20%7C%20JA%20%7C%20PT-lightgrey.svg)](docs/DEPLOYMENT_GUIDE.pt-BR.md)

[English](README.md) · **Português (BR)** · [日本語](README.ja.md)

📖 **[Guia Técnico e de Implantação Completo (`docs/DEPLOYMENT_GUIDE.pt-BR.md`)](docs/DEPLOYMENT_GUIDE.pt-BR.md)** · 🖼️ **[Guia da Interface no Unity (`docs/UNITY_UI_GUIDE.pt-BR.md`)](docs/UNITY_UI_GUIDE.pt-BR.md)**

</div>

---

> [!IMPORTANT]
> **Aviso de Direitos Autorais e Redistribuição de Assets**
>
> Este repositório **não** contém modelos de avatar/roupa da BOOTH, pacotes do Unity nem binários proprietários da Rockstar Games / GTA V. Todos os arquivos `.fbx`, `.unity`, `.ydd`, `.ytd`, `.yft`, `.ymt`, `.rpf`, diretórios locais de NPC (`npcs/`) e arquivos de configuração local (`vrc2gtav.cfg`, `configs/npc_registry.json`, `configs/active_multi_slots.json`) ficam bloqueados no [`.gitignore`](.gitignore) (e fora do [`VRCAvatar2GTAV.unitypackage`](VRCAvatar2GTAV.unitypackage)).
>
> O usuário deve fornecer seus próprios assets legalmente adquiridos na BOOTH e sua instalação legal do **GTA V Legacy**, utilizando o **Plugin do Unity Editor** (`Tools > VRCAvatar2GTAV > Export Avatar to GTA V`) ou o assistente interativo **First-Run** para validar caminhos e configurar o ambiente.

---

## Visão Geral

O `vrcavatar2gtav` automatiza a conversão de avatares anime **VRChat (Unity / FBX)** em personagens jogáveis para o **GTA V Legacy**, substituindo **Michael De Santa (`player_zero`)**, **Franklin Clinton (`player_one`)** e **Trevor Philips (`player_two`)**, bem como qualquer **NPC de história/cutscene ou pedestre de rua do GTA V** (`ig_*`, `cs_*`, `a_f_*`, `a_m_*`, etc., direto de GameObjects da cena, `.prefab`, `.unity`, `.zip` ou `.unitypackage`).

Além da automação completa via **Blender 4.0.2**, **Sollumz v2.9.0** e **`rage-cli` 0.31.1**, este repositório traz um **Exportador nativo dentro do Unity Editor** ([`VRCAvatar2GTAV.unitypackage`](VRCAvatar2GTAV.unitypackage)) com perfis em abas por protagonista, shader D3D11 lilToon em tempo real (**`GTAVVToon.asi`**), **VRChat PhysBones multi-ped (`GTAVPhysBones.asi`)**, trava de mip único em `2048px` nos `.ytd`s, **Restauração Seletiva ao Original (Restore Vanilla)** e controle de orçamento RPF7 abaixo de `4.00 GiB`.

### Vídeos de Exemplo

<div align="center">

<table>
  <tr>
    <td align="center">
      <a href="https://youtube.com/shorts/xoaqZa0GhC8?is=Y_0Z3Nd31neOgCFI">
        <img src="https://img.youtube.com/vi/xoaqZa0GhC8/maxresdefault.jpg" width="400" alt="しなのちゃん殴られちゃった (YouTube Shorts)">
      </a>
      <br>
      <sub><b>しなのちゃん殴られちゃった</b></sub>
      <br>
      <a href="https://youtube.com/shorts/xoaqZa0GhC8?is=Y_0Z3Nd31neOgCFI">
        <img src="https://img.shields.io/badge/YouTube_Shorts-Assistir_Exemplo_1-FF0000?style=for-the-badge&logo=youtube&logoColor=white" alt="Assistir Exemplo 1 no YouTube Shorts">
      </a>
    </td>
    <td align="center">
      <a href="https://youtube.com/shorts/Clo0A7oHYhA">
        <img src="https://img.youtube.com/vi/Clo0A7oHYhA/maxresdefault.jpg" width="400" alt="無敵しなのちゃんだ！！ (YouTube Shorts)">
      </a>
      <br>
      <sub><b>無敵しなのちゃんだ！！</b></sub>
      <br>
      <a href="https://youtube.com/shorts/Clo0A7oHYhA">
        <img src="https://img.shields.io/badge/YouTube_Shorts-Assistir_Exemplo_2-FF0000?style=for-the-badge&logo=youtube&logoColor=white" alt="Assistir Exemplo 2 no YouTube Shorts">
      </a>
    </td>
  </tr>
</table>

</div>

### Fotos de Exemplo

<div align="center">

<table>
  <tr>
    <td align="center">
      <a href="docs/images/example_manuka_lottie_gtav.jpg">
        <img src="docs/images/example_manuka_lottie_gtav.jpg" width="400" alt="Manuka estilo Lottie no GTA V (captura no jogo)">
      </a>
      <br>
      <sub><b>Manuka (estilo Lottie) — No Jogo (`GTAVVToon.asi` + `GTAVPhysBones.asi`)</b></sub>
    </td>
    <td align="center">
      <a href="docs/images/example_mafuyu_gtav.jpg">
        <img src="docs/images/example_mafuyu_gtav.jpg" width="400" alt="Mafuyu no GTA V (captura no jogo)">
      </a>
      <br>
      <sub><b>Mafuyu — No Jogo (`GTAVVToon.asi` + `GTAVPhysBones.asi`)</b></sub>
    </td>
  </tr>
</table>

</div>

### Principais Recursos

- **Plugin Exportador no Unity Editor (`VRCAvatar2GTAV.unitypackage`)**: Abra `Tools > VRCAvatar2GTAV > Export Avatar to GTA V` direto no Unity ([`unity_plugin/Assets/VRCAvatar2GTAV/Editor/`](unity_plugin/Assets/VRCAvatar2GTAV/Editor/)). Suporta **Modo Compartilhado** e a 4ª opção **Avatar Independente por Protagonista (`PerProtagonistSlots`)** (`configs/active_multi_slots.json` + `--slots-json`) para configurar cada slot ou trocar apenas um protagonista mantendo os outros dois modificados intactos, arrastar e soltar GameObjects da cena, `.prefab`, `.unitypackage` ou `.zip`, sobrescrita de `_MainTex` por material, seletor de resolução do atlas (`512`–`4096`), normal (`Auto`/`Off`/`256`–`1024`) e roupas secundárias (`Auto <3.7 GiB` / `512` / `1024` / `2048`) com estimativa de RPF7 ao vivo, barra de progresso proporcional multi-slot (`0–82%` por slot + `82–100%` empacotamento via `[PROGRESS pct=...]`), slider de **Abertura da Boca (`0.70` padrão + botão de reset)** e força de piscar, `.anim` facial opcional (`--face-anim`), pílulas de status runtime do GTA V (`dinput8.dll`, `PhysBones.asi`, `VToon.asi`, `ScriptHookV.dll`, `OpenIV.asi` / RageOpenV), seletor **Auto / Windows Native / WSL**, console redimensionável e botões de **Restaurar Original (Restore Vanilla)**.
- **Shader lilToon D3D11 em Tempo Real (`GTAVVToon.asi`)**: [`scripts/vtoon_asi/`](scripts/vtoon_asi/gtav_vtoon.cpp) e [`scripts/common_tools/vtoon_profile_helper.py`](scripts/common_tools/vtoon_profile_helper.py) extraem parâmetros `.mat` do lilToon (inclusive herança `m_Parent`), LUTs por região UV, MatCaps assados e marcas d'água mip0 alinhadas em bloco `8×4` (`char_id` `1..31`: protagonistas `1..3`, personagens da história `4..31`) em `GTAVVToon.ini` + `vtoon_profiles/`. Interceptam `D3D11CreateDevice*`, `ID3D11Device`, `ID3D11DeviceContext` imediato/diferido, `ID3D11DeviceContext1` e callbacks seguros para overlays via `ScriptHookV`, aplicando *cel shading* Half-Lambert de dupla borda, terminador SSS quente, luz de contorno (*rim light*), alpha forward para fios finos e lentes transparentes (`kVToonForwardAlphaHlsl`), bypass do pass borrado de pele do GTA V, hot-reload na tecla **`F10`** e checagem SHA-256 na implantação dos ASIs. Também cobre as sombras 1ª/2ª/3ª do lilToon com máscaras de AO e de força, Rim Light, Rim Shade, Backlight, MatCap / MatCap 2nd, Reflection, máscaras de feature por pixel, o Normal Map 2nd repetido e a sombra do sol do GTA suavizada — lista completa e chaves do `GTAVVToon.ini` no **[Guia do VToon (`docs/VTOON.pt-BR.md`)](docs/VTOON.pt-BR.md)**.
- **Outline do lilToon e Orçamento de Polígonos do GTA V**: O overlay diferido desenha o outline do lilToon (`_OutlineColor` / `_OutlineWidth` dos materiais com shader de outline `*_o`) em espaço de tela. Com `outline_distance=1` (padrão) a largura é a do próprio lilToon em metros, convertida com o FOV / near clip da câmera renderizada a cada frame, então afina com a distância e esmaece abaixo de um pixel (`outline`, `outline_scale`, `outline_px`, `outline_depth` em `[Global]` do `GTAVVToon.ini`). Um casco invertido opcional de geometria real (checkbox em Advanced settings do exportador do Unity, com aviso dos riscos; `--outline-hull 1` no CLI ou `outline_hull` por slot em `configs/active_multi_slots.json`; `0` = desligado por padrão, `1` = largura do lilToon) respeita a `_OutlineWidthMask`, ficando fora dos olhos, e conta no orçamento de polígonos. O exportador avisa (caixa de triângulos na janela do Unity + log do build, `en`/`ja`/`pt`) quando o avatar passa do orçamento de ped do GTA V de cerca de `310.000` triângulos (`420.000` sem decals de sangue; cada `.ydd` precisa ficar abaixo de `16 MiB`), reduz automaticamente e para com um erro claro se mesmo assim não couber. O VRChat não tem limite de triângulos (acima de `70.000` já é *Very Poor*).
- **`.ytd`s de Textura Única Travados em `--mips 1` (`2048px`) & Orçamento RPF7**: O [`scripts/common_tools/universal_atlas_builder.py`](scripts/common_tools/universal_atlas_builder.py) gera dicionários `.ytd` externos com textura única e `--mips 1`, impedindo quedas de qualidade por *texture streaming* quando múltiplos peds customizados estão na mesma cena/cutscene, usa mapas neutros `A8R8G8B8` válidos para bump/spec embutidos e usa `--secondary-atlas-size` (`auto`, `512`, `1024`, `2048`) como o tamanho dos slots `uppr_diff_001+` apenas se o arquivo não couber: arquivos idênticos são gravados uma vez, então normalmente todas as roupas ficam com a textura cheia.
- **Restauração Seletiva ao Original (`--restore-peds` / `--restore-all`)**: O módulo [`scripts/common_tools/restore_vanilla_helper.py`](scripts/common_tools/restore_vanilla_helper.py) extrai dos RPFs originais da Rockstar apenas os arquivos do ped escolhido sem remover os demais protagonistas/NPCs modificados, além de limpar automaticamente suas seções no `GTAVPhysBones.ini`, `GTAVVToon.ini` e `configs/npc_registry.json`.
- **Motor Nativo Modular Avatar (NDMF) & Ordem de Submeshes**: [`scripts/common_tools/modular_avatar_helper.py`](scripts/common_tools/modular_avatar_helper.py), [`scripts/common_tools/blendshape_helper.py`](scripts/common_tools/blendshape_helper.py) e [`scripts/common_tools/build_universal_avatar.py`](scripts/common_tools/build_universal_avatar.py) executam o bake de `ModularAvatarMergeArmature`, `BoneProxy`, `ScaleAdjuster`, `MeshSettings`, `ObjectToggle`/`Activator`, `ReplaceObject`, `ShapeChanger` (`Delete` > `m_threshold` separado de `Set`), `BlendshapeSync` (com `RemapCurve` reavaliado após os pesos base para que prefabs aninhados nunca sejam zerados), remoção automática de faces internas encolhidas por `Shrink_* > 0.5` em `Body_base`/`Body`, sobrescritas `m_Materials`, `VRCPhysBone`s e materiais lilToon, preservam o alpha de lentes/óculos e alinham a ordem de slots do Blender à ordem de submeshes do Unity (`map_blender_slots_to_unity_submeshes`).
- **Estado Inicial do FX do VRChat, Ossos Enxertados pela Hierarquia da Cena & Meshes Compartilhados**: [`scripts/common_tools/fx_default_layer.py`](scripts/common_tools/fx_default_layer.py) avalia a camada FX do avatar (FX do descritor + FX dos `MergeAnimator` do Modular Avatar, padrões dos Expression/MA Parameters, transições de entrada/Any State, radiais por Motion Time, blend trees, Write Defaults e pesos das camadas) e grava os blendshapes que o VRChat mostra ao carregar; um radial como `Breast size` com padrão `0` vence o valor da cena. As curvas só valem para objetos no caminho exato animado (inclusive caminhos relativos do MA). Ossos enxertados de FBX de cabelo/acessório seguem a hierarquia da cena do Unity (um FBX de cabelo arrastado para baixo de `Head` fica na cabeça, não na pélvis), e renderers que reaproveitam o mesh FBX de outro renderer ganham uma cópia própria do mesh.
- **Blendshapes Separados (Rosto/Corpo) & Preservação de `.anim` Facial**: Pergunta separadamente por rosto (`--import-face-blendshapes`) e corpo (`--import-body-blendshapes`), aceita `--face-anim` dedicado, preserva *blendshapes* faciais da cena Unity quando o `face_anim` está vazio ou zerado, aplica `--mouth-open-strength` (`0.70` padrão no `FACIAL_jaw`) ou gera `.cfg` completo zerado incluindo vestidos customizados.
- **Assistente First-Run, Ingestão de `.zip`/Unity e Download do Blender 4.0.2**: [`scripts/common_tools/avatar_archive_helper.py`](scripts/common_tools/avatar_archive_helper.py) extrai pacotes com proteção *Zip-Slip*, baixa o Blender `4.0.2` + `Sollumz` (`--download-blender`) e `rage-cli` (`--download-rage`) quando ausentes e exibe **menu paginado de avatares (`10`/página + `Next`/`Prev`)**.
- **Porte Universal de Cabelo, PhysBones & Troca entre Protagonistas**: Suporta cabelos `.prefab`/`PrefabVariant`/`.fbx` com divisão por bandas Z, `VRCPhysBone`s (`79` cadeias padrão + cadeias por NPC, modo `Advanced` `integrationType == 1` relativo ao pai, desembrulho de fios inferiores/laços, remoção dupla de órfãos/soltos na extração Unity e após o corte de `ShapeChanger`/`Shrink_*` no Blender, priorização `<= 128` ossos mantendo **cabelos/orelhas (`97–100`), seios (`94`) e saias (`90`)** no topo acima de caudas/casacos/fitas, `--physbones-marshmallow` opcional) e troca livre de slots (`[7]`, `--avatar`).
- **Ossos de torção do braço e materiais FakeShadow**: os ossos de torção do braço e do antebraço passam o peso para os ossos de rotação de braço do próprio GTA, então a pele torce junto com o pulso em vez de dobrar. Materiais `FakeShadow` do lilToon / Poiyomi só escurecem o rosto pelo stencil no VRChat, por isso não são desenhados como superfície sólida.
- **Emissão que pisca e rola**: `_EmissionBlink` e `_EmissionMap_ScrollRotate` do lilToon (1ª e 2ª emissão, com a máscara de mistura) animam no jogo pelo `GTAVVToon.asi`, em vez de virarem um brilho parado.
- **Pipeline Universal de NPCs e Pedestres do GTA V**: [`scripts/common_tools/npc_registry_helper.py`](scripts/common_tools/npc_registry_helper.py) e [`scripts/common_tools/universal_gtav_builder.py`](scripts/common_tools/universal_gtav_builder.py) convertem qualquer avatar direto para qualquer NPC de história/cutscene (`ig_*`, `cs_*`) ou pedestre (`a_f_*`, `a_m_*`) via `--npc` / `--all-npcs` / `--target-ped`, com mapeamento de mandíbula (`FB_Jaw_000` / `FACIAL_C_Jaw` / `FACIAL_jaw`), casamento `.001` vs `" 1"`, limpeza de props `*_p`/`p_*.ydd` e rastreio de até **32 peds simultâneos (`kMaxTrackedPeds = 32`)** no `GTAVPhysBones.asi`.
- **Decals de Sangue (`ped.sps` + `UVMap 1` 6 Zonas) & Piscar Natural dos Olhos**: [`scripts/common_tools/ped_damage_helper.py`](scripts/common_tools/ped_damage_helper.py) (`--blood-decals` padrão / `--no-blood-decals`) e [`scripts/common_tools/eye_blink_helper.py`](scripts/common_tools/eye_blink_helper.py) (`--eye-blink` `auto` / `--eye-blink-strength` / `--no-eye-blink`).
  - **Quem pisca segue o avatar, como no VRChat**: quando o animator dele (FaceEmo ou o menu FX) anima o piscar ou o desliga de propósito, o animator decide e o piscar procedural fica desligado; um avatar cujo animator não mexe no piscar usa o piscar do Avatar Descriptor. `--force-blink` é a exceção: mantém o piscar procedural ligado independentemente do animator.
- **Ponto de vista em primeira pessoa (`GTAVView.ini`)**: o `ViewPosition` do Avatar Descriptor é levado para o osso da cabeça do ped; na primeira pessoa do jogo a câmera fica nos olhos do avatar (acompanha a cabeça ao vivo), com o *near clip* elevado para não desenhar o cabelo e o rosto ao redor dos olhos.
- **Logs `--verbose`, Suporte Trilíngue (`en`/`ja`/`pt`) e Testes Automatizados**: [`scripts/common_tools/error_handler_helper.py`](scripts/common_tools/error_handler_helper.py) grava logs detalhados em `logs/`; [`scripts/common_tools/test_mod_suite.py`](scripts/common_tools/test_mod_suite.py) valida **15** suítes de código-fonte (`--source-only`) e **18** suítes completas pós-deploy.

---

## Novidades da 2.0

- **Expression Menu do VRChat dentro do GTA V.** O menu do avatar (toggles, roupas, emotes, sliders) aparece como uma roda radial para Michael, Franklin e Trevor. Abra com **`F7`**, o botão lateral do mouse (**`MOUSE4`**) ou **`L1` + `D-pad para baixo`** no controle. A roda e o tom da tela seguem a cor do personagem (Michael azul, Franklin verde, Trevor laranja) e o **`F8`** liga ou desliga o slow-motion. Todas as teclas ficam em `GTAVAnimatorControls.json`; veja o **[manual do Expression Menu](docs/EXPRESSION_MENU_MANUAL.pt-BR.txt)** e o **[guia de controles](docs/ANIMATOR_CONTROLS_GUIDE.pt-BR.md)**.
- **Personagens da história principal.** 24 personagens (Lamar, Amanda, Tracey, Jimmy, Lester, Dave Norton, ...) podem receber um avatar pela lista **`Personagens da história principal`** da janela do Unity. Os modelos do jogo (`ig_*`) e da cutscene (`cs_*`) são trocados. Eles mantêm os acessórios em laço do avatar (asas, argolas, halos), mas não têm menu.
- **Até 31 personagens modificados ao mesmo tempo** no shader (ids `1..31`).
- **Janela do Unity:** escolher um arquivo de scene abre uma janela para escolher o avatar dentro dela, e a build é bloqueada com uma mensagem clara quando falta NDMF ou Modular Avatar no projeto.
- **Mudança que quebra compatibilidade:** avatares gerados na 1.x precisam ser gerados de novo com o pacote 2.0.

---

## Protagonistas e Avatares

Qualquer avatar humanoide do VRChat / BOOTH (ex.: *Shinano*, *Miltina*, *Airi*, *Manuka*, *Chocolat*) pode ser atribuído livremente aos slots `michael` (`player_zero`), `franklin` (`player_one`) e `trevor` (`player_two`) — ou a qualquer NPC/pedestre — pelo Plugin do Unity Editor ou pela CLI universal:

| Slot | Protagonista | Perfil / Avatar Padrão (`avatar` ID) | Visual de Referência | Pasta de Staging |
| :--- | :--- | :--- | :--- | :--- |
| `player_zero` | **Michael De Santa** | **Shinano** (`player_zero_michael`) | *Eternal Reunion* (Vestido Gótico + Relógio de Bolso + cabelo customizado Unity ou padrão opcional) | `player_zero/` |
| `player_one` | **Franklin Clinton** | **Shinano** (`player_one_franklin`) | *Casual / Uniform* (Saia Vermelha + Cabelo Padrão Recolorido, ou cabelo customizado Unity opcional) | `player_one/` |
| `player_two` | **Trevor Philips** | **Miltina** (`player_two_trevor`) | *Classic Maid* (Vestido Preto e Branco, Avental, Maria-Chiquinha + cabelo customizado Unity opcional) | `player_two/` |

---

## Pré-requisitos

- **O avatar precisa usar VRC PhysBones. Dynamic Bone não é suportado:** o VRChat descontinuou esse asset, e um avatar que ainda tenha um componente `DynamicBone` é recusado pela janela do exportador e pelo builder. Converta antes em `VRChat SDK > Utilities > Convert DynamicBones To PhysBones`.
- **NDMF (`nadena.dev.ndmf`) e Modular Avatar (`nadena.dev.modular-avatar`) instalados no projeto Unity** (VRChat Creator Companion / pasta `Packages`, ou soltos em `Assets/`): necessários para gerar a partir de uma scene, de um prefab ou de uma pasta de projeto. O exportador bloqueia a build com uma mensagem que diz qual pacote falta. Avatares que vêm dentro de um `.zip` / `.unitypackage` / outro arquivo compactado não precisam de nenhum dos dois.
- **Grand Theft Auto V** instalado localmente, em uma versão testada (veja [Versões do jogo compatíveis](#versões-do-jogo-compatíveis) abaixo): **Legacy `1.0.3889.0`** ou **Enhanced `1.0.1158.16`**
- **BattlEye desligado no modo história:** o GTA V Legacy inicia com o BattlEye, que impede os plugins `.asi` (e portanto a `mods/`) de carregar: o jogo mostra os personagens originais ou não abre. Desligue nas configurações do GTA V no Rockstar Games Launcher, ou ponha `-nobattleye` nas opções de inicialização da Steam / Epic (ou uma linha no `commandline.txt` da pasta do jogo). O GTA Online exige ligá-lo de novo, e nunca entre nele com mods instalados. O exportador avisa quando não consegue confirmar.
- **[Ultimate ASI Loader](https://github.com/ThirteenAG/Ultimate-ASI-Loader)** (`dinput8.dll`) + **[RageOpenV](https://github.com/Chiheb-Bacha/RageOpenV)** (ou `OpenIV.asi`) na pasta do GTA V para carregar a pasta `mods/`
- **[ScriptHookV](https://www.dev-c.com/gtav/scripthookv/)** (`ScriptHookV.dll`, recomendado para hooks de frame/tecla `F10` do `GTAVVToon.asi` e rastreamento de peds no `GTAVPhysBones.asi`)
- **[Blender 4.0.2](https://www.blender.org/)** com **[Sollumz v2.9.0](https://github.com/Sollumz/Sollumz)** *(baixado automaticamente via `--download-blender` ou botão Setup no Unity)*
- **`rage-cli` `0.31.1`** ([GitHub](https://github.com/VIRUXE/rage-cli)) para empacotamento RPF7 *(baixado automaticamente via `--download-rage` ou UI do Unity)*
- Ambiente **Python 3.10+** com [`requirements.txt`](requirements.txt) (`numpy`, `Pillow`) — serve o do python.org ou o da Microsoft Store (Python 3.x ou o Python Install Manager); o plugin do Unity acha a instalação da Store sozinho e instala o `requirements.txt` pelo botão Download & Setup
- *(Opcional, para fluxo visual no Unity)* **Unity Editor 2022.3+** (projeto VRChat Creator Companion com pasta `Assets/`)
- Seus **arquivos de avatar e roupas da BOOTH** legalmente adquiridos

### Versões do jogo compatíveis

A versão é a do executável do jogo (clique com o botão direito no arquivo, *Propriedades*, *Detalhes*, *Versão do arquivo*).

| Edição | Executável | Versão do jogo | ScriptHookV | Pipeline |
|---|---|---|---|---|
| **GTA V Legacy** | `GTA5.exe` | **1.0.3889.0** | `3889.0` | este README (DirectX 11) |
| **GTA V Enhanced** | `GTA5_Enhanced.exe` | **1.0.1158.16** | `1158.13` | a pasta `enhanced/` (DirectX 12) |

Estas são as únicas versões em que o projeto foi construído e testado. Os plugins se prendem ao executável do jogo, então uma atualização do jogo pode mudar o que eles interceptam: teste de novo antes de confiar em um mod depois de uma atualização, e espere que o mod pare de funcionar, ou que o jogo feche, numa versão que não está nesta lista.

---

## Início Rápido

### Opção A — Plugin do Unity Editor (Recomendado para projetos Unity / VCC)

1. Dê um duplo clique em [`VRCAvatar2GTAV.unitypackage`](VRCAvatar2GTAV.unitypackage) para importar no seu projeto Unity (ou execute o instalador não destrutivo via CLI):
   ```bash
   python unity_plugin/install_unity_plugin.py --unity-project "/caminho/MeuProjetoUnity"
   ```
2. No Unity, acesse **`Tools > VRCAvatar2GTAV > Export Avatar to GTA V`**.
3. Escolha o modo **Compartilhado** ou ative **Abas por Protagonista** (`Michael`, `Franklin`, `Trevor`), arraste seus avatares da cena, `.prefab`, `.zip` ou `.unitypackage`, ajuste resolução / abertura da boca (`0.70` padrão) / piscar, confira as pílulas de runtime do GTA V (use **Baixar e Configurar** se faltar Blender/rage-cli) e clique em **Iniciar Exportação**.

### Opção B — CLI e Menu Interativo no Terminal

1. **Clone o repositório e instale as dependências Python (`numpy`, `Pillow`)**
   ```bash
   git clone https://github.com/TheOkamoto/vrcavatar2gtav.git
   cd vrcavatar2gtav
   pip install -r requirements.txt
   ```

2. **Valide o repositório limpo** *(opcional)*
   ```bash
   python scripts/common_tools/test_mod_suite.py --source-only
   ```

3. **Execute o First-Run** — abra [`EXECUTAR_GERENCIADOR.bat`](EXECUTAR_GERENCIADOR.bat) (ou [`RUN_MANAGER.bat`](RUN_MANAGER.bat)) no Windows, ou via CLI:
   ```bash
   python run_mod_manager.py --setup
   ```
   Para apenas auditar o ambiente sem alterar arquivos:
   ```bash
   python scripts/common_tools/setup_first_run.py --check-only
   ```

4. **Construa e implante todos os protagonistas**
   ```bash
   python run_mod_manager.py --character all
   ```

### Usando o Expression Menu no jogo

1. Na janela do Unity deixe marcado **`Exportar Camadas do Animator, Expressions Menu e Parâmetros`** e exporte o protagonista.
2. No GTA V aperte **`F7`** (ou **`MOUSE4`**, ou **`L1` + `D-pad para baixo`**). Aponte o mouse (ou o analógico direito) para um setor, **clique esquerdo** (ou **`R2`**) para confirmar, **clique direito** (ou **`Círculo`/`B`**) para voltar, **`ESC`** para fechar.
3. **`F8`** liga ou desliga o slow-motion com a roda aberta. **`F10`** recarrega o `GTAVAnimatorControls.json` depois que você o edita. O manual completo é [`docs/EXPRESSION_MENU_MANUAL.pt-BR.txt`](docs/EXPRESSION_MENU_MANUAL.pt-BR.txt).

---

---

## Configuração e Comportamento de Fallback

- **Configuração Externa (`vrc2gtav.cfg`) & Toolchain Embutido**: Copie [`vrc2gtav.cfg.example`](vrc2gtav.cfg.example) para `vrc2gtav.cfg` (ou gere via `--setup` / UI do Unity). Quando instalado via `.unitypackage`, o `Vrc2GtavConfigDiscovery` usa prioritariamente `Assets/VRCAvatar2GTAV/Toolchain` e redireciona os arquivos de trabalho para `<RaizDoProjeto>/VRCAvatar2GTAV_Work`.
- **Escalas Corporais (`1.0` + Leitor de `.unity`)**: Proporções assumem `[1.0, 1.0, 1.0]` por padrão e leem escalas customizadas da hierarquia `Transform` quando uma cena `.unity` é fornecida.
- **Blendshapes (`Unity` e `configs/*_blendshapes.cfg`), MA Shape/Sync & `.cfg` por Cena/Arquivo**: Resolvidos via [`scripts/common_tools/blendshape_helper.py`](scripts/common_tools/blendshape_helper.py) (`blendshapes_source = auto | unity | cfg`). No fluxo automático para qualquer avatar BOOTH, os `.cfg`s exportados usam o **nome da cena `.unity`** (ou o nome do `.zip`/`.unitypackage` na CLI) com comentários `#` iniciais informando data/hora, projeto, cena (se aplicável) e `.fbx`. Caso `--face-anim` não seja informado ou o `.anim` esteja zerado, os *blendshapes* faciais configurados na cena Unity ou `.cfg` são preservados. `MA ShapeChanger` (`Delete` vs `Set`) e `MA BlendshapeSync` (`RemapCurve`) são reaplicados após os pesos base, enquanto chaves manuais `Shrink_* > 0.5` em `Body_base`/`Body` removem triângulos internos antes do orçamento de polígonos RPF7.
- **PhysBones (`Unity` e `configs/*_physbones.cfg`)**: [`scripts/common_tools/physbone_helper.py`](scripts/common_tools/physbone_helper.py) importa `VRCPhysBone`s ativos (`PrefabInstance`, desembrulho de fios inferiores/laços, exclusão de cadeias órfãs/soltas na cena e poda final pós-corte no Blender) dentro do teto `<= 128` ossos customizados / `<= 255` totais (`--physbones-marshmallow` habilita opcionalmente) e prioriza via `PHYSBONE_PRIORITY_TIERS` mantendo **cabelos/orelhas (`97–100`), seios (`94`) e saias (`90`)** no topo acima de caudas (`82`), casacos (`68`) e fitas/babados.
- **Cabelo Customizado Universal e Fallbacks**:
  - **Qualquer Avatar VRChat / BOOTH**: Suporta `custom_hair = auto | default | none | <caminho .prefab ou .fbx>` (`[8]` / `--hair`, `--hair-mat`, `--hair-tex`, `--hair-scale`, `--hair-offset`) via [`scripts/common_tools/unity_hair_helper.py`](scripts/common_tools/unity_hair_helper.py) e [`scripts/common_tools/blender_hair_helper.py`](scripts/common_tools/blender_hair_helper.py), mantendo compatibilidade genérica com cabelos originais e animações padrão do avatar quando o opcional é omitido.
- **Idioma Automático**: Detecta o idioma do sistema (`en`, `ja`, `pt`) automaticamente ou via `--lang en|ja|pt`.

---

## Compilar a partir do código-fonte

Nada disto é necessário para usar uma release. O mod de cada avatar não é compilado: ele é gerado no seu PC a partir dos seus próprios arquivos (veja Início Rápido).

**Pacote do Unity** (Windows, Linux ou WSL, Python 3.10+). O último comando grava `VRCAvatar2GTAV.unitypackage` na raiz do repositório:

```bash
git clone https://github.com/TheOkamoto/vrcavatar2gtav.git
cd vrcavatar2gtav
pip install -r requirements.txt
python scripts/common_tools/test_mod_suite.py --source-only
python unity_plugin/build_unitypackage.py --verify
```

**Plugins nativos** (`GTAVVToon.asi`, `GTAVPhysBones.asi`). Cópias já compiladas estão em `player_zero/5_rpf_package/`; compile só se mudar o C++. Instale o **Visual Studio 2022 Build Tools** com a carga *Desenvolvimento para desktop com C++* e rode os scripts **pelo WSL**: eles chamam o MSVC por `/mnt/c` e `cmd.exe`.

```bash
python3 scripts/vtoon_asi/build_vtoon_asi.py --no-deploy
python3 scripts/physbones_asi/build_physbones_asi.py --game-dir /tmp/no-game
```

Os dois gravam o `.asi` em `player_zero/5_rpf_package/`; rode `build_unitypackage.py` depois para distribuí-lo. Sem `--no-deploy` / `--game-dir` eles também copiam para a pasta do GTA V, então feche o jogo antes.

---

## Comandos da CLI e Testes

No terminal, o build mantém uma barra de progresso na última linha, como no `apt`. Saída redirecionada (janela da Unity, arquivos de log) não muda; use `VRC2GTAV_NO_PROGRESS_BAR=1` para desligar a barra.

| Comando | Finalidade |
| :--- | :--- |
| `EXECUTAR_GERENCIADOR.bat` / `RUN_MANAGER.bat` | Menu interativo no Windows para First-Run, build e deploy |
| `python unity_plugin/install_unity_plugin.py --unity-project "/caminho/Projeto"` | Instala de forma não destrutiva `Assets/VRCAvatar2GTAV/` no projeto Unity (removendo lixo de versões antigas) |
| `python unity_plugin/build_unitypackage.py` | Prepara `Assets/VRCAvatar2GTAV/Toolchain/` e recompila o `VRCAvatar2GTAV.unitypackage` |
| `python run_mod_manager.py --setup` | Assistente interativo de First-Run e geração de `vrc2gtav.cfg` |
| `python run_mod_manager.py --setup --avatar-zip "/caminho/Shinano.zip" --download-blender --verbose` | Extrai `.zip`/`.unitypackage`, baixa Blender `4.0.2` + Sollumz, pagina avatares (`10`/página), gera `.cfg` e salva log em `logs/` |
| `python scripts/common_tools/build_universal_avatar.py --avatar-zip "/caminho/Avatar.zip" --interactive --verbose` | Construtor universal Modular Avatar para qualquer avatar BOOTH (seletor paginado e logs detalhados) |
| `python scripts/common_tools/universal_gtav_builder.py --slots-json "configs/active_multi_slots.json"` | Constrói múltiplos protagonistas em sequência (`PerProtagonistSlots`) com empacotamento RPF7 único (`--secondary-atlas-size`, `--atlas-size`, `--mouth-open-strength`, `--face-anim`) |
| `python scripts/common_tools/universal_gtav_builder.py --target-character michael --atlas-only` | Gera apenas o atlas 2K (`--mips 1`) e `.ytd` de um protagonista via pipeline universal (use `--skip-atlas --no-deploy` para compilar só o `.ydd`) |
| `python scripts/common_tools/universal_gtav_builder.py --restore-peds player_zero` | Restaura seletivamente um protagonista/NPC ao padrão Rockstar (`--restore-all` para todos) sem afetar outros peds modificados |
| `python run_mod_manager.py --check-env` / `setup_first_run.py --check-only` | Valida GTA V, Blender, `rage-cli` e caminhos de assets |
| `python run_mod_manager.py --character {all,michael,franklin,trevor} --lang {en,ja,pt}` | Reconstrói no Blender, exporta YDD/YTD (`--mips 1`), sincroniza ASIs/perfis e implanta em `mods/` |
| `python run_mod_manager.py --character franklin --avatar player_two_trevor` | Atribui qualquer perfil configurado (`player_zero_michael`, `player_one_franklin`, `player_two_trevor`) a qualquer protagonista (`--save-assignment`) |
| `python run_mod_manager.py --character michael --hair "/caminho/Hair.prefab" --save-hair` | Porta cabelo customizado `.prefab` / `PrefabVariant` / `.fbx` (`--hair default` / `none` / `--hair-mat` / `--hair-tex` / `--hair-scale` / `--hair-offset`) |
| `python run_mod_manager.py --export-blendshapes` / `--blendshapes-source cfg` | Exporta blendshapes das cenas `.unity` ou usa `.cfg` portáteis |
| `python run_mod_manager.py --export-physbones` / `--physbones-source cfg` | Importa VRCPhysBones (`--physbones-marshmallow` / `--no-physbones-marshmallow` (padrão: automático, pela cena do Unity), `--overwrite-physbones-from-unity`) |
| `python run_mod_manager.py --character all --blood-decals --eye-blink` | Controla decals de sangue (`--no-blood-decals`), piscar natural (`--eye-blink-strength`, `--no-eye-blink`) e `--mouth-open-strength` (`0.70` padrão) |
| `python run_mod_manager.py --npc ig_lamardavis --avatar-zip "/caminho/Avatar.zip"` | Converte e implanta qualquer NPC (`ig_*`, `cs_*`) ou pedestre (`a_f_*`, `a_m_*`) direto (`--all-npcs` / `--target-ped ... --deploy-npc`) |
| `python run_mod_manager.py --deploy-only` | Reempacota e instala personagens, NPCs registrados e plugins ASI em `mods/` |
| `python scripts/common_tools/test_mod_suite.py --source-only` | Executa todas as **15** suítes de código-fonte/Unity/VToon/MA-Shape/Cross-Avatar/i18n/AST (clone limpo) |
| `python scripts/common_tools/test_mod_suite.py` | Executa todas as **18** suítes completas de ponta a ponta (requer build e deploy concluídos) |

## Problemas Comuns e Perguntas Frequentes

| Pergunta | Resposta |
| :--- | :--- |
| O jogo mostra os personagens originais, ou não abre com os mods. | Desligue o BattlEye no modo história (veja *Pré-requisitos*) e confira se `dinput8.dll` e `RageOpenV.asi` / `OpenIV.asi` estão na pasta do jogo. |
| O Expression Menu não abre. | Confira se o avatar foi exportado com *Exportar Camadas do Animator, Expressions Menu e Parâmetros* marcado, se `ScriptHookV.dll` e `GTAVVToon.asi` estão na pasta do GTA V, se a janela do GTA V está em foco e se o `GTAVAnimatorControls.json` é um JSON válido (aperte `F10` para recarregar). Personagens da história não têm menu. |
| Mudei os controles, mas o combo antigo do controle continua. | Um `GTAVAnimatorControls.json` criado por uma versão antiga mantém os valores (na 1.x o atalho era `Quadrado`/`B` + `R2`). Apague o arquivo e abra o jogo para ter os padrões da 2.0 (`L1` + `D-pad para baixo`), ou edite as chaves à mão. |
| Segurar `L1` / `LB` faz a Roda de Armas do jogo piscar. | Escolha outro combo no `GTAVAnimatorControls.json`, por exemplo `"gamepad_combo_buttons": ["TRIANGLE"]` com `"gamepad_combo_trigger": "R2"`. |
| A build diz que NDMF / Modular Avatar não estão instalados. | Instale os dois no projeto Unity (VRChat Creator Companion, ou soltos em `Assets/`) e gere de novo. Avatares dentro de um `.zip` / `.unitypackage` não precisam de nenhum dos dois. |
| Escolhi um arquivo `.unity` e a build continua bloqueada. | Escolha o avatar dentro da scene na janela que abre. Se você a fechou, clique em **`Escolher avatar desta scene...`**. |
| O exportador recusa o avatar (`DynamicBone`). | Converta com `VRChat SDK > Utilities > Convert DynamicBones To PhysBones`. |
| Quantos personagens posso trocar ao mesmo tempo? | 3 protagonistas mais até 28 personagens da história (ids do shader `1..31`). |
| Onde ficam os logs? | `GTAVVToon.log` na pasta do GTA V (no jogo) e `VRCAvatar2GTAV_Work/logs/` (builds do Unity, botão **Open Logs Folder**). |
| O painel de debug do VToon apareceu. | Ele vem desligado. O `F11` mostra ou esconde no jogo. |

---

---

## Estrutura do Repositório

```text
vrcavatar2gtav/
├── VRCAvatar2GTAV.unitypackage      # Pacote Unity pronto para importar com UI + Toolchain embutido (ignorado no Git / gerado via build_unitypackage.py)
├── unity_plugin/
│   ├── Assets/VRCAvatar2GTAV/
│   │   ├── Editor/                  # 15 scripts C# do Unity Editor (VRCAvatar2GTAV.Editor.asmdef)
│   │   └── Toolchain/               # Espelho empacotado dos scripts e docs limpos
│   ├── build_unitypackage.py        # Gerador autocontido do .unitypackage
│   └── install_unity_plugin.py      # Instalador não destrutivo para projetos Unity
├── configs/                         # Predefinições de blendshapes (*_blendshapes.cfg), PhysBones (*_physbones.cfg), npc_registry.json e active_multi_slots.json (.gitignore)
├── npcs/                            # Workspaces locais e modelos compilados de NPCs e pedestres (.gitignore)
├── docs/
│   ├── DEPLOYMENT_GUIDE.md          # Guia técnico completo (EN)
│   ├── DEPLOYMENT_GUIDE.pt-BR.md    # Arquitetura, Unity UI, VToon, rigging, Sollumz e RPF7 (PT-BR)
│   ├── DEPLOYMENT_GUIDE.ja.md       # Guia técnico completo (JA)
│   ├── UNITY_UI_GUIDE.md / .pt-BR.md / .ja.md # Guias ilustrados da UI no Unity (EN/PT-BR/JA)
│   ├── ANIMATOR_CONTROLS_GUIDE.md / .pt-BR.md / .ja.md # Roda do Expression Menu e referência do `GTAVAnimatorControls.json` (EN/PT-BR/JA)
│   ├── EXPRESSION_MENU_MANUAL.txt / .pt-BR.txt / .ja.txt # Manual em texto simples do Expression Menu (EN/PT-BR/JA)
│   ├── VTOON.md / .pt-BR.md / .ja.md          # Features lilToon do GTAVVToon.asi e referência do GTAVVToon.ini (EN/PT-BR/JA)
│   └── images/                      # Capturas de tela da interface no Unity
├── scripts/
│   ├── common_tools/                # Builders universais, First-Run, .unity/cabelo/blendshapes/PhysBones/VToon/Restore/NPCs, i18n, test_mod_suite.py
│   ├── physbones_asi/               # Plugin ASI de PhysBones VRChat em tempo real (GTAVPhysBones.asi / .ini)
│   └── vtoon_asi/                   # Plugin ASI de shader lilToon D3D11 em tempo real (GTAVVToon.asi / .ini / vtoon_profiles)
├── _deploy_tools/                   # Dummies universais (head_000_r.ydd, p_eyes_dummy.ydd) e helpers de runtime
├── player_zero/                     # Saída intermediária para Michael (player_zero)
├── player_one/                      # Saída intermediária para Franklin (player_one)
├── player_two/                      # Saída intermediária para Trevor (player_two)
├── requirements.txt                 # Dependências Python 3.10+ (numpy, Pillow)
├── run_mod_manager.py               # Orquestrador principal via CLI e menu interativo
├── setup_first_run.py               # Ponto de entrada da configuração inicial (First-Run)
├── RUN_MANAGER.bat                  # Atalho interativo no Windows (EN/JA/PT)
├── EXECUTAR_GERENCIADOR.bat         # Atalho interativo no Windows (PT-BR)
├── vrc2gtav.cfg.example             # Modelo externo de configuração de caminhos
└── LICENSE                          # Licença MIT
```

Para detalhes completos sobre controles da interface no Unity, alinhamento de ossos, síntese de *lip sync* (padrão `0.70`), shader cel D3D11 `GTAVVToon.asi`, `.ytd`s de mip único, Restore Vanilla seletivo e segurança RPF7 de `4.00 GiB`, consulte o **[Guia da Interface no Unity](docs/UNITY_UI_GUIDE.pt-BR.md)**, o **[Guia Técnico e de Implantação](docs/DEPLOYMENT_GUIDE.pt-BR.md)** e o **[Guia do VToon](docs/VTOON.pt-BR.md)**.

---

## Créditos — Assets e Ferramentas

> Todos os avatares e roupas usados nos testes, com criadores e links do BOOTH: [docs/CREDITS_AVATARS.pt-BR.md](docs/CREDITS_AVATARS.pt-BR.md).

Todos os modelos 3D, roupas, cabelos, texturas oculares, pacotes Unity e ferramentas externas pertencem exclusivamente aos seus respectivos autores.

### Avatares 3D, Roupas, Cabelos e Texturas de Olhos (BOOTH)

> **Nota de Compatibilidade:** Os assets e montagens listados abaixo correspondem às **configurações testadas dos avatares** usadas no desenvolvimento e validação do projeto, mas a intenção do pipeline é **funcionar com qualquer avatar** (as indicações de *(Obrigatório)* abaixo valem apenas para reproduzir exatamente essas configurações testadas).

| Protagonista(s) | Categoria | Asset | Autor / Loja | Link BOOTH |
| :--- | :--- | :--- | :--- | :--- |
| Michael, Franklin | Avatar Base e Roupa Casual *(Obrigatório)* | **オリジナル3Dモデル「しなの」 (*Shinano*)** | ポンデロニウム研究所 (`ponderogen`) | [Item #6106863](https://ponderogen.booth.pm/items/6106863) · [Loja](https://ponderogen.booth.pm/) |
| Trevor | Avatar Base e Roupa de Maid *(Obrigatório)* | **オリジナル3Dモデル『ミルティナ』 (*Milltina*)** | DOLOS art (`dolosart`) | [Item #6538026](https://dolosart.booth.pm/items/6538026) · [Loja](https://dolosart.booth.pm/) |
| Michael | Vestido, Sapatos e Acessórios *(Obrigatório para Michael)* | **【15アバター対応】エターナル・リユニオン【MA対応】 (*Eternal Reunion* + *Pocket Watch*)** | VAGRANT (`Vagrant Brand`) | [Item #5634313](https://vagrant.booth.pm/items/5634313) · [Loja](https://vagrant.booth.pm/) |
| Michael | Cabelo, Orelhas, Presilhas e Auréola *(Opcional — fallback para cabelo padrão)* | **ねこタイドボブヘア (*Neko Tied Bob hair*)** | Li-ne (`Li-ne_Shop`) | [Item #7977491](https://li-ne.booth.pm/items/7977491) · [Loja](https://li-ne.booth.pm/) |
| Michael, Franklin | Textura de Olhos *(Opcional)* | **`[eye17アバター対応]MoonButterfly eye & Rurune Make`** | ha-oa | [Item #8483652](https://ha-oa.booth.pm/items/8483652) · [Loja](https://ha-oa.booth.pm/) |
| Trevor | Textura de Olhos *(Opcional)* | **お魚が泳ぐ あわあわ水光 Eye Texture【10Color】【23Avatar】 (`Milltina_AWEyes`)** | NAGIMA (`nagikawamart`) | [Item #6837271](https://nagikawamart.booth.pm/items/6837271) · [Loja](https://nagikawamart.booth.pm/) |

<details>
<summary>Detalhamento de malhas, acessórios e presets FaceEmo por personagem</summary>

- **Michael De Santa (`player_zero`) — Shinano (*Eternal Reunion*)**
  - **Corpo Base**: `Body`, `Body_base` (*Shinano*)
  - **Roupa**: `UN1_Shirt`, `UN1_Skirt`, `UN2_Corset`, `UN2_Stocking`, `UN2_Shoes` (*Eternal Reunion*)
  - **Acessórios**: `UN1_ChestRibbon`, `UN1_Choker`, `UN3_Bag`, `UN3_Glasses`, `UN3_WaistChain`, `Pocket Watch` (*Eternal Reunion*; `UN2_Beret` desativado)
  - **Cabelo *(Opcional)***: `Bangs`, `Top Back`, `Under Side`, `Back`, `Side Bangs`, `Side`, `In Hair`, `Ears`, `Ribbon`, `_Pin.Back`, `_Pin.R`, `_Pin.L2`, `_Halo` (*Neko Tied Bob hair*; retorna ao cabelo padrão da Shinano se omitido)
  - **Olhos e Expressão *(Opcional / Fallback)***: `MoonButterfly eye` e `ShinanoDefAdultNewv5.anim`

- **Franklin Clinton (`player_one`) — Shinano (*Casual / Uniform*)**
  - **Corpo Base**: `Body`, `Body_base` (*Shinano*)
  - **Roupa**: `Cloth_sweater`, `Cloth_skirt`, `Cloth_tights`, `Cloth_boots` (*Shinano*)
  - **Cabelo**: `Hair_back`, `Hair_bang`, `Hair_base`, `Hair_side`, `Other_ear`, `Other_tail` (*Shinano* padrão; aceita `custom_hair` opcional preservando as orelhas)
  - **Olhos e Expressão *(Opcional / Fallback)***: `MoonButterfly eye` e `ShinanoDefAdultNewv5.anim`

- **Trevor Philips (`player_two`) — Miltina (*Classic Maid*)**
  - **Corpo Base**: `Body`, `Milltina_body` (*Milltina*)
  - **Roupa e Acessórios**: `Milltina_cloth_dress`, `Milltina_cloth_apron`, `Milltina_cloth_skirt`, `Milltina_cloth_panties`, `Milltina_cloth_collar`, `Milltina_cloth_hat`, `Milltina_cloth_neck_ribbon`, `Milltina_cloth_wrist_cuffs`, `Milltina_cloth_garterbelt`, `Milltina_cloth_hair_ribbon`, `Milltina_cloth_tail_ribbon`, `Milltina_cloth_tail_slit`, `Milltina_cloth_shoes` (*Milltina*)
  - **Cabelo e Partes de Vaca**: `Milltina_hair_base`, `Milltina_hair_side`, `Milltina_hair_front`, `Milltina_hair_front_side`, `Milltina_hair_twintail`, `Milltina_cow_ears`, `Milltina_cow_horns`, `Milltina_cow_tail` (*Milltina*; aceita substituição opcional por `custom_hair` / `fbx_hair`)
  - **Olhos e Expressão *(Opcional / Fallback)***: `Milltina_AWEyes` e `Miltina_close eyes_Base_adult.anim`

</details>

### Pacotes Unity e Ferramentas GTA V / Blender

| Ferramenta / Pacote | Versão | Autor(es) | Link |
| :--- | :--- | :--- | :--- |
| **lilToon** | `v2.4.1` | `lilxyzw` | [GitHub](https://github.com/lilxyzw/lilToon) · [Site](https://lilxyzw.github.io/lilToon/) |
| **FaceEmo** | `v1.7.0` | `suzuryg` | [GitHub](https://github.com/suzuryg/face-emo) · [Site](https://suzuryg.github.io/face-emo/) |
| **Modular Avatar** | `v1.18.7` | `bd_` (Nadena) | [GitHub](https://github.com/bdunderscore/modular-avatar) · [Site](https://modular-avatar.nadena.dev/) |
| **Blender** | `4.0.2` | Blender Foundation | [Site Oficial](https://www.blender.org/) |
| **Sollumz** | `v2.9.0` | `Skylumz`, `Colton`, `alexguirre` | [GitHub](https://github.com/Sollumz/Sollumz) · [Docs](https://docs.sollumz.org/) |
| **rage-cli** | `0.31.1` | `VIRUXE` | [GitHub](https://github.com/VIRUXE/rage-cli) |
| **RageOpenV** | — | `Chiheb-Bacha` | [GitHub](https://github.com/Chiheb-Bacha/RageOpenV) |
| **ScriptHookV** | — | `Alexander Blade` | [Site](https://www.dev-c.com/gtav/scripthookv/) |
| **Ultimate ASI Loader** | — | `ThirteenAG` | [GitHub](https://github.com/ThirteenAG/Ultimate-ASI-Loader) |

---

## Licença

Os scripts de automação e a documentação deste projeto são distribuídos sob a **Licença MIT** — consulte [`LICENSE`](LICENSE) (`Copyright (c) 2026 TheOkamoto`). Assets e ferramentas de terceiros permanecem regidos por suas respectivas licenças e termos de uso.
