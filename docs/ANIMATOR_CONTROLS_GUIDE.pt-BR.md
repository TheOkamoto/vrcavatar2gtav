# Manual de Controles da Roda de Expressões (`GTAVAnimatorControls.json`)

O runtime do Animator do VRChat no GTA V abre uma **Roda Radial de 8 setores** inspirada na **Roda de Armas do GTA V** (com slow-motion e o efeito verde característico) e funcionando **como o Expressions Menu do VRChat** (submenus, toggles, botões, Radial Puppets e 2D/4D Puppets com ícones do avatar).

Na primeira vez que o jogo abrir com o `GTAVVToon.asi`, o arquivo **`GTAVAnimatorControls.json`** é criado automaticamente na pasta raiz do GTA V (ao lado de `GTA5.exe` e `GTAVVToon.asi`). Você pode editá-lo em qualquer editor de texto (Bloco de Notas / VS Code) e recarregar **sem fechar o jogo** apertando **`F10`**.

---

## Controles Padrão

| Ação | Teclado + Mouse | Controle (PlayStation / Xbox) |
|---|---|---|
| **Abrir / Fechar a Roda** | **`F7`** (abre/fecha) ou **`MOUSE4`** (botão lateral do mouse) | **`Quadrado` + `R2`** *(PS)* / **`B` + `RT`** ou **`X` + `RT`** *(Xbox)* |
| **Navegar entre os 8 setores / ajustar Puppet** | **Mover o mouse** | **Analógico** (direito) |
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
  "gamepad_combo_buttons": ["SQUARE", "B"],
  "gamepad_combo_trigger": "R2",
  "gamepad_confirm_button": "R2",
  "gamepad_back_button": "CANCEL",
  "wheel_slow_motion_scale": 0.18,
  "wheel_green_tint_strength": 0.55,
  "wheel_sound_enabled": true,
  "enable_base_layer": false,
  "mouse_sensitivity": 0.16,
  "stick_sensitivity": 0.075
}
```

### Explicação de cada campo

| Campo | Tipo | O que faz |
|---|---|---|
| `toggle_keys` | Lista de teclas | Abre e fecha a roda com um clique (padrão: `["F7"]`). |
| `hold_keys` | Lista de teclas | Abre ao segurar; ao soltar em um Toggle/Button na raiz, confirma e fecha (se clicar em Submenu/Puppet, mantém aberto). Padrão: `["MOUSE4"]`. |
| `confirm_keys` | Lista de teclas | Confirma o setor selecionado (padrão: `["MOUSE1", "ENTER"]`). |
| `back_keys` | Lista de teclas | Volta um submenu ou fecha se estiver na página raiz (padrão: `["MOUSE2", "BACKSPACE"]`). |
| `close_keys` | Lista de teclas | Fecha a roda imediatamente (padrão: `["ESC"]`). |
| `gamepad_enabled` | `true` / `false` | Liga ou desliga o suporte a controle. |
| `gamepad_combo_buttons` | Lista de botões | Botão segurado junto com o gatilho para abrir a roda (padrão: `["SQUARE", "B"]`). |
| `gamepad_combo_trigger` | Botão | Gatilho combinado para abrir a roda (padrão: `"R2"` / `"RT"`). |
| `gamepad_confirm_button` | Botão | Botão para confirmar/ativar o setor (padrão: `"R2"` / `"RT"`). |
| `gamepad_back_button` | Botão | Botão para voltar submenu / sair de Puppet (padrão: `"CANCEL"`, equivalente a Círculo / B). |
| `wheel_slow_motion_scale` | `0.05` a `1.0` | Velocidade do jogo com a roda aberta (`0.18` = slow-motion estilo Roda de Armas; `1.0` = velocidade normal). |
| `wheel_green_tint_strength` | `0.0` a `1.0` | Intensidade do efeito verde estilo Roda de Armas (`0.0` desliga o filtro verde). |
| `wheel_sound_enabled` | `true` / `false` | Ativa os sons nativos do menu do GTA V ao navegar/confirmar. |
| `enable_base_layer` | `true` / `false` | Ativa a camada `Base` (locomoção do VRChat). Padrão `false`; mesmo ativada, cede automaticamente ao GTA ao mirar, entrar em veículo, ragdoll, combate, escalar ou nadar. |
| `mouse_sensitivity` | `0.03` a `1.0` | Sensibilidade do mouse ao mover o cursor dentro da roda. |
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
