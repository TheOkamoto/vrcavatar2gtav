# VToon no GTA V Legacy (DX11) e no Enhanced (DX12): como o mesmo shader é aplicado

[English](VTOON_DX11_VS_DX12.md) · **Português (BR)** · [日本語](VTOON_DX11_VS_DX12.ja.md)

Voltar para [VToon (Legacy)](VTOON.pt-BR.md) · [Guia de Implantação e Técnico](DEPLOYMENT_GUIDE.pt-BR.md)

O sombreamento no estilo lilToon é **um código só**: `EvaluateLilToonSurface` (degraus do cel, MatCap, rim, reflexo, glitter, emissão, contorno) fica em
`scripts/vtoon_asi/` e o plugin do Enhanced compila essa mesma fonte (`enhanced/vtoon/vtoon_core_export.cpp`). O que muda é como cada jogo deixa encaixar esse código
entre os desenhos do próprio jogo e, por isso, **de onde vêm as entradas**. Esta página descreve os dois encanamentos e o que a diferença significa para uma mudança de shader.
Os fatos vêm da leitura do código; os hashes e índices do Enhanced valem para a build 1.0.1158.16 do GTA V Enhanced.

## 1. Os dois plugins lado a lado

| | Legacy (`GTAVVToon.asi`, Direct3D 11) | Enhanced (`VToonTrace.asi`, Direct3D 12) |
| :--- | :--- | :--- |
| Entrada | trampolins em `D3D11CreateDevice*` (`vtoon_detour.hpp`); depois as v-tables COM do device e de cada contexto são alteradas | espera o `D3D12Core.dll`, cria um device descartável e altera as **v-tables compartilhadas** de `ID3D12Device`, `ID3D12GraphicsCommandList` e da biblioteca de pipelines |
| O que é interceptado | `CreatePixelShader`, `CreateDeferredContext`, `PSSetShader`, `PSSetShaderResources`, `OMSetRenderTargets`, `Draw`, `DrawIndexed`, `DrawInstanced`, `ExecuteCommandList` | device: `CreateGraphicsPipelineState`, `CreateRootSignature`, `CreateCommandList`, `CreateRenderTargetView`; lista: `DrawIndexedInstanced`, `DrawInstanced`, `SetPipelineState`, `OMSetRenderTargets`, `IASetVertexBuffers`, `RSSetViewports`, `SetGraphicsRootSignature`, `SetGraphicsRootDescriptorTable`, `SetDescriptorHeaps`, `Reset`; os métodos de carga da biblioteca de pipelines |
| Como um shader do jogo é reconhecido | quando o jogo cria um pixel shader, o `D3DReflect` lê seus cbuffers, variáveis locais e texturas e o classifica (`PedGbufStandard`, `PedGbufHairCutout`, `PedGbufHairA2C`, `PedForwardAlpha`, `DirectionalLighting`, `LocalLight`...) | uma tabela de **pares de hash de vertex e pixel shader**, mais o stride do vértice e os formatos dos alvos de render do pipeline (`PassFor` em `vtoon_live.hpp`): ped opaco = 3 alvos `B8G8R8A8` e stride 72 ou 64; ped translúcido = 5 alvos com blend `SRC_ALPHA`; o passe de luz do sol = três hashes de pixel shader conhecidos em um alvo `R16G16B16A16F` |
| Como um personagem é reconhecido | o atlas difuso leva uma marca d'água 8x4 no mip 0; um passe de sonda minúsculo na GPU (`vtoon_probe.hpp`) lê a assinatura de cada textura de atlas residente uma vez e guarda o veredito | a mesma marca d'água, lida **dentro do pixel shader** (`VToonCharacterId` em `vtoon_id.hlsli`); o desenho é refeito e o shader o descarta se o atlas não for de um avatar |
| Recursos privados | SRVs/CBVs extras em slots livres (`t19` cópia da cena iluminada, `t20` máscara, `b12` divisão do cabelo...) | o GTA V Enhanced usa **heaps de descritores bindless e uma root signature de três tabelas de descritores**; o plugin copia cada root signature e acrescenta **parâmetros de root em `space3`** (constantes, SRVs e um UAV de root), endereçados pelo endereço virtual da GPU |
| Trocar um desenho | troca o pixel shader (e muitas vezes o estado de blend) do próprio desenho, ou o refaz em alvos de rascunho | cria **cópias do PSO do jogo** com os pixel shaders do VToon e a root signature estendida (teste de profundidade EQUAL, sem escrita de profundidade) e refaz o desenho com elas depois do desenho do próprio jogo |
| Dado por pixel para o passe de luz | alvo de render extra (`VToonMaskRT`) escrito no passe do G-buffer | um **buffer cru de 32 bytes por pixel** escrito por um UAV de root por um pixel shader com early-depth-stencil (`MainMaskOnly`, `vtoon_mask.hlsl`), com uma marca de quadro dentro do buffer |
| Threads | um contexto imediato mais contextos adiados | as listas de comandos são gravadas em várias threads e podem migrar de uma para outra: o plugin guarda uma tabela por lista (`vtoon_recorder.hpp`), nunca estado por thread |
| Dados do jogo que um callback de render não pode ler | thread do ScriptHookV: ângulo da câmera, hora, interior, FOV, near clip | o mesmo: um script do ScriptHookV (`vtoon_scene.hpp`) os amostra em atômicos que o hook de desenho lê |

## 2. O quadro, passe a passe

```
                 Legacy (DX11)                                   Enhanced (DX12)
G-buffer ped     MainPedGBuffer SUBSTITUI o shader do ped:       o desenho do ped do jogo roda primeiro; o plugin o refaz com
                 albedo, normal (+bump), brilho, AO natural      MainMaterial (albedo para as luzes locais, brilho 0)
                 e artificial (fórmulas próprias), RT de máscara e com MainMaskOnly (32 B/pixel no buffer de máscara)
Luz do sol       o passe do jogo roda, depois o overlay          o desenho DirectionalLighting do jogo roda, depois uma cópia do
                 (MainDeferredOverlay) desenha sobre os pixels   PSO dele com o nosso pixel shader e blend DESLIGADO desenha sobre os
                 do personagem                                   pixels do personagem (descarta todos os outros)
Luzes locais     volumes de ponto / spot somam no G-buffer       igual, sobre o albedo que o MainMaterial escreveu
Translúcido      MainForwardAlpha (+ transferência de luz)       MainMaterial com VTOON_FORWARD (+ transferência de luz)
```

### Legacy em resumo
1. O desenho do G-buffer do ped é substituído por um shader do VToon. Ele calcula o albedo, a normal com bump e **os próprios termos de oclusão** a partir da cor de vértice e das
   constantes do jogo (`vertAo * globalScalars...`), e escreve o alvo de máscara com o id do personagem, a intensidade do brilho e o uv do atlas.
2. Depois da luz direcional do jogo, o overlay lê **o próprio G-buffer** (albedo, normal, brilho, AO) e a máscara, sombreia com o núcleo compartilhado e escreve o resultado.
3. Cabelo e roupa translúcidos passam por `MainForwardAlpha`; a cena iluminada do vizinho opaco é copiada (`t19`) para a luz poder ser transferida.

### Enhanced em resumo
1. O desenho do ped do jogo acontece como de costume e o plugin o refaz com cópias do pipeline: `MainMaterial` (variante opaca) escreve o albedo que as luzes locais do jogo leem
   (e brilho zero), `MainMaskOnly` guarda o que o overlay precisa (albedo, profundidade, uv do atlas, normal com os mapas de normal aplicados, flags de papel). O molhado é aplicado ao albedo nos dois.
2. O overlay é uma cópia do pipeline `DirectionalLighting` do jogo com o nosso pixel shader. As entradas são o buffer de máscara **mais os canais do G-buffer do próprio jogo**: a oclusão em `t15`,
   o stencil em `t16`, a profundidade em `t17` e os buffers de constantes `b4` (misc) e `b5` (iluminação) desse passe. O que não está na máscara vem de lá.
3. As partes translúcidas usam `MainMaterial` com `VTOON_FORWARD`, lendo `b2`, `b5`, `b6`, `b7` e `b9` do desenho do ped (matrizes, misc, iluminação, constantes do ped, água).

## 3. O que a diferença significa ao mudar um shader

| Entrada do sombreamento | Legacy | Enhanced | Consequência |
| :--- | :--- | :--- | :--- |
| Albedo | G-buffer (o dele) | buffer de máscara | mesmo valor; o **albedo do G-buffer do Enhanced só alimenta as luzes locais** |
| Normal | G-buffer (o dele, com bump) | buffer de máscara (mapas de normal aplicados no `MainMaskOnly`) | igual |
| AO natural / artificial | calculados no passe do G-buffer; **o artificial é 0 ao ar livre** | os canais do próprio jogo (`t15`) | pede compensação: o fator de porta no termo artificial |
| Máscara de brilho | do mapa de brilho do ped (e a umidade é somada a ela) | zero | o brilho molhado não pode ser portado até existir a máscara original |
| Cor do sol e ambiente | `b5/b6` dos globais de luz do Legacy | `b5` do passe de luz (índices 43 a 49 para o ambiente) | mesmas constantes, outro registrador |
| Exposição | `misc[14].z` | `b4[14].z` | igual |
| Lente da câmera, hora, flag de interior | thread do ScriptHookV | thread do ScriptHookV (`vtoon_scene.hpp`) | igual |
| Umidade (chuva, água) | `gDynamicBakesAndWetness.z` (cb5), `pedPadBefore[0]` (cb13) | `b7[3].z` e `b9[0]` do desenho do ped, achados comparando dois despejos de cbuffer | mesmo significado, outros registradores |
| Luzes locais no passe translúcido | um laço sobre a lista de luzes do forward | nenhuma | em aberto |
| Sombra do sol no passe translúcido | mapa de sombra em cascata amostrado no passe | constante 1 | em aberto |

Regras práticas:
- **O núcleo é compartilhado**: uma mudança dentro de `EvaluateLilToonSurface` (ou de qualquer `*_hlsl.hpp` que ele inclui) chega aos dois jogos; uma mudança no overlay, no G-buffer ou na máscara é de um jogo só.
- **Um valor que o Legacy escreve sozinho é um valor que o Enhanced precisa reconstruir** a partir dos canais do jogo: quando um número está errado só no Enhanced, compare as entradas primeiro
  (o `debug_mode` do Legacy mostra os termos de oclusão; o `def_cb_probe` do Enhanced registra médias por material).
- O Enhanced não consegue acrescentar um recurso ao shader sem um **parâmetro de root** (`vtoon_gen9.hpp`): todo buffer novo precisa de um slot em `Extend` / `ExtendDeferred`, de uma ligação em `Draw` / `DrawNonIndexed` e de
  uma entrada na root signature do teste offline (`vtoon_link_test.hpp`). O bloco de constantes `Lighting`, de 16 DWORDs, está cheio; os bits livres ficam em `reservedTwo` (`overlayFlags`) e em campos que um passe não lê.
- Hashes de shader, strides de vértice e formatos de alvo são **específicos de uma build do jogo**. Uma atualização do jogo pode mudar os hashes; o plugin então simplesmente deixa de reconhecer o passe.

## 4. Ferramentas de teste e depuração

| | Legacy | Enhanced |
| :--- | :--- | :--- |
| Recarregar ajustes no jogo | `F10` (`GTAVVToon.ini`) | `F10` (`VToonTrace.ini`, log `VToonTrace_reload.log`) |
| Visões de depuração | `debug_mode` (várias visões, por exemplo o 5 mostra os termos de oclusão), painel `F11` | `view_debug` (marcas da máscara), `def_cb_probe` (médias por material em `VToonTrace.log`), a sonda de cbuffers (`probe-cb`) |
| Fotos automáticas | `vtoon_autotest.hpp` (ScriptHookV), cenas de um ini | cenas do `EnhancedModelSwitch.asi` (`place`, `hour`, `frame`), conduzidas por um ini do mesmo tipo |
| Verificação offline | nenhuma | `build_trace.bat` compila todos os shaders com o DXC e roda a camada de depuração do D3D12 no WARP (`build_three.bat`) |
