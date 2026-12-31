#pragma once
// The full-screen draw of the deferred lighting overlay (the hook of DrawInstanced), moved out of vtoon_live.hpp to keep it under its line limit.
// Included inside namespace vtoon_live, after the hooks it calls and before Method / Start.
inline void (STDMETHODCALLTYPE* originalDrawInstanced)(List*, UINT, UINT, UINT, UINT);
inline void STDMETHODCALLTYPE DrawNonIndexed(List* list, UINT verts, UINT instances, UINT startV, UINT startI) {
    const DeferredPreview* defPreview{};
    vtoon_gen9::Tables tables{};
    State* source{};
    if (enabled.load(std::memory_order_relaxed)) {
        if (vtoon_gen9::g_defProbeEnabled && verts <= 6u) {
            if (const auto* curD = Current(list))
                vtoon_gen9::ObserveDeferredCandidate(curD->state, verts, instances, curD->targets, curD->depth, curD->viewport, false);
        }
        if (deferredEnabled && verts == 4u && instances == 1u &&
            vtoon_gen9::g_transfer.ready.load(std::memory_order_acquire) &&
            vtoon_gen9::g_assetsReady.load(std::memory_order_acquire) && vtoon_gen9::masks && vtoon_gen9::profileBuffer && vtoon_gen9::frame.load()) {
            if (const auto* curD = Current(list)) {
                defPreview = DeferredPreviewFor(*curD);
                if (defPreview) {
                    tables = curD->tables;
                    source = curD->state;
                    if (!tables.CompleteDeferred(reinterpret_cast<ID3D12RootSignature*>(defPreview->root))) {
                        defSkipTableCount.fetch_add(1u, std::memory_order_relaxed);
                        defPreview = nullptr;
                    }
                } else {
                    const UINT vpW = curD->viewport >> 16;
                    const UINT vpH = curD->viewport & 65535u;
                    if (curD->targets == 1 && curD->depth && vpW >= 1024u && vpH >= 576u) {
                        RecordDefMiss(curD->state, curD->viewport);
                    } else if (curD->targets == 1 && (vpW < 1024u || vpH < 576u)) {
                        for (UINT di = 0; di < deferredPreviewCount.load(std::memory_order_acquire) && di < _countof(deferredPreviews); ++di) {
                            if (deferredPreviews[di].source.load(std::memory_order_acquire) == curD->state) {
                                defSkipVpCount.fetch_add(1u, std::memory_order_relaxed);
                                break;
                            }
                        }
                    }
                }
            }
        }
    }
    originalDrawInstanced(list, verts, instances, startV, startI);
    if (!defPreview) return;
    ID3D12Resource* maskRes = vtoon_gen9::g_transfer.maskBuf.Get();
    if (!maskRes) { defSkipMaskCount.fetch_add(1u, std::memory_order_relaxed); return; }
    vtoon_gen9::RecordMaskBeginRead(list, maskRes);
    vtoon_gen9::RebindDeferred(list, defPreview->extended.Get(), tables);
    auto lighting = vtoon_gen9::Decode(vtoon_gen9::frame.load());
    {
        // the overlay builds a view ray per pixel like the Legacy: it needs the projection of the rendered camera (1 / tan(fov / 2), 0 = unknown).
        // The field allowUntagged is not read by the overlay, so it carries the float bits of the projection.
        const float projection = vtoon_gen9::cameraProjection.load(std::memory_order_relaxed);
        std::memcpy(&lighting.allowUntagged, &projection, sizeof(lighting.allowUntagged));
    }
    const auto cfg = CurrentOpacity(); // a checked copy: the reload thread may reuse the slot
    lighting.alphaBoost = cfg.boost;
    lighting.unityHair = (cfg.unityHair ? 1u : 0u) | (cfg.translucentSunShadow ? 2u : 0u) | (UINT(std::round(cfg.flatLight * 255.f)) << 8) |  // bit 0 hair alpha, bit 1 translucent sun shadow, bits 8..15 flat_light
                         ((UINT(std::round(cfg.skinHueRestore * 255.f)) & 255u) << 16) |  // bits 16..23: skin_hue_restore (the overlay alone reads it)
                         ((cfg.overlayProbe & 31u) << 24);  // bits 24..28: the overlay probe (overlay_probe in the ini)
    {
        const float emissionSeconds = EmissionSeconds();
        std::memcpy(&lighting.layer, &emissionSeconds, sizeof(lighting.layer)); // the overlay reads asfloat(layer)
    }
    lighting.bumpiness = cfg.deferredGain;
    {
        // the overlay shader reads no bump mode; the field carries the camera depth under water as float bits
        const float underwater = vtoon_gen9::cameraDepth.load(std::memory_order_relaxed);
        std::memcpy(&lighting.bumpMode, &underwater, sizeof(lighting.bumpMode));
    }
    lighting.reservedOne = (vtoon_gen9::g_transfer.capacityW & 0xFFFFu) |
                           ((vtoon_gen9::g_transfer.capacityH & 0xFFFFu) << 16);
    const UINT px10 = (std::min)(63u, UINT(std::round(cfg.outlinePx * 10.f)));
    const UINT depth200 = (std::min)(511u, UINT(std::round(cfg.outlineDepth * 200.f)));
    // bits 17..31: the lens of the rendered camera as the value bits of a half (0 = unknown, the overlay then uses outline_px)
    const UINT lensBits = cfg.outlineDistance
        ? (vtoon_gen9::HalfBitsFromFloat(vtoon_gen9::outlineLens.load(std::memory_order_relaxed) * cfg.outlineScale) & 0x7FFFu) : 0u;
    lighting.reservedTwo = (cfg.outline ? 1u : 0u) | (px10 << 1) | (depth200 << 7) | (cfg.tagDebug ? 1u << 16 : 0u) | (lensBits << 17);
    list->SetGraphicsRootShaderResourceView(2, vtoon_gen9::masks->GetGPUVirtualAddress());
    list->SetGraphicsRoot32BitConstants(3, UINT(sizeof(lighting) / 4), &lighting, 0);
    list->SetGraphicsRootShaderResourceView(4, maskRes->GetGPUVirtualAddress());
    if (vtoon_gen9::emissionBuffer) list->SetGraphicsRootShaderResourceView(5, vtoon_gen9::emissionBuffer->GetGPUVirtualAddress());
    if (vtoon_gen9::profileBuffer) list->SetGraphicsRootShaderResourceView(6, vtoon_gen9::profileBuffer->GetGPUVirtualAddress());
    const bool defCbOn = defPreview->probe && vtoon_gen9::g_defCbProbe.gpuBuffer;
    if (defCbOn) {
        list->SetGraphicsRootUnorderedAccessView(7, vtoon_gen9::g_defCbProbe.gpuBuffer->GetGPUVirtualAddress());
    }
    originalState(list, defPreview->replacement.Get());
    originalDrawInstanced(list, verts, instances, startV, startI);
    if (defCbOn) {
        vtoon_gen9::RecordDefCbProbeCopy(list);
    }
    vtoon_gen9::RecordMaskEndRead(list, maskRes);
    vtoon_gen9::RebindDeferred(list, tables.signature, tables);
    originalState(list, source);
    vtoon_gen9::NoteDeferredDraw();
    if (defPreview->pixelKey == 0x827A3A77CD287E5Bull)
        vtoon_gen9::g_transfer.deferredHitsA.fetch_add(1, std::memory_order_relaxed);
    else if (defPreview->pixelKey == 0xDEDC7E2F4BF9F163ull)
        vtoon_gen9::g_transfer.deferredHitsB.fetch_add(1, std::memory_order_relaxed);
}
