#pragma once
#include <cstring>
#include <type_traits>
#include <cstddef>
#include <d3d12.h>

namespace vtoon_live {
using Stream = D3D12_PIPELINE_STATE_STREAM_DESC;
using Graphics = D3D12_GRAPHICS_PIPELINE_STATE_DESC;

// A stream is a sequence of pointer-aligned (type, naturally aligned value) pairs.
#ifdef _MSC_VER
#pragma warning(push)
#pragma warning(disable:4324) // D3D12 stream subobjects require pointer-sized padding.
#endif
template<class Value>
struct alignas(void*) Field {
    D3D12_PIPELINE_STATE_SUBOBJECT_TYPE type;
    Value value;
};

#ifdef _MSC_VER
#pragma warning(pop)
#endif
// Set by ReadGraphics when the stream held state the legacy descriptor cannot carry (view instancing, the newer rasterizer and depth-stencil
// subobjects): a pipeline rebuilt from that descriptor would not be the game's, so it is not used to replace the game's draw.
inline thread_local bool g_streamLossy{};
// What the runtime uses for a subobject the stream leaves out is the default description (CD3DX12_*(CD3DX12_DEFAULT)), not zeroes.
inline void DefaultGraphics(Graphics& desc) {
    desc = {};
    desc.SampleDesc.Count = 1;
    desc.SampleMask = UINT_MAX;
    desc.RasterizerState = {D3D12_FILL_MODE_SOLID, D3D12_CULL_MODE_BACK, FALSE, 0, 0.0f, 0.0f, TRUE, FALSE, FALSE, 0,
                            D3D12_CONSERVATIVE_RASTERIZATION_MODE_OFF};
    for (auto& target : desc.BlendState.RenderTarget)
        target = {FALSE, FALSE, D3D12_BLEND_ONE, D3D12_BLEND_ZERO, D3D12_BLEND_OP_ADD, D3D12_BLEND_ONE, D3D12_BLEND_ZERO,
                  D3D12_BLEND_OP_ADD, D3D12_LOGIC_OP_NOOP, D3D12_COLOR_WRITE_ENABLE_ALL};
    const D3D12_DEPTH_STENCILOP_DESC keep{D3D12_STENCIL_OP_KEEP, D3D12_STENCIL_OP_KEEP, D3D12_STENCIL_OP_KEEP, D3D12_COMPARISON_FUNC_ALWAYS};
    desc.DepthStencilState = {TRUE, D3D12_DEPTH_WRITE_MASK_ALL, D3D12_COMPARISON_FUNC_LESS, FALSE, 0xFF, 0xFF, keep, keep};
}
inline bool ReadGraphics(const Stream& stream, Graphics& desc) {
    g_streamLossy = false;
    unsigned present = 0;  // bit 0 blend, 1 rasterizer, 2 depth-stencil, 3 render-target formats
    auto cursor = static_cast<const unsigned char*>(stream.pPipelineStateSubobjectStream);
    SIZE_T left = stream.SizeInBytes;
    if (!cursor) return false;
    DefaultGraphics(desc);
    while (left) {
        if (left < sizeof(UINT)) return false;
        UINT kind{};
        std::memcpy(&kind, cursor, sizeof(kind));
        auto read = [&](auto* output) {
            using Value = std::remove_pointer_t<decltype(output)>;
            using Pair = Field<Value>;
            if (left < sizeof(Pair)) return false;
            if (output) std::memcpy(output, cursor + offsetof(Pair, value), sizeof(Value));
            cursor += sizeof(Pair);
            left -= sizeof(Pair);
            return true;
        };
#define VTOON_READ(tag, target) case D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_##tag: if (!read(&desc.target)) return false; break
#define VTOON_SKIP(tag, type) case D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_##tag: if (!read(static_cast<type*>(nullptr))) return false; break
        switch (kind) {
            VTOON_READ(ROOT_SIGNATURE, pRootSignature);
            VTOON_READ(VS, VS);
            VTOON_READ(PS, PS);
            VTOON_READ(DS, DS);
            VTOON_READ(HS, HS);
            VTOON_READ(GS, GS);
            VTOON_READ(STREAM_OUTPUT, StreamOutput);
            case D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_BLEND: present |= 1u; if (!read(&desc.BlendState)) return false; break;
            VTOON_READ(SAMPLE_MASK, SampleMask);
            case D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_RASTERIZER: present |= 2u; if (!read(&desc.RasterizerState)) return false; break;
            case D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_DEPTH_STENCIL: present |= 4u; if (!read(&desc.DepthStencilState)) return false; break;
            VTOON_READ(INPUT_LAYOUT, InputLayout);
            VTOON_READ(IB_STRIP_CUT_VALUE, IBStripCutValue);
            VTOON_READ(PRIMITIVE_TOPOLOGY, PrimitiveTopologyType);
            VTOON_READ(DEPTH_STENCIL_FORMAT, DSVFormat);
            VTOON_READ(SAMPLE_DESC, SampleDesc);
            VTOON_READ(NODE_MASK, NodeMask);
            VTOON_READ(CACHED_PSO, CachedPSO);
            VTOON_READ(FLAGS, Flags);
            case D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_DEPTH_STENCIL1: {
                present |= 4u;
                D3D12_DEPTH_STENCIL_DESC1 d{};
                if (!read(&d)) return false;
                desc.DepthStencilState = {d.DepthEnable,d.DepthWriteMask,d.DepthFunc,d.StencilEnable,
                    d.StencilReadMask,d.StencilWriteMask,d.FrontFace,d.BackFace};
                // The legacy PSO descriptor cannot represent depth bounds.
                if (d.DepthBoundsTestEnable) { desc.DepthStencilState.DepthFunc = D3D12_COMPARISON_FUNC(0); g_streamLossy = true; }
                break;
            }
            case D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_VIEW_INSTANCING: g_streamLossy = true; if (!read(static_cast<D3D12_VIEW_INSTANCING_DESC*>(nullptr))) return false; break;
            case D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_DEPTH_STENCIL2: {
                present |= 4u;
                D3D12_DEPTH_STENCIL_DESC2 d{};
                if (!read(&d)) return false;
                auto face = [](const D3D12_DEPTH_STENCILOP_DESC1& f) {
                    return D3D12_DEPTH_STENCILOP_DESC{f.StencilFailOp,f.StencilDepthFailOp,f.StencilPassOp,f.StencilFunc};
                };
                auto& f = d.FrontFace;
                auto& b = d.BackFace;
                desc.DepthStencilState = {d.DepthEnable,d.DepthWriteMask,d.DepthFunc,d.StencilEnable,
                    f.StencilReadMask,f.StencilWriteMask,face(f),face(b)};
                if (d.DepthBoundsTestEnable || (d.StencilEnable &&
                    (f.StencilReadMask != b.StencilReadMask || f.StencilWriteMask != b.StencilWriteMask)))
                { desc.DepthStencilState.DepthFunc = D3D12_COMPARISON_FUNC(0); g_streamLossy = true; }
                break;
            }
            case D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_RASTERIZER1: g_streamLossy = true; if (!read(static_cast<D3D12_RASTERIZER_DESC1*>(nullptr))) return false; break;
            case D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_RASTERIZER2: g_streamLossy = true; if (!read(static_cast<D3D12_RASTERIZER_DESC2*>(nullptr))) return false; break;
            case D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_RENDER_TARGET_FORMATS: {
                present |= 8u;
                D3D12_RT_FORMAT_ARRAY formats{};
                if (!read(&formats) || formats.NumRenderTargets > 8) return false;
                desc.NumRenderTargets = formats.NumRenderTargets;
                std::memcpy(desc.RTVFormats, formats.RTFormats, sizeof(desc.RTVFormats));
                break;
            }
            default: return false; // compute, mesh or unknown version
        }
#undef VTOON_READ
#undef VTOON_SKIP
    }
    // a pipeline rebuilt from a description that had to guess the blend, rasterizer, depth-stencil or target formats is not the game's
    if (present != 15u) g_streamLossy = true;
    return desc.VS.BytecodeLength != 0;
}
} // namespace vtoon_live
