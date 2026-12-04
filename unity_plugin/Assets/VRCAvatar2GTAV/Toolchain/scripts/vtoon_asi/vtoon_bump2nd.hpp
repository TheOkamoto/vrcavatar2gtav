#pragma once
/*
 * vtoon_bump2nd.hpp
 * =================
 * lilToon Normal Map 2nd (tiled detail normal) resources for the VToon G-buffer pass.
 *
 * vtoon_bump2nd_<slug>.png (INI [Char_<id>] bump2nd_png, written by common_tools/vtoon_bump2nd.py) is a vertical strip
 * of square slices: slice 0 = atlas-space region map, slices 1+ = detail normal maps. It is loaded as an RGBA8
 * Texture2DArray with a CPU-built box mip chain, because lilToon repeats the detail 15..100 times per material and
 * a tiled texture without mips shimmers. The shader piece is vtoon_bump2nd_hlsl.hpp (t22, wrap sampler s14).
 * Generic: only the strip of the character profile, nothing per avatar.
 */

#include "vtoon_config.hpp"

#include <d3d11.h>
#include <vector>

namespace gtav_vtoon {

class VToonBump2nd {
public:
    static constexpr UINT kSrvSlot = 22u;
    static constexpr UINT kSamplerSlot = 14u;
    static constexpr UINT kMaxSlices = 255u;

    // Binds the character's strip (or nothing, so the shader adds no detail) and the wrap sampler, created on the
    // first call and kept for the life of the device.
    static void Bind(ID3D11DeviceContext* d3dCtx, ID3D11ShaderResourceView* stripSrv) {
        static ID3D11SamplerState* const wrapSamp = CreateWrapSampler(d3dCtx);
        d3dCtx->PSSetShaderResources(kSrvSlot, 1, &stripSrv);
        d3dCtx->PSSetSamplers(kSamplerSlot, 1, &wrapSamp);
    }

    // Strip PNG -> Texture2DArray SRV; nullptr when the path is empty or the image is not a strip of square
    // power-of-two slices.
    static ID3D11ShaderResourceView* LoadStrip(ID3D11Device* d3dDevice, const std::string& stripPath) {
        std::vector<uint8_t> stripPixels;
        UINT sliceSize = 0;
        UINT stripHeight = 0;
        if (!d3dDevice || !DecodePngFileRgba8(stripPath, stripPixels, sliceSize, stripHeight)) return nullptr;
        if (sliceSize < 4u || (sliceSize & (sliceSize - 1u)) != 0u || stripHeight % sliceSize != 0u) return nullptr;
        const UINT sliceCount = (stripHeight / sliceSize < kMaxSlices) ? stripHeight / sliceSize : kMaxSlices;
        UINT mipCount = 1u;
        while ((sliceSize >> mipCount) > 0u) ++mipCount;

        std::vector<std::vector<uint8_t>> mipLevels(static_cast<size_t>(sliceCount) * mipCount);
        std::vector<D3D11_SUBRESOURCE_DATA> initData(mipLevels.size());
        const size_t sliceBytes = static_cast<size_t>(sliceSize) * sliceSize * 4u;
        for (UINT sliceIdx = 0; sliceIdx < sliceCount; ++sliceIdx) {
            const size_t baseSub = static_cast<size_t>(sliceIdx) * mipCount;
            mipLevels[baseSub].assign(stripPixels.begin() + sliceIdx * sliceBytes, stripPixels.begin() + (sliceIdx + 1u) * sliceBytes);
            for (UINT mipIdx = 1; mipIdx < mipCount; ++mipIdx) {
                mipLevels[baseSub + mipIdx] = HalveRgba8(mipLevels[baseSub + mipIdx - 1u], sliceSize >> (mipIdx - 1u));
            }
            for (UINT mipIdx = 0; mipIdx < mipCount; ++mipIdx) {
                initData[baseSub + mipIdx] = {mipLevels[baseSub + mipIdx].data(), (sliceSize >> mipIdx) * 4u, 0u};
            }
        }

        D3D11_TEXTURE2D_DESC texDesc{};
        texDesc.Width = texDesc.Height = sliceSize;
        texDesc.MipLevels = mipCount;
        texDesc.ArraySize = sliceCount;
        texDesc.Format = DXGI_FORMAT_R8G8B8A8_UNORM; // normals and the region map are raw data, never sRGB
        texDesc.SampleDesc.Count = 1;
        texDesc.Usage = D3D11_USAGE_IMMUTABLE;
        texDesc.BindFlags = D3D11_BIND_SHADER_RESOURCE;
        ID3D11Texture2D* arrayTex = nullptr;
        ID3D11ShaderResourceView* outSrv = nullptr;
        if (SUCCEEDED(d3dDevice->CreateTexture2D(&texDesc, initData.data(), &arrayTex)) && arrayTex) {
            D3D11_SHADER_RESOURCE_VIEW_DESC srvDesc{};
            srvDesc.Format = texDesc.Format;
            srvDesc.ViewDimension = D3D11_SRV_DIMENSION_TEXTURE2DARRAY;
            srvDesc.Texture2DArray.MipLevels = mipCount;
            srvDesc.Texture2DArray.ArraySize = sliceCount;
            d3dDevice->CreateShaderResourceView(arrayTex, &srvDesc, &outSrv);
            arrayTex->Release();
        }
        LogVToonMessage(std::string("Normal Map 2nd strip ") + (outSrv ? "loaded: " : "failed: ") + stripPath +
            " (" + std::to_string(sliceCount) + " slices of " + std::to_string(sliceSize) + " px)");
        return outSrv;
    }

private:
    static ID3D11SamplerState* CreateWrapSampler(ID3D11DeviceContext* d3dCtx) {
        ID3D11Device* d3dDevice = nullptr;
        d3dCtx->GetDevice(&d3dDevice);
        if (!d3dDevice) return nullptr;
        D3D11_SAMPLER_DESC sampDesc{};
        sampDesc.Filter = D3D11_FILTER_ANISOTROPIC;
        sampDesc.AddressU = sampDesc.AddressV = sampDesc.AddressW = D3D11_TEXTURE_ADDRESS_WRAP;
        sampDesc.MaxAnisotropy = 8u;
        sampDesc.ComparisonFunc = D3D11_COMPARISON_NEVER;
        sampDesc.MaxLOD = D3D11_FLOAT32_MAX;
        ID3D11SamplerState* wrapSamp = nullptr;
        if (FAILED(d3dDevice->CreateSamplerState(&sampDesc, &wrapSamp))) wrapSamp = nullptr;
        d3dDevice->Release();
        return wrapSamp;
    }

    // 2x2 box filter of a square RGBA8 level
    static std::vector<uint8_t> HalveRgba8(const std::vector<uint8_t>& srcLevel, UINT srcSize) {
        const UINT dstSize = (srcSize > 1u) ? srcSize / 2u : 1u;
        std::vector<uint8_t> dstLevel(static_cast<size_t>(dstSize) * dstSize * 4u);
        for (UINT rowIdx = 0; rowIdx < dstSize; ++rowIdx) {
            for (UINT colIdx = 0; colIdx < dstSize; ++colIdx) {
                for (UINT chanIdx = 0; chanIdx < 4u; ++chanIdx) {
                    UINT sumVal = 0u;
                    for (UINT tapIdx = 0; tapIdx < 4u; ++tapIdx) {
                        const UINT srcRow = (rowIdx * 2u + (tapIdx >> 1u)) % srcSize;
                        const UINT srcCol = (colIdx * 2u + (tapIdx & 1u)) % srcSize;
                        sumVal += srcLevel[(static_cast<size_t>(srcRow) * srcSize + srcCol) * 4u + chanIdx];
                    }
                    dstLevel[(static_cast<size_t>(rowIdx) * dstSize + colIdx) * 4u + chanIdx] = static_cast<uint8_t>((sumVal + 2u) / 4u);
                }
            }
        }
        return dstLevel;
    }
};

}  // namespace gtav_vtoon
