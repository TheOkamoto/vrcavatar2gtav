# Unity Editor UI ガイド (`VRCAvatar2GTAV Exporter`)

**言語 / Language / Idioma:** [English](UNITY_UI_GUIDE.md) | [Português (BR)](UNITY_UI_GUIDE.pt-BR.md) | **日本語** | [技術ガイド](DEPLOYMENT_GUIDE.ja.md) | [README](../README.ja.md)

**`VRCAvatar2GTAV Exporter`** ウィンドウは、BOOTH / VRChat 向けアバターを GTA V Legacy へ変換・導入する全工程を Unity Editor (`2022.3+`) 内で完結できる GUI です。特定のキャラクター名をハードコードせず、**あらゆる人型アバター**（しなの・ミルティナ・アイリ・マヌカ・ショコラなど）に対応しています。

![Unity Editor 全体画面](images/unity_editor_overview.png)

---

## 1. プラグインのインストールと起動方法

1. `VRCAvatar2GTAV.unitypackage` をダブルクリックして Unity プロジェクトへインポートするか、CLI で非破壊インストールを実行します:
   ```bash
   python unity_plugin/install_unity_plugin.py --unity-project "/path/to/MyUnityProject"
   ```
   > **クリーンアップ付きアップデート:** `install_unity_plugin.py` は `Assets/VRCAvatar2GTAV/` 内の廃止済みファイル・古いフォルダ・孤立 `.meta` を自動整理しつつ、ローカルの `vrc2gtav.cfg` やカスタム `.json`/`.cfg` 設定は保持します。
2. Unity 上部メニューから **`Tools > VRCAvatar2GTAV > Export Avatar to GTA V`** を開きます。
3. 好みに応じて Inspector / Hierarchy の隣へタブをドッキングできます。右上の **`Language`** からいつでも **`Auto`** / **`English`** / **`Português`** / **`日本語`** を切り替えられます。

---

## 2. 共有モードと主人公別タブ切り替え

<div align="center">
<table>
  <tr>
    <td align="center" width="50%">
      <img src="images/unity_exporter_top.png" alt="共有モードとアバター選択" width="440"><br>
      <sub><b>共有モード＆アバター選択</b></sub>
    </td>
    <td align="center" width="50%">
      <img src="images/unity_exporter_tabs.png" alt="主人公別タブモード" width="440"><br>
      <sub><b>主人公別タブ (複数アバター一括出力)</b></sub>
    </td>
  </tr>
</table>
</div>

### アバター指定 (`Avatar Source`)
> **Dynamic Bone には対応していません。** VRChat で非推奨のアセットです。選択したアバターに `DynamicBone` コンポーネントがあると、画面にエラーが表示されビルドボタンは無効になります。`VRChat SDK > Utilities > Convert DynamicBones To PhysBones` で変換してください。`.zip`・`.unitypackage`・`.unity` を指定した場合はビルド開始時に確認し、同じメッセージで停止します。

- **ドラッグ＆ドロップ領域:** Hierarchy 上の `GameObject`、`.prefab`、`.unity` シーン、`.zip`、`.unitypackage` をそのままドロップできます。
- **`Unity Object` / `Scene Avatars...`:** 現在開いている `.unity` シーン内のアバターを一覧からすぐ選択できます。
- **`Browse Archive/Scene...`:** 外部の `.unity` シーン・`.prefab`・`.zip`・`.unitypackage` をファイル選択ダイアログで指定します。
- **自動保存ガード:** **`Auto-save scene before Start`** を有効にするか、黄色い警告が出た際に **`Save Scene Now`** を押すことで、Blender / Python 側が最新の衣装オンオフ・Modular Avatar 設定・マテリアル・Scale を読み取れるようになります。
- **三角形数と GTA V 予算:** アバターを選択すると、`Source Path` の下に有効なメッシュの三角形数が表示されます（2 秒ごとに更新されるため、Hierarchy で衣装を非表示にすると数値が下がります）。VRChat の *Very Poor* 基準（`70,000`、上限なし）と GTA V の ped 予算（約 `310,000`）も併記されます。予算を超えると黄色になり、エクスポーターがアクセサリーや衣装を自動削減（ディテールが失われます）し、それでも収まらない場合はエラーで停止します。予算の 2 倍を超えると赤色になります。先に Unity でアバターを軽くするとディテールを保てます。

### 導入先の主人公スロット (`GTA V Protagonist Destinations`)
- **`Michael De Santa (`player_zero`)`**、**`Franklin Clinton (`player_one`)`**、**`Trevor Philips (`player_two`)`** から置換対象を選択します。
- **1 人だけの安全入れ替え:** 1 人のみにチェックを入れて 4 番目のタブオプションをオフのまま実行すると、**他の導入済み主人公 Mod を維持したまま対象 1 人だけを入れ替えられます**。
- **`Per-Protagonist Tabs (Batch export 2-3 different avatars at once)`:** Michael・Franklin・Trevor それぞれに独立した設定タブ（`[OK]` 設定済み / `[!]` 未設定）と **`Copy From...`** を表示します。実行時に `configs/active_multi_slots.json` を生成し、[`universal_gtav_builder.py`](../scripts/common_tools/universal_gtav_builder.py) `--slots-json` で一括ビルド＋1 回の RPF7 再パックを行います。

### メインストーリーのキャラクター（NPC）
- 主人公の下にある **`メインストーリーのキャラクター`** を開き、置き換えたいキャラクターにチェックを入れます（ラマー、アマンダ、トレイシー、ジミー、レスター、デイヴ・ノートンなど、リストは 24 人）。チェックしたキャラクターごとにアバターを選ぶタブが追加され、ゲーム用（`ig_*`）とカットシーン用（`cs_*`）の両方のモデルが置き換わります。
- ストーリーキャラには **Expression Menu がありません**。アバターのループする小物（羽・リング・ヘイローなど）だけを出力し、シーンで非表示にした衣装パーツはゲームに入りません。アニメーターの欄にその旨の注記が出ます。

### シーンファイル内のアバターを選ぶ
`.unity` シーンファイルを選ぶ（ドラッグまたは参照ボタン）と、**`シーン内のアバターを選択`** ウィンドウが開き、シーン内のアバターが一覧（絞り込みとスクロール付き）で表示されます。使うアバターをクリックしてください。選ぶまでエクスポーターは注記付きで停止したままです。ウィンドウを閉じた場合は **`このシーンからアバターを選択...`** を押すと再び開きます。

### 必須の Unity パッケージ: NDMF と Modular Avatar
シーン・Prefab・プロジェクトフォルダからビルドするには、Unity プロジェクトに **NDMF**（`nadena.dev.ndmf`）と **Modular Avatar**（`nadena.dev.modular-avatar`）が必要です（パッケージとして VRChat Creator Companion / `Packages` フォルダ、または `Assets/` 直下）。どちらかが無い場合は、不足しているパッケージ名を示すメッセージでビルドを停止します。`.zip`・`.unitypackage` などの圧縮ファイルに入ったアバターは配布されたまま出力され、どちらも不要です。

---

## 3. テクスチャ・RPF7 容量制御・エクスポート設定

![エクスポートオプション・ツール設定・バニラ復元](images/unity_exporter_options.png)

### テクスチャと解像度 (`Avatar Textures & Resolution`)
- **`Texture Atlas Resolution`:** `512`、`1024`、`2048 px (Standard 2K)`（既定の `--mips 1` 単一ミップ `.ytd`）、`4096`、`8192`（最も鮮明で重い設定。メモリ使用量が増え、ファイルが収まらない場合は `4096` に縮小）を選択可能（`-` / `+` ボタン付き）。
- **`Normal Map Resolution`:** `Auto`、`Off (64 px)`、`256`、`512`、`1024`。
- **`他の衣装 (超過時のみ)`:** `Auto (1024 px)`、`512`、`1024`、`2048 (only near 4 GiB)`。通常は全衣装がフル解像度のままで、`x64v.rpf` に収まらない場合にのみこのサイズが使われます。推定容量はリアルタイムで表示されます。
- **`Avatar Material Textures (Swap / Choose)`:** マテリアル単位の `_MainTex` / `_BaseMap` 確認・差し替えや **`Global Texture Override`**、**`Refresh`** / **`Reset All`** を行えます。

### エクスポート詳細設定 (`Export Options`)
- **`Deploy built RPFs to GTA V mods/ folder`:** RPF 再パックおよび `.asi` / `.ini` プロファイル配置まで自動で実施します。
- **`バックアップなし` (詳細オプション):** 既定ではオフです。デプロイが `x64v.rpf`、`x64e.rpf`、DLC の `dlc.rpf` を上書きする前に、古いファイルを `backups/` にコピーします。このチェックボックスはそのコピーを省略します (容量と時間を節約できますが、元のファイルは復元できません)。コマンドに `--no-backup` が追加されます。バニラの主人公に戻ってしまうことへの保護は、どちらの場合も有効です (導入ガイド 6.1 参照)。
- **`同時に構築するスロット数`:** 複数スロットのビルドで同時に作るアバタースロット数です。`自動（推奨）` は CPU コア数と空き RAM から最大 3 スロットを同時に構築し、重ねるのが安全でない場合は 1 つずつに戻します。1・2・3・4・6・8 から選べます。**リスク:** 1 スロットはピーク時に約 5 GB の RAM を使うことがあり（大きなアバターで 4.9〜5.4 GB を計測）、4 並列では約 20 GB 必要になる場合があります。RAM が足りないと Windows はページファイルを使い（ビルドがかなり遅くなります）、スロットが失敗することもあります。ウィンドウは 3 以上で警告し、空き RAM が必要量を下回るとビルドも警告を出力します。Windows バックエンドのみ有効です（WSL は 1 スロットずつ）。上級者向け: 同じ指定は環境変数 `VRC2GTAV_BUILD_JOBS` でも可能です。
- **`Import Face Blendshapes from Unity` / `Import Body / Outfit Blendshapes from Unity`:** シーンや `.prefab` の表情・目・`Shrink_*`・Modular Avatar `ShapeChanger` ウェイトをそのまま保持します。
- **`Natural Eye Blinking (GTA V Eyelids)` & `Blink Strength (0 = Auto)`:** 左右分割型 (`blink_left` + `blink_right`) を含むまばたき用ブレンドシェイプを検出し `GTAVPhysBones.asi` へ関連付けます。
- **`強制まばたき（アバターのアニメーターが止めていても有効のまま）`:** 例外指定で、既定ではオフです。通常はVRChatと同様にアバターに従います（アニメーター ― FaceEmo や FX メニュー ― がまばたきを動かす／止める場合はそれが優先され、なければ Avatar Descriptor のまばたきを使います）。アニメーターがまばたきを止めていても、まばたきさせたいときにオンにします。自然なまばたきがオンのときだけ使えます。
- **`Mouth Opening (0 = Shut)`:** `FACIAL_jaw` リップシンク強度（`0.00`〜`1.00`）。アニメ調の顔に合う **既定値 `0.70`** と即座に戻せる **`0.70`** ボタンを備えています。
- **`Enable GTA V Blood / Wound Decals`:** `ped.sps` 向け `UVMap 1` 出血デカールを付与します（無効化時は `ped_default.sps`）。
- **`lilToon 反転ハルアウトライン (追加ジオメトリ・実験的)`:** 既定は無効です。lilToon アウトラインのマテリアルの面を実際の反転ハルとして複製します（`--outline-hull 1` / スロットの `outline_hull`）。有効にするとリスクの警告が表示されます: 多くの場合 `100,000` 以上の三角形が増えるため、GTA V のポリゴン上限に収めるようエクスポーターが他のメッシュのディテールをさらに削り、重いアバターではビルドが失敗することがあります。`_OutlineWidthMask` のないマテリアルでは顔や目に暗い殻がかかる場合があります。`GTAVVToon.asi` はポリゴンを使わずに画面上で lilToon アウトラインを描画済みなので、軽いアバターでのみ使用してください。
- **`先にアバターへ NDMF を実行`:** 既定でオン。クローンに対して（VRChat のアップロードと同様に）NDMF を実行し、Modular Avatar・lilycalInventory などあらゆる NDMF プラグインのホイールメニュー・トグル・サウンドを出力します。NDMF が無い場合はオフラインの Modular Avatar 処理に切り替わります。[Animator 操作ガイド](ANIMATOR_CONTROLS_GUIDE.ja.md)を参照。
- **`Advanced Options & Command Line` / `Execution Backend`:** 顔表情 `.anim` (`AnimationClip`) 指定、`auto | unity | cfg` ソース切替、Marshmallow PhysBones の選択（自動＝アバターのシーンから検出／強制オン／強制オフ）、再抽出強制、**`Auto` / `Windows Native` / `WSL`** 切替、CLI コマンドプレビューを利用できます。

---

## 4. フォルダ・ツール確認・バニラ復元・ログ

### フォルダと必須ツール (`Folders & Required Tools`)
- **`GTA V Legacy Folder`:** `GTA5.exe` のあるフォルダパス（**`[Ready]`** ステータス表示）。
- **`Scripts / Toolchain Folder`:** 同梱の `Assets/VRCAvatar2GTAV/Toolchain` を優先利用し、作業ファイルを **`<ProjectRoot>/VRCAvatar2GTAV_Work/`** へ分離して Unity の `Assets/` を汚しません。
- **`GTA V Runtime Plugins`:** **`dinput8.dll`**、**`PhysBones.asi`**、**`VToon.asi`**、**`ScriptHookV.dll`**、**`RageOpenV.asi`** (または `OpenIV.asi`) の導入状況をリアルタイム確認できます。 ゲームに BattlEye が含まれる場合は、無効を確認できたかを `-nobattleye` の表示と警告で示します（読み取れるのは `commandline.txt` だけで、ランチャーの設定は読めません）。
- **`Detected Tool Paths (Manual Override)` と各種ボタン:** `Python`・`Blender 4.0.2`・`rage-cli` の検出確認、`Auto-Detect All`、`Check Environment`（`setup_first_run.py --check-only`）、不足ツールの **`Download Required Tools & Setup`** を実行できます。

### バニラ復元 (`Restore Protagonists / NPCs to Rockstar Vanilla`)
- **`Restore Michael`**, **`Restore Franklin`**, **`Restore Trevor`**, **`Restore All`**: 他の導入済みキャラクターや NPC を壊さずに、選択した Ped のオリジナルファイルのみを Rockstar RPF から復元し、`GTAVPhysBones.ini`・`GTAVVToon.ini`・`configs/npc_registry.json` から該当項目だけを削除します。

### 実行・進行状況・実行ログ (`Execution Logs`)
- **`Start` / `Cancel`:** 変換・配置の開始および子プロセスの安全な中断。
- **比例進捗バー:** `[PROGRESS pct=...]` を解析し、複数スロット（0–82% ビルド ＋ 82–100% RPF7 梱包）の進捗を滑らかに表示します。
- **実行ログ操作:** **`Auto-scroll`**、**`Copy Logs`**、**`Clear`**、`VRCAvatar2GTAV_Work/logs/` を開く **`Open Logs Folder`**、およびログ枠の高さドラッグ調整に対応しています。

---

## 5. 生成される `.cfg` ファイル名と先頭コメント

ビルド時にブレンドシェイプや PhysBones の `.cfg` が書き出される場合:
- Unity シーン / `.prefab` 指定時は **`.unity` シーン名**（例: `Shinano_blendshapes.cfg`・`Shinano_physbones.cfg`）が使われます。
- CLI アーカイブ指定時（`--avatar-zip` 等）は **`.zip` / `.unitypackage` のファイル名語幹**が使われます。
- すべての生成 `.cfg` 先頭には、生成日時（`# Generated:`）、プロジェクト（`# Project:`）、シーン（`# Scene:`、該当時）、アーカイブ（`# Archive:`、該当時）、メイン FBX 名（`# FBX:`）を記載した `#` コメント行が付与されます。
