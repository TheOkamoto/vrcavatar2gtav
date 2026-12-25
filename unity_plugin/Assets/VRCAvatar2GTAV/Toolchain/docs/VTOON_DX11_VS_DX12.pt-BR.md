# VToon no GTA V Legacy (DX11) e no Enhanced (DX12): como o mesmo shader é aplicado

[English](VTOON_DX11_VS_DX12.md) · **Português (BR)** · [日本語](VTOON_DX11_VS_DX12.ja.md)

Voltar para [VToon (Legacy)](VTOON.pt-BR.md) · [Guia de Implantação e Técnico](DEPLOYMENT_GUIDE.pt-BR.md)

O núcleo de sombreamento no estilo lilToon é **um código só**: `EvaluateLilToonSurface` (degraus do cel, MatCap, rim, reflexo, glitter...) fica em
`scripts/vtoon_asi/vtoon_shaders_hlsl.hpp` e o plugin do Enhanced compila essa mesma fonte (`enhanced/vtoon/vtoon_core_export.cpp`). A emissão animada e o contorno **não** fazem
parte dele: o overlay de cada jogo os acrescenta (`vtoon_emission_anim_hlsl.hpp` e o overlay no Legacy, `vtoon_emission_gen9.hlsli` e `vtoon_deferred.hlsl` no Enhanced).
O que muda é como cada jogo deixa encaixar esse código entre os desenhos do próprio jogo e, por isso, **de onde vêm as entradas**. Esta página descreve os dois encanamentos e o que a
diferença significa para uma mudança de shader. Os fatos vêm da leitura do código (e foram auditados contra ele); os hashes e índices do Enhanced valem para a build 1.0.1158.16 do GTA V Enhanced.

## 1. Os dois plugins lado a lado

| | Legacy (`GTAVVToon.asi`, Direct3D 11) | Enhanced (`VToonTrace.asi`, Direct3D 12) |
| :--- | :--- | :--- |
| Entrada | trampolins em `D3D11CreateDevice*` (`vtoon_detour.hpp`); depois as v-tables COM do device e de cada contexto são alteradas; depois de um `Flush` os seis métodos `Draw*` também ganham detours inline no `d3d11.dll` | espera o `D3D12Core.dll`, chama `D3D12CreateDevice` (o device do adaptador, o mesmo que o jogo usa) e altera as **v-tables compartilhadas** de `ID3D12Device`, `ID3D12GraphicsCommandList` e da biblioteca de pipelines |
| O que é interceptado | device: `CreateBuffer`, `CreatePixelShader`, `CreateDeferredContext(1)`, `GetImmediateContext(1)`; contexto: `PSSetShader`, `Draw`, `DrawIndexed`, `DrawInstanced`, `DrawIndexedInstanced`, os dois desenhos indiretos, `ClearState`, `Flush`, `ExecuteCommandList`; swap chain: `Present` quando o callback de present do ScriptHookV não está registrado. As ligações não são interceptadas: são **lidas de volta na hora do desenho** (`PSGetShaderResources`, `OMGetRenderTargets`) | device: `CreateGraphicsPipelineState`, `CreateRootSignature`, `CreateCommandList`, `CreateRenderTargetView`; lista: `DrawIndexedInstanced`, `DrawInstanced`, `SetPipelineState`, `OMSetRenderTargets`, `IASetVertexBuffers`, `RSSetViewports`, `SetGraphicsRootSignature`, `SetGraphicsRootDescriptorTable`, `SetDescriptorHeaps`, `Reset`; os dois métodos de carga da biblioteca de pipelines |
| Como um shader do jogo é reconhecido | quando o jogo cria um pixel shader, o `D3DReflect` lê os nomes e variáveis dos cbuffers, os recursos ligados e o número de parâmetros de entrada e saída, e o classifica (`PedGbufStandard`, `PedGbufHairCutout`, `PedGbufHairA2C`, `PedForwardAlpha`, `DirectionalLighting`, `LocalLight`...) | uma tabela de **pares de hash (vertex shader, pixel shader)**, mais o stride do vértice e os formatos dos alvos de render do pipeline (`PassFor`, `vtoon_live.hpp`): ped opaco = 5 alvos (quatro `B8G8R8A8` e um `R16G16_FLOAT`), profundidade `D32S8`, sem blend, stride 72 ou 64 e uma malha listada em `VToonTrace.txt`; ped translúcido = 5 alvos com blend `SRC_ALPHA` (`CompatibleAlpha`); o passe de luz do sol (`IsDeferredLightingMatch`) = um par de hashes em um alvo `R16G16B16A16F`, `D32S8`, sem blend; a chave `deferred_pass` do ini escolhe quais dos três pares conhecidos são aceitos (o padrão aceita dois) |
| Como um personagem é reconhecido | o atlas difuso leva uma marca d'água 8x4 no mip 0; um passe de sonda minúsculo na GPU (`vtoon_probe.hpp`) lê a assinatura de cada textura de atlas residente uma vez e guarda o veredito | a mesma marca d'água, lida **dentro do pixel shader** (`VToonCharacterId`, `vtoon_id.hlsli`); o `MainMaterial` descarta o desenho se o atlas não for de um avatar, o `MainMaskOnly` retorna sem escrever (`[earlydepthstencil]` proíbe `discard`) |
| Recursos privados | SRVs/CBVs extras em slots livres (`t19` cópia da cena iluminada, `t20` máscara, `b12` divisão do cabelo...) | o GTA V Enhanced usa **heaps de descritores bindless**: os passes de ped têm uma root signature de três tabelas de descritores e o passe de luz do sol de duas; o plugin copia cada root signature e acrescenta **parâmetros de root em `space3`** (constantes de root passadas por valor, SRVs e um UAV de root endereçados pelo endereço virtual da GPU) e um sampler estático `s0, space3` |
| Trocar um desenho | troca o pixel shader (e muitas vezes o estado de blend) do próprio desenho, ou o refaz em alvos de rascunho | cria **cópias do PSO do jogo** com os pixel shaders do VToon e a root signature estendida. Ped opaco: o desenho do jogo roda primeiro e as cópias o refazem (teste de profundidade EQUAL, sem escrita de profundidade). Ped translúcido: o desenho do jogo é trocado por uma cópia que só escreve o alfa e os outros alvos, depois uma cópia do cabelo (escrita de profundidade ligada, a função de profundidade do jogo) e depois a cópia do VToon (sem escrita de profundidade). Luz do sol: uma cópia com o nosso pixel shader, teste de profundidade e blend desligados |
| Dado por pixel para o passe de luz | um alvo de render extra (`VToonMaskRT`, `R32G32B32A32_FLOAT`) escrito no passe do G-buffer | um **buffer cru de 32 bytes por pixel** escrito por um UAV de root pelo `MainMaskOnly` (`vtoon_mask.hlsl`, `[earlydepthstencil]`), com uma marca de quadro dentro do buffer |
| Threads | um contexto imediato mais contextos adiados | as listas de comandos são gravadas em várias threads e podem migrar de uma para outra: o plugin guarda uma tabela por lista (`vtoon_recorder.hpp`), nunca estado por thread |
| Dados do jogo que um callback de render não pode ler | a thread do ScriptHookV amostra só o **FOV e o near clip** da câmera (para o contorno por distância) e conduz o autotest; o raio da câmera vem da GPU, o flag de interior do stencil e de `globalScalars2.z`, e a hora não é usada | um script do ScriptHookV (`vtoon_scene.hpp`) amostra ângulos da câmera, hora, flag de interior, FOV e near clip em atômicos que o hook de desenho lê (os shaders ainda preferem o vetor frontal da câmera vindo da GPU) |

## 2. O quadro, passe a passe

```
                 Legacy (DX11)                                   Enhanced (DX12)
G-buffer ped     MainPedGBuffer SUBSTITUI o shader do ped:       o desenho do ped do jogo roda primeiro; o plugin o refaz com
                 albedo, normal (+bump), AO natural e            MainMaterial (albedo para as luzes locais, brilho 0)
                 artificial (fórmulas próprias), RT de máscara   e com MainMaskOnly (32 B/pixel no buffer de máscara)
Luz do sol       o passe do jogo roda, depois o overlay          o desenho DirectionalLighting do jogo roda, depois uma cópia do
                 (MainDeferredOverlay) desenha sobre os pixels   PSO dele com o nosso pixel shader e blend DESLIGADO desenha sobre os
                 do personagem                                   pixels do personagem (descarta todos os outros)
Luzes locais     volumes de ponto / spot somam no G-buffer      igual, sobre o albedo que o MainMaterial escreveu
Translúcido      MainForwardAlpha (+ transferência de luz        MainMaterial com VTOON_FORWARD (+ transferência de luz
                 opcional)                                       opcional)
```

### Legacy em resumo
1. O desenho do G-buffer do ped é substituído por um shader do VToon. Ele calcula o albedo, a normal com bump e **os próprios termos de oclusão** a partir da cor de vértice e das
   constantes do jogo (`vertAo * globalScalars...`), e escreve o alvo de máscara com o id do personagem mais a intensidade do brilho (em `.x`), a profundidade e o uv do atlas.
2. Depois da luz direcional do jogo, o overlay lê **o próprio G-buffer** (albedo, normal, AO; o canal de brilho só leva a sombra do sol do jogo em `.w`) e a máscara,
   sombreia com o núcleo compartilhado e escreve o resultado.
3. Cabelo e roupa translúcidos passam por `MainForwardAlpha`; a cena iluminada do vizinho opaco é copiada (`t19`) para a luz poder ser transferida.

### Enhanced em resumo
1. O desenho do ped do jogo acontece como de costume e o plugin o refaz com cópias do pipeline: `MainMaterial` (variante opaca) escreve o albedo que as luzes locais do jogo leem
   (e brilho zero), `MainMaskOnly` guarda o que o overlay precisa (albedo, profundidade, uv do atlas, normal com os mapas de normal aplicados, flags de papel). O molhado é aplicado ao albedo nos dois.
2. O overlay é uma cópia do pipeline `DirectionalLighting` do jogo com o nosso pixel shader. As entradas são o buffer de máscara **mais os canais do G-buffer do próprio jogo**: a sombra do sol em `t14.w`,
   a oclusão em `t15`, o stencil em `t16`, a profundidade em `t17` e os buffers de constantes `b4` (misc) e `b5` (iluminação) desse passe. O que não está na máscara vem de lá.
3. As partes translúcidas usam `MainMaterial` com `VTOON_FORWARD`, lendo `b2`, `b5`, `b6`, `b7` e `b9` do desenho do ped (matrizes, misc, iluminação, constantes do ped, água).

## 3. O que a diferença significa ao mudar um shader

| Entrada do sombreamento | Legacy | Enhanced | Consequência |
| :--- | :--- | :--- | :--- |
| Albedo | G-buffer (o dele) | buffer de máscara | mesmo valor; o **albedo do G-buffer do Enhanced só alimenta as luzes locais** (gravado sem ganho ao ar livre, com ganho em interiores) |
| Normal | G-buffer (o dele, com bump) | buffer de máscara (mapas de normal aplicados no `MainMaskOnly`) | igual |
| AO natural / artificial | calculados no passe do G-buffer; **o artificial é 0 ao ar livre** | os canais do próprio jogo (`t15`) | pede compensação: o fator de porta no termo artificial |
| Máscara de brilho | o mapa de brilho do ped vezes a intensidade, levado na máscara `.x` (a umidade é somada a ela) | zero | o brilho molhado não pode ser portado até existir a máscara original |
| Cor do sol e ambiente | `lighting_globals` em `b3` (ambiente nos índices 43 a 49) e `lighting_locals` em `b11` | `b5` do passe de luz do sol (ambiente nos índices 43 a 49) | mesmas constantes, outros registradores |
| Exposição | `misc_globals` em `b2`, `miscRaw[14].z` (`[13].z` no layout mais antigo) | `b4[14].z` | mesmo valor |
| Sombra do sol | a cascata resolvida pelo jogo no canal de brilho `.w` do G-buffer, suavizada sobre um disco | `t14.w`, suavizada sobre o mesmo disco; **o rosto leva metade dela** (as cascatas do Gen9 são mais nítidas) | a mancha do rosto em volta da boca ao meio-dia |
| Lente da câmera, flag de interior | ScriptHookV (só a lente); interior do stencil e de `globalScalars2.z` | script do ScriptHookV (`vtoon_scene.hpp`); interior do flag do script e do stencil | ver a seção 1 |
| Umidade (chuva, água) | `gDynamicBakesAndWetness.z` (`more_stuff`, `b5`), `pedPadBefore[0]` (`b13`) | `b7[3].z` e `b9[0]` do desenho do ped, achados comparando dois despejos de cbuffer | mesmo significado, outros registradores |
| Luzes locais no passe translúcido | um laço sobre a lista de luzes do forward | nenhuma | em aberto |
| Sombra do sol no passe translúcido | mapa de sombra em cascata amostrado no passe | o `SampleForwardCsmShadow` do Legacy sobre as cascatas do próprio jogo (`vtoon_sunshadow_gen9.hlsli`: quatro cascatas em `t14`, oito amostras, viés pela inclinação), **ligada por padrão** como no Legacy; a chave `translucent_sun_shadow = 0` do ini volta a iluminar o passe com o sol | feito |

Regras práticas:
- **O núcleo de sombreamento é compartilhado**: uma mudança dentro de `EvaluateLilToonSurface` (ou de qualquer `*_hlsl.hpp` que ele inclui) chega aos dois jogos; uma mudança no overlay, no G-buffer, na máscara, na emissão ou no contorno é de um jogo só.
- **Um valor que o Legacy escreve sozinho é um valor que o Enhanced precisa reconstruir** a partir dos canais do jogo: quando um número está errado só no Enhanced, compare as entradas primeiro
  (o `debug_mode` do Legacy mostra os termos de oclusão; o `def_cb_probe` do Enhanced registra médias por material).
- O Enhanced não consegue acrescentar um recurso ao shader sem um **parâmetro de root** (`vtoon_gen9.hpp`): todo buffer privado novo precisa de um slot em `Extend` / `ExtendDeferred` e de uma ligação em `Draw` / `DrawNonIndexed`.
  O teste offline de ligação monta a root signature por `Extend`, então os slots privados entram sozinhos; o `vtoon_link_test.hpp` só muda quando um shader passa a ler um novo recurso **do jogo** (`space0` / `space1`).
  O bloco de constantes `Lighting`, de 16 DWORDs, está cheio: os bits livres ficam em `reservedTwo` (`overlayFlags`) e em campos que um passe não lê.
- Hashes de shader, strides de vértice e formatos de alvo são **específicos de uma build do jogo**. Uma atualização do jogo pode mudar os hashes; o plugin então simplesmente deixa de reconhecer o passe.

## 4. Ferramentas de teste e depuração

| | Legacy | Enhanced |
| :--- | :--- | :--- |
| Recarregar ajustes no jogo | `F10` (`GTAVVToon.ini`) | `F10` (`VToonTrace.ini`, log `VToonTrace_reload.log`) |
| Visões de depuração | `debug_mode` (várias visões, por exemplo o 5 mostra os termos de oclusão), painel `F11` | `view_debug` (marcas da máscara), `def_cb_probe` (médias por material em `VToonTrace.log`), a sonda de cbuffers (`probe-cb`) |
| Fotos automáticas | `vtoon_autotest.hpp` (ScriptHookV) tira as fotos sozinho e salva PNGs | `EnhancedModelSwitch.asi` (`enhanced/asi/enhanced_model_switch.cpp`) troca o modelo, teleporta e aponta a câmera a partir de um ini (`place`, `hour`, `frame`); as fotos são tiradas por scripts externos |
| Verificação offline | `build_test.bat` e `vtoon_compile.cpp` compilam os shaders do Legacy com o DXC e rodam o `vtoon_smoke` no WARP; `scripts/common_tools/test_mod_suite.py` | `build_trace.bat` compila todos os shaders com o DXC e roda o `vtoon_trace_test` no WARP; defina `VTOON_D3D12_DEBUG=1` para rodá-lo com a camada de depuração do D3D12 |
