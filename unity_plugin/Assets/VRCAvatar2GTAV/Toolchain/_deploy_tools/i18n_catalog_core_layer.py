"""
i18n_catalog_core_layer.py
==========================
Layer 1 of 3 for the VRC2GTAV trilingual translation catalog.

Contains core CLI/path/setup/manager/deployment translations (`common.*`,
`paths.*`, `setup.*`, `manager.*`, `apply.*`, etc.).
"""

from typing import Dict


# Ordered subset of the trilingual ("en", "ja", "pt") catalog consumed by
# vrc2gtav_i18n.py to keep catalog files concise and maintainable.
CORE_TRANSLATION_CATALOG: Dict[str, Dict[str, str]] = {
    "common.language_option_help": {
        "en": "Interface language override (auto, en, ja, pt). Default: auto (system locale).",
        "ja": "UI言語を上書き指定します (auto, en, ja, pt)。既定値: auto (システムロケール)。",
        "pt": "Idioma da interface (auto, en, ja, pt). Padrão: auto (idioma do sistema).",
    },
    "common.yes_no_default_yes": {
        "en": "[Y/n]",
        "ja": "[Y/n]",
        "pt": "[S/n]",
    },
    "common.yes_no_default_no": {
        "en": "[y/N]",
        "ja": "[y/N]",
        "pt": "[s/N]",
    },
    "common.press_enter_to_continue": {
        "en": "Press Enter to continue...",
        "ja": "続行するには Enter キーを押してください...",
        "pt": "Pressione Enter para continuar...",
    },
    "paths.empty_path_error": {
        "en": "Empty path encountered while resolving configuration.",
        "ja": "設定の解決中に空のパスが検出されました。",
        "pt": "Caminho vazio encontrado ao resolver a configuração.",
    },
    "paths.config_not_found_explicit": {
        "en": "Specified configuration file not found: {path}",
        "ja": "指定された設定ファイルが見つかりません: {path}",
        "pt": "Arquivo de configuração especificado não encontrado: {path}",
    },
    "paths.config_not_found_env": {
        "en": "Configuration file pointed to by {env_var} was not found: {path}",
        "ja": "{env_var} が指す設定ファイルが見つかりません: {path}",
        "pt": "Arquivo apontado por {env_var} não encontrado: {path}",
    },
    "paths.config_not_found_default": {
        "en": "File '{filename}' not found. Make sure it exists in the project root or set {env_var}.",
        "ja": "ファイル '{filename}' が見つかりません。プロジェクトルートに存在するか、{env_var} を設定してください。",
        "pt": "Arquivo '{filename}' não encontrado. Certifique-se de que existe na raiz do projeto ou defina {env_var}.",
    },
    "paths.template_not_found_explicit": {
        "en": "Specified template file not found: {path}",
        "ja": "指定されたテンプレートファイルが見つかりません: {path}",
        "pt": "Arquivo template especificado não encontrado: {path}",
    },
    "paths.template_not_found_default": {
        "en": "Template file '{filename}' not found.",
        "ja": "テンプレートファイル '{filename}' が見つかりません。",
        "pt": "Arquivo template '{filename}' não encontrado.",
    },
    "paths.config_stat_error": {
        "en": "Could not read metadata for {path}: {error}",
        "ja": "{path} のメタデータを読み取れませんでした: {error}",
        "pt": "Não foi possível ler os metadados de {path}: {error}",
    },
    "paths.config_parse_error": {
        "en": "Syntax error while reading configuration '{path}': {error}",
        "ja": "設定ファイル '{path}' の読み込み中に構文エラーが発生しました: {error}",
        "pt": "Erro de sintaxe ao ler a configuração '{path}': {error}",
    },
    "paths.config_open_error": {
        "en": "Failed to open configuration file: {path}",
        "ja": "設定ファイルを開けませんでした: {path}",
        "pt": "Falha ao abrir o arquivo de configuração: {path}",
    },
    "paths.config_missing_directories": {
        "en": "Required section [directories] is missing in {path}.",
        "ja": "{path} に必須セクション [directories] がありません。",
        "pt": "Seção obrigatória [directories] ausente em {path}.",
    },
    "paths.section_not_found": {
        "en": "Section [{section}] not found in {path}.",
        "ja": "{path} にセクション [{section}] が見つかりません。",
        "pt": "Seção [{section}] não encontrada em {path}.",
    },
    "paths.option_not_found": {
        "en": "Key '{option}' not found in section [{section}] of {path}.",
        "ja": "{path} のセクション [{section}] にキー '{option}' が見つかりません。",
        "pt": "Chave '{option}' não encontrada na seção [{section}] de {path}.",
    },
    "paths.streamedpedprops_not_found": {
        "en": (
            "streamedpedprops.rpf not found for extraction at: {path}\n"
            "The staging folder x64v_extracted is missing or incomplete. On a clean game run the First-Run setup "
            "(setup_first_run.py, or the install button in the Unity panel). If the game already has mods, do NOT use it: "
            "extract mods/x64v.rpf instead, so the installed protagonists are kept (see docs/DEPLOYMENT_GUIDE.md)."
        ),
        "ja": (
            "展開用の streamedpedprops.rpf が見つかりません: {path}\n"
            "ステージングの x64v_extracted がないか不完全です。クリーンなゲームでは First-Run セットアップ"
            " (setup_first_run.py、または Unity パネルのインストールボタン) を実行してください。すでに MOD が入っている場合は使わず、"
            "導入済みの主人公を保つため mods/x64v.rpf を展開してください (docs/DEPLOYMENT_GUIDE.ja.md 参照)。"
        ),
        "pt": (
            "streamedpedprops.rpf não encontrado para extração em: {path}\n"
            "A pasta de staging x64v_extracted está ausente ou incompleta. Em um jogo limpo rode o First-Run "
            "(setup_first_run.py, ou o botão de instalar do painel do Unity). Se o jogo já tem mods, NÃO use: "
            "extraia o mods/x64v.rpf, para manter os protagonistas instalados (veja docs/DEPLOYMENT_GUIDE.pt-BR.md)."
        ),
    },
    "paths.extracting_streamedpedprops": {
        "en": "[INFO] Extracting {source_path} -> {target_dir}...",
        "ja": "[情報] {source_path} を {target_dir} に展開しています...",
        "pt": "[INFO] Extraindo {source_path} -> {target_dir}...",
    },
    "paths.restored_skeleton_backup": {
        "en": "[OK] Restored base skeleton from vanilla backup: {filename}",
        "ja": "[OK] バニラバックアップからベーススケルトンを復元しました: {filename}",
        "pt": "[OK] Esqueleto base restaurado do backup vanilla: {filename}",
    },
    "paths.extracting_vanilla_skeleton": {
        "en": "[INFO] Extracting vanilla skeleton '{filename}' from {archive_name}...",
        "ja": "[情報] {archive_name} からバニラスケルトン '{filename}' を抽出しています...",
        "pt": "[INFO] Extraindo esqueleto vanilla '{filename}' de {archive_name}...",
    },
    "paths.extracting_base_skeleton": {
        "en": "[INFO] Extracting base skeleton '{filename}' from {archive_name}...",
        "ja": "[情報] {archive_name} からベーススケルトン '{filename}' を抽出しています...",
        "pt": "[INFO] Extraindo esqueleto base '{filename}' de {archive_name}...",
    },
    "paths.skeleton_missing_run_setup": {
        "en": "Base skeleton '{path}' is missing. Run First-Run Setup (`python run_mod_manager.py --setup`) to extract vanilla files from your GTA V installation.",
        "ja": "ベーススケルトン '{path}' がありません。初回セットアップ (`python run_mod_manager.py --setup`) を実行して GTA V からバニラファイルを抽出してください。",
        "pt": "Esqueleto base '{path}' ausente. Execute a Configuração Inicial (`python run_mod_manager.py --setup`) para extrair os arquivos vanilla do seu GTA V.",
    },
    "paths.prop_dummy_not_found": {
        "en": "Prop dummy YDD not found at: {path}",
        "ja": "プロップ用ダミー YDD が見つかりません: {path}",
        "pt": "Prop dummy YDD não encontrado em: {path}",
    },
    "paths.props_dir_missing": {
        "en": "  [WARNING] Props directory not found: {path}",
        "ja": "  [警告] プロップディレクトリが見つかりません: {path}",
        "pt": "  [AVISO] Diretório de props não encontrado: {path}",
    },
    "paths.props_replaced_line": {
        "en": "      Prop dummies (p_*.ydd, {size_bytes} B):     {count}",
        "ja": "      プロップダミー置換 (p_*.ydd, {size_bytes} B): {count}",
        "pt": "      Dummies de props (p_*.ydd, {size_bytes} B):  {count}",
    },
    "paths.props_untouched_line": {
        "en": "      Other props/textures untouched:         {count}",
        "ja": "      その他のプロップ/テクスチャ未変更:       {count}",
        "pt": "      Outros props/texturas intocados:         {count}",
    },
    "paths.summary_header": {
        "en": "=== VRC2GTAV: Paths Loaded via .cfg ===",
        "ja": "=== VRC2GTAV: .cfg から読み込まれたパス ===",
        "pt": "=== VRC2GTAV: Caminhos Carregados via .cfg ===",
    },
    "paths.summary_cfg_file": {
        "en": "Config file (.cfg): {path}",
        "ja": "設定ファイル (.cfg): {path}",
        "pt": "Arquivo .cfg:       {path}",
    },
    "paths.summary_language": {
        "en": "Active language:    {language}",
        "ja": "使用中の言語:       {language}",
        "pt": "Idioma ativo:       {language}",
    },
    "paths.summary_os": {
        "en": "Operating System:   {system_name} ({release_name})",
        "ja": "オペレーティングシステム: {system_name} ({release_name})",
        "pt": "Sistema Operacional: {system_name} ({release_name})",
    },
    "paths.summary_project_root": {
        "en": "Project Root:       {path}",
        "ja": "プロジェクトルート: {path}",
        "pt": "Raiz do Projeto:    {path}",
    },
    "paths.summary_unity_assets": {
        "en": "Unity Assets:       {path}",
        "ja": "Unity アセット:     {path}",
        "pt": "Assets Unity:       {path}",
    },
    "paths.summary_staging": {
        "en": "Staging:            {path}",
        "ja": "ステージング:       {path}",
        "pt": "Staging:            {path}",
    },
    "paths.summary_gtav_mods": {
        "en": "GTA V Mods:         {path}",
        "ja": "GTA V Mods:         {path}",
        "pt": "GTA V Mods:         {path}",
    },
    "paths.summary_rage_cli": {
        "en": "RAGE CLI:           {path}",
        "ja": "RAGE CLI:           {path}",
        "pt": "RAGE CLI:           {path}",
    },
    "paths.summary_blender_exe": {
        "en": "Blender Exe:        {path}",
        "ja": "Blender 実行ファイル: {path}",
        "pt": "Blender Exe:        {path}",
    },
    "paths.summary_python_exe": {
        "en": "Python Exe:         {path}",
        "ja": "Python 実行ファイル: {path}",
        "pt": "Python Exe:         {path}",
    },
    "paths.summary_ffmpeg_exe": {
        "en": "FFmpeg Exe:         {path}",
        "ja": "FFmpeg 実行ファイル: {path}",
        "pt": "FFmpeg Exe:         {path}",
    },
    "paths.summary_dummy_ydd": {
        "en": "Dummy YDD:          {path}",
        "ja": "ダミー YDD:         {path}",
        "pt": "Dummy YDD:          {path}",
    },
    "paths.summary_prop_dummy_ydd": {
        "en": "Prop Dummy YDD:     {path}",
        "ja": "プロップダミー YDD: {path}",
        "pt": "Prop Dummy YDD:     {path}",
    },
    "paths.summary_x64v_mod_rpf": {
        "en": "x64v Mod RPF:       {path}",
        "ja": "x64v Mod RPF:       {path}",
        "pt": "x64v Mod RPF:       {path}",
    },
    "hand.invalid_vrc_armature": {
        "en": "Invalid VRChat armature when extracting hand bone targets.",
        "ja": "手のボーンターゲット抽出時に無効な VRChat アーマチュアが渡されました。",
        "pt": "Armature VRChat inválida ao extrair os alvos dos ossos das mãos.",
    },
    "hand.missing_required_bones": {
        "en": "Missing required bones while extracting VRChat armature targets: main={main_bones}, fingers={finger_bones}",
        "ja": "VRChat アーマチュアのターゲット抽出に必要なボーンが見つかりません: main={main_bones}, fingers={finger_bones}",
        "pt": "Ossos obrigatórios ausentes ao extrair alvos da armature VRChat: principais={main_bones}, dedos={finger_bones}",
    },
    "hand.invalid_gtav_armature": {
        "en": "Invalid GTA V armature for bone relocation.",
        "ja": "ボーン再配置用の GTA V アーマチュアが無効です。",
        "pt": "Armature GTA V inválida para realocação de ossos.",
    },
    "hand.yft_source_not_found": {
        "en": "Source .yft file not found: {path}",
        "ja": "元の .yft ファイルが見つかりません: {path}",
        "pt": "Arquivo .yft de origem não encontrado: {path}",
    },
    "hand.fragment_missing_drawable": {
        "en": "Fragment has no valid drawable in: {path}",
        "ja": "フラグメントに有効な drawable がありません: {path}",
        "pt": "Fragmento sem drawable válido em: {path}",
    },
    "hand.fragment_missing_skeleton": {
        "en": "Fragment has no valid skeleton in: {path}",
        "ja": "フラグメントに有効なスケルトンがありません: {path}",
        "pt": "Fragmento sem esqueleto válido em: {path}",
    },
    "hand.target_bone_disappeared": {
        "en": "Target bone '{bone_name}' disappeared after exporting {path}.",
        "ja": "エクスポート後にターゲットボーン '{bone_name}' が消失しました: {path}",
        "pt": "Osso alvo '{bone_name}' desapareceu após exportar {path}.",
    },
    "hand.roundtrip_error_excessive": {
        "en": "Excessive round-trip error while validating {filename}: {error_meters:.6f} m",
        "ja": "{filename} のラウンドトリップ検証で許容誤差を超えました: {error_meters:.6f} m",
        "pt": "Erro de round-trip excessivo ao validar {filename}: {error_meters:.6f} m",
    },
    "apply.banner": {
        "en": "=== GTA V UNIVERSAL AVATAR SLOT APPLICATOR ===",
        "ja": "=== GTA V 汎用アバタースロット適用ツール ===",
        "pt": "=== APLICADOR UNIVERSAL DE AVATARES GTA V ===",
    },
    "apply.project_root": {
        "en": "Project Root:    {path}",
        "ja": "プロジェクトルート: {path}",
        "pt": "Raiz do Projeto: {path}",
    },
    "apply.staging_rpf": {
        "en": "Staging RPF:     {path}",
        "ja": "ステージング RPF: {path}",
        "pt": "Staging RPF:     {path}",
    },
    "apply.patch_error": {
        "en": "[ERROR] Failed to replace {path}: {error}",
        "ja": "[エラー] {path} の置換に失敗しました: {error}",
        "pt": "[ERRO] Falha ao substituir {path}: {error}",
    },
    "apply.dir_uppr_models": {
        "en": "      Replaced uppr models:        {count}",
        "ja": "      置換された uppr モデル:      {count}",
        "pt": "      Modelos uppr substituídos:     {count}",
    },
    "apply.dir_textures": {
        "en": "      Texture dictionaries (.ytd):   {count}",
        "ja": "      テクスチャ辞書 (.ytd):         {count}",
        "pt": "      Dicionários de textura (.ytd): {count}",
    },
    "apply.dir_dummies": {
        "en": "      Dummies installed (629 B):     {count}",
        "ja": "      ダミー配置数 (629 B):          {count}",
        "pt": "      Dummies instalados (629 B):    {count}",
    },
    "apply.dir_untouched": {
        "en": "      Untouched files:               {count}",
        "ja": "      未変更ファイル:                {count}",
        "pt": "      Arquivos intocados:            {count}",
    },
    "apply.dummy_not_found": {
        "en": "[ERROR] Dummy YDD not found at: {path}",
        "ja": "[エラー] ダミー YDD が見つかりません: {path}",
        "pt": "[ERRO] Dummy YDD não encontrado em: {path}",
    },
    "apply.prop_dummy_not_found": {
        "en": "[ERROR] Prop dummy YDD not found at: {path}",
        "ja": "[エラー] プロップダミー YDD が見つかりません: {path}",
        "pt": "[ERRO] Prop Dummy YDD não encontrado em: {path}",
    },
    "apply.props_extract_failed": {
        "en": "[ERROR] Failed to prepare streamedpedprops_extracted: {error}",
        "ja": "[エラー] streamedpedprops_extracted の準備に失敗しました: {error}",
        "pt": "[ERRO] Falha ao preparar streamedpedprops_extracted: {error}",
    },
    "apply.unknown_character": {
        "en": "[ERROR] Unknown character key: {character_key}",
        "ja": "[エラー] 不明なキャラクターキーです: {character_key}",
        "pt": "[ERRO] Personagem desconhecido: {character_key}",
    },
    "apply.applying_header": {
        "en": "\n--- Applying {display_name} ({character_key}) ---",
        "ja": "\n--- {display_name} ({character_key}) を適用中 ---",
        "pt": "\n--- Aplicando {display_name} ({character_key}) ---",
    },
    "apply.missing_model_ydd": {
        "en": "[ERROR] Model YDD not found: {path}",
        "ja": "[エラー] モデル YDD が見つかりません: {path}",
        "pt": "[ERRO] Modelo YDD não encontrado: {path}",
    },
    "apply.missing_texture_ytd": {
        "en": "[ERROR] Texture YTD not found: {path}",
        "ja": "[エラー] テクスチャ YTD が見つかりません: {path}",
        "pt": "[ERRO] Textura YTD não encontrada: {path}",
    },
    "apply.missing_skeleton_yft": {
        "en": "[ERROR] Skeleton YFT not found: {path}",
        "ja": "[エラー] スケルトン YFT が見つかりません: {path}",
        "pt": "[ERRO] Esqueleto YFT não encontrado: {path}",
    },
    "apply.skeleton_updated": {
        "en": "  [{character_key}] Updated skeleton: {filename}",
        "ja": "  [{character_key}] スケルトン更新: {filename}",
        "pt": "  [{character_key}] Esqueleto atualizado: {filename}",
    },
    "apply.success": {
        "en": "\n[SUCCESS] Characters applied successfully into staging directories!",
        "ja": "\n[成功] ステージングディレクトリへのキャラクター適用が完了しました！",
        "pt": "\n[SUCESSO] Personagens aplicados com sucesso nos diretórios de staging!",
    },
    "apply.cli_description": {
        "en": "Apply VRChat avatars into GTA V clothing slots",
        "ja": "VRChat アバターを GTA V の衣装スロットに適用します",
        "pt": "Aplica avatares VRChat nos slots de roupas do GTA V",
    },
    "apply.cli_character_help": {
        "en": "Character to apply (player_zero=Michael, player_one=Franklin, player_two=Trevor, all=All)",
        "ja": "適用するキャラクター (player_zero=マイケル, player_one=フランクリン, player_two=トレバー, all=全員)",
        "pt": "Personagem a aplicar (player_zero=Michael, player_one=Franklin, player_two=Trevor, all=Todos)",
    },
    "apply.next_step_repack": {
        "en": "Run 'python repack_and_deploy_everything.py' to rebuild RPF archives and install into the game.",
        "ja": "'python repack_and_deploy_everything.py' を実行して RPF を再構築し、ゲームにインストールしてください。",
        "pt": "Execute 'python repack_and_deploy_everything.py' para gerar os arquivos RPF e instalar no jogo.",
    },
    "setup.prompt_current": {
        "en": "    Current in .cfg: {value}",
        "ja": "    現在の .cfg 設定: {value}",
        "pt": "    Atual no .cfg: {value}",
    },
    "setup.prompt_detected": {
        "en": "    Auto-detected:   {value}",
        "ja": "    自動検出値:      {value}",
        "pt": "    Detectado automaticamente: {value}",
    },
    "setup.prompt_input": {
        "en": "    Path [Enter = use '{suggested}']: ",
        "ja": "    パス [Enter = '{suggested}' を使用]: ",
        "pt": "    Caminho [Enter = usar '{suggested}']: ",
    },
    "setup.created_cfg": {
        "en": "[INFO] Created local configuration file from template: {path}",
        "ja": "[情報] テンプレートからローカル設定ファイルを作成しました: {path}",
        "pt": "[INFO] Arquivo de configuração local criado a partir do template: {path}",
    },
    "setup.step_gtav_title": {
        "en": "1) GTA V Legacy root directory",
        "ja": "1) GTA V レガシー版のルートフォルダ",
        "pt": "1) Pasta raiz do GTA V Legacy",
    },
    "setup.step_gtav_desc": {
        "en": "must contain GTA5.exe and x64v.rpf",
        "ja": "GTA5.exe と x64v.rpf を含む必要があります",
        "pt": "deve conter GTA5.exe e x64v.rpf",
    },
    "setup.step_assets_title": {
        "en": "2) Unity/VRChat Assets directory",
        "ja": "2) Unity/VRChat の Assets フォルダ",
        "pt": "2) Pasta Assets do Unity/VRChat",
    },
    "setup.step_assets_desc": {
        "en": "containing Shinano/, DOLOSart/, Vagrant Brand/, Li-ne/, etc.",
        "ja": "Shinano/、DOLOSart/、Vagrant Brand/、Li-ne/ 等を含む必要があります",
        "pt": "contendo Shinano/, DOLOSart/, Vagrant Brand/, Li-ne/, etc.",
    },
    "setup.step_blender_title": {
        "en": "3) Blender executable (with Sollumz add-on)",
        "ja": "3) Blender 実行ファイル (Sollumz アドオン導入済み)",
        "pt": "3) Executável do Blender (com add-on Sollumz)",
    },
    "setup.step_blender_desc": {
        "en": "e.g. C:/Program Files/Blender Foundation/Blender 4.0/blender.exe",
        "ja": "例: C:/Program Files/Blender Foundation/Blender 4.0/blender.exe",
        "pt": "ex.: C:/Program Files/Blender Foundation/Blender 4.0/blender.exe",
    },
    "setup.step_rage_title": {
        "en": "4) RAGE CLI executable (rage)",
        "ja": "4) RAGE CLI 実行ファイル (rage)",
        "pt": "4) Executável RAGE CLI (rage)",
    },
    "setup.step_rage_desc": {
        "en": "e.g. rage in PATH or full path to the rage binary",
        "ja": "例: PATH 上の rage または rage バイナリへのフルパス",
        "pt": "ex.: rage no PATH ou caminho completo para o binário rage",
    },
    "setup.saved_cfg": {
        "en": "[OK] Configuration saved to: {path}",
        "ja": "[OK] 設定を保存しました: {path}",
        "pt": "[OK] Configuração salva em: {path}",
    },
    "setup.source_rpf_missing": {
        "en": "Source RPF file not found: {path}",
        "ja": "元の RPF ファイルが見つかりません: {path}",
        "pt": "Arquivo RPF de origem não encontrado: {path}",
    },
    "setup.extracting_default": {
        "en": "Extracting {filename}",
        "ja": "{filename} を展開中",
        "pt": "Extraindo {filename}",
    },
    "setup.invalid_gtav_root": {
        "en": "[ERROR] Valid GTA V Legacy installation not found at: {path}\n        Ensure GTA5.exe and x64v.rpf exist in the configured folder.",
        "ja": "[エラー] 有効な GTA V レガシー版インストールが見つかりません: {path}\n        指定フォルダ内に GTA5.exe と x64v.rpf があるか確認してください。",
        "pt": "[ERRO] Instalação válida do GTA V Legacy não encontrada em: {path}\n       Certifique-se de que GTA5.exe e x64v.rpf existam na pasta configurada.",
    },
    "setup.rage_not_found": {
        "en": "[ERROR] RAGE CLI not found at '{rage_bin}'.\n        Install `rage` (https://github.com/VIRUXE/rage) and set it in vrc2gtav.cfg.",
        "ja": "[エラー] RAGE CLI が '{rage_bin}' に見つかりません。\n        `rage` (https://github.com/VIRUXE/rage) をインストールし、vrc2gtav.cfg で指定してください。",
        "pt": "[ERRO] RAGE CLI não encontrado em '{rage_bin}'.\n       Instale o binário `rage` (https://github.com/VIRUXE/rage) e informe o caminho no vrc2gtav.cfg.",
    },
    "setup.extracting_keys": {
        "en": "[INFO] Extracting cryptographic keys from GTA5.exe into {path}...",
        "ja": "[情報] GTA5.exe から暗号鍵を {path} に抽出しています...",
        "pt": "[INFO] Extraindo chaves criptográficas do GTA5.exe em {path}...",
    },
    "setup.keys_ready": {
        "en": "[OK] RAGE keys already available at: {path}",
        "ja": "[OK] RAGE 鍵ファイルは既に準備済みです: {path}",
        "pt": "[OK] Chaves RAGE já disponíveis em: {path}",
    },
    "setup.desc_extract_x64v": {
        "en": "Extracting vanilla x64v.rpf",
        "ja": "バニラ版 x64v.rpf を展開中",
        "pt": "Extraindo x64v.rpf vanilla",
    },
    "setup.x64v_ready": {
        "en": "[OK] x64v_extracted already prepared: {path}",
        "ja": "[OK] x64v_extracted は既に準備済みです: {path}",
        "pt": "[OK] x64v_extracted já preparado: {path}",
    },
    "setup.desc_extract_streamedpeds": {
        "en": "Extracting streamedpeds_players.rpf",
        "ja": "streamedpeds_players.rpf を展開中",
        "pt": "Extraindo streamedpeds_players.rpf",
    },
    "setup.streamedpeds_ready": {
        "en": "[OK] streamedpeds_players_extracted already prepared: {path}",
        "ja": "[OK] streamedpeds_players_extracted は既に準備済みです: {path}",
        "pt": "[OK] streamedpeds_players_extracted já preparado: {path}",
    },
    "setup.desc_extract_skeletons": {
        "en": "Extracting vanilla skeletons (.yft)",
        "ja": "バニラスケルトン (.yft) を抽出中",
        "pt": "Extraindo esqueletos vanilla (.yft)",
    },
    "setup.desc_extract_vanilla_peds_for_skeletons": {
        "en": "Extracting vanilla streamedpeds_players.rpf for skeletons",
        "ja": "スケルトン用にバニラ版 streamedpeds_players.rpf を抽出中",
        "pt": "Extraindo streamedpeds_players.rpf vanilla para esqueletos",
    },
    "setup.skeleton_backups_ready": {
        "en": "[OK] Vanilla skeleton backups already saved in: {path}",
        "ja": "[OK] バニラスケルトンのバックアップは既に保存済みです: {path}",
        "pt": "[OK] Backups de esqueletos vanilla já salvos em: {path}",
    },
    "setup.character_skeleton_ready": {
        "en": "[OK] Base skeleton ready ({character}): {path}",
        "ja": "[OK] ベーススケルトン準備完了 ({character}): {path}",
        "pt": "[OK] Esqueleto base pronto ({character}): {path}",
    },
    "setup.streamedpedprops_ready": {
        "en": "[OK] streamedpedprops_extracted ready: {path}",
        "ja": "[OK] streamedpedprops_extracted 準備完了: {path}",
        "pt": "[OK] streamedpedprops_extracted pronto: {path}",
    },
    "setup.mppatches_missing": {
        "en": "[ERROR] Required DLC mppatchesng not found at: {path}",
        "ja": "[エラー] 必須 DLC mppatchesng が見つかりません: {path}",
        "pt": "[ERRO] DLC obrigatório mppatchesng não encontrado em: {path}",
    },
    "setup.desc_extract_mppatchesng": {
        "en": "Extracting update/x64/dlcpacks/mppatchesng/dlc.rpf",
        "ja": "update/x64/dlcpacks/mppatchesng/dlc.rpf を展開中",
        "pt": "Extraindo update/x64/dlcpacks/mppatchesng/dlc.rpf",
    },
    "setup.mppatchesng_ready": {
        "en": "[OK] mppatchesng_extracted already prepared: {path}",
        "ja": "[OK] mppatchesng_extracted は既に準備済みです: {path}",
        "pt": "[OK] mppatchesng_extracted já preparado: {path}",
    },
    "setup.desc_extract_mppatches": {
        "en": "Extracting mppatches.rpf",
        "ja": "mppatches.rpf を展開中",
        "pt": "Extraindo mppatches.rpf",
    },
    "setup.mppatches_ready": {
        "en": "[OK] mppatches_extracted already prepared: {path}",
        "ja": "[OK] mppatches_extracted は既に準備済みです: {path}",
        "pt": "[OK] mppatches_extracted já preparado: {path}",
    },
    "setup.desc_extract_patchday4_dlc": {
        "en": "Extracting update/x64/dlcpacks/patchday4ng/dlc.rpf",
        "ja": "update/x64/dlcpacks/patchday4ng/dlc.rpf を展開中",
        "pt": "Extraindo update/x64/dlcpacks/patchday4ng/dlc.rpf",
    },
    "setup.patchday4_dlc_ready": {
        "en": "[OK] patchday4ng_dlc_extracted already prepared: {path}",
        "ja": "[OK] patchday4ng_dlc_extracted は既に準備済みです: {path}",
        "pt": "[OK] patchday4ng_dlc_extracted já preparado: {path}",
    },
    "setup.desc_extract_patchday4_rpf": {
        "en": "Extracting patchday4ng.rpf",
        "ja": "patchday4ng.rpf を展開中",
        "pt": "Extraindo patchday4ng.rpf",
    },
    "setup.patchday4_models_ready": {
        "en": "[OK] patchday4ng_models_extracted already prepared: {path}",
        "ja": "[OK] patchday4ng_models_extracted は既に準備済みです: {path}",
        "pt": "[OK] patchday4ng_models_extracted já preparado: {path}",
    },
    "setup.patchday4_optional_skipped": {
        "en": "[INFO] Optional DLC patchday4ng not found in gtav_root; skipping step.",
        "ja": "[情報] オプション DLC patchday4ng が gtav_root に見つからないためスキップします。",
        "pt": "[INFO] DLC opcional patchday4ng não encontrado em gtav_root; etapa ignorada.",
    },
    "setup.desc_extract_patchday_dlc": {
        "en": "Extracting update/x64/dlcpacks/{dlc}/dlc.rpf",
        "ja": "update/x64/dlcpacks/{dlc}/dlc.rpf を展開中",
        "pt": "Extraindo update/x64/dlcpacks/{dlc}/dlc.rpf",
    },
    "setup.patchday_dlc_ready": {
        "en": "[OK] {dlc}_dlc_extracted already prepared: {path}",
        "ja": "[OK] {dlc}_dlc_extracted は既に準備済みです: {path}",
        "pt": "[OK] {dlc}_dlc_extracted já preparado: {path}",
    },
    "setup.desc_extract_patchday_rpf": {
        "en": "Extracting {dlc}.rpf",
        "ja": "{dlc}.rpf を展開中",
        "pt": "Extraindo {dlc}.rpf",
    },
    "setup.patchday_models_ready": {
        "en": "[OK] {dlc}_models_extracted already prepared: {path}",
        "ja": "[OK] {dlc}_models_extracted は既に準備済みです: {path}",
        "pt": "[OK] {dlc}_models_extracted já preparado: {path}",
    },
    "setup.patchday_optional_skipped": {
        "en": "[INFO] Optional DLC {dlc} not found in gtav_root; skipping step.",
        "ja": "[情報] オプション DLC {dlc} が gtav_root に見つからないためスキップします。",
        "pt": "[INFO] DLC opcional {dlc} não encontrado em gtav_root; etapa ignorada.",
    },
    "setup.extraction_success": {
        "en": "\n[SUCCESS] First-Run setup and vanilla extraction completed successfully!",
        "ja": "\n[成功] 初回セットアップとバニラファイルの抽出が正常に完了しました！",
        "pt": "\n[SUCESSO] Configuração inicial e extração vanilla concluídas com sucesso!",
    },
    "setup.diag_header": {
        "en": "  FIRST-RUN DIAGNOSTICS (VRC2GTAV)",
        "ja": "  初回実行診断レポート (VRC2GTAV)",
        "pt": "  DIAGNÓSTICO DE PRIMEIRA EXECUÇÃO (VRC2GTAV)",
    },
    "setup.diag_tag_ok": {
        "en": "[OK]",
        "ja": "[OK]",
        "pt": "[OK]",
    },
    "setup.diag_tag_pending": {
        "en": "[PENDING]",
        "ja": "[未完了]",
        "pt": "[PENDENTE]",
    },
    "setup.banner_title": {
        "en": "  FIRST-RUN SETUP AND VANILLA GTA V ASSET EXTRACTION",
        "ja": "  初回セットアップおよびバニラ GTA V アセット抽出",
        "pt": "  CONFIGURAÇÃO INICIAL (FIRST-RUN) E EXTRAÇÃO DE ASSETS VANILLA DO GTA V",
    },
    "setup.banner_notice": {
        "en": "  No copyrighted GTA V files or paid VRChat assets are distributed in\n  this repository. We will configure your local paths and extract the\n  required vanilla files directly from your GTA V installation.",
        "ja": "  このリポジトリには著作権で保護された GTA V ファイルや有料 VRChat アセットは\n  一切含まれていません。ローカルパスを設定し、お使いの GTA V インストール先から\n  必要なバニラファイルを直接抽出します。",
        "pt": "  Nenhum arquivo protegido do GTA V ou asset pago de VRChat é distribuído\n  neste repositório. Vamos configurar seus caminhos locais e extrair os\n  arquivos vanilla necessários diretamente da sua instalação do GTA V.",
    },
    "setup.unity_assets_warning": {
        "en": "[WARNING] Unity Assets folder does not exist or is unreachable: {path}\n          GTA V extraction will proceed, but point to your assets before compiling textures and 3D models.",
        "ja": "[警告] Unity Assets フォルダが存在しないかアクセスできません: {path}\n       GTA V の抽出は続行しますが、テクスチャや 3D モデルをコンパイルする前にアセットパスを指定してください。",
        "pt": "[AVISO] A pasta Assets Unity ainda não existe ou não está acessível: {path}\n        A extração do GTA V continuará, mas certifique-se de apontar para seus assets antes de compilar texturas e modelos 3D.",
    },
    "setup.cli_description": {
        "en": "First-Run wizard and vanilla GTA V extractor for vrc2gtav",
        "ja": "vrc2gtav 用 初回セットアップウィザード兼 GTA V バニラアセット抽出ツール",
        "pt": "Assistente First-Run e extrator de arquivos vanilla do GTA V para vrc2gtav",
    },
    "setup.cli_check_only": {
        "en": "Display diagnostics only without modifying files",
        "ja": "ファイルを変更せずに診断結果のみ表示します",
        "pt": "Apenas exibe o diagnóstico sem modificar arquivos",
    },
    "setup.cli_non_interactive": {
        "en": "Do not ask interactive questions (use autodetect / vrc2gtav.cfg / CLI flags)",
        "ja": "対話プロンプトを表示せず自動検出 / vrc2gtav.cfg / CLI 引数を使用します",
        "pt": "Não faz perguntas no terminal (usa autodetecção / vrc2gtav.cfg / flags CLI)",
    },
    "setup.cli_force": {
        "en": "Re-extract vanilla RPFs even if folders already exist in staging/",
        "ja": "staging/ にフォルダが存在していてもバニラ RPF を再抽出します",
        "pt": "Reextrai os RPFs vanilla mesmo se as pastas já existirem em staging/",
    },
    "setup.cli_gtav_root": {
        "en": "GTA V Legacy root folder",
        "ja": "GTA V レガシー版のルートフォルダ",
        "pt": "Pasta raiz do GTA V Legacy",
    },
    "setup.cli_unity_assets": {
        "en": "Unity project Assets folder",
        "ja": "Unity プロジェクトの Assets フォルダ",
        "pt": "Pasta Assets do projeto Unity",
    },
    "setup.cli_blender": {
        "en": "Blender executable path",
        "ja": "Blender 実行ファイルのパス",
        "pt": "Executável do Blender",
    },
    "setup.cli_rage": {
        "en": "RAGE CLI (rage) executable",
        "ja": "RAGE CLI (rage) 実行ファイル",
        "pt": "Executável RAGE CLI (rage)",
    },
    "setup.cli_python": {
        "en": "Python 3 executable",
        "ja": "Python 3 実行ファイル",
        "pt": "Executável Python 3",
    },
    "setup.prompt_download_blender": {
        "en": "Blender 4.0.2 not found or wrong version. Download portable Blender 4.0.2 + Sollumz now?",
        "ja": "Blender 4.0.2 が見つからないかバージョンが異なります。ポータブル版 Blender 4.0.2 + Sollumz をダウンロードしますか？",
        "pt": "Blender 4.0.2 não encontrado ou versão incompatível. Baixar Blender 4.0.2 portátil + Sollumz agora?",
    },
    "setup.prompt_download_sollumz": {
        "en": "Sollumz add-on is missing in Blender 4.0.2. Download and install Sollumz now?",
        "ja": "Blender 4.0.2 に Sollumz アドオンが見つかりません。ダウンロードしてインストールしますか？",
        "pt": "O add-on Sollumz não foi encontrado no Blender 4.0.2. Baixar e instalar o Sollumz agora?",
    },
    "enhanced.read": {
        "en": "Reading Enhanced",
        "pt": "Lendo arquivos do Enhanced",
        "ja": "Enhanced のファイルを読み込み中",
    },
    "enhanced.list": {
        "en": "Listing slots",
        "pt": "Listando componentes",
        "ja": "スロットを確認中",
    },
    "enhanced.convert": {
        "en": "Converting to Gen9",
        "pt": "Convertendo para Gen9",
        "ja": "Gen9 に変換中",
    },
    "enhanced.replace": {
        "en": "Replacing files",
        "pt": "Substituindo arquivos",
        "ja": "ファイルを置換中",
    },
    "enhanced.pack": {
        "en": "Building archives",
        "pt": "Empacotando arquivos",
        "ja": "アーカイブを作成中",
    },
    "enhanced.count": {
        "en": "{count} files to replace",
        "pt": "{count} arquivos para substituir",
        "ja": "置換対象は {count} ファイル",
    },
    "enhanced.replaced": {
        "en": "{count} files replaced, {added} added",
        "pt": "{count} arquivos substituídos, {added} adicionados",
        "ja": "{count} ファイルを置換、{added} ファイルを追加",
    },
    "enhanced.backup": {
        "en": "Saving the backups: {done} of {total} MB",
        "pt": "Salvando os backups: {done} de {total} MB",
        "ja": "バックアップを保存中: {done} / {total} MB",
    },
    "enhanced.write": {
        "en": "{size} MB written to {path}",
        "pt": "{size} MB gravados em {path}",
        "ja": "{path} に {size} MB を書き込みました",
    },
    "enhanced.dlc": {
        "en": "Clearing {count} DLC components",
        "pt": "Limpando {count} componentes do DLC",
        "ja": "DLC の {count} 個のパーツをクリア中",
    },
    "enhanced.done": {
        "en": "Done",
        "pt": "Concluído",
        "ja": "完了",
    },
    "enhanced.runtime_sync": {
        "en": "Updating the run-time files of {count} avatars in {path}",
        "pt": "Atualizando os arquivos de execução de {count} avatares em {path}",
        "ja": "{path} の実行時ファイル（アバター {count} 体）を更新中",
    },
    "enhanced.runtime_done": {
        "en": "Run-time files updated: {files}",
        "pt": "Arquivos de execução atualizados: {files}",
        "ja": "実行時ファイルを更新しました: {files}",
    },
    "enhanced.runtime_nothing": {
        "en": "Run-time files were already up to date",
        "pt": "Os arquivos de execução já estavam atualizados",
        "ja": "実行時ファイルはすでに最新でした",
    },
    "enhanced.preflight_check": {
        "en": "Checking the game folder, the registry and the room for {count} avatars",
        "pt": "Conferindo a pasta do jogo, o registro e o espaço para {count} avatares",
        "ja": "ゲームフォルダ、登録情報、{count} 体分の空き容量を確認中",
    },
    "enhanced.preflight_dlc": {
        "en": "Looking for the DLC packs that hold their own copy of these peds",
        "pt": "Procurando os DLCs que têm cópia própria desses peds",
        "ja": "これらのペドの独自コピーを持つ DLC パックを検索中",
    },
    "enhanced.runtime_step_generate": {
        "en": "Building the VToon data files of {count} avatars",
        "pt": "Montando os arquivos de dados do VToon de {count} avatares",
        "ja": "{count} 体のアバターの VToon データファイルを作成中",
    },
    "enhanced.runtime_step_publish": {
        "en": "Publishing the run-time files",
        "pt": "Publicando os arquivos de execução",
        "ja": "実行時ファイルを公開中",
    },
    "enhanced.runtime_plugin_missing": {
        "en": "{name} not found in {path}: copy the compiled plugin to the game folder by hand ({builder} builds it)",
        "pt": "{name} não encontrado em {path}: copie o plugin compilado para a pasta do jogo à mão ({builder} o compila)",
        "ja": "{path} に {name} が見つかりません。コンパイル済みのプラグインを手動でゲームフォルダにコピーしてください（{builder} でビルドできます）",
    },
    "enhanced.runtime_direct": {
        "en": "This command does not touch the run-time files (data, draw filter, chains, plugins): use enhanced\\builder.bat to build and install together.",
        "pt": "Este comando não mexe nos arquivos de execução (dados, filtro de desenho, cadeias, plugins): use enhanced\\builder.bat para construir e instalar juntos.",
        "ja": "このコマンドは実行時ファイル（データ、描画フィルタ、チェーン、プラグイン）を変更しません。構築とインストールをまとめて行うには enhanced\\builder.bat を使用してください。",
    },
    "enhanced.runtime_invalid": {
        "en": "The run-time data cannot be built: {reason}. Nothing was changed.",
        "pt": "Os dados de execução não podem ser montados: {reason}. Nada foi alterado.",
        "ja": "実行時データを作成できません: {reason}。何も変更されていません。",
    },
    "enhanced.runtime_unknown_installed": {
        "en": "The run-time data in {path} speaks of avatars this build would leave out ({names}): they would lose their VToon and chains. Build them in the same batch, in this builder folder. Nothing was changed.",
        "pt": "Os dados de execução em {path} falam de avatares que este build deixaria de fora ({names}): eles perderiam o VToon e as cadeias. Construa todos no mesmo lote, nesta pasta do builder. Nada foi alterado.",
        "ja": "{path} の実行時データには、このビルドで除外されてしまうアバター（{names}）が含まれています。VToon とチェーンが失われます。同じバッチで、このビルダーフォルダ内で一緒に構築してください。何も変更されていません。",
    },
    "enhanced.runtime_incomplete": {
        "en": "The run-time data cannot describe every installed avatar: {problems}. Build these avatars again, in the same batch and in this builder folder ({path}), so each one has its current package. Nothing was changed.",
        "pt": "Os dados de execução não conseguem descrever todos os avatares instalados: {problems}. Construa esses avatares de novo, no mesmo lote e nesta pasta do builder ({path}), para que cada um tenha o pacote atual. Nada foi alterado.",
        "ja": "インストール済みのすべてのアバターを実行時データに含められません: {problems}。それぞれが現在のパッケージを持つよう、同じバッチで、このビルダーフォルダ（{path}）内で再構築してください。何も変更されていません。",
    },
    "enhanced.runtime_problem_missing": {
        "en": "no package: {peds}",
        "pt": "sem pacote: {peds}",
        "ja": "パッケージなし: {peds}",
    },
    "enhanced.runtime_problem_changed": {
        "en": "package different from the installed one: {peds}",
        "pt": "pacote diferente do instalado: {peds}",
        "ja": "インストール済みと異なるパッケージ: {peds}",
    },
    "enhanced.runtime_problem_unusable": {
        "en": "no draw filter (the conversion found no mesh the VToon accepts: see the [VToon] line of the log): {peds}",
        "pt": "sem filtro de desenho (a conversão não achou malha que o VToon aceite: veja a linha [VToon] do log): {peds}",
        "ja": "描画フィルタなし（変換で VToon が受け付けるメッシュが見つかりませんでした。ログの [VToon] 行を参照）: {peds}",
    },
    "enhanced.runtime_failed": {
        "en": "The archives are installed, but the run-time data in {path} could not be updated: {reason}. The VToon data, draw filter and chains there are the previous ones, and the registry still says what they hold: fix the cause and build again.",
        "pt": "Os arquivos estão instalados, mas os dados de execução em {path} não puderam ser atualizados: {reason}. Os dados do VToon, o filtro de desenho e as cadeias de lá são os anteriores e o registro continua dizendo o que eles guardam: corrija a causa e construa de novo.",
        "ja": "アーカイブはインストールされましたが、{path} の実行時データを更新できませんでした: {reason}。そこの VToon データ、描画フィルタ、チェーンは以前のままで、登録情報も以前の内容を指しています。原因を修正して再度構築してください。",
    },
    "enhanced.runtime_removed": {
        "en": "No avatar of the builder is installed any more: run-time data removed ({files})",
        "pt": "Nenhum avatar do builder está mais instalado: dados de execução removidos ({files})",
        "ja": "ビルダーのアバターがインストールされていないため、実行時データを削除しました（{files}）",
    },
    "enhanced.runtime_stripped": {
        "en": "Restored {peds}: their chains and point of view were taken out of the run-time files ({files}); the data files are left as they are ({reason}).",
        "pt": "Restaurado {peds}: as cadeias e o ponto de vista foram retirados dos arquivos de execução ({files}); os arquivos de dados ficam como estão ({reason}).",
        "ja": "{peds} を復元しました。チェーンと視点を実行時ファイル（{files}）から削除しました。データファイルはそのままです（{reason}）。",
    },
    "enhanced.game_running": {
        "en": "GTA V Enhanced is running. Close it first: it locks the archives and the plugins this builder replaces. Nothing was changed.",
        "pt": "O GTA V Enhanced está aberto. Feche-o primeiro: ele trava os arquivos e os plugins que este builder substitui. Nada foi alterado.",
        "ja": "GTA V Enhanced が起動中です。先に終了してください。このビルダーが置き換えるアーカイブとプラグインがロックされます。何も変更されていません。",
    },
    "enhanced.runtime_root_ambiguous": {
        "en": "The mods folder {mods} is not named 'mods', so the run-time files (plugins, data, chains) would go to {parent}, a folder it may share with other mods folders. Set VRC2GTAV_ENHANCED_RUNTIME_DIR to the folder that must receive them. Nothing was changed.",
        "pt": "A pasta de mods {mods} não se chama 'mods', então os arquivos de execução (plugins, dados, cadeias) iriam para {parent}, uma pasta que ela pode dividir com outras pastas de mods. Defina VRC2GTAV_ENHANCED_RUNTIME_DIR com a pasta que deve recebê-los. Nada foi alterado.",
        "ja": "mods フォルダ {mods} の名前が 'mods' ではないため、実行時ファイル（プラグイン、データ、チェーン）は他の mods フォルダと共有される可能性のある {parent} に置かれます。受け取るフォルダを VRC2GTAV_ENHANCED_RUNTIME_DIR に設定してください。何も変更されていません。",
    },
    "enhanced.installed_archive_missing": {
        "en": "The installed {archive} is missing, but this builder's registry lists {peds} in it. Building {batch} alone would start from the original archive and send them back to the originals. Build them together or restore them first. Nothing was changed.",
        "pt": "O {archive} instalado não existe, mas o registro deste builder lista {peds} nele. Construir só {batch} partiria do arquivo original e devolveria os outros aos originais. Construa todos juntos ou restaure-os antes. Nada foi alterado.",
        "ja": "インストール済みの {archive} が見つかりませんが、このビルダーの登録には {peds} が含まれています。{batch} だけを構築すると元のアーカイブから始まり、他のアバターが元に戻ります。まとめて構築するか、先に復元してください。何も変更されていません。",
    },
    "enhanced.no_room": {
        "en": "Not enough room for {what} on {path}: about {need} GB needed, {free} GB free. Nothing was changed.",
        "pt": "Sem espaço para {what} em {path}: cerca de {need} GB necessários, {free} GB livres. Nada foi alterado.",
        "ja": "{path} に {what} の空き容量が足りません。約 {need} GB 必要ですが、空きは {free} GB です。何も変更されていません。",
    },
    "enhanced.dlc_search_failed": {
        "en": "The search for {ped} in {path} failed: {error}. Nothing was changed.",
        "pt": "A busca de {ped} em {path} falhou: {error}. Nada foi alterado.",
        "ja": "{path} での {ped} の検索に失敗しました: {error}。何も変更されていません。",
    },
    "enhanced.runtime_leftover": {
        "en": "A previous update left {names} beside the installed files. A .old file is the previous copy of an update that could not be completed: put the right file back (rename it over the installed one) or delete it. A .new file is a copy that was never finished: delete it. Then build again. Nothing was changed.",
        "pt": "Uma atualização anterior deixou {names} ao lado dos arquivos instalados. Um arquivo .old é a cópia anterior de uma atualização que não terminou: devolva o arquivo certo (renomeie-o sobre o instalado) ou apague. Um arquivo .new é uma cópia que nunca foi concluída: apague. Depois construa de novo. Nada foi alterado.",
        "ja": "前回の更新で {names} がインストール済みファイルの隣に残っています。.old は完了しなかった更新の以前のコピーです。正しいファイルを戻す（名前を変更して上書き）か削除してください。.new は完成しなかったコピーです。削除してください。その後、再度構築してください。何も変更されていません。",
    },
    "enhanced.runtime_rollback_failed": {
        "en": "Updating the run-time files failed ({reason}) and these could not be put right: {files}. The next operation of this builder finishes undoing it by itself: run it again.",
        "pt": "A atualização dos arquivos de execução falhou ({reason}) e estes não puderam ser acertados: {files}. A próxima operação deste builder termina de desfazer sozinha; rode-a de novo.",
        "ja": "実行時ファイルの更新に失敗し（{reason}）、次のファイルを元に戻せませんでした: {files}。このビルダーの次の操作が自動的に元に戻します。もう一度実行してください。",
    },
    "enhanced.runtime_recovery_blocked": {
        "en": "An earlier update of the run-time files was left unfinished, and there is a file in place of one it has to put back that is not the one it made: {files}. Nothing was changed. Put the previous copy back by hand (rename it over the file) or delete the file, and run the builder again.",
        "pt": "Uma atualização anterior dos arquivos de execução ficou inacabada, e há um arquivo no lugar de um que ela precisa devolver que não é o que ela fez: {files}. Nada foi alterado. Devolva a cópia anterior à mão (renomeie-a sobre o arquivo) ou apague o arquivo, e rode o builder de novo.",
        "ja": "以前の実行時ファイル更新が未完了で、元に戻すべきファイルの場所に、その更新が作ったものではないファイルがあります: {files}。何も変更していません。以前のコピーを手動で戻す（ファイル名を変更して上書きする）か、そのファイルを削除してから、もう一度ビルダーを実行してください。",
    },
    "enhanced.runtime_cleanup_warning": {
        "en": "Run-time files updated, but the previous copy {name} could not be deleted ({error}): delete it by hand before the next build.",
        "pt": "Arquivos de execução atualizados, mas a cópia anterior {name} não pôde ser apagada ({error}): apague-a à mão antes do próximo build.",
        "ja": "実行時ファイルを更新しましたが、以前のコピー {name} を削除できませんでした（{error}）。次の構築の前に手動で削除してください。",
    },
    "enhanced.runtime_plugin_invalid": {
        "en": "The plugin {name} is not the one this builder expects: {reason}. Nothing was changed.",
        "pt": "O plugin {name} não é o que este builder espera: {reason}. Nada foi alterado.",
        "ja": "プラグイン {name} はこのビルダーが想定するものではありません: {reason}。何も変更されていません。",
    },
    "enhanced.runtime_changed": {
        "en": "The package of {peds} changed while the build was running, so the data would not describe what was installed. Build again. Nothing was changed.",
        "pt": "O pacote de {peds} mudou durante o build, então os dados não descreveriam o que foi instalado. Construa de novo. Nada foi alterado.",
        "ja": "ビルド中に {peds} のパッケージが変更されたため、データがインストールされた内容と一致しません。もう一度構築してください。何も変更されていません。",
    },
    "enhanced.registry_unreadable": {
        "en": "The registry {path} of the avatars this builder installed cannot be read ({reason}). Fix or delete it (the installed avatars stay as they are) and build again, all the avatars together. Nothing was changed.",
        "pt": "O registro {path} dos avatares que este builder instalou não pode ser lido ({reason}). Conserte ou apague (os avatares instalados continuam como estão) e construa de novo, todos os avatares juntos. Nada foi alterado.",
        "ja": "このビルダーがインストールしたアバターの登録ファイル {path} を読み取れません（{reason}）。修正または削除してください（インストール済みのアバターはそのままです）。その後、全アバターをまとめて再構築してください。何も変更されていません。",
    },
    "enhanced.registry_forgotten": {
        "en": "The registry lists {peds}, but {archive} is not in the mods folder any more: they are taken as not installed.",
        "pt": "O registro lista {peds}, mas {archive} não está mais na pasta de mods: eles são tratados como não instalados.",
        "ja": "登録には {peds} がありますが、mods フォルダに {archive} がないため、未インストールとして扱います。",
    },
    "enhanced.restore_skipped": {
        "en": "{archive} is not installed: there is nothing to restore in it for {peds}.",
        "pt": "{archive} não está instalado: não há o que restaurar nele para {peds}.",
        "ja": "{archive} はインストールされていないため、{peds} について復元するものはありません。",
    },
    "enhanced.runtime_restore_failed": {
        "en": "Restored {peds}, but the run-time files in {path} could not be updated: {reason}. Their chains and point of view may still be there: fix the cause and restore again.",
        "pt": "Restaurado {peds}, mas os arquivos de execução em {path} não puderam ser atualizados: {reason}. As cadeias e o ponto de vista deles podem continuar lá: corrija a causa e restaure de novo.",
        "ja": "{peds} を復元しましたが、{path} の実行時ファイルを更新できませんでした: {reason}。チェーンと視点が残っている可能性があります。原因を修正して再度復元してください。",
    },
    "enhanced.runtime_reason_unregistered": {
        "en": "no registry of installed avatars: the data files may belong to avatars this builder did not install (enhanced\\clean_runtime.bat lists them and removes them with --apply, after a backup)",
        "pt": "não há registro de avatares instalados: os arquivos de dados podem ser de avatares que este builder não instalou (enhanced\\clean_runtime.bat os lista e remove com --apply, depois de um backup)",
        "ja": "インストール済みアバターの登録がないため、データファイルはこのビルダーが入れていないアバターのものかもしれません（enhanced\\clean_runtime.bat で一覧表示でき、--apply でバックアップ後に削除できます）",
    },
    "enhanced.runtime_reason_unmanaged": {
        "en": "the installed data also names avatars or banks this builder cannot tie to an installed avatar ({names}); enhanced\\clean_runtime.bat lists them and removes them with --apply, after a backup",
        "pt": "os dados instalados também citam avatares ou bancos que este builder não consegue ligar a um avatar instalado ({names}); enhanced\\clean_runtime.bat os lista e remove com --apply, depois de um backup",
        "ja": "インストール済みのデータには、このビルダーがインストール済みアバターと結び付けられないアバターまたはバンク（{names}）も含まれています。enhanced\\clean_runtime.bat で一覧表示でき、--apply でバックアップ後に削除できます",
    },
    "enhanced.restore_nothing_registered": {
        "en": "No avatar installed by this builder is registered, so there is nothing to restore by name. If data files of avatars installed by hand are left in {path}, enhanced\\clean_runtime.bat lists them and --apply removes them (after a backup).",
        "pt": "Nenhum avatar instalado por este builder está registrado, então não há o que restaurar pelo nome. Se sobraram arquivos de dados de avatares instalados à mão em {path}, enhanced\\clean_runtime.bat os lista e --apply os remove (depois de um backup).",
        "ja": "このビルダーがインストールしたアバターは登録されていないため、名前で復元するものはありません。手動でインストールしたアバターのデータファイルが {path} に残っている場合は、enhanced\\clean_runtime.bat で一覧表示でき、--apply で（バックアップ後に）削除できます。",
    },
    "enhanced.restore_nothing_done": {
        "en": "Nothing to restore: none of the requested avatars has its archive installed. Nothing was changed.",
        "pt": "Nada a restaurar: nenhum dos avatares pedidos tem o arquivo instalado. Nada foi alterado.",
        "ja": "復元するものはありません。指定されたアバターのアーカイブはインストールされていません。何も変更されていません。",
    },
    "enhanced.clean_listing": {
        "en": "Run-time files of the builder in {path}: {files}. They hold the banks of the avatars with the ids {ids} and name {names}.",
        "pt": "Arquivos de execução do builder em {path}: {files}. Eles guardam os bancos dos avatares com os ids {ids} e citam {names}.",
        "ja": "{path} にあるビルダーの実行時ファイル: {files}。ID {ids} のアバターのバンクを保持し、{names} を参照しています。",
    },
    "enhanced.clean_nothing": {
        "en": "No run-time data file of the builder in {path}: nothing to clean.",
        "pt": "Não há arquivo de dados de execução do builder em {path}: nada a limpar.",
        "ja": "{path} にビルダーの実行時データファイルはありません。クリーンアップするものはありません。",
    },
    "enhanced.clean_need_apply": {
        "en": "Nothing was removed. Run it again with --apply to save these files in the backups folder and remove them (the plugins and VToonTrace.ini stay; the avatars' archives are not touched).",
        "pt": "Nada foi removido. Rode de novo com --apply para guardar esses arquivos na pasta de backups e removê-los (os plugins e o VToonTrace.ini ficam; os arquivos dos avatares não são tocados).",
        "ja": "何も削除していません。--apply を付けて再実行すると、これらのファイルをバックアップフォルダに保存してから削除します（プラグインと VToonTrace.ini は残り、アバターのアーカイブには触れません）。",
    },
    "enhanced.clean_done": {
        "en": "Removed from {path}: {files}. They were saved first in {backups}. The next build makes the data of the avatars it builds and of the installed ones again; avatars installed by hand that are not in the batch stay without VToon until they are built.",
        "pt": "Removidos de {path}: {files}. Foram guardados antes em {backups}. O próximo build refaz os dados dos avatares que ele constrói e dos instalados; avatares instalados à mão que não estejam no lote ficam sem VToon até serem construídos.",
        "ja": "{path} から削除しました: {files}。事前に {backups} へ保存してあります。次回のビルドで、構築するアバターとインストール済みアバターのデータが再作成されます。手動でインストールされ、バッチに含まれないアバターは、構築されるまで VToon なしになります。",
    },
    "enhanced.operation_running": {
        "en": "Another operation of this builder is running on {path} (process {pid}, since {since}). Wait for it to finish. Nothing was changed.",
        "pt": "Outra operação deste builder está rodando em {path} (processo {pid}, desde {since}). Espere terminar. Nada foi alterado.",
        "ja": "このビルダーの別の操作が {path} で実行中です（プロセス {pid}、開始 {since}）。終了を待ってください。何も変更されていません。",
    },
    "enhanced.runtime_problem_unfinished": {
        "en": "an installation that did not finish (build it again, or restore it): {peds}",
        "pt": "uma instalação que não terminou (construa de novo ou restaure): {peds}",
        "ja": "完了していないインストール（もう一度構築するか、復元してください）: {peds}",
    },

    "enhanced.runtime_state_changed": {
        "en": "{peds} was installed, restored or put back by hand while the build was running, so the data would not describe what is installed. Build again. Nothing was changed.",
        "pt": "{peds} foi instalado, restaurado ou recolocado à mão enquanto o build rodava, então os dados não descreveriam o que está instalado. Construa de novo. Nada foi alterado.",
        "ja": "ビルド中に {peds} が手動でインストール・復元・差し替えされたため、データがインストール内容と一致しません。もう一度構築してください。何も変更されていません。",
    },

    "enhanced.registry_pending_unverified": {
        "en": "The registry marks {peds} as restored but does not say which archive the restore left (it was written by an earlier version): they are taken as installed. Run the restore again to be sure.",
        "pt": "O registro marca {peds} como restaurado mas não diz qual arquivo o restore deixou (foi escrito por uma versão anterior): eles são tratados como instalados. Rode o restore de novo para ter certeza.",
        "ja": "登録では {peds} は復元済みですが、復元後のアーカイブが記録されていません（以前のバージョンが書いたもの）: インストール済みとして扱います。確実にするには復元をもう一度実行してください。",
    },

    "enhanced.lock_unusable": {
        "en": "The lock file {path} cannot be used ({reason}). The mods folder must accept writing and file locks (a network drive or a synced folder may not). Nothing was changed.",
        "pt": "O arquivo de trava {path} não pode ser usado ({reason}). A pasta de mods precisa aceitar escrita e trava de arquivo (um disco de rede ou pasta sincronizada pode não aceitar). Nada foi alterado.",
        "ja": "ロックファイル {path} を使えません（{reason}）。mods フォルダは書き込みとファイルロックを受け付ける必要があります（ネットワークドライブや同期フォルダでは使えないことがあります）。何も変更されていません。",
    },

    "enhanced.clean_changed": {
        "en": "{files} changed after it was saved: it was not removed (it has no backup). Run this tool again. Nothing was removed.",
        "pt": "{files} mudou depois de salvo: não foi removido (não tem backup). Rode esta ferramenta de novo. Nada foi removido.",
        "ja": "{files} は保存後に変更されました。バックアップがないため削除しませんでした。このツールをもう一度実行してください。何も削除されていません。",
    },

    "enhanced.runtime_recovered_finished": {
        "en": "An update of the run-time files that an earlier operation left half done was finished: {files}.",
        "pt": "Uma atualização dos arquivos de execução que uma operação anterior deixou pela metade foi concluída: {files}.",
        "ja": "以前の操作が途中で止めた実行時ファイルの更新を完了しました: {files}。",
    },

    "enhanced.runtime_recovered_lost": {
        "en": "An update of the run-time files that an earlier operation left half done was undone, but these files were missing and nothing beside them could put them back: {files}. The next build makes the data files again; if it refuses because the profile file is missing while the other data files are there, `enhanced\\clean_runtime.bat --apply` removes them first. A lost .ini goes back to its defaults.",
        "pt": "Uma atualização dos arquivos de execução que uma operação anterior deixou pela metade foi desfeita, mas estes arquivos não existiam mais e nada ao lado deles podia devolvê-los: {files}. O próximo build faz de novo os arquivos de dados; se ele recusar porque falta o arquivo de perfis e os outros dados estão lá, `enhanced\\clean_runtime.bat --apply` os remove antes. Um .ini perdido volta aos valores padrão.",
        "ja": "以前の操作が途中で止めた実行時ファイルの更新を取り消しましたが、次のファイルは存在せず、元に戻せるものもありませんでした: {files}。次の構築でデータファイルが作り直されます。プロファイルファイルがなく他のデータファイルだけが残っているために拒否された場合は、先に `enhanced\\clean_runtime.bat --apply` で削除してください。失われた .ini は既定値に戻ります。",
    },
    "enhanced.runtime_recovered_undone": {
        "en": "An update of the run-time files that an earlier operation left half done was undone, the files are as they were before it: {files}.",
        "pt": "Uma atualização dos arquivos de execução que uma operação anterior deixou pela metade foi desfeita, os arquivos voltaram ao que eram antes dela: {files}.",
        "ja": "以前の操作が途中で止めた実行時ファイルの更新を取り消し、元の状態に戻しました: {files}。",
    },

    "enhanced.operation_waiting": {
        "en": "Another operation of this builder is running on {path} (process {pid}, since {since}): waiting for it to finish.",
        "pt": "Outra operação deste builder está rodando em {path} (processo {pid}, desde {since}): esperando ela terminar.",
        "ja": "このビルダーの別の操作が {path} で実行中です（プロセス {pid}、開始 {since}）。終了を待っています。",
    },
    "enhanced.runtime_bank_replaced": {
        "en": "The installed data already hold a bank with the id {char_id} that no avatar of this builder owns: the avatar {ped} takes it over.",
        "pt": "Os dados instalados já têm um banco com o id {char_id} que nenhum avatar deste builder possui: o avatar {ped} o assume.",
        "ja": "インストール済みのデータには、このビルダーのどのアバターも所有していない ID {char_id} のバンクがすでにあります。アバター {ped} がそれを引き継ぎます。",
    },
    "enhanced.runtime_registry_failed": {
        "en": "The run-time files were updated, but the registry could not be written ({reason}). Run the same command again: the registry explains both the old and the new id of each bank, so nothing is lost.",
        "pt": "Os arquivos de execução foram atualizados, mas o registro não pôde ser gravado ({reason}). Rode o mesmo comando de novo: o registro explica o id antigo e o novo de cada banco, então nada se perde.",
        "ja": "実行時ファイルは更新されましたが、登録情報を書き込めませんでした（{reason}）。同じコマンドをもう一度実行してください。登録情報は各バンクの古い ID と新しい ID の両方を説明できるため、何も失われません。",
    },
    "enhanced.clean_done_nobackup": {
        "en": "Removed from {path}: {files}. No backup was made (--no-backup). The next build makes the data of the avatars it builds and of the installed ones again.",
        "pt": "Removidos de {path}: {files}. Nenhum backup foi feito (--no-backup). O próximo build refaz os dados dos avatares que ele constrói e dos instalados.",
        "ja": "{path} から削除しました: {files}。バックアップは作成されていません（--no-backup）。次回のビルドで、構築するアバターとインストール済みアバターのデータが再作成されます。",
    },
    "enhanced.clean_registry_failed": {
        "en": "The files were removed from {path}, but the registry could not be updated ({reason}). Run this tool again to finish: it finds nothing to remove and fixes the registry.",
        "pt": "Os arquivos foram removidos de {path}, mas o registro não pôde ser atualizado ({reason}). Rode esta ferramenta de novo para terminar: ela não acha nada para remover e acerta o registro.",
        "ja": "{path} からファイルを削除しましたが、登録情報を更新できませんでした（{reason}）。このツールをもう一度実行してください。削除対象はなく、登録情報が修正されます。",
    },
    "builder.verbosity_notice": {
        "en": "Detailed output is on. Use --quiet to hide the details.",
        "ja": "詳細出力が有効です。詳細を隠すには --quiet を使用してください。",
        "pt": "Saída detalhada ativada. Use --quiet para ocultar os detalhes.",
    },
    "builder.finished_in": {
        "en": "The builder finished in {seconds} seconds.",
        "ja": "ビルダーは {seconds} 秒で終了しました。",
        "pt": "O builder terminou em {seconds} segundos.",
    },
    "progress.bar_label": {
        "en": "Progress",
        "ja": "進行状況",
        "pt": "Progresso",
    },
    "manager.subcmd_starting": {
        "en": "[STARTING] {task}...",
        "ja": "[開始] {task}...",
        "pt": "[INICIANDO] {task}...",
    },
    "manager.subcmd_failed": {
        "en": "[FAILED] {task} failed after {elapsed:.1f}s with exit code {returncode}.",
        "ja": "[失敗] {task} が {elapsed:.1f}秒後に終了コード {returncode} で失敗しました。",
        "pt": "[FALHA] {task} falhou após {elapsed:.1f}s com código de retorno {returncode}.",
    },
    "manager.subcmd_tail_header": {
        "en": "--- LAST OUTPUT LINES ---",
        "ja": "--- 出力の最後の数行 ---",
        "pt": "--- ÚLTIMAS LINHAS DA SAÍDA ---",
    },
    "manager.subcmd_completed": {
        "en": "[COMPLETED] {task} in {elapsed:.1f}s.",
        "ja": "[完了] {task} ({elapsed:.1f}秒)。",
        "pt": "[CONCLUÍDO] {task} em {elapsed:.1f}s.",
    },
    "manager.subcmd_unexpected_error": {
        "en": "[UNEXPECTED ERROR] {task}: {error}",
        "ja": "[予期しないエラー] {task}: {error}",
        "pt": "[ERRO INESPERADO] {task}: {error}",
    },
    "manager.prereq_header": {
        "en": "SYSTEM PREREQUISITES CHECK",
        "ja": "システム前提条件チェック",
        "pt": "VERIFICAÇÃO DE PRÉ-REQUISITOS DO SISTEMA",
    },
    "manager.prereq_cfg": {
        "en": "[OK] Loaded .cfg configuration: {path}",
        "ja": "[OK] .cfg 設定を読み込みました: {path}",
        "pt": "[OK] Configuração .cfg carregada: {path}",
    },
    "manager.prereq_python": {
        "en": "[OK] Configured Python: {path}",
        "ja": "[OK] 設定済み Python: {path}",
        "pt": "[OK] Python configurado: {path}",
    },
    "manager.prereq_libs_ok": {
        "en": "[OK] Python libraries (Pillow, NumPy) installed and working.",
        "ja": "[OK] Python ライブラリ (Pillow, NumPy) が利用可能です。",
        "pt": "[OK] Bibliotecas Python (Pillow, NumPy) instaladas e funcionais.",
    },
    "manager.prereq_libs_missing": {
        "en": "[ERROR] Missing Python libraries in {python_exe}: {error}",
        "ja": "[エラー] {python_exe} に必要な Python ライブラリが不足しています: {error}",
        "pt": "[ERRO] Bibliotecas Python ausentes em {python_exe}: {error}",
    },
    "manager.prereq_python_fail": {
        "en": "[ERROR] Failed to validate Python environment ({python_exe}): {error}",
        "ja": "[エラー] Python 環境の検証に失敗しました ({python_exe}): {error}",
        "pt": "[ERRO] Falha ao validar ambiente Python ({python_exe}): {error}",
    },
    "manager.prereq_blender_ok": {
        "en": "[OK] Located Blender executable: {path}",
        "ja": "[OK] Blender 実行ファイルを検出しました: {path}",
        "pt": "[OK] Executável do Blender localizado: {path}",
    },
    "manager.prereq_blender_warn": {
        "en": "[WARNING] Blender not found at '{path}'. Update [executables] -> blender in vrc2gtav.cfg.",
        "ja": "[警告] Blender が '{path}' に見つかりません。vrc2gtav.cfg の [executables] -> blender を更新してください。",
        "pt": "[AVISO] Blender não encontrado em '{path}'. Ajuste [executables] -> blender em vrc2gtav.cfg.",
    },
    "manager.prereq_rage_ok": {
        "en": "[OK] Located RAGE CLI: {path}",
        "ja": "[OK] RAGE CLI を検出しました: {path}",
        "pt": "[OK] RAGE CLI localizado: {path}",
    },
    "manager.prereq_rage_err": {
        "en": "[ERROR] RAGE CLI not found at '{path}'. Update [executables] -> rage in vrc2gtav.cfg.",
        "ja": "[エラー] RAGE CLI が '{path}' に見つかりません。vrc2gtav.cfg の [executables] -> rage を更新してください。",
        "pt": "[ERRO] RAGE CLI não encontrado em '{path}'. Ajuste [executables] -> rage em vrc2gtav.cfg.",
    },
    "manager.prereq_assets_ok": {
        "en": "[OK] Located Unity Assets folder: {path}",
        "ja": "[OK] Unity Assets フォルダを検出しました: {path}",
        "pt": "[OK] Pasta de Assets Unity localizada: {path}",
    },
    "manager.prereq_assets_warn": {
        "en": "[WARNING] Unity Assets folder not found: {path}",
        "ja": "[警告] Unity Assets フォルダが見つかりません: {path}",
        "pt": "[AVISO] Pasta de Assets Unity não encontrada: {path}",
    },
    "manager.prereq_mods_ok": {
        "en": "[OK] Located GTA V mods folder: {path}",
        "ja": "[OK] GTA V mods フォルダを検出しました: {path}",
        "pt": "[OK] Pasta de mods do GTA V localizada: {path}",
    },
    "manager.prereq_mods_warn": {
        "en": "[WARNING] GTA V mods folder not found: {path}",
        "ja": "[警告] GTA V mods フォルダが見つかりません: {path}",
        "pt": "[AVISO] Pasta de mods do GTA V não encontrada: {path}",
    },
    "manager.prereq_dummy_ok": {
        "en": "[OK] Located Dummy YDD: {path}",
        "ja": "[OK] ダミー YDD を検出しました: {path}",
        "pt": "[OK] Dummy YDD localizado: {path}",
    },
    "manager.prereq_dummy_err": {
        "en": "[ERROR] Dummy YDD not found: {path}",
        "ja": "[エラー] ダミー YDD が見つかりません: {path}",
        "pt": "[ERRO] Dummy YDD não encontrado: {path}",
    },
    "manager.prereq_prop_dummy_ok": {
        "en": "[OK] Located Prop Dummy YDD: {path}",
        "ja": "[OK] プロップダミー YDD を検出しました: {path}",
        "pt": "[OK] Prop Dummy YDD localizado: {path}",
    },
    "manager.prereq_prop_dummy_err": {
        "en": "[ERROR] Prop Dummy YDD not found: {path}",
        "ja": "[エラー] プロップダミー YDD が見つかりません: {path}",
        "pt": "[ERRO] Prop Dummy YDD não encontrado: {path}",
    },
    "manager.stage1_header": {
        "en": "STAGE 1: TEXTURE ATLAS GENERATION (2K DXT5)",
        "ja": "ステージ 1: テクスチャアトラス生成 (2K DXT5)",
        "pt": "ETAPA 1: GERAÇÃO DE TEXTURE ATLAS (2K DXT5)",
    },
    "manager.tex_script_missing": {
        "en": "[ERROR] Texture script not found: {path}",
        "ja": "[エラー] テクスチャスクリプトが見つかりません: {path}",
        "pt": "[ERRO] Script de textura não encontrado: {path}",
    },
    "manager.generating_atlas_task": {
        "en": "Generating Texture Atlas for {display_name}",
        "ja": "{display_name} のテクスチャアトラスを生成",
        "pt": "Gerando Atlas de Textura para {display_name}",
    },
    "manager.stage2_header": {
        "en": "STAGE 2: BLENDER 3D MODEL BUILD (SOLLUMZ)",
        "ja": "ステージ 2: BLENDER 3D モデルビルド (SOLLUMZ)",
        "pt": "ETAPA 2: COMPILAÇÃO DE MODELOS NO BLENDER (SOLLUMZ)",
    },
    "manager.blender_script_missing": {
        "en": "[ERROR] Blender script not found: {path}",
        "ja": "[エラー] Blender スクリプトが見つかりません: {path}",
        "pt": "[ERRO] Script Blender não encontrado: {path}",
    },
    "manager.building_blender_task": {
        "en": "Building 3D Model for {display_name}",
        "ja": "{display_name} の 3D モデルをビルド",
        "pt": "Compilando Modelo 3D para {display_name}",
    },
    "manager.stage3_header": {
        "en": "STAGE 3: UNIVERSAL SLOT APPLICATION (ANTI-CLIPPING)",
        "ja": "ステージ 3: 汎用スロット適用 (クリッピング防止)",
        "pt": "ETAPA 3: APLICAÇÃO UNIVERSAL DE SLOTS (ANTI-CLIPPING)",
    },
    "manager.apply_script_missing": {
        "en": "[ERROR] apply_characters.py script not found: {path}",
        "ja": "[エラー] apply_characters.py スクリプトが見つかりません: {path}",
        "pt": "[ERRO] Script apply_characters.py não encontrado: {path}",
    },
    "manager.patching_slots_task": {
        "en": "Patching slots for character {ped_id}",
        "ja": "キャラクター {ped_id} のスロットをパッチ",
        "pt": "Substituindo slots para o personagem {ped_id}",
    },
    "manager.stage4_header": {
        "en": "STAGE 4: RPF REPACKING AND GTA V DEPLOY",
        "ja": "ステージ 4: RPF 再パックと GTA V デプロイ",
        "pt": "ETAPA 4: REPACOTAMENTO RPF E DEPLOY NO GTA V",
    },
    "manager.repack_script_missing": {
        "en": "[ERROR] repack_and_deploy_everything.py script not found: {path}",
        "ja": "[エラー] repack_and_deploy_everything.py スクリプトが見つかりません: {path}",
        "pt": "[ERRO] Script repack_and_deploy_everything.py não encontrado: {path}",
    },
    "manager.repacking_task": {
        "en": "Repacking RPFs and Installing into Game",
        "ja": "RPF を再パックしてゲームにインストール",
        "pt": "Repacotando RPFs e Instalando no Jogo",
    },
    "manager.first_run_detected": {
        "en": "FIRST-RUN SETUP REQUIRED",
        "ja": "初回セットアップが検出されました (FIRST-RUN SETUP)",
        "pt": "PRIMEIRA EXECUÇÃO DETECTADA (FIRST-RUN SETUP)",
    },
    "manager.first_run_missing_msg": {
        "en": "  Local configuration vrc2gtav.cfg or extracted vanilla GTA V files\n  are missing from staging/ and 2_blender/.",
        "ja": "  ローカル設定 vrc2gtav.cfg、または staging/・2_blender/ 内の\n  GTA V バニラ抽出ファイルがまだ揃っていません。",
        "pt": "  Falta configurar o arquivo local vrc2gtav.cfg ou extrair os arquivos\n  base vanilla do seu GTA V para staging/ e 2_blender/.",
    },
    "manager.prompt_run_setup_now": {
        "en": "Run First-Run Setup now? [Y/n] (default: yes): ",
        "ja": "今すぐ初回セットアップを実行しますか？ [Y/n] (既定値: はい): ",
        "pt": "Deseja executar a Configuração Inicial agora? [S/n] (padrão: sim): ",
    },
    "manager.setup_incomplete_abort": {
        "en": "\n[ERROR] First-Run Setup incomplete. Fix the paths and try again.",
        "ja": "\n[エラー] 初回セットアップが完了していません。パスを修正して再試行してください。",
        "pt": "\n[ERRO] Configuração inicial incompleta. Corrija os caminhos e tente novamente.",
    },
    "manager.menu_title": {
        "en": "          VRChat AVATAR MANAGER FOR GTA V",
        "ja": "        GTA V 用 VRChat アバターマネージャー",
        "pt": "         GERENCIADOR DE AVATARES VRChat PARA GTA V",
    },
    "manager.menu_prompt_select": {
        "en": "Select which character you want to swap/update:",
        "ja": "更新・差し替えするキャラクターを選択してください:",
        "pt": "Selecione qual personagem você deseja trocar/atualizar:",
    },
    "manager.menu_opt_1": {
        "en": "  [1] Michael  (player_zero -> player_zero_michael preset)",
        "ja": "  [1] マイケル     (player_zero -> player_zero_michael プリセット)",
        "pt": "  [1] Michael  (player_zero -> preset player_zero_michael)",
    },
    "manager.menu_opt_2": {
        "en": "  [2] Franklin (player_one  -> player_one_franklin preset)",
        "ja": "  [2] フランクリン (player_one  -> player_one_franklin プリセット)",
        "pt": "  [2] Franklin (player_one  -> preset player_one_franklin)",
    },
    "manager.menu_opt_3": {
        "en": "  [3] Trevor   (player_two  -> player_two_trevor preset)",
        "ja": "  [3] トレバー     (player_two  -> player_two_trevor プリセット)",
        "pt": "  [3] Trevor   (player_two  -> preset player_two_trevor)",
    },
    "manager.menu_opt_4": {
        "en": "  [4] All 3 Characters (Full Pipeline)",
        "ja": "  [4] 全 3 キャラクター (フルパイプライン)",
        "pt": "  [4] Todos os 3 Personagens (Processo Completo)",
    },
    "manager.menu_opt_5": {
        "en": "  [5] Repack & Install RPFs Only (Deploy Only)",
        "ja": "  [5] RPF 再パックとインストールのみ (デプロイのみ)",
        "pt": "  [5] Apenas Repacotar e Instalar RPFs no GTA V (Deploy Only)",
    },
    "manager.menu_opt_6": {
        "en": "  [6] Initial Setup & GTA V Extraction (First-Run Setup)",
        "ja": "  [6] 初期設定と GTA V バニラ抽出 (First-Run Setup)",
        "pt": "  [6] Configuração Inicial e Extração GTA V (First-Run Setup)",
    },
    "manager.menu_opt_7": {
        "en": "  [7] Change / Swap VRChat Avatar Assignment",
        "ja": "  [7] VRChat アバター割り当ての変更 / 入れ替え",
        "pt": "  [7] Trocar / Alternar Avatar VRChat por Personagem",
    },
    "manager.menu_opt_0": {
        "en": "  [0] Exit",
        "ja": "  [0] 終了",
        "pt": "  [0] Sair",
    },
    "manager.menu_opt_slot": {
        "en": "  [{opt}] {protagonist} ({ped_name}) -> {avatar}",
        "ja": "  [{opt}] {protagonist} ({ped_name}) -> {avatar}",
        "pt": "  [{opt}] {protagonist} ({ped_name}) -> {avatar}",
    },
    "manager.menu_input_choice": {
        "en": "Enter desired option [0-10]: ",
        "ja": "オプション番号を入力してください [0-10]: ",
        "pt": "Digite a opção desejada [0-10]: ",
    },
    "manager.cancelled": {
        "en": "[INFO] Operation cancelled by user.",
        "ja": "[情報] ユーザーによって操作がキャンセルされました。",
        "pt": "[INFO] Operação cancelada pelo usuário.",
    },
    "manager.missing_cfg_option6": {
        "en": "[ERROR] vrc2gtav.cfg does not exist. Run option [6] first.",
        "ja": "[エラー] vrc2gtav.cfg が存在しません。先にオプション [6] を実行してください。",
        "pt": "[ERRO] O arquivo vrc2gtav.cfg não existe. Execute a opção [6] primeiro.",
    },
    "manager.invalid_option": {
        "en": "[ERROR] Invalid option entered.",
        "ja": "[エラー] 無効なオプションが指定されました。",
        "pt": "[ERRO] Opção inválida informada.",
    },
    "manager.stage_config_header": {
        "en": "\nSelect which pipeline stages to run:",
        "ja": "\n実行するパイプラインステージの設定:",
        "pt": "\nConfiguração das etapas a serem executadas:",
    },
    "manager.prompt_textures": {
        "en": "Generate Texture Atlases (2K)? [Y/n] (default: yes): ",
        "ja": "テクスチャアトラス (2K) を生成しますか？ [Y/n] (既定値: はい): ",
        "pt": "Deseja gerar os Texture Atlases (2K)? [S/n] (padrão: sim): ",
    },
    "manager.prompt_blender": {
        "en": "Compile 3D models in Blender? [Y/n] (default: yes): ",
        "ja": "Blender で 3D モデルをビルドしますか？ [Y/n] (既定値: はい): ",
        "pt": "Deseja compilar os modelos no Blender? [S/n] (padrão: sim): ",
    },
    "manager.prompt_deploy": {
        "en": "Patch slots and install into GTA V? [Y/n] (default: yes): ",
        "ja": "スロットに適用して GTA V にインストールしますか？ [Y/n] (既定値: はい): ",
        "pt": "Deseja aplicar nos slots e instalar no GTA V? [S/n] (padrão: sim): ",
    },
    "manager.abort_textures": {
        "en": "\n[ERROR] Aborting pipeline due to texture generation error.",
        "ja": "\n[エラー] テクスチャ生成エラーのためパイプラインを中止しました。",
        "pt": "\n[ERRO] Abortando pipeline devido a erro na geração de texturas.",
    },
    "manager.abort_blender": {
        "en": "\n[ERROR] Aborting pipeline due to Blender compilation error.",
        "ja": "\n[エラー] Blender ビルドエラーのためパイプラインを中止しました。",
        "pt": "\n[ERRO] Abortando pipeline devido a erro na compilação do Blender.",
    },
    "manager.abort_slots": {
        "en": "\n[ERROR] Aborting pipeline due to slot patching error.",
        "ja": "\n[エラー] スロット適用エラーのためパイプラインを中止しました。",
        "pt": "\n[ERRO] Abortando pipeline devido a erro na aplicação de slots.",
    },
    "manager.abort_repack": {
        "en": "\n[ERROR] Aborting pipeline due to RPF repacking error.",
        "ja": "\n[エラー] RPF 再パックエラーのためパイプラインを中止しました。",
        "pt": "\n[ERRO] Abortando pipeline devido a erro no repacotamento de RPFs.",
    },
    "manager.pipeline_success_header": {
        "en": "PIPELINE COMPLETED SUCCESSFULLY",
        "ja": "パイプラインが正常に完了しました",
        "pt": "PIPELINE CONCLUÍDO COM TOTAL SUCESSO",
    },
    "manager.pipeline_success_body": {
        "en": "The avatars are ready and installed in your GTA V.",
        "ja": "アバターの準備と GTA V へのインストールが完了しました。",
        "pt": "Os avatares estão prontos e instalados no seu GTA V.",
    },
    "manager.cli_description": {
        "en": "Master Orchestrator for VRChat Avatars to GTA V",
        "ja": "GTA V 用 VRChat アバター統合オーケストレーター",
        "pt": "Gerenciador Mestre de Avatares VRChat para GTA V",
    },
    "manager.cli_character": {
        "en": "Character to process (opens interactive menu if omitted)",
        "ja": "処理するキャラクター (省略時は対話メニューを起動)",
        "pt": "Personagem a processar (se omitido, abre o menu interativo)",
    },
    "manager.cli_skip_textures": {
        "en": "Skip texture atlas generation stage",
        "ja": "テクスチャアトラス生成ステージをスキップ",
        "pt": "Pula a etapa de geração de texture atlas",
    },
    "manager.cli_skip_blender": {
        "en": "Skip Blender compilation stage",
        "ja": "Blender コンパイルステージをスキップ",
        "pt": "Pula a etapa de compilação no Blender",
    },
    "manager.cli_skip_deploy": {
        "en": "Skip slot patching and RPF repack stages",
        "ja": "スロット適用および RPF 再パックステージをスキップ",
        "pt": "Pula a etapa de aplicação nos slots e repacotamento de RPFs",
    },
    "manager.cli_deploy_only": {
        "en": "Run only slot deployment and final RPF repacking",
        "ja": "デプロイと最終 RPF 再パックのみ実行",
        "pt": "Executa apenas a aplicação e o repacotamento final",
    },
    "manager.cli_check_env": {
        "en": "Verify system prerequisites and exit",
        "ja": "システム前提条件を確認して終了",
        "pt": "Apenas verifica os pré-requisitos do sistema e encerra",
    },
    "manager.cli_setup": {
        "en": "Run First-Run configurator and extract vanilla GTA V RPFs",
        "ja": "初回設定ウィザードを実行し、GTA V バニラ RPF を抽出",
        "pt": "Executa o configurador First-Run e extrai RPFs vanilla do GTA V",
    },
    "manager.cli_force_setup": {
        "en": "Force re-extraction of vanilla RPFs during setup",
        "ja": "セットアップ時にバニラ RPF を強制再抽出",
        "pt": "Força reextração dos RPFs vanilla durante a configuração",
    },
    "manager.cli_non_interactive": {
        "en": "Run --setup without interactive prompts",
        "ja": "対話プロンプトなしで --setup を実行",
        "pt": "Executa --setup sem perguntas interativas",
    },
    "manager.auto_setup_info": {
        "en": "[INFO] Incomplete initial environment detected; running automatic setup...",
        "ja": "[情報] 初期環境が未完了のため自動セットアップを実行します...",
        "pt": "[INFO] Ambiente inicial incompleto detectado; executando configuração automática...",
    },
    "manager.auto_setup_failed": {
        "en": "[ERROR] Could not complete First-Run setup automatically. Run `python run_mod_manager.py --setup` to configure.",
        "ja": "[エラー] 初回セットアップを自動完了できませんでした。`python run_mod_manager.py --setup` を実行して設定してください。",
        "pt": "[ERRO] Não foi possível concluir a Configuração Inicial automaticamente. Execute `python run_mod_manager.py --setup` para configurar.",
    },
    "manager.cli_automated_done": {
        "en": "AUTOMATED PIPELINE COMPLETED SUCCESSFULLY",
        "ja": "自動パイプラインが正常に完了しました",
        "pt": "PIPELINE AUTOMATIZADO CONCLUÍDO COM SUCESSO",
    },
    "repack.rpf_not_found": {
        "en": "[ERROR] RPF file to patch not found: {path}",
        "ja": "[エラー] パッチ対象の RPF ファイルが見つかりません: {path}",
        "pt": "[ERRO] Arquivo RPF para patching não encontrado: {path}",
    },
    "repack.rpf7_invalid_magic": {
        "en": "[ERROR] Invalid RPF7 magic in {path}: 0x{magic:08X}",
        "ja": "[エラー] {path} の RPF7 マジックが不正です: 0x{magic:08X}",
        "pt": "[ERRO] Magic inválido para RPF7 em {path}: 0x{magic:08X}",
    },
    "repack.rpf_patch_failed": {
        "en": "[ERROR] Failed to patch RPF {path}: {error}",
        "ja": "[エラー] RPF {path} のパッチに失敗しました: {error}",
        "pt": "[ERRO] Falha ao aplicar patch no RPF {path}: {error}",
    },
    "repack.rpf7_patched_summary": {
        "en": "  [RPF7 PATCH] {filename}: enc='OPEN', patched {count} binary entries (f_size=0)",
        "ja": "  [RPF7 PATCH] {filename}: enc='OPEN', {count} 件のバイナリエントリをパッチしました (f_size=0)",
        "pt": "  [RPF7 PATCH] {filename}: enc='OPEN', corrigidas {count} entradas binárias (f_size=0)",
    },
    "repack.stage_line": {
        "en": "\n[STAGE {current}/{total}] {bar} {percent:5.1f}% | {title} ({elapsed:.1f}s elapsed)",
        "ja": "\n[段階 {current}/{total}] {bar} {percent:5.1f}% | {title} ({elapsed:.1f}秒経過)",
        "pt": "\n[ETAPA {current}/{total}] {bar} {percent:5.1f}% | {title} ({elapsed:.1f}s decorridos)",
    },
    "repack.pipeline_complete_line": {
        "en": "\n[PROGRESS] Pipeline Complete {bar} 100.0% (total time: {elapsed:.1f}s)",
        "ja": "\n[進捗] 全パイプライン完了 {bar} 100.0% (合計時間: {elapsed:.1f}秒)",
        "pt": "\n[PROGRESSO] Pipeline Completo {bar} 100.0% (tempo total: {elapsed:.1f}s)",
    },
    "repack.installing_start": {
        "en": "Installing {label} ({megabytes:.1f} MB) -> {dest}...",
        "ja": "{label} ({megabytes:.1f} MB) を {dest} にインストール中...",
        "pt": "Instalando {label} ({megabytes:.1f} MB) -> {dest}...",
    },
    "repack.asi_loader_downloading": {
        "en": "Downloading open-source Ultimate ASI Loader (dinput8.dll) -> {dest}...",
        "ja": "オープンソースの Ultimate ASI Loader (dinput8.dll) をダウンロード中 -> {dest}...",
        "pt": "Baixando Ultimate ASI Loader open-source (dinput8.dll) -> {dest}...",
    },
    "repack.asi_loader_ready": {
        "en": "[OK] ASI Loader ready: {path}",
        "ja": "[OK] ASI Loader 準備完了: {path}",
        "pt": "[OK] ASI Loader pronto: {path}",
    },
    "repack.runtime_synced": {
        "en": "[OK] Installed GTA V mod plugins into {dest}: {files}",
        "ja": "[OK] GTA V 用プラグインを {dest} に配置しました: {files}",
        "pt": "[OK] Plugins do mod instalados na pasta do GTA V ({dest}): {files}",
    },
    "manager.prereq_runtime_ok": {
        "en": "[OK] GTA V runtime plugins ready: {items}",
        "ja": "[OK] GTA V ランタイムプラグイン準備完了: {items}",
        "pt": "[OK] Plugins de runtime no GTA V prontos: {items}",
    },
    "manager.prereq_asi_loader_missing": {
        "en": "[WARN] Missing ASI Loader dinput8.dll in GTA V root ({path}). Run Setup/Download to install it.",
        "ja": "[警告] GTA V フォルダに dinput8.dll がありません ({path})。セットアップ/ダウンロードを実行してください。",
        "pt": "[AVISO] ASI Loader dinput8.dll ausente na pasta do GTA V ({path}). Execute Configurar/Baixar para instalar.",
    },
    "manager.prereq_scripthookv_missing": {
        "en": "[WARN] ScriptHookV.dll not found in GTA V root ({path}). Download from https://www.dev-c.com/gtav/scripthookv/ and copy ScriptHookV.dll into your GTA V folder.",
        "ja": "[警告] GTA V フォルダに ScriptHookV.dll が見つかりません ({path})。https://www.dev-c.com/gtav/scripthookv/ からダウンロードしてコピーしてください。",
        "pt": "[AVISO] ScriptHookV.dll não encontrado na pasta do GTA V ({path}). Baixe em https://www.dev-c.com/gtav/scripthookv/ e copie para a pasta do GTA V.",
    },
    "manager.prereq_mods_loader_missing": {
        "en": "[WARN] No mods/ folder ASI loader found (OpenIV.asi or RageOpenV.asi) in {path}. Install OpenIV ASI Manager (OpenIV.asi) or RageOpenV.asi so GTA V loads mods/.",
        "ja": "[警告] mods/ フォルダ読込プラグイン (OpenIV.asi または RageOpenV.asi) が {path} にありません。mods/ を有効にするため導入してください。",
        "pt": "[AVISO] Nenhum leitor da pasta mods/ (OpenIV.asi ou RageOpenV.asi) encontrado em {path}. Instale o OpenIV.asi (via OpenIV) ou RageOpenV.asi.",
    },
    "manager.prereq_battleye_unconfirmed": {
        "en": "[WARN] BattlEye is installed in {path} and could not be confirmed as off. With BattlEye on, the .asi plugins and mods/ do not load. Turn it off for story mode in the Rockstar Games Launcher settings for GTA V, or with -nobattleye (Steam/Epic launch options, or a line in commandline.txt). Already off in the launcher? Ignore this.",
        "ja": "[警告] {path} に BattlEye があり、無効になっていることを確認できません。BattlEye が有効だと .asi プラグインと mods/ は読み込まれません。ストーリーモード用に、Rockstar Games Launcher の GTA V 設定で無効にするか、-nobattleye（Steam/Epic の起動オプション、または commandline.txt の 1 行）を指定してください。ランチャーで無効にしてある場合は無視してください。",
        "pt": "[AVISO] O BattlEye está instalado em {path} e não deu para confirmar que está desligado. Com ele ligado, os plugins .asi e a pasta mods/ não carregam. Desligue para o modo história nas configurações do GTA V no Rockstar Games Launcher, ou com -nobattleye (opções de inicialização da Steam/Epic, ou uma linha no commandline.txt). Já desligou no launcher? Ignore.",
    },
}
