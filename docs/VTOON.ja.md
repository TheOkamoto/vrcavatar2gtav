# `GTAVVToon.asi` — GTA V Legacy で lilToon

[English](VTOON.md) · [Português (BR)](VTOON.pt-BR.md) · **日本語**

`GTAVVToon.asi` は Direct3D 11 プラグインで、変換したアバターを GTA V のペッド用 PBR ライティングの代わりに lilToon 風のトゥーンシェーディングで描き直します。変換ツールがアバターのすべての lilToon `.mat` を読み取り、値を `GTAVVToon.ini` と `vtoon_profiles/` 内のいくつかの PNG マップに書き出します。アバターごとの手動設定はなく、どの lilToon アバターにも専用のプロファイルが作られます。

[README](../README.ja.md) に戻る · [デプロイ & 技術ガイド](DEPLOYMENT_GUIDE.ja.md)

> **v2.7.7 に更新したら、Unity からアバターを再ビルドしてください。** 影のモデルが lilToon 本来の順序になり、各マテリアルのプロファイルに `shadow_2nd_alpha`（2nd シャドウの強さ）が加わりました。以前にビルドしたアバターもそのまま動きます（キーが無いプロファイルは 1.0 として扱われ、ゲームのログに `GTAVVToon.ini: N slots have no shadow_2nd_alpha` と出ます）が、Unity で 2nd シャドウをオフにしているマテリアルは、再ビルドするまで暗い帯が出ます。

関連：[Legacy（DX11）と Enhanced（DX12）での VToon](VTOON_DX11_VS_DX12.ja.md) — 同じシェーダーを各ゲームでどう適用するか。

---

## 1. 仕組み

1. **エクスポート** — [`vtoon_profile_helper.py`](../scripts/common_tools/vtoon_profile_helper.py) が各 lilToon マテリアル（`m_Parent` の継承を含む）とアトラス上のタイルを解析します。機能ごとに専用モジュールがあります（`scripts/common_tools/` の `vtoon_<feature>.py`、`scripts/vtoon_asi/` のシェーダー断片 `vtoon_<feature>_hlsl.hpp`）。
2. **識別** — ペッドのディフューズ `.ytd` の mip 0 に、キャラクター ID（`1..31`、主人公は `player_zero=1`、`player_one=2`、`player_two=3`）を持つ 8×4 の小さな透かしが入っています。ASI がこれを読み取り、対応する `[Char_N]` プロファイルを選びます。
3. **G バッファパス** — ペッドのディファード描画を VToon シェーダーに置き換え、マテリアルスロットと法線（lilToon の Normal Map 2nd を含む）を書き込み、GTA のぼやけたスキンパスを無効にします。
4. **オーバーレイパス** — GTA のライティングの後、フルスクリーンのパスでキャラクターのピクセルを lilToon のシェーディング（影、リム、MatCap、反射、輪郭線…）で照らし直します。半透明の `ped_alpha` 描画（髪先、メガネ）には対応するフォワードシェーダーを使います。
5. **ホットリロード** — ゲーム内で `F10` を押すと `GTAVVToon.ini` と PNG を再読み込みし、`F11` でデバッグパネルを表示・非表示にします。

## 2. 対応している lilToon 機能

| lilToon 機能 | GTA V での扱い | INI キー / ファイル |
| :--- | :--- | :--- |
| メインカラー / テクスチャ、静的 Emission | ディフューズアトラスに焼き込み（静的） | — |
| アニメーションする Emission（点滅・スクロール / 回転、Emission 1st / 2nd） | アトラスには焼かず、エミッションマップの帯から VToon パスが描画（キャラクターあたり最大 8 エフェクト）: `_EmissionBlink`、`_EmissionMap_ScrollRotate`、`_EmissionBlendMask` | `emis_png`, `emis_anim<n>`（`[Char_N]`）, `vtoon_emission_anim.py` |
| メインカラー 2nd / 3rd | lilToon と同じくアトラスに焼き込み：デカール（1 回だけ表示、角度、コピー / 反転、フリップブックの最初のコマ）、MSDF、合成マスク、通常 / 加算 / スクリーン / 乗算、アルファモード。UV0 のレイヤーのみで、ライティング無効分もライティングありとして焼き込みます | `vtoon_main_layers.py` |
| アルファカットアウト / 半透明 | カットアウトしきい値、フォワード `ped_alpha` シェーダー、Unity と同じ髪の深度書き込み、隣の不透明部分からのライト引き継ぎ、透明な部分を持つ衣装の三角形単位の分割。薄い透け生地(透けシャツ、タイツ)は不透明のまま、下にあるものをアルファに応じてテクセルに焼き込む(`blender_sheer_garment_layer.py`) | `cutoff`、`double_sided`、`[Global]` の `hair_zwrite`、`hair_unity_alpha`、`alpha_light_transfer`、`alpha_boost` |
| 影（1影 / 2影 / 3影） | ぼかし付きの Half-Lambert セル境界。lilToon と同じ順序で、2影は自身のアルファ（`shadow_2nd_alpha`）で混ざり、境界色（`shadow_border_color`、`shadow_border_range`）は影の縁を照らされた色へ明るくし、影の強さは最終色の混合にだけ使います | `shadow_color`、`shadow_border`、`shadow_blur`、`shadow_2nd_*`、`shadow_3rd_*`、`shadow_border_color`、`shadow_border_range`、`shadow_strength`、`shadow_main_strength`、`shadow_receive`、`shadow_post_ao` |
| 影の AO マップ / 強度マスク | `_ShadowBorderMask`（AO シフト付き）と `_ShadowStrengthMask` をキャラクターごとにまとめて格納 | `shadow_png` |
| 太陽の影（受け影） | GTA のカスケード太陽影を、同じキャラクターの小さな画面上の円で平均し、顔に四角い斑点が出ないようにします | `shadow_receive`、`[Global]` の `shadow_scale` |
| ライトの明るさ制限 | `_LightMinLimit` / `_LightMaxLimit` | `light_min_limit`、`light_max_limit` |
| リムライト | 境界、ぼかし、メインカラーとの合成付きのフレネルリム | `use_rim`、`rim_color`、`rim_border`、`rim_blur`、`rim_fresnel`、`rim_main_strength` |
| リムシェード | 暗くなるリム | `rim_shade_color`、`rim_shade_border`、`rim_shade_blur`、`rim_shade_fresnel` |
| 逆光ライト | 太陽の反対側を向いた薄い縁を透ける光 | `backlight_color`、`backlight_border`、`backlight_blur`、`backlight_directivity`、`backlight_view_strength`、`backlight_main_strength`、`backlight_receive_shadow` |
| MatCap | マスク付き MatCap テクスチャ。服やアクセサリーのスロットはそれぞれ自分の `_MatCapTex`（MatCap PNG のタイル）を使い、髪と肌は役割ごとの MatCap を使います。`_MatCapMainStrength` はメインカラーで色付けし、`_MatCapLod` はタイルをぼかします | `use_matcap`、`matcap_color`、`matcap_main_strength`、`matcap_tile`、`matcap_png` |
| MatCap 2nd | 合成モード、ライティング、影マスク、ピクセル単位マスク付きの 2 つ目の MatCap | `matcap2nd_*`（`color`、`blend`、`blend_mode`、`enable_lighting`、`shadow_mask`、`main_strength`、`tile`） |
| 反射 / スペキュラー | 滑らかさ、メタリック、反射率、トゥーンスペキュラー、合成モード、異方性（髪） | `reflection_*`、`specular_intensity`、`anisotropy` |
| 機能マスク | `_MetallicGlossMap`、`_MatCap2ndBlendMask`、`_ReflectionColorTex`、`_SmoothnessTex` をピクセル単位で（LUT PNG の右半分） | `lut_png` |
| ノーマルマップ | メインの `_BumpMap` は `.ydd` のマテリアルに入ります | — |
| ノーマルマップ 2nd | `_Bump2ndMap` のタイリング、`_Bump2ndScale`、`_Bump2ndScaleMask` を使った繰り返しディテール法線 | `bump2nd_png` |
| ラメ | マテリアル UV 上の lilToon のボロノイ式ラメ（アトラスの領域に合わせて再スケール）：色、タイリング、粒子サイズ、コントラスト、感度、ポストコントラスト、角度、ライト方向、ランダム色、メインカラーの強さ、ライティング、影マスク。Unity で HDR のきらめきがクリップされるのと同じように、明るく照らされた白い面の 2 倍で頭打ちになります。色テクスチャはピクセル単位で適用されるため、マテリアルの一部だけにラメを残すマスク（顔テクスチャ上の瞳のきらめき）はその位置に留まります。未対応：形状テクスチャ、スケールのランダム化、裏面マスク、アニメーション速度、UV1 | `glitter_*`（`color`、`tiling`、`size`、`contrast`、`sensitivity`、`post_contrast`、`angle`、`light_direction`、`random_color`、`main_strength`、`enable_lighting`、`shadow_mask`） |
| 宝石 (Gem) | lilToon の Gem を近似: 宝石色で染めた周囲の反射とファセットの輝き。専用の VToon スロットを持つマテリアルのみ。屈折した背景は再現しません（GTA V は VToon のパスに画面のコピーを渡さないため） | `gem_env_contrast`, `gem_particle_loop`, `gem_chromatic`, `gem_particle_strength` |
| 濡れ（雨・海・浅瀬） | アバターがゲーム標準のペドと同じように暗く、艶やかになります。雨はすべてのピクセルを濡らし、水は足元から濡れ高さまでを濡らし、水から上がると最も深く濡れた高さより下がゲーム自身の量に従って徐々に乾きます（深く泳いだ後でおよそ 1 分）。髪は 1 回だけ反映 | `[Global]` `rain_wetness` |
| ファー | G バッファパスのジオメトリシェーダーで lilToon のファーを生成：`_FurVector`（+ `_FurVectorTex`）、長さ、重力、ランダム化、`_FurLayerNum`、ノイズとそのタイリング、`_FurMask`、`_FurLengthMask`、根元の幅、ファーの AO とリム。カットアウト / 2 パスのシェーダーはカットアウトパスを使います。G バッファでは不透明（アルファ半分で切り抜き）、タッチは非対応 | `fur_png` |
| 輪郭線 | lilToon の幅（メートル）で描く画面空間の輪郭線、距離に応じて細くなります。エクスポーターで実ジオメトリの裏面法（任意）も使えます | `outline_color`、`outline_width`、`[Global]` の `outline*` |

顔の MatCap（目や唇のツヤ）は MatCap のままです。テカリのある MatCap を太陽のスペキュラーにするのは体の肌だけです。

**未対応:** UV1〜3 または MatCap UV のメイン 2nd/3rd レイヤー、ディゾルブ、視差、距離フェード、AudioLink、屈折（宝石が屈折させる背景を含む）、影色テクスチャ（`_ShadowColorTex` など）。

## 3. マテリアルスロット

各マテリアルにはスロット種別が割り当てられ、細かなシェーディングの扱い（肌の暖かみ、目や髪の処理）が決まります。

| `slot_type` | 用途 | `slot_type` | 用途 |
| :--- | :--- | :--- | :--- |
| `0` | 服 | `5` | 半透明の髪（`ped_alpha`） |
| `1` | 肌 | `6` | 爪 |
| `2` | 顔 | `7` | 金属 |
| `3` | 目 | `8` | 透明（ガラス、レンズ） |
| `4` | 髪 | | |

1 キャラクターに 16 スロット（`S` = 0〜15）があります。スロット 0〜8 は各種別の基本スロットです。同じ種別でも設定が大きく違うマテリアル（真鍮のボタンとマットなタイツはどちらも金属）は、空きスロット 9〜15 に自分の設定で入り、`slot_type` はそのまま保ちます。設定がほぼ同じで MatCap テクスチャも同じマテリアルは 1 つのスロットを共有します。独自の MatCap を持つ金属マテリアルは、真鍮プリセットではなくその MatCap とリム設定を使います。

## 4. `GTAVVToon.ini`

このファイルは GTA V フォルダー内の ASI の隣にあります。エクスポーターはビルドしたキャラクターの `[Char_*]` / `[Mat_*]` セクションだけを書き換え、ほかのキャラクターと `[Global]` の値はそのまま残します。

### `[Global]`

| キー | 既定値 | 意味 |
| :--- | :--- | :--- |
| `enabled` | `1` | `0` で VToon を無効化 |
| `daylight_scale` | `0.94` | 太陽光と空の光の全体の強さ |
| `min_world_lum` / `max_world_lum` | `0.25` / `0.86` | トゥーンシェーディングが使うシーンの明るさの範囲（夜を見やすく、昼を白飛びさせない） |
| `sun_soft_cap` | `0.96` | 直射日光のソフトな上限 |
| `ambient_boost` | `1.00` | 環境光の倍率 |
| `shadow_scale` | `0.85` | 受け影の強さ |
| `alpha_boost` | `1.00` | 半透明描画の不透明度の倍率 |
| `alpha_light_transfer` | `1` | 半透明部分が隣の不透明部分のライトを受け取る |
| `hair_zwrite` | `1` | 半透明の髪が Unity の lilToon と同じく深度を書き込む |
| `hair_unity_alpha` | `1` | 髪を Unity と同じく素のアルファで合成 |
| `outline` | `1` | 画面空間の lilToon 輪郭線 |
| `outline_distance` | `1` | `1`: lilToon の幅（メートル、距離で細くなる）、`0`: 固定の `outline_px` |
| `outline_px` | `1.5` | 1080p での固定幅、または距離モードでの上限（×2） |
| `outline_scale` | `1.0` | 距離モードで lilToon の幅に掛ける倍率 |
| `outline_depth` | `0.04` | 縁とみなす深度の段差 |
| `rain_wetness` | `1.00` | `0` = 雨でアバターが濡れない、`1` = ゲームがペドを濡らす強さと同じ（暗く、艶やか）、最大 `1.5` |
| `debug_hud` | `0` | 起動時にテストスイッチのパネルを表示（`F11` で切り替え） |
| `debug_mode` | `0` | 開発用のデバッグ表示 |

### `[Char_N]`

`name`（ペッドのモデル）、`lut_png`（マテリアルの領域 + 機能マスク）、`matcap_png`、`shadow_png`、`bump2nd_png`、`fur_png`, `emis_png` — ゲームフォルダーからの相対パス（`vtoon_profiles\…`）。存在しないマップは単にスキップされます。

### `[Mat_N_S]`

キャラクター `N` のマテリアルスロット `S` ごとに 1 セクションあり、セクション 2 の表のキーに加えて `color`、`slot_type`、`cutoff`、`double_sided` を持ちます。値は `.mat` から生成されます。次回のエクスポートで上書きされるため、編集は試すときだけにしてください（`F10` で再読み込み）。

## 5. テストとデバッグ

- **自動テスト** — `scripts/vtoon_asi/vtoon_autotest_run.ps1` が `GTAVVToon_autotest.ini` でストーリーモードを起動し（撮影リストは [`vtoon_autotest_default.ini`](../scripts/vtoon_asi/vtoon_autotest_default.ini)）、各主人公の顔と体を夜・日中・夕方に撮影して、PNG を `VRCAvatar2GTAV_Work/autotest_results/<timestamp>` にコピーします。
- **Animator 自動テスト** — `scripts/vtoon_asi/u2r/u2r_animator_autotest_run.ps1` が `GTAVAnimator_autotest.ini`（`GTAVVToon.asi` の隣）を実行します。撮影の合間にペドを固定しないため、エモート・ダンス・歩行をそのまま撮影できます。`[ShotN]` のキー: `model`（プレイヤーを任意のペドモデルに変更）、`npc`（1 つ以上のペドモデルをカンマ区切りでプレイヤーの前 4 m に出す）、`place = x, y, z, heading`、`move = walk | run | sprint | stop`、`follow = 1`（カメラがペドを追う）、`frame`、`azimuth`、`distance`、`wait_ms`、`hour`、`weather`、`wet_height`（メートル）、`log_cb`（定数バッファのダンプ）。PNG と `status.txt` はゲームフォルダ内の `output_dir` に出力されます。
- **デバッグパネル** — `debug_hud=1` または `F11` で、有効な VToon スイッチを表示します。
- **ビルド** — [`build_vtoon_asi.py`](../scripts/vtoon_asi/build_vtoon_asi.py) で ASI をコンパイルします。デプロイ時にゲームフォルダー内のコピーの SHA-256 を確認します。
