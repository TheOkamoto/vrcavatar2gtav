# GTA V Legacy（DX11）と Enhanced（DX12）での VToon：同じシェーダーをどう適用するか

[English](VTOON_DX11_VS_DX12.md) · [Português (BR)](VTOON_DX11_VS_DX12.pt-BR.md) · **日本語**

[VToon (Legacy)](VTOON.ja.md) に戻る · [デプロイ＆技術ガイド](DEPLOYMENT_GUIDE.ja.md)

lilToon 風のシェーディングのコアは**ひとつのコード**です。`EvaluateLilToonSurface`（セルの段、MatCap、リム、リフレクション、グリッターなど）は
`scripts/vtoon_asi/vtoon_shaders_hlsl.hpp` にあり、Enhanced のプラグインも同じソースをコンパイルします（`enhanced/vtoon/vtoon_core_export.cpp`）。アニメーションするエミッションと
アウトラインはコアに**含まれません**。各ゲームのオーバーレイが加えます（Legacy は `vtoon_emission_anim_hlsl.hpp` とオーバーレイ、Enhanced は `vtoon_emission_gen9.hlsli` と `vtoon_deferred.hlsl`）。
違うのは、各ゲームがそのコードをゲーム自身の描画の間にどう差し込ませてくれるか、したがって**入力がどこから来るか**です。このページは二つの仕組みと、シェーダーを変更するときに差が意味することを説明します。
内容はコードを読んで確認した（コードと突き合わせて監査した）事実です。Enhanced のハッシュとインデックスは GTA V Enhanced のビルド 1.0.1158.16 のものです。

## 1. 二つのプラグインの比較

| | Legacy（`GTAVVToon.asi`、Direct3D 11） | Enhanced（`VToonTrace.asi`、Direct3D 12） |
| :--- | :--- | :--- |
| 入口 | `D3D11CreateDevice*` へのトランポリン（`vtoon_detour.hpp`）。その後、デバイスと各コンテキストの COM vtable を書き換える。`Flush` の後は 6 つの `Draw*` メソッドに `d3d11.dll` へのインラインデトゥールも付ける | `D3D12Core.dll` を待ち、`D3D12CreateDevice` を呼び（アダプターのデバイス、ゲームが使うものと同じ）、`ID3D12Device`・`ID3D12GraphicsCommandList`・パイプラインライブラリの**共有 vtable** を書き換える |
| フックするもの | デバイス：`CreateBuffer`、`CreatePixelShader`、`CreateDeferredContext(1)`、`GetImmediateContext(1)`。コンテキスト：`PSSetShader`、`Draw`、`DrawIndexed`、`DrawInstanced`、`DrawIndexedInstanced`、2 つの間接描画、`ClearState`、`Flush`、`ExecuteCommandList`。スワップチェーン：ScriptHookV の present コールバックが未登録のときの `Present`。バインディングはフックせず、**描画時に読み戻す**（`PSGetShaderResources`、`OMGetRenderTargets`） | デバイス：`CreateGraphicsPipelineState`、`CreateRootSignature`、`CreateCommandList`、`CreateRenderTargetView`。リスト：`DrawIndexedInstanced`、`DrawInstanced`、`SetPipelineState`、`OMSetRenderTargets`、`IASetVertexBuffers`、`RSSetViewports`、`SetGraphicsRootSignature`、`SetGraphicsRootDescriptorTable`、`SetDescriptorHeaps`、`Reset`。パイプラインライブラリの 2 つの読み込みメソッド |
| ゲームのシェーダーの認識 | ゲームがピクセルシェーダーを作るときに `D3DReflect` で cbuffer の名前と変数、バインドされたリソース、入出力パラメーターの数を読み、分類する（`PedGbufStandard`、`PedGbufHairCutout`、`PedGbufHairA2C`、`PedForwardAlpha`、`DirectionalLighting`、`LocalLight` など） | **（頂点シェーダー、ピクセルシェーダー）のハッシュの組**の表に、頂点ストライドとパイプラインのレンダーターゲット形式を組み合わせる（`PassFor`、`vtoon_live.hpp`）。不透明ペド＝5 ターゲット（`B8G8R8A8` が 4 つと `R16G16_FLOAT` が 1 つ）、深度 `D32S8`、ブレンドなし、ストライド 72 または 64、`VToonTrace.txt` に載っているメッシュ。半透明ペド＝`SRC_ALPHA` ブレンドの 5 ターゲット（`CompatibleAlpha`）。太陽光パス（`IsDeferredLightingMatch`）＝`R16G16B16A16F` 1 ターゲット上のハッシュの組、`D32S8`、ブレンドなし。ini の `deferred_pass` が既知の 3 組のうちどれを受け入れるかを選ぶ（既定は 2 組） |
| キャラクターの認識 | 拡散アトラスの mip 0 に 8x4 の透かしがある。小さな GPU プローブパス（`vtoon_probe.hpp`）が常駐する各アトラステクスチャの署名を一度読み、結果をキャッシュする | 同じ透かしを**ピクセルシェーダーの中**で読む（`vtoon_id.hlsli` の `VToonCharacterId`）。アトラスがアバターのものでなければ `MainMaterial` は描画を破棄し、`MainMaskOnly` は何も書かずに戻る（`[earlydepthstencil]` は `discard` を禁じる） |
| 専用リソース | 空いているスロットに追加の SRV/CBV を結びつける（`t19` 照明済みシーンのコピー、`t20` マスク、`b12` 髪の分割など） | GTA V Enhanced は**バインドレスのデスクリプタヒープ**を使う。ペドのパスのルートシグネチャは 3 つのデスクリプタテーブル、太陽光パスは 2 つ。プラグインは各ルートシグネチャをコピーし、**`space3` の専用ルートパラメーター**（値渡しのルート定数、GPU 仮想アドレスで指すルート SRV とルート UAV）と静的サンプラー `s0, space3` を追加する |
| 描画の差し替え | その描画自体のピクセルシェーダー（多くはブレンド状態も）を入れ替える。または作業用ターゲットに描き直す | VToon のピクセルシェーダーと拡張ルートシグネチャを持つ**ゲームの PSO のコピー**を作る。不透明ペド：ゲームの描画が先に走り、コピーがそれを描き直す（深度テスト EQUAL、深度書き込みなし）。半透明ペド：ゲームの描画はアルファと他のターゲットだけを書くコピーに置き換わり、次に髪のコピー（深度書き込みあり、ゲームの深度関数）、最後に VToon のコピー（深度書き込みなし）。太陽光：こちらのピクセルシェーダーを持つコピー、深度テストとブレンドは OFF |
| 照明パス用のピクセル単位データ | G バッファパスで書く追加のレンダーターゲット（`VToonMaskRT`、`R32G32B32A32_FLOAT`） | `MainMaskOnly`（`vtoon_mask.hlsl`、`[earlydepthstencil]`）がルート UAV 経由で書く**1ピクセル32バイトの生バッファ**。フレームタグはバッファ内に置く |
| スレッド | 即時コンテキスト1つと遅延コンテキスト | コマンドリストは複数スレッドで記録され、スレッド間を移ることがある。プラグインはリストをキーにした表を持ち、スレッドローカルな状態は使わない（`vtoon_recorder.hpp`） |
| 描画コールバックから読めないゲームのデータ | ScriptHookV スレッドが取り込むのはカメラの **FOV とニアクリップだけ**（距離アウトライン用）で、オートテストも動かす。カメラのレイは GPU から、屋内フラグはステンシルと `globalScalars2.z` から、時刻は使わない | ScriptHookV スクリプト（`vtoon_scene.hpp`）がカメラ角度、時刻、屋内フラグ、FOV、ニアクリップをアトミック変数に取り込み、描画フックが読む（シェーダーは GPU からのカメラ前方ベクトルを優先する） |

## 2. フレームをパスごとに見る

```
                 Legacy (DX11)                                   Enhanced (DX12)
G バッファ(ペド)  MainPedGBuffer がペドのシェーダーを置き換える：   ゲームのペド描画が先に走り、プラグインがそれを
                 アルベド、法線(+バンプ)、自前の自然/人工 AO、     MainMaterial（ローカルライト用アルベド、スペキュラー0）と
                 マスク RT                                        MainMaskOnly（マスクバッファへ1ピクセル32 B）で描き直す
太陽光           ゲームのパスが走り、その後オーバーレイ            ゲームの DirectionalLighting 描画が走り、その後その PSO の
                 (MainDeferredOverlay) がキャラクターの            コピー（こちらのピクセルシェーダー、ブレンド OFF）が
                 ピクセルの上に描く                               キャラクターのピクセルの上に描く（他のピクセルは破棄）
ローカルライト    ポイント/スポットのボリュームが G バッファに加算  同じ。ただし MainMaterial が書いたアルベドに対して
半透明           MainForwardAlpha（＋任意の光の転送）              VTOON_FORWARD 付きの MainMaterial（＋任意の光の転送）
```

### Legacy の要点
1. ペドの G バッファ描画を VToon のシェーダーが置き換える。アルベド、バンプ後の法線、頂点カラーとゲームの定数から計算する**自前のオクルージョン項**（`vertAo * globalScalars...`）を求め、
   キャラクター ID とスペキュラー強度（`.x`）、深度、アトラス uv をマスクのレンダーターゲットに書く。
2. ゲームの平行光の後、オーバーレイが**自前の G バッファ**（アルベド、法線、AO。スペキュラーのチャンネルが運ぶのはゲームの太陽の影の `.w` だけ）とマスクを読み、共有コアでシェーディングして結果を書く。
3. 半透明の髪と服は `MainForwardAlpha` を通る。不透明な隣接部分の照明済みシーンをコピー（`t19`）して、光を転送できるようにする。

### Enhanced の要点
1. ゲームのペド描画は通常どおり行われ、プラグインがそのパイプラインのコピーで描き直す。`MainMaterial`（不透明版）はゲームのローカルライトが読むアルベド（とスペキュラー0）を書き、
   `MainMaskOnly` はオーバーレイが必要とするもの（アルベド、深度、アトラス uv、法線マップ適用後の法線、役割フラグ）を保存する。濡れは両方でアルベドに適用する。
2. オーバーレイは、こちらのピクセルシェーダーを持つゲームの `DirectionalLighting` パイプラインのコピー。入力はマスクバッファ**に加えてゲーム自身の G バッファのチャンネル**：
   `t14.w` の太陽の影、`t15` のオクルージョン、`t16` のステンシル、`t17` の深度、そのパスの定数バッファ `b4`（misc）と `b5`（照明）。マスクにないものはそこから取る。
3. 半透明部分は `VTOON_FORWARD` 付きの `MainMaterial` を使い、ペド描画の `b2`、`b5`、`b6`、`b7`、`b9`（行列、misc、照明、ペド定数、水）を読む。

## 3. シェーダーを変えるときに差が意味すること

| シェーディングの入力 | Legacy | Enhanced | 結果 |
| :--- | :--- | :--- | :--- |
| アルベド | G バッファ（自前） | マスクバッファ | 同じ値。**Enhanced の G バッファのアルベドはローカルライトにしか使われない**（屋外ではゲインなし、屋内ではゲインあり） |
| 法線 | G バッファ（自前、バンプ付き） | マスクバッファ（`MainMaskOnly` で法線マップ適用） | 同じ |
| 自然/人工 AO | G バッファのパスで計算。**人工 AO は屋外で 0** | ゲーム自身のチャンネル（`t15`） | 補正が必要：人工項への「ドアのゲート」 |
| スペキュラーマスク | ペドのスペキュラーマップ×強度。マスクの `.x` で運ぶ（濡れはそこに加算） | ゼロ | 元のマスクができるまで濡れ光沢は移植できない |
| 太陽色と環境光 | `b3` の `lighting_globals`（環境光はインデックス 43〜49）と `b11` の `lighting_locals` | 太陽光パスの `b5`（環境光はインデックス 43〜49） | 同じ定数で、レジスターが違う |
| 露出 | `b2` の `misc_globals`、`miscRaw[14].z`（旧レイアウトでは `[13].z`） | `b4[14].z` | 同じ値 |
| 太陽の影 | ゲームが解決したカスケードを G バッファのスペキュラー `.w` から取り、円盤状にぼかす | `t14.w` を同じ円盤でぼかす。**顔はその半分を受ける**（Gen9 のカスケードはより鮮明） | 正午の口まわりの顔のしみ |
| カメラレンズ、屋内フラグ | ScriptHookV（レンズだけ）。屋内はステンシルと `globalScalars2.z` | ScriptHookV スクリプト（`vtoon_scene.hpp`）。屋内はスクリプトのフラグとステンシル | 1 章を参照 |
| 濡れ（雨、水） | `gDynamicBakesAndWetness.z`（`more_stuff`、`b5`）、`pedPadBefore[0]`（`b13`） | ペド描画の `b7[3].z` と `b9[0]`。二つの定数バッファのダンプを比べて発見 | 意味は同じでレジスターが違う |
| 半透明パスのローカルライト | フォワードライトリストのループ | なし | 未対応 |
| 半透明パスの太陽の影 | パス内でカスケードシャドウマップをサンプル | Legacy の `SampleForwardCsmShadow` をゲーム自身のカスケード上で実行（`vtoon_sunshadow_gen9.hlsli`: `t14` の4カスケード、8サンプル、傾斜に応じたバイアス）。Legacy と同じく**既定はオン**。ini の `translucent_sun_shadow = 0` で以前のように太陽光で照らす | 対応済み |

経験則：
- **シェーディングのコアは共有**です。`EvaluateLilToonSurface`（とそれが include する `*_hlsl.hpp`）の変更は両方のゲームに届き、オーバーレイ・G バッファ・マスク・エミッション・アウトラインの変更はゲームごとです。
- **Legacy が自分で書く値は、Enhanced ではゲームのチャンネルから再構成する必要があります。** 数値が Enhanced だけでおかしいときは、まず入力を比べてください
  （Legacy の `debug_mode` はオクルージョン項を表示し、Enhanced の `def_cb_probe` はマテリアルごとの平均をログに出します）。
- Enhanced は**ルートパラメーター**なしではシェーダーにリソースを追加できません（`vtoon_gen9.hpp`）。新しい専用バッファごとに `Extend` / `ExtendDeferred` のスロットと `Draw` / `DrawNonIndexed` での結びつけが必要です。
  オフラインの結合テストは `Extend` を通してルートシグネチャを作るので専用スロットは自動で入り、`vtoon_link_test.hpp` を変えるのはシェーダーが新しい**ゲーム側**リソース（`space0` / `space1`）を読み始めるときだけです。
  16 DWORD の `Lighting` 定数ブロックは満杯で、空きビットは `reservedTwo`（`overlayFlags`）とそのパスが読まないフィールドにあります。
- シェーダーのハッシュ、頂点ストライド、ターゲット形式は**ゲームの特定ビルド専用**です。ゲームの更新でハッシュが動くことがあり、その場合プラグインはそのパスを認識しなくなるだけです。

## 4. テストとデバッグのツール

| | Legacy | Enhanced |
| :--- | :--- | :--- |
| ゲーム内で設定を再読込 | `F10`（`GTAVVToon.ini`） | `F10`（`VToonTrace.ini`、ログ `VToonTrace_reload.log`） |
| デバッグ表示 | `debug_mode`（複数の表示。例：5 はオクルージョン項）、`F11` パネル | `view_debug`（マスクのタグ）、`def_cb_probe`（マテリアルごとの平均を `VToonTrace.log` に）、定数バッファのプローブ（`probe-cb`） |
| 自動撮影 | `vtoon_autotest.hpp`（ScriptHookV）が自分で撮影して PNG を保存 | `EnhancedModelSwitch.asi`（`enhanced/asi/enhanced_model_switch.cpp`）が ini（`place`、`hour`、`frame`）からモデル切替・テレポート・カメラ向けを行う。撮影は外部のスクリプト |
| オフライン検証 | `build_test.bat` と `vtoon_compile.cpp` が Legacy のシェーダーを DXC でコンパイルし、WARP で `vtoon_smoke` を走らせる。`scripts/common_tools/test_mod_suite.py` | `build_trace.bat` が DXC で全シェーダーをコンパイルし、WARP で `vtoon_trace_test` を走らせる。D3D12 デバッグレイヤーで走らせるには `VTOON_D3D12_DEBUG=1` を設定 |
