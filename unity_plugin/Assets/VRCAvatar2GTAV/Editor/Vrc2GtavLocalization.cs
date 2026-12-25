using System;
using System.Collections.Generic;
using System.Globalization;
using UnityEngine;

namespace Vrc2Gtav.Editor
{
    internal enum UiLanguageMode
    {
        Auto = 0,
        Portuguese = 1,
        English = 2,
        Japanese = 3
    }

    internal static class Vrc2GtavLocalization
    {
        private static readonly Dictionary<string, string[]> Catalog =
            new Dictionary<string, string[]>(StringComparer.Ordinal)
        {
            // Columns: [0]=en, [1]=pt, [2]=ja
            ["window.title"] = new[]
            {
                "VRCAvatar2GTAV Exporter",
                "Exportador VRCAvatar2GTAV",
                "VRCAvatar2GTAV エクスポーター"
            },
            ["window.subtitle"] = new[]
            {
                "Export VRChat / Unity avatars directly to GTA V protagonists.",
                "Exporte avatares VRChat / Unity diretamente para os protagonistas do GTA V.",
                "VRChat / Unity アバターを GTA V 主人公スロットへ直接エクスポートします。"
            },
            ["lang.label"] = new[] { "Language", "Idioma", "言語" },
            ["lang.auto"] = new[] { "Auto", "Auto", "自動 (Auto)" },

            ["sec.avatar"] = new[]
            {
                "1. Avatar Source (Drag & Drop or Browse)",
                "1. Avatar de Origem (Arraste e Solte ou Selecione)",
                "1. アバター選択（ドラッグ＆ドロップ または 参照）"
            },
            ["avatar.drop_hint"] = new[]
            {
                "Drag an Avatar GameObject from Hierarchy, a .prefab, .unity scene, .zip or .unitypackage here",
                "Arraste um Avatar da Hierarchy, um .prefab, cena .unity, .zip ou .unitypackage aqui",
                "Hierarchy のアバター、.prefab、.unity シーン、.zip、.unitypackage をここへドロップ"
            },
            ["avatar.object_field"] = new[] { "Unity Object", "Objeto Unity", "Unity オブジェクト" },
            ["avatar.scene_picker"] = new[] { "Scene Avatars...", "Avatares da Cena...", "シーン内のアバター..." },
            ["avatar.browse_file"] = new[] { "Browse Archive/Scene...", "Procurar Arquivo...", "ファイル参照..." },
            ["avatar.resolved_name"] = new[] { "Avatar Name", "Nome do Avatar", "アバター名" },
            ["avatar.resolved_source"] = new[] { "Source Path", "Caminho", "ソースパス" },
            ["avatar.dynamic_bone"] = new[]
            {
                "Dynamic Bone is not supported: '{0}' uses it on {1}. VRChat deprecated this asset; convert it with VRChat SDK > Utilities > Convert DynamicBones To PhysBones. Build blocked.",
                "Dynamic Bone não é suportado: '{0}' usa em {1}. O VRChat descontinuou esse asset; converta em VRChat SDK > Utilities > Convert DynamicBones To PhysBones. Build bloqueado.",
                "Dynamic Bone には対応していません：'{0}' の {1} で使われています。VRChat では非推奨です。VRChat SDK > Utilities > Convert DynamicBones To PhysBones で変換してください。ビルドできません。"
            },
            ["avatar.scene_pick_title"] = new[] { "Choose the avatar in the scene", "Escolha o avatar da scene", "シーン内のアバターを選択" },
            ["avatar.scene_pick_header"] = new[] { "Avatars found in this scene:", "Avatares encontrados nesta scene:", "このシーンのアバター:" },
            ["avatar.scene_pick_filter"] = new[] { "Filter", "Filtrar", "絞り込み" },
            ["avatar.scene_pick_empty"] = new[]
            {
                "No avatar found in this scene.",
                "Nenhum avatar encontrado nesta scene.",
                "このシーンにアバターが見つかりません。"
            },
            ["avatar.scene_pick_pending"] = new[]
            {
                "A scene file was given: choose the avatar inside it before starting.",
                "Foi escolhido um arquivo de scene: escolha o avatar dentro dela antes de iniciar.",
                "シーンファイルが指定されました。開始前にその中のアバターを選んでください。"
            },
            ["avatar.scene_pick_button"] = new[] { "Choose avatar from this scene...", "Escolher avatar desta scene...", "このシーンからアバターを選択..." },
            ["avatar.ndmf_missing"] = new[]
            {
                "Not installed in this project: {0}. NDMF and Modular Avatar are required, in the Packages folder (VRChat Creator Companion) or in the Assets folder. Build blocked.",
                "Não instalado neste projeto: {0}. NDMF e Modular Avatar são necessários, na pasta Packages (VRChat Creator Companion) ou na pasta Assets. Build bloqueado.",
                "このプロジェクトに未インストール: {0}。NDMF と Modular Avatar が必要です。Packages フォルダ (VRChat Creator Companion) または Assets フォルダに入れてください。ビルドを停止しました。"
            },
            ["avatar.dirty_warning"] = new[]
            {
                "The active scene has unsaved changes. Save it so Python/Blender reads the latest Hierarchy setup.",
                "A cena atual tem alterações não salvas. Salve para que o Python/Blender leia o estado mais recente.",
                "現在のシーンに未保存の変更があります。Python/Blender に反映するため保存してください。"
            },
            ["avatar.save_scene_now"] = new[] { "Save Scene Now", "Salvar Cena Agora", "今すぐシーン保存" },
            ["opt.outline_hull"] = new[] { "lilToon inverted hull outline (extra geometry, experimental)", "Outline de casco invertido do lilToon (geometria extra, experimental)", "lilToon 反転ハルアウトライン (追加ジオメトリ・実験的)" },
            ["opt.outline_hull_warn"] = new[] { "Risks: copies every face of the lilToon outline materials (often 100,000+ extra triangles). GTA V has a polygon limit, so the exporter trims more detail from the other meshes to make room, and the build can fail on heavy avatars. Materials without an _OutlineWidthMask can get a dark shell over the face or eyes. GTAVVToon.asi already draws the lilToon outline on screen at no polygon cost; use this only on light avatars.", "Riscos: copia todas as faces dos materiais com outline do lilToon (muitas vezes 100.000+ triângulos a mais). O GTA V tem limite de polígonos, então o exportador corta mais detalhe das outras malhas para abrir espaço, e o build pode falhar em avatares pesados. Materiais sem _OutlineWidthMask podem ganhar uma casca escura sobre o rosto ou os olhos. O GTAVVToon.asi já desenha o outline do lilToon na tela sem custo de polígonos; use só em avatares leves.", "リスク: lilToon アウトラインのマテリアルの全ポリゴンを複製します (多くの場合 100,000 以上の三角形が増えます)。GTA V にはポリゴン上限があるため、エクスポーターは他のメッシュのディテールをさらに削って空きを作り、重いアバターではビルドが失敗することがあります。_OutlineWidthMask のないマテリアルでは顔や目に暗い殻がかかる場合があります。GTAVVToon.asi はポリゴンを使わずに画面上で lilToon アウトラインを描画済みです。軽いアバターでのみ使用してください。" },
            ["avatar.tri_count"] = new[] { "Triangles in active meshes: {0:N0}. VRChat has no maximum (above 70,000 is Very Poor); the GTA V ped limit is about {1:N0}.", "Triângulos nas malhas ativas: {0:N0}. O VRChat não tem máximo (acima de 70.000 é Very Poor); o limite de ped do GTA V é cerca de {1:N0}.", "有効メッシュの三角形数: {0:N0}。VRChat に上限はありません (70,000 超は Very Poor) が、GTA V の ped 上限は約 {1:N0} です。" },
            ["avatar.tri_over"] = new[] { "Above the GTA V limit: the exporter will trim accessories and clothes automatically (losing detail); if it still does not fit, the build stops with an error. Recommended: reduce polygons in Unity (hide unused outfits/accessories or use a lighter version).", "Acima do limite do GTA V: o exportador vai reduzir acessórios e roupas automaticamente (perdendo detalhe); se mesmo assim não couber, o build para com erro. Recomendado: diminuir os polígonos no Unity (esconder roupas/acessórios que não usa ou usar uma versão mais leve).", "GTA V の上限を超えています: エクスポーターがアクセサリーや衣装を自動削減します (ディテールが失われます)。それでも収まらない場合はエラーで停止します。Unity でポリゴン数を減らすことを推奨します (使わない衣装・アクセサリーを非表示にする、軽量版を使う)。" },
            ["avatar.tri_far_over"] = new[] { "More than twice the GTA V limit: the automatic trim will remove a lot of detail and may not be enough. Reduce the avatar in Unity before exporting (hide unused outfits/accessories or use a lighter version).", "Mais que o dobro do limite do GTA V: o corte automático vai tirar muito detalhe e pode não bastar. Diminua o avatar no Unity antes de exportar (esconda roupas/acessórios que não usa ou use uma versão mais leve).", "GTA V の上限の 2 倍を超えています: 自動削減で多くのディテールが失われ、それでも足りない可能性があります。エクスポート前に Unity でアバターを軽くしてください (使わない衣装・アクセサリーを非表示にする、軽量版を使う)。" },
            ["avatar.autosave_scene"] = new[]
            {
                "Auto-save scene before Start",
                "Salvar cena automaticamente antes de Iniciar",
                "開始前にシーンを自動保存する"
            },
            ["avatar.none"] = new[]
            {
                "No avatar selected yet.",
                "Nenhum avatar selecionado ainda.",
                "アバターがまだ選択されていません。"
            },

            ["sec.targets"] = new[]
            {
                "2. GTA V Protagonist Destinations",
                "2. Destinos no GTA V (Protagonistas)",
                "2. GTA V 出力先（主人公スロット）"
            },
            ["sec.avatar_for"] = new[]
            {
                "1. Avatar Source - {0}",
                "1. Avatar de Origem - {0}",
                "1. アバター選択 - {0}"
            },
            ["sec.targets_multi"] = new[]
            {
                "2. GTA V Protagonists & Active Slot",
                "2. Protagonistas do GTA V e Slot Ativo",
                "2. GTA V 主人公とアクティブスロット"
            },
            ["sec.textures_for"] = new[]
            {
                "3. Textures & Resolution - {0}",
                "3. Texturas e Resolução - {0}",
                "3. テクスチャ・解像度 - {0}"
            },
            ["sec.options_for"] = new[]
            {
                "4. Export Options - {0}",
                "4. Opções de Exportação - {0}",
                "4. エクスポート設定 - {0}"
            },
            ["sec.global"] = new[]
            {
                "5. Global Execution & CLI",
                "5. Execução Global e CLI",
                "5. 全体ビルド・CLI設定"
            },
            ["target.short_michael"] = new[] { "Michael", "Michael", "マイケル" },
            ["target.short_franklin"] = new[] { "Franklin", "Franklin", "フランクリン" },
            ["target.short_trevor"] = new[] { "Trevor", "Trevor", "トレバー" },
            ["tex.secondary_res_shared"] = new[]
            {
                "Other Outfits, Shared (if too big)",
                "Outras Roupas, Comum (se não couber)",
                "他の衣装・共通 (超過時のみ)"
            },
            ["slot.editing"] = new[]
            {
                "Editing independent avatar and options for {0}",
                "Editando avatar e opções independentes para {0}",
                "{0} 用の個別アバターと設定を編集中"
            },
            ["slot.copy_from"] = new[] { "Copy From...", "Copiar de...", "他からコピー..." },
            ["slot.copy_all_item"] = new[]
            {
                "{0}: Avatar + Options & Textures",
                "{0}: Avatar + Opções e Texturas",
                "{0}: アバターと全設定"
            },
            ["slot.copy_opts_item"] = new[]
            {
                "{0}: Export Options & Textures Only",
                "{0}: Apenas Opções e Texturas",
                "{0}: 設定とテクスチャのみ"
            },
            ["slot.tab_empty"] = new[] { "No Avatar", "Sem Avatar", "未設定" },
            ["slot.missing_list"] = new[]
            {
                "Assign an avatar for: {0} (select its tab above).",
                "Falta definir avatar para: {0} (selecione a aba acima).",
                "アバター未設定: {0}（上のタブで選択してください）。"
            },
            ["target.michael"] = new[]
            {
                "Michael De Santa (player_zero)",
                "Michael De Santa (player_zero)",
                "マイケル・デサンタ (player_zero)"
            },
            ["target.franklin"] = new[]
            {
                "Franklin Clinton (player_one)",
                "Franklin Clinton (player_one)",
                "フランクリン・クリントン (player_one)"
            },
            ["target.trevor"] = new[]
            {
                "Trevor Philips (player_two)",
                "Trevor Philips (player_two)",
                "トレバー・フィリップス (player_two)"
            },
            ["target.none_err"] = new[]
            {
                "Select at least one GTA V protagonist slot.",
                "Selecione pelo menos um protagonista do GTA V.",
                "少なくとも 1 つの GTA V 主人公を選択してください。"
            },

            ["sec.options"] = new[]
            {
                "3. Export Options",
                "3. Opções de Exportação",
                "3. エクスポート設定"
            },
            ["opt.deploy"] = new[]
            {
                "Deploy built RPFs to GTA V mods/ folder",
                "Instalar RPFs gerados na pasta mods/ do GTA V",
                "ビルド済み RPF を GTA V mods/ フォルダへ自動配置"
            },
            ["opt.face_bs"] = new[]
            {
                "Import Face Blendshapes from Unity",
                "Importar Blendshapes Faciais do Unity",
                "Unity から表情シェイプキーをインポート"
            },
            ["opt.body_bs"] = new[]
            {
                "Import Body / Outfit Blendshapes from Unity",
                "Importar Blendshapes de Corpo/Roupa do Unity",
                "Unity から体型/衣装シェイプキーをインポート"
            },
            ["opt.eye_blink"] = new[]
            {
                "Natural Eye Blinking (GTA V Eyelids)",
                "Piscar Natural dos Olhos (Pálpebras GTA V)",
                "自然なまばたき（GTA V まぶたボーン）"
            },
            ["opt.force_blink"] = new[]
            {
                "Force blink (keep it on even if the avatar animator disables it)",
                "Forçar blink (mantém ligado mesmo se o animator do avatar desligar)",
                "強制まばたき（アバターのアニメーターが止めていても有効のまま）"
            },
            ["opt.force_blink.hint"] = new[]
            {
                "Use it when the avatar's animator (e.g. FaceEmo) turns the blink off and you want the avatar to blink anyway.",
                "Use quando o animator do avatar (ex.: FaceEmo) desliga o piscar e você quer que o avatar pisque mesmo assim.",
                "アバターのアニメーター（FaceEmo など）がまばたきを止めていても、まばたきさせたいときに使います。"
            },
            ["opt.force_blink.tip"] = new[]
            {
                "By default the blink follows the avatar like VRChat: the animator (FaceEmo) owns it when it animates or disables the blink, otherwise the Avatar Descriptor blink is used. Force blink keeps the procedural blink on regardless.",
                "Por padrão o piscar segue o avatar como no VRChat: o animator (FaceEmo) manda quando anima ou desliga o piscar; senão vale o piscar do Avatar Descriptor. Forçar blink mantém o piscar procedural ligado de qualquer forma.",
                "既定ではVRChatと同様にアバターに従います。アニメーター（FaceEmo）がまばたきを動かす／止める場合はそれが優先され、なければAvatar Descriptorのまばたきを使います。強制まばたきは手続き型のまばたきを常に有効にします。"
            },
            ["opt.physbone_colliders"] = new[]
            {
                "PhysBone colliders (hair and cloth collide with the body)",
                "Colliders dos PhysBones (cabelo e roupa colidem com o corpo)",
                "PhysBone コライダー（髪・衣装が体と衝突）"
            },
            ["opt.eye_strength"] = new[]
            {
                "Blink Strength (0 = Auto)",
                "Força do Piscar (0 = Auto)",
                "まばたき強度 (0 = 自動)"
            },
            ["opt.mouth_open"] = new[]
            {
                "Mouth Opening (0 = Shut)",
                "Abertura da Boca (0 = Fechada)",
                "口の開き (0 = 閉じる)"
            },
            ["opt.disable_idle_mouth"] = new[]
            {
                "Keep Mouth Closed in Idle (Keep Speech & Cutscenes)",
                "Desligar Abertura da Boca em Idle (Mantém Falas e Cutscenes)",
                "待機中の口開きを無効化（会話・カットシーン中は有効）"
            },
            ["opt.disable_idle_mouth.tip"] = new[]
            {
                "Locks the jaw closed while standing idle so GTA V ambient facial animations do not leave the mouth open (e.g. Michael/Trevor), while automatically unlocking during speech, phone calls, and cutscenes.",
                "Mantém a mandíbula fechada em idle para que animações faciais do GTA V não deixem a boca aberta (ex.: Michael e Trevor), liberando automaticamente em falas, ligações e cutscenes.",
                "待機中は顎を閉じた状態に保ち、GTA Vの待機表情で口が開き続けるのを防ぎます。会話・通話・カットシーン中は自動で解除されます。"
            },
            ["opt.blood_decals"] = new[]
            {
                "Enable GTA V Blood / Wound Decals",
                "Ativar Marcas de Sangue / Dano do GTA V",
                "GTA V 血液・ダメージデカールを有効化"
            },
            ["opt.advanced"] = new[]
            {
                "Advanced Options & Command Line",
                "Opções Avançadas e Linha de Comando",
                "詳細オプション・CLI プレビュー"
            },
            ["opt.avatar_override"] = new[]
            {
                "Avatar Name Override",
                "Nome do Avatar (Override)",
                "アバター名上書き (任意)"
            },
            ["opt.bs_source"] = new[] { "Blendshapes Priority", "Prioridade Blendshapes", "Blendshape 取得元" },
            ["opt.face_anim"] = new[]
            {
                "Face Blendshapes .anim",
                "Blendshapes Faciais (.anim)",
                "顔表情上書き (.anim)"
            },
            ["opt.pb_source"] = new[] { "PhysBones Priority", "Prioridade PhysBones", "PhysBones 取得元" },
            ["opt.marshmallow"] = new[] { "Marshmallow PB (breasts)", "Marshmallow PB (peitos)", "Marshmallow PB（胸）" },
            ["opt.marshmallow_auto"] = new[] { "Automatic (detected in the avatar)", "Automático (detectado no avatar)", "自動（アバターから検出）" },
            ["opt.marshmallow_on"] = new[] { "Forced on", "Forçado ligado", "強制オン" },
            ["opt.marshmallow_off"] = new[] { "Forced off (ignore the avatar's Marshmallow)", "Forçado desligado (ignora o Marshmallow do avatar)", "強制オフ（アバターの Marshmallow を無視）" },
            ["opt.force_reextract"] = new[]
            {
                "Force Re-extract Vanilla Ped Files",
                "Forçar Re-extração dos Arquivos Originais",
                "バニラ Ped データを強制再展開"
            },
            ["opt.no_backup"] = new[]
            {
                "No backup",
                "Sem backup",
                "バックアップなし"
            },
            ["opt.no_backup.tip"] = new[]
            {
                "Skips the copy of the game archives (x64v.rpf, x64e.rpf, DLC) into backups/ before the deploy overwrites them. Saves several GB and time, but the previous files cannot be restored. The room for the repacks and the temporary copies is still checked.",
                "Não copia os arquivos do jogo (x64v.rpf, x64e.rpf, DLC) para backups/ antes de o deploy sobrescrevê-los. Poupa vários GB e tempo, mas os arquivos anteriores não poderão ser restaurados. O espaço para os reempacotamentos e as cópias temporárias continua sendo checado.",
                "デプロイが上書きする前に、ゲームのアーカイブ (x64v.rpf、x64e.rpf、DLC) を backups/ にコピーしません。容量と時間は節約できますが、元のファイルは復元できません。再パックと一時コピーに必要な空き容量の確認は引き続き行われます。"
            },
            ["opt.build_jobs"] = new[]
            {
                "Slots built at once",
                "Slots construídos ao mesmo tempo",
                "同時に構築するスロット数"
            },
            ["opt.build_jobs_auto"] = new[]
            {
                "Automatic (recommended)",
                "Automático (recomendado)",
                "自動（推奨）"
            },
            ["opt.build_jobs_n"] = new[]
            {
                "{0} at a time (about {1} GB of RAM)",
                "{0} ao mesmo tempo (cerca de {1} GB de RAM)",
                "{0} 並列（RAM 約 {1} GB）"
            },
            ["opt.build_jobs_info"] = new[]
            {
                "Automatic builds up to 3 slots at once, chosen from your CPU cores and free RAM, and goes back to one at a time when overlapping is not safe.",
                "O automático constrói até 3 slots ao mesmo tempo, conforme os núcleos da CPU e a RAM livre, e volta para um de cada vez quando sobrepor não é seguro.",
                "自動は CPU コア数と空き RAM から最大 3 スロットを同時に構築し、重ねるのが安全でない場合は 1 つずつに戻します。"
            },
            ["opt.build_jobs_warn"] = new[]
            {
                "Each slot can peak at about 5 GB of RAM (a large avatar measured 4.9 to 5.4 GB). {0} at once may need about {1} GB. If the RAM runs out, Windows uses the page file (the build gets much slower) and a slot can fail. Choose this only if you have the RAM or a large page file.",
                "Cada slot pode chegar a cerca de 5 GB de RAM no pico (um avatar grande mediu de 4,9 a 5,4 GB). {0} ao mesmo tempo podem precisar de cerca de {1} GB. Se a RAM acabar, o Windows usa o arquivo de paginação (o build fica bem mais lento) e um slot pode falhar. Escolha só se tiver a RAM ou um arquivo de paginação grande.",
                "1 スロットはピーク時に約 5 GB の RAM を使うことがあります（大きなアバターで 4.9〜5.4 GB を計測）。{0} 並列では約 {1} GB 必要になる場合があります。RAM が足りないと Windows はページファイルを使い（ビルドがかなり遅くなります）、スロットが失敗することもあります。RAM が十分、またはページファイルが大きい場合のみ選んでください。"
            },
            ["opt.build_jobs_warn_high"] = new[]
            {
                "More than 4 at once rarely helps (the disk and the Blender CPU time become the limit) and raises the risk of running out of memory.",
                "Mais de 4 ao mesmo tempo raramente ajuda (o disco e o tempo de CPU do Blender viram o limite) e aumenta o risco de faltar memória.",
                "5 並列以上はほとんど効果がなく（ディスクと Blender の CPU 時間が限界になります）、メモリ不足の危険が高まります。"
            },
            ["opt.build_jobs_wsl"] = new[]
            {
                "This applies to the Windows backend only; the WSL backend builds one slot at a time.",
                "Vale só para o backend Windows; o backend WSL constrói um slot de cada vez.",
                "Windows バックエンドのみ有効です。WSL バックエンドは 1 スロットずつ構築します。"
            },
            ["opt.backend_mode"] = new[]
            {
                "Execution Backend",
                "Modo de Execução",
                "実行バックエンド"
            },
            ["opt.cli_preview"] = new[]
            {
                "Generated Command Preview",
                "Prévia do Comando Gerado",
                "生成されるコマンドのプレビュー"
            },

            ["sec.tools"] = new[]
            {
                "4. Folders & Required Tools",
                "4. Pastas e Ferramentas Necessárias",
                "4. フォルダ設定と必須ツール"
            },
            ["tools.gtav_root"] = new[] { "GTA V Legacy Folder", "Pasta do GTA V Legacy", "GTA V フォルダ" },
            ["tools.repo_root"] = new[] { "Scripts / Toolchain Folder", "Pasta dos Scripts", "スクリプトフォルダ" },
            ["tools.blender"] = new[] { "Blender 4.0.x Path", "Executável Blender 4.0.x", "Blender 4.0.x パス" },
            ["tools.rage"] = new[] { "RAGE CLI (rage / rage.exe)", "RAGE CLI (rage / rage.exe)", "RAGE CLI (rage / rage.exe)" },
            ["tools.python"] = new[] { "Python 3 Executable", "Executável Python 3", "Python 3 実行ファイル" },
            ["tools.details"] = new[]
            {
                "Detected Tool Paths (Manual Override)",
                "Caminhos Detectados (Ajuste Manual)",
                "検出されたツールパス（手動指定可）"
            },
            ["tools.autodetect"] = new[] { "Auto-Detect All", "Detectar Tudo", "自動検出" },
            ["tools.download_setup"] = new[]
            {
                "Download Required Tools & Setup",
                "Baixar o Necessário e Configurar",
                "必須ツールをダウンロード・初期設定"
            },
            ["tools.check_env"] = new[] { "Check Environment", "Verificar Ambiente", "環境チェック" },
            ["tools.browse"] = new[] { "Browse...", "Procurar...", "参照..." },
            ["tools.status_ok"] = new[] { "Ready", "OK", "準備完了" },
            ["tools.status_missing"] = new[] { "Missing", "Faltando", "未検出" },
            ["tools.status_no_sollumz"] = new[] { "No Sollumz", "Sem Sollumz", "Sollumz 未導入" },

            ["btn.start"] = new[] { "Start", "Iniciar", "スタート" },
            ["btn.cancel"] = new[] { "Cancel", "Cancelar", "中止" },
            ["dialog.cancel.title"] = new[] { "Cancel the build?", "Cancelar a build?", "ビルドを中止しますか？" },
            ["dialog.cancel.body"] = new[]
            {
                "This stops the build right now. Game files already copied stay as they are, so the install can be left half done. Run Start again to finish it.",
                "Isso interrompe a build agora. Os arquivos do jogo que já foram copiados ficam como estão, então a instalação pode ficar pela metade. Clique em Iniciar de novo para concluir.",
                "ビルドをすぐに停止します。コピー済みのゲームファイルはそのまま残るため、インストールが途中の状態になることがあります。完了するにはもう一度スタートしてください。"
            },
            ["dialog.cancel.yes"] = new[] { "Stop the build", "Parar a build", "ビルドを停止" },
            ["dialog.cancel.no"] = new[] { "Keep running", "Continuar", "続行" },
            ["sec.logs"] = new[] { "Execution Logs", "Logs de Execução", "実行ログ" },
            ["btn.copy_logs"] = new[] { "Copy Logs", "Copiar Logs", "ログをコピー" },
            ["btn.clear_logs"] = new[] { "Clear", "Limpar", "クリア" },
            ["btn.open_logs"] = new[] { "Open Logs Folder", "Abrir Pasta Logs", "ログフォルダを開く" },

            ["status.idle"] = new[] { "Ready.", "Pronto.", "待機中" },
            ["status.blocked"] = new[] { "Blocked: see below.", "Bloqueado: veja abaixo.", "ビルド不可：下を確認" },
            ["status.running"] = new[] { "Running...", "Executando...", "実行中..." },
            ["status.done_ok"] = new[] { "Completed successfully.", "Concluído com sucesso.", "正常に完了しました。" },
            ["status.done_err"] = new[] { "Finished with errors (exit code {0}).", "Finalizado com erro (código {0}).", "エラーで終了しました（終了コード {0}）。" },
            ["status.cancelled"] = new[] { "Cancelled by user.", "Cancelado pelo usuário.", "ユーザーによりキャンセルされました。" },
            ["err.linux_path_native"] = new[]
            {
                "Windows Native mode cannot use the Linux path: {0}",
                "O modo Windows Nativo não aceita o caminho Linux: {0}",
                "Windows ネイティブモードでは Linux パスを使用できません: {0}"
            },
            ["err.need_gtav_for_setup"] = new[]
            {
                "Select a valid GTA V folder (containing GTA5.exe) or let Auto-Detect find it before full setup, or continue with tools download only.",
                "Selecione uma pasta válida do GTA V (com GTA5.exe) antes do setup completo, ou baixe apenas Blender/rage/pip.",
                "GTA5.exe を含む GTA V フォルダを選択してください（未選択でもツール単体のダウンロードは可能です）。"
            },
            ["runtime.header"] = new[]
            {
                "GTA V Runtime Plugins",
                "Plugins de Runtime no GTA V",
                "GTA V ランタイムプラグイン"
            },
            ["runtime.missing_auto"] = new[]
            {
                "Click 'Download Required Tools & Setup' to auto-install dinput8.dll, GTAVPhysBones.asi, and GTAVVToon.asi into GTA V.",
                "Clique em 'Baixar o Necessário e Configurar' para instalar automaticamente dinput8.dll, GTAVPhysBones.asi e GTAVVToon.asi no GTA V.",
                "「必須ツールをダウンロード・初期設定」を押すと dinput8.dll / GTAVPhysBones.asi / GTAVVToon.asi が GTA V へ自動導入されます。"
            },
            ["runtime.missing_thirdparty"] = new[]
            {
                "Third-party requirement(s) missing in GTA V folder (ScriptHookV.dll and/or OpenIV.asi / RageOpenV.asi for mods/ folder). Install them to run mods in-game.",
                "Dependência externa faltando na pasta do GTA V (ScriptHookV.dll e/ou OpenIV.asi / RageOpenV.asi para ler a pasta mods/). Instale-os para os mods funcionarem no jogo.",
                "GTA V フォルダに外部必須ファイル (ScriptHookV.dll または mods/ 用 OpenIV.asi / RageOpenV.asi) がありません。導入してください。"
            },
            ["runtime.battleye_unconfirmed"] = new[]
            {
                "BattlEye could not be confirmed as off. With it on, the .asi plugins and mods/ do not load. Turn it off for story mode in the Rockstar Games Launcher settings for GTA V, or add -nobattleye (Steam/Epic launch options, or commandline.txt). If it is already off in the launcher, ignore this.",
                "Não deu para confirmar que o BattlEye está desligado. Com ele ligado, os plugins .asi e a pasta mods/ não carregam. Desligue para o modo história nas configurações do GTA V no Rockstar Games Launcher, ou use -nobattleye (opções de inicialização da Steam/Epic, ou commandline.txt). Se já desligou no launcher, ignore.",
                "BattlEye が無効であることを確認できません。有効なままだと .asi プラグインと mods/ は読み込まれません。Rockstar Games Launcher の GTA V 設定で無効にするか、-nobattleye（Steam/Epic の起動オプション、または commandline.txt）を指定してください。ランチャーで無効にしてある場合は無視してください。"
            },
            ["runtime.get_scripthookv"] = new[] { "Get ScriptHookV.dll", "Baixar ScriptHookV.dll", "ScriptHookV 入手先" },
            ["runtime.get_openiv"] = new[] { "Get OpenIV (mods/ loader)", "Baixar OpenIV (mods/)", "OpenIV 入手先" },
            ["tools.use_bundled"] = new[] { "Use Bundled", "Usar Interno", "同梱版を使う" },

            ["sec.textures_res"] = new[]
            {
                "3. Avatar Textures & Resolution (RPF Budget)",
                "3. Texturas do Avatar e Resolução (Limite RPF)",
                "3. アバターテクスチャと解像度（RPF 上限管理）"
            },
            ["tex.atlas_res"] = new[] { "Texture Atlas Resolution", "Resolução do Atlas", "テクスチャ解像度" },
            ["tex.normal_res"] = new[] { "Normal Map Resolution", "Resolução do Normal Map", "ノーマルマップ解像度" },
            ["tex.secondary_res"] = new[] { "Other Outfits (only if too big)", "Outras Roupas (só se não couber)", "他の衣装 (超過時のみ)" },
            ["tex.mat_list"] = new[] { "Avatar Material Textures (Swap / Choose)", "Texturas do Avatar (Escolher / Trocar)", "アバターマテリアル（選択・変更）" },
            ["tex.no_renderers"] = new[]
            {
                "Tip: Select an avatar from Scene or Prefab above to inspect & swap individual materials, or pick a global texture override below.",
                "Dica: Selecione um avatar na Cena ou Prefab acima para escolher cada material, ou defina uma textura global abaixo.",
                "ヒント: シーンまたは Prefab を選択すると各マテリアルのテクスチャを個別変更できます。"
            },
            ["tex.refresh"] = new[] { "Refresh", "Atualizar", "再読込" },
            ["tex.reset_all"] = new[] { "Reset All", "Resetar Tudo", "全リセット" },
            ["tex.reset_one"] = new[] { "Reset", "Reset", "戻す" },
            ["tex.global_override"] = new[] { "Global Texture Override", "Textura Global (Opcional)", "全体テクスチャ上書き" },
            ["tex.atlas_8k_ram"] = new[]
            {
                "8192 px needs much more memory: building one avatar uses about 9 GB of RAM (close the game and other heavy programs; avatars are only built in parallel when they fit), and in game each 8K protagonist takes 64 MB of video memory, 4 times a 4096 one. If the file does not fit in 16 MiB, the texture is halved to 4096.",
                "8192 px gasta bem mais memória: construir um avatar usa cerca de 9 GB de RAM (feche o jogo e outros programas pesados; os avatares só são construídos em paralelo se couberem) e, no jogo, cada protagonista em 8K ocupa 64 MB de memória de vídeo, 4 vezes o de 4096. Se o arquivo não couber em 16 MiB, a textura cai para 4096.",
                "8192 px はメモリを大量に使います。アバター 1 体のビルドで RAM を約 9 GB 使用します (ゲームや重いアプリは閉じてください。並列ビルドはメモリに収まる場合のみ行われます)。ゲーム内では 8K の主人公 1 人につきビデオメモリを 64 MB 使い、4096 の 4 倍です。ファイルが 16 MiB に収まらない場合、テクスチャは 4096 に縮小されます。"
            },
            ["tex.rpf_safe"] = new[]
            {
                "Estimated atlas .ytd: ~{0} MiB (~{1} MiB of x64v.rpf: each protagonist's atlas is stored once and used by every outfit).",
                "Tamanho estimado do .ytd: ~{0} MiB (~{1} MiB no x64v.rpf: o atlas de cada protagonista é gravado uma vez e vale para todas as roupas).",
                "推定 .ytd サイズ: 約 {0} MiB (x64v.rpf 内 約 {1} MiB。主人公ごとのアトラスは 1 回だけ保存され、全衣装で使われます)。"
            },

            ["target.per_slot_toggle"] = new[]
            {
                "Per-Protagonist Tabs (Batch export 2-3 different avatars at once)",
                "Abas por Personagem (Exportar 2 ou 3 avatares diferentes de uma vez)",
                "主人公ごとに別タブ設定（2〜3人を別アバターで同時に一括出力する時用）"
            },
            ["npc.section"] = new[]
            {
                "Main story characters",
                "Personagens da história principal",
                "メインストーリーのキャラクター"
            },
            ["npc.hint"] = new[]
            {
                "Each marked character gets its own tab to choose the avatar. Both the gameplay and the cutscene model are replaced (up to 28).",
                "Cada personagem marcado ganha uma aba para escolher o avatar. O modelo do jogo e o da cutscene são trocados (até 28).",
                "チェックしたキャラクターごとにアバターを選ぶタブが追加されます。ゲーム用とカットシーン用の両方のモデルを置き換えます（最大28）。"
            },
            ["target.per_slot_hint"] = new[]
            {
                "Tip: To replace ONLY 1 protagonist and keep your other existing GTA V mods intact, check only that character above and leave this 4th option unchecked.",
                "Dica: Para trocar APENAS 1 personagem e manter os outros mods já instalados intactos, marque só ele acima e deixe esta 4ª opção desmarcada.",
                "ヒント：1人だけ差し替えて他の既存 Mod をそのまま残す場合は、上でその1人だけチェックし、この4番目はオフのままにしてください。"
            },
            ["slot.header"] = new[] { "Avatar Slot for {0}", "Slot de Avatar: {0}", "{0} 用アバタースロット" },
            ["slot.copy_prev"] = new[] { "Copy Above Slot", "Copiar Slot Acima", "上のスロットをコピー" },
            ["slot.missing_err"] = new[]
            {
                "Assign an avatar for every checked protagonist slot.",
                "Selecione um avatar para cada personagem marcado nos slots.",
                "チェック済みの全キャラクターにアバターを設定してください。"
            },

            ["restore.header"] = new[]
            {
                "Restore Protagonists / NPCs to Rockstar Vanilla",
                "Restaurar Personagens para o Original (Vanilla)",
                "キャラクターを GTA V バニラ（純正）に戻す"
            },
            ["restore.desc"] = new[]
            {
                "Restores ONLY the selected character from vanilla GTA V archives without reverting other modded characters.",
                "Restaura APENAS o personagem escolhido dos arquivos originais do GTA V, mantendo outros personagens com mod intactos.",
                "選択したキャラクターのみバニラへ戻し、他のキャラの Mod は維持します。"
            },
            ["restore.michael"] = new[] { "Restore Michael", "Restaurar Michael", "マイケルを戻す" },
            ["restore.franklin"] = new[] { "Restore Franklin", "Restaurar Franklin", "フランクリンを戻す" },
            ["restore.trevor"] = new[] { "Restore Trevor", "Restaurar Trevor", "トレバーを戻す" },
            ["restore.all"] = new[] { "Restore All", "Restaurar Todos", "全てバニラに戻す" },
            ["restore.confirm_title"] = new[] { "Confirm Vanilla Restore", "Confirmar Restauração Vanilla", "バニラ復元の確認" },
            ["restore.confirm_msg"] = new[]
            {
                "Restore {0} to original GTA V Rockstar files and remove its GTAVPhysBones / GTAVVToon config entries?",
                "Restaurar {0} para os arquivos originais do GTA V e remover apenas as entradas dele no GTAVPhysBones / GTAVVToon?",
                "{0} をバニラへ戻し、GTAVPhysBones / GTAVVToon の該当エントリを削除しますか？"
            },

            ["sec.animator_layers"] = new[]
            {
                "Animator Playable Layers & Expressions Menu (VRChat)",
                "Camadas do Animator (Playable Layers) e Expressions Menu",
                "VRChat Animator レイヤー・Expressions メニュー"
            },
            ["sec.animator_layers_for"] = new[]
            {
                "Animator Playable Layers - {0}",
                "Camadas do Animator - {0}",
                "Animator レイヤー - {0}"
            },
            ["anim.story_character_note"] = new[]
            {
                "Story characters have no Expression Menu: only the looping accessories of this avatar (wings, rings...) are exported, so hidden outfit pieces never reach the game.",
                "Personagens da história não têm Expression Menu: só os acessórios em laço deste avatar (asas, argolas...) são exportados, e peças de roupa escondidas não chegam ao jogo.",
                "ストーリーキャラにはExpression Menuがありません。このアバターのループする小物(羽・リングなど)だけを出力し、非表示の衣装パーツはゲームに入りません。"
            },
            ["anim.export_toggle"] = new[]
            {
                "Export VRChat Animator Layers, Expressions Menu & Parameters",
                "Exportar Camadas do Animator, Expressions Menu e Parâmetros",
                "VRChat Animator レイヤー・Expressions メニュー・パラメータを出力"
            },
            ["anim.hint_auto_ma"] = new[]
            {
                "Leave slots empty to auto-read VRCAvatarDescriptor + Modular Avatar from the scene/prefab, click Import below to populate them, or drag controllers manually to override.",
                "Deixe vazio para ler automaticamente do VRCAvatarDescriptor + Modular Avatar, clique em Importar abaixo para preencher ou arraste controllers manualmente para sobrescrever.",
                "空欄のままにするとシーン/Prefab の VRCAvatarDescriptor + Modular Avatar から自動取得します。下のインポートで読み込み、手動上書きも可能です。"
            },
            ["anim.ndmf_toggle"] = new[]
            {
                "Run NDMF on the avatar first (Modular Avatar, lilycalInventory, other NDMF plugins)",
                "Rodar o NDMF no avatar antes (Modular Avatar, lilycalInventory, outros plugins NDMF)",
                "先にアバターへ NDMF を実行（Modular Avatar・lilycalInventory など）"
            },
            ["anim.ndmf_hint"] = new[]
            {
                "Uses the same result VRChat would upload, so menus, toggles and sounds made by any NDMF plugin are exported, as are Unity Cloth and meshes the FX layer moves (a folding fan). Falls back to the offline emulation when NDMF is missing.",
                "Usa o mesmo resultado que o VRChat enviaria, então menus, toggles e sons de qualquer plugin NDMF são exportados, assim como o Cloth do Unity e malhas que a camada FX move (um leque que abre). Sem NDMF, usa a emulação offline.",
                "VRChat がアップロードするのと同じ結果を使うため、あらゆる NDMF プラグインのメニュー・トグル・サウンドに加え、Unity の Cloth と FX レイヤーが動かすメッシュ（開閉する扇子など）も出力されます。NDMF が無い場合はオフライン処理に切り替わります。"
            },
            ["anim.btn_import_descriptor"] = new[]
            {
                "Import from VRCAvatarDescriptor",
                "Importar do VRCAvatarDescriptor",
                "VRCAvatarDescriptor からインポート"
            },
            ["anim.btn_clear_overrides"] = new[]
            {
                "Clear Manual Slots",
                "Limpar Manuais",
                "手動設定をクリア"
            },
            ["anim.layer_fx"] = new[] { "FX (Expressions/Toggles)", "FX (Expressões/Toggles)", "FX (表情・トグル)" },
            ["anim.layer_gesture"] = new[] { "Gesture (Hands)", "Gesture (Mãos)", "Gesture (ハンド)" },
            ["anim.layer_action"] = new[] { "Action (Emotes)", "Action (Emotes)", "Action (エモート)" },
            ["anim.layer_base"] = new[] { "Base (Locomotion - Opt)", "Base (Locomoção - Opc)", "Base (移動 - 任意)" },
            ["anim.layer_additive"] = new[] { "Additive (Idle)", "Additive (Idle)", "Additive (加算Idle)" },
            ["anim.expressions_menu"] = new[] { "Expressions Menu", "Expressions Menu", "Expressions メニュー" },
            ["anim.expression_params"] = new[] { "Expression Parameters", "Expression Parameters", "Expression パラメータ" },
            ["anim.base_yield_note"] = new[]
            {
                "Base (Locomotion) is optional and auto-yields whenever GTA V needs native poses (aiming, vehicles, ragdoll, combat, climbing, swimming).",
                "Base (Locomoção) é opcional e cede automaticamente quando o GTA V precisa das poses nativas (mirar, veículos, ragdoll, combate, escalar, nadar).",
                "Base（移動）は任意設定です。エイム・車両・ラグドール・戦闘・登攀・水泳など GTA V 純正ポーズが必要な場面では自動で譲ります。"
            },
            ["anim.import_no_avatar"] = new[]
            {
                "Select a Scene GameObject or Prefab avatar above before importing from VRCAvatarDescriptor.",
                "Selecione um Avatar da Cena ou Prefab acima antes de importar do VRCAvatarDescriptor.",
                "先に上の欄でシーン内のアバターまたは Prefab を選択してください。"
            },
            ["anim.import_no_descriptor"] = new[]
            {
                "No VRCAvatarDescriptor component was found on the selected avatar. You can still assign controllers manually below.",
                "Nenhum componente VRCAvatarDescriptor foi encontrado no avatar selecionado. Você ainda pode atribuir os controllers manualmente abaixo.",
                "選択したアバターに VRCAvatarDescriptor が見つかりません。下の各スロットへ手動で割り当てできます。"
            },
            ["anim.import_done"] = new[]
            {
                "Imported from VRCAvatarDescriptor: {0} layer controller(s), Menu: {1}, Parameters: {2}.",
                "Importado do VRCAvatarDescriptor: {0} controller(s) de camada, Menu: {1}, Parâmetros: {2}.",
                "VRCAvatarDescriptor からインポート完了: レイヤー {0} 件、メニュー: {1}、パラメータ: {2}。"
            }
        };

        public static string ResolveLanguageCode(UiLanguageMode mode)
        {
            if (mode == UiLanguageMode.Portuguese) return "pt";
            if (mode == UiLanguageMode.English) return "en";
            if (mode == UiLanguageMode.Japanese) return "ja";

            string iso = CultureInfo.CurrentUICulture.TwoLetterISOLanguageName.ToLowerInvariant();
            if (iso == "pt") return "pt";
            if (iso == "ja") return "ja";

            switch (Application.systemLanguage)
            {
                case SystemLanguage.Portuguese:
                    return "pt";
                case SystemLanguage.Japanese:
                    return "ja";
                default:
                    return "en";
            }
        }

        public static string ToCliLanguageArg(UiLanguageMode mode)
        {
            switch (mode)
            {
                case UiLanguageMode.Portuguese: return "pt";
                case UiLanguageMode.English: return "en";
                case UiLanguageMode.Japanese: return "ja";
                default: return "auto";
            }
        }

        public static string Get(UiLanguageMode mode, string key)
        {
            if (!Catalog.TryGetValue(key, out string[] variants) || variants.Length < 3)
            {
                return key;
            }
            string lang = ResolveLanguageCode(mode);
            if (lang == "pt") return variants[1];
            if (lang == "ja") return variants[2];
            return variants[0];
        }

        public static string Format(UiLanguageMode mode, string key, params object[] args)
        {
            string pattern = Get(mode, key);
            return string.Format(CultureInfo.InvariantCulture, pattern, args);
        }
    }
}
