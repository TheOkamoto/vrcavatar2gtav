"""
i18n_catalog_builders_layer.py
==============================
Layer 2 of 3 for the VRC2GTAV trilingual translation catalog.

Contains atlas generators, Blender character builders, hair porting,
blendshape presets, and ped damage strings.
"""

from typing import Dict


# Ordered subset of the trilingual ("en", "ja", "pt") catalog consumed by
# vrc2gtav_i18n.py to keep catalog files concise and maintainable.
BUILDERS_TRANSLATION_CATALOG: Dict[str, Dict[str, str]] = {
    "repack.copy_zero_done": {
        "en": "  [PROGRESS] {bar} 100.0% (0.0/0.0 MB)",
        "ja": "  [進捗] {bar} 100.0% (0.0/0.0 MB)",
        "pt": "  [PROGRESSO] {bar} 100.0% (0.0/0.0 MB)",
    },
    "repack.copy_progress": {
        "en": "  [PROGRESS] {bar} {percent:5.1f}% ({copied_mb:.1f}/{total_mb:.1f} MB | {rate_mbs:.1f} MB/s | ETA {eta_sec:.0f}s)",
        "ja": "  [進捗] {bar} {percent:5.1f}% ({copied_mb:.1f}/{total_mb:.1f} MB | {rate_mbs:.1f} MB/s | 残り {eta_sec:.0f}秒)",
        "pt": "  [PROGRESSO] {bar} {percent:5.1f}% ({copied_mb:.1f}/{total_mb:.1f} MB | {rate_mbs:.1f} MB/s | ETA {eta_sec:.0f}s)",
    },
    "repack.copy_done": {
        "en": "  [PROGRESS] {bar} 100.0% ({total_mb:.1f}/{total_mb:.1f} MB | {rate_mbs:.1f} MB/s | {elapsed:.1f}s)",
        "ja": "  [進捗] {bar} 100.0% ({total_mb:.1f}/{total_mb:.1f} MB | {rate_mbs:.1f} MB/s | {elapsed:.1f}秒)",
        "pt": "  [PROGRESSO] {bar} 100.0% ({total_mb:.1f}/{total_mb:.1f} MB | {rate_mbs:.1f} MB/s | {elapsed:.1f}s)",
    },
    "repack.installed_ok": {
        "en": "{label} installed successfully.",
        "ja": "{label} のインストールが完了しました。",
        "pt": "{label} instalado com sucesso.",
    },
    "repack.create_start": {
        "en": "--- {description} ({expected_mb:.1f} MB input) ---",
        "ja": "--- {description} (入力 {expected_mb:.1f} MB) ---",
        "pt": "--- {description} ({expected_mb:.1f} MB de entrada) ---",
    },
    "repack.reading_files": {
        "en": "  [PROGRESS] {bar} Reading files... ({elapsed:.1f}s | ~{expected_mb:.1f} MB)",
        "ja": "  [進捗] {bar} ファイル読込中... ({elapsed:.1f}秒 | ~{expected_mb:.1f} MB)",
        "pt": "  [PROGRESSO] {bar} Lendo arquivos... ({elapsed:.1f}s | ~{expected_mb:.1f} MB)",
    },
    "repack.writing_rpf": {
        "en": "  [PROGRESS] {bar} {percent:5.1f}% Writing RPF ({written_mb:.1f}/{expected_mb:.1f} MB | {elapsed:.1f}s)",
        "ja": "  [進捗] {bar} {percent:5.1f}% RPF 書込中 ({written_mb:.1f}/{expected_mb:.1f} MB | {elapsed:.1f}秒)",
        "pt": "  [PROGRESSO] {bar} {percent:5.1f}% Gravando RPF ({written_mb:.1f}/{expected_mb:.1f} MB | {elapsed:.1f}s)",
    },
    "repack.cmd_failed": {
        "en": "[ERROR] Execution failed: {description}",
        "ja": "[エラー] 実行に失敗しました: {description}",
        "pt": "[ERRO] Falha ao executar: {description}",
    },
    "repack.return_code": {
        "en": "Return code: {returncode}",
        "ja": "終了コード: {returncode}",
        "pt": "Código de retorno: {returncode}",
    },
    "repack.process_output": {
        "en": "Process output:",
        "ja": "プロセス出力:",
        "pt": "Saída do processo:",
    },
    "repack.create_done": {
        "en": "  [PROGRESS] {bar} 100.0% ({final_mb:.1f} MB) Finished in {elapsed:.1f}s",
        "ja": "  [進捗] {bar} 100.0% ({final_mb:.1f} MB) {elapsed:.1f}秒で完了",
        "pt": "  [PROGRESSO] {bar} 100.0% ({final_mb:.1f} MB) Concluído em {elapsed:.1f}s",
    },
    "repack.banner": {
        "en": "=== GTA V MOD REPACK & DEPLOY PIPELINE ===",
        "ja": "=== GTA V MOD RPF 再パック＆デプロイパイプライン ===",
        "pt": "=== GTA V MOD REPACK & DEPLOY PIPELINE ===",
    },
    "repack.gtav_dest": {
        "en": "GTA V Dest:      {path}",
        "ja": "GTA V 出力先:    {path}",
        "pt": "Destino GTA V:   {path}",
    },
    "repack.staging_missing": {
        "en": "[ERROR] Staging directory not found: {path}",
        "ja": "[エラー] ステージングディレクトリが見つかりません: {path}",
        "pt": "[ERRO] Diretório de staging não encontrado: {path}",
    },
    "repack.stage_repacking": {
        "en": "Repacking {name}",
        "ja": "{name} を再パック中",
        "pt": "Repacotando {name}",
    },
    "repack.stage_installing": {
        "en": "Installing {name}",
        "ja": "{name} をインストール中",
        "pt": "Instalando {name}",
    },
    "repack.stage_verifying": {
        "en": "Verifying installed RPFs (OPEN and f_size=0)",
        "ja": "インストール済み RPF を検証中 (OPEN と f_size=0)",
        "pt": "Verificando RPFs instalados (OPEN e f_size=0)",
    },
    "repack.props_missing_skip": {
        "en": "[WARNING] streamedpedprops_extracted folder missing ({path}); skipping props repack.",
        "ja": "[警告] streamedpedprops_extracted フォルダがないため ({path})、プロップの再パックをスキップします。",
        "pt": "[AVISO] Diretório streamedpedprops_extracted ausente ({path}); pulando repack de props.",
    },
    "repack.verifying_header": {
        "en": "\n=== VERIFYING INSTALLED FILES ===",
        "ja": "\n=== インストール済みファイルを検証中 ===",
        "pt": "\n=== VERIFICANDO ARQUIVOS INSTALADOS ===",
    },
    "repack.verify_dlc_header": {
        "en": "dlc.rpf encryption header:   {flag} (expected b'OPEN')",
        "ja": "dlc.rpf 暗号化ヘッダー:      {flag} (期待値 b'OPEN')",
        "pt": "dlc.rpf cabeçalho de criptografia:  {flag} (esperado b'OPEN')",
    },
    "repack.verify_x64v_header": {
        "en": "x64v.rpf encryption header:  {flag} (expected b'OPEN')",
        "ja": "x64v.rpf 暗号化ヘッダー:     {flag} (期待値 b'OPEN')",
        "pt": "x64v.rpf cabeçalho de criptografia: {flag} (esperado b'OPEN')",
    },
    "repack.verify_dlc_compressed": {
        "en": "Compressed binary entries in dlc.rpf:  {count} (expected 0)",
        "ja": "dlc.rpf 内の圧縮バイナリエントリ数:  {count} (期待値 0)",
        "pt": "Entradas binárias comprimidas em dlc.rpf:  {count} (esperado 0)",
    },
    "repack.verify_x64v_compressed": {
        "en": "Compressed binary entries in x64v.rpf: {count} (expected 0)",
        "ja": "x64v.rpf 内の圧縮バイナリエントリ数: {count} (期待値 0)",
        "pt": "Entradas binárias comprimidas em x64v.rpf: {count} (esperado 0)",
    },
    "repack.verify_passed": {
        "en": "\n[VERIFICATION PASSED] All archives installed successfully with 'OPEN' header and zero risk of ERR_GEN_ZLIB_2!",
        "ja": "\n[検証合格] 全アーカイブが 'OPEN' ヘッダー付きで正常にインストールされ、ERR_GEN_ZLIB_2 のリスクはありません！",
        "pt": "\n[VERIFICAÇÃO APROVADA] Todos os arquivos foram instalados com sucesso, com cabeçalho 'OPEN' e zero risco de ERR_GEN_ZLIB_2!",
    },
    "repack.verify_warn": {
        "en": "\n[WARNING] Discrepancies found during verification. Check detailed logs.",
        "ja": "\n[警告] 検証中に不整合が検出されました。詳細ログを確認してください。",
        "pt": "\n[AVISO] Discrepâncias encontradas na verificação. Verifique os logs detalhados.",
    },
    "repack.fatal_error": {
        "en": "\n[FATAL DEPLOY ERROR] {error}",
        "ja": "\n[致命的デプロイエラー] {error}",
        "pt": "\n[FALHA FATAL NO DEPLOY] {error}",
    },
    "deploy.guard_protagonists": {
        "en": (
            "The deploy was stopped before changing anything: the game already has a mod-installed\n"
            "  {game}\n"
            "but the staging folder with the protagonists is incomplete ({folder}, missing: {missing}).\n"
            "Installing now would bring the vanilla player_zero/player_one/player_two back.\n"
            "Do NOT run the First-Run extraction for this: it extracts from the vanilla archive. Extract from the installed one instead:\n"
            "{commands}\n"
            "Then run the deploy again."
        ),
        "ja": (
            "何も変更せずにデプロイを中止しました。ゲームには MOD 導入済みの\n"
            "  {game}\n"
            "がありますが、主人公用のステージングフォルダが不完全です ({folder}、不足: {missing})。\n"
            "このままインストールすると player_zero/player_one/player_two がバニラに戻ります。\n"
            "この場合 First-Run の展開は使わないでください(バニラのアーカイブから展開されます)。導入済みのアーカイブから展開してください:\n"
            "{commands}\n"
            "その後、もう一度デプロイを実行してください。"
        ),
        "pt": (
            "O deploy foi interrompido antes de mudar qualquer coisa: o jogo já tem um\n"
            "  {game}\n"
            "com mods instalados, mas a pasta de staging dos protagonistas está incompleta ({folder}, faltam: {missing}).\n"
            "Instalar agora traria de volta o player_zero/player_one/player_two do vanilla.\n"
            "NÃO rode a extração do First-Run para isso: ela extrai do arquivo vanilla. Extraia do arquivo instalado:\n"
            "{commands}\n"
            "Depois rode o deploy de novo."
        ),
    },
    "deploy.guard_incomplete_clean": {
        "en": (
            "The deploy was stopped before changing anything: the staging folder of the protagonists is incomplete\n"
            "  {folder} (incomplete: {missing})\n"
            "It looks like an extraction that was interrupted. Run the First-Run setup again (setup_first_run.py, or the install button "
            "of the Unity panel): it extracts the missing protagonists. Then run the deploy again."
        ),
        "ja": (
            "何も変更せずにデプロイを中止しました。主人公用のステージングフォルダが不完全です\n"
            "  {folder} (不完全: {missing})\n"
            "展開が途中で中断されたようです。First-Run セットアップ (setup_first_run.py、または Unity パネルのインストールボタン) を"
            "もう一度実行して不足分を展開し、その後でデプロイを再実行してください。"
        ),
        "pt": (
            "O deploy foi interrompido antes de mudar qualquer coisa: a pasta de staging dos protagonistas está incompleta\n"
            "  {folder} (incompletos: {missing})\n"
            "Parece uma extração interrompida. Rode o First-Run de novo (setup_first_run.py, ou o botão de instalar do painel do Unity): "
            "ele extrai os protagonistas que faltam. Depois rode o deploy de novo."
        ),
    },
    "deploy.x64v_folder_incomplete": {
        "en": (
            "Nothing was installed: a working folder of the x64v is incomplete.\n"
            "The game was not changed and nothing was lost. This usually happens when an extraction was interrupted (PC turned off, "
            "window closed) or when the staging folder was deleted.\n"
            "What to do: generate again an avatar that uses props, or a protagonist; the program rebuilds the folder by itself from "
            "the x64v.rpf of the game. Then install again.\n"
            "If this message comes back even after that, the x64v.rpf installed in the game is also missing that file: restore it from "
            "the backup (folder backups/deploy_*) or verify the game files.\n"
            "Technical detail: {missing} missing in {folder}."
        ),
        "ja": (
            "何もインストールしていません: x64v の作業フォルダが不完全です。\n"
            "ゲームは変更されておらず、失われたものもありません。展開が途中で中断された場合（PC の電源断、ウィンドウを閉じた等）や、"
            "staging フォルダを削除した場合によく起こります。\n"
            "対処: プロップを使うアバターか主人公をもう一度生成してください。プログラムがゲームの x64v.rpf から自動でフォルダを"
            "作り直します。その後、もう一度インストールしてください。\n"
            "それでもこのメッセージが再び出る場合は、ゲームに入っている x64v.rpf 自体にそのファイルがありません。バックアップ"
            "（backups/deploy_* フォルダ）から復元するか、ゲームファイルを検証してください。\n"
            "技術的な詳細: {folder} で {missing} が不足しています。"
        ),
        "pt": (
            "Não instalei nada: uma pasta de trabalho do x64v está incompleta.\n"
            "O jogo não foi alterado e nada se perdeu. Isso costuma acontecer quando uma extração foi interrompida (PC desligado, "
            "janela fechada) ou quando a pasta staging foi apagada.\n"
            "O que fazer: gere de novo um avatar que use props, ou um protagonista; o programa refaz a pasta sozinho a partir do "
            "x64v.rpf do jogo. Depois instale de novo.\n"
            "Se a mensagem voltar mesmo depois disso, o x64v.rpf instalado no jogo também está sem esse arquivo: restaure-o do backup "
            "(pasta backups/deploy_*) ou verifique os arquivos do jogo.\n"
            "Detalhe técnico: faltam {missing} em {folder}."
        ),
    },
    "deploy.backup_start": {
        "en": "[Backup] {name} -> {path}",
        "ja": "[バックアップ] {name} -> {path}",
        "pt": "[Backup] {name} -> {path}",
    },
    "deploy.backup_skip_same": {
        "en": "[Backup] {name} is unchanged since the backup in {path}; not copied again.",
        "ja": "[バックアップ] {name} は {path} のバックアップから変更がないため、再コピーしません。",
        "pt": "[Backup] {name} não mudou desde o backup em {path}; não foi copiado de novo.",
    },
    "deploy.backup_disabled": {
        "en": "[Backup] Disabled (--no-backup): {name} will be overwritten without a copy.",
        "ja": "[バックアップ] 無効 (--no-backup): {name} はコピーなしで上書きされます。",
        "pt": "[Backup] Desligado (--no-backup): {name} será sobrescrito sem cópia.",
    },
    "deploy.backup_no_space": {
        "en": "Not enough disk space for the deploy of {name} ({need} GiB needed, {free} GiB free) on the disk of {path}. Free some space, point `backups` in [directories] of vrc2gtav.cfg to another disk, or run with --no-backup (\"No backup\" in the Unity panel).",
        "ja": "{path} のディスクに {name} のデプロイ (バックアップを含む) に必要な空き容量がありません (必要 {need} GiB、空き {free} GiB)。容量を空けるか、vrc2gtav.cfg の [directories] の `backups` を別のディスクにするか、--no-backup (Unity パネルの「バックアップなし」) で実行してください。",
        "pt": "Sem espaço em disco para o deploy de {name} (precisa de {need} GiB, livres {free} GiB) no disco de {path}. Libere espaço, aponte `backups` em [directories] do vrc2gtav.cfg para outro disco, ou rode com --no-backup (\"Sem backup\" no painel do Unity).",
    },
    "deploy.backup_label": {
        "en": "Backup {name}",
        "ja": "{name} のバックアップ",
        "pt": "Backup de {name}",
    },
    "deploy.backup_size_mismatch": {
        "en": "The backup of {name} has a different size than the original, so it was not trusted: {path}",
        "ja": "{name} のバックアップが元のファイルとサイズが違うため、信頼しませんでした: {path}",
        "pt": "O backup de {name} tem tamanho diferente do original e não foi aceito: {path}",
    },
    "deploy.backup_pruned": {
        "en": "[Backup] Removed old backup copies (the newest ones and your first copy of each file stay): {path}",
        "ja": "[バックアップ] 古いバックアップのコピーを削除しました（各ファイルの新しいコピーと最初のコピーは残ります）: {path}",
        "pt": "[Backup] Removidas cópias antigas de backup (as mais novas e a primeira cópia de cada arquivo ficam): {path}",
    },
    "deploy.backup_prune_failed": {
        "en": "[Backup] The clean-up of old backup copies failed ({error}). Your backup is made and the deploy goes on; the clean-up runs again next time.",
        "ja": "[バックアップ] 古いバックアップのコピーの整理に失敗しました（{error}）。バックアップは完了しており、デプロイは続行します。整理は次回に再実行されます。",
        "pt": "[Backup] A faxina das cópias antigas de backup falhou ({error}). O seu backup está feito e o deploy continua; a faxina roda de novo na próxima vez.",
    },
    "deploy.no_space_without_backup": {
        "en": (
            "The deploy was stopped before changing anything: there is not enough free space on {path} for the repacked archives and the temporary "
            "copies (about {need} GiB needed, {free} GiB free). --no-backup already leaves the backup copies out of the sum. Free some space on "
            "that disk. If it is the disk of the staging folder, MOVE the whole staging folder to a disk with more room and point `staging` under "
            "[directories] in vrc2gtav.cfg to it. Then run it again."
        ),
        "ja": (
            "何も変更する前にデプロイを停止しました。{path} に、再パックしたアーカイブと一時コピーに必要な空き容量がありません"
            "（約 {need} GiB 必要、空き {free} GiB）。--no-backup ではバックアップのコピー分はすでに除外されています。そのディスクの空きを増やしてください。"
            "staging フォルダのディスクなら、staging フォルダ全体を空きの多いディスクへ移動し、vrc2gtav.cfg の [directories] の `staging` をそこに向けて、もう一度実行してください。"
        ),
        "pt": (
            "O deploy foi interrompido antes de mudar qualquer coisa: não há espaço livre em {path} para os arquivos reempacotados e as cópias "
            "temporárias (precisa de cerca de {need} GiB, há {free} GiB livres). O --no-backup já tira as cópias de backup da conta. Libere espaço "
            "nesse disco. Se for o disco da pasta de staging, MOVA a pasta de staging inteira para um disco com mais espaço e aponte `staging` em "
            "[directories] do vrc2gtav.cfg para ela. Depois rode de novo."
        ),
    },
    "deploy.cli_no_backup": {
        "en": "Do not copy the game archives into backups/ before the deploy overwrites them (the backup is on by default)",
        "ja": "デプロイが上書きする前にゲームのアーカイブを backups/ にコピーしない (バックアップは既定で有効)",
        "pt": "Não copiar os arquivos do jogo para backups/ antes de o deploy sobrescrevê-los (o backup vem ligado por padrão)",
    },
    "repack.cli_description": {
        "en": "Repack modded GTA V RPF archives with live progress bars and install into mods/",
        "ja": "改造済み GTA V RPF アーカイブを進捗バー付きで再パックし、mods/ にインストールします",
        "pt": "Repacota arquivos RPF modificados do GTA V com barra de progresso e instala em mods/",
    },
    "poly.over_limit": {
        "en": "[Poly Budget] WARNING: '{ped}' has {before:,} triangles, above the GTA V ped limit of about {cap:,} (each .ydd must stay under 16 MiB). VRChat has no hard maximum (above 70,000 is already 'Very Poor'), but GTA V does: the exporter will now trim accessories and clothes automatically. For better quality, reduce the polygon count in Unity (hide unused outfits/accessories or use a lighter version).",
        "ja": "[ポリゴン予算] 警告: '{ped}' は {before:,} 三角形で、GTA V の ped 上限 (約 {cap:,}、.ydd 1 つ 16 MiB 未満) を超えています。VRChat には上限がありません (70,000 超で既に 'Very Poor') が、GTA V にはあります。エクスポーターがアクセサリーや衣装を自動で削減します。品質を保つには Unity 側でポリゴン数を減らしてください (使わない衣装・アクセサリーを非表示にする、軽量版を使う)。",
        "pt": "[Orçamento de polígonos] AVISO: '{ped}' tem {before:,} triângulos, acima do limite de ped do GTA V de cerca de {cap:,} (cada .ydd precisa ficar abaixo de 16 MiB). O VRChat não tem máximo (acima de 70.000 já é 'Very Poor'), mas o GTA V tem: o exportador vai reduzir acessórios e roupas automaticamente. Para manter a qualidade, diminua os polígonos no Unity (esconda roupas/acessórios que não usa ou use uma versão mais leve).",
    },
    "poly.far_over_limit": {
        "en": "[Poly Budget] WARNING: '{ped}' has {before:,} triangles, more than twice the GTA V ped limit of about {cap:,}. The automatic trim will remove a lot of detail and may not be enough. Reducing the avatar in Unity before exporting is strongly recommended (hide unused outfits/accessories or use a lighter version).",
        "ja": "[ポリゴン予算] 警告: '{ped}' は {before:,} 三角形で、GTA V の ped 上限 (約 {cap:,}) の 2 倍を超えています。自動削減で多くのディテールが失われ、それでも足りない可能性があります。エクスポート前に Unity でアバターを軽くすることを強く推奨します (使わない衣装・アクセサリーを非表示にする、軽量版を使う)。",
        "pt": "[Orçamento de polígonos] AVISO: '{ped}' tem {before:,} triângulos, mais que o dobro do limite de ped do GTA V (cerca de {cap:,}). O corte automático vai tirar muito detalhe e pode não bastar. É bem recomendado diminuir o avatar no Unity antes de exportar (esconda roupas/acessórios que não usa ou use uma versão mais leve).",
    },
    "poly.reduced_ok": {
        "en": "[Poly Budget] '{ped}' trimmed automatically: {before:,} -> {after:,} triangles (GTA V limit about {cap:,}).",
        "ja": "[ポリゴン予算] '{ped}' を自動削減しました: {before:,} -> {after:,} 三角形 (GTA V 上限 約 {cap:,})。",
        "pt": "[Orçamento de polígonos] '{ped}' reduzido automaticamente: {before:,} -> {after:,} triângulos (limite do GTA V cerca de {cap:,}).",
    },
    "poly.still_over": {
        "en": "[Poly Budget] WARNING: '{ped}' still has {after:,} triangles after the automatic trim (limit about {cap:,}). The export will cut every mesh once more; if the .ydd still does not fit in 16 MiB the build stops with an error.",
        "ja": "[ポリゴン予算] 警告: 自動削減後も '{ped}' は {after:,} 三角形あります (上限 約 {cap:,})。エクスポート時に全メッシュをさらに削減します。それでも .ydd が 16 MiB に収まらない場合はエラーで停止します。",
        "pt": "[Orçamento de polígonos] AVISO: '{ped}' ainda tem {after:,} triângulos depois do corte automático (limite cerca de {cap:,}). A exportação vai cortar todas as malhas mais uma vez; se o .ydd ainda não couber em 16 MiB, o build para com erro.",
    },
    "poly.too_heavy_error": {
        "en": "Avatar '{ped}' is too heavy for GTA V even after the automatic trim: {file} is {mib:.2f} MiB (the limit is 16 MiB per .ydd). Reduce the polygon count in Unity (hide or remove unused outfits/accessories, or use a lighter version) and export again.",
        "ja": "アバター '{ped}' は自動削減後も GTA V には重すぎます: {file} が {mib:.2f} MiB です (.ydd 1 つの上限は 16 MiB)。Unity でポリゴン数を減らして (使わない衣装・アクセサリーを非表示/削除する、軽量版を使う) 再度エクスポートしてください。",
        "pt": "O avatar '{ped}' é pesado demais para o GTA V mesmo depois do corte automático: {file} tem {mib:.2f} MiB (o limite é 16 MiB por .ydd). Diminua os polígonos no Unity (esconda ou remova roupas/acessórios que não usa, ou use uma versão mais leve) e exporte de novo.",
    },
    "tests.cli_desc": {
        "en": "Automated validation suite for the vrc2gtav project",
        "ja": "vrc2gtav プロジェクトの自動検証テストスイート",
        "pt": "Suíte de testes automatizados do projeto vrc2gtav",
    },
    "animator.cli_desc": {
        "en": "Extract VRChat Animator playable layers, parameters, Modular Avatar merges, and Expressions Menu into a portable JSON manifest",
        "ja": "VRChat の Playable Layers・パラメータ・Modular Avatar 統合・Expressions Menu をポータブルな JSON マニフェストへ抽出します",
        "pt": "Extrai Playable Layers, parâmetros, merges do Modular Avatar e Expressions Menu do VRChat para um manifesto JSON portável",
    },
    "animator.manifest_written": {
        "en": "[Animator] Manifest written for '{avatar}': {layers} layers, {params} parameters, {menus} menu pages, {clips} clips -> {output}",
        "ja": "[Animator] '{avatar}' のマニフェストを出力しました: レイヤー {layers}、パラメータ {params}、メニュー {menus} ページ、クリップ {clips} -> {output}",
        "pt": "[Animator] Manifesto gerado para '{avatar}': {layers} camadas, {params} parâmetros, {menus} páginas de menu, {clips} clipes -> {output}",
    },
    "animator.avatar_not_found": {
        "en": "[Animator] Avatar '{avatar}' was not found in {source}",
        "ja": "[Animator] アバター '{avatar}' が {source} 内に見つかりません",
        "pt": "[Animator] Avatar '{avatar}' não foi encontrado em {source}",
    },
    "animator.source_missing": {
        "en": "[Animator] Source scene or prefab does not exist: {source}",
        "ja": "[Animator] ソースのシーンまたはプレハブが見つかりません: {source}",
        "pt": "[Animator] Cena ou prefab de origem não existe: {source}",
    },
    "animator.bundle_written": {
        "en": "[Animator] Runtime bundle written for '{avatar}': manifest {manifest_kb:.1f} KiB, clips {pack_kb:.1f} KiB, {ycd_clips} YCD/FBX clip(s), {icons} atlas icon(s) -> {output}",
        "ja": "[Animator] '{avatar}' のランタイムバンドルを出力しました: マニフェスト {manifest_kb:.1f} KiB、クリップ {pack_kb:.1f} KiB、YCD/FBX {ycd_clips} 件、アイコン {icons} 件 -> {output}",
        "pt": "[Animator] Pacote de runtime gerado para '{avatar}': manifesto {manifest_kb:.1f} KiB, clipes {pack_kb:.1f} KiB, {ycd_clips} clipe(s) YCD/FBX, {icons} ícone(s) no atlas -> {output}",
    },
    "atlas.unresolved_mesh_materials": {
        "en": "[Atlas] WARNING: active mesh(es) have no resolved materials (possibly scene-embedded); their polygons will fall back to the first atlas tile: {meshes}",
        "ja": "[Atlas] 警告: アクティブなメッシュに解決済みのマテリアルがありません (シーン埋め込みの可能性があります)。ポリゴンは最初のアトラスタイルにフォールバックします: {meshes}",
        "pt": "[Atlas] AVISO: malha(s) ativa(s) sem material resolvido (talvez embutido na cena); seus polígonos cairão no primeiro tile do atlas: {meshes}",
    },
    "atlas.unresolved_mesh_materials_more": {
        "en": ", +{count} more",
        "ja": ", 他 +{count} 件",
        "pt": ", +{count} mais",
    },
}
