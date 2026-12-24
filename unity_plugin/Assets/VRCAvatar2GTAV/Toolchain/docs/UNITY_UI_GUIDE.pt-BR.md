# Guia da Interface no Unity Editor (`VRCAvatar2GTAV Exporter`)

**Idioma / Language / 言語:** [English](UNITY_UI_GUIDE.md) | **Português (BR)** | [日本語](UNITY_UI_GUIDE.ja.md) | [Guia Técnico](DEPLOYMENT_GUIDE.pt-BR.md) | [README](../README.pt-BR.md)

A janela **`VRCAvatar2GTAV Exporter`** integra todo o pipeline de conversão de avatares VRChat/BOOTH para o GTA V diretamente no Unity Editor (`2022.3+`), com suporte a **qualquer avatar humanoide** (Shinano, Miltina, Airi, Manuka, Chocolat, etc.) sem nomes fixos em código.

![Visão Geral no Unity Editor](images/unity_editor_overview.png)

---

## 1. Instalação e Abertura do Plugin

1. Dê um duplo clique em `VRCAvatar2GTAV.unitypackage` dentro do seu projeto Unity (ou execute o instalador não destrutivo via CLI):
   ```bash
   python unity_plugin/install_unity_plugin.py --unity-project "/caminho/MeuProjetoUnity"
   ```
   > **Atualizações limpas:** O `install_unity_plugin.py` remove automaticamente arquivos antigos descontinuados, pastas obsoletas e `.meta`s órfãos em `Assets/VRCAvatar2GTAV/` sem apagar seu `vrc2gtav.cfg` nem seus `.json`/`.cfg` locais.
2. No menu superior do Unity, abra **`Tools > VRCAvatar2GTAV > Export Avatar to GTA V`**.
3. Ancore a aba **`VRCAvatar2GTAV Exporter`** ao lado do Inspector ou Hierarchy se desejar. Use o seletor **`Language`** no canto superior direito (`Auto`, `Português`, `English`, `日本語`) para trocar o idioma da interface na hora.

---

## 2. Modo Compartilhado vs. Abas por Protagonista

<div align="center">
<table>
  <tr>
    <td align="center" width="50%">
      <img src="images/unity_exporter_top.png" alt="Modo Compartilhado e Origem do Avatar" width="440"><br>
      <sub><b>Modo Compartilhado e Origem do Avatar</b></sub>
    </td>
    <td align="center" width="50%">
      <img src="images/unity_exporter_tabs.png" alt="Modo Abas por Protagonista" width="440"><br>
      <sub><b>Abas por Protagonista (Lote Multi-Slot)</b></sub>
    </td>
  </tr>
</table>
</div>

### Origem do Avatar (`Avatar Source`)
> **Dynamic Bone não é suportado.** O VRChat descontinuou esse asset. Se o avatar escolhido tiver um componente `DynamicBone`, a janela mostra um erro e o botão de build fica desativado; converta em `VRChat SDK > Utilities > Convert DynamicBones To PhysBones`. Arquivos escolhidos como `.zip`, `.unitypackage` ou `.unity` são conferidos quando o build começa, que para com a mesma mensagem.

- **Área de Arrastar e Soltar:** Arraste um `GameObject` da Hierarchy, um `.prefab`, uma cena `.unity`, um `.zip` ou um `.unitypackage` direto para o quadro.
- **`Unity Object` / `Scene Avatars...`:** Lista e seleciona avatares da cena aberta sem precisar procurar arquivos em pastas.
- **`Browse Archive/Scene...`:** Seleciona manualmente uma cena `.unity`, `.prefab`, `.zip` ou `.unitypackage`.
- **Proteção de Auto-Salvamento:** Mantenha **`Auto-save scene before Start`** marcado (ou clique em **`Save Scene Now`** quando o alerta amarelo aparecer) para garantir que o extrator Python e o Blender leiam exatamente as roupas, toggles do Modular Avatar, materiais e escalas atuais.
- **Contagem de Triângulos e Orçamento do GTA V:** Com um avatar selecionado, uma caixa abaixo de `Source Path` mostra os triângulos das malhas ativas (atualizada a cada 2 s, então esconder uma roupa no Hierarchy diminui o número), junto ao limite *Very Poor* do VRChat (`70.000`, sem máximo) e ao orçamento de ped do GTA V (cerca de `310.000`). Acima do orçamento ela fica amarela: o exportador vai reduzir acessórios e roupas automaticamente (perdendo detalhe) e para com erro se mesmo assim não couber. Acima do dobro ela fica vermelha. Diminuir o avatar no Unity antes preserva mais detalhe.

### Destinos de Protagonistas do GTA V
- **`Michael De Santa (`player_zero`)`**, **`Franklin Clinton (`player_one`)`**, **`Trevor Philips (`player_two`)`**: Marque qual(is) protagonista(s) deseja substituir.
- **Troca Individual Sem Apagar os Outros:** Ao marcar apenas 1 protagonista (deixando a 4ª opção desmarcada), somente aquele personagem é atualizado — os outros dois protagonistas já moddados permanecem intactos no GTA V.
- **`Per-Protagonist Tabs (Batch export 2-3 different avatars at once)`:** Abre abas independentes (`[OK]` configurado / `[!]` sem avatar) para Michael, Franklin e Trevor, com botão **`Copy From...`** para copiar ajustes entre abas. Ao clicar em **`Start`**, a UI grava `configs/active_multi_slots.json` e executa o [`universal_gtav_builder.py`](../scripts/common_tools/universal_gtav_builder.py) `--slots-json` em lote com empacotamento RPF7 único.

### Personagens da História Principal (NPCs)
- Abra a seção **`Personagens da história principal`** abaixo dos protagonistas e marque os personagens que quiser (Lamar, Amanda, Tracey, Jimmy, Lester, Dave Norton, ... 24 na lista). Cada personagem marcado ganha uma aba própria para escolher o avatar; os modelos do jogo (`ig_*`) e da cutscene (`cs_*`) são trocados.
- Personagens da história **não têm Expression Menu**: só os acessórios em laço do avatar (asas, argolas, halos...) são exportados, e peças de roupa escondidas na scene nunca chegam ao jogo. A seção do animator mostra um aviso sobre isso.

### Escolher o Avatar Dentro de um Arquivo de Scene
Ao escolher um arquivo de scene `.unity` (arrastando ou pelo botão de procurar), abre a janela **`Escolha o avatar da scene`** com os avatares encontrados nela (caixa de filtro e lista com rolagem). Clique em um para usá-lo. O exportador fica bloqueado, com um aviso, até você escolher o avatar; se fechar a janela, clique em **`Escolher avatar desta scene...`** para abrir de novo.

### Pacotes Unity Obrigatórios: NDMF e Modular Avatar
Gerar a partir de uma scene, de um prefab ou de uma pasta de projeto exige **NDMF** (`nadena.dev.ndmf`) e **Modular Avatar** (`nadena.dev.modular-avatar`) no projeto Unity, como pacotes (VRChat Creator Companion / pasta `Packages`) ou soltos em `Assets/`. Quando falta um deles a build é bloqueada com uma mensagem que diz qual. Avatares que vêm dentro de um `.zip`, `.unitypackage` ou outro arquivo compactado são exportados como foram entregues e não precisam de nenhum dos dois.

---

## 3. Texturas, Orçamento RPF7 e Opções de Exportação

![Opções de Exportação, Ferramentas e Restore Vanilla](images/unity_exporter_options.png)

### Texturas do Avatar e Resolução (`Avatar Textures & Resolution`)
- **`Texture Atlas Resolution`:** Escolha entre `512`, `1024`, `2048 px (Standard 2K)` (padrão `.ytd` de textura única travada com `--mips 1`) `4096` ou `8192` (o mais nítido e pesado: gasta mais memória e cai para `4096` se o arquivo não couber; com botões `-` / `+`).
- **`Normal Map Resolution`:** `Auto`, `Off (64 px)`, `256`, `512` ou `1024`.
- **`Outras Roupas (só se não couber)`:** `Auto (1024 px)`, `512`, `1024` ou `2048 (only near 4 GiB)`. Todas as roupas ficam com a textura cheia; esse tamanho só é usado se o `x64v.rpf` não couber. A estimativa ao vivo atualiza automaticamente.
- **`Avatar Material Textures (Swap / Choose)`:** Inspecione e troque texturas `_MainTex` / `_BaseMap` por material, aplique um **`Global Texture Override`** ou use **`Refresh`** / **`Reset All`**.

### Opções de Exportação e Avançado
- **`Deploy built RPFs to GTA V mods/ folder`:** Reempacota os RPFs e copia automaticamente arquivos + `.asi`/`.ini` para o GTA V.
- **`Sem backup` (Opções Avançadas):** desligada por padrão. Antes de o deploy sobrescrever o `x64v.rpf`, o `x64e.rpf` ou o `dlc.rpf` de uma DLC, ele copia o arquivo antigo para `backups/`; esta caixa pula essa cópia (poupa vários GB e tempo, mas o arquivo anterior não poderá ser restaurado). Acrescenta `--no-backup` ao comando. A proteção contra trazer de volta os protagonistas vanilla continua ligada de qualquer jeito (veja a seção 6.1 do Guia de Deploy).
- **`Slots construídos ao mesmo tempo`:** quantos slots de avatar um build de vários slots faz ao mesmo tempo. `Automático (recomendado)` constrói até 3 juntos, conforme os núcleos da CPU e a RAM livre, e volta para um de cada vez quando sobrepor não é seguro. Dá para escolher 1, 2, 3, 4, 6 ou 8. **Risco:** cada slot pode chegar a cerca de 5 GB de RAM no pico (um avatar grande mediu de 4,9 a 5,4 GB), então 4 ao mesmo tempo podem precisar de cerca de 20 GB. Quando a RAM acaba, o Windows usa o arquivo de paginação (o build fica bem mais lento) e um slot pode falhar; a janela avisa a partir de 3 e o build imprime um aviso quando a RAM livre está abaixo do necessário. Vale só para o backend Windows (o backend WSL constrói um slot de cada vez). Avançado: a mesma escolha pode vir da variável de ambiente `VRC2GTAV_BUILD_JOBS`.
- **`Import Face Blendshapes from Unity` / `Import Body / Outfit Blendshapes from Unity`:** Preserva expressões faciais, olhos e pesos `Shrink_*` / Modular Avatar `ShapeChanger` direto da cena ou `.prefab`.
- **`Natural Eye Blinking (GTA V Eyelids)` e `Blink Strength (0 = Auto)`:** Mapeia automaticamente os *blendshapes* de piscar (inclusive pares esquerdo/direito separados) para o `GTAVPhysBones.asi`.
- **`Forçar blink (mantém ligado mesmo se o animator do avatar desligar)`:** uma exceção, desligada por padrão. Normalmente o piscar segue o avatar como no VRChat (o animator - FaceEmo ou o menu FX - decide quando anima ou desliga o piscar; senão vale o piscar do Avatar Descriptor). Ligue quando o animator desligar o piscar e você quiser que o avatar pisque mesmo assim. Só fica ativo com o Piscar Natural ligado.
- **`Mouth Opening (0 = Shut)`:** Ajusta a abertura mandibular (`FACIAL_jaw`) de `0.00` a `1.00`. O padrão é **`0.70`** (com botão rápido **`0.70`** ao lado para restaurar) para proporções faciais naturais de anime.
- **`Enable GTA V Blood / Wound Decals`:** Ativa projeção `UVMap 1` de sangue (`ped.sps`), ou desmarque para usar `ped_default.sps`.
- **`Outline de casco invertido do lilToon (geometria extra, experimental)`:** Desligado por padrão. Copia as faces dos materiais com outline do lilToon como um casco invertido de verdade (`--outline-hull 1` / `outline_hull` do slot). Ao marcar, um aviso lista os riscos: muitas vezes `100.000`+ triângulos a mais, então o exportador corta mais detalhe das outras malhas para ficar abaixo do limite de polígonos do GTA V e avatares pesados podem falhar no build; materiais sem `_OutlineWidthMask` podem ganhar uma casca escura sobre o rosto ou os olhos. O `GTAVVToon.asi` já desenha o outline do lilToon na tela sem custo de polígonos, então use só em avatares leves.
- **`Rodar o NDMF no avatar antes`:** Ligado por padrão. Passa o avatar pelo NDMF em um clone (como o upload do VRChat) para exportar o menu da roda, os toggles e os sons feitos pelo Modular Avatar, lilycalInventory e qualquer outro plugin NDMF; sem NDMF, usa a emulação offline do Modular Avatar. Veja o [guia dos controles do Animator](ANIMATOR_CONTROLS_GUIDE.pt-BR.md).
- **`Advanced Options & Command Line` / `Execution Backend`:** Permite escolher um `AnimationClip` facial (`--face-anim`), fonte `auto | unity | cfg` de *blendshapes* e PhysBones, escolher o Marshmallow PhysBones entre Automático (detectado na cena do avatar), Forçado ligado ou Forçado desligado, alternar **`Auto` / `Windows Native` / `WSL`** e visualizar o comando gerado.

---

## 4. Pastas, Ferramentas, Restauração Vanilla e Logs

### Pastas e Ferramentas (`Folders & Required Tools`)
- **`GTA V Legacy Folder`:** Pasta da instalação onde está o `GTA5.exe`, com badge **`[Ready]`**.
- **`Scripts / Toolchain Folder`:** Usa prioritariamente a cópia embutida `Assets/VRCAvatar2GTAV/Toolchain` e grava saídas temporárias em **`<RaizDoProjeto>/VRCAvatar2GTAV_Work/`** sem poluir seu `Assets/`.
- **`GTA V Runtime Plugins`:** Pílulas verdes `[OK]` (ou faltantes) para **`dinput8.dll`**, **`PhysBones.asi`**, **`VToon.asi`**, **`ScriptHookV.dll`** e **`RageOpenV.asi`** (ou `OpenIV.asi`). Quando o jogo traz o BattlEye, uma pílula `-nobattleye` e um aviso mostram se deu para confirmar que está desligado (só o `commandline.txt` pode ser lido; a opção do launcher não).
- **`Detected Tool Paths (Manual Override)` + Botões Rápidos:** Confira ou substitua `Python`, `Blender 4.0.2` e `rage-cli`, clique em **`Auto-Detect All`**, valide tudo com **`Check Environment`** (`setup_first_run.py --check-only`) ou baixe ferramentas faltantes com **`Download Required Tools & Setup`**.

### Restaurar Protagonistas ao Original (`Restore Vanilla`)
- **`Restore Michael`**, **`Restore Franklin`**, **`Restore Trevor`**, **`Restore All`**: Extrai dos RPFs originais da Rockstar **apenas** os arquivos do ped escolhido e limpa somente as entradas dele em `GTAVPhysBones.ini`, `GTAVVToon.ini` e `configs/npc_registry.json`, mantendo intactos os outros personagens moddados.

### Execução, Barra de Progresso e Logs
- **`Start` / `Cancel`:** Inicia a compilação ou encerra os processos em andamento com segurança.
- **Barra de Progresso Proporcional:** Lê marcadores `[PROGRESS pct=...]` entre `1–3` slots (`0–82%` dos builds + `82–100%` do empacotamento RPF7).
- **Console de Logs (`Execution Logs`):** Controle **`Auto-scroll`**, **`Copy Logs`**, **`Clear`**, abra `VRCAvatar2GTAV_Work/logs/` com **`Open Logs Folder`** ou arraste a barra divisória horizontal para redimensionar os logs.

---

## 5. Nomenclatura e Cabeçalho dos Arquivos `.cfg`

Sempre que arquivos `.cfg` de *blendshapes* ou PhysBones são exportados durante o build:
- No fluxo por cena Unity / `.prefab`, os `.cfg`s recebem o **nome da cena `.unity`** (ex.: `Shinano_blendshapes.cfg` e `Shinano_physbones.cfg`).
- No fluxo via linha de comando com `.zip`/`.unitypackage`, recebem o **nome-base do arquivo `.zip`/`.unitypackage`**.
- Todos os `.cfg`s gerados começam com linhas de comentário `#` indicando data/hora (`# Generated:`), projeto (`# Project:`), cena (`# Scene:`, quando aplicável), arquivo compacto (`# Archive:`, quando aplicável) e `.fbx` principal (`# FBX:`).
