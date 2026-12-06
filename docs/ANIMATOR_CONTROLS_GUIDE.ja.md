# エクスプレッション・ラジアルホイール操作ガイド (`GTAVAnimatorControls.json`)

GTA V 内の VRChat Animator ランタイムは、**GTA V のウェポンホイール風**（スローモーション＋緑色のエフェクト）の **8セクター・ラジアルホイール** を提供し、**VRChat の Expressions Menu** と同様にサブメニュー・トグル・ボタン・ラジアルパペット・2D/4Dパペットを操作できます。

`GTAVVToon.asi` を読み込んでゲームを初回起動すると、GTA V ルートフォルダ（`GTA5.exe` と同じ場所）に **`GTAVAnimatorControls.json`** が自動生成されます。テキストエディタで編集し、ゲーム中に **`F10`** を押すだけで再起動せずに即時反映できます。

---

## デフォルト操作

| 操作 | キーボード＋マウス | コントローラー (PS / Xbox) |
|---|---|---|
| **ホイールを開く / 閉じる** | **`F7`**（トグル）または **`MOUSE4`**（サイドボタン） | **`□` + `R2`** *(PS)* / **`B` + `RT`** または **`X` + `RT`** *(Xbox)* |
| **セクター選択 / パペット調整** | **マウス移動** | **アナログスティック**（右スティック） |
| **決定 / 確定** | **左クリック (`MOUSE1`)** または `ENTER` | **`R2`** *(PS)* / **`RT`** *(Xbox)* |
| **戻る / 閉じる** | **右クリック (`MOUSE2`)**、`BACKSPACE`、または中央の `BACK`/`CLOSE` | **`○`** *(PS)* / **`B`** *(Xbox)* |
| **設定リロード** | **`F10`** | — |

---

## `GTAVAnimatorControls.json` の設定例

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

### 使用可能なキー・ボタン名
- **キーボード・マウス:** `"A"`–`"Z"`、`"0"`–`"9"`、`"F1"`–`"F12"`、`"MOUSE1"`–`"MOUSE5"`（`"XBUTTON1"`/`"XBUTTON2"`）、`"ESC"`、`"ENTER"`、`"BACKSPACE"`、`"TAB"`、`"SPACE"`、`"SHIFT"`、`"CTRL"`、`"ALT"`、または Windows 仮想キーコード（`1`–`255`）。
- **コントローラー:** `"SQUARE"` / `"X"`、`"CIRCLE"` / `"B"`、`"CROSS"` / `"A"`、`"TRIANGLE"` / `"Y"`、`"CANCEL"`、`"R2"` / `"RT"`、`"L2"` / `"LT"`、`"R1"` / `"RB"`、`"L1"` / `"LB"`、`"DPAD_UP"` / `"DPAD_DOWN"` / `"DPAD_LEFT"` / `"DPAD_RIGHT"`、または GTA V コントロール ID（`0`–`360`）。

保存後、ゲーム内で **`F10`** を押すと即座に適用されます。
