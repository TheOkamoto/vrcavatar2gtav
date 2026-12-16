# エクスプレッション・ラジアルホイール操作ガイド (`GTAVAnimatorControls.json`)

メニューのテキスト版マニュアル（操作、スローモーション、マウスの操作感、困ったとき）は [`EXPRESSION_MENU_MANUAL.ja.txt`](EXPRESSION_MENU_MANUAL.ja.txt) にあります。

GTA V 内の VRChat Animator ランタイムは、**GTA V のウェポンホイール風**（スローモーション＋緑色のエフェクト）の **8セクター・ラジアルホイール** を提供し、**VRChat の Expressions Menu** と同様にサブメニュー・トグル・ボタン・ラジアルパペット・2D/4Dパペットを操作できます。

`GTAVVToon.asi` を読み込んでゲームを初回起動すると、GTA V ルートフォルダ（`GTA5.exe` と同じ場所）に **`GTAVAnimatorControls.json`** が自動生成されます。テキストエディタで編集し、ゲーム中に **`F10`** を押すだけで再起動せずに即時反映できます。

---

## デフォルト操作

| 操作 | キーボード＋マウス | コントローラー (PS / Xbox) |
|---|---|---|
| **ホイールを開く / 閉じる** | **`F7`**（トグル）または **`MOUSE4`**（サイドボタン） | **`L1` + `十字キー下`** *(PS)* / **`LB` + `十字キー下`** *(Xbox)* |
| **セクター選択 / パペット調整** | **マウス移動** | **アナログスティック**（右スティック） |
| **スローモーションのオン/オフ（ホイール表示中）** | **`F8`** | 既定なし（`wheel_slow_motion_toggle_keys` で追加） |
| **決定 / 確定** | **左クリック (`MOUSE1`)** または `ENTER` | **`R2`** *(PS)* / **`RT`** *(Xbox)* |
| **戻る / 閉じる** | **右クリック (`MOUSE2`)**、`BACKSPACE`、または中央の `BACK`/`CLOSE` | **`○`** *(PS)* / **`B`** *(Xbox)* |
| **即時に閉じる** | **`ESC`** または **`F7`** | コンボをもう一度、またはルートで **`○`/`B`** |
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

**色:** ホイールと画面の色調は、ウェポンホイールと同じようにキャラクターに合わせて変わります（マイケルは青、フランクリンは緑、トレバーはオレンジ）。`wheel_color_follows_character` を `false` にすると全員が緑のままです（色調の強さは `wheel_green_tint_strength`）。

**スローモーションとマウスの操作感:** `wheel_slow_motion_enabled` はホイールを開いている間のスローモーションのオン/オフです（`wheel_slow_motion_toggle_keys`、既定 `F8` で、ホイールを開いたままその場で切り替えられます）。`mouse_smoothing_ms`（`0`〜`300`、既定 `70`）はVRChatのラジアルメニューのようにポインターを滑らかに動かし（`0` = 生のマウス）、`hover_hysteresis_deg`（`0`〜`20`、既定 `6`）はセクターの境界でハイライトがちらつくのを防ぎます。`mouse_sensitivity`（`0.03`〜`1.0`、既定 `0.50`）はゲーム内でも設定できます。ホイールの最初のページにダイヤル **Mouse sensitivity** があり（空きセクターがあるときに表示。ホイールは8個まで）、回して決定すると、この値がこのファイルに保存されます。

### 使用可能なキー・ボタン名
- **キーボード・マウス:** `"A"`–`"Z"`、`"0"`–`"9"`、`"F1"`–`"F12"`、`"MOUSE1"`–`"MOUSE5"`（`"XBUTTON1"`/`"XBUTTON2"`）、`"ESC"`、`"ENTER"`、`"BACKSPACE"`、`"TAB"`、`"SPACE"`、`"SHIFT"`、`"CTRL"`、`"ALT"`、または Windows 仮想キーコード（`1`–`255`）。
- **コントローラー:** `"SQUARE"` / `"X"`、`"CIRCLE"` / `"B"`、`"CROSS"` / `"A"`、`"TRIANGLE"` / `"Y"`、`"CANCEL"`、`"R2"` / `"RT"`、`"L2"` / `"LT"`、`"R1"` / `"RB"`、`"L1"` / `"LB"`、`"DPAD_UP"` / `"DPAD_DOWN"` / `"DPAD_LEFT"` / `"DPAD_RIGHT"`、または GTA V コントロール ID（`0`–`360`）。

保存後、ゲーム内で **`F10`** を押すと即座に適用されます。

### 知っておくと便利なこと
- ファイルに無いキーは既定値になります。パッドのボタン名が空または間違っている場合も既定値のままで、別のボタンになることはありません。
- ホイールを開いている間は、ホイールに割り当てたボタン（組み合わせ・決定・戻る）と `十字キー下` はゲーム側では動作しません。
- 古いバージョンで作られた `GTAVAnimatorControls.json` は古い値を保持します（1.x のパッドの開き方は `□`/`B` + `R2`）。ファイルを削除してゲームを起動すると 2.0 の既定値になります。
- `L1` / `LB` を押したままにすると、ホイールが開く前にゲームのウェポンホイールが一瞬出ることがあります。気になる場合は別の組み合わせにしてください。

## ホイール・トグル・サウンドの取得元（NDMF ベイク）

ホイールはプラグインごとに再構築しません。Unity ウィンドウの「先にアバターへ NDMF を実行」がオン（既定）のとき、エクスポーターは使い捨てのクローンに対して VRChat のアップロードと同じ NDMF 処理を実行します。あらゆる NDMF プラグイン（Modular Avatar のマージ、lilycalInventory の Prop／フォルダ、VRCFury フックなど）が生成した内容は、通常のコントローラー・Expressions Menu・パラメーターとして読み込まれます（`--animator-ndmf-bake`、`layer_overrides.ndmf_bake`）。新しい NDMF プラグインもコード追加なしで動作します。Avatar Optimizer などの最適化ツールは、GTA V 出力が使うパスを変えてしまうため、先にクローンから除去されます。NDMF が無い場合は従来のオフライン Modular Avatar 処理に切り替わります。

スクリプトビルド用のヘッドレスベイク: `Unity.exe -batchmode -nographics -projectPath <project> -executeMethod Vrc2Gtav.Editor.Vrc2GtavNdmfBake.BatchRun -vrc2gtavJobs jobs.json`（ジョブファイル: `{"jobs":[{"scene","avatar","output"}]}`、UTF-8）。

### サウンド（各プロファイルの `audio/`）

NDMF 実行後にアバター上へ存在するすべての `AudioSource` と、`VRCAnimatorPlayAudio` ステートビヘイビアが再生するすべてのクリップを出力します。Unity が ogg／mp3／wav などをデコードして 16bit PCM WAV にし、Python 側が `animator_profiles/<ped>/audio/` にコピーして `animator_manifest.json`（`audio.sources`、`audio.files`）に記載します。ゲーム内では `GTAVVToon.asi` の内蔵ミキサー（`scripts/vtoon_asi/u2r/u2r_audio_mixer.hpp`、`u2r_animator_audio.hpp`。U2R = Unity to RAGE）が再生します。

- `AudioSource` は、GameObject（と全ての親）がアクティブで、コンポーネントが有効かつミュートされていない間だけ鳴ります。`m_IsActive`、`AudioSource.m_Enabled`、`AudioSource.m_Volume` のアニメーションカーブが元の値を上書きし、アニメーションの制御が外れたソースは既定値に戻ります（Write Defaults の挙動）。ループするソースは Unity と同様に音量 0 でも進行します。
- `VRCAnimatorPlayAudio`: ステート開始／終了時の再生・停止、ランダム／順番再生、音量範囲、遅延。
- 制限: サウンドは設定音量の 2D 再生（3D 減衰なし）、ピッチ非対応、96 MiB を超えるクリップは警告付きでスキップされます。NDMF ベイクが必要です（音声データを運ぶのがベイクのため）。
- サウンドチェック: `GTA5.exe` と同じ場所に空の `U2RAudioTest.flag` を作成し、キャラクターを読み込む（または `F10`）と、バンドル内の各クリップが 2.5 秒間隔で一度ずつ再生されます。`GTAVVToon.log` にオーディオデバイス、各クリップ、出力ピークが記録されます。VRChat が Contact Receiver で鳴らすサウンドは GTA V では発火しないため、この方法で確認します。確認後はフラグを削除してください。

### ダンスとエモート（ヒューマノイドのポーズ）

同じベイク中に、Unity がアバター上で **Action** レイヤーのヒューマノイドクリップをすべて再生し、ボーンを記録します（毎秒 20 サンプル、`*_poses.u2rp`）。ゲームではマッスルの近似ではなく Unity の結果そのものが再生されます。`animator_poses.bin` はこのデータから作られます。動くのは体の 21 ボーンで（指は対象外）、腰の移動量は ped に合わせて調整されます。ベイクがない場合は、プロジェクトの `.anim` だけを近似マッスルモデルで読み込みます。

`GTAVVToon.log` には `[U2R perf]` 行（フレームレートと、アニメーターが 1 フレームに使う時間）が、最初は 10 秒後、以降は 1 分ごとに記録されます。
クリップの「Based Upon」設定（オリジナル、足、重心）は作者の指定どおりに維持されます。ポーズは各フレームのゲーム側の最後のポーズ処理の直後に書き込まれ（ログ行の末尾が `pose_hook=active`）、続けて PhysBones のチェーンが適用されるため、アバターは震えません。その処理を認識できないゲームのバージョン（ダンス中に `pose_hook=off`）では、プラグインは同期スレッド方式に戻ります。`GTAVVToon.asi` と `GTAVPhysBones.asi` は必ず一緒に更新してください。
診断用に、ゲームフォルダーに `U2RBurstCapture.flag` を置くと、ダンスの連続 600 フレームが `U2RBurstCapture.bin` に記録されます。

### パーティクルエフェクト（各プロファイルの `u2r_particles.json`）

最初はオフで、メニューや Animator がオンにするエフェクト（魔法の杖など）は、NDMF ベイク時にアバターから読み取り、
ゲーム内の同じ Ped ボーン上でシミュレーションします。読み込み時点ですでに動作しているエフェクトは移植されません。

現在の制限：パーティクルは画面の上に描画されます（体や壁に隠れません）。メッシュパーティクルは円形の板になり、
トレイル（軌跡リボン）はなく、ワールドとの衝突もありません。
