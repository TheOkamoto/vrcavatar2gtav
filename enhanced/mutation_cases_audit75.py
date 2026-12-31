"""The mutation cases of the blood and wounds of the game's ped shader on the avatar (audit 74/75, 31/12/2026).

Same fields and order as `mutation_cases.py` (english, portuguese, path, old, new, critical); `mutation_cases.py` appends them after the ones of `mutation_cases_audit30.py`."""

DAMAGE = 'enhanced/vtoon/vtoon_damage_gen9.hlsli'
LIVE = 'enhanced/vtoon/vtoon_live.hpp'

ROWS = [
    (
        'the damage block ignores the weight of the ped: a ped without wounds is painted wherever its mesh has a damage zone',
        'o bloco de dano ignora o peso do ped: um ped sem ferimento é pintado onde a malha tem zona de dano',
        DAMAGE,
        '(config.x * damageUv.z) == 0.0f',
        'damageUv.z == 0.0f',
        True,
    ),
    (
        'the blood colour is mixed in by the bruise channel of the damage texture instead of the blood channel',
        'a cor do sangue é misturada pelo canal do hematoma da textura de dano em vez do canal do sangue',
        DAMAGE,
        'bloodConfig.rgb * damage.r',
        'bloodConfig.rgb * damage.g',
        True,
    ),
    (
        'the wound relief runs on clean cloth too (two taps of the damage texture per pixel for nothing)',
        'o relevo do ferimento roda também em roupa limpa (duas leituras da textura de dano por pixel à toa)',
        DAMAGE,
        '(skin || damage.b < 1.0f)',
        '(true)',
        False,
    ),
    (
        'the overlay mask does not put the blood in its colour: the overlay lights the avatar from the atlas alone',
        'a máscara do overlay não põe o sangue na sua cor: o overlay ilumina o avatar só pelo atlas',
        'enhanced/vtoon/vtoon_mask.hlsl',
        'VToonPedDamage(damageUv, tangent, bitangent, skin || face, base, n);',
        '(void)0;',
        True,
    ),
    (
        'the replay does not put the blood in the colour it writes to the G-buffer',
        'o replay não põe o sangue na cor que grava no G-buffer',
        'enhanced/vtoon/vtoon_material.hlsl',
        'VToonPedDamage(damageUv, tangent, bitangent, abs(m.flagsMisc.x - 1.0) < 0.5 || abs(m.flagsMisc.x - 2.0) < 0.5, base, n);',
        '(void)0;',
        True,
    ),
    (
        'the relief of the wound is computed on a degenerate tangent frame without a check: a NaN normal goes to the mask',
        'o relevo do ferimento é calculado num referencial de tangente degenerado sem checagem: uma normal NaN vai para a máscara',
        DAMAGE,
        'if (isfinite(bentSquared) && bentSquared > 1e-12f) normal = bent * rsqrt(bentSquared);',
        'normal = bent * rsqrt(bentSquared);',
        True,
    ),
    (
        'the wounds variant is made for every ped pipeline with TEXCOORD7, the cutscene pair (no t8 in its root signature) included',
        'a variante com ferimentos é feita para todo pipeline de ped com TEXCOORD7, inclusive o par de cutscene (sem t8 na assinatura raiz)',
        LIVE,
        'HasDamageInput(entry.inputs) &&\n                               p.vertexKey == 0x65358D10FECB8982ull && p.pixelKey == 0x8569A4BA5A0C9DEEull;',
        'HasDamageInput(entry.inputs);',
        True,
    ),
    (
        'a refused wounds mask goes straight to no mask after two refusals in a row (the plain mask is never tried)',
        'uma máscara com ferimentos recusada vai direto a nenhuma máscara depois de duas recusas seguidas (a simples nunca é tentada)',
        'enhanced/vtoon/vtoon_mask_pipeline.hpp',
        'const bool tbn = wounds || replacement == g_parityTbn;',
        'const bool tbn = replacement == g_parityTbn;',
        True,
    ),
    (
        'the replay that carries the blood is no longer counted in the log (wounds=0 whatever happens)',
        'o replay que leva o sangue deixa de ser contado no log (wounds=0 aconteça o que acontecer)',
        LIVE,
        'if (copy.PS.pShaderBytecode == g_parityTbnDamage) woundPipelines.fetch_add(1, std::memory_order_relaxed);',
        '(void)0;',
        False,
    ),
    (
        'the damage input is looked for on another register than the game\'s vertex shader writes it',
        'a entrada de dano é procurada em outro registro que não o que o vertex shader do jogo escreve',
        'enhanced/vtoon/vtoon_bump_gen9.hpp',
        '"TEXCOORD7@7/"',
        '"TEXCOORD7@6/"',
        True,
    ),
    (
        'the ped constants of the mask pass are declared with 16 vectors: the damage weight (index 16) is read outside the buffer',
        'as constantes do ped do passe da máscara são declaradas com 16 vetores: o peso do dano (índice 16) é lido fora do buffer',
        'enhanced/vtoon/vtoon_wet_gen9.hlsli',
        'g9PedWater[18]',
        'g9PedWater[16]',
        True,
    ),
]
