# GTA V Legacy（DX11）と Enhanced（DX12）での VToon：同じシェーダーをどう適用するか

[English](VTOON_DX11_VS_DX12.md) · [Português (BR)](VTOON_DX11_VS_DX12.pt-BR.md) · **日本語**

[VToon (Legacy)](VTOON.ja.md) に戻る · [デプロイ＆技術ガイド](DEPLOYMENT_GUIDE.ja.md)

lilToon 風のシェーディング自体は**ひとつのコード**です。`EvaluateLilToonSurface`（セルの段、MatCap、リム、リフレクション、グリッター、エミッション、アウトライン）は
`scripts/vtoon_asi/` にあり、Enhanced のプラグインも同じソースをコンパイルします（`enhanced/vtoon/vtoon_core_export.cpp`）。違うのは、各ゲームがそのコードを
ゲーム自身の描画の間にどう差し込ませてくれるか、したがって**入力がどこから来るか**です。このページは二つの仕組みと、シェーダーを変更するときに差が意味することを説明します。
内容はコードを読んで確認した事実です。Enhanced のハッシュとインデックスは GTA V Enhanced のビルド 1.0.1158.16 のものです。

## 1. 二つのプラグインの比較

| | Legacy（`GTAVVToon.asi`、Direct3D 11） | Enhanced（`VToonTrace.asi`、Direct3D 12） |
| :--- | :--- | :--- |
| 入口 | `D3D11CreateDevice*` へのトランポリン（`vtoon_detour.hpp`）。その後、デバイスと各コンテキストの COM vtable を書き換える | `D3D12Core.dll` を待ち、使い捨てのデバイスを作って、`ID3D12Device`・`ID3D12GraphicsCommandList`・パイプラインライブラリの**共有 vtable** を書き換える |
| フックするもの | `CreatePixelShader`、`CreateDeferredContext`、`PSSetShader`、`PSSetShaderResources`、`OMSetRenderTargets`、`Draw`、`DrawIndexed`、`DrawInstanced`、`ExecuteCommandList` | デバイス：`CreateGraphicsPipelineState`、`CreateRootSignature`、`CreateCommandList`、`CreateRenderTargetView`。リスト：`DrawIndexedInstanced`、`DrawInstanced`、`SetPipelineState`、`OMSetRenderTargets`、`IASetVertexBuffers`、`RSSetViewports`、`SetGraphicsRootSignature`、`SetGraphicsRootDescriptorTable`、`SetDescriptorHeaps`、`Reset`。パイプラインライブラリの読み込みメソッド |
| ゲームのシェーダーの認識 | ゲームがピクセルシェーダーを作るときに `D3DReflect` で cbuffer・ローカル変数・テクスチャを読み、分類する（`PedGbufStandard`、`PedGbufHairCutout`、`PedGbufHairA2C`、`PedForwardAlpha`、`DirectionalLighting`、`LocalLight` など） | **頂点シェーダーとピクセルシェーダーのハッシュの組**の表に、頂点ストライドとパイプラインのレンダーターゲット形式を組み合わせる（`vtoon_live.hpp` の `PassFor`）。不透明ペド＝`B8G8R8A8` ターゲット3つでストライド72または64、半透明ペド＝`SRC_ALPHA` ブレンドの5ターゲット、太陽光パス＝`R16G16B16A16F` 1ターゲット上の既知の3つのピクセルシェーダーハッシュ |
| キャラクターの認識 | 拡散アトラスの mip 0 に 8x4 の透かしがある。小さな GPU プローブパス（`vtoon_probe.hpp`）が常駐する各アトラステクスチャの署名を一度読み、結果をキャッシュする | 同じ透かしを**ピクセルシェーダーの中**で読む（`vtoon_id.hlsli` の `VToonCharacterId`）。描画をやり直し、アトラスがアバターのものでなければシェーダーが破棄する |
| 専用リソース | 空いているスロットに追加の SRV/CBV を結びつける（`t19` 照明済みシーンのコピー、`t20` マスク、`b12` 髪の分割など） | GTA V Enhanced は**バインドレスのデスクリプタヒープと3つのデスクリプタテーブルのルートシグネチャ**を使う。プラグインは各ルートシグネチャをコピーし、**`space3` の専用ルートパラメーター**（定数、ルート SRV、ルート UAV）を追加して、GPU 仮想アドレスで指す |
| 描画の差し替え | その描画自体のピクセルシェーダー（多くはブレンド状態も）を入れ替える。または作業用ターゲットに描き直す | VToon のピクセルシェーダーと拡張ルートシグネチャを持つ**ゲームの PSO のコピー**（深度テスト EQUAL、深度書き込みなし）を作り、ゲーム自身の描画の後にそれで描画をやり直す |
| 照明パス用のピクセル単位データ | G バッファパスで書く追加のレンダーターゲット（`VToonMaskRT`） | early-depth-stencil のピクセルシェーダー（`MainMaskOnly`、`vtoon_mask.hlsl`）がルート UAV 経由で書く**1ピクセル32バイトの生バッファ**。フレームタグはバッファ内に置く |
| スレッド | 即時コンテキスト1つと遅延コンテキスト | コマンドリストは複数スレッドで記録され、スレッド間を移ることがある。プラグインはリストをキーにした表を持ち、スレッドローカルな状態は使わない（`vtoon_recorder.hpp`） |
| 描画コールバックから読めないゲームのデータ | ScriptHookV スレッド：カメラ角度、時刻、屋内、FOV、ニアクリップ | 同じ。ScriptHookV スクリプト（`vtoon_scene.hpp`）がアトミック変数に取り込み、描画フックが読む |

## 2. フレームをパスごとに見る

```
                 Legacy (DX11)                                   Enhanced (DX12)
G バッファ(ペド)  MainPedGBuffer がペドのシェーダーを置き換える：   ゲームのペド描画が先に走り、プラグインがそれを
                 アルベド、法線(+バンプ)、スペキュラー、          MainMaterial（ローカルライト用アルベド、スペキュラー0）と
                 自前の自然/人工 AO、マスク RT                    MainMaskOnly（マスクバッファへ1ピクセル32 B）で描き直す
太陽光           ゲームのパスが走り、その後オーバーレイ            ゲームの DirectionalLighting 描画が走り、その後その PSO の
                 (MainDeferredOverlay) がキャラクターの            コピー（こちらのピクセルシェーダー、ブレンド OFF）が
                 ピクセルの上に描く                               キャラクターのピクセルの上に描く（他のピクセルは破棄）
ローカルライト    ポイント/スポットのボリュームが G バッファに加算  同じ。ただし MainMaterial が書いたアルベドに対して
半透明           MainForwardAlpha（＋光の転送）                    VTOON_FORWARD 付きの MainMaterial（＋光の転送）
```

### Legacy の要点
1. ペドの G バッファ描画を VToon のシェーダーが置き換える。アルベド、バンプ後の法線、頂点カラーとゲームの定数から計算する**自前のオクルージョン項**（`vertAo * globalScalars...`）を求め、
   キャラクター ID・スペキュラー強度・アトラス uv をマスクのレンダーターゲットに書く。
2. ゲームの平行光の後、オーバーレイが**自前の G バッファ**（アルベド、法線、スペキュラー、AO）とマスクを読み、共有コアでシェーディングして結果を書く。
3. 半透明の髪と服は `MainForwardAlpha` を通る。不透明な隣接部分の照明済みシーンをコピー（`t19`）して、光を転送できるようにする。

### Enhanced の要点
1. ゲームのペド描画は通常どおり行われ、プラグインがそのパイプラインのコピーで描き直す。`MainMaterial`（不透明版）はゲームのローカルライトが読むアルベド（とスペキュラー0）を書き、
   `MainMaskOnly` はオーバーレイが必要とするもの（アルベド、深度、アトラス uv、法線マップ適用後の法線、役割フラグ）を保存する。濡れは両方でアルベドに適用する。
2. オーバーレイは、こちらのピクセルシェーダーを持つゲームの `DirectionalLighting` パイプラインのコピー。入力はマスクバッファ**に加えてゲーム自身の G バッファのチャンネル**：
   `t15` のオクルージョン、`t16` のステンシル、`t17` の深度、そのパスの定数バッファ `b4`（misc）と `b5`（照明）。マスクにないものはそこから取る。
3. 半透明部分は `VTOON_FORWARD` 付きの `MainMaterial` を使い、ペド描画の `b2`、`b5`、`b6`、`b7`、`b9`（行列、misc、照明、ペド定数、水）を読む。

## 3. シェーダーを変えるときに差が意味すること

| シェーディングの入力 | Legacy | Enhanced | 結果 |
| :--- | :--- | :--- | :--- |
| アルベド | G バッファ（自前） | マスクバッファ | 同じ値。**Enhanced の G バッファのアルベドはローカルライトにしか使われない** |
| 法線 | G バッファ（自前、バンプ付き） | マスクバッファ（`MainMaskOnly` で法線マップ適用） | 同じ |
| 自然/人工 AO | G バッファのパスで計算。**人工 AO は屋外で 0** | ゲーム自身のチャンネル（`t15`） | 補正が必要：人工項への「ドアのゲート」 |
| スペキュラーマスク | ペドのスペキュラーマップから（濡れはそこに加算） | ゼロ | 元のマスクができるまで濡れ光沢は移植できない |
| 太陽色と環境光 | Legacy の照明グローバルの `b5/b6` | 照明パスの `b5`（環境光はインデックス 43〜49） | 同じ定数で、レジスターが違う |
| 露出 | `misc[14].z` | `b4[14].z` | 同じ |
| カメラレンズ、時刻、屋内フラグ | ScriptHookV スレッド | ScriptHookV スレッド（`vtoon_scene.hpp`） | 同じ |
| 濡れ（雨、水） | `gDynamicBakesAndWetness.z`（cb5）、`pedPadBefore[0]`（cb13） | ペド描画の `b7[3].z` と `b9[0]`。二つの定数バッファのダンプを比べて発見 | 意味は同じでレジスターが違う |
| 半透明パスのローカルライト | フォワードライトリストのループ | なし | 未対応 |
| 半透明パスの太陽の影 | パス内でカスケードシャドウマップをサンプル | 定数 1 | 未対応 |

経験則：
- **コアは共有**です。`EvaluateLilToonSurface`（とそれが include する `*_hlsl.hpp`）の変更は両方のゲームに届き、オーバーレイ・G バッファ・マスクの変更はゲームごとです。
- **Legacy が自分で書く値は、Enhanced ではゲームのチャンネルから再構成する必要があります。** 数値が Enhanced だけでおかしいときは、まず入力を比べてください
  （Legacy の `debug_mode` はオクルージョン項を表示し、Enhanced の `def_cb_probe` はマテリアルごとの平均をログに出します）。
- Enhanced は**ルートパラメーター**なしではシェーダーにリソースを追加できません（`vtoon_gen9.hpp`）。新しいバッファごとに `Extend` / `ExtendDeferred` のスロット、`Draw` / `DrawNonIndexed` での結びつけ、
  オフラインテストのルートシグネチャ（`vtoon_link_test.hpp`）への追加が必要です。16 DWORD の `Lighting` 定数ブロックは満杯で、空きビットは `reservedTwo`（`overlayFlags`）とそのパスが読まないフィールドにあります。
- シェーダーのハッシュ、頂点ストライド、ターゲット形式は**ゲームの特定ビルド専用**です。ゲームの更新でハッシュが動くことがあり、その場合プラグインはそのパスを認識しなくなるだけです。

## 4. テストとデバッグのツール

| | Legacy | Enhanced |
| :--- | :--- | :--- |
| ゲーム内で設定を再読込 | `F10`（`GTAVVToon.ini`） | `F10`（`VToonTrace.ini`、ログ `VToonTrace_reload.log`） |
| デバッグ表示 | `debug_mode`（複数の表示。例：5 はオクルージョン項）、`F11` パネル | `view_debug`（マスクのタグ）、`def_cb_probe`（マテリアルごとの平均を `VToonTrace.log` に）、定数バッファのプローブ（`probe-cb`） |
| 自動撮影 | `vtoon_autotest.hpp`（ScriptHookV）、ini のショット | `EnhancedModelSwitch.asi` のシーン（`place`、`hour`、`frame`）。同種の ini で駆動 |
| オフライン検証 | なし | `build_trace.bat` が DXC で全シェーダーをコンパイルし、WARP で D3D12 デバッグレイヤーを走らせる（`build_three.bat`） |
