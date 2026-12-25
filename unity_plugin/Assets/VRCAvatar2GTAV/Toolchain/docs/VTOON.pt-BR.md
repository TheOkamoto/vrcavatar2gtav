# `GTAVVToon.asi` — lilToon no GTA V Legacy

[English](VTOON.md) · **Português (BR)** · [日本語](VTOON.ja.md)

`GTAVVToon.asi` é um plugin Direct3D 11 que redesenha os avatares convertidos com sombreamento toon no estilo lilToon, no lugar da iluminação PBR de peds do GTA V. O conversor lê todos os `.mat` lilToon do avatar e grava os valores em `GTAVVToon.ini` e em alguns mapas PNG em `vtoon_profiles/`. Nada é configurado à mão por avatar: qualquer avatar lilToon ganha o próprio perfil.

Voltar ao [README](../README.pt-BR.md) · [Guia Técnico e de Implantação](DEPLOYMENT_GUIDE.pt-BR.md)

> **Depois de atualizar para a v2.7.7, reconstrua os avatares pelo Unity.** O modelo de sombra agora segue a ordem do próprio lilToon e o perfil de cada material ganhou `shadow_2nd_alpha` (a força da 2ª sombra). Um avatar construído antes continua funcionando (perfil sem a chave vale 1.0 e o log do jogo avisa `GTAVVToon.ini: N slots have no shadow_2nd_alpha`), mas um material cuja 2ª sombra está desligada no Unity mostra uma faixa escura até o avatar ser reconstruído.

Veja também: [VToon no Legacy (DX11) e no Enhanced (DX12)](VTOON_DX11_VS_DX12.pt-BR.md) — como o mesmo shader é aplicado em cada jogo.

---

## 1. Como funciona

1. **Exportação** — [`vtoon_profile_helper.py`](../scripts/common_tools/vtoon_profile_helper.py) lê cada material lilToon (incluindo herança `m_Parent`) e o seu bloco no atlas. Cada feature tem o próprio módulo (`vtoon_<feature>.py` em `scripts/common_tools/`, trecho de shader `vtoon_<feature>_hlsl.hpp` em `scripts/vtoon_asi/`).
2. **Reconhecimento** — o `.ytd` difuso do ped leva uma pequena marca 8×4 no mip 0 com o id do personagem (`1..31`; protagonistas `player_zero=1`, `player_one=2`, `player_two=3`). O ASI lê essa marca e escolhe o perfil `[Char_N]` correspondente.
3. **Passe de G-buffer** — o desenho deferred do ped é trocado por um shader VToon que grava o slot do material e a normal (com o Normal Map 2nd do lilToon) e desliga o passe de pele borrado do GTA.
4. **Passe de overlay** — depois da iluminação do GTA, um passe de tela cheia reilumina os pixels do personagem com o sombreamento do lilToon (sombras, rim, MatCap, reflexo, contorno…). Os desenhos translúcidos `ped_alpha` (pontas de cabelo, óculos) ganham um shader forward equivalente.
5. **Recarga a quente** — `F10` no jogo recarrega o `GTAVVToon.ini` e os PNGs; `F11` mostra ou esconde o painel de depuração.

## 2. Features do lilToon suportadas

| Feature do lilToon | No GTA V | Chaves do INI / arquivos |
| :--- | :--- | :--- |
| Cor e textura principal, Emission estática | Embutida no atlas difuso (estática) | — |
| Emission animada (piscar, rolar / girar; 1ª e 2ª emission) | Fica fora do atlas e é desenhada pelo passe do VToon a partir de uma tira de mapas de emission (até 8 efeitos por personagem): `_EmissionBlink`, `_EmissionMap_ScrollRotate`, `_EmissionBlendMask` | `emis_png`, `emis_anim<n>` (`[Char_N]`), `vtoon_emission_anim.py` |
| Main Color 2nd / 3rd | Embutidas no atlas como no lilToon: decais (recortados uma vez, ângulo, Copy / Flip, primeiro quadro do flipbook), MSDF, máscara de mistura, Normal / Add / Screen / Multiply, modos de alfa; só camadas em UV0, a parte sem iluminação vai como iluminada | `vtoon_main_layers.py` |
| Recorte de alfa / transparente | Limiar de recorte, shader forward `ped_alpha`, cabelo grava profundidade como no Unity, luz herdada da parte opaca vizinha, divisão por triângulo de roupas com partes vazadas; um véu translúcido (camisa transparente, meia-calça) fica opaco, com o que está embaixo assado nos texels conforme o alfa (`blender_sheer_garment_layer.py`) | `cutoff`, `double_sided`, `[Global]` `hair_zwrite`, `hair_unity_alpha`, `alpha_light_transfer`, `alpha_boost` |
| Sombra (1ª / 2ª / 3ª) | Bordas cel Half-Lambert com desfoque, na ordem do próprio lilToon: a 2ª sombra entra pelo seu alfa (`shadow_2nd_alpha`), a cor da borda (`shadow_border_color`, `shadow_border_range`) CLAREIA a beira da sombra em direção à cor iluminada, e a força da sombra só entra na mistura final | `shadow_color`, `shadow_border`, `shadow_blur`, `shadow_2nd_*`, `shadow_3rd_*`, `shadow_border_color`, `shadow_border_range`, `shadow_strength`, `shadow_main_strength`, `shadow_receive`, `shadow_post_ao` |
| Mapa AO de sombra / máscara de força | `_ShadowBorderMask` (com AO shift) e `_ShadowStrengthMask` empacotados por personagem | `shadow_png` |
| Sombra do sol (recebida) | Sombra em cascata do sol do GTA, suavizada num pequeno disco de tela do mesmo personagem para não cortar manchas quadradas no rosto | `shadow_receive`, `[Global]` `shadow_scale` |
| Limites de iluminação | `_LightMinLimit` / `_LightMaxLimit` | `light_min_limit`, `light_max_limit` |
| Rim Light | Rim fresnel com borda, desfoque e mistura com a cor principal | `use_rim`, `rim_color`, `rim_border`, `rim_blur`, `rim_fresnel`, `rim_main_strength` |
| Rim Shade | Borda escurecida | `rim_shade_color`, `rim_shade_border`, `rim_shade_blur`, `rim_shade_fresnel` |
| Backlight | Luz atravessando bordas finas de costas para o sol | `backlight_color`, `backlight_border`, `backlight_blur`, `backlight_directivity`, `backlight_view_strength`, `backlight_main_strength`, `backlight_receive_shadow` |
| MatCap | Textura MatCap com máscara; cada slot de roupa ou acessório usa o seu próprio `_MatCapTex` (um tile do PNG de MatCap), cabelo e pele usam o MatCap do papel. `_MatCapMainStrength` o tinge com a cor principal e `_MatCapLod` desfoca o tile | `use_matcap`, `matcap_color`, `matcap_main_strength`, `matcap_tile`, `matcap_png` |
| MatCap 2nd | Segundo MatCap com modo de mistura, iluminação, máscara de sombra e máscara por pixel | `matcap2nd_*` (`color`, `blend`, `blend_mode`, `enable_lighting`, `shadow_mask`, `main_strength`, `tile`) |
| Reflection / Specular | Smoothness, metallic, reflectance, especular toon, modo de mistura, anisotropia (cabelo) | `reflection_*`, `specular_intensity`, `anisotropy` |
| Máscaras de feature | `_MetallicGlossMap`, `_MatCap2ndBlendMask`, `_ReflectionColorTex`, `_SmoothnessTex` por pixel (metade direita do PNG de LUT) | `lut_png` |
| Normal Map | O `_BumpMap` principal vai no material do `.ydd` | — |
| Normal Map 2nd | Normal de detalhe repetida, com o tiling do `_Bump2ndMap`, `_Bump2ndScale` e `_Bump2ndScaleMask` | `bump2nd_png` |
| Fur | Pelos do lilToon gerados por um geometry shader no passe de G-buffer: `_FurVector` (+ `_FurVectorTex`), comprimento, gravidade, aleatoriedade, `_FurLayerNum`, ruído com o seu tiling, `_FurMask`, `_FurLengthMask`, largura da raiz, AO e rim do pelo; shaders cutout / two-pass usam o passe cutout. Opaco no G-buffer (cortado na metade do alfa), sem toque | `fur_png` |
| Glitter | Glitter de Voronoi do lilToon sobre o UV do material (reescalado para a região do atlas): cor, tiling, tamanho da partícula, contraste, sensibilidade, pós-contraste, ângulo, direção da luz, cor aleatória, força da cor principal, iluminação e máscara de sombra. O brilho para em duas vezes uma superfície branca iluminada, como o brilho HDR cortado no Unity. A textura de cor é aplicada por pixel, então uma máscara que deixa o glitter só numa parte do material (brilho dos olhos numa textura de rosto) o mantém ali. Não suportado: textura de forma, escala aleatória, máscara de face traseira, velocidade da animação, UV1 | `glitter_*` (`color`, `tiling`, `size`, `contrast`, `sensitivity`, `post_contrast`, `angle`, `light_direction`, `random_color`, `main_strength`, `enable_lighting`, `shadow_mask`) |
| Gem | Gem do lilToon aproximada: reflexo do ambiente tingido pela cor da gema, com brilhos nas facetas, só em materiais que têm slot VToon próprio. O fundo refratado não é reproduzido (o GTA V não dá aos passes do VToon uma cópia da tela) | `gem_env_contrast`, `gem_particle_loop`, `gem_chromatic`, `gem_particle_strength` |
| Molhado (chuva, mar, vau) | Os avatares escurecem e brilham como os peds do próprio jogo: a chuva molha todos os pixels, a água molha o que está abaixo da altura molhada acima dos pés, e ao sair da água o avatar seca aos poucos (a quantidade do próprio jogo, cerca de um minuto depois de um nado fundo) abaixo da maior altura molhada; o cabelo conta isso só uma vez | `[Global]` `rain_wetness` |
| Outline | Contorno em espaço de tela na largura do lilToon (metros), mais fino com a distância; casco invertido real opcional no exportador | `outline_color`, `outline_width`, `[Global]` `outline*` |

Um MatCap de rosto (brilho de olho ou de lábio) continua sendo MatCap; só a pele do corpo transforma um MatCap oleoso em especular do sol.

**Ainda não suportado:** camadas Main 2nd/3rd em UV1–3 ou UV de MatCap, Dissolve, Parallax, Distance Fade, AudioLink, Refraction (inclusive o fundo que a Gem refrata) e texturas de cor de sombra (`_ShadowColorTex`, …).

## 3. Slots de material

Cada material recebe um tipo de slot, que escolhe pequenas regras de sombreamento (calor da pele, tratamento de olho e cabelo):

| `slot_type` | Uso | `slot_type` | Uso |
| :--- | :--- | :--- | :--- |
| `0` | Roupa | `5` | Cabelo translúcido (`ped_alpha`) |
| `1` | Pele | `6` | Unhas |
| `2` | Rosto | `7` | Metal |
| `3` | Olhos | `8` | Transparente (vidro, lentes) |
| `4` | Cabelo | | |

Cada personagem tem 16 slots (`S` = 0–15). Os slots 0–8 começam como o slot base de cada tipo; quando dois materiais do mesmo tipo têm ajustes bem diferentes (um botão de latão e uma meia-calça fosca são ambos Metal), o segundo ganha um slot livre 9–15 com os próprios ajustes e mantém o `slot_type`. Materiais com ajustes quase iguais e a mesma textura de MatCap dividem um slot. Um material Metal com MatCap próprio mantém esse MatCap e o rim dele em vez do preset de latão.

## 4. `GTAVVToon.ini`

O arquivo fica ao lado do ASI na pasta do GTA V. O exportador reescreve as seções `[Char_*]` / `[Mat_*]` dos personagens que ele gera e mantém as outras e os seus valores de `[Global]`.

### `[Global]`

| Chave | Padrão | Significado |
| :--- | :--- | :--- |
| `enabled` | `1` | `0` desliga o VToon |
| `daylight_scale` | `0.94` | Força geral da luz do sol e do céu |
| `min_world_lum` / `max_world_lum` | `0.25` / `0.86` | Faixa da luz da cena usada pelo toon (mantém a noite legível e o meio-dia sem estourar) |
| `sun_soft_cap` | `0.96` | Teto suave do sol direto |
| `ambient_boost` | `1.00` | Multiplicador da luz ambiente |
| `shadow_scale` | `0.85` | Força das sombras recebidas |
| `alpha_boost` | `1.00` | Multiplicador de opacidade dos desenhos translúcidos |
| `alpha_light_transfer` | `1` | Partes translúcidas recebem a luz da parte opaca ao lado |
| `hair_zwrite` | `1` | Cabelo translúcido grava profundidade como o lilToon no Unity |
| `hair_unity_alpha` | `1` | Cabelo mistura com o alfa simples, como no Unity |
| `outline` | `1` | Contorno lilToon em espaço de tela |
| `outline_distance` | `1` | `1`: largura do lilToon em metros (mais fina com a distância); `0`: `outline_px` fixo |
| `outline_px` | `1.5` | Largura fixa em 1080p, ou o teto (×2) no modo distância |
| `outline_scale` | `1.0` | Multiplica a largura do lilToon no modo distância |
| `outline_depth` | `0.04` | Degrau de profundidade que conta como borda |
| `rain_wetness` | `1.00` | `0` = a chuva nunca molha os avatares, `1` = tão molhado quanto o jogo deixa o ped (mais escuro e brilhante), até `1.5` |
| `debug_hud` | `0` | Mostra o painel de chaves de teste ao iniciar (`F11` alterna) |
| `debug_mode` | `0` | Visões de depuração para desenvolvimento |

### `[Char_N]`

`name` (modelo do ped), `lut_png` (regiões dos materiais + máscaras de feature), `matcap_png`, `shadow_png`, `bump2nd_png`, `fur_png`, `emis_png` — caminhos relativos à pasta do jogo (`vtoon_profiles\…`). Mapas ausentes são simplesmente ignorados.

### `[Mat_N_S]`

Uma seção por slot de material `S` do personagem `N`, com as chaves da tabela da seção 2 mais `color`, `slot_type`, `cutoff` e `double_sided`. Os valores vêm do `.mat`; edite só para experimentar (`F10` recarrega), porque a próxima exportação sobrescreve.

## 5. Testes e depuração

- **Autoteste** — `scripts/vtoon_asi/vtoon_autotest_run.ps1` inicia o modo história com `GTAVVToon_autotest.ini` (lista de fotos em [`vtoon_autotest_default.ini`](../scripts/vtoon_asi/vtoon_autotest_default.ini)), enquadra cada protagonista (rosto e corpo à noite, no sol e no fim de tarde) e copia os PNGs para `VRCAvatar2GTAV_Work/autotest_results/<timestamp>`.
- **Autoteste do Animator** — `scripts/vtoon_asi/u2r/u2r_animator_autotest_run.ps1` roda o `GTAVAnimator_autotest.ini` (ao lado do `GTAVVToon.asi`) e não congela o ped entre as fotos, então emotes, danças e caminhadas são capturados ao vivo. Chaves por `[ShotN]`: `model` (troca o jogador por qualquer modelo de ped), `npc` (cria um ou mais modelos de ped, separados por vírgula, a 4 m à frente do jogador), `place = x, y, z, heading`, `move = walk | run | sprint | stop`, `follow = 1` (a câmera acompanha o ped), `frame`, `azimuth`, `distance`, `wait_ms`, `hour`, `weather`, `wet_height` (metros) e `log_cb` (despejo do constant buffer). Os PNGs e o `status.txt` vão para a pasta `output_dir` dentro da pasta do jogo.
- **Painel de depuração** — `debug_hud=1` ou `F11` mostra quais chaves do VToon estão ativas.
- **Build** — [`build_vtoon_asi.py`](../scripts/vtoon_asi/build_vtoon_asi.py) compila o ASI; a implantação confere o SHA-256 da cópia na pasta do jogo.
