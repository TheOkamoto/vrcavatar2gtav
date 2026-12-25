# 導入・技術ガイド: GTA V Legacy 用 VRChat アバター変換
## Unity Editor プラグイン・3D 変換・リギング・`GTAVVToon.asi`・指 30 本・リップシンク・単一ミップ 2K `.ytd`・バニラ復元・RPF7 容量保護

**言語 / Language / Idioma:** [Technical Guide (EN)](DEPLOYMENT_GUIDE.md) | [Guia Técnico (PT-BR)](DEPLOYMENT_GUIDE.pt-BR.md) | **技術ガイド (日本語)** | [README (EN)](../README.md) | [README (PT-BR)](../README.pt-BR.md) | [README (日本語)](../README.ja.md)

---

### 構成サマリー

| GTA V 主人公 | Ped ID | VRChat アバター | 衣装・スタイル | フォルダ |
| :--- | :--- | :--- | :--- | :--- |
| **Michael De Santa** | `player_zero` | `player_zero_michael` | 任意の BOOTH / VRChat アバター (例: *Shinano – Eternal Reunion*) | `player_zero/` |
| **Franklin Clinton** | `player_one` | `player_one_franklin` | 任意の BOOTH / VRChat アバター (例: *Shinano – Casual*) | `player_one/` |
| **Trevor Philips** | `player_two` | `player_two_trevor` | 任意の BOOTH / VRChat アバター (例: *Miltina – Classic Maid*) | `player_two/` |

---

## 1. ディレクトリ構成と著作権ポリシー (First-Run)

本リポジトリはバージョン管理された自動化スクリプト、Unity Editor プラグイン、リアルタイム ASI プラグインと、Rockstar Games 本体データやローカル生成物を明確に分離しています:

```text
vrc2gtav/
├── VRCAvatar2GTAV.unitypackage                      # 完結型 Unity Editor プラグイン + Toolchain (.gitignore / build_unitypackage.py で生成)
├── RUN_MANAGER.bat                                  # OS ロケール対応 Windows ランチャー
├── EXECUTAR_GERENCIADOR.bat                         # ポルトガル語名のランチャーエイリアス
├── run_mod_manager.py                               # マスターオーケストレーター (対話メニュー + CLI)
├── setup_first_run.py                               # First-Run セットアップエントリポイント
├── vrc2gtav.cfg.example                             # バージョン管理された INI 設定テンプレート
├── configs/                                         # ブレンドシェイプ設定 (*_blendshapes.cfg)・PhysBones (*_physbones.cfg)・npc_registry.json・active_multi_slots.json (.gitignore)
├── npcs/                                            # 汎用 NPC / 街中歩行者のローカル作業フォルダ・出力 (.gitignore)
├── unity_plugin/
│   ├── Assets/VRCAvatar2GTAV/
│   │   ├── Editor/                                  # Unity Editor UI 用 C# スクリプト 15 本 (VRCAvatar2GTAV.Editor.asmdef)
│   │   └── Toolchain/                               # Unity 同梱用クリーン自動化スクリプト＆ガイドのステージングミラー
│   ├── build_unitypackage.py                        # 著作権除外済み VRCAvatar2GTAV.unitypackage 生成スクリプト
│   └── install_unity_plugin.py                      # 既存 Unity プロジェクトへの非破壊インストーラー
├── README.md / README.pt-BR.md / README.ja.md       # GitHub トップページ用 README (3か国語)
├── docs/                                            # 詳細な技術・導入ドキュメント
│   ├── DEPLOYMENT_GUIDE.md                          # 英語技術ガイド
│   ├── DEPLOYMENT_GUIDE.pt-BR.md                    # ポルトガル語技術ガイド
│   └── DEPLOYMENT_GUIDE.ja.md                       # 本技術ガイド (日本語)
│
├── _deploy_tools/                                   # 実行時ミラー & 軽量ダミーメッシュ
│   ├── head_000_r.ydd                               # 非表示ボディ用ダミーメッシュ (629 バイト)
│   ├── p_eyes_dummy.ydd                             # プロップ抑制用リジッドダミー (p_*.ydd スロット)
│   ├── setup_first_run.py                           # 初回セットアップウィザード (.cfg 生成 + RPF 展開)
│   ├── restore_vanilla_helper.py                    # 選択的 Rockstar バニラ復元 & マルチスロット実行ヘルパー
│   ├── repack_and_deploy_everything.py              # RPF7 再パック + TOC 修正 + ASI/プロファイル配置
│   └── ...                                          # VToon, PhysBones, eye-blink, hair, MA, NPC, i18n, paths ミラー
│
├── scripts/                                         # ソースコード本体 (Python/C++ + i18n)
│   ├── common_tools/                                # 汎用ビルダー・マネージャー・VToon/Restore/NPC ヘルパー・i18n・検証スイート
│   ├── physbones_asi/                               # リアルタイム VRChat PhysBones ASI (GTAVPhysBones.asi / .ini)
│   └── vtoon_asi/                                   # リアルタイム D3D11 lilToon シェーダー ASI (GTAVVToon.asi / .ini / vtoon_profiles)
│
├── player_zero/                                     # Michael (player_zero) 出力・ステージング (.gitignore)
├── player_one/                                      # Franklin (player_one) 出力・ステージング (.gitignore)
└── player_two/                                      # Trevor (player_two) 出力・ステージング (.gitignore)
```

### 著作権分離と `.gitignore` ルール
著作権保護された GTA V のゲーム本体ファイル、BOOTH アセット、ローカルレンダー画像は Git および [`VRCAvatar2GTAV.unitypackage`](../VRCAvatar2GTAV.unitypackage) に一切含まれません。`staging/`、`renders/`、`backups/`、`imported_unity_projects/`、`npcs/`、`vtoon_profiles/`、`VRCAvatar2GTAV_Work/`、`vrc2gtav.cfg`、`configs/npc_registry.json`、`configs/active_multi_slots.json`、`player_*/3_textures_gtav/custom_hair_manifest.json`、`player_zero/5_rpf_package/`、`player_one/5_rpf_package/`、`player_two/5_rpf_package/`、および `.zip`・`.unitypackage`・`.yft`・`.ytd`・`.dds`・`.ydd.xml`・`.backup_*`・`.ydd` は除外され、**First-Run**・**Unity エクスポート**・**NPC 変換** 時にローカルで生成されます。

`_deploy_tools/` に同梱されている `.ydd` は技術用の空ダミー 2 点のみです:
- [`_deploy_tools/head_000_r.ydd`](../_deploy_tools/head_000_r.ydd) — 629 バイトの非表示ボディダミー。
- [`_deploy_tools/p_eyes_dummy.ydd`](../_deploy_tools/p_eyes_dummy.ydd) — バニラの帽子・サングラス・耳プロップ (`p_*.ydd`) を非表示にするリジッドダミー。

---

## 2. `.cfg` マルチプラットフォーム設定・多言語対応 (`en` / `ja` / `pt`)

### 2.1 `vrc2gtav.cfg` とパス解決
スクリプト内に環境依存の絶対パスは埋め込まれていません。[`scripts/common_tools/vrc2gtav_paths.py`](../scripts/common_tools/vrc2gtav_paths.py) が以下の優先順でパスを解決します:

1. **CLI フラグ (`--gtav-root`, `--unity-assets`, `--blender`, `--rage`)**
2. **環境変数:** `VRC2GTAV_ROOT`、`VRC_ASSETS_DIR`、`GTAV_MODS_DIR`、`RAGE_CLI`、`BLENDER_EXE`、`VRC2GTAV_LANG`
3. **ローカル `vrc2gtav.cfg`:** First-Run (`setup_first_run.py`) または Unity エクスポーター (`Vrc2GtavConfigDiscovery.SaveToConfig`) により [`vrc2gtav.cfg.example`](../vrc2gtav.cfg.example) から生成
4. **Windows / Linux (WSL) 自動変換:** ネイティブ Windows と WSL を判別し、`D:/GTAV` ↔ `/mnt/d/GTAV` を自動変換
5. **等倍スケール `1.0` デフォルトと `.unity` 解析 (`unity_scene_helper.py`):** 初期構成 (`unity_scene =` 空欄) では体・頭・ボーン・小物のスケールを `1.0` に保ち、`unity_scene` 指定時は `Transform` / `PrefabInstance` 上書きや `PhysBone`/Marshmallow スケール打ち消しを自動抽出します
6. **デフォルトヘアー & 基本顔テクスチャの自動フォールバック (`texture_calibration_helper.py`):** `custom_hair` / `fbx_hair` や瞳・メイクパックが未指定でもベースアバター標準の髪と顔へ自動フォールバックします
7. **Unity 抽出・MA `ShapeChanger`/`BlendshapeSync`・`.cfg`・`.anim` 保持 (`blendshape_helper.py`, `modular_avatar_helper.py`, `universal_gtav_rigging_layer.py`):** `blendshapes_source = auto | unity | cfg`、`--blendshapes-cfg`、`--face-anim` 等で制御し、各スロットプリセット (`configs/player_zero_michael_blendshapes.cfg`, `configs/player_one_franklin_blendshapes.cfg`, `configs/player_two_trevor_blendshapes.cfg`) または自動出力 `.cfg` を読み込みます。任意の BOOTH アバター出力時は **`.unity` シーン名**（CLI では `.zip`/`.unitypackage` 名）で `.cfg` を保存し、先頭に `# Generated`・`# Project`・`# Scene`・`# FBX` コメントを記載します。`--face-anim` が空または全ゼロ値の場合は Unity シーンや `.cfg` 側の顔ブレンドシェイプを保持します。[`universal_gtav_builder.py`](../scripts/common_tools/universal_gtav_builder.py) では `MA ShapeChanger` (`Delete` > `m_threshold` 面削除と `Set` ウェイト `Toe_highheels=1.0`/`Shrink_Foot=0.03` の分離) と `BlendshapeSync` (`RemapCurve`) を基本リセット後に再適用してネストプレハブを維持し、`Body_base`/`Body` の手動 `Shrink_* > 0.5`（全頂点移動面）も RPF7 ポリゴン予算前にカリングします
8. **汎用 Unity カスタムヘアー自動移植 (`unity_hair_helper.py` + `blender_hair_helper.py`):** `.prefab`・`PrefabVariant`・Modular Avatar (`MergeArmature`/`BoneProxy`)・`m_Materials` 上書き・`.fbx` + `.mat` を任意のプロフィール (`player_zero_michael`, `player_one_franklin`, `player_two_trevor`) や任意の BOOTH アバターで `--hair` (`auto | default | none | <パス>`) 等により指定でき、`preserve_alpha` で眼鏡レンズ透過を維持し、`_partition_component_by_z_bands` により下髪・頭頂帯を安定化しつつ `SKEL_Head` ウェイトと元ケモ耳を保持します
9. **マルチ Ped 対応 VRChat PhysBones・自動インポーター・分岐展開・優先度パッカー ([`physbone_helper.py`](../scripts/common_tools/physbone_helper.py) + [`scripts/physbones_asi/`](../scripts/physbones_asi/gtav_physbones.cpp)):** 独自のアーティキュレート `PB_*` チェーン（Ped ごとに RAGE の `<= 128` カスタム / `<= 255` 合計 `.ydd` 上限内、ELF タグ衝突 `0`）を Blender アーマチュアと `.yft` スケルトンに注入し、`GTAVPhysBones.asi` と `GTAVPhysBones.ini` が最大 **32 Ped 同時追跡 (`kMaxTrackedPeds = 32`)** でゲーム内ライブ駆動します。`[Chain_*]` と `[Blink_*]` は `model = <ped_name>` / `modelHash` で振り分けるため、主人公とカスタム NPC が衝突せず、VRChat `Advanced` (`integrationType == 1`) の親基準 `stiffness` を `ComputeChainMatrices` で適用します（参照プリセット: `configs/player_zero_michael_physbones.cfg`、`configs/player_one_franklin_physbones.cfg`、`configs/player_two_trevor_physbones.cfg`）。任意の `Marshmallow PB` 胸オーバーライドは、アバターシーンに有効な Marshmallow プレハブがあれば自動で有効になります（`physbones_marshmallow = auto`）。`--physbones-marshmallow` で強制オン、`--no-physbones-marshmallow` で強制オフ。`physbone_scene_extractor_layer.py` の `_unwrap_container_spokes` は下髪やリボンのコンテナー分岐をきれいに展開し（`effective root transform`）、二段階の孤立チェーン除外（シーン/プレハブ抽出時の `prune_orphaned_physbone_chains` と、`ShapeChanger`/`Shrink_*` の顔面削除後に Blender で行う有効頂点の `active_pb_vgrps_ci` フィルター）で、ゆるい/ウェイトなしのドレス PhysBone を取り除きます。`PHYSBONE_PRIORITY_TIERS` は**髪/耳 (`97–100`)・胸 (`94`)・スカート (`90`)**を尻尾・翼 (`82`)、上着 (`68`)、小さなフリル/リボンより優先し、上限超過で外した小物は `parent_bone` に固定します。

### 2.2 3か国語ローカライズ (`en` / `ja` / `pt`)
[`scripts/common_tools/vrc2gtav_i18n.py`](../scripts/common_tools/vrc2gtav_i18n.py) および [`Vrc2GtavLocalization.cs`](../unity_plugin/Assets/VRCAvatar2GTAV/Editor/Vrc2GtavLocalization.cs) により **英語 (`en`)**・**日本語 (`ja`)**・**ポルトガル語 (`pt`)** に完全対応（`--lang` → `VRC2GTAV_LANG` → `vrc2gtav.cfg` → OS ロケール）。Blender 手動実行時は `--` 以降へ引数を渡します (`blender -b -P <script.py> -- --lang ja`)。

---

## 3. Blender 3D アーキテクチャ & GTA V リギング

### 3.1 コアスケルトン・腕・完全関節指ボーン (30 本)
[`scripts/common_tools/hand_skeleton_helper.py`](../scripts/common_tools/hand_skeleton_helper.py) が必須骨格に加え **指ボーン 30 本** (`SKEL_L_Finger00`〜`42`, `SKEL_R_Finger00`〜`42`) と **腕・手首補助ボーン 8 本** (`RB_*_ArmRoll`, `RB_*_ForeArmRoll`, `PH_*_Hand`, `IK_*_Hand`) を `extract_avatar_arm_hand_targets` / `relocate_blender_armature_bones` / `patch_yft_skeleton` で再配置・`.yft` パッチ適用します。

### 3.2 リギング & ジオメトリの重要修正
1. **ツインテール・横髪ルール:** `twin`・`pony`・`twintail` を含むボーンは必ず `SKEL_Head` に固定し腰 (`SKEL_Pelvis`) への誤結合を防止します。
2. **T ポーズから A ポーズへの変換 (-55°):** ウェイト転送前に腕を GTA V 基準の A ポーズへ回転させます。
3. **Unity サブメッシュ順整合 (`map_blender_slots_to_unity_submeshes`):** Blender FBX のマテリアルスロットを Unity `Mesh` サブメッシュ初出順にマッピングし、`m_Materials` 上書きとの 1:1 整合を保証します（[`universal_gtav_builder.py`](../scripts/common_tools/universal_gtav_builder.py)）。
4. **RAGE `uint16` 頂点上限分割 (`split_oversized_material_geometries`):** チャンクあたり `30000` 頂点超を自動分割し、`lod_dist_high = 9998.0` を設定します。
5. **腰・スカート & 小物ウェイト最適化 ([`universal_gtav_builder.py`](../scripts/common_tools/universal_gtav_builder.py) + [`universal_atlas_builder.py`](../scripts/common_tools/universal_atlas_builder.py)):** 腰ウェイトを `SKEL_Pelvis`・`SKEL_L_Thigh`・`SKEL_R_Thigh` に最適化し (`<= 4` 影響ボーン/頂点)、付属ルートボーンと単一外部アトラスを整合させます。

- **低 LOD モデル**: 重いメッシュ（4 000 三角形以上）には、高モデルと同じマテリアルスロット・スキンウェイト・UV レイヤーを持つ間引き済みの `low` モデル（三角形の 3%、1 500〜12 000）も付きます（標準ペドと同じ構成）。シェイプキーを持つメッシュは警告のうえ `low` モデルなし。`VRC2GTAV_NO_LOD=1` で全体を無効化。ゲーム内計測では、エンジンはこのペドを約 70 m まで高モデルで描画するため、GPU の改善はまだ確認できていません。

### 3.3 ボーンを持たないチェーン、髪型の切り替え、Unity Cloth、ポーズ付きメッシュ

- **ボーン数の上限で外れたチェーン：** 髪の房は、いちばん似ている残った房のボーンを借ります。ただし、その房が届く範囲（房の長さ、最低 10 cm）から始まる場合だけです。鎖・ベルト・アクセサリーは髪を借りず、親ボーンに追従します。腕にあり重力で垂れるストラップは腕に沿う向きにするので、腕を下ろすと下を向きます。
- **髪型の切り替え：** 起動時に非表示の髪型は、表示中の髪型とボーンを共有します。メニューで表示すると、`GTAVPhysBones.asi` がその髪型自身の初期ボーンと物理設定でシミュレーションします。
- **Unity の `Cloth`：** 有効なコンポーネントは NDMF ベイクから書き出され、`GTAVVToon.asi` がプレイヤー ped についてシミュレーションします。
- **FX レイヤーが追加ボーンで動かすメッシュ**（開閉する扇子など）：Unity が各ポーズをブレンドシェイプにベイクし、開始状態を適用します。
- **Unity のメッシュファイルで保存されたパーツ**（切り分けたアホ毛、チョーカー）：メッシュが `.asset` のスキンメッシュは、アバターのボーンに合わせて取り込みます。圧縮されたメッシュファイルは警告を出して除外します。
- **別の単位で作られたファイル**（100 倍小さい髪の FBX）：シーンがアーマチュア全体を一定の倍率で拡大している場合はそのまま使い、一部のボーンだけが不自然に拡大されている場合に限り、壊れた値とみなします。

Cloth とポーズ付きメッシュには、アニメーターランタイムと NDMF ベイクを使った Unity エクスポートが必要です。ZIP で指定したアバターにはどちらもありません。


### 3.4 PhysBones のランタイム設定（`GTAVPhysBones.ini` の `[General]`）

エクスポーターが `GTAVPhysBones.asi` の隣にこのファイルを書き出します。書かれていないキーは既定値になります。

| キー | 既定 | 意味 |
| :--- | :--- | :--- |
| `enabled` | `1` | `0` でプラグインを無効化 |
| `target_ped_model` | `player_zero`（エクスポーターは `all` を書き込む） | 起動時のログに表示されるだけ。各チェーンは自身の `model` のペドに適用 |
| `velocity_scale` | `1.0` | `1.0` を超えるとペド自身の動きによる追加インパルスが加わる（`1.0` 以下は加算なし） |
| `max_delta_time` | `0.05` | 物理ステップの最大秒数（長いフレームはこの値に切り詰め） |
| `collisions` | `1` | `0` で VRCPhysBoneCollider の押し出しを無効化 |
| `disable_idle_mouth_open` | `0` | `1` で全ペドの待機中の口の開きを固定（セリフとカットシーンは固定しない） |
| `far_sim_distance_mid` / `far_sim_distance_far` | `30` / `70` | カメラからこの距離（m）のペドは 2 / 4 フレームに 1 回だけシミュレーションし、前回の結果を再適用（70 m 以上でシミュレーション約 75% 減）。プレイヤーは対象外。`0` でその段階を無効化、両方 `0` なら全ペドを毎フレーム計算 |
| `debug_gizmos` | `0` | コライダーと衝突中のチェーンを描画（`F9` で切り替え） |
| `debug_trace` | `0` | `GTAVPhysBonesTrace.csv` を出力（チェーンとティックごとに 1 行） |

---

## 4. アニメリップシンクシステム (`FACIAL_jaw`)

カットシーン・会話・通話で口元を動かすため、`Body` の `vrc.v_aa` 変位から `--mouth-open-strength`（[`eye_blink_helper.py`](../scripts/common_tools/eye_blink_helper.py) の `DEFAULT_MOUTH_OPEN_STRENGTH = 0.70` および Unity UI スライダー既定値）を用いて `FACIAL_jaw` ウェイトを算出します:

```mermaid
flowchart TD
    FaceMesh["顔メッシュ (Body)"] --> ShapeKey["1. vrc.v_aa シェイプキーの変位 abs(delta_z) を計測"]
    ShapeKey --> JawFormula["2. 顎ウェイト = min(0.70, max(0.0, (abs(delta_z) / 0.0075) * 0.70))"]
    JawFormula --> HeadSplit["3. 補完ウェイト SKEL_Head = 1.0 - jaw_weight"]
    HeadSplit --> PreBMesh["4. BMesh 編集前に FACIAL_jaw と SKEL_Head を作成"]
    PreBMesh --> CleanAlpha["5. ウェイトを保持したまま不要な影/透過デカール面を除去"]
    CleanAlpha --> ActiveJoin["6. Body をアクティブとして統合し Sollumz .ydd 出力"]
```

### 垂直減衰式
$$\text{weight}_{\text{jaw}} = \min\left(0.70, \max\left(0.0, \frac{|\Delta z|}{0.0075} \times 0.70\right)\right)$$
$$\text{weight}_{\text{head}} = 1.0 - \text{weight}_{\text{jaw}}$$

- **なぜ既定値を `0.70` にするのか？** GTA V の顎ボーン回転量は実写の人間骨格を前提としているため、`1.0` のままだとアニメ調の小さな顔が過度に伸びることがあります。既定値 `0.70`（Unity で `0.00`〜`1.00` 調整可能）により表情豊かな自然な発話アニメになります。

---

## 5. テクスチャ・単一ミップ `.ytd`・出血デカール & `GTAVVToon.asi`

### 5.1 単一ミップ (`--mips 1`) 2K `.ytd`・内蔵マップ・出血デカール
- [`universal_atlas_builder.py`](../scripts/common_tools/universal_atlas_builder.py) は、既定 **2048×2048** (`--atlas-size` `512/1024/2048/4096/8192`) の **DXT5 (BC3)** テクスチャを **`--mips 1`** 固定の**単一テクスチャ外部 `.ytd`** (`rage textures build --mips 1`) として書き出します。これにより、複数キャラクター同時登場シーンでも GTA V のテクスチャストリーマーによる解像度低下（ぼやけ）を防ぎます。
- 法線・スペキュラマップは内蔵マテリアル用に保持され（非バンプ時等は `blender_hair_helper.py` により有効な非圧縮 `A8R8G8B8` DX9 DDS として生成）、眼鏡/レンズ等の透過マテリアルは `preserve_alpha=True` でアルファを保ちます。
- `ped.sps` + [`scripts/common_tools/ped_damage_helper.py`](../scripts/common_tools/ped_damage_helper.py) により 6 ゾーン `UVMap 1` (`TexCoord1`) と標準頂点カラー (`Color 1 = #FF8000FF`, `Color 2 = #00000000`) を付与し、GTA V の出血・傷デカール（`--blood-decals` 既定有効 / `--no-blood-decals` で `ped_default.sps`）と `enforce_ped_rpf7_poly_budget`（16 MiB `0xFFFFFF` 保護）を両立します。
- **ポリゴン予算の警告とアトラスサイズ:** `report_ped_poly_budget` は、結合後の ped が予算（出血デカール有効時 `310,000`、無効時 `420,000`。両面メッシュは 2 倍で計上）を超えたとき、予算の 2 倍を超えたとき、自動削減後も超えているとき（その後 `.ydd` 出力ガードが全メッシュをもう一度削減）に翻訳済みの警告を出力します。出力した `.ydd` がそれでも `16 MiB` を超える場合は、Unity でポリゴン数を減らすよう求めるエラーでビルドを停止します。アトラスは自動で拡大され（最大 `8192`）、テクスチャ付きマテリアルごとに `1024 px` のタイルを確保します。より鮮明にしたい場合は `8192` を直接指定することもできます。メモリ使用量が増え、`.ytd` が `16 MiB` に収まらない場合はテクスチャが半分 (`4096`) に縮小されます。`8192` のアバター 1 体のビルドは RAM を最大約 `9 GB` 使うため、並列ビルドは空きメモリに収まる数に制限されます。

### 5.2 JOAAT ハッシュ登録順の安定性
RAGE Engine は Jenkins One-at-a-Time (**JOAAT**) ハッシュで `.ytd` 内のテクスチャを参照します。純正 streamed Ped と同じ単一テクスチャ外部 `.ytd` 構成を保つことで `DiffuseSampler` (index 0) を常に確実にバインドします。

### 5.3 リアルタイム D3D11 lilToon シェーダー `GTAVVToon.asi` (`scripts/vtoon_asi/`)
GTA V の硬い PBR 陰影や肌のぼかし処理をアニメ調トゥーン描画へ置き換えるため、[`scripts/vtoon_asi/`](../scripts/vtoon_asi/gtav_vtoon.cpp) と [`scripts/common_tools/vtoon_profile_helper.py`](../scripts/common_tools/vtoon_profile_helper.py) が動作します:
1. **`8×4` BC 境界整合ウォーターマーク & キャラクター ID (ids `1..31`)**: `stamp_vtoon_watermark_block` が mip0 右下に `8×4` シグネチャ (`char_id` `1..31`、ストーリーキャラは `4..31`、主人公 ID `player_zero=1`, `player_one=2`, `player_two=3`) を埋め込み、Unity lilToon `.mat` 由来の UV 領域 LUT + MatCap PNG (`vtoon_profiles/` + `GTAVVToon.ini`) と対応付けます。
2. **D3D11 / `DeviceContext1` / オーバーレイ安全フック**: `vtoon_detour.hpp` と `gtav_vtoon.cpp` が `D3D11CreateDevice*`、`ID3D11Device`、即時/遅延 `ID3D11DeviceContext`、`ID3D11DeviceContext1`、`IDXGISwapChain`、および `ScriptHookV` Present コールバックをフックし（オーバーレイ保護＋ **`F10` ホットリロード**対応）、`GTAVVToon.ini` を即時再読み込みできます。
3. **組込 HLSL シェーダー (`vtoon_shaders_hlsl.hpp`)**: `kVToonPedGBufferHlsl` (MSAA A2C 対応、`targetAoEm.w = 1.0` で GTA V `PS_pedSkinPassNG` 肌ぼかしスキップ)、`kVToonDeferredOverlayHlsl` (Half-Lambert 二重陰影・暖色 SSS・リムライト・MatCap・キャラクターごとになめらかにした GTA のカスケード太陽影 `vtoon_csm_soft_hlsl.hpp` 対応)、および `kVToonForwardAlphaHlsl` (前髪/眼鏡レンズ向け `ped_alpha.sps` 上書き) を実行します。
   - **lilToon アウトライン (`vtoon_overlay_hlsl.hpp`) とオプションの反転ハル**: lilToon `*_o` シェーダーのマテリアルを持つスロットは `GTAVVToon.ini` に `outline_color` / `outline_width` を持ち、オーバーレイはより奥の面に隣接する画素（reversed-Z 深度比 `outline_depth`、既定 `0.04`）を lilToon と同様にアウトライン色で陰影付けします（MatCap・リム・スペキュラーなし）。`outline_distance=1` では ScriptHookV スレッドが毎フレーム `GET_FINAL_RENDERED_CAM_FOV` / `GET_FINAL_RENDERED_CAM_NEAR_CLIP` を保存し、幅は画素の距離での `_OutlineWidth` cm × `outline_scale`（上限 `2 × outline_px`、1 画素未満はカバレッジで合成）になります。レンズ情報がない場合は 1080p 基準の `outline_px` に戻ります。オプションのハル（`outline_hull_layer.py`、スロット設定 `outline_hull`）は `_OutlineWidth × 0.01 m × outline_hull` だけ押し出した裏向きジオメトリを追加し、頂点ごとに `_OutlineWidthMask` の赤チャンネル（`_OutlineVertexR2Width = 1` なら頂点カラーも）で幅を調整します。
   - **lilToon 機能の対応範囲**: AO・強度マスク付きの 1影/2影/3影、リムライト、リムシェード、逆光ライト、MatCap / MatCap 2nd、ピクセル単位の機能マスク付き反射、タイリングされたノーマルマップ 2nd（`vtoon_bump2nd.py`、G バッファパスでサンプリング）。機能ごとに 1 モジュール（`vtoon_<feature>.py` / `vtoon_<feature>_hlsl.hpp`）です。全機能と `GTAVVToon.ini` の全キーは [VToon ガイド](VTOON.ja.md) を参照してください。
   - **ゲーム内スクリーンショット自動テストとデバッグ HUD**: `vtoon_autotest_run.ps1` が `GTAVVToon_autotest.ini` でストーリーモードを起動し、各主人公（顔/全身、夜・晴天・夕方）を撮影して PNG を `VRCAvatar2GTAV_Work/autotest_results/<日時>` にコピーします。`debug_hud=1`（またはゲーム内で `F11`）で有効な VToon テスト設定を表示します。
4. **SHA-256 同期検証**: `repack_and_deploy_everything.py` がビルド済み ASI と GTA V フォルダ内のコピーを SHA-256 で照合します。

---

## 6. 配置戦略・選択的バニラ復元・汎用 NPC パイプライン

1. **全身配置とダミースロット ([`_deploy_tools/head_000_r.ydd`](../_deploy_tools/head_000_r.ydd), [`p_eyes_dummy.ydd`](../_deploy_tools/p_eyes_dummy.ydd))**: [`scripts/common_tools/apply_characters.py`](../scripts/common_tools/apply_characters.py) が全身モデルを `uppr` へ展開し、他パーツおよび 119 個の主人公プロップ／NPC `*_p` プロップをダミーへ置換します（オリジナルは自動バックアップ）。
2. **選択的バニラ復元 ([`restore_vanilla_helper.py`](../scripts/common_tools/restore_vanilla_helper.py))**: `--restore-peds player_zero`（カンマ区切りまたは `--restore-all`、Unity UI のバニラ復元ボタン）により、Rockstar 元 RPF から**対象 Ped のバニラファイルのみ**を既存ステージングへ復元し、他の導入済み主人公・NPC を壊さず `GTAVPhysBones.ini`・`GTAVVToon.ini`・`configs/npc_registry.json` の該当項目だけを削除します。
3. **汎用 NPC & カットシーン処理 ([`npc_registry_helper.py`](../scripts/common_tools/npc_registry_helper.py)・[`universal_gtav_builder.py`](../scripts/common_tools/universal_gtav_builder.py)):** `streamed` (`ig_*`, `cs_*`, `patchday*`) / `componentpeds` (`peds.rpf`) を自動判別し、顎ボーン (`FB_Jaw_000` / `FACIAL_C_Jaw` / `FACIAL_jaw`) リマップ、`.001` 対 `" 1"` 接尾辞解決、`.ymt` 維持、`configs/npc_registry.json` 登録を行います。

---

### 6.1 デプロイが `staging/` から読むもの・主人公ガード・バックアップ

- **デプロイは `staging/` の中身をそのままインストールします。** `mods/` に入る `x64v.rpf` は `staging/x64v_extracted` から作り直され、主人公は `staging/streamedpeds_players_extracted` (NPC・DLC 用のほかの `*_extracted` フォルダも同様) にしかありません。基準は First-Run が展開したバニラのアーカイブで、現在インストール済みの `mods/x64v.rpf` ではありません。
- **`staging/` を消して NPC をビルドすると、主人公の MOD が元に戻ります。** クリーンなゲームなら問題ありません。First-Run がバニラのアーカイブからすべて展開し、最初のデプロイで `mods/x64v.rpf` が作られます。すでに MOD があるゲームで `streamedpeds_players_extracted` がないと、バニラの `player_zero` / `player_one` / `player_two` に戻ってしまいます。
- **主人公ガード。** ゲームにインストールするすべてのコマンド (ビルダー、復元、マネージャー、`repack_and_deploy_everything.py`) は、何かを書き込む前に、`mods/x64v.rpf` がまだ存在しないか、3 人の主人公のステージングフォルダがあることを確認し、そうでなければ理由を表示して中止します。`x64e` だけにある NPC を含むすべてのデプロイが対象なので、拒否された実行がレジストリや `.ini` を中途半端に変更することはありません。First-Run が完了したクリーンなゲームでは止まりません。展開が途中で中断された場合は First-Run の再実行を求め、First-Run が修復します。`--force-setup` (First-Run) は意図的に `staging/` をバニラのアーカイブから作り直し、ガードを省略します。その場合はバックアップが保護になります (`--no-backup` では以前の状態が失われます)。拒否されたときの修復に First-Run を使わないでください(バニラから展開されます)。導入済みのアーカイブから展開して再度デプロイしてください:
  1. `rage extract -o staging/x64v_extracted <GTA V>/mods/x64v.rpf`
  2. `rage extract -o staging/streamedpeds_players_extracted staging/x64v_extracted/models/cdimages/streamedpeds_players.rpf`
- **バニラへの復元** は、先にアーカイブをゲームへ導入し、成功してから `.ini` とレジストリのエントリを削除します。途中で失敗した場合、復元済みの ped のステージングの主なファイルは元に戻ります (props と DLC の展開は元に戻りません)。
- **バックアップ (既定で有効)。** デプロイが上書きするアーカイブ (`x64v.rpf`、`x64e.rpf`、DLC の `dlc.rpf`) は、先に `backups/deploy_<日付>_<時刻>/` にコピーされ、SHA-256 が `manifest.json` に記録されます。直近のバックアップから変わっていないファイルは再コピーせず、各アーカイブについて新しい 3 つのコピーと最初のコピー（ツールが触れる前のあなた自身の mod）だけを残し (`VRC2GTAV_BACKUP_KEEP` で 3 を変更可)、古いコピーは 1 つずつ削除され、コピーが無くなったセットは削除されます。対象はアーカイブのみで、デプロイが同期する `.asi` / `.ini` は含みません。ファイルサイズ + 1 GiB の空き容量が必要です (ゲーム・`staging/`・`backups/` が同じドライブにある場合は、新しいアーカイブとその一時コピー分も必要)。足りない場合は、何も変更する前に停止して知らせます。ビルドが上書きするアーカイブを把握した時点 (展開の後、レジストリや `.ini` を書き込む前) でそれらをバックアップするため、容量不足による拒否は最初の書き込みより前になります。バッチ (複数の ped) では親プロセスが先に容量を確認して全バックアップを作り、各スロットはそれを繰り返しません。最初のチェックは一度だけ、最悪のケース (このツールがインストールするアーカイブ (cfg のもの、`x64v`、DLC、登録済み NPC のアーカイブ) のうち前回のバックアップ以降に変わったもの。`mods/` にある他の作者のアドオンは数えません。これからステージングに行う展開 (それぞれ元のアーカイブとほぼ同じ大きさ) も数えます) で行います。`x64e` + `x64v` + `x64g` の合計は 6 GB を超えることがあります。
- **バックアップなし。** `--no-backup` (`universal_gtav_builder.py`、`build_universal_avatar.py`、`run_mod_manager.py`、`repack_and_deploy_everything.py`) か、Unity パネルの **バックアップなし** (*詳細オプション*) でコピーと、その時間・容量のコストを省けます。ガードはどちらの場合も有効です。`VRC2GTAV_NO_BACKUP=1` を設定するとすべての子プロセスで同じ効果になります。
- ガードが監視するのは `x64v.rpf` 内の主人公です。DLC アーカイブ (`mppatchesng`、`patchday3ng`、`patchday4ng`) にはガードがありません。そのステージングを削除すると First-Run がバニラの DLC から再作成するため、`staging/` を整理するときは残すか、導入済みの DLC から展開してください。そこではバックアップが安全網です。
- ヒント: ビルダーの進捗バーは、出力をパイプせず `VRC2GTAV_LOG_FILE` にログファイルを指定したときだけ表示されます。

## 7. RPF7 再パック・セカンダリ容量制御・`ERR_GEN_ZLIB_2` の防止

[`scripts/common_tools/repack_and_deploy_everything.py`](../scripts/common_tools/repack_and_deploy_everything.py) は `GTA5.exe` 非改変のまま `--keys` 読み取り専用抽出で各アーカイブを再パックし、次のバイナリ保護を適用します:
1. **`b'OPEN'` ヘッダーフラグ (Offset 12)** 書き込み。
2. **TOC `f_size` ゼロクリア**（ネスト非圧縮バイナリの **`ERR_GEN_ZLIB_2`** 防止）。
3. **16 MiB (`0xFFFFFF`) & 4.00 GiB 保護 ([`ped_damage_helper.py`](../scripts/common_tools/ped_damage_helper.py))**: ポリゴン予算削減・リソース/TOC 監査。
4. **セカンダリ衣装予算 (`ensure_x64v_streamed_budget` / `--secondary-atlas-size`)**: メイン `uppr_000` の 2K 高画質を維持しつつ、`uppr_diff_001+` は、アーカイブに収まらない場合にのみ圧縮します (`0`=自動 1024 px、または `512` / `1024` / `2048`)。大きなアーカイブはストリーミング方式で書き出され、同一ファイルは 1 回だけ保存されます（主人公は全衣装スロットに同じメッシュとアトラスを持ちます）。そのため約 2.6 GiB を超えない限り何も縮小されず、指定サイズはその場合にのみ使われます。

---

## 8. パイプライン実行 (Unity Editor UI・First-Run・CLI・検証)

### 8.1 Unity Editor エクスポータープラグイン (`Tools > VRCAvatar2GTAV > Export Avatar to GTA V`)
[`VRCAvatar2GTAV.unitypackage`](../VRCAvatar2GTAV.unitypackage) を Unity へインポートするか CLI で導入します:
```bash
python unity_plugin/install_unity_plugin.py --unity-project "/path/to/UnityProject"
# リポジトリから VRCAvatar2GTAV.unitypackage を再生成する場合:
python unity_plugin/build_unitypackage.py
```
15 本の C# エディタスクリプト (`unity_plugin/Assets/VRCAvatar2GTAV/Editor/`) の主な機能:
- **共有モード vs 4 番目の主人公別個別設定 (`PerProtagonistSlots`)**: 一括設定のほか、4 番目の個別ボタンで他 2 人の導入済みキャラクターを残したまま **1 人だけ**（例: マイケルのみ）または `Michael`・`Franklin`・`Trevor` 個別タブでアバター（シーン GameObject/`.prefab`/`.unity`/`.zip`/`.unitypackage`、マテリアル別 `_MainTex` 上書き、blendshape/PhysBones、`.anim` 上書き、口の開き `0.70` 既定 + リセットボタン、まばたき強度）を設定し、`configs/active_multi_slots.json` + `--slots-json` で連続ビルド＆一括再パックします。
- **テクスチャ & RPF7 予測パネル (`Vrc2GtavTexturesPanel`)**: プライマリアトラス (`512`–`8192`)、法線 (`Auto`, `Off (64 px)`, `256`–`1024`)、セカンダリ衣装 (`Auto (1024 px)`, `512`, `1024`, `2048`) 選択と想定 RPF 容量表示。
- **バンドル Toolchain・比例進捗バー & ランタイム表示 (`Vrc2GtavConfigDiscovery`, `Vrc2GtavProcessRunner`)**: 既定で `Assets/VRCAvatar2GTAV/Toolchain` を使用し作業生成物を `<ProjectRoot>/VRCAvatar2GTAV_Work/` へ分離。`[PROGRESS pct=...]`（`CultureInfo.InvariantCulture`）解析により `1–3` スロットの全体進捗（0–82% ビルド + 82–100% RPF7 配置）と簡潔な工程ラベルを表示し、`[VToon]` や `INFO:` で進捗表示が滞留しないようにします。`dinput8.dll`・`PhysBones.asi`・`VToon.asi`・`ScriptHookV.dll`・`OpenIV.asi`/RageOpenV 状態バッジ、`Auto`/`Windows Native`/`WSL` 切替、リサイズ可能なログ、**バニラ復元ボタン**を装備。

### 8.2 First-Run・`.zip`/Unity 読込 & Blender 4.0.2 自動取得
```bash
python scripts/common_tools/setup_first_run.py --avatar-zip "/path/to/Shinano_ver1.02.zip" --download-blender --verbose
python run_mod_manager.py --setup --unity-project "/path/to/UnityProject" --download-blender --download-rage
python run_mod_manager.py --npc ig_lamardavis --avatar-zip "/path/to/Karin.zip"
```

### 8.3 対話式マネージャーと CLI モード
Windows では [`RUN_MANAGER.bat`](../RUN_MANAGER.bat)（または [`EXECUTAR_GERENCIADOR.bat`](../EXECUTAR_GERENCIADOR.bat)）を実行するかターミナルから操作します:

```bash
# 汎用 Modular Avatar ビルダー:
python scripts/common_tools/build_universal_avatar.py --avatar-zip "/path/to/Shinano_ver1.02.zip" --interactive --verbose

# JSON マニフェストからのマルチスロット連続ビルド:
python scripts/common_tools/universal_gtav_builder.py --slots-json "configs/active_multi_slots.json" --secondary-atlas-size 2048

# 単体ユニバーサルビルド（解像度・口の開き既定 0.70・顔 .anim 指定）:
python scripts/common_tools/universal_gtav_builder.py --source "/path/to/Avatar.prefab" --target-ped player_one --atlas-size 2048 --mouth-open-strength 0.70 --face-anim "/path/to/Face.anim"

# 選択的バニラ復元:
python scripts/common_tools/universal_gtav_builder.py --restore-peds player_zero
python scripts/common_tools/universal_gtav_builder.py --restore-all

# オーケストレーター・主人公ビルド・カスタムヘア・NPC:
python run_mod_manager.py
python run_mod_manager.py --character all
python run_mod_manager.py --character michael --lang ja
python run_mod_manager.py --character franklin --avatar player_two_trevor --save-assignment
python run_mod_manager.py --character michael --hair "/path/to/CustomHair.prefab" --save-hair
python run_mod_manager.py --npc ig_lamardavis --avatar-zip "/path/to/Avatar.zip"
python scripts/common_tools/build_universal_avatar.py --avatar-zip "/path/to/Avatar.zip" --target-ped cs_lamardavis --deploy-npc
python run_mod_manager.py --all-npcs
python run_mod_manager.py --deploy-only
python run_mod_manager.py --check-env
```

#### ビルダーのフラグ（`scripts/common_tools/universal_gtav_builder.py`）

Unity エクスポーターも同じフラグで実行します。**生成されるコマンドのプレビュー** を開くと現在の設定どおりのコマンドをコピーできます。`--help` でもこの一覧を表示します。

| フラグ | 内容 |
| --- | --- |
| `--source PATH` | `.zip` / `.unitypackage` / `.prefab` / `.unity` / フォルダー |
| `--avatar-name NAME` | `.unity` シーン（または複数アバター入りプレハブ）内のアバタールート GameObject |
| `--target-ped PEDS` | `player_zero`・`player_one`・`player_two`・任意の NPC（`ig_lamardavis`）またはカンマ区切り |
| `--target-character NAME` | `vrc2gtav.cfg` から解決する `michael` / `franklin` / `trevor` エイリアス |
| `--slots-json FILE` | 1 回の実行で複数の ped→アバター スロット |
| `--no-deploy / --no-repack` | ビルドのみ / RPF7 を再パックせずにデプロイ |
| `--no-backup` | デプロイが上書きする前にゲームのアーカイブを `backups/` にコピーしない (既定で有効、6.1 参照) |
| `--atlas-only / --skip-atlas` | テクスチャアトラスのみ / 前回のアトラスを再利用 |
| `--force-reextract` | `.zip` / `.unitypackage` を再展開 |
| `--atlas-size N / --normal-size N / --secondary-atlas-size N` | アトラスサイズ（既定 `2048`、ノーマル `0` = 既定、`≤64` = フラット） |
| `--texture-overrides FILE / --texture-override MAT=TEX` | マテリアルのテクスチャ置換（JSON マップ / 繰り返し可能なペア） |
| `--import-face-blendshapes / --import-body-blendshapes` | シーンの顔 / 体ウェイト（体は MA ShapeChanger・BlendshapeSync・VRChat FX 初期状態を含む）。`--no-…` で無効 |
| `--blendshapes-source / --physbones-source` | `auto` / `unity` / `cfg` |
| `--blendshapes-cfg FILE / --physbones-cfg FILE` | `cfg` ソースで使うプリセット `.cfg` |
| `--face-anim FILE` | シーンの表情を上書きする顔 `.anim` |
| `--mouth-open-strength X` | リップシンクの顎の上限（既定 `0.70`） |
| `--eye-blink / --eye-blink-strength X` | `GTAVPhysBones.asi` による自然なまばたき（`--no-eye-blink` で無効） |
| `--force-blink` | 例外指定: アバターのアニメーター（FaceEmo）がまばたきを止めていても、手続き型のまばたきを有効のままにします。既定ではVRChatと同様にアバターに従います |
| `--physbones-marshmallow` | マシュマロ系の胸 PhysBones（`--no-…` で無効、未指定時はシーンから自動検出） |
| `--blood-decals` | 出血・傷デカール（既定オン、`--no-blood-decals`） |
| `--outline-hull X` | lilToon の反転ハル輪郭（`0` = オフ、`1` = lilToon の幅、ポリゴン増加） |
| `--vtoon-char-id N` | `GTAVVToon.asi` のキャラクタースロット（既定: ped ごとに自動） |
| `--restore-peds PEDS / --restore-all` | ped を Rockstar のバニラに復元 |
| `--lang auto|en|ja|pt` | メッセージ言語 |

### 8.4 自動検証スイート
[`scripts/common_tools/test_mod_suite.py`](../scripts/common_tools/test_mod_suite.py) は Unity C# UI・`.unitypackage` & `Toolchain/` 同期・VToon LUT/ウォーターマーク・`--mips 1`・バニラ復元・`.cfg` 命名/汎用 BOOTH 互換・マルチスロットとビルド済み出力を検証します:

```bash
# フルスイート (18項目: First-Run・ビルド・導入済み環境向け):
python scripts/common_tools/test_mod_suite.py --lang ja

# ソースのみ検証 (15項目: クローン直後・First-Run 前の環境でも実行可能):
python scripts/common_tools/test_mod_suite.py --source-only --lang ja
```

- **リリースブロッカーと SemVer ポリシー ([`.github/workflows/ci-release.yml`](../.github/workflows/ci-release.yml))**:
  - GTA V へのビルドまたは導入を妨げる不具合（AST/`symtable` で検出される未解決インポート/未定義グローバル、インストーラー保持の破損、導入/RPF 検証の失敗）は、コミット数に関係なく**ハードなリリースブロッカー**です。
  - 3D/シェーダー/PhysBone の変更後にタグ付け・公開する前に、ローカルで **Blender + RAGE** の目視スクリーンショット検証をクリーンに実行します（スクリーンショットは `renders/`/アーティファクトにローカル保管し、**GitHub にコミット・プッシュしない**）。リギング/シェーダー/PhysBone の見た目の不具合もリリースブロッカーです。
  - 標準の SemVer `.unitypackage` リリースは `unity-ui` で **3 コミットごと**に自動公開され、GTA V 導入ブロッカーの修正（`hotfix:` / `[release-blocker]` / `Release-Blocker: true`、または `workflow_dispatch` の `release_blocker`）は 3 コミット規則を飛ばして即時リリースされます。

---

## 9. 手動ステップ実行リファレンス

```bash
# ステップ 1: 単一ミップ 2K アトラス (.dds / .ytd) を汎用ビルダーで生成
python scripts/common_tools/universal_atlas_builder.py --target-character michael --atlas-only
python scripts/common_tools/universal_atlas_builder.py --target-character franklin --atlas-only
python scripts/common_tools/universal_atlas_builder.py --target-character trevor --atlas-only

# ステップ 2: Blender + Sollumz でコンパイル (--skip-atlas --no-deploy)
python scripts/common_tools/universal_gtav_builder.py --target-character michael --skip-atlas --no-deploy
python scripts/common_tools/universal_gtav_builder.py --target-character franklin --skip-atlas --no-deploy
python scripts/common_tools/universal_gtav_builder.py --target-character trevor --skip-atlas --no-deploy

# ステップ 3: ステージングスロット反映
python scripts/common_tools/apply_characters.py --character player_zero
python scripts/common_tools/apply_characters.py --character franklin --avatar player_two_trevor
python scripts/common_tools/apply_characters.py --character all

# ステップ 4: RPF 再パック (OPEN + TOC 修正 + ASI/VToon/PhysBones 同期) して mods/ へ配置
python scripts/common_tools/repack_and_deploy_everything.py
```

---

## 10. アセット & ツールクレジット

本リポジトリには **Python 自動化スクリプト、C# Unity Editor プラグイン、C++ ASI ソース/ツール、ランチャー、ドキュメント、最小限の空ダミーメッシュのみ** が含まれています。3D キャラクターモデル・衣装・髪型・瞳テクスチャ・表情プリセットは各制作者に権利が帰属し **本リポジトリには同梱されていません**。公式ショップより各自ご入手ください:

### 10.1 アバター・衣装・ヘアー・アイテクスチャ

> **互換性についての注記：** 以下に掲載しているアセットは、開発・検証に使用した**動作確認済みのテスト用アバター構成**です。本プロジェクトはこれらの特定アセットに限定せず、**あらゆるアバターで動作する**ことを目的としています。

| カテゴリ | アセット名 | 制作者 / ショップ | 使用キャラクター | 公式リンク |
| :--- | :--- | :--- | :--- | :--- |
| **ベースアバター & カジュアル衣装** | オリジナル3Dモデル「しなの」 (*Shinano*) | ポンデロニウム研究所 (`ponderogen`) | Michael, Franklin | [BOOTH](https://ponderogen.booth.pm/items/6106863) / [ショップ](https://ponderogen.booth.pm/) |
| **ベースアバター & メイド服** | オリジナル3Dモデル『ミルティナ』 (*Milltina*) | DOLOS art (`dolosart`) | Trevor | [BOOTH](https://dolosart.booth.pm/items/6538026) / [ショップ](https://dolosart.booth.pm/) |
| **ドレス・靴・小物一式** | 【15アバター対応】エターナル・リユニオン【MA対応】 (*Eternal Reunion* + *Pocket Watch*) | VAGRANT (`Vagrant Brand`) | Michael | [BOOTH](https://vagrant.booth.pm/items/5634313) / [ショップ](https://vagrant.booth.pm/) |
| **ヘアー・猫耳・ヘアピン・ヘイロー (任意)** | ねこタイドボブヘア (*Neko Tied Bob hair*) | Li-ne (`Li-ne_Shop`) | Michael *(未設定時は Shinano 標準髪へ切替)* | [BOOTH](https://li-ne.booth.pm/items/7977491) / [ショップ](https://li-ne.booth.pm/) |
| **アイテクスチャ (Shinano 用・任意)** | `[eye17アバター対応]MoonButterfly eye & Rurune Make` | ha-oa | Michael, Franklin *(未設定時は `Shinano_face.png`)* | [BOOTH](https://ha-oa.booth.pm/items/8483652) / [ショップ](https://ha-oa.booth.pm/) |
| **アイテクスチャ (Milltina 用・任意)** | お魚が泳ぐ あわあわ水光 Eye Texture【10Color】【23Avatar】 (`Milltina_AWEyes`) | NAGIMA (`nagikawamart`) | Trevor *(未設定時は `Milltina_Face.png`)* | [BOOTH](https://nagikawamart.booth.pm/items/6837271) / [ショップ](https://nagikawamart.booth.pm/) |

### 10.2 ツール・シェーダー & オープンソースユーティリティ

| ツール / プロジェクト | 制作者 / 保守者 | パイプライン内の役割 | 公式リンク |
| :--- | :--- | :--- | :--- |
| **lilToon** (v2.4.1) | `lilxyzw` | 2K アトラス & `GTAVVToon.asi` のレイヤー/マスク/シェーダー設計基準 | [GitHub](https://github.com/lilxyzw/lilToon) / [Docs](https://lilxyzw.github.io/lilToon/) |
| **FaceEmo** (v1.7.0) | `suzuryg` | `.anim` 表情プリセット作成 (`ShinanoDefAdultNewv5.anim`, `Miltina_close eyes_Base_adult.anim`) | [GitHub](https://github.com/suzuryg/face-emo) / [Docs](https://suzuryg.github.io/face-emo/) |
| **Modular Avatar** (v1.18.7) | `bd_` (Nadena) | Unity (`waifuv4`) 上での衣装/ヘアー非破壊構築 | [GitHub](https://github.com/bdunderscore/modular-avatar) / [Site](https://modular-avatar.nadena.dev/) |
| **Blender** (4.0.2) | Blender Foundation | リギング・ウェイト転送・ブレンドシェイプ・確認レンダー | [公式サイト](https://www.blender.org/) |
| **Sollumz** (v2.9.0) | `Skylumz`, `Colton`, `alexguirre` | GTA V `.ydd` / `.yft` / XML 入出力用 Blender アドオン | [GitHub](https://github.com/Sollumz/Sollumz) / [Docs](https://docs.sollumz.org/) |
| **rage-cli** (`rage` 0.31.1) | `VIRUXE` | `.rpf` 展開・再パック、`--mips 1` `.ytd` 構築、RAGE レンダー | [GitHub](https://github.com/VIRUXE/rage-cli) |
| **RageOpenV** | `Chiheb-Bacha` | GTA V で `mods/` から RPF を読み込む `.asi` プラグイン | [GitHub](https://github.com/Chiheb-Bacha/RageOpenV) |
| **ScriptHookV** | `Alexander Blade` | `GTAVVToon.asi` / `GTAVPhysBones.asi` 用ランタイム Present・ホットキー基盤 | [公式サイト](https://www.dev-c.com/gtav/scripthookv/) |
| **Ultimate ASI Loader** | `ThirteenAG` | `.asi` 読み込み用プロキシ DLL (`dinput8.dll`) | [GitHub](https://github.com/ThirteenAG/Ultimate-ASI-Loader) |
