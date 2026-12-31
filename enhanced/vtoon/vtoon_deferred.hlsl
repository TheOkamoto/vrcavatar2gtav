#include "vtoon_id.hlsli"
#include "vtoon_mask_layout.hlsli"
#include "vtoon_camera_gen9.hlsli"
#include "vtoon_gbuffer_gen9.hlsli"
#include "vtoon_emission_gen9.hlsli"
// Generic DX12 VToon deferred directional overlay (matches Legacy MainDeferredOverlay).
// Zero hardcoded avatar, material, slot, or scene IDs.
#include "vtoon_underwater_gen9.hlsli"
ByteAddressBuffer panels : register(t0, space3);
cbuffer Scene : register(b0, space3) {
    float3 viewBack; float outdoor;
    float3 viewRight; float hour;
    uint projectionBits; float alphaBoost; uint unityHair; uint layer;  // projectionBits: float bits of 1 / tan(fov / 2), carried in the allowUntagged field
    float deferredGain; uint cameraDepthBits; uint maskDims; uint overlayFlags;  // cameraDepthBits: metres under water as float bits
};
ByteAddressBuffer opaqueMask : register(t3, space3);
SamplerState atlasSampler : register(s0, space3);
Texture2D<float4> unusedMatcap : register(t1, space3);

// Confirmed on GTA5_Enhanced.exe 1.0.1158.16 via def_cb_probe1 inside DirectionalLighting (827A3A77CD287E5B):
// DirectionalLighting binds misc_globals at b4 (NOT b5!) and lighting_globals at b5 (NOT b6!).
// b4[14].z = globalScalars3.z (exposure), b4[15] = screen size. The pass does not read b4[12]/[13].
// b5[00] = -sunDir, b5[01] = HDR sun/moon RGB, b5[43..49] = ambient.
cbuffer Gen9MiscGlobals : register(b4, space0) {
    float4 g9Misc[16];
};
cbuffer Gen9LightingGlobals : register(b5, space0) {
    float4 g9DirLight;
    float4 g9DirColour;
    float4 g9PadMid[41];
    float4 g9NatAmb0;
    float4 g9NatAmb1;
    float4 g9IntAmb0;
    float4 g9IntAmb1;
    float4 g9ExtAmb0;
    float4 g9ExtAmb1;
    float4 g9DirAmbColour;
};
#ifdef DEF_CB_PROBE
RWByteAddressBuffer defCbOut : register(u0, space3);
void DefCbStore4(uint baseByte, uint vecIdx, float4 val) {
    defCbOut.Store4(baseByte + vecIdx * 16u, asuint(val));
}
#endif

float4 Texel(uint i) {
    uint v = panels.Load(i * 4u);
    return float4(uint4(v, v >> 8, v >> 16, v >> 24) & 255u) / 255.0;
}
float4 Panel(uint startIndex, uint stride, int2 size, float2 uv) {
    float2 p = saturate(uv) * size - 0.5;
    int2 a = int2(floor(p));
    int2 b = clamp(a + 1, 0, size - 1);
    a = max(a, 0);
    float2 t = frac(p);
    uint lo = startIndex + a.y * stride;
    uint hi = startIndex + b.y * stride;
    return lerp(lerp(Texel(lo + a.x), Texel(lo + b.x), t.x), lerp(Texel(hi + a.x), Texel(hi + b.x), t.x), t.y);
}
static uint vtoonActivePanelBase = 0u;
#include "vtoon_packed_matcap.hlsli"
#include "vtoon_buffer_core.hlsli"
#include "vtoon_profile_data.hlsli"

// DirectionalLighting (827A3A77CD287E5B and DEDC7E2F4BF9F163) reads the resolved sun shadow from t14.w.
Texture2D<float4> g9Spec : register(t14, space0);
Texture2D<float4> g9Aux : register(t15, space0);   // .x = natural occlusion, sqrt(AO / 2)
Texture2D<uint2> g9Stencil : register(t16, space0); // .y = stencil
Texture2D<float4> g9Depth : register(t17, space0); // the scene depth DirectionalLighting itself reads
bool MaskSameChar(int2 at, uint maskWidth, uint tag, uint bank) {
    uint meta = opaqueMask.Load(MaskEntryOffset(at, maskWidth) + 8u);
    return (meta & 0xFFFFu) == tag && ((meta >> 16) & 0xFFu) == bank;
}
#define VTOON_CSM_SHADOW(at) g9Spec.Load(int3(at, 0)).w
#define VTOON_CSM_SAME(at, width, tag, bank) MaskSameChar(at, width, tag, bank)
#include "vtoon_csm_gen9.hlsli"

#ifdef VTOON_NATIVE_RAY
// The variant for the two native sun lighting shaders whose inputs are known (827A3A77CD287E5B by day, DEDC7E2F4BF9F163 by night): both
// receive TEXCOORD0 and TEXCOORD1 as float4 on registers 1 and 2 and light with TEXCOORD1.xyz / w (normalised, inverted), the camera-to-pixel
// ray of the game's own frame, exactly what the Legacy reads (vtoon_overlay_hlsl.hpp: rayDir). Declaring both float4 keeps the registers
// where the native vertex shader writes them (a pixel shader with other registers is refused at pipeline creation).
float4 MainDeferredOverlay(float4 pos : SV_Position, float4 screenIn : TEXCOORD0, float4 rayIn : TEXCOORD1) : SV_Target0 {
#else
float4 MainDeferredOverlay(float4 pos : SV_Position) : SV_Target0 {
#endif
    const uint maskW = maskDims & 0xFFFFu;
    const uint maskH = (maskDims >> 16) & 0xFFFFu;
    if (maskW == 0u || maskH == 0u) discard;
    const uint frameTag = MaskTagOf(opaqueMask.Load(kMaskCurrentFrame));

    int2 px = int2(pos.xy);
    if (px.x < 0 || px.y < 0 || px.x >= int(maskW) || px.y >= int(maskH)) discard;

    uint baseOff = MaskEntryOffset(px, maskW);
    uint4 m0 = opaqueMask.Load4(baseOff);
    uint actualTag = m0.z & 0xFFFFu;
    const bool tagDebug = ((overlayFlags >> 16) & 1u) != 0u;
    // view_debug=1: cyan corner = the overlay ran in this frame; magenta = a character pixel that was not
    // written this frame but was in one of the last three.
    // misc_globals[15].y is the screen height DirectionalLighting uses (the mask and depth can be larger)
    if (tagDebug && px.x < 48 && px.y >= int(g9Misc[15].y) - 48) return float4(0.0, 8.0, 8.0, 1.0);
    if (tagDebug && actualTag != frameTag && actualTag != 0u) {
        const uint frameNow = opaqueMask.Load(kMaskCurrentFrame);
        if (actualTag == MaskTagOf(frameNow - 1u) || actualTag == MaskTagOf(frameNow - 2u) ||
            actualTag == MaskTagOf(frameNow - 3u))
            return float4(8.0, 0.0, 8.0, 1.0);
    }
#ifdef DEF_CB_PROBE
    const uint diagBase = 6u * 4096u;
    bool isProbeCenter = (px.x == int(maskW / 2u) && px.y == int(maskH / 2u)) ||
                         (px.x == int(maskW / 2u) && px.y == int(maskH * 3u / 4u));
    if (actualTag != frameTag) {
        if (isProbeCenter) {
            if (actualTag == 0u) {
                defCbOut.InterlockedAdd(diagBase + 64u, 1u);
            } else {
                uint prevMiss = 0u;
                defCbOut.InterlockedAdd(diagBase + 72u, 1u, prevMiss);
                if (prevMiss == 0u) {
                    defCbOut.Store4(diagBase + 8u, uint4(actualTag, frameTag, uint(px.x), uint(px.y)));
                    defCbOut.Store4(diagBase + 24u, uint4(asuint(hour), m0.x, m0.y, asuint(g9Misc[14].z)));
                } else if (prevMiss == 10u) {
                    defCbOut.Store4(diagBase + 40u, uint4(actualTag, frameTag, uint(px.x), uint(px.y)));
                    defCbOut.Store(diagBase + 56u, asuint(hour));
                }
            }
        }
        discard;
    }
    if (isProbeCenter) defCbOut.InterlockedAdd(diagBase + 68u, 1u);
#else
    if (actualTag != frameTag) discard;
#endif
    float pxDepth = asfloat(m0.y);
    if (pxDepth <= 0.0) {
#ifdef DEF_CB_PROBE
        defCbOut.InterlockedAdd(diagBase + 76u, 1u);
#endif
        discard;
    }

    // view_debug=1: green = the scene depth is behind the mask's, which means t17 is not the depth we think.
    if (tagDebug && g9Depth.Load(int3(px, 0)).x < pxDepth * 0.999) return float4(0.0, 8.0, 0.0, 1.0);
    if (MaskHidden(g9Depth.Load(int3(px, 0)).x, pxDepth)) {
        if (tagDebug) return float4(8.0, 8.0, 0.0, 1.0); // view_debug=1: yellow = covered by something else
        discard;
    }

    uint4 m1 = opaqueMask.Load4(baseOff + 16u);
    float2 uv = float2(asfloat(m1.x), asfloat(m1.y));
    // Compute atlas UV derivatives safely before any further branches; clamp across region seams.
    float4 atlasUvDeriv = float4(ddx(uv), ddy(uv));
    float maxD = max(max(abs(atlasUvDeriv.x), abs(atlasUvDeriv.y)), max(abs(atlasUvDeriv.z), abs(atlasUvDeriv.w)));
    if (maxD > 0.02 || !isfinite(maxD)) atlasUvDeriv = float4(0.0, 0.0, 0.0, 0.0);

    float3 base = float3(float(m0.x & 0xFFu), float((m0.x >> 8) & 0xFFu), float((m0.x >> 16) & 0xFFu)) / 255.0;
    float3 linearAlbedo = max(base * base, 0.0);
    uint slotIdx = min((m0.x >> 24) & 0xFFu, 15u);
    uint charBank = (m0.z >> 16) & 0xFFu;
    bool isHair = ((m0.z >> 24) & 1u) != 0u;
    bool isCloth = ((m0.z >> 25) & 1u) != 0u;
    bool isSkin = ((m0.z >> 26) & 1u) != 0u;
    bool isFace = ((m0.z >> 27) & 1u) != 0u;

    float3 camBack = viewBack;
    float3 camRight = viewRight;
    VToonCameraFromGpu(g9Misc[4].xyz, true, camBack, camRight);
    // The view ray of THIS pixel, like the Legacy (vtoon_overlay_hlsl.hpp: rayDir from the pixel, camRight = cross(rayDir, Z)). One axis for the
    // whole screen put the angle between the normal and the view off by the angle of the pixel from the axis (3 to 7 degrees at the eyes at 70 cm),
    // which the narrow MatCap highlight of the face turned into 3 to 4 times too much light on the outer ends of the lashes.
    // Two sources: the ray the game's own lighting shader gets (the variant above), or the one rebuilt from SV_Position and the projection
    // of the rendered camera (the pipelines whose native inputs are not known yet; it assumes a centred full viewport and no camera roll).
    const float cameraProjection = asfloat(projectionBits);
    float3 chosenRay = -normalize(camBack);
    bool haveRay = false;
    if (cameraProjection > 0.0 && g9Misc[15].y > 0.0) {
        const float3 axisForward = -normalize(camBack);
        const float3 axisUp = cross(camRight, axisForward);
        const float2 rayOffset = (pos.xy - 0.5 * g9Misc[15].xy) * (2.0 / (g9Misc[15].y * cameraProjection));
        const float3 rebuiltDirection = axisForward + camRight * rayOffset.x - axisUp * rayOffset.y;
        const float rebuiltLengthSquared = dot(rebuiltDirection, rebuiltDirection);  // a degenerate camera or viewport must not become "a ray"
        if (all(isfinite(rebuiltDirection)) && isfinite(rebuiltLengthSquared) && rebuiltLengthSquared > 1e-8) {
            chosenRay = normalize(rebuiltDirection);
            haveRay = true;
        }
    }
    const float3 rebuiltRay = chosenRay;  // kept for probe 14: the game's own ray, when valid, replaces it below
    const bool haveRebuilt = haveRay;
    float3 nativeUnit = chosenRay;
    bool haveNative = false;
#ifdef VTOON_NATIVE_RAY
    if (isfinite(rayIn.w) && abs(rayIn.w) > 1e-6) {  // w is checked before the division: 0 or NaN there would give values the checks below must not need
        const float3 nativeRay = rayIn.xyz / rayIn.w;
        const float nativeLengthSquared = dot(nativeRay, nativeRay);  // finite components that are very large overflow here: no ray, not a broken one
        if (all(isfinite(nativeRay)) && isfinite(nativeLengthSquared) && nativeLengthSquared > 1e-8) {
            nativeUnit = normalize(nativeRay);
            haveNative = true;
            chosenRay = nativeUnit;
            haveRay = true;
        }
    }
#endif
    if (haveRay) {
        camBack = -chosenRay;
        if (abs(chosenRay.z) < 0.999) camRight = normalize(cross(chosenRay, float3(0.0, 0.0, 1.0)));
    }
    float3 n = float3(f16tof32(m1.z & 0xFFFFu), f16tof32(m1.z >> 16), f16tof32(m1.w & 0xFFFFu));
    float nLenSq = dot(n, n);
    n = (nLenSq > 1e-6 && isfinite(nLenSq)) ? (n * rsqrt(nLenSq)) : normalize(camBack);
    float3 view = normalize(camBack);
    if (dot(n, view) < 0.0) n = -n;
    const float worldNormalZ = n.z;  // the pixel's own height, before the hair tweak: the flat-light occlusion correction compares against it
    if (isHair) n = normalize(float3(n.xy, lerp(n.z, max(n.z, 0.20), 0.80)));
    if (dot(n, view) < 0.0) n = -n;
    float3 up = normalize(cross(view, camRight));

    const uint kVToonPanelBankPixels = 1536u * 512u + 2048u * 2048u + 1024u * 512u;
    const uint panelBase = charBank * kVToonPanelBankPixels;
    vtoonActivePanelBase = panelBase;

    VToonMaterialData matSlot = ProfileForBank(charBank, slotIdx);
    float4 mask = Panel(panelBase, 1536u, int2(512, 512), uv);
    float4 feature = Panel(panelBase + 512u, 1536u, int2(512, 512), uv);
    float4 glitter = Panel(panelBase + 1024u, 1536u, int2(512, 512), uv);
    ApplyVToonFeatureMask(matSlot, feature, glitter);
    float4 shadow = Panel(panelBase + 1536u * 512u, 2048u, int2(2048, 2048), uv);

    // Keep Legacy MainDeferredOverlay cloth reflection/specular intact (no artificial 0.80/0.75/0.80 dimming).

    // Screen-space lilToon outline (matches Legacy MainDeferredOverlay depth-step test).
    bool outlineOn = (overlayFlags & 1u) != 0u;
    float outlinePx = float((overlayFlags >> 1) & 0x3Fu) * 0.1;
    float outlineDepth = float((overlayFlags >> 7) & 0x1FFu) * 0.005;
    // Camera lens (bits 17..31, the value bits of a half): with it the width is lilToon's, _OutlineWidth in cm at this pixel's
    // distance (reversed-Z depth = near / view depth), so it thins far away and fades out below one pixel; 0 = use outline_px.
    float outlineLens = f16tof32((overlayFlags >> 17) & 0x7FFFu);
    bool onOutline = false;
    float outlineCover = 0.0;
    if (outlineOn && matSlot.outlineColor.w > 0.0001 && outlinePx > 0.05) {
        float heightScale = g9Misc[15].y / 1080.0;
        float widthPx = (outlineLens > 0.0)
            ? matSlot.outlineColor.w * 0.01 * outlineLens * g9Misc[15].y * pxDepth
            : outlinePx * clamp(matSlot.outlineColor.w / 0.05, 0.5, 1.5) * heightScale;
        outlineCover = saturate(widthPx);
        float tapPx = clamp(round(widthPx), 1.0, max(1.0, round(outlinePx * 2.0 * heightScale)));
        float farLimit = pxDepth / (1.0 + max(outlineDepth, 0.005));
        const float2 tapDirs[8] = {
            float2(1.0, 0.0), float2(-1.0, 0.0), float2(0.0, 1.0), float2(0.0, -1.0),
            float2(0.7071, 0.7071), float2(-0.7071, 0.7071), float2(0.7071, -0.7071), float2(-0.7071, -0.7071)
        };
        [unroll] for (int tapIdx = 0; tapIdx < 8; ++tapIdx) {
            // the mask is allocated for 4K: a tap past the real screen would read the scene depth as 0 (background) and draw a line along the edge
            int2 tapAt = clamp(px + int2(round(tapDirs[tapIdx] * tapPx)), int2(0, 0), min(int2(int(maskW) - 1, int(maskH) - 1), int2(g9Misc[15].xy) - 1));
            // like the Legacy with a valid scene depth: the neighbour's own depth, so something drawn in front of the character
            // (a pillar, a prop) is not mistaken for background and gets no line; the background is far (reversed depth near 0)
            float tapDepth = g9Depth.Load(int3(tapAt, 0)).x;
            onOutline = onOutline || (tapDepth < farLimit);
        }
        onOutline = onOutline && (outlineCover > 0.02);
    }

    // EXACT Legacy MainDeferredOverlay lighting: pass REAL physical ambient + sun straight
    // into EvaluateLilToonSurface (ZERO fake ambHue/sunRatio/dayWeight/hdrOutScale/roleCeil!).
    float3 key;
    float3 sunRgb;
    float3 ambRgb;
    float direct;
    // flat_light (ini, 0..1, default 1): 1 lights the ambient and the occlusion from one direction per view like lilToon, 0 from each pixel's
    // normal like the game. It rides in bits 8..15 of unityHair.
    const float flatLight = float((unityHair >> 8) & 255u) * (1.0 / 255.0);
    const uint overlayProbe = (unityHair >> 24) & 31u;  // overlay_probe (ini, F10), bits 24..28 of unityHair; 0 = the normal shading
    float3 lightNormal = normalize(lerp(n, normalize(float3(view.xy, length(view.xy) * 0.5 + 1e-4)), flatLight) + float3(0.0, 0.0, 1e-4));
    bool hasRealG9Light = (dot(g9DirLight.xyz, g9DirLight.xyz) > 1e-4) &&
                          (dot(g9NatAmb1.xyz, float3(1.0, 1.0, 1.0)) > 1e-6 ||
                           dot(g9IntAmb1.xyz, float3(1.0, 1.0, 1.0)) > 1e-6 ||
                           dot(g9ExtAmb1.xyz, float3(1.0, 1.0, 1.0)) > 1e-6);

    float natScaleDbg = 0.0;
    float portalFlagDbg = 0.0;
    float isIndoorsDbg = 0.0;
    float sunGateDbg = 0.0;
    float sunGainDbg = 0.0;
    if (hasRealG9Light) {
        float natScale = VToonNaturalAo(g9Aux.Load(int3(px, 0)).x);
        {
            // the G-buffer occlusion carries the hemisphere term of the pixel's own normal, which carves noses and mouths; with the flat
            // light it is swapped for the flat normal's (Legacy: natFlat, from the 0.65/0.35 hemisphere of the forward pass)
            const float hemiPixel = saturate((worldNormalZ * 0.5 + 0.5) * 0.65 + 0.35);
            const float hemiFlat = saturate((lightNormal.z * 0.5 + 0.5) * 0.65 + 0.35);
            natScale = lerp(natScale, saturate(natScale * hemiFlat / max(hemiPixel, 0.2)), flatLight);
        }
        if (overlayProbe == 16u) natScale = 1.0;  // probe 16: natScale = 1 -> no natural occlusion, and the sun gate (sunGate) opens fully too
        const uint pixelStencil = g9Stencil.Load(int3(px, 0)).y;
        float isIndoors = VToonIndoors(pixelStencil, outdoor);
        natScaleDbg = natScale;
        portalFlagDbg = (pixelStencil & 8u) != 0u ? 1.0 : 0.0;
        isIndoorsDbg = isIndoors;
        direct = 1.0 - isIndoors;
        key = normalize(-g9DirLight.xyz);

        // Legacy: one light colour per avatar (flat_light = 1); the ambient follows the flat light normal, not each pixel's
        float ambFactor = max(0.0, lightNormal.z + g9NatAmb0.w) * g9NatAmb1.w;
        float3 natBase = g9NatAmb0.xyz * ambFactor + g9NatAmb1.xyz;
        float3 intAmb = g9IntAmb0.xyz * ambFactor + g9IntAmb1.xyz;
        float3 extAmb = g9ExtAmb0.xyz * ambFactor + g9ExtAmb1.xyz;
        float3 dirAxis = float3(g9IntAmb1.w, g9ExtAmb0.w, g9ExtAmb1.w);
        float3 skyAmb = g9DirAmbColour.xyz * saturate(dot(dirAxis, lightNormal)) + natBase;
        // Match Legacy combinedAmbient indoors using native outdoor flag (0 indoors, 1 outdoors/patio),
        // leaving outdoor day (09h/13h/18h), night (22h), and family_1_int patio (22h) 100% unchanged.
        // Remove natScale^2 crush (sunset/shade dipped too dark) and add gentle physically-based
        // outdoor sun-to-sky bounce so backlit golden hour (18h) stays balanced with the bright sky
        // while keeping night (22h) and interiors unchanged.
        // Interior: Legacy squares the natural occlusion (naturalAo = natTmp^2). Outdoors it is ~1 and the square changes
        // nothing; in a closed corridor it cuts the blue sky term that made the avatar cold and bright.
        float natAoSky = lerp(natScale, natScale * natScale, isIndoors);
        // Interior: Legacy scales the artificial ambient by the G-buffer artificial occlusion squared (t15.y, same
        // encoding as the natural one); without it every interior pixel got the full intAmb and the avatar glowed.
        float artOcc = VToonNaturalAo(g9Aux.Load(int3(px, 0)).y);
        {
            // the artificial occlusion is scaled by the normal's height plus 0.3 in the G-buffer pass; same swap
            const float artPixel = saturate(worldNormalZ * 0.5 + 0.5) + 0.3;
            const float artFlat = saturate(artOcc * (saturate(lightNormal.z * 0.5 + 0.5) + 0.3) / artPixel);
            artOcc = lerp(artOcc, artFlat, flatLight);
        }
        // Legacy writes its own artificial AO: vertAo * ... * max(saturate(indoorFlag + dirAmbientColour.w), 0.25). Outdoors the
        // artificial (street lamp) ambient is cut to a quarter unless the directional ambient says otherwise; without it the
        // night face took the full lamp colour (R 116 against 87 in Legacy, B 115 against 133) and the 18h face was too dark.
        // the gate takes the player's own interior flag (the Legacy's globalScalars2.z, here from the script), not the pixel stencil
        artOcc *= max(saturate((1.0 - saturate(outdoor)) + g9DirAmbColour.w), 0.25);
        // Legacy: artificial ambient (exterior or interior) times the artificial occlusion squared; a fixed 0.45 of the
        // exterior term made night skin warm and bright (street-lamp colour) where Legacy is cold moonlight.
        float3 artAmb = lerp(extAmb, intAmb, isIndoors) * (artOcc * artOcc);
        ambRgb = max(skyAmb * natAoSky + artAmb, 0.001);

        // Exact Legacy MainDeferredOverlay sun scale (1.00x instead of crushed 0.14x!):
        // EvaluateLilToonSurface already applies sunCompress = 1 / (1 + sunRatio * 0.08/sunSoftCap),
        // so 1.00x restores Legacy sunlight contrast, ApplyLilReflection specular, and ApplyLilBacklight.
        float sunGate = direct * saturate(natScale * 3.0);
        float sunGain = (deferredGain > 0.01 && deferredGain <= 4.0) ? deferredGain : 1.0;
        sunGateDbg = sunGate;
        sunGainDbg = sunGain;
        sunRgb = max(g9DirColour.xyz, 0.0) * (sunGate * sunGain);
    } else {
        float phase = (hour - 12.0) * (3.14159265 / 12.0);
        float daylight = saturate(cos(phase) * 2.0);
        direct = daylight * outdoor;
        float3 sky = normalize(float3(-sin(phase), -0.40, max(cos(phase), 0.1)));
        float3 fill = normalize(view + float3(0.01, 0.01, 0.85));
        key = normalize(lerp(fill, sky, direct * 0.86));
        sunRgb = lerp(0.004, 3.20, direct).xxx;
        ambRgb = lerp(0.012, 2.20, direct).xxx;
    }

    if (onOutline) {
        linearAlbedo = lerp(linearAlbedo * matSlot.colorTint.rgb, matSlot.outlineColor.rgb, outlineCover);
        matSlot.colorTint.rgb = float3(1.0, 1.0, 1.0);
        matSlot.tuningC *= (1.0 - outlineCover);
        mask.a *= (1.0 - outlineCover);
        shadow = lerp(shadow, float4(1.0, 1.0, 1.0, 1.0), outlineCover);
    }

    // the height is the mask's own, not the screen's: the mask is allocated for 4K and a tap past its last row is a read outside the buffer
    float csmShadow = SoftVToonCsm(px, int2(maskW, maskH), frameTag, charBank);
    // The Gen9 cascades resolve the sun shadow sharper than the Legacy's, so the nose and the bangs print a soft grey patch around the mouth
    // at noon that the Legacy does not show (luminance of the patch against the cheek above it: 0.92 here, 0.955 in the Legacy, 0.98
    // without the sun shadow). A wider blur does not change it (the shadow is larger than the disk). Half of the sun shadow on the face
    // gives 0.965; the body keeps all of it.
    if (isFace) csmShadow = lerp(1.0, csmShadow, 0.5);
    // The hair prints the same patches (the leaf shadows turned the bangs and the side hair 12-17% darker than the Legacy at 13h): a weight of
    // 0.65 leaves it at -5% at 13h and +6% at 18h (0.5 gave 0% and +10%, 1.0 gave -14% and -8%).
    if (isHair) csmShadow = lerp(1.0, csmShadow, 0.65);
    if (overlayProbe == 15u) csmShadow = 1.0;  // probe 15: no sun shadow on the pixel
    float4 charLight0 = VToonLighting0(charBank);
    float4 charLight1 = VToonLighting1(charBank);
    // overlay probes 5..7 (ini overlay_probe, F10): switch off the additive terms that lift dark pixels (the lines of the face)
    if (overlayProbe == 5u || overlayProbe == 7u) { matSlot.matcapColor.w = 0.0; matSlot.matcap2ndColor.w = 0.0; }
    if (overlayProbe == 8u) matSlot.matcapColor.w = 0.0;
    if (overlayProbe == 9u) matSlot.matcap2ndColor.w = 0.0;
    if (overlayProbe == 10u) mask.b = 0.0;
    if (overlayProbe == 6u || overlayProbe == 7u) matSlot.rimColor.rgb = float3(0.0, 0.0, 0.0);
    float3 shaded = EvaluateLilToonSurface(
        linearAlbedo,
        n,
        view,
        key,
        sunRgb,
        ambRgb,
        csmShadow,
        1.0,
        charLight0.x,
        charLight0.y,
        charLight0.z,
        charLight0.w,
        charLight1.x,
        charLight1.y,
        mask,
        shadow,
        matSlot,
        unusedMatcap,
        atlasSampler,
        3.0,
        camRight,
        up,
        0.0,
        uv,
        atlasUvDeriv
    );
    // overlay probes (ini overlay_probe, F10): which input of the shading is wrong on the face lines
    if (overlayProbe == 1u) shaded = linearAlbedo;                       // the unlit albedo the mask pass stored
    else if (overlayProbe == 2u) shaded = mask.rgb * mask.rgb;           // the LUT mask panel (r, g shadow strength, b matcap / rim)
    else if (overlayProbe == 3u) shaded = shadow.rgb * shadow.rgb;       // the shadow panel
    else if (overlayProbe == 4u) shaded = feature.rgb * feature.rgb;     // the feature panel
    else if (overlayProbe == 11u) shaded = float3(((slotIdx >> 0u) & 1u) ? 1.0 : 0.03, ((slotIdx >> 1u) & 1u) ? 1.0 : 0.03, ((slotIdx >> 2u) & 1u) ? 1.0 : 0.03);  // bits 0..2 of the material slot
    else if (overlayProbe == 14u) {
        // the game's own ray against the rebuilt one: grey, 1.0 = 5 degrees apart (180 degrees fit); BLUE = nothing to compare (a pipeline without the
        // native ray, an invalid native ray or no rebuilt ray). The angle is computed here, so the normal path never pays for it.
        shaded = (haveNative && haveRebuilt) ? (degrees(acos(clamp(dot(rebuiltRay, nativeUnit), -1.0, 1.0))) * 0.2).xxx : float3(0.0, 0.0, 1.0);
    }
    else if (overlayProbe == 13u) shaded = (acos(saturate(dot(n, view))) / 0.7853982).xxx;  // the angle of the normal from the view ray of the pixel
    else if (overlayProbe == 12u) shaded = (((slotIdx >> 3u) & 1u) ? 1.0 : 0.03).xxx;  // bit 3 of the material slot
    else if (overlayProbe == 17u) {
        // a grey ramp over the screen height, written to the light buffer AFTER the exposure scale: 2^-7 at the top row to 2^6 (the clamp below) at the bottom. What the photo shows
        // on the avatar's pixels is what the game's tone mapping makes of each value (the curve the skin and the highlights go through), read from a screenshot.
        const float rampExposure = hasRealG9Light ? max(g9Misc[14].z, 0.001) : 1.0;
        shaded = (exp2(lerp(-7.0, 6.0, saturate((float(px.y) + 0.5) / max(g9Misc[15].y, 1.0)))) / rampExposure).xxx;
    }
    if (!all(isfinite(shaded))) {
#ifdef DEF_CB_PROBE
        defCbOut.InterlockedAdd(diagBase + 80u, 1u);
#endif
        discard;
    }
    // Under water the light does not reach the skin the way it does in the air; without this the avatar glowed white (upward faces took
    // the full sun, and the reflection and rim light with it) while the Legacy, which keeps the game's own lighting, stays dark.
    // It scales the whole lit colour, the emission below is the avatar's own light and stays.
    shaded *= VToonUnderwaterLight(asfloat(cameraDepthBits));
    // Emission is light of its own, added unlit (Legacy MainDeferredOverlay). `layer` carries the seconds as float bits.
    if (!onOutline) shaded += VToonAnimEmission(uv, charBank, asfloat(layer));

#ifdef DEF_CB_PROBE
    int dbgSlot = -1;
    if (outdoor < 0.5) dbgSlot = 5;
    else if (hour >= 8.5 && hour <= 10.5) dbgSlot = 0;
    else if (hour >= 12.0 && hour <= 14.0) dbgSlot = 1;
    else if (hour >= 17.5 && hour <= 19.0) dbgSlot = (camBack.x >= 0.0) ? 2 : 3;
    else if (hour >= 21.0 || hour <= 3.0) dbgSlot = 4;
    if (dbgSlot >= 0 && (isFace || isSkin || isCloth)) {
        uint baseByte = uint(dbgSlot) * 4096u;
        uint prev = 1u;
        defCbOut.InterlockedCompareExchange(baseByte, 0u, 1u, prev);
        if (prev == 0u) {
            uint roleBits = (isHair ? 1u : 0u) | (isCloth ? 2u : 0u) | (isSkin ? 4u : 0u) | (isFace ? 8u : 0u);
            defCbOut.Store4(baseByte + 0u, uint4(1u, asuint(hour), asuint(outdoor), charBank));
            defCbOut.Store4(baseByte + 16u, uint4(uint(px.x), uint(px.y), slotIdx, roleBits));
            DefCbStore4(baseByte, 2u, float4(camBack, hasRealG9Light ? 1.0 : 0.0));
            DefCbStore4(baseByte, 3u, float4(camRight, natScaleDbg));
            DefCbStore4(baseByte, 4u, float4(n, portalFlagDbg));
            DefCbStore4(baseByte, 5u, float4(key, dot(n, key)));
            DefCbStore4(baseByte, 6u, float4(view, isIndoorsDbg));
            DefCbStore4(baseByte, 7u, float4(base, direct));
            DefCbStore4(baseByte, 8u, float4(ambRgb, sunGateDbg));
            DefCbStore4(baseByte, 9u, float4(sunRgb, sunGainDbg));
            DefCbStore4(baseByte, 10u, float4(shaded, deferredGain));
            DefCbStore4(baseByte, 11u, charLight0);
            DefCbStore4(baseByte, 12u, charLight1);
            DefCbStore4(baseByte, 13u, mask);
            DefCbStore4(baseByte, 14u, shadow);
            DefCbStore4(baseByte, 15u, matSlot.colorTint);
            DefCbStore4(baseByte, 16u, matSlot.tuningC);
            DefCbStore4(baseByte, 17u, g9DirLight);
            DefCbStore4(baseByte, 18u, g9DirColour);
            DefCbStore4(baseByte, 19u, g9NatAmb0);
            DefCbStore4(baseByte, 20u, g9NatAmb1);
            DefCbStore4(baseByte, 21u, g9IntAmb0);
            DefCbStore4(baseByte, 22u, g9IntAmb1);
            DefCbStore4(baseByte, 23u, g9ExtAmb0);
            DefCbStore4(baseByte, 24u, g9ExtAmb1);
            DefCbStore4(baseByte, 25u, g9DirAmbColour);
            [unroll] for (uint ri = 0u; ri < 16u; ++ri) DefCbStore4(baseByte, 26u + ri, g9Misc[ri]);
            [unroll] for (uint bi = 0u; bi < 16u; ++bi) DefCbStore4(baseByte, 42u + bi, g9Misc[bi]);
            defCbOut.Store(baseByte, 2u);
        }
    }
#endif

    // Match Legacy MainDeferredOverlay return scale (globalScalars3.z from misc_globals b4[14].z).
    float expScale = hasRealG9Light ? max(g9Misc[14].z, 0.001) : 1.0;
    float3 written = clamp(max(shaded * expScale, 0.0), 0.0, 64.0);
    // The game tone-maps every channel on its own, and for what is written to the light buffer it does about display = 1 - exp(-kToneRate * value) (the grey ramp of overlay_probe 17,
    // read from the photos at the airport and at the house, 13h: 0.17 fits within 0.012; the unit of the exponential is what matters, not its exact shape). A pale skin in the sun
    // is written as 18 12 10: the peak channel is squeezed by the shoulder of the curve and the lower ones are not, so it is shown 0.95 0.85 0.79 where the Unity shows the albedo
    // 0.96 0.63 0.50 (the belly of the Shinra: 251 208 188 in the Unity, 250 240 231 in the game). The skin keeps the colour ratios the shading gave it at the brightness the game
    // shows for its PEAK channel, and each channel is written with the inverse of the curve for that target: the peak channel is the same value as before, the others come down to
    // where the display puts the ratio back. Dim light is in the linear stretch of the curve, where this changes nothing. Only with the game's own light (the probe harness has none)
    // and not with overlay_probe 18 (the old output, for the A/B).
    // The weight is a setting of the AVATAR (31/12/2026, Karin): `charLight1.z` holds 1 - skin_hue_restore, and a profile that has none holds 0, that is the full weight of the avatar; the global skin_hue_restore of VToonTrace.ini (0.5 by default, bits 16..23 of unityHair) multiplies it below (nothing changes, besides that global, for any avatar
    // that was calibrated). A very pale skin is shown by the Unity the way its clipping makes it, nearly white with a hint of pink, and keeping the ratios of a light that is a little warm turned the face of Karin
    // peach and orange on the cheeks; her `skin_hue_restore` is 0 (the output of before the restoration). A weight that came from the chroma of each pixel was tried and drew patches on the face
    // wherever the texture crossed the limit, so the choice is made per avatar, where the texture cannot make it flicker.
    if (hasRealG9Light && (isSkin || isFace) && overlayProbe != 17u && overlayProbe != 18u) {
        const float kToneRate = 0.17;
        const float peak = max(max(written.r, written.g), max(written.b, 1e-4));
        const float shown = 1.0 - exp(-kToneRate * peak);
        const float3 want = min(shown * (written / peak), 0.995);
        const float3 kept = min(-log(1.0 - want) * (1.0 / kToneRate), 64.0);
        // skin_hue_restore (VToonTrace.ini, F10, bits 16..23 of unityHair) multiplies the weight of the avatar: 1 = as calibrated, lower = paler
        const float skinRestore = float((unityHair >> 16) & 255u) * (1.0 / 255.0);
        written = lerp(written, kept, saturate(1.0 - charLight1.z) * skinRestore);
    }
    return float4(written, 0.0);
}
