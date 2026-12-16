# Manual de Controles da Roda de Expressões (`GTAVAnimatorControls.json`)

Há um manual do menu em texto simples (controles, slow-motion, jeito do mouse, problemas comuns) em [`EXPRESSION_MENU_MANUAL.pt-BR.txt`](EXPRESSION_MENU_MANUAL.pt-BR.txt).

O runtime do Animator do VRChat no GTA V abre uma **Roda Radial de 8 setores** inspirada na **Roda de Armas do GTA V** (com slow-motion e o efeito verde característico) e funcionando **como o Expressions Menu do VRChat** (submenus, toggles, botões, Radial Puppets e 2D/4D Puppets com ícones do avatar).

Na primeira vez que o jogo abrir com o `GTAVVToon.asi`, o arquivo **`GTAVAnimatorControls.json`** é criado automaticamente na pasta raiz do GTA V (ao lado de `GTA5.exe` e `GTAVVToon.asi`). Você pode editá-lo em qualquer editor de texto (Bloco de Notas / VS Code) e recarregar **sem fechar o jogo** apertando **`F10`**.

---

## Controles Padrão

| Ação | Teclado + Mouse | Controle (PlayStation / Xbox) |
|---|---|---|
| **Abrir / Fechar a Roda** | **`F7`** (abre/fecha) ou **`MOUSE4`** (botão lateral do mouse) | **`L1` + `D-pad para baixo`** *(PS)* / **`LB` + `D-pad para baixo`** *(Xbox)* |
| **Navegar entre os 8 setores / ajustar Puppet** | **Mover o mouse** | **Analógico** (direito) |
| **Slow-motion ligado / desligado (com a roda aberta)** | **`F8`** | nenhum por padrão (adicione com `wheel_slow_motion_toggle_keys`) |
| **Selecionar / Confirmar** | **Clique esquerdo (`MOUSE1`)** ou `ENTER` | **`R2`** *(PS)* / **`RT`** *(Xbox)* |
| **Voltar submenu / Fechar** | **Clique direito (`MOUSE2`)**, `BACKSPACE` ou centro `BACK`/`CLOSE` | **`Círculo`** *(PS)* / **`B`** *(Xbox)* |
| **Fechar imediatamente** | **`ESC`** ou **`F7`** | Repetir combo ou **`Círculo`/`B`** na raiz |
| **Recarregar JSON em tempo real** | **`F10`** | — |

---

## Como Editar o `GTAVAnimatorControls.json`

Abra `GTAVAnimatorControls.json` na pasta do GTA V. Estrutura padrão:

```json
{
  "toggle_keys": ["F7"],
  "hold_keys": ["MOUSE4"],
  "confirm_keys": ["MOUSE1", "ENTER"],
  "back_keys": ["MOUSE2", "BACKSPACE"],
  "close_keys": ["ESC"],
  "gamepad_enabled": true,
  "gamepad_combo_buttons": ["L1"],
  "gamepad_combo_trigger": "DPAD_DOWN",
  "gamepad_confirm_button": "R2",
  "gamepad_back_button": "CANCEL",
  "wheel_color_follows_character": true,
  "wheel_slow_motion_enabled": true,
  "wheel_slow_motion_toggle_keys": ["F8"],
  "wheel_slow_motion_scale": 0.18,
  "wheel_green_tint_strength": 0.55,
  "wheel_sound_enabled": true,
  "enable_base_layer": false,
  "mouse_sensitivity": 0.50,
  "mouse_smoothing_ms": 70,
  "hover_hysteresis_deg": 6,
  "stick_sensitivity": 0.075
}
```

**Cores:** a roda e o tom da tela seguem o personagem, como a Roda de Armas: Michael azul, Franklin verde, Trevor laranja (`wheel_color_follows_character`; `false` mantém o verde para todos, e `wheel_green_tint_strength` continua definindo a força do tom).

**Slow-motion e jeito do mouse:** `wheel_slow_motion_enabled` liga ou desliga o slow-motion com a roda aberta (`wheel_slow_motion_toggle_keys`, `F8` por padrão, alterna na hora com a roda aberta). `mouse_smoothing_ms` (`0` a `300`, padrão `70`) faz o cursor deslizar como na roda do VRChat (`0` = mouse cru) e `hover_hysteresis_deg` (`0` a `20`, padrão `6`) evita o destaque tremer na borda de um setor.

### Explicação de cada campo

| Campo | Tipo | O que faz |
|---|---|---|
| `toggle_keys` | Lista de teclas | Abre e fecha a roda com um clique (padrão: `["F7"]`). |
| `hold_keys` | Lista de teclas | Abre ao segurar; ao soltar em um Toggle/Button na raiz, confirma e fecha (se clicar em Submenu/Puppet, mantém aberto). Padrão: `["MOUSE4"]`. |
| `confirm_keys` | Lista de teclas | Confirma o setor selecionado (padrão: `["MOUSE1", "ENTER"]`). |
| `back_keys` | Lista de teclas | Volta um submenu ou fecha se estiver na página raiz (padrão: `["MOUSE2", "BACKSPACE"]`). |
| `close_keys` | Lista de teclas | Fecha a roda imediatamente (padrão: `["ESC"]`). |
| `gamepad_enabled` | `true` / `false` | Liga ou desliga o suporte a controle. |
| `gamepad_combo_buttons` | Lista de botões | Botão segurado junto com o gatilho para abrir a roda (padrão: `["L1"]`). |
| `gamepad_combo_trigger` | Botão | Botão apertado junto, para abrir a roda (padrão: `"DPAD_DOWN"`). |
| `gamepad_confirm_button` | Botão | Botão para confirmar/ativar o setor (padrão: `"R2"` / `"RT"`). |
| `gamepad_back_button` | Botão | Botão para voltar submenu / sair de Puppet (padrão: `"CANCEL"`, equivalente a Círculo / B). |
| `wheel_color_follows_character` | `true` / `false` | A roda e o tom da tela seguem a cor do personagem (Michael azul, Franklin verde, Trevor laranja). `false` = verde para todos. |
| `wheel_slow_motion_enabled` | `true` / `false` | Liga ou desliga o slow-motion ao abrir a roda (`false` = o jogo segue em velocidade normal). |
| `wheel_slow_motion_toggle_keys` | Lista de teclas | Tecla que liga/desliga o slow-motion com a roda aberta, na hora (padrão: `"F8"`). |
| `wheel_slow_motion_scale` | `0.05` a `1.0` | Velocidade do jogo com a roda aberta (`0.18` = slow-motion estilo Roda de Armas; `1.0` = velocidade normal). |
| `wheel_green_tint_strength` | `0.0` a `1.0` | Intensidade do efeito verde estilo Roda de Armas (`0.0` desliga o filtro verde). |
| `wheel_sound_enabled` | `true` / `false` | Ativa os sons nativos do menu do GTA V ao navegar/confirmar. |
| `enable_base_layer` | `true` / `false` | Ativa a camada `Base` (locomoção do VRChat). Padrão `false`; mesmo ativada, cede automaticamente ao GTA ao mirar, entrar em veículo, ragdoll, combate, escalar ou nadar. |
| `mouse_sensitivity` | `0.03` a `1.0` | Sensibilidade do mouse ao mover o cursor dentro da roda (padrão `0.50`). Também dá para ajustar pelo item **Mouse sensitivity** (dial) na primeira página da roda, quando há setor livre: gire, confirme, e o valor é gravado neste arquivo. |
| `mouse_smoothing_ms` | `0` a `300` | Suavidade do mouse, como na roda do VRChat: o cursor desliza em vez de pular (`0` = mouse cru; padrão `70`). |
| `hover_hysteresis_deg` | `0` a `20` | Graus extras além da borda do setor antes de trocar de setor, para o destaque não ficar tremendo (padrão `6`). |
| `stick_sensitivity` | `0.02` a `0.5` | Sensibilidade do analógico no controle. |

---

## Nomes de Teclas e Botões Aceitos

### Teclado e Mouse (`toggle_keys`, `hold_keys`, `confirm_keys`, `back_keys`, `close_keys`)
- **Letras e números:** `"A"` até `"Z"`, `"0"` até `"9"`
- **Teclas de função:** `"F1"` até `"F12"` *(evite `F10` e `F11`, usados pelo VToon; e `F4`/`F8` se usar ENT/Menyoo)*
- **Mouse:** `"MOUSE1"` (esquerdo), `"MOUSE2"` (direito), `"MOUSE3"` (botão do meio), `"MOUSE4"` / `"XBUTTON1"` (lateral 1), `"MOUSE5"` / `"XBUTTON2"` (lateral 2)
- **Especiais:** `"ESC"`, `"ENTER"`, `"BACKSPACE"`, `"TAB"`, `"SPACE"`, `"SHIFT"`, `"CTRL"`, `"ALT"`
- **Código numérico:** qualquer código Virtual-Key do Windows entre `1` e `255` (ex.: `118` para `F7`).

### Controle (`gamepad_combo_buttons`, `gamepad_combo_trigger`, `gamepad_confirm_button`, `gamepad_back_button`)
- **Botões frontais:** `"SQUARE"` / `"X"`, `"CIRCLE"` / `"B"`, `"CROSS"` / `"A"`, `"TRIANGLE"` / `"Y"`, `"CANCEL"`
- **Gatilhos e ombros:** `"R2"` / `"RT"`, `"L2"` / `"LT"`, `"R1"` / `"RB"`, `"L1"` / `"LB"`
- **D-Pad:** `"DPAD_UP"`, `"DPAD_DOWN"`, `"DPAD_LEFT"`, `"DPAD_RIGHT"`
- **Código numérico:** qualquer índice de controle do GTA V (`0` a `360`).

### Bom saber
- Uma chave que falta no arquivo usa o padrão. Um nome de botão do controle vazio ou escrito errado também usa o padrão; nunca vira outro botão.
- Com a roda aberta, os botões ligados a ela (combo, confirmar, voltar) e o `D-pad para baixo` não agem no jogo.
- Um `GTAVAnimatorControls.json` criado por uma versão antiga mantém os valores antigos (na 1.x o atalho do controle era `Quadrado`/`B` + `R2`). Apague o arquivo e abra o jogo para ter os padrões da 2.0.
- Com `L1` / `LB` segurado, a Roda de Armas do jogo pode piscar por um instante antes de a roda abrir. Escolha outro combo se incomodar.

---

## Exemplos Prontos

**1. Usar tecla `B` e botão lateral 2 (`MOUSE5`) para abrir:**
```json
"toggle_keys": ["B"],
"hold_keys": ["MOUSE5"]
```

**2. No controle, abrir com `L1 + DPAD_DOWN` e confirmar com `A` (`CROSS`):**
```json
"gamepad_combo_buttons": ["L1"],
"gamepad_combo_trigger": "DPAD_DOWN",
"gamepad_confirm_button": "A"
```

**3. Sem slow-motion e sem filtro verde:**
```json
"wheel_slow_motion_scale": 1.0,
"wheel_green_tint_strength": 0.0
```

Após salvar o arquivo, pressione **`F10`** dentro do GTA V para aplicar na hora!

## De onde vêm a roda, os toggles e os sons (bake do NDMF)

A roda **não** é reconstruída plugin por plugin. Com *Rodar o NDMF no avatar antes* ligado na janela do Unity (padrão), o exportador passa o avatar pelo NDMF em um clone descartável, igual ao upload do VRChat. Tudo que qualquer plugin NDMF gera (merges do Modular Avatar, props/pastas do lilycalInventory, hooks do VRCFury, ...) é lido como controllers, Expressions Menu e parâmetros comuns (`--animator-ndmf-bake`, `layer_overrides.ndmf_bake`). Um plugin NDMF novo funciona sem código novo. Otimizadores como o Avatar Optimizer são removidos do clone antes, porque renomeariam os caminhos que o export do GTA V usa. Sem NDMF instalado, volta a emulação offline do Modular Avatar.

Bake sem janela para builds em script: `Unity.exe -batchmode -nographics -projectPath <projeto> -executeMethod Vrc2Gtav.Editor.Vrc2GtavNdmfBake.BatchRun -vrc2gtavJobs jobs.json` (arquivo de jobs: `{"jobs":[{"scene","avatar","output"}]}`, UTF-8).

### Sons (`audio/` na pasta de cada perfil)

Todo `AudioSource` que existe no avatar depois do NDMF e todo clipe tocado por um behaviour `VRCAnimatorPlayAudio` são exportados. O Unity decodifica os clipes (ogg, mp3, wav, ...) para WAV PCM 16 bits, o Python copia para `animator_profiles/<ped>/audio/` e lista em `animator_manifest.json` (`audio.sources`, `audio.files`). No jogo, o `GTAVVToon.asi` mixa tudo num mixer embutido (`scripts/vtoon_asi/u2r/u2r_audio_mixer.hpp`, `u2r_animator_audio.hpp`; U2R = Unity to RAGE):

- Um `AudioSource` toca enquanto seu GameObject (e todos os pais) está ativo, o componente está habilitado e não está mudo; curvas de animação `m_IsActive`, `AudioSource.m_Enabled` e `AudioSource.m_Volume` sobrepõem os valores originais, e uma fonte que a animação deixa de controlar volta ao padrão (comportamento de Write Defaults). Fontes em loop continuam rodando com volume 0, como no Unity.
- `VRCAnimatorPlayAudio`: tocar/parar ao entrar/sair do estado, clipe aleatório ou sequencial, faixa de volume e atraso.
- Limites: sons 2D no volume original (sem atenuação 3D), sem pitch, e clipes acima de 96 MiB são ignorados com aviso. Exige o bake do NDMF (é ele que leva os dados de áudio).
- Teste de som: crie um arquivo vazio `U2RAudioTest.flag` ao lado do `GTA5.exe`, carregue um personagem (ou aperte `F10`) e cada clipe do bundle toca uma vez, a cada 2,5 s; o `GTAVVToon.log` registra o dispositivo de áudio, cada clipe e o pico enviado. Sons que o VRChat dispara por contact receivers não têm como disparar no GTA V, então é assim que se ouve. Apague o flag depois.

### Danças e emotes (poses humanoid)

No mesmo bake, o Unity toca no avatar todos os clipes humanoid da camada **Action** e grava os ossos (20 amostras por segundo, `*_poses.u2rp`); assim o jogo mostra o resultado do próprio Unity, e não uma aproximação do sistema de músculos. O `animator_poses.bin` é montado a partir disso. São movidos 21 ossos do corpo (dedos não), e o deslocamento do quadril é escalado para o ped. Sem o bake, só os arquivos `.anim` do projeto são lidos, por um modelo aproximado dos músculos.

O `GTAVVToon.log` registra linhas `[U2R perf]` (framerate e o tempo que o animator gasta por frame), a primeira após 10 s e depois a cada minuto.
As escolhas "Based Upon" do clipe (original, pés, centro de massa) são mantidas como o autor configurou. A pose é escrita logo depois do último passe de pose do jogo em cada quadro (a linha do log termina com `pose_hook=active`), seguida das cadeias de PhysBones, e por isso o avatar não treme; numa versão do jogo em que esse passe não é reconhecido (`pose_hook=off` durante a dança), os plugins voltam às threads de sincronização. Atualize `GTAVVToon.asi` e `GTAVPhysBones.asi` juntos.
Para diagnóstico, um arquivo `U2RBurstCapture.flag` na pasta do jogo grava 600 quadros seguidos de uma dança em `U2RBurstCapture.bin`.

### Efeitos de partículas (`u2r_particles.json` na pasta de cada perfil)

Efeitos que começam desligados e que o seu menu ou animator liga (um cajado mágico, por exemplo) são lidos do avatar
durante o bake do NDMF e simulados no jogo no mesmo osso do ped. Efeitos que já estão rodando quando o avatar carrega
não são portados.

Limites atuais: as partículas são desenhadas por cima da imagem (o corpo e as paredes não as escondem), partículas de
malha viram cartões redondos, não há fitas de rastro (trails) e nada colide com o mundo.
